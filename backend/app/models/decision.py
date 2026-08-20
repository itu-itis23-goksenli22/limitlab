"""Karar motoru çıktısının API gösterimi.

Hem ürün (Senaryo A) hem araç (Senaryo C) akışları aynı modelleri kullanır.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel

if TYPE_CHECKING:  # Katman sırası: modeller servislere çalışma anında bağlı olmamalı.
    from app.services.decision_service import AffordabilityDecision, Offer


class OfferModel(BaseModel):
    type: str
    title: str
    description: str
    amount: float | None = None
    termMonths: int | None = None
    monthlyPayment: float | None = None

    @classmethod
    def from_offer(cls, offer: "Offer") -> "OfferModel":
        return cls(
            type=offer.type.value,
            title=offer.title,
            description=offer.description,
            amount=offer.amount,
            termMonths=offer.term_months,
            monthlyPayment=offer.monthly_payment,
        )


class AffordabilityMetricsModel(BaseModel):
    requestedAmount: float
    monthlyIncome: float
    disposableIncome: float
    availableLimit: float
    selectedTermMonths: int | None = None
    monthlyPayment: float | None = None
    installmentToIncome: float | None = None
    debtToIncome: float | None = None
    dtiLimit: float
    installmentToIncomeLimit: float


class DecisionModel(BaseModel):
    verdict: str
    headline: str
    reasons: list[str]
    metrics: AffordabilityMetricsModel
    offers: list[OfferModel]

    @classmethod
    def from_decision(cls, decision: "AffordabilityDecision") -> "DecisionModel":
        m = decision.metrics
        return cls(
            verdict=decision.verdict.value,
            headline=decision.headline,
            reasons=decision.reasons,
            metrics=AffordabilityMetricsModel(
                requestedAmount=m.requested_amount,
                monthlyIncome=m.monthly_income,
                disposableIncome=m.disposable_income,
                availableLimit=m.available_limit,
                selectedTermMonths=m.selected_term_months,
                monthlyPayment=m.monthly_payment,
                installmentToIncome=m.installment_to_income,
                debtToIncome=m.debt_to_income,
                dtiLimit=m.dti_limit,
                installmentToIncomeLimit=m.installment_to_income_limit,
            ),
            offers=[OfferModel.from_offer(o) for o in decision.offers],
        )
