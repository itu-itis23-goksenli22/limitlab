"""Restoran (Senaryo B) modelleri.

contracts/restaurant-analysis.schema.json dosyasının Python karşılığı.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, model_validator

from app.models.decision import DecisionModel
from app.models.vehicle import Confidence


class VenueType(str, Enum):
    RESTAURANT = "restaurant"
    CAFE = "cafe"
    BAR = "bar"
    STREET_FOOD = "street_food"
    FINE_DINING = "fine_dining"
    UNKNOWN = "unknown"


class PriceTier(str, Enum):
    BUDGET = "budget"
    MID = "mid"
    PREMIUM = "premium"
    UNKNOWN = "unknown"


class RestaurantClarificationField(str, Enum):
    VENUE = "venue"
    DISTRICT = "district"
    PEOPLE = "people"
    PRICE = "price"


class RestaurantAnalysis(BaseModel):
    venueType: VenueType = VenueType.UNKNOWN
    venueName: str | None = None
    district: str | None = None
    cuisine: str | None = None
    priceTier: PriceTier = PriceTier.UNKNOWN
    peopleCount: int | None = Field(default=None, ge=1, le=20)
    perPersonMin: float | None = None
    perPersonMax: float | None = None
    clues: list[str] = Field(default_factory=list, max_length=6)
    confidence: Confidence = Confidence.LOW
    needsClarification: bool = True
    clarificationField: RestaurantClarificationField | None = None
    clarificationQuestion: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "RestaurantAnalysis":
        if self.needsClarification:
            if self.clarificationField is None or not self.clarificationQuestion:
                raise ValueError(
                    "needsClarification=true ise clarification alanları dolu olmalı."
                )
        elif self.clarificationField is not None or self.clarificationQuestion:
            raise ValueError(
                "needsClarification=false ise clarification alanları null olmalı."
            )

        lo, hi = self.perPersonMin, self.perPersonMax
        if (lo is None) != (hi is None):
            raise ValueError("Kişi başı aralığın iki ucu birlikte verilmeli.")
        if lo is not None and hi is not None and lo >= hi:
            raise ValueError("perPersonMin, perPersonMax'ten küçük olmalı.")
        return self

    @property
    def display_name(self) -> str:
        return self.venueName or "Bu mekân"

    @property
    def per_person_midpoint(self) -> float | None:
        if self.perPersonMin is None or self.perPersonMax is None:
            return None
        return round((self.perPersonMin + self.perPersonMax) / 2, 2)


class RestaurantAnalyzeResponse(BaseModel):
    sessionId: str
    analysis: RestaurantAnalysis
    message: str
    needsClarification: bool
    clarificationField: RestaurantClarificationField | None = None
    clarificationQuestion: str | None = None
    suggestedDistrict: str | None = None
    estimatedTotal: float | None = None
    """Kişi sayısı × kişi başı ortalama."""
    decision: DecisionModel | None = None


class RestaurantClarifyRequest(BaseModel):
    sessionId: str
    field: RestaurantClarificationField
    value: str = Field(min_length=1, max_length=100)


class BillConfirmRequest(BaseModel):
    sessionId: str
    total: float = Field(gt=0, le=1_000_000, description="Doğrulanan toplam hesap (TL)")
