"""Ürün fiyat servisi — modelin hafızası yerine emsal veri.

Ürün akışında fiyat, VLM'in `estimatedPriceMin/Max` alanından geliyordu; yani
modelin eğitim verisindeki TL fiyatlarından. Enflasyon bu bilgiyi hızla eskittiği
için tahminler sistematik olarak DÜŞÜK çıkıyordu: canlı kayıtta 1.500 TL'lik bir
ayakkabı "600 – 1.200 TL" olarak sunuldu (logs/limitini-sohbet-20260821-1021.json).
Aralık, modelin markayı okuyamadığını söylemesine rağmen kesin bir bilgi gibi
yazılmıştı.

Araç tarafında bu ayrım zaten vardı (`price_service.PriceBasis`): tabloda satırı
olmayan araç için "bir sedanın fiyatı" gösterilmez, kullanıcıya sorulur. Bu modül
aynı disiplini ürüne getirir.

Kaynak sırası:

0. **Tersine görsel arama** (SerpAPI · Google Lens) -> `EXACT`.
   Fotoğrafın kendisiyle AYNI ürünün ilanları. En isabetli kaynak; yalnızca
   analiz anında (fotoğraf elimizdeyken) çalışır.
1. **Canlı emsal araması** (SerpAPI · Google Shopping TR) -> `MARKET`.
   Bugünün ilan fiyatlarının 25-75. persentili. Neden canlı: araçta satılan model
   sayısı sınırlı olduğu için tablo önceden üretilebiliyordu; perakende ürün
   evreni önceden taranamayacak kadar büyük.
2. **Statik marka/kategori tablosu** -> `BRAND` / `CATEGORY`.
   Arama kapalı, başarısız ya da yetersiz örneklemli olduğunda. Segment bazlı
   kaba aralıklar; gerçek veri DEĞİLDİR.
3. **Hiçbiri** -> `None`. Fiyat uydurulmaz, kullanıcıya sorulur.

`CATEGORY` dayanağı kullanıcıya "bu ürünün fiyatı" diye SUNULMAZ
(bkz. `ProductPriceRange.is_trustworthy`).
"""

from __future__ import annotations

import logging
import re
import unicodedata

from app.config import Settings
from app.models.vehicle import Confidence
from app.models.product import (
    ProductAnalysis,
    ProductCategory,
    ProductPriceBasis,
    ProductPriceRange,
)
from app.services import serpapi_client

logger = logging.getLogger(__name__)


#: Kategori -> Türkçe alışveriş terimi. Emsal sorgusunun çekirdeği.
_CATEGORY_TERMS: dict[ProductCategory, str] = {
    ProductCategory.SNEAKER: "spor ayakkabı",
    ProductCategory.BOOT: "bot",
    ProductCategory.FORMAL_SHOE: "klasik ayakkabı",
    ProductCategory.BAG: "çanta",
    ProductCategory.WATCH: "kol saati",
    ProductCategory.CLOTHING: "giyim",
    ProductCategory.ELECTRONICS: "elektronik",
    ProductCategory.FURNITURE: "mobilya",
    ProductCategory.HOME: "ev ürünü",
}

#: Marka -> segment. Statik tablonun tek ayar düğmesi.
#:
#: Segment markanın TÜMÜ için tek: Nike'ın ayakkabısı da tişörtü de "premium"
#: sayılır. Kabalığı bilinçli — bu tablo yalnızca canlı arama çalışmadığında
#: devreye giren yedek. Gerçek isabet emsal aramasından gelir.
_BRAND_TIERS: dict[str, str] = {
    # Yerli / uygun segment — demo fotoğraflarının çoğu bu grupta ve modelin
    # en çok yanıldığı yer burası (küresel logo yok, hafızada karşılığı yok).
    "boa": "budget", "jump": "budget", "kinetix": "budget", "lescon": "budget",
    "slazenger": "budget", "polaris": "budget", "letoon": "budget",
    "flo": "budget", "bambi": "budget", "pierre cardin": "budget",
    # Orta segment
    "skechers": "mid", "puma": "mid", "reebok": "mid", "converse": "mid",
    "vans": "mid", "new balance": "mid", "fila": "mid", "lumberjack": "mid",
    "greyder": "mid", "derimod": "mid", "inci": "mid", "nine west": "mid",
    "us polo assn": "mid", "levis": "mid", "mavi": "mid", "koton": "mid",
    "casio": "mid", "fossil": "mid",
    "ikea": "budget", "koctas": "budget", "bauhaus": "budget",
    "english home": "mid", "madame coco": "mid", "karaca": "mid",
    "bellona": "mid", "istikbal": "mid", "vitra": "premium",
    # Üst segment
    "nike": "premium", "adidas": "premium", "asics": "premium", "on": "premium",
    "hoka": "premium", "salomon": "premium", "timberland": "premium",
    "dr martens": "premium", "clarks": "premium", "hotic": "premium",
    "ecco": "premium", "geox": "premium", "michael kors": "premium",
    "furla": "premium", "longchamp": "premium", "tissot": "premium",
    "tommy hilfiger": "premium", "lacoste": "premium",
    # Lüks
    "gucci": "luxury", "prada": "luxury", "louis vuitton": "luxury",
    "chanel": "luxury", "hermes": "luxury", "balenciaga": "luxury",
    "dior": "luxury", "golden goose": "luxury", "bottega veneta": "luxury",
    "saint laurent": "luxury", "versace": "luxury", "burberry": "luxury",
    "rolex": "luxury", "omega": "luxury", "cartier": "luxury",
    "breitling": "luxury", "tag heuer": "luxury", "patek philippe": "luxury",
}

#: (kategori, segment) -> kaba TL aralığı. Gerçek veri DEĞİL; canlı arama
#: çalışmadığında kullanılan yedek. Elle ayarlanmış, geniş tutulmuş.
_TIER_PRICES: dict[tuple[ProductCategory, str], tuple[float, float]] = {
    (ProductCategory.SNEAKER, "budget"): (900, 2_500),
    (ProductCategory.SNEAKER, "mid"): (2_500, 6_000),
    (ProductCategory.SNEAKER, "premium"): (4_000, 12_000),
    (ProductCategory.SNEAKER, "luxury"): (25_000, 90_000),
    (ProductCategory.BOOT, "budget"): (1_200, 3_000),
    (ProductCategory.BOOT, "mid"): (3_000, 7_000),
    (ProductCategory.BOOT, "premium"): (7_000, 18_000),
    (ProductCategory.BOOT, "luxury"): (30_000, 120_000),
    (ProductCategory.FORMAL_SHOE, "budget"): (1_000, 2_800),
    (ProductCategory.FORMAL_SHOE, "mid"): (2_800, 6_500),
    (ProductCategory.FORMAL_SHOE, "premium"): (6_500, 18_000),
    (ProductCategory.FORMAL_SHOE, "luxury"): (30_000, 120_000),
    (ProductCategory.BAG, "budget"): (800, 2_500),
    (ProductCategory.BAG, "mid"): (2_500, 8_000),
    (ProductCategory.BAG, "premium"): (8_000, 25_000),
    (ProductCategory.BAG, "luxury"): (60_000, 500_000),
    (ProductCategory.WATCH, "budget"): (1_500, 6_000),
    (ProductCategory.WATCH, "mid"): (6_000, 25_000),
    (ProductCategory.WATCH, "premium"): (25_000, 120_000),
    (ProductCategory.WATCH, "luxury"): (200_000, 900_000),
    (ProductCategory.CLOTHING, "budget"): (500, 2_000),
    (ProductCategory.CLOTHING, "mid"): (2_000, 6_000),
    (ProductCategory.CLOTHING, "premium"): (6_000, 20_000),
    (ProductCategory.CLOTHING, "luxury"): (25_000, 200_000),
    (ProductCategory.ELECTRONICS, "budget"): (3_000, 15_000),
    (ProductCategory.ELECTRONICS, "mid"): (15_000, 45_000),
    (ProductCategory.ELECTRONICS, "premium"): (45_000, 110_000),
    (ProductCategory.ELECTRONICS, "luxury"): (110_000, 400_000),
    # Mobilya/ev: veri setinin üçte biri IKEA. Kategori yokken bunlar "unknown"a
    # düşüyor, statik yedek hiç üretilmiyor ve emsal araması da başarısız olursa
    # fiyat tamamen boş kalıyordu.
    (ProductCategory.FURNITURE, "budget"): (500, 5_000),
    (ProductCategory.FURNITURE, "mid"): (5_000, 25_000),
    (ProductCategory.FURNITURE, "premium"): (25_000, 90_000),
    (ProductCategory.FURNITURE, "luxury"): (90_000, 400_000),
    (ProductCategory.HOME, "budget"): (50, 800),
    (ProductCategory.HOME, "mid"): (800, 4_000),
    (ProductCategory.HOME, "premium"): (4_000, 20_000),
    (ProductCategory.HOME, "luxury"): (20_000, 100_000),
}

_TIER_ORDER = ("budget", "mid", "premium", "luxury")


def _norm(value: str | None) -> str:
    """Küçük harf + Türkçe aksan sadeleştirme + tek boşluk."""
    if not value:
        return ""
    lowered = value.casefold()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    stripped = stripped.replace("ı", "i").replace("ğ", "g").replace("ş", "s")
    return re.sub(r"[^\w\s]", " ", stripped)


def _brand_tier(brand: str | None) -> str | None:
    """Markanın segmenti; tabloda yoksa None (segment UYDURULMAZ)."""
    ad = " ".join(_norm(brand).split())
    if not ad:
        return None
    if ad in _BRAND_TIERS:
        return _BRAND_TIERS[ad]
    # "Nike Sportswear" -> "nike": ilk kelime de denenir.
    ilk = ad.split(" ")[0]
    return _BRAND_TIERS.get(ilk)


def build_query(analysis: ProductAnalysis) -> str | None:
    """Emsal araması için Türkçe alışveriş sorgusu üretir.

    Modelin verdiği `searchQuery` varsa o kullanılır — ne gördüğünü en iyi o
    bilir. Yoksa marka + model + kategori teriminden kurulur.

    `attributes` KASITLA kullanılmaz: modelin ürettiği "Deri ve süet garnili
    saya" gibi cümleler arama motorunda gürültü yapıyor, sonuç kümesini
    daraltıp örneklemi düşürüyor.
    """
    if analysis.searchQuery and analysis.searchQuery.strip():
        sorgu = analysis.searchQuery.strip()
        # Kullanıcı markayı sonradan söylediyse sorgu HÂLÂ markasızdır: modelin
        # ürettiği sorgu analiz anındaki bilgiyle yazıldı. Markayı eklemezsek
        # "markanı söyle" sorusu emsal aramasını hiç değiştirmez — yani soruyu
        # sormanın anlamı kalmaz.
        marka = (analysis.brand or "").strip()
        if marka and _norm(marka) not in _norm(sorgu):
            sorgu = f"{marka} {sorgu}"
        return sorgu

    parcalar = [analysis.brand, analysis.productName]
    terim = _CATEGORY_TERMS.get(analysis.category)
    if terim:
        parcalar.append(terim)

    sorgu = " ".join(p.strip() for p in parcalar if p and p.strip())
    return sorgu or None


def resolve(
    analysis: ProductAnalysis,
    settings: Settings | None = None,
    image_bytes: bytes | None = None,
) -> ProductPriceRange | None:
    """Ürün için fiyat aralığını çözer. Kaynak sırası modül docstring'inde.

    `image_bytes` verilirse ÖNCE tersine görsel arama denenir: metin sorgusu
    "benzer ürünlerin" aralığını verirken görsel arama ürünün KENDİSİNİ buluyor.
    Fotoğraf yalnızca analiz anında elimizde; oturumda saklanmıyor (bkz.
    session_store), dolayısıyla clarification turlarında metne düşülür.

    None dönmesi hata değil: "elimde bu ürünün fiyatı yok" demektir ve akış
    fiyatı kullanıcıya sorar.
    """
    from app.config import get_settings

    settings = settings or get_settings()

    if image_bytes:
        alinti = serpapi_client.lens_prices(image_bytes, settings)
        if alinti is not None:
            return ProductPriceRange(
                min=alinti.min,
                max=alinti.max,
                basis=ProductPriceBasis.EXACT,
                source="google_lens",
                sampleSize=alinti.sample_size,
                median=alinti.median,
                query=alinti.query,
            )

    sorgu = build_query(analysis)
    if sorgu:
        alinti = serpapi_client.search_prices(sorgu, settings)
        if alinti is not None:
            return ProductPriceRange(
                min=alinti.min,
                max=alinti.max,
                basis=ProductPriceBasis.MARKET,
                source="google_shopping",
                sampleSize=alinti.sample_size,
                median=alinti.median,
                query=alinti.query,
            )

    return static_range(analysis, sorgu)


def _model_estimate(analysis: ProductAnalysis) -> ProductPriceRange | None:
    """Modelin KENDİ tahmini — yalnızca ürünü gerçekten tanıdıysa.

    Bu, v1'deki hatanın geri gelmesi değil: oradaki sorun `brand=null`,
    `confidence="low"` olan bir üründe modelin yine de aralık vermesi ve o
    aralığın kesin bilgi gibi sunulmasıydı. Burada üç şart birden aranıyor —
    marka VE model okunmuş, güven "high", aralık 2 kattan dar (prompt kural 6).
    O noktada modelin tahmini, marka segment bandından ("bir Nike" = 4.000-12.000 TL)
    belirgin biçimde daha iyidir; onu atıp bandı göstermek isabeti düşürür.

    Emsal araması çalışıyorsa buraya hiç gelinmez — canlı ilan her koşulda önce gelir.
    """
    if analysis.confidence is not Confidence.HIGH:
        return None
    if not (analysis.brand and analysis.productName):
        return None

    alt, ust = analysis.estimatedPriceMin, analysis.estimatedPriceMax
    if alt is None or ust is None or alt <= 0:
        return None
    if analysis.price_spread is None or analysis.price_spread > 2:
        return None

    logger.info(
        "Fiyat: '%s %s' emsali yok; modelin kendi tahmini kullanıldı.",
        analysis.brand, analysis.productName,
    )
    return ProductPriceRange(
        min=alt, max=ust, basis=ProductPriceBasis.MODEL, source="model_tahmini"
    )


def static_range(
    analysis: ProductAnalysis, query: str | None = None
) -> ProductPriceRange | None:
    """Canlı arama yokken kullanılan yedek aralık.

    Sıra: modelin kesin tanıdığı ürün (`MODEL`) -> marka segmenti (`BRAND`) ->
    kategorinin tüm segmentlerini kapsayan geniş aralık (`CATEGORY`).
    `CATEGORY` kullanıcıya fiyat diye gösterilmez.
    """
    category, brand = analysis.category, analysis.brand
    if category is ProductCategory.UNKNOWN:
        return None

    if (kendi := _model_estimate(analysis)) is not None:
        return kendi

    tier = _brand_tier(brand)
    if tier is not None:
        aralik = _TIER_PRICES.get((category, tier))
        if aralik is not None:
            logger.info(
                "Fiyat: '%s' emsali yok; '%s' segment tablosu kullanıldı.", brand, tier
            )
            return ProductPriceRange(
                min=aralik[0],
                max=aralik[1],
                basis=ProductPriceBasis.BRAND,
                query=query,
            )

    # Marka bilinmiyor: kategorinin en ucuzundan en pahalısına kadar dürüst
    # ama geniş bir aralık. Bilgi diye sunulmaz, yalnızca soru sorarken ipucu.
    kapsam = [_TIER_PRICES[(category, t)] for t in _TIER_ORDER if (category, t) in _TIER_PRICES]
    if not kapsam:
        return None

    logger.info("Fiyat: '%s' için yalnızca kategori aralığı üretildi.", category.value)
    return ProductPriceRange(
        min=min(a[0] for a in kapsam),
        max=max(a[1] for a in kapsam),
        basis=ProductPriceBasis.CATEGORY,
        query=query,
    )
