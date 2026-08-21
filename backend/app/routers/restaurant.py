"""Senaryo B — restoran akışı.

Akış:
    1. /analyze      fotoğraf -> mekân tanıma + kişi başı tahmini
    2. /clarify      mekân / semt / kişi sayısı / fiyat sorusuna yanıt
    3. /confirm-bill kullanıcı toplamı doğrular -> karar motoru + ödeme çözümleri
    4. Teklif kabul/ret ürün akışıyla aynı endpoint'i kullanır (/product/offer);
       o uç restoran oturumlarını da kabul eder.

Semt her zaman doğrulatılır: yanlış semt yanlış fiyat demektir.

Adım mantığı `services/flow.py` içinde; burası HTTP kabuğu.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.models.restaurant import (
    BillConfirmRequest,
    RestaurantAnalyzeResponse,
    RestaurantClarificationField,
    RestaurantClarifyRequest,
    VenueType,
)
from app.models.vehicle import Confidence
from app.services import conversation, flow, session_store
from app.services.session_store import RestaurantSession
from app.services.upload import read_image
from app.services.vlm_client import VLMError, build_vlm_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/restaurant", tags=["restaurant"])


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

    session = RestaurantSession(
        session_id=sessionId or session_store.new_session_id(), analysis=analysis
    )
    # Kişi başı aralık modelin hafızasından değil semt tablosundan gelsin —
    # kaydetmeden ÖNCE, çünkü save() o anki hâli serileştiriyor.
    flow.refresh_restaurant_prices(session)
    session_store.save(session)

    logger.info(
        "restaurant/analyze: session=%s mekan=%s semt=%s kişi=%s",
        session.session_id,
        analysis.venueName,
        analysis.district,
        analysis.peopleCount,
    )

    return flow.restaurant_response(
        session,
        conversation.build_restaurant_message(analysis, flow.restaurant_estimated_total(session)),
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
        flow.refresh_restaurant_prices(session)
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
        return flow.apply_total(session, flow.parse_amount(value))

    else:  # VENUE
        a.venueName = value
        if a.venueType is VenueType.UNKNOWN:
            a.venueType = VenueType.RESTAURANT
        flow.refresh_restaurant_prices(session)
        mesaj = f"Teşekkürler — {value} olarak aldım."

    a.confidence = Confidence.HIGH
    a.needsClarification = False
    a.clarificationField = None
    a.clarificationQuestion = None
    session_store.save(session)
    return flow.restaurant_response(session, mesaj)


@router.post("/confirm-bill", response_model=RestaurantAnalyzeResponse)
def confirm_bill(
    payload: BillConfirmRequest, settings: Settings = Depends(get_settings)
) -> RestaurantAnalyzeResponse:
    session = session_store.get_typed(payload.sessionId, RestaurantSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")
    return flow.apply_total(session, payload.total, settings)
