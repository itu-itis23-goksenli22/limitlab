"""Araç fiyat tablosunu TEK SEFER üretir — çalışma anında dış çağrı olmasın diye.

Kullanıcının önerdiği mimari: "verileri önceden çek, kaydet; eşlemeyi çalışma
anında yap." Web-search'lü Gemini'ye Türkiye piyasası için popüler modellerin
sıfır/2. el aralıklarını sorar, kaynak alan adlarıyla birlikte
contracts/price-data/vehicle_prices.json dosyasına yazar.

Çalıştırma (backend/ içinden, GEMINI_API_KEY .env'de olmalı):

    uv run python scripts/fiyat_tablosu_uret.py

Not: Bu script demo verisi üretir; ilan sitelerinin anlık doğruluğunu garanti
etmez. Gerçek üründe kaynak, bankanın fiyat/eksper servisidir.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings  # noqa: E402

MODELLER = [
    ("Fiat", "Egea"), ("Renault", "Clio"), ("Renault", "Megane"),
    ("Toyota", "Corolla"), ("Toyota", "C-HR"), ("Hyundai", "i20"),
    ("Hyundai", "i10"), ("Dacia", "Sandero"), ("Dacia", "Duster"),
    ("Volkswagen", "Polo"), ("Volkswagen", "Golf"), ("Volkswagen", "Passat"),
    ("Volkswagen", "T-Roc"), ("Ford", "Focus"), ("Ford", "Puma"),
    ("Opel", "Corsa"), ("Opel", "Astra"), ("Peugeot", "208"),
    ("Peugeot", "2008"), ("Peugeot", "3008"), ("Honda", "Civic"),
    ("Nissan", "Qashqai"), ("Skoda", "Octavia"), ("Skoda", "Superb"),
    ("BMW", "3 Series"), ("BMW", "5 Series"), ("BMW", "X5"),
    ("Mercedes", "C-Class"), ("Mercedes", "A-Class"), ("Audi", "A3"),
    ("Audi", "A4"), ("Tesla", "Model Y"), ("Togg", "T10X"),
    # Lüks / spor segment: ilan setinde hacim düşük olduğu için gerçek veriden
    # gelmiyor, çekirdek tabloda da yoktu. Kullanıcı "Porsche desem ne olur?"
    # diye sorunca fark edildi: marka çarpanı bile olmadığı için kategori
    # aralığına düşüp gerçekte olduğundan çok ucuz görünüyordu.
    ("Porsche", "911"), ("Porsche", "Cayenne"), ("Porsche", "Macan"),
    ("Porsche", "Panamera"), ("Ferrari", "Roma"), ("Lamborghini", "Urus"),
    ("Land Rover", "Range Rover"), ("Land Rover", "Defender"),
    ("Jaguar", "F-Pace"), ("Bentley", "Continental GT"),
    ("Maserati", "Grecale"), ("Volvo", "XC90"), ("Volvo", "XC60"),
    ("Mercedes", "G-Class"), ("Mercedes", "S-Class"),
    ("BMW", "M4"), ("BMW", "X7"), ("Audi", "RS6"), ("Audi", "Q8"),
]

SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "brand": {"type": "STRING"},
            "model": {"type": "STRING"},
            "newMin": {"type": "NUMBER"},
            "newMax": {"type": "NUMBER"},
            "usedMin": {"type": "NUMBER"},
            "usedMax": {"type": "NUMBER"},
        },
        "required": ["brand", "model", "newMin", "newMax", "usedMin", "usedMax"],
        "propertyOrdering": ["brand", "model", "newMin", "newMax", "usedMin", "usedMax"],
    },
}

PROMPT = """Türkiye otomobil piyasası için aşağıdaki modellerin GÜNCEL fiyat aralıklarını
araştır ve TL cinsinden döndür.

- newMin/newMax: sıfır km liste fiyatı bandı (varsa; sıfırı satılmayan model için
  makul tahmin).
- usedMin/usedMax: 2-6 yaş arası ikinci el ilan bandı.
- Aralıklar gerçekçi ve geniş olsun; kesin tek fiyat verme.
- Model adlarını verdiğim yazımla aynen döndür.

Modeller:
{modeller}
"""


def main() -> None:
    s = get_settings()
    if not s.gemini_api_key:
        raise SystemExit("GEMINI_API_KEY tanımlı değil (backend/.env).")

    liste = "\n".join(f"- {m} {mo}" for m, mo in MODELLER)
    payload = {
        "contents": [{"parts": [{"text": PROMPT.format(modeller=liste)}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 16384,
            "responseMimeType": "application/json",
            "responseSchema": SCHEMA,
        },
    }
    r = httpx.post(
        f"{s.gemini_base_url}/v1beta/models/{s.gemini_model}:generateContent",
        headers={"x-goog-api-key": s.gemini_api_key},
        json=payload,
        timeout=180,
    )
    r.raise_for_status()
    body = r.json()
    aday = body["candidates"][0]
    kayitlar = json.loads(aday["content"]["parts"][0]["text"])

    gm = aday.get("groundingMetadata") or {}
    kaynaklar = sorted({
        (c.get("web") or {}).get("title", "?")
        for c in gm.get("groundingChunks", [])
    })

    # Model bazen "Fiat Egea" gibi marka ekiyle gelir; anahtar eşleşsin diye kırp.
    for k in kayitlar:
        marka = k["brand"].strip()
        model = k["model"].strip()
        if model.lower().startswith(marka.lower() + " "):
            k["model"] = model[len(marka) + 1 :]

    gecerli = [
        k for k in kayitlar
        if 0 < k["newMin"] < k["newMax"] and 0 < k["usedMin"] < k["usedMax"]
    ]

    hedef = Path(__file__).resolve().parents[2] / "contracts" / "price-data" / "vehicle_prices.json"

    # Gerçek ilan verisi katmanını KORU. Bu script taban (geniş marka kapsamı)
    # üretir; fiyat_tablosu_gercek_veriden_uret.py üstüne gerçek veriyi bindirir.
    # Eskiden burası dosyayı komple eziyordu ve sıralama ters olduğunda 180
    # gerçek kayıt + marka aralıkları sessizce siliniyordu.
    korunan_kayitlar: list[dict] = []
    korunan_markalar: list[dict] = []
    if hedef.is_file():
        onceki = json.loads(hedef.read_text(encoding="utf-8"))
        korunan_markalar = onceki.get("brands", [])
        korunan_kayitlar = [
            k for k in onceki.get("entries", []) if k.get("source") == "gercek_ilan"
        ]
        gercek_anahtarlar = {
            (k["brand"].strip().lower(), k["model"].strip().lower())
            for k in korunan_kayitlar
        }
        gecerli = [
            k for k in gecerli
            if (k["brand"].strip().lower(), k["model"].strip().lower())
            not in gercek_anahtarlar
        ]
        print(
            f"{len(korunan_kayitlar)} gerçek ilan kaydı ve "
            f"{len(korunan_markalar)} marka aralığı korundu."
        )

    cikti = {
        "generatedAt": date.today().isoformat(),
        "method": "gemini + google_search grounding (tek seferlik üretim)",
        "sources": kaynaklar,
        "brands": korunan_markalar,
        "note": (
            "Demo verisi. Gerçek üründe bankanın fiyat/eksper servisi bağlanır."
            + ("" if kaynaklar else
               " UYARI: bu üretimde grounding kaynağı dönmedi; değerler modelin "
               "genel bilgisinden geliyor olabilir.")
        ),
        "entries": korunan_kayitlar + gecerli,
    }

    hedef.parent.mkdir(parents=True, exist_ok=True)
    hedef.write_text(json.dumps(cikti, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"{len(gecerli)}/{len(kayitlar)} kayıt yazıldı -> {hedef}")
    print("kaynaklar:", ", ".join(kaynaklar[:8]))


if __name__ == "__main__":
    main()
