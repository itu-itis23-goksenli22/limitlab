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
    """Sorgu için emsal fiyat aralığı üretir; üretilemezse None.

    None dönmesi hata değildir: "elimde emsal yok" demektir ve çağıran fiyatı
    kullanıcıya sorar. Uydurulmuş bir aralık dönmez.
    """
    query = (query or "").strip()
    if not query:
        _atlandi("Arama sorgusu üretilemedi", "sorgu yok")
        return None
    if not settings.serpapi_api_key:
        # İzleyiciye MUTLAKA yazılır. Eskiden burada yalnızca logger.info vardı:
        # anahtar yokken panelde hiçbir iz görünmüyor, adım hiç yokmuş gibi
        # duruyordu. Canlıda bu, "SerpAPI bağlı ama fiyat bulamıyor" gibi
        # okundu; oysa arama hiç yapılmamıştı (çalışan sunucu .env'i yeniden
        # okumamıştı). Atlanan adım da bir adımdır.
        logger.info("SERPAPI_API_KEY yok; emsal araması atlandı.")
        _atlandi("SERPAPI_API_KEY tanımlı değil", "anahtar yok", query)
        return None

    anahtar = normalize_query(query)
    vardi, onbellekten = _cache_get(anahtar)
    if vardi:
        logger.info("Emsal araması önbellekten: '%s'", query)
        trace.step("Emsal fiyat araması", f"'{query}' · önbellek")
        return onbellekten

    try:
        sonuc = _search(query, settings, client)
    except SerpApiError as exc:
        # Arama akışı DÜŞÜRMEZ: statik tabloya düşülür, fiyat kullanıcıya sorulur.
        logger.warning("Emsal araması başarısız (%s); statik tabloya düşülüyor.", exc)
        trace.step("Emsal fiyat araması", f"başarısız — {exc}")
        return None

    _cache_put(anahtar, sonuc, settings.serpapi_cache_size)
    return sonuc


def _atlandi(sebep: str, detay: str, query: str | None = None) -> None:
    """Yapılmayan aramayı izleyiciye "gönderilmedi" olarak kaydeder.

    `MockVLMClient._record` ile aynı desen: adımın atlandığı, atlanmadığı kadar
    görünür olmalı. Aksi hâlde eksik yapılandırma "model bulamadı" gibi okunuyor.
    """
    trace.step("Emsal fiyat araması", f"atlandı — {detay}")
    trace.record(
        PromptCall(
            step="price_lookup",
            label="Emsal fiyat araması",
            provider="serpapi",
            model="google_shopping",
            sent=False,
            userPrompt=query,
            note=f"Arama yapılmadı: {sebep}. Fiyat kullanıcıya sorulacak.",
        )
    )


def _search(
    query: str, settings: Settings, client: httpx.Client | None
) -> MarketQuote | None:
    params = {
        "engine": "google_shopping",
        "q": query,
        "gl": settings.serpapi_country,
        "hl": settings.serpapi_language,
        "google_domain": f"google.com.{settings.serpapi_country}",
        "api_key": settings.serpapi_api_key,
    }

    with trace.call(
        step_name="price_lookup",
        label="Emsal fiyat araması",
        provider="serpapi",
        model="google_shopping",
        user_prompt=query,
        payload={**params, "api_key": "<gizlendi>"},
    ) as kayit:
        govde = _get_retry(params, settings, client, kayit)
        ilanlar = govde.get("shopping_results") or []
        fiyatlar, basliklar = _extract_prices(ilanlar)

        if len(fiyatlar) < settings.serpapi_min_results:
            kayit.response = (
                f"{len(ilanlar)} ilan döndü, {len(fiyatlar)} tanesi TL fiyatlı — "
                f"en az {settings.serpapi_min_results} gerekiyor. Aralık üretilmedi."
            )
            kayit.note = "Yetersiz örneklem: fiyat kullanıcıya sorulacak."
            logger.info(
                "Emsal araması yetersiz örneklem: '%s' -> %d ilan.", query, len(fiyatlar)
            )
            trace.step("Emsal fiyat araması", f"'{query}' · yetersiz örneklem")
            return None

        alt, ust = _percentiles(fiyatlar)
        alinti = MarketQuote(
            min=alt,
            max=ust,
            median=round(statistics.median(fiyatlar), 2),
            sample_size=len(fiyatlar),
            query=query,
            examples=basliklar[:3],
        )
        kayit.response = (
            f"{alinti.sample_size} ilan · 25-75. persentil "
            f"{alinti.min:,.0f} – {alinti.max:,.0f} TL · medyan {alinti.median:,.0f} TL"
        )
        logger.info(
            "Emsal araması: '%s' -> %d ilan, %.0f-%.0f TL.",
            query, alinti.sample_size, alinti.min, alinti.max,
        )
        trace.step(
            "Emsal fiyat araması", f"'{query}' · {alinti.sample_size} ilan"
        )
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


def _extract_prices(ilanlar: list[dict]) -> tuple[list[float], list[str]]:
    """İlan listesinden TL fiyatlarını ve başlıklarını ayıklar.

    Para birimi doğrulanamayan kayıt ATILIR: `gl=tr` çoğunlukla TL döndürür ama
    araya giren tek bir dolar ilanı persentili bozar.
    """
    fiyatlar: list[float] = []
    basliklar: list[str] = []

    for ilan in ilanlar:
        if not isinstance(ilan, dict):
            continue
        etiket = str(ilan.get("price") or "")
        if not any(m in etiket.casefold() for m in _TRY_MARKERS):
            continue

        deger = ilan.get("extracted_price")
        if not isinstance(deger, (int, float)):
            deger = _parse_try(etiket)
        if deger is None or deger <= 0:
            continue

        fiyatlar.append(float(deger))
        if baslik := ilan.get("title"):
            basliklar.append(str(baslik))

    return fiyatlar, basliklar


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


def _percentiles(fiyatlar: list[float]) -> tuple[float, float]:
    """10. ve 90. persentil.

    Başlangıçta araç tablosundaki gibi 25-75 kullanılıyordu, ama iki ölçüm bunun
    yanlış istatistik olduğunu gösterdi: 25-75 BENZER ürünlerin ortadaki yarısını
    kapsıyor, aradığımız ürünün fiyatını değil. Ayrılmış örneklemde gerçek fiyat
    aralığın yalnızca %36'sında kalıyordu — kullanıcıya dar ama yanlış bir aralık
    gösteriliyordu.

    Araç tablosunda 25-75 doğruydu çünkü orada örneklem AYNI marka+modelin
    ilanlarıydı. Burada örneklem "benzer ürünler"; dağılım çok daha geniş.
    Uç ilanlar (tek bir bağcık, yanlış kategoriye düşmüş lüks ürün) yine
    dışarıda kalsın diye min/max değil persentil kullanılmaya devam ediliyor.
    """
    sirali = sorted(fiyatlar)
    kesme = statistics.quantiles(sirali, n=10, method="inclusive")
    return round(kesme[0], 2), round(kesme[8], 2)
