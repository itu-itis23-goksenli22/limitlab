"""Persona testleri — aynı tutar, farklı kararlar.

Demo hedefi: tek fotoğrafla karar motorunun bütün sonuçlarını gösterebilmek.
Personalar contracts/decision-rules.json içinde tanımlı.
"""

import io

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import session_store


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


def test_profiles_endpoint_lists_personas_in_budget_order(client: TestClient):
    """Seçici dar bütçeden geniş bütçeye doğru sıralı olmalı."""
    body = client.get("/api/v1/user/profiles").json()

    assert [p["profileId"] for p in body] == [
        "dar", "emekli", "yeni_mezun", "orta", "borclu", "serbest", "genis",
    ]


def test_every_persona_explains_what_it_demonstrates(client: TestClient):
    """Sunumda seçiciyi açıklayabilmek için her personanın notu olmalı."""
    for p in client.get("/api/v1/user/profiles").json():
        assert p["note"], p["profileId"]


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
    from app.services.user_profile import PROFILES

    for pid, p in PROFILES.items():
        assert p.disposable_income > 0, pid
        assert p.available_limit <= p.total_limit, pid
        assert p.monthly_income > 0, pid
        assert p.profile_id == pid, pid


# --- Reddin gerekçesi hangi eşiğin bağladığını söylemeli ----------------


def test_low_income_refusal_blames_the_instalment_not_the_debt(client: TestClient):
    """Emeklinin mevcut borcu yok; ret "borç yükün" diye açıklanamaz."""
    decision = _decide(client, "emekli", 350_000)

    gerekceler = " ".join(decision["reasons"])
    assert decision["verdict"] == "not_affordable"
    assert "tek başına" in gerekceler
    assert "borç yük" not in gerekceler


def test_indebted_persona_refusal_names_the_debt_load(client: TestClient):
    """Geliri iyi ama borcu çok: kısıt DTI eşiği, taksitin kendisi değil."""
    decision = _decide(client, "borclu", 350_000)

    gerekceler = " ".join(decision["reasons"])
    assert decision["verdict"] == "not_affordable"
    assert "borç yük" in gerekceler
    assert "22.000 TL" in gerekceler


def test_indebted_persona_can_still_borrow_a_smaller_amount(client: TestClient):
    """Borç yükü her şeyi kapatmıyor — eşiğin altındaki tutar geçer."""
    assert _decide(client, "borclu", 120_000)["verdict"] == "affordable"


def test_new_graduate_is_limited_by_the_card_not_the_budget(client: TestClient):
    """Yeni mezunun bütçesi rahat, limiti küçük: kısıt limit tarafında."""
    decision = _decide(client, "yeni_mezun", 25_000)

    assert decision["verdict"] == "affordable"
    assert any(o["type"] in ("limit_increase", "personal_loan") for o in decision["offers"])
