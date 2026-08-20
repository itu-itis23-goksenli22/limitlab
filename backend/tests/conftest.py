"""Test ortamı.

Testler geliştiricinin yerel `.env` dosyasından etkilenmemeli. Biri makinesinde
`VLM_PROVIDER=gemini` bıraktıysa test paketi gerçek API'yi çağırmaya başlar:
yavaşlar, para harcar ve ağ yokken kırmızıya döner. Ortam değişkeni `.env`
dosyasından öncelikli olduğu için burada sabitliyoruz.
"""

import os

os.environ["VLM_PROVIDER"] = "mock"
os.environ["GEMINI_API_KEY"] = ""
os.environ["VLM_BASE_URL"] = ""
# Testler koddaki çekirdek tabloyla koşar; üretilmiş JSON sayıları değiştirebilir.
os.environ["VEHICLE_PRICE_TABLE_PATH"] = ""

import pytest  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.services import vlm_client  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _reset_vlm_client():
    """İstemci tekil; testler arasında sızmasın."""
    vlm_client.reset_vlm_client()
    yield
    vlm_client.reset_vlm_client()
