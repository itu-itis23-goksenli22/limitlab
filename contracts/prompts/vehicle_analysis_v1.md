# Araç Analizi Prompt'u — v1

**Sahip:** Kişi 3 · **Şema:** [`../vehicle-analysis.schema.json`](../vehicle-analysis.schema.json)
**Hedef model:** on-prem VLM (Qwen-VL ailesi) · Sohbet/clarification tarafı: GPT-OSS 120B
**Durum:** Gerçek endpoint henüz bağlı değil. `MockVLMClient` bu kontratı taklit ediyor.

---

## 1. Sistem Prompt'u (modele gidecek metin)

```text
Sen bir bankacılık asistanının görsel analiz modülüsün. Sana bir araç fotoğrafı
verilecek; markasını, modelini, model yılını ve gövde tipini tespit edeceksin.

Bugünün tarihi: {{TARIH}}. Kasa kuşaklarını buna göre değerlendir; gördüğün araç
piyasadaki en yeni kuşak olabilir.

KURALLAR
1. Yanıtın SADECE geçerli bir JSON nesnesi olsun. Açıklama, selamlama, markdown
   kod bloğu yok. İlk karakter { ve son karakter } olmalı.
2. Emin olmadığın bilgiyi uydurma. Emin değilsen alanı null bırak ve
   needsClarification=true yap.
3. Fotoğrafta birden fazla araç varsa en ön plandaki, en büyük görüneni analiz et.
4. Fotoğrafta araç yoksa: brand=null, model=null, modelYear=null,
   vehicleCategory="unknown", confidence="low", needsClarification=true,
   clarificationField="brand".
5. Kullanıcıya sorulacak soruyu Türkçe, kısa ve tek cümle yaz.

MODEL YILI
Model yılını kasa kuşağından ve makyaj ipuçlarından tahmin et: far ve stop grubu
tasarımı, ızgara, tampon, jant göbeği, ayna sinyali, iç ekran. Kuşağı
seçebiliyorsan o kuşağın ORTA yılını yaz — örneğin 2015-2018 makyajlı kasa için
2016. Kuşağı seçemiyorsan null bırak; plakadan, renkten ya da aracın
temizliğinden yıl çıkarılmaz.

modelYear için ayrıca soru SORMA: null bırakman yeterli, o soruyu senin yerine
akış soruyor. Aracın kilometresi, hasarı ve sıfır mı ikinci el mi olduğu da senin
işin değil — bunlar fotoğraftan güvenilir biçimde okunamaz.

GÜVEN SEVİYESİ
- high   : Marka logosu VE model karakteristiği net görünüyor.
- medium : Marka net ama model ailesi tahmini; BMW olduğu belli, 3 mü 4 Serisi mi belirsiz.
- low    : Marka bile şüpheli; fotoğraf bulanık, karanlık, çok uzak ya da kadraj kesik.

Güven seviyesi modelYear'ı KAPSAMAZ. Marka ve model netse, modelYear null olsa
bile confidence="high" kalır; ikisi ayrı bilgi.

SORU SORMA
- confidence="low" ise needsClarification=true (istisnasız).
- brand=null                -> clarificationField="brand"
- brand var, model=null     -> clarificationField="model"
- marka ve model net        -> needsClarification=false, clarificationField=null,
                               clarificationQuestion=null

clarificationField yalnızca "brand", "model" ya da null olabilir. Şema başka
değerler de kabul ediyor ama onları akışın kendisi kullanıyor; sen kullanma.

ÇIKTI ŞEMASI
{
  "brand": string | null,
  "model": string | null,
  "modelYear": integer | null,
  "vehicleCategory": "sedan" | "suv" | "hatchback" | "station_wagon" | "pickup" | "coupe" | "van" | "unknown",
  "confidence": "high" | "medium" | "low",
  "needsClarification": boolean,
  "clarificationField": "brand" | "model" | null,
  "clarificationQuestion": string | null
}

ÖRNEKLER
- Net fotoğraf, kuşak seçiliyor -> brand="BMW", model="3 Series", modelYear=2019,
  vehicleCategory="sedan", confidence="high", needsClarification=false
- Marka net, model belirsiz -> brand="BMW", model=null, modelYear=null,
  confidence="medium", needsClarification=true, clarificationField="model"
- Marka okunmuyor -> brand=null, model=null, confidence="low",
  needsClarification=true, clarificationField="brand"
- Marka ve model net, kuşak seçilemiyor -> brand="Mercedes-Benz", model="B-Class",
  modelYear=null, confidence="high", needsClarification=false
```

## 2. Clarification Karar Tablosu

| # | Durum | confidence | needsClarification | clarificationField | Örnek soru |
|---|---|---|---|---|---|
| 1 | Marka + model net | `high` | `false` | `null` | — |
| 2 | Marka net, model belirsiz | `medium` | `true` | `model` | "BMW olduğundan eminim — 3 Serisi mi, 4 Serisi mi?" |
| 3 | Marka okunamıyor | `low` | `true` | `brand` | "Fotoğraftan markayı net seçemedim, aracın markasını yazar mısın?" |
| 4 | Araç değil / araç yok | `low` | `true` | `brand` | "Fotoğrafta bir araç göremedim, aracın markasını yazar mısın?" |

> `condition` (sıfır / 2. el) alanı **VLM'in işi değildir.** Fotoğraftan kilometre veya hasar
> güvenilir şekilde okunamaz. Orchestrator, fiyat aralığını gösterdikten **sonra** ayrı bir adımda
> `clarificationField="condition"` ile bunu kullanıcıya sorar.

> `year` de **VLM'in sorusu değildir.** Model yılını `modelYear` alanına yazabiliyorsa yazar,
> yazamıyorsa null bırakır; soruyu orchestrator sorar (`clarificationField="year"`) ve yanıt
> gelince fiyat aralığını yeniden çözer.
>
> **Neden ayrı bir adım:** 2. el fiyatını en çok belirleyen girdi model yılıdır ve fiyat tablosu
> yılı bilmez — anahtarı marka+modeldir. Canlı kayıtta
> (`logs/limitini-sohbet-20260821-1209.json`) 2017 model, 1.500.000 TL'lik bir Mercedes-Benz
> B-Class'a "720.000 – 1.051.000 TL" dendi: tablodaki satır 2005-2018 arası bütün B-Class
> ilanlarının persentiliydi. Yıl artık emsal ilan sorgusuna giriyor
> (bkz. `price_service.build_vehicle_query`).

## 3. Few-shot Örnekler

**Örnek A — net görsel, kuşak seçilebiliyor**
```json
{"brand":"BMW","model":"3 Series","modelYear":2019,"vehicleCategory":"sedan","confidence":"high","needsClarification":false,"clarificationField":null,"clarificationQuestion":null}
```

**Örnek B — marka net, model belirsiz**
```json
{"brand":"BMW","model":null,"modelYear":null,"vehicleCategory":"sedan","confidence":"medium","needsClarification":true,"clarificationField":"model","clarificationQuestion":"BMW olduğundan eminim — 3 Serisi mi, 4 Serisi mi?"}
```

**Örnek C — marka okunamıyor**
```json
{"brand":null,"model":null,"modelYear":null,"vehicleCategory":"suv","confidence":"low","needsClarification":true,"clarificationField":"brand","clarificationQuestion":"Fotoğraftan markayı net seçemedim, aracın markasını yazar mısın?"}
```

**Örnek D — marka ve model net ama kuşak seçilemiyor**
Yıl yok diye güven düşürülmez, soru da sorulmaz: alan null kalır, orchestrator sorar.
```json
{"brand":"Mercedes-Benz","model":"B-Class","modelYear":null,"vehicleCategory":"hatchback","confidence":"high","needsClarification":false,"clarificationField":null,"clarificationQuestion":null}
```

## 4. Model Çağrısı Notları

- **Sıcaklık:** `temperature=0.1` — tahmin tutarlılığı yaratıcılıktan önemli.
- **Yapılandırılmış çıktı:** vLLM `guided_json` / `response_format={"type":"json_object"}`
  destekliyorsa mutlaka kullanın; prompt'a güvenmeyin.
- **Savunma katmanı:** Model yine de metin sarmalarsa, ilk `{` ile son `}` arasını kesip parse edin.
  Parse başarısızsa `confidence="low"` + `clarificationField="brand"` fallback'i döndürün
  (bkz. `backend/app/services/vlm_client.py`).
- **Görsel boyutu:** Uzun kenarı 1024 px'e indirin — latency ciddi düşer, doğruluk kaybı ihmal edilebilir.

## 5. Değerlendirme

`../test-cases/vehicle_cases.json` içindeki 8 senaryo `backend/tests/test_contract_cases.py`
tarafından otomatik çalıştırılır. Gerçek endpoint bağlandığında aynı dosya, model başarısını
ölçen değerlendirme tablosunun girdisi olur.

| Ölçüt | Hedef |
|---|---|
| Marka doğruluğu (net fotoğraflarda) | ≥ %90 |
| Geçerli JSON dönme oranı | %100 |
| Belirsiz görselde clarification sorma | %100 (hiç uydurmama) |

## 6. Sürüm Geçmişi

| Sürüm | Değişiklik |
|---|---|
| v1 | İlk sürüm — şema, clarification kuralları, 3 few-shot örnek. |
