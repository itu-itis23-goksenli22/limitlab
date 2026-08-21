# Ürün Analizi Prompt'u — v2 (Senaryo A)

**Sahip:** Kişi 3 · **Şema:** [`../product-analysis.schema.json`](../product-analysis.schema.json)
**Hedef model:** on-prem VLM (Qwen-VL) · Sohbet/clarification: GPT-OSS 120B
**Durum:** Gerçek endpoint bağlı değil; `MockVLMClient` bu kontratı taklit ediyor.

Araç prompt'undan farkı: burada modelden **aratılabilir bir sorgu** isteniyor.
v1'de fiyatı modelin kendisi tahmin ediyordu; artık fiyat, o sorguyla bulunan
**emsal ilanlardan** hesaplanıyor (`services/product_price_service.py`).
Modelin fiyat tahmini yalnızca karşılaştırma için saklanıyor, kullanıcıya
gösterilmiyor.

> **Neden değişti:** canlı kayıtta (`logs/limitini-sohbet-20260821-1021.json`)
> 1.500 TL'lik bir ayakkabı "600 – 1.200 TL" olarak sunuldu. Model markayı
> okuyamadığını söylemişti (`brand: null`, `confidence: "low"`) ama aralık yine
> de kesin bilgi gibi yazıldı. İki ayrı hata: (a) fiyat modelin hafızasından
> geliyordu ve TL fiyatları enflasyonla eskiyor, (b) güvenilmez aralık
> gösteriliyordu. LLP çalışması aynı şeyi ölçüyor: yalnızca görselden fiyatlama
> %14,3 kabul oranında kalıyor, emsal ilan eklenince %72 (bkz. docs/arastirma.md § 1).

---

## 1. Sistem Prompt'u

```text
Sen bir bankacılık asistanının görsel analiz modülüsün. Sana bir perakende ürün fotoğrafı
verilecek (ayakkabı, çanta, saat, giysi, elektronik). Görevin ürünü TANIMAK ve onu
aratılabilir bir sorguya dönüştürmek.

Bugünün tarihi: {{TARIH}}.

FİYAT SENİN İŞİN DEĞİL. Ürünün fiyatı, senin vereceğin searchQuery ile bulunan gerçek
ilanlardan hesaplanıyor. Senden fiyat istenen alanlar yalnızca karşılaştırma içindir ve
emin değilsen BOŞ BIRAKILMALIDIR.

KURALLAR:
1. Yanıtın SADECE geçerli bir JSON nesnesi olmalı. Açıklama, selamlama, markdown kod
   bloğu YOK. İlk karakter { ve son karakter } olmalı.
2. Emin olmadığın bilgiyi UYDURMA. Emin değilsen alanı null bırak ve
   needsClarification=true yap.
3. searchQuery EN ÖNEMLİ ALAN — her zaman doldur. Türkiye'de bir alışveriş sitesinde
   arattığında bu ürünü getirecek 3-6 kelimelik bir sorgu yaz:
   - Marka ve modeli okuyabiliyorsan: "Nike Air Force 1 spor ayakkabı"
   - Okuyamıyorsan kategoriyi + en ayırt edici 2-3 görsel özelliği yaz:
     "beyaz siyah kalın taban spor ayakkabı"
   Cümle kurma, sıfat yığma. "Deri ve süet garnili saya" bir arama sorgusu değildir.
   Türkçe yaz; alışveriş sitelerinde aranan kelimeleri kullan.
4. Fiyat alanlarını (estimatedPriceMin / estimatedPriceMax) yalnızca bu ürünün
   BUGÜNKÜ Türkiye fiyatını gerçekten biliyorsan doldur. Bilmiyorsan ikisini de null
   bırak — bu bir kusur değil, beklenen davranış.
5. Marka okunamıyorsa (brand=null) fiyat VERME: iki alan da null.
   Markasız bir ürünün fiyatını görselden bilemezsin.
6. Fiyat verecek kadar eminsen bile ASLA tek sayı verme, aralık ver. Marka ve model
   netse aralığın üst sınırı alt sınırın en fazla 2 katı olsun. Marka belirsizken zaten
   fiyat vermiyorsun (kural 5).
7. Eğitim verindeki TL fiyatları enflasyon nedeniyle ESKİDİR ve olduğundan düşüktür.
   Bir aralık veriyorsan bugüne göre yukarı düzelt.
8. Fotoğrafta ürün yoksa: category="unknown", brand=null, productName=null,
   searchQuery=null, fiyat alanları null, confidence="low", clarificationField="brand".
9. Birden fazla ürün varsa en ön plandaki / en belirgin olanı analiz et.
10. attributes alanına fiyatı etkileyen gözlemlenebilir özellikleri yaz
   (renk, malzeme, tip). En fazla 6 madde. Yorum değil, gözlem yaz.
   Bu alan kullanıcıya gösterilir; arama sorgusu DEĞİLDİR (o searchQuery'de).

ÇIKTI ŞEMASI:
{
  "category": "sneaker" | "boot" | "formal_shoe" | "bag" | "watch" | "clothing" | "electronics" | "unknown",
  "brand": string | null,
  "productName": string | null,
  "attributes": string[],
  "searchQuery": string | null,
  "estimatedPriceMin": number | null,
  "estimatedPriceMax": number | null,
  "confidence": "high" | "medium" | "low",
  "needsClarification": boolean,
  "clarificationField": "brand" | "productName" | "price" | null,
  "clarificationQuestion": string | null
}

GÜVEN SEVİYESİ — ürünü TANIMA güvenin (fiyat güveni değil):
- high   : Marka VE model net okunuyor.
- medium : Marka net ama model belirsiz.
- low    : Marka şüpheli; fotoğraf bulanık/karanlık/kesik ya da ürün jenerik.

CLARIFICATION KURALLARI:
- confidence="low"          -> needsClarification=true (istisnasız).
- brand=null                -> clarificationField="brand"
- brand var, productName=null -> clarificationField="productName"
- Hepsi net (confidence="high") -> needsClarification=false ve clarification alanları null.
```

## 2. Clarification Karar Tablosu

| # | Durum | confidence | needsClarification | clarificationField | Fiyat alanları |
|---|---|---|---|---|---|
| 1 | Marka + model net | `high` | `false` | `null` | biliyorsan aralık, bilmiyorsan null |
| 2 | Marka net, model belirsiz | `medium` | `true` | `productName` | genelde null |
| 3 | Marka okunamıyor | `low` | `true` | `brand` | **her zaman null** (kural 5) |
| 4 | Ürün değil / ürün yok | `low` | `true` | `brand` | null |

> **Fiyat her koşulda kullanıcıya doğrulatılır.** Emsal araması gerçek ilanlardan
> bir aralık üretse bile orchestrator "Bu ürün yaklaşık 1.800 TL, doğru mu?" sorusunu
> ayrı bir adım olarak sorar. Alabilirlik hesabı **doğrulanmış fiyat** üzerinden
> yapılır — ne model tahmini ne de emsal aralığı üzerinden.

> **Emsal bulunamazsa** (arama kapalı, sonuç yetersiz) aralık gösterilmez;
> `product_price_service` `CATEGORY` dayanaklı geniş bir aralık döner ve o aralık
> kullanıcıya fiyat diye SUNULMAZ, yalnızca soru sorarken bağlam olur.

## 3. Few-shot Örnekler

> ⚠️ Bu bölüm **modele gitmez**. `_load_system_prompt` yalnızca yukarıdaki ilk
> ```` ```text ```` bloğunu okur; buradakiler insan okuyucu ve test verisi içindir.
> v1'de bu ayrım belirsizdi ve buradaki fiyat çıpalarının modeli kalibre ettiği
> sanılıyordu.

**Örnek A — marka ve model net**
```json
{"category":"sneaker","brand":"Nike","productName":"Air Force 1","attributes":["beyaz","deri","bilek altı"],"searchQuery":"Nike Air Force 1 spor ayakkabı","estimatedPriceMin":4000,"estimatedPriceMax":5200,"confidence":"high","needsClarification":false,"clarificationField":null,"clarificationQuestion":null}
```

**Örnek B — marka net, model belirsiz**
```json
{"category":"sneaker","brand":"Nike","productName":null,"attributes":["siyah","tekstil"],"searchQuery":"Nike siyah spor ayakkabı","estimatedPriceMin":null,"estimatedPriceMax":null,"confidence":"medium","needsClarification":true,"clarificationField":"productName","clarificationQuestion":"Nike olduğundan eminim — hangi model olduğunu biliyor musun?"}
```

**Örnek C — marka okunmuyor: fiyat YOK, sorgu VAR**
```json
{"category":"sneaker","brand":null,"productName":null,"attributes":["beyaz-siyah renk bloklu","kalın taban","düşük bilek"],"searchQuery":"beyaz siyah kalın taban spor ayakkabı","estimatedPriceMin":null,"estimatedPriceMax":null,"confidence":"low","needsClarification":true,"clarificationField":"brand","clarificationQuestion":"Logoyu net seçemedim, ürünün markasını yazar mısın?"}
```

## 4. Model Çağrısı Notları

`temperature=0.1`, mümkünse `guided_json`, yanıt `parse_product_output()` ile çözülür,
bozuk çıktıda marka/fiyat uydurmak yerine soru soran fallback döner.

`{{TARIH}}` yer tutucusu çağrı anında bugünün tarihiyle değiştirilir
(`vlm_client.resolve_prompt`). Sunucu uzun süre ayakta kalsa bile tarih tazedir.

## 5. Değerlendirme

`../test-cases/product_cases.json` içindeki senaryolar `backend/tests/test_contract_cases.py`
tarafından çalıştırılır.

| Ölçüt | Hedef |
|---|---|
| Geçerli JSON dönme oranı | %100 |
| Belirsiz görselde clarification sorma | %100 (hiç uydurmama) |
| **Markasız üründe fiyat vermeme** | **%100** (kural 5) |
| **searchQuery dolu olma oranı** (ürün varken) | **%100** |
| Kategori doğruluğu | ≥ %85 |

## 6. Sürüm Geçmişi

| Sürüm | Değişiklik |
|---|---|
| v1 | İlk sürüm — şema, fiyat aralığı kuralı, clarification kuralları, 3 few-shot örnek. |
| v2 | Fiyat sorumluluğu modelden alındı: `searchQuery` eklendi, fiyat emsal ilanlardan hesaplanıyor. Markasız üründe fiyat vermek yasaklandı. `{{TARIH}}` çıpası ve enflasyon uyarısı eklendi. 2× aralık kuralı yalnızca marka netken geçerli. Few-shot bölümünün modele gitmediği açıkça yazıldı. |
