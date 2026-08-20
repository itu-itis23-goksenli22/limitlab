"""Sohbet katmanı — tek giriş noktası.

Kullanıcı serbest metin yazabilir, fotoğraf yükleyebilir ya da ikisini birden
gönderebilir. Orchestrator niyeti tespit edip doğru senaryoya yönlendirir; niyet
çıkaramazsa uydurmak yerine sorar.

    metin              -> niyet tespiti / bekleyen soruya yanıt
    fotoğraf + niyet   -> ilgili senaryo analizi
    fotoğraf, niyetsiz -> "ürün mü, araç mı, mekân mı?" diye sorar
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.models.chat import ChatResponse, QuickReply, Scenario
from app.models.decision import DecisionModel
from app.routers import product as product_router
from app.routers import restaurant as restaurant_router
from app.routers import vehicle as vehicle_router
from app.services import conversation, geo_service, intent_service, session_store, user_profile
from app.services.intent_service import Intent
from app.services.session_store import ProductSession, RestaurantSession, VehicleSession
from app.services.upload import read_image
from app.services.vlm_client import VLMError, build_vlm_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["chat"])

_SCENARIO_REPLIES = [
    QuickReply(label="Ürün", value="ürün"),
    QuickReply(label="Araç", value="araç"),
    QuickReply(label="Mekân", value="restoran"),
]

_INTENT_TO_SCENARIO = {
    Intent.PRODUCT: Scenario.PRODUCT,
    Intent.VEHICLE: Scenario.VEHICLE,
    Intent.RESTAURANT: Scenario.RESTAURANT,
}


@router.post("/chat", response_model=ChatResponse)
def chat(
    message: str | None = Form(default=None),
    sessionId: str | None = Form(default=None),
    scenario: Scenario | None = Form(default=None),
    profileId: str | None = Form(default=None),
    image: UploadFile | None = File(default=None),
    settings: Settings = Depends(get_settings),
) -> ChatResponse:
    if not message and image is None:
        raise HTTPException(422, "Bir şey yaz ya da fotoğraf yükle.")

    intent = intent_service.detect_intent(message or "")

    # Persona oturuma işlenir: karar motoru hep oturumdakiyle çalışır.
    if profileId and sessionId:
        session = session_store.get(sessionId)
        if session is not None and session.profile_id != profileId:
            session.profile_id = user_profile.get_profile(profileId).profile_id
            session_store.save(session)

    if image is not None:
        return _handle_image(image, message, sessionId, scenario, intent, settings, profileId)

    return _handle_text(message or "", sessionId, intent, settings)


@router.post("/chat/location", response_model=ChatResponse)
def chat_location(
    sessionId: str = Form(...),
    lat: float = Form(...),
    lon: float = Form(...),
) -> ChatResponse:
    """Kullanıcının konum izniyle gönderdiği koordinattan semti doldurur.

    Yalnızca restoran akışında anlamlı: bekleyen semt sorusunu yanıtlar.
    Semt çıkarılamazsa uydurulmaz; soru sorulmaya devam eder.
    """
    session = session_store.get_typed(sessionId, RestaurantSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")

    semt = geo_service.district_from_coords(lat, lon)
    if semt is None:
        inner = restaurant_router._to_response(
            session, "Konumdan semti çıkaramadım — semtini yazar mısın?"
        )
        return _from_restaurant(inner)

    inner = _restaurant_clarify(session, "district", semt)
    return _from_restaurant(inner)


# --- Fotoğraflı mesaj ---------------------------------------------------


def _handle_image(
    image: UploadFile,
    message: str | None,
    session_id: str | None,
    scenario: Scenario | None,
    intent: Intent | None,
    settings: Settings,
    profile_id: str | None = None,
) -> ChatResponse:
    data = read_image(image, settings)
    filename = image.filename or ""

    secilen = scenario
    if secilen is None and intent is not None:
        secilen = _INTENT_TO_SCENARIO.get(intent)

    # Metinden niyet çıkmadıysa fotoğrafın kendisine soralım: ucuz bir
    # sınıflandırma çağrısı. Model emin değilse 'unknown' döner ve kullanıcıya
    # sorarız; sınıflandırma hatası da akışı düşürmez, soruya düşer.
    if secilen is None:
        try:
            sahne = build_vlm_client(settings).classify_scene(data, filename)
            if sahne in ("product", "vehicle", "restaurant"):
                secilen = Scenario(sahne)
                logger.info("Sahne sınıflandırması: '%s' -> %s", filename, sahne)
        except VLMError as exc:
            logger.warning("Sahne sınıflandırması başarısız (%s); kullanıcıya sorulacak.", exc)

    if secilen is None:
        # Uydurma yok: hangi senaryoda olduğumuzu bilmiyorsak soruyoruz.
        # Fotoğraf sunucuda tutulmaz — istemci elindekini yanıtla birlikte
        # tekrar gönderir. Böylece sunucu durumsuz kalır (serverless uyumu).
        sid = session_id or session_store.new_session_id()
        return ChatResponse(
            sessionId=sid,
            message="Fotoğrafı aldım.",
            needsClarification=True,
            clarificationField="scenario",
            clarificationQuestion=intent_service.SCENARIO_QUESTION,
            quickReplies=_SCENARIO_REPLIES,
        )

    return _analyze(secilen, data, filename, session_id, settings, profile_id)


def _analyze(
    scenario: Scenario,
    data: bytes,
    filename: str,
    session_id: str | None,
    settings: Settings,
    profile_id: str | None = None,
) -> ChatResponse:
    client = build_vlm_client(settings)
    sid = session_id or session_store.new_session_id()
    pid = user_profile.get_profile(profile_id).profile_id

    try:
        if scenario is Scenario.PRODUCT:
            analysis = client.analyze_product(data, filename)
            session = session_store.save(
                ProductSession(session_id=sid, analysis=analysis, profile_id=pid)
            )
            inner = product_router._to_response(
                session, conversation.build_product_message(analysis)
            )
            return _from_product(inner)

        if scenario is Scenario.VEHICLE:
            analysis = client.analyze_vehicle(data, filename)
            from app.services import price_service

            price = price_service.get_price_range(
                analysis.brand, analysis.model, analysis.vehicleCategory
            )
            session = session_store.save(
                VehicleSession(session_id=sid, analysis=analysis, price=price, profile_id=pid)
            )
            inner = vehicle_router._to_response(
                session, conversation.build_analysis_message(analysis, price)
            )
            return _from_vehicle(inner)

        analysis = client.analyze_restaurant(data, filename)
        session = session_store.save(
            RestaurantSession(session_id=sid, analysis=analysis, profile_id=pid)
        )
        inner = restaurant_router._to_response(
            session,
            conversation.build_restaurant_message(
                analysis, restaurant_router._estimated_total(session)
            ),
        )
        return _from_restaurant(inner)

    except VLMError as exc:
        logger.error("VLM çağrısı başarısız: %s", exc)
        raise HTTPException(502, str(exc) + " Birazdan tekrar dener misin?") from exc


# --- Metin mesajı -------------------------------------------------------


def _handle_text(
    message: str,
    session_id: str | None,
    intent: Intent | None,
    settings: Settings | None = None,
) -> ChatResponse:
    session = session_store.get(session_id) if session_id else None

    # Bekleyen bir soru varsa metin onun yanıtıdır.
    if session is not None:
        yanit = _answer_pending(session, message)
        if yanit is not None:
            return yanit

    if intent is Intent.LIMIT_QUESTION:
        return ChatResponse(sessionId=session_id, message=_limit_summary())

    if intent is Intent.GREETING:
        return ChatResponse(
            sessionId=session_id,
            message=(
                "Merhaba! Gözüne kestirdiğin bir ürünün, aracın ya da oturduğun mekânın "
                "fotoğrafını yükle; ne olduğunu tahmin edip bütçene uyup uymadığına bakalım."
            ),
        )

    if intent is Intent.HELP:
        return ChatResponse(
            sessionId=session_id,
            message=(
                "Üç şey yapabilirim:\n"
                "• Ürün fotoğrafı → tanır, fiyatını doğrular, alabilirliğini hesaplar\n"
                "• Araç fotoğrafı → sıfır/2. el aralığı ve taşıt kredisi taksiti\n"
                "• Mekân fotoğrafı → kişi başı hesap tahmini ve ödeme çözümleri\n"
                "Limitini de sorabilirsin."
            ),
        )

    if intent in _INTENT_TO_SCENARIO:
        etiket = {
            Intent.PRODUCT: "ürünün",
            Intent.VEHICLE: "aracın",
            Intent.RESTAURANT: "mekânın",
        }[intent]
        return ChatResponse(
            sessionId=session_id,
            message=f"Tamam — {etiket} fotoğrafını yükleyebilirsin.",
            scenario=_INTENT_TO_SCENARIO[intent],
        )

    return ChatResponse(
        sessionId=session_id,
        message=(
            "Tam anlayamadım. Bir ürünün, aracın ya da mekânın fotoğrafını yükleyebilir "
            "ya da ne almak istediğini yazabilirsin."
        ),
    )


def _answer_pending(session, message: str) -> ChatResponse | None:
    """Oturumda bekleyen clarification sorusunu bu metinle yanıtlar."""
    if isinstance(session, ProductSession):
        _, field, _ = product_router._next_step(session)
        if field is None:
            return None
        if field.value == "price":
            return _from_product(product_router._apply_price(session, _to_amount(message)))
        return _from_product(_product_clarify(session, field.value, message))

    if isinstance(session, RestaurantSession):
        _, field, _ = restaurant_router._next_step(session)
        if field is None:
            return None
        return _from_restaurant(_restaurant_clarify(session, field.value, message))

    if isinstance(session, VehicleSession):
        _, field, _ = vehicle_router._next_step(session)
        if field is None:
            return None
        return _from_vehicle(_vehicle_clarify(session, field.value, message))

    return None


def _to_amount(text: str) -> float:
    try:
        return float(text.replace(".", "").replace(",", ".").strip())
    except ValueError as exc:
        raise HTTPException(422, "Tutarı sayı olarak yazar mısın?") from exc


def _product_clarify(session, field: str, value: str):
    from app.models.product import ProductClarifyRequest

    return product_router.clarify(
        ProductClarifyRequest(sessionId=session.session_id, field=field, value=value)
    )


def _restaurant_clarify(session, field: str, value: str):
    from app.models.restaurant import RestaurantClarifyRequest

    return restaurant_router.clarify(
        RestaurantClarifyRequest(sessionId=session.session_id, field=field, value=value)
    )


def _vehicle_clarify(session, field: str, value: str):
    from app.models.vehicle import VehicleClarifyRequest

    normalized = {"sıfır": "new", "sifir": "new", "2. el": "used", "ikinci el": "used"}.get(
        value.strip().lower(), value
    )
    return vehicle_router.clarify(
        VehicleClarifyRequest(sessionId=session.session_id, field=field, value=normalized)
    )


def _limit_summary() -> str:
    p = user_profile.get_profile()
    return (
        f"Kullanılabilir hazır limitin {conversation.format_try(p.available_limit)} "
        f"(toplam {conversation.format_try(p.total_limit)}).\n"
        f"Aylık {conversation.format_try(p.monthly_income)} gelirin var; gider ve mevcut "
        f"taksitler sonrası {conversation.format_try(p.disposable_income)} nefes payı kalıyor.\n"
        f"Ön onaylı limit artırım kapasiten {conversation.format_try(p.max_limit_increase)}."
    )


# --- Senaryo yanıtlarını ortak zarfa çevirme ---------------------------


def _from_product(inner) -> ChatResponse:
    return ChatResponse(
        sessionId=inner.sessionId,
        message=inner.message,
        scenario=Scenario.PRODUCT,
        productAnalysis=inner.analysis,
        decision=inner.decision,
        needsClarification=inner.needsClarification,
        clarificationField=inner.clarificationField.value if inner.clarificationField else None,
        clarificationQuestion=inner.clarificationQuestion,
        estimatedTotal=inner.suggestedPrice,
    )


def _from_vehicle(inner) -> ChatResponse:
    return ChatResponse(
        sessionId=inner.sessionId,
        message=inner.message,
        scenario=Scenario.VEHICLE,
        vehicleAnalysis=inner.analysis,
        price=inner.price,
        needsClarification=inner.needsClarification,
        clarificationField=inner.clarificationField.value if inner.clarificationField else None,
        clarificationQuestion=inner.clarificationQuestion,
        quickReplies=(
            [QuickReply(label="Sıfır", value="new"), QuickReply(label="2. el", value="used")]
            if inner.clarificationField and inner.clarificationField.value == "condition"
            else []
        ),
    )


def _from_restaurant(inner) -> ChatResponse:
    return ChatResponse(
        sessionId=inner.sessionId,
        message=inner.message,
        scenario=Scenario.RESTAURANT,
        restaurantAnalysis=inner.analysis,
        estimatedTotal=inner.estimatedTotal,
        decision=inner.decision,
        needsClarification=inner.needsClarification,
        clarificationField=inner.clarificationField.value if inner.clarificationField else None,
        clarificationQuestion=inner.clarificationQuestion,
    )
