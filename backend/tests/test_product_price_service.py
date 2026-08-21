"""Ürün fiyat servisi + emsal araması testleri — ağsız (httpx.MockTransport).

Gerileme kaynağı: logs/limitini-sohbet-20260821-1021.json. 1.500 TL'lik bir
ayakkabı "600 – 1.200 TL" olarak sunulmuştu; model markayı okuyamadığını
söylemesine rağmen aralık kesin bilgi gibi yazılmıştı.
"""

import httpx
import pytest

from app.config import Settings
from app.models.product import ProductAnalysis, ProductCategory, ProductPriceBasis
from app.services import product_price_service as pps
from app.services import serpapi_client


@pytest.fixture(autouse=True)
def _temiz_onbellek():
    serpapi_client.reset_cache()
    yield
    serpapi_client.reset_cache()


def analiz(**alanlar) -> ProductAnalysis:
    temel = dict(
        category=ProductCategory.SNEAKER,
        confidence="low",
        needsClarification=True,
        clarificationField="brand",
        clarificationQuestion="Markası ne?",
    )
    return ProductAnalysis(**{**temel, **alanlar})


def ayarlar(**overrides) -> Settings:
    return Settings(serpapi_api_key="test-anahtar", **overrides)


def ilan(fiyat: float, baslik: str = "Spor ayakkabı", para: str = "TL") -> dict:
    return {"title": baslik, "price": f"{fiyat:,.0f} {para}", "extracted_price": fiyat}


def arayan(govde: dict, *, yakala: list | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if yakala is not None:
            yakala.append(request)
        return httpx.Response(200, json=govde)

    return httpx.Client(transport=httpx.MockTransport(handler), base_url="https://serpapi.com")


# --- Kayıttaki gerileme -------------------------------------------------


def test_markasiz_urunde_fiyat_gosterilmez():
    """Kayıttaki asıl hata: marka okunamazken 600-1.200 TL kesin bilgi gibi sunuldu."""
    fiyat = pps.static_range(analiz(searchQuery="beyaz siyah kalın taban spor ayakkabı"))

    assert fiyat is not None
    assert fiyat.basis is ProductPriceBasis.CATEGORY
    assert fiyat.is_trustworthy is False


def test_modelin_dusuk_guvenli_tahmini_kullanilmaz():
    """Kayıtta model 600-1.200 TL demişti; o aralık artık hiç okunmuyor."""
    fiyat = pps.static_range(
        analiz(estimatedPriceMin=600, estimatedPriceMax=1200, confidence="low")
    )

    assert fiyat.basis is ProductPriceBasis.CATEGORY
    assert (fiyat.min, fiyat.max) != (600, 1200)


def test_yerli_marka_soylenince_aralik_gercek_fiyati_kapsar():
    """Kullanıcı "BOA" deyince aralık 1.500 TL'yi içermeli."""
    fiyat = pps.static_range(analiz(brand="BOA", confidence="medium"))

    assert fiyat.basis is ProductPriceBasis.BRAND
    assert fiyat.is_trustworthy
    assert fiyat.min <= 1500 <= fiyat.max


# --- Statik yedek sırası ------------------------------------------------


def test_kesin_taninan_urunde_modelin_dar_tahmini_korunur():
    """Marka+model net ve aralık 2 kattan darsa marka bandına düşülmez.

    "Bir Nike" bandı 4.000-12.000 TL; Air Force 1 için 4.000-5.200 TL daha iyi.
    """
    fiyat = pps.static_range(
        analiz(
            brand="Nike",
            productName="Air Force 1",
            confidence="high",
            needsClarification=False,
            clarificationField=None,
            clarificationQuestion=None,
            estimatedPriceMin=4000,
            estimatedPriceMax=5200,
        )
    )

    assert fiyat.basis is ProductPriceBasis.MODEL
    assert (fiyat.min, fiyat.max) == (4000, 5200)


def test_genis_aralikli_tahmin_kesin_sayilmaz():
    """2 kattan geniş aralık, "high" güvende bile marka bandına düşer (kural 6)."""
    fiyat = pps.static_range(
        analiz(
            brand="Nike",
            productName="Air Force 1",
            confidence="high",
            needsClarification=False,
            clarificationField=None,
            clarificationQuestion=None,
            estimatedPriceMin=2000,
            estimatedPriceMax=9000,
        )
    )

    assert fiyat.basis is ProductPriceBasis.BRAND


def test_bilinmeyen_kategoride_aralik_uretilmez():
    assert pps.static_range(analiz(category=ProductCategory.UNKNOWN)) is None


def test_taninmayan_marka_segment_uydurmaz():
    """Tabloda olmayan marka "orta segment" sayılmaz — kategori aralığına düşer."""
    fiyat = pps.static_range(analiz(brand="Zzyzx Kunduraları", confidence="medium"))

    assert fiyat.basis is ProductPriceBasis.CATEGORY


# --- Arama sorgusu ------------------------------------------------------


def test_sorgu_modelin_verdigi_searchquery_olur():
    assert pps.build_query(analiz(searchQuery="Nike Air Force 1 spor ayakkabı")) == (
        "Nike Air Force 1 spor ayakkabı"
    )


def test_sonradan_soylenen_marka_sorguya_eklenir():
    """Marka sorusunun tek amacı tahmini düzeltmek; sorgu değişmezse anlamsız."""
    a = analiz(searchQuery="beyaz siyah kalın taban spor ayakkabı", brand="BOA")

    assert pps.build_query(a) == "BOA beyaz siyah kalın taban spor ayakkabı"


def test_sorguda_zaten_olan_marka_tekrarlanmaz():
    a = analiz(searchQuery="Nike Air Force 1 spor ayakkabı", brand="nike")

    assert pps.build_query(a) == "Nike Air Force 1 spor ayakkabı"


def test_searchquery_yoksa_alanlardan_kurulur():
    a = analiz(brand="Adidas", productName="Samba")

    assert pps.build_query(a) == "Adidas Samba spor ayakkabı"


def test_attributes_sorguya_karismaz():
    """Modelin ürettiği cümleler ("Deri ve süet garnili saya") aramada gürültü."""
    a = analiz(attributes=["Deri ve süet garnili saya", "Kalın/platform siyah taban"])

    assert "süet" not in (pps.build_query(a) or "")


# --- Emsal araması ------------------------------------------------------


def test_emsal_araligi_25_75_persentilden_gelir():
    govde = {"shopping_results": [ilan(f) for f in (1000, 1200, 1400, 1600, 1800, 2000, 5000)]}

    alinti = serpapi_client.search_prices("spor ayakkabı", ayarlar(), arayan(govde))

    assert alinti is not None
    assert alinti.sample_size == 7
    # Uç ilan (5.000) üst sınırı ele geçirmez.
    assert alinti.max < 5000
    assert alinti.min <= alinti.median <= alinti.max


def test_yetersiz_orneklemde_aralik_uretilmez():
    """Üç ilandan persentil çıkarmak uydurmaktır — fiyat kullanıcıya sorulur."""
    govde = {"shopping_results": [ilan(f) for f in (1200, 1500, 1800)]}

    assert serpapi_client.search_prices("spor ayakkabı", ayarlar(), arayan(govde)) is None


def test_tl_disi_para_birimi_elenir():
    govde = {
        "shopping_results": [ilan(f) for f in (1000, 1200, 1400, 1600, 1800)]
        + [ilan(45, para="$"), ilan(50, para="$")]
    }

    alinti = serpapi_client.search_prices("spor ayakkabı", ayarlar(), arayan(govde))

    assert alinti.sample_size == 5
    assert alinti.min > 100


def test_anahtar_yoksa_arama_yapilmaz():
    assert serpapi_client.search_prices("spor ayakkabı", Settings(serpapi_api_key=""), None) is None


def test_arama_hatasi_akisi_dusurmez():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "kota doldu"})

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://serpapi.com")

    assert serpapi_client.search_prices("spor ayakkabı", ayarlar(), client) is None


def test_ayni_sorgu_iki_kez_aranmaz():
    """Demo aynı fotoğrafları defalarca yüklüyor; her tekrar ücretli çağrı olurdu."""
    istekler: list = []
    govde = {"shopping_results": [ilan(f) for f in (1000, 1200, 1400, 1600, 1800)]}
    client = arayan(govde, yakala=istekler)

    ilk = serpapi_client.search_prices("spor ayakkabı", ayarlar(), client)
    ikinci = serpapi_client.search_prices("Spor  Ayakkabı", ayarlar(), client)

    assert len(istekler) == 1
    assert ikinci == ilk


def test_sorgu_turkiye_pazarina_yonlendirilir():
    istekler: list = []
    govde = {"shopping_results": [ilan(f) for f in (1000, 1200, 1400, 1600, 1800)]}

    serpapi_client.search_prices("spor ayakkabı", ayarlar(), arayan(govde, yakala=istekler))

    q = istekler[0].url.params
    assert q["engine"] == "google_shopping"
    assert q["gl"] == "tr" and q["hl"] == "tr"
    assert q["google_domain"] == "google.com.tr"


def test_api_anahtari_ize_yazilmaz():
    """İzleyici paneli sunumda ekrana yansıyor; anahtar oraya düşmemeli."""
    from app.models.trace import PromptCall
    from app.services import trace

    govde = {"shopping_results": [ilan(f) for f in (1000, 1200, 1400, 1600, 1800)]}
    with trace.turn(enabled=True, text_provider="template", vlm_provider="mock"):
        serpapi_client.search_prices("spor ayakkabı", ayarlar(), arayan(govde))
        kayitlar = [p for p in trace.current().prompts if isinstance(p, PromptCall)]

    assert kayitlar, "arama ize kaydedilmeli"
    assert "test-anahtar" not in (kayitlar[0].payload or "")


# --- Uçtan uca çözüm ----------------------------------------------------


def test_emsal_bulununca_statik_tablo_kullanilmaz(monkeypatch):
    """Canlı ilan her koşulda statik segment bandının önünde gelir."""
    quote = serpapi_client.MarketQuote(
        min=1300, max=1900, median=1500, sample_size=12, query="q"
    )
    monkeypatch.setattr(serpapi_client, "search_prices", lambda *a, **k: quote)

    fiyat = pps.resolve(analiz(brand="Nike", productName="Air Force 1"), ayarlar())

    assert fiyat.basis is ProductPriceBasis.MARKET
    assert fiyat.source == "google_shopping"
    assert (fiyat.min, fiyat.max) == (1300, 1900)
    assert fiyat.sampleSize == 12


def test_emsal_yoksa_statik_tabloya_dusulur(monkeypatch):
    monkeypatch.setattr(serpapi_client, "search_prices", lambda *a, **k: None)

    fiyat = pps.resolve(analiz(brand="BOA", confidence="medium"), ayarlar())

    assert fiyat.basis is ProductPriceBasis.BRAND


# --- Atlanan arama izleyicide görünür mü ------------------------------
# Canlı kayıtta (logs/limitini-sohbet-20260821-1133.json) anahtar okunamadığı
# için arama hiç yapılmadı ama panelde HİÇBİR iz yoktu: adım yokmuş gibi
# duruyordu ve eksik yapılandırma "model fiyat bulamadı" diye okundu.


def test_anahtar_yokken_atlanan_arama_ize_yazilir():
    from app.services import trace

    with trace.turn(enabled=True, text_provider="template", vlm_provider="mock"):
        serpapi_client.search_prices("spor ayakkabı", Settings(serpapi_api_key=""), None)
        iz = trace.current()

    adimlar = [f"{s.label}|{s.detail}" for s in iz.steps]
    assert any("atlandı" in a for a in adimlar), adimlar

    kayit = [p for p in iz.prompts if p.step == "price_lookup"]
    assert kayit, "atlanan arama da bir çağrı kaydı bırakmalı"
    assert kayit[0].sent is False
    assert "SERPAPI_API_KEY" in (kayit[0].note or "")


def test_sorgu_uretilemezse_de_iz_birakir():
    from app.services import trace

    with trace.turn(enabled=True, text_provider="template", vlm_provider="mock"):
        serpapi_client.search_prices("", Settings(serpapi_api_key="test-anahtar"), None)
        iz = trace.current()

    assert [p for p in iz.prompts if p.step == "price_lookup"]


# --- Görsel eşleşme (Lens) ---------------------------------------------
# Metin sorgusu "benzer ürünlerin" aralığını veriyordu; ölçümde ayrılmış
# örneklemde %64 kapsama. Lens ürünün KENDİSİNİ buluyor: BOA BA0354 fotoğrafı
# için satıcının kendi ilanı 1.500 TL ile dönüyor.


def lens_arayan(eslesme: list[dict], *, yakala: list | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if yakala is not None:
            yakala.append(request)
        if request.url.path == "/image":
            return httpx.Response(200, json={"image_id": "test-kimlik"})
        return httpx.Response(200, json={"exact_matches": eslesme})

    return httpx.Client(transport=httpx.MockTransport(handler), base_url="https://serpapi.com")


def lens_ilan(fiyat: float, baslik: str = "BA0354 spor ayakkabı") -> dict:
    """Lens biçimi: fiyat düz metin değil sözlük."""
    return {"title": baslik,
            "price": {"value": f"₺{fiyat:,.0f}", "extracted_value": fiyat, "currency": "₺"}}


def test_gorsel_eslesme_ayni_urunun_ilanlarindan_aralik_uretir():
    ilanlar = [lens_ilan(f) for f in (1500, 1550, 1600, 1650, 1700, 1750)]

    q = serpapi_client.lens_prices(b"sahte-jpeg", ayarlar(), lens_arayan(ilanlar))

    assert q is not None
    assert q.sample_size == 6
    # Aynı ürünün satıcıları: aralık dar olmalı. Metin aramasında aynı ürün
    # 800-1.766 TL gibi iki kata yakın bir banda düşüyordu.
    assert q.max / q.min < 1.3
    assert q.median == 1625
    assert q.query == "[görsel eşleşme]"


def test_gorsel_eslesme_metin_sorgusunun_onune_gecer(monkeypatch):
    quote = serpapi_client.MarketQuote(min=1300, max=2280, median=1655,
                                       sample_size=18, query="[görsel eşleşme]")
    monkeypatch.setattr(serpapi_client, "lens_prices", lambda *a, **k: quote)
    monkeypatch.setattr(serpapi_client, "search_prices",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("metne düşülmemeli")))

    fiyat = pps.resolve(analiz(), ayarlar(), image_bytes=b"sahte-jpeg")

    assert fiyat.basis is ProductPriceBasis.EXACT
    assert fiyat.source == "google_lens"
    # Tam eşleşmede tek tutar medyandır: aynı ürünün tipik raf fiyatı.
    assert fiyat.point == 1655


def test_gorsel_yoksa_metin_sorgusuna_dusulur(monkeypatch):
    """Clarification turlarında fotoğraf elimizde yok (oturumda saklanmıyor)."""
    monkeypatch.setattr(serpapi_client, "lens_prices",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("çağrılmamalı")))
    monkeypatch.setattr(serpapi_client, "search_prices", lambda *a, **k: None)

    fiyat = pps.resolve(analiz(brand="BOA", confidence="medium"), ayarlar())

    assert fiyat.basis is ProductPriceBasis.BRAND


def test_lens_kapaliyken_gorsel_yuklenmez():
    istekler: list = []
    ilanlar = [lens_ilan(f) for f in (1500, 1600, 1700)]
    s = Settings(serpapi_api_key="test-anahtar", serpapi_lens_enabled=False)

    assert serpapi_client.lens_prices(b"sahte", s, lens_arayan(ilanlar, yakala=istekler)) is None
    assert istekler == [], "kapalıyken hiçbir istek gitmemeli"


def test_yetersiz_gorsel_eslesmede_metne_dusulur():
    ilanlar = [lens_ilan(1500)]  # eşik 3

    assert serpapi_client.lens_prices(b"sahte", ayarlar(), lens_arayan(ilanlar)) is None


def test_lens_hatasi_akisi_dusurmez():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "sunucu hatası"})

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://serpapi.com")

    assert serpapi_client.lens_prices(b"sahte", ayarlar(), client) is None


# --- İzleyicide "bu rakam nereden geldi?" -------------------------------


def test_en_yakin_ilan_ize_baglantisiyla_yazilir():
    from app.services import trace

    ilanlar = [
        {"title": "Ucuz taklit", "price": {"extracted_value": 900, "currency": "₺"},
         "link": "https://ornek.test/ucuz", "source": "Pazar"},
        {"title": "BA0354 spor ayakkabı", "price": {"extracted_value": 1650, "currency": "₺"},
         "link": "https://ornek.test/ba0354", "source": "BOA Ayakkabı"},
        {"title": "Pahalı varyant", "price": {"extracted_value": 2400, "currency": "₺"},
         "link": "https://ornek.test/pahali", "source": "Butik"},
        {"title": "Orta", "price": {"extracted_value": 1700, "currency": "₺"},
         "link": "https://ornek.test/orta", "source": "Mağaza"},
    ]

    with trace.turn(enabled=True, text_provider="template", vlm_provider="mock"):
        q = serpapi_client.lens_prices(b"sahte", ayarlar(), lens_arayan(ilanlar))
        kayit = [p for p in trace.current().prompts if p.step == "price_lookup_lens"][0]

    # Medyan 1675 -> en yakın ilan 1650'lik olan.
    assert q.median == 1675
    assert kayit.closestMatch is not None
    assert kayit.closestMatch.price == 1650
    assert kayit.closestMatch.link == "https://ornek.test/ba0354"
    assert kayit.closestMatch.source == "BOA Ayakkabı"


def test_en_yakin_ilan_gosterilen_tutara_gore_secilir():
    from app.services.serpapi_client import Listing, closest_listing

    ilanlar = [Listing("ucuz", 100), Listing("hedefe yakın", 480), Listing("pahalı", 900)]

    assert closest_listing(ilanlar, 500).title == "hedefe yakın"
    assert closest_listing([], 500) is None
