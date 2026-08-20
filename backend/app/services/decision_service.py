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
    PERSONAL_LOAN = "personal_loan"
    """İhtiyaç kredisi — hazır limit ve artırım kapasitesinin yetmediği tutarlar."""
    VEHICLE_LOAN = "vehicle_loan"
    HIGHER_DOWN_PAYMENT = "higher_down_payment"
    LOWER_PRICE_RANGE = "lower_price_range"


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
    dti_limit: float
    """Kararda kullanılan DTI eşiği — arayüz "eşik %50"yi buradan yazar,
    sabit metinden değil."""
    installment_to_income_limit: float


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

    # Gerçek profil kaynağı bağlandığında gelir 0 gelebilir; bölme hatasıyla 500
    # dönmek yerine "bu vade uymuyor" demek doğru davranış.
    if income <= 0:
        return None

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


def _binding_reason(
    profile: UserProfile,
    amount: float,
    *,
    monthly_rate: float,
    longest_term: int,
    dti_limit: float,
    installment_to_income_limit: float,
) -> str:
    """Hangi kural reddi doğurdu? En uzun vadedeki taksitle bakılır.

    Üç eşik de "bütçe yetmiyor" der ama sebepleri farklıdır ve kullanıcının
    yapabileceği şey de farklıdır: gelir azsa vade/tutar, mevcut borç çoksa önce
    o borçlar. Tek bir genel cümle bu ayrımı gizliyordu — özellikle geliri iyi
    ama borcu çok olan profilde yanıltıcıydı.
    """
    sim = simulate_loan(
        amount, 0, longest_term, monthly_rate=monthly_rate, allowed_terms=[longest_term]
    )
    taksit = sim.monthly_payment
    gelir = profile.monthly_income

    if gelir <= 0:
        return "Gelir bilgin olmadan taksit önermek doğru olmaz."

    # Sıra önemli: taksitin KENDİSİ zaten eşiği aşıyorsa sorun tutarın büyüklüğü,
    # mevcut borç değil. "Borcun çok" demek ancak taksit tek başına uygunken ve
    # toplamı eşiği aşırıyorsa doğru — ve ancak gerçekten borcu varsa.
    if taksit / gelir > installment_to_income_limit:
        return (
            f"En uzun vadede bile aylık taksit {_tl(taksit)} oluyor; bu tek başına "
            f"gelirinin {_pct(installment_to_income_limit)} eşiğinin üstünde."
        )

    if (
        profile.existing_monthly_debt > 0
        and (profile.existing_monthly_debt + taksit) / gelir > dti_limit
    ):
        return (
            f"Taksitin kendisi ({_tl(taksit)}) sınırların içinde, ama mevcut aylık "
            f"{_tl(profile.existing_monthly_debt)} borcunla toplanınca gelirinin "
            f"{_pct(dti_limit)} sınırını aşıyor. Kısıt gelirin değil, üzerindeki borç yükü."
        )

    return (
        f"En uzun vadede bile aylık {_tl(taksit)} taksit çıkıyor; gider ve mevcut "
        f"taksitler sonrası kalan {_tl(profile.disposable_income)} bunu kaldırmıyor."
    )


def evaluate_affordability(
    profile: UserProfile,
    amount: float,
    *,
    term_options: tuple[int, ...] | list[int],
    monthly_rate: float,
    dti_limit: float = DEFAULT_DTI_LIMIT,
    installment_to_income_limit: float = DEFAULT_INSTALLMENT_TO_INCOME_LIMIT,
    savings_rate: float = DEFAULT_SAVINGS_RATE,
    personal_loan_terms: tuple[int, ...] | list[int] = (12, 24, 36),
) -> AffordabilityDecision:
    """Bir satın alma tutarı için alabilirlik kararı üretir.

    Vadeler artan sırada denenir; bütçeye uyan **en kısa** vade seçilir — kullanıcıyı
    gereksiz uzun vadeye ve fazla faize itmemek için.

    Ürün merdiveni: hazır limit -> limit artırımı -> ihtiyaç kredisi -> birikim planı.
    Limit ürünleri tutarı karşılamıyorsa akıl "alamazsın" değil, "bu ürünle olur";
    yalnızca bütçe de yetmiyorsa dürüst ret verilir.
    """
    if amount <= 0:
        raise ValueError("Tutar sıfırdan büyük olmalı.")

    budget_line = (
        f"Aylık {_tl(profile.monthly_income)} gelirin var; gider ve mevcut "
        f"taksitler sonrası {_tl(profile.disposable_income)} nefes payı kalıyor."
    )

    # --- Limit ürünleri (hazır limit + artırım) tutarı karşılamıyor -------
    # ÖNEMLİ SIRA: bu kontrol perakende vade denemesinden ÖNCE yapılır. Aksi
    # halde büyük bir tutar kısa perakende vadelerinde (3-12 ay) yüksek taksit
    # ürettiği için "best is None" dalına düşer ve ihtiyaç kredisi hiç
    # denenmeden dürüst ret dönerdi — bu tam olarak canlıda yakalanan hataydı:
    # 180.000 TL gelirli kullanıcıya 600.000 TL'lik bir alışveriş için "alamazsın"
    # deniyordu, oysa ihtiyaç kredisiyle rahatça karşılanabiliyordu.
    if amount > profile.funding_capacity:
        return _evaluate_personal_loan(
            profile, amount, budget_line,
            monthly_rate=monthly_rate,
            dti_limit=dti_limit,
            installment_to_income_limit=installment_to_income_limit,
            savings_rate=savings_rate,
            personal_loan_terms=personal_loan_terms,
        )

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
        dti_limit=dti_limit,
        installment_to_income_limit=installment_to_income_limit,
    )

    # --- Bütçe uymuyor (limit yeterli ama taksit ağır): zorlamak yok ------
    if best is None:
        return AffordabilityDecision(
            verdict=Verdict.NOT_AFFORDABLE,
            headline="Bu alışverişi şu an rahat ödeyebileceğini söyleyemem.",
            reasons=[
                budget_line,
                _binding_reason(
                    profile,
                    amount,
                    monthly_rate=monthly_rate,
                    longest_term=terms[-1],
                    dti_limit=dti_limit,
                    installment_to_income_limit=installment_to_income_limit,
                ),
                "Seni zorlayacak bir teklif sunmayı doğru bulmuyorum.",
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


def _evaluate_personal_loan(
    profile: UserProfile,
    amount: float,
    budget_line: str,
    *,
    monthly_rate: float,
    dti_limit: float,
    installment_to_income_limit: float,
    savings_rate: float,
    personal_loan_terms: tuple[int, ...] | list[int],
) -> AffordabilityDecision:
    """Hazır limit + artırım kapasitesi yetmeyen tutarlar için ihtiyaç kredisi dener.

    Bulunursa: onaylı (affordable) + ihtiyaç kredisi teklifi.
    Bulunamazsa: dürüst ret + birikim planı (borç büyütülmez).
    """
    kredi_vadeleri = sorted(personal_loan_terms)
    kredi_uygun = [
        fit
        for term in kredi_vadeleri
        if (
            fit := _fits(
                profile, amount, term,
                monthly_rate=monthly_rate,
                term_options=kredi_vadeleri,
                dti_limit=dti_limit,
                installment_to_income_limit=installment_to_income_limit,
            )
        )
        is not None
    ]

    metrics = AffordabilityMetrics(
        requested_amount=amount,
        monthly_income=profile.monthly_income,
        disposable_income=profile.disposable_income,
        available_limit=profile.available_limit,
        selected_term_months=kredi_uygun[0].term_months if kredi_uygun else None,
        monthly_payment=kredi_uygun[0].monthly_payment if kredi_uygun else None,
        installment_to_income=kredi_uygun[0].installment_to_income if kredi_uygun else None,
        debt_to_income=kredi_uygun[0].debt_to_income if kredi_uygun else None,
        dti_limit=dti_limit,
        installment_to_income_limit=installment_to_income_limit,
    )

    if not kredi_uygun:
        return AffordabilityDecision(
            verdict=Verdict.NOT_AFFORDABLE,
            headline="Bu alışverişi şu an rahat ödeyebileceğini söyleyemem.",
            reasons=[
                budget_line,
                f"Kullanılabilir limitin {_tl(profile.available_limit)}, ön onaylı "
                f"artırımla birlikte {_tl(profile.funding_capacity)}'ye çıkıyor.",
                # İhtiyaç kredisi basamağı kapalıysa (ör. restoran hesabı) o basamak
                # hakkında cümle kurulmaz; olmayan bir seçeneği reddetmiş gibi görünür.
                *(
                    [
                        _binding_reason(
                            profile,
                            amount,
                            monthly_rate=monthly_rate,
                            longest_term=kredi_vadeleri[-1],
                            dti_limit=dti_limit,
                            installment_to_income_limit=installment_to_income_limit,
                        )
                    ]
                    if kredi_vadeleri
                    else []
                ),
                "Seni zorlayacak bir teklif sunmayı doğru bulmuyorum.",
            ],
            metrics=metrics,
            offers=[_savings_offer(profile, amount, savings_rate)],
        )

    kredi = kredi_uygun[0]
    return AffordabilityDecision(
        verdict=Verdict.AFFORDABLE,
        headline="Hazır limitin yetmiyor ama ihtiyaç kredisiyle alabilirsin.",
        reasons=[
            budget_line,
            f"Limit ürünlerin en fazla {_tl(profile.funding_capacity)}'ye kadar "
            f"çıkıyor; talep edilen tutar {_tl(amount)}.",
            f"İhtiyaç kredisiyle {kredi.term_months} ay vadede aylık "
            f"{_tl(kredi.monthly_payment)} taksit; taksit/gelir oranı "
            f"{_pct(kredi.installment_to_income)} (eşiğimiz {_pct(installment_to_income_limit)}).",
        ],
        metrics=metrics,
        offers=[
            Offer(
                type=OfferType.PERSONAL_LOAN,
                title=f"İhtiyaç kredisi · {kredi.term_months} ay",
                description=f"{_tl(amount)} kredi, aylık {_tl(kredi.monthly_payment)}",
                amount=amount,
                term_months=kredi.term_months,
                monthly_payment=kredi.monthly_payment,
            ),
            *[
                Offer(
                    type=OfferType.INSTALLMENT,
                    title=f"{f.term_months} ay vade",
                    description=f"Aylık {_tl(f.monthly_payment)}",
                    amount=amount,
                    term_months=f.term_months,
                    monthly_payment=f.monthly_payment,
                )
                for f in kredi_uygun
            ],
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


# --- Taşıt kredisi (Senaryo C) -----------------------------------------
#
# Perakendeden farkı: taşıt kredisinin tavanı hazır limit değildir — kredi aracın
# kendisiyle güvence altındadır. Bu yüzden limit kontrolü uygulanmaz, yalnızca
# bütçe eşikleri bakılır. Bütçe yetmiyorsa borç büyütmek yerine ne kadar peşinat
# gerektiği söylenir.


def max_affordable_installment(
    profile: UserProfile,
    *,
    dti_limit: float = DEFAULT_DTI_LIMIT,
    installment_to_income_limit: float = DEFAULT_INSTALLMENT_TO_INCOME_LIMIT,
) -> float:
    """Üç eşiği birden sağlayan en yüksek aylık taksit."""
    if profile.monthly_income <= 0:
        return 0.0
    return max(
        0.0,
        min(
            profile.monthly_income * installment_to_income_limit,
            profile.monthly_income * dti_limit - profile.existing_monthly_debt,
            profile.disposable_income,
        ),
    )


def _principal_for_installment(installment: float, monthly_rate: float, months: int) -> float:
    """Verilen taksitle çekilebilecek azami anapara (anüitenin tersi)."""
    if monthly_rate == 0:
        return installment * months
    growth = (1 + monthly_rate) ** months
    return installment * (growth - 1) / (monthly_rate * growth)


def evaluate_vehicle_affordability(
    profile: UserProfile,
    vehicle_price: float,
    down_payment: float,
    *,
    term_options: tuple[int, ...] | list[int],
    monthly_rate: float,
    dti_limit: float = DEFAULT_DTI_LIMIT,
    installment_to_income_limit: float = DEFAULT_INSTALLMENT_TO_INCOME_LIMIT,
) -> AffordabilityDecision:
    """Bir araç için taşıt kredisi alabilirliği.

    Bütçe yetmiyorsa uzun vadeye kaçmak yerine gereken peşinat hesaplanır.
    """
    if vehicle_price <= 0:
        raise ValueError("Araç fiyatı sıfırdan büyük olmalı.")
    if down_payment >= vehicle_price:
        raise ValueError("Peşinat araç fiyatından küçük olmalı.")

    kredi = vehicle_price - down_payment
    terms = sorted(term_options)

    fits = [
        fit
        for term in terms
        if (
            fit := _fits(
                profile,
                kredi,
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
        requested_amount=kredi,
        monthly_income=profile.monthly_income,
        disposable_income=profile.disposable_income,
        available_limit=profile.available_limit,
        selected_term_months=best.term_months if best else None,
        monthly_payment=best.monthly_payment if best else None,
        installment_to_income=best.installment_to_income if best else None,
        debt_to_income=best.debt_to_income if best else None,
        dti_limit=dti_limit,
        installment_to_income_limit=installment_to_income_limit,
    )

    butce = (
        f"Aylık {_tl(profile.monthly_income)} gelirin var; gider ve mevcut taksitler "
        f"sonrası {_tl(profile.disposable_income)} nefes payı kalıyor."
    )

    if best is not None:
        return AffordabilityDecision(
            verdict=Verdict.AFFORDABLE,
            headline="Bu araç bütçene uyuyor.",
            reasons=[
                butce,
                f"{_tl(vehicle_price)} araç, {_tl(down_payment)} peşinat ile "
                f"{_tl(kredi)} kredi demek.",
                f"{best.term_months} ay vadede aylık {_tl(best.monthly_payment)} taksit; "
                f"taksit/gelir oranı {_pct(best.installment_to_income)} "
                f"(eşiğimiz {_pct(installment_to_income_limit)}).",
            ],
            metrics=metrics,
            offers=[
                Offer(
                    type=OfferType.VEHICLE_LOAN,
                    title=f"Taşıt kredisi · {best.term_months} ay",
                    description=f"{_tl(kredi)} kredi, aylık {_tl(best.monthly_payment)}",
                    amount=kredi,
                    term_months=best.term_months,
                    monthly_payment=best.monthly_payment,
                ),
                *[
                    Offer(
                        type=OfferType.INSTALLMENT,
                        title=f"{fit.term_months} ay vade",
                        description=f"Aylık {_tl(fit.monthly_payment)}",
                        amount=kredi,
                        term_months=fit.term_months,
                        monthly_payment=fit.monthly_payment,
                    )
                    for fit in fits
                ],
            ],
        )

    # Bütçe yetmiyor: uzun vadeye kaçmak yerine gereken peşinatı söyle.
    azami_taksit = max_affordable_installment(
        profile,
        dti_limit=dti_limit,
        installment_to_income_limit=installment_to_income_limit,
    )
    en_uzun = terms[-1]
    azami_kredi = _principal_for_installment(azami_taksit, monthly_rate, en_uzun)
    gereken_pesinat = max(0.0, vehicle_price - azami_kredi)

    reasons = [
        butce,
        f"Bu araç için {_tl(kredi)} kredi gerekiyor; bütçenle "
        f"en fazla {_tl(azami_kredi)} kredi kullanabilirsin "
        f"({en_uzun} ay vadede aylık {_tl(azami_taksit)} taksit).",
    ]

    offers = [
        Offer(
            type=OfferType.HIGHER_DOWN_PAYMENT,
            title="Peşinatı artır",
            description=(
                f"{_tl(gereken_pesinat)} peşinatla bu araç bütçene uyar."
            ),
            amount=gereken_pesinat,
            term_months=en_uzun,
            monthly_payment=azami_taksit,
        ),
        Offer(
            type=OfferType.LOWER_PRICE_RANGE,
            title="Daha uygun bir araca bak",
            description=(
                f"{_tl(down_payment)} peşinatınla yaklaşık "
                f"{_tl(down_payment + azami_kredi)} bandındaki araçlar bütçene uyuyor."
            ),
            amount=down_payment + azami_kredi,
        ),
    ]

    return AffordabilityDecision(
        verdict=Verdict.NOT_AFFORDABLE,
        headline="Bu aracı şu an rahat ödeyebileceğini söyleyemem.",
        reasons=reasons + ["Seni zorlayacak bir teklif sunmayı doğru bulmuyorum."],
        metrics=metrics,
        offers=offers,
    )
