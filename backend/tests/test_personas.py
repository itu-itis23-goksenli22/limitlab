"""Persona testleri — aynı tutar, üç farklı karar.

Demo hedefi: tek fotoğrafla karar motorunun üç sonucunu da gösterebilmek.
"""

import io

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import session_store
from app.services.user_profile import get_profile


@pytest.fixture(autouse=True)
def _clean():
    session_store.clear()
    yield
    session_store.clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _decide(client: TestClient, profile_id: str, price: float) -> dict:
    """Fotoğraf + persona ile oturum açıp fiyat doğrular, kararı döner."""
    sid = client.post(
        "/api/v1/chat",
        data={"message": "ayakkabı", "profileId": profile_id},
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]

    return client.post(
        "/api/v1/product/confirm-price", json={"sessionId": sid, "price": price}
    ).json()["decision"]


def test_profiles_endpoint_lists_three_personas(client: TestClient):
    body = client.get("/api/v1/user/profiles").json()
    assert [p["profileId"] for p in body] == ["dar", "orta", "genis"]


def test_profile_endpoint_honours_the_selection(client: TestClient):
    body = client.get("/api/v1/user/profile", params={"profileId": "dar"}).json()
    assert body["availableLimit"] == 8_000


def test_unknown_profile_falls_back_to_default(client: TestClient):
    body = client.get("/api/v1/user/profile", params={"profileId": "yok"}).json()
    assert body["profileId"] == "orta"


def test_same_price_three_verdicts(client: TestClient):
    """100.000 TL'lik ürün üç farklı yolu gösterir: dar bütçede dürüst ret,
    orta bütçede ihtiyaç kredisi (limit + artırım kapasitesini aşıyor ama
    bütçe ihtiyaç kredisini kaldırıyor), geniş bütçede doğrudan hazır limit.

    Not: ihtiyaç kredisi basamağı eklenmeden önce bu senaryo 40.000 TL ile
    çalışıyordu ve orta profil 'needs_limit_increase' veriyordu; artık o basamak
    araya girdiği için aynı tutar orta profilde 'affordable' oluyor. Saf
    'needs_limit_increase' senaryosu ayrı testte (bkz. aşağı) korunuyor.
    """
    assert _decide(client, "dar", 100_000)["verdict"] == "not_affordable"
    session_store.clear()

    orta = _decide(client, "orta", 100_000)
    assert orta["verdict"] == "affordable"
    assert any(o["type"] == "personal_loan" for o in orta["offers"])
    session_store.clear()

    genis = _decide(client, "genis", 100_000)
    assert genis["verdict"] == "affordable"
    assert any(o["type"] == "ready_limit" for o in genis["offers"])


def test_middle_persona_needs_limit_increase_below_the_personal_loan_rung(
    client: TestClient,
):
    """40.000 TL: limit + artırım kapasitesini (57.000) aşmadığı için ihtiyaç
    kredisi basamağına hiç düşmeden limit artırımı önerilir."""
    body = _decide(client, "orta", 40_000)
    assert body["verdict"] == "needs_limit_increase"
    assert any(o["type"] == "limit_increase" for o in body["offers"])


def test_watch_is_a_limit_increase_for_the_wealthy_persona(client: TestClient):
    """350k saat: geniş bütçede bile hazır limit yetmez ama kapasite (400k) yeter."""
    decision = _decide(client, "genis", 350_000)
    assert decision["verdict"] == "needs_limit_increase"


def test_persona_survives_the_session(client: TestClient):
    """Persona oturumla taşınır: karar, ilk mesajdaki seçimle verilir."""
    sid = client.post(
        "/api/v1/chat",
        data={"message": "ayakkabı", "profileId": "dar"},
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]

    assert session_store.get(sid).profile_id == "dar"


def test_vehicle_evaluate_accepts_a_profile(client: TestClient):
    dar = client.post(
        "/api/v1/vehicle/evaluate",
        json={"vehiclePrice": 900_000, "downPayment": 500_000, "profileId": "dar"},
    ).json()["decision"]
    genis = client.post(
        "/api/v1/vehicle/evaluate",
        json={"vehiclePrice": 900_000, "downPayment": 500_000, "profileId": "genis"},
    ).json()["decision"]

    assert dar["verdict"] == "not_affordable"
    assert genis["verdict"] == "affordable"


def test_profiles_are_internally_consistent():
    for pid in ("dar", "orta", "genis"):
        p = get_profile(pid)
        assert p.disposable_income > 0, pid
        assert p.available_limit <= p.total_limit, pid
