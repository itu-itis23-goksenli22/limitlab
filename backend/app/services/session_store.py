"""Basit in-memory oturum deposu.

Prototip için yeterli: sessionId ile son analiz, fiyat ve karar saklanır; böylece
kullanıcı bir soruya yanıt verdiğinde fotoğrafı yeniden yüklemesi gerekmez.

Not: process yeniden başlarsa oturumlar kaybolur. Kalıcılık gerekirse Redis'e taşınır;
arayüz (save/get) aynı kalacak şekilde tasarlandı.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import TypeVar

from app.models.product import ProductAnalysis
from app.models.restaurant import RestaurantAnalysis
from app.models.vehicle import PriceRange, VehicleAnalysis, VehicleCondition
from app.services.decision_service import AffordabilityDecision


@dataclass
class VehicleSession:
    session_id: str
    analysis: VehicleAnalysis
    price: PriceRange | None = None
    condition: VehicleCondition | None = None
    history: list[str] = field(default_factory=list)


@dataclass
class ProductSession:
    session_id: str
    analysis: ProductAnalysis
    confirmed_price: float | None = None
    decision: AffordabilityDecision | None = None
    offer_outcome: str | None = None
    """'accept' / 'reject' / None (yanıtsız bırakıldı)."""
    notified: bool = False
    """Yarım kalan sohbet bildirimi gönderildi mi — tek seferlik olmalı."""
    history: list[str] = field(default_factory=list)


@dataclass
class RestaurantSession:
    session_id: str
    analysis: RestaurantAnalysis
    district_confirmed: bool = False
    confirmed_total: float | None = None
    decision: AffordabilityDecision | None = None
    offer_outcome: str | None = None
    notified: bool = False
    """Yarım kalan sohbet bildirimi gönderildi mi — tek seferlik olmalı."""
    history: list[str] = field(default_factory=list)


Session = VehicleSession | ProductSession | RestaurantSession
T = TypeVar("T", VehicleSession, ProductSession, RestaurantSession)

_SESSIONS: dict[str, Session] = {}

#: Senaryosu henüz bilinmeyen fotoğraflar. Kullanıcı "araç" deyince analiz edilir,
#: böylece fotoğrafı ikinci kez yüklemesi gerekmez.
_PENDING_IMAGES: dict[str, tuple[bytes, str]] = {}


def new_session_id() -> str:
    return uuid.uuid4().hex


def save(session: T) -> T:
    _SESSIONS[session.session_id] = session
    return session


def get(session_id: str) -> Session | None:
    return _SESSIONS.get(session_id)


def get_typed(session_id: str, kind: type[T]) -> T | None:
    """Oturumu yalnızca beklenen türdeyse döner (araç oturumu ürün akışına sızmasın)."""
    session = _SESSIONS.get(session_id)
    return session if isinstance(session, kind) else None


def pending_offers() -> list[ProductSession | RestaurantSession]:
    """Teklif sunulmuş ama yanıtsız bırakılmış oturumlar.

    Yarım kalan sohbet bildirimi (mock push) bu listeyi kullanacak.
    """
    return [
        s
        for s in _SESSIONS.values()
        if isinstance(s, ProductSession | RestaurantSession)
        and s.decision is not None
        and s.offer_outcome is None
    ]


def save_pending_image(session_id: str, data: bytes, filename: str) -> None:
    _PENDING_IMAGES[session_id] = (data, filename)


def take_pending_image(session_id: str | None) -> tuple[bytes, str] | None:
    """Bekleyen fotoğrafı alır ve kuyruktan düşürür."""
    if session_id is None:
        return None
    return _PENDING_IMAGES.pop(session_id, None)


def clear() -> None:
    """Testler için."""
    _SESSIONS.clear()
    _PENDING_IMAGES.clear()
