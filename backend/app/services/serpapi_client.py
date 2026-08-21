"""Emsal fiyat araması — SerpAPI üzerinden Google Shopping (Türkiye).

Neden var: fotoğraftan fiyat tahmini modelin hafızasından çıkıyordu ve TL
fiyatları enflasyonla hızla eskidiği için sistematik olarak DÜŞÜK geliyordu.
Canlı kayıtta 1.500 TL'lik bir ayakkabı "600 – 1.200 TL" olarak sunuldu.
LLP çalışması (docs/arastirma.md § 1) aynı şeyi ölçüyor: yalnızca görselden
fiyatlama %14,3 kabul oranında kalıyor, emsal ilanlar eklenince %72'ye çıkıyor.
Bu modül o "emsal ilan" adımı.

İki sınır bilinçli:

- **Fotoğraf gönderilmez.** Yalnızca metin sorgusu gider ("beyaz siyah kalın
  taban spor ayakkabı"). Google Lens ile ters görsel arama daha isabetli
  olurdu ama görselin herkese açık bir URL'de barındırılmasını şart koşuyor;
  banka fotoğrafı için kabul edilebilir değil.
- **Az örneklemden persentil çıkarılmaz.** `serpapi_min_results` altındaki
  sonuç sayısında `None` döner ve fiyat kullanıcıya sorulur.

Aralık, ilan fiyatlarının 25-75. persentili. Aynı ölçü araç tablosunda da
kullanılıyor (`scripts/fiyat_tablosu_gercek_veriden_uret.py`); orada toplu
üretiliyor, burada çalışma anında.

İki ayrı arama var, çünkü iki evren farklı:

- `search_prices`         : perakende ürün · engine=google_shopping
- `search_listing_prices` : araç · engine=google + ilan sitesi süzgeci

Araçta Google Shopping KULLANILAMAZ: "Mercedes B Serisi 2017" sorgusu orada
bagaj havuzu (1.282 TL) ve polen filtresi (1.354 TL) döndürüyor — aracın
kendisi hiç görünmüyor. Aynı sorgu organik aramada sahibinden/arabam ilan
başlıklarını ve fiyatlarını getiriyor (1.296.250 TL, 1.499.900 TL …).
"""

from __future__ import annotations

import logging
import re
import statistics
import time
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field

import httpx

from app.config import Settings
from app.models.trace import PromptCall
from app.services import trace

logger = logging.getLogger(__name__)

#: Fiyat metninde TL işareti aranır. `gl=tr` ile sonuçlar TL gelir ama tek bir
#: dolar ilanı persentili bozmaya yeter — para birimi doğrulanmayan kayıt atılır.
_TRY_MARKERS = ("₺", "tl", "try")

#: Google Shopping bir üründe "1.234,56 TL" biçimini döndürür; `extracted_price`
#: alanı zaten float'tır, bu yalnızca güvenlik ağı.
_NUM_RE = re.compile(r"\d[\d.,\s]*")

#: Araç ilanı sayılan alan adları. Organik arama sonucu bu listede DEĞİLSE
#: fiyatı alınmaz: aynı sayfada "B-Serisi 235.500 TL'den başlayan fiyatlarla
#: yollara çıkıyor" diyen 2019 tarihli bir haber sitesi de dönüyor ve o tutar
#: bugünün 2. el bandını üçte birine çekiyor.
_ILAN_SITELERI = (
    "sahibinden.com", "arabam.com", "ikinciyeni.com", "otosor.com.tr",
    "vavacars.com", "carvak.com", "satisgaranti.com", "dod.com.tr",
    "garantiliaracim.com", "otokocikinciel.com", "tasit.com", "otoplus.com",
    "borusannext.com", "arabalar.com.tr",
)

#: İlan başlığı/özetindeki tutar: binlik ayraçlı TL. Ayraçsız sayı KASITLA
#: dışarıda — "B 180", "2017 model", "114.000 km" hepsi çıplak sayı.
_ILAN_TUTAR_RE = re.compile(r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?)\s*(?:TL|₺)", re.IGNORECASE)

#: Araç fiyatı sayılabilecek makul bant. Altı yedek parça ilanı, üstü
#: "2 aracın toplamı" gibi metin artıkları.
_ARAC_ALT, _ARAC_UST = 100_000.0, 30_000_000.0


@dataclass(frozen=True)
class MarketQuote:
    """Emsal ilanlardan türetilmiş fiyat aralığı."""

    min: float
    """25. persentil."""
    max: float
    """75. persentil."""
    median: float
    sample_size: int
    query: str
    examples: list[str] = field(default_factory=list)
    """Birkaç ilan başlığı — izleyici panelinde 'neye baktık' sorusunun cevabı."""


class SerpApiError(RuntimeError):
    """Arama başarısız. Çağıran yakalar ve statik tabloya düşer — akış durmaz."""

    def __init__(self, mesaj: str, *, gecici: bool = False) -> None:
        super().__init__(mesaj)
        self.gecici = gecici
        """Yeniden denemeye değer mi? (zaman aşımı, 429, 5xx)"""


#: Geçici sayılan HTTP kodları: kota/hız sınırı ve sunucu tarafı arızalar.
_GECICI_KODLAR = frozenset({408, 429, 500, 502, 503, 504})

#: Yeniden deneme sayısı ve bekleme. SerpAPI yalnızca BAŞARILI aramaları
#: sayıyor, dolayısıyla başarısız denemeler kotadan düşmüyor.
_DENEME = 3
_BEKLEME = (0.4, 1.2)


# --- Önbellek -----------------------------------------------------------
#
# Demo aynı fotoğrafları defalarca yüklüyor. Önbellek olmadan her tekrar
# ücretli bir çağrı; ayrıca sunum sırasında gereksiz gecikme.

_cache: OrderedDict[str, MarketQuote | None] = OrderedDict()


def reset_cache() -> None:
    """Testler ve ayar değişikliği için."""
    _cache.clear()


def _cache_get(key: str) -> tuple[bool, MarketQuote | None]:
    if key not in _cache:
        return False, None
    _cache.move_to_end(key)
    return True, _cache[key]


def _cache_put(key: str, value: MarketQuote | None, limit: int) -> None:
    _cache[key] = value
    _cache.move_to_end(key)
    while len(_cache) > max(limit, 1):
        _cache.popitem(last=False)


def _cache_key(kol: str, query: str) -> str:
    """Önbellek anahtarı kolu da taşır.

    İki arama aynı sözcükleri kullanabiliyor ("Mercedes B Serisi") ama farklı
    motorlara gidiyor; tek anahtar, ürün aramasının sonucunu araca (ya da
    tersini) servis ederdi.
    """
    return f"{kol}|{normalize_query(query)}"


def normalize_query(text: str) -> str:
    """Sorguyu önbellek anahtarına indirger: küçük harf, aksansız, tek boşluk."""
    lowered = text.casefold()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    stripped = stripped.replace("ı", "i").replace("ğ", "g").replace("ş", "s")
    return re.sub(r"\s+", " ", stripped).strip()


# --- Arama --------------------------------------------------------------


def search_prices(
    query: str,
    settings: Settings,
    client: httpx.Client | None = None,
) -> MarketQuote | None:
    """Perakende ürün için emsal aralığı (Google Shopping)."""
    return _ara(query, settings, client, kol="shopping")


def search_listing_prices(
    query: str,
    settings: Settings,
    client: httpx.Client | None = None,
) -> MarketQuote | None:
    """Araç için emsal aralığı — organik aramada ilan sitelerinin fiyatları.

    Google Shopping burada işe YARAMAZ (bkz. modül docstring'i): araç yerine
    yedek parça döndürüyor. Organik sonuçta sahibinden/arabam ilan sayfalarının
    başlık ve özetleri bugünün ilan fiyatlarını taşıyor; süzgeç
    `_ILAN_SITELERI` ile alan adı üzerinden yapılıyor.
    """
    return _ara(query, settings, client, kol="ilan")


def _ara(
    query: str,
    settings: Settings,
    client: httpx.Client | None,
    *,
    kol: str,
) -> MarketQuote | None:
    """İki kolun ortak gövdesi: sorgu denetimi, önbellek, hata yutma.

    None dönmesi hata değildir: "elimde emsal yok" demektir ve çağıran fiyatı
    kullanıcıya sorar. Uydurulmuş bir aralık dönmez.
    """
    query = (query or "").strip()
    if not query:
        _atlandi("Arama sorgusu üretilemedi", "sorgu yok", kol=kol)
        return None
    if not settings.serpapi_api_key:
        # İzleyiciye MUTLAKA yazılır. Eskiden burada yalnızca logger.info vardı:
        # anahtar yokken panelde hiçbir iz görünmüyor, adım hiç yokmuş gibi
        # duruyordu. Canlıda bu, "SerpAPI bağlı ama fiyat bulamıyor" gibi
        # okundu; oysa arama hiç yapılmamıştı (çalışan sunucu .env'i yeniden
        # okumamıştı). Atlanan adım da bir adımdır.
        logger.info("SERPAPI_API_KEY yok; emsal araması atlandı.")
        _atlandi("SERPAPI_API_KEY tanımlı değil", "anahtar yok", query, kol=kol)
        return None

    etiket = _ETIKET[kol]
    anahtar = _cache_key(kol, query)
    vardi, onbellekten = _cache_get(anahtar)
    if vardi:
        logger.info("Emsal araması önbellekten: '%s'", query)
        trace.step(etiket, f"'{query}' · önbellek")
        return onbellekten

    try:
        sonuc = _search(query, settings, client, kol=kol)
    except SerpApiError as exc:
        # Arama akışı DÜŞÜRMEZ: statik tabloya düşülür, fiyat kullanıcıya sorulur.
        logger.warning("Emsal araması başarısız (%s); statik tabloya düşülüyor.", exc)
        trace.step(etiket, f"başarısız — {exc}")
        return None

    _cache_put(anahtar, sonuc, settings.serpapi_cache_size)
    return sonuc


#: Kol -> (izleyici etiketi, SerpAPI motoru). İzleyicide iki arama ayrı
#: görünmeli: "ürün bulunamadı" ile "ilan bulunamadı" farklı sorunlar.
_ETIKET = {"shopping": "Emsal fiyat araması", "ilan": "Emsal ilan araması"}
_MOTOR = {"shopping": "google_shopping", "ilan": "google"}


def lens_prices(
    image_bytes: bytes,
    settings: Settings,
    client: httpx.Client | None = None,
) -> MarketQuote | None:
    """Tersine görsel aramayla AYNI ürünün ilanlarından fiyat aralığı.

    Metin sorgusu "benzer ürünlerin" aralığını veriyordu; ölçümde bu, ayrılmış
    örneklemde %64 kapsama ve ~%29 sapma demekti. Lens ürünün KENDİSİNİ buluyor:
    BOA BA0354 fotoğrafı için exact_matches ilk sayfada satıcının kendi ilanını
    1.500 TL ile döndürdü — gerçek fiyatın tam kendisi.

    Fotoğraf SerpAPI'ye yüklenir (herkese açık URL'de barındırma yok; dönen
    kimlik 10 dakikada düşer). Görsel zaten her turda Gemini'ye gidiyor, bu
    ikinci sağlayıcı. Kapatmak için SERPAPI_LENS_ENABLED=false.

    Bu ilanlar AYNI ürünün farklı satıcılarıdır; aralık bu yüzden metin
    aramasındaki geniş 10-90 yerine 25-75 persentilden üretilir — araç fiyat
    tablosundaki mantığın aynısı (orada da örneklem aynı marka+modeldi).
    """
    if not settings.serpapi_api_key or not settings.serpapi_lens_enabled:
        return None

    with trace.call(
        step_name="price_lookup_lens",
        label="Görsel eşleşme araması",
        provider="serpapi",
        model="google_lens",
        user_prompt="[fotoğraf yüklendi — tersine görsel arama]",
        payload={"engine": "google_lens", "type": "exact_matches",
                 "country": settings.serpapi_country, "hl": settings.serpapi_language,
                 "api_key": "<gizlendi>", "image": "<yüklenen görsel>"},
    ) as kayit:
        try:
            image_id = _upload(image_bytes, settings, client)
            govde = _lens(image_id, settings, client)
        except SerpApiError as exc:
            kayit.error = str(exc)
            kayit.note = "Görsel arama başarısız; metin sorgusuna düşülüyor."
            logger.warning("Lens araması başarısız (%s); metne düşülüyor.", exc)
            trace.step("Görsel eşleşme araması", f"başarısız — {exc}")
            return None

        ilanlar = govde.get("exact_matches") or govde.get("visual_matches") or []
        kayitlar = _extract_listings(ilanlar)
        fiyatlar = [k.price for k in kayitlar]
        basliklar = [k.title for k in kayitlar]

        if len(fiyatlar) < settings.serpapi_lens_min_results:
            kayit.response = (
                f"{len(ilanlar)} görsel eşleşme, {len(fiyatlar)} tanesi TL fiyatlı — "
                f"en az {settings.serpapi_lens_min_results} gerekiyor."
            )
            kayit.note = "Yetersiz eşleşme; metin sorgusuna düşülüyor."
            trace.step("Görsel eşleşme araması", "yetersiz eşleşme")
            return None

        # Aynı ürünün farklı satıcıları. Burada aralık "belirsizlik" değil,
        # gerçek satıcı farkı: kullanıcı bunlardan HERHANGİ birinden alabilir.
        # 25-75 denendi ve üreticinin kendi ilanını (en ucuz olan) kırpıyordu:
        # BOA BA0354'te gerçek fiyat 1.500 TL, alt sınır 1.511 TL çıkıyordu.
        # Yine de metin aramasından çok daha dar, çünkü ürünler aynı.
        sirali = sorted(fiyatlar)
        kesme = statistics.quantiles(sirali, n=10, method="inclusive")
        alinti = MarketQuote(
            min=round(kesme[0], 2),
            max=round(kesme[8], 2),
            median=round(statistics.median(fiyatlar), 2),
            sample_size=len(fiyatlar),
            query="[görsel eşleşme]",
            examples=basliklar[:3],
        )
        # Tam eşleşmede kullanıcıya gösterilen tutar MEDYANDIR
        # (bkz. ProductPriceRange.point); en yakın ilan ona göre seçilir.
        kayit.closestMatch = _as_match(closest_listing(kayitlar, alinti.median))
        kayit.response = (
            f"{alinti.sample_size} tam eşleşme · {alinti.min:,.0f} – {alinti.max:,.0f} TL "
            f"· medyan {alinti.median:,.0f} TL"
        )
        logger.info(
            "Lens araması: %d eşleşme, %.0f-%.0f TL.",
            alinti.sample_size, alinti.min, alinti.max,
        )
        trace.step("Görsel eşleşme araması", f"{alinti.sample_size} tam eşleşme")
        return alinti


def _upload(image_bytes: bytes, settings: Settings, client: httpx.Client | None) -> str:
    """Görseli SerpAPI Image API'ye yükler, geçici kimliği döner (10 dk ömürlü)."""
    import io

    kendi = client is None
    client = client or httpx.Client(
        base_url=settings.serpapi_base_url.rstrip("/"),
        timeout=settings.serpapi_timeout_seconds * 3,  # yükleme daha uzun sürer
    )
    try:
        r = client.post(
            "/image",
            data={"api_key": settings.serpapi_api_key},
            files={"image": ("foto.jpg", io.BytesIO(image_bytes), "image/jpeg")},
        )
        r.raise_for_status()
        govde = r.json()
    except httpx.HTTPStatusError as exc:
        kod = exc.response.status_code
        raise SerpApiError(f"görsel yüklenemedi: HTTP {kod}", gecici=kod in _GECICI_KODLAR) from exc
    except httpx.HTTPError as exc:
        raise SerpApiError(f"görsel yüklenemedi: {exc}", gecici=True) from exc
    except ValueError as exc:
        raise SerpApiError(f"yükleme yanıtı JSON değil: {exc}") from exc
    finally:
        if kendi:
            client.close()

    if not (image_id := govde.get("image_id")):
        raise SerpApiError(f"yükleme image_id döndürmedi: {str(govde)[:120]}")
    return image_id


def _lens(image_id: str, settings: Settings, client: httpx.Client | None) -> dict:
    params = {
        "engine": "google_lens",
        "type": "exact_matches",
        "image_id": image_id,
        "country": settings.serpapi_country,
        "hl": settings.serpapi_language,
        "api_key": settings.serpapi_api_key,
    }
    return _get_retry(params, settings, client)


def _atlandi(
    sebep: str, detay: str, query: str | None = None, *, kol: str = "shopping"
) -> None:
    """Yapılmayan aramayı izleyiciye "gönderilmedi" olarak kaydeder.

    `MockVLMClient._record` ile aynı desen: adımın atlandığı, atlanmadığı kadar
    görünür olmalı. Aksi hâlde eksik yapılandırma "model bulamadı" gibi okunuyor.
    """
    trace.step(_ETIKET[kol], f"atlandı — {detay}")
    trace.record(
        PromptCall(
            step="price_lookup",
            label=_ETIKET[kol],
            provider="serpapi",
            model=_MOTOR[kol],
            sent=False,
            userPrompt=query,
            note=f"Arama yapılmadı: {sebep}. Fiyat kullanıcıya sorulacak.",
        )
    )


def _search(
    query: str, settings: Settings, client: httpx.Client | None, *, kol: str
) -> MarketQuote | None:
    etiket, motor = _ETIKET[kol], _MOTOR[kol]
    params = {
        "engine": motor,
        "q": query,
        "gl": settings.serpapi_country,
        "hl": settings.serpapi_language,
        "google_domain": f"google.com.{settings.serpapi_country}",
        "api_key": settings.serpapi_api_key,
    }
    if kol == "ilan":
        # Organik arama sayfa başına 10 sonuç döndürür ve bunların yalnızca bir
        # kısmı ilan sitesi. Ürün tarafındaki 60 kartlık Shopping sayfasının
        # aksine burada örneklem baştan dar; sayfayı genişletmek şart.
        params["num"] = "20"

    with trace.call(
        step_name="price_lookup",
        label=etiket,
        provider="serpapi",
        model=motor,
        user_prompt=query,
        payload={**params, "api_key": "<gizlendi>"},
    ) as kayit:
        govde = _get_retry(params, settings, client, kayit)
        if kol == "ilan":
            ham = govde.get("organic_results") or []
            kayitlar = _extract_listing_records(ham)
            asgari = settings.serpapi_vehicle_min_results
        else:
            ham = govde.get("shopping_results") or []
            kayitlar = _extract_listings(ham)
            asgari = settings.serpapi_min_results
        fiyatlar = [k.price for k in kayitlar]
        basliklar = [k.title for k in kayitlar]

        if len(fiyatlar) < asgari:
            kayit.response = (
                f"{len(ham)} sonuç döndü, {len(fiyatlar)} tanesi TL fiyatlı — "
                f"en az {asgari} gerekiyor. Aralık üretilmedi."
            )
            kayit.note = "Yetersiz örneklem: fiyat kullanıcıya sorulacak."
            logger.info(
                "Emsal araması yetersiz örneklem: '%s' -> %d ilan.", query, len(fiyatlar)
            )
            trace.step(etiket, f"'{query}' · yetersiz örneklem")
            return None

        alt, ust = _quartiles(fiyatlar)
        alinti = MarketQuote(
            min=alt,
            max=ust,
            median=round(statistics.median(fiyatlar), 2),
            sample_size=len(fiyatlar),
            query=query,
            examples=basliklar[:3],
        )
        # Metin aramasında gösterilen tutar aralığın ORTASI (ProductPriceRange.point).
        kayit.closestMatch = _as_match(closest_listing(kayitlar, (alinti.min + alinti.max) / 2))
        kayit.response = (
            f"{alinti.sample_size} ilan · 25-75. persentil "
            f"{alinti.min:,.0f} – {alinti.max:,.0f} TL · medyan {alinti.median:,.0f} TL"
        )
        logger.info(
            "Emsal araması: '%s' -> %d ilan, %.0f-%.0f TL.",
            query, alinti.sample_size, alinti.min, alinti.max,
        )
        trace.step(etiket, f"'{query}' · {alinti.sample_size} ilan")
        return alinti


def _get_retry(
    params: dict, settings: Settings, client: httpx.Client | None, kayit=None
) -> dict:
    """Geçici hatalarda yeniden dener.

    Ölçümde bu adım sessizce en çok kaybettiğimiz yerdi: on vakalık bir koşuda
    üçü geçici hatayla düştü ve fiyat "bir spor ayakkabının" kategori aralığına
    geriledi. Kullanıcıya bu, ajanın fiyat bilemediği gibi görünüyordu; oysa
    arama hiç tamamlanmamıştı. Aynı sorgular saniyeler sonra 40 ilan döndürüyor.

    Başarısız denemeler SerpAPI kotasından DÜŞMEZ (yalnızca başarılı aramalar
    sayılır), dolayısıyla yeniden deneme bedava.
    """
    son: SerpApiError | None = None
    for deneme in range(_DENEME):
        try:
            return _get(params, settings, client)
        except SerpApiError as exc:
            son = exc
            if not exc.gecici or deneme == _DENEME - 1:
                raise
            bekle = _BEKLEME[min(deneme, len(_BEKLEME) - 1)]
            logger.info(
                "Emsal araması geçici hata (%s); %.1f sn sonra yeniden (%d/%d).",
                exc, bekle, deneme + 2, _DENEME,
            )
            if kayit is not None:
                kayit.note = f"{deneme + 1}. deneme başarısız ({exc}); yeniden denendi."
            time.sleep(bekle)
    raise son  # type: ignore[misc]


def _get(params: dict, settings: Settings, client: httpx.Client | None) -> dict:
    kendi = client is None
    client = client or httpx.Client(
        base_url=settings.serpapi_base_url.rstrip("/"),
        timeout=settings.serpapi_timeout_seconds,
    )
    try:
        response = client.get("/search.json", params=params)
        response.raise_for_status()
        govde = response.json()
    except httpx.TimeoutException as exc:
        raise SerpApiError(
            f"arama {settings.serpapi_timeout_seconds:.0f} saniyede yanıt vermedi",
            gecici=True,
        ) from exc
    except httpx.HTTPStatusError as exc:
        kod = exc.response.status_code
        raise SerpApiError(f"HTTP {kod}", gecici=kod in _GECICI_KODLAR) from exc
    except httpx.HTTPError as exc:
        raise SerpApiError(f"ulaşılamadı: {exc}", gecici=True) from exc
    except ValueError as exc:
        raise SerpApiError(f"yanıt JSON değil: {exc}") from exc
    finally:
        if kendi:
            client.close()

    if hata := govde.get("error"):
        raise SerpApiError(str(hata)[:160])
    return govde


@dataclass(frozen=True)
class Listing:
    """Ayıklanmış tek ilan."""

    title: str
    price: float
    link: str | None = None
    source: str | None = None


def closest_listing(ilanlar: list[Listing], hedef: float) -> Listing | None:
    """Verilen tutara fiyatı en yakın ilan.

    İzleyicide "bu rakam nereden geldi?" sorusunu cevaplar: aralık bir
    istatistik, bu ise ona karşılık gelen gerçek ürün. Metin sorgusu alakasız
    bir şey bulduysa burada tek bakışta görülür.
    """
    return min(ilanlar, key=lambda i: abs(i.price - hedef), default=None)


def _as_match(ilan: Listing | None):
    from app.models.trace import PriceMatch

    if ilan is None:
        return None
    return PriceMatch(
        title=ilan.title[:160], price=ilan.price, link=ilan.link, source=ilan.source
    )


def _extract_prices(ilanlar: list[dict]) -> tuple[list[float], list[str]]:
    """Geriye uyumluluk sarmalayıcısı: yalnızca fiyat ve başlık."""
    kayitlar = _extract_listings(ilanlar)
    return [k.price for k in kayitlar], [k.title for k in kayitlar]


def _extract_listings(ilanlar: list[dict]) -> list[Listing]:
    """İlan listesinden TL fiyatlı kayıtları ayıklar.

    Para birimi doğrulanamayan kayıt ATILIR: `gl=tr` çoğunlukla TL döndürür ama
    araya giren tek bir dolar ilanı persentili bozar.
    """
    kayitlar: list[Listing] = []

    for ilan in ilanlar:
        if not isinstance(ilan, dict):
            continue

        # İki biçim var: Shopping düz metin ("1.500,00 TL") + extracted_price,
        # Lens ise sözlük ({"value": "₺1.500", "extracted_value": 1500, ...}).
        ham = ilan.get("price")
        if isinstance(ham, dict):
            etiket = str(ham.get("value") or "") + str(ham.get("currency") or "")
            deger = ham.get("extracted_value")
        else:
            etiket = str(ham or "")
            deger = ilan.get("extracted_price")

        if not any(m in etiket.casefold() for m in _TRY_MARKERS):
            continue
        if not isinstance(deger, (int, float)):
            deger = _parse_try(etiket)
        if deger is None or deger <= 0:
            continue

        kayitlar.append(
            Listing(
                title=str(ilan.get("title") or "(başlıksız ilan)"),
                price=float(deger),
                # Lens `link`, Shopping `product_link`/`link` kullanıyor.
                link=ilan.get("link") or ilan.get("product_link"),
                source=ilan.get("source") or ilan.get("seller"),
            )
        )

    return kayitlar


def _extract_listing_prices(sonuclar: list[dict]) -> tuple[list[float], list[str]]:
    """Geriye uyumluluk sarmalayıcısı: yalnızca fiyat ve başlık."""
    kayitlar = _extract_listing_records(sonuclar)
    return [k.price for k in kayitlar], [k.title for k in kayitlar]


def _extract_listing_records(sonuclar: list[dict]) -> list[Listing]:
    """Organik arama sonuçlarından araç ilanı fiyatlarını ayıklar.

    Üç süzgeç birden çalışır, üçü de ölçümde gerekli çıktı:

    1. **Alan adı**: sonuç bir ilan sitesinden değilse atlanır. Aksi hâlde
       "B-Serisi 235.500 TL'den başlayan fiyatlarla" diyen 2019 tarihli haber
       yazısı bugünün bandını üçte birine çekiyor.
    2. **Makul bant**: 100.000 – 30.000.000 TL dışı atılır. Aynı sayfada
       "1.282,50 TL bagaj havuzu" gibi aksesuar fiyatları geçebiliyor.
    3. **Tekrar**: aynı tutar birden fazla kez sayılmaz. Google aynı ilan
       sayfasını iki farklı sonuç satırıyla döndürebiliyor (ölçümde
       1.360.000 ve 1.296.250 iki kez geldi) ve tekrar persentili o ilana
       doğru kaydırıyor.
    """
    kayitlar: list[Listing] = []
    gorulen: set[float] = set()

    for sonuc in sonuclar:
        if not isinstance(sonuc, dict):
            continue
        adres = str(sonuc.get("displayed_link") or sonuc.get("link") or "").casefold()
        if not any(site in adres for site in _ILAN_SITELERI):
            continue

        parcalar = [str(sonuc.get(alan) or "") for alan in ("title", "snippet")]
        parcalar += [str(k) for k in (sonuc.get("snippet_highlighted_words") or [])]
        metin = " ".join(parcalar)

        for ham in _ILAN_TUTAR_RE.findall(metin):
            deger = _parse_try(ham)
            if deger is None or not (_ARAC_ALT <= deger <= _ARAC_UST):
                continue
            if deger in gorulen:
                continue
            gorulen.add(deger)
            kayitlar.append(
                Listing(
                    title=str(sonuc.get("title") or "(başlıksız ilan)"),
                    price=deger,
                    link=sonuc.get("link"),
                    source=sonuc.get("displayed_link"),
                )
            )

    return kayitlar


def _parse_try(etiket: str) -> float | None:
    """'1.234,56 TL' -> 1234.56. `extracted_price` yoksa güvenlik ağı."""
    eslesme = _NUM_RE.search(etiket)
    if not eslesme:
        return None
    ham = eslesme.group().replace(" ", "").replace(".", "").replace(",", ".").strip(".")
    try:
        return float(ham)
    except ValueError:
        return None


def _quartiles(fiyatlar: list[float]) -> tuple[float, float]:
    """25. ve 75. persentil — her iki kol için.

    Araçta örneklem AYNI marka + model + model yılının ilanları, yani araç
    tablosundaki ölçünün canlı hâli (bkz.
    scripts/fiyat_tablosu_gercek_veriden_uret.py). Dar tutmak, hasar kayıtlı /
    rekor kilometreli uç ilanları bandın dışında bırakıyor.

    **Üründe bir süre 10-90 kullanıldı, sonra buraya geri dönüldü.** Kayda
    geçsin diye ölçüm duruyor: 10-90'a geçiş, 25-75'in ayrılmış örneklemde
    yalnızca %36 kapsama vermesi üzerine yapılmıştı — örneklem "benzer
    ürünler" olduğu için dağılım geniş ve dar bant gerçek fiyatı sık
    ıskalıyordu. 10-90 kapsamayı yükseltti ama bandı da öyle açtı ki
    kullanıcıya çıpa olmaktan çıktı; ürün kararı dar bant yönünde verildi.

    Bu bir DENGE, doğru/yanlış değil: kapsama düşer, bandın bilgi değeri
    artar. Ölçümü tekrarlamak için: `backend/scripts/fiyat_isabet_olc.py`.
    """
    sirali = sorted(fiyatlar)
    kesme = statistics.quantiles(sirali, n=4, method="inclusive")
    return round(kesme[0], 2), round(kesme[2], 2)
