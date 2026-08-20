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


def _pending(client: TestClient, session_id: str | None = None):
    """Bildirimi sorgular. Uç yalnızca kendi oturumuna cevap verir (sızıntı olmasın)."""
    params = {"sessionId": session_id} if session_id else None
    return client.get("/api/v1/notifications", params=params).json()["notification"]


def _session_with_unanswered_offer(client: TestClient) -> str:
    sid = client.post(
        "/api/v1/product/analyze",
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]
    client.post("/api/v1/product/confirm-price", json={"sessionId": sid, "price": 4_500})
    return sid


def test_no_notification_without_a_pending_offer(client: TestClient):
    assert _pending(client, "bilinmeyen") is None


def test_notification_needs_a_session_id(client: TestClient):
    """Oturum belirtilmeden bildirim dönmez — başkasının sohbeti sızmasın."""
    _session_with_unanswered_offer(client)

    assert _pending(client) is None


def test_unanswered_offer_produces_a_notification(client: TestClient):
    sid = _session_with_unanswered_offer(client)

    bildirim = _pending(client, sid)

    assert bildirim["sessionId"] == sid
    assert "4.500 TL" in bildirim["body"]


def test_notification_is_sent_only_once(client: TestClient):
    """Bildirim etiği: tek seferlik."""
    sid = _session_with_unanswered_offer(client)

    assert _pending(client, sid) is not None
    assert _pending(client, sid) is None


def test_answering_the_offer_removes_it_from_pending(client: TestClient):
    sid = _session_with_unanswered_offer(client)
    client.post(
        "/api/v1/product/offer",
        json={"sessionId": sid, "offerType": "ready_limit", "action": "reject"},
    )

    assert _pending(client, sid) is None


def test_dismissing_silences_the_session(client: TestClient):
    """Bildirim etiği: kapatılabilir."""
    sid = _session_with_unanswered_offer(client)
    client.post("/api/v1/notifications/dismiss", json={"sessionId": sid})

    assert _pending(client, sid) is None


def test_notification_can_be_scoped_to_one_session(client: TestClient):
    sid = _session_with_unanswered_offer(client)

    assert _pending(client, "baska") is None
    assert _pending(client, sid) is not None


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

    assert _pending(client, sid)["sessionId"] == sid
