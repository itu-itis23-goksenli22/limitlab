"""Uygulama ayarları.

Prototip boyunca faiz oranı ve VLM adresi gibi değerler buradan gelir; kodun içine
sabit yazılmaz. Ortam değişkeniyle ezilebilir (bkz. .env.example).
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Kredi (Kişi 4) -------------------------------------------------
    # Mock/sabit oran. Gerçek banka ürünü değil; KKDF/BSMV prototipte yok.
    loan_monthly_rate: float = 0.0329
    loan_term_options: list[int] = [12, 24, 36, 48]
    currency: str = "TRY"

    # --- VLM (Kişi 3 + Kişi 2) ------------------------------------------
    # Mentörlerden on-prem endpoint gelene kadar True kalır.
    use_mock_vlm: bool = True
    vlm_base_url: str = ""
    vlm_model: str = "qwen2.5-vl-7b-instruct"
    vlm_api_key: str = ""
    vlm_timeout_seconds: float = 30.0

    # --- Upload / API ----------------------------------------------------
    max_upload_mb: int = 10
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @property
    def loan_annual_rate(self) -> float:
        """Bilgilendirme amaçlı basit yıllık oran (aylık x 12)."""
        return self.loan_monthly_rate * 12


@lru_cache
def get_settings() -> Settings:
    return Settings()
