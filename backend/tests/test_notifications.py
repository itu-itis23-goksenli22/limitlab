"""Yarım kalan sohbet bildirimi testleri."""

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


def _session_with_unanswered_offer(client: TestClient) -> str:
    sid = client.post(
        "/api/v1/product/analyze",
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]
    client.post("/api/v1/product/confirm-price", json={"sessionId": sid, "price": 4_500})
    return sid


def test_no_notification_without_a_pending_offer(client: TestClient):
    assert client.get("/api/v1/notifications").json()["notification"] is None


def test_unanswered_offer_produces_a_notification(client: TestClient):
    sid = _session_with_unanswered_offer(client)

    bildirim = client.get("/api/v1/notifications").json()["notification"]

    assert bildirim["sessionId"] == sid
    assert "4.500 TL" in bildirim["body"]


def test_notification_is_sent_only_once(client: TestClient):
    """Bildirim etiği: tek seferlik."""
    _session_with_unanswered_offer(client)

    assert client.get("/api/v1/notifications").json()["notification"] is not None
    assert client.get("/api/v1/notifications").json()["notification"] is None


def test_answering_the_offer_removes_it_from_pending(client: TestClient):
    sid = _session_with_unanswered_offer(client)
    client.post(
        "/api/v1/product/offer",
        json={"sessionId": sid, "offerType": "ready_limit", "action": "reject"},
    )

    assert client.get("/api/v1/notifications").json()["notification"] is None


def test_dismissing_silences_the_session(client: TestClient):
    """Bildirim etiği: kapatılabilir."""
    sid = _session_with_unanswered_offer(client)
    client.post("/api/v1/notifications/dismiss", json={"sessionId": sid})

    assert client.get("/api/v1/notifications").json()["notification"] is None


def test_notification_can_be_scoped_to_one_session(client: TestClient):
    sid = _session_with_unanswered_offer(client)

    assert client.get("/api/v1/notifications", params={"sessionId": "baska"}).json()["notification"] is None
    assert client.get("/api/v1/notifications", params={"sessionId": sid}).json()["notification"] is not None


def test_restaurant_offers_also_notify(client: TestClient):
    sid = client.post(
        "/api/v1/restaurant/analyze",
        files={"image": ("kadikoy_restoran.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]
    client.post(
        "/api/v1/restaurant/clarify",
        json={"sessionId": sid, "field": "district", "value": "Kadıköy"},
    )
    client.post("/api/v1/restaurant/confirm-bill", json={"sessionId": sid, "total": 3_500})

    assert client.get("/api/v1/notifications").json()["notification"]["sessionId"] == sid
