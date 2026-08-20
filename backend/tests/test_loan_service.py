"""Kredi simülasyonu testleri — Kişi 4.

Bu testler FastAPI'ye bağımlı değil; servis tek başına doğrulanır.
"""

import pytest

from app.services.loan_service import (
    LoanValidationError,
    simulate_all_terms,
    simulate_loan,
)

RATE = 0.0329


def test_loan_amount_is_price_minus_down_payment():
    sim = simulate_loan(1_800_000, 500_000, 36, monthly_rate=RATE)
    assert sim.loan_amount == 1_300_000.00


def test_annuity_formula_matches_manual_calculation():
    # P=100000, r=0.01, n=12 -> M = 100000*0.01*1.01^12 / (1.01^12 - 1)
    p, r, n = 100_000, 0.01, 12
    growth = (1 + r) ** n
    expected = p * r * growth / (growth - 1)

    sim = simulate_loan(p, 0, n, monthly_rate=r, allowed_terms=(12,))

    assert sim.monthly_payment == pytest.approx(expected, abs=0.01)


def test_zero_rate_divides_principal_evenly():
    sim = simulate_loan(120_000, 0, 12, monthly_rate=0.0, allowed_terms=(12,))
    assert sim.monthly_payment == 10_000.00
    assert sim.total_interest == 0.00


def test_total_payment_and_interest_are_consistent():
    sim = simulate_loan(1_800_000, 500_000, 36, monthly_rate=RATE)
    assert sim.total_payment == pytest.approx(sim.monthly_payment * 36, abs=0.01)
    assert sim.total_interest == pytest.approx(
        sim.total_payment - sim.loan_amount, abs=0.01
    )


def test_longer_term_lowers_installment_but_raises_total_cost():
    kisa = simulate_loan(1_800_000, 500_000, 12, monthly_rate=RATE)
    uzun = simulate_loan(1_800_000, 500_000, 48, monthly_rate=RATE)

    assert uzun.monthly_payment < kisa.monthly_payment
    assert uzun.total_interest > kisa.total_interest


def test_higher_down_payment_lowers_installment():
    az = simulate_loan(1_800_000, 200_000, 36, monthly_rate=RATE)
    cok = simulate_loan(1_800_000, 900_000, 36, monthly_rate=RATE)

    assert cok.monthly_payment < az.monthly_payment


def test_amounts_are_rounded_to_two_decimals():
    sim = simulate_loan(1_777_777, 333_333, 24, monthly_rate=RATE)
    for value in (sim.loan_amount, sim.monthly_payment, sim.total_payment):
        assert round(value, 2) == value


# --- Doğrulama hataları ------------------------------------------------


def test_down_payment_equal_to_price_is_rejected():
    with pytest.raises(LoanValidationError, match="Peşinat"):
        simulate_loan(1_000_000, 1_000_000, 36, monthly_rate=RATE)


def test_down_payment_above_price_is_rejected():
    with pytest.raises(LoanValidationError):
        simulate_loan(1_000_000, 1_200_000, 36, monthly_rate=RATE)


def test_negative_down_payment_is_rejected():
    with pytest.raises(LoanValidationError):
        simulate_loan(1_000_000, -1, 36, monthly_rate=RATE)


def test_zero_price_is_rejected():
    with pytest.raises(LoanValidationError):
        simulate_loan(0, 0, 36, monthly_rate=RATE)


def test_unsupported_term_is_rejected():
    with pytest.raises(LoanValidationError, match="Vade"):
        simulate_loan(1_000_000, 0, 18, monthly_rate=RATE)


def test_negative_rate_is_rejected():
    with pytest.raises(LoanValidationError):
        simulate_loan(1_000_000, 0, 36, monthly_rate=-0.01)


# --- Tüm vadeler -------------------------------------------------------


def test_simulate_all_terms_returns_one_result_per_option():
    sims = simulate_all_terms(1_800_000, 500_000, monthly_rate=RATE)
    assert [s.term_months for s in sims] == [12, 24, 36, 48]


# --- Fiyat servisi: aralığın dayanağı ----------------------------------


def test_known_model_is_marked_as_model_basis():
    from app.models.vehicle import PriceBasis, VehicleCategory
    from app.services.price_service import get_price_range

    fiyat = get_price_range("BMW", "3 Series", VehicleCategory.SEDAN)

    assert fiyat.basis is PriceBasis.MODEL
    assert fiyat.is_trustworthy
    assert fiyat.offers_both_conditions


def test_unknown_model_is_marked_as_category_guess():
    """Gövde tipi tahmini "bu aracın fiyatı" olarak sunulamaz."""
    from app.models.vehicle import PriceBasis, VehicleCategory
    from app.services.price_service import get_price_range

    fiyat = get_price_range("Chery", "Tiggo 8", VehicleCategory.SEDAN)

    assert fiyat.basis is PriceBasis.CATEGORY
    assert not fiyat.is_trustworthy


def test_discontinued_model_has_no_new_range():
    from app.models.vehicle import VehicleCategory
    from app.services.price_service import get_price_range

    fiyat = get_price_range("Tofaş", "Murat 131", VehicleCategory.SEDAN)

    assert fiyat.has_used
    assert not fiyat.has_new
    assert not fiyat.offers_both_conditions
    assert fiyat.productionEndedYear == 2002


def test_turkish_spelling_variants_hit_the_same_row():
    from app.models.vehicle import VehicleCategory
    from app.services.price_service import get_price_range

    a = get_price_range("Tofaş", "Murat 131", VehicleCategory.SEDAN)
    b = get_price_range("TOFAS", "murat  131", VehicleCategory.SEDAN)

    assert a.model_dump() == b.model_dump()


def test_unknown_category_and_model_returns_nothing():
    from app.models.vehicle import VehicleCategory
    from app.services.price_service import get_price_range

    assert get_price_range(None, None, VehicleCategory.UNKNOWN) is None
