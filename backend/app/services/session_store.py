"""Basit in-memory oturum deposu.

Prototip için yeterli: sessionId ile son analiz, fiyat ve karar saklanır; böylece
kullanıcı bir soruya yanıt verdiğinde fotoğrafı yeniden yüklemesi gerekmez.

Not: process yeniden başlarsa oturumlar kaybolur. Kalıcılık gerekirse Redis'e taşınır;
arayüz (save/get) aynı kalacak şekilde tasarlandı.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import TypeVar

from app.models.product import ProductAnalysis
from app.models.restaurant import RestaurantAnalysis
from app.models.vehicle import PriceRange, VehicleAnalysis, VehicleCondition
from app.services.decision_service import AffordabilityDecision

logger = logging.getLogger(__name__)

#: Oturumlar bu süre sonunda düşer. Prototipte process ömrü boyunca birikmesinler:
#: bekleyen fotoğraflar ham bayt tutuyor (10 MB'a kadar) ve kullanıcı senaryo
#: sorusunu hiç yanıtlamayabilir.
SESSION_TTL_SECONDS = 60 * 60
#: Sert tavan — TTL dolmadan da bellek sınırsız büyümesin.
MAX_SESSIONS = 500


@dataclass
class VehicleSession:
    session_id: str
    analysis: VehicleAnalysis
    price: PriceRange | None = None
    confirmed_price: float | None = None
    condition: VehicleCondition | None = None
    history: list[str] = field(default_factory=list)
    touched_at: float = field(default_factory=time.monotonic)
    """Son erişim; TTL bunun üzerinden hesaplanır."""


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
    touched_at: float = field(default_factory=time.monotonic)
    """Son erişim; TTL bunun üzerinden hesaplanır."""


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
    touched_at: float = field(default_factory=time.monotonic)
    """Son erişim; TTL bunun üzerinden hesaplanır."""


Session = VehicleSession | ProductSession | RestaurantSession
T = TypeVar("T", VehicleSession, ProductSession, RestaurantSession)

OfferSession = ProductSession | RestaurantSession
"""Teklif sunulabilen oturumlar — ürün ve restoran akışları aynı teklif ucunu kullanır."""

_SESSIONS: dict[str, Session] = {}

#: Senaryosu henüz bilinmeyen fotoğraflar. Kullanıcı "araç" deyince analiz edilir,
#: böylece fotoğrafı ikinci kez yüklemesi gerekmez.
_PENDING_IMAGES: dict[str, tuple[bytes, float]] = {}
_PENDING_FILENAMES: dict[str, str] = {}


def new_session_id() -> str:
    return uuid.uuid4().hex


def _evict() -> None:
    """Süresi dolmuş oturumları ve bekleyen fotoğrafları düşürür."""
    simdi = time.monotonic()

    bayat = [k for k, s in _SESSIONS.items() if simdi - s.touched_at > SESSION_TTL_SECONDS]
    for k in bayat:
        del _SESSIONS[k]

    bayat_foto = [k for k, (_, ts) in _PENDING_IMAGES.items() if simdi - ts > SESSION_TTL_SECONDS]
    for k in bayat_foto:
        _PENDING_IMAGES.pop(k, None)
        _PENDING_FILENAMES.pop(k, None)

    if bayat or bayat_foto:
        logger.info("Oturum temizliği: %d oturum, %d fotoğraf düştü", len(bayat), len(bayat_foto))

    # Sert tavan: en eski dokunulanlar önce gider.
    if len(_SESSIONS) > MAX_SESSIONS:
        fazlalik = sorted(_SESSIONS.items(), key=lambda kv: kv[1].touched_at)
        for k, _ in fazlalik[: len(_SESSIONS) - MAX_SESSIONS]:
            del _SESSIONS[k]


def save(session: T) -> T:
    _evict()
    session.touched_at = time.monotonic()
    _SESSIONS[session.session_id] = session
    return session


def get(session_id: str) -> Session | None:
    _evict()
    session = _SESSIONS.get(session_id)
    if session is not None:
        session.touched_at = time.monotonic()
    return session


def get_typed(session_id: str, kind: type[T]) -> T | None:
    """Oturumu yalnızca beklenen türdeyse döner (araç oturumu ürün akışına sızmasın)."""
    session = get(session_id)
    return session if isinstance(session, kind) else None


def get_offer_session(session_id: str) -> OfferSession | None:
    """Teklif kabul/ret için oturum — ürün **ve** restoran akışları geçerlidir.

    Restoran akışı da /product/offer ucunu kullanıyor (bkz. routers/restaurant.py);
    burada yalnızca ProductSession kabul etmek Senaryo B'yi 404 ile bitiriyordu.
    """
    session = get(session_id)
    return session if isinstance(session, ProductSession | RestaurantSession) else None


def pending_offers() -> list[OfferSession]:
    """Teklif sunulmuş ama yanıtsız bırakılmış oturumlar.

    Yarım kalan sohbet bildirimi (mock push) bu listeyi kullanacak.
    """
    _evict()
    return [
        s
        for s in _SESSIONS.values()
        if isinstance(s, ProductSession | RestaurantSession)
        and s.decision is not None
        and s.offer_outcome is None
    ]


def save_pending_image(session_id: str, data: bytes, filename: str) -> None:
    _evict()
    _PENDING_IMAGES[session_id] = (data, time.monotonic())
    _PENDING_FILENAMES[session_id] = filename


def take_pending_image(session_id: str | None) -> tuple[bytes, str] | None:
    """Bekleyen fotoğrafı alır ve kuyruktan düşürür."""
    if session_id is None:
        return None
    kayit = _PENDING_IMAGES.pop(session_id, None)
    filename = _PENDING_FILENAMES.pop(session_id, "")
    return None if kayit is None else (kayit[0], filename)


def clear() -> None:
    """Testler için."""
    _SESSIONS.clear()
    _PENDING_IMAGES.clear()
    _PENDING_FILENAMES.clear()
