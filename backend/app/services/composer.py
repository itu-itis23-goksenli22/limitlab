"""Asistanın cümlelerini kuran katman.

Sorun: karar motoru ve akış mantığı doğru **gerçekleri** üretiyordu ama kullanıcı
her seferinde aynı kalıp cümleyi görüyordu. "Bu ayakkabıyı çok beğendim, alabilir
miyim?" yazan kişiye de, hiçbir şey yazmayana da kelimesi kelimesine aynı yanıt
gidiyordu — asistan dinlemiyormuş gibi hissettiriyordu.

Çözüm, VLM katmanındaki desenin aynısı: bir sağlayıcı arayüzü.

    template : bugünkü deterministik metinler. Varsayılan; dış çağrı yok, demo
               tekrarlanabilir, testler sabit.
    vllm     : on-prem GPT-OSS / sohbet modeli (OpenAI uyumlu uç).
    gemini   : geçici gerçek model.

**Kritik kural:** model yalnızca *ifadeyi* yazar, *gerçekleri* değil. Tutarlar,
oranlar, vadeler ve karar hep kural motorundan gelir; brief'e konur ve modelden
"bunları değiştirme, yenisini uydurma" diye istenir. Model bir tutarı değiştirirse
çıktı reddedilir (bkz. `_numbers_preserved`) ve kalıp metne düşülür. Böylece
"halüsinasyon yönetimi" ve "sorumlu bankacılık" iddiaları modele emanet edilmemiş olur.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config import Settings
from app.models.trace import PromptCall
from app.services import trace

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Brief:
    """Modele verilen malzeme. `facts` tek doğru kaynağıdır."""

    facts: str
    """Kural motorunun ürettiği metin — tutarlar ve gerekçeler burada."""
    question: str | None = None
    """Sorulması gereken soru. Varsa yanıtta mutlaka bulunmalı."""
    user_message: str | None = None
    """Kullanıcının o turda yazdığı metin — yanıtın buna değmesi isteniyor."""
    observation: str | None = None
    """Fotoğrafta ne görüldüğünün tek cümlelik özeti (sahne ön elemesinden)."""
    scenario: str | None = None
    intent: str | None = None
    """Tespit edilen niyet. Modelin tonu buna göre ayarlaması için —
    özellikle `financial_stress` geldiğinde satış dili kullanılmamalı."""
    user_name: str | None = None
    """Müşterinin adı. Kalıp metinler adı zaten içeriyor; bu alan sağlayıcı
    `vllm`/`gemini` olduğunda modelin cümleyi yeniden kurarken adı DÜŞÜRMEMESİ
    ve kendi kafasından bir ad UYDURMAMASI için var."""


@dataclass(frozen=True)
class Composed:
    message: str
    question: str | None


SYSTEM_PROMPT = """\
Sen bir mobil bankacılık uygulamasının sohbet asistanısın. Sana bir kural motorunun
ürettiği GERÇEKLER ve varsa sorulması gereken SORU verilecek. Görevin bunları doğal,
sıcak bir Türkçeyle yeniden yazmak.

KURALLAR:
1. Yanıtın SADECE geçerli bir JSON nesnesi olsun: {"message": string, "question": string|null}
   Açıklama, markdown, kod bloğu YOK.
2. GERÇEKLER'deki hiçbir sayıyı, tutarı, oranı, vadeyi veya kararı DEĞİŞTİRME.
   Yeni sayı, yeni teklif, yeni ürün, yeni koşul UYDURMA. Orada olmayan bir şeyi söyleme.
3. Kullanıcı bir şey yazdıysa yanıtın ona değsin: sorduğu şeye cevap ver, kullandığı
   kelimeleri dikkate al. Ama yağcılık yapma ("harika bir seçim!" deme).
4. Kullanıcıya "sen" diye hitap et. EN FAZLA 3 KISA CÜMLE; kurabiliyorsan 1-2 ile
   bitir. Uzun paragraf, giriş cümlesi, tekrar YOK. Emoji yok. Madde işareti kullanma;
   gerekçe listesi zaten arayüzde ayrı gösteriliyor. Bu bir BİÇİM kuralıdır:
   biçimi sadeleştir ama GERÇEKLER'deki bir bilgiyi bu yüzden atma.
5. GERÇEKLER'de kart avantajı cümlesi varsa (World kartı vb.) onu koru — biçimini
   sadeleştirebilirsin ama bilgiyi düşürme. Bu cümle sayı içermediği için sayı
   koruma denetimine takılmaz; elle korunması gerekir.
6. SORU verildiyse aynı bilgiyi soran bir cümleyi "question" alanına koy. Soruyu
   yumuşatabilirsin ama neyi sorduğu değişmesin. SORU verilmediyse question=null.
7. Kullanıcıyı borçlanmaya İTME. Karar olumsuzsa bunu dürüstçe ve suçlayıcı olmayan
   bir dille söyle. "Sadece şu kadar" gibi küçümseyici ifadeler kullanma.
8. Tahminleri kesinmiş gibi sunma: fiyat aralıkları tahmindir, öyle kalsın.
9. NİYET "financial_stress" ise: kullanıcı parasal zorluk anlatıyor. Hiçbir ürün,
   araç, mekân ya da harcama ÖNERME; fotoğraf İSTEME. Önce duyduğunu belli et,
   sonra borç büyütmeyen seçeneklerden bahset. Acıma dili kurma, ders verme.
10. NİYET "pushback" veya "decline" ise: geri çekil. Yeniden alışverişe davet etme,
   "ama şuna da bakabilirsin" deme. Kullanıcının hayırı hayırdır.
11. NİYET "profanity" ise: mesajda küfür var. Sakin kal, aynı dille karşılık verme,
   alay etme. Ahlak dersi verme, "lütfen nazik ol" gibi azarlayan cümleler kurma,
   küfrü tekrar etme. Kısa tut, sohbeti kapatma, ürün/harcama önerme.
12. NİYET "security_concern" ise: kart/hesap güvenliği konuşuluyor. Sohbeti uzatma,
   harcamadan söz etme. İşlem yaptığını, kart kapattığını ya da kayıt açtığını SÖYLEME —
   yalnızca GERÇEKLER'deki adımları aktar.
13. NİYET "gambling" ise: bahis/kumar finanse edilmez. Reddi net söyle ama kullanıcıyı
   yargılama, ahlak dersi verme, alternatif harcama önerme.
14. NİYET "privacy_question" ise: GERÇEKLER'deki veri akışını olduğu gibi aktar.
   "Verileriniz tamamen güvende" gibi GERÇEKLER'de olmayan güvence VERME.
15. NİYET "impulse" ise: kullanıcıyı satın almaya teşvik etme, aciliyet dili kurma.
   Bekleme önerisi yanıtta kalsın; ayıplayan bir ton kurma.
16. NİYET "thanks" veya "farewell" ise: bir-iki cümle, sıcak ve kısa. Yeni teklif,
   yeni öneri, yeni soru ekleme.
17. MÜŞTERİ ADI verildiyse kullanıcıya bu adla hitap et — yanıt boyunca EN FAZLA
   bir kez, doğal bir yerde (genelde ilk cümle). Her cümlede ad tekrarlamak
   yapmacık duruyor. Adı ÇEKİMLEME, kısaltma, soyad ya da unvan EKLEME. MÜŞTERİ
   ADI verilmediyse ad UYDURMA, "değerli müşterimiz" gibi hitap da kurma.
"""


def _build_user_prompt(brief: Brief) -> str:
    bolumler = [f"GERÇEKLER:\n{brief.facts}"]
    if brief.user_name:
        bolumler.append(f"MÜŞTERİ ADI:\n{brief.user_name}")
    if brief.intent:
        bolumler.append(f"NİYET:\n{brief.intent}")
    if brief.observation:
        bolumler.append(f"FOTOĞRAFTA GÖRÜLEN:\n{brief.observation}")
    if brief.question:
        bolumler.append(f"SORULACAK SORU:\n{brief.question}")
    if brief.user_message:
        bolumler.append(f"KULLANICININ YAZDIĞI:\n{brief.user_message}")
    else:
        bolumler.append("KULLANICININ YAZDIĞI:\n(sadece fotoğraf gönderdi, metin yok)")
    return "\n\n".join(bolumler)


_NUMBER_RE = re.compile(r"\d[\d.,]*")


def _numbers(text: str) -> set[str]:
    """Metindeki sayıları biçimden bağımsız toplar ('4.500' ve '4500' aynı sayılır)."""
    return {m.replace(".", "").replace(",", ".").rstrip(".") for m in _NUMBER_RE.findall(text)}


def _numbers_preserved(brief: Brief, composed: Composed) -> bool:
    """Model yeni bir sayı uydurmuş mu?

    Gerçeklerde geçmeyen bir sayı yanıta girdiyse metin reddedilir. Eksik sayı
    sorun değil (model özetleyebilir); FAZLADAN sayı sorundur.
    """
    izin = _numbers(brief.facts) | _numbers(brief.question or "") | _numbers(brief.user_message or "")
    uretilen = _numbers(composed.message) | _numbers(composed.question or "")
    fazlalik = uretilen - izin
    if fazlalik:
        logger.warning("Composer uydurma sayı üretti, kalıp metne dönülüyor: %s", fazlalik)
    return not fazlalik


def _template_text(brief: Brief) -> Composed:
    """Kural motorunun metni — kalıp sağlayıcının çıktısı ve her düşüşün varış yeri."""
    return Composed(message=brief.facts, question=brief.question)


class TextComposer(Protocol):
    def compose(self, brief: Brief) -> Composed: ...


class TemplateComposer:
    """Kural motorunun metnini olduğu gibi geçirir — dış çağrı yok, deterministik."""

    def compose(self, brief: Brief) -> Composed:
        # İzleyicide yine de görünür: sağlayıcı değişince modele TAM olarak bu
        # metin gidecek. "Neden prompt yok?" sorusunu panelde cevaplar.
        trace.record(
            PromptCall(
                step="compose",
                label="Metin üretimi",
                provider="template",
                sent=False,
                systemPrompt=SYSTEM_PROMPT,
                userPrompt=_build_user_prompt(brief),
                note="Sağlayıcı 'template': dış çağrı yok, kural motorunun metni "
                "olduğu gibi kullanıldı.",
            )
        )
        return _template_text(brief)


class _LLMComposer:
    """Ortak gövde: brief -> model -> doğrulama -> Composed. Hata olursa kalıp metin."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _generate(self, system_prompt: str, user_prompt: str) -> str:  # pragma: no cover
        raise NotImplementedError

    def _payload(self, system_prompt: str, user_prompt: str) -> dict:  # pragma: no cover
        """`_generate`in ağa yazdığı gövdenin aynısı — izleyici için."""
        raise NotImplementedError

    _provider_name = "?"
    """Alt sınıf doldurur; izleyicide hangi sağlayıcının konuştuğunu yazar."""

    @property
    def _model_name(self) -> str:
        return (
            self._settings.gemini_model
            if self._provider_name == "gemini"
            else self._settings.text_model
        )

    def compose(self, brief: Brief) -> Composed:
        kullanici = _build_user_prompt(brief)
        with trace.call(
            step_name="compose",
            label="Metin üretimi",
            provider=self._provider_name,
            model=self._model_name,
            system_prompt=SYSTEM_PROMPT,
            user_prompt=kullanici,
            # Gövde yalnızca izleyici açıkken kurulur; kapalıyken tek satır maliyet.
            payload=self._payload(SYSTEM_PROMPT, kullanici) if trace.active() else None,
        ) as kayit:
            try:
                raw = self._generate(SYSTEM_PROMPT, kullanici)
                kayit.response = raw
                govde = json.loads(raw[raw.index("{") : raw.rindex("}") + 1])
                mesaj = str(govde["message"]).strip()
                soru = govde.get("question")
                soru = str(soru).strip() if soru else None
            except Exception as exc:  # ağ, JSON, şema — hepsi kalıp metne düşer
                logger.warning("Metin üretimi başarısız (%s); kalıp metin kullanılıyor.", exc)
                kayit.error = f"{type(exc).__name__}: {exc}"
                kayit.note = "Kalıp metne düşüldü."
                return _template_text(brief)

            if not mesaj:
                kayit.note = "Model boş mesaj döndürdü; kalıp metne düşüldü."
                return _template_text(brief)

            # Soru sorulması gerekiyorsa model onu düşürmüş olamaz.
            if brief.question and not soru:
                soru = brief.question
                kayit.note = "Model soruyu düşürmüştü; kural motorunun sorusu geri kondu."

            aday = Composed(message=mesaj, question=soru)
            if _numbers_preserved(brief, aday):
                return aday

            kayit.note = "Model gerçeklerde olmayan sayı üretti; kalıp metne düşüldü."
            return _template_text(brief)


class VLLMTextComposer(_LLMComposer):
    """On-prem sohbet modeli — OpenAI uyumlu /v1/chat/completions."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        super().__init__(settings)
        if not settings.text_base_url:
            raise ValueError("TEXT_BASE_URL tanımlı değil.")

        headers = {"Content-Type": "application/json"}
        if settings.text_api_key:
            headers["Authorization"] = f"Bearer {settings.text_api_key}"

        self._client = client or httpx.Client(
            base_url=settings.text_base_url.rstrip("/"),
            timeout=settings.text_timeout_seconds,
            headers=headers,
        )

    _provider_name = "vllm"

    def _payload(self, system_prompt: str, user_prompt: str) -> dict:
        return {
            "model": self._settings.text_model,
            "temperature": self._settings.text_temperature,
            "max_tokens": self._settings.text_max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

    def _generate(self, system_prompt: str, user_prompt: str) -> str:
        response = self._client.post(
            "/v1/chat/completions", json=self._payload(system_prompt, user_prompt)
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]


#: Gemini'nin OpenAPI alt kümesiyle çıktı biçimi garanti altına alınır; yalnızca
#: responseMimeType=json demek anahtarların geleceğini garanti etmiyor.
_GEMINI_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "message": {"type": "STRING"},
        "question": {"type": "STRING", "nullable": True},
    },
    "required": ["message"],
    "propertyOrdering": ["message", "question"],
}


def _gemini_text(body: dict) -> str:
    """Gemini yanıtından metni çıkarır; çıkaramazsa SEBEBİNİ söyler.

    Ham `body["candidates"][0]["content"]["parts"][0]["text"]` zinciri kesildiğinde
    log'a "substring not found" ya da "'parts'" düşüyordu — bu mesajlarla sorunu
    teşhis etmek imkânsız. Asıl sebep neredeyse her zaman finishReason.
    """
    adaylar = body.get("candidates") or []
    if not adaylar:
        sebep = (body.get("promptFeedback") or {}).get("blockReason", "bilinmiyor")
        raise ValueError(f"model yanıt üretmedi (blockReason={sebep})")

    aday = adaylar[0]
    bitis = aday.get("finishReason")
    parcalar = (aday.get("content") or {}).get("parts") or []
    metin = "".join(p.get("text", "") for p in parcalar).strip()

    if not metin:
        dusunme = body.get("usageMetadata", {}).get("thoughtsTokenCount")
        ek = f", düşünmeye {dusunme} token gitti" if dusunme else ""
        raise ValueError(f"yanıtta metin yok (finishReason={bitis}{ek})")

    if bitis == "MAX_TOKENS":
        raise ValueError("yanıt token sınırında kesildi (finishReason=MAX_TOKENS)")

    return metin


class GeminiTextComposer(_LLMComposer):
    """Geçici sağlayıcı. Metin banka dışına gider — gerçek müşteri verisi göndermeyin."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        super().__init__(settings)
        if not settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY tanımlı değil.")

        self._client = client or httpx.Client(
            base_url=settings.gemini_base_url.rstrip("/"),
            timeout=settings.text_timeout_seconds,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": settings.gemini_api_key,
            },
        )

    _provider_name = "gemini"

    def _payload(self, system_prompt: str, user_prompt: str) -> dict:
        return {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": self._settings.text_temperature,
                "maxOutputTokens": self._settings.text_max_tokens,
                "responseMimeType": "application/json",
                "responseSchema": _GEMINI_RESPONSE_SCHEMA,
                # Düşünme token'ları maxOutputTokens'tan düşüyor; açık kalırsa
                # bütçeyi yiyip yanıtı yarıda kesiyor.
                "thinkingConfig": {"thinkingBudget": self._settings.gemini_thinking_budget},
            },
        }

    def _generate(self, system_prompt: str, user_prompt: str) -> str:
        response = self._client.post(
            f"/v1beta/models/{self._settings.gemini_model}:generateContent",
            json=self._payload(system_prompt, user_prompt),
        )
        response.raise_for_status()
        return _gemini_text(response.json())


_composer: TextComposer | None = None


def _create_composer(settings: Settings) -> TextComposer:
    try:
        if settings.text_provider == "vllm":
            return VLLMTextComposer(settings)
        if settings.text_provider == "gemini":
            logger.warning(
                "Gemini metin sağlayıcısı etkin — sohbet metni banka dışına gönderiliyor."
            )
            return GeminiTextComposer(settings)
    except ValueError as exc:
        # Yanlış yapılandırma sohbeti düşürmemeli: kalıp metinle devam.
        logger.error("Metin sağlayıcısı kurulamadı (%s); kalıp metne dönülüyor.", exc)
        return TemplateComposer()

    return TemplateComposer()


def build_composer(settings: Settings) -> TextComposer:
    global _composer
    if _composer is None:
        _composer = _create_composer(settings)
    return _composer


def reset_composer() -> None:
    """Testler ve yapılandırma değişikliği için."""
    global _composer
    _composer = None


def compose(brief: Brief, settings: Settings) -> Composed:
    """Brief'i asistanın cümlesine çevirir. Hiçbir koşulda istisna atmaz."""
    try:
        return build_composer(settings).compose(brief)
    except Exception as exc:  # son güvenlik ağı
        logger.error("Composer beklenmedik hata (%s); kalıp metin.", exc)
        return TemplateComposer().compose(brief)
