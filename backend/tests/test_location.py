"""Konum yardımı testleri — Senaryo B."""

import io

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import geo_service, session_store


@pytest.fixture(autouse=True)
def _clean():
    session_store.clear()
    yield
    session_store.clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _restaurant_session(client: TestClient) -> str:
    return client.post(
        "/api/v1/chat",
        data={"message": "restoran"},
        files={"image": ("kahvalti_masasi.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]


# --- Ters geokodlama ----------------------------------------------------


def _geo_client(address: dict) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "User-Agent" in request.headers  # Nominatim kullanım şartı
        return httpx.Response(200, json={"address": address})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_district_prefers_city_district_over_suburb():
    """'suburb' mahalledir (Caferağa); ilçe (Kadıköy) tercih edilmeli."""
    semt = geo_service.district_from_coords(
        40.99, 29.02,
        client=_geo_client({"suburb": "Caferağa", "city_district": "Kadıköy"}),
    )
    assert semt == "Kadıköy"


def test_district_falls_back_through_the_key_chain():
    semt = geo_service.district_from_coords(
        41.04, 29.00, client=_geo_client({"county": "Beşiktaş"})
    )
    assert semt == "Beşiktaş"


def test_unresolvable_address_returns_none_never_guesses():
    assert geo_service.district_from_coords(0, 0, client=_geo_client({})) is None


def test_network_error_returns_none():
    def handler(request):
        raise httpx.ConnectError("yok", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert geo_service.district_from_coords(41, 29, client=client) is None


# --- /chat/location ucu -------------------------------------------------


def test_location_answers_the_pending_district_question(client, monkeypatch):
    sid = _restaurant_session(client)
    monkeypatch.setattr(geo_service, "district_from_coords", lambda lat, lon: "Beşiktaş")

    body = client.post(
        "/api/v1/chat/location", data={"sessionId": sid, "lat": 41.04, "lon": 29.0}
    ).json()

    assert body["restaurantAnalysis"]["district"] == "Beşiktaş"
    # Semt dolunca sıradaki adım kişi sayısı/hesap olmalı, semt değil
    assert body["clarificationField"] != "district"


def test_location_repricing_uses_the_district_multiplier(client, monkeypatch):
    sid = _restaurant_session(client)
    once = session_store.get(sid).analysis.perPersonMin

    monkeypatch.setattr(geo_service, "district_from_coords", lambda lat, lon: "Bebek")
    body = client.post(
        "/api/v1/chat/location", data={"sessionId": sid, "lat": 41.08, "lon": 29.04}
    ).json()

    assert body["restaurantAnalysis"]["perPersonMin"] > once


def test_unresolvable_location_keeps_asking(client, monkeypatch):
    sid = _restaurant_session(client)
    monkeypatch.setattr(geo_service, "district_from_coords", lambda lat, lon: None)

    body = client.post(
        "/api/v1/chat/location", data={"sessionId": sid, "lat": 0, "lon": 0}
    ).json()

    assert "çıkaramadım" in body["message"]
    assert body["restaurantAnalysis"]["district"] is None


def test_location_requires_a_restaurant_session(client):
    resp = client.post(
        "/api/v1/chat/location", data={"sessionId": "yok", "lat": 41, "lon": 29}
    )
    assert resp.status_code == 404
