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


def test_old_domestic_classic_is_not_priced_like_a_modern_car():
    """Tofaş Murat 131 gibi üretimi durmuş eski yerli klasikler, tabloda/gerçek
    veride hiç yer almadığı için kategori aralığına çarpansız (1.0) düşüyordu —
    bu da onu modern sıfır bir sedan/hatchback fiyatına getiriyordu (canlıda
    yakalanan hata: 120.000-450.000 TL yerine milyonlarca TL gösteriyordu)."""
    from app.models.vehicle import VehicleCategory
    from app.services.price_service import get_price_range

    tofas = get_price_range("Tofaş", "131", VehicleCategory.HATCHBACK)
    renault = get_price_range("Renault", None, VehicleCategory.HATCHBACK)

    assert tofas is not None and renault is not None
    assert tofas.usedMax < renault.usedMax, (
        "eski/üretimi durmuş yerli klasik, güncel üretimdeki ekonomi markasından ucuz olmalı"
    )


def test_price_table_data_covers_discontinued_domestic_models():
    """Üretimi durmuş yerli modeller gerçek ilan verisinden gelmeli.

    Bunlar eskiden tabloya HİÇ girmiyordu: üretici script'i (a) 2000 yıl alt
    sınırı uyguluyor (Tofaş 1980-2003), (b) 'sıfır' havuzunu zorunlu tutuyordu
    — oysa kaynak İKİNCİ EL ilan seti; sıfırı olmayan model elenmiş oluyordu.
    """
    import json
    from pathlib import Path as _Path

    yol = _Path(__file__).resolve().parents[2] / "contracts" / "price-data" / "vehicle_prices.json"
    veri = json.loads(yol.read_text(encoding="utf-8"))
    kayitlar = {(k["brand"], k["model"]): k for k in veri["entries"]}

    dogan = kayitlar.get(("Tofaş", "Doğan"))
    assert dogan is not None, "üretimi durmuş yerli model tabloda eksik"
    assert dogan["source"] == "gercek_ilan"
    assert dogan["newMin"] is None, "üretimi durmuş araçta sıfır fiyatı olmamalı"
    assert dogan["usedMax"] < 1_000_000, "yerli klasik modern araç fiyatına çıkmamalı"


def test_unknown_model_falls_back_to_real_brand_distribution():
    """Model tabloda yoksa markanın gerçek ilan dağılımı kullanılır.

    VLM 'Murat 131' der ama ilan seti 'Doğan/Şahin/Kartal' tutar. Eskiden bu
    durumda kategori aralığı × elle ayarlanmış çarpana düşülüyordu; artık
    markanın kendi verisi devrede.
    """
    import json
    from pathlib import Path as _Path

    yol = _Path(__file__).resolve().parents[2] / "contracts" / "price-data" / "vehicle_prices.json"
    veri = json.loads(yol.read_text(encoding="utf-8"))
    markalar = {b["brand"]: b for b in veri.get("brands", [])}

    assert "Tofaş" in markalar, "marka düzeyi yedek aralık üretilmemiş"
    tofas = markalar["Tofaş"]
    assert tofas["usedMin"] < tofas["usedMax"] < 1_000_000
    assert tofas["sampleSize"] >= 100, "marka aralığı yeterli örnekleme dayanmalı"


def test_brand_fallback_logic_runs_against_the_real_table(monkeypatch):
    """Yukarıdaki iki test VERİYİ doğruluyor; bu test MANTIĞI çalıştırıyor.

    Test paketi normalde üretilmiş JSON tabloyu kapatır (conftest), bu yüzden
    yedek yol hiç koşulmuyordu. Burada bilinçli olarak açıp gerçek tabloyla
    uçtan uca doğruluyoruz.
    """
    from app.config import get_settings
    from app.models.vehicle import VehicleCategory
    from app.services import price_service

    monkeypatch.setenv("VEHICLE_PRICE_TABLE_PATH", "contracts/price-data/vehicle_prices.json")
    get_settings.cache_clear()
    price_service.reset_price_table()
    try:
        # Tabloda olmayan model -> markanın gerçek dağılımına düşer
        murat = price_service.get_price_range("Tofaş", "Murat 131", VehicleCategory.SEDAN)
        assert murat is not None
        assert murat.usedMax < 1_000_000, "marka yedeği devreye girmemiş"

        # Tabloda olan model -> daha dar, modele özel aralık
        sahin = price_service.get_price_range("Tofaş", "Şahin", VehicleCategory.SEDAN)
        assert sahin is not None
        assert sahin.usedMax - sahin.usedMin < murat.usedMax - murat.usedMin, (
            "modele özel aralık, marka geneli aralıktan dar olmalı"
        )

        # Marka da tanınmıyorsa kategori varsayılanı korunur
        bilinmeyen = price_service.get_price_range("Zzz", "Yyy", VehicleCategory.SEDAN)
        assert bilinmeyen is not None and bilinmeyen.newMin is not None
    finally:
        get_settings.cache_clear()
        price_service.reset_price_table()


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
