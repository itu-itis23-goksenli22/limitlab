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
from app.models.decision import DecisionModel
from app.models.scene import Scene, SceneTriage
from app.models.vehicle import ClarificationField
from app.routers import product as product_router
from app.routers import restaurant as restaurant_router
from app.routers import vehicle as vehicle_router
from app.services import (
    composer,
    conversation,
    flow,
    geo_service,
    intent_classifier,
    intent_service,
    knowledge_service,
    price_service,
    product_price_service,
    session_store,
    trace,
    user_profile,
)
from app.services.decision_service import evaluate_affordability
from app.services.intent_service import Intent
from app.services.session_store import (
    LoanSession,
    ProductSession,
    RestaurantSession,
    Session,
    VehicleSession,
)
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
        # Persona oturumdan okunur, yoksa turun kendi profilinden. Yalnızca
        # oturuma bakmak fotoğrafsız turlarda izi personasız bırakıyordu: metin
        # yanıtları kullanıcının gelirine ve limitine göre kuruluyor ama
        # kayıtta hangi kişiye ait olduğu görünmüyordu (bkz. logs/*-1345.json).
        profile_id=oturum.profile_id if oturum is not None else trace.current_profile_id(),
        pending_field=response.clarificationField,
        verdict=str(response.decision.verdict) if response.decision else None,
    )
    return response


def _session_kind(session: Session | None) -> str | None:
    if isinstance(session, LoanSession):
        return "loan"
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

    intent = intent_classifier.classify(message or "", settings)
    trace.set_intent(intent.value if intent else None)
    trace.step(
        "Niyet tespiti",
        f"{intent.value} ({settings.intent_provider})" if intent else "eşleşme yok",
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
            urun_fiyati = product_price_service.resolve(analysis, settings, image_bytes=data)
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
            # Fiyat tablodan DEĞİL, önce marka+model+YIL için emsal ilanlardan.
            price = price_service.resolve(analysis, settings)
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
        session = RestaurantSession(session_id=sid, analysis=analysis, profile_id=pid)
        # Kişi başı aralık modelin hafızasından değil semt tablosundan gelsin —
        # kaydetmeden ÖNCE, çünkü save() o anki hâli serileştiriyor.
        flow.refresh_restaurant_prices(session)
        session_store.save(session)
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
    trace.set_profile_id(etkin_profil)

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

    if intent is Intent.KNOWLEDGE_QUESTION:
        return _plain(_knowledge_answer(turn), turn, session_id)

    if intent is Intent.LIMIT_QUESTION:
        return _plain(_limit_summary(turn.profile_id), turn, session_id)

    if intent is Intent.AFFIRM:
        # Buraya yalnızca bekleyen soru YOKKEN gelinir; varsa `_answer_pending`
        # çoktan yanıtladı. Eskiden ikisi de genel yanıta düşüyordu: kullanıcı
        # "tabi soruma cevap verirsen..." yazınca "bu konuda sana yardımcı
        # olamam" görüyordu.
        return _plain(conversation.build_unprompted_affirm_message(), turn, session_id)

    if intent is Intent.NEGATE:
        return _plain(conversation.build_unprompted_negate_message(), turn, session_id)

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
        # Aynı senaryonun oturumu zaten AÇIKSA fotoğraf istemeyiz: fotoğraf
        # geldi, analiz edildi, hesap ortada duruyor. Canlı kayıtta
        # (logs/limitini-sohbet-20260821-1412.json) kullanıcı Jeep'in fotoğrafını
        # gönderdikten sonra "baktığım aracın fiyatı da o aralıkta" yazınca
        # "aracın fotoğrafını yükleyebilirsin" yanıtını aldı, ardından "yükledim
        # ya" dedi. Bu dal o cevabı üretiyordu.
        devam = _resume_session(session, turn)
        if devam is not None:
            return devam

        if session_id and session is None:
            # Oturum kaybolmuş ama mesajda senaryo geçiyor. Aşağıdaki "fotoğrafı
            # yükleyebilirsin" cümlesi burada YANLIŞ: kullanıcı fotoğrafı zaten
            # göndermişti, kaybeden biziz. Canlı kayıtta (bkz.
            # logs/limitini-sohbet-20260821-1412.json) Jeep'in fotoğrafını
            # gönderen kullanıcı "aracın fotoğrafını yükleyebilirsin" cevabını
            # alıp "yükledim ya" diye yazdı. Aynı denetim aşağıda da var ama bu
            # daldan sonra geliyor, yani tam da şikâyet edilen turda atlanıyordu.
            trace.step("Oturum bulunamadı", f"{session_id} · senaryo niyeti")
            return _plain(conversation.build_session_expired_message(), turn, None)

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

    # Açık oturum varken "alan dışı" demek yanlış: bir tur önce o aracın/ürünün
    # hesabını birlikte kuruyorduk. Canlı kayıtta kullanıcının "Yükledim ya"
    # cümlesi buraya düşüp "bu konuda sana yardımcı olamam" cevabını aldı.
    devam = _resume_open_session(session, turn)
    if devam is not None:
        return devam

    if session_id and session is None:
        # İstemci bir oturum kimliği taşıyor ama sunucuda karşılığı yok (TTL
        # doldu ya da süreç yeniden başladı). Sessizce sıfırdan başlamak
        # kullanıcıya "beni duymadı" gibi görünüyor; olan biteni söyleriz.
        trace.step("Oturum bulunamadı", session_id)
        return _plain(conversation.build_session_expired_message(), turn, None)

    # Cümle "tabi"/"peki"/"hayır" ile açılıp devam ediyorsa niyet elendi ama
    # mesaj bize yazılmış: alan dışı ilan etmek yerine anlamadığımızı söyleriz.
    elenen = intent_service.suppressed_prefix_intent(message)
    if elenen is Intent.AFFIRM:
        trace.step("Önek niyeti elendi", "affirm — cümlede konu var")
        return _plain(conversation.build_unprompted_affirm_message(), turn, session_id)
    if elenen is Intent.NEGATE:
        trace.step("Önek niyeti elendi", "negate — cümlede konu var")
        return _plain(conversation.build_unprompted_negate_message(), turn, session_id)

    return _plain(conversation.build_fallback_message(), turn, session_id)


def _resume_session(session: Session | None, turn: _Turn) -> ChatResponse | None:
    """Açık oturum aynı senaryodaysa fotoğraf istemek yerine kaldığı yerden devam eder.

    None dönerse ortada devam edecek bir şey yok — çağıran taraf fotoğraf ister.

    Konu değişmişse de None: ayakkabı oturumu açıkken "araba bakıyorum" yazan
    kullanıcı gerçekten yeni bir fotoğraf gönderecek.
    """
    if session is None:
        return None

    beklenen = {
        Intent.PRODUCT: ProductSession,
        Intent.VEHICLE: VehicleSession,
        Intent.RESTAURANT: RestaurantSession,
    }.get(turn.intent)
    if beklenen is None or not isinstance(session, beklenen):
        return None

    trace.step("Açık oturum", f"{turn.intent.value} · fotoğraf istenmedi")
    return _resume_open_session(session, turn)


def _resume_open_session(session: Session | None, turn: _Turn) -> ChatResponse | None:
    """Oturumun o anki hâlini kullanıcıya özetler.

    None dönerse özetlenecek bir şey yok ve çağıran taraf kendi yanıtını verir.
    """
    if session is None:
        return None

    if isinstance(session, LoanSession):
        # Kredi oturumunda hesap zaten yapılmışsa tekrarlanır. logs/*-1138.json:
        # kullanıcı hesabı aldıktan sonra "hesapla" ve "niye teklif yapmıyorsun"
        # yazdı, ikisi de "bu konuda sana yardımcı olamam" cevabını aldı — bir
        # mesaj önce hesabı biz vermişken.
        if session.amount is None or session.decision is None:
            return None
        return _plain(
            conversation.build_loan_question_message(
                session.amount, session.decision, turn.name
            ),
            turn,
            session.session_id,
        )

    if isinstance(session, VehicleSession):
        return _from_vehicle(
            flow.vehicle_response(session, conversation.build_vehicle_resume_message(session)),
            turn,
        )
    if isinstance(session, ProductSession):
        return _from_product(
            flow.product_response(session, conversation.build_resume_message()), turn
        )
    return _from_restaurant(
        flow.restaurant_response(session, conversation.build_resume_message()), turn
    )


def _knowledge_answer(turn: _Turn) -> str:
    """Bilgi tabanındaki yazılı cevap; yoksa dürüst "bilmiyorum".

    Kural motoru bu niyeti yalnızca cevap varken üretir. Sağlayıcı model olduğunda
    (INTENT_PROVIDER=vllm/gemini) niyet cevabı olmayan bir cümle için de gelebilir:
    o zaman `build_no_knowledge_message` devreye girer — konuyu alan dışı ilan
    etmeden bilmediğimizi söyler.
    """
    entry = knowledge_service.lookup(turn.user_message or "")
    if entry is None:
        trace.step("Bilgi tabanı", "eşleşme yok")
        return conversation.build_no_knowledge_message()

    trace.step("Bilgi tabanı", f"{entry.id} — {entry.soru}")
    cevap = knowledge_service.render(
        entry, user_profile.get_profile(turn.profile_id), turn.settings
    )
    return conversation.build_knowledge_message(cevap, turn.name)


def _with_knowledge(facts: str, turn: _Turn) -> str:
    """Sınır cümlesinin ardına, mesajdaki sorunun cevabını ekler.

    Küfür ve şikâyet birer TON sinyali, konu değil. Niyet olarak ele alınınca
    kullanıcının aynı cümledeki sorusu düşüyordu: logdaki kullanıcı "aylık
    giderime niye taksitlerim dahil değil" diye sordu, küfür de etti; yalnızca
    sınır cümlesini aldı, soruyu iki kez daha sordu ve her seferinde daha çok
    sinirlendi (logs/limitini-sohbet-20260821-1203.json).

    Kızgın kullanıcının sorusunu yanıtlamak, onu susturmaktan daha iyi bir
    bankacılık davranışı — sınır zaten `facts` içinde duruyor, kalkmıyor.
    """
    entry = knowledge_service.lookup(turn.user_message or "")
    if entry is None:
        return facts

    trace.step("Bilgi tabanı", f"{entry.id} — sınır cümlesine eklendi")
    cevap = knowledge_service.render(
        entry, user_profile.get_profile(turn.profile_id), turn.settings
    )
    return f"{facts}\n{cevap}"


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

    # Kredi sorusu düz metin DEĞİL: karar kartı ve teklifler üretir, tutar
    # sorulduğunda da oturumda bekler. Bu yüzden aşağıdaki `facts` zincirine
    # girmiyor — o zincirin varış yeri `_plain`, `_plain` ise ne kararı ne de
    # bekleyen soruyu taşıyabiliyor.
    if intent is Intent.LOAN_QUESTION:
        return _loan_reply(turn, session_id)

    if intent is Intent.SECURITY_CONCERN:
        logger.warning("Kullanıcı güvenlik olayı bildirdi; sohbet yönlendiriliyor.")
        facts = conversation.build_security_concern_message()
    elif intent is Intent.AGENT_REQUEST:
        logger.info("Kullanıcı temsilci istedi.")
        facts = conversation.build_agent_request_message()
    elif intent is Intent.ACTION_REQUEST:
        # Talep ADIYLA anılır: "anladım ama yapamam" cümlesi neyi anladığını
        # söylemediğinde kalıp bir ret gibi okunuyor.
        tur = intent_service.action_request_kind(turn.user_message or "")
        logger.info("İşlem talebi (%s); yetki yok, kanala yönlendiriliyor.", tur or "genel")
        trace.step("İşlem talebi", f"{tur or 'genel'} · yetki yok")
        facts = conversation.build_action_request_message(tur)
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
        facts = _with_knowledge(conversation.build_profanity_message(), turn)
    elif intent is Intent.DEBT_HELP:
        facts = conversation.build_debt_help_message(user_profile.get_profile(turn.profile_id))
    elif intent is Intent.PRIVACY_QUESTION:
        facts = conversation.build_privacy_message(
            turn.settings.vlm_provider, session_store.SESSION_TTL_SECONDS // 3600
        )
    elif intent is Intent.FAREWELL:
        facts = conversation.build_farewell_message(turn.name)
    elif intent is Intent.PUSHBACK:
        facts = _with_knowledge(conversation.build_pushback_message(), turn)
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

#: Sorulmadan yazılan bir rakamın "fiyat" sayılması için alt sınır. Bekleyen
#: soru fiyat OLMADIĞINDA uygulanır, yani ölçü temkinli olmalı: "3 kişiyiz"
#: cümlesindeki 3'ü aracın fiyatı sanmaktansa fiyatı bir kez daha sormak yeğdir.
#: Fiyat doğrudan sorulduğunda böyle bir sınır yok — orada rakam zaten yanıttır.
_MIN_VOLUNTEERED_PRICE = 1_000


#: Tutar sorusu kaç kez rakamsız yanıtlanınca düşer. Ad sorusundaki
#: `rejected_names` ile aynı gerekçe: ısrar eden kullanıcıyı sonsuza dek aynı
#: soruyla karşılamak sohbeti kilitler.
#:
#: Akış da aynı sayıyı okuyor (`flow.price_question_dropped`): soru düştükten
#: sonra zarfın onu sormaya devam etmemesi gerekiyor. İki yerde ayrı sabit
#: durursa biri değişip diğeri kalır.
_MAX_AMOUNT_RETRIES = flow.MAX_AMOUNT_RETRIES


def _loan_reply(turn: _Turn, session_id: str | None) -> ChatResponse:
    """Fotoğrafsız kredi sorusu: tutar varsa karar motoru koşar, yoksa sorulur.

    Kredi tutarı da her tutar gibi karar motorundan geçer — "şu kadar çekebilirsin"
    demeden önce taksit/gelir ve DTI eşiklerine bakılır.

    Soru sorulduğunda oturum KREDİ oturumuna dönüşür. Bu bir konu değişikliğidir
    ve yeni bir fotoğrafın önceki oturumun yerine geçmesiyle aynı kural (bkz.
    `_analyze`): kullanıcı artık ayakkabıyı değil krediyi konuşuyor. Durum
    tutulmadığında bir sonraki turda gelen çıplak rakamın nereye ait olduğu
    bilinemiyordu ve kredi akışı iki turda asla tamamlanamıyordu.
    """
    tutar = flow.find_amount(turn.user_message or "")

    # Kredi hakkında YAZILI cevabı olan bir soru, hesap talebi değildir.
    # "faiz oranı kaç" cümlesi tutar sorusuna çevrildiğinde kullanıcı aynı
    # soruyu iki kez daha sordu ve iki kez daha "ne kadarlık bir tutar
    # düşünüyorsun?" cevabını aldı (logs/limitini-sohbet-20260821-1451.json).
    # Tutar VARSA bu dal çalışmaz: "100.000 faizle ne öderim" bir hesap talebidir.
    if tutar is None and knowledge_service.has_answer(turn.user_message or ""):
        trace.step("Bilgi tabanı", "kredi sorusundan önce yanıtlandı")
        return _plain(_knowledge_answer(turn), turn, session_id)

    sid = session_id or session_store.new_session_id()
    mevcut = session_store.get_typed(sid, LoanSession)
    session = mevcut or LoanSession(
        session_id=sid,
        profile_id=user_profile.get_profile(turn.profile_id).profile_id,
    )

    if tutar is None or tutar < _MIN_LOAN_AMOUNT:
        # Sayaç YALNIZCA yeni oturumda sıfırlanır. Her kredi cümlesinde
        # sıfırlanınca soru hiçbir zaman düşmüyor: kullanıcı başka bir şey
        # yazdıkça aynı tutar sorusu sonsuza dek tekrarlanıyordu.
        if mevcut is None:
            session.rejected_amounts = 0
        session_store.save(session)
        trace.step("Bekleyen soru", "kredi · tutar")
        return _ask_loan_amount(session, conversation.build_loan_amount_message(), turn)

    return _decide_loan(session, tutar, turn)


def _ask_loan_amount(session: LoanSession, facts: str, turn: _Turn) -> ChatResponse:
    """Tutar sorusunu soran zarf.

    Soru `clarificationQuestion` alanında gider, metnin içinde DEĞİL: gövdeye
    gömülen soruyu metin üretici kendi `question` alanına ayırıyor ve soru
    arayüze hiç ulaşmıyordu.
    """
    soylenen = _voice(facts, conversation.LOAN_AMOUNT_QUESTION, turn)
    return ChatResponse(
        sessionId=session.session_id,
        message=soylenen.message,
        needsClarification=True,
        clarificationField="loanAmount",
        clarificationQuestion=soylenen.question,
    )


def _decide_loan(session: LoanSession, amount: float, turn: _Turn) -> ChatResponse:
    """Kredi kararını üretir ve KARTIYLA birlikte döner.

    Karar `decision` alanında taşınır; arayüz karar kartını ve teklif kartlarını
    bu alandan çiziyor. Daha önce yalnızca düz metin dönüyordu: karar motoru
    teklifleri hesaplıyor, kullanıcı hiçbirini göremiyordu — "niye teklif
    yapmıyorsun" sorusunun cevabı buydu.
    """
    settings = turn.settings
    # Persona oturumdan okunur. Argümansız `get_profile()` her zaman varsayılan
    # personayı döndürüyordu: sohbet "Elif" diye hitap ederken taksit hesabı
    # Zeynep'in gelirinden çıkıyordu.
    profile = user_profile.get_profile(session.profile_id)

    decision = evaluate_affordability(
        profile,
        amount,
        term_options=settings.retail_term_options,
        monthly_rate=settings.loan_monthly_rate,
        dti_limit=settings.dti_limit,
        installment_to_income_limit=settings.installment_to_income_limit,
        savings_rate=settings.savings_rate,
        personal_loan_terms=settings.personal_loan_term_options,
    )

    session.amount = amount
    session.decision = decision
    session.offer_outcome = None
    session.rejected_amounts = 0
    session_store.save(session)

    logger.info(
        "loan_question: tutar=%.0f -> %s (%d teklif)",
        amount, decision.verdict.value, len(decision.offers),
    )
    trace.step("Kredi kararı", f"{decision.verdict.value} · {len(decision.offers)} teklif")

    facts = conversation.build_loan_question_message(amount, decision, name=profile.first_name)
    return ChatResponse(
        sessionId=session.session_id,
        message=_voice(facts, None, turn).message,
        decision=DecisionModel.from_decision(decision),
    )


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
    if isinstance(session, LoanSession):
        return _ask_loan_amount(session, message, turn)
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


#: Araç akışında bir sayının fiyat sayılması için gereken alt sınır. Altındakiler
#: fiyat değil: "2013 model", "150 bin km", "3 yaşında".
_MIN_VEHICLE_PRICE = 50_000


def _revise_vehicle_price(
    session: VehicleSession, message: str, turn: _Turn
) -> ChatResponse | None:
    """Soru kalmadıktan SONRA gelen fiyat bilgisini işler; yoksa None.

    Çıpa artık kullanıcıya sorulmadan kuruluyor (bkz.
    `PriceRange.needs_confirmation`), dolayısıyla "aslında 3.200.000" ya da
    "fiyatı da o aralıkta" cümleleri bekleyen bir soruya değil, kurulmuş bir
    hesaba geliyor. Bu dal olmadan ikisi de niyet tespitine düşüyor ve araç
    niyeti "aracın fotoğrafını yükleyebilirsin" cevabını üretiyordu.
    """
    # Yalnızca konu ARAÇKEN. Bu kapı olmadan açık araç oturumu sırasında yazılan
    # her büyük sayı aracın fiyatı oluyordu: "hazır limitim 250000 mi" sorusu
    # aracı 250.000 TL'ye çekerdi.
    if turn.intent not in (None, Intent.VEHICLE, Intent.AFFIRM):
        return None

    if flow.reads_as_range_accept(message):
        kabul = flow.accept_vehicle_range(session)
        if kabul is not None:
            trace.step("Fiyat güncellendi", "araç · aralık onaylandı")
            return _from_vehicle(kabul, turn)
        return None

    tutar = flow.find_amount(message)
    if tutar is None or tutar < _MIN_VEHICLE_PRICE:
        return None
    if tutar == session.confirmed_price:
        return None

    trace.step("Fiyat güncellendi", f"araç · {tutar:.0f}")
    return _from_vehicle(flow.apply_vehicle_price(session, tutar), turn)


@dataclass(frozen=True)
class _AmountRead:
    """`_read_amount` sonucu."""

    amount: float | None = None
    """Kullanılacak tutar."""
    retry: str | None = None
    """Soru yerinde duruyor; bu metinle yeniden sorulur."""
    dropped: str | None = None
    """Soru DÜŞTÜ; bu metin düz yanıt olarak verilir, zarfta soru kalmaz."""


def _revise_product_price(
    session: ProductSession, message: str, turn: _Turn
) -> ChatResponse | None:
    """Fiyat sorusu düştükten sonra gelen rakamı yine de işler; yoksa None.

    "Artık sormuyorum" demek "artık duymuyorum" demek değil — `_answer_pending_loan`
    içindeki kuralın aynısı. Soru düştükten iki tur sonra aklına rakam gelen
    kullanıcı yazdığında hesabı alabilmeli.
    """
    if session.confirmed_price is not None:
        return None
    # Araç tarafındaki kapının aynısı: konu üründen çıktıysa sayı fiyat değildir.
    if turn.intent not in (None, Intent.PRODUCT):
        return None
    tutar = flow.find_amount(message)
    if tutar is None or tutar <= 0:
        return None

    trace.step("Düşen soru yanıtlandı", f"ürün · fiyat {tutar:.0f}")
    return _from_product(flow.apply_price(session, tutar), turn)


def _read_amount(session: Session, message: str) -> _AmountRead | None:
    """Fiyat sorusuna gelen metni okur: tutar, "tekrar sor" ya da "vazgeç".

    None dönerse soru zaten düşmüştü — mesaj normal akışta işlenir.

    Bu ayrım olmadan rakamsız her yanıt `flow.parse_amount` üzerinden **422**
    dönüyordu: sohbet ortasında hata zarfı, kullanıcı tarafında "bir şeyler ters
    gitti" bandı. Canlı kayıtta (logs/limitini-sohbet-20260821-1412.json) araç
    fiyatı sorulduktan sonra yazılan üç mesajın üçü de bu 422'ye düştü.
    """
    tutar = flow.find_amount(message)
    if tutar is not None and tutar > 0:
        return _AmountRead(amount=tutar)

    if session.rejected_amounts >= _MAX_AMOUNT_RETRIES:
        return None

    session.rejected_amounts += 1
    session_store.save(session)
    if session.rejected_amounts >= _MAX_AMOUNT_RETRIES:
        trace.step("Bekleyen soru düştü", "fiyat · iki kez rakam gelmedi")
        return _AmountRead(dropped=conversation.build_price_given_up_message())

    trace.step("Bekleyen soru yinelendi", "fiyat · rakam gelmedi")
    return _AmountRead(retry=conversation.build_price_retry_message())


def _answer_pending(session: Session, message: str, turn: _Turn) -> ChatResponse | None:
    """Oturumda bekleyen clarification sorusunu bu metinle yanıtlar.

    "evet" yalnızca ortada onaylanacak bir öneri varken (ürün fiyatı, tahmini
    hesap, tahmin edilen semt) değere dönüşür; araç fiyatı gibi öneri sunulmayan
    sorularda soru tekrarlanır.
    """
    intent = turn.intent

    if isinstance(session, LoanSession):
        return _answer_pending_loan(session, message, turn)

    if isinstance(session, ProductSession):
        _, field, _ = flow.product_next_step(session)
        if field is None:
            return _revise_product_price(session, message, turn)
        oneri = flow.product_suggested_price(session, field)

        # "değil": önerilen rakam yanlış. Nezaket mesajına düşerse ("Tamam,
        # düzeltelim") soru aynı rakamla yeniden sorulur ve sohbet döngüye
        # girer — canlı kayıtta üç tur böyle geçti. Ret çıpayı DÜŞÜRÜR.
        if intent is Intent.NEGATE and oneri is not None:
            trace.step("Öneri reddedildi", "ürün · fiyat kullanıcıdan istenecek")
            flow.reject_price_suggestion(session)
            return _from_product(
                flow.product_response(session, conversation.build_price_rejected_message()),
                turn,
            )

        # Ortada öneri YOKKEN gelen "değil" de nezaket mesajına düşmemeli:
        # düşerse "Tamam, düzeltelim" ile soru sonsuza dek tekrarlanır. Aşağıda
        # rakamsız yanıt sayacına yazılır ve soru sonunda düşer.
        karsilik = None if intent is Intent.NEGATE else _courtesy_text(
            intent, oneri is not None, turn.name
        )
        if karsilik is not None:
            trace.step("Nezaket mesajı", f"'{field.value}' sorusu yerinde duruyor")
            return _from_product(flow.product_response(session, karsilik), turn)
        koruma = _guard_name_answer(session, field.value, message, turn)
        if koruma is not None:
            return koruma
        if field.value == "price":
            if intent is Intent.AFFIRM and oneri is not None:
                trace.step("Bekleyen soru yanıtlandı", "ürün · fiyat (öneri onaylandı)")
                return _from_product(flow.apply_price(session, oneri), turn)
            if oneri is not None and flow.reads_as_range_accept(message):
                trace.step("Bekleyen soru yanıtlandı", "ürün · fiyat (aralık onaylandı)")
                return _from_product(flow.apply_price(session, oneri), turn)
            okunan = _read_amount(session, message)
            if okunan is None:
                return None  # soru çoktan düştü: mesaj normal akışta işlensin
            if okunan.dropped is not None:
                return _plain(okunan.dropped, turn, session.session_id)
            if okunan.retry is not None:
                return _from_product(flow.product_response(session, okunan.retry), turn)
            trace.step("Bekleyen soru yanıtlandı", "ürün · fiyat")
            return _from_product(flow.apply_price(session, okunan.amount), turn)
        trace.step("Bekleyen soru yanıtlandı", f"ürün · {field.value}")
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
        field = _skip_year_if_unanswerable(session, field, message)
        if field is None:
            return _revise_vehicle_price(session, message, turn)

        # Fiyat sorusu yalnızca elimizde çıpa YOKKEN sorulur; yine de kullanıcı
        # "o aralıkta" diyebiliyor — soruda ipucu olarak bir bant geçmiş olabilir.
        if field is ClarificationField.PRICE:
            if flow.reads_as_range_accept(message) or intent is Intent.AFFIRM:
                kabul = flow.accept_vehicle_range(session)
                if kabul is not None:
                    trace.step("Bekleyen soru yanıtlandı", "araç · fiyat (aralık onaylandı)")
                    return _from_vehicle(kabul, turn)

            karsilik = _courtesy_text(intent, False, turn.name)
            if karsilik is not None:
                trace.step("Nezaket mesajı", "'price' sorusu yerinde duruyor")
                return _from_vehicle(flow.vehicle_response(session, karsilik), turn)

            okunan = _read_amount(session, message)
            if okunan is None:
                return None  # soru çoktan düştü: mesaj normal akışta işlensin
            if okunan.dropped is not None:
                return _plain(okunan.dropped, turn, session.session_id)
            if okunan.retry is not None:
                return _from_vehicle(flow.vehicle_response(session, okunan.retry), turn)
            trace.step("Bekleyen soru yanıtlandı", "araç · fiyat")
            return _from_vehicle(flow.apply_vehicle_price(session, okunan.amount), turn)

        # Kalan sorularda onaylanacak bir öneri yok: sıfır/2. el hızlı yanıt
        # düğmeleriyle, yıl rakamla geliyor.
        karsilik = _courtesy_text(intent, False, turn.name)
        if karsilik is not None:
            trace.step("Nezaket mesajı", f"'{field.value}' sorusu yerinde duruyor")
            return _from_vehicle(flow.vehicle_response(session, karsilik), turn)

        # Sıfır/2. el sorusuna seçim gelmediyse varsayılana geçilir; bu metin
        # `/vehicle/clarify`e giderse 422 ile sohbeti keser.
        if field is ClarificationField.CONDITION:
            # Sıra önemli: "2. el" içindeki "2" tutar okuyucusuna rakam gibi
            # görünüyor. Önce seçim aranır, sonra rakam.
            secim = flow.reads_as_condition(message)
            if secim is None:
                # Sıfır/2. el sorusuna gelen rakam bir seçim değil, GÖNÜLLÜ
                # fiyattır: kullanıcı sorulmadan aracın fiyatını yazmıştır.
                # Atıldığında elimizde olan şeyi bir sonraki adımda yeniden
                # soruyorduk — asistanı dinlemiyor gösteren şey tam olarak bu.
                gonullu = flow.find_amount(message)
                if gonullu is not None and gonullu >= _MIN_VOLUNTEERED_PRICE:
                    trace.step("Gönüllü bilgi", f"araç · fiyat {gonullu:.0f}")
                    return _from_vehicle(flow.apply_vehicle_price(session, gonullu), turn)
                trace.step("Bekleyen soru düştü", "araç · sıfır/2. el seçilmedi")
                return _from_vehicle(flow.assume_used_condition(session), turn)
            # Tanınan seçim HAM metinle değil, çözülmüş değeriyle işlenir. Uç
            # tam eşleşme arıyor ("2. el", "ikinci el"); araya tek kelime giren
            # "ikinci el olsun" sözlüğe takılmayıp 422 ile sohbeti kesiyordu.
            trace.step("Bekleyen soru yanıtlandı", "araç · sıfır/2. el")
            return _from_vehicle(
                _vehicle_clarify(session, field.value, secim.value, turn.settings), turn
            )

        koruma = _guard_name_answer(session, field.value, message, turn)
        if koruma is not None:
            return koruma
        trace.step("Bekleyen soru yanıtlandı", f"araç · {field.value}")
        return _from_vehicle(_vehicle_clarify(session, field.value, message, turn.settings), turn)

    return None


def _answer_pending_loan(
    session: LoanSession, message: str, turn: _Turn
) -> ChatResponse | None:
    """Kredi oturumunda bekleyen tutar sorusunu bu metinle yanıtlar.

    None dönerse bekleyen soru yok — mesaj normal akışta işlenir.

    Bu dal olmadan tutar sorusunun ardından yazılan HER şey kalıp "bu konuda
    yardımcı olamam" yanıtına düşüyordu: bir cümle önce hesaplamayı kendimiz
    teklif etmişken "hesapla" diyen kullanıcıya alan dışı demek asistanı
    tutarsız gösteriyor.
    """
    if session.amount is not None:
        return None  # karar verilmiş: bekleyen bir şey yok

    # Rakam GELDİYSE her koşulda işlenir — soru düşmüş olsa bile. Soruyu
    # düşürmek "artık sormuyorum" demektir, "artık duymuyorum" değil: iki tur
    # sonra aklına rakam gelen kullanıcı yazdığında hesabı alabilmeli.
    tutar = flow.find_amount(message)
    if tutar is not None and tutar >= _MIN_LOAN_AMOUNT:
        trace.step("Bekleyen soru yanıtlandı", "kredi · tutar")
        return _decide_loan(session, tutar, turn)

    if session.rejected_amounts >= _MAX_AMOUNT_RETRIES:
        return None  # soru düştü: bir daha sorulmaz, mesaj normal akışa gider

    # "teşekkürler", "evet" gibi mesajlar tutar değildir; soru yerinde durur.
    # Onaylanacak bir öneri yok: tutar rakamla geliyor, tahmin sunulmuyor.
    karsilik = _courtesy_text(turn.intent, False, turn.name)
    if karsilik is not None:
        trace.step("Nezaket mesajı", "'loanAmount' sorusu yerinde duruyor")
        return _ask_loan_amount(session, karsilik, turn)

    if tutar is not None:
        # Rakam var ama kredi tutarı sayılmayacak kadar küçük. "Rakamla yazar
        # mısın?" demek burada yanlış — kullanıcı zaten rakam yazdı. Deneme
        # hakkı da yakılmaz: bu bir biçim hatası değil, tutar itirazı.
        trace.step("Bekleyen soru yinelendi", f"kredi · tutar {tutar:.0f} < alt sınır")
        return _ask_loan_amount(
            session, conversation.build_loan_amount_too_small_message(_MIN_LOAN_AMOUNT), turn
        )

    session.rejected_amounts += 1
    session_store.save(session)
    if session.rejected_amounts >= _MAX_AMOUNT_RETRIES:
        trace.step("Bekleyen soru düştü", "kredi · tutar iki kez yazılmadı")
        return _plain(
            conversation.build_loan_amount_given_up_message(), turn, session.session_id
        )

    trace.step("Bekleyen soru yinelendi", "kredi · tutar")
    return _ask_loan_amount(session, conversation.build_loan_amount_retry_message(), turn)


def _skip_year_if_unanswerable(
    session: VehicleSession, field, message: str
):
    """Yıl sorusu bekliyor ama kullanıcı yıl yazmadıysa soruyu düşürür.

    Mesaj TÜKETİLMEZ: soru düştükten sonra sıradaki soru hesaplanır ve aynı
    metin ona uygulanır. Sohbette kullanıcı sorulanı değil aklındakini yazıyor;
    "2. el" yanıtı yıl sorusuna 422 döndürüp sohbeti kilitliyordu, oysa bir
    sonraki soru tam olarak onu soruyor.

    REST ucunda (`/vehicle/clarify`) bu tolerans YOK: orada alan adı istemci
    tarafından açıkça seçiliyor, yanlış alana yazılan değer hatadır.
    """
    if field is not ClarificationField.YEAR:
        return field
    if flow.find_year(message) is not None or flow.reads_as_unknown(message):
        return field

    trace.step("Bekleyen soru düştü", "araç · yıl yazılmadı")
    flow.skip_vehicle_year(session)
    _, sonraki, _ = flow.vehicle_next_step(session)
    return sonraki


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


def _vehicle_clarify(session: VehicleSession, field: str, value: str, settings: Settings):
    """Araç clarification'ını REST ucunun kendi mantığıyla işler.

    `settings` AÇIKÇA geçilir: uç bir FastAPI fonksiyonu ve buradan düz Python
    çağrısıyla çağrıldığında `Depends(get_settings)` varsayılanı olduğu gibi
    kalıyor. Yıl yanıtı fiyatı yeniden çözdüğü için o nesne `price_service`e
    kadar gidip `'Depends' object has no attribute 'serpapi_api_key'` ile 500
    döndürüyordu — yani sohbette "kaç model?" sorusuna yıl yazmak akışı
    çökertiyordu.
    """
    from app.models.vehicle import VehicleClarifyRequest

    normalized = {"sıfır": "new", "sifir": "new", "2. el": "used", "ikinci el": "used"}.get(
        value.strip().lower(), value
    )
    return vehicle_router.clarify(
        VehicleClarifyRequest(sessionId=session.session_id, field=field, value=normalized),
        settings,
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
