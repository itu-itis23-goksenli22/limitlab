"""Basit in-memory oturum deposu.

Prototip için yeterli: sessionId ile son analiz ve fiyat aralığı saklanır, böylece
kullanıcı clarification sorusuna yanıt verdiğinde fotoğrafı yeniden yüklemesi gerekmez.

Not: process yeniden başlarsa oturumlar kaybolur. Kalıcılık gerekirse Redis'e taşınır;
arayüz (get/save) aynı kalacak şekilde tasarlandı.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from app.models.vehicle import PriceRange, VehicleAnalysis, VehicleCondition


@dataclass
class VehicleSession:
    session_id: str
    analysis: VehicleAnalysis
    price: PriceRange | None = None
    condition: VehicleCondition | None = None
    history: list[str] = field(default_factory=list)


_SESSIONS: dict[str, VehicleSession] = {}


def new_session_id() -> str:
    return uuid.uuid4().hex


def save(session: VehicleSession) -> VehicleSession:
    _SESSIONS[session.session_id] = session
    return session


def get(session_id: str) -> VehicleSession | None:
    return _SESSIONS.get(session_id)


def clear() -> None:
    """Testler için."""
    _SESSIONS.clear()
