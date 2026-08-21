"""Araç fiyat servisi + emsal ilan araması — ağsız (httpx.MockTransport).

Gerileme kaynağı: logs/limitini-sohbet-20260821-1209.json. Kullanıcı 2017 model,
1.500.000 TL'lik bir Mercedes-Benz B-Class fotoğrafı yükledi; asistan
"720.000 – 1.051.000 TL" dedi, tutarı hiç doğrulatmadı ve krediyi o rakam
üzerinden kurdu.

Rakam uydurma DEĞİLDİ: `contracts/price-data/vehicle_prices.json` içindeki
"Mercedes - Benz / B" satırı gerçek ilan verisinden geliyor. Sorun satırın
ANAHTARI: marka+model, yıl yok. B-Class 2005-2018 arası satıldı ve o satır
bütün kasaların 25-75. persentili — ağırlığı da en eski kasalar veriyor.

Bu dosya üç şeyi sınar:
  1. emsal sorgusuna model yılı giriyor mu,
  2. organik arama sonucundan ilan fiyatı doğru ayıklanıyor mu,
  3. yıl bilgisiz tablo bandı kesin bilgi gibi sunulmuyor mu.
"""

import httpx
import pytest

from app.config import Settings
from app.models.vehicle import PriceBasis, VehicleAnalysis, VehicleCategory
from app.services import price_service, serpapi_client


@pytest.fixture(autouse=True)
def _temiz_onbellek():
    serpapi_client.reset_cache()
    yield
    serpapi_client.reset_cache()


def analiz(**alanlar) -> VehicleAnalysis:
    temel = dict(
        brand="Mercedes-Benz",
        model="B-Class",
        modelYear=2017,
        vehicleCategory=VehicleCategory.HATCHBACK,
        confidence="high",
        needsClarification=False,
    )
    return VehicleAnalysis(**{**temel, **alanlar})


def ayarlar(**overrides) -> Settings:
    return Settings(serpapi_api_key="test-anahtar", **overrides)


def sonuc(site: str, baslik: str, ozet: str = "") -> dict:
    return {"displayed_link": f"https://www.{site} › ilan", "title": baslik, "snippet": ozet}


def arayan(govde: dict, *, yakala: list | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if yakala is not None:
            yakala.append(request)
        return httpx.Response(200, json=govde)

    return httpx.Client(transport=httpx.MockTransport(handler), base_url="https://serpapi.com")


#: Kayıttaki aracın gerçek pazarı — canlı SerpAPI ölçümünden alınmış başlıklar.
GERCEK_ILANLAR = {
    "organic_results": [
        sonuc("sahibinden.com", "Mercedes-Benz B Serisi Fiyatları & Modelleri",
              "2015 MERCEDES B180 CDI URBAN BOYASIZ · 1.360.000 TL · BOYASIZ 131.000 KM · 1.296.250 TL"),
        sonuc("arabam.com", "Mercedes-Benz B Serisi B 180 CDI",
              "2017 MODEL 2018 ÇIKIŞLI CAM TAVAN HAFIZA GERİ GÖRÜŞ. 1.499.900 TL"),
        sonuc("satisgaranti.com", "MERCEDES B180 SPORT PAKET",
              "Yıl: 2013. Vites: Otomatik. 1.330.000,00 ₺"),
        sonuc("ikinciyeni.com", "Mercedes-Benz B Serisi B 180",
              "ARSELL | 2013 MERCEDES B180 ELİTE CAM TAVAN LED FAR · 1.175.000 TL"),
    ]
}


# --- Sorgu: yıl sorguya girmezse hiçbir şey değişmez --------------------


def test_sorguya_model_yili_girer():
    sorgu = price_service.build_vehicle_query(analiz())

    assert "2017" in sorgu
    assert "Mercedes-Benz" in sorgu and "B-Class" in sorgu


def test_yil_yoksa_sorgu_yine_kurulur():
    """Yıl olmadan da aranır; dönen aralık yıl karışımıdır ve `modelYear` boş kalır."""
    sorgu = price_service.build_vehicle_query(analiz(modelYear=None))

    assert sorgu and "2017" not in sorgu


def test_marka_ya_da_model_yoksa_arama_yapilmaz():
    """"2017 model ikinci el fiyatları" bütün pazarı tarar; dönen persentil
    hiçbir aracın fiyatı olmaz."""
    assert price_service.build_vehicle_query(analiz(model=None, needsClarification=False)) is None
    assert price_service.build_vehicle_query(analiz(brand=None)) is None


# --- Ayıklama -----------------------------------------------------------


def test_ilan_fiyatlari_organik_sonuctan_ayiklanir():
    alinti = serpapi_client.search_listing_prices(
        "mercedes b serisi 2017", ayarlar(), arayan(GERCEK_ILANLAR)
    )

    assert alinti is not None
    assert alinti.sample_size == 5
    # Kayıttaki tablo bandının (720.000-1.051.000) tamamen ÜSTÜNDE.
    assert alinti.min > 1_051_000


def test_ilan_sitesi_olmayan_kaynak_sayilmaz():
    """Aynı sayfada 2019 tarihli "235.500 TL'den başlayan fiyatlarla" haberi
    dönüyor; o tutar bugünün bandını üçte birine çekiyordu."""
    govde = {
        "organic_results": GERCEK_ILANLAR["organic_results"]
        + [sonuc("otohaber.example", "Yeni B-Serisi Türkiye'de!",
                 "235.500 TL'den başlayan fiyatlarla yollara çıkıyor")]
    }

    alinti = serpapi_client.search_listing_prices("mercedes b", ayarlar(), arayan(govde))

    assert alinti.sample_size == 5, "haber sitesindeki tutar örnekleme girmiş"
    assert alinti.min > 1_000_000


def test_ayni_tutar_iki_kez_sayilmaz():
    """Google aynı ilan sayfasını iki sonuç satırıyla döndürebiliyor; tekrar
    persentili o ilana doğru kaydırıyor."""
    ilanlar = GERCEK_ILANLAR["organic_results"]
    govde = {"organic_results": ilanlar + [ilanlar[0]]}

    alinti = serpapi_client.search_listing_prices("mercedes b", ayarlar(), arayan(govde))

    assert alinti.sample_size == 5


def test_yedek_parca_fiyati_elenir():
    """Aksesuar ilanları 100.000 TL alt sınırının altında kalır."""
    govde = {
        "organic_results": GERCEK_ILANLAR["organic_results"]
        + [sonuc("sahibinden.com", "Mercedes B Serisi W246 Bagaj Havuzu", "1.282,50 TL")]
    }

    alinti = serpapi_client.search_listing_prices("mercedes b", ayarlar(), arayan(govde))

    assert alinti.min > 1_000_000


def test_yetersiz_orneklemde_aralik_uretilmez():
    govde = {"organic_results": [sonuc("sahibinden.com", "Mercedes B", "1.300.000 TL")]}

    assert serpapi_client.search_listing_prices("mercedes b", ayarlar(), arayan(govde)) is None


def test_arac_kolu_google_shopping_kullanmaz():
    """Shopping'de "Mercedes B Serisi 2017" bagaj havuzu ve polen filtresi
    döndürüyor — aracın kendisi hiç görünmüyor."""
    istekler: list = []

    serpapi_client.search_listing_prices(
        "mercedes b serisi 2017", ayarlar(), arayan(GERCEK_ILANLAR, yakala=istekler)
    )

    assert istekler[0].url.params["engine"] == "google"


def test_urun_ve_arac_onbellegi_karismaz():
    """İki kol aynı sözcükleri kullanabiliyor ama farklı motorlara gidiyor."""
    istekler: list = []
    client = arayan(GERCEK_ILANLAR, yakala=istekler)

    serpapi_client.search_listing_prices("mercedes b", ayarlar(), client)
    serpapi_client.search_prices("mercedes b", ayarlar(), client)

    assert len(istekler) == 2
    assert {i.url.params["engine"] for i in istekler} == {"google", "google_shopping"}


# --- Uçtan uca çözüm ----------------------------------------------------


def test_emsal_bulununca_tablo_kullanilmaz(monkeypatch):
    """Kayıttaki hatanın düzeltilmiş hâli: 2017 B-Class artık tablo bandını almıyor."""
    quote = serpapi_client.MarketQuote(
        min=1_205_000, max=1_344_000, median=1_296_250, sample_size=6, query="q"
    )
    monkeypatch.setattr(serpapi_client, "search_listing_prices", lambda *a, **k: quote)

    fiyat = price_service.resolve(analiz(), ayarlar())

    assert fiyat.basis is PriceBasis.MARKET
    assert (fiyat.usedMin, fiyat.usedMax) == (1_205_000, 1_344_000)
    assert fiyat.modelYear == 2017
    assert fiyat.sampleSize == 6
    # İlan seti tanımı gereği 2. el: sıfır bandı buradan çıkmaz.
    assert not fiyat.has_new


def test_emsal_yoksa_tabloya_dusulur(monkeypatch):
    monkeypatch.setattr(serpapi_client, "search_listing_prices", lambda *a, **k: None)

    fiyat = price_service.resolve(
        analiz(brand="BMW", model="3 Series", vehicleCategory=VehicleCategory.SEDAN),
        ayarlar(),
    )

    assert fiyat.basis is PriceBasis.MODEL


def test_emsal_araligi_sorulmadan_cipa_olur(monkeypatch):
    """Emsal bandı hesabı kendisi taşır — fiyat kullanıcıya SORULMAZ.

    Fiyat tahmininin bütün amacı bu. logs/limitini-sohbet-20260821-1412.json:
    2013 Jeep Wrangler için 5 gerçek ilandan bant çıktı ve asistan yine de
    "baktığın aracın fiyatı ne kadar?" diye sordu.

    Kilometre/hasar/donanım riski (1209 kaydındaki AMG paketli B-Class, bandın
    üstünde çıkmıştı) soruyla değil sunumla karşılanıyor: rakam tahmin diye
    etiketleniyor ve kullanıcı kendi rakamını yazınca hesap yenileniyor
    (bkz. conversation.build_vehicle_anchor_note, chat._revise_vehicle_price).
    """
    quote = serpapi_client.MarketQuote(
        min=1_205_000, max=1_344_000, median=1_296_250, sample_size=6, query="q"
    )
    monkeypatch.setattr(serpapi_client, "search_listing_prices", lambda *a, **k: quote)

    fiyat = price_service.resolve(analiz(), ayarlar())

    assert not fiyat.needs_confirmation
    assert fiyat.anchor == pytest.approx((1_205_000 + 1_344_000) / 2)


def test_tablo_araligi_hala_dogrulatilir(monkeypatch):
    """Tablo bandı çıpa olamaz: satır modelin bütün üretim yıllarını katlıyor.

    1209 kaydındaki hata tam olarak buydu — 2017 B-Class'a 2005-2018 bandı
    okundu. Emsal araması bu aracı bulur, tablo yalnızca modeli bilir.
    """
    monkeypatch.setattr(serpapi_client, "search_listing_prices", lambda *a, **k: None)

    fiyat = price_service.resolve(
        analiz(brand="BMW", model="3 Series", vehicleCategory=VehicleCategory.SEDAN),
        ayarlar(),
    )

    assert fiyat.basis is PriceBasis.MODEL
    assert fiyat.anchor is None
    assert fiyat.needs_confirmation
