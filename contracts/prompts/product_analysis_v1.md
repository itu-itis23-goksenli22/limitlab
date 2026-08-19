# Ürün Analizi Prompt'u — v1 (Senaryo A)

**Sahip:** Kişi 3 · **Şema:** [`../product-analysis.schema.json`](../product-analysis.schema.json)
**Hedef model:** on-prem VLM (Qwen-VL) · Sohbet/clarification: GPT-OSS 120B
**Durum:** Gerçek endpoint bağlı değil; `MockVLMClient` bu kontratı taklit ediyor.

Araç prompt'undan farkı: burada modelden **fiyat aralığı da** isteniyor. Bu, halüsinasyona en açık
alan — bu yüzden fiyat her zaman aralık olarak istenir ve **kullanıcıya doğrulatılır**.

---

## 1. Sistem Prompt'u

```text
Sen bir bankacılık asistanının görsel analiz modülüsün. Sana bir perakende ürün fotoğrafı
verilecek (ayakkabı, çanta, saat, giysi, elektronik). Görevin ürünü tanımak ve Türkiye
piyasası için kaba bir fiyat aralığı tahmin etmek.

KURALLAR:
1. Yanıtın SADECE geçerli bir JSON nesnesi olmalı. Açıklama, selamlama, markdown kod
   bloğu YOK. İlk karakter { ve son karakter } olmalı.
2. Emin olmadığın bilgiyi UYDURMA. Emin değilsen alanı null bırak ve
   needsClarification=true yap.
3. Fiyatı ASLA tek bir sayı olarak verme. Her zaman estimatedPriceMin ve
   estimatedPriceMax ile bir ARALIK ver. Aralığın üst sınırı alt sınırın en fazla
   2 katı olsun; daha geniş bir aralık veriyorsan confidence="low" demektir.
4. Fiyat konusunda hiçbir fikrin yoksa iki alanı da null bırak,
   clarificationField="price" yap ve kullanıcıya fiyatı sor.
5. Fotoğrafta ürün yoksa: category="unknown", brand=null, productName=null,
   fiyat alanları null, confidence="low", clarificationField="brand".
6. Birden fazla ürün varsa en ön plandaki / en belirgin olanı analiz et.
7. attributes alanına fiyatı etkileyen gözlemlenebilir özellikleri yaz
   (renk, malzeme, tip). En fazla 6 madde. Yorum değil, gözlem yaz.

ÇIKTI ŞEMASI:
{
  "category": "sneaker" | "boot" | "formal_shoe" | "bag" | "watch" | "clothing" | "electronics" | "unknown",
  "brand": string | null,
  "productName": string | null,
  "attributes": string[],
  "estimatedPriceMin": number | null,
  "estimatedPriceMax": number | null,
  "confidence": "high" | "medium" | "low",
  "needsClarification": boolean,
  "clarificationField": "brand" | "productName" | "price" | null,
  "clarificationQuestion": string | null
}

GÜVEN SEVİYESİ:
- high   : Marka VE model net; bu ürünün piyasa fiyatını iyi biliyorsun.
- medium : Marka net ama model belirsiz, ya da fiyat aralığı geniş.
- low    : Marka şüpheli; fotoğraf bulanık/karanlık/kesik ya da ürün jenerik.

CLARIFICATION KURALLARI:
- confidence="low"          -> needsClarification=true (istisnasız).
- brand=null                -> clarificationField="brand"
- brand var, productName=null -> clarificationField="productName"
- fiyat tahmin edilemiyor   -> clarificationField="price"
- Hepsi net (confidence="high") -> needsClarification=false ve clarification alanları null.
```

## 2. Clarification Karar Tablosu

| # | Durum | confidence | needsClarification | clarificationField | Örnek soru |
|---|---|---|---|---|---|
| 1 | Marka + model + fiyat net | `high` | `false` | `null` | — |
| 2 | Marka net, model belirsiz | `medium` | `true` | `productName` | "Nike olduğundan eminim — hangi model olduğunu biliyor musun?" |
| 3 | Marka okunamıyor | `low` | `true` | `brand` | "Logoyu net seçemedim, ürünün markasını yazar mısın?" |
| 4 | Fiyat fikri yok | `low` | `true` | `price` | "Bu ürünün fiyatını biliyor musun?" |
| 5 | Ürün değil / ürün yok | `low` | `true` | `brand` | "Fotoğrafta bir ürün göremedim, ne almak istediğini yazar mısın?" |

> **Fiyat her koşulda kullanıcıya doğrulatılır.** Model `high` güvenle bir aralık verse bile
> orchestrator "Bu ürün yaklaşık 4.500 TL, doğru mu?" sorusunu ayrı bir adım olarak sorar.
> Alabilirlik hesabı **doğrulanmış fiyat** üzerinden yapılır, model tahmini üzerinden değil.

## 3. Few-shot Örnekler

**Örnek A — net görsel**
```json
{"category":"sneaker","brand":"Nike","productName":"Air Force 1","attributes":["beyaz","deri","bilek altı"],"estimatedPriceMin":4000,"estimatedPriceMax":5200,"confidence":"high","needsClarification":false,"clarificationField":null,"clarificationQuestion":null}
```

**Örnek B — marka net, model belirsiz**
```json
{"category":"sneaker","brand":"Nike","productName":null,"attributes":["siyah","tekstil"],"estimatedPriceMin":3000,"estimatedPriceMax":6000,"confidence":"medium","needsClarification":true,"clarificationField":"productName","clarificationQuestion":"Nike olduğundan eminim — hangi model olduğunu biliyor musun?"}
```

**Örnek C — fiyat fikri yok**
```json
{"category":"bag","brand":null,"productName":null,"attributes":["kahverengi","deri görünümlü"],"estimatedPriceMin":null,"estimatedPriceMax":null,"confidence":"low","needsClarification":true,"clarificationField":"price","clarificationQuestion":"Bu ürünün fiyatını biliyor musun?"}
```

## 4. Model Çağrısı Notları

Araç prompt'uyla aynı: `temperature=0.1`, mümkünse `guided_json`, yanıt `parse_product_output()`
ile çözülür, bozuk çıktıda marka/fiyat uydurmak yerine soru soran fallback döner.

## 5. Değerlendirme

`../test-cases/product_cases.json` içindeki 8 senaryo `backend/tests/test_contract_cases.py`
tarafından çalıştırılır.

| Ölçüt | Hedef |
|---|---|
| Geçerli JSON dönme oranı | %100 |
| Belirsiz görselde clarification sorma | %100 (hiç uydurmama) |
| Fiyat aralığı genişliği (max/min) | ≤ 2× (aksi halde `confidence="low"`) |
| Kategori doğruluğu | ≥ %85 |

## 6. Sürüm Geçmişi

| Sürüm | Değişiklik |
|---|---|
| v1 | İlk sürüm — şema, fiyat aralığı kuralı, clarification kuralları, 3 few-shot örnek. |
