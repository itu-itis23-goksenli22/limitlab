"""Erişim koruması testleri.

Amaç gizlilik değil kota koruması: korumasız bir görsel analiz endpoint'i
internete açıldığında herkes model kotasını harcayabilir.
"""

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.middleware import HEADER, AccessTokenMiddleware
from app.routers import user


@pytest.fixture
def korumali_client() -> TestClient:
    app = FastAPI()
    app.add_middleware(AccessTokenMiddleware, token="gizli")
    app.include_router(user.router)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return TestClient(app)


def test_api_requires_the_token(korumali_client: TestClient):
    assert korumali_client.get("/api/v1/user/profile").status_code == 401


def test_correct_token_is_accepted(korumali_client: TestClient):
    resp = korumali_client.get("/api/v1/user/profile", headers={HEADER: "gizli"})
    assert resp.status_code == 200


def test_wrong_token_is_rejected(korumali_client: TestClient):
    resp = korumali_client.get("/api/v1/user/profile", headers={HEADER: "yanlis"})
    assert resp.status_code == 401


def test_health_stays_open(korumali_client: TestClient):
    """Sağlık kontrolü token istemez — dağıtım izleme için gerekli."""
    assert korumali_client.get("/health").status_code == 200


def test_protection_is_off_by_default():
    """Token tanımlı değilse yerel geliştirme engellenmemeli."""
    from app.main import app

    assert app.dependency_overrides == {}
    assert TestClient(app).get("/api/v1/user/profile").status_code == 200


def test_token_with_trailing_newline_is_accepted():
    """`echo` ile eklenen ortam değişkeni sonuna \\n koyar; anahtar bu yüzden
    sessizce reddedilmemeli."""
    from app.config import Settings

    assert Settings(app_access_token="abc123\n").app_access_token == "abc123"
    assert Settings(gemini_api_key=" key ").gemini_api_key == "key"


def test_every_string_setting_is_stripped():
    """Satır sonu iki ayrı yerde canımızı yaktı: anahtar reddedildi, model adı
    URL'i bozdu. Alan saymak yerine hepsi temizleniyor."""
    from app.config import Settings

    s = Settings(
        gemini_model="gemini-flash-latest\n",
        gemini_base_url="https://x.dev\n",
        vlm_model=" qwen ",
        currency="TRY\n",
    )
    assert s.gemini_model == "gemini-flash-latest"
    assert s.gemini_base_url == "https://x.dev"
    assert s.vlm_model == "qwen"
    assert s.currency == "TRY"
