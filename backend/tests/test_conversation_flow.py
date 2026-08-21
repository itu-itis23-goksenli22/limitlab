"""Sohbetin doğal yanıtlara dayanıklılığı.

Buradaki her test canlı bir sohbet kaydından geliyor (`logs/*.json`). Ortak
kusur şuydu: akış, gelen metni **bekleyen sorunun yanıtı** sayıp o alana zorla
çeviriyordu. Çevrilemeyen her cümle 422 ile sohbeti kesiyor, sorulmadan verilen
bilgi ise atılıyordu. Sohbette geçersiz yanıt diye bir şey yoktur; yalnızca
henüz anlamadığımız yanıt vardır.
"""

import io

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import flow, session_store
from app.services.intent_service import Intent, detect_intent


@pytest.fixture(autouse=True)
def _clean_sessions():
    session_store.clear()
    yield
    session_store.clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _vehicle_session(client: TestClient) -> str:
    """Araç fotoğrafı gönderir ve oturum kimliğini döner."""
    cevap = client.post(
        "/api/v1/chat",
        data={"scenario": "vehicle"},
        files={"image": ("arac.png", io.BytesIO(b"fake"), "image/png")},
    ).json()
    return cevap["sessionId"]


def _say(client: TestClient, session_id: str, message: str):
    return client.post(
        "/api/v1/chat", data={"message": message, "sessionId": session_id}
    )


# --- Çarpan sözcükleri --------------------------------------------------


@pytest.mark.parametrize(
    "yazilan, beklenen",
    [
        ("850 bin TL", 850_000),
        ("yaklaşık 2 milyon", 2_000_000),
        ("1 milyon 850 bin", 1_850_000),
        ("2 milyon 500 bin TL", 2_500_000),
        ("1,5 milyon", 1_500_000),
        ("32 bin", 32_000),
        # Çarpansız yazımlar bozulmadı.
        ("1.850.000", 1_850_000),
        ("4.500,50 lira", 4_500.5),
        ("3 kişi 1500 TL", 1_500),
    ],
)
def test_multiplier_words_are_read_as_amounts(yazilan, beklenen):
    """"2 milyon" 2 TL değildir.

    Çarpan okunmadığında karar motoru araç kredisini **iki liralık** bir tutar
    üzerinden hesaplıyor ve kullanıcıya "rahatlıkla alabilirsin" diyordu.
    """
    assert flow.find_amount(yazilan) == beklenen


def test_a_model_year_is_not_read_as_a_multiplier():
    """"2015 model" bir tutar değil, yıldır — çarpan eklentisi bunu bozmamalı."""
    assert flow.find_amount("2015 model") == 2015
    assert flow.find_year("2015 model") == 2015


# --- Soru, rıza değildir ------------------------------------------------


@pytest.mark.parametrize(
    "soru", ["peki taksit ne olur", "tamam da bu ne kadar", "olur mu", "evet mi?"]
)
def test_a_question_is_not_agreement(soru):
    """Onay kökü bir sorunun içindeyse söz başıdır, yanıt değil."""
    assert detect_intent(soru) is not Intent.AFFIRM


@pytest.mark.parametrize("onay", ["evet", "aynen öyle", "tamam", "doğru", "evet, doğru"])
def test_plain_agreement_still_counts(onay):
    """Soru koruması gerçek onayları elememeli."""
    assert detect_intent(onay) is Intent.AFFIRM


def test_asking_a_question_does_not_confirm_the_price(client: TestClient):
    """Soru soran kullanıcıya kredi kararı üretilmemeli.

    "peki taksit ne olur" cümlesi onay sayıldığı için bekleyen fiyat sorusu
    doğrulanmış kabul ediliyor, ekrana "bu alışverişi rahatlıkla yapabilirsin"
    yazıyordu. Bankacılıkta soruyu rıza saymak yanıtsız kalmaktan kötüdür.
    """
    oturum = client.post(
        "/api/v1/chat",
        data={"scenario": "product"},
        files={"image": ("urun.png", io.BytesIO(b"fake"), "image/png")},
    ).json()
    assert oturum["clarificationField"] == "price"

    cevap = _say(client, oturum["sessionId"], "peki taksit ne olur").json()
    assert cevap["decision"] is None


# --- Sıfır/2. el: tam eşleşme değil, tanıma ----------------------------


@pytest.mark.parametrize(
    "yazilan, beklenen",
    [("2. el", "used"), ("ikinci el olsun", "used"), ("sıfır almak istiyorum", "new")],
)
def test_condition_is_recognised_not_matched_exactly(
    client: TestClient, yazilan, beklenen
):
    """Araya giren tek kelime sohbeti kesmemeli.

    Uç tam eşleşme arıyordu ("2. el", "ikinci el"); "ikinci el olsun" sözlüğe
    takılmayıp **422** ile sohbeti kesiyordu.
    """
    sid = _vehicle_session(client)
    cevap = _say(client, sid, yazilan)

    assert cevap.status_code == 200
    assert session_store.get(sid).condition.value == beklenen


# --- Sorulmadan verilen bilgi atılmaz ----------------------------------


def test_a_price_given_before_it_is_asked_is_kept(client: TestClient):
    """Kullanıcı fiyatı erken yazdıysa bir daha sorulmaz.

    Sıfır/2. el sorusu beklerken yazılan rakam bir seçim değil, gönüllü
    fiyattır. Atıldığında elimizde olan şeyi bir sonraki adımda yeniden
    soruyorduk — asistanı dinlemiyor gösteren şey tam olarak buydu.
    """
    sid = _vehicle_session(client)
    cevap = _say(client, sid, "yaklaşık 2 milyon").json()

    assert session_store.get(sid).confirmed_price == 2_000_000
    assert cevap["clarificationField"] != "price"


def test_a_stray_small_number_is_not_taken_as_the_price(client: TestClient):
    """Ölçü temkinli: "3 kişiyiz" cümlesindeki 3 aracın fiyatı değildir."""
    sid = _vehicle_session(client)
    _say(client, sid, "3 kişiyiz")

    assert session_store.get(sid).confirmed_price is None


# --- Oturum kaybı -------------------------------------------------------


def test_the_photo_is_not_asked_for_twice(client: TestClient):
    """Fotoğrafı alan asistan onu bir daha istememeli.

    Canlı kaydın (logs/limitini-sohbet-20260821-1412.json) baş şikâyeti buydu:
    araç fotoğrafı gönderildikten sonra "Baktığım aracın fiyatı da o aralıkta"
    yazan kullanıcı "aracın fotoğrafını yükleyebilirsin" cevabını alıyordu.
    """
    sid = _vehicle_session(client)
    cevap = _say(client, sid, "Baktığım aracın fiyatı da o aralıkta").json()

    assert "fotoğraf" not in (cevap["message"] or "").lower()
    assert cevap["scenario"] == "vehicle"


def test_a_lost_session_is_admitted_not_papered_over(client: TestClient):
    """Oturumu KAYBEDEN biziz; kullanıcıya fotoğraf istemek gibi görünmemeli.

    Mesajda senaryo geçtiği için ("aracın fiyatı") akış "aracın fotoğrafını
    yükleyebilirsin" diyordu — oysa fotoğraf gönderilmişti. Kullanıcının bir
    sonraki cümlesi "Yükledim ya" oldu.
    """
    cevap = client.post(
        "/api/v1/chat",
        data={"message": "Baktığım aracın fiyatı da o aralıkta", "sessionId": "yok-123"},
    ).json()

    assert "yükleyebilirsin" not in (cevap["message"] or "")
    assert "kaybettim" in (cevap["message"] or "")


# --- Döngüler: aynı soruyu sonsuza dek sormak ---------------------------


def _product_session_with_a_trustworthy_price() -> str:
    """Güvenilir bir emsal aralığı olan ürün oturumu — öneri sunulabilsin diye."""
    from app.models.product import ProductAnalysis, ProductPriceBasis, ProductPriceRange

    session_store.save(
        session_store.ProductSession(
            session_id="p-loop",
            analysis=ProductAnalysis(
                category="sneaker",
                brand="Puma",
                productName="Graviton",
                confidence="high",
                needsClarification=False,
            ),
            price=ProductPriceRange(
                min=2515,
                max=5040,
                basis=ProductPriceBasis.MARKET,
                source="google_shopping",
                sampleSize=40,
            ),
        )
    )
    return "p-loop"


def test_rejecting_a_price_drops_it_instead_of_repeating_it(client: TestClient):
    """"değil" aynı rakamı geri getirmemeli.

    Canlı kayıtta üç kez "değil" yazan kullanıcı üç kez "Puma Graviton yaklaşık
    4.169 TL, doğru mu?" cevabını aldı: ret nezaket mesajına düşüyor, ardından
    zarf aynı öneriyi yeniden kuruyordu.
    """
    sid = _product_session_with_a_trustworthy_price()
    assert _say(client, sid, "değil").json()["estimatedTotal"] is None
    assert session_store.get(sid).suggestion_rejected is True


def test_repeated_rejection_eventually_drops_the_question(client: TestClient):
    """Israrla "değil" diyen kullanıcı soruya kilitlenmemeli."""
    sid = _product_session_with_a_trustworthy_price()
    for _ in range(4):
        cevap = _say(client, sid, "değil").json()

    assert cevap["needsClarification"] is False


def test_a_price_still_lands_after_the_question_was_dropped(client: TestClient):
    """Soruyu düşürmek "artık sormuyorum" demek, "artık duymuyorum" değil."""
    sid = _product_session_with_a_trustworthy_price()
    for _ in range(4):
        _say(client, sid, "değil")

    cevap = _say(client, sid, "2500 lira mal").json()
    assert cevap["decision"] is not None


def test_a_loan_amount_question_does_not_repeat_forever(client: TestClient):
    """Her kredi cümlesinde sayaç sıfırlanınca tutar sorusu hiç düşmüyordu.

    Canlı kayıtta kullanıcı beş tur boyunca "Ne kadarlık bir tutar
    düşünüyorsun?" cevabını aldı; arada iptal bile istedi.
    """
    ilk = client.post("/api/v1/chat", data={"message": "kredi çekmek istiyorum"}).json()
    sid = ilk["sessionId"]

    for _ in range(4):
        cevap = _say(client, sid, "bilmiyorum ki").json()

    assert cevap["clarificationField"] != "loanAmount"


# --- Yetki dışı işlem talepleri ----------------------------------------


@pytest.mark.parametrize(
    "talep", ["krediyi iptal et", "nolur iptal et", "işlemi geri al", "kartımı kapat"]
)
def test_an_operation_request_is_understood_and_redirected(client: TestClient, talep):
    """Talep anlaşıldığı söylenir, yetki olmadığı belirtilir, kanal gösterilir.

    "krediyi iptal et" cümlesi `LOAN_QUESTION`a düşüyordu (içinde "kredi"
    geçiyor) ve iptal isteyen kullanıcıya "ne kadarlık bir tutar düşünüyorsun?"
    diye soruluyordu — canlı kayıtta dört kez üst üste.
    """
    cevap = client.post("/api/v1/chat", data={"message": talep}).json()
    mesaj = cevap["message"]

    assert "anladım" in mesaj  # talebi duyduğunu söylüyor
    assert "yetkim yok" in mesaj  # yapamayacağını söylüyor
    assert "müşteri hizmetleri" in mesaj  # nereye gideceğini söylüyor
    assert "tutar" not in mesaj  # kredi hesabına dönüşmüyor


def test_a_cancel_request_interrupts_a_pending_question(client: TestClient):
    """Bekleyen tutar sorusu iptal talebini yutmamalı."""
    ilk = client.post("/api/v1/chat", data={"message": "kredi çekmek istiyorum"}).json()
    assert ilk["clarificationField"] == "loanAmount"

    cevap = _say(client, ilk["sessionId"], "krediyi iptal et").json()
    assert "yetkim yok" in cevap["message"]


# --- Faiz oranı sorusu --------------------------------------------------


@pytest.mark.parametrize(
    "soru",
    [
        "faiz oranı kaç",
        "az önce kabul ettiğim kredinin faiz oranı kaç",
        "aylık faiz ne kadar",
    ],
)
def test_the_interest_rate_question_is_answered(client: TestClient, soru):
    """Oran yapılandırmada yazılı; sormak için tutar gerekmiyor.

    Soru tutar sorusuna çevrildiği için kullanıcı aynı şeyi üç kez sordu ve üç
    kez "Ne kadarlık bir tutar düşünüyorsun?" cevabını aldı.
    """
    cevap = client.post("/api/v1/chat", data={"message": soru}).json()

    assert "%" in cevap["message"]
    assert cevap["clarificationField"] != "loanAmount"


def test_a_loan_calculation_still_asks_for_the_amount(client: TestClient):
    """Oran cevabı hesap talebini yutmamalı: tutar yoksa yine sorulur."""
    cevap = client.post(
        "/api/v1/chat", data={"message": "kredi çekmek istiyorum"}
    ).json()

    assert cevap["clarificationField"] == "loanAmount"
