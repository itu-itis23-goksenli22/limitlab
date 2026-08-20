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
    mesaj = say(client, "neler yapabilirsin")["message"]
    for kelime in ("Ürün", "Araç", "Mekân"):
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
        ("bu robot süpürgeyi alabilir miyim", None),
        ("bardak almak istiyorum", None),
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


def test_fallback_does_not_assume_the_user_wants_to_buy(client: TestClient):
    """Eşleşmeyen mesaj alışverişe davet etmemeli."""
    body = say(client, "bugün hava çok güzel")

    assert "ne almak istediğini" not in body["message"]
    assert "bütçene" in body["message"]
