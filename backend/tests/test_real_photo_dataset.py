"""test_data/dataset.json — fiyat kıyas setinin bütünlüğünü doğrular.

Bu dosya modeli çağırmaz ve isabet ölçmez; onu `scripts/fiyat_dogrulugu_olc.py`
yapar. Burada sınanan şey setin kendisi: fotoğraf yerinde mi, içeriği değişmiş
mi, fiyat gerçekten kaynaktan mı geliyor, klasöre atılıp manifestoya yazılmamış
fotoğraf var mı. Set sessizce bozulursa ölçüm de sessizce yanlış olur — ve
yanlış bir isabet oranı, hiç ölçmemekten daha zararlıdır.
"""

import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

from app.config import CONTRACTS_DIR
from app.models.product import ProductCategory
from app.models.scene import Scene

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".avif", ".png", ".webp"}

#: Fiyat bandı sınırları — scripts/veri_seti_topla.py ile aynı olmak zorunda.
BANTLAR = [(0, 250), (250, 1000), (1000, 3000), (3000, 10000), (10000, 10**9)]


def bant(fiyat: float) -> str:
    for alt, ust in BANTLAR:
        if alt <= fiyat < ust:
            return f"{alt}-{ust}" if ust < 10**9 else f"{alt}+"
    return "?"


def _find_dataset() -> Path | None:
    aday = CONTRACTS_DIR.parent / "test_data" / "dataset.json"
    if aday.exists():
        return aday
    for parent in Path(__file__).resolve().parents:
        aday = parent / "test_data" / "dataset.json"
        if aday.exists():
            return aday
    return None


DATASET_PATH = _find_dataset()

if DATASET_PATH is None:  # pragma: no cover
    pytest.skip("test_data/dataset.json yok", allow_module_level=True)

DATA_DIR = DATASET_PATH.parent
DATASET = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
CASES = DATASET["cases"]

#: Fotoğrafların bir kısmı depoya girmiyor (bkz. .gitignore: test_data/urun/) —
#: kaynak sitelerin yeniden dağıtım koşulları belirsiz. Manifesto yine de o
#: kayıtları içeriyor, çünkü ölçüm fotoğrafları yerelde indirilerek yapılıyor.
#: Bu ayrım yapılmadığında depoyu klonlayan herkeste 92 test kırmızı yanıyordu:
#: "eksik veri" ile "bozuk veri" aynı hataya düşüyordu.
def _diskte(case) -> bool:
    return (DATA_DIR / case["photo"]["path"]).exists()


EKSIK_FOTOGRAF = [c["id"] for c in CASES if not _diskte(c)]
FOTOGRAF_YOK_MESAJI = (
    "Fotoğraf depoda yok (test_data/urun/ .gitignore'da). Ölçüm için "
    "fotoğraflar yerelde toplanır; set bütünlüğü ancak dosyalar varken sınanır."
)
CASE_IDS = [c["id"] for c in CASES]
SAHA = [c for c in CASES if c["photoType"] == "saha"]
SAHA_IDS = [c["id"] for c in SAHA]


def test_ids_benzersiz():
    tekrar = [k for k, v in Counter(CASE_IDS).items() if v > 1]
    assert not tekrar, f"tekrar eden id: {tekrar}"


def test_ayni_fotograf_iki_kayitta_kullanilmamis():
    """Aynı görsel iki kez sayılırsa isabet oranı o ürüne doğru kayar."""
    tekrar = [k for k, v in Counter(c["photo"]["sha256"] for c in CASES).items() if v > 1]
    assert not tekrar, f"{len(tekrar)} fotoğraf birden fazla kayıtta"


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_senaryo_ve_kategori_kontrat_sozlugunde(case):
    Scene(case["scene"])
    assert case["photoType"] in ("katalog", "saha")
    if case["scene"] == "product":
        ProductCategory(case["category"])


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_fotograf_diskte_ve_degismemis(case):
    yol = DATA_DIR / case["photo"]["path"]
    if not yol.exists():
        pytest.skip(FOTOGRAF_YOK_MESAJI)
    ham = yol.read_bytes()
    assert len(ham) == case["photo"]["bytes"], "boyut değişmiş"
    assert hashlib.sha256(ham).hexdigest() == case["photo"]["sha256"], "içerik değişmiş"


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_fiyat_ya_gercek_ya_yok(case):
    """priceTL varsa pozitif ve doğru bantta; yoksa neden yok olduğu yazılı."""
    t = case["truth"]
    if t["priceTL"] is None:
        assert t.get("priceNote"), "Fiyat yoksa gerekçesi yazılmalı (tahmin yazılmaz)"
        assert t["priceBand"] is None
    else:
        assert t["priceTL"] > 0
        assert t["currency"] == "TRY"
        assert t["priceBand"] == bant(t["priceTL"]), "bant fiyatla uyuşmuyor"


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_fiyatin_kaynagi_izlenebilir(case):
    """Fiyat varsa hangi sayfadan/yöntemle alındığı kayıtlı olmalı."""
    if case["truth"]["priceTL"] is None:
        return
    s = case["source"]
    assert s["url"], "fiyatlı kaydın kaynak URL'si olmalı"
    assert s["site"] and s["method"] and s["captured"]


@pytest.mark.parametrize("case", SAHA, ids=SAHA_IDS)
def test_saha_kayitlarinda_belirsizse_dogru_cevap_sormaktir(case):
    beklenen = case["expected"]
    eksik = beklenen["brand"] is None or beklenen["name"] is None
    assert beklenen["needsClarification"] is eksik, (
        "Kadrajdan çıkmayan alan varken soru beklenmiyor (ya da tersi)"
    )


@pytest.mark.parametrize("case", SAHA, ids=SAHA_IDS)
def test_saha_kayitlarinin_iliskili_senaryosu_var(case):
    ilgili = case["relatedCase"]
    yol = CONTRACTS_DIR / "test-cases" / ilgili["file"]
    assert yol.exists(), f"{ilgili['file']} yok"
    idler = [c["id"] for c in json.loads(yol.read_text(encoding="utf-8"))["cases"]]
    assert ilgili["id"] in idler, f"{ilgili['id']} artık {ilgili['file']} içinde yok"


def test_diskteki_her_fotograf_manifestoda():
    kayitli = {c["photo"]["path"] for c in CASES}
    kayitli |= {p for c in CASES for p in c.get("altFiles", [])}
    diskte = {
        str(p.relative_to(DATA_DIR))
        for p in DATA_DIR.rglob("*")
        if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
    }
    # Diskte olup manifestoda olmayan dosya HER ZAMAN hatadır: klasöre atılmış
    # ama sete yazılmamış bir fotoğraf, ölçümde sessizce dışarıda kalır.
    assert diskte - kayitli == set(), "dataset.json'a eklenmemiş fotoğraf(lar) var"

    # Tersi yalnızca fotoğraflar depodayken anlamlı (bkz. EKSIK_FOTOGRAF).
    if EKSIK_FOTOGRAF:
        pytest.skip(FOTOGRAF_YOK_MESAJI)
    assert kayitli - diskte == set(), "dataset.json'da olup diskte olmayan dosya(lar) var"


def test_kapsam_sayaci_gercek_kayitlarla_uyusuyor():
    """coverage bloğu README ve sunum için okunuyor; yanlışsa yanıltır."""
    k = DATASET["coverage"]
    assert k["toplam"] == len(CASES)
    assert k["fiyatlı"] == sum(1 for c in CASES if c["truth"]["priceTL"])
    for sahne, adet in k["sahne"].items():
        assert sum(1 for c in CASES if c["scene"] == sahne) == adet
    for tip, adet in k["photoType"].items():
        assert sum(1 for c in CASES if c["photoType"] == tip) == adet


def test_fiyat_bandi_dagilimi_tek_noktaya_yigilmamis():
    """Tek banda yığılmış set 'ajan isabetli' yanılsaması üretir."""
    fiyatli = [c for c in CASES if c["truth"]["priceTL"]]
    dagilim = Counter(c["truth"]["priceBand"] for c in fiyatli)
    assert len(dagilim) >= 4, f"yalnızca {len(dagilim)} fiyat bandı var: {dict(dagilim)}"
    en_buyuk = max(dagilim.values()) / len(fiyatli)
    assert en_buyuk < 0.6, f"kayıtların %{en_buyuk*100:.0f}'i tek bantta"


def test_mappings_dosyalari_manifestoyla_ayni_kaynagi_gosteriyor():
    """mappings.txt elle tutulan ham nottur; manifestoyla çelişmemeli."""
    yol_ile = {c["photo"]["path"]: c for c in CASES}
    for mapping in DATA_DIR.rglob("mappings.txt"):
        klasor = mapping.parent.name
        for satir in mapping.read_text(encoding="utf-8").splitlines():
            if "=" not in satir:
                continue
            sira, _, url = satir.partition("=")
            url = url.strip()
            if not url:
                continue
            eslesen = [
                c for p, c in yol_ile.items()
                if Path(p).parent.name == klasor and Path(p).stem == sira.strip()
            ]
            assert eslesen, f"{klasor}/{sira.strip()} mappings.txt'te var, sette yok"
            assert eslesen[0]["source"]["url"] == url, (
                f"{eslesen[0]['id']} kaynağı mappings.txt ile uyuşmuyor"
            )
