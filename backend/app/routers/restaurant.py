"""Senaryo B — restoran akışı.

Akış:
    1. /analyze      fotoğraf -> mekân tanıma + kişi başı tahmini
    2. /clarify      mekân / semt / kişi sayısı / fiyat sorusuna yanıt
    3. /confirm-bill kullanıcı toplamı doğrular -> karar motoru + ödeme çözümleri
    4. Teklif kabul/ret ürün akışıyla aynı endpoint'i kullanır (/product/offer).

Semt her zaman doğrulatılır: yanlış semt yanlış fiyat demektir.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.models.decision import DecisionModel
from app.models.restaurant import (
    BillConfirmRequest,
    RestaurantAnalyzeResponse,
    RestaurantClarificationField,
    RestaurantClarifyRequest,
    VenueType,
)
from app.models.vehicle import Confidence
from app.services import conversation, restaurant_price_service, session_store, user_profile
from app.services.decision_service import evaluate_affordability
from app.services.session_store import RestaurantSession
from app.services.upload import read_image
from app.services.vlm_client import VLMError, build_vlm_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/restaurant", tags=["restaurant"])


def _estimated_total(session: RestaurantSession) -> float | None:
    a = session.analysis
    ortalama = a.per_person_midpoint
    if ortalama is None or not a.peopleCount:
        return None
    return round(ortalama * a.peopleCount, 2)


def _next_step(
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
        return (
            True,
            RestaurantClarificationField.PEOPLE,
            "Masada kaç kişisiniz?",
        )

    if session.confirmed_total is None:
        return (
            True,
            RestaurantClarificationField.PRICE,
            conversation.build_bill_question(a, _estimated_total(session)),
        )

    return False, None, None


def _to_response(session: RestaurantSession, message: str) -> RestaurantAnalyzeResponse:
    needs, field, question = _next_step(session)
    return RestaurantAnalyzeResponse(
        sessionId=session.session_id,
        analysis=session.analysis,
        message=message,
        needsClarification=needs,
        clarificationField=field,
        clarificationQuestion=question,
        suggestedDistrict=session.analysis.district,
        estimatedTotal=session.confirmed_total or _estimated_total(session),
        decision=DecisionModel.from_decision(session.decision) if session.decision else None,
    )


def _refresh_prices(session: RestaurantSession) -> None:
    """Semt veya mekân tipi değiştiğinde kişi başı aralığı yeniden hesaplar."""
    a = session.analysis
    aralik = restaurant_price_service.get_per_person_range(
        a.venueType, a.priceTier, a.district
    )
    if aralik:
        a.perPersonMin, a.perPersonMax = aralik


@router.post("/analyze", response_model=RestaurantAnalyzeResponse)
def analyze(
    image: UploadFile = File(..., description="Restoran / masa fotoğrafı"),
    sessionId: str | None = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> RestaurantAnalyzeResponse:
    data = read_image(image, settings)
    try:
        analysis = build_vlm_client(settings).analyze_restaurant(data, image.filename or "")
    except VLMError as exc:
        logger.error("VLM çağrısı başarısız: %s", exc)
        raise HTTPException(502, str(exc) + " Birazdan tekrar dener misin?") from exc

    session = session_store.save(
        RestaurantSession(
            session_id=sessionId or session_store.new_session_id(), analysis=analysis
        )
    )

    logger.info(
        "restaurant/analyze: session=%s mekan=%s semt=%s kişi=%s",
        session.session_id,
        analysis.venueName,
        analysis.district,
        analysis.peopleCount,
    )

    return _to_response(
        session, conversation.build_restaurant_message(analysis, _estimated_total(session))
    )


@router.post("/clarify", response_model=RestaurantAnalyzeResponse)
def clarify(payload: RestaurantClarifyRequest) -> RestaurantAnalyzeResponse:
    session = session_store.get_typed(payload.sessionId, RestaurantSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")

    a = session.analysis
    value = payload.value.strip()

    if payload.field is RestaurantClarificationField.DISTRICT:
        a.district = value
        session.district_confirmed = True
        _refresh_prices(session)
        mesaj = f"Teşekkürler — {value} olarak aldım."

    elif payload.field is RestaurantClarificationField.PEOPLE:
        try:
            kisi = int(value)
        except ValueError as exc:
            raise HTTPException(422, "Kişi sayısını rakamla yazar mısın?") from exc
        if not 1 <= kisi <= 20:
            raise HTTPException(422, "Kişi sayısı 1 ile 20 arasında olmalı.")
        a.peopleCount = kisi
        mesaj = f"{kisi} kişi olarak aldım."

    elif payload.field is RestaurantClarificationField.PRICE:
        return _apply_total(session, _parse_amount(value))

    else:  # VENUE
        a.venueName = value
        if a.venueType is VenueType.UNKNOWN:
            a.venueType = VenueType.RESTAURANT
        _refresh_prices(session)
        mesaj = f"Teşekkürler — {value} olarak aldım."

    a.confidence = Confidence.HIGH
    a.needsClarification = False
    a.clarificationField = None
    a.clarificationQuestion = None
    session_store.save(session)
    return _to_response(session, mesaj)


def _parse_amount(value: str) -> float:
    try:
        return float(value.replace(".", "").replace(",", "."))
    except ValueError as exc:
        raise HTTPException(422, "Tutarı sayı olarak yazar mısın?") from exc


@router.post("/confirm-bill", response_model=RestaurantAnalyzeResponse)
def confirm_bill(
    payload: BillConfirmRequest, settings: Settings = Depends(get_settings)
) -> RestaurantAnalyzeResponse:
    session = session_store.get_typed(payload.sessionId, RestaurantSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")
    return _apply_total(session, payload.total, settings)


def _apply_total(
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

    perk = conversation.card_perk_line(session.analysis.venueType)
    return _to_response(
        session, conversation.build_decision_message(session.analysis, decision, perk)
    )
