"""/api/v1/vehicle/* endpoint testleri — Kişi 2."""

import io

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import session_store


@pytest.fixture(autouse=True)
def _clean_sessions():
    session_store.clear()
    yield
    session_store.clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _upload(client: TestClient, filename: str = "bmw_3series.jpg", content_type: str = "image/jpeg", data: bytes = b"fake-image-bytes"):
    return client.post(
        "/api/v1/vehicle/analyze",
        files={"image": (filename, io.BytesIO(data), content_type)},
    )


def test_analyze_returns_bmw_for_demo_photo(client: TestClient):
    """İlk task hedefi: fotoğraf seçilince 'BMW 3 Series olarak tahmin edildi'."""
    body = _upload(client).json()

    assert body["analysis"]["brand"] == "BMW"
    assert body["analysis"]["model"] == "3 Series"
    assert "BMW 3 Series olarak tahmin edildi" in body["message"]
    assert body["analysis"]["needsClarification"] is False
    assert body["sessionId"]


def test_analyze_asks_condition_when_model_is_certain(client: TestClient):
    """Model emin olduğunda orchestrator sıfır/2. el tercihini sorar."""
    body = _upload(client).json()

    assert body["needsClarification"] is True
    assert body["clarificationField"] == "condition"
    assert "ikinci el" in body["clarificationQuestion"]


def test_analyze_includes_new_and_used_price_ranges(client: TestClient):
    price = _upload(client).json()["price"]

    assert price["newMin"] < price["newMax"]
    assert price["usedMin"] < price["usedMax"]
    assert price["currency"] == "TRY"
    assert price["source"] == "mock"


def test_analyze_asks_a_question_when_unsure(client: TestClient):
    body = _upload(client, filename="blurry_car.jpg").json()

    assert body["analysis"]["confidence"] == "low"
    assert body["needsClarification"] is True
    assert body["clarificationField"] == "brand"
    assert body["clarificationQuestion"]


def test_analyze_rejects_non_image(client: TestClient):
    resp = client.post(
        "/api/v1/vehicle/analyze",
        files={"image": ("notes.txt", io.BytesIO(b"merhaba"), "text/plain")},
    )
    assert resp.status_code == 415


def test_analyze_rejects_empty_file(client: TestClient):
    assert _upload(client, data=b"").status_code == 400


def test_analyze_rejects_oversized_file(client: TestClient):
    big = b"x" * (11 * 1024 * 1024)
    assert _upload(client, data=big).status_code == 413


def test_clarify_brand_updates_analysis_and_price(client: TestClient):
    session_id = _upload(client, filename="blurry_car.jpg").json()["sessionId"]

    body = client.post(
        "/api/v1/vehicle/clarify",
        json={"sessionId": session_id, "field": "brand", "value": "Renault"},
    ).json()

    assert body["analysis"]["brand"] == "Renault"
    assert body["needsClarification"] is True
    assert body["clarificationField"] == "model"


def test_clarify_model_completes_the_prediction(client: TestClient):
    session_id = _upload(client, filename="bmw_logo_closeup.jpg").json()["sessionId"]

    body = client.post(
        "/api/v1/vehicle/clarify",
        json={"sessionId": session_id, "field": "model", "value": "3 Series"},
    ).json()

    assert body["analysis"]["confidence"] == "high"
    assert body["analysis"]["needsClarification"] is False
    assert body["clarificationField"] == "condition"
    assert body["price"]["newMin"] == 3_450_000


def test_clarify_condition_returns_matching_range(client: TestClient):
    session_id = _upload(client).json()["sessionId"]

    body = client.post(
        "/api/v1/vehicle/clarify",
        json={"sessionId": session_id, "field": "condition", "value": "used"},
    ).json()

    assert "2. el" in body["message"]


def test_clarify_unknown_session_returns_404(client: TestClient):
    resp = client.post(
        "/api/v1/vehicle/clarify",
        json={"sessionId": "yok-boyle-bir-oturum", "field": "brand", "value": "BMW"},
    )
    assert resp.status_code == 404


def test_end_to_end_photo_to_installment(client: TestClient):
    """Uçtan uca: fotoğraf -> fiyat -> 2. el seçimi -> taksit."""
    analyze = _upload(client).json()
    session_id = analyze["sessionId"]

    client.post(
        "/api/v1/vehicle/clarify",
        json={"sessionId": session_id, "field": "condition", "value": "used"},
    )

    price = analyze["price"]
    arac_fiyati = (price["usedMin"] + price["usedMax"]) / 2

    loan = client.post(
        "/api/v1/loan/simulate",
        json={"vehiclePrice": arac_fiyati, "downPayment": 500_000, "termMonths": 36},
    ).json()

    assert loan["loanAmount"] == pytest.approx(arac_fiyati - 500_000)
    assert loan["monthlyPayment"] > 0


# --- Taşıt kredisi alabilirliği ----------------------------------------


def _evaluate(client: TestClient, price: float, down: float):
    return client.post(
        "/api/v1/vehicle/evaluate",
        json={"vehiclePrice": price, "downPayment": down},
    )


def test_affordable_vehicle_offers_a_loan(client: TestClient):
    body = _evaluate(client, 900_000, 500_000).json()["decision"]

    assert body["verdict"] == "affordable"
    assert "vehicle_loan" in [o["type"] for o in body["offers"]]


def test_expensive_vehicle_suggests_a_bigger_down_payment_not_more_debt(client: TestClient):
    """Sorumlu bankacılık: uzun vadeye kaçmak yerine gereken peşinat söylenir."""
    body = _evaluate(client, 2_400_000, 720_000).json()["decision"]
    tipler = [o["type"] for o in body["offers"]]

    assert body["verdict"] == "not_affordable"
    assert tipler == ["higher_down_payment", "lower_price_range"]
    assert "vehicle_loan" not in tipler


def test_suggested_down_payment_actually_makes_it_affordable(client: TestClient):
    """Önerilen peşinat gerçekten uygun sonucu vermeli — tutarsız tavsiye olmasın."""
    fiyat = 2_400_000
    onerilen = next(
        o for o in _evaluate(client, fiyat, 720_000).json()["decision"]["offers"]
        if o["type"] == "higher_down_payment"
    )["amount"]

    tekrar = _evaluate(client, fiyat, onerilen + 1).json()["decision"]
    assert tekrar["verdict"] == "affordable"


def test_vehicle_affordability_ignores_the_card_limit(client: TestClient):
    """Taşıt kredisi hazır limitle sınırlı değil — 400.000 TL kredi 32.000 limitle de uygun."""
    body = _evaluate(client, 900_000, 500_000).json()["decision"]

    assert body["metrics"]["requestedAmount"] == 400_000
    assert body["metrics"]["availableLimit"] == 32_000


def test_down_payment_above_price_is_rejected(client: TestClient):
    assert _evaluate(client, 500_000, 500_000).status_code == 422


# --- Lüks segment kapsamı ----------------------------------------------


def test_luxury_brand_multiplier_prevents_economy_pricing():
    """Modeli bilinmeyen lüks marka, kategori aralığına çarpansız düşerse
    gerçekte olduğundan çok ucuz görünür. Çarpan bunun güvenlik ağı —
    tabloda o model hiç olmasa bile devrede.

    (Tabloya eklenen model listesi ayrıca test_price_table_data'da doğrulanıyor;
    burada kasıtlı olarak yalnızca koddaki mantık test ediliyor, çünkü test
    ortamında üretilmiş JSON tablo devre dışı.)
    """
    from app.models.vehicle import VehicleCategory
    from app.services.price_service import get_price_range

    porsche = get_price_range("Porsche", None, VehicleCategory.SUV)
    renault = get_price_range("Renault", None, VehicleCategory.SUV)

    assert porsche is not None and renault is not None
    assert porsche.newMin > renault.newMin * 4, (
        "Porsche, aynı gövde tipindeki ekonomi markasına yakın fiyatlanmamalı"
    )


def test_price_table_data_covers_the_luxury_segment():
    """Üretilmiş tablo (repoda commit'li veri) lüks segmenti içermeli."""
    import json
    from pathlib import Path as _Path

    yol = _Path(__file__).resolve().parents[2] / "contracts" / "price-data" / "vehicle_prices.json"
    kayitlar = json.loads(yol.read_text(encoding="utf-8"))["entries"]
    markalar = {k["brand"] for k in kayitlar}

    assert {"Porsche", "Ferrari"} <= markalar, "lüks segment tabloda eksik"
    porsche = next(k for k in kayitlar if k["brand"] == "Porsche" and k["model"] == "911")
    assert porsche["newMin"] > 10_000_000


def test_economy_brand_stays_in_its_band():
    """Çarpanlar lüksü yukarı çekerken ekonomi segmentini bozmamalı."""
    from app.services.price_service import get_price_range

    clio = get_price_range("Renault", "Clio")
    assert clio is not None
    assert clio.newMin < 2_000_000


def test_response_carries_the_chosen_condition(client: TestClient):
    """Arayüz kredi simülasyonunu bu alana göre fiyatlıyor.

    Regresyon: tercih zarfta taşınmadığı için "sıfır" seçilse bile 2. el fiyatı
    üzerinden taksit hesaplanıyordu.
    """
    sid = _upload(client).json()["sessionId"]

    body = client.post(
        "/api/v1/vehicle/clarify",
        json={"sessionId": sid, "field": "condition", "value": "new"},
    ).json()

    assert body["condition"] == "new"
    assert body["needsClarification"] is False


# --- Fiyat kaynağı: bilinmeyeni uydurma --------------------------------


def _analysed(client: TestClient, brand: str, model: str, fixture: str = "bmw_3series.jpg") -> str:
    """Aracı clarify ile oturuma yazdırıp sessionId döner.

    Varsayılan fixture sedan kategorisinde, böylece 'model bilinmiyor ama gövde tipi
    biliniyor' durumu test edilebiliyor.
    """
    sid = _upload(client, fixture).json()["sessionId"]
    client.post("/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "brand", "value": brand})
    client.post("/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "model", "value": model})
    return sid


def test_discontinued_model_has_no_new_price(client: TestClient):
    """Murat 131'in sıfırı yok; 'bir sedan' rakamları bu araca yazılmamalı."""
    sid = _analysed(client, "Tofaş", "Murat 131")

    body = client.post(
        "/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "model", "value": "Murat 131"}
    ).json()

    assert body["price"]["basis"] == "model"
    assert body["price"]["newMin"] is None
    assert body["price"]["newMax"] is None
    assert body["price"]["productionEndedYear"] == 2002
    assert body["price"]["usedMax"] < 1_000_000


def test_discontinued_model_is_not_asked_new_or_used(client: TestClient):
    """Tek seçenek varsa 'sıfır mı, 2. el mi?' sorusu anlamsız."""
    sid = _analysed(client, "Tofaş", "Murat 131")

    body = client.post(
        "/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "model", "value": "Murat 131"}
    ).json()

    assert body["clarificationField"] != "condition"
    assert body["condition"] == "used"


def test_brand_mislabel_still_finds_the_model(client: TestClient):
    """Murat 131 bir Fiat 131 lisans üretimi; model 'Fiat' de diyebilir."""
    sid = _analysed(client, "Fiat", "Murat 131")

    body = client.post(
        "/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "model", "value": "Murat 131"}
    ).json()

    assert body["price"]["productionEndedYear"] == 2002


def test_unknown_model_asks_for_the_price_instead_of_inventing_one(client: TestClient):
    """Regresyon: tabloda olmayan araç gövde tipi rakamlarını kendi fiyatı gibi gösteriyordu."""
    sid = _analysed(client, "Chery", "Tiggo 8")

    body = client.post(
        "/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "model", "value": "Tiggo 8"}
    ).json()

    # Aralık hâlâ üretiliyor ama "gövde tipi tahmini" olarak işaretli: arayüz onu
    # bu aracın fiyatı gibi çizmiyor, orchestrator da kullanıcıya soruyor.
    assert body["price"]["basis"] == "category"
    assert body["clarificationField"] == "price"
    assert "fiyat verisi yok" in body["message"]
    # Uydurulmuş rakamlar mesaja sızmamalı.
    assert "1.800.000" not in body["message"]


def test_unknown_category_produces_no_price_at_all(client: TestClient):
    """Gövde tipi de bilinmiyorsa hiçbir sayı üretilmez."""
    sid = _analysed(client, "Chery", "Tiggo 8", fixture="blurry_car.png")

    body = client.post(
        "/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "model", "value": "Tiggo 8"}
    ).json()

    assert body["price"] is None
    assert body["clarificationField"] == "price"


def test_user_supplied_price_drives_the_loan(client: TestClient):
    sid = _analysed(client, "Chery", "Tiggo 8")

    body = client.post(
        "/api/v1/vehicle/clarify",
        json={"sessionId": sid, "field": "price", "value": "1.250.000 TL"},
    ).json()

    assert body["confirmedPrice"] == 1_250_000
    assert body["needsClarification"] is False


def test_known_model_still_shows_both_ranges(client: TestClient):
    """BMW akışı değişmemeli."""
    body = _upload(client).json()

    assert body["price"]["basis"] == "model"
    assert body["price"]["newMin"] is not None
    assert body["clarificationField"] == "condition"
