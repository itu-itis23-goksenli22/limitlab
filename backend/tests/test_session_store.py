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
