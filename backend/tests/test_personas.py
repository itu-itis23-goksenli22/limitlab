"""Persona testleri — aynı tutar, farklı kararlar.

Demo hedefi: tek fotoğrafla karar motorunun bütün sonuçlarını gösterebilmek.
Personalar contracts/decision-rules.json içinde tanımlı.
"""

import io

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import session_store


@pytest.fixture(autouse=True)
def _clean():
    session_store.clear()
    yield
    session_store.clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _decide(client: TestClient, profile_id: str, price: float) -> dict:
    """Fotoğraf + persona ile oturum açıp fiyat doğrular, kararı döner."""
    sid = client.post(
        "/api/v1/chat",
        data={"message": "ayakkabı", "profileId": profile_id},
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]

    return client.post(
        "/api/v1/product/confirm-price", json={"sessionId": sid, "price": price}
    ).json()["decision"]


def test_profiles_endpoint_lists_personas_in_budget_order(client: TestClient):
    """Seçici dar bütçeden geniş bütçeye doğru sıralı olmalı."""
    body = client.get("/api/v1/user/profiles").json()

    assert [p["profileId"] for p in body] == [
        "dar", "emekli", "yeni_mezun", "orta", "borclu", "serbest", "genis",
    ]


def test_every_persona_explains_what_it_demonstrates(client: TestClient):
    """Sunumda seçiciyi açıklayabilmek için her personanın notu olmalı."""
    for p in client.get("/api/v1/user/profiles").json():
        assert p["note"], p["profileId"]


def test_profile_endpoint_honours_the_selection(client: TestClient):
    body = client.get("/api/v1/user/profile", params={"profileId": "dar"}).json()
    assert body["availableLimit"] == 8_000


def test_unknown_profile_falls_back_to_default(client: TestClient):
    body = client.get("/api/v1/user/profile", params={"profileId": "yok"}).json()
    assert body["profileId"] == "orta"


def test_same_price_three_verdicts(client: TestClient):
    """100.000 TL'lik ürün üç farklı yolu gösterir: dar bütçede dürüst ret,
    orta bütçede ihtiyaç kredisi (limit + artırım kapasitesini aşıyor ama
    bütçe ihtiyaç kredisini kaldırıyor), geniş bütçede doğrudan hazır limit.

    Not: ihtiyaç kredisi basamağı eklenmeden önce bu senaryo 40.000 TL ile
    çalışıyordu ve orta profil 'needs_limit_increase' veriyordu; artık o basamak
    araya girdiği için aynı tutar orta profilde 'affordable' oluyor. Saf
    'needs_limit_increase' senaryosu ayrı testte (bkz. aşağı) korunuyor.
    """
    assert _decide(client, "dar", 100_000)["verdict"] == "not_affordable"
    session_store.clear()

    orta = _decide(client, "orta", 100_000)
    assert orta["verdict"] == "affordable"
    assert any(o["type"] == "personal_loan" for o in orta["offers"])
    session_store.clear()

    genis = _decide(client, "genis", 100_000)
    assert genis["verdict"] == "affordable"
    assert any(o["type"] == "ready_limit" for o in genis["offers"])


def test_middle_persona_needs_limit_increase_below_the_personal_loan_rung(
    client: TestClient,
):
    """40.000 TL: limit + artırım kapasitesini (57.000) aşmadığı için ihtiyaç
    kredisi basamağına hiç düşmeden limit artırımı önerilir."""
    body = _decide(client, "orta", 40_000)
    assert body["verdict"] == "needs_limit_increase"
    assert any(o["type"] == "limit_increase" for o in body["offers"])


def test_watch_is_a_limit_increase_for_the_wealthy_persona(client: TestClient):
    """350k saat: geniş bütçede bile hazır limit yetmez ama kapasite (400k) yeter."""
    decision = _decide(client, "genis", 350_000)
    assert decision["verdict"] == "needs_limit_increase"


def test_persona_survives_the_session(client: TestClient):
    """Persona oturumla taşınır: karar, ilk mesajdaki seçimle verilir."""
    sid = client.post(
        "/api/v1/chat",
        data={"message": "ayakkabı", "profileId": "dar"},
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]

    assert session_store.get(sid).profile_id == "dar"


def test_profile_cannot_change_mid_session(client: TestClient):
    """Oturum açıldıktan sonra persona değişmez.

    Değişebildiğinde aynı sohbetin ilk turları bir kişiye, sonrakiler başkasına
    ait oluyordu: "limitin 8.000 TL" dedikten iki mesaj sonra 250.000 TL
    üzerinden taksit hesaplanıyordu.
    """
    sid = client.post(
        "/api/v1/chat",
        data={"message": "ayakkabı", "profileId": "dar"},
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]

    client.post("/api/v1/chat", data={"message": "peki", "sessionId": sid, "profileId": "genis"})

    assert session_store.get(sid).profile_id == "dar"

    # Karar da eski personayla verilmeli; oturumdaki profil tek doğru kaynak.
    karar = client.post(
        "/api/v1/product/confirm-price", json={"sessionId": sid, "price": 20_000}
    ).json()["decision"]
    assert karar["metrics"]["availableLimit"] == 8_000


def test_ignored_profile_change_is_visible_in_the_trace(client: TestClient):
    """Sessizce yok saymak hata ayıklamayı zorlaştırır; iz kaydına düşer."""
    sid = client.post(
        "/api/v1/chat",
        data={"message": "ayakkabı", "profileId": "dar"},
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]

    iz = client.post(
        "/api/v1/chat", data={"message": "peki", "sessionId": sid, "profileId": "genis"}
    ).json()["trace"]

    assert "Persona değişikliği yok sayıldı" in [a["label"] for a in iz["steps"]]


def test_vehicle_evaluate_accepts_a_profile(client: TestClient):
    dar = client.post(
        "/api/v1/vehicle/evaluate",
        json={"vehiclePrice": 900_000, "downPayment": 500_000, "profileId": "dar"},
    ).json()["decision"]
    genis = client.post(
        "/api/v1/vehicle/evaluate",
        json={"vehiclePrice": 900_000, "downPayment": 500_000, "profileId": "genis"},
    ).json()["decision"]

    assert dar["verdict"] == "not_affordable"
    assert genis["verdict"] == "affordable"


def test_profiles_are_internally_consistent():
    from app.services.user_profile import PROFILES

    for pid, p in PROFILES.items():
        assert p.disposable_income > 0, pid
        assert p.available_limit <= p.total_limit, pid
        assert p.monthly_income > 0, pid
        assert p.profile_id == pid, pid


# --- Reddin gerekçesi hangi eşiğin bağladığını söylemeli ----------------


def test_low_income_refusal_blames_the_instalment_not_the_debt(client: TestClient):
    """Emeklinin mevcut borcu yok; ret "borç yükün" diye açıklanamaz."""
    decision = _decide(client, "emekli", 350_000)

    gerekceler = " ".join(decision["reasons"])
    assert decision["verdict"] == "not_affordable"
    assert "tek başına" in gerekceler
    assert "borç yük" not in gerekceler


def test_indebted_persona_refusal_names_the_debt_load(client: TestClient):
    """Geliri iyi ama borcu çok: kısıt DTI eşiği, taksitin kendisi değil."""
    decision = _decide(client, "borclu", 350_000)

    gerekceler = " ".join(decision["reasons"])
    assert decision["verdict"] == "not_affordable"
    assert "borç yük" in gerekceler
    assert "22.000 TL" in gerekceler


def test_indebted_persona_can_still_borrow_a_smaller_amount(client: TestClient):
    """Borç yükü her şeyi kapatmıyor — eşiğin altındaki tutar geçer."""
    assert _decide(client, "borclu", 120_000)["verdict"] == "affordable"


def test_new_graduate_is_limited_by_the_card_not_the_budget(client: TestClient):
    """Yeni mezunun bütçesi rahat, limiti küçük: kısıt limit tarafında."""
    decision = _decide(client, "yeni_mezun", 25_000)

    assert decision["verdict"] == "affordable"
    assert any(o["type"] in ("limit_increase", "personal_loan") for o in decision["offers"])


# --- Personanın adı: asistan müşteriye adıyla seslenir ------------------
#
# Persona adları demoyu somutlaştırmak için var: "Dar Bütçe (Öğrenci)"
# bir tabloydu, "Elif Demir · Üniversite öğrencisi" bir müşteri. Asistanın
# adı KULLANMASI da bu işin yarısı — bu yüzden metin yollarında sınanıyor.


def test_every_persona_has_a_name_and_a_specialisation(client: TestClient):
    for p in client.get("/api/v1/user/profiles").json():
        assert p["firstName"], p["profileId"]
        assert p["segment"], p["profileId"]
        # displayName artık adı soyadı: hitap adı onun ilk parçası olmalı.
        assert p["displayName"].split()[0] == p["firstName"], p["profileId"]


def test_personas_are_distinguishable_by_name(client: TestClient):
    """Aynı ad iki personada olursa sunumda kimin konuştuğu anlaşılmaz."""
    body = client.get("/api/v1/user/profiles").json()

    assert len({p["firstName"] for p in body}) == len(body)
    assert len({p["segment"] for p in body}) == len(body)


def test_greeting_calls_the_customer_by_name(client: TestClient):
    mesaj = client.post(
        "/api/v1/chat", data={"message": "merhaba", "profileId": "emekli"}
    ).json()["message"]

    assert "Mehmet" in mesaj


def test_limit_summary_calls_the_customer_by_name(client: TestClient):
    mesaj = client.post(
        "/api/v1/chat", data={"message": "limitim ne kadar", "profileId": "dar"}
    ).json()["message"]

    assert mesaj.startswith("Elif,")


def test_decision_calls_the_customer_by_name(client: TestClient):
    """Kararın ilk cümlesi — sohbetin en kişisel anı — adla açılır."""
    decision = _decide(client, "genis", 4_500)
    assert decision["verdict"] == "affordable"

    session_store.clear()
    sid = client.post(
        "/api/v1/chat",
        data={"message": "ayakkabı", "profileId": "genis"},
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]
    mesaj = client.post(
        "/api/v1/product/confirm-price", json={"sessionId": sid, "price": 4_500}
    ).json()["message"]

    assert mesaj.startswith("Ayla,")
    # Karar kartındaki başlık ham kalmalı: ad yalnızca sohbet cümlesine girer.
    assert not decision["headline"].startswith("Ayla")


def test_the_name_belongs_to_the_selected_persona(client: TestClient):
    """Yanlış personanın adıyla seslenmek, yanlış limiti okumak kadar kötü."""
    mesaj = client.post(
        "/api/v1/chat", data={"message": "teşekkürler", "profileId": "serbest"}
    ).json()["message"]

    assert "Deniz" in mesaj
    assert "Zeynep" not in mesaj


def test_offer_acceptance_calls_the_customer_by_name(client: TestClient):
    sid = client.post(
        "/api/v1/chat",
        data={"message": "ayakkabı", "profileId": "yeni_mezun"},
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]
    client.post("/api/v1/product/confirm-price", json={"sessionId": sid, "price": 4_500})

    body = client.post(
        "/api/v1/offer",
        json={"sessionId": sid, "offerType": "ready_limit", "action": "accept"},
    ).json()

    assert body["message"].startswith("Can,")


def test_the_model_is_told_the_name_instead_of_guessing_one():
    """Sağlayıcı `vllm`/`gemini` olduğunda ad brief'e konur.

    Kalıp metinlerde ad zaten var; modele ayrıca söylenmezse yeniden yazarken
    düşürebilir ya da kendi kafasından bir ad uydurabilir.
    """
    from app.services.composer import SYSTEM_PROMPT, Brief, _build_user_prompt

    istem = _build_user_prompt(Brief(facts="Limitin 8.000 TL.", user_name="Elif"))

    assert "MÜŞTERİ ADI:\nElif" in istem
    assert "MÜŞTERİ ADI" in SYSTEM_PROMPT
    # Adı olmayan turda uydurulmasın diye kural açıkça yazılı.
    assert "UYDURMA" in SYSTEM_PROMPT


def test_address_lowercases_the_turkish_way():
    """"İ" ve "I" Python'un lower()'ında yanlış küçülüyor."""
    from app.services.conversation import address

    assert address("Elif", "Bu alışverişi yapabilirsin.") == "Elif, bu alışverişi yapabilirsin."
    assert address("Elif", "İstersen bakalım.") == "Elif, istersen bakalım."
    assert address("Elif", "Irak'a gider.") == "Elif, ırak'a gider."
    assert address(None, "Bu alışverişi yapabilirsin.") == "Bu alışverişi yapabilirsin."


def test_the_name_follows_the_session_not_a_late_switch(client: TestClient):
    """Persona oturum açılırken sabitlenir (bkz. routers/chat.py `_chat`).

    Metin yanıtı sonradan gelen profileId'yi dinlerse aynı sohbette karar bir
    müşteriye, hitap ve rakamlar başkasına ait olur.
    """
    sid = client.post(
        "/api/v1/chat",
        data={"message": "ayakkabı", "profileId": "dar"},
        files={"image": ("nike.png", io.BytesIO(b"fake"), "image/png")},
    ).json()["sessionId"]
    # Bekleyen fiyat sorusu kapanmadan yazılan her metin o sorunun yanıtı sayılır.
    client.post("/api/v1/product/confirm-price", json={"sessionId": sid, "price": 4_500})

    mesaj = client.post(
        "/api/v1/chat",
        data={"message": "limitim ne kadar", "sessionId": sid, "profileId": "genis"},
    ).json()["message"]

    assert mesaj.startswith("Elif,")
    assert "8.000 TL" in mesaj
    assert "250.000 TL" not in mesaj
