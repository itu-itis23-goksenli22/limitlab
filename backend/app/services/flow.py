"""Senaryo akışlarının ortak adım mantığı.

Daha önce bu fonksiyonlar router'ların içinde alt çizgili "özel" isimlerle
duruyordu ve sohbet katmanı onları dışarıdan çağırıyordu
(`product_router._to_response`, `restaurant_router._next_step` …). İki giriş
noktası (REST uçları ve /chat) aynı mantığı paylaştığı için mantık buraya alındı:
router'lar HTTP kabuğu, burası akış.

Her senaryo için üç şey var:
    *_next_step  : sohbette sıradaki soru (yoksa "adım kalmadı")
    *_response   : oturumun o anki hâlinden API zarfı
    apply_*      : kullanıcının doğruladığı tutarla karar motorunu çalıştırır
"""

from __future__ import annotations

import logging
import re

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.models.decision import DecisionModel
from app.models.product import ProductAnalyzeResponse, ProductClarificationField
from app.models.restaurant import RestaurantAnalyzeResponse, RestaurantClarificationField
from app.models.vehicle import ClarificationField, VehicleAnalyzeResponse, VehicleCondition
from app.services import conversation, restaurant_price_service, session_store, user_profile
from app.services.decision_service import evaluate_affordability
from app.services.session_store import ProductSession, RestaurantSession, VehicleSession

logger = logging.getLogger(__name__)

#: Serbest metinden tutar yakalama: "4500", "4.500 TL", "yaklaşık 4.500,50 lira".
_AMOUNT_RE = re.compile(r"\d[\d.,\s]*")


def find_amount(text: str) -> float | None:
    """Metindeki tutarı çıkarır; sayı yoksa None.

    Sohbette tutar nadiren çıplak gelir; "4.500 TL" ya da "yaklaşık 4500" yazılır.
    Ham `float()` bunları reddedip 422 döndürüyordu. Birden fazla sayı varsa
    (örn. "3 kişi 1500 TL") en büyüğü alınır — tutar pratikte en büyük sayıdır.

    Bilinen sınır: "50 bin" gibi çarpan sözcükleri anlaşılmaz, 50 olarak okunur.
    """
    adaylar: list[float] = []
    for parca in _AMOUNT_RE.findall(text):
        # Türkçe yazım: nokta binlik ayracı, virgül ondalık.
        ham = parca.replace(" ", "").replace(".", "").replace(",", ".").strip(".")
        if ham:
            adaylar.append(float(ham))

    return max(adaylar) if adaylar else None


def parse_amount(text: str) -> float:
    """`find_amount`in istisna atan hâli — bekleyen soru yanıtlanırken kullanılır.

    Raises:
        HTTPException: metinde sayı yoksa (422).
    """
    tutar = find_amount(text)
    if tutar is None:
        raise HTTPException(422, "Tutarı sayı olarak yazar mısın?")
    return tutar


# --- Senaryo A: ürün ----------------------------------------------------


def product_next_step(
    session: ProductSession,
) -> tuple[bool, ProductClarificationField | None, str | None]:
    """Sohbette sıradaki adım.

    VLM'in sorusu önceliklidir. Model emin olsa bile fiyat **her zaman** kullanıcıya
    doğrulatılır — alabilirlik hesabı model tahmini üzerinden değil, doğrulanmış
    fiyat üzerinden yapılır (bkz. contracts/prompts/product_analysis_v1.md § 2).
    """
    a = session.analysis
    if a.needsClarification:
        return True, a.clarificationField, a.clarificationQuestion
    if session.confirmed_price is None:
        return True, ProductClarificationField.PRICE, conversation.build_price_question(a)
    return False, None, None


def product_suggested_price(
    session: ProductSession, field: ProductClarificationField | None
) -> float | None:
    """Arayüze "şu fiyat doğru mu?" diye onaylatılacak tutarı verir.

    Model fiyatı kendisi soruyorsa (aralığı çok geniş, emin değil) hiçbir tutar
    önerilmez — kullanıcıya "evet, doğru" dedirtmek yanıltıcı olurdu; fiyatı
    serbest yazması istenir.
    """
    if session.confirmed_price is not None:
        return session.confirmed_price
    if field is ProductClarificationField.PRICE and not session.analysis.needsClarification:
        return session.analysis.price_midpoint
    return None


def product_response(session: ProductSession, message: str) -> ProductAnalyzeResponse:
    needs, field, question = product_next_step(session)
    return ProductAnalyzeResponse(
        sessionId=session.session_id,
        analysis=session.analysis,
        message=message,
        needsClarification=needs,
        clarificationField=field,
        clarificationQuestion=question,
        suggestedPrice=product_suggested_price(session, field),
        decision=DecisionModel.from_decision(session.decision) if session.decision else None,
    )


def apply_price(
    session: ProductSession,
    price: float,
    settings: Settings | None = None,
) -> ProductAnalyzeResponse:
    settings = settings or get_settings()
    if price <= 0:
        raise HTTPException(422, "Fiyat sıfırdan büyük olmalı.")

    session.confirmed_price = price
    session.analysis.needsClarification = False
    session.analysis.clarificationField = None
    session.analysis.clarificationQuestion = None

    decision = evaluate_affordability(
        user_profile.get_profile(session.profile_id),
        price,
        term_options=settings.retail_term_options,
        monthly_rate=settings.loan_monthly_rate,
        dti_limit=settings.dti_limit,
        installment_to_income_limit=settings.installment_to_income_limit,
        savings_rate=settings.savings_rate,
        personal_loan_terms=settings.personal_loan_term_options,
    )
    session.decision = decision
    session_store.save(session)

    logger.info(
        "product/decision: session=%s price=%.2f verdict=%s offers=%d",
        session.session_id,
        price,
        decision.verdict.value,
        len(decision.offers),
    )

    return product_response(session, conversation.build_decision_message(session.analysis, decision))


# --- Senaryo B: restoran ------------------------------------------------


def restaurant_estimated_total(session: RestaurantSession) -> float | None:
    a = session.analysis
    ortalama = a.per_person_midpoint
    if ortalama is None or not a.peopleCount:
        return None
    return round(ortalama * a.peopleCount, 2)


def restaurant_next_step(
    session: RestaurantSession,
) -> tuple[bool, RestaurantClarificationField | None, str | None]:
    """Sıradaki adım: VLM'in sorusu > semt doğrulaması > hesap doğrulaması."""
    a = session.analysis
    if a.needsClarification:
        return True, a.clarificationField, a.clarificationQuestion

    # Model semt konusunda emin olsa bile doğrulatılır.
    if a.district and not session.district_confirmed:
        return (
            True,
            RestaurantClarificationField.DISTRICT,
            conversation.DISTRICT_QUESTION_TEMPLATE.format(semt=a.district),
        )

    # Kişi başı tahmin var ama kişi sayısı yoksa toplam hesaplanamaz.
    # Dış cephe fotoğraflarında bu sık oluyor — sormak gerekiyor.
    if a.peopleCount is None and a.perPersonMin is not None:
        return True, RestaurantClarificationField.PEOPLE, "Masada kaç kişisiniz?"

    if session.confirmed_total is None:
        return (
            True,
            RestaurantClarificationField.PRICE,
            conversation.build_bill_question(a, restaurant_estimated_total(session)),
        )

    return False, None, None


def restaurant_response(session: RestaurantSession, message: str) -> RestaurantAnalyzeResponse:
    needs, field, question = restaurant_next_step(session)
    return RestaurantAnalyzeResponse(
        sessionId=session.session_id,
        analysis=session.analysis,
        message=message,
        needsClarification=needs,
        clarificationField=field,
        clarificationQuestion=question,
        suggestedDistrict=session.analysis.district,
        estimatedTotal=session.confirmed_total or restaurant_estimated_total(session),
        decision=DecisionModel.from_decision(session.decision) if session.decision else None,
    )


def refresh_restaurant_prices(session: RestaurantSession) -> None:
    """Semt veya mekân tipi değiştiğinde kişi başı aralığı yeniden hesaplar."""
    a = session.analysis
    aralik = restaurant_price_service.get_per_person_range(a.venueType, a.priceTier, a.district)
    if aralik:
        a.perPersonMin, a.perPersonMax = aralik


def apply_total(
    session: RestaurantSession, total: float, settings: Settings | None = None
) -> RestaurantAnalyzeResponse:
    settings = settings or get_settings()
    if total <= 0:
        raise HTTPException(422, "Tutar sıfırdan büyük olmalı.")

    session.confirmed_total = total
    session.analysis.needsClarification = False
    session.analysis.clarificationField = None
    session.analysis.clarificationQuestion = None

    decision = evaluate_affordability(
        user_profile.get_profile(session.profile_id),
        total,
        term_options=settings.retail_term_options,
        monthly_rate=settings.loan_monthly_rate,
        dti_limit=settings.dti_limit,
        installment_to_income_limit=settings.installment_to_income_limit,
        savings_rate=settings.savings_rate,
        # Restoran/kahve faturası için ihtiyaç kredisi ASLA teklif edilmez —
        # günlük harcama borçlandırmayla değil ya savunulabilir taksitle ya da
        # dürüst retle çözülür (sorumlu bankacılık ilkesi). Boş liste, karar
        # motorunun ihtiyaç kredisi denemesini tamamen atlamasını sağlar.
        personal_loan_terms=[],
    )
    session.decision = decision
    session_store.save(session)

    logger.info(
        "restaurant/decision: session=%s tutar=%.2f -> %s",
        session.session_id,
        total,
        decision.verdict.value,
    )

    # Kart avantajı: taksit/hazır limit teklifi varsa mekân tipine göre ek satır.
    perk = conversation.card_perk_line(session.analysis.venueType)
    return restaurant_response(
        session, conversation.build_decision_message(session.analysis, decision, perk)
    )


# --- Senaryo C: araç ----------------------------------------------------


def effective_condition(session: VehicleSession) -> VehicleCondition | None:
    """Kullanıcıya sorulmadan bilinebilen sıfır/2. el tercihi.

    Üretimi bitmiş bir modelin sıfırı yoktur; "sıfır mı, 2. el mi?" diye sormak
    anlamsız. Tek seçenek varsa o seçilir.
    """
    if session.condition is not None:
        return session.condition

    price = session.price
    if price is None:
        return None
    if price.has_new and not price.has_used:
        return VehicleCondition.NEW
    if price.has_used and not price.has_new:
        return VehicleCondition.USED
    return None


def vehicle_next_step(
    session: VehicleSession,
) -> tuple[bool, ClarificationField | None, str | None]:
    """Sohbette sıradaki adımı belirler.

    VLM'in sorusu önceliklidir. Sonra iki orchestrator sorusu gelir — ikisi de
    VLM'in işi değil (bkz. contracts/prompts/vehicle_analysis_v1.md § 2):

    1. Fiyat: bu model için gerçek verimiz yoksa gövde tipi tahminini "bu aracın
       fiyatı" diye sunmayız, kullanıcıya sorarız.
    2. Sıfır/2. el: yalnızca iki seçenek de varsa sorulur.
    """
    a = session.analysis
    if a.needsClarification:
        return True, a.clarificationField, a.clarificationQuestion

    price = session.price
    if session.confirmed_price is None and (price is None or price.needs_confirmation):
        return (
            True,
            ClarificationField.PRICE,
            conversation.build_vehicle_price_question(a, price),
        )

    if (
        session.confirmed_price is None
        and session.condition is None
        and price is not None
        and price.offers_both_conditions
    ):
        return True, ClarificationField.CONDITION, conversation.CONDITION_QUESTION

    return False, None, None


def vehicle_response(session: VehicleSession, message: str) -> VehicleAnalyzeResponse:
    needs, field, question = vehicle_next_step(session)
    return VehicleAnalyzeResponse(
        sessionId=session.session_id,
        analysis=session.analysis,
        price=session.price,
        confirmedPrice=session.confirmed_price,
        condition=effective_condition(session),
        message=message,
        needsClarification=needs,
        clarificationField=field,
        clarificationQuestion=question,
    )


def apply_vehicle_price(session: VehicleSession, price: float) -> VehicleAnalyzeResponse:
    """Kullanıcının verdiği araç fiyatını oturuma işler."""
    if price <= 0:
        raise HTTPException(422, "Fiyat sıfırdan büyük olmalı.")

    session.confirmed_price = price
    session_store.save(session)

    logger.info("vehicle/price: session=%s fiyat=%.0f (kullanıcı verdi)", session.session_id, price)
    return vehicle_response(
        session,
        f"{conversation.format_try(price)} olarak aldım. "
        "Peşinat ve vadeyi seçersen taksitini hesaplayabilirim.",
    )
