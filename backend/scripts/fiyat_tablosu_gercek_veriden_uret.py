"""Araç fiyat tablosunu gerçek ilan verisinden üretir — basit ve doğrudan.

Girdi: contracts/price-data/raw2026/cars1.csv (Kaggle "Turkey Used Car Prices -
April 2026" seti, ~53.500 ilan). Bu set yeterince güncel (birkaç ay) olduğu
için enflasyon düzeltmesi gerekmiyor — mutlak fiyatlar doğrudan kullanılıyor.
Ham CSV repoya commit edilmez (büyük + lisans); yalnızca yerel üretim için.

Çıktı: contracts/price-data/vehicle_prices.json (aynı format, script ile
üretilmiş Gemini tahminlerinin yerine artık gerçek ilan medyanları var).

Yöntem: marka+model için
  - "sıfır" bandı: en yeni 2 model yılındaki ilanların 25-75. persentili
  - "2. el" bandı: 3-8 yaş arası ilanların 25-75. persentili
Yeterli örneklem (min 15) olmayan kombinasyonlar atlanır.

**Tablonun bilinen sınırı: anahtarda model yılı YOK.** 2. el fiyatını en çok
belirleyen girdi model yılı ama tablo marka+model bazında tek bir band tutuyor.
3-8 yaş penceresi bu sınırı kısmen kapatıyor — pencere doluyken band yalnızca o
yaş aralığını kapsıyor. Pencere boş kalınca (Türkiye'de satışı bitmiş modeller)
aşağıdaki yedek devreye giriyor ve band modelin BÜTÜN yıllarına açılıyor.

Canlı kayıtta (logs/limitini-sohbet-20260821-1209.json) bunun bedeli görüldü:
"Mercedes - Benz / B" satırı 2005-2018 arası bütün B-Class ilanlarının
persentili (720.000-1.051.000 TL) ve 2017 model bir araca %40 düşük fiyat
veriyor. Satır yanlış hesaplanmamış; anahtarı yetersiz. Bu yüzden her kayıt
artık hangi yılları ve kaç ilanı kapsadığını YAZIYOR (`usedYearRange`,
`usedSampleSize`, `usedBandAllYears`): band sessizce genişlemesin.

Çalışma anındaki asıl çözüm bu tabloda değil — marka+model+YIL için canlı emsal
ilan araması (bkz. app/services/price_service.resolve). Tablo o arama
başarısız olduğunda devreye giren yedek.

Çalıştırma (backend/ içinden):
    uv run python scripts/fiyat_tablosu_gercek_veriden_uret.py
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

# Script backend/ dışından da çalıştırılabilsin; anahtar üretimi servisle
# ORTAK olmak zorunda, kopyalanmamalı.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.price_service import canonical_key  # noqa: E402

RAW_CSV = Path(__file__).resolve().parents[2] / "contracts" / "price-data" / "raw2026" / "cars1.csv"
OUT_PATH = Path(__file__).resolve().parents[2] / "contracts" / "price-data" / "vehicle_prices.json"

MIN_ORNEKLEM = 10

#: 2. el bandı için denenecek yaş pencereleri (üst sınır; alt sınır hep 3 yaş).
#: Yeten İLK pencere kullanılır — bant veri elverdiği kadar dar kalsın diye.
KADEMELI_PENCERELER = (8, 12, 20)

#: Marka düzeyi yedek bandın persentilleri. 25-75 iken bantların medyanı 1,97
#: kata çıkıyordu (Suzuki 252.000-634.000 TL = 2,52 kat) — "bir Suzuki'nin
#: fiyatı" diye sunulamayacak kadar geniş. Marka bandı zaten yalnızca model
#: bilinmediğinde ve her zaman bir soruyla birlikte gösteriliyor; dar tutmak
#: kapsamadan çok bilgi değerini önemsiyor.
MARKA_PERSENTIL = (0.35, 0.65)


def percentile(values: list[float], p: float) -> float:
    s = sorted(values)
    idx = (len(s) - 1) * p
    lo, hi = int(idx), min(int(idx) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (idx - lo)


def main() -> None:
    if not RAW_CSV.is_file():
        raise SystemExit(f"Ham veri yok: {RAW_CSV}")

    gruplar: dict[tuple[str, str], list[dict]] = defaultdict(list)
    with RAW_CSV.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                fiyat = float(row["fiyat"])
                yil = float(row["yil"])
                km = float(row["kilometre"])
            except (ValueError, TypeError):
                continue
            if not (30_000 <= fiyat <= 20_000_000):
                continue
            # Yıl için ALT sınır YOK: burada bir alt sınır (eskiden 2000) üretimi
            # durmuş klasikleri (Tofaş Doğan/Şahin/Kartal, 1980-2003) tamamen
            # eliyordu — oysa 687 ilanla sette fazlasıyla veri var.
            if not (1950 <= yil <= 2026):
                continue
            gruplar[(row["marka"], row["seri"])].append(
                {"fiyat": fiyat, "yil": yil, "km": km}
            )

    en_yeni_yil = max(r["yil"] for grup in gruplar.values() for r in grup)

    # Mevcut tabloyu (varsa) baz al — Gemini'den gelen geniş kapsam (Porsche,
    # Ferrari gibi düşük hacimli lüks markalar dahil) korunur; gerçek veri
    # SADECE kendi ürettiği marka+model anahtarlarını ezer, gerisine dokunmaz.
    mevcut: dict[tuple[str, str], dict] = {}
    if OUT_PATH.is_file():
        onceki = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        for e in onceki.get("entries", []):
            mevcut[canonical_key(e["brand"], e["model"])] = e

    guncellenen_anahtarlar = set()
    for (marka, seri), ilanlar in sorted(gruplar.items(), key=lambda kv: -len(kv[1])):
        sifir_havuz = [r["fiyat"] for r in ilanlar if en_yeni_yil - r["yil"] <= 2]

        # 2. el penceresi KADEMELİ açılır. Önce 3-8 yaş; örneklem yetmezse
        # pencere adım adım genişler ve YETEN İLK adımda durulur.
        #
        # Eskiden tek bir yedek vardı: pencere yetmiyorsa doğrudan modelin
        # BÜTÜN yıllarına (1950-2026) atlanıyordu. Bandı asıl geniş yapan
        # buydu — "3-8 yaş" diye üretilen satır aslında otuz yılı kapsıyor,
        # en eski kasalar alt sınırı yere çekiyor, üst sınırı yeni kasalar
        # tutuyor. Tablodaki 2 kattan geniş 18 bandın hepsi bu yoldan geldi
        # (BMW 7 Serisi 890.000-2.450.000 TL = 2,75 kat). Kademeli açılım
        # bandı veri elverdiği ölçüde dar tutuyor.
        for ust_yas in KADEMELI_PENCERELER:
            ikinciel = [r for r in ilanlar if 3 <= (en_yeni_yil - r["yil"]) <= ust_yas]
            if len(ikinciel) >= MIN_ORNEKLEM:
                break
        else:
            ikinciel = []

        # Hiçbir pencere yetmediyse: üretimi durmuş modellerde 3-8 yaş aralığı
        # zaten boştur ve modelin TÜM ilanları "2. el" demektir (sıfırı yok).
        tum_yillar = len(ikinciel) < MIN_ORNEKLEM and len(sifir_havuz) < MIN_ORNEKLEM
        if tum_yillar:
            ikinciel = list(ilanlar)

        if len(ikinciel) < MIN_ORNEKLEM:
            continue

        ikinciel_havuz = [r["fiyat"] for r in ikinciel]
        yillar = [int(r["yil"]) for r in ikinciel]

        # Anahtar, servisin okuma sırasında kullandığıyla AYNI olmalı. Düz
        # `lower()` iki katmanı buluşturmuyordu: ilan seti "Mercedes - Benz" +
        # "B" yazıyor, Gemini katmanı "Mercedes" + "B-Class". Üst üste binmesi
        # gereken satırlar ayrı ayrı yazılıyor, servis de ikisini birden
        # ıskalıyordu (bkz. price_service.canonical_key).
        anahtar = canonical_key(marka, seri)
        onceki_kayit = mevcut.get(anahtar, {})

        # İki havuz BİRBİRİNDEN BAĞIMSIZ değerlendirilir. Eskiden ikisi birden
        # şart koşuluyordu; bu, İKİNCİ EL ilan setinden sıfır fiyatı beklemek
        # demekti ve 2.718 ilanlı Opel Astra dahil 36 modeli çöpe atıyordu.
        if len(sifir_havuz) >= MIN_ORNEKLEM:
            yeni_min = round(percentile(sifir_havuz, 0.25), -3)
            yeni_max = round(percentile(sifir_havuz, 0.75), -3)
        else:
            # Sıfır verisi yok: varsa Gemini katmanındaki tahmin korunur,
            # yoksa null kalır (üretimi durmuş araçta sıfır fiyatı zaten yoktur).
            yeni_min = onceki_kayit.get("newMin")
            yeni_max = onceki_kayit.get("newMax")

        mevcut[anahtar] = {
            "brand": marka,
            "model": seri,
            "newMin": yeni_min,
            "newMax": yeni_max,
            "usedMin": round(percentile(ikinciel_havuz, 0.25), -3),
            "usedMax": round(percentile(ikinciel_havuz, 0.75), -3),
            "source": "gercek_ilan",
            # Bandın ağırlığı: kaç ilan, hangi yıllar. Okuyan servis bu alanları
            # kullanmasa bile tablo kendi sınırını saklamıyor.
            "usedSampleSize": len(ikinciel_havuz),
            "usedYearRange": [min(yillar), max(yillar)],
            "usedBandAllYears": tum_yillar,
        }
        guncellenen_anahtarlar.add(anahtar)

    entries = list(mevcut.values())

    # --- Marka düzeyi yedek aralık ---------------------------------------
    # Model tabloda yoksa (VLM "Murat 131" der ama set "Doğan/Şahin/Kartal"
    # tutar) eskiden kategori aralığı × ELLE ayarlanmış marka çarpanına
    # düşülüyordu. Markanın kendi ilan dağılımı, o tahminden çok daha iyi:
    # gerçek veri, elle ayar yok.
    marka_havuz: dict[str, list[float]] = defaultdict(list)
    for (marka, _seri), ilanlar in gruplar.items():
        marka_havuz[marka.strip()].extend(r["fiyat"] for r in ilanlar)

    brands = [
        {
            "brand": marka,
            "usedMin": round(percentile(fiyatlar, MARKA_PERSENTIL[0]), -3),
            "usedMax": round(percentile(fiyatlar, MARKA_PERSENTIL[1]), -3),
            "sampleSize": len(fiyatlar),
        }
        for marka, fiyatlar in sorted(marka_havuz.items())
        if len(fiyatlar) >= MIN_ORNEKLEM
    ]

    cikti = {
        "generatedAt": date.today().isoformat(),
        "method": (
            "Katmanlı tablo: Gemini+google_search (geniş kapsam, tüm markalar) "
            "tabanı üzerine gerçek ilan verisi (Kaggle: oguzarar/turkey-used-"
            "car-prices-april-2026, ~53.500 ilan, marka+model bazında 25-75. "
            "persentil) katmanı biner. 'source' alanı hangi katmandan geldiğini "
            "gösterir: 'gercek_ilan' veya Gemini tahminiyse yok/eski değer."
        ),
        "note": (
            f"Bu üretimde {len(guncellenen_anahtarlar)} marka+model gerçek "
            "veriyle güncellendi; geri kalanı Gemini tahmini olarak kaldı "
            "(özellikle düşük hacimli lüks/spor markalar — ilan setinde "
            "yeterli örneklem yok)."
        ),
        "brands": brands,
        "entries": entries,
    }
    OUT_PATH.write_text(json.dumps(cikti, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(entries)} toplam model ({len(guncellenen_anahtarlar)} gerçek veriyle güncellendi) -> {OUT_PATH}")
    for anahtar in guncellenen_anahtarlar:
        e = mevcut[anahtar]
        sifir = (
            f"{e['newMin']:>10,.0f}-{e['newMax']:>10,.0f}"
            if e["newMin"] is not None and e["newMax"] is not None
            else f"{'(sıfırı yok)':>21s}"
        )
        yil_notu = ""
        if e.get("usedYearRange"):
            alt_yil, ust_yil = e["usedYearRange"]
            yil_notu = f"  [{alt_yil}-{ust_yil}, {e['usedSampleSize']} ilan]"
            if e.get("usedBandAllYears"):
                yil_notu += " ⚠ TÜM YILLAR"
        print(
            f"  [gerçek] {e['brand']:16s} {e['model']:16s} sıfır {sifir}"
            f"  2.el {e['usedMin']:>10,.0f}-{e['usedMax']:>10,.0f}{yil_notu}"
        )


if __name__ == "__main__":
    main()
