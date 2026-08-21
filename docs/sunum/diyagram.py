# -*- coding: utf-8 -*-
"""Slaytlara çizilen diyagramlar — hepsi PowerPoint şekli, resim değil.

Neden şekil, neden resim değil: şekiller her çözünürlükte keskin kalır, metni
seçilebilir/aranabilir olur ve ekip sunumdan önce doğrudan PowerPoint'te
düzeltebilir. Resim gömseydik bunların üçü de kaybolurdu.

Her fonksiyon bir "güvenli dikdörtgen" alır (şablonun mavi şekillerinin
olmadığı boş alan) ve içine çizer.
"""

from __future__ import annotations

from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

MAVI = RGBColor(0x0C, 0x65, 0xFF)      # kurumsal mavi
MAVI_KOYU = RGBColor(0x06, 0x3E, 0xA8)
MAVI_ACIK = RGBColor(0xE3, 0xEE, 0xFF)  # dolgu için çok açık ton
GRI = RGBColor(0x5A, 0x63, 0x70)
BEYAZ = RGBColor(0xFF, 0xFF, 0xFF)
YESIL = RGBColor(0x1F, 0x7A, 0x45)
AMBER = RGBColor(0xA8, 0x72, 0x0B)
KIRMIZI = RGBColor(0xB3, 0x26, 0x1E)

RENKLER = {"mavi": MAVI, "yesil": YESIL, "amber": AMBER, "kirmizi": KIRMIZI}


def _kutu(slayt, x, y, w, h, *, dolgu=None, cizgi=None, yuvarlak=True):
    sekil = slayt.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if yuvarlak else MSO_SHAPE.RECTANGLE,
        Inches(x), Inches(y), Inches(w), Inches(h),
    )
    if yuvarlak:
        sekil.adjustments[0] = 0.08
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


def _yazi(sekil, satirlar, *, hiza=PP_ALIGN.LEFT, dikey=MSO_ANCHOR.TOP):
    """satirlar: [(metin, punto, renk, kalın)]"""
    tf = sekil.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = dikey
    tf.margin_left = tf.margin_right = Inches(0.12)
    tf.margin_top = tf.margin_bottom = Inches(0.06)
    for i, (metin, punto, renk, kalin) in enumerate(satirlar):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.alignment = hiza
        para.space_after = Pt(2)
        r = para.add_run()
        r.text = metin
        r.font.size = Pt(punto)
        r.font.bold = kalin
        r.font.color.rgb = renk
        r.font.name = "Tahoma"


def _serbest_yazi(slayt, x, y, w, h, satirlar, *, hiza=PP_ALIGN.LEFT,
                  dikey=MSO_ANCHOR.TOP):
    kutu = slayt.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    _yazi(kutu, satirlar, hiza=hiza, dikey=dikey)
    return kutu


def _ok_sag(slayt, x, y, uzunluk, kalinlik=0.055):
    ok = slayt.shapes.add_shape(
        MSO_SHAPE.RIGHT_ARROW, Inches(x), Inches(y),
        Inches(uzunluk), Inches(kalinlik * 4),
    )
    ok.fill.solid()
    ok.fill.fore_color.rgb = RGBColor(0xBB, 0xD2, 0xF5)
    ok.line.fill.background()
    ok.shadow.inherit = False
    return ok


def _ok_asagi(slayt, x, y, uzunluk):
    ok = slayt.shapes.add_shape(
        MSO_SHAPE.DOWN_ARROW, Inches(x), Inches(y), Inches(0.22), Inches(uzunluk)
    )
    ok.fill.solid()
    ok.fill.fore_color.rgb = RGBColor(0xBB, 0xD2, 0xF5)
    ok.line.fill.background()
    ok.shadow.inherit = False
    return ok


# ---------------------------------------------------------------- kartlar

def kartlar(slayt, r, ogeler, *, numarali=False):
    """Yan yana kartlar. ogeler: [(başlık, açıklama, renk_adı)]"""
    n = len(ogeler)
    bosluk = 0.22
    w = (r["w"] - bosluk * (n - 1)) / n
    for i, (bas, acik, renk_ad) in enumerate(ogeler):
        renk = RENKLER.get(renk_ad, MAVI)
        x = r["x"] + i * (w + bosluk)
        _kutu(slayt, x, r["y"], w, r["h"], dolgu=BEYAZ, cizgi=RGBColor(0xD3, 0xDF, 0xF2))
        ust = r["y"] + 0.16
        if numarali:
            d = slayt.shapes.add_shape(
                MSO_SHAPE.OVAL, Inches(x + 0.18), Inches(ust), Inches(0.34), Inches(0.34)
            )
            d.fill.solid(); d.fill.fore_color.rgb = renk
            d.line.fill.background(); d.shadow.inherit = False
            _yazi(d, [(str(i + 1), 12, BEYAZ, True)], hiza=PP_ALIGN.CENTER,
                  dikey=MSO_ANCHOR.MIDDLE)
            ust += 0.44
        _serbest_yazi(slayt, x + 0.06, ust, w - 0.12, 0.42,
                      [(bas, 14, renk, True)])
        _serbest_yazi(slayt, x + 0.06, ust + 0.46, w - 0.12, r["h"] - (ust - r["y"]) - 0.5,
                      [(acik, 11, GRI, False)])


# ------------------------------------------------------------------ akış

def akis(slayt, r, adimlar):
    """Soldan sağa numaralı akış. adimlar: [(başlık, açıklama)]"""
    n = len(adimlar)
    ok_g = 0.42
    w = (r["w"] - ok_g * (n - 1)) / n
    for i, (bas, acik) in enumerate(adimlar):
        x = r["x"] + i * (w + ok_g)
        _kutu(slayt, x, r["y"], w, r["h"], dolgu=MAVI_ACIK)
        d = slayt.shapes.add_shape(
            MSO_SHAPE.OVAL, Inches(x + w / 2 - 0.19), Inches(r["y"] + 0.16),
            Inches(0.38), Inches(0.38),
        )
        d.fill.solid(); d.fill.fore_color.rgb = MAVI
        d.line.fill.background(); d.shadow.inherit = False
        _yazi(d, [(str(i + 1), 13, BEYAZ, True)], hiza=PP_ALIGN.CENTER,
              dikey=MSO_ANCHOR.MIDDLE)
        _serbest_yazi(slayt, x + 0.08, r["y"] + 0.62, w - 0.16, 0.4,
                      [(bas, 13, MAVI_KOYU, True)], hiza=PP_ALIGN.CENTER)
        _serbest_yazi(slayt, x + 0.08, r["y"] + 1.04, w - 0.16, r["h"] - 1.1,
                      [(acik, 10.5, GRI, False)], hiza=PP_ALIGN.CENTER)
        if i < n - 1:
            _ok_sag(slayt, x + w + 0.06, r["y"] + r["h"] / 2 - 0.11, ok_g - 0.12)


# -------------------------------------------------------------- merdiven

def merdiven(slayt, r, basamaklar):
    """Yükselen basamaklar. basamaklar: [(başlık, açıklama, renk_adı)]"""
    n = len(basamaklar)
    bosluk = 0.16
    w = (r["w"] - bosluk * (n - 1)) / n
    taban = r["y"] + r["h"]
    for i, (bas, acik, renk_ad) in enumerate(basamaklar):
        renk = RENKLER.get(renk_ad, MAVI)
        h = r["h"] * (0.46 + 0.18 * i / max(n - 1, 1))
        x = r["x"] + i * (w + bosluk)
        y = taban - h
        _kutu(slayt, x, y, w, h, dolgu=BEYAZ, cizgi=renk)
        serit = _kutu(slayt, x, y, w, 0.09, dolgu=renk, yuvarlak=False)
        serit.line.fill.background()
        _serbest_yazi(slayt, x + 0.05, y + 0.18, w - 0.1, 0.42,
                      [(bas, 13, renk, True)])
        _serbest_yazi(slayt, x + 0.05, y + 0.6, w - 0.1, h - 0.66,
                      [(acik, 10.5, GRI, False)])


# -------------------------------------------------------------- katmanlar

def katmanlar(slayt, r, ogeler):
    """Üst üste yatay bantlar — sıralı savunma katmanları için.

    ogeler: [(numara, başlık, açıklama)]
    """
    n = len(ogeler)
    bosluk = 0.12
    h = (r["h"] - bosluk * (n - 1)) / n
    for i, (num, bas, acik) in enumerate(ogeler):
        y = r["y"] + i * (h + bosluk)
        _kutu(slayt, r["x"], y, r["w"], h, dolgu=MAVI_ACIK)
        d = slayt.shapes.add_shape(
            MSO_SHAPE.OVAL, Inches(r["x"] + 0.14), Inches(y + h / 2 - 0.16),
            Inches(0.32), Inches(0.32),
        )
        d.fill.solid(); d.fill.fore_color.rgb = MAVI
        d.line.fill.background(); d.shadow.inherit = False
        _yazi(d, [(str(num), 12, BEYAZ, True)], hiza=PP_ALIGN.CENTER,
              dikey=MSO_ANCHOR.MIDDLE)
        _serbest_yazi(slayt, r["x"] + 0.58, y + 0.04, 2.5, h - 0.08,
                      [(bas, 12.5, MAVI_KOYU, True)], dikey=MSO_ANCHOR.MIDDLE)
        _serbest_yazi(slayt, r["x"] + 3.15, y + 0.04, r["w"] - 3.3, h - 0.08,
                      [(acik, 11, GRI, False)], dikey=MSO_ANCHOR.MIDDLE)


# -------------------------------------------------------------- metrikler

def metrikler(slayt, r, ogeler):
    """Büyük rakam + küçük etiket. ogeler: [(rakam, etiket)]"""
    n = len(ogeler)
    bosluk = 0.18
    w = (r["w"] - bosluk * (n - 1)) / n
    for i, (rakam, etiket) in enumerate(ogeler):
        x = r["x"] + i * (w + bosluk)
        _kutu(slayt, x, r["y"], w, r["h"], dolgu=BEYAZ, cizgi=RGBColor(0xD3, 0xDF, 0xF2))
        _serbest_yazi(slayt, x + 0.04, r["y"] + 0.16, w - 0.08, 0.7,
                      [(rakam, 30, MAVI, True)], hiza=PP_ALIGN.CENTER)
        _serbest_yazi(slayt, x + 0.04, r["y"] + 0.88, w - 0.08, r["h"] - 0.94,
                      [(etiket, 10.5, GRI, False)], hiza=PP_ALIGN.CENTER)


# ---------------------------------------------------------------- mimari

def mimari(slayt, r):
    """Üç katmanlı bileşen diyagramı: arayüz -> yönlendirici -> servisler."""
    x, y, w = r["x"], r["y"], r["w"]

    ust = _kutu(slayt, x, y, w, 0.62, dolgu=MAVI_ACIK)
    _yazi(ust, [("Arayüz — React", 12.5, MAVI_KOYU, True),
                ("Sohbet · fotoğraf yükleme · karar kartı · teklif listesi", 10.5, GRI, False)],
          dikey=MSO_ANCHOR.MIDDLE)

    _ok_asagi(slayt, x + w / 2 - 0.11, y + 0.68, 0.26)

    orta = _kutu(slayt, x, y + 1.00, w, 0.72, dolgu=MAVI)
    _yazi(orta, [("Yönlendirici — FastAPI", 12.5, BEYAZ, True),
                 ("Senaryoyu seçer · sıradaki soruyu belirler · cevabı kurar",
                  10.5, RGBColor(0xC9, 0xDE, 0xFF), False)],
          dikey=MSO_ANCHOR.MIDDLE)

    _ok_asagi(slayt, x + w / 2 - 0.11, y + 1.78, 0.26)

    servisler = [
        ("Görsel model", "fotoğrafı okur"),
        ("Fiyat servisi", "213 model"),
        ("Karar motoru", "üç eşik"),
        ("Kredi servisi", "saf Python"),
    ]
    bosluk = 0.16
    sw = (w - bosluk * (len(servisler) - 1)) / len(servisler)
    for i, (bas, acik) in enumerate(servisler):
        k = _kutu(slayt, x + i * (sw + bosluk), y + 2.10, sw, 0.68,
                  dolgu=BEYAZ, cizgi=RGBColor(0xB9, 0xCE, 0xEE))
        _yazi(k, [(bas, 11.5, MAVI_KOYU, True), (acik, 10, GRI, False)],
              hiza=PP_ALIGN.CENTER, dikey=MSO_ANCHOR.MIDDLE)


# ------------------------------------------------------------ öncesi/sonrası

def oncesi_sonrasi(slayt, r):
    """İki panel: bugünkü ekran vs bizim akış.

    Bilerek şematik çizim — gerçek banka uygulamasının ekran görüntüsü
    kullanılmıyor. Amaç bilgi yoğunluğu farkını göstermek: solda tek sayı,
    sağda bir akış.
    """
    bosluk = 0.4
    w = (r["w"] - bosluk) / 2
    h = r["h"]

    # --- Bugün ---
    _kutu(slayt, r["x"], r["y"], w, h, dolgu=RGBColor(0xF2, 0xF3, 0xF5),
          cizgi=RGBColor(0xD8, 0xDC, 0xE2))
    _serbest_yazi(slayt, r["x"] + 0.25, r["y"] + 0.2, w - 0.5, 0.34,
                  [("BUGÜN", 11, GRI, True)])
    _serbest_yazi(slayt, r["x"] + 0.25, r["y"] + 0.62, w - 0.5, 0.4,
                  [("Hazır Limitim", 13, GRI, False)])
    _serbest_yazi(slayt, r["x"] + 0.25, r["y"] + 1.0, w - 0.5, 0.9,
                  [("32.000 TL", 40, RGBColor(0x8A, 0x93, 0x9E), True)])
    _serbest_yazi(slayt, r["x"] + 0.25, r["y"] + 1.95, w - 0.5, h - 2.1,
                  [("Ekranda bu kadar var. Ürünün fiyatını bulmak, bütçeye "
                    "uyup uymadığını hesaplamak ve hangi ödeme seçeneğinin "
                    "doğru olduğuna karar vermek kullanıcıya kalıyor.",
                    11, GRI, False)])

    # --- Bizim akış ---
    x2 = r["x"] + w + bosluk
    _kutu(slayt, x2, r["y"], w, h, dolgu=BEYAZ, cizgi=MAVI)
    _serbest_yazi(slayt, x2 + 0.25, r["y"] + 0.2, w - 0.5, 0.34,
                  [("LİMİTİNİ KONUŞTUR", 11, MAVI, True)])

    adimlar = [
        ("Fotoğraf", "kullanıcı gördüğü şeyi gönderir"),
        ("Tanıma", "ne olduğu ve tahmini fiyatı"),
        ("Doğrulama", "fiyatı kullanıcı onaylar"),
        ("Gerekçeli karar", "eşiklerle birlikte, teklifle birlikte"),
    ]
    ust = r["y"] + 0.62
    satir_h = (h - 0.85) / len(adimlar)
    for i, (bas, acik) in enumerate(adimlar):
        y = ust + i * satir_h
        d = slayt.shapes.add_shape(
            MSO_SHAPE.OVAL, Inches(x2 + 0.25), Inches(y + 0.04),
            Inches(0.26), Inches(0.26),
        )
        d.fill.solid(); d.fill.fore_color.rgb = MAVI
        d.line.fill.background(); d.shadow.inherit = False
        _yazi(d, [(str(i + 1), 10, BEYAZ, True)], hiza=PP_ALIGN.CENTER,
              dikey=MSO_ANCHOR.MIDDLE)
        _serbest_yazi(slayt, x2 + 0.6, y, w - 0.85, satir_h,
                      [(bas, 12.5, MAVI_KOYU, True), (acik, 10.5, GRI, False)])
