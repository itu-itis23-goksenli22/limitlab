# -*- coding: utf-8 -*-
"""HTML slaytlarını kurumsal .pptx'e çevirir.

Neden bu yol: PowerPoint'in kendi çizim diliyle (şekil + metin kutusu)
ulaşılabilen tasarım tavanı düşük kaldı. HTML'de tasarlayıp yüksek
çözünürlüklü görsele basmak, tipografi ve düzen açısından çok daha
serbest bırakıyor.

Kurumsal kimlik iki katmanda korunuyor:
  1. GÖRÜNÜM — HTML, şablonun kendi zemin görsellerini ve kurumsal maviyi
     (#0C65FF) kullanıyor, amblem şablonun SVG'sinden geliyor.
  2. DOSYA — .pptx sıfırdan kurulmuyor; kurumsal şablon açılıp slaytları
     çoğaltılıyor. Şablonun master'ları, teması ve düzenleri dosyada kalıyor,
     yalnızca slayt yüzeyleri değiştiriliyor.

Ödünleşim (bilinçli): slayttaki metin PowerPoint'te düzenlenemez, çünkü her
slayt tek bir görsel. Konuşmacı notları gerçek metin olarak kalıyor.
Düzeltme gerekirse slaytlar.html düzeltilip bu betik yeniden çalıştırılır.

Çalıştırma (proje kökünden):
    node docs/sunum/slayt_bas.mjs      # HTML -> PNG
    python3 docs/sunum/uret_kurumsal.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from icerik import SLAYTLAR  # noqa: E402

SABLON = Path("/Users/Hakan/Downloads/Yapı_Kredi_Teknoloji_Kurumsal_Sunum_Format.pptx")
CALISMA = KOK / "docs/sunum/.calisma"
KARELER = KOK / "docs/sunum/kare"
CIKTI = KOK / "docs/sunum/Limitini_Konustur_Kapanis_Sunumu.pptx"
SKILL = Path(Path("/tmp/sk_path.txt").read_text().strip())
ADD_SLIDE = SKILL / "scripts/add_slide.py"
CLEAN = SKILL / "scripts/clean.py"

SLAYT_G, SLAYT_Y = 13.3333, 7.5   # inç, 16:9


def kabuk(*args: str) -> str:
    r = subprocess.run([sys.executable, *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"HATA: {' '.join(args)}\n{r.stdout}\n{r.stderr}")
    return r.stdout.strip()


def kareleri_dogrula() -> list[Path]:
    kareler = sorted(KARELER.glob("slayt-*.png"))
    if len(kareler) != len(SLAYTLAR):
        raise SystemExit(
            f"Kare sayısı uyuşmuyor: {len(kareler)} kare, {len(SLAYTLAR)} slayt.\n"
            "Önce çalıştırın: node docs/sunum/slayt_bas.mjs"
        )
    return kareler


def sablonu_ac() -> None:
    if CALISMA.exists():
        shutil.rmtree(CALISMA)
    CALISMA.mkdir(parents=True)
    with zipfile.ZipFile(SABLON) as z:
        z.extractall(CALISMA)
    print(f"1) Kurumsal şablon açıldı — master, tema ve düzenler korunuyor")


def slaytlari_olustur() -> list[str]:
    """Her hedef slayt için şablonun bir slaydını çoğaltır.

    Hangi şablon slaydının kopyalandığı görünümü etkilemiyor (üstüne tam
    sayfa görsel geliyor); önemli olan slaydın şablonun düzenine bağlı
    kalması. Koyu slaytlar için koyu düzen seçiliyor ki, görsel bir sebeple
    yüklenmezse altta uyumlu bir zemin kalsın.
    """
    uretilen = []
    for i, s in enumerate(SLAYTLAR, 1):
        kaynak = "slide1.xml" if s["tip"] in ("kapak", "kapanis") else "slide6.xml"
        m = re.search(r"(slide\d+\.xml)", kabuk(str(ADD_SLIDE), str(CALISMA), kaynak))
        uretilen.append(m.group(1))
    print(f"2) {len(uretilen)} slayt şablondan çoğaltıldı")
    return uretilen


def sirayi_kur(uretilen: list[str]) -> None:
    pres = CALISMA / "ppt/presentation.xml"
    rels = (CALISMA / "ppt/_rels/presentation.xml.rels").read_text(encoding="utf-8")
    harita = {
        Path(m.group(2)).name: m.group(1)
        for m in re.finditer(r'Id="(rId\d+)"[^>]*Target="([^"]*slides/slide\d+\.xml)"', rels)
    }
    x = pres.read_text(encoding="utf-8")
    liste = "".join(f'<p:sldId id="{256+i}" r:id="{harita[a]}"/>' for i, a in enumerate(uretilen))
    x2 = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", f"<p:sldIdLst>{liste}</p:sldIdLst>", x, flags=re.S)
    assert x2 != x
    pres.write_text(x2, encoding="utf-8")
    print("3) Slayt sırası kuruldu")


def temizle() -> None:
    kabuk(str(CLEAN), str(CALISMA))
    print("4) Şablonun kullanılmayan slaytları temizlendi")


def paketle() -> None:
    if CIKTI.exists():
        CIKTI.unlink()
    subprocess.run(["zip", "-Xrq", str(CIKTI), "."], cwd=CALISMA, check=True)
    print(f"5) Paketlendi ({CIKTI.stat().st_size/1e6:.1f} MB)")


def kareleri_yerlestir(kareler: list[Path]) -> None:
    """Slayt yüzeyini boşaltıp tam sayfa kareyi yerleştirir, notu yazar."""
    from pptx import Presentation
    from pptx.util import Inches

    p = Presentation(CIKTI)
    for i, (slayt, s, kare) in enumerate(zip(p.slides, SLAYTLAR, kareler), 1):
        # Şablonun bu slayttaki kendi şekilleri artık görünmeyecek; dosyayı
        # şişirmemek için kaldırılıyor. Master ve düzen bağı korunuyor.
        for sh in list(slayt.shapes):
            sh._element.getparent().remove(sh._element)

        slayt.shapes.add_picture(
            str(kare), 0, 0, width=Inches(SLAYT_G), height=Inches(SLAYT_Y)
        )
        if s.get("not_"):
            slayt.notes_slide.notes_text_frame.text = " ".join(s["not_"].split())
        print(f"   {i:2d}. {kare.name}  ({s['baslik'][:38]})")

    p.save(CIKTI)
    print(f"6) {len(kareler)} kare yerleştirildi, konuşmacı notları yazıldı")


def main() -> None:
    kareler = kareleri_dogrula()
    sablonu_ac()
    uretilen = slaytlari_olustur()
    sirayi_kur(uretilen)
    temizle()
    paketle()
    kareleri_yerlestir(kareler)
    print(f"\nHazır: {CIKTI.relative_to(KOK)}")


if __name__ == "__main__":
    main()
