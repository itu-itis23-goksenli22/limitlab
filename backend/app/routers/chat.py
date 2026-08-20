"""Sohbet katmanı — tek giriş noktası.

Kullanıcı serbest metin yazabilir, fotoğraf yükleyebilir ya da ikisini birden
gönderebilir. Orchestrator niyeti tespit edip doğru senaryoya yönlendirir; niyet
çıkaramazsa uydurmak yerine sorar.

    metin                 -> niyet tespiti / bekleyen soruya yanıt
    fotoğraf + niyet      -> ilgili senaryo analizi
    fotoğraf, niyetsiz    -> önce sahne ön elemesi; fotoğraftaki konu netse
                             doğrudan o senaryoya gider, SORMAZ
    kadrajda iki konu     -> gördüklerini isimlendirerek sorar

Akış adımları `services/flow.py` içinden gelir — REST uçlarıyla birebir aynı
mantık, kopyası değil. Kullanıcıya giden cümleler `services/composer.py`
üzerinden geçer: gerçekler kural motorundan, ifade oradan.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.models.chat import ChatResponse, QuickReply, Scenario
from app.models.scene import Scene, SceneTriage
from app.routers import product as product_router
from app.routers import restaurant as restaurant_router
from app.routers import vehicle as vehicle_router
from app.services import (
    composer,
    conversation,
    flow,
    geo_service,
    intent_service,
    price_service,
    session_store,
    user_profile,
)
from app.services.intent_service import Intent
from app.services.session_store import ProductSession, RestaurantSession, Session, VehicleSession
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

_SCENE_TO_SCENARIO = {
    Scene.PRODUCT: Scenario.PRODUCT,
    Scene.VEHICLE: Scenario.VEHICLE,
    Scene.RESTAURANT: Scenario.RESTAURANT,
}

#: Hızlı yanıt düğmesinin değeri — niyet tespitinden geri geçebilmeli.
_SCENE_TO_WORD = {
    Scene.PRODUCT: "ürün",
    Scene.VEHICLE: "araç",
    Scene.RESTAURANT: "restoran",
}


@dataclass(frozen=True)
class _Turn:
    """O turun bağlamı — yanıtın kullanıcıya ve fotoğrafa değmesi için."""

    settings: Settings
    user_message: str | None = None
    observation: str | None = None
    """Sahne ön elemesinin "fotoğrafta ne var" özeti."""
    intent: Intent | None = None
    """Tespit edilen niyet — composer tonunu buna göre ayarlıyor."""
    profile_id: str | None = None
    """Seçili persona (demo). Oturuma yazılır ki karar motoru aynı profille koşsun."""


def _voice(
    facts: str, question: str | None, turn: _Turn, scenario: Scenario | None = None
) -> composer.Composed:
    """Kural motorunun metnini asistanın cümlesine çevirir.

    `template` sağlayıcısında birebir aynı metin döner; testler ve demo bundan
    etkilenmez.
    """
    return composer.compose(
        composer.Brief(
            facts=facts,
            question=question,
            user_message=turn.user_message,
            observation=turn.observation,
            scenario=scenario.value if scenario else None,
            intent=turn.intent.value if turn.intent else None,
        ),
        turn.settings,
    )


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

    return _handle_text(message or "", sessionId, intent, settings, profileId)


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
        inner = flow.restaurant_response(
            session, "Konumdan semti çıkaramadım — semtini yazar mısın?"
        )
        return _from_restaurant(inner, _Turn(settings=get_settings()))

    inner = _restaurant_clarify(session, "district", semt)
    return _from_restaurant(inner, _Turn(settings=get_settings()))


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
    turn = _Turn(settings=settings, user_message=message, intent=intent, profile_id=profile_id)

    # Açık senaryo her zaman önce gelir; yoksa kullanıcının yazdığı metinden türetilir.
    # Senaryo sorusuna yanıt da buraya düşer: istemci fotoğrafı yanıtla birlikte
    # tekrar gönderdiği için sunucu durumsuz kalır (serverless uyumu).
    secilen = scenario or (_INTENT_TO_SCENARIO.get(intent) if intent else None)
    if secilen is not None:
        return _analyze(secilen, data, filename, session_id, turn)

    # Kullanıcı ne olduğunu söylemedi. SORMADAN ÖNCE FOTOĞRAFA BAK: apaçık bir araba
    # fotoğrafına "bu bir ürün mü, araç mı?" diye sormak asistanı kör gösteriyordu.
    # Ön eleme hatası akışı düşürmez; soruya düşer.
    triage = None
    try:
        triage = build_vlm_client(settings).triage(data, filename)
    except VLMError as exc:
        logger.warning("Sahne ön elemesi başarısız (%s); kullanıcıya sorulacak.", exc)

    if triage is not None:
        logger.info(
            "sahne: '%s' -> %s (aday=%d, soru=%s)",
            filename, triage.scene.value, len(triage.candidates), triage.needsClarification,
        )
        hedef = triage.routable_scene
        if hedef is not None:
            return _analyze(
                _SCENE_TO_SCENARIO[hedef],
                data,
                filename,
                session_id,
                _Turn(
                    settings=settings,
                    user_message=message,
                    observation=triage.summary,
                    intent=intent,
                    profile_id=profile_id,
                ),
            )

    # Gerçekten belirsiz: kadrajda birden fazla konu var ya da hiçbiri seçilemedi.
    return _ask_which_subject(triage, session_id, turn)


def _ask_which_subject(
    triage: SceneTriage | None, session_id: str | None, turn: _Turn
) -> ChatResponse:
    """Kadrajda birden fazla konu varsa gördüklerini isimlendirerek sorar.

    Fotoğraf sunucuda TUTULMAZ — istemci elindekini yanıtla birlikte tekrar
    gönderir (bkz. _handle_image). Böylece serverless dağıtımda oturum bir
    instance'ta kalmış olmaz.
    """
    sid = session_id or session_store.new_session_id()

    # Düğmeler modelin gerçekten gördüğü konular olsun: "ayakkabı" / "araba".
    replies = [
        QuickReply(label=aday.label, value=_SCENE_TO_WORD[aday.scene])
        for aday in (triage.candidates if triage else [])
        if aday.scene in _SCENE_TO_WORD
    ] or _SCENARIO_REPLIES

    ozet = triage.summary if triage else None
    facts = (
        f"Fotoğrafta {ozet} görüyorum."
        if ozet
        else "Fotoğrafı aldım ama içindekini net seçemedim."
    )
    soru = (triage.clarificationQuestion if triage else None) or intent_service.SCENARIO_QUESTION
    soylenen = _voice(facts, soru, turn)

    return ChatResponse(
        sessionId=sid,
        message=soylenen.message,
        needsClarification=True,
        clarificationField="scenario",
        clarificationQuestion=soylenen.question,
        quickReplies=replies,
    )


def _analyze(
    scenario: Scenario,
    data: bytes,
    filename: str,
    session_id: str | None,
    turn: _Turn,
) -> ChatResponse:
    settings = turn.settings
    sid = session_id or session_store.new_session_id()
    pid = user_profile.get_profile(turn.profile_id).profile_id

    try:
        # İstemci kurulumu da VLMError atabilir (eksik VLM_BASE_URL / API anahtarı);
        # try'ın dışında kalırsa kullanıcı 502 yerine 500 görüyordu.
        client = build_vlm_client(settings)

        if scenario is Scenario.PRODUCT:
            analysis = client.analyze_product(data, filename)
            session = session_store.save(
                ProductSession(session_id=sid, analysis=analysis, profile_id=pid)
            )
            return _from_product(
                flow.product_response(session, conversation.build_product_message(analysis)), turn
            )

        if scenario is Scenario.VEHICLE:
            analysis = client.analyze_vehicle(data, filename)
            price = price_service.get_price_range(
                analysis.brand, analysis.model, analysis.vehicleCategory
            )
            session = session_store.save(
                VehicleSession(session_id=sid, analysis=analysis, price=price, profile_id=pid)
            )
            return _from_vehicle(
                flow.vehicle_response(
                    session, conversation.build_analysis_message(analysis, price)
                ),
                turn,
            )

        analysis = client.analyze_restaurant(data, filename)
        session = session_store.save(
            RestaurantSession(session_id=sid, analysis=analysis, profile_id=pid)
        )
        return _from_restaurant(
            flow.restaurant_response(
                session,
                conversation.build_restaurant_message(
                    analysis, flow.restaurant_estimated_total(session)
                ),
            ),
            turn,
        )

    except VLMError as exc:
        logger.error("VLM çağrısı başarısız: %s", exc)
        raise HTTPException(502, str(exc) + " Birazdan tekrar dener misin?") from exc


# --- Metin mesajı -------------------------------------------------------


def _handle_text(
    message: str,
    session_id: str | None,
    intent: Intent | None,
    settings: Settings | None = None,
    profile_id: str | None = None,
) -> ChatResponse:
    session = session_store.get(session_id) if session_id else None

    # Persona: istekte gelen açık seçim önce, yoksa oturuma yazılmış olan.
    # Metin yanıtları da ("limitim ne kadar", parasal zorluk) kullanıcının
    # seçtiği profille konuşmalı — yoksa "Dar Bütçe" seçili kullanıcıya
    # "Orta Gelir"in 65.000 TL geliri okunuyordu.
    etkin_profil = profile_id or (session.profile_id if session is not None else None)

    turn = _Turn(
        settings=settings or get_settings(),
        user_message=message,
        intent=intent,
        profile_id=etkin_profil,
    )

    # Alışverişten uzaklaşan mesajlar bekleyen soruyu da geçer: "borçlarıma zor
    # yetişiyorum" diyen kullanıcıya "Tutarı sayı olarak yazar mısın?" denmemeli.
    if intent in intent_service.DISENGAGING:
        return _disengage(intent, turn, session_id)

    # Bekleyen bir soru varsa metin onun yanıtıdır.
    if session is not None:
        yanit = _answer_pending(session, message, turn)
        if yanit is not None:
            return yanit

    if intent is Intent.LIMIT_QUESTION:
        return _plain(_limit_summary(turn.profile_id), turn, session_id)

    if intent is Intent.GREETING:
        return _plain(
            "Merhaba! Gözüne kestirdiğin bir ürünün, aracın ya da oturduğun mekânın "
            "fotoğrafını yükle; ne olduğunu tahmin edip bütçene uyup uymadığına bakalım.",
            turn,
            session_id,
        )

    if intent is Intent.HELP:
        return _plain(
            "Üç şey yapabilirim:\n"
            "• Ürün fotoğrafı → tanır, fiyatını doğrular, alabilirliğini hesaplar\n"
            "• Araç fotoğrafı → sıfır/2. el aralığı ve taşıt kredisi taksiti\n"
            "• Mekân fotoğrafı → kişi başı hesap tahmini ve ödeme çözümleri\n"
            "Limitini de sorabilirsin.",
            turn,
            session_id,
        )

    if intent in _INTENT_TO_SCENARIO:
        etiket = {
            Intent.PRODUCT: "ürünün",
            Intent.VEHICLE: "aracın",
            Intent.RESTAURANT: "mekânın",
        }[intent]
        return _plain(
            f"Tamam — {etiket} fotoğrafını yükleyebilirsin.",
            turn,
            session_id,
            scenario=_INTENT_TO_SCENARIO[intent],
        )

    return _plain(conversation.build_fallback_message(), turn, session_id)


def _disengage(intent: Intent, turn: _Turn, session_id: str | None) -> ChatResponse:
    """Kullanıcı alışverişten uzaklaşıyor: zorlamıyoruz, fotoğraf istemiyoruz.

    Parasal zorluk en önemlisi — o mesaja ürün önerisiyle karşılık vermek
    sorumlu bankacılık kuralının ihlali olurdu.
    """
    if intent is Intent.FINANCIAL_STRESS:
        logger.info("Kullanıcı parasal zorluk bildirdi; alışveriş önerilmiyor.")
        facts = conversation.build_financial_stress_message(
            user_profile.get_profile(turn.profile_id)
        )
    elif intent is Intent.PUSHBACK:
        facts = conversation.build_pushback_message()
    else:
        facts = conversation.build_decline_message()

    return _plain(facts, turn, session_id)


def _plain(
    facts: str, turn: _Turn, session_id: str | None, scenario: Scenario | None = None
) -> ChatResponse:
    """Kart içermeyen düz sohbet yanıtı — o da kullanıcıya göre yazılır."""
    return ChatResponse(
        sessionId=session_id,
        message=_voice(facts, None, turn, scenario).message,
        scenario=scenario,
    )


def _answer_pending(session: Session, message: str, turn: _Turn) -> ChatResponse | None:
    """Oturumda bekleyen clarification sorusunu bu metinle yanıtlar."""
    if isinstance(session, ProductSession):
        _, field, _ = flow.product_next_step(session)
        if field is None:
            return None
        if field.value == "price":
            return _from_product(flow.apply_price(session, flow.parse_amount(message)), turn)
        return _from_product(_product_clarify(session, field.value, message), turn)

    if isinstance(session, RestaurantSession):
        _, field, _ = flow.restaurant_next_step(session)
        if field is None:
            return None
        return _from_restaurant(_restaurant_clarify(session, field.value, message), turn)

    if isinstance(session, VehicleSession):
        _, field, _ = flow.vehicle_next_step(session)
        if field is None:
            return None
        return _from_vehicle(_vehicle_clarify(session, field.value, message), turn)

    return None


def _product_clarify(session: ProductSession, field: str, value: str):
    from app.models.product import ProductClarifyRequest

    return product_router.clarify(
        ProductClarifyRequest(sessionId=session.session_id, field=field, value=value)
    )


def _restaurant_clarify(session: RestaurantSession, field: str, value: str):
    from app.models.restaurant import RestaurantClarifyRequest

    return restaurant_router.clarify(
        RestaurantClarifyRequest(sessionId=session.session_id, field=field, value=value)
    )


def _vehicle_clarify(session: VehicleSession, field: str, value: str):
    from app.models.vehicle import VehicleClarifyRequest

    normalized = {"sıfır": "new", "sifir": "new", "2. el": "used", "ikinci el": "used"}.get(
        value.strip().lower(), value
    )
    return vehicle_router.clarify(
        VehicleClarifyRequest(sessionId=session.session_id, field=field, value=normalized)
    )


def _limit_summary(profile_id: str | None = None) -> str:
    p = user_profile.get_profile(profile_id)
    return (
        f"Kullanılabilir hazır limitin {conversation.format_try(p.available_limit)} "
        f"(toplam {conversation.format_try(p.total_limit)}).\n"
        f"Aylık {conversation.format_try(p.monthly_income)} gelirin var; gider ve mevcut "
        f"taksitler sonrası {conversation.format_try(p.disposable_income)} nefes payı kalıyor.\n"
        f"Ön onaylı limit artırım kapasiten {conversation.format_try(p.max_limit_increase)}."
    )


# --- Senaryo yanıtlarını ortak zarfa çevirme ---------------------------


def _from_product(inner, turn: _Turn) -> ChatResponse:
    soylenen = _voice(inner.message, inner.clarificationQuestion, turn, Scenario.PRODUCT)
    return ChatResponse(
        sessionId=inner.sessionId,
        message=soylenen.message,
        scenario=Scenario.PRODUCT,
        productAnalysis=inner.analysis,
        decision=inner.decision,
        needsClarification=inner.needsClarification,
        clarificationField=inner.clarificationField.value if inner.clarificationField else None,
        clarificationQuestion=soylenen.question,
        estimatedTotal=inner.suggestedPrice,
    )


def _from_vehicle(inner, turn: _Turn) -> ChatResponse:
    soylenen = _voice(inner.message, inner.clarificationQuestion, turn, Scenario.VEHICLE)
    return ChatResponse(
        sessionId=inner.sessionId,
        message=soylenen.message,
        scenario=Scenario.VEHICLE,
        vehicleAnalysis=inner.analysis,
        price=inner.price,
        confirmedPrice=inner.confirmedPrice,
        condition=inner.condition,
        needsClarification=inner.needsClarification,
        clarificationField=inner.clarificationField.value if inner.clarificationField else None,
        clarificationQuestion=soylenen.question,
        quickReplies=(
            [QuickReply(label="Sıfır", value="new"), QuickReply(label="2. el", value="used")]
            if inner.clarificationField and inner.clarificationField.value == "condition"
            else []
        ),
    )


def _from_restaurant(inner, turn: _Turn) -> ChatResponse:
    soylenen = _voice(inner.message, inner.clarificationQuestion, turn, Scenario.RESTAURANT)
    return ChatResponse(
        sessionId=inner.sessionId,
        message=soylenen.message,
        scenario=Scenario.RESTAURANT,
        restaurantAnalysis=inner.analysis,
        estimatedTotal=inner.estimatedTotal,
        decision=inner.decision,
        needsClarification=inner.needsClarification,
        clarificationField=inner.clarificationField.value if inner.clarificationField else None,
        clarificationQuestion=soylenen.question,
    )
