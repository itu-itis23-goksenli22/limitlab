"""VLM istemcisi.

Gerçek on-prem endpoint (vLLM / Qwen-VL) bağlandığında değişecek TEK dosya burasıdır.
Kontrat (`VehicleAnalysis`) aynı kaldığı için frontend, orchestrator ve kredi servisi
bu değişiklikten etkilenmez.

Akış:
    MockVLMClient  -> contracts/test-cases/vehicle_cases.json senaryolarını taklit eder
    RealVLMClient  -> mentörlerden endpoint gelince doldurulacak (TODO)
"""

from __future__ import annotations

import base64
import json
import logging
from datetime import date
from pathlib import Path
from typing import Protocol

import httpx

from app.config import CONTRACTS_DIR, Settings
from app.models.product import ProductAnalysis, ProductClarificationField
from app.models.restaurant import RestaurantAnalysis, RestaurantClarificationField
from app.models.scene import Scene, SceneTriage
from app.models.trace import PromptCall
from app.models.vehicle import ClarificationField, Confidence, VehicleAnalysis
from app.services import trace
from app.services.image import prepare_image

logger = logging.getLogger(__name__)


class VLMError(RuntimeError):
    """Model servisine ulaşılamadı veya beklenmedik yanıt döndü.

    Bozuk JSON'dan farklıdır: o durumda fallback analiz döner, burada istek başarısızdır.
    """

TEST_CASES_PATH = CONTRACTS_DIR / "test-cases" / "vehicle_cases.json"
PRODUCT_TEST_CASES_PATH = CONTRACTS_DIR / "test-cases" / "product_cases.json"
RESTAURANT_TEST_CASES_PATH = CONTRACTS_DIR / "test-cases" / "restaurant_cases.json"
SCENE_TEST_CASES_PATH = CONTRACTS_DIR / "test-cases" / "scene_cases.json"
PROMPT_PATH = CONTRACTS_DIR / "prompts" / "vehicle_analysis_v1.md"
PRODUCT_PROMPT_PATH = CONTRACTS_DIR / "prompts" / "product_analysis_v1.md"
RESTAURANT_PROMPT_PATH = CONTRACTS_DIR / "prompts" / "restaurant_analysis_v1.md"
SCENE_PROMPT_PATH = CONTRACTS_DIR / "prompts" / "scene_triage_v1.md"
SCHEMA_PATH = CONTRACTS_DIR / "vehicle-analysis.schema.json"
PRODUCT_SCHEMA_PATH = CONTRACTS_DIR / "product-analysis.schema.json"
RESTAURANT_SCHEMA_PATH = CONTRACTS_DIR / "restaurant-analysis.schema.json"
SCENE_SCHEMA_PATH = CONTRACTS_DIR / "scene-triage.schema.json"

#: Model hiç parse edilemeyen bir şey döndürürse kullanılacak güvenli çıktı.
#: Uydurmak yerine kullanıcıya sormak tercih edilir.
FALLBACK_ANALYSIS = VehicleAnalysis(
    brand=None,
    model=None,
    confidence=Confidence.LOW,
    needsClarification=True,
    clarificationField=ClarificationField.BRAND,
    clarificationQuestion="Fotoğraftan aracı net seçemedim, markasını yazar mısın?",
)

#: Ürün tarafının güvenli fallback'i — fiyat da uydurulmaz.
FALLBACK_PRODUCT_ANALYSIS = ProductAnalysis(
    confidence=Confidence.LOW,
    needsClarification=True,
    clarificationField=ProductClarificationField.BRAND,
    clarificationQuestion="Fotoğraftan ürünü net seçemedim, ne almak istediğini yazar mısın?",
)

#: Sahne seçilemezse: uydurup yanlış senaryoya gitmektense sor.
FALLBACK_SCENE_TRIAGE = SceneTriage(
    scene=Scene.UNKNOWN,
    summary=None,
    candidates=[],
    confidence=Confidence.LOW,
    needsClarification=True,
    clarificationQuestion=(
        "Fotoğrafta ne olduğunu tam seçemedim — bir ürün mü, araç mı, yoksa bir mekân mı?"
    ),
)

#: Restoran tarafının güvenli fallback'i.
FALLBACK_RESTAURANT_ANALYSIS = RestaurantAnalysis(
    confidence=Confidence.LOW,
    needsClarification=True,
    clarificationField=RestaurantClarificationField.VENUE,
    clarificationQuestion="Fotoğraftan mekânı net seçemedim, nerede olduğunu yazar mısın?",
)


#: İzleyicideki adım adı ve başlığı — üç istemci de aynı etiketi kullansın.
STEP_LABELS: dict[str, str] = {
    "scene_triage": "Sahne ön elemesi",
    "vehicle_analysis": "Araç analizi",
    "product_analysis": "Ürün analizi",
    "restaurant_analysis": "Mekân analizi",
}


class VLMClient(Protocol):
    """Orchestrator'ın gördüğü arayüz."""

    def analyze_vehicle(self, image_bytes: bytes, filename: str) -> VehicleAnalysis: ...

    def analyze_product(self, image_bytes: bytes, filename: str) -> ProductAnalysis: ...

    def analyze_restaurant(self, image_bytes: bytes, filename: str) -> RestaurantAnalysis: ...

    def triage(self, image_bytes: bytes, filename: str) -> SceneTriage: ...


def _extract_json(raw: str) -> dict:
    """Modelin ham metninden JSON nesnesini çıkarır.

    Model JSON'u markdown bloğuna sarar veya önüne cümle koyarsa ilk '{' ile son '}'
    arası kesilir.
    """
    start, end = raw.index("{"), raw.rindex("}") + 1
    return json.loads(raw[start:end])


def parse_product_output(raw: str) -> ProductAnalysis:
    """Ürün analizinde modelin ham metnini ProductAnalysis'e çevirir.

    Parse veya şema doğrulaması başarısızsa marka/fiyat uydurulmaz; kullanıcıya
    soru soran güvenli fallback döner.
    """
    try:
        return ProductAnalysis.model_validate(_extract_json(raw))
    except (ValueError, TypeError) as exc:
        logger.warning("VLM ürün çıktısı parse edilemedi (%s); fallback.", exc)
        return FALLBACK_PRODUCT_ANALYSIS





def parse_restaurant_output(raw: str) -> RestaurantAnalysis:
    """Restoran analizinde modelin ham metnini çözer; bozuksa güvenli fallback."""
    try:
        return RestaurantAnalysis.model_validate(_extract_json(raw))
    except (ValueError, TypeError) as exc:
        logger.warning("VLM restoran çıktısı parse edilemedi (%s); fallback.", exc)
        return FALLBACK_RESTAURANT_ANALYSIS


def parse_scene_output(raw: str) -> SceneTriage:
    """Yönlendirme çıktısını çözer; bozuksa senaryo uydurmak yerine soran fallback."""
    try:
        return SceneTriage.model_validate(_extract_json(raw))
    except (ValueError, TypeError) as exc:
        logger.warning("VLM sahne çıktısı parse edilemedi (%s); fallback.", exc)
        return FALLBACK_SCENE_TRIAGE


def parse_vlm_output(raw: str) -> VehicleAnalysis:
    """Modelin ham metnini VehicleAnalysis'e çevirir.

    Savunma katmanı: model JSON'u markdown bloğuna sarar veya önüne cümle koyarsa
    ilk '{' ile son '}' arası kesilip parse edilir. Yine olmazsa FALLBACK döner —
    asla uydurulmuş bir marka/model dönmez.
    """
    try:
        return VehicleAnalysis.model_validate(_extract_json(raw))
    except (ValueError, TypeError) as exc:
        logger.warning("VLM çıktısı parse edilemedi (%s); fallback kullanılıyor.", exc)
        return FALLBACK_ANALYSIS


class MockVLMClient:
    """Gerçek model yokken kontratı taklit eder.

    Deterministiktir: aynı dosya adı her zaman aynı senaryoyu döndürür, böylece
    frontend ve testler tahmin edilebilir davranır. Dosya adı hiçbir senaryoyla
    eşleşmezse demo hedefi olan "BMW 3 Series" sonucu döner.
    """

    DEFAULT_CASE_ID = "clear_bmw_sedan"
    DEFAULT_PRODUCT_CASE_ID = "clear_nike_sneaker"
    DEFAULT_RESTAURANT_CASE_ID = "clear_kadikoy_restaurant"
    DEFAULT_SCENE_CASE_ID = "clear_vehicle"

    def __init__(
        self,
        cases_path: Path = TEST_CASES_PATH,
        product_cases_path: Path = PRODUCT_TEST_CASES_PATH,
        restaurant_cases_path: Path = RESTAURANT_TEST_CASES_PATH,
        scene_cases_path: Path = SCENE_TEST_CASES_PATH,
    ) -> None:
        self._cases = self._load_cases(cases_path, VehicleAnalysis)
        self._product_cases = self._load_cases(product_cases_path, ProductAnalysis)
        self._restaurant_cases = self._load_cases(
            restaurant_cases_path, RestaurantAnalysis
        )
        # Sahne tablosunun eşleşme listesi kontratın içinde: aynı tabloyu frontend
        # demo motoru da okuyor, iki tarafta ayrı liste tutulmuyor.
        ham_sahne = json.loads(scene_cases_path.read_text(encoding="utf-8"))
        self._scene_cases = {
            c["id"]: SceneTriage.model_validate(c["expected"]) for c in ham_sahne["cases"]
        }
        self._scene_match: list[tuple[tuple[str, ...], str]] = [
            (tuple(c.get("match", ())), c["id"]) for c in ham_sahne["cases"]
        ]
        self._scene_default: str = ham_sahne.get("defaultCase", self.DEFAULT_SCENE_CASE_ID)

    @staticmethod
    def _load_cases(path: Path, model: type) -> dict:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {
            case["id"]: model.model_validate(case["expected"]) for case in data["cases"]
        }

    def _match_case_id(self, filename: str) -> str:
        """Dosya adından senaryo seçer.

        Örn. 'blurry_car.jpg' -> blurry_photo, 'IMG_bmw_logo.png' -> logo_only_model_unclear.
        """
        name = filename.lower()
        keywords: list[tuple[tuple[str, ...], str]] = [
            # Sıra önemli: "nologo" içinde "logo" da geçtiği için önce o kontrol edilir.
            (("nologo", "no_logo", "rear", "arka"), "no_logo_visible"),
            (("logo",), "logo_only_model_unclear"),
            (("blurry", "bulanik"), "blurry_photo"),
            (("night", "gece", "dark"), "night_photo"),
            (("shoe", "ayakkabi", "notcar"), "not_a_vehicle"),
            (("parking", "otopark", "multiple"), "multiple_vehicles"),
            (("corolla", "toyota"), "clear_toyota_corolla"),
            (("bmw",), "clear_bmw_sedan"),
        ]
        for tokens, case_id in keywords:
            if any(token in name for token in tokens):
                return case_id
        return self.DEFAULT_CASE_ID

    def _match_product_case_id(self, filename: str) -> str:
        name = filename.lower()
        keywords: list[tuple[tuple[str, ...], str]] = [
            # Yerli marka: küresel logosu yok, model tanıyamıyor. Canlı kayıttaki
            # gerilemenin senaryosu (bkz. contracts/test-cases/product_cases.json).
            (("yerli", "boa", "local"), "local_brand_sneaker"),
            (("nologo", "generic", "jenerik"), "no_brand_visible"),
            (("logo",), "brand_clear_model_unclear"),
            (("blurry", "bulanik"), "blurry_product"),
            (("bag", "canta", "çanta"), "price_unknown"),
            (("watch", "saat", "luxury"), "expensive_watch"),
            (("landscape", "manzara", "notproduct"), "not_a_product"),
            (("adidas", "samba"), "clear_adidas_sneaker"),
            (("nike", "sneaker", "ayakkabi", "shoe"), "clear_nike_sneaker"),
        ]
        for tokens, case_id in keywords:
            if any(token in name for token in tokens):
                return case_id
        return self.DEFAULT_PRODUCT_CASE_ID

    @staticmethod
    def _record(step: str, prompt_path: Path, filename: str, case_id: str) -> None:
        """İzleyiciye "çağrı yapılmadı" kaydı düşer.

        Sistem prompt'u yine de taşınır: gerçek sağlayıcıya geçildiğinde modele
        TAM olarak bu metin gidecek, panelde şimdiden görünsün. Ham yanıt yerine
        hangi hazır senaryonun seçildiği yazılır — mock'un "yanıtı" odur.
        """
        trace.record(
            PromptCall(
                step=step,
                label=STEP_LABELS[step],
                provider="mock",
                sent=False,
                systemPrompt=_safe_prompt(prompt_path),
                userPrompt=MOCK_USER_PROMPT,
                response=f"(hazır senaryo: {case_id})",
                note=f"Sağlayıcı 'mock': '{filename}' dosya adından senaryo seçildi, "
                "dış çağrı yok.",
            )
        )

    def analyze_vehicle(self, image_bytes: bytes, filename: str) -> VehicleAnalysis:
        case_id = self._match_case_id(filename)
        logger.info("MockVLM araç: '%s' -> senaryo '%s'", filename, case_id)
        self._record("vehicle_analysis", PROMPT_PATH, filename, case_id)
        return self._cases[case_id].model_copy(deep=True)

    def _match_restaurant_case_id(self, filename: str) -> str:
        name = filename.lower()
        keywords: list[tuple[tuple[str, ...], str]] = [
            (("kahvalti", "kahvaltı", "breakfast"), "district_unknown"),
            (("yakin", "closeup", "tabak"), "people_unknown"),
            (("fine", "bogaz", "boğaz", "luxe"), "fine_dining"),
            (("sokak", "street", "bufe", "büfe"), "street_food"),
            (("ofis", "office", "notvenue"), "not_a_venue"),
            (("restoran", "restaurant", "kadikoy", "kadıköy"), "clear_kadikoy_restaurant"),
        ]
        for tokens, case_id in keywords:
            if any(token in name for token in tokens):
                return case_id
        return self.DEFAULT_RESTAURANT_CASE_ID

    def analyze_product(self, image_bytes: bytes, filename: str) -> ProductAnalysis:
        case_id = self._match_product_case_id(filename)
        logger.info("MockVLM ürün: '%s' -> senaryo '%s'", filename, case_id)
        self._record("product_analysis", PRODUCT_PROMPT_PATH, filename, case_id)
        return self._product_cases[case_id].model_copy(deep=True)

    def analyze_restaurant(self, image_bytes: bytes, filename: str) -> RestaurantAnalysis:
        case_id = self._match_restaurant_case_id(filename)
        logger.info("MockVLM restoran: '%s' -> senaryo '%s'", filename, case_id)
        self._record("restaurant_analysis", RESTAURANT_PROMPT_PATH, filename, case_id)
        return self._restaurant_cases[case_id].model_copy(deep=True)

    def _match_scene_case_id(self, filename: str) -> str:
        """Dosya adından sahne senaryosu seçer.

        Eşleşme tablosu ve sırası `scene_cases.json` içinde: önce "kadrajda iki konu
        var" ve "hiçbiri", sonra tek tek senaryolar. 'blurry_car' bulanık ama yine de
        araç — senaryo sorusu sorulmaz, marka sorusu araç uzmanının işidir.
        """
        name = filename.lower()
        for tokens, case_id in self._scene_match:
            if any(token in name for token in tokens):
                return case_id
        return self._scene_default

    def triage(self, image_bytes: bytes, filename: str) -> SceneTriage:
        case_id = self._match_scene_case_id(filename)
        logger.info("MockVLM sahne: '%s' -> senaryo '%s'", filename, case_id)
        self._record("scene_triage", SCENE_PROMPT_PATH, filename, case_id)
        return self._scene_cases[case_id].model_copy(deep=True)


#: Gerçek istemcilerin görselle birlikte gönderdiği kullanıcı satırı. Üç istemci
#: de bunu kullanır; izleyicide görünen satır ağa gidenin AYNISI olsun diye tek
#: yerde duruyor.
VLM_USER_PROMPT = "Bu fotoğrafı analiz et ve sadece JSON döndür."

#: Mock istemcinin izleyiciye yazdığı hâl: dış çağrı yok ama gerçek sağlayıcıda
#: bu satırın yanında bir de görsel gideceği belli olsun.
MOCK_USER_PROMPT = f"{VLM_USER_PROMPT} [görsel eklendi]"


def _safe_prompt(path: Path) -> str | None:
    """İzleyici için prompt okur; okunamazsa akışı düşürmez.

    Mock istemci prompt dosyalarına muhtaç değil — dosya bozuksa panelde istem
    görünmez ama demo çalışmaya devam eder.
    """
    try:
        return _load_system_prompt(path)
    except (OSError, RuntimeError) as exc:
        logger.debug("İzleyici prompt'u okunamadı (%s): %s", path.name, exc)
        return None


def _load_system_prompt(path: Path) -> str:
    """Prompt dokümanındaki ilk ```text bloğunu okur — prompt tek yerde yaşasın.

    Kapanış işareti satır başında aranır; aksi halde prompt metninin içinde geçen
    bir kod bloğu işareti sistem prompt'unu ortadan keser ve modele eksik talimat
    gider.
    """
    text = path.read_text(encoding="utf-8")
    _, _, after = text.partition("```text\n")
    if not after:
        raise RuntimeError(f"{path.name} içinde 'text' kod bloğu bulunamadı.")

    prompt, fence, _ = after.partition("\n```")
    if not fence:
        raise RuntimeError(f"{path.name} içindeki 'text' bloğu kapatılmamış.")
    return prompt.strip()


#: Türkçe ay adları — `locale` kurulumuna bağlı kalmamak için elle.
_AYLAR = (
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
)


def bugun() -> str:
    """Bugünün tarihi, "21 Ağustos 2026" biçiminde."""
    t = date.today()
    return f"{t.day} {_AYLAR[t.month - 1]} {t.year}"


def resolve_prompt(prompt: str) -> str:
    """Prompt'taki `{{TARIH}}` yer tutucusunu bugünün tarihiyle değiştirir.

    ÇAĞRI ANINDA yapılır, yükleme anında değil: istemci nesnesi süreç boyunca
    yaşıyor ve tarih yükleme anında gömülseydi uzun süre ayakta kalan sunucuda
    eskirdi.

    `.format()` kullanılamaz — prompt metni şema örneği olarak süslü parantez
    içeriyor ve `.format()` onları yer tutucu sanıp patlıyor.
    """
    if "{{TARIH}}" not in prompt:
        return prompt
    return prompt.replace("{{TARIH}}", bugun())


def _guided_schema(path: Path) -> dict:
    """Yapılandırılmış çıktı için sadeleştirilmiş şema.

    vLLM'in guided decoding motoru (outlines / xgrammar) `allOf` + `if/then`
    yapılarını desteklemez; bu kurallar zaten pydantic tarafında doğrulanıyor.
    Burada yalnızca alanlar, tipler ve enum'lar bırakılır.
    """
    schema = json.loads(path.read_text(encoding="utf-8"))
    for key in ("$schema", "$id", "allOf", "title", "description"):
        schema.pop(key, None)
    return schema


class RealVLMClient:
    """On-prem VLM istemcisi — vLLM'in OpenAI uyumlu API'si.

    Beklenen uç nokta: ``POST {VLM_BASE_URL}/v1/chat/completions``
    (vLLM `--served-model-name` ile ayağa kalktığında varsayılan olarak sunar).

    Ham yanıta asla güvenilmez: `parse_vlm_output` / `parse_product_output` ile
    çözülür, bozuk çıktıda marka/fiyat uydurmak yerine soru soran fallback döner.
    """

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        if not settings.vlm_base_url:
            raise VLMError("VLM_BASE_URL tanımlı değil.")

        self._settings = settings
        self.vehicle_prompt = _load_system_prompt(PROMPT_PATH)
        self.product_prompt = _load_system_prompt(PRODUCT_PROMPT_PATH)
        self.vehicle_schema = _guided_schema(SCHEMA_PATH)
        self.product_schema = _guided_schema(PRODUCT_SCHEMA_PATH)
        self.restaurant_prompt = _load_system_prompt(RESTAURANT_PROMPT_PATH)
        self.restaurant_schema = _guided_schema(RESTAURANT_SCHEMA_PATH)
        self.scene_prompt = _load_system_prompt(SCENE_PROMPT_PATH)
        self.scene_schema = _guided_schema(SCENE_SCHEMA_PATH)

        headers = {"Content-Type": "application/json"}
        if settings.vlm_api_key:
            headers["Authorization"] = f"Bearer {settings.vlm_api_key}"

        self._client = client or httpx.Client(
            base_url=settings.vlm_base_url.rstrip("/"),
            timeout=settings.vlm_timeout_seconds,
            headers=headers,
        )

    def _build_payload(self, system_prompt: str, image_bytes: bytes, schema: dict) -> dict:
        data, mime = prepare_image(image_bytes, max_edge=self._settings.vlm_max_image_edge)
        b64 = base64.b64encode(data).decode("ascii")

        payload: dict = {
            "model": self._settings.vlm_model,
            "temperature": self._settings.vlm_temperature,
            "max_tokens": self._settings.vlm_max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": VLM_USER_PROMPT},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                },
            ],
        }

        mode = self._settings.vlm_structured_output
        if mode == "guided_json":
            payload["guided_json"] = schema
        elif mode == "json_object":
            payload["response_format"] = {"type": "json_object"}

        return payload

    def _chat(self, step: str, system_prompt: str, image_bytes: bytes, schema: dict) -> str:
        # Tarih çıpası çağrı anında çözülür (bkz. resolve_prompt).
        system_prompt = resolve_prompt(system_prompt)
        payload = self._build_payload(system_prompt, image_bytes, schema)

        with trace.call(
            step_name=step,
            label=STEP_LABELS[step],
            provider="vllm",
            model=self._settings.vlm_model,
            system_prompt=system_prompt,
            user_prompt=VLM_USER_PROMPT,
            # Gövde zaten kuruldu; izleyici görsel base64'ünü gizleyip saklar.
            payload=payload,
        ) as kayit:
            ham = self._post(payload)
            kayit.response = ham
            return ham

    def _post(self, payload: dict) -> str:
        try:
            response = self._client.post("/v1/chat/completions", json=payload)
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            raise VLMError(
                f"Görsel analiz servisi {self._settings.vlm_timeout_seconds:.0f} saniyede yanıt vermedi."
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise VLMError(
                f"Görsel analiz servisi {exc.response.status_code} döndü."
            ) from exc
        except httpx.HTTPError as exc:
            raise VLMError(f"Görsel analiz servisine ulaşılamadı: {exc}") from exc

        try:
            secim = body["choices"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise VLMError("Görsel analiz servisi beklenmedik bir yanıt döndürdü.") from exc

        # Kesilmiş yanıt bozuk JSON demek; fallback'e düşüp hatayı gizlemesin.
        if secim.get("finish_reason") == "length":
            raise VLMError(
                "Model yanıtı token sınırına takıldı; VLM_MAX_TOKENS değerini artırın "
                f"(şu an {self._settings.vlm_max_tokens})."
            )

        try:
            return secim["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise VLMError("Görsel analiz servisi beklenmedik bir yanıt döndürdü.") from exc

    def analyze_vehicle(self, image_bytes: bytes, filename: str) -> VehicleAnalysis:
        raw = self._chat("vehicle_analysis", self.vehicle_prompt, image_bytes, self.vehicle_schema)
        return parse_vlm_output(raw)

    def analyze_product(self, image_bytes: bytes, filename: str) -> ProductAnalysis:
        raw = self._chat("product_analysis", self.product_prompt, image_bytes, self.product_schema)
        return parse_product_output(raw)

    def analyze_restaurant(self, image_bytes: bytes, filename: str) -> RestaurantAnalysis:
        raw = self._chat(
            "restaurant_analysis", self.restaurant_prompt, image_bytes, self.restaurant_schema
        )
        return parse_restaurant_output(raw)

    def triage(self, image_bytes: bytes, filename: str) -> SceneTriage:
        raw = self._chat("scene_triage", self.scene_prompt, image_bytes, self.scene_schema)
        return parse_scene_output(raw)


_client: VLMClient | None = None


def _create_client(settings: Settings) -> VLMClient:
    if settings.vlm_provider == "gemini":
        # Döngüsel import olmasın diye burada: gemini_client bu modülden okuyor.
        from app.services.gemini_client import GeminiVLMClient

        logger.warning(
            "Gemini sağlayıcısı etkin — görseller banka dışına gönderiliyor. "
            "Yalnızca demo fotoğraflarıyla kullanın."
        )
        return GeminiVLMClient(settings)

    if settings.vlm_provider == "vllm":
        return RealVLMClient(settings)

    return MockVLMClient()


def build_vlm_client(settings: Settings) -> VLMClient:
    """İstemciyi tek sefer kurar (httpx bağlantı havuzu her istekte yeniden açılmasın)."""
    global _client
    if _client is None:
        _client = _create_client(settings)
    return _client


def reset_vlm_client() -> None:
    """Testler ve yapılandırma değişikliği için."""
    global _client
    _client = None
