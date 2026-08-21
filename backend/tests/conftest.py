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
os.environ["INTENT_PROVIDER"] = "rule"
os.environ["GEMINI_API_KEY"] = ""
os.environ["VLM_BASE_URL"] = ""
# Testler koddaki çekirdek tabloyla koşar; üretilmiş JSON sayıları değiştirebilir.
os.environ["VEHICLE_PRICE_TABLE_PATH"] = ""
# Emsal fiyat araması kapalı: anahtar tanımlıyken paket gerçek SerpAPI'yi
# çağırıyor, kota harcıyor ve sonuçlar piyasayla birlikte değiştiği için testler
# oynak hâle geliyor. Aramanın kendisi test_product_price_service.py içinde
# httpx.MockTransport ile ayrıca sınanıyor.
os.environ["SERPAPI_API_KEY"] = ""
os.environ["TEXT_BASE_URL"] = ""
# Oturumlar bellekte tutulsun: paketin diske oturum dosyası bırakmasına gerek
# yok ve testler birbirinin oturumunu görmemeli.
os.environ["SESSION_STORE_PATH"] = ""

import pytest  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.services import (  # noqa: E402
    composer,
    intent_classifier,
    price_service,
    serpapi_client,
    vlm_client,
)

get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _reset_vlm_client():
    """İstemciler tekil; testler arasında sızmasın."""
    vlm_client.reset_vlm_client()
    composer.reset_composer()
    intent_classifier.reset_classifier()
    # Fiyat tablosu lru_cache'li; ayar değişen testler arasında sızmasın.
    price_service.reset_price_table()
    serpapi_client.reset_cache()
    yield
    vlm_client.reset_vlm_client()
    composer.reset_composer()
    intent_classifier.reset_classifier()
    price_service.reset_price_table()
    serpapi_client.reset_cache()
