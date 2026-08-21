"""Oturum deposu — özellikle JSON gidiş-dönüşü.

Serverless dağıtımda oturumlar Redis'e JSON olarak yazılıp okunuyor. Bir alan
kaybolursa sohbet ortasında bağlam kaybı olur, o yüzden tüm alanlar doğrulanır.
"""

import pytest

from app.models.product import ProductAnalysis
from app.models.restaurant import RestaurantAnalysis
from app.models.vehicle import (
    ClarificationField,
    Confidence,
    PriceRange,
    VehicleAnalysis,
    VehicleCondition,
)
from app.services import session_store
from app.services.decision_service import evaluate_affordability
from app.services.session_store import (
    ProductSession,
    RestaurantSession,
    VehicleSession,
    _dump,
    _load,
)
from app.services.user_profile import DEMO_PROFILE


@pytest.fixture(autouse=True)
def _clean():
    session_store.clear()
    yield
    session_store.clear()


def _urun(**kw) -> ProductAnalysis:
    """Kontrata uyan asgari ürün analizi."""
    return ProductAnalysis(
        brand="Nike", productName="Air Force 1",
        estimatedPriceMin=4000, estimatedPriceMax=5200,
        confidence=Confidence.HIGH, needsClarification=False, **kw,
    )


def _decision():
    return evaluate_affordability(
        DEMO_PROFILE, 4_500, term_options=[3, 6, 9, 12], monthly_rate=0.0329
    )


# --- Gidiş-dönüş --------------------------------------------------------


def test_vehicle_session_survives_a_round_trip():
    orijinal = VehicleSession(
        session_id="abc",
        analysis=VehicleAnalysis(
            brand="BMW", model="3 Series", confidence=Confidence.HIGH,
            needsClarification=False,
        ),
        price=PriceRange(newMin=1, newMax=2, usedMin=3, usedMax=4),
        condition=VehicleCondition.USED,
        history=["x"],
    )

    geri = _load(_dump(orijinal))

    assert geri == orijinal
    assert isinstance(geri.condition, VehicleCondition)


def test_product_session_with_a_decision_survives_a_round_trip():
    orijinal = ProductSession(
        session_id="p1",
        analysis=ProductAnalysis(
            brand="Nike", productName="Air Force 1",
            estimatedPriceMin=4000, estimatedPriceMax=5200,
            confidence=Confidence.HIGH, needsClarification=False,
        ),
        confirmed_price=4500,
        decision=_decision(),
        notified=True,
    )

    geri = _load(_dump(orijinal))

    assert geri == orijinal
    assert geri.decision.verdict is orijinal.decision.verdict
    assert [o.type for o in geri.decision.offers] == [o.type for o in orijinal.decision.offers]
    assert geri.decision.metrics.requested_amount == 4_500


def test_restaurant_session_survives_a_round_trip():
    orijinal = RestaurantSession(
        session_id="r1",
        analysis=RestaurantAnalysis(
            venueName="Huqqa", district="Nişantaşı", peopleCount=2,
            perPersonMin=900, perPersonMax=1600,
            clues=["tabela"], confidence=Confidence.HIGH, needsClarification=False,
        ),
        district_confirmed=True,
        confirmed_total=3_800,
        decision=_decision(),
    )

    geri = _load(_dump(orijinal))

    assert geri == orijinal
    assert geri.analysis.district == "Nişantaşı"


def test_clarification_enum_survives():
    orijinal = VehicleSession(
        session_id="c1",
        analysis=VehicleAnalysis(
            brand=None, model=None, confidence=Confidence.LOW,
            needsClarification=True,
            clarificationField=ClarificationField.BRAND,
            clarificationQuestion="Markası ne?",
        ),
    )

    geri = _load(_dump(orijinal))
    assert geri.analysis.clarificationField is ClarificationField.BRAND


def test_dump_is_valid_json_and_holds_no_image_bytes():
    import json

    payload = _dump(ProductSession(session_id="j1", analysis=_urun()))
    veri = json.loads(payload)

    assert veri["kind"] == "product"
    assert "image" not in payload.lower()


# --- Genel arayüz -------------------------------------------------------


def test_save_and_get_round_trip_through_the_backend():
    session_store.save(ProductSession(session_id="s1", analysis=_urun()))

    geri = session_store.get("s1")
    assert isinstance(geri, ProductSession)


def test_get_typed_rejects_the_wrong_scenario():
    session_store.save(ProductSession(session_id="s2", analysis=_urun()))

    assert session_store.get_typed("s2", ProductSession) is not None
    assert session_store.get_typed("s2", VehicleSession) is None


def test_missing_session_returns_none():
    assert session_store.get("yok") is None


def test_pending_offers_reads_across_stored_sessions():
    session_store.save(
        ProductSession(session_id="a", analysis=_urun(), decision=_decision())
    )
    session_store.save(
        ProductSession(
            session_id="b", analysis=_urun(),
            decision=_decision(), offer_outcome="reject",
        )
    )

    assert [s.session_id for s in session_store.pending_offers()] == ["a"]


def test_a_loan_session_round_trips_without_an_analysis():
    """Kredi oturumunda tanınacak bir nesne yok — `analysis` alanı da yok.

    Şema seçimi tür başına yapılmasaydı kredi oturumu ürün şemasıyla
    doğrulanmaya çalışılıp sessizce düşerdi.
    """
    session_store.save(
        session_store.LoanSession(session_id="k1", amount=50_000, profile_id="dar")
    )

    geri = session_store.get("k1")
    assert isinstance(geri, session_store.LoanSession)
    assert geri.amount == 50_000
    assert geri.profile_id == "dar"


def test_a_loan_session_with_an_unanswered_offer_is_pending():
    """Kredi teklifi de yanıtsız kalabilir — yarım kalan sohbet bildirimi görsün."""
    session_store.save(
        session_store.LoanSession(session_id="k2", amount=50_000, decision=_decision())
    )

    assert [s.session_id for s in session_store.pending_offers()] == ["k2"]


# --- Dosya arka ucu -----------------------------------------------------


def _dosya_deposu(tmp_path, monkeypatch):
    """Oturumları diske yazan depoyu kurar ve ayar önbelleğini temizler."""
    from app.config import get_settings

    monkeypatch.setenv("SESSION_STORE_PATH", str(tmp_path / "oturumlar.json"))
    get_settings.cache_clear()
    session_store.reset_backend()


def test_a_session_survives_the_process_restarting(tmp_path, monkeypatch):
    """Geliştirme sunucusu yeniden başlayınca oturum kaybolmamalı.

    `uvicorn --reload` her `.py` kaydında süreci yeniden başlatıyor. Bellek içi
    depoda bu, sohbetin ortasında bağlamın silinmesi demekti: kullanıcı fotoğraf
    gönderiyor, biri kodu kaydediyor ve asistan bir sonraki mesajda az önce
    aldığı fotoğrafı yeniden istiyordu (bkz. logs/limitini-sohbet-20260821-1412.json).
    """
    _dosya_deposu(tmp_path, monkeypatch)
    session_store.save(session_store.LoanSession(session_id="s1", amount=25_000))

    session_store.reset_backend()  # <- süreç yeniden başladı

    geri = session_store.get("s1")
    assert isinstance(geri, session_store.LoanSession)
    assert geri.amount == 25_000


def test_the_file_store_starts_empty_when_the_file_is_corrupt(tmp_path, monkeypatch):
    """Bozuk dosya oturum kaybıdır, çökme değil: sohbet yeni oturumla sürer."""
    yol = tmp_path / "oturumlar.json"
    yol.write_text("{yarim yazilmis", encoding="utf-8")
    _dosya_deposu(tmp_path, monkeypatch)

    assert session_store.get("s1") is None
    session_store.save(session_store.LoanSession(session_id="s1", amount=1))
    assert session_store.get("s1") is not None


def test_an_expired_session_is_not_returned(tmp_path, monkeypatch):
    """TTL dolduğunda kayıt okunmaz — Redis'teki `ex` ile aynı davranış."""
    import time

    _dosya_deposu(tmp_path, monkeypatch)
    session_store.save(session_store.LoanSession(session_id="s1", amount=1))

    sonra = time.time() + session_store.SESSION_TTL_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: sonra)
    assert session_store.get("s1") is None
