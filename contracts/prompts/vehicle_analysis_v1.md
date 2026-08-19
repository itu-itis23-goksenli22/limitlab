# Araç Analizi Prompt'u — v1

**Sahip:** Kişi 3 · **Şema:** [`../vehicle-analysis.schema.json`](../vehicle-analysis.schema.json)
**Hedef model:** on-prem VLM (Qwen-VL ailesi) · Sohbet/clarification tarafı: GPT-OSS 120B
**Durum:** Gerçek endpoint henüz bağlı değil. `MockVLMClient` bu kontratı taklit ediyor.

---

## 1. Sistem Prompt'u (modele gidecek metin)

```text
Sen bir bankacılık asistanının görsel analiz modülüsün. Sana bir araç fotoğrafı verilecek.
Görevin: araçtaki markayı, modeli ve gövde tipini tespit etmek.

KURALLAR:
1. Yanıtın SADECE geçerli bir JSON nesnesi olmalı. Açıklama, selamlama, markdown kod bloğu,
   ```json işareti YOK. İlk karakter { ve son karakter } olmalı.
2. Emin olmadığın bir bilgiyi UYDURMA. Emin değilsen ilgili alanı null bırak ve
   needsClarification=true yap.
3. Kullanıcıya sorulacak soruyu Türkçe, kısa ve tek cümle yaz.
4. Fotoğrafta araç yoksa: brand=null, model=null, vehicleCategory="unknown",
   confidence="low", needsClarification=true, clarificationField="brand".
5. Fotoğrafta birden fazla araç varsa: en ön planda / en büyük görünen aracı analiz et.

ÇIKTI ŞEMASI:
{
  "brand": string | null,
  "model": string | null,
  "vehicleCategory": "sedan" | "suv" | "hatchback" | "station_wagon" | "pickup" | "coupe" | "van" | "unknown",
  "confidence": "high" | "medium" | "low",
  "needsClarification": boolean,
  "clarificationField": "brand" | "model" | "condition" | null,
  "clarificationQuestion": string | null
}

GÜVEN SEVİYESİ:
- high   : Marka logosu VE model karakteristiği net görünüyor.
- medium : Marka net, model ailesi tahmini (ör. BMW ama 3 mü 4 Serisi mi belirsiz).
- low    : Marka bile şüpheli; fotoğraf bulanık, karanlık, çok uzak veya kadraj kesik.

CLARIFICATION KURALLARI:
- confidence="low"  -> needsClarification=true (istisnasız).
- brand=null        -> clarificationField="brand"
- brand var, model=null -> clarificationField="model"
- brand ve model net (confidence="high") -> needsClarification=false,
  clarificationField=null, clarificationQuestion=null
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

## 3. Few-shot Örnekler

**Örnek A — net görsel**
```json
{"brand":"BMW","model":"3 Series","vehicleCategory":"sedan","confidence":"high","needsClarification":false,"clarificationField":null,"clarificationQuestion":null}
```

**Örnek B — marka net, model belirsiz**
```json
{"brand":"BMW","model":null,"vehicleCategory":"sedan","confidence":"medium","needsClarification":true,"clarificationField":"model","clarificationQuestion":"BMW olduğundan eminim — 3 Serisi mi, 4 Serisi mi?"}
```

**Örnek C — marka okunamıyor**
```json
{"brand":null,"model":null,"vehicleCategory":"suv","confidence":"low","needsClarification":true,"clarificationField":"brand","clarificationQuestion":"Fotoğraftan markayı net seçemedim, aracın markasını yazar mısın?"}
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
