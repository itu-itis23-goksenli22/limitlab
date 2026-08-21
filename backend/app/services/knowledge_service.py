"""Bilgi tabanı — kullanıcının sorduğu şeyin YAZILI cevabını bulur.

Sorun: asistan "ne yapabilirim" tarafını biliyordu, "bu ne demek" tarafını
bilmiyordu. `detect_intent` bir senaryoya ya da hazır bir kalıba eşleşmediğinde
mesaj `build_fallback_message()`e düşüyor ve kullanıcı "Bu konuda sana yardımcı
olamam — ben harcama, bütçe ve limit tarafındayım" cümlesini görüyordu. Oysa
sorduğu şey ("nefes payı nedir", "taksitlerim niye gidere dahil değil") tam da o
alanın içinde. Kullanıcı aynı soruyu üç kez sorup arada küfretti
(logs/limitini-sohbet-20260821-1203.json).

Çözüm: cevaplar `contracts/knowledge-base.json` içinde YAZILI durur ve composer'a
GERÇEKLER olarak verilir. Model onları yeniden ifade eder, yenisini uyduramaz.
Bu dosya olmadan tanımı modelin kendisi uyduruyordu: aynı logda "ön onaylı limit"
tanımı GERÇEKLER'de hiç geçmiyordu, model yazdı. Doğru çıktı ama denetlenmemişti —
`composer._numbers_preserved` yalnızca SAYI bakar, uydurulmuş bir tanım cümlesini
yakalayamaz.

Neden gömme (embedding) değil de anahtar kelime: niyet tespitiyle aynı gerekçe.
Deterministik, dış çağrısız, testlerde sabit. `intent_service`in kelime sınırı
eşleşmesi burada da kullanılır — "limit" kökü "limitim"e uyar ama "fotoğraf"
içindeki "oto"ya uymaz.

Arayüz (`lookup`) sohbet modeli bağlandığında da aynı kalır: içerideki eşleşme
gömme aramasına dönebilir, çağıran taraf değişmez.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from functools import lru_cache

from app.config import CONTRACTS_DIR, Settings
from app.services.conversation import format_try
from app.services.intent_service import _matches, _phrase
from app.services.user_profile import UserProfile

logger = logging.getLogger(__name__)


#: Tek kök: ya bir ifade ("nefes payi"), ya da hepsi birden geçmesi gereken
#: ifadeler ("kalan" + "nasil kullan"). Grup biçimi, kullanıcının araya kendi
#: rakamlarını sıkıştırdığı cümleler için: "O kalan 50000i nasıl kullanabiliyorum
#: 300000deki" cümlesinde bitişik hiçbir kalıp tutmuyor.
Root = tuple[str, ...]


@dataclass(frozen=True)
class KnowledgeEntry:
    """Bilgi tabanındaki tek kayıt."""

    id: str
    soru: str
    """Kaydın temsil ettiği soru — izleyicide hangi cevabın seçildiği görünsün diye."""
    kokler: tuple[Root, ...]
    cevap: str
    """Yer tutucular doldurulmamış hâli. Doldurma için `render`."""
    etiketler: tuple[str, ...] = ()


def _root(ham: str | list[str]) -> Root:
    """Sözleşmedeki kökü tek biçime indirir: her zaman bir ifade demeti."""
    return (ham,) if isinstance(ham, str) else tuple(ham)


def _load() -> tuple[KnowledgeEntry, ...]:
    ham = json.loads((CONTRACTS_DIR / "knowledge-base.json").read_text(encoding="utf-8"))
    return tuple(
        KnowledgeEntry(
            id=kayit["id"],
            soru=kayit["soru"],
            kokler=tuple(_root(k) for k in kayit["kokler"]),
            cevap=kayit["cevap"],
            etiketler=tuple(kayit.get("etiketler", ())),
        )
        for kayit in ham["entries"]
    )


ENTRIES: tuple[KnowledgeEntry, ...] = _load()

#: Kimlikler benzersiz olmalı — iki kayıt aynı id ile yazılırsa izleyicideki
#: "hangi cevap seçildi" bilgisi anlamını kaybeder.
assert len({e.id for e in ENTRIES}) == len(ENTRIES), "Bilgi tabanında yinelenen id var."


def _percent(rate: float) -> str:
    """0.5 -> "50". Oranlar sözleşmede kesir, metinde yüzde yazılıyor."""
    deger = rate * 100
    return f"{deger:.0f}" if deger == int(deger) else f"{deger:.1f}".replace(".", ",")


def render(entry: KnowledgeEntry, profile: UserProfile, settings: Settings) -> str:
    """Yer tutucuları aktif personadan ve eşiklerden doldurur.

    Rakamlar metne elle yazılmaz: persona değiştiğinde ya da eşik güncellendiğinde
    cevabın sessizce eskimemesi için hepsi tek kaynaktan okunur. Aynı hata
    frontend demo motorunda bir kez yaşandı (bkz. demoChat.ts limit_question).
    """
    tl = format_try
    degerler = {
        "ad": profile.first_name,
        "gelir": tl(profile.monthly_income),
        "gider": tl(profile.monthly_expenses),
        "taksit": tl(profile.existing_monthly_debt),
        "nefes_payi": tl(profile.disposable_income),
        "hazir_limit": tl(profile.available_limit),
        "toplam_limit": tl(profile.total_limit),
        "kullanilan_limit": tl(profile.total_limit - profile.available_limit),
        "artirim": tl(profile.max_limit_increase),
        "toplam_kapasite": tl(profile.funding_capacity),
        "dti_limit": _percent(settings.dti_limit),
        "taksit_gelir_limiti": _percent(settings.installment_to_income_limit),
        "aylik_faiz": _percent(settings.loan_monthly_rate),
        "yillik_faiz": _percent(settings.loan_annual_rate),
        "perakende_vadeler": "/".join(str(v) for v in settings.retail_term_options),
    }
    try:
        return entry.cevap.format(**degerler)
    except KeyError as exc:
        # Sözleşmeye tanımsız bir yer tutucu girerse sohbeti düşürmek yerine
        # ham metni veririz; eksik doldurma yanlış rakamdan iyidir.
        logger.error("Bilgi tabanı kaydı '%s' bilinmeyen yer tutucu içeriyor: %s", entry.id, exc)
        return entry.cevap


def _root_score(root: Root, haystack: str) -> int:
    """Kök metne uyuyorsa özgüllüğü, uymuyorsa 0.

    Grup kökte HEPSİ eşleşmeli; puan parçaların toplamı, çünkü iki parçalı bir
    kök tek kelimelik bir kökten daha spesifiktir.
    """
    toplam = 0
    for parca in root:
        if not _matches(parca, haystack):
            return 0
        toplam += len(_phrase(parca))
    return toplam


@lru_cache(maxsize=512)
def _score(text: str) -> tuple[str, ...]:
    """Metne uyan kayıt kimlikleri — en özgül eşleşen önce.

    Sıralama kökün uzunluğuna göre: "hazir limit ile on onayli" kökü "limit"
    kökünden daha spesifiktir, o kazanmalı. Eşit puanda dosyadaki sıra korunur
    (Python `sorted` kararlıdır), yani sıralama sözleşmeden okunabilir kalır.
    """
    haystack = _phrase(text)
    if not haystack:
        return ()

    puanli: list[tuple[int, KnowledgeEntry]] = []
    for entry in ENTRIES:
        puan = max((_root_score(kok, haystack) for kok in entry.kokler), default=0)
        if puan:
            puanli.append((puan, entry))

    return tuple(e.id for _, e in sorted(puanli, key=lambda p: p[0], reverse=True))


def lookup(text: str) -> KnowledgeEntry | None:
    """Metne en iyi uyan bilgi tabanı kaydı; eşleşme yoksa None.

    None dönmesi normaldir ve mevcut davranışa düşer: bilgi tabanı sohbetin
    kapsamını genişletir, daraltmaz.
    """
    if not text or not text.strip():
        return None

    kimlikler = _score(text)
    if not kimlikler:
        return None

    entry = next(e for e in ENTRIES if e.id == kimlikler[0])
    logger.info("Bilgi tabanı: '%s' -> %s", text[:40], entry.id)
    return entry


def has_answer(text: str) -> bool:
    """Niyet tespitinin sorması için: bu metnin yazılı bir cevabı var mı?"""
    return lookup(text) is not None
