"""Araç analizi modelleri.

contracts/vehicle-analysis.schema.json dosyasının birebir Python karşılığı.
Şema değişirse burası ve frontend/src/types/contract.ts birlikte güncellenir.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, model_validator

from app.models.decision import DecisionModel


class Confidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class VehicleCategory(str, Enum):
    SEDAN = "sedan"
    SUV = "suv"
    HATCHBACK = "hatchback"
    STATION_WAGON = "station_wagon"
    PICKUP = "pickup"
    COUPE = "coupe"
    VAN = "van"
    UNKNOWN = "unknown"


class ClarificationField(str, Enum):
    BRAND = "brand"
    MODEL = "model"
    CONDITION = "condition"
    PRICE = "price"
    """Orchestrator'ın kendi sorusu (CONDITION gibi): elimizde bu modelin fiyatı
    yoksa uydurmak yerine kullanıcıdan istenir. VLM bu alanı kullanmaz."""


class PriceBasis(str, Enum):
    """Fiyat aralığının nereden geldiği — kullanıcıya nasıl sunulacağını belirler."""

    MODEL = "model"
    """Bu marka+model için gerçek veri var; gösterilebilir."""
    BRAND = "brand"
    """Model tabloda yok ama MARKANIN gerçek ilan dağılımı var. Gösterilebilir —
    uydurma değil — ama model belirsiz olduğu için fiyat yine kullanıcıya
    doğrulatılır: "bir Tofaş" çok geniş bir aralık."""
    CATEGORY = "category"
    """Yalnızca gövde tipinden kaba tahmin. Bu aracın fiyatı DEĞİLDİR; bilgi gibi
    sunulmaz, olsa olsa kullanıcıya sorarken ipucu olur."""


class VehicleCondition(str, Enum):
    NEW = "new"
    USED = "used"


class VehicleAnalysis(BaseModel):
    """VLM'in döndürdüğü tek çıktı — serbest metin yok."""

    brand: str | None = None
    model: str | None = None
    vehicleCategory: VehicleCategory = VehicleCategory.UNKNOWN
    confidence: Confidence = Confidence.LOW
    needsClarification: bool = True
    clarificationField: ClarificationField | None = None
    clarificationQuestion: str | None = None

    @model_validator(mode="after")
    def _clarification_fields_consistent(self) -> "VehicleAnalysis":
        """Şemadaki allOf kuralı: clarification alanları tutarlı olmalı."""
        if self.needsClarification:
            if self.clarificationField is None or not self.clarificationQuestion:
                raise ValueError(
                    "needsClarification=true ise clarificationField ve "
                    "clarificationQuestion dolu olmalı."
                )
        else:
            if self.clarificationField is not None or self.clarificationQuestion:
                raise ValueError(
                    "needsClarification=false ise clarification alanları null olmalı."
                )
        return self


class PriceRange(BaseModel):
    """Mock fiyat aralığı. Tek değer değil aralık — halüsinasyon yönetimi gereği."""

    newMin: float | None = None
    newMax: float | None = None
    usedMin: float | None = None
    usedMax: float | None = None
    currency: str = "TRY"
    source: str = "mock"
    basis: PriceBasis = PriceBasis.CATEGORY
    """Aralığın dayanağı. CATEGORY ise bu aracın fiyatı değil, gövde tipi ipucudur."""
    productionEndedYear: int | None = None
    """Üretimin bittiği yıl. Doluysa sıfır fiyatı yoktur; sıfır/2. el sorusu sorulmaz."""

    @property
    def has_new(self) -> bool:
        return self.newMin is not None and self.newMax is not None

    @property
    def has_used(self) -> bool:
        return self.usedMin is not None and self.usedMax is not None

    @property
    def is_trustworthy(self) -> bool:
        """Kullanıcıya gösterilebilir mi? (gerçek veriye dayanıyor mu)"""
        return self.basis in (PriceBasis.MODEL, PriceBasis.BRAND)

    @property
    def needs_confirmation(self) -> bool:
        """Tutar kullanıcıya doğrulatılmalı mı?

        Yalnızca tam model eşleşmesinde atlanır. Marka aralığı gerçek veridir ama
        model belirsizdir; kategori zaten kaba tahmindir.
        """
        return self.basis is not PriceBasis.MODEL

    @property
    def offers_both_conditions(self) -> bool:
        """Sıfır/2. el sorusunun anlamı var mı?"""
        return self.has_new and self.has_used


class VehicleAnalyzeResponse(BaseModel):
    """Frontend'in gördüğü zarf."""

    sessionId: str
    analysis: VehicleAnalysis
    price: PriceRange | None = None
    confirmedPrice: float | None = None
    """Kullanıcının doğruladığı araç fiyatı. Elimizde gerçek veri olmadığında
    kredi hesabı tahmin üzerinden değil, bu tutar üzerinden yapılır."""
    condition: VehicleCondition | None = None
    """Kullanıcının seçtiği sıfır/2. el tercihi. Arayüz kredi simülasyonunu
    bu tercihe göre fiyatlar; taşınmazsa 2. el varsayılıp yanlış tutar çıkıyordu."""
    message: str
    needsClarification: bool
    clarificationField: ClarificationField | None = None
    clarificationQuestion: str | None = None


class VehicleClarifyRequest(BaseModel):
    """Kullanıcının clarification sorusuna verdiği yanıt."""

    sessionId: str
    field: ClarificationField
    value: str = Field(min_length=1, max_length=100)


class VehicleEvaluateRequest(BaseModel):
    """Araç fiyatı ve peşinatla taşıt kredisi alabilirliği sorgusu."""

    sessionId: str | None = None
    profileId: str | None = None
    vehiclePrice: float = Field(gt=0)
    downPayment: float = Field(ge=0, default=0)


class VehicleEvaluateResponse(BaseModel):
    decision: DecisionModel
