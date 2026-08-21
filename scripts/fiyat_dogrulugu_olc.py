#!/usr/bin/env python3
"""Ajanın fiyat isabetini test_data/dataset.json'a karşı ölçer.

Sorulan soru tek: **ajanın verdiği aralık, ürünün gerçek fiyatını kapsıyor mu?**

İki kol ayrı ayrı raporlanır, çünkü projenin ana iddiası bu farkta:

    model      -> VLM'in kendi `estimatedPriceMin/Max` alanı (hafızadan fiyat)
    emsal      -> product_price_service.resolve (SerpAPI · Google Shopping)

docs/arastirma.md § 1'deki LLP bulgusu yalnızca görselden fiyatlamanın %14,3'te
kaldığını, emsal ilan eklenince %72'ye çıktığını söylüyor. Bu betik aynı ölçümü
kendi setimizde tekrarlar.

Ölçütler:
    hit    : gerçek fiyat, tahmin aralığının içinde mi (asıl ölçüt)
    mape   : |aralık ortası - gerçek| / gerçek
    sessiz : ajan fiyat vermeyi reddetti mi (bilmiyorum demek HATA DEĞİLDİR,
             ayrı sayılır — uydurmaktan iyidir)

Kullanım:
    VLM_PROVIDER=gemini GEMINI_API_KEY=... \
      python scripts/fiyat_dogrulugu_olc.py --adet 30 --kirilim photoType

Uyarı: gerçek VLM çağırır, para harcar ve fotoğrafları sağlayıcıya gönderir.
VLM_PROVIDER=mock ile çalışmaz — mock istemci dosya adına göre kurgusal senaryo
döndürür, gerçek fotoğrafı analiz etmez.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "backend"))

from app.config import get_settings  # noqa: E402
from app.services import product_price_service  # noqa: E402
from app.services.vlm_client import build_vlm_client  # noqa: E402

VERI = KOK / "test_data"


def kapsiyor(alt, ust, gercek) -> bool:
    return alt is not None and ust is not None and alt <= gercek <= ust


def mape(alt, ust, gercek) -> float | None:
    if alt is None or ust is None or not gercek:
        return None
    return abs((alt + ust) / 2 - gercek) / gercek * 100


class Kol:
    """Tek bir fiyat kaynağının skoru."""

    def __init__(self, ad: str) -> None:
        self.ad = ad
        self.isabet = 0
        self.tahmin = 0     # fiyat verdiği kayıt sayısı
        self.sessiz = 0     # fiyat vermeyi reddettiği kayıt
        self.sapmalar: list[float] = []
        self.kirilim: dict[str, list[bool]] = defaultdict(list)

    def ekle(self, alt, ust, gercek, anahtar: str) -> None:
        if alt is None or ust is None:
            self.sessiz += 1
            return
        self.tahmin += 1
        vuruş = kapsiyor(alt, ust, gercek)
        self.isabet += vuruş
        self.kirilim[anahtar].append(vuruş)
        s = mape(alt, ust, gercek)
        if s is not None:
            self.sapmalar.append(s)

    def rapor(self, toplam: int) -> str:
        if not self.tahmin:
            return f"{self.ad:8} fiyat vermedi ({self.sessiz}/{toplam} sessiz)"
        oran = self.isabet / self.tahmin * 100
        med = statistics.median(self.sapmalar) if self.sapmalar else float("nan")
        return (
            f"{self.ad:8} isabet {self.isabet:3}/{self.tahmin:<3} = {oran:5.1f}%  "
            f"| medyan sapma {med:6.1f}%  | sessiz {self.sessiz}/{toplam}"
        )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--adet", type=int, default=0, help="0 = tüm fiyatlı kayıtlar")
    ap.add_argument("--kirilim", default="photoType",
                    choices=["photoType", "category", "priceBand", "scene"])
    ap.add_argument("--cikti", type=Path, default=None, help="Ham sonuçları JSON olarak yaz")
    a = ap.parse_args()

    settings = get_settings()
    if settings.vlm_provider == "mock":
        print("HATA: VLM_PROVIDER=mock. Mock istemci gerçek fotoğrafı analiz etmez,\n"
              "      dosya adına bakıp kurgusal senaryo döndürür. Ölçüm anlamsız olur.\n"
              "      VLM_PROVIDER=gemini ya da vllm ile çalıştırın.", file=sys.stderr)
        return 2

    doc = json.loads((VERI / "dataset.json").read_text(encoding="utf-8"))
    kayitlar = [
        c for c in doc["cases"]
        if c["scene"] == "product" and c["truth"]["priceTL"]
    ]
    if a.adet:
        kayitlar = kayitlar[: a.adet]

    print(f"{len(kayitlar)} kayıt · sağlayıcı={settings.vlm_provider} "
          f"· emsal araması={'açık' if settings.serpapi_api_key else 'KAPALI'}\n")

    model_kol, emsal_kol = Kol("model"), Kol("emsal")
    ham = []
    vlm = build_vlm_client(settings)

    for i, c in enumerate(kayitlar, 1):
        gercek = c["truth"]["priceTL"]
        yol = VERI / c["photo"]["path"]
        try:
            analiz = vlm.analyze_product(yol.read_bytes(), yol.name)
        except Exception as e:
            print(f"  {i:3}/{len(kayitlar)} ATLANDI {type(e).__name__}: {e}")
            continue

        aralik = product_price_service.resolve(analiz, settings)
        anahtar = str(c.get(a.kirilim) or c["truth"].get(a.kirilim))

        model_kol.ekle(analiz.estimatedPriceMin, analiz.estimatedPriceMax, gercek, anahtar)
        if aralik and aralik.is_trustworthy:
            emsal_kol.ekle(aralik.min, aralik.max, gercek, anahtar)
        else:
            emsal_kol.ekle(None, None, gercek, anahtar)

        ham.append({
            "id": c["id"],
            "gercek": gercek,
            "model": [analiz.estimatedPriceMin, analiz.estimatedPriceMax],
            "emsal": [aralik.min, aralik.max] if aralik else None,
            "basis": aralik.basis.value if aralik else None,
            "brand": analiz.brand,
            "kirilim": anahtar,
        })
        im = "✓" if kapsiyor(analiz.estimatedPriceMin, analiz.estimatedPriceMax, gercek) else "✗"
        ie = "✓" if aralik and kapsiyor(aralik.min, aralik.max, gercek) else "✗"
        print(f"  {i:3}/{len(kayitlar)} gerçek {gercek:>9,.0f} TL | model {im} | emsal {ie} "
              f"| {c['truth']['name'][:38]}")

    n = len(ham)
    print("\n" + "=" * 74)
    print(model_kol.rapor(n))
    print(emsal_kol.rapor(n))
    print("=" * 74)
    print(f"\nkırılım: {a.kirilim}")
    for kol in (model_kol, emsal_kol):
        if not kol.tahmin:
            continue
        print(f"  [{kol.ad}]")
        for k, v in sorted(kol.kirilim.items()):
            print(f"    {k:14} {sum(v):3}/{len(v):<3} = {sum(v)/len(v)*100:5.1f}%")

    if a.cikti:
        a.cikti.write_text(json.dumps(ham, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nham sonuç -> {a.cikti}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
