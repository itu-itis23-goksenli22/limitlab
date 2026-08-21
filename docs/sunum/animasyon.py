# -*- coding: utf-8 -*-
"""Adım adım gösterim — diyagram parçaları tıklandıkça belirir.

Neden elle XML: python-pptx'in animasyon API'si yok. Animasyonlar slaytın
`<p:timing>` ağacında yaşıyor ve oraya doğrudan yazmak gerekiyor.

Ne yapıyor: bir slayttaki şekilleri gruplara ayırıp her gruba tek tıklamada
beliren bir "fade in" efekti veriyor. Böylece sunan kişi merdiveni basamak
basamak, mimariyi katman katman açabiliyor — slayt anlatımın önüne geçmiyor.

Doğrulama notu: LibreOffice animasyonu OYNATMIYOR. Bu yüzden XML'in geçerli
olduğu ve dosyanın açıldığı doğrulanabiliyor, ama efektin görünümü
PowerPoint'te elle kontrol edilmeli.
"""

from __future__ import annotations

from lxml import etree

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS = {"p": P}


def _e(etiket: str, **oz) -> etree._Element:
    el = etree.SubElement(etree.Element("kok"), f"{{{P}}}{etiket}")
    for k, v in oz.items():
        el.set(k, str(v))
    return el


def _xml(metin: str) -> etree._Element:
    """Ad alanı bildirimiyle birlikte parça XML'i ayrıştırır."""
    sarmal = (
        f'<p:kok xmlns:p="{P}" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        f"{metin}</p:kok>"
    )
    return etree.fromstring(sarmal)[0]


def _efekt(sayac: list[int], sekil_id: int, ilk: bool, sure: int = 450) -> str:
    """Tek bir şekil için 'belir' efekti.

    ilk=True  -> tıklamayla başlar (clickEffect)
    ilk=False -> önceki efektle BİRLİKTE başlar (withEffect); aynı adımın
                 parçaları (kutu + şerit + iki metin) tek tıklamada gelsin diye.
    """
    a, b, c = sayac[0], sayac[0] + 1, sayac[0] + 2
    sayac[0] += 3
    tur = "clickEffect" if ilk else "withEffect"
    return f"""
    <p:par>
      <p:cTn id="{a}" presetID="10" presetClass="entr" presetSubtype="0"
             fill="hold" grpId="0" nodeType="{tur}">
        <p:stCondLst><p:cond delay="0"/></p:stCondLst>
        <p:childTnLst>
          <p:set>
            <p:cBhvr>
              <p:cTn id="{b}" dur="1" fill="hold">
                <p:stCondLst><p:cond delay="0"/></p:stCondLst>
              </p:cTn>
              <p:tgtEl><p:spTgt spid="{sekil_id}"/></p:tgtEl>
              <p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst>
            </p:cBhvr>
            <p:to><p:strVal val="visible"/></p:to>
          </p:set>
          <p:animEffect transition="in" filter="fade">
            <p:cBhvr>
              <p:cTn id="{c}" dur="{sure}"/>
              <p:tgtEl><p:spTgt spid="{sekil_id}"/></p:tgtEl>
            </p:cBhvr>
          </p:animEffect>
        </p:childTnLst>
      </p:cTn>
    </p:par>"""


def _adim(sayac: list[int], sekil_idler: list[int]) -> str:
    """Tek tıklamada gelen bir grup şekil."""
    d = sayac[0]
    sayac[0] += 1
    icerik = "".join(
        _efekt(sayac, sid, ilk=(i == 0)) for i, sid in enumerate(sekil_idler)
    )
    return f"""
  <p:par>
    <p:cTn id="{d}" fill="hold">
      <p:stCondLst><p:cond delay="indefinite"/></p:stCondLst>
      <p:childTnLst>{icerik}</p:childTnLst>
    </p:cTn>
  </p:par>"""


def uygula(slayt, gruplar: list[list[int]]) -> None:
    """Slayda adım adım gösterim ekler. gruplar: her tıklamada gelecek şekil id'leri."""
    if not gruplar:
        return

    sayac = [2]  # 1 kök düğüme ayrılmış
    kok_id, sayac[0] = sayac[0], sayac[0] + 1
    seq_id, sayac[0] = sayac[0], sayac[0] + 1
    adimlar = "".join(_adim(sayac, g) for g in gruplar if g)

    timing = _xml(f"""
<p:timing>
  <p:tnLst>
    <p:par>
      <p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">
        <p:childTnLst>
          <p:seq concurrent="1" nextAc="seek">
            <p:cTn id="{kok_id}" dur="indefinite" nodeType="mainSeq">
              <p:childTnLst>{adimlar}</p:childTnLst>
            </p:cTn>
            <p:prevCondLst>
              <p:cond evt="onPrev" delay="0">
                <p:tgtEl><p:sldTgt/></p:tgtEl>
              </p:cond>
            </p:prevCondLst>
            <p:nextCondLst>
              <p:cond evt="onNext" delay="0">
                <p:tgtEl><p:sldTgt/></p:tgtEl>
              </p:cond>
            </p:nextCondLst>
          </p:seq>
        </p:childTnLst>
      </p:cTn>
    </p:par>
  </p:tnLst>
</p:timing>""")

    sld = slayt._element
    for eski in sld.findall(f"{{{P}}}timing"):
        sld.remove(eski)
    sld.append(timing)          # <p:timing> daima <p:sld>'nin son çocuğu


def kümele(sekiller, eksen: str = "x", tolerans: float = 0.35) -> list[list[int]]:
    """Şekilleri konumlarına göre gruplar.

    Diyagramları çizen fonksiyonlar her adım için birden çok şekil üretiyor
    (kutu + şerit + başlık + açıklama). Bunları elle takip etmek yerine
    konumdan kümeliyoruz: yan yana diziler için x, üst üste katmanlar için y.
    """
    from pptx.util import Emu

    oku = (lambda sh: Emu(sh.left).inches) if eksen == "x" else (lambda sh: Emu(sh.top).inches)
    sirali = sorted(sekiller, key=oku)

    gruplar: list[list] = []
    for sh in sirali:
        if gruplar and abs(oku(sh) - oku(gruplar[-1][0])) <= tolerans:
            gruplar[-1].append(sh)
        else:
            gruplar.append([sh])
    return [[sh.shape_id for sh in g] for g in gruplar]
