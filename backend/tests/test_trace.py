"""Tur izleyici — services/trace.py + routers/chat.py iliştirmesi.

İzleyici bir demo/geliştirme aracı; buradaki testlerin işi iki şeyi garanti
etmek: (1) doğru bilgiyi taşıyor, (2) ürün akışını hiçbir koşulda etkilemiyor.
"""

import base64
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app
from app.services import composer, trace, vlm_client
from app.services.composer import Brief, VLLMTextComposer
from app.services.vlm_client import RealVLMClient


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


FIXTURES = Path(__file__).parent / "fixtures"


def _photo() -> bytes:
    return (FIXTURES / "demo_kirmizi_araba.png").read_bytes()


# --- Yanıta iliştirme ---------------------------------------------------


def test_text_turn_carries_intent_and_steps(client: TestClient):
    res = client.post("/api/v1/chat", data={"message": "limitim ne kadar"})
    iz = res.json()["trace"]

    assert iz["intent"] == "limit_question"
    assert iz["userMessage"] == "limitim ne kadar"
    assert [a["label"] for a in iz["steps"]] == ["Niyet tespiti", "Metin mesajı"]
    assert iz["durationMs"] >= 0


def test_photo_turn_records_the_route_it_took(client: TestClient):
    res = client.post(
        "/api/v1/chat", files={"image": ("demo_kirmizi_araba.png", _photo(), "image/png")}
    )
    iz = res.json()["trace"]

    etiketler = [a["label"] for a in iz["steps"]]
    assert "Sahne ön elemesi" in etiketler
    assert "Senaryo" in etiketler
    assert iz["imageName"] == "demo_kirmizi_araba.png"
    assert iz["sessionKind"] == iz["scenario"]


def test_pending_question_is_visible_in_the_trace(client: TestClient):
    ilk = client.post(
        "/api/v1/chat", files={"image": ("nike_ayakkabi.png", _photo(), "image/png")},
        data={"message": "bu ürünü almak istiyorum"},
    ).json()

    iz = ilk["trace"]
    assert iz["pendingField"] == ilk["clarificationField"]

    ikinci = client.post(
        "/api/v1/chat", data={"message": "4500", "sessionId": ilk["sessionId"]}
    ).json()
    assert "Bekleyen soru yanıtlandı" in [a["label"] for a in ikinci["trace"]["steps"]]


def test_disabled_tracer_changes_nothing_but_the_trace(client: TestClient, monkeypatch):
    """Kapalıyken iz gelmez; yanıtın geri kalanı birebir aynı kalır."""
    acik = client.post("/api/v1/chat", data={"message": "merhaba"}).json()

    monkeypatch.setenv("TRACE_ENABLED", "false")
    get_settings.cache_clear()
    try:
        kapali = client.post("/api/v1/chat", data={"message": "merhaba"}).json()
    finally:
        get_settings.cache_clear()

    assert kapali["trace"] is None
    assert {k: v for k, v in kapali.items() if k != "trace"} == {
        k: v for k, v in acik.items() if k != "trace"
    }


# --- Sağlayıcı kayıtları ------------------------------------------------


def test_mock_provider_shows_the_prompt_it_would_have_sent(client: TestClient):
    """Mock/template kurulumda çağrı yok ama istem yine de görünür."""
    res = client.post(
        "/api/v1/chat", files={"image": ("demo_kirmizi_araba.png", _photo(), "image/png")}
    )
    kayitlar = {p["step"]: p for p in res.json()["trace"]["prompts"]}

    arac = kayitlar["vehicle_analysis"]
    assert arac["sent"] is False
    assert arac["provider"] == "mock"
    assert "JSON" in arac["systemPrompt"]
    assert "hazır senaryo" in arac["response"]

    metin = kayitlar["compose"]
    assert metin["sent"] is False
    assert metin["provider"] == "template"
    assert "GERÇEKLER:" in metin["userPrompt"]


def test_real_text_provider_records_body_and_raw_answer():
    """Gerçek sağlayıcıda ağa giden gövde ve ham yanıt kaydedilir."""
    govde = {"message": "Tamam.", "question": None}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(govde)}}]}
        )

    besteci = VLLMTextComposer(
        Settings(text_provider="vllm", text_base_url="http://model.local"),
        client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://model.local"),
    )

    with trace.turn(enabled=True, text_provider="vllm", vlm_provider="mock"):
        besteci.compose(Brief(facts="4.500 TL limitinin içinde."))
        iz = trace.finish()

    (kayit,) = iz.prompts
    assert kayit.sent is True
    assert kayit.provider == "vllm"
    assert "4.500 TL limitinin içinde." in kayit.payload
    assert "Tamam." in kayit.response
    assert kayit.durationMs >= 0


def test_failed_model_call_is_recorded_with_its_reason():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="model düştü")

    besteci = VLLMTextComposer(
        Settings(text_provider="vllm", text_base_url="http://model.local"),
        client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://model.local"),
    )

    with trace.turn(enabled=True, text_provider="vllm", vlm_provider="mock"):
        sonuc = besteci.compose(Brief(facts="4.500 TL limitinin içinde."))
        iz = trace.finish()

    # Ürün tarafı: kalıp metne düşüldü, kullanıcı hata görmedi.
    assert sonuc.message == "4.500 TL limitinin içinde."
    (kayit,) = iz.prompts
    assert kayit.error is not None
    assert kayit.note == "Kalıp metne düşüldü."


def test_image_bytes_are_never_carried_into_the_trace():
    """Görsel base64'ü gizlenir; sistem prompt'u (uzun olsa da) kalır."""
    uzun_prompt = "Sen bir görsel analiz modülüsün. " * 200
    veri = base64.b64encode(b"\x89PNG" + b"x" * 40_000).decode()

    temiz = trace.redact(
        {
            "messages": [
                {"role": "system", "content": uzun_prompt},
                {"role": "user", "content": [{"image_url": {"url": f"data:image/png;base64,{veri}"}}]},
            ]
        }
    )

    assert temiz["messages"][0]["content"] == uzun_prompt
    assert "görsel" in temiz["messages"][1]["content"][0]["image_url"]["url"]
    assert veri[:64] not in json.dumps(temiz)


def test_vlm_call_records_the_request_body_without_the_photo(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        gonderilen = json.loads(request.content)
        # Ağa giden gövdede görsel VAR — gizleme yalnızca izleyicide.
        assert gonderilen["messages"][1]["content"][1]["image_url"]["url"].startswith("data:")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"scene": "vehicle", "summary": null, '
                                                      '"candidates": [], "confidence": "high", '
                                                      '"needsClarification": false, '
                                                      '"clarificationQuestion": null}'}}]},
        )

    istemci = RealVLMClient(
        Settings(vlm_provider="vllm", vlm_base_url="http://vlm.local"),
        client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://vlm.local"),
    )

    with trace.turn(enabled=True, text_provider="template", vlm_provider="vllm"):
        istemci.triage(_photo(), "demo_kirmizi_araba.png")
        iz = trace.finish()

    (kayit,) = iz.prompts
    assert kayit.step == "scene_triage"
    assert kayit.sent is True
    assert "data:image" not in kayit.payload
    assert "görsel" in kayit.payload


def test_tracer_off_collects_nothing():
    with trace.turn(enabled=False, text_provider="template", vlm_provider="mock"):
        trace.step("olmayan adım")
        assert trace.current() is None
        assert trace.active() is False
        assert trace.finish() is None
