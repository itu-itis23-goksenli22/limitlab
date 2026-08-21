"""Gemini sağlayıcısı — bankanın on-prem VLM'i gelene kadar geçici gerçek model.

DİKKAT: Bu istemci görselleri **banka dışına**, Google'ın API'sine gönderir.
Yalnızca demo/geliştirme fotoğraflarıyla kullanılmalıdır; gerçek müşteri verisi
gönderilmemelidir. Hedef mimari `RealVLMClient` (on-prem vLLM) olmaya devam ediyor;
bu dosya kontratın gerçek bir modelle çalıştığını göstermek için var.

Kontrat aynı: `analyze_vehicle` / `analyze_product` yine `VehicleAnalysis` ve
`ProductAnalysis` döner, dolayısıyla orchestrator, karar motoru ve arayüz bu
değişiklikten etkilenmez.
"""

from __future__ import annotations

import base64
import json
import logging

import httpx

from app.config import Settings
from app.models.product import ProductAnalysis
from app.models.restaurant import RestaurantAnalysis
from app.models.scene import SceneTriage
from app.models.vehicle import VehicleAnalysis
from app.services import trace
from app.services.image import prepare_image
from app.services.vlm_client import (
    VLM_USER_PROMPT,
    STEP_LABELS,
    PRODUCT_PROMPT_PATH,
    PRODUCT_SCHEMA_PATH,
    PROMPT_PATH,
    RESTAURANT_PROMPT_PATH,
    RESTAURANT_SCHEMA_PATH,
    SCENE_PROMPT_PATH,
    SCENE_SCHEMA_PATH,
    SCHEMA_PATH,
    VLMError,
    _load_system_prompt,
    _guided_schema,
    parse_product_output,
    parse_restaurant_output,
    parse_scene_output,
    parse_vlm_output,
    resolve_prompt,
)

logger = logging.getLogger(__name__)

_TYPE_MAP = {
    "string": "STRING",
    "number": "NUMBER",
    "integer": "INTEGER",
    "boolean": "BOOLEAN",
    "array": "ARRAY",
    "object": "OBJECT",
}


def to_gemini_schema(schema: dict) -> dict:
    """JSON Schema'yı Gemini'nin `responseSchema` biçimine çevirir.

    Gemini OpenAPI alt kümesi kullanır: tipler büyük harf, `["string", "null"]`
    yerine `nullable: true`, enum içindeki null ayrı ele alınır. `minimum`,
    `maxItems` gibi kısıtlar desteklenmediği için düşürülür — bunlar zaten
    pydantic tarafında doğrulanıyor.
    """
    tipler = schema.get("type", "string")
    if isinstance(tipler, list):
        nullable = "null" in tipler
        gercek = next((t for t in tipler if t != "null"), "string")
    else:
        nullable, gercek = False, tipler

    if gercek not in _TYPE_MAP:
        # Ham KeyError'da yalnızca tip adı görünüyordu; kontrata desteklenmeyen
        # bir tip girdiğinde hangi şemanın bozuk olduğunu söylemek daha yararlı.
        raise VLMError(
            f"Şema Gemini biçimine çevrilemedi: '{gercek}' tipi desteklenmiyor "
            f"(alan açıklaması: {schema.get('description', 'yok')})."
        )

    node: dict = {"type": _TYPE_MAP[gercek]}
    if nullable:
        node["nullable"] = True
    if aciklama := schema.get("description"):
        node["description"] = aciklama

    if enum := schema.get("enum"):
        degerler = [e for e in enum if e is not None]
        node["type"] = "STRING"
        node["enum"] = [str(v) for v in degerler]
        if len(degerler) != len(enum):
            node["nullable"] = True

    if gercek == "object":
        ozellikler = schema.get("properties", {})
        node["properties"] = {k: to_gemini_schema(v) for k, v in ozellikler.items()}
        node["propertyOrdering"] = list(ozellikler)
        if gerekli := schema.get("required"):
            node["required"] = gerekli

    if gercek == "array":
        node["items"] = to_gemini_schema(schema.get("items", {"type": "string"}))

    return node


class GeminiVLMClient:
    """Google Gemini `generateContent` istemcisi.

    Yapılandırılmış çıktı `responseSchema` ile zorlanır: model kontrat dışına
    çıkamaz. Yine de ham yanıta güvenilmez — `parse_*_output` ile çözülür.
    """

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        if not settings.gemini_api_key:
            raise VLMError("GEMINI_API_KEY tanımlı değil.")

        self._settings = settings
        self.vehicle_prompt = _load_system_prompt(PROMPT_PATH)
        self.product_prompt = _load_system_prompt(PRODUCT_PROMPT_PATH)
        self.vehicle_schema = to_gemini_schema(_guided_schema(SCHEMA_PATH))
        self.product_schema = to_gemini_schema(_guided_schema(PRODUCT_SCHEMA_PATH))
        self.restaurant_prompt = _load_system_prompt(RESTAURANT_PROMPT_PATH)
        self.restaurant_schema = to_gemini_schema(_guided_schema(RESTAURANT_SCHEMA_PATH))
        self.scene_prompt = _load_system_prompt(SCENE_PROMPT_PATH)
        self.scene_schema = to_gemini_schema(_guided_schema(SCENE_SCHEMA_PATH))

        self._client = client or httpx.Client(
            base_url=settings.gemini_base_url.rstrip("/"),
            timeout=settings.vlm_timeout_seconds,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": settings.gemini_api_key,
            },
        )

    def _build_payload(self, system_prompt: str, image_bytes: bytes, schema: dict) -> dict:
        data, mime = prepare_image(image_bytes, max_edge=self._settings.vlm_max_image_edge)

        return {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": VLM_USER_PROMPT},
                        {
                            "inline_data": {
                                "mime_type": mime,
                                "data": base64.b64encode(data).decode("ascii"),
                            }
                        },
                    ],
                }
            ],
            "generationConfig": {
                "temperature": self._settings.vlm_temperature,
                "maxOutputTokens": self._settings.vlm_max_tokens,
                "responseMimeType": "application/json",
                "responseSchema": schema,
                # Düşünme token'ları maxOutputTokens'tan düşüyor; şema zaten çıktıyı
                # bağladığı için muhakemeye gerek yok ve bütçeyi yemesin.
                "thinkingConfig": {"thinkingBudget": self._settings.gemini_thinking_budget},
            },
        }

    def _generate(self, step: str, system_prompt: str, image_bytes: bytes, schema: dict) -> str:
        # Tarih çıpası çağrı anında çözülür (bkz. vlm_client.resolve_prompt).
        system_prompt = resolve_prompt(system_prompt)
        payload = self._build_payload(system_prompt, image_bytes, schema)

        with trace.call(
            step_name=step,
            label=STEP_LABELS[step],
            provider="gemini",
            model=self._settings.gemini_model,
            system_prompt=system_prompt,
            user_prompt=VLM_USER_PROMPT,
            payload=payload,
        ) as kayit:
            ham = self._post(payload)
            kayit.response = ham
            return ham

    def _post(self, payload: dict) -> str:
        yol = f"/v1beta/models/{self._settings.gemini_model}:generateContent"

        try:
            response = self._client.post(yol, json=payload)
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            raise VLMError(
                f"Görsel analiz servisi {self._settings.vlm_timeout_seconds:.0f} saniyede yanıt vermedi."
            ) from exc
        except httpx.HTTPStatusError as exc:
            detay = _hata_detayi(exc.response)
            raise VLMError(
                f"Görsel analiz servisi {exc.response.status_code} döndü: {detay}"
            ) from exc
        except httpx.HTTPError as exc:
            raise VLMError(f"Görsel analiz servisine ulaşılamadı: {exc}") from exc

        adaylar = body.get("candidates") or []
        if not adaylar:
            sebep = (body.get("promptFeedback") or {}).get("blockReason", "bilinmiyor")
            raise VLMError(f"Model yanıt üretmedi (sebep: {sebep}).")

        aday = adaylar[0]
        bitis = aday.get("finishReason", "bilinmiyor")
        parcalar = (aday.get("content") or {}).get("parts") or []
        metin = "".join(p.get("text", "") for p in parcalar).strip()

        dusunme = body.get("usageMetadata", {}).get("thoughtsTokenCount")

        # Kesilmiş yanıt geçersiz JSON üretir ve fallback'e düşerdi; bu da
        # yapılandırma hatasını "model anlamadı" gibi gösterirdi. Önce bu bakılır:
        # "boş yanıt"tan daha spesifik ve eyleme dönük bir teşhis.
        if bitis == "MAX_TOKENS":
            ek = f" Düşünmeye {dusunme} token gitti." if dusunme else ""
            raise VLMError(
                "Görsel analiz yanıtı token sınırına takıldı. VLM_MAX_TOKENS'ı artırın "
                f"(şu an {self._settings.vlm_max_tokens}) ya da GEMINI_THINKING_BUDGET=0 "
                f"yapın — düşünme token'ları da bu bütçeden düşüyor.{ek}"
            )

        if not metin:
            ek = f", düşünmeye {dusunme} token gitti" if dusunme else ""
            raise VLMError(
                f"Görsel analiz servisi boş yanıt döndürdü (finishReason: {bitis}{ek})."
            )
        return metin

    def analyze_vehicle(self, image_bytes: bytes, filename: str) -> VehicleAnalysis:
        return parse_vlm_output(
            self._generate(
                "vehicle_analysis", self.vehicle_prompt, image_bytes, self.vehicle_schema
            )
        )

    def analyze_product(self, image_bytes: bytes, filename: str) -> ProductAnalysis:
        return parse_product_output(
            self._generate(
                "product_analysis", self.product_prompt, image_bytes, self.product_schema
            )
        )

    def analyze_restaurant(self, image_bytes: bytes, filename: str) -> RestaurantAnalysis:
        return parse_restaurant_output(
            self._generate(
                "restaurant_analysis", self.restaurant_prompt, image_bytes, self.restaurant_schema
            )
        )

    def triage(self, image_bytes: bytes, filename: str) -> SceneTriage:
        return parse_scene_output(
            self._generate("scene_triage", self.scene_prompt, image_bytes, self.scene_schema)
        )


def _hata_detayi(response: httpx.Response) -> str:
    try:
        return json.loads(response.text)["error"]["message"][:160]
    except (ValueError, KeyError, TypeError):
        return response.text[:160]
