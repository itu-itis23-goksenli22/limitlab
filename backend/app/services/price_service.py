"""Araç fiyat servisi.

Kaynak sırası (`resolve`):

0. **Canlı emsal ilan araması** (SerpAPI · organik arama + ilan sitesi süzgeci)
   -> `MARKET`. Sorgu marka + model + **MODEL YILI** içerir. En iyi dayanak bu:
   tek bir model yılına ait, bugünün ilanlarından.
1. `contracts/price-data/vehicle_prices.json` — script'le önceden üretilmiş tablo.
   Kayıtların bir kısmı gerçek ilan verisinden (Kaggle, ~53.500 ilan; marka+model
   bazında 25-75. persentil), geri kalanı model tahmini. Her kaydın `source`
   alanı hangisi olduğunu söyler.
2. Koddaki çekirdek tablo — JSON yoksa ya da bir modeli kapsamıyorsa.

**Tablo neden tek başına yetmiyor.** Tablonun anahtarı marka+model; model yılı
yok. Oysa 2. el fiyatını en çok belirleyen şey model yılı: aynı model on yıl
boyunca satılıyor ve fiyatı üç katına kadar açılıyor. Canlı kayıtta
(logs/limitini-sohbet-20260821-1209.json) 2017 model, 1.500.000 TL'lik bir
Mercedes-Benz B-Class'a tablodaki "Mercedes - Benz B" satırı yüzünden
"720.000 – 1.051.000 TL" dendi. O satır yanlış hesaplanmış değil; 2005-2018
arası bütün B-Class ilanlarının 25-75. persentili ve bandın ağırlığını en eski
kasalar veriyor. Marka+model anahtarıyla bu düzeltilemez — yıl, sorgunun
kendisine girmek zorunda.

Aynı araca düşen kayıtlar **birleştirilir**, biri diğerini ezmez: 2. el bandını
gerçek ilan verisi belirler, sıfır bandı yalnızca tahmin katmanında olduğu için
oradan korunur (bkz. `_birlestir`).

Anahtar üretimi tek bir yerde: `canonical_key`. İki katman marka ve modeli
farklı yazıyor — ilan seti "Mercedes - Benz" + "B", tahmin katmanı ve VLM
"Mercedes-Benz" + "B-Class". Ham normalleştirme bunları üç ayrı anahtara
bölüyordu: Mercedes-Benz B-Class canlıda "elimde fiyat verisi yok" alıyordu,
oysa tabloda 720.000-1.051.000 TL'lik gerçek ilan satırı duruyordu.

Kullanıcıya her zaman "tahmini aralık" olarak sunulur (halüsinasyon yönetimi
kuralı: tek fiyat değil aralık + kullanıcı doğrulaması).

**Bilinmeyen model uydurulmaz.** Marka/model tabloda yoksa gövde tipinin kaba
aralığı döner ama `basis=CATEGORY` ile işaretlenir; orchestrator bunu "bu aracın
fiyatı" diye sunmaz, kullanıcıya sorar. Önceden bu ayrım yoktu ve Tofaş Murat 131
fotoğrafı "sıfır 1.800.000 – 3.200.000 TL" alıyordu — o rakamlar "bir sedan"ın
rakamlarıydı, o aracın değil.

Üretimi biten modellerin sıfır fiyatı **yoktur**: newMin/newMax null kalır ve
sıfır/2. el sorusu hiç sorulmaz.

Dayanağı ne olursa olsun tutar kullanıcıya **doğrulatılır** (bkz.
`flow.vehicle_next_step`). Aralık bir çıpadır; kilometre, hasar kaydı ve
donanım fotoğraftan okunamaz.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.models.vehicle import PriceBasis, PriceRange, VehicleAnalysis, VehicleCategory

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelPrice:
    """Bir marka+model için bilinen fiyat aralıkları (TL)."""

    used_min: float
    used_max: float
    new_min: float | None = None
    new_max: float | None = None
    production_ended: int | None = None
    """Üretimin bittiği yıl. Doluysa sıfır fiyatı yoktur — o araç showroom'da yok."""
    source: str = "mock"
    """'gercek_ilan' ise aralık gerçek ilan verisinden türetilmiştir."""

    @property
    def in_production(self) -> bool:
        return self.production_ended is None


#: Koddaki çekirdek tablo. Üretilmiş JSON bunun üzerine biner.
_MODEL_PRICES: dict[tuple[str, str], ModelPrice] = {
    ("bmw", "3 series"): ModelPrice(1_600_000, 3_200_000, 3_450_000, 4_250_000),
    ("bmw", "5 series"): ModelPrice(2_400_000, 5_100_000, 5_900_000, 7_400_000),
    ("bmw", "x5"): ModelPrice(3_500_000, 7_800_000, 8_200_000, 10_500_000),
    ("toyota", "corolla"): ModelPrice(850_000, 1_800_000, 1_900_000, 2_400_000),
    ("toyota", "c-hr"): ModelPrice(1_200_000, 2_300_000, 2_450_000, 3_000_000),
    ("renault", "clio"): ModelPrice(550_000, 1_150_000, 1_300_000, 1_650_000),
    ("renault", "megane"): ModelPrice(700_000, 1_500_000, 1_700_000, 2_150_000),
    ("volkswagen", "golf"): ModelPrice(900_000, 1_950_000, 2_100_000, 2_700_000),
    ("volkswagen", "passat"): ModelPrice(1_300_000, 2_900_000, 3_100_000, 3_900_000),
    ("fiat", "egea"): ModelPrice(500_000, 1_050_000, 1_150_000, 1_500_000),
    ("honda", "civic"): ModelPrice(950_000, 2_100_000, 2_300_000, 2_900_000),
    ("mercedes", "c-class"): ModelPrice(1_800_000, 3_800_000, 4_100_000, 5_200_000),
    ("audi", "a3"): ModelPrice(1_400_000, 2_800_000, 3_000_000, 3_700_000),
    # --- Üretimi biten Türk klasikleri: sıfırı YOK -------------------------
    # İlan veri setinde yeterli örneklem yok; demo fotoğraflarında sık çıkıyorlar
    # ve tabloda olmadıkları için "bir sedan" rakamlarına düşüyorlardı.
    ("tofas", "murat 131"): ModelPrice(120_000, 450_000, production_ended=2002),
    ("tofas", "sahin"): ModelPrice(140_000, 400_000, production_ended=2007),
    ("tofas", "dogan"): ModelPrice(150_000, 450_000, production_ended=2002),
    ("tofas", "kartal"): ModelPrice(150_000, 420_000, production_ended=2002),
    ("tofas", "murat 124"): ModelPrice(200_000, 600_000, production_ended=1994),
}

#: Model bilinmiyorsa gövde tipine göre kaba aralık — yalnızca İPUCU olarak.
#: Kullanıcıya "bu aracın fiyatı" diye sunulmaz (bkz. PriceBasis.CATEGORY).
#:
#: Bantlar daraltıldı: 2. el tarafı 2,75-3,50 kat genişlikteydi (SUV'da
#: 1.000.000 - 3.500.000 TL). O genişlikte bir ipucu soruyu kolaylaştırmıyor,
#: yalnızca ekranı dolduruyor — "kabaca 1 ile 3,5 milyon arası" diyen bir cümle
#: kullanıcıya hiçbir şey söylemez. Her bandın GEOMETRİK ORTASI korunarak
#: sıfır 1,5 kat, 2. el 1,9 kat genişliğe çekildi: tahminin kendisi değişmedi,
#: yalnızca etrafındaki belirsizlik payı gerçekçi bir yere indi.
_CATEGORY_PRICES: dict[VehicleCategory, tuple[float, float, float, float]] = {
    VehicleCategory.HATCHBACK: (1_250_000, 1_900_000, 600_000, 1_150_000),
    VehicleCategory.SEDAN: (1_950_000, 2_950_000, 950_000, 1_750_000),
    VehicleCategory.STATION_WAGON: (2_150_000, 3_200_000, 1_050_000, 1_950_000),
    VehicleCategory.SUV: (2_900_000, 4_350_000, 1_350_000, 2_600_000),
    VehicleCategory.COUPE: (3_450_000, 5_200_000, 1_600_000, 3_000_000),
    VehicleCategory.PICKUP: (2_350_000, 3_550_000, 1_100_000, 2_100_000),
    VehicleCategory.VAN: (2_000_000, 3_000_000, 950_000, 1_850_000),
}

#: Marka biliniyor ama model bilinmiyorsa kategori aralığına uygulanacak çarpan
_BRAND_MULTIPLIERS: dict[str, float] = {
    "bmw": 1.6,
    "mercedes": 1.6,
    "audi": 1.5,
    "volkswagen": 1.15,
    "honda": 1.05,
    "toyota": 1.05,
    "renault": 0.85,
    "fiat": 0.8,
    "dacia": 0.75,
    # Lüks / spor segment: model bilinmediğinde bile kategori aralığı bu
    # markalar için fena halde düşük kalıyordu (çarpansız = 1.0). Kaba ama
    # "Porsche'yi Renault fiyatına göstermek"ten çok daha doğru.
    "porsche": 4.5,
    "ferrari": 12.0,
    "lamborghini": 12.0,
    "bentley": 12.0,
    "maserati": 4.0,
    "land rover": 3.2,
    "jaguar": 2.6,
    "volvo": 1.8,
    "tesla": 1.6,
    # Eski / üretimi durmuş yerli klasikler: çarpansız (1.0) kategori aralığı
    # bunları modern sıfır sedan parasına fiyatlandırıyordu (örn. Tofaş Murat 131
    # canlıda 120.000-450.000 TL yerine milyonlarca TL gösteriyordu).
    # Tabloda satırı olan Tofaş modelleri zaten oradan gelir; bu çarpan tabloda
    # olmayan diğer modeller için güvenlik ağı.
    "tofaş": 0.3,
    "tofas": 0.3,
}

#: Modelin söylediği marka adı -> tablodaki anahtar. Murat 131 bir Fiat 131
#: lisans üretimi; model "Fiat", "Tofaş" ya da "Murat" diyebilir.
_BRAND_ALIASES: dict[str, str] = {
    "tofas": "tofas",
    "tofas fiat": "tofas",
    "murat": "tofas",
    "sahin": "tofas",
    "mercedes-benz": "mercedes",
    "vw": "volkswagen",
    "wolkswagen": "volkswagen",
}

#: Model adı varyasyonları -> tablodaki anahtar.
#:
#: "3 Serisi"/"3 Series", "C-Class"/"C" gibi seri-sözcüğü farkları BURADA
#: DEĞİL, `_GENERIC_MODEL_WORDS` ile yapısal olarak çözülür — o sözcükler
#: anahtardan düşer. Elle alias yalnızca sözcük düşürmenin çözemediği adlar
#: için: kısaltmalar ve lisans üretimi model adları.
_MODEL_ALIASES: dict[str, str] = {
    "131": "murat 131",
    "murat131": "murat 131",
    "murat 131 sln": "murat 131",
    "124": "murat 124",
    "chr": "c-hr",
}

def _resolve_table_path(yol_ayari: str) -> Path:
    """Fiyat tablosunun yolunu çözer — `CONTRACTS_DIR` kaçış kapısına saygı duyarak.

    Burada eskiden sabit `parents[3]` vardı; `config._find_contracts_dir()` tam
    olarak bunu ortadan kaldırmak için yazılmıştı (backend tek başına
    paketlenince depo düzeni kayboluyor). İki kök ayrı ayrı hesaplanınca
    promptlar bulunuyor ama fiyat tablosu sessizce bulunamıyordu: hata değil,
    yalnızca bir `logger.info` ve 14 satırlık çekirdek tabloya düşüş.
    """
    from app.config import CONTRACTS_DIR

    yol = Path(yol_ayari)
    if yol.is_absolute():
        return yol
    # Ayar "contracts/..." ile başlıyorsa kökü CONTRACTS_DIR'in üstünden alırız.
    if yol.parts and yol.parts[0] == CONTRACTS_DIR.name:
        return CONTRACTS_DIR.parent / yol
    return CONTRACTS_DIR / yol


def _norm(value: str | None) -> str:
    """Küçük harf + Türkçe aksan sadeleştirme + fazla boşluk temizliği.

    'Tofaş' ile 'tofas', 'Murat  131' ile 'murat 131' aynı anahtara düşmeli.
    Üretilmiş JSON'daki anahtarlar da bu fonksiyondan geçirilir.
    """
    if not value:
        return ""
    lowered = value.casefold()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    stripped = stripped.replace("ı", "i").replace("ğ", "g").replace("ş", "s")
    return re.sub(r"\s+", " ", stripped).strip()


#: Model adında gövde/seri belirten genel sözcükler. Tablo iki katmanlı ve iki
#: katman bunları farklı yazıyor: tahmin katmanı İngilizce ("B-Class",
#: "3 Series"), gerçek ilan katmanı ya çıplak ("B") ya da Türkçe ("3 Serisi").
#: Anahtardan düşürülünce üçü de aynı satıra gider.
_GENERIC_MODEL_WORDS = frozenset(
    {"class", "klasse", "sinif", "sinifi", "serisi", "series", "serie"}
)


def _strip_generic(value: str | None) -> str:
    """`_norm` + ayraç sadeleştirme + genel sözcüklerin düşürülmesi.

    Ayraç sadeleştirmesi hem markada hem modelde gerekiyor: ilan seti markayı
    "Mercedes - Benz" yazıyor, VLM "Mercedes-Benz" diyor, tahmin katmanı
    "Mercedes" diyor. Boşluklu/boşluksuz tire ayrımı üç yazımı üç ayrı
    anahtara bölüyordu.
    """
    sade = re.sub(r"\s*-\s*", " ", _norm(value))
    parcalar = [p for p in sade.split() if p not in _GENERIC_MODEL_WORDS]
    # Model adı tamamen genel sözcüklerden ibaretse ("Class") elde bir şey kalsın.
    return " ".join(parcalar) if parcalar else sade


#: Alias tabloları insanın okuyabileceği biçimde yazılıyor ("mercedes-benz");
#: anahtar üretiminde hem alias'ın kendisi hem aranan değer aynı sadeleştirmeden
#: geçmeli, yoksa alias hiç tutmaz.
_CANON_BRAND_ALIASES = {_strip_generic(k): _strip_generic(v) for k, v in _BRAND_ALIASES.items()}
_CANON_MODEL_ALIASES = {_strip_generic(k): _strip_generic(v) for k, v in _MODEL_ALIASES.items()}


def canonical_key(brand: str | None, model: str | None) -> tuple[str, str]:
    """Marka+model için tablo anahtarı — hem okurken hem tabloyu kurarken aynısı.

    Tabloyu üreten script de bunu kullanır (bkz.
    scripts/fiyat_tablosu_gercek_veriden_uret.py): iki katman aynı anahtarı
    üretmezse gerçek ilan verisi tahmin katmanının üstüne binemez, iki ayrı
    satır olarak kalır ve arama ikisini de ıskalar.
    """
    marka = _strip_generic(brand)
    marka = _CANON_BRAND_ALIASES.get(marka, marka)
    model_ = _strip_generic(model)
    return marka, _CANON_MODEL_ALIASES.get(model_, model_)


#: `source` değeri: aralık gerçek ilan dağılımından türetilmiş.
_GERCEK = "gercek_ilan"

#: `source` değeri: iki bant iki ayrı katmandan geliyor (2. el gerçek ilandan,
#: sıfır model tahmininden). Arayüz "gerçek ilan verisi" notunu iki bandın
#: altına birden yazdığı için karışığa o etiketi vermek yanıltıcı olurdu.
_KARMA = "karma"


def _oncelikli(*adaylar: ModelPrice) -> ModelPrice:
    """Gerçek ilan verisine dayanan katman kazanır; yoksa ilk aday."""
    for aday in adaylar:
        if aday.source == _GERCEK:
            return aday
    return adaylar[0]


def _birlestir(eski: ModelPrice | None, yeni: ModelPrice) -> ModelPrice:
    """Aynı araca düşen iki katmanı birleştirir — ezmez.

    Tablo katmanlı: geniş kapsamlı model tahmini (sıfır + 2. el bandı) ve onun
    üstüne binen gerçek ilan verisi (ilan seti 2. el olduğu için çoğunlukla
    yalnızca 2. el bandı). Anahtarlar sadeleştikten sonra ikisi aynı satıra
    düşüyor. Düz ezme, "Mercedes C" gerçek ilan satırı geldiğinde tahmin
    katmanındaki SIFIR bandını da silerdi — oysa o bandın tek kaynağı orası.
    """
    if eski is None:
        return yeni

    ikinci_el = _oncelikli(yeni, eski)
    sifir_adaylari = tuple(p for p in (yeni, eski) if p.new_min is not None)
    sifir = _oncelikli(*sifir_adaylari) if sifir_adaylari else ikinci_el

    kaynaklar = {ikinci_el.source}
    if sifir.new_min is not None:
        kaynaklar.add(sifir.source)

    return ModelPrice(
        used_min=ikinci_el.used_min,
        used_max=ikinci_el.used_max,
        new_min=sifir.new_min,
        new_max=sifir.new_max,
        # "Üretimi bitti" bilgisi yalnızca koddaki çekirdek tabloda var; ilan
        # satırı onu taşımadığı için ezmede sessizce kayboluyordu.
        production_ended=yeni.production_ended or eski.production_ended,
        source=kaynaklar.pop() if len(kaynaklar) == 1 else _KARMA,
    )


@lru_cache
def _model_prices() -> dict[tuple[str, str], ModelPrice]:
    """Fiyat tablosu: koddaki çekirdek + varsa önceden üretilmiş JSON.

    JSON, script'le tek sefer üretilir (bkz. config.vehicle_price_table_path);
    çalışma anında hiçbir web/LLM çağrısı yapılmaz. Aynı anahtara düşen
    kayıtlar `_birlestir` ile birleştirilir: 2. el bandını gerçek ilan verisi
    belirler, sıfır bandı yalnızca tahmin katmanında olduğu için korunur.
    """
    from app.config import get_settings

    tablo: dict[tuple[str, str], ModelPrice] = {}
    for (marka, model), fiyat in _MODEL_PRICES.items():
        tablo[canonical_key(marka, model)] = fiyat

    yol_ayari = get_settings().vehicle_price_table_path
    if not yol_ayari:
        return tablo

    yol = _resolve_table_path(yol_ayari)
    if not yol.is_file():
        logger.info("Üretilmiş fiyat tablosu yok (%s); koddaki çekirdek kullanılıyor.", yol)
        return tablo

    try:
        veri = json.loads(yol.read_text(encoding="utf-8"))
        for kayit in veri["entries"]:
            anahtar = canonical_key(kayit["brand"], kayit["model"])
            # Sıfır fiyatı null olabilir ve bu üretimin bitmesinden BAĞIMSIZDIR:
            # ilan setinde çoğu modelin yalnızca 2. el verisi var (213 kayıttan
            # 155'i). productionEndedYear ise ayrı bir bilgi — "showroom'da yok"
            # demek; kart onu ayrıca yazıyor.
            bitis = kayit.get("productionEndedYear")
            tablo[anahtar] = _birlestir(
                tablo.get(anahtar),
                ModelPrice(
                    used_min=float(kayit["usedMin"]),
                    used_max=float(kayit["usedMax"]),
                    new_min=_opsiyonel(kayit.get("newMin")),
                    new_max=_opsiyonel(kayit.get("newMax")),
                    production_ended=bitis,
                    source=kayit.get("source", "mock"),
                ),
            )
        logger.info(
            "Fiyat tablosu yüklendi: %d kayıt (%s, üretim: %s)",
            len(veri["entries"]), yol.name, veri.get("generatedAt", "?"),
        )
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("Fiyat tablosu okunamadı (%s); koddaki çekirdek kullanılıyor.", exc)
    return tablo


@lru_cache
def _brand_ranges() -> dict[str, tuple[float, float]]:
    """Marka düzeyi 2. el aralığı (gerçek ilan dağılımından, 25-75. persentil).

    Model tabloda bulunamadığında kategori × elle ayarlanmış çarpandan ÖNCE
    denenir: markanın kendi ilan dağılımı her zaman daha iyi bir tahmindir.
    """
    from app.config import get_settings

    yol_ayari = get_settings().vehicle_price_table_path
    if not yol_ayari:
        return {}
    yol = _resolve_table_path(yol_ayari)
    if not yol.is_file():
        return {}
    try:
        veri = json.loads(yol.read_text(encoding="utf-8"))
        return {
            # Anahtar model tarafıyla AYNI sadeleştirmeden geçmeli: ilan seti
            # "Mercedes - Benz" yazıyor, VLM "Mercedes-Benz" diyor. Burada
            # ham `_norm` kullanıldığı için marka yedeği Mercedes'te hiç
            # devreye girmiyordu.
            canonical_key(k["brand"], None)[0]: (float(k["usedMin"]), float(k["usedMax"]))
            for k in veri.get("brands", [])
        }
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("Marka aralıkları okunamadı (%s).", exc)
        return {}


def reset_price_table() -> None:
    """Testler için."""
    _model_prices.cache_clear()
    _brand_ranges.cache_clear()


#: Marka hatasını affeden model eşleşmesi için en kısa model adı. Anahtardan
#: "Class"/"Series" düştükten sonra bazı modeller tek harfe iniyor ("B", "C",
#: "S"); tek harf bir markayı ayırt etmez — "B-Class" arayan bir Volkswagen
#: sorgusunun Mercedes B satırına düşmesi bu eşiğin engellediği şey.
_AYIRT_EDICI_MODEL_UZUNLUGU = 3


def _lookup(brand: str | None, model: str | None) -> ModelPrice | None:
    """Marka+model için bilinen satırı bulur; alias ve marka hatası toleranslı."""
    b, m = canonical_key(brand, model)

    tablo = _model_prices()
    if (b, m) in tablo:
        return tablo[(b, m)]

    # Model adı tek başına yeterince ayırt ediciyse markadaki hatayı affet:
    # "Fiat Murat 131" de "Tofaş Murat 131" de aynı araç.
    if len(m) < _AYIRT_EDICI_MODEL_UZUNLUGU:
        return None
    eslesen = [fiyat for (_, model_key), fiyat in tablo.items() if model_key == m]
    if len(eslesen) == 1:
        logger.info("Fiyat: marka '%s' tabloda yok, model '%s' üzerinden eşleşti.", brand, model)
        return eslesen[0]

    return None


def _opsiyonel(value: object) -> float | None:
    return None if value is None else float(value)  # type: ignore[arg-type]


def get_price_range(
    brand: str | None,
    model: str | None,
    category: VehicleCategory = VehicleCategory.UNKNOWN,
) -> PriceRange | None:
    """Marka/model/kategoriden fiyat aralığı üretir.

    Dönen aralık nereden geldiğini `basis` ile söyler:

    - `MODEL`    : bu araç için tabloda satır var; kullanıcıya gösterilebilir.
      `source` alanı gerçek ilan verisi mi model tahmini mi olduğunu taşır.
    - `BRAND`    : model bulunamadı ama markanın gerçek ilan dağılımı var.
      Gösterilir, ama tutar yine kullanıcıya doğrulatılır.
    - `CATEGORY` : yalnızca gövde tipinden kaba tahmin. Bu aracın fiyatı DEĞİLDİR;
      orchestrator bunu bilgi gibi sunmaz, kullanıcıya fiyatı sorar.

    Hiçbir bilgi yoksa None döner.
    """
    bilinen = _lookup(brand, model)
    if bilinen is not None:
        return PriceRange(
            newMin=bilinen.new_min,
            newMax=bilinen.new_max,
            usedMin=bilinen.used_min,
            usedMax=bilinen.used_max,
            basis=PriceBasis.MODEL,
            productionEndedYear=bilinen.production_ended,
            source=bilinen.source,
        )

    # Model bulunamadı. Markanın GERÇEK ilan dağılımı varsa onu kullan —
    # kategori × elle ayarlanmış çarpandan her zaman daha iyi. (VLM "Murat 131"
    # der, ilan seti "Doğan/Şahin/Kartal" tutar; marka aralığı ikisini de kurtarır.)
    marka_araligi = _brand_ranges().get(canonical_key(brand, None)[0])
    if marka_araligi is not None:
        used_min, used_max = marka_araligi
        logger.info("Fiyat: '%s %s' modeli yok; marka ilan aralığı kullanıldı.", brand, model)
        return PriceRange(
            newMin=None,
            newMax=None,
            usedMin=used_min,
            usedMax=used_max,
            basis=PriceBasis.BRAND,
            source=_GERCEK,
        )

    base = _CATEGORY_PRICES.get(category)
    if base is None:
        logger.info("Fiyat aralığı üretilemedi: brand=%s model=%s cat=%s", brand, model, category)
        return None

    factor = _BRAND_MULTIPLIERS.get(canonical_key(brand, None)[0], 1.0)
    new_min, new_max, used_min, used_max = (round(v * factor, -3) for v in base)
    logger.info(
        "Fiyat: '%s %s' tabloda yok; yalnızca '%s' gövde tipi ipucu üretildi.",
        brand, model, category.value,
    )
    return PriceRange(
        newMin=new_min,
        newMax=new_max,
        usedMin=used_min,
        usedMax=used_max,
        basis=PriceBasis.CATEGORY,
    )


# --- Canlı emsal ilan araması -------------------------------------------


#: Sorgunun kuyruğu. "model" sözcüğü yıl ile birleşince ("2017 model") Türkçe
#: ilan başlıklarının birebir yazımı; "ikinci el fiyatları" ise arama motorunu
#: galeri/ilan toplama sayfalarına yönlendiriyor. Ölçümde bu kuyruk olmadan
#: sonuçların çoğu marka tanıtım sayfası oluyordu.
_SORGU_KUYRUGU = "ikinci el fiyatları"


def build_vehicle_query(analysis: VehicleAnalysis) -> str | None:
    """Emsal ilan araması için Türkçe sorgu üretir.

    Marka ve model olmadan sorgu kurulmaz: "2017 model ikinci el fiyatları"
    bütün pazarı tarar ve dönen persentil hiçbir aracın fiyatı olmaz.

    Model yılı varsa sorguya girer — bu modülün var oluş sebebi o. Yoksa sorgu
    yine kurulur ama dönen aralık yıl karışımıdır; `resolve` bu durumda
    aralığın `modelYear` alanını boş bırakır ve akış kullanıcıya yılı sorar.
    """
    if not (analysis.brand and analysis.model):
        return None

    parcalar = [analysis.brand.strip(), analysis.model.strip()]
    if analysis.modelYear:
        parcalar.append(f"{analysis.modelYear} model")
    parcalar.append(_SORGU_KUYRUGU)
    return " ".join(p for p in parcalar if p)


def resolve(analysis: VehicleAnalysis, settings=None) -> PriceRange | None:
    """Araç için fiyat aralığını çözer. Kaynak sırası modül docstring'inde.

    Canlı arama başarısız olursa (anahtar yok, kota doldu, yetersiz örneklem)
    sessizce tabloya düşülür — akış durmaz, yalnızca dayanak zayıflar.
    """
    from app.config import get_settings
    from app.services import serpapi_client

    settings = settings or get_settings()

    sorgu = build_vehicle_query(analysis)
    if sorgu:
        alinti = serpapi_client.search_listing_prices(sorgu, settings)
        if alinti is not None:
            logger.info(
                "Fiyat: '%s' -> %d ilan, %.0f-%.0f TL (canlı emsal).",
                sorgu, alinti.sample_size, alinti.min, alinti.max,
            )
            return PriceRange(
                # İlan seti tanımı gereği 2. el: sıfır bandı buradan çıkmaz.
                newMin=None,
                newMax=None,
                usedMin=alinti.min,
                usedMax=alinti.max,
                basis=PriceBasis.MARKET,
                source="ilan_aramasi",
                modelYear=analysis.modelYear,
                sampleSize=alinti.sample_size,
                query=alinti.query,
            )

    return get_price_range(analysis.brand, analysis.model, analysis.vehicleCategory)
