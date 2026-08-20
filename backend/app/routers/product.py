"""Senaryo A — perakende ürün akışı (Kişi 2 orchestrator + Kişi 3 kontrat).

Akış:
    1. /analyze       fotoğraf  -> ürün tanıma + tahmini fiyat aralığı
    2. /clarify       marka / model / fiyat sorusuna yanıt
    3. /confirm-price kullanıcı fiyatı doğrular -> karar motoru çalışır
    4. /offer         teklif kabul / ret (yanıtsız bırakmak da geçerli bir sonuç)
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.models.product import (
    DecisionModel,
    OfferDecisionRequest,
    OfferDecisionResponse,
    PriceConfirmRequest,
    ProductAnalyzeResponse,
    ProductClarificationField,
    ProductClarifyRequest,
    UserProfileResponse,
)
from app.models.vehicle import Confidence
from app.services import conversation, session_store, user_profile
from app.services.decision_service import evaluate_affordability
from app.services.session_store import ProductSession
from app.services.upload import read_image
from app.services.vlm_client import VLMError, build_vlm_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/product", tags=["product"])


def _next_step(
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


def _suggested_price(session: ProductSession, field: ProductClarificationField | None) -> float | None:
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


def _to_response(session: ProductSession, message: str) -> ProductAnalyzeResponse:
    needs, field, question = _next_step(session)
    return ProductAnalyzeResponse(
        sessionId=session.session_id,
        analysis=session.analysis,
        message=message,
        needsClarification=needs,
        clarificationField=field,
        clarificationQuestion=question,
        suggestedPrice=_suggested_price(session, field),
        decision=DecisionModel.from_decision(session.decision) if session.decision else None,
    )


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

    return _to_response(session, conversation.build_product_message(analysis))


@router.post("/clarify", response_model=ProductAnalyzeResponse)
def clarify(payload: ProductClarifyRequest) -> ProductAnalyzeResponse:
    """Marka / model / fiyat sorusuna verilen yanıtı oturuma işler."""
    session = session_store.get_typed(payload.sessionId, ProductSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")

    analysis = session.analysis
    value = payload.value.strip()

    if payload.field is ProductClarificationField.PRICE:
        try:
            price = float(value.replace(".", "").replace(",", "."))
        except ValueError as exc:
            raise HTTPException(422, "Fiyatı sayı olarak yazar mısın?") from exc
        return _apply_price(session, price)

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
    return _to_response(session, message)


@router.post("/confirm-price", response_model=ProductAnalyzeResponse)
def confirm_price(
    payload: PriceConfirmRequest,
    settings: Settings = Depends(get_settings),
) -> ProductAnalyzeResponse:
    """Kullanıcının doğruladığı fiyatla alabilirlik değerlendirmesini çalıştırır."""
    session = session_store.get_typed(payload.sessionId, ProductSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")
    return _apply_price(session, payload.price, settings)


def _apply_price(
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

    message = conversation.build_decision_message(session.analysis, decision)
    return _to_response(session, message)


@router.post("/offer", response_model=OfferDecisionResponse)
def decide_offer(payload: OfferDecisionRequest) -> OfferDecisionResponse:
    """Teklifin kabul veya reddini kaydeder.

    Yanıtsız bırakmak da geçerli bir sonuçtur; o durumda bu endpoint hiç çağrılmaz ve
    oturum `pending_offers()` listesinde kalır (yarım kalan sohbet bildirimi için).
    """
    session = session_store.get_typed(payload.sessionId, ProductSession)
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
