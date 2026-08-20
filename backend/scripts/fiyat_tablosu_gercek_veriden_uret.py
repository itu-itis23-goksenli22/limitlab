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

Çalıştırma (backend/ içinden):
    uv run python scripts/fiyat_tablosu_gercek_veriden_uret.py
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

RAW_CSV = Path(__file__).resolve().parents[2] / "contracts" / "price-data" / "raw2026" / "cars1.csv"
OUT_PATH = Path(__file__).resolve().parents[2] / "contracts" / "price-data" / "vehicle_prices.json"

MIN_ORNEKLEM = 10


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
            mevcut[(e["brand"].strip().lower(), e["model"].strip().lower())] = e

    guncellenen_anahtarlar = set()
    for (marka, seri), ilanlar in sorted(gruplar.items(), key=lambda kv: -len(kv[1])):
        sifir_havuz = [r["fiyat"] for r in ilanlar if en_yeni_yil - r["yil"] <= 2]
        ikinciel_havuz = [
            r["fiyat"] for r in ilanlar if 3 <= (en_yeni_yil - r["yil"]) <= 8
        ]
        # Üretimi durmuş modellerde 3-8 yaş penceresi boş kalır; o zaman modelin
        # TÜM ilanları zaten "2. el" demektir (sıfırı yok).
        if len(ikinciel_havuz) < MIN_ORNEKLEM and len(sifir_havuz) < MIN_ORNEKLEM:
            ikinciel_havuz = [r["fiyat"] for r in ilanlar]

        if len(ikinciel_havuz) < MIN_ORNEKLEM:
            continue

        anahtar = (marka.strip().lower(), seri.strip().lower())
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
            "usedMin": round(percentile(fiyatlar, 0.25), -3),
            "usedMax": round(percentile(fiyatlar, 0.75), -3),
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
        print(f"  [gerçek] {e['brand']:16s} {e['model']:16s} sıfır {sifir}  2.el {e['usedMin']:>10,.0f}-{e['usedMax']:>10,.0f}")


if __name__ == "__main__":
    main()
