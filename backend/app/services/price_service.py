"""Mock araç fiyat servisi.

Gerçek piyasa verisi DEĞİLDİR. Kullanıcıya her zaman "tahmini aralık" olarak sunulur
(brief'teki halüsinasyon yönetimi kuralı: tek fiyat değil aralık + kullanıcı doğrulaması).

Gerçek fiyat kaynağı bağlandığında sadece bu dosya değişir.
"""

from __future__ import annotations

import logging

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
}


def _norm(value: str | None) -> str:
    return (value or "").strip().lower()


def get_price_range(
    brand: str | None,
    model: str | None,
    category: VehicleCategory = VehicleCategory.UNKNOWN,
) -> PriceRange | None:
    """Marka/model/kategoriden mock fiyat aralığı üretir.

    Hiçbir bilgi yoksa None döner — orchestrator bu durumda fiyat göstermez,
    önce kullanıcıya soru sorar.
    """
    key = (_norm(brand), _norm(model))
    if key in _MODEL_PRICES:
        new_min, new_max, used_min, used_max = _MODEL_PRICES[key]
        return PriceRange(
            newMin=new_min, newMax=new_max, usedMin=used_min, usedMax=used_max
        )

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
