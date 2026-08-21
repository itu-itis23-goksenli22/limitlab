#!/usr/bin/env python3
"""Gerçek fotoğraf + gerçek fiyat çiftlerini toplar (test_data/dataset.json).

Neden var: ajanın fiyat isabetini ölçebilmek için "bu fotoğraftaki şeyin
gerçek fiyatı şu kadar" diyen bir sete ihtiyaç var. Kurgusal senaryolar
(contracts/test-cases/) modelin kontrata uyduğunu gösterir, fiyatı doğru
tahmin ettiğini göstermez.

Kaynak seçimi:
    Yalnızca robots.txt'i ürün sayfalarına izin veren ve fiyatı schema.org
    Product işaretlemesiyle veren siteler kullanılır. Trendyol / Hepsiburada /
    n11 / sahibinden otomatik erişimi 403 ile kapatıyor, arabam ilan sayfasını
    JS ile kuruyor, ikinciyeni robots.txt'te `Disallow: /` diyor — hiçbiri
    zorlanmaz.

Kullanım:
    python scripts/veri_seti_topla.py --kaynak flo --adet 60
    python scripts/veri_seti_topla.py --kaynak ikea --adet 20
    python scripts/veri_seti_topla.py --kaynak boa --adet 10

Var olan kayıtların üstüne yazmaz; id'si zaten sette olan ürünü atlar.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path

import httpx

KOK = Path(__file__).resolve().parent.parent
VERI = KOK / "test_data"
MANIFEST = VERI / "dataset.json"

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
)
#: İstekler arası bekleme. Sunucuyu yormamak için tek iş parçacığı + gecikme.
GECIKME_SN = 1.0

#: Fiyat bandı sınırları (TL). Set tek bir banda yığılırsa ölçüm yanıltır:
#: 500 TL'lik ayakkabıda isabetli olan model 50.000 TL'lik üründe olmayabilir.
BANTLAR = [(0, 250), (250, 1000), (1000, 3000), (3000, 10000), (10000, 10**9)]


def bant(fiyat: float) -> str:
    for alt, ust in BANTLAR:
        if alt <= fiyat < ust:
            return f"{alt}-{ust}" if ust < 10**9 else f"{alt}+"
    return "?"


def fiyat_coz(ham) -> float | None:
    """'1.299', '1.299,90', '1049.95', '45' -> float.

    Türkçe biçim ile İngilizce biçim karışık geliyor; yanlış çözersek fiyat
    1000 kat sapar ve ölçüm sessizce çöper. Bu yüzden kural açık yazıldı.
    """
    if ham is None:
        return None
    s = str(ham).strip().replace("\xa0", " ")
    s = re.sub(r"[^\d.,]", "", s)
    if not s:
        return None
    if "," in s and "." in s:
        # "1.299,90" -> nokta binlik, virgül ondalık
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        # "1.299" -> binlik ayırıcı, ondalık değil
        s = s.replace(".", "")
    try:
        deger = float(s)
    except ValueError:
        return None
    return deger if deger > 0 else None


@dataclass
class Kayit:
    id: str
    scene: str
    category: str
    photoType: str
    photo: dict
    truth: dict
    source: dict


class Toplayici:
    def __init__(self) -> None:
        self.c = httpx.Client(
            headers={"User-Agent": UA, "Accept-Language": "tr-TR,tr;q=0.9"},
            timeout=30,
            follow_redirects=True,
        )

    def getir(self, url: str) -> str:
        time.sleep(GECIKME_SN)
        r = self.c.get(url)
        r.raise_for_status()
        return r.text

    def ikili(self, url: str) -> bytes:
        time.sleep(GECIKME_SN)
        r = self.c.get(url)
        r.raise_for_status()
        return r.content

    @staticmethod
    def ld_product(html: str) -> dict | None:
        for blob in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", html, re.S):
            try:
                d = json.loads(blob.strip())
            except Exception:
                continue
            for it in d if isinstance(d, list) else [d]:
                if isinstance(it, dict) and str(it.get("@type")).lower() == "product":
                    return it
        return None


def ld_alanlari(p: dict) -> tuple[str | None, str | None, float | None, str | None]:
    """schema.org Product -> (ad, marka, fiyat, foto_url)"""
    off = p.get("offers") or {}
    if isinstance(off, list):
        off = off[0] if off else {}
    marka = p.get("brand")
    if isinstance(marka, dict):
        marka = marka.get("name")
    foto = p.get("image")
    if isinstance(foto, list):
        foto = foto[0] if foto else None
    return p.get("name"), marka, fiyat_coz(off.get("price")), foto


# --------------------------------------------------------------------------
# Kaynaklar
# --------------------------------------------------------------------------

def flo_urunler(t: Toplayici, adet: int, tohum: int) -> list[str]:
    """FLO ürün sitemapinden rastgele örneklem. robots.txt: Allow: /"""
    idx = re.findall(r"<loc>(.*?)</loc>", t.getir("https://www.flo.com.tr/products.xml"))
    rng = random.Random(tohum)
    secili = rng.sample(idx, min(3, len(idx)))
    havuz: list[str] = []
    for sm in secili:
        havuz += re.findall(r"<loc>(.*?)</loc>", t.getir(sm))
    rng.shuffle(havuz)
    return havuz[: adet * 4]  # eleme payı


def ikea_urunler(t: Toplayici, adet: int, tohum: int) -> list[str]:
    urls = re.findall(
        r"<loc>(.*?)</loc>", t.getir("https://www.ikea.com.tr/sitemap/urun.sitemap.xml")
    )
    rng = random.Random(tohum)
    rng.shuffle(urls)
    return urls[: adet * 4]


def boa_urunler(t: Toplayici, adet: int, tohum: int) -> list[str]:
    """BOA'da sitemap yok; kategori sayfalarındaki ürün linkleri kullanılır."""
    havuz: list[str] = []
    for kat in ("gunluk", "klasik", "bot-ve-postal", "kadin-bot-postal"):
        try:
            h = t.getir(f"https://www.boa.com.tr/{kat}")
        except Exception:
            continue
        havuz += re.findall(rf'href="(https://www\.boa\.com\.tr/{kat}/[a-z0-9\-]+)"', h)
    havuz = sorted(set(havuz))
    random.Random(tohum).shuffle(havuz)
    return havuz[: adet * 3]


def boa_ayikla(html: str) -> tuple[str | None, str | None, float | None, str | None]:
    """BOA schema.org vermiyor; başlık + og:image + sayfa metnindeki TL tutarı.

    og:title site geneli sabit bir metin ("Boa - Erkek Ayakkabı Modelleri...");
    ürün adı yalnızca <h1> içinde. Başta og:title kullanılmış ve 12 kaydın adı
    aynı çıkmıştı — bu yüzden kaynak açıkça h1.
    """
    ad = [x.strip() for x in re.findall(r"<h1[^>]*>(.*?)</h1>", html, re.S)]
    ad = [re.sub(r"<[^>]+>", "", x).strip() for x in ad if x.strip()]
    foto = re.findall(r'og:image"\s*content="([^"]+)"', html)
    tutarlar = [fiyat_coz(x) for x in re.findall(r"([\d.]+,\d{2})\s*TL", html)]
    tutarlar = [x for x in tutarlar if x]
    # Sayfada hem üstü çizili liste fiyatı hem satış fiyatı var; düşük olan satış.
    fiyat = min(tutarlar) if tutarlar else None
    return (ad[0] if ad else None), "BOA", fiyat, (foto[0] if foto else None)


KATEGORI_IPUCU = [
    ("sneaker", ("sneaker", "spor ayakkab", "koşu", "kosu")),
    ("boot", ("bot ", "bot-", "çizme", "cizme", "postal")),
    ("formal_shoe", ("klasik ayakkab", "oxford", "loafer", "babet")),
    ("bag", ("çanta", "canta", "sırt", "sirt")),
    ("watch", ("saat",)),
    ("clothing", ("tişört", "tisort", "kazak", "mont", "pantolon", "gömlek", "elbise", "şort")),
    ("electronics", ("kulaklık", "telefon", "bilgisayar", "tablet", "televizyon")),
]


def kategori_tahmin(ad: str, url: str = "") -> str:
    """Ürün adından (ve varsa URL'deki kategori parçasından) kontrat kategorisi.

    Kontrat sözlüğü: contracts/product-analysis.schema.json -> category enum.
    """
    d = f"{ad or ''} {url or ''}".lower()
    for kat, ipuclari in KATEGORI_IPUCU:
        if any(i in d for i in ipuclari):
            return kat
    if "ayakkab" in d:
        # Marka sitesinde tür adı geçmiyorsa URL'deki bölüm karar verir.
        return "formal_shoe" if "klasik" in d else "sneaker"
    return "unknown"


KAYNAKLAR = {
    "flo": ("flo.com.tr", flo_urunler, None, "urun"),
    "ikea": ("ikea.com.tr", ikea_urunler, None, "urun"),
    "boa": ("boa.com.tr", boa_urunler, boa_ayikla, "urun"),
}


def manifest_yukle() -> dict:
    if MANIFEST.exists():
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    return {"version": "v2", "cases": []}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kaynak", required=True, choices=sorted(KAYNAKLAR))
    ap.add_argument("--adet", type=int, default=20)
    ap.add_argument("--tohum", type=int, default=20260821, help="Örneklem tekrarlanabilir olsun diye")
    ap.add_argument("--bant-basi", type=int, default=0, help=">0 ise her fiyat bandından en fazla bu kadar alır")
    a = ap.parse_args()

    site, havuz_fn, ozel_ayikla, klasor = KAYNAKLAR[a.kaynak]
    hedef_dizin = VERI / klasor
    hedef_dizin.mkdir(parents=True, exist_ok=True)

    doc = manifest_yukle()
    mevcut = {k["id"] for k in doc["cases"]}
    t = Toplayici()

    print(f"[{a.kaynak}] ürün havuzu çekiliyor...", flush=True)
    havuz = havuz_fn(t, a.adet, a.tohum)
    print(f"[{a.kaynak}] havuz: {len(havuz)} url", flush=True)

    bant_sayaci: dict[str, int] = {}
    eklenen = 0
    for url in havuz:
        if eklenen >= a.adet:
            break
        urun_id = f"{a.kaynak}-{re.sub(r'[^a-z0-9]+', '-', url.rstrip('/').split('/')[-1].lower())[:48]}"
        if urun_id in mevcut:
            continue
        try:
            html = t.getir(url)
        except Exception as e:
            print(f"  atlandı (indirilemedi): {type(e).__name__}", flush=True)
            continue

        if ozel_ayikla:
            ad, marka, fiyat, foto_url = ozel_ayikla(html)
        else:
            p = Toplayici.ld_product(html)
            if not p:
                continue
            ad, marka, fiyat, foto_url = ld_alanlari(p)

        if not (ad and fiyat and foto_url):
            continue

        b = bant(fiyat)
        if a.bant_basi and bant_sayaci.get(b, 0) >= a.bant_basi:
            continue

        try:
            ham = t.ikili(foto_url)
        except Exception as e:
            print(f"  atlandı (foto): {type(e).__name__}", flush=True)
            continue
        if len(ham) < 5000:
            continue

        dosya = hedef_dizin / f"{urun_id}.jpg"
        dosya.write_bytes(ham)

        kayit = Kayit(
            id=urun_id,
            scene="product",
            category=kategori_tahmin(ad, url),
            photoType="katalog",
            photo={
                "path": f"{klasor}/{dosya.name}",
                "bytes": len(ham),
                "sha256": hashlib.sha256(ham).hexdigest(),
            },
            truth={
                "brand": marka,
                "name": ad.strip()[:120],
                "priceTL": round(fiyat, 2),
                "currency": "TRY",
                "priceBand": b,
            },
            source={
                "site": site,
                "url": url,
                "captured": "2026-08-21",
                "method": "boa: og+sayfa metni" if ozel_ayikla else "schema.org/Product ld+json",
            },
        )
        doc["cases"].append(asdict(kayit))
        mevcut.add(urun_id)
        bant_sayaci[b] = bant_sayaci.get(b, 0) + 1
        eklenen += 1
        print(f"  + {eklenen:3}/{a.adet} {b:>10} {fiyat:>10,.2f} TL  {ad[:44]}", flush=True)

    MANIFEST.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n[{a.kaynak}] {eklenen} kayıt eklendi. Toplam: {len(doc['cases'])}")
    print("bant dağılımı:", dict(sorted(bant_sayaci.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
