"""Mock araç fiyat servisi.

Gerçek piyasa verisi DEĞİLDİR. Kullanıcıya her zaman "tahmini aralık" olarak sunulur
(brief'teki halüsinasyon yönetimi kuralı: tek fiyat değil aralık + kullanıcı doğrulaması).

Gerçek fiyat kaynağı bağlandığında sadece bu dosya değişir.

**Bilinmeyen model artık uydurulmuyor.** Önceden marka/model tabloda yoksa gövde
tipinin kaba aralığı aynen döndürülüyordu; Tofaş Murat 131 fotoğrafına "sıfır
1.800.000 – 3.200.000 TL" denmesinin sebebi buydu — o rakamlar "bir sedan"ın
rakamlarıydı, o aracın değil. Artık her aralık nereden geldiğini `basis` ile
söyler: `model` gerçek satır, `category` yalnızca kaba bir ipucu. Orchestrator
`category` gördüğünde fiyatı bir bilgi gibi sunmaz, kullanıcıya sorar.

Üretimi biten modellerin sıfır fiyatı **yoktur**: newMin/newMax null kalır ve
sıfır/2. el sorusu hiç sorulmaz.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass

from app.models.vehicle import PriceBasis, PriceRange, VehicleCategory

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelPrice:
    """Bir marka+model için bilinen fiyat aralıkları (TL)."""

    used_min: float
    used_max: float
    new_min: float | None = None
    new_max: float | None = None
    production_ended: int | None = None
    """Üretimin bittiği yıl. Doluysa sıfır fiyatı yoktur — o araç showroom'da yok."""

    @property
    def in_production(self) -> bool:
        return self.production_ended is None


#: (marka, model) -> bilinen fiyatlar. Anahtarlar normalize edilmiş hâlde.
_MODEL_PRICES: dict[tuple[str, str], ModelPrice] = {
    ("bmw", "3 series"): ModelPrice(1_600_000, 3_200_000, 3_450_000, 4_250_000),
    ("bmw", "5 series"): ModelPrice(2_400_000, 5_100_000, 5_900_000, 7_400_000),
    ("bmw", "x5"): ModelPrice(3_500_000, 7_800_000, 8_200_000, 10_500_000),
    ("toyota", "corolla"): ModelPrice(850_000, 1_800_000, 1_900_000, 2_400_000),
    ("toyota", "c-hr"): ModelPrice(1_200_000, 2_300_000, 2_450_000, 3_000_000),
    ("renault", "clio"): ModelPrice(550_000, 1_150_000, 1_300_000, 1_650_000),
    ("renault", "megane"): ModelPrice(700_000, 1_500_000, 1_700_000, 2_150_000),
    ("volkswagen", "golf"): ModelPrice(900_000, 1_950_000, 2_100_000, 2_700_000),
    ("volkswagen", "passat"): ModelPrice(1_300_000, 2_900_000, 3_100_000, 3_900_000),
    ("fiat", "egea"): ModelPrice(500_000, 1_050_000, 1_150_000, 1_500_000),
    ("honda", "civic"): ModelPrice(950_000, 2_100_000, 2_300_000, 2_900_000),
    ("mercedes", "c-class"): ModelPrice(1_800_000, 3_800_000, 4_100_000, 5_200_000),
    ("audi", "a3"): ModelPrice(1_400_000, 2_800_000, 3_000_000, 3_700_000),
    # --- Üretimi biten Türk klasikleri: sıfırı YOK -------------------------
    # Demo fotoğraflarında sık çıkıyorlar ve tabloda olmadıkları için "bir sedan"
    # rakamlarına düşüyorlardı.
    ("tofas", "murat 131"): ModelPrice(120_000, 450_000, production_ended=2002),
    ("tofas", "sahin"): ModelPrice(140_000, 400_000, production_ended=2007),
    ("tofas", "dogan"): ModelPrice(150_000, 450_000, production_ended=2002),
    ("tofas", "kartal"): ModelPrice(150_000, 420_000, production_ended=2002),
    ("tofas", "murat 124"): ModelPrice(200_000, 600_000, production_ended=1994),
}

#: Model bilinmiyorsa gövde tipine göre kaba aralık — yalnızca İPUCU olarak.
#: Kullanıcıya "bu aracın fiyatı" diye sunulmaz (bkz. PriceBasis.CATEGORY).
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
    "tofas": 0.45,
}

#: Modelin söylediği marka adı -> tablodaki anahtar. Murat 131 bir Fiat 131
#: lisans üretimi; model "Fiat", "Tofaş" ya da "Murat" diyebilir.
_BRAND_ALIASES: dict[str, str] = {
    "tofas": "tofas",
    "tofas fiat": "tofas",
    "murat": "tofas",
    "sahin": "tofas",
    "mercedes-benz": "mercedes",
    "vw": "volkswagen",
    "wolkswagen": "volkswagen",
}

#: Model adı varyasyonları -> tablodaki anahtar.
_MODEL_ALIASES: dict[str, str] = {
    "131": "murat 131",
    "murat131": "murat 131",
    "murat 131 sln": "murat 131",
    "124": "murat 124",
    "serie 3": "3 series",
    "3 serisi": "3 series",
    "5 serisi": "5 series",
    "c class": "c-class",
    "chr": "c-hr",
}


def _norm(value: str | None) -> str:
    """Küçük harf + Türkçe aksan sadeleştirme + fazla boşluk temizliği.

    'Tofaş' ile 'tofas', 'Murat  131' ile 'murat 131' aynı anahtara düşmeli.
    """
    if not value:
        return ""
    lowered = value.casefold()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    stripped = stripped.replace("ı", "i").replace("ğ", "g").replace("ş", "s")
    return re.sub(r"\s+", " ", stripped).strip()


def _lookup(brand: str | None, model: str | None) -> ModelPrice | None:
    """Marka+model için bilinen satırı bulur; alias ve marka hatası toleranslı."""
    b = _norm(brand)
    m = _norm(model)
    b = _BRAND_ALIASES.get(b, b)
    m = _MODEL_ALIASES.get(m, m)

    if (b, m) in _MODEL_PRICES:
        return _MODEL_PRICES[(b, m)]

    # Model adı tek başına yeterince ayırt ediciyse markadaki hatayı affet:
    # "Fiat Murat 131" de "Tofaş Murat 131" de aynı araç.
    eslesen = [fiyat for (_, model_key), fiyat in _MODEL_PRICES.items() if model_key == m]
    if len(eslesen) == 1:
        logger.info("Fiyat: marka '%s' tabloda yok, model '%s' üzerinden eşleşti.", brand, model)
        return eslesen[0]

    return None


def get_price_range(
    brand: str | None,
    model: str | None,
    category: VehicleCategory = VehicleCategory.UNKNOWN,
) -> PriceRange | None:
    """Marka/model/kategoriden fiyat aralığı üretir.

    Dönen aralık nereden geldiğini `basis` ile söyler:

    - `MODEL`    : bu araç için tabloda satır var; kullanıcıya gösterilebilir.
    - `CATEGORY` : yalnızca gövde tipinden kaba tahmin. Bu aracın fiyatı DEĞİLDİR;
      orchestrator bunu bilgi gibi sunmaz, kullanıcıya fiyatı sorar (ipucu olarak
      kullanılabilir).

    Hiçbir bilgi yoksa None döner.
    """
    bilinen = _lookup(brand, model)
    if bilinen is not None:
        return PriceRange(
            newMin=bilinen.new_min,
            newMax=bilinen.new_max,
            usedMin=bilinen.used_min,
            usedMax=bilinen.used_max,
            basis=PriceBasis.MODEL,
            productionEndedYear=bilinen.production_ended,
        )

    base = _CATEGORY_PRICES.get(category)
    if base is None:
        logger.info("Fiyat aralığı üretilemedi: brand=%s model=%s cat=%s", brand, model, category)
        return None

    factor = _BRAND_MULTIPLIERS.get(_BRAND_ALIASES.get(_norm(brand), _norm(brand)), 1.0)
    new_min, new_max, used_min, used_max = (round(v * factor, -3) for v in base)
    logger.info(
        "Fiyat: '%s %s' tabloda yok; yalnızca '%s' gövde tipi ipucu üretildi.",
        brand,
        model,
        category.value,
    )
    return PriceRange(
        newMin=new_min,
        newMax=new_max,
        usedMin=used_min,
        usedMax=used_max,
        basis=PriceBasis.CATEGORY,
    )


def midpoint(price: PriceRange, condition: str = "used") -> float | None:
    """Kredi simülasyonuna varsayılan araç fiyatı olarak verilecek orta değer."""
    if condition == "new" and price.newMin is not None and price.newMax is not None:
        return round((price.newMin + price.newMax) / 2, 2)
    if price.usedMin is not None and price.usedMax is not None:
        return round((price.usedMin + price.usedMax) / 2, 2)
    return None
