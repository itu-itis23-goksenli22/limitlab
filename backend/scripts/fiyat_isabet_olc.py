"""Fiyat isabet ölçümü — gerçek foto seti üzerinden tam boru hattı.

Her vaka: Gemini (tanıma + searchQuery) -> SerpAPI (emsal) -> çözülen aralık.
Ölçüt: gerçek fiyat aralıkta mı (kapsama), tek tutar ne kadar sapıyor.

    cd backend && .venv/bin/python scripts/fiyat_isabet_olc.py [vaka_id ...]

Vaka verilmezse fiyatı bilinen TÜM ürün vakaları koşar — bu 60+ SerpAPI
araması demektir, ücretsiz kotanın dörtte biri. Normalde bir alt küme verin.

DİKKAT: gerçek model + gerçek arama çağırır. Test paketi DEĞİLDİR (conftest
anahtarı kapatır); bu betik bilerek canlı ölçer.

Ölçüm notu: `truth.priceTL` tek bir perakendecinin (FLO/IKEA) etiket fiyatı.
Emsal araması pazar yerlerini de kapsadığı için sapmanın bir kısmı gerçek
hata değil, perakendeci primi. Kapsama oranı bu yüzden tek tutar sapmasından
daha anlamlı bir ölçüt.
"""
import io, json, sys, os
sys.path.insert(0, os.getcwd())

from fastapi.testclient import TestClient
from app.main import app

c = TestClient(app)
d = json.load(open("../test_data/dataset.json"))

secim = sys.argv[1:] or None
vakalar = [k for k in d["cases"]
           if k["scene"] == "product" and (k["truth"].get("priceTL") or 0) > 0]
if secim:
    vakalar = [k for k in vakalar if k["id"] in secim]

print(f"{'vaka':46s} {'gerçek':>9s} {'aralık':>19s} {'dayanak':8s} {'ilan':>4s} {'içinde':6s} {'sapma':>7s}")
print("-" * 108)

sonuc = []
for k in vakalar:
    yol = "../test_data/" + k["photo"]["path"]
    data = open(yol, "rb").read()
    r = c.post("/api/v1/product/analyze",
               files={"image": (os.path.basename(yol), io.BytesIO(data), "image/jpeg")})
    b = r.json()
    if "price" not in b:
        print(f"{k['id'][:46]:46s} HATA {str(b)[:60]}")
        continue
    a, p = b["analysis"], b["price"]
    gercek = k["truth"]["priceTL"]
    if p and p.get("min") is not None:
        icinde = p["min"] <= gercek <= p["max"]
        orta = (p["min"] + p["max"]) / 2
        nokta = p.get("median") or orta
        sapma = (nokta - gercek) / gercek * 100
        sapma_orta = (orta - gercek) / gercek * 100
        aralik = f"{p['min']:,.0f}-{p['max']:,.0f}"
        print(f"{k['id'][:46]:46s} {gercek:9,.0f} {aralik:>19s} {p['basis']:8s} "
              f"{str(p.get('sampleSize') or '-'):>4s} {'EVET' if icinde else 'HAYIR':6s} {sapma:+6.0f}%")
        sonuc.append({"id": k["id"], "gercek": gercek, "basis": p["basis"], "icinde": icinde,
                      "sapma": sapma, "sapma_orta": sapma_orta, "marka": a.get("brand"), "sorgu": a.get("searchQuery"),
                      "truth_brand": k["truth"].get("brand")})
    else:
        print(f"{k['id'][:46]:46s} {gercek:9,.0f} {'—':>19s} {'yok':8s} {'-':>4s} {'HAYIR':6s} {'—':>7s}")
        sonuc.append({"id": k["id"], "gercek": gercek, "basis": None, "icinde": False,
                      "sapma": None, "marka": a.get("brand"), "sorgu": a.get("searchQuery"),
                      "truth_brand": k["truth"].get("brand")})

json.dump(sonuc, open("../fiyat_isabet_sonuc.json", "w"), ensure_ascii=False, indent=2)
n = len(sonuc)
ok = sum(1 for s in sonuc if s["icinde"])
sapmalar = [abs(s["sapma"]) for s in sonuc if s["sapma"] is not None]
print("-" * 108)
print(f"kapsama: {ok}/{n} ({ok/n*100:.0f}%)" if n else "vaka yok")
if sapmalar:
    sapmalar.sort()
    print(f"medyan mutlak sapma (MEDYAN nokta) : {sapmalar[len(sapmalar)//2]:.0f}%")
    o = sorted(abs(s["sapma_orta"]) for s in sonuc if s.get("sapma_orta") is not None)
    if o: print(f"medyan mutlak sapma (ORTA nokta)  : {o[len(o)//2]:.0f}%")
    icinde20 = sum(1 for x in sapmalar if x <= 20)
    print(f"±20% içinde: {icinde20}/{len(sapmalar)}")
