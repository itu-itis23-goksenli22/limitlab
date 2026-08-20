"""Senaryo A — perakende ürün akışı (Kişi 2 orchestrator + Kişi 3 kontrat).

Akış:
    1. /analyze       fotoğraf  -> ürün tanıma + tahmini fiyat aralığı
    2. /clarify       marka / model / fiyat sorusuna yanıt
    3. /confirm-price kullanıcı fiyatı doğrular -> karar motoru çalışır
    4. /offer         teklif kabul / ret (yanıtsız bırakmak da geçerli bir sonuçtur)

Adım mantığı `services/flow.py` içinde; burası HTTP kabuğu. Sohbet katmanı da
aynı akışı oradan çağırıyor.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.models.product import (
    OfferDecisionRequest,
    OfferDecisionResponse,
    PriceConfirmRequest,
    ProductAnalyzeResponse,
    ProductClarificationField,
    ProductClarifyRequest,
)
from app.models.vehicle import Confidence
from app.services import conversation, flow, session_store
from app.services.session_store import ProductSession
from app.services.upload import read_image
from app.services.vlm_client import VLMError, build_vlm_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/product", tags=["product"])


@router.post("/analyze", response_model=ProductAnalyzeResponse)
def analyze(
    image: UploadFile = File(..., description="Ürün fotoğrafı"),
    sessionId: str | None = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> ProductAnalyzeResponse:
    """Ürün fotoğrafını analiz eder ve fiyat doğrulaması ister."""
    data = read_image(image, settings)
    try:
        analysis = build_vlm_client(settings).analyze_product(data, image.filename or "")
    except VLMError as exc:
        logger.error("VLM çağrısı başarısız: %s", exc)
        raise HTTPException(502, str(exc) + " Birazdan tekrar dener misin?") from exc

    session = session_store.save(
        ProductSession(
            session_id=sessionId or session_store.new_session_id(),
            analysis=analysis,
        )
    )

    logger.info(
        "product/analyze: session=%s brand=%s name=%s confidence=%s clarify=%s",
        session.session_id,
        analysis.brand,
        analysis.productName,
        analysis.confidence.value,
        analysis.needsClarification,
    )

    return flow.product_response(session, conversation.build_product_message(analysis))


@router.post("/clarify", response_model=ProductAnalyzeResponse)
def clarify(payload: ProductClarifyRequest) -> ProductAnalyzeResponse:
    """Marka / model / fiyat sorusuna verilen yanıtı oturuma işler."""
    session = session_store.get_typed(payload.sessionId, ProductSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")

    analysis = session.analysis
    value = payload.value.strip()

    if payload.field is ProductClarificationField.PRICE:
        return flow.apply_price(session, flow.parse_amount(value))

    if payload.field is ProductClarificationField.BRAND:
        analysis.brand = value
    else:
        analysis.productName = value

    # Kullanıcı bilgiyi kendisi verdi: artık tahmin değil, kesin bilgi.
    analysis.confidence = Confidence.HIGH
    analysis.needsClarification = False
    analysis.clarificationField = None
    analysis.clarificationQuestion = None
    session_store.save(session)

    message = f"Teşekkürler — {analysis.display_name} olarak güncelledim."
    return flow.product_response(session, message)


@router.post("/confirm-price", response_model=ProductAnalyzeResponse)
def confirm_price(
    payload: PriceConfirmRequest,
    settings: Settings = Depends(get_settings),
) -> ProductAnalyzeResponse:
    """Kullanıcının doğruladığı fiyatla alabilirlik değerlendirmesini çalıştırır."""
    session = session_store.get_typed(payload.sessionId, ProductSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")
    return flow.apply_price(session, payload.price, settings)


@router.post("/offer", response_model=OfferDecisionResponse)
def decide_offer(payload: OfferDecisionRequest) -> OfferDecisionResponse:
    """Teklifin kabul veya reddini kaydeder.

    Ürün **ve** restoran akışları bu ucu paylaşır (bkz. routers/restaurant.py):
    ikisi de aynı karar motorunu çalıştırıp aynı teklif listesini üretiyor.

    Yanıtsız bırakmak da geçerli bir sonuçtur; o durumda bu endpoint hiç çağrılmaz ve
    oturum `pending_offers()` listesinde kalır (yarım kalan sohbet bildirimi için).
    """
    session = session_store.get_offer_session(payload.sessionId)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı.")
    if session.decision is None:
        raise HTTPException(409, "Bu oturumda henüz bir teklif yok.")

    gecerli = {o.type.value for o in session.decision.offers}
    if payload.offerType not in gecerli:
        raise HTTPException(422, f"Bu oturumda '{payload.offerType}' teklifi yok.")

    session.offer_outcome = payload.action.value
    session_store.save(session)

    message = (
        conversation.build_offer_accepted_message(payload.offerType)
        if payload.action.value == "accept"
        else conversation.build_offer_rejected_message()
    )
    return OfferDecisionResponse(
        sessionId=session.session_id, message=message, action=payload.action
    )
