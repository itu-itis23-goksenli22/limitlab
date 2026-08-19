"""Semt bazlı mock restoran fiyat servisi.

Gerçek veri DEĞİLDİR. Kişi başı ortalamalar semt ve fiyat segmentine göre kaba
aralıklardır; kullanıcıya her zaman "tahmini aralık" olarak sunulur.

Gerçek kaynak (POS verisi, semt ortalamaları) bağlandığında sadece bu dosya değişir.
"""

from __future__ import annotations

import logging

from app.models.restaurant import PriceTier, VenueType

logger = logging.getLogger(__name__)

#: Semt çarpanı — İstanbul semtleri arasındaki fiyat farkı
_DISTRICT_MULTIPLIERS: dict[str, float] = {
    "bebek": 2.2,
    "etiler": 2.0,
    "nişantaşı": 1.9,
    "nisantasi": 1.9,
    "karaköy": 1.5,
    "karakoy": 1.5,
    "beşiktaş": 1.2,
    "besiktas": 1.2,
    "kadıköy": 1.0,
    "kadikoy": 1.0,
    "moda": 1.15,
    "beyoğlu": 1.1,
    "beyoglu": 1.1,
    "üsküdar": 0.9,
    "uskudar": 0.9,
    "bakırköy": 0.9,
    "bakirkoy": 0.9,
}

#: (mekân tipi, segment) -> kişi başı taban aralık (TL), Kadıköy referans
_BASE_PER_PERSON: dict[tuple[VenueType, PriceTier], tuple[float, float]] = {
    (VenueType.STREET_FOOD, PriceTier.BUDGET): (120, 220),
    (VenueType.STREET_FOOD, PriceTier.MID): (180, 300),
    (VenueType.CAFE, PriceTier.BUDGET): (200, 350),
    (VenueType.CAFE, PriceTier.MID): (400, 700),
    (VenueType.CAFE, PriceTier.PREMIUM): (700, 1200),
    (VenueType.RESTAURANT, PriceTier.BUDGET): (300, 500),
    (VenueType.RESTAURANT, PriceTier.MID): (600, 950),
    (VenueType.RESTAURANT, PriceTier.PREMIUM): (1200, 2000),
    (VenueType.BAR, PriceTier.MID): (700, 1200),
    (VenueType.BAR, PriceTier.PREMIUM): (1300, 2200),
    (VenueType.FINE_DINING, PriceTier.PREMIUM): (2500, 4000),
    (VenueType.FINE_DINING, PriceTier.MID): (1500, 2500),
}


def get_per_person_range(
    venue_type: VenueType,
    price_tier: PriceTier,
    district: str | None = None,
) -> tuple[float, float] | None:
    """Mekân tipi, segment ve semtten kişi başı tahmini aralık üretir."""
    taban = _BASE_PER_PERSON.get((venue_type, price_tier))
    if taban is None:
        logger.info(
            "Kişi başı aralık üretilemedi: tip=%s segment=%s", venue_type, price_tier
        )
        return None

    carpan = _DISTRICT_MULTIPLIERS.get((district or "").strip().lower(), 1.0)
    return round(taban[0] * carpan, -1), round(taban[1] * carpan, -1)


def known_districts() -> list[str]:
    """Arayüzün hızlı yanıt butonlarında göstereceği semtler."""
    return ["Kadıköy", "Beşiktaş", "Beyoğlu", "Nişantaşı", "Bebek", "Üsküdar"]
