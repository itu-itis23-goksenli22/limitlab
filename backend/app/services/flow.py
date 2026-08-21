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
    price_service,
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

#: Serbest metinden tutar yakalama: bir sayı ve (varsa) ardından gelen çarpan
#: sözcüğü — "4500", "4.500 TL", "yaklaşık 4.500,50 lira", "850 bin", "2 milyon".
#: Sayının içindeki boşluk yalnızca üçlü gruplar için kabul edilir ("1 500 000");
#: aksi hâlde "2 milyon" ifadesindeki boşluk sayının parçası sanılırdı.
_AMOUNT_RE = re.compile(
    r"(?P<sayi>\d[\d.,]*(?:\s\d{3})*)\s*(?P<carpan>bin|milyon|milyar)?",
    re.IGNORECASE,
)

#: Türkçede tutar çoğu zaman çarpan sözcüğüyle yazılır. Bunlar okunmadığında
#: "2 milyon" **2 TL** olarak alınıyordu: karar motoru araç kredisini iki liralık
#: bir tutar üzerinden hesaplıyor, kullanıcıya "rahatlıkla alabilirsin" diyordu.
_CARPANLAR = {"bin": 1_000, "milyon": 1_000_000, "milyar": 1_000_000_000}

#: Kabul edilen model yılı aralığı — contracts/vehicle-analysis.schema.json ile aynı.
_EN_ESKI_YIL, _EN_YENI_YIL = 1950, 2030

#: Serbest metinden model yılı: dört haneli, 19xx/20xx. "2017", "2017 model",
#: "17 model değil" gibi yazımlarda ilk dört haneliyi alır.
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")


def _oku(ham: str) -> float | None:
    """Türkçe yazımlı sayıyı float'a çevirir: nokta binlik ayracı, virgül ondalık."""
    temiz = ham.replace(" ", "").replace(".", "").replace(",", ".").strip(".")
    try:
        return float(temiz) if temiz else None
    except ValueError:
        return None


def find_amount(text: str) -> float | None:
    """Metindeki tutarı çıkarır; sayı yoksa None.

    Sohbette tutar nadiren çıplak gelir; "4.500 TL", "yaklaşık 4500" ya da
    "850 bin TL" yazılır. Ham `float()` bunları reddedip 422 döndürüyordu.

    Çarpan sözcükleri okunur ve ardışık azalan çarpanlar TEK tutarda birleşir:
    "1 milyon 850 bin" -> 1.850.000. Bu olmadan aynı ifade 850 olarak alınıyordu
    (bkz. `_CARPANLAR`).

    Birden fazla bağımsız tutar varsa (örn. "3 kişi 1500 TL") en büyüğü alınır —
    tutar pratikte en büyük sayıdır.
    """
    # (değer, çarpan) çiftleri: çarpanı olmayanlar 1 ile geçer.
    okunanlar: list[tuple[float, int]] = []
    for eslesme in _AMOUNT_RE.finditer(text):
        sayi = _oku(eslesme.group("sayi"))
        if sayi is None:
            continue
        carpan_sozcugu = eslesme.group("carpan")
        carpan = _CARPANLAR[carpan_sozcugu.lower()] if carpan_sozcugu else 1
        okunanlar.append((sayi * carpan, carpan))

    if not okunanlar:
        return None

    # "1 milyon 850 bin" tek tutardır: çarpanı olan bir sayıyı, ondan KÜÇÜK
    # çarpanlı bir sayı izliyorsa ikisi toplanır. "3 kişi 1500 TL" gibi
    # çarpansız komşular birleşmez — orada iki ayrı sayı var.
    gruplar: list[float] = []
    son_carpan = 0
    for deger, carpan in okunanlar:
        if gruplar and carpan > 1 and 0 < carpan < son_carpan:
            gruplar[-1] += deger
        else:
            gruplar.append(deger)
        son_carpan = carpan

    return max(gruplar)


def find_year(text: str) -> int | None:
    """Metindeki model yılını çıkarır; yoksa None.

    Tutardan ayrı bir okuyucu gerekiyor: `find_amount` "2017" ile "1.500.000"ı
    aynı biçimde okur ve en büyüğünü alır, oysa yıl sorusunun yanıtı
    "2017 model" ya da "sanırım 2017" biçiminde geliyor.
    """
    eslesme = _YEAR_RE.search(text)
    if eslesme is None:
        return None
    yil = int(eslesme.group(1))
    return yil if _EN_ESKI_YIL <= yil <= _EN_YENI_YIL else None


def parse_year(text: str) -> int:
    """`find_year`in istisna atan hâli — bekleyen yıl sorusu yanıtlanırken.

    Raises:
        HTTPException: metinde geçerli bir yıl yoksa (422).
    """
    yil = find_year(text)
    if yil is None:
        raise HTTPException(422, "Model yılını dört haneli yazar mısın? Örn. 2017.")
    return yil


def parse_amount(text: str) -> float:
    """`find_amount`in istisna atan hâli — bekleyen soru yanıtlanırken kullanılır.

    Raises:
        HTTPException: metinde sayı yoksa (422).
    """
    tutar = find_amount(text)
    if tutar is None:
        raise HTTPException(422, "Tutarı sayı olarak yazar mısın?")
    return tutar


#: Fiyat sorusu kaç kez rakamsız yanıtlanınca düşer. `chat._MAX_AMOUNT_RETRIES`
#: ile aynı sayı; akış da sorunun düştüğünü bilmeli, yoksa zarf aynı soruyu
#: sormaya devam ediyor ve "artık sormuyorum" dedikten sonra yine soruyoruz.
MAX_AMOUNT_RETRIES = 2


def price_question_dropped(session: Session) -> bool:
    """Fiyat sorusu iki kez rakamsız yanıtlandı mı?"""
    return getattr(session, "rejected_amounts", 0) >= MAX_AMOUNT_RETRIES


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


#: Kullanıcının "senin verdiğin aralık doğru" dediği biçimler. Sayı içermezler,
#: bu yüzden `find_amount` bunlara None döner ve bekleyen fiyat sorusu eskiden
#: 422'ye ("Tutarı sayı olarak yazar mısın?") düşerdi. Oysa bu bir yanıttır:
#: aralığın ortası zaten elimizde.
_RANGE_ACCEPT_CUES = (
    "o aralikta", "bu aralikta", "aralikta", "araligin icinde", "arasinda",
    "o bandda", "o bantta", "bandda", "dediginiz gibi", "dedigin gibi",
    "senin tahminin", "senin dedigin", "tahminin dogru", "ortalama",
    "ortalamasi", "ortasi", "civarinda", "civari", "gibi bir sey",
)


def reads_as_range_accept(text: str) -> bool:
    """Kullanıcı fiyat sorusuna "senin verdiğin aralıkta" mı dedi?

    Canlı kayıt: logs/limitini-sohbet-20260821-1412.json — "Baktığım aracın
    fiyatı da o aralıkta". Bu cümlede sayı yok ama bilgi var; sayı arayan akış
    onu anlamayıp kullanıcıdan yeniden fotoğraf istedi.

    Metinde tutar varsa BU DEĞİL: "3.000.000 civarında" bir rakamdır, aralığın
    onaylanması değil — o rakam olduğu gibi alınmalı.
    """
    if find_amount(text) is not None:
        return False
    normalized = intent_service.normalize(text)
    return any(cue in normalized for cue in _RANGE_ACCEPT_CUES)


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
    if session.confirmed_price is None and not price_question_dropped(session):
        # Kullanıcı önerilen rakama "değil" dediyse çıpa artık güvenilmez:
        # soru "şu fiyat doğru mu?" olmaktan çıkıp "fiyatı sen yaz"a döner.
        # Aksi hâlde reddedilen rakam her turda yeniden öneriliyordu.
        cipa = None if session.suggestion_rejected else session.price
        return (
            True,
            ProductClarificationField.PRICE,
            conversation.build_price_question(a, cipa),
        )
    return False, None, None


def reject_price_suggestion(session: ProductSession) -> None:
    """Kullanıcı önerilen fiyata "değil" dedi: aynı rakam bir daha önerilmez."""
    session.suggestion_rejected = True
    session_store.save(session)
    logger.info("product/price: session=%s öneri reddedildi", session.session_id)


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
    if session.suggestion_rejected:
        return None  # reddedilen rakam düğmeye de yazılmaz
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
    """Kişi başı aralığı semt tablosundan tazeler.

    Analiz biter bitmez ve semt/mekân tipi her değiştiğinde çağrılır. İlk turda
    da çağrılmasının sebebi: aksi hâlde kullanıcının gördüğü ilk aralık modelin
    HAFIZASINDAN gelen TL tutarı oluyordu ve eğitim verisindeki TL fiyatları
    enflasyonla eskiyor. Aynı hata ürün tarafında ölçülmüştü; orada fiyat
    sorumluluğu modelden alınıp emsal ilanlara verildi.

    Tabloda o (mekân tipi, segment) satırı yoksa modelin tahmini yerinde kalır —
    aralıksız kalmaktansa prompt'un tarih çıpasıyla ürettiği tahmin yeğdir.
    """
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

    VLM'in sorusu önceliklidir. Sonra üç orchestrator sorusu gelir — üçü de
    VLM'in işi değil (bkz. contracts/prompts/vehicle_analysis_v1.md § 2):

    1. Model yılı: VLM kasadan çıkaramadıysa sorulur. **En bilgili soru bu.**
       Aynı model on yıl satılıyor; yıl bilinmeden verilen aralık, modelin
       bütün kasalarının ortalaması oluyor (bkz. price_service docstring'i).
       Sıralamada önce geliyor çünkü yanıtı fiyat aralığını yeniden çözüyor.
    2. Sıfır/2. el: yalnızca iki seçenek de varsa sorulur.
    3. Fiyat: **yalnızca elimizde çıpa yoksa** sorulur (`needs_confirmation`).
       Emsal ilanlardan gelen bir bandın ortasını bildiğimiz hâlde "sen ne
       kadara bakıyorsun?" diye sormak fiyat tahmininin kendisini iptal
       ediyordu — bkz. logs/limitini-sohbet-20260821-1412.json ve
       `PriceRange.needs_confirmation` docstring'i.
    """
    a = session.analysis
    if a.needsClarification:
        return True, a.clarificationField, a.clarificationQuestion

    if (
        session.confirmed_price is None
        and a.modelYear is None
        and a.brand
        and a.model
        and not session.year_unknown
    ):
        # Yıl, fiyatı çıkarmak için sorulur. Kullanıcı fiyatı zaten verdiyse
        # sormanın karşılığı yok.
        return (
            True,
            ClarificationField.YEAR,
            conversation.build_vehicle_year_question(a),
        )

    price = session.price
    if (
        session.confirmed_price is None
        and session.condition is None
        and price is not None
        and price.offers_both_conditions
        # Kategori tahmininde sıfır/2. el sormanın anlamı yok: iki bant da bu
        # aracın değil, "bir SUV"un rakamları. Sıradaki adım zaten fiyatı sormak.
        and price.is_trustworthy
    ):
        return True, ClarificationField.CONDITION, conversation.CONDITION_QUESTION

    if (
        session.confirmed_price is None
        and (price is None or price.needs_confirmation)
        and not price_question_dropped(session)
    ):
        return (
            True,
            ClarificationField.PRICE,
            conversation.build_vehicle_price_question(a, price),
        )

    return False, None, None


def refresh_vehicle_price(session: VehicleSession, settings: Settings | None = None) -> None:
    """Araç fiyat aralığını yeniden çözer ve oturuma yazar.

    Marka, model ya da MODEL YILI değiştiğinde çağrılması şart: emsal sorgusu
    bu üç alandan kuruluyor. Çağrılmazsa "kaç model?" sorusunun tek işlevi olan
    şey — aralığı düzeltmek — hiç gerçekleşmez.
    """
    session.price = price_service.resolve(session.analysis, settings)


def drop_vehicle_year_question(session: VehicleSession) -> VehicleAnalyzeResponse:
    """Kullanıcı model yılını bilmiyor: soru düşer, akış tıkanmaz.

    `drop_clarification`ın araç yılı karşılığı. Oradaki gibi analiz alanına
    yazmaz — yeni bir şey öğrenmedik; yalnızca aynı soruyu tekrar sormayı
    keser. Fiyat aralığı yıl bilgisiz kalır ve bir sonraki adımda kullanıcıya
    zaten doğrulatılır.
    """
    skip_vehicle_year(session)
    return vehicle_response(
        session, "Sorun değil, model yılı olmadan devam edelim."
    )


def skip_vehicle_year(session: VehicleSession) -> None:
    """Yıl sorusunu yanıtsız düşürür (yalnızca durum; mesaj üretmez)."""
    session.year_unknown = True
    session_store.save(session)


def apply_vehicle_year(
    session: VehicleSession, year: int, settings: Settings | None = None
) -> VehicleAnalyzeResponse:
    """Kullanıcının verdiği model yılını işler ve fiyatı yeniden çözer."""
    if not (_EN_ESKI_YIL <= year <= _EN_YENI_YIL):
        raise HTTPException(422, f"Model yılı {_EN_ESKI_YIL}-{_EN_YENI_YIL} arasında olmalı.")

    session.analysis.modelYear = year
    refresh_vehicle_price(session, settings)
    session_store.save(session)

    logger.info("vehicle/year: session=%s yil=%d", session.session_id, year)
    return vehicle_response(
        session, conversation.build_vehicle_year_updated_message(session.analysis, session.price)
    )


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
    return vehicle_response(session, conversation.build_vehicle_price_updated_message(price))


#: "Sıfır mı, 2. el mi?" sorusunun metinle gelen yanıtları. Düğmeler `new`/`used`
#: gönderiyor; sohbette kullanıcı bunları yazıyor.
_CONDITION_CUES: dict[str, VehicleCondition] = {
    "new": VehicleCondition.NEW,
    "sifir": VehicleCondition.NEW,
    "sifir km": VehicleCondition.NEW,
    "yeni": VehicleCondition.NEW,
    "used": VehicleCondition.USED,
    "2 el": VehicleCondition.USED,
    "2. el": VehicleCondition.USED,
    "ikinci el": VehicleCondition.USED,
    "ikinciel": VehicleCondition.USED,
}


def reads_as_condition(text: str) -> VehicleCondition | None:
    """Metin sıfır/2. el seçimi mi? Değilse None."""
    normalized = intent_service.normalize(text).strip()
    if normalized in _CONDITION_CUES:
        return _CONDITION_CUES[normalized]
    for cue, condition in _CONDITION_CUES.items():
        if cue in ("new", "used", "yeni"):
            continue  # tek kelimelik köklerin cümle içinde aranması yanıltır
        if cue in normalized:
            return condition
    return None


def assume_used_condition(session: VehicleSession) -> VehicleAnalyzeResponse:
    """Sıfır/2. el sorusuna yanıt gelmedi: 2. el varsayılır, soru düşer.

    Eskiden bu metin `/vehicle/clarify`e geçip **422** ("Geçersiz seçim: 'new'
    veya 'used' bekleniyor") ile sohbeti kesiyordu. Varsayım gizlenmiyor —
    kullanıcıya söyleniyor ve tek kelimeyle geri alınabiliyor.

    2. el tarafı seçiliyor çünkü kullanıcı fotoğrafını çektiği bir aracı
    konuşuyor; sıfır araç vitrinde değil, bayide.
    """
    session.condition = VehicleCondition.USED
    session_store.save(session)
    logger.info("vehicle/condition: session=%s 2. el varsayıldı", session.session_id)
    return vehicle_response(session, conversation.build_condition_assumed_message())


def vehicle_anchor(session: VehicleSession) -> float | None:
    """Oturumun o anki çıpası: kullanıcı bir rakam verdiyse o, yoksa bandın ortası."""
    if session.confirmed_price is not None:
        return session.confirmed_price
    if session.price is None:
        return None
    return session.price.anchor_for(effective_condition(session))


def accept_vehicle_range(session: VehicleSession) -> VehicleAnalyzeResponse | None:
    """Kullanıcı "fiyatı da o aralıkta" dedi: bandın ortasını rakam sayarız.

    None dönerse ortada onaylanacak bir bant yok (kategori tahmini ya da çok
    geniş bant) ve fiyat sorusu yerinde kalır — uydurma bir çıpaya "evet"
    dedirtmeyiz.
    """
    if session.price is None:
        return None
    cipa = session.price.anchor_for(effective_condition(session))
    if cipa is None:
        return None

    session.confirmed_price = cipa
    session_store.save(session)

    logger.info(
        "vehicle/price: session=%s fiyat=%.0f (aralık onaylandı)", session.session_id, cipa
    )
    return vehicle_response(
        session, conversation.build_vehicle_range_accepted_message(session.price, cipa)
    )
