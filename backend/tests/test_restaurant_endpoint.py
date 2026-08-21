"""Senaryo B — /api/v1/restaurant/* testleri."""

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


def _upload(client: TestClient, filename: str = "kadikoy_restoran.png"):
    return client.post(
        "/api/v1/restaurant/analyze",
        files={"image": (filename, io.BytesIO(b"fake"), "image/png")},
    )


def _clarify(client: TestClient, sid: str, field: str, value: str):
    return client.post(
        "/api/v1/restaurant/clarify",
        json={"sessionId": sid, "field": field, "value": value},
    )


# --- Analiz ------------------------------------------------------------


def test_analyze_recognises_the_venue(client: TestClient):
    body = _upload(client).json()

    assert body["analysis"]["venueName"] == "Çiya Sofrası"
    assert body["analysis"]["district"] == "Kadıköy"
    assert "Çiya Sofrası" in body["message"]


def test_first_estimate_comes_from_the_table_not_the_model(client: TestClient):
    """İlk turdaki kişi başı aralık modelin hafızasından gelmemeli.

    Model TL tutarlarını eğitim verisinden hatırlıyor ve o fiyatlar enflasyonla
    eskiyor. Semt tablosu analiz biter bitmez devralır; eskiden yalnızca semt
    doğrulandıktan SONRA devraldığı için kullanıcının gördüğü ilk aralık modelin
    tahminiydi.
    """
    from app.models.restaurant import PriceTier, VenueType
    from app.services import restaurant_price_service

    a = _upload(client).json()["analysis"]
    beklenen = restaurant_price_service.get_per_person_range(
        VenueType(a["venueType"]), PriceTier(a["priceTier"]), a["district"]
    )

    assert (a["perPersonMin"], a["perPersonMax"]) == beklenen


def test_per_person_estimate_is_multiplied_by_people_count(client: TestClient):
    body = _upload(client).json()
    a = body["analysis"]

    ortalama = (a["perPersonMin"] + a["perPersonMax"]) / 2
    assert body["estimatedTotal"] == pytest.approx(ortalama * a["peopleCount"])


def test_district_is_always_confirmed_even_when_the_model_is_sure(client: TestClient):
    """Yanlış semt yanlış fiyat demek — model emin olsa da sorulur."""
    body = _upload(client).json()

    assert body["analysis"]["needsClarification"] is False
    assert body["clarificationField"] == "district"
    assert "Kadıköy" in body["clarificationQuestion"]


def test_analyze_asks_for_the_venue_when_it_is_not_a_restaurant(client: TestClient):
    body = _upload(client, filename="ofis_masasi.png").json()

    assert body["analysis"]["venueType"] == "unknown"
    assert body["clarificationField"] == "venue"


def test_analyze_asks_for_people_count_when_it_cannot_be_counted(client: TestClient):
    body = _upload(client, filename="yakin_cekim_tabak.png").json()
    assert body["clarificationField"] == "people"


# --- Semt düzeltmesi fiyatı değiştirir ---------------------------------


def test_correcting_the_district_reprices_the_estimate(client: TestClient):
    ilk = _upload(client).json()
    sid = ilk["sessionId"]

    sonra = _clarify(client, sid, "district", "Bebek").json()

    assert sonra["analysis"]["district"] == "Bebek"
    assert sonra["estimatedTotal"] > ilk["estimatedTotal"]


def test_cheaper_district_lowers_the_estimate(client: TestClient):
    ilk = _upload(client).json()
    sonra = _clarify(client, ilk["sessionId"], "district", "Üsküdar").json()

    assert sonra["estimatedTotal"] < ilk["estimatedTotal"]


def test_people_count_must_be_a_number(client: TestClient):
    sid = _upload(client, filename="yakin_cekim_tabak.png").json()["sessionId"]
    assert _clarify(client, sid, "people", "kalabalık").status_code == 422


def test_people_count_is_bounded(client: TestClient):
    sid = _upload(client, filename="yakin_cekim_tabak.png").json()["sessionId"]
    assert _clarify(client, sid, "people", "99").status_code == 422


# --- Hesap doğrulama ve karar ------------------------------------------


def test_confirmed_bill_drives_the_decision(client: TestClient):
    sid = _upload(client).json()["sessionId"]
    _clarify(client, sid, "district", "Kadıköy")

    body = client.post(
        "/api/v1/restaurant/confirm-bill", json={"sessionId": sid, "total": 3_500}
    ).json()

    assert body["decision"]["metrics"]["requestedAmount"] == 3_500
    assert body["decision"]["verdict"] == "affordable"
    assert "ready_limit" in [o["type"] for o in body["decision"]["offers"]]
    assert "World kartı" in body["message"]


def test_refused_bill_has_no_card_perk_pitch(client: TestClient):
    """Sorumlu bankacılık: alamazsın derken kart kullanımına yönlendirme olmamalı."""
    sid = _upload(client).json()["sessionId"]
    _clarify(client, sid, "district", "Kadıköy")

    body = client.post(
        "/api/v1/restaurant/confirm-bill", json={"sessionId": sid, "total": 250_000}
    ).json()

    assert body["decision"]["verdict"] == "not_affordable"
    assert "World kartı" not in body["message"]


def test_expensive_bill_is_refused_honestly(client: TestClient):
    sid = _upload(client, filename="fine_dining_bogaz.png").json()["sessionId"]
    _clarify(client, sid, "district", "Bebek")

    body = client.post(
        "/api/v1/restaurant/confirm-bill", json={"sessionId": sid, "total": 250_000}
    ).json()

    assert body["decision"]["verdict"] == "not_affordable"
    assert [o["type"] for o in body["decision"]["offers"]] == ["savings_plan"]


def test_unknown_session_returns_404(client: TestClient):
    resp = client.post(
        "/api/v1/restaurant/confirm-bill", json={"sessionId": "yok", "total": 100}
    )
    assert resp.status_code == 404


def test_product_session_cannot_be_used_in_the_restaurant_flow(client: TestClient):
    urun_sid = client.post(
        "/api/v1/product/analyze",
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]

    resp = client.post(
        "/api/v1/restaurant/confirm-bill", json={"sessionId": urun_sid, "total": 100}
    )
    assert resp.status_code == 404


def test_unanswered_restaurant_offer_stays_pending(client: TestClient):
    sid = _upload(client).json()["sessionId"]
    _clarify(client, sid, "district", "Kadıköy")
    client.post("/api/v1/restaurant/confirm-bill", json={"sessionId": sid, "total": 3_500})

    assert [s.session_id for s in session_store.pending_offers()] == [sid]


def test_people_count_is_asked_when_the_photo_cannot_show_it(client: TestClient):
    """Dış cephe fotoğrafında kuver sayılamaz; kişi başı × kişi sayısı için sorulmalı."""
    sid = _upload(client, filename="yakin_cekim_tabak.png").json()["sessionId"]
    body = _clarify(client, sid, "people", "4").json()

    assert body["analysis"]["peopleCount"] == 4
    assert body["estimatedTotal"] == pytest.approx(
        ((body["analysis"]["perPersonMin"] + body["analysis"]["perPersonMax"]) / 2) * 4
    )


def test_flow_reaches_the_bill_question_after_people_count(client: TestClient):
    sid = _upload(client, filename="yakin_cekim_tabak.png").json()["sessionId"]
    body = _clarify(client, sid, "people", "2").json()

    assert body["clarificationField"] == "price"
    assert "doğru mu" in body["clarificationQuestion"]


def test_restaurant_offer_can_be_accepted(client: TestClient):
    """Restoran teklifleri de kabul edilebilmeli — ortak /api/v1/offer ucu.

    Regresyon: uç yalnızca ProductSession kabul ettiği için restoran akışında
    'Oturum bulunamadı' hatası veriyordu.
    """
    sid = _upload(client).json()["sessionId"]
    _clarify(client, sid, "district", "Kadıköy")
    _clarify(client, sid, "people", "2")
    client.post("/api/v1/restaurant/confirm-bill", json={"sessionId": sid, "total": 3_500})

    body = client.post(
        "/api/v1/offer",
        json={"sessionId": sid, "offerType": "ready_limit", "action": "accept"},
    )

    assert body.status_code == 200
    assert session_store.get(sid).offer_outcome == "accept"


def test_product_offer_still_works_on_the_shared_endpoint(client: TestClient):
    sid = client.post(
        "/api/v1/product/analyze",
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]
    client.post("/api/v1/product/confirm-price", json={"sessionId": sid, "price": 4_500})

    resp = client.post(
        "/api/v1/offer",
        json={"sessionId": sid, "offerType": "ready_limit", "action": "reject"},
    )
    assert resp.status_code == 200


# --- Teklif kabul/ret (ürün akışıyla ortak uç) -------------------------


def _decided_session(client: TestClient) -> tuple[str, list[str]]:
    """Karar verilmiş bir restoran oturumu + sunulan teklif tipleri."""
    sid = _upload(client).json()["sessionId"]
    _clarify(client, sid, "district", "Kadıköy")
    _clarify(client, sid, "people", "2")
    body = client.post(
        "/api/v1/restaurant/confirm-bill", json={"sessionId": sid, "total": 3_500}
    ).json()
    return sid, [o["type"] for o in body["decision"]["offers"]]


def test_answered_restaurant_offer_leaves_the_pending_list(client: TestClient):
    sid, teklifler = _decided_session(client)

    client.post(
        "/api/v1/offer",
        json={"sessionId": sid, "offerType": teklifler[0], "action": "reject"},
    )

    assert session_store.pending_offers() == []


def test_restaurant_offer_must_exist_in_the_session(client: TestClient):
    sid, _ = _decided_session(client)

    resp = client.post(
        "/api/v1/offer",
        json={"sessionId": sid, "offerType": "vehicle_loan", "action": "accept"},
    )

    assert resp.status_code == 422
