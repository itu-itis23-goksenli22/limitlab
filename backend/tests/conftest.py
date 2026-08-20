"""Test ortamı.

Testler geliştiricinin yerel `.env` dosyasından **ve kod içindeki varsayılandan**
etkilenmemeli. Biri `VLM_PROVIDER=gemini` ya da `TEXT_PROVIDER=gemini` bıraktıysa
test paketi gerçek API'yi çağırmaya başlar: yavaşlar, para harcar ve ağ yokken
kırmızıya döner. Ortam değişkeni hem `.env`den hem sınıf varsayılanından öncelikli
olduğu için ikisini de burada sabitliyoruz.
"""

import os

os.environ["VLM_PROVIDER"] = "mock"
os.environ["TEXT_PROVIDER"] = "template"
os.environ["GEMINI_API_KEY"] = ""
os.environ["VLM_BASE_URL"] = ""
# Testler koddaki çekirdek tabloyla koşar; üretilmiş JSON sayıları değiştirebilir.
os.environ["VEHICLE_PRICE_TABLE_PATH"] = ""
os.environ["TEXT_BASE_URL"] = ""

import pytest  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.services import composer, price_service, vlm_client  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _reset_vlm_client():
    """İstemciler tekil; testler arasında sızmasın."""
    vlm_client.reset_vlm_client()
    composer.reset_composer()
    # Fiyat tablosu lru_cache'li; ayar değişen testler arasında sızmasın.
    price_service.reset_price_table()
    yield
    vlm_client.reset_vlm_client()
    composer.reset_composer()
    price_service.reset_price_table()
