"""Karar motoru — kural tabanlı alabilirlik değerlendirmesi.

Brief'in istediği gibi **basit ve açıklanabilir**: kara kutu skor yok, üç eşik var
ve her karar gerekçesiyle birlikte döner.

    1. Taksit / gelir oranı        <= %30
    2. Toplam borç / gelir (DTI)   <= %50
    3. Taksit sonrası nefes payı   >  0

Sorumlu bankacılık: sonuç olumsuzsa bu dürüstçe söylenir ve kullanıcı borçlanmaya
zorlanmaz — bunun yerine birikim planı önerilir.

Kredi hesabı için `loan_service` yeniden kullanılır; ayrı bir taksit formülü yoktur.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum

from app.services.loan_service import simulate_loan
from app.services.user_profile import UserProfile

DEFAULT_DTI_LIMIT = 0.50
DEFAULT_INSTALLMENT_TO_INCOME_LIMIT = 0.30
DEFAULT_SAVINGS_RATE = 0.30
"""Birikim planında nefes payının ne kadarının kenara konacağı varsayımı."""


class Verdict(str, Enum):
    AFFORDABLE = "affordable"
    """Mevcut kullanılabilir limitle ve bütçeye uygun şekilde alınabilir."""
    NEEDS_LIMIT_INCREASE = "needs_limit_increase"
    """Bütçe uygun ama mevcut limit yetmiyor; ön onaylı artırım gerekiyor."""
    NOT_AFFORDABLE = "not_affordable"
    """Bütçe veya limit kapasitesi yetersiz — zorlamak yerine alternatif sunulur."""


class OfferType(str, Enum):
    READY_LIMIT = "ready_limit"
    LIMIT_INCREASE = "limit_increase"
    INSTALLMENT = "installment"
    SAVINGS_PLAN = "savings_plan"


@dataclass(frozen=True)
class Offer:
    type: OfferType
    title: str
    description: str
    amount: float | None = None
    term_months: int | None = None
    monthly_payment: float | None = None


@dataclass(frozen=True)
class AffordabilityMetrics:
    requested_amount: float
    monthly_income: float
    disposable_income: float
    available_limit: float
    selected_term_months: int | None
    monthly_payment: float | None
    installment_to_income: float | None
    debt_to_income: float | None


@dataclass(frozen=True)
class AffordabilityDecision:
    verdict: Verdict
    headline: str
    reasons: list[str]
    metrics: AffordabilityMetrics
    offers: list[Offer] = field(default_factory=list)


def _pct(value: float) -> str:
    return f"%{value * 100:.0f}"


def _tl(value: float) -> str:
    return f"{value:,.0f} TL".replace(",", ".")


@dataclass(frozen=True)
class _TermFit:
    term_months: int
    monthly_payment: float
    installment_to_income: float
    debt_to_income: float


def _fits(
    profile: UserProfile,
    amount: float,
    term: int,
    *,
    monthly_rate: float,
    term_options: tuple[int, ...] | list[int],
    dti_limit: float,
    installment_to_income_limit: float,
) -> _TermFit | None:
    """Bu vade kullanıcının bütçesine uyuyor mu?"""
    sim = simulate_loan(
        amount, 0, term, monthly_rate=monthly_rate, allowed_terms=term_options
    )
    installment = sim.monthly_payment
    income = profile.monthly_income

    installment_ratio = installment / income
    dti = (profile.existing_monthly_debt + installment) / income
    breathing_room = profile.disposable_income - installment

    if installment_ratio > installment_to_income_limit:
        return None
    if dti > dti_limit:
        return None
    if breathing_room <= 0:
        return None

    return _TermFit(term, installment, installment_ratio, dti)


def evaluate_affordability(
    profile: UserProfile,
    amount: float,
    *,
    term_options: tuple[int, ...] | list[int],
    monthly_rate: float,
    dti_limit: float = DEFAULT_DTI_LIMIT,
    installment_to_income_limit: float = DEFAULT_INSTALLMENT_TO_INCOME_LIMIT,
    savings_rate: float = DEFAULT_SAVINGS_RATE,
) -> AffordabilityDecision:
    """Bir satın alma tutarı için alabilirlik kararı üretir.

    Vadeler artan sırada denenir; bütçeye uyan **en kısa** vade seçilir — kullanıcıyı
    gereksiz uzun vadeye ve fazla faize itmemek için.
    """
    if amount <= 0:
        raise ValueError("Tutar sıfırdan büyük olmalı.")

    terms = sorted(term_options)
    fits = [
        fit
        for term in terms
        if (
            fit := _fits(
                profile,
                amount,
                term,
                monthly_rate=monthly_rate,
                term_options=terms,
                dti_limit=dti_limit,
                installment_to_income_limit=installment_to_income_limit,
            )
        )
        is not None
    ]

    best = fits[0] if fits else None

    metrics = AffordabilityMetrics(
        requested_amount=amount,
        monthly_income=profile.monthly_income,
        disposable_income=profile.disposable_income,
        available_limit=profile.available_limit,
        selected_term_months=best.term_months if best else None,
        monthly_payment=best.monthly_payment if best else None,
        installment_to_income=best.installment_to_income if best else None,
        debt_to_income=best.debt_to_income if best else None,
    )

    budget_line = (
        f"Aylık {_tl(profile.monthly_income)} gelirin var; gider ve mevcut "
        f"taksitler sonrası {_tl(profile.disposable_income)} nefes payı kalıyor."
    )

    # --- Bütçe uymuyor: zorlamak yok, alternatif var ----------------------
    if best is None:
        return AffordabilityDecision(
            verdict=Verdict.NOT_AFFORDABLE,
            headline="Bu alışverişi şu an rahat ödeyebileceğini söyleyemem.",
            reasons=[
                budget_line,
                f"En uzun vadede bile taksit/gelir oranı {_pct(installment_to_income_limit)} "
                "eşiğini veya kalan bütçe payını aşıyor.",
                "Seni zorlayacak bir teklif sunmayı doğru bulmuyorum.",
            ],
            metrics=metrics,
            offers=[_savings_offer(profile, amount, savings_rate)],
        )

    # --- Limit kapasitesi yetmiyor ---------------------------------------
    if amount > profile.funding_capacity:
        return AffordabilityDecision(
            verdict=Verdict.NOT_AFFORDABLE,
            headline="Bütçen uygun ama limitin bu tutara yetmiyor.",
            reasons=[
                budget_line,
                f"Kullanılabilir limitin {_tl(profile.available_limit)}, ön onaylı "
                f"artırımla birlikte {_tl(profile.funding_capacity)}'ye çıkıyor.",
                f"Talep edilen tutar {_tl(amount)}.",
            ],
            metrics=metrics,
            offers=[_savings_offer(profile, amount, savings_rate)],
        )

    installment_offers = [
        Offer(
            type=OfferType.INSTALLMENT,
            title=f"{fit.term_months} ay taksit",
            description=f"Aylık {_tl(fit.monthly_payment)}",
            amount=amount,
            term_months=fit.term_months,
            monthly_payment=fit.monthly_payment,
        )
        for fit in fits
    ]

    # --- Mevcut limitle alınabilir ---------------------------------------
    if amount <= profile.available_limit:
        return AffordabilityDecision(
            verdict=Verdict.AFFORDABLE,
            headline="Bu alışverişi rahatlıkla yapabilirsin.",
            reasons=[
                budget_line,
                f"{_tl(amount)} tutarı, {_tl(profile.available_limit)} kullanılabilir "
                "hazır limitinin içinde.",
                f"{best.term_months} ay vadede aylık {_tl(best.monthly_payment)} taksit; "
                f"taksit/gelir oranı {_pct(best.installment_to_income)} "
                f"(eşiğimiz {_pct(installment_to_income_limit)}).",
            ],
            metrics=metrics,
            offers=[
                Offer(
                    type=OfferType.READY_LIMIT,
                    title="Hazır limitini kullan",
                    description=(
                        f"{_tl(amount)} tutarı hazır limitinden karşıla, "
                        f"{best.term_months} ayda öde."
                    ),
                    amount=amount,
                    term_months=best.term_months,
                    monthly_payment=best.monthly_payment,
                ),
                *installment_offers,
            ],
        )

    # --- Limit artırımı gerekiyor ----------------------------------------
    needed = amount - profile.available_limit
    return AffordabilityDecision(
        verdict=Verdict.NEEDS_LIMIT_INCREASE,
        headline="Bütçen uygun, ama mevcut limitin biraz yetersiz.",
        reasons=[
            budget_line,
            f"Kullanılabilir limitin {_tl(profile.available_limit)}; bu alışveriş için "
            f"{_tl(needed)} ek limit gerekiyor.",
            f"Ön onaylı artırım kapasiten {_tl(profile.max_limit_increase)}.",
            f"{best.term_months} ay vadede aylık {_tl(best.monthly_payment)} taksit; "
            f"taksit/gelir oranı {_pct(best.installment_to_income)}.",
        ],
        metrics=metrics,
        offers=[
            Offer(
                type=OfferType.LIMIT_INCREASE,
                title=f"Limitini {_tl(needed)} artır",
                description=(
                    f"Artırım sonrası {_tl(amount)} tutarını hazır limitinden "
                    f"karşılayabilirsin."
                ),
                amount=needed,
                term_months=best.term_months,
                monthly_payment=best.monthly_payment,
            ),
            *installment_offers,
        ],
    )


def _savings_offer(profile: UserProfile, amount: float, savings_rate: float) -> Offer:
    """Alabilirlik olumsuzsa sunulan alternatif: birikim planı."""
    monthly_saving = max(profile.disposable_income, 0) * savings_rate

    if monthly_saving <= 0:
        return Offer(
            type=OfferType.SAVINGS_PLAN,
            title="Önce bütçene bakalım",
            description=(
                "Şu anki gelir-gider dengende birikim için pay kalmıyor. "
                "İstersen harcama alışkanlıklarını birlikte gözden geçirelim."
            ),
        )

    months = math.ceil(amount / monthly_saving)
    return Offer(
        type=OfferType.SAVINGS_PLAN,
        title="Birikim planı",
        description=(
            f"Ayda {_tl(monthly_saving)} kenara koyarsan yaklaşık {months} ayda "
            f"{_tl(amount)} biriktirirsin — faiz ödemeden."
        ),
        amount=amount,
        term_months=months,
        monthly_payment=monthly_saving,
    )
