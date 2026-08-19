"""Taşıt kredisi simülasyonu — Kişi 4.

Bilinçli olarak saf Python: FastAPI, pydantic veya HTTP'ye bağımlı değil.
Frontend veya orchestrator olmadan tek başına import edilip test edilebilir.

Kullanılan formül (eşit taksitli / anüite):

    M = P * r * (1+r)^n / ((1+r)^n - 1)

    P = kredi tutarı (araç fiyatı - peşinat)
    r = aylık faiz oranı
    n = vade (ay)

Not: Prototipte KKDF/BSMV gibi vergiler ve dosya masrafı hesaba katılmaz.
Gerçek banka teklifi değildir.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

DEFAULT_TERM_OPTIONS: tuple[int, ...] = (12, 24, 36, 48)
_CENT = Decimal("0.01")


class LoanValidationError(ValueError):
    """Girdi kredi kurallarına uymuyor (peşinat fiyattan büyük, vade geçersiz vb.)."""


@dataclass(frozen=True)
class LoanSimulation:
    """Tek bir vade için kredi simülasyonu sonucu."""

    vehicle_price: float
    down_payment: float
    term_months: int
    loan_amount: float
    monthly_payment: float
    total_payment: float
    total_interest: float
    monthly_rate: float
    currency: str


def _money(value: Decimal) -> float:
    """Kuruşa yuvarla ve float'a çevir (JSON'da sayı olarak dönsün diye)."""
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def simulate_loan(
    vehicle_price: float,
    down_payment: float,
    term_months: int,
    *,
    monthly_rate: float,
    allowed_terms: tuple[int, ...] | list[int] = DEFAULT_TERM_OPTIONS,
    currency: str = "TRY",
) -> LoanSimulation:
    """Araç fiyatı, peşinat ve vadeden kredi tutarı + aylık taksiti hesaplar.

    Raises:
        LoanValidationError: girdiler geçersizse.
    """
    if vehicle_price <= 0:
        raise LoanValidationError("Araç fiyatı sıfırdan büyük olmalı.")
    if down_payment < 0:
        raise LoanValidationError("Peşinat negatif olamaz.")
    if down_payment >= vehicle_price:
        raise LoanValidationError(
            "Peşinat araç fiyatından küçük olmalı; bu araç için krediye ihtiyacın yok."
        )
    if term_months not in tuple(allowed_terms):
        secenekler = ", ".join(str(t) for t in allowed_terms)
        raise LoanValidationError(f"Vade şu seçeneklerden biri olmalı: {secenekler} ay.")
    if monthly_rate < 0:
        raise LoanValidationError("Faiz oranı negatif olamaz.")

    price = Decimal(str(vehicle_price))
    down = Decimal(str(down_payment))
    rate = Decimal(str(monthly_rate))
    n = term_months

    principal = price - down

    if rate == 0:
        # Faizsiz kampanya durumu: taksit = anapara / vade
        monthly = principal / n
    else:
        growth = (Decimal(1) + rate) ** n
        monthly = principal * rate * growth / (growth - Decimal(1))

    monthly_rounded = monthly.quantize(_CENT, rounding=ROUND_HALF_UP)
    total = monthly_rounded * n

    return LoanSimulation(
        vehicle_price=_money(price),
        down_payment=_money(down),
        term_months=n,
        loan_amount=_money(principal),
        monthly_payment=float(monthly_rounded),
        total_payment=_money(total),
        total_interest=_money(total - principal),
        monthly_rate=monthly_rate,
        currency=currency,
    )


def simulate_all_terms(
    vehicle_price: float,
    down_payment: float,
    *,
    monthly_rate: float,
    allowed_terms: tuple[int, ...] | list[int] = DEFAULT_TERM_OPTIONS,
    currency: str = "TRY",
) -> list[LoanSimulation]:
    """Tüm vade seçenekleri için simülasyon üretir.

    Frontend'in "vade karşılaştırma" tablosunu tek istekte doldurabilmesi için.
    """
    return [
        simulate_loan(
            vehicle_price,
            down_payment,
            term,
            monthly_rate=monthly_rate,
            allowed_terms=allowed_terms,
            currency=currency,
        )
        for term in allowed_terms
    ]
