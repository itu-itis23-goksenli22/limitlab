"""Karar motoru testleri.

Kural tabanlı ve açıklanabilir olduğu için eşik davranışları tek tek doğrulanır.
"""

from dataclasses import replace

import pytest

from app.services.decision_service import (
    OfferType,
    Verdict,
    evaluate_affordability,
)
from app.services.user_profile import DEMO_PROFILE

RETAIL_TERMS = [3, 6, 9, 12]
RATE = 0.0329


def evaluate(amount: float, profile=DEMO_PROFILE, **kwargs):
    return evaluate_affordability(
        profile, amount, term_options=RETAIL_TERMS, monthly_rate=RATE, **kwargs
    )


# --- Mutlu yol ---------------------------------------------------------


def test_small_purchase_within_limit_is_affordable():
    d = evaluate(4_500)

    assert d.verdict is Verdict.AFFORDABLE
    assert d.metrics.selected_term_months == 3
    assert any(o.type is OfferType.READY_LIMIT for o in d.offers)


def test_shortest_affordable_term_is_selected():
    """Kullanıcı gereksiz uzun vadeye ve fazla faize itilmemeli."""
    d = evaluate(4_500)
    assert d.metrics.selected_term_months == min(RETAIL_TERMS)


def test_every_decision_explains_itself():
    for amount in (4_500, 40_000, 300_000):
        d = evaluate(amount)
        assert d.headline
        assert len(d.reasons) >= 2, amount
        assert d.offers, amount


# --- Limit artırımı ----------------------------------------------------


def test_amount_above_available_limit_needs_increase():
    d = evaluate(40_000)  # kullanılabilir limit 32.000

    assert d.verdict is Verdict.NEEDS_LIMIT_INCREASE
    offer = next(o for o in d.offers if o.type is OfferType.LIMIT_INCREASE)
    assert offer.amount == pytest.approx(8_000)


def test_amount_above_funding_capacity_is_not_affordable():
    """Limit + ön onaylı artırım kapasitesi aşılırsa teklif üretilmez."""
    d = evaluate(56_000)  # kapasite 32.000 + 25.000 = 57.000 ... altında
    assert d.verdict is Verdict.NEEDS_LIMIT_INCREASE


def test_capacity_slightly_exceeded_offers_a_personal_loan():
    """Limit ürünleri yetmiyor ama bütçe ihtiyaç kredisini kaldırıyorsa
    'alamazsın' denmez — merdivenin bir sonraki basamağı denenir."""
    d = evaluate(58_000)  # kapasite 57.000'i az aşıyor
    assert d.verdict is Verdict.AFFORDABLE
    assert any(o.type is OfferType.PERSONAL_LOAN for o in d.offers)


def test_amount_beyond_personal_loan_capacity_is_not_affordable():
    """İhtiyaç kredisiyle de karşılanamayan tutarda dürüst ret hâlâ geçerli."""
    d = evaluate(500_000)
    assert d.verdict is Verdict.NOT_AFFORDABLE
    assert all(o.type is not OfferType.PERSONAL_LOAN for o in d.offers)


# --- Sorumlu bankacılık ------------------------------------------------


def test_unaffordable_purchase_offers_savings_plan_not_debt():
    """500.000 TL: hazır limit, artırım VE ihtiyaç kredisinin hiçbiri yetmez."""
    d = evaluate(500_000)

    assert d.verdict is Verdict.NOT_AFFORDABLE
    assert [o.type for o in d.offers] == [OfferType.SAVINGS_PLAN]
    assert all(o.type not in (OfferType.LIMIT_INCREASE, OfferType.PERSONAL_LOAN) for o in d.offers)


def test_savings_plan_estimates_a_duration():
    offer = evaluate(500_000).offers[0]
    assert offer.term_months and offer.term_months > 0
    assert "faiz ödemeden" in offer.description


def test_user_with_no_breathing_room_gets_budget_advice():
    tight = replace(DEMO_PROFILE, monthly_expenses=58_500)  # nefes payı 0
    d = evaluate(4_500, profile=tight)

    assert d.verdict is Verdict.NOT_AFFORDABLE
    assert d.offers[0].type is OfferType.SAVINGS_PLAN
    assert d.offers[0].term_months is None


# --- Eşikler -----------------------------------------------------------


def test_installment_to_income_threshold_is_enforced():
    """Taksit/gelir eşiği düşürülürse aynı tutar reddedilir."""
    assert evaluate(40_000).verdict is Verdict.NEEDS_LIMIT_INCREASE
    assert (
        evaluate(40_000, installment_to_income_limit=0.05).verdict
        is Verdict.NOT_AFFORDABLE
    )


def test_debt_to_income_threshold_is_enforced():
    borclu = replace(DEMO_PROFILE, existing_monthly_debt=30_000)
    d = evaluate(40_000, profile=borclu)

    assert d.verdict is Verdict.NOT_AFFORDABLE


def test_metrics_are_reported_for_transparency():
    m = evaluate(4_500).metrics

    assert m.requested_amount == 4_500
    assert m.disposable_income == 20_500
    assert 0 < m.installment_to_income < 0.30
    assert 0 < m.debt_to_income < 0.50


def test_zero_amount_is_rejected():
    with pytest.raises(ValueError):
        evaluate(0)
