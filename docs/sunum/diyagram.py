# -*- coding: utf-8 -*-
"""Slaytlara çizilen diyagramlar — hepsi PowerPoint şekli, resim değil.

Neden şekil, neden resim değil: şekiller her çözünürlükte keskin kalır, metni
seçilebilir/aranabilir olur ve ekip sunumdan önce doğrudan PowerPoint'te
düzeltebilir. Resim gömseydik bunların üçü de kaybolurdu.

## Görsel sistem

İlk sürüm ince mavi çerçeveli beyaz kutulardan oluşuyordu; slaytlar solgun
ve tarihsiz duruyordu. Üç kural değişti:

1. **Hakimiyet.** Ana kutular DOLU mavi, metin beyaz. Mavi artık bir çizgi
   rengi değil, slaydın hakim rengi. İkincil kutular açık mavi tint; çerçeve
   yok, ayrım dolgudan geliyor.
2. **Kenar şeridi yok.** Kutunun bir kenarına atılan ince renkli şerit
   "AI yapımı" görüntüsünün en bilinen işareti. Ayrım için dolgu ve daire
   kullanılıyor.
3. **Boyut kontrastı.** Rakamlar 60pt+, başlıklar 36pt+, gövde 12-13pt.
   Ortada punto kalabalığı yok.

Motif: **dolu daire içinde numara**. Akışta, katmanlarda ve merdivende aynı
öge tekrar ediyor.
"""

from __future__ import annotations

from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

MAVI = RGBColor(0x0C, 0x65, 0xFF)       # kurumsal mavi — hakim renk
MAVI_KOYU = RGBColor(0x06, 0x33, 0x8C)
MAVI_TINT = RGBColor(0xE8, 0xF1, 0xFF)  # açık dolgu
MAVI_SOLUK = RGBColor(0xB9, 0xD4, 0xFF)  # koyu zeminde ikincil metin
GRI = RGBColor(0x53, 0x5C, 0x6A)
BEYAZ = RGBColor(0xFF, 0xFF, 0xFF)
YESIL = RGBColor(0x14, 0x6B, 0x3A)
AMBER = RGBColor(0x9A, 0x66, 0x00)
KIRMIZI = RGBColor(0xA8, 0x1F, 0x18)

RENKLER = {"mavi": MAVI, "yesil": YESIL, "amber": AMBER, "kirmizi": KIRMIZI}


# --------------------------------------------------------------- temel ögeler

def _kutu(slayt, x, y, w, h, *, dolgu=None, cizgi=None, yuvarlak=True):
    sekil = slayt.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if yuvarlak else MSO_SHAPE.RECTANGLE,
        Inches(x), Inches(y), Inches(w), Inches(h),
    )
    if yuvarlak:
        sekil.adjustments[0] = 0.06
    if dolgu is None:
        sekil.fill.background()
    else:
        sekil.fill.solid()
        sekil.fill.fore_color.rgb = dolgu
    if cizgi is None:
        sekil.line.fill.background()
    else:
        sekil.line.color.rgb = cizgi
        sekil.line.width = Pt(1)
    sekil.shadow.inherit = False
    return sekil


def _yazi(sekil, satirlar, *, hiza=PP_ALIGN.LEFT, dikey=MSO_ANCHOR.TOP,
          dolgu_sol=0.14):
    """satirlar: [(metin, punto, renk, kalın)]"""
    tf = sekil.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = dikey
    tf.margin_left = tf.margin_right = Inches(dolgu_sol)
    tf.margin_top = tf.margin_bottom = Inches(0.06)
    for i, (metin, punto, renk, kalin) in enumerate(satirlar):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.alignment = hiza
        para.space_after = Pt(3)
        r = para.add_run()
        r.text = metin
        r.font.size = Pt(punto)
        r.font.bold = kalin
        r.font.color.rgb = renk
        r.font.name = "Tahoma"


def _metin(slayt, x, y, w, h, satirlar, *, hiza=PP_ALIGN.LEFT,
           dikey=MSO_ANCHOR.TOP):
    kutu = slayt.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    # Kutu kenarıyla hizalanabilsin diye iç dolgu sıfırlanır.
    kutu.text_frame.margin_left = kutu.text_frame.margin_right = 0
    _yazi(kutu, satirlar, hiza=hiza, dikey=dikey, dolgu_sol=0)
    return kutu


def _daire(slayt, x, y, cap, metin, *, dolgu=MAVI, yazi_renk=BEYAZ, punto=13):
    """Motif: dolu daire içinde numara."""
    d = slayt.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y),
                               Inches(cap), Inches(cap))
    d.fill.solid()
    d.fill.fore_color.rgb = dolgu
    d.line.fill.background()
    d.shadow.inherit = False
    _yazi(d, [(metin, punto, yazi_renk, True)], hiza=PP_ALIGN.CENTER,
          dikey=MSO_ANCHOR.MIDDLE, dolgu_sol=0)
    return d


def _ok_sag(slayt, x, y, uzunluk, renk=None):
    ok = slayt.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(x), Inches(y),
                                Inches(uzunluk), Inches(0.2))
    ok.fill.solid()
    ok.fill.fore_color.rgb = renk or MAVI_SOLUK
    ok.line.fill.background()
    ok.shadow.inherit = False
    return ok


def _ok_asagi(slayt, x, y, uzunluk, renk=None):
    ok = slayt.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Inches(x), Inches(y),
                                Inches(0.2), Inches(uzunluk))
    ok.fill.solid()
    ok.fill.fore_color.rgb = renk or MAVI_SOLUK
    ok.line.fill.background()
    ok.shadow.inherit = False
    return ok


# ---------------------------------------------------------------- kartlar

def kartlar(slayt, r, ogeler, *, dolu=True):
    """Yan yana kartlar. ogeler: [(başlık, açıklama, renk_adı)]

    dolu=True  -> kart rengiyle DOLU, metin beyaz (hakim görünüm)
    dolu=False -> açık tint dolgu, metin renkli (ikincil)
    """
    n = len(ogeler)
    bosluk = 0.24
    w = (r["w"] - bosluk * (n - 1)) / n
    for i, (bas, acik, renk_ad) in enumerate(ogeler):
        renk = RENKLER.get(renk_ad, MAVI)
        x = r["x"] + i * (w + bosluk)
        if dolu:
            _kutu(slayt, x, r["y"], w, r["h"], dolgu=renk)
            bas_renk, acik_renk = BEYAZ, MAVI_SOLUK if renk is MAVI else BEYAZ
        else:
            _kutu(slayt, x, r["y"], w, r["h"], dolgu=MAVI_TINT)
            bas_renk, acik_renk = renk, GRI
        _metin(slayt, x + 0.22, r["y"] + 0.22, w - 0.44, 0.5,
               [(bas, 17, bas_renk, True)])
        _metin(slayt, x + 0.22, r["y"] + 0.78, w - 0.44, r["h"] - 1.0,
               [(acik, 12.5, acik_renk, False)])


# ------------------------------------------------------------------ akış

def akis(slayt, r, adimlar):
    """Soldan sağa numaralı akış. adimlar: [(başlık, açıklama)]"""
    n = len(adimlar)
    ok_g = 0.5
    w = (r["w"] - ok_g * (n - 1)) / n
    for i, (bas, acik) in enumerate(adimlar):
        x = r["x"] + i * (w + ok_g)
        _kutu(slayt, x, r["y"], w, r["h"], dolgu=MAVI_TINT)
        _daire(slayt, x + w / 2 - 0.22, r["y"] + 0.22, 0.44, str(i + 1))
        _metin(slayt, x + 0.18, r["y"] + 0.8, w - 0.36, 0.42,
               [(bas, 14, MAVI_KOYU, True)], hiza=PP_ALIGN.CENTER)
        _metin(slayt, x + 0.18, r["y"] + 1.26, w - 0.36, r["h"] - 1.4,
               [(acik, 12, GRI, False)], hiza=PP_ALIGN.CENTER)
        if i < n - 1:
            _ok_sag(slayt, x + w + 0.1, r["y"] + r["h"] / 2 - 0.1, ok_g - 0.2)


# -------------------------------------------------------------- merdiven

def merdiven(slayt, r, basamaklar, *, koyu=False):
    """Yükselen basamaklar. basamaklar: [(başlık, açıklama, renk_adı)]

    Kenar şeridi YOK — ayrım dolgu renginden ve yükseklikten geliyor.
    Son basamak (birikim planı) kasıtlı olarak farklı renkte: merdivenin
    sonu borç değil, birikim.
    """
    n = len(basamaklar)
    bosluk = 0.22
    w = (r["w"] - bosluk * (n - 1)) / n
    taban = r["y"] + r["h"]
    for i, (bas, acik, renk_ad) in enumerate(basamaklar):
        renk = RENKLER.get(renk_ad, MAVI)
        h = r["h"] * (0.55 + 0.15 * i / max(n - 1, 1))
        x = r["x"] + i * (w + bosluk)
        y = taban - h
        if koyu:
            _kutu(slayt, x, y, w, h, dolgu=BEYAZ)
            bas_renk, acik_renk = renk, GRI
        else:
            _kutu(slayt, x, y, w, h, dolgu=renk)
            bas_renk = BEYAZ
            acik_renk = MAVI_SOLUK if renk is MAVI else BEYAZ
        _daire(slayt, x + 0.22, y + 0.24, 0.4, str(i + 1),
               dolgu=BEYAZ if not koyu else renk,
               yazi_renk=renk if not koyu else BEYAZ, punto=12)
        _metin(slayt, x + 0.22, y + 0.78, w - 0.44, 0.46,
               [(bas, 15, bas_renk, True)])
        _metin(slayt, x + 0.22, y + 1.26, w - 0.44, h - 1.44,
               [(acik, 12, acik_renk, False)])


# -------------------------------------------------------------- katmanlar

def katmanlar(slayt, r, ogeler):
    """Üst üste yatay bantlar. ogeler: [(numara, başlık, açıklama)]"""
    n = len(ogeler)
    bosluk = 0.14
    h = (r["h"] - bosluk * (n - 1)) / n
    for i, (num, bas, acik) in enumerate(ogeler):
        y = r["y"] + i * (h + bosluk)
        _kutu(slayt, r["x"], y, r["w"], h, dolgu=MAVI_TINT)
        _daire(slayt, r["x"] + 0.2, y + h / 2 - 0.19, 0.38, str(num), punto=13)
        _metin(slayt, r["x"] + 0.78, y, 2.9, h,
               [(bas, 14, MAVI_KOYU, True)], dikey=MSO_ANCHOR.MIDDLE)
        _metin(slayt, r["x"] + 3.75, y, r["w"] - 3.95, h,
               [(acik, 12.5, GRI, False)], dikey=MSO_ANCHOR.MIDDLE)


# -------------------------------------------------------------- metrikler

def metrikler(slayt, r, ogeler, *, koyu=False):
    """Büyük rakam + küçük etiket. ogeler: [(rakam, etiket)]

    Rakamlar 60pt: skill'in "large stat callouts" kuralı. İlk sürümde 30pt'ydi
    ve gövde metninden ayrışmıyordu.
    """
    n = len(ogeler)
    bosluk = 0.22
    w = (r["w"] - bosluk * (n - 1)) / n
    for i, (rakam, etiket) in enumerate(ogeler):
        x = r["x"] + i * (w + bosluk)
        if koyu:
            _kutu(slayt, x, r["y"], w, r["h"], dolgu=RGBColor(0x0A, 0x4A, 0xB8))
            sayi_renk, etiket_renk = BEYAZ, MAVI_SOLUK
        else:
            _kutu(slayt, x, r["y"], w, r["h"], dolgu=MAVI_TINT)
            sayi_renk, etiket_renk = MAVI, GRI
        # Rakam kutuya sığmalı: "53" ile "53.514" aynı puntoda durmaz.
        # Kaba ama güvenilir ölçüt: karakter başına ~0.62 x punto/72 inç.
        punto = 40
        while punto > 20 and len(rakam) * punto * 0.62 / 72 > w - 0.3:
            punto -= 2
        _metin(slayt, x + 0.1, r["y"] + 0.16, w - 0.2, 0.86,
               [(rakam, punto, sayi_renk, True)], hiza=PP_ALIGN.CENTER)
        _metin(slayt, x + 0.1, r["y"] + 1.02, w - 0.2, r["h"] - 1.12,
               [(etiket, 11.5, etiket_renk, False)], hiza=PP_ALIGN.CENTER)


# ---------------------------------------------------------------- mimari

def mimari(slayt, r):
    """Üç katmanlı bileşen diyagramı: arayüz -> yönlendirici -> servisler."""
    x, y, w = r["x"], r["y"], r["w"]

    ust = _kutu(slayt, x, y, w, 0.78, dolgu=MAVI_TINT)
    _yazi(ust, [("Arayüz — React", 14, MAVI_KOYU, True),
                ("Sohbet · fotoğraf yükleme · karar kartı · teklif listesi",
                 12, GRI, False)],
          dikey=MSO_ANCHOR.MIDDLE, dolgu_sol=0.24)

    _ok_asagi(slayt, x + w / 2 - 0.1, y + 0.86, 0.3)

    orta = _kutu(slayt, x, y + 1.22, w, 0.9, dolgu=MAVI)
    _yazi(orta, [("Yönlendirici — FastAPI", 15, BEYAZ, True),
                 ("Senaryoyu seçer · sıradaki soruyu belirler · cevabı kurar",
                  12, MAVI_SOLUK, False)],
          dikey=MSO_ANCHOR.MIDDLE, dolgu_sol=0.24)

    _ok_asagi(slayt, x + w / 2 - 0.1, y + 2.2, 0.3)

    servisler = [
        ("Görsel model", "fotoğrafı okur"),
        ("Fiyat servisi", "213 model"),
        ("Karar motoru", "üç eşik"),
        ("Kredi servisi", "saf Python"),
    ]
    bosluk = 0.22
    sw = (w - bosluk * (len(servisler) - 1)) / len(servisler)
    for i, (bas, acik) in enumerate(servisler):
        k = _kutu(slayt, x + i * (sw + bosluk), y + 2.58, sw, 0.82,
                  dolgu=MAVI_TINT)
        _yazi(k, [(bas, 13, MAVI_KOYU, True), (acik, 11.5, GRI, False)],
              hiza=PP_ALIGN.CENTER, dikey=MSO_ANCHOR.MIDDLE, dolgu_sol=0.1)


# ------------------------------------------------------------ öncesi/sonrası

def oncesi_sonrasi(slayt, r):
    """İki panel: bugünkü ekran vs bizim akış.

    Bilerek şematik çizim — gerçek banka uygulamasının ekran görüntüsü
    kullanılmıyor. Sağ panel DOLU mavi: farkı renk hakimiyetiyle anlatıyor.
    """
    bosluk = 0.45
    w = (r["w"] - bosluk) / 2
    h = r["h"]

    # --- Bugün: solgun, tek bilgi ---
    _kutu(slayt, r["x"], r["y"], w, h, dolgu=RGBColor(0xEF, 0xF1, 0xF4))
    _metin(slayt, r["x"] + 0.3, r["y"] + 0.26, w - 0.6, 0.3,
           [("BUGÜN", 12, GRI, True)])
    _metin(slayt, r["x"] + 0.3, r["y"] + 0.68, w - 0.6, 0.34,
           [("Hazır Limitim", 13, GRI, False)])
    _metin(slayt, r["x"] + 0.3, r["y"] + 1.04, w - 0.6, 1.0,
           [("32.000 TL", 46, RGBColor(0x9A, 0xA3, 0xAF), True)])
    _metin(slayt, r["x"] + 0.3, r["y"] + 2.1, w - 0.6, h - 2.35,
           [("Ekranda bu kadar var. Ürünün fiyatını bulmak, bütçeye uyup "
             "uymadığını hesaplamak ve hangi ödeme seçeneğinin doğru olduğuna "
             "karar vermek kullanıcıya kalıyor.", 12, GRI, False)])

    # --- Bizim akış: dolu mavi ---
    x2 = r["x"] + w + bosluk
    _kutu(slayt, x2, r["y"], w, h, dolgu=MAVI)
    _metin(slayt, x2 + 0.3, r["y"] + 0.26, w - 0.6, 0.3,
           [("LİMİTİNİ KONUŞTUR", 12, BEYAZ, True)])

    adimlar = [
        ("Fotoğraf", "kullanıcı gördüğü şeyi gönderir"),
        ("Tanıma", "ne olduğu ve tahmini fiyatı"),
        ("Doğrulama", "fiyatı kullanıcı onaylar"),
        ("Gerekçeli karar", "eşiklerle ve teklifle birlikte"),
    ]
    ust = r["y"] + 0.74
    satir_h = (h - 0.95) / len(adimlar)
    for i, (bas, acik) in enumerate(adimlar):
        y = ust + i * satir_h
        _daire(slayt, x2 + 0.3, y + 0.06, 0.3, str(i + 1),
               dolgu=BEYAZ, yazi_renk=MAVI, punto=11)
        _metin(slayt, x2 + 0.72, y, w - 1.0, satir_h,
               [(bas, 14, BEYAZ, True), (acik, 11.5, MAVI_SOLUK, False)])
