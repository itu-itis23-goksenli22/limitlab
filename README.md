# Limitini Konuştur — Araç Senaryosu (Senaryo C)

Mobil bankacılıktaki statik "Hazır Limitim" ekranını, **fotoğraf + metin** ile çalışan bir sohbet
asistanına dönüştüren staj projesinin prototipi.

Bu repo şu an **araç senaryosuna** odaklı: kullanıcı bir araç fotoğrafı yükler → asistan aracı tahmin
eder → sıfır/2. el fiyat aralığını sunar → peşinat ve vade ile taşıt kredisi taksitini hesaplar.

## Durum

| Parça | Sorumlu | Durum |
|---|---|---|
| `contracts/` — VLM JSON kontratı, prompt, test senaryoları | Kişi 3 | ✅ hazır |
| `backend/` — kredi simülasyonu | Kişi 4 | ⏳ |
| `backend/` — orchestrator + `/vehicle/analyze` | Kişi 2 | ⏳ |
| `frontend/` — chat + foto yükleme + sonuç kartları | Kişi 1 | ⏳ |

> **Gerçek VLM henüz bağlı değil.** Tüm model çağrıları `MockVLMClient` üzerinden gidiyor.
> Mentörlerden on-prem endpoint (vLLM / GPT-OSS 120B / Qwen) geldiğinde değişecek **tek dosya**
> `backend/app/services/vlm_client.py`. Kontrat aynı kaldığı için diğer 3 kişi etkilenmez.

## Ortak Kontrat — önce burayı okuyun

Projenin bel kemiği `contracts/` klasörü. 4 kişi de birbirini beklemeden çalışabilsin diye
model çıktısının formatı en baştan sabitlendi (serbest metin yok, sadece JSON):

- [`contracts/vehicle-analysis.schema.json`](contracts/vehicle-analysis.schema.json) — kaynak doğru
- [`contracts/prompts/vehicle_analysis_v1.md`](contracts/prompts/vehicle_analysis_v1.md) — prompt + clarification kuralları
- [`contracts/test-cases/vehicle_cases.json`](contracts/test-cases/vehicle_cases.json) — 8 değerlendirme senaryosu

```json
{
  "brand": "BMW",
  "model": "3 Series",
  "vehicleCategory": "sedan",
  "confidence": "high",
  "needsClarification": false,
  "clarificationField": null,
  "clarificationQuestion": null
}
```

Şema değişirse şu iki dosya birlikte güncellenir:
`backend/app/models/vehicle.py` ve `frontend/src/types/contract.ts`.

## Teknoloji Kararları

| Konu | Karar |
|---|---|
| Görsel analiz | On-prem VLM (Qwen-VL) — şimdilik mock |
| Sohbet / clarification | GPT-OSS 120B — şimdilik kural tabanlı |
| Backend | Python + FastAPI |
| Frontend | React + Vite + TypeScript |
| Fotoğraf gönderimi | `multipart/form-data` |
| Model çıktısı | JSON (serbest metin **değil**) |
| Confidence | `high` / `medium` / `low` |
| Fiyat | Mock fiyat tablosu |
| Kredi | Sabit oranlı mock simülasyon |
| Oturum | `sessionId` |
| Belirsizlik | Emin değilse soru sorar, uydurmaz |

## Kurulum

Detaylı çalıştırma talimatları her parça eklendikçe buraya yazılacak.

## Sorumlu Bankacılık Notu

Asistan kullanıcıyı borçlanmaya yönlendirmez. Alabilirlik değerlendirmesi olumsuzsa bunu dürüstçe
söyler ve alternatif sunar (birikim planı, daha uygun ürün). Fiyat tahminleri her zaman **aralık**
olarak ve kullanıcı doğrulaması istenerek sunulur. Buradaki fiyatlar ve faiz oranları **mock**
verilerdir; gerçek banka ürünü değildir.
