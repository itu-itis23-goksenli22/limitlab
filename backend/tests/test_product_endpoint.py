"""Senaryo A — /api/v1/product/* endpoint testleri."""

import io

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import session_store


@pytest.fixture(autouse=True)
def _clean_sessions():
    session_store.clear()
    yield
    session_store.clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _upload(client: TestClient, filename: str = "nike_air_force.png", data: bytes = b"fake"):
    return client.post(
        "/api/v1/product/analyze",
        files={"image": (filename, io.BytesIO(data), "image/png")},
    )


def _session_with_price(client: TestClient, price: float, filename: str = "nike_air_force.png"):
    sid = _upload(client, filename).json()["sessionId"]
    return sid, client.post(
        "/api/v1/product/confirm-price", json={"sessionId": sid, "price": price}
    ).json()


# --- Analiz ------------------------------------------------------------


def test_analyze_recognises_the_demo_product(client: TestClient):
    body = _upload(client).json()

    assert body["analysis"]["brand"] == "Nike"
    assert body["analysis"]["productName"] == "Air Force 1"
    assert "Nike Air Force 1 olarak tanıdım" in body["message"]


def test_analyze_always_asks_the_user_to_confirm_the_price(client: TestClient):
    """Model emin olsa bile fiyat doğrulatılır — halüsinasyon yönetimi."""
    body = _upload(client).json()

    assert body["analysis"]["confidence"] == "high"
    assert body["analysis"]["needsClarification"] is False
    assert body["clarificationField"] == "price"
    assert "doğru mu?" in body["clarificationQuestion"]
    assert body["suggestedPrice"] == 4600


def test_analyze_asks_for_brand_when_unsure(client: TestClient):
    body = _upload(client, filename="generic_shoe_nologo.png").json()

    assert body["analysis"]["confidence"] == "low"
    assert body["clarificationField"] == "brand"


def test_analyze_rejects_non_image(client: TestClient):
    resp = client.post(
        "/api/v1/product/analyze",
        files={"image": ("notes.txt", io.BytesIO(b"merhaba"), "text/plain")},
    )
    assert resp.status_code == 415


def test_no_decision_before_the_price_is_confirmed(client: TestClient):
    assert _upload(client).json()["decision"] is None


# --- Clarification -----------------------------------------------------


def test_clarify_brand_updates_the_product(client: TestClient):
    sid = _upload(client, filename="generic_shoe_nologo.png").json()["sessionId"]

    body = client.post(
        "/api/v1/product/clarify",
        json={"sessionId": sid, "field": "brand", "value": "Puma"},
    ).json()

    assert body["analysis"]["brand"] == "Puma"
    assert body["clarificationField"] == "price"


def test_naming_the_product_does_not_certify_a_wide_price_range(client: TestClient):
    """Marka yanıtı KİMLİĞİ kesinleştirir, fiyat tahminini değil.

    Canlı kayıtta 400-800 TL'lik (iki katlık) aralık, kullanıcı marka yazınca
    "high" oluyordu; oysa aralık hiç değişmemişti. Bu senaryoda modelin fiyat
    tahmini hiç yok, dolayısıyla kesinlik iddia edilecek bir şey de yok.
    """
    sid = _upload(client, filename="generic_shoe_nologo.png").json()["sessionId"]

    body = client.post(
        "/api/v1/product/clarify",
        json={"sessionId": sid, "field": "brand", "value": "Puma"},
    ).json()

    assert body["analysis"]["confidence"] == "medium"


def test_clarify_price_accepts_turkish_number_format(client: TestClient):
    sid = _upload(client).json()["sessionId"]

    body = client.post(
        "/api/v1/product/clarify",
        json={"sessionId": sid, "field": "price", "value": "4.500"},
    ).json()

    assert body["decision"]["metrics"]["requestedAmount"] == 4500


def test_clarify_price_rejects_non_numeric(client: TestClient):
    sid = _upload(client).json()["sessionId"]

    resp = client.post(
        "/api/v1/product/clarify",
        json={"sessionId": sid, "field": "price", "value": "pahalı"},
    )
    assert resp.status_code == 422


def test_vehicle_session_cannot_be_used_in_the_product_flow(client: TestClient):
    vehicle_sid = client.post(
        "/api/v1/vehicle/analyze",
        files={"image": ("bmw.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]

    resp = client.post(
        "/api/v1/product/confirm-price", json={"sessionId": vehicle_sid, "price": 4500}
    )
    assert resp.status_code == 404


# --- Karar motoru entegrasyonu -----------------------------------------


def test_affordable_purchase_offers_ready_limit(client: TestClient):
    _, body = _session_with_price(client, 4_500)
    decision = body["decision"]

    assert decision["verdict"] == "affordable"
    assert "ready_limit" in [o["type"] for o in decision["offers"]]
    assert decision["reasons"]


def test_purchase_above_limit_offers_a_limit_increase(client: TestClient):
    _, body = _session_with_price(client, 40_000)

    assert body["decision"]["verdict"] == "needs_limit_increase"
    assert "limit_increase" in [o["type"] for o in body["decision"]["offers"]]


def test_unaffordable_purchase_offers_savings_not_debt(client: TestClient):
    """500.000 TL: hazır limit, artırım VE ihtiyaç kredisinin hiçbiri yetmez —
    orta profilde gerçekten karşılanamayan bir tutar."""
    _, body = _session_with_price(client, 500_000, filename="luxury_watch.png")
    types = [o["type"] for o in body["decision"]["offers"]]

    assert body["decision"]["verdict"] == "not_affordable"
    assert types == ["savings_plan"]


def test_high_value_purchase_beyond_limit_offers_a_personal_loan(client: TestClient):
    """350.000 TL saat: limit + artırım (57.000) yetmez ama bütçe ihtiyaç
    kredisini kaldırıyor — 'alamazsın' yerine 'ihtiyaç kredisiyle olur'."""
    _, body = _session_with_price(client, 350_000, filename="luxury_watch.png")
    types = [o["type"] for o in body["decision"]["offers"]]

    assert body["decision"]["verdict"] == "affordable"
    assert "personal_loan" in types


def test_decision_uses_the_confirmed_price_not_the_model_estimate(client: TestClient):
    """Kullanıcı 4.600 TL tahminini 12.000 TL olarak düzeltirse karar ona göre verilir."""
    _, body = _session_with_price(client, 12_000)

    assert body["decision"]["metrics"]["requestedAmount"] == 12_000


# --- Teklif kabul / ret ------------------------------------------------


def test_accepting_an_offer_is_recorded(client: TestClient):
    sid, _ = _session_with_price(client, 4_500)

    body = client.post(
        "/api/v1/product/offer",
        json={"sessionId": sid, "offerType": "ready_limit", "action": "accept"},
    ).json()

    assert body["action"] == "accept"
    assert body["message"]
    assert session_store.get(sid).offer_outcome == "accept"


def test_rejecting_an_offer_does_not_push_back(client: TestClient):
    sid, _ = _session_with_price(client, 4_500)

    body = client.post(
        "/api/v1/product/offer",
        json={"sessionId": sid, "offerType": "ready_limit", "action": "reject"},
    ).json()

    assert "buradayım" in body["message"]
    assert session_store.get(sid).offer_outcome == "reject"


def test_offer_not_present_in_the_session_is_rejected(client: TestClient):
    """350.000 TL saat artık ihtiyaç kredisi/taksit teklifleri alıyor;
    limit_increase bu tutarda hiç sunulmaz."""
    sid, _ = _session_with_price(client, 350_000, filename="luxury_watch.png")

    resp = client.post(
        "/api/v1/product/offer",
        json={"sessionId": sid, "offerType": "limit_increase", "action": "accept"},
    )
    assert resp.status_code == 422


def test_offer_before_a_decision_is_rejected(client: TestClient):
    sid = _upload(client).json()["sessionId"]

    resp = client.post(
        "/api/v1/product/offer",
        json={"sessionId": sid, "offerType": "ready_limit", "action": "accept"},
    )
    assert resp.status_code == 409


def test_unanswered_offer_stays_pending(client: TestClient):
    """Yanıtsız bırakma da geçerli bir sonuç — yarım kalan sohbet bildirimi için."""
    sid, _ = _session_with_price(client, 4_500)

    assert [s.session_id for s in session_store.pending_offers()] == [sid]

    client.post(
        "/api/v1/product/offer",
        json={"sessionId": sid, "offerType": "ready_limit", "action": "reject"},
    )
    assert session_store.pending_offers() == []


# --- Kullanıcı profili -------------------------------------------------


def test_user_profile_endpoint(client: TestClient):
    body = client.get("/api/v1/user/profile").json()

    assert body["availableLimit"] == 32_000
    assert body["disposableIncome"] == 20_500


def test_no_price_is_suggested_when_the_model_asks_for_it(client: TestClient):
    """Model fiyattan emin değilse arayüze 'şu fiyat doğru mu?' dedirtilmez."""
    body = _upload(client, filename="luxury_watch.png").json()

    assert body["clarificationField"] == "price"
    assert body["analysis"]["needsClarification"] is True
    assert body["suggestedPrice"] is None


def test_price_is_suggested_when_the_model_is_confident(client: TestClient):
    body = _upload(client).json()

    assert body["analysis"]["needsClarification"] is False
    assert body["suggestedPrice"] == 4600


# --- Fiyat dayanağı (canlı kayıttaki gerileme) --------------------------
# logs/limitini-sohbet-20260821-1021.json: 1.500 TL'lik ayakkabı "600 – 1.200 TL"
# olarak sunulmuştu. Model markayı okuyamadığını söylemişti; aralık yine de
# kesin bilgi gibi yazılıp kullanıcıya onaylatılıyordu.


def test_unrecognised_product_states_no_price(client: TestClient):
    body = _upload(client, filename="yerli_marka_sneaker.png").json()

    assert "TL" not in body["message"], "tanınmayan üründe tutar yazılmamalı"
    assert "uydurmak istemiyorum" in body["message"]
    assert body["price"]["basis"] == "category"


def test_unrecognised_product_offers_no_price_anchor(client: TestClient):
    """Yanlış bir çıpayı onaylatmak, hiç sormamaktan kötüdür."""
    body = _upload(client, filename="yerli_marka_sneaker.png").json()

    assert body["suggestedPrice"] is None
    assert body["clarificationField"] == "brand"


def test_naming_the_brand_reprices_the_product(client: TestClient):
    """Marka sorusunun tek amacı tahmini düzeltmek.

    Eskiden clarification yalnızca `confidence`ı yükseltiyordu: kullanıcı marka
    yazdıktan sonra bile aynı yanlış aralık duruyordu.
    """
    sid = _upload(client, filename="yerli_marka_sneaker.png").json()["sessionId"]
    once = client.post(
        "/api/v1/product/clarify", json={"sessionId": sid, "field": "brand", "value": "BOA"}
    ).json()

    assert once["price"]["basis"] == "brand"
    assert once["price"]["min"] <= 1500 <= once["price"]["max"], (
        "BOA BA0354'ün gerçek fiyatı 1.500 TL — aralık onu kapsamalı"
    )
    assert once["suggestedPrice"] is not None


def test_confident_product_keeps_its_narrow_range(client: TestClient):
    """Marka+model netken geniş segment bandına düşülmez."""
    body = _upload(client).json()

    assert body["price"]["basis"] == "model"
    assert (body["price"]["min"], body["price"]["max"]) == (4000, 5200)
