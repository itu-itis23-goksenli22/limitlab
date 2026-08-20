"""Uygulama ayarları.

Prototip boyunca faiz oranı ve VLM adresi gibi değerler buradan gelir; kodun içine
sabit yazılmaz. Ortam değişkeniyle ezilebilir (bkz. .env.example).
"""

from functools import lru_cache
from typing import Literal

from pydantic import field_validator

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Kredi (Kişi 4) -------------------------------------------------
    # Mock/sabit oran. Gerçek banka ürünü değil; KKDF/BSMV prototipte yok.
    loan_monthly_rate: float = 0.0249
    """Aylık faiz. Yapı Kredi'nin kamuya açık taşıt kredisi bandının (Ocak 2026:
    %1,89–%2,49) üst ucu — muhafazakâr ama gerçekçi. Kaynak: docs/arastirma.md.
    Gerçek üründe fiyatlama servisinden gelir; buradan ezilebilir."""
    loan_term_options: list[int] = [12, 24, 36, 48]
    personal_loan_term_options: list[int] = [12, 24, 36]
    """İhtiyaç kredisi vadeleri. Perakende taksitten (3-12 ay) ayrı: limit
    ürünlerinin yetmediği tutarlarda devreye girer."""
    retail_term_options: list[int] = [3, 6, 9, 12]
    """Perakende alışverişte (hazır limit / kart taksiti) sunulan vadeler."""
    currency: str = "TRY"

    # --- Karar motoru eşikleri (Senaryo A) -------------------------------
    # Basit ve açıklanabilir olmalı; kara kutu skor yok.
    dti_limit: float = 0.50
    """Toplam borç / gelir üst sınırı."""
    installment_to_income_limit: float = 0.30
    """Yeni taksit / gelir üst sınırı."""
    savings_rate: float = 0.30
    """Birikim planında nefes payının kenara konan oranı."""

    # --- Görsel analiz sağlayıcısı (Kişi 3 + Kişi 2) ---------------------
    vlm_provider: Literal["mock", "vllm", "gemini"] = "mock"
    """mock  : hiçbir dış çağrı yok, contracts/test-cases senaryoları döner
    vllm  : bankanın on-prem modeli — hedef mimari
    gemini: geçici gerçek model. Görselleri banka DIŞINA gönderir; yalnızca
            demo fotoğraflarıyla kullanın."""

    vlm_base_url: str = ""
    vlm_model: str = "qwen2.5-vl-7b-instruct"
    vlm_api_key: str = ""
    vlm_timeout_seconds: float = 30.0
    vlm_temperature: float = 0.1
    """Tahmin tutarlılığı yaratıcılıktan önemli."""
    vlm_max_tokens: int = 1536
    """Yapılandırılmış çıktı için ayrılan token. Restoran şeması en uzun yanıtı
    üretiyor (13 alan + ipucu listesi); 512 token yanıtı ortasından kesiyordu."""
    vlm_max_image_edge: int = 1024
    """Görselin uzun kenarı bu piksele indirilir — latency için."""
    vlm_structured_output: Literal["guided_json", "json_object", "none"] = "guided_json"
    """Sunucu guided decoding desteklemiyorsa 'json_object' veya 'none' yapın."""

    # --- Gemini (geçici) --------------------------------------------------
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-latest"
    gemini_base_url: str = "https://generativelanguage.googleapis.com"

    # --- Erişim koruması --------------------------------------------------
    app_access_token: str = ""
    """Tanımlıysa /api/* çağrıları bu token'ı ister. Gizlilik için değil, model
    kotasını korumak için: korumasız bir analiz endpoint'i herkesin bedava
    VLM proxy'si olur. Boşsa koruma kapalıdır (yerel geliştirme)."""

    # --- Oturum deposu ----------------------------------------------------
    redis_url: str = ""
    """Boşsa oturumlar bellekte tutulur (tek süreç). Serverless dağıtımda
    (Vercel) zorunlu: her istek farklı instance'a düşebilir."""

    # --- Fiyat verisi ------------------------------------------------------
    vehicle_price_table_path: str = "contracts/price-data/vehicle_prices.json"
    """Önceden üretilmiş araç fiyat tablosu (repo köküne göre). Boş/yok ise
    koddaki küçük tablo kullanılır. Üretim: backend/scripts/fiyat_tablosu_uret.py
    — web-search'lü Gemini'yle TEK SEFER çalışır, çalışma anında dış çağrı yok."""

    # --- Upload / API ----------------------------------------------------
    max_upload_mb: int = 10
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @field_validator("*", mode="before")
    @classmethod
    def _strip(cls, v):
        """Ortam değişkenlerine sızan boşluk/satır sonunu temizler.

        `echo "$X" | vercel env add` değere \n ekler. Bunun iki farklı yerde
        canını yaktığını gördük: anahtar sessizce reddedildi, model adı da
        URL'i bozdu (httpx.InvalidURL). Tek tek alan saymak yerine tüm metin
        ayarlarında temizliyoruz.
        """
        return v.strip() if isinstance(v, str) else v

    @property
    def uses_real_model(self) -> bool:
        return self.vlm_provider != "mock"

    @property
    def loan_annual_rate(self) -> float:
        """Bilgilendirme amaçlı basit yıllık oran (aylık x 12)."""
        return self.loan_monthly_rate * 12


@lru_cache
def get_settings() -> Settings:
    return Settings()
