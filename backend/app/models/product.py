"""Ürün (Senaryo A) modelleri.

contracts/product-analysis.schema.json dosyasının Python karşılığı + orchestrator
zarfı ve karar motoru çıktısının API gösterimi.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, model_validator

from app.models.decision import DecisionModel
from app.models.vehicle import Confidence


class ProductCategory(str, Enum):
    SNEAKER = "sneaker"
    BOOT = "boot"
    FORMAL_SHOE = "formal_shoe"
    BAG = "bag"
    WATCH = "watch"
    CLOTHING = "clothing"
    ELECTRONICS = "electronics"
    FURNITURE = "furniture"
    """Mobilya: masa, sandalye, dolap, kitaplık, koltuk."""
    HOME = "home"
    """Ev ürünü: tekstil, mutfak eşyası, saklama, dekor, aydınlatma."""
    UNKNOWN = "unknown"


class ProductPriceBasis(str, Enum):
    """Fiyat aralığının nereden geldiği — kullanıcıya nasıl sunulacağını belirler.

    Araç tarafındaki `PriceBasis` ile aynı fikir: aralığın dayanağı ne kadar
    sağlamsa kullanıcıya o kadar iddialı sunulur. Ürün akışında bu ayrım yoktu
    ve modelin hafızasından çıkan tahmin "bu ürünün fiyatı" diye sunuluyordu.
    """

    EXACT = "exact"
    """Tersine görsel aramayla (Google Lens) AYNI ürünün ilanları bulundu.
    En sağlam kaynak: benzer ürünün değil, bu ürünün bugünkü fiyatı."""
    MARKET = "market"
    """Canlı emsal ilanlardan (Google Shopping metin sorgusu) türetildi.
    Benzer ürünlerin aralığı — bu ürünün kendisi değil."""
    MODEL = "model"
    """Bu marka+model için statik tabloda satır var."""
    BRAND = "brand"
    """Model bilinmiyor ama markanın segmenti biliniyor. Gösterilebilir —
    uydurma değil — ama fiyat yine kullanıcıya doğrulatılır."""
    CATEGORY = "category"
    """Yalnızca ürün kategorisinden kaba aralık. Bu ürünün fiyatı DEĞİLDİR;
    bilgi gibi sunulmaz, olsa olsa kullanıcıya sorarken ipucu olur."""


class ProductPriceRange(BaseModel):
    """Ürün için çözülmüş fiyat aralığı. Tek değer değil aralık."""

    min: float = Field(ge=0)
    max: float = Field(ge=0)
    currency: str = "TRY"
    basis: ProductPriceBasis = ProductPriceBasis.CATEGORY
    source: str = "tahmin"
    """'google_shopping' ise aralık gerçek ilan verisinden türetilmiştir."""
    sampleSize: int | None = None
    """Emsal ilan sayısı (yalnızca MARKET)."""
    median: float | None = None
    """İlan fiyatlarının medyanı (yalnızca MARKET). İzleyicide gösterilir.

    Tek tutar olarak medyan DENENDİ ve bırakıldı: 21 vakalık ölçümde orta
    noktadan daha iyi çıkmadı (ayrılmış örneklemde %35'e karşı %30). Dağılımın
    sağa çarpık olduğu varsayımı veriyle doğrulanmadı; alan yalnızca şeffaflık
    için duruyor."""
    query: str | None = None
    """Emsal araması için kullanılan sorgu — izleyicide gösterilir."""

    @model_validator(mode="after")
    def _ordered(self) -> "ProductPriceRange":
        if self.min > self.max:
            raise ValueError("min, max'ten büyük olamaz.")
        return self

    @property
    def is_trustworthy(self) -> bool:
        """Kullanıcıya "bu ürünün fiyatı" diye gösterilebilir mi?

        CATEGORY dışarıda: o aralık "bir spor ayakkabı"nın aralığıdır, bu
        ayakkabının değil. Canlı kayıtta 1.500 TL'lik ayakkabıya "600-1.200 TL"
        denmesinin sebebi tam olarak bu ayrımın olmamasıydı.
        """
        return self.basis is not ProductPriceBasis.CATEGORY

    @property
    def midpoint(self) -> float:
        """Aralığın ortası. Emsal verisi varken `point` bunu KULLANMAZ."""
        return round((self.min + self.max) / 2, 2)

    @property
    def point(self) -> float:
        """Kullanıcıya "yaklaşık şu kadar, doğru mu?" diye sorulacak tek tutar.

        Dayanağa göre değişir, çünkü örneklemin anlamı değişiyor:

        - `EXACT`: ilanlar AYNI ürünün farklı satıcıları. Medyan burada "tipik
          raf fiyatı" demek ve orta noktadan iyi (BA0354'te medyan +%10, orta
          nokta +%19).
        - Diğerleri: örneklem "benzer ürünler"; medyan gürültü. Ayrılmış
          örneklemde medyan %38, orta nokta %29 sapma verdi.
        """
        if self.basis is ProductPriceBasis.EXACT and self.median is not None:
            return self.median
        return self.midpoint


class ProductClarificationField(str, Enum):
    BRAND = "brand"
    PRODUCT_NAME = "productName"
    PRICE = "price"


class ProductAnalysis(BaseModel):
    """VLM'in ürün fotoğrafı için döndürdüğü tek çıktı.

    `estimatedPriceMin/Max` artık kullanıcıya gösterilen fiyat DEĞİLDİR: modelin
    kendi tahminidir ve yalnızca izleyicide/karşılaştırmada durur. Gösterilen
    aralık `ProductAnalyzeResponse.price` alanından gelir ve emsal ilanlara
    dayanır (bkz. services/product_price_service.py).
    """

    category: ProductCategory = ProductCategory.UNKNOWN
    brand: str | None = None
    productName: str | None = None
    attributes: list[str] = Field(default_factory=list, max_length=6)
    searchQuery: str | None = Field(default=None, max_length=120)
    """Bu ürünü Türkiye'de aratmak için kısa alışveriş sorgusu.

    Fiyatı artık model değil emsal araması belirliyor (bkz.
    services/product_price_service.py); modelden istenen şey ne gördüğünü
    ARATILABİLİR biçimde yazması. Boşsa sorgu marka+model+kategoriden kurulur."""
    estimatedPriceMin: float | None = Field(default=None, ge=0)
    estimatedPriceMax: float | None = Field(default=None, ge=0)
    confidence: Confidence = Confidence.LOW
    needsClarification: bool = True
    clarificationField: ProductClarificationField | None = None
    clarificationQuestion: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "ProductAnalysis":
        if self.needsClarification:
            if self.clarificationField is None or not self.clarificationQuestion:
                raise ValueError(
                    "needsClarification=true ise clarification alanları dolu olmalı."
                )
        elif self.clarificationField is not None or self.clarificationQuestion:
            raise ValueError(
                "needsClarification=false ise clarification alanları null olmalı."
            )

        lo, hi = self.estimatedPriceMin, self.estimatedPriceMax
        if (lo is None) != (hi is None):
            raise ValueError("Fiyat aralığının iki ucu birlikte verilmeli.")
        if lo is not None and hi is not None and lo >= hi:
            raise ValueError("estimatedPriceMin, estimatedPriceMax'ten küçük olmalı.")
        return self

    @property
    def display_name(self) -> str:
        return " ".join(filter(None, [self.brand, self.productName])) or "Bu ürün"

    @property
    def price_spread(self) -> float | None:
        """Fiyat aralığının genişliği: üst sınır / alt sınır. Aralık yoksa None."""
        if not self.estimatedPriceMin or self.estimatedPriceMax is None:
            return None
        return self.estimatedPriceMax / self.estimatedPriceMin

    @property
    def price_midpoint(self) -> float | None:
        if self.estimatedPriceMin is None or self.estimatedPriceMax is None:
            return None
        return round((self.estimatedPriceMin + self.estimatedPriceMax) / 2, 2)


# --- Zarflar -----------------------------------------------------------


class ProductAnalyzeResponse(BaseModel):
    sessionId: str
    analysis: ProductAnalysis
    message: str
    needsClarification: bool
    clarificationField: ProductClarificationField | None = None
    clarificationQuestion: str | None = None
    price: ProductPriceRange | None = None
    """Çözülmüş fiyat aralığı. Modelin `analysis.estimatedPrice*` tahmini değil:
    önce canlı emsal araması, sonra statik tablo. Dayanağı `basis` söyler."""
    suggestedPrice: float | None = None
    """Kullanıcıya doğrulatılacak fiyat (aralığın ortası). Yalnızca aralık
    güvenilirse dolu; değilse kullanıcıdan fiyatı yazması istenir."""
    decision: DecisionModel | None = None


class ProductClarifyRequest(BaseModel):
    sessionId: str
    field: ProductClarificationField
    value: str = Field(min_length=1, max_length=100)


class PriceConfirmRequest(BaseModel):
    sessionId: str
    price: float = Field(gt=0, le=100_000_000, description="Kullanıcının doğruladığı fiyat (TL)")


class OfferAction(str, Enum):
    ACCEPT = "accept"
    REJECT = "reject"


class OfferDecisionRequest(BaseModel):
    sessionId: str
    offerType: str
    action: OfferAction


class OfferDecisionResponse(BaseModel):
    sessionId: str
    message: str
    action: OfferAction
