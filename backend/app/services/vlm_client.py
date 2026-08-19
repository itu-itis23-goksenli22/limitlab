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
from pathlib import Path
from typing import Protocol

import httpx

from app.config import Settings
from app.models.product import ProductAnalysis, ProductClarificationField
from app.models.vehicle import ClarificationField, Confidence, VehicleAnalysis
from app.services.image import prepare_image

logger = logging.getLogger(__name__)


class VLMError(RuntimeError):
    """Model servisine ulaşılamadı veya beklenmedik yanıt döndü.

    Bozuk JSON'dan farklıdır: o durumda fallback analiz döner, burada istek başarısızdır.
    """

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts"
TEST_CASES_PATH = CONTRACTS_DIR / "test-cases" / "vehicle_cases.json"
PRODUCT_TEST_CASES_PATH = CONTRACTS_DIR / "test-cases" / "product_cases.json"
PROMPT_PATH = CONTRACTS_DIR / "prompts" / "vehicle_analysis_v1.md"
PRODUCT_PROMPT_PATH = CONTRACTS_DIR / "prompts" / "product_analysis_v1.md"
SCHEMA_PATH = CONTRACTS_DIR / "vehicle-analysis.schema.json"
PRODUCT_SCHEMA_PATH = CONTRACTS_DIR / "product-analysis.schema.json"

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


class VLMClient(Protocol):
    """Orchestrator'ın gördüğü arayüz."""

    def analyze_vehicle(self, image_bytes: bytes, filename: str) -> VehicleAnalysis: ...

    def analyze_product(self, image_bytes: bytes, filename: str) -> ProductAnalysis: ...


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

    def __init__(
        self,
        cases_path: Path = TEST_CASES_PATH,
        product_cases_path: Path = PRODUCT_TEST_CASES_PATH,
    ) -> None:
        self._cases = self._load_cases(cases_path, VehicleAnalysis)
        self._product_cases = self._load_cases(product_cases_path, ProductAnalysis)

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

    def analyze_vehicle(self, image_bytes: bytes, filename: str) -> VehicleAnalysis:
        case_id = self._match_case_id(filename)
        logger.info("MockVLM araç: '%s' -> senaryo '%s'", filename, case_id)
        return self._cases[case_id].model_copy(deep=True)

    def analyze_product(self, image_bytes: bytes, filename: str) -> ProductAnalysis:
        case_id = self._match_product_case_id(filename)
        logger.info("MockVLM ürün: '%s' -> senaryo '%s'", filename, case_id)
        return self._product_cases[case_id].model_copy(deep=True)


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
                        {"type": "text", "text": "Bu fotoğrafı analiz et ve sadece JSON döndür."},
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

    def _chat(self, system_prompt: str, image_bytes: bytes, schema: dict) -> str:
        payload = self._build_payload(system_prompt, image_bytes, schema)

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
            return body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise VLMError("Görsel analiz servisi beklenmedik bir yanıt döndürdü.") from exc

    def analyze_vehicle(self, image_bytes: bytes, filename: str) -> VehicleAnalysis:
        raw = self._chat(self.vehicle_prompt, image_bytes, self.vehicle_schema)
        return parse_vlm_output(raw)

    def analyze_product(self, image_bytes: bytes, filename: str) -> ProductAnalysis:
        raw = self._chat(self.product_prompt, image_bytes, self.product_schema)
        return parse_product_output(raw)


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
