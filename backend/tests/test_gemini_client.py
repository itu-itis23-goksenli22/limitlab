"""Gemini sağlayıcısı testleri — ağsız (httpx.MockTransport)."""

import json

import httpx
import pytest

from app.config import Settings
from app.services.gemini_client import GeminiVLMClient, to_gemini_schema
from app.services.vlm_client import (
    FALLBACK_PRODUCT_ANALYSIS,
    PRODUCT_SCHEMA_PATH,
    SCHEMA_PATH,
    VLMError,
    _guided_schema,
)

IMAGE = open("tests/fixtures/nike_air_force.png", "rb").read()

PRODUCT_JSON = {
    "category": "sneaker",
    "brand": "Nike",
    "productName": "Air Force 1",
    "attributes": ["beyaz"],
    "estimatedPriceMin": 4000,
    "estimatedPriceMax": 5200,
    "confidence": "high",
    "needsClarification": False,
    "clarificationField": None,
    "clarificationQuestion": None,
}


def settings(**overrides) -> Settings:
    return Settings(vlm_provider="gemini", gemini_api_key="test-anahtar", **overrides)


def client_returning(text: str, *, captured: list | None = None) -> GeminiVLMClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if captured is not None:
            captured.append({"body": json.loads(request.content), "request": request})
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]}
        )

    return GeminiVLMClient(
        settings(),
        client=httpx.Client(
            base_url="https://generativelanguage.googleapis.com",
            transport=httpx.MockTransport(handler),
        ),
    )


# --- Şema dönüşümü -----------------------------------------------------


def test_nullable_string_becomes_nullable_not_a_type_list():
    node = to_gemini_schema({"type": ["string", "null"]})
    assert node == {"type": "STRING", "nullable": True}


def test_enum_containing_null_becomes_nullable_enum():
    node = to_gemini_schema({"type": ["string", "null"], "enum": ["brand", "price", None]})
    assert node["enum"] == ["brand", "price"]
    assert node["nullable"] is True


def test_array_items_are_converted():
    node = to_gemini_schema({"type": "array", "items": {"type": "string"}})
    assert node == {"type": "ARRAY", "items": {"type": "STRING"}}


def test_unsupported_constraints_are_dropped():
    node = to_gemini_schema({"type": "number", "minimum": 0})
    assert "minimum" not in node


def test_contract_schemas_convert_cleanly():
    for path in (SCHEMA_PATH, PRODUCT_SCHEMA_PATH):
        node = to_gemini_schema(_guided_schema(path))
        assert node["type"] == "OBJECT"
        assert node["required"]
        # Gemini tip birleşimlerini kabul etmez
        assert all(
            isinstance(alan["type"], str) for alan in node["properties"].values()
        ), path.name


# --- İstek gövdesi -----------------------------------------------------


def test_request_targets_generate_content_with_the_configured_model():
    kayit: list = []
    client_returning(json.dumps(PRODUCT_JSON), captured=kayit).analyze_product(IMAGE, "x.png")

    assert kayit[0]["request"].url.path == "/v1beta/models/gemini-flash-latest:generateContent"


def test_api_key_is_sent_as_a_google_header():
    client = GeminiVLMClient(settings())
    assert client._client.headers["x-goog-api-key"] == "test-anahtar"


def test_image_is_sent_inline_and_downscaled():
    kayit: list = []
    client_returning(json.dumps(PRODUCT_JSON), captured=kayit).analyze_product(IMAGE, "x.png")

    parcalar = kayit[0]["body"]["contents"][0]["parts"]
    inline = next(p["inline_data"] for p in parcalar if "inline_data" in p)
    assert inline["mime_type"] == "image/jpeg"
    assert inline["data"]


def test_system_prompt_comes_from_the_contract_document():
    kayit: list = []
    client_returning(json.dumps(PRODUCT_JSON), captured=kayit).analyze_product(IMAGE, "x.png")

    system = kayit[0]["body"]["systemInstruction"]["parts"][0]["text"]
    assert "SADECE geçerli bir JSON" in system
    assert "CLARIFICATION KURALLARI" in system


def test_response_schema_enforces_the_contract():
    kayit: list = []
    client_returning(json.dumps(PRODUCT_JSON), captured=kayit).analyze_product(IMAGE, "x.png")

    cfg = kayit[0]["body"]["generationConfig"]
    assert cfg["responseMimeType"] == "application/json"
    assert "estimatedPriceMin" in cfg["responseSchema"]["properties"]


# --- Yanıt çözümleme ---------------------------------------------------


def test_product_analysis_is_parsed():
    result = client_returning(json.dumps(PRODUCT_JSON)).analyze_product(IMAGE, "x.png")
    assert (result.brand, result.productName) == ("Nike", "Air Force 1")


def test_garbage_output_falls_back_without_inventing_a_price():
    result = client_returning("bilemedim").analyze_product(IMAGE, "x.png")
    assert result == FALLBACK_PRODUCT_ANALYSIS
    assert result.estimatedPriceMin is None


# --- Hatalar -----------------------------------------------------------


def _client_with(handler) -> GeminiVLMClient:
    return GeminiVLMClient(
        settings(),
        client=httpx.Client(
            base_url="https://generativelanguage.googleapis.com",
            transport=httpx.MockTransport(handler),
        ),
    )


def test_api_error_message_is_surfaced():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "API key not valid"}})

    with pytest.raises(VLMError, match="API key not valid"):
        _client_with(handler).analyze_product(IMAGE, "x.png")


def test_blocked_prompt_raises_vlm_error():
    def handler(request):
        return httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})

    with pytest.raises(VLMError, match="SAFETY"):
        _client_with(handler).analyze_product(IMAGE, "x.png")


def test_truncated_response_names_the_token_limit():
    """Kesilen yanıt bozuk JSON üretir; fallback'e düşüp 'model anlamadı' gibi
    görünmesin — yapılandırma hatası olduğu söylensin."""
    def handler(request):
        return httpx.Response(200, json={"candidates": [{"finishReason": "MAX_TOKENS"}]})

    with pytest.raises(VLMError, match="VLM_MAX_TOKENS"):
        _client_with(handler).analyze_product(IMAGE, "x.png")


def test_truncated_response_with_partial_content_also_raises():
    """Gerçekte gözlenen durum: kısmi JSON + MAX_TOKENS birlikte geliyordu."""
    def handler(request):
        return httpx.Response(200, json={"candidates": [{
            "finishReason": "MAX_TOKENS",
            "content": {"parts": [{"text": '{"venueType": "restaurant", "venueName": "Huqqa", "'}]},
        }]})

    with pytest.raises(VLMError, match="token sınırına"):
        _client_with(handler).analyze_restaurant(IMAGE, "x.png")


def test_missing_api_key_is_rejected_early():
    with pytest.raises(VLMError, match="GEMINI_API_KEY"):
        GeminiVLMClient(Settings(vlm_provider="gemini", gemini_api_key=""))


# --- Düşünme bütçesi görsel tarafta da bütçeyi yiyebilir ----------------


def test_vision_disables_thinking_by_default():
    import json as _json

    import httpx as _httpx

    from app.config import Settings
    from app.services.gemini_client import GeminiVLMClient

    gonderilen = {}

    def handler(request: _httpx.Request) -> _httpx.Response:
        gonderilen.update(_json.loads(request.content))
        return _httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": '{"scene":"vehicle","summary":null,"candidates":'
                                    '[{"scene":"vehicle","label":"sedan"}],"confidence":"high",'
                                    '"needsClarification":false,"clarificationQuestion":null}'
                                }
                            ]
                        }
                    }
                ]
            },
        )

    client = GeminiVLMClient(
        Settings(vlm_provider="gemini", gemini_api_key="anahtar"),
        client=_httpx.Client(
            transport=_httpx.MockTransport(handler),
            base_url="https://generativelanguage.googleapis.com",
        ),
    )
    client.triage(b"fake", "araba.png")

    assert gonderilen["generationConfig"]["thinkingConfig"]["thinkingBudget"] == 0


def test_truncated_vision_response_says_why():
    import httpx as _httpx
    import pytest as _pytest

    from app.config import Settings
    from app.services.gemini_client import GeminiVLMClient
    from app.services.vlm_client import VLMError

    def handler(request: _httpx.Request) -> _httpx.Response:
        return _httpx.Response(
            200,
            json={
                "candidates": [{"finishReason": "MAX_TOKENS", "content": {"role": "model"}}],
                "usageMetadata": {"thoughtsTokenCount": 500},
            },
        )

    client = GeminiVLMClient(
        Settings(vlm_provider="gemini", gemini_api_key="anahtar"),
        client=_httpx.Client(
            transport=_httpx.MockTransport(handler),
            base_url="https://generativelanguage.googleapis.com",
        ),
    )

    with _pytest.raises(VLMError, match="MAX_TOKENS"):
        client.analyze_vehicle(b"fake", "araba.png")
