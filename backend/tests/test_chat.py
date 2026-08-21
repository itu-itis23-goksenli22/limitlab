"""Sohbet katmanı ve niyet tespiti testleri."""

import io

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.services import session_store
from app.services.intent_service import Intent, detect_intent


@pytest.fixture(autouse=True)
def _clean_sessions():
    session_store.clear()
    yield
    session_store.clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def say(client: TestClient, message: str, session_id: str | None = None):
    data = {"message": message}
    if session_id:
        data["sessionId"] = session_id
    return client.post("/api/v1/chat", data=data).json()


def send_photo(client: TestClient, filename: str, message: str | None = None, session_id: str | None = None):
    data = {}
    if message:
        data["message"] = message
    if session_id:
        data["sessionId"] = session_id
    return client.post(
        "/api/v1/chat",
        data=data,
        files={"image": (filename, io.BytesIO(b"fake"), "image/png")},
    ).json()


# --- Niyet tespiti -----------------------------------------------------


@pytest.mark.parametrize(
    "text,beklenen",
    [
        ("Bu arabayı almayı düşünüyorum", Intent.VEHICLE),
        ("ARAÇ kredisi hakkında", Intent.VEHICLE),
        ("sifir km oto", Intent.VEHICLE),
        ("şu ayakkabıyı beğendim", Intent.PRODUCT),
        ("mağazada gördüğüm çanta", Intent.PRODUCT),
        ("akşam yemeğine çıktık, hesap ne kadar tutar", Intent.RESTAURANT),
        ("limitim ne kadar", Intent.LIMIT_QUESTION),
        ("merhaba", Intent.GREETING),
        ("neler yapabilirsin", Intent.HELP),
    ],
)
def test_intent_detection(text, beklenen):
    assert detect_intent(text) is beklenen


def test_accent_insensitive_matching():
    """Kullanıcı 'araç' da yazabilir 'arac' da."""
    assert detect_intent("arac almak istiyorum") is Intent.VEHICLE


def test_unrelated_text_has_no_intent():
    assert detect_intent("bugün hava çok güzel") is None


def test_empty_text_has_no_intent():
    assert detect_intent("   ") is None


# --- Metin sohbeti -----------------------------------------------------


def test_greeting_is_answered(client: TestClient):
    assert "Merhaba" in say(client, "merhaba")["message"]


def test_limit_question_reports_the_real_numbers(client: TestClient):
    mesaj = say(client, "limitim ne kadar")["message"]
    assert "32.000 TL" in mesaj
    assert "20.500 TL" in mesaj


def test_limit_question_uses_the_selected_persona(client: TestClient):
    """Metin yanıtları da seçili personayla konuşmalı.

    Fotoğraflı akışlar personayı doğru kullanıyordu ama metin yolları
    `get_profile()` argümansız çağırdığı için hep varsayılana düşüyordu:
    "Dar Bütçe" seçili kullanıcıya "Orta Gelir"in 65.000 TL geliri okunuyordu.
    """
    mesaj = client.post(
        "/api/v1/chat", data={"message": "limitim ne kadar", "profileId": "dar"}
    ).json()["message"]

    assert "8.000 TL" in mesaj, "seçili personanın limiti gösterilmeli"
    assert "28.000 TL" in mesaj, "seçili personanın geliri gösterilmeli"
    assert "65.000 TL" not in mesaj, "varsayılan personanın geliri sızmamalı"


def test_financial_stress_quotes_the_selected_persona(client: TestClient):
    """Parasal zorluk yanıtı kullanıcının gelir/giderini okuyor — yanlış
    personanın rakamlarıyla okumak bu mesajı büsbütün yanlış yapardı."""
    mesaj = client.post(
        "/api/v1/chat",
        data={"message": "borçlarıma zor yetişiyorum", "profileId": "dar"},
    ).json()["message"]

    assert "28.000 TL" in mesaj
    assert "65.000 TL" not in mesaj


def test_help_lists_the_three_scenarios(client: TestClient):
    """Üç senaryo da anılmalı; metin madde listesi olmak zorunda değil."""
    mesaj = say(client, "neler yapabilirsin")["message"].casefold()
    for kelime in ("ürün", "araç", "mekân"):
        assert kelime in mesaj


def test_unknown_text_does_not_pretend_to_understand(client: TestClient):
    assert "anlayamadım" in say(client, "bugün hava çok güzel")["message"]


def test_stating_an_intent_sets_the_scenario(client: TestClient):
    assert say(client, "bir araba bakıyorum")["scenario"] == "vehicle"


def test_empty_request_is_rejected(client: TestClient):
    assert client.post("/api/v1/chat", data={}).status_code == 422


# --- Fotoğraf + niyet ---------------------------------------------------


def test_photo_with_intent_in_the_same_message_is_routed(client: TestClient):
    body = send_photo(client, "nike.png", message="şu ayakkabıyı beğendim")

    assert body["scenario"] == "product"
    assert body["productAnalysis"]["brand"] == "Nike"


def test_recognisable_photo_without_text_is_auto_routed(client: TestClient):
    """Kullanıcının istediği davranış: fotoğraftan senaryoyu kendisi anlar."""
    body = send_photo(client, "nike_air_force.png")

    assert body["scenario"] == "product"
    assert body["productAnalysis"]["brand"] == "Nike"


def test_vehicle_photo_without_text_is_auto_routed(client: TestClient):
    body = send_photo(client, "bmw.png")
    assert body["scenario"] == "vehicle"


def test_unrecognisable_photo_still_asks_instead_of_guessing(client: TestClient):
    """Sınıflandırıcı emin değilse ('unknown') uydurmak yerine sorar."""
    body = send_photo(client, "IMG_1234.png")

    assert body["needsClarification"] is True
    assert body["clarificationField"] == "scenario"
    assert [q["label"] for q in body["quickReplies"]] == ["Ürün", "Araç", "Mekân"]


# --- Sahne ön elemesi: sormadan önce fotoğrafa bak ---------------------


@pytest.mark.parametrize(
    "filename,beklenen_senaryo",
    [
        ("bmw_3series.png", "vehicle"),
        ("nike_air_force.png", "product"),
        ("kadikoy_restoran.png", "restaurant"),
        # Bulanık ama yine de araç: senaryo sorusu yok, marka sorusu araç uzmanının işi.
        ("blurry_car.png", "vehicle"),
    ],
)
def test_obvious_photo_is_routed_without_asking(
    client: TestClient, filename: str, beklenen_senaryo: str
):
    """Apaçık bir araba fotoğrafına "bu bir ürün mü, araç mı?" diye sorulmamalı."""
    body = send_photo(client, filename)

    assert body["scenario"] == beklenen_senaryo
    assert body["clarificationField"] != "scenario"


def test_photo_with_two_subjects_asks_which_one(client: TestClient):
    """Asıl soru sorulacak durum: kadrajda hem ayakkabı hem araba var."""
    body = send_photo(client, "ayakkabi_araba_karisik.jpg")

    assert body["needsClarification"] is True
    assert body["clarificationField"] == "scenario"
    # Düğmeler modelin gerçekten gördüğü konular olmalı, jenerik üçlü değil.
    assert [q["label"] for q in body["quickReplies"]] == ["araba", "spor ayakkabı"]
    assert [q["value"] for q in body["quickReplies"]] == ["araç", "ürün"]


def test_question_names_what_it_saw(client: TestClient):
    """Soru "fotoğrafta ne var?" değil, gördüğünü isimlendiren bir soru olmalı."""
    body = send_photo(client, "ayakkabi_araba_karisik.jpg")

    assert "araba" in body["clarificationQuestion"]
    assert "ayakkabı" in body["clarificationQuestion"]
    assert "kaputunda duran spor ayakkabı" in body["message"]


def test_unrecognisable_photo_still_asks(client: TestClient):
    """Hiçbir senaryoya girmiyorsa uydurma yok — sor."""
    body = send_photo(client, "manzara.jpg")

    assert body["needsClarification"] is True
    assert body["clarificationField"] == "scenario"


def test_answering_the_scenario_with_the_photo_resent_analyses_it(client: TestClient):
    """Senaryo sorulduktan sonra istemci fotoğrafı yanıtla birlikte tekrar gönderir.

    Sunucu fotoğrafı saklamaz — durumsuz kalması serverless dağıtımı için gerekli;
    kullanıcı açısından fark yok, dosyayı arayüz elinde tutuyor.
    """
    sid = send_photo(client, "IMG_9999.png")["sessionId"]

    body = send_photo(client, "kadikoy_restoran.png", message="restoran", session_id=sid)

    assert body["scenario"] == "restaurant"
    assert body["restaurantAnalysis"]["venueName"] == "Çiya Sofrası"
    assert body["sessionId"] == sid


def test_server_keeps_no_image_state(client: TestClient):
    """Durumsuzluk sözleşmesi: fotoğraf baytları sunucuda tutulmaz."""
    send_photo(client, "IMG_9999.png")


def test_text_intent_skips_the_triage_call(client: TestClient, monkeypatch):
    """Kullanıcı zaten ne olduğunu yazdıysa ön eleme çağrısı hiç yapılmamalı."""
    from app.services import vlm_client

    cagrildi = False
    orijinal = vlm_client.MockVLMClient.triage

    def izle(self, image_bytes, filename):
        nonlocal cagrildi
        cagrildi = True
        return orijinal(self, image_bytes, filename)

    monkeypatch.setattr(vlm_client.MockVLMClient, "triage", izle)
    send_photo(client, "nike_air_force.png", message="şu ayakkabıyı beğendim")

    assert cagrildi is False


# --- Serbest metinle clarification yanıtlama ---------------------------


def test_free_text_answers_a_pending_question(client: TestClient):
    sid = send_photo(client, "kadikoy_restoran.png", message="restoran")["sessionId"]

    body = say(client, "Bebek", sid)

    assert body["restaurantAnalysis"]["district"] == "Bebek"


def test_free_text_amount_confirms_the_bill_and_triggers_the_decision(client: TestClient):
    sid = send_photo(client, "kadikoy_restoran.png", message="restoran")["sessionId"]
    say(client, "Kadıköy", sid)

    body = say(client, "3500", sid)

    assert body["decision"]["metrics"]["requestedAmount"] == 3_500


def test_free_text_answers_a_product_price_question(client: TestClient):
    sid = send_photo(client, "nike.png", message="ayakkabı")["sessionId"]

    body = say(client, "4500", sid)

    assert body["decision"]["verdict"] == "affordable"


def test_free_text_answers_the_vehicle_condition_question(client: TestClient):
    sid = send_photo(client, "bmw.png", message="araba")["sessionId"]

    body = say(client, "2. el", sid)

    assert body["scenario"] == "vehicle"
    assert body["needsClarification"] is False


def test_turkish_thousand_separator_is_accepted(client: TestClient):
    sid = send_photo(client, "nike.png", message="ayakkabı")["sessionId"]

    body = say(client, "4.500", sid)

    assert body["decision"]["metrics"]["requestedAmount"] == 4_500


def test_venue_word_is_recognised():
    """'Mekân' hızlı yanıt butonunun etiketi; kullanıcı bunu yazarak da söyleyebilmeli."""
    for kelime in ("mekan", "mekân", "bir mekandayım"):
        assert detect_intent(kelime) is Intent.RESTAURANT


# --- Niyet: kelime sınırı ----------------------------------------------


@pytest.mark.parametrize(
    "text,beklenen",
    [
        # "oto" kökü "fotoğraf"ın içinde geçiyordu; ürün fotoğrafı araç sanılıyordu.
        ("fotoğrafı yükledim, bu ayakkabıyı alabilir miyim", Intent.PRODUCT),
        ("fotoğraf yükledim", None),
        ("otomatik olarak yapılır mı", None),
        # "masa" kökü "masaüstü"nün içinde geçiyordu.
        ("masaüstü bilgisayar almak istiyorum", Intent.PRODUCT),
        # "bot" kökü "robot"un, "bar" kökü "bardak"ın içinde geçiyordu.
        ("robotları merak ediyorum", None),
        ("bardak almak istiyorum", None),
        # Ama gerçek bir ürün adı geçiyorsa eşleşmeli: "süpürge" ürün sözlüğünde.
        ("bu robot süpürgeyi alabilir miyim", Intent.PRODUCT),
        # Kelime olarak geçtiğinde eşleşmeye devam etmeli.
        ("sifir km oto", Intent.VEHICLE),
        ("kadıköy'de bar", Intent.RESTAURANT),
        # Banka hesabı restoran hesabı değildir.
        ("hesabımda ne kadar var", Intent.LIMIT_QUESTION),
        ("hesabı ödeyelim", Intent.RESTAURANT),
    ],
)
def test_intent_matches_on_word_boundaries(text: str, beklenen):
    assert detect_intent(text) is beklenen


@pytest.mark.parametrize(
    "text,beklenen",
    [
        # Fiyat tablosunda 40 marka var; niyet listesinde sekizi vardı.
        ("Peugeot 3008 alsam mı", Intent.VEHICLE),
        ("opel corsa bakıyorum", Intent.VEHICLE),
        ("togg almak istiyorum", Intent.VEHICLE),
        ("suv bakıyorum", Intent.VEHICLE),
        # Kullanıcı ürünü kategori adıyla değil kendi adıyla yazıyor.
        ("kulaklık almak istiyorum", Intent.PRODUCT),
        ("ps5 alabilir miyim", Intent.PRODUCT),
        ("iphone 15 alsam mı", Intent.PRODUCT),
        ("çamaşır makinesi almalıyım", Intent.PRODUCT),
        ("mont bakıyorum", Intent.PRODUCT),
        # Mutfak/mekân adları "restoran" kelimesi geçmeden de mekândır.
        ("ocakbaşına gidelim mi", Intent.RESTAURANT),
        ("pizza söyleyeceğim", Intent.RESTAURANT),
        ("brunch yapacağız", Intent.RESTAURANT),
        ("bakiyem ne kadar", Intent.LIMIT_QUESTION),
        ("kimsin sen", Intent.HELP),
        ("naber", Intent.GREETING),
    ],
)
def test_everyday_wording_is_matched(text: str, beklenen):
    """Bunların hepsi eskiden eşleşmeden "tam anlayamadım"a düşüyordu."""
    assert detect_intent(text) is beklenen


@pytest.mark.parametrize(
    "text",
    [
        "montaj yaptırmak istiyorum",  # "mont" -> "montaj" değil
        "konsolosluğa gideceğim",  # "konsol" -> "konsolosluk" değil
        "kahverengi olsun",  # "kahve" -> "kahverengi" değil
    ],
)
def test_new_roots_stay_inside_word_boundaries(text: str):
    """Genişleyen sözlük masum kelimeleri yakalamamalı."""
    assert detect_intent(text) is None


def test_product_photo_with_a_photo_caption_stays_in_the_product_flow(client: TestClient):
    """Regresyon: "fotoğraf" kelimesi sohbeti araç senaryosuna kaçırıyordu."""
    body = send_photo(client, "nike_air_force.png", "fotoğrafı yükledim, bu ayakkabı")

    assert body["scenario"] == "product"
    assert body["productAnalysis"]["brand"] == "Nike"
    assert body["vehicleAnalysis"] is None


# --- Serbest metinde tutar ---------------------------------------------


@pytest.mark.parametrize(
    "yazilan,beklenen",
    [("4500", 4500), ("4.500 TL", 4500), ("yaklaşık 4.500 TL", 4500), ("4.500,50", 4500.5)],
)
def test_amount_is_read_from_free_text(client: TestClient, yazilan: str, beklenen: float):
    """Kullanıcı tutarı çıplak yazmaz; "4.500 TL" 422 dönmemeli."""
    sid = send_photo(client, "nike_air_force.png", "ayakkabı")["sessionId"]

    body = say(client, yazilan, sid)

    assert body["decision"]["metrics"]["requestedAmount"] == beklenen


# --- VLM hatası: 502, 500 değil ----------------------------------------


def test_chat_reports_a_broken_vlm_as_502(monkeypatch):
    """İstemci kurulumu da VLMError atabilir; sohbet ucu bunu 502'ye çevirmeli."""
    from app.services import vlm_client

    monkeypatch.setenv("VLM_PROVIDER", "vllm")
    monkeypatch.setenv("VLM_BASE_URL", "")
    get_settings.cache_clear()
    vlm_client.reset_vlm_client()

    with TestClient(app, raise_server_exceptions=False) as c:
        resp = c.post(
            "/api/v1/chat",
            data={"message": "araba"},
            files={"image": ("bmw.png", io.BytesIO(b"fake"), "image/png")},
        )

    get_settings.cache_clear()
    assert resp.status_code == 502


# --- Alışverişten uzaklaşan mesajlar ------------------------------------


@pytest.mark.parametrize(
    "text,beklenen",
    [
        ("ben bir şey almak istemiyorum", Intent.DECLINE),
        ("araba almak istemiyorum", Intent.DECLINE),
        ("vazgeçtim", Intent.DECLINE),
        ("borçlarıma zor yetişiyorum", Intent.FINANCIAL_STRESS),
        ("maaşım yetmiyor, faturaları ödeyemiyorum", Intent.FINANCIAL_STRESS),
        ("beni almaya zorluyorsun", Intent.PUSHBACK),
        # Şikâyet + sıkıntı bir arada: parasal zorluk öne geçer.
        (
            "niye beni ürün almaya ve tüketmeye zorluyorsun zaten borçlarıma zor yetişiyorum",
            Intent.FINANCIAL_STRESS,
        ),
    ],
)
def test_disengaging_intents_are_detected(text: str, beklenen: Intent):
    assert detect_intent(text) is beklenen


def test_negation_cancels_the_shopping_intent():
    """"ürün almak istemiyorum" cümlesindeki "ürün" senaryoyu başlatmamalı."""
    assert detect_intent("ürün almak istemiyorum") is Intent.DECLINE
    assert detect_intent("restoran önerisi istemiyorum") is Intent.DECLINE


def test_financial_stress_is_never_answered_with_shopping(client: TestClient):
    """Sorumlu bankacılık: borcunu ödemekte zorlanan kullanıcıya ürün önerilmez."""
    body = say(client, "niye beni ürün almaya zorluyorsun zaten borçlarıma zor yetişiyorum")

    assert body["scenario"] is None
    assert body["needsClarification"] is False
    assert "fotoğraf" not in body["message"].casefold()
    # Mevcut tabloyu gösterip borç büyütmeyen seçenek sunmalı.
    assert "20.500 TL" in body["message"]


def test_declining_is_not_answered_with_an_invitation_to_buy(client: TestClient):
    body = say(client, "ben bir şey almak istemiyorum")

    assert "ısrar etmiyorum" in body["message"]
    assert "fotoğraf" not in body["message"].casefold()


def test_pushback_backs_off(client: TestClient):
    body = say(client, "beni almaya zorluyorsun")

    assert body["scenario"] is None
    assert "almak zorunda değilsin" in body["message"]


def test_stress_beats_a_pending_question(client: TestClient):
    """Akış ortasında sıkıntı bildirildiğinde "tutarı sayı yaz" denmemeli."""
    sid = send_photo(client, "nike_air_force.png", "ayakkabı")["sessionId"]

    body = say(client, "açıkçası borçlarıma zor yetişiyorum", sid)

    assert "satmaya çalışmıyorum" in body["message"]


def test_decline_is_not_answered_with_a_photo_request(client: TestClient):
    sid = send_photo(client, "manzara.jpg")["sessionId"]

    body = say(client, "boşver istemiyorum", sid)

    assert "ısrar etmiyorum" in body["message"]
    assert "fotoğraf" not in body["message"].casefold()


# --- Küfür / hakaret ----------------------------------------------------


@pytest.mark.parametrize(
    "text,beklenen",
    [
        ("siktir git", Intent.PROFANITY),
        ("ne biçim uygulama bu aq", Intent.PROFANITY),
        ("salak mısın sen", Intent.PROFANITY),
        ("aptal bot", Intent.PROFANITY),
        ("şerefsiz", Intent.PROFANITY),
        # Küfür alışverişin önünde: "salak" yüzünden araç senaryosu başlamamalı.
        ("bu salak araba tavsiyelerini kes", Intent.PROFANITY),
        # ...ama şikâyetin ve parasal zorluğun arkasında.
        ("beni almaya zorluyorsun salak bot", Intent.PUSHBACK),
        ("borçlarıma zor yetişiyorum amk", Intent.FINANCIAL_STRESS),
        ("istemiyorum lan salak", Intent.DECLINE),
    ],
)
def test_profanity_is_detected(text: str, beklenen: Intent):
    assert detect_intent(text) is beklenen


@pytest.mark.parametrize(
    "text",
    [
        # Küfür kökleri masum kelimelerin içinde geçiyor: "şikâyet" normalize
        # edilince "sikayet" oluyor, "götür" -> "gotur", "ocak" -> "oc" + "ak".
        "şikayet etmek istiyorum",
        "bunu eve götürebilir miyim",
        "ocak ayında araba almak istiyorum",
        "malzeme fiyatları ne durumda",
        "bokser marka bir ayakkabı",
    ],
)
def test_innocent_words_are_not_profanity(text: str):
    assert detect_intent(text) is not Intent.PROFANITY


def test_profanity_gets_a_boundary_not_a_lecture(client: TestClient):
    body = say(client, "siktir git")

    assert body["scenario"] is None
    assert body["needsClarification"] is False
    assert "bu dille ilerlemeyelim" in body["message"]
    # Ne alışverişe davet var ne de ahlak dersi.
    assert "fotoğraf" not in body["message"].casefold()
    assert "lütfen" not in body["message"].casefold()


def test_profanity_beats_a_pending_question(client: TestClient):
    """Akış ortasında küfredene "tutarı sayı olarak yaz" denmemeli."""
    sid = send_photo(client, "nike_air_force.png", "ayakkabı")["sessionId"]

    body = say(client, "amk ne saçma bir şey bu", sid)

    assert "bu dille ilerlemeyelim" in body["message"]


def test_profanity_does_not_end_the_session(client: TestClient):
    """Sınır konur ama sohbet kapanmaz: bekleyen soru yerinde durur."""
    sid = send_photo(client, "nike_air_force.png", "ayakkabı")["sessionId"]
    say(client, "salak", sid)

    body = say(client, "4500", sid)

    assert body["decision"] is not None


# --- Güvenlik, temsilci, kumar -----------------------------------------


@pytest.mark.parametrize(
    "text,beklenen",
    [
        ("kartım çalındı ne yapmalıyım", Intent.SECURITY_CONCERN),
        ("dolandırıldım", Intent.SECURITY_CONCERN),
        ("hesabıma girmişler", Intent.SECURITY_CONCERN),
        ("müşteri temsilcisine bağlan", Intent.AGENT_REQUEST),
        ("insanla görüşmek istiyorum", Intent.AGENT_REQUEST),
        ("iddaa için limit lazım", Intent.GAMBLING),
        ("bahis oynayacağım", Intent.GAMBLING),
        # Güvenlik ve temsilci talebi sıkıntının da önünde.
        ("borçlarıma zor yetişiyorum, kartım çalındı", Intent.SECURITY_CONCERN),
        ("borçlarıma zor yetişiyorum, biriyle görüşebilir miyim", Intent.AGENT_REQUEST),
        # ...kumar ise arkasında: doğru yanıt ret değil, bütçeye bakmak.
        ("iddaa borçlarım yüzünden zor durumdayım", Intent.FINANCIAL_STRESS),
    ],
)
def test_high_severity_intents_are_detected(text: str, beklenen: Intent):
    assert detect_intent(text) is beklenen


def test_security_concern_routes_out_of_the_chat(client: TestClient):
    """Kartı çalınan kullanıcıyla harcama planlaması konuşulmaz."""
    body = say(client, "kartım çalındı")

    assert body["scenario"] is None
    assert "güvenlik" in body["message"].casefold()
    assert "işlem itirazı" in body["message"]
    # Prototip gerçek işlem yapamaz; yapabiliyormuş gibi davranmamalı.
    assert "bir işlem başlatmaz" in body["message"]


def test_security_concern_beats_a_pending_question(client: TestClient):
    """Restoran akışında "kartım çalındı" semt adı olarak kaydedilemez."""
    sid = send_photo(client, "kadikoy_restoran.png", message="restoran")["sessionId"]

    body = say(client, "kartım çalındı", sid)

    assert "güvenlik" in body["message"].casefold()
    assert (body.get("restaurantAnalysis") or {}).get("district") != "kartım çalındı"


def test_security_concern_wins_even_with_a_photo(client: TestClient):
    """Dolandırıcılık bildiren kullanıcının ekran görüntüsü ürün sanılamaz."""
    body = send_photo(client, "nike_air_force.png", message="dolandırıldım, bu ekran görüntüsü")

    assert body["scenario"] is None
    assert body["productAnalysis"] is None
    assert "güvenlik" in body["message"].casefold()


def test_a_pending_price_answer_with_a_term_is_still_an_answer(client: TestClient):
    """"4.500 TL, 12 ay vade olsun" kredi sorusu değil, fiyat yanıtıdır."""
    sid = send_photo(client, "nike.png", message="ayakkabı")["sessionId"]

    body = say(client, "4500 TL, 12 ay vade olsun", sid)

    assert body["decision"]["metrics"]["requestedAmount"] == 4_500


def test_gambling_is_not_financed(client: TestClient):
    body = say(client, "iddaa için limit lazım")

    assert body["scenario"] is None
    assert "yapmıyorum" in body["message"]
    assert "YEDAM" in body["message"]


def test_agent_request_is_answered_honestly(client: TestClient):
    body = say(client, "müşteri temsilcisine bağlan")

    assert "bağlayamıyorum" in body["message"]


# --- Kredi sorusu, borç talebi, gizlilik, dürtü -------------------------


def test_loan_question_runs_the_decision_engine(client: TestClient):
    """Fotoğrafsız kredi sorusu da eşiklerden geçer — "çekebilirsin" denmez."""
    body = say(client, "50000 TL kredi çekersem aylık ne öderim")

    assert "50.000 TL" in body["message"]
    # Karar motorunun gerekçeleri: taksit/gelir oranı ve limit tablosu.
    assert "taksit" in body["message"]


def test_loan_question_without_an_amount_asks_for_one(client: TestClient):
    body = say(client, "kredi çekmek istiyorum")

    assert "ne kadarlık" in body["message"]


def test_a_term_is_not_mistaken_for_a_loan_amount(client: TestClient):
    """"36 ay vade" cümlesindeki 36, 36 TL'lik kredi değildir."""
    body = say(client, "36 ay vade ile ne öderim")

    assert "ne kadarlık" in body["message"]


def test_debt_help_does_not_promise_an_application(client: TestClient):
    body = say(client, "borçlarımı birleştirmek istiyorum")

    assert "6.500 TL" in body["message"]
    assert "başlatamam" in body["message"]


def test_privacy_answer_follows_the_configured_provider(client: TestClient):
    """Testlerde sağlayıcı `mock`: fotoğraf hiçbir yere gitmiyor."""
    body = say(client, "fotoğraflarım nereye gidiyor")

    assert "hiçbir yere gitmiyor" in body["message"]
    assert "saklanmıyor" in body["message"]


def test_impulse_suggests_waiting_instead_of_selling(client: TestClient):
    body = say(client, "canım çekti dayanamıyorum")

    assert "24 saat" in body["message"]


def test_a_named_subject_still_wins_over_the_impulse_signal(client: TestClient):
    """Dürtü sinyali ürün akışını kesmemeli — senaryo A "must"."""
    assert detect_intent("bu ayakkabıyı çok istiyorum") is Intent.PRODUCT


# --- Nezaket ve onay ----------------------------------------------------


def test_thanks_and_farewell_are_answered_without_an_upsell(client: TestClient):
    tesekkur = say(client, "teşekkürler")
    veda = say(client, "görüşürüz")

    assert "Rica ederim" in tesekkur["message"]
    assert "fotoğraf" not in veda["message"].casefold()
    assert "Görüşürüz" in veda["message"]


def test_yes_confirms_the_suggested_product_price(client: TestClient):
    """"yaklaşık 4.600 TL, doğru mu?" sorusuna "evet" bir yanıttır.

    Eskiden "evet" tutar olarak ayrıştırılmaya çalışılıp 422 dönüyordu.
    """
    ilk = send_photo(client, "nike_air_force.png", "ayakkabı")
    onerilen = ilk["estimatedTotal"]

    body = say(client, "evet", ilk["sessionId"])

    assert onerilen is not None
    assert body["decision"]["metrics"]["requestedAmount"] == onerilen


def test_yes_confirms_the_suggested_district(client: TestClient):
    """"Kadıköy'desin gibi görünüyor" sorusuna "evet" semti onaylar.

    Eskiden semt alanına "evet" yazılıyordu.
    """
    sid = send_photo(client, "kadikoy_restoran.png", message="restoran")["sessionId"]

    body = say(client, "evet", sid)

    assert body["restaurantAnalysis"]["district"] != "evet"


def test_no_repeats_the_question_instead_of_answering_it(client: TestClient):
    sid = send_photo(client, "nike_air_force.png", "ayakkabı")["sessionId"]

    body = say(client, "hayır", sid)

    assert body["decision"] is None
    assert body["needsClarification"] is True
    assert "düzeltelim" in body["message"]


def test_thanks_mid_flow_keeps_the_pending_question(client: TestClient):
    """Nezaket cümlesi tutar sanılmamalı, ama soruyu da düşürmemeli."""
    sid = send_photo(client, "nike_air_force.png", "ayakkabı")["sessionId"]

    body = say(client, "teşekkürler", sid)

    assert "Rica ederim" in body["message"]
    assert body["needsClarification"] is True
    assert body["clarificationQuestion"] is not None
    # Akış bozulmadı: tutar hâlâ verilebiliyor.
    assert say(client, "4500", sid)["decision"]["verdict"] == "affordable"


def test_yes_without_a_suggestion_asks_again(client: TestClient):
    """Araç fiyatı sorusunda öneri yok; "evet" tutara dönüştürülemez."""
    sid = send_photo(client, "blurry_car.png", message="araba")["sessionId"]

    body = say(client, "evet", sid)

    assert body["needsClarification"] is True


def test_fallback_does_not_assume_the_user_wants_to_buy(client: TestClient):
    """Eşleşmeyen mesaj alışverişe davet etmemeli."""
    body = say(client, "bugün hava çok güzel")

    assert "ne almak istediğini" not in body["message"]
    assert "bütçene" in body["message"]


# --- Ad sorusunun yanıtı ------------------------------------------------


def test_a_price_complaint_is_not_recorded_as_the_brand(client: TestClient):
    """Canlı kayıttan gelen hata: "400e ayakkabı kaldı be" marka olmuştu.

    Ürün adı "400e ayakkabı kaldı be Geleneksel Deri Yemeni" hâline geliyor,
    metin üretici GERÇEKLER'i değiştiremediği için de aynen geri okunuyordu.
    """
    sid = send_photo(client, "generic_shoe_nologo.png", "ayakkabı")["sessionId"]

    body = say(client, "400e ayakkabı kaldı be", sid)

    assert body["productAnalysis"]["brand"] is None
    assert "400e ayakkabı kaldı be" not in body["message"]
    assert body["needsClarification"] is True
    assert body["clarificationField"] == "brand"


def test_a_real_brand_answer_is_still_recorded(client: TestClient):
    sid = send_photo(client, "generic_shoe_nologo.png", "ayakkabı")["sessionId"]

    body = say(client, "Puma", sid)

    assert body["productAnalysis"]["brand"] == "Puma"
    assert body["clarificationField"] == "price"


def test_a_model_name_with_digits_is_not_mistaken_for_a_price(client: TestClient):
    """"Air Force 1" bir addır; eleme yalnız tutar gibi okunan sayıya bakar."""
    sid = send_photo(client, "generic_shoe_nologo.png", "ayakkabı")["sessionId"]

    body = say(client, "Nike Air Force 1", sid)

    assert body["productAnalysis"]["brand"] == "Nike Air Force 1"


def test_not_knowing_the_brand_moves_on_instead_of_recording_it(client: TestClient):
    sid = send_photo(client, "generic_shoe_nologo.png", "ayakkabı")["sessionId"]

    body = say(client, "bilmiyorum", sid)

    assert body["productAnalysis"]["brand"] is None
    assert body["clarificationField"] == "price"  # akış tıkanmadı
    assert body["productAnalysis"]["confidence"] == "low"  # yeni bir şey öğrenmedik


def test_a_second_non_name_answer_drops_the_question(client: TestClient):
    """Aynı cümlede ısrar eden kullanıcı soruya kilitlenmemeli."""
    sid = send_photo(client, "generic_shoe_nologo.png", "ayakkabı")["sessionId"]

    say(client, "çok pahalı ya", sid)
    body = say(client, "çok pahalı ya", sid)

    assert body["productAnalysis"]["brand"] is None
    assert body["clarificationField"] == "price"
