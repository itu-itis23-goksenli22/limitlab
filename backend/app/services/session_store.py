"""Oturum deposu.

sessionId ile son analiz, fiyat ve karar saklanır; kullanıcı bir soruya yanıt
verdiğinde bağlam kaybolmasın diye.

İki arka uç var:

- **bellek** (varsayılan): tek süreçte çalışır, yerel geliştirme için yeterli.
- **Redis** (`REDIS_URL` tanımlıysa): serverless dağıtımda zorunlu. Vercel'de her
  istek farklı bir instance'a düşebildiği için bellek içi sözlük işe yaramaz —
  kullanıcı fotoğrafı bir instance'a yükler, yanıtı başka bir instance alır ve
  oturum "bulunamadı" olur.

Oturumlar JSON'a çevrilerek saklanır; fotoğraf baytları hiç tutulmaz.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from app.config import DEFAULT_PERSONA_ID
from app.models.product import ProductAnalysis, ProductPriceRange
from app.models.restaurant import RestaurantAnalysis
from app.models.vehicle import PriceRange, VehicleAnalysis, VehicleCondition
from app.services.decision_service import (
    AffordabilityDecision,
    AffordabilityMetrics,
    Offer,
    OfferType,
    Verdict,
)

logger = logging.getLogger(__name__)

SESSION_TTL_SECONDS = 60 * 60 * 6
"""Oturumlar altı saat sonra düşer; prototip için fazlasıyla yeterli."""


@dataclass
class VehicleSession:
    session_id: str
    analysis: VehicleAnalysis
    price: PriceRange | None = None
    confirmed_price: float | None = None
    """Kullanıcının doğruladığı araç fiyatı. Elimizde gerçek veri olmadığında
    kredi hesabı tahmin üzerinden değil, bu tutar üzerinden yapılır."""
    condition: VehicleCondition | None = None
    profile_id: str = DEFAULT_PERSONA_ID
    """Demo personası — karar motoru bu profille çalışır."""
    rejected_names: int = 0
    """Ad sorusuna kaç kez ad olmayan bir yanıt geldi. İkincisinde soru düşer:
    kullanıcı aynı cümlede ısrar ediyorsa sonsuza dek sormanın anlamı yok."""
    history: list[str] = field(default_factory=list)


@dataclass
class ProductSession:
    session_id: str
    analysis: ProductAnalysis
    price: ProductPriceRange | None = None
    """Çözülmüş fiyat aralığı (emsal ilan ya da statik tablo). Modelin kendi
    tahmini `analysis.estimatedPrice*` ayrı durur — o kullanıcıya gösterilmez."""
    confirmed_price: float | None = None
    decision: AffordabilityDecision | None = None
    offer_outcome: str | None = None
    """'accept' / 'reject' / None (yanıtsız bırakıldı)."""
    notified: bool = False
    """Yarım kalan sohbet bildirimi gönderildi mi — tek seferlik olmalı."""
    profile_id: str = DEFAULT_PERSONA_ID
    rejected_names: int = 0
    """Ad sorusuna kaç kez ad olmayan bir yanıt geldi. İkincisinde soru düşer:
    kullanıcı aynı cümlede ısrar ediyorsa sonsuza dek sormanın anlamı yok."""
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
    profile_id: str = DEFAULT_PERSONA_ID
    rejected_names: int = 0
    """Ad sorusuna kaç kez ad olmayan bir yanıt geldi. İkincisinde soru düşer:
    kullanıcı aynı cümlede ısrar ediyorsa sonsuza dek sormanın anlamı yok."""
    history: list[str] = field(default_factory=list)


Session = VehicleSession | ProductSession | RestaurantSession
T = TypeVar("T", VehicleSession, ProductSession, RestaurantSession)

_KINDS: dict[str, tuple[type, type]] = {
    "vehicle": (VehicleSession, VehicleAnalysis),
    "product": (ProductSession, ProductAnalysis),
    "restaurant": (RestaurantSession, RestaurantAnalysis),
}

#: `price` alanının türü senaryoya göre DEĞİŞİR: araçta sıfır/2. el ayrımı olan
#: `PriceRange`, üründe tek aralıklı `ProductPriceRange`. Burada tür seçilmezse
#: ürün oturumu araç şemasıyla doğrulanmaya çalışılır ve sessizce düşer.
_PRICE_KINDS: dict[str, type] = {
    "vehicle": PriceRange,
    "product": ProductPriceRange,
}
_KIND_BY_TYPE = {cls: ad for ad, (cls, _) in _KINDS.items()}


# --- Seri hale getirme --------------------------------------------------


def _decision_to_dict(d: AffordabilityDecision) -> dict:
    return {
        "verdict": d.verdict.value,
        "headline": d.headline,
        "reasons": list(d.reasons),
        "metrics": vars(d.metrics),
        "offers": [{**vars(o), "type": o.type.value} for o in d.offers],
    }


def _decision_from_dict(raw: dict) -> AffordabilityDecision:
    return AffordabilityDecision(
        verdict=Verdict(raw["verdict"]),
        headline=raw["headline"],
        reasons=list(raw["reasons"]),
        metrics=AffordabilityMetrics(**raw["metrics"]),
        offers=[Offer(**{**o, "type": OfferType(o["type"])}) for o in raw["offers"]],
    )


def _dump(session: Session) -> str:
    kind = _KIND_BY_TYPE[type(session)]
    veri: dict[str, Any] = {"kind": kind}

    for alan, deger in vars(session).items():
        if alan == "analysis":
            veri[alan] = deger.model_dump(mode="json")
        elif alan == "price":
            veri[alan] = deger.model_dump(mode="json") if deger else None
        elif alan == "decision":
            veri[alan] = _decision_to_dict(deger) if deger else None
        elif alan == "condition":
            veri[alan] = deger.value if deger else None
        else:
            veri[alan] = deger

    return json.dumps(veri, ensure_ascii=False)


def _load(payload: str) -> Session:
    veri = json.loads(payload)
    kind = veri.pop("kind")
    session_cls, analysis_cls = _KINDS[kind]

    veri["analysis"] = analysis_cls.model_validate(veri["analysis"])
    if veri.get("price"):
        veri["price"] = _PRICE_KINDS[kind].model_validate(veri["price"])
    if veri.get("decision"):
        veri["decision"] = _decision_from_dict(veri["decision"])
    if veri.get("condition"):
        veri["condition"] = VehicleCondition(veri["condition"])

    return session_cls(**veri)


# --- Arka uçlar ---------------------------------------------------------


class _Backend(Protocol):
    def read(self, session_id: str) -> str | None: ...
    def write(self, session_id: str, payload: str) -> None: ...
    def all_payloads(self) -> list[str]: ...
    def wipe(self) -> None: ...


class _MemoryBackend:
    """Tek süreçte çalışır; yerel geliştirme için."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def read(self, session_id: str) -> str | None:
        return self._data.get(session_id)

    def write(self, session_id: str, payload: str) -> None:
        self._data[session_id] = payload

    def all_payloads(self) -> list[str]:
        return list(self._data.values())

    def wipe(self) -> None:
        self._data.clear()


class _RedisBackend:
    """Serverless dağıtım için; instance'lar arası paylaşımlı."""

    PREFIX = "limitini:session:"

    def __init__(self, url: str) -> None:
        import redis  # yalnızca REDIS_URL tanımlıysa gerekli

        self._r = redis.from_url(url, decode_responses=True)

    def read(self, session_id: str) -> str | None:
        return self._r.get(self.PREFIX + session_id)

    def write(self, session_id: str, payload: str) -> None:
        self._r.set(self.PREFIX + session_id, payload, ex=SESSION_TTL_SECONDS)

    def all_payloads(self) -> list[str]:
        anahtarlar = list(self._r.scan_iter(match=self.PREFIX + "*", count=200))
        return [p for p in self._r.mget(anahtarlar) if p] if anahtarlar else []

    def wipe(self) -> None:
        for anahtar in self._r.scan_iter(match=self.PREFIX + "*", count=200):
            self._r.delete(anahtar)


_backend: _Backend | None = None


def _get_backend() -> _Backend:
    global _backend
    if _backend is None:
        from app.config import get_settings

        url = get_settings().redis_url
        if url:
            _backend = _RedisBackend(url)
            logger.info("Oturumlar Redis'te tutuluyor.")
        else:
            _backend = _MemoryBackend()
            logger.info("Oturumlar bellekte tutuluyor (tek süreç).")
    return _backend


def reset_backend() -> None:
    """Testler ve yapılandırma değişikliği için."""
    global _backend
    _backend = None


# --- Genel arayüz -------------------------------------------------------


def new_session_id() -> str:
    return uuid.uuid4().hex


def save(session: T) -> T:
    _get_backend().write(session.session_id, _dump(session))
    return session


def get(session_id: str) -> Session | None:
    payload = _get_backend().read(session_id)
    return _load(payload) if payload else None


def get_typed(session_id: str, kind: type[T]) -> T | None:
    """Oturumu yalnızca beklenen türdeyse döner (araç oturumu ürün akışına sızmasın)."""
    session = get(session_id)
    return session if isinstance(session, kind) else None


def pending_offers() -> list[ProductSession | RestaurantSession]:
    """Teklif sunulmuş ama yanıtsız bırakılmış oturumlar.

    Yarım kalan sohbet bildirimi bu listeyi kullanır.
    """
    oturumlar = [_load(p) for p in _get_backend().all_payloads()]
    return [
        s
        for s in oturumlar
        if isinstance(s, ProductSession | RestaurantSession)
        and s.decision is not None
        and s.offer_outcome is None
    ]


def clear() -> None:
    """Testler için."""
    _get_backend().wipe()
