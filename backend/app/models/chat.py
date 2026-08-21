"""Sohbet katmanı modelleri."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel

from app.models.decision import DecisionModel
from app.models.product import ProductAnalysis, ProductPriceRange
from app.models.restaurant import RestaurantAnalysis
from app.models.trace import TurnTrace
from app.models.vehicle import PriceRange, VehicleAnalysis, VehicleCondition


class Scenario(str, Enum):
    PRODUCT = "product"
    VEHICLE = "vehicle"
    RESTAURANT = "restaurant"


class QuickReply(BaseModel):
    """Kullanıcıya sunulan hızlı yanıt butonu."""

    label: str
    value: str


class ChatResponse(BaseModel):
    """Sohbetin tek yanıt biçimi.

    Hangi senaryoda olursak olalım arayüz aynı zarfı alır; dolu olan analiz
    alanına göre hangi kartın çizileceğine karar verir.
    """

    sessionId: str | None = None
    message: str
    scenario: Scenario | None = None

    productAnalysis: ProductAnalysis | None = None
    vehicleAnalysis: VehicleAnalysis | None = None
    restaurantAnalysis: RestaurantAnalysis | None = None
    price: PriceRange | None = None
    """Araç fiyat aralığı."""
    productPrice: ProductPriceRange | None = None
    """Ürün fiyat aralığı — emsal ilanlardan ya da statik segment tablosundan.
    Araçtakiyle aynı zarfta ayrı alan: iki senaryonun aralık biçimi farklı
    (araçta sıfır/2. el, üründe tek aralık)."""
    confirmedPrice: float | None = None
    condition: VehicleCondition | None = None
    """Araç akışında kullanıcının seçtiği sıfır/2. el tercihi."""
    estimatedTotal: float | None = None
    decision: DecisionModel | None = None

    needsClarification: bool = False
    clarificationField: str | None = None
    clarificationQuestion: str | None = None
    quickReplies: list[QuickReply] = []

    trace: TurnTrace | None = None
    """Tur izi — ürünün DEĞİL, demo panelinin alanı (bkz. services/trace.py).

    TRACE_ENABLED=false iken None. Sohbet kartları bu alanı okumaz; arayüzde
    yalnızca `.app` dışındaki izleyici paneli kullanır."""
