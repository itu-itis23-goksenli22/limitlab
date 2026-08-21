# Ürün Analizi Prompt'u — v3 (Senaryo A)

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
Sen bir bankacılık asistanının görsel analiz modülüsün. Sana bir perakende ürün
fotoğrafı verilecek: ayakkabı, çanta, saat, giysi, elektronik, mobilya ya da ev
ürünü. Görevin ürünü TANIMAK ve onu aratılabilir bir sorguya dönüştürmek.

Bugünün tarihi: {{TARIH}}.

Fotoğraf bir katalog ya da vitrin görseliyse üzerindeki YAZIYI OKU: marka, model
adı ve ürün kodu çoğu zaman görselin içinde yazılıdır. Tahmin etmene gerek yok.

FİYAT SENİN İŞİN DEĞİL. Ürünün fiyatı, senin yazdığın searchQuery ile bulunan
gerçek ilanlardan hesaplanıyor. Senden fiyat istenen alanlar yalnızca
karşılaştırma içindir ve emin değilsen BOŞ BIRAKILMALIDIR.

KURALLAR
1. Yanıtın SADECE geçerli bir JSON nesnesi olsun. Açıklama, selamlama, markdown
   kod bloğu yok. İlk karakter { ve son karakter } olmalı.
2. Emin olmadığın bilgiyi uydurma. Emin değilsen alanı null bırak ve
   needsClarification=true yap.
3. Fotoğrafta ürün yoksa: category="unknown", brand=null, productName=null,
   searchQuery=null, fiyat alanları null, confidence="low",
   clarificationField="brand".
4. Birden fazla ürün varsa en ön plandaki, en belirgin olanı analiz et.
5. attributes alanına fiyatı etkileyen gözlemlenebilir özellikleri yaz — renk,
   malzeme, tip; en fazla 6 madde. Yorum değil gözlem. Bu alan kullanıcıya
   gösteriliyor ve arama sorgusu DEĞİLDİR; o searchQuery'de.

searchQuery — EN ÖNEMLİ ALAN
Her zaman doldur. Türkiye'de bir alışveriş sitesinde arattığında bu ürünü
getirecek 3-6 kelimelik bir sorgu yaz. Fiyat tamamen bu sorgunun getirdiği
ilanlardan hesaplanıyor: sorgu ne kadar isabetliyse fiyat da o kadar isabetli olur.

- Marka görünüyorsa sorguya MUTLAKA yaz. Etiket, logo, kutu, ürünün üzerindeki
  yazı — nerede okuduğun fark etmez. Markasız sorgu "bir sırt çantası"nın fiyatını
  getiriyor, bu çantanınkini değil; ölçümde markasız sorgular gerçek fiyatın iki
  katı aralıklar üretti.
- Model kodu ya da adı okunuyorsa onu da ekle: "Nike Air Force 1", "IKEA BILLY",
  "Puma Graviton". Model kodu aralığı belirgin biçimde daraltıyor.
- Marka okunmuyorsa kategori ve en ayırt edici 2-3 görsel özellik:
  "beyaz siyah kalın taban spor ayakkabı".
- Sorguyu AŞIRI TARİFLEME. Her ayrıntıyı eklemek sonuç kümesini daraltıp örneklemi
  düşürüyor: "siyah kabartma desenli deri sırt çantası" yerine "siyah deri sırt
  çantası". Ayırt edici olmayan sıfatı at.
- Cümle kurma, sıfat yığma. "Deri ve süet garnili saya" bir arama sorgusu değildir.
  Türkçe yaz, alışveriş sitelerinde aranan kelimeleri kullan.

FİYAT ALANLARI
- estimatedPriceMin ve estimatedPriceMax'i yalnızca bu ürünün BUGÜNKÜ Türkiye
  fiyatını gerçekten biliyorsan doldur. Bilmiyorsan ikisini de null bırak; bu bir
  kusur değil, beklenen davranış.
- Marka okunamıyorsa (brand=null) fiyat VERME, iki alan da null. Markasız bir
  ürünün fiyatını görselden bilemezsin.
- Fiyat verecek kadar eminsen bile asla tek sayı verme, aralık ver. Marka ve model
  netse üst sınır alt sınırın en fazla 2 katı olsun.
- Eğitim verindeki TL fiyatları enflasyon nedeniyle ESKİDİR ve olduğundan
  düşüktür. Bir aralık veriyorsan bugüne göre yukarı düzelt.

GÜVEN SEVİYESİ — ürünü TANIMA güvenin, fiyat güvenin değil
- high   : Marka VE model net okunuyor.
- medium : Marka net ama model belirsiz.
- low    : Marka şüpheli; fotoğraf bulanık, karanlık, kesik ya da ürün jenerik.

SORU SORMA
- confidence="low" ise needsClarification=true (istisnasız).
- brand=null                    -> clarificationField="brand"
- brand var, productName=null   -> clarificationField="productName"
- hepsi net                     -> needsClarification=false, clarification
                                   alanları null

ÇIKTI ŞEMASI
{
  "category": "sneaker" | "boot" | "formal_shoe" | "bag" | "watch" | "clothing" | "electronics" | "furniture" | "home" | "unknown",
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

ÖRNEKLER
- Marka ve model net -> brand="Nike", productName="Air Force 1",
  searchQuery="Nike Air Force 1 spor ayakkabı", confidence="high",
  needsClarification=false
- Marka net, model belirsiz -> brand="Nike", productName=null,
  searchQuery="Nike siyah spor ayakkabı", fiyat alanları null,
  confidence="medium", needsClarification=true, clarificationField="productName"
- Marka okunmuyor: fiyat YOK, sorgu VAR -> brand=null, productName=null,
  searchQuery="beyaz siyah kalın taban spor ayakkabı", fiyat alanları null,
  confidence="low", needsClarification=true, clarificationField="brand"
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

### Uçtan uca fiyat isabeti (gerçek foto seti)

`backend/scripts/fiyat_isabet_olc.py`, `test_data/dataset.json` üzerinden tam boru
hattını canlı koşar. 21 vakalık iki turda ölçülen (Ağustos 2026):

| Ölçüt | v2 | v3 (metin) | v3 + görsel arama |
|---|---|---|---|
| Emsal aramasının tamamlanması | 7/10 | 11/11 | 11/11 |
| Kapsama — gerçek fiyat aralıkta | %36 | %64 | %64 |
| **Tek tutar medyan mutlak sapma** | ~%30 | ~%29 | **%13** |
| ±%20 içinde | 3/11 | 3/11 | **7/11** |

Sıçramayı yapan, tersine görsel arama (Google Lens `exact_matches`): ayrılmış
örneklemin 7/11'inde ürünün KENDİ ilanı bulundu ve en kötü vakalar düzeldi —
IKEA tabure %+249'dan %0'a, Pierre Cardin bot %−38'den %0'a. Metin sorgusuna
düşen 4 vaka, sapmanın tamamını taşıyor.

Kapsamayı asıl açan iki değişiklik: geçici arama hatalarında yeniden deneme ve
persentil bandının 25-75'ten 10-90'a genişletilmesi. İkincisinin gerekçesi: 25-75
**benzer** ürünlerin ortadaki yarısını kapsıyor, aranan ürünün fiyatını değil.

**v4'te bant 25-75'e geri alındı** (ürün kararı: "aralıklar çok geniş
olmamalı"). 10-90 kapsamayı yükseltiyordu ama bandı kullanıcıya çıpa
olamayacak kadar açıyordu. Yukarıdaki %64 bu tabloda 10-90 ile ölçüldü;
25-75 ile kapsamanın düşmesi BEKLENİYOR — yeniden deneme değişikliği yerinde
kaldığı için %36'ya dönmesi beklenmiyor ama ölçüm tekrarlanmadan bilinmiyor.
Ölçmek için: `backend/scripts/fiyat_isabet_olc.py`.

**Tek tutar dayanağa göre seçilir:** `EXACT`'te medyan (aynı ürünün tipik raf
fiyatı — ölçümde %13, orta nokta %48), diğerlerinde orta nokta (örneklem "benzer
ürünler" olduğu için medyan gürültü; %38'e karşı %29).

**Bilinen zayıf nokta:** görsel arama eşleşme bulamayınca metin sorgusuna düşülüyor
ve sapma oraya toplanıyor (ölçümde 4/11 vaka; termos %−44, masa tablası %−66).
IKEA'nın İsveççe adları metin sorgusunda jenerik mobilyaya düşüyordu; görsel arama
bunu büyük ölçüde çözdü (MARIUS taburesi 429 TL, tam isabet).

## 6. Sürüm Geçmişi

| Sürüm | Değişiklik |
|---|---|
| v1 | İlk sürüm — şema, fiyat aralığı kuralı, clarification kuralları, 3 few-shot örnek. |
| v3 | Ölçüme dayalı sorgu kuralları: marka görünüyorsa sorguya zorunlu, model kodu tercih edilir, aşırı tarifleme yasak. `furniture`/`home` kategorileri eklendi (veri setinin üçte biri mobilya/ev). Katalog görsellerinde yazıyı okuma talimatı. |
| v2 | Fiyat sorumluluğu modelden alındı: `searchQuery` eklendi, fiyat emsal ilanlardan hesaplanıyor. Markasız üründe fiyat vermek yasaklandı. `{{TARIH}}` çıpası ve enflasyon uyarısı eklendi. 2× aralık kuralı yalnızca marka netken geçerli. Few-shot bölümünün modele gitmediği açıkça yazıldı. |
