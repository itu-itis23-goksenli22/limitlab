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


def test_analyze_asks_the_model_year_first(client: TestClient):
    """Model emin olsa bile ilk soru model yılı.

    Fiyatı en çok belirleyen girdi bu ve VLM her fotoğraftan çıkaramıyor.
    Sırada önce olmasının sebebi yanıtın fiyat aralığını yeniden çözmesi.
    """
    body = _upload(client).json()

    assert body["needsClarification"] is True
    assert body["clarificationField"] == "year"
    assert "kaç model" in body["clarificationQuestion"]


def test_condition_is_asked_after_the_model_year(client: TestClient):
    """Yıl yanıtlanınca sıfır/2. el tercihi sorulur — sıra bozulmamalı."""
    sid = _upload(client).json()["sessionId"]

    body = client.post(
        "/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "year", "value": "2019"}
    ).json()

    assert body["analysis"]["modelYear"] == 2019
    assert body["clarificationField"] == "condition"
    assert "ikinci el" in body["clarificationQuestion"]


def test_unknown_model_year_does_not_block_the_flow(client: TestClient):
    """"Bilmiyorum" akışı tıkamaz ve aynı soru tekrar sorulmaz."""
    sid = _upload(client).json()["sessionId"]

    body = client.post(
        "/api/v1/vehicle/clarify",
        json={"sessionId": sid, "field": "year", "value": "bilmiyorum"},
    ).json()

    assert body["analysis"]["modelYear"] is None
    assert body["clarificationField"] != "year"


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
    assert body["clarificationField"] == "year"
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


@pytest.fixture
def gercek_tablo(monkeypatch):
    """Üretilmiş JSON tabloyu bu test süresince açar.

    conftest tabloyu kapatıyor (koddaki çekirdekle koşmak sayıları sabit
    tutuyor), bu yüzden tablo okuma/eşleştirme mantığı testlerde hiç
    koşmuyordu — canlıda kaçan hatalar tam olarak orada yaşıyor.
    """
    from app.config import get_settings
    from app.services import price_service

    monkeypatch.setenv("VEHICLE_PRICE_TABLE_PATH", "contracts/price-data/vehicle_prices.json")
    get_settings.cache_clear()
    price_service.reset_price_table()
    yield price_service
    get_settings.cache_clear()
    price_service.reset_price_table()


def test_vlm_naming_reaches_the_listing_row(gercek_tablo):
    """VLM'in yazımıyla ilan setinin yazımı aynı satıra düşmeli.

    Canlıda yakalanan hata: Mercedes-Benz B-Class fotoğrafı "bu model için
    elimde fiyat verisi yok" alıyor, kullanıcıya gövde tipi bandı (800.000 –
    2.240.000 TL) soruluyordu. Oysa tabloda o aracın gerçek ilan satırı vardı;
    iki katman markayı ve modeli farklı yazdığı için üç ayrı anahtara
    bölünmüştü: ilan seti "Mercedes - Benz" + "B", VLM "Mercedes-Benz" +
    "B-Class", tahmin katmanı "Mercedes" + "B-Class".
    """
    from app.models.vehicle import PriceBasis, VehicleCategory

    fiyat = gercek_tablo.get_price_range("Mercedes-Benz", "B-Class", VehicleCategory.HATCHBACK)

    assert fiyat is not None
    assert fiyat.basis is PriceBasis.MODEL, "gövde tipi tahminine düşmüş"
    assert fiyat.source == "gercek_ilan"
    assert fiyat.usedMax < 2_000_000, "bu bant B-Class'ın değil, 'bir hatchback'in"


@pytest.mark.parametrize(
    ("brand", "model"),
    [
        ("Mercedes-Benz", "B-Class"),   # ilan seti: "Mercedes - Benz" + "B"
        ("Mercedes-Benz", "E-Class"),   # ilan seti: "Mercedes - Benz" + "E"
        ("Mercedes", "C-Class"),        # tahmin katmanı yazımı
        ("BMW", "1 Series"),            # ilan seti: "1 Serisi"
        ("BMW", "3 Series"),            # ilan seti: "3 Serisi"
        ("BMW", "3 Serisi"),            # kullanıcının yazabileceği hâli
    ],
)
def test_class_and_series_spellings_all_hit_a_model_row(gercek_tablo, brand, model):
    """"B-Class"/"B", "3 Series"/"3 Serisi" aynı araçtır.

    Bu farklar elle alias'la değil, seri sözcüğünün anahtardan düşürülmesiyle
    çözülüyor; alias listesi her yeni model için büyümek zorunda kalırdı.
    """
    from app.models.vehicle import PriceBasis, VehicleCategory

    fiyat = gercek_tablo.get_price_range(brand, model, VehicleCategory.SEDAN)

    assert fiyat is not None
    assert fiyat.basis is PriceBasis.MODEL, f"{brand} {model} modele özel satıra düşmedi"


def test_layers_are_merged_not_overwritten(gercek_tablo):
    """Aynı araca düşen iki katman birleşir: 2. el ilandan, sıfır tahminden.

    İlan seti ikinci el; çoğu modelde sıfır bandı yok. Gerçek satır tahmin
    satırını düz ezseydi "sıfır" bandı tamamen kaybolur, sıfır/2. el sorusu
    hiç sorulamazdı.
    """
    from app.models.vehicle import VehicleCategory

    fiyat = gercek_tablo.get_price_range("Mercedes-Benz", "C-Class", VehicleCategory.SEDAN)

    assert fiyat is not None
    assert fiyat.has_used and fiyat.has_new, "iki banttan biri birleştirmede düşmüş"
    assert fiyat.usedMax < fiyat.newMin, "2. el bandı sıfırın üstüne çıkmamalı"
    assert fiyat.source == "karma", (
        "iki bant iki ayrı katmandan geliyorsa 'gerçek ilan verisi' etiketi yanıltıcı"
    )


def test_merge_keeps_the_discontinued_year(gercek_tablo):
    """"Üretimden kalkmış" bilgisi yalnızca koddaki çekirdekte var.

    İlan satırı bu alanı taşımıyor; düz ezmede sessizce kayboluyordu ve kart
    "sıfırı bulunmuyor" notunu yazamıyordu.
    """
    from app.models.vehicle import VehicleCategory

    sahin = gercek_tablo.get_price_range("Tofaş", "Şahin", VehicleCategory.SEDAN)

    assert sahin is not None
    assert sahin.source == "gercek_ilan", "2. el bandı gerçek ilan verisinden gelmeli"
    assert sahin.productionEndedYear == 2007
    assert not sahin.has_new


def test_brand_fallback_matches_the_listing_spelling(gercek_tablo):
    """Modeli tabloda olmayan bir Mercedes, markanın ilan dağılımına düşmeli.

    Marka yedeği ham normalleştirmeyle aranıyordu: ilan setindeki
    "Mercedes - Benz" ile VLM'in "Mercedes-Benz"i eşleşmiyor, akış marka
    verisini atlayıp gövde tipi tahminine iniyordu.
    """
    from app.models.vehicle import PriceBasis, VehicleCategory

    fiyat = gercek_tablo.get_price_range("Mercedes-Benz", "GLC", VehicleCategory.SUV)

    assert fiyat is not None
    assert fiyat.basis is PriceBasis.BRAND
    assert fiyat.source == "gercek_ilan"


def test_short_model_names_do_not_match_across_brands(gercek_tablo):
    """Seri sözcüğü düşünce bazı modeller tek harfe iniyor ("B", "C", "S").

    Marka hatasını affeden model eşleşmesi tek harfte çalışmamalı: bir
    Volkswagen sorgusu Mercedes B satırına düşmemeli.
    """
    from app.models.vehicle import PriceBasis, VehicleCategory

    fiyat = gercek_tablo.get_price_range("Volkswagen", "B-Class", VehicleCategory.HATCHBACK)

    assert fiyat is not None
    assert fiyat.basis is not PriceBasis.MODEL, "tek harflik model markalar arası eşleşmiş"


# --- Bant genişliği politikası -----------------------------------------


def _bant(usedMin, usedMax, basis):
    from app.models.vehicle import PriceRange

    return PriceRange(usedMin=usedMin, usedMax=usedMax, basis=basis)


def test_a_wide_band_is_not_offered_as_the_price():
    """Gerçek veri olması yetmez; bant çıpa olacak kadar dar da olmalı.

    "BMW 7 Serisi 890.000 - 2.450.000 TL" gerçek ilan verisidir ama üst sınır
    altın 2,75 katı: kullanıcıya hiçbir şey söylemez, yalnızca kesinlik
    izlenimi bırakır.
    """
    from app.models.vehicle import PriceBasis

    genis = _bant(890_000, 2_450_000, PriceBasis.MODEL)

    assert genis.is_too_wide
    assert not genis.is_trustworthy
    assert genis.trustworthy is False, "zarfa yazılan alan da düşmeli"


def test_a_narrow_band_is_still_offered():
    from app.models.vehicle import PriceBasis

    dar = _bant(720_000, 1_051_000, PriceBasis.MODEL)

    assert not dar.is_too_wide
    assert dar.is_trustworthy


def test_market_bands_are_exempt_from_the_width_rule():
    """Emsal bandı tek bir model yılına ait; genişse piyasa gerçekten geniştir.

    Orada daraltmak bilgi saklamak olurdu — genişlik denetimi yıl katlamasına
    karşı, piyasanın kendi dağılımına karşı değil.
    """
    from app.models.vehicle import PriceBasis

    emsal = _bant(800_000, 2_400_000, PriceBasis.MARKET)

    assert not emsal.is_too_wide
    assert emsal.is_trustworthy


def test_wide_band_is_named_not_hidden(gercek_tablo):
    """Geniş bant "elimde veri yok" diye sunulmaz — sayı söylenir.

    Demote edilen bandı gizlemek, elimizde duran gerçek veriyi saklamak
    olurdu; kesin bilgi gibi çizmek ise olmayan bir kesinliği ima ederdi.
    """
    from app.models.vehicle import Confidence, VehicleAnalysis, VehicleCategory
    from app.services import conversation

    analiz = VehicleAnalysis(
        brand="BMW", model="7 Serisi", vehicleCategory=VehicleCategory.SEDAN,
        confidence=Confidence.HIGH, needsClarification=False,
    )
    fiyat = gercek_tablo.get_price_range("BMW", "7 Serisi", VehicleCategory.SEDAN)
    assert fiyat is not None and fiyat.is_too_wide

    mesaj = conversation.build_analysis_message(analiz, fiyat)
    soru = conversation.build_vehicle_price_question(analiz, fiyat)

    assert "890.000" in mesaj and "2.450.000" in mesaj, "aralık saklanmamalı"
    assert "elimde fiyat verisi yok" not in mesaj, "veri var, yalnızca geniş"
    assert "çok geniş" in mesaj
    assert "890.000" in soru and "ne kadara bakıyorsun" in soru


def test_brand_band_width_reason_is_not_about_model_years(gercek_tablo):
    """Marka bandı yılları değil MODELLERİ katlıyor; gerekçe onu söylemeli."""
    from app.models.vehicle import Confidence, PriceBasis, VehicleAnalysis, VehicleCategory
    from app.services import conversation

    analiz = VehicleAnalysis(
        brand="Mercedes-Benz", model="GLC", vehicleCategory=VehicleCategory.SUV,
        confidence=Confidence.HIGH, needsClarification=False,
    )
    fiyat = gercek_tablo.get_price_range("Mercedes-Benz", "GLC", VehicleCategory.SUV)
    assert fiyat is not None and fiyat.basis is PriceBasis.BRAND and fiyat.is_too_wide

    mesaj = conversation.build_analysis_message(analiz, fiyat)

    assert "bütün modelleri" in mesaj
    assert "üretim yıllarını" not in mesaj, "marka bandının gerekçesi yıl değil"


def test_category_hints_are_not_absurdly_wide():
    """Gövde tipi ipucu kaba olabilir ama "1 ile 3,5 milyon arası" bilgi değil."""
    from app.models.vehicle import VehicleCategory
    from app.services.price_service import get_price_range

    for kategori in VehicleCategory:
        if kategori is VehicleCategory.UNKNOWN:
            continue
        fiyat = get_price_range("Zzz", "Yyy", kategori)
        assert fiyat is not None
        assert fiyat.usedMax / fiyat.usedMin <= 2.0, f"{kategori.value} 2. el bandı çok geniş"
        assert fiyat.newMax / fiyat.newMin <= 1.6, f"{kategori.value} sıfır bandı çok geniş"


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
    # Tercih zarfta taşınıyor; akış kaldığı yerden (yanıtlanmamış yıl sorusu)
    # devam ediyor — seçim yapmak sıradaki soruyu düşürmez.
    assert body["clarificationField"] == "year"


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

    client.post(
        "/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "model", "value": "Tiggo 8"}
    )
    body = client.post(
        "/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "year", "value": "2021"}
    ).json()

    # Aralık hâlâ üretiliyor ama "gövde tipi tahmini" olarak işaretli: arayüz onu
    # bu aracın fiyatı gibi çizmiyor, orchestrator da kullanıcıya soruyor.
    assert body["price"]["basis"] == "category"
    assert body["clarificationField"] == "price"
    assert "fiyat verisi yok" in body["clarificationQuestion"]
    # Uydurulmuş rakamlar mesaja sızmamalı.
    assert "1.800.000" not in body["message"]


def test_unknown_category_produces_no_price_at_all(client: TestClient):
    """Gövde tipi de bilinmiyorsa hiçbir sayı üretilmez."""
    sid = _analysed(client, "Chery", "Tiggo 8", fixture="blurry_car.png")

    client.post(
        "/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "model", "value": "Tiggo 8"}
    )
    body = client.post(
        "/api/v1/vehicle/clarify", json={"sessionId": sid, "field": "year", "value": "2021"}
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
    assert body["clarificationField"] == "year"


# --- Fiyat kademeleri: model > marka > kategori -------------------------
#
# conftest üretilmiş JSON tabloyu kapatıyor (testler koddaki çekirdekle koşsun).
# Bu bölüm tam da o tabloyu test ettiği için açıkça geri açıyor.


@pytest.fixture
def uretilmis_tablo(monkeypatch):
    """Repoda commit'li fiyat tablosunu bu test süresince devreye alır."""
    from app.config import get_settings
    from app.services import price_service

    monkeypatch.setenv("VEHICLE_PRICE_TABLE_PATH", "contracts/price-data/vehicle_prices.json")
    get_settings.cache_clear()
    price_service.reset_price_table()
    yield
    get_settings.cache_clear()
    price_service.reset_price_table()


def test_brand_range_is_real_data_but_still_confirmed(uretilmis_tablo):
    """Model tabloda yoksa markanın gerçek ilan aralığı kullanılır.

    Uydurma değil, ama "bir Chery" geniş bir aralık: tutar yine kullanıcıya
    doğrulatılır. Kademe `basis` ile taşınır, kategori tahminiyle karışmaz.
    """
    from app.models.vehicle import PriceBasis, VehicleCategory
    from app.services.price_service import get_price_range

    fiyat = get_price_range("Chery", "Bilinmeyen Model", VehicleCategory.SUV)

    assert fiyat is not None
    assert fiyat.basis is PriceBasis.BRAND
    assert fiyat.is_trustworthy, "gerçek ilan verisi gizlenmemeli"
    assert fiyat.needs_confirmation, "model belirsizken tutar doğrulatılmalı"
    assert not fiyat.has_new, "marka aralığı yalnızca 2. el ilanlarından"


def test_table_range_is_confirmed_because_it_ignores_the_model_year():
    """Tablo satırı modelin BÜTÜN yıllarını tek banda katlar; kesin sunulamaz.

    Regresyon (logs/limitini-sohbet-20260821-1209.json): 2017 model, 1.500.000
    TL'lik bir Mercedes-Benz B-Class'a tablodaki 720.000-1.051.000 TL bandı
    kesin bilgi gibi söylendi ve tutar hiç doğrulatılmadı — o satır 2005-2018
    arası bütün kasaların persentiliydi.
    """
    from app.models.vehicle import PriceBasis, VehicleCategory
    from app.services.price_service import get_price_range

    fiyat = get_price_range("BMW", "3 Series", VehicleCategory.SEDAN)

    assert fiyat.basis is PriceBasis.MODEL
    assert fiyat.is_trustworthy, "gerçek veri gizlenmemeli"
    assert fiyat.needs_confirmation, "yıl bilgisiz band kesin bilgi gibi sunulamaz"
    assert fiyat.modelYear is None


def test_used_only_listing_has_no_new_price(uretilmis_tablo):
    """İlan setinde çoğu modelin sıfır fiyatı yok; bu üretimin bitmesinden ayrı.

    Regresyon: sıfır fiyatı null olan kayıtları float(None) ile okumak tabloyu
    tamamen düşürüyordu — her araç kategori tahminine kayıyordu.
    """
    from app.models.vehicle import PriceBasis, VehicleCategory
    from app.services.price_service import get_price_range

    fiyat = get_price_range("Ford", "Fiesta", VehicleCategory.HATCHBACK)

    assert fiyat.basis is PriceBasis.MODEL
    assert not fiyat.has_new
    assert fiyat.has_used
    assert fiyat.productionEndedYear is None, "sıfırı yok ≠ üretimi bitti"


def test_price_table_loads_every_entry(uretilmis_tablo):
    """Tablo sessizce düşerse her araç kategori tahminine kayar."""
    from app.services.price_service import _model_prices

    assert len(_model_prices()) > 200


def test_discontinued_classic_beats_the_brand_range(uretilmis_tablo):
    """Tofaş marka aralığı var ama Murat 131'in kendi satırı öncelikli:
    marka aralığı üretim yılını bilmez, satır bilir."""
    from app.models.vehicle import PriceBasis, VehicleCategory
    from app.services.price_service import get_price_range

    fiyat = get_price_range("Tofaş", "Murat 131", VehicleCategory.SEDAN)

    assert fiyat.basis is PriceBasis.MODEL
    assert fiyat.productionEndedYear == 2002
    assert not fiyat.has_new
