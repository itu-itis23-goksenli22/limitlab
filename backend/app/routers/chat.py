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
    product_price_service,
    session_store,
    trace,
    user_profile,
)
from app.services.decision_service import evaluate_affordability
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

    @property
    def name(self) -> str:
        """Asistanın bu turda hitap edeceği ad.

        Persona bilinmiyorsa varsayılana düşer (`get_profile`), yani ad her
        zaman doludur — "kullanıcı" gibi genel bir sözcüğe düşmüyoruz.
        """
        return user_profile.get_profile(self.profile_id).first_name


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
            user_name=turn.name,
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
    """Sohbetin tek girişi. Tur izi burada açılıp burada kapanır (demo aracı)."""
    with _trace_turn(settings, message, image):
        return _attach_trace(
            _chat(message, sessionId, scenario, profileId, image, settings), settings
        )


def _trace_turn(settings: Settings, message: str | None, image: UploadFile | None):
    """İzleyiciyi bu tur için açar — kapalıysa hiçbir şey toplanmaz."""
    return trace.turn(
        enabled=settings.trace_enabled,
        text_provider=settings.text_provider,
        vlm_provider=settings.vlm_provider,
        user_message=message,
        image_name=image.filename if image is not None else None,
    )


def _attach_trace(response: ChatResponse, settings: Settings) -> ChatResponse:
    """Turun izini yanıta iliştirir.

    Son durum yanıtın kendisinden okunur: ürün akışı zaten senaryoyu, bekleyen
    alanı ve kararı taşıyor — izleyici için ikinci bir defter tutulmuyor.
    """
    if not settings.trace_enabled:
        return response

    oturum = session_store.get(response.sessionId) if response.sessionId else None
    response.trace = trace.finish(
        session_id=response.sessionId,
        scenario=response.scenario.value if response.scenario else None,
        session_kind=_session_kind(oturum),
        profile_id=oturum.profile_id if oturum is not None else None,
        pending_field=response.clarificationField,
        verdict=str(response.decision.verdict) if response.decision else None,
    )
    return response


def _session_kind(session: Session | None) -> str | None:
    if isinstance(session, ProductSession):
        return "product"
    if isinstance(session, VehicleSession):
        return "vehicle"
    if isinstance(session, RestaurantSession):
        return "restaurant"
    return None


def _chat(
    message: str | None,
    sessionId: str | None,
    scenario: Scenario | None,
    profileId: str | None,
    image: UploadFile | None,
    settings: Settings,
) -> ChatResponse:
    if not message and image is None:
        raise HTTPException(422, "Bir şey yaz ya da fotoğraf yükle.")

    intent = intent_service.detect_intent(message or "")
    trace.set_intent(intent.value if intent else None)
    trace.step(
        "Niyet tespiti",
        f"{intent.value} (kural motoru)" if intent else "eşleşme yok — kural motoru",
    )

    # Persona oturum AÇILIRKEN sabitlenir; sonradan gelen farklı bir profileId
    # yok sayılır. Konuşmanın ortasında profil değişince ilk turların kararı bir
    # kişiye, sonrakiler başkasına ait oluyordu: aynı sohbette "limitin 8.000 TL"
    # deyip iki mesaj sonra 250.000 TL üzerinden taksit hesaplıyorduk. Profil
    # değiştirmek isteyen yeni oturum açar (arayüzde seçici de kilitleniyor).
    if profileId and sessionId:
        session = session_store.get(sessionId)
        if session is not None and session.profile_id != profileId:
            logger.info(
                "Oturum %s personası sabit (%s); istenen '%s' yok sayıldı.",
                sessionId, session.profile_id, profileId,
            )
            trace.step(
                "Persona değişikliği yok sayıldı",
                f"oturum {session.profile_id}, istenen {profileId}",
            )

    if image is not None:
        trace.step("Fotoğraflı mesaj", image.filename or "isimsiz dosya")
        return _handle_image(image, message, sessionId, scenario, intent, settings, profileId)

    trace.step("Metin mesajı")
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
    ayarlar = get_settings()
    with _trace_turn(ayarlar, None, None):
        return _attach_trace(_chat_location(sessionId, lat, lon, ayarlar), ayarlar)


def _chat_location(sessionId: str, lat: float, lon: float, settings: Settings) -> ChatResponse:
    session = session_store.get_typed(sessionId, RestaurantSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")

    semt = geo_service.district_from_coords(lat, lon)
    trace.step("Konumdan semt", semt or "çıkarılamadı — semt sorusu tekrarlanıyor")
    if semt is None:
        inner = flow.restaurant_response(
            session, "Konumdan semti çıkaramadım — semtini yazar mısın?"
        )
        return _from_restaurant(inner, _Turn(settings=settings))

    inner = _restaurant_clarify(session, "district", semt)
    return _from_restaurant(inner, _Turn(settings=settings))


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

    # Güvenlik olayı fotoğrafla gelse bile önce güvenlik: dolandırıcılık
    # bildiren kullanıcının ekran görüntüsüne "ürün" muamelesi yapılamaz.
    if intent is Intent.SECURITY_CONCERN:
        return _interrupt(intent, turn, session_id)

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
        trace.step(
            "Sahne ön elemesi",
            f"{triage.scene.value} · {len(triage.candidates)} aday"
            + (" · soru gerekiyor" if triage.needsClarification else ""),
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
    trace.step("Senaryo seçilemedi", "kullanıcıya soruluyor")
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
    trace.step("Senaryo", f"{scenario.value} uzmanına yönlendirildi")
    settings = turn.settings
    sid = session_id or session_store.new_session_id()
    pid = user_profile.get_profile(turn.profile_id).profile_id

    try:
        # İstemci kurulumu da VLMError atabilir (eksik VLM_BASE_URL / API anahtarı);
        # try'ın dışında kalırsa kullanıcı 502 yerine 500 görüyordu.
        client = build_vlm_client(settings)

        if scenario is Scenario.PRODUCT:
            analysis = client.analyze_product(data, filename)
            # Fiyat modelin tahmininden DEĞİL, emsal ilanlardan çözülür.
            urun_fiyati = product_price_service.resolve(analysis, settings)
            session = session_store.save(
                ProductSession(
                    session_id=sid,
                    analysis=analysis,
                    price=urun_fiyati,
                    profile_id=pid,
                )
            )
            return _from_product(
                flow.product_response(
                    session, conversation.build_product_message(analysis, urun_fiyati)
                ),
                turn,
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

    # Persona: oturum varsa ONUN profili, yoksa istekte gelen seçim. Metin
    # yanıtları da ("limitim ne kadar", parasal zorluk) kullanıcının profiliyle
    # konuşmalı — yoksa "Elif" seçili kullanıcıya "Zeynep"in 65.000 TL geliri
    # okunuyordu. Sıra oturumdan yana: persona oturum açılırken sabitleniyor
    # (bkz. `_chat`), dolayısıyla sonradan gelen profileId kararı değiştirmiyor;
    # metin onu dinlerse aynı sohbette kararla hitap farklı kişiye ait olurdu.
    etkin_profil = (session.profile_id if session is not None else None) or profile_id

    turn = _Turn(
        settings=settings or get_settings(),
        user_message=message,
        intent=intent,
        profile_id=etkin_profil,
    )

    # Bekleyen soruyu geçen mesajlar: "borçlarıma zor yetişiyorum" diyen
    # kullanıcıya "Tutarı sayı olarak yazar mısın?" denmemeli — "kartım çalındı"
    # diyene hiç denmemeli.
    if intent in intent_service.INTERRUPTING:
        return _interrupt(intent, turn, session_id)

    # Bekleyen bir soru varsa metin onun yanıtıdır.
    if session is not None:
        yanit = _answer_pending(session, message, turn)
        if yanit is not None:
            return yanit

    if intent is Intent.LIMIT_QUESTION:
        return _plain(_limit_summary(turn.profile_id), turn, session_id)

    if intent is Intent.GREETING:
        return _plain(
            f"Merhaba {turn.name}! Ne almayı düşündüğünü yaz ya da fotoğrafını gönder; "
            "bütçene uyup uymadığına birlikte bakalım.",
            turn,
            session_id,
        )

    if intent is Intent.IMPULSE:
        return _plain(conversation.build_impulse_message(), turn, session_id)

    if intent is Intent.THANKS:
        return _plain(conversation.build_thanks_message(turn.name), turn, session_id)

    if intent is Intent.HELP:
        return _plain(
            "Ürün, araç ya da mekân fotoğrafı gönder: ne olduğunu tanıyıp fiyatını "
            "doğrular, bütçene uyup uymadığını hesaplarım. Limitini de sorabilirsin.",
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


def _interrupt(intent: Intent, turn: _Turn, session_id: str | None) -> ChatResponse:
    """Bekleyen soruyu geçen mesajlar: yanıt hemen verilir, oturum silinmez.

    İki grup var. Alışverişten uzaklaşanlar (`DISENGAGING`) — zorlamıyoruz,
    fotoğraf istemiyoruz; parasal zorluk en önemlisi, o mesaja ürün önerisiyle
    karşılık vermek sorumlu bankacılık kuralının ihlali olurdu. Bir de sorunun
    sırasını bekleyemeyecek olanlar: güvenlik, temsilci talebi, veri sorusu.
    Hiçbiri sohbeti kapatmaz — kullanıcı devam etmek isterse bekleyen soru
    yerinde durur.
    """
    trace.step("Araya giren niyet", f"{intent.value} — bekleyen soru atlandı")

    if intent is Intent.SECURITY_CONCERN:
        logger.warning("Kullanıcı güvenlik olayı bildirdi; sohbet yönlendiriliyor.")
        facts = conversation.build_security_concern_message()
    elif intent is Intent.AGENT_REQUEST:
        logger.info("Kullanıcı temsilci istedi.")
        facts = conversation.build_agent_request_message()
    elif intent is Intent.FINANCIAL_STRESS:
        logger.info("Kullanıcı parasal zorluk bildirdi; alışveriş önerilmiyor.")
        facts = conversation.build_financial_stress_message(
            user_profile.get_profile(turn.profile_id)
        )
    elif intent is Intent.GAMBLING:
        logger.info("Kumar harcaması talebi; finansman planlanmıyor.")
        facts = conversation.build_gambling_message()
    elif intent is Intent.PROFANITY:
        # Ölçmek için loglanır: küfür oranı, sohbetin nerede tökezlediğinin göstergesi.
        logger.info("Mesajda küfür/hakaret tespit edildi; sınır konuluyor.")
        facts = conversation.build_profanity_message()
    elif intent is Intent.DEBT_HELP:
        facts = conversation.build_debt_help_message(user_profile.get_profile(turn.profile_id))
    elif intent is Intent.LOAN_QUESTION:
        facts = _loan_answer(turn.user_message or "", turn.settings)
    elif intent is Intent.PRIVACY_QUESTION:
        facts = conversation.build_privacy_message(
            turn.settings.vlm_provider, session_store.SESSION_TTL_SECONDS // 3600
        )
    elif intent is Intent.FAREWELL:
        facts = conversation.build_farewell_message(turn.name)
    elif intent is Intent.PUSHBACK:
        facts = conversation.build_pushback_message()
    elif intent is Intent.DECLINE:
        facts = conversation.build_decline_message()
    else:
        # INTERRUPTING'e karşılığı yazılmadan niyet eklenirse: sessizce yanlış
        # metni göndermek yerine tarafsız yanıt.
        logger.warning("'%s' niyetinin karşılığı yok; genel yanıta düşülüyor.", intent)
        facts = conversation.build_fallback_message()

    return _plain(facts, turn, session_id)


#: Kredi sorusunda tutar sayılacak alt sınır. Altındaki sayılar tutar değil,
#: vadedir: "36 ay vade ile ne öderim" cümlesindeki 36'yı 36 TL sanmayalım.
_MIN_LOAN_AMOUNT = 1_000


def _loan_answer(message: str, settings: Settings) -> str:
    """Fotoğrafsız kredi sorusu: tutar varsa karar motoru koşar, yoksa sorulur.

    Kredi tutarı da her tutar gibi karar motorundan geçer — "şu kadar çekebilirsin"
    demeden önce taksit/gelir ve DTI eşiklerine bakılır.
    """
    tutar = flow.find_amount(message)
    if tutar is None or tutar < _MIN_LOAN_AMOUNT:
        return conversation.build_loan_amount_question()

    decision = evaluate_affordability(
        user_profile.get_profile(),
        tutar,
        term_options=settings.retail_term_options,
        monthly_rate=settings.loan_monthly_rate,
        dti_limit=settings.dti_limit,
        installment_to_income_limit=settings.installment_to_income_limit,
        savings_rate=settings.savings_rate,
        personal_loan_terms=settings.personal_loan_term_options,
    )
    logger.info("loan_question: tutar=%.0f -> %s", tutar, decision.verdict.value)
    return conversation.build_loan_question_message(tutar, decision)


def _plain(
    facts: str, turn: _Turn, session_id: str | None, scenario: Scenario | None = None
) -> ChatResponse:
    """Kart içermeyen düz sohbet yanıtı — o da kullanıcıya göre yazılır."""
    return ChatResponse(
        sessionId=session_id,
        message=_voice(facts, None, turn, scenario).message,
        scenario=scenario,
    )


def _courtesy_text(intent: Intent | None, oneri_var: bool, name: str | None = None) -> str | None:
    """Bekleyen soruya **değer sayılmayacak** mesajların karşılığı.

    None dönerse mesaj sorunun yanıtı olarak işlenir. Bu ayrım olmadan "evet"
    restoran akışında semt adı olarak kaydediliyor, ürün akışında "Tutarı sayı
    olarak yazar mısın?" 422'siyle karşılanıyordu.

    Karşılık metni sorunun kendisini düşürmez: `flow.*_response` bekleyen soruyu
    yeniden sorar, yani sohbet kaldığı yerden devam eder.
    """
    if intent is Intent.AFFIRM:
        # Ortada onaylanacak bir öneri varsa "evet" gerçek bir yanıttır.
        if oneri_var:
            return None
        return "Onayını aldım ama neyi onayladığımız net değil."
    if intent is Intent.NEGATE:
        return "Tamam, düzeltelim."
    if intent is Intent.THANKS:
        return conversation.build_thanks_message(name)
    if intent is Intent.GREETING:
        return f"Merhaba {name}!" if name else "Merhaba!"
    if intent is Intent.IMPULSE:
        return conversation.build_impulse_message()
    return None


#: Serbest metinle yanıtlanan AD alanları. Sayısal alanlar (fiyat, kişi sayısı)
#: ve düğmeyle seçilenler (sıfır/2. el) kendi denetimlerinden geçiyor.
_NAME_FIELDS = frozenset({"brand", "productName", "model", "venue", "district"})


def _respond(session: Session, message: str, turn: _Turn) -> ChatResponse:
    """Oturumun o anki hâlinden zarf üretir — bekleyen soru neyse onu sorar."""
    if isinstance(session, ProductSession):
        return _from_product(flow.product_response(session, message), turn)
    if isinstance(session, RestaurantSession):
        return _from_restaurant(flow.restaurant_response(session, message), turn)
    return _from_vehicle(flow.vehicle_response(session, message), turn)


def _guard_name_answer(
    session: Session, field: str, message: str, turn: _Turn
) -> ChatResponse | None:
    """Ad sorusuna gelen metni, alana YAZMADAN önce eler.

    None dönerse metin alanın değeri olarak işlenebilir.

    Bu denetim olmadan bekleyen soru sırasında yazılan her cümle marka/model/mekân
    adı oluyordu: "400e ayakkabı kaldı be" fiyat yakınması markaya geçip ürün adını
    "400e ayakkabı kaldı be Geleneksel Deri Yemeni" yapıyor, metin üreticiye
    "GERÇEKLER'i değiştirme" dendiği için de kullanıcıya aynen geri okunuyordu.
    """
    if field not in _NAME_FIELDS:
        return None

    if flow.reads_as_unknown(message):
        trace.step("Bekleyen soru düştü", f"{field} · kullanıcı bilmiyor")
        flow.drop_clarification(session)
        return _respond(session, "Sorun değil, bu bilgi olmadan devam edelim.", turn)

    if flow.reads_as_name(message):
        return None

    # İkinci kez ad gelmediyse ısrar etmeyiz: soru düşer, akış bir sonraki adıma
    # geçer. Aksi hâlde aynı cümleyi tekrarlayan kullanıcı soruya kilitleniyor.
    session.rejected_names += 1
    if session.rejected_names >= 2:
        trace.step("Bekleyen soru düştü", f"{field} · ad gelmedi (2. deneme)")
        flow.drop_clarification(session)
        return _respond(session, "Adını geçelim, gerisini birlikte netleştirelim.", turn)

    trace.step("Ad yanıtı sayılmadı", f"{field} · ad gibi okunmuyor")
    session_store.save(session)
    return _respond(session, "Bunu ad olarak kaydetmedim, yanlış anlamış olabilirim.", turn)


def _answer_pending(session: Session, message: str, turn: _Turn) -> ChatResponse | None:
    """Oturumda bekleyen clarification sorusunu bu metinle yanıtlar.

    "evet" yalnızca ortada onaylanacak bir öneri varken (ürün fiyatı, tahmini
    hesap, tahmin edilen semt) değere dönüşür; araç fiyatı gibi öneri sunulmayan
    sorularda soru tekrarlanır.
    """
    intent = turn.intent

    if isinstance(session, ProductSession):
        _, field, _ = flow.product_next_step(session)
        if field is None:
            return None
        oneri = flow.product_suggested_price(session, field)
        karsilik = _courtesy_text(intent, oneri is not None, turn.name)
        if karsilik is not None:
            trace.step("Nezaket mesajı", f"'{field.value}' sorusu yerinde duruyor")
            return _from_product(flow.product_response(session, karsilik), turn)
        koruma = _guard_name_answer(session, field.value, message, turn)
        if koruma is not None:
            return koruma
        trace.step("Bekleyen soru yanıtlandı", f"ürün · {field.value}")
        if field.value == "price":
            tutar = oneri if intent is Intent.AFFIRM else flow.parse_amount(message)
            return _from_product(flow.apply_price(session, tutar), turn)
        return _from_product(_product_clarify(session, field.value, message), turn)

    if isinstance(session, RestaurantSession):
        _, field, _ = flow.restaurant_next_step(session)
        if field is None:
            return None
        oneri = _restaurant_suggestion(session, field.value)
        karsilik = _courtesy_text(intent, oneri is not None, turn.name)
        if karsilik is not None:
            trace.step("Nezaket mesajı", f"'{field.value}' sorusu yerinde duruyor")
            return _from_restaurant(flow.restaurant_response(session, karsilik), turn)
        koruma = _guard_name_answer(session, field.value, message, turn)
        if koruma is not None:
            return koruma
        trace.step("Bekleyen soru yanıtlandı", f"mekân · {field.value}")
        deger = str(oneri) if intent is Intent.AFFIRM else message
        return _from_restaurant(_restaurant_clarify(session, field.value, deger), turn)

    if isinstance(session, VehicleSession):
        _, field, _ = flow.vehicle_next_step(session)
        if field is None:
            return None
        # Araç akışında onaylanacak tek bir öneri yok: fiyat sorulur, sıfır/2. el
        # hızlı yanıt düğmeleriyle seçilir.
        karsilik = _courtesy_text(intent, False, turn.name)
        if karsilik is not None:
            trace.step("Nezaket mesajı", f"'{field.value}' sorusu yerinde duruyor")
            return _from_vehicle(flow.vehicle_response(session, karsilik), turn)
        koruma = _guard_name_answer(session, field.value, message, turn)
        if koruma is not None:
            return koruma
        trace.step("Bekleyen soru yanıtlandı", f"araç · {field.value}")
        return _from_vehicle(_vehicle_clarify(session, field.value, message), turn)

    return None


def _restaurant_suggestion(session: RestaurantSession, field: str) -> str | float | None:
    """Restoran akışında "doğru mu?" diye sorulan değer — "evet"in karşılığı."""
    if field == "district":
        return session.analysis.district
    if field == "price":
        return flow.restaurant_estimated_total(session)
    return None  # kişi sayısı: tahmin sunulmuyor, rakam isteniyor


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
    return conversation.address(
        p.first_name,
        f"Kullanılabilir hazır limitin {conversation.format_try(p.available_limit)} "
        f"(toplam {conversation.format_try(p.total_limit)}).\n"
        f"Aylık {conversation.format_try(p.monthly_income)} gelirin var; gider ve mevcut "
        f"taksitler sonrası {conversation.format_try(p.disposable_income)} nefes payı kalıyor.\n"
        f"Ön onaylı limit artırım kapasiten {conversation.format_try(p.max_limit_increase)}.",
    )


# --- Senaryo yanıtlarını ortak zarfa çevirme ---------------------------


def _from_product(inner, turn: _Turn) -> ChatResponse:
    soylenen = _voice(inner.message, inner.clarificationQuestion, turn, Scenario.PRODUCT)
    return ChatResponse(
        sessionId=inner.sessionId,
        message=soylenen.message,
        scenario=Scenario.PRODUCT,
        productAnalysis=inner.analysis,
        productPrice=inner.price,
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
