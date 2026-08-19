"""Gerçek VLM istemcisi testleri.

Ağ yok: httpx.MockTransport ile vLLM'in OpenAI uyumlu yanıtları taklit edilir.
Endpoint geldiğinde bu testler değişmeden çalışmaya devam etmeli.
"""

import json

import httpx
import pytest

from app.config import Settings
from app.services.vlm_client import (
    FALLBACK_ANALYSIS,
    FALLBACK_PRODUCT_ANALYSIS,
    RealVLMClient,
    VLMError,
)

IMAGE = open("tests/fixtures/bmw_3series.png", "rb").read()

VEHICLE_JSON = {
    "brand": "BMW",
    "model": "3 Series",
    "vehicleCategory": "sedan",
    "confidence": "high",
    "needsClarification": False,
    "clarificationField": None,
    "clarificationQuestion": None,
}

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
    return Settings(
        vlm_provider="vllm",
        vlm_base_url="http://vllm.local:8000",
        vlm_model="qwen2.5-vl-7b-instruct",
        **overrides,
    )


def client_returning(content: str, *, captured: list | None = None) -> RealVLMClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if captured is not None:
            captured.append(json.loads(request.content))
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}]}
        )

    return RealVLMClient(
        settings(),
        client=httpx.Client(
            base_url="http://vllm.local:8000",
            transport=httpx.MockTransport(handler),
        ),
    )


# --- Mutlu yol ---------------------------------------------------------


def test_vehicle_analysis_is_parsed():
    client = client_returning(json.dumps(VEHICLE_JSON))
    result = client.analyze_vehicle(IMAGE, "bmw.png")

    assert (result.brand, result.model) == ("BMW", "3 Series")


def test_product_analysis_is_parsed():
    client = client_returning(json.dumps(PRODUCT_JSON))
    result = client.analyze_product(IMAGE, "nike.png")

    assert result.brand == "Nike"
    assert result.estimatedPriceMax == 5200


# --- İstek gövdesi -----------------------------------------------------


def test_request_targets_the_openai_compatible_endpoint():
    istekler: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        istekler.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    RealVLMClient(
        settings(),
        client=httpx.Client(
            base_url="http://vllm.local:8000", transport=httpx.MockTransport(handler)
        ),
    ).analyze_vehicle(IMAGE, "bmw.png")

    assert istekler[0].url.path == "/v1/chat/completions"


def test_image_is_sent_downscaled_as_a_data_uri():
    gonderilen: list = []
    client_returning(json.dumps(VEHICLE_JSON), captured=gonderilen).analyze_vehicle(
        IMAGE, "bmw.png"
    )

    icerik = gonderilen[0]["messages"][1]["content"]
    url = next(p["image_url"]["url"] for p in icerik if p["type"] == "image_url")
    assert url.startswith("data:image/jpeg;base64,")


def test_system_prompt_comes_from_the_contract_document():
    gonderilen: list = []
    client_returning(json.dumps(VEHICLE_JSON), captured=gonderilen).analyze_vehicle(
        IMAGE, "bmw.png"
    )

    system = gonderilen[0]["messages"][0]["content"]
    assert "SADECE geçerli bir JSON" in system
    assert "CLARIFICATION KURALLARI" in system


def test_guided_json_carries_the_contract_schema():
    gonderilen: list = []
    client_returning(json.dumps(PRODUCT_JSON), captured=gonderilen).analyze_product(
        IMAGE, "nike.png"
    )

    schema = gonderilen[0]["guided_json"]
    assert "estimatedPriceMin" in schema["properties"]
    # guided decoding motoru if/then desteklemez
    assert "allOf" not in schema


def test_structured_output_mode_can_be_switched():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert "guided_json" not in body
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(VEHICLE_JSON)}}]}
        )

    RealVLMClient(
        settings(vlm_structured_output="json_object"),
        client=httpx.Client(
            base_url="http://vllm.local:8000", transport=httpx.MockTransport(handler)
        ),
    ).analyze_vehicle(IMAGE, "bmw.png")


def test_api_key_becomes_a_bearer_header():
    client = RealVLMClient(settings(vlm_api_key="gizli-anahtar"))
    assert client._client.headers["Authorization"] == "Bearer gizli-anahtar"


# --- Bozuk model çıktısı: fallback, hata değil -------------------------


def test_prose_wrapped_json_is_still_parsed():
    raw = f"Tabii! İşte sonuç:\n```json\n{json.dumps(VEHICLE_JSON)}\n```"
    assert client_returning(raw).analyze_vehicle(IMAGE, "bmw.png").brand == "BMW"


def test_garbage_output_falls_back_instead_of_hallucinating():
    assert client_returning("bilemedim abi").analyze_vehicle(IMAGE, "x.png") == FALLBACK_ANALYSIS


def test_garbage_product_output_invents_no_price():
    result = client_returning("valla bilmem").analyze_product(IMAGE, "x.png")
    assert result == FALLBACK_PRODUCT_ANALYSIS
    assert result.estimatedPriceMin is None


# --- Ağ / servis hataları: VLMError -------------------------------------


def _client_with(handler) -> RealVLMClient:
    return RealVLMClient(
        settings(),
        client=httpx.Client(
            base_url="http://vllm.local:8000", transport=httpx.MockTransport(handler)
        ),
    )


def test_server_error_raises_vlm_error():
    client = _client_with(lambda request: httpx.Response(503, text="unavailable"))

    with pytest.raises(VLMError, match="503"):
        client.analyze_vehicle(IMAGE, "bmw.png")


def test_timeout_raises_vlm_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("çok yavaş", request=request)

    with pytest.raises(VLMError, match="yanıt vermedi"):
        _client_with(handler).analyze_vehicle(IMAGE, "bmw.png")


def test_connection_error_raises_vlm_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("bağlanılamadı", request=request)

    with pytest.raises(VLMError, match="ulaşılamadı"):
        _client_with(handler).analyze_vehicle(IMAGE, "bmw.png")


def test_unexpected_response_shape_raises_vlm_error():
    client = _client_with(lambda request: httpx.Response(200, json={"beklenmedik": True}))

    with pytest.raises(VLMError, match="beklenmedik"):
        client.analyze_vehicle(IMAGE, "bmw.png")


def test_missing_base_url_is_rejected_early():
    with pytest.raises(VLMError, match="VLM_BASE_URL"):
        RealVLMClient(Settings(vlm_provider="vllm", vlm_base_url=""))


# --- Endpoint çöktüğünde kullanıcıya ne dönüyor -------------------------


def test_router_returns_502_when_the_model_service_is_down(monkeypatch):
    """Ağ hatası 500 değil 502 olmalı ve kullanıcıya anlaşılır mesaj dönmeli."""
    import io

    from fastapi.testclient import TestClient

    from app.main import app
    from app.services import vlm_client as module

    class ArizaliClient:
        def analyze_vehicle(self, image_bytes, filename):
            raise VLMError("Görsel analiz servisine ulaşılamadı.")

        def analyze_product(self, image_bytes, filename):
            raise VLMError("Görsel analiz servisine ulaşılamadı.")

    monkeypatch.setattr(module, "_client", ArizaliClient())

    resp = TestClient(app).post(
        "/api/v1/product/analyze",
        files={"image": ("nike.png", io.BytesIO(IMAGE), "image/png")},
    )

    assert resp.status_code == 502
    assert "tekrar dener misin" in resp.json()["detail"]


def test_truncated_response_names_the_token_limit():
    """OpenAI uyumlu tarafta kesilme finish_reason='length' ile gelir."""
    client = _client_with(
        lambda request: httpx.Response(200, json={"choices": [{
            "finish_reason": "length",
            "message": {"content": '{"brand": "BMW", "mod'},
        }]})
    )

    with pytest.raises(VLMError, match="VLM_MAX_TOKENS"):
        client.analyze_vehicle(IMAGE, "bmw.png")
