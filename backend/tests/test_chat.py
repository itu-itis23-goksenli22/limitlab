"""Sohbet katmanı ve niyet tespiti testleri."""

import io

import pytest
from fastapi.testclient import TestClient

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

    assert not hasattr(session_store, "take_pending_image")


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
