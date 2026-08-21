"""Araç fiyat servisi.

Fiyatlar iki kaynaktan gelir:

1. `contracts/price-data/vehicle_prices.json` — script'le önceden üretilmiş tablo.
   Kayıtların bir kısmı gerçek ilan verisinden (Kaggle, ~53.500 ilan; marka+model
   bazında 25-75. persentil), geri kalanı model tahmini. Her kaydın `source`
   alanı hangisi olduğunu söyler. Çalışma anında hiçbir web/LLM çağrısı yapılmaz.
2. Koddaki çekirdek tablo — JSON yoksa ya da bir modeli kapsamıyorsa.
   JSON'daki kayıt koddaki aynı anahtarı **ezer**: gerçek veri kazanır.

Kullanıcıya her zaman "tahmini aralık" olarak sunulur (halüsinasyon yönetimi
kuralı: tek fiyat değil aralık + kullanıcı doğrulaması).

**Bilinmeyen model uydurulmaz.** Marka/model tabloda yoksa gövde tipinin kaba
aralığı döner ama `basis=CATEGORY` ile işaretlenir; orchestrator bunu "bu aracın
fiyatı" diye sunmaz, kullanıcıya sorar. Önceden bu ayrım yoktu ve Tofaş Murat 131
fotoğrafı "sıfır 1.800.000 – 3.200.000 TL" alıyordu — o rakamlar "bir sedan"ın
rakamlarıydı, o aracın değil.

Üretimi biten modellerin sıfır fiyatı **yoktur**: newMin/newMax null kalır ve
sıfır/2. el sorusu hiç sorulmaz.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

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
    source: str = "mock"
    """'gercek_ilan' ise aralık gerçek ilan verisinden türetilmiştir."""

    @property
    def in_production(self) -> bool:
        return self.production_ended is None


#: Koddaki çekirdek tablo. Üretilmiş JSON bunun üzerine biner.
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
    # İlan veri setinde yeterli örneklem yok; demo fotoğraflarında sık çıkıyorlar
    # ve tabloda olmadıkları için "bir sedan" rakamlarına düşüyorlardı.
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
    # Tabloda satırı olan Tofaş modelleri zaten oradan gelir; bu çarpan tabloda
    # olmayan diğer modeller için güvenlik ağı.
    "tofaş": 0.3,
    "tofas": 0.3,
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

def _resolve_table_path(yol_ayari: str) -> Path:
    """Fiyat tablosunun yolunu çözer — `CONTRACTS_DIR` kaçış kapısına saygı duyarak.

    Burada eskiden sabit `parents[3]` vardı; `config._find_contracts_dir()` tam
    olarak bunu ortadan kaldırmak için yazılmıştı (backend tek başına
    paketlenince depo düzeni kayboluyor). İki kök ayrı ayrı hesaplanınca
    promptlar bulunuyor ama fiyat tablosu sessizce bulunamıyordu: hata değil,
    yalnızca bir `logger.info` ve 14 satırlık çekirdek tabloya düşüş.
    """
    from app.config import CONTRACTS_DIR

    yol = Path(yol_ayari)
    if yol.is_absolute():
        return yol
    # Ayar "contracts/..." ile başlıyorsa kökü CONTRACTS_DIR'in üstünden alırız.
    if yol.parts and yol.parts[0] == CONTRACTS_DIR.name:
        return CONTRACTS_DIR.parent / yol
    return CONTRACTS_DIR / yol


def _norm(value: str | None) -> str:
    """Küçük harf + Türkçe aksan sadeleştirme + fazla boşluk temizliği.

    'Tofaş' ile 'tofas', 'Murat  131' ile 'murat 131' aynı anahtara düşmeli.
    Üretilmiş JSON'daki anahtarlar da bu fonksiyondan geçirilir.
    """
    if not value:
        return ""
    lowered = value.casefold()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    stripped = stripped.replace("ı", "i").replace("ğ", "g").replace("ş", "s")
    return re.sub(r"\s+", " ", stripped).strip()


@lru_cache
def _model_prices() -> dict[tuple[str, str], ModelPrice]:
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

    yol = _resolve_table_path(yol_ayari)
    if not yol.is_file():
        logger.info("Üretilmiş fiyat tablosu yok (%s); koddaki çekirdek kullanılıyor.", yol)
        return tablo

    try:
        veri = json.loads(yol.read_text(encoding="utf-8"))
        for kayit in veri["entries"]:
            anahtar = (_norm(kayit["brand"]), _norm(kayit["model"]))
            # Sıfır fiyatı null olabilir ve bu üretimin bitmesinden BAĞIMSIZDIR:
            # ilan setinde çoğu modelin yalnızca 2. el verisi var (213 kayıttan
            # 155'i). productionEndedYear ise ayrı bir bilgi — "showroom'da yok"
            # demek; kart onu ayrıca yazıyor.
            bitis = kayit.get("productionEndedYear")
            tablo[anahtar] = ModelPrice(
                used_min=float(kayit["usedMin"]),
                used_max=float(kayit["usedMax"]),
                new_min=_opsiyonel(kayit.get("newMin")),
                new_max=_opsiyonel(kayit.get("newMax")),
                production_ended=bitis,
                source=kayit.get("source", "mock"),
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
    yol = _resolve_table_path(yol_ayari)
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


def _lookup(brand: str | None, model: str | None) -> ModelPrice | None:
    """Marka+model için bilinen satırı bulur; alias ve marka hatası toleranslı."""
    b = _norm(brand)
    m = _norm(model)
    b = _BRAND_ALIASES.get(b, b)
    m = _MODEL_ALIASES.get(m, m)

    tablo = _model_prices()
    if (b, m) in tablo:
        return tablo[(b, m)]

    # Model adı tek başına yeterince ayırt ediciyse markadaki hatayı affet:
    # "Fiat Murat 131" de "Tofaş Murat 131" de aynı araç.
    eslesen = [fiyat for (_, model_key), fiyat in tablo.items() if model_key == m]
    if len(eslesen) == 1:
        logger.info("Fiyat: marka '%s' tabloda yok, model '%s' üzerinden eşleşti.", brand, model)
        return eslesen[0]

    return None


def _opsiyonel(value: object) -> float | None:
    return None if value is None else float(value)  # type: ignore[arg-type]


def get_price_range(
    brand: str | None,
    model: str | None,
    category: VehicleCategory = VehicleCategory.UNKNOWN,
) -> PriceRange | None:
    """Marka/model/kategoriden fiyat aralığı üretir.

    Dönen aralık nereden geldiğini `basis` ile söyler:

    - `MODEL`    : bu araç için tabloda satır var; kullanıcıya gösterilebilir.
      `source` alanı gerçek ilan verisi mi model tahmini mi olduğunu taşır.
    - `BRAND`    : model bulunamadı ama markanın gerçek ilan dağılımı var.
      Gösterilir, ama tutar yine kullanıcıya doğrulatılır.
    - `CATEGORY` : yalnızca gövde tipinden kaba tahmin. Bu aracın fiyatı DEĞİLDİR;
      orchestrator bunu bilgi gibi sunmaz, kullanıcıya fiyatı sorar.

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
            source=bilinen.source,
        )

    # Model bulunamadı. Markanın GERÇEK ilan dağılımı varsa onu kullan —
    # kategori × elle ayarlanmış çarpandan her zaman daha iyi. (VLM "Murat 131"
    # der, ilan seti "Doğan/Şahin/Kartal" tutar; marka aralığı ikisini de kurtarır.)
    marka_araligi = _brand_ranges().get(_norm(brand))
    if marka_araligi is not None:
        used_min, used_max = marka_araligi
        logger.info("Fiyat: '%s %s' modeli yok; marka ilan aralığı kullanıldı.", brand, model)
        return PriceRange(
            newMin=None,
            newMax=None,
            usedMin=used_min,
            usedMax=used_max,
            basis=PriceBasis.BRAND,
            source="gercek_ilan",
        )

    base = _CATEGORY_PRICES.get(category)
    if base is None:
        logger.info("Fiyat aralığı üretilemedi: brand=%s model=%s cat=%s", brand, model, category)
        return None

    factor = _BRAND_MULTIPLIERS.get(_BRAND_ALIASES.get(_norm(brand), _norm(brand)), 1.0)
    new_min, new_max, used_min, used_max = (round(v * factor, -3) for v in base)
    logger.info(
        "Fiyat: '%s %s' tabloda yok; yalnızca '%s' gövde tipi ipucu üretildi.",
        brand, model, category.value,
    )
    return PriceRange(
        newMin=new_min,
        newMax=new_max,
        usedMin=used_min,
        usedMax=used_max,
        basis=PriceBasis.CATEGORY,
    )

