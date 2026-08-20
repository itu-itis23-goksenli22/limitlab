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
    UNKNOWN = "unknown"


class ProductClarificationField(str, Enum):
    BRAND = "brand"
    PRODUCT_NAME = "productName"
    PRICE = "price"


class ProductAnalysis(BaseModel):
    """VLM'in ürün fotoğrafı için döndürdüğü tek çıktı."""

    category: ProductCategory = ProductCategory.UNKNOWN
    brand: str | None = None
    productName: str | None = None
    attributes: list[str] = Field(default_factory=list, max_length=6)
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
    suggestedPrice: float | None = None
    """Kullanıcıya doğrulatılacak fiyat (aralığın ortası)."""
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


class UserProfileResponse(BaseModel):
    profileId: str
    displayName: str
    monthlyIncome: float
    monthlyExpenses: float
    existingMonthlyDebt: float
    totalLimit: float
    availableLimit: float
    maxLimitIncrease: float
    disposableIncome: float
