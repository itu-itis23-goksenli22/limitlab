"""Kredi endpointi testleri."""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_health(client: TestClient):
    body = client.get("/health").json()
    assert body["status"] == "ok"


def test_simulate_returns_expected_fields(client: TestClient):
    resp = client.post(
        "/api/v1/loan/simulate",
        json={"vehiclePrice": 1_800_000, "downPayment": 500_000, "termMonths": 36},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["loanAmount"] == 1_300_000
    assert body["monthlyPayment"] > 0
    assert body["currency"] == "TRY"


def test_simulate_rejects_down_payment_above_price(client: TestClient):
    resp = client.post(
        "/api/v1/loan/simulate",
        json={"vehiclePrice": 1_000_000, "downPayment": 1_000_000, "termMonths": 36},
    )
    assert resp.status_code == 422
    assert "Peşinat" in resp.json()["detail"]


def test_simulate_rejects_unsupported_term(client: TestClient):
    resp = client.post(
        "/api/v1/loan/simulate",
        json={"vehiclePrice": 1_000_000, "downPayment": 0, "termMonths": 18},
    )
    assert resp.status_code == 422


def test_options_returns_all_terms(client: TestClient):
    resp = client.post(
        "/api/v1/loan/options",
        json={"vehiclePrice": 1_800_000, "downPayment": 500_000},
    )
    assert resp.status_code == 200
    options = resp.json()["options"]
    assert [o["termMonths"] for o in options] == [12, 24, 36, 48]
