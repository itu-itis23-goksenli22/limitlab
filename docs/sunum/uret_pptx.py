# -*- coding: utf-8 -*-
"""Kurumsal .pptx üreticisi.

Yapı Kredi Teknoloji şablonundan yola çıkar: her hedef slayt için şablonun
uygun düzenini kopyalar, sonra metinleri yerine yazar. Şablonun görselleri,
logosu ve zemin şekilleri kopyalandığı için kurumsal kimlik olduğu gibi kalır.

Akış (pptx skill'inin önerdiği sıra):
    1. şablonu aç        -> calisma/ dizinine
    2. YAPISAL iş        -> düzenleri çoğalt, sırayı kur, artıkları temizle
    3. İÇERİK işi        -> metinleri yaz (yapısal iş bittikten SONRA)
    4. paketle           -> .pptx

Çalıştırma (proje kökünden):
    python3 docs/sunum/uret_pptx.py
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
CIKTI = KOK / "docs/sunum/Limitini_Konustur_Kapanis_Sunumu.pptx"
SKILL = Path(Path("/tmp/sk_path.txt").read_text().strip())
ADD_SLIDE = SKILL / "scripts/add_slide.py"
CLEAN = SKILL / "scripts/clean.py"


def kabuk(*args: str) -> str:
    r = subprocess.run([sys.executable, *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"HATA: {' '.join(args)}\n{r.stdout}\n{r.stderr}")
    return r.stdout.strip()


# --- 1. Şablonu aç -----------------------------------------------------

def sablonu_ac() -> None:
    if CALISMA.exists():
        shutil.rmtree(CALISMA)
    CALISMA.mkdir(parents=True)
    with zipfile.ZipFile(SABLON) as z:
        z.extractall(CALISMA)
    print(f"1) Şablon açıldı: {CALISMA.relative_to(KOK)}")


# --- 2. Yapısal iş: düzenleri çoğalt -----------------------------------

def slaytlari_olustur() -> list[str]:
    """Her hedef slayt için şablonun uygun düzenini kopyalar.

    Şablonun kendi 10 slaydı sonda silinecek; bu yüzden önce hepsinin
    kopyaları üretilir, sonra sıralama yalnızca kopyalardan kurulur.
    """
    uretilen: list[str] = []
    for i, s in enumerate(SLAYTLAR, 1):
        kaynak = f"slide{s['sablon']}.xml"
        cikti = kabuk(str(ADD_SLIDE), str(CALISMA), kaynak)
        # "Created ppt/slides/slide17.xml from slide6.xml"
        m = re.search(r"(slide\d+\.xml)", cikti)
        if not m:
            raise SystemExit(f"add_slide çıktısı okunamadı: {cikti}")
        uretilen.append(m.group(1))
        print(f"   {i:2d}. {kaynak} -> {m.group(1)}  ({s['baslik'][:38]})")
    return uretilen


def sirayi_kur(uretilen: list[str]) -> None:
    """<p:sldIdLst> yalnızca yeni slaytları, doğru sırada içersin."""
    pres = CALISMA / "ppt/presentation.xml"
    rels = CALISMA / "ppt/_rels/presentation.xml.rels"

    # slideN.xml -> rId eşlemesi
    r = rels.read_text(encoding="utf-8")
    harita = {
        Path(m.group(2)).name: m.group(1)
        for m in re.finditer(r'Id="(rId\d+)"[^>]*Target="([^"]*slides/slide\d+\.xml)"', r)
    }

    x = pres.read_text(encoding="utf-8")
    yeni_liste = "".join(
        f'<p:sldId id="{256 + i}" r:id="{harita[ad]}"/>' for i, ad in enumerate(uretilen)
    )
    x2 = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", f"<p:sldIdLst>{yeni_liste}</p:sldIdLst>", x, flags=re.S)
    assert x2 != x, "sldIdLst değiştirilemedi"
    pres.write_text(x2, encoding="utf-8")
    print(f"2) Sıra kuruldu: {len(uretilen)} slayt")


def temizle() -> None:
    print("3) " + kabuk(str(CLEAN), str(CALISMA)).replace("\n", "\n   "))


# --- 4. Paketle --------------------------------------------------------

def paketle() -> None:
    if CIKTI.exists():
        CIKTI.unlink()
    subprocess.run(["zip", "-Xrq", str(CIKTI), "."], cwd=CALISMA, check=True)
    boyut = CIKTI.stat().st_size / 1e6
    print(f"4) Paketlendi: {CIKTI.relative_to(KOK)} ({boyut:.1f} MB)")


# --- 4. İçerik: metinleri yaz ------------------------------------------

def _paragrafi_doldur(para, metin: str, ornek_rpr=None) -> None:
    """Paragrafın ilk run'ına metni yazar, kalan run'ları siler.

    `text_frame.text = ...` kullanılmıyor: o, paragrafı tek biçimsiz run'a
    indirger ve şablonun punto/renk ayarı kaybolur. İlk run'ın <a:rPr>'si
    korunduğu için biçim aynen kalır.

    Şablonda run'ı olmayan BOŞ paragraflar var (ör. slide8'de p3, aradaki
    boşluğu veren satır). Bunlar sessizce atlanınca bir madde kayboluyordu —
    demo slaytlarında 5 maddenin 4'ü görünüyordu. Artık boş paragrafa,
    komşusunun biçimi kopyalanarak yeni bir run ekleniyor.
    """
    import copy

    runs = para.runs
    if not runs:
        r = para.add_run()
        if ornek_rpr is not None:
            r._r.insert(0, copy.deepcopy(ornek_rpr))
        r.text = metin
        return
    runs[0].text = metin
    for r in runs[1:]:
        r._r.getparent().remove(r._r)


def _kutuyu_doldur(shape, satirlar: list[str]) -> None:
    """Metin kutusuna satırları yazar; fazla paragrafları siler.

    Yazdıktan sonra sonucu okuyup doğrular: sessizce kaybolan madde olmasın.
    """
    import copy

    tf = shape.text_frame
    # Boş paragraflara verilecek örnek biçim: ilk dolu run'ın <a:rPr>'si
    ornek = None
    for para in tf.paragraphs:
        for r in para.runs:
            ornek = r._r.find(
                "{http://schemas.openxmlformats.org/drawingml/2006/main}rPr"
            )
            break
        if ornek is not None:
            break

    for i, satir in enumerate(satirlar):
        if i < len(tf.paragraphs):
            _paragrafi_doldur(tf.paragraphs[i], satir, ornek)
        else:  # şablonda yeterli paragraf yoksa sonuncuyu kopyala
            yeni = copy.deepcopy(tf.paragraphs[-1]._p)
            tf.paragraphs[-1]._p.getparent().append(yeni)
            _paragrafi_doldur(tf.paragraphs[i], satir, ornek)

    for para in list(tf.paragraphs)[len(satirlar):]:
        para._p.getparent().remove(para._p)

    yazilan = [p.text for p in tf.paragraphs]
    if yazilan != satirlar:
        raise SystemExit(
            "Madde kaybı!\n  beklenen: " + repr(satirlar) + "\n  yazılan : " + repr(yazilan)
        )


def _kutular(slayt):
    """Slayttaki dolu metin kutularını (başlık, gövde) ayırır.

    Şablonda başlık 36-48pt, gövde 16pt. Punto ile ayırmak isim tahmininden
    güvenli — kopyalanan slaytlarda şekil adları değişebiliyor.
    """
    baslik = govde = None
    for sh in slayt.shapes:
        if not sh.has_text_frame or not sh.text_frame.text.strip():
            continue
        punto = None
        for para in sh.text_frame.paragraphs:
            for r in para.runs:
                if r.font.size:
                    punto = r.font.size.pt
                    break
            if punto:
                break
        if punto and punto >= 30:
            baslik = sh
        elif punto:
            govde = sh
    return baslik, govde


def metinleri_yaz() -> None:
    from pptx import Presentation
    from pptx.util import Inches, Pt

    p = Presentation(CIKTI)
    for i, (slayt, s) in enumerate(zip(p.slides, SLAYTLAR), 1):
        baslik, govde = _kutular(slayt)

        if baslik is not None:
            _kutuyu_doldur(baslik, [s["baslik"].replace("\n", " ")])

        if s["tip"] in ("kapak", "kapanis"):
            # Kapakta tek kutu var; alt başlık için küçük bir kutu ekliyoruz.
            if s.get("altbaslik") and baslik is not None:
                kutu = slayt.shapes.add_textbox(
                    Inches(0), baslik.top + baslik.height + Inches(0.12),
                    Inches(13.33), Inches(0.45),
                )
                tf = kutu.text_frame
                tf.word_wrap = True
                r = tf.paragraphs[0].add_run()
                r.text = s["altbaslik"]
                r.font.size = Pt(16)
                r.font.name = "Tahoma"
                from pptx.dml.color import RGBColor
                r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                from pptx.enum.text import PP_ALIGN
                tf.paragraphs[0].alignment = PP_ALIGN.CENTER
        elif govde is not None:
            _kutuyu_doldur(govde, s.get("maddeler", []))

        if s.get("not_"):
            slayt.notes_slide.notes_text_frame.text = " ".join(s["not_"].split())

        print(f"   {i:2d}. {s['baslik'][:44]}")

    p.save(CIKTI)
    print(f"5) Metinler yazıldı: {len(SLAYTLAR)} slayt")


# --- 6. Yerleşim düzeltmeleri ------------------------------------------

SLAYT_G = 13.333          # inç
KENAR = 0.5
TAHOMA = "/System/Library/Fonts/Supplemental/Tahoma.ttf"


def _metin_genisligi(metin: str, punto: float) -> float:
    """Metnin inç cinsinden genişliği — gerçek font metriğiyle.

    Şablonun gövde fontu Calibri ve bu makinede yok; LibreOffice ikame font
    koyduğu için önizlemedeki genişlik yanıltıcı olabiliyor. Başlıklar Tahoma
    ve o sistemde mevcut, bu yüzden ölçüm gerçek dosyadan yapılıyor.
    """
    from PIL import ImageFont

    px = int(punto * 4)                       # 4 px/pt -> yeterli çözünürlük
    f = ImageFont.truetype(TAHOMA, px)
    return f.getlength(metin) / (px / punto) / 72.0


def yerlesimi_duzelt() -> None:
    """Şablondan gelen taşmaları kapatır.

    İki sorun var, ikisi de şablonun kendisinden geliyor:
      1. Bazı başlık kutuları slaydın sağ kenarını aşıyor (ör. x=7.14 + 10.12").
         Metin sola hizalı olduğu için sağdaki mavi şeklin üstüne biniyordu.
      2. Başlık 40pt'de tek satıra sığmayınca ikinci satır aşağı taşıp gövde
         metniyle çakışıyordu (kutu yüksekliği 0.77").
    Çözüm: kutuyu slayda sığdır, sonra punto'yu tek satıra sığana kadar düşür.
    """
    from pptx import Presentation
    from pptx.util import Emu, Inches, Pt

    p = Presentation(CIKTI)
    duzeltme = 0

    for i, (slayt, s) in enumerate(zip(p.slides, SLAYTLAR), 1):
        baslik, govde = _kutular(slayt)

        # --- gövde: paragraflar arasına nefes payı ---
        if govde is not None:
            for para in govde.text_frame.paragraphs:
                para.space_after = Pt(8)

        if baslik is None or s["tip"] in ("kapak", "kapanis"):
            continue

        # --- 1. kutuyu slayda sığdır (hem sol hem sağ) ---
        sol = Emu(baslik.left).inches
        gen = Emu(baslik.width).inches

        # Sol taşma: şablonda x=-2.07 olan kutular var; metin sola hizalı
        # olduğu için başlığın ilk harfleri slaydın dışında kalıyordu
        # ("Halüsinasyonu" -> "alüsinasyonu" diye görünüyordu).
        if sol < KENAR:
            fark = KENAR - sol
            baslik.left = Inches(KENAR)
            gen = max(gen - fark, 3.0)
            baslik.width = Inches(gen)
            sol = KENAR
            duzeltme += 1

        if sol + gen > SLAYT_G - KENAR:
            gen = SLAYT_G - KENAR - sol
            baslik.width = Inches(gen)
            duzeltme += 1

        # --- 2. punto'yu tek satıra sığdır ---
        metin = baslik.text_frame.text
        punto = next(
            (r.font.size.pt for para in baslik.text_frame.paragraphs
             for r in para.runs if r.font.size), 40.0
        )
        kullanilabilir = gen - 0.2          # kutu iç dolgusu payı
        while punto > 24 and _metin_genisligi(metin, punto) > kullanilabilir:
            punto -= 1
        if _metin_genisligi(metin, punto) > kullanilabilir:
            print(f"   ! s{i}: başlık 24pt'de bile sığmıyor -> {metin[:40]}")
        for para in baslik.text_frame.paragraphs:
            for r in para.runs:
                r.font.size = Pt(punto)

    p.save(CIKTI)
    print(f"6) Yerleşim düzeltildi ({duzeltme} kutu slayda sığdırıldı)")


# --- 7. Diyagramlar ----------------------------------------------------

#: Şablonun mavi şekillerinin OLMADIĞI boş alan (inç). Her düzen için ayrı,
#: çünkü lekeler her slaytta farklı köşede duruyor.
GUVENLI_ALAN = {
    4: dict(x=0.48, y=2.85, w=7.70, h=3.45),   # sağda mavi panel var
    5: dict(x=0.70, y=2.60, w=8.20, h=3.30),   # sağ üst + sol alt leke
    6: dict(x=0.51, y=2.78, w=8.60, h=3.45),   # sağ alt leke
    7: dict(x=1.20, y=2.62, w=9.10, h=3.30),   # sol üst + sağ alt leke
}


def _diyagram_tanimlari():
    """Hangi slayta hangi görsel gelecek.

    Diyagram gelen slaytta madde listesi kaldırılır — ikisi birden slayda
    sığmaz ve zaten aynı şeyi iki kez anlatmış olurdu. Anlatılacak ayrıntı
    konuşmacı notunda duruyor.
    """
    import diyagram as D

    return {
        3: lambda sl, r: D.kartlar(sl, dict(r, h=1.85), [
            ("Ürün · Must", "Mağazadaki ürünün fotoğrafı. Tanıma, fiyat doğrulaması "
                            "ve alabilirlik kararı.", "mavi"),
            ("Restoran · Should", "Mekân ve semt tahmini. Kişi başı ortalamadan "
                                  "toplam hesap.", "mavi"),
            ("Araç · Could", "Marka-model tahmini. Sıfır/2. el fiyat ve taşıt "
                             "kredisi taksiti.", "mavi"),
        ]),
        7: lambda sl, r: D.kartlar(sl, dict(r, h=1.85), [
            ("Dar Bütçe", "28.000 TL gelir, 8.000 TL limit. Nefes payı dar — "
                          "dürüst ret ve birikim planı.", "kirmizi"),
            ("Yeni Mezun", "32.000 TL gelir ama limit küçük. Kısıt gelir değil, "
                           "limitin kendisi.", "amber"),
            ("Orta Gelir", "65.000 TL gelir, 32.000 TL limit. Hazır limitin "
                           "içinde kalıyor.", "yesil"),
        ]),
        8: lambda sl, r: D.metrikler(sl, dict(r, h=1.5), [
            ("408", "otomatik test"),
            ("3/3", "senaryo uçtan uca"),
            ("213", "araç modeli"),
            ("7", "demo personası"),
            ("53", "commit"),
        ]),
        9: lambda sl, r: D.mimari(sl, r),
        10: lambda sl, r: D.akis(sl, dict(r, h=1.95), [
            ("Yazılana bak", "Niyet varsa hiç model çağrısı yapılmaz."),
            ("Fotoğrafa bak", "Ucuz bir ön eleme çağrısı sınıflandırır."),
            ("Kullanıcıya sor", "Model emin değilse tahmin edilmez, sorulur."),
        ]),
        13: lambda sl, r: D.merdiven(sl, dict(r, y=3.05, h=3.05), [
            ("Hazır limit", "Tutar mevcut limitin içindeyse en basit çözüm.", "yesil"),
            ("Limit artırımı", "Bütçe uygun ama limit yetmiyorsa.", "mavi"),
            ("İhtiyaç kredisi", "Limit ürünleri yetmiyorsa cevap “alamazsın” değil.", "mavi"),
            ("Birikim planı", "Hiçbiri yetmezse borç büyütülmez.", "amber"),
        ]),
        16: lambda sl, r: D.katmanlar(sl, dict(r, h=2.9), [
            (1, "Şema kısıtı", "Model serbest metin değil, geçerli JSON döndürmek zorunda."),
            (2, "Aralık zorunluluğu", "Tek sayı yasak; geniş aralık “emin değilim” demek."),
            (3, "Kullanıcı doğrulaması", "Hesap, modelin tahminiyle değil onaylanan fiyatla yapılır."),
            (4, "Güvenli geri dönüş", "Bozuk çıktıda marka/fiyat uydurulmaz, soru sorulur."),
        ]),
        19: lambda sl, r: D.metrikler(sl, dict(r, h=1.5), [
            ("53.514", "işlenen gerçek ilan"),
            ("180", "model gerçek veriden"),
            ("40", "marka yedek aralığı"),
            ("0", "çalışma anında dış çağrı"),
        ]),
        20: lambda sl, r: D.kartlar(sl, dict(r, h=2.0), [
            ("İki paket, zıt doğru", "Arayüz ve backend aynı tutara farklı cevap "
                                     "veriyordu; ikisi de yeşildi.", "kirmizi"),
            ("Maskelenen arıza", "Token sınırı yüzünden kesilen yanıt, “model "
                                 "anlamadı” gibi göründü.", "kirmizi"),
            ("Yanlış teşhis", "“Veri sette yok” dedik; script eliyormuş. "
                              "18 → 180 model.", "kirmizi"),
        ]),
    }


def diyagramlari_ciz() -> None:
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parent))
    from pptx import Presentation

    tanimlar = _diyagram_tanimlari()
    p = Presentation(CIKTI)
    cizilen = 0

    for i, (slayt, s) in enumerate(zip(p.slides, SLAYTLAR), 1):
        if i not in tanimlar:
            continue
        alan = GUVENLI_ALAN.get(s["sablon"])
        if alan is None:
            print(f"   ! s{i}: sablon {s['sablon']} için güvenli alan tanımsız")
            continue

        # Madde listesini kaldır — yerine diyagram geliyor.
        _, govde = _kutular(slayt)
        if govde is not None:
            govde._element.getparent().remove(govde._element)

        tanimlar[i](slayt, dict(alan))
        cizilen += 1
        print(f"   {i:2d}. diyagram çizildi — {s['baslik'][:40]}")

    p.save(CIKTI)
    print(f"7) {cizilen} slayda diyagram eklendi")


def main() -> None:
    sablonu_ac()
    uretilen = slaytlari_olustur()
    sirayi_kur(uretilen)
    temizle()
    paketle()
    metinleri_yaz()
    yerlesimi_duzelt()
    diyagramlari_ciz()


if __name__ == "__main__":
    main()
