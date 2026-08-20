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


class VehicleAnalyzeResponse(BaseModel):
    """Frontend'in gördüğü zarf."""

    sessionId: str
    analysis: VehicleAnalysis
    price: PriceRange | None = None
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
