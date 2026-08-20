"""Mock araç fiyat servisi.

Gerçek piyasa verisi DEĞİLDİR. Kullanıcıya her zaman "tahmini aralık" olarak sunulur
(brief'teki halüsinasyon yönetimi kuralı: tek fiyat değil aralık + kullanıcı doğrulaması).

Gerçek fiyat kaynağı bağlandığında sadece bu dosya değişir.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path

from app.models.vehicle import PriceRange, VehicleCategory

logger = logging.getLogger(__name__)

#: (marka, model) -> (sıfır min, sıfır max, 2.el min, 2.el max) — TL
_MODEL_PRICES: dict[tuple[str, str], tuple[float, float, float, float]] = {
    ("bmw", "3 series"): (3_450_000, 4_250_000, 1_600_000, 3_200_000),
    ("bmw", "5 series"): (5_900_000, 7_400_000, 2_400_000, 5_100_000),
    ("bmw", "x5"): (8_200_000, 10_500_000, 3_500_000, 7_800_000),
    ("toyota", "corolla"): (1_900_000, 2_400_000, 850_000, 1_800_000),
    ("toyota", "c-hr"): (2_450_000, 3_000_000, 1_200_000, 2_300_000),
    ("renault", "clio"): (1_300_000, 1_650_000, 550_000, 1_150_000),
    ("renault", "megane"): (1_700_000, 2_150_000, 700_000, 1_500_000),
    ("volkswagen", "golf"): (2_100_000, 2_700_000, 900_000, 1_950_000),
    ("volkswagen", "passat"): (3_100_000, 3_900_000, 1_300_000, 2_900_000),
    ("fiat", "egea"): (1_150_000, 1_500_000, 500_000, 1_050_000),
    ("honda", "civic"): (2_300_000, 2_900_000, 950_000, 2_100_000),
    ("mercedes", "c-class"): (4_100_000, 5_200_000, 1_800_000, 3_800_000),
    ("audi", "a3"): (3_000_000, 3_700_000, 1_400_000, 2_800_000),
}

#: Model bilinmiyorsa gövde tipine göre kaba aralık
_CATEGORY_PRICES: dict[VehicleCategory, tuple[float, float, float, float]] = {
    VehicleCategory.HATCHBACK: (1_200_000, 2_000_000, 500_000, 1_400_000),
    VehicleCategory.SEDAN: (1_800_000, 3_200_000, 750_000, 2_200_000),
    VehicleCategory.STATION_WAGON: (2_000_000, 3_400_000, 850_000, 2_400_000),
    VehicleCategory.SUV: (2_500_000, 5_000_000, 1_000_000, 3_500_000),
    VehicleCategory.COUPE: (3_000_000, 6_000_000, 1_200_000, 4_000_000),
    VehicleCategory.PICKUP: (2_200_000, 3_800_000, 900_000, 2_600_000),
    VehicleCategory.VAN: (1_900_000, 3_200_000, 800_000, 2_200_000),
}

#: Marka biliniyor ama model bilinmiyorsa kategori aralığına uygulanacak çarpan
_BRAND_MULTIPLIERS: dict[str, float] = {
    "bmw": 1.6,
    "mercedes": 1.6,
    "audi": 1.5,
    "volkswagen": 1.15,
    "honda": 1.05,
    "toyota": 1.05,
    "renault": 0.85,
    "fiat": 0.8,
    "dacia": 0.75,
    # Lüks / spor segment: model bilinmediğinde bile kategori aralığı bu
    # markalar için fena halde düşük kalıyordu (çarpansız = 1.0). Kaba ama
    # "Porsche'yi Renault fiyatına göstermek"ten çok daha doğru.
    "porsche": 4.5,
    "ferrari": 12.0,
    "lamborghini": 12.0,
    "bentley": 12.0,
    "maserati": 4.0,
    "land rover": 3.2,
    "jaguar": 2.6,
    "volvo": 1.8,
    "tesla": 1.6,
    # Eski / üretimi durmuş yerli klasikler: çarpansız (1.0) kategori aralığı
    # bunları modern sıfır sedan parasına fiyatlandırıyordu (örn. Tofaş Murat 131
    # canlıda 120.000-450.000 TL yerine milyonlarca TL gösteriyordu).
    "tofaş": 0.3,
    "tofas": 0.3,
}


_REPO_ROOT = Path(__file__).resolve().parents[3]


@lru_cache
def _model_prices() -> dict[tuple[str, str], tuple[float | None, float | None, float, float]]:
    """Fiyat tablosu: koddaki çekirdek + varsa önceden üretilmiş JSON.

    JSON, script'le tek sefer üretilir (bkz. config.vehicle_price_table_path);
    çalışma anında hiçbir web/LLM çağrısı yapılmaz. JSON'daki kayıtlar koddaki
    aynı anahtarı ezer — güncel/gerçek veri kazanır.
    """
    from app.config import get_settings

    tablo = dict(_MODEL_PRICES)
    yol_ayari = get_settings().vehicle_price_table_path
    if not yol_ayari:
        return tablo

    yol = Path(yol_ayari)
    if not yol.is_absolute():
        yol = _REPO_ROOT / yol
    if not yol.is_file():
        logger.info("Üretilmiş fiyat tablosu yok (%s); koddaki çekirdek kullanılıyor.", yol)
        return tablo

    try:
        veri = json.loads(yol.read_text(encoding="utf-8"))
        for kayit in veri["entries"]:
            anahtar = (_norm(kayit["brand"]), _norm(kayit["model"]))
            # Sıfır fiyatı null olabilir: üretimi durmuş modelde (Tofaş Doğan,
            # Şahin...) sıfır fiyatı diye bir şey yoktur. 2. el zorunlu.
            tablo[anahtar] = (
                _opsiyonel(kayit.get("newMin")), _opsiyonel(kayit.get("newMax")),
                float(kayit["usedMin"]), float(kayit["usedMax"]),
            )
        logger.info(
            "Fiyat tablosu yüklendi: %d kayıt (%s, üretim: %s)",
            len(veri["entries"]), yol.name, veri.get("generatedAt", "?"),
        )
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("Fiyat tablosu okunamadı (%s); koddaki çekirdek kullanılıyor.", exc)
    return tablo


@lru_cache
def _brand_ranges() -> dict[str, tuple[float, float]]:
    """Marka düzeyi 2. el aralığı (gerçek ilan dağılımından, 25-75. persentil).

    Model tabloda bulunamadığında kategori × elle ayarlanmış çarpandan ÖNCE
    denenir: markanın kendi ilan dağılımı her zaman daha iyi bir tahmindir.
    """
    from app.config import get_settings

    yol_ayari = get_settings().vehicle_price_table_path
    if not yol_ayari:
        return {}
    yol = Path(yol_ayari)
    if not yol.is_absolute():
        yol = _REPO_ROOT / yol
    if not yol.is_file():
        return {}
    try:
        veri = json.loads(yol.read_text(encoding="utf-8"))
        return {
            _norm(k["brand"]): (float(k["usedMin"]), float(k["usedMax"]))
            for k in veri.get("brands", [])
        }
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("Marka aralıkları okunamadı (%s).", exc)
        return {}


def reset_price_table() -> None:
    """Testler için."""
    _model_prices.cache_clear()
    _brand_ranges.cache_clear()


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def _opsiyonel(value: object) -> float | None:
    return None if value is None else float(value)  # type: ignore[arg-type]


def get_price_range(
    brand: str | None,
    model: str | None,
    category: VehicleCategory = VehicleCategory.UNKNOWN,
) -> PriceRange | None:
    """Marka/model/kategoriden mock fiyat aralığı üretir.

    Hiçbir bilgi yoksa None döner — orchestrator bu durumda fiyat göstermez,
    önce kullanıcıya soru sorar.
    """
    tablo = _model_prices()
    key = (_norm(brand), _norm(model))
    if key in tablo:
        new_min, new_max, used_min, used_max = tablo[key]
        return PriceRange(
            newMin=new_min, newMax=new_max, usedMin=used_min, usedMax=used_max
        )

    # Model bulunamadı. Markanın GERÇEK ilan dağılımı varsa onu kullan —
    # kategori × elle ayarlanmış çarpandan her zaman daha iyi. (VLM "Murat 131"
    # der, ilan seti "Doğan/Şahin/Kartal" tutar; marka aralığı ikisini de kurtarır.)
    marka_araligi = _brand_ranges().get(_norm(brand))
    if marka_araligi is not None:
        used_min, used_max = marka_araligi
        return PriceRange(newMin=None, newMax=None, usedMin=used_min, usedMax=used_max)

    base = _CATEGORY_PRICES.get(category)
    if base is None:
        logger.info("Fiyat aralığı üretilemedi: brand=%s model=%s cat=%s", brand, model, category)
        return None

    factor = _BRAND_MULTIPLIERS.get(_norm(brand), 1.0)
    new_min, new_max, used_min, used_max = (round(v * factor, -3) for v in base)
    return PriceRange(
        newMin=new_min, newMax=new_max, usedMin=used_min, usedMax=used_max
    )


def midpoint(price: PriceRange, condition: str = "used") -> float | None:
    """Kredi simülasyonuna varsayılan araç fiyatı olarak verilecek orta değer."""
    if condition == "new" and price.newMin is not None and price.newMax is not None:
        return round((price.newMin + price.newMax) / 2, 2)
    if price.usedMin is not None and price.usedMax is not None:
        return round((price.usedMin + price.usedMax) / 2, 2)
    return None
