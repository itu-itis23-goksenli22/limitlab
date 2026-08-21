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
from app.services import (
    conversation,
    intent_service,
    product_price_service,
    restaurant_price_service,
    session_store,
    user_profile,
)
from app.services.decision_service import evaluate_affordability
from app.services.session_store import (
    ProductSession,
    RestaurantSession,
    Session,
    VehicleSession,
)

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


#: Kullanıcının "bilmiyorum" dediği biçimler. Bunlar marka/ad olarak KAYDEDİLMEZ;
#: soru düşer ve sohbet bir sonraki adıma geçer — aksi hâlde bilmediği bir şeyi
#: sormaya devam ediyoruz.
_UNKNOWN_CUES = (
    "bilmiyorum", "bilmem", "bilmiyom", "bilemedim", "emin degilim",
    "hatirlamiyorum", "fikrim yok", "bilgim yok", "farketmez", "fark etmez",
)

#: Ad yanıtında bulunmayacak sözcükler: fiyat yakınması, şaşkınlık, yorum.
#: Marka/model/mekân adları bunları içermez.
_NOT_A_NAME_CUES = (
    "pahali", "ucuz", "fiyat", "fiyati", "zam", "para", "butce", "kaldi",
    "olmus", "etmis", "sacma", "fahis", "delilik", "rezalet",
)

#: Türkçe çekimli fiil: zaman eki + (isteğe bağlı) kişi eki, kelime sonunda.
#: Bir ad yanıtında çekimli fiil bulunmaz — "yarıyor", "almıştım", "gideceğim"
#: birer cümledir. Ekler normalize edilmiş hâlleriyle yazılı (ı->i, ğ->g, ş->s).
#:
#: Bilinen sınır: "ti" ile biten birkaç marka ("Bugatti", "Maserati") fiil gibi
#: okunuyor. Bu yüzden denetim yalnızca 3+ kelimelik yanıtlarda çalışır: tek ya
#: da iki kelimelik "Bugatti Chiron" etkilenmez. Yanlış ret bir kez tekrar
#: sormaya mal olur; yanlış kabul ise oturuma çöp yazıp emsal aramasını da
#: o metinle çalıştırıyor.
_VERB_TENSE = "yor|di|du|ti|tu|mis|mus|acak|ecek|acag|eceg|meli|mali"
_VERB_PERSON = "um|im|un|in|uz|iz|sun|sin|sunuz|siniz|lar|ler|yim|yiz|m|n|k|z"
_VERB_RE = re.compile(rf"(?:{_VERB_TENSE})(?:{_VERB_PERSON})?$")

#: Tutar gibi okunan sayı: para birimiyle ("400 TL") ya da çekim ekiyle ("400e",
#: "400'e"). Çıplak sayı KASITLA dışarıda: "Air Force 1", "Peugeot 3008" ve
#: "BMW 320i" birer addır, tutar değil.
_AMOUNT_LIKE = re.compile(
    r"\d+\s*(?:tl|lira|₺)\b|\d+['’][a-z]{1,3}\b", re.IGNORECASE
)


def reads_as_unknown(text: str) -> bool:
    """Kullanıcı "bilmiyorum" mu dedi?"""
    normalized = intent_service.normalize(text).strip()
    return any(cue in normalized for cue in _UNKNOWN_CUES)


def reads_as_name(text: str) -> bool:
    """Bekleyen marka/model/mekân sorusuna verilen yanıt bir AD gibi mi okunuyor?

    Bu denetim olmadan bekleyen soru sırasında yazılan HER metin alanın değeri
    oluyordu: "400e ayakkabı kaldı be" fiyat yakınması marka olarak kaydedilip
    ürün adı "400e ayakkabı kaldı be Geleneksel Deri Yemeni" hâline geliyordu.
    Metin üreticiye "GERÇEKLER'i değiştirme" dendiği için de bu ad kullanıcıya
    olduğu gibi geri okunuyordu.

    Ölçü bilerek TEMKİNLİ: yalnızca ad OLMADIĞI açık olan metinler elenir.
    Şüphede kalan kabul edilir — kullanıcının yazdığını reddetmek, tuhaf bir
    markayı kaydetmekten daha can sıkıcı.
    """
    ham = text.strip()
    if not ham:
        return False
    if "?" in ham or "!" in ham:
        return False  # soru/ünlem cümlesi ad değildir

    kelimeler = ham.split()
    if len(kelimeler) > 5:
        # En uzun model adı bile beş kelimeyi geçmiyor
        # ("Volkswagen Golf 1.6 TDI Comfortline").
        return False

    normalized = intent_service.normalize(ham)
    if any(cue in normalized.split() for cue in _NOT_A_NAME_CUES):
        return False

    # Tutar iki kelimede ad olabilir ("Mini 1000"); cümle içinde tutar geçiyorsa
    # kullanıcı fiyattan söz ediyordur.
    if len(kelimeler) >= 3 and _AMOUNT_LIKE.search(ham):
        return False

    # Çekimli fiil varsa bu bir cümledir: "SerpAPI ne bokuma yarıyor o zaman"
    # sözlükteki hiçbir işarete takılmadan marka olarak kaydedilmiş, üstelik o
    # metinle gerçek bir emsal fiyat araması çalıştırılmıştı.
    if len(kelimeler) >= 3 and any(
        len(k) >= 5 and _VERB_RE.search(k) for k in normalized.split()
    ):
        return False

    return True


def drop_clarification(session: Session) -> None:
    """Bekleyen soruyu, yanıtı KAYDETMEDEN düşürür.

    Kullanıcı "bilmiyorum" dediğinde ya da ad olmayan bir yanıtta ısrar ettiğinde
    kullanılır: soru cevapsız kalır ama akış tıkanmaz. Güven seviyesi bilerek
    yükseltilmez — yeni bir şey öğrenmedik.
    """
    a = session.analysis
    a.needsClarification = False
    a.clarificationField = None
    a.clarificationQuestion = None
    session_store.save(session)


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
        return (
            True,
            ProductClarificationField.PRICE,
            conversation.build_price_question(a, session.price),
        )
    return False, None, None


def refresh_product_price(
    session: ProductSession, settings: Settings | None = None
) -> None:
    """Ürün fiyat aralığını yeniden çözer ve oturuma yazar.

    Kullanıcı markayı/modeli söyleyince ÇAĞRILMASI ŞART: eskiden clarification
    yanıtı yalnızca `confidence`ı yükseltiyor, aralık olduğu gibi kalıyordu.
    Yani "markayı söyle" sorusunun tek işlevi olan şey — tahmini düzeltmek —
    hiç gerçekleşmiyordu; kullanıcı marka yazdıktan sonra bile aynı yanlış
    çıpayı onaylaması isteniyordu.
    """
    session.price = product_price_service.resolve(session.analysis, settings)


def product_suggested_price(
    session: ProductSession, field: ProductClarificationField | None
) -> float | None:
    """Arayüze "şu fiyat doğru mu?" diye onaylatılacak tutarı verir.

    Aralığın dayanağı sağlam değilse hiçbir tutar önerilmez — kullanıcıya
    uydurulmuş bir çıpaya "evet, doğru" dedirtmek yanıltıcı olurdu; fiyatı
    serbest yazması istenir.
    """
    if session.confirmed_price is not None:
        return session.confirmed_price
    if field is not ProductClarificationField.PRICE:
        return None
    if session.analysis.needsClarification:
        return None
    if session.price is None or not session.price.is_trustworthy:
        return None
    return session.price.point


def product_response(session: ProductSession, message: str) -> ProductAnalyzeResponse:
    needs, field, question = product_next_step(session)
    return ProductAnalyzeResponse(
        sessionId=session.session_id,
        analysis=session.analysis,
        price=session.price,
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

    profile = user_profile.get_profile(session.profile_id)
    decision = evaluate_affordability(
        profile,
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

    return product_response(
        session,
        conversation.build_decision_message(session.analysis, decision, name=profile.first_name),
    )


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

    profile = user_profile.get_profile(session.profile_id)
    decision = evaluate_affordability(
        profile,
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
        session,
        conversation.build_decision_message(
            session.analysis, decision, perk, name=profile.first_name
        ),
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
