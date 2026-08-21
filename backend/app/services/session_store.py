"""Oturum deposu.

sessionId ile son analiz, fiyat ve karar saklanır; kullanıcı bir soruya yanıt
verdiğinde bağlam kaybolmasın diye.

Üç arka uç var:

- **dosya** (varsayılan): tek süreçte çalışır ama süreci aşar. Geliştirme
  sunucusu `uvicorn --reload` ile koştuğu için gerekli: her `.py` kaydında süreç
  yeniden başlıyor ve bellek içi sözlük siliniyor. Oturum ortadan kalkınca
  asistan az önce aldığı fotoğrafı yeniden istiyor.
- **bellek** (`SESSION_STORE_PATH=""`): diske hiç dokunmaz; testler bunu kullanır.
- **Redis** (`REDIS_URL` tanımlıysa): serverless dağıtımda zorunlu. Vercel'de her
  istek farklı bir instance'a düşebildiği için bellek içi sözlük işe yaramaz —
  kullanıcı fotoğrafı bir instance'a yükler, yanıtı başka bir instance alır ve
  oturum "bulunamadı" olur.

Oturumlar JSON'a çevrilerek saklanır; fotoğraf baytları hiç tutulmaz.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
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
    year_unknown: bool = False
    """Kullanıcı model yılını bilmediğini söyledi. Soru bir daha sorulmaz —
    `analysis.modelYear` None kaldığı için sorunun kendisi tekrar üretilirdi."""
    profile_id: str = DEFAULT_PERSONA_ID
    """Demo personası — karar motoru bu profille çalışır."""
    rejected_names: int = 0
    """Ad sorusuna kaç kez ad olmayan bir yanıt geldi. İkincisinde soru düşer:
    kullanıcı aynı cümlede ısrar ediyorsa sonsuza dek sormanın anlamı yok."""
    rejected_amounts: int = 0
    """Fiyat sorusuna kaç kez rakam olmayan bir yanıt geldi. `LoanSession`daki
    sayacın aynısı: ikincisinde soru düşer. Eskiden sayaç yoktu çünkü rakamsız
    yanıt 422 ile sohbeti kesiyordu (bkz. chat._answer_amount)."""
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
    rejected_amounts: int = 0
    """Fiyat sorusuna kaç kez rakam olmayan bir yanıt geldi. `LoanSession`daki
    sayacın aynısı: ikincisinde soru düşer. Eskiden sayaç yoktu çünkü rakamsız
    yanıt 422 ile sohbeti kesiyordu (bkz. chat._answer_amount)."""
    suggestion_rejected: bool = False
    """Kullanıcı önerilen fiyata "değil" dedi. Aynı rakam bir daha önerilmez.

    Bu bayrak olmadan ret bir DÖNGÜ kuruyordu: "değil" nezaket mesajına düşüyor
    ("Tamam, hemen düzeltelim"), ardından `product_response` aynı soruyu aynı
    rakamla yeniden soruyordu. Canlı kayıtta kullanıcı üç kez "değil" yazdı ve
    üçünde de "Puma Graviton yaklaşık 4.169 TL, doğru mu?" cevabını aldı
    (logs/limitini-sohbet-20260821-1451.json)."""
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
    rejected_amounts: int = 0
    """Fiyat sorusuna kaç kez rakam olmayan bir yanıt geldi. `LoanSession`daki
    sayacın aynısı: ikincisinde soru düşer. Eskiden sayaç yoktu çünkü rakamsız
    yanıt 422 ile sohbeti kesiyordu (bkz. chat._answer_amount)."""
    history: list[str] = field(default_factory=list)


@dataclass
class LoanSession:
    """Fotoğrafsız kredi sorusu — ortada ürün yok, tutar kullanıcının kendi rakamı.

    Diğer üçünün aksine `analysis` alanı YOK: tanınacak bir nesne yok. Varlık
    sebebi tek başına şu: "ne kadarlık bir tutar düşünüyorsun?" sorusu sorulduktan
    sonra bir sonraki turda gelen çıplak rakamın nereye ait olduğu bilinsin. Bu
    durum tutulmadığında kredi akışı iki turda ASLA tamamlanamıyordu; tutar kredi
    kelimesiyle aynı cümlede geçmek zorundaydı.
    """

    session_id: str
    amount: float | None = None
    """Kullanıcının verdiği kredi tutarı. None ise soru hâlâ bekliyor."""
    decision: AffordabilityDecision | None = None
    offer_outcome: str | None = None
    """'accept' / 'reject' / None (yanıtsız bırakıldı)."""
    notified: bool = False
    profile_id: str = DEFAULT_PERSONA_ID
    rejected_amounts: int = 0
    """Tutar sorusuna kaç kez rakam olmayan bir yanıt geldi. İkincisinde soru
    düşer — ad sorusundaki `rejected_names` ile aynı gerekçe."""
    history: list[str] = field(default_factory=list)


Session = VehicleSession | ProductSession | RestaurantSession | LoanSession
T = TypeVar("T", VehicleSession, ProductSession, RestaurantSession, LoanSession)

_KINDS: dict[str, type] = {
    "vehicle": VehicleSession,
    "product": ProductSession,
    "restaurant": RestaurantSession,
    "loan": LoanSession,
}

#: Oturumun `analysis` alanının şeması. `loan` burada YOK: kredi oturumunda
#: tanınacak bir nesne bulunmuyor.
_ANALYSIS_KINDS: dict[str, type] = {
    "vehicle": VehicleAnalysis,
    "product": ProductAnalysis,
    "restaurant": RestaurantAnalysis,
}

#: `price` alanının türü senaryoya göre DEĞİŞİR: araçta sıfır/2. el ayrımı olan
#: `PriceRange`, üründe tek aralıklı `ProductPriceRange`. Burada tür seçilmezse
#: ürün oturumu araç şemasıyla doğrulanmaya çalışılır ve sessizce düşer.
_PRICE_KINDS: dict[str, type] = {
    "vehicle": PriceRange,
    "product": ProductPriceRange,
}
_KIND_BY_TYPE = {cls: ad for ad, cls in _KINDS.items()}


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
    session_cls = _KINDS[kind]

    if kind in _ANALYSIS_KINDS:
        veri["analysis"] = _ANALYSIS_KINDS[kind].model_validate(veri["analysis"])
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


class _FileBackend:
    """Tek süreçte çalışır ama süreci AŞAR — geliştirme sunucusu için.

    `_MemoryBackend`ten tek farkı sözlüğün diskte durması. Bu fark akışın
    kendisinden daha çok hataya mal oldu: `uvicorn --reload` her `.py` kaydında
    süreci yeniden başlatıyor, bellek içi oturumlar siliniyor ve kullanıcı
    fotoğrafı gönderdikten sonra yazdığı ilk mesajda asistan onu tanımıyor.
    Sohbet kaydında bunun izi şu: sessionId sabit ama sessionKind None
    (bkz. `session_store_path` ayarının açıklaması).

    Kilit yok: geliştirme sunucusu tek işçiyle koşuyor ve yazma işlemi atomik
    (geçici dosya + `replace`). Çok işçili dağıtımda REDIS_URL kullanılır.
    """

    def __init__(self, path: str) -> None:
        self._path = Path(path)

    def _read_all(self) -> dict[str, dict]:
        """Diskteki kayıtlar; süresi geçenler elenir.

        Bozuk dosya oturumların kaybı demek, sohbetin çökmesi değil: dosya elle
        kurcalanmış ya da yarım yazılmış olabilir, bu yüzden okuma hatası
        yutulur ve depo boş kabul edilir.
        """
        try:
            ham = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(ham, dict):
            return {}

        simdi = time.time()
        return {
            sid: kayit
            for sid, kayit in ham.items()
            if isinstance(kayit, dict) and kayit.get("expires_at", 0) > simdi
        }

    def _write_all(self, kayitlar: dict[str, dict]) -> None:
        """Geçici dosyaya yazıp `replace` ile taşır.

        Doğrudan yazmak, tam o anda okuyan bir isteğe yarım JSON gösterebilir;
        `replace` işletim sistemi düzeyinde atomiktir.
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        gecici = self._path.with_suffix(self._path.suffix + ".tmp")
        gecici.write_text(json.dumps(kayitlar, ensure_ascii=False), encoding="utf-8")
        gecici.replace(self._path)

    def read(self, session_id: str) -> str | None:
        kayit = self._read_all().get(session_id)
        return kayit["payload"] if kayit else None

    def write(self, session_id: str, payload: str) -> None:
        kayitlar = self._read_all()
        kayitlar[session_id] = {
            "payload": payload,
            "expires_at": time.time() + SESSION_TTL_SECONDS,
        }
        self._write_all(kayitlar)

    def all_payloads(self) -> list[str]:
        return [kayit["payload"] for kayit in self._read_all().values()]

    def wipe(self) -> None:
        self._path.unlink(missing_ok=True)


_backend: _Backend | None = None


def _get_backend() -> _Backend:
    global _backend
    if _backend is None:
        from app.config import get_settings

        ayarlar = get_settings()
        if ayarlar.redis_url:
            _backend = _RedisBackend(ayarlar.redis_url)
            logger.info("Oturumlar Redis'te tutuluyor.")
        elif ayarlar.session_store_path:
            _backend = _FileBackend(ayarlar.session_store_path)
            logger.info("Oturumlar '%s' dosyasında tutuluyor.", ayarlar.session_store_path)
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


#: Teklif üretebilen — dolayısıyla kabul/ret ve bildirim görebilen — oturumlar.
#: Araç akışı henüz teklif sunmuyor; kredi akışı sunuyor (bkz. chat._decide_loan).
OFFER_KINDS = (ProductSession, RestaurantSession, LoanSession)


def pending_offers() -> list[ProductSession | RestaurantSession | LoanSession]:
    """Teklif sunulmuş ama yanıtsız bırakılmış oturumlar.

    Yarım kalan sohbet bildirimi bu listeyi kullanır.
    """
    oturumlar = [_load(p) for p in _get_backend().all_payloads()]
    return [
        s
        for s in oturumlar
        if isinstance(s, OFFER_KINDS) and s.decision is not None and s.offer_outcome is None
    ]


def clear() -> None:
    """Testler için."""
    _get_backend().wipe()
