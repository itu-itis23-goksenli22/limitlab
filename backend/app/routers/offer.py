"""Teklif kabul/ret — teklif üreten akışların ortak ucu.

Ayrı uç olmasının sebebi: teklif üreten her senaryo (bugün ürün, restoran ve
kredi; yarın araç) aynı kabul/ret sözleşmesini kullansın. Daha önce bu ürün
akışına gömülüydü ve restoran teklifleri "oturum bulunamadı" hatasına düşüyordu.

Hangi oturumların teklif taşıdığı tek yerde duruyor: `session_store.OFFER_KINDS`.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from app.models.product import OfferDecisionRequest, OfferDecisionResponse
from app.services import conversation, session_store, user_profile

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["offer"])


@router.post("/offer", response_model=OfferDecisionResponse)
def decide_offer(payload: OfferDecisionRequest) -> OfferDecisionResponse:
    """Teklifin kabul veya reddini kaydeder.

    Yanıtsız bırakmak da geçerli bir sonuçtur; o durumda bu uç hiç çağrılmaz ve
    oturum `pending_offers()` listesinde kalır (yarım kalan sohbet bildirimi için).
    """
    session = session_store.get(payload.sessionId)
    if not isinstance(session, session_store.OFFER_KINDS):
        raise HTTPException(404, "Oturum bulunamadı.")
    if session.decision is None:
        raise HTTPException(409, "Bu oturumda henüz bir teklif yok.")

    gecerli = {o.type.value for o in session.decision.offers}
    if payload.offerType not in gecerli:
        raise HTTPException(422, f"Bu oturumda '{payload.offerType}' teklifi yok.")

    session.offer_outcome = payload.action.value
    session_store.save(session)

    logger.info(
        "offer: session=%s tip=%s eylem=%s",
        session.session_id, payload.offerType, payload.action.value,
    )

    ad = user_profile.get_profile(session.profile_id).first_name
    message = (
        conversation.build_offer_accepted_message(payload.offerType, ad)
        if payload.action.value == "accept"
        else conversation.build_offer_rejected_message()
    )
    return OfferDecisionResponse(
        sessionId=session.session_id, message=message, action=payload.action
    )
