# Limitini Konuştur — Araç Senaryosu (Senaryo C)

Mobil bankacılıktaki statik "Hazır Limitim" ekranını, **fotoğraf + metin** ile çalışan bir sohbet
asistanına dönüştüren staj projesinin prototipi.

Bu repo araç senaryosuna odaklı: kullanıcı bir araç fotoğrafı yükler → asistan aracı tahmin eder →
sıfır/2. el fiyat aralığını sunar → peşinat ve vade ile taşıt kredisi taksitini hesaplar.

```
Fotoğraf  ──▶  Orchestrator  ──▶  VLM (mock)  ──▶  VehicleAnalysis JSON
                    │
                    ├──▶  Fiyat servisi (mock)  ──▶  sıfır / 2. el aralığı
                    │
                    └──▶  Kredi servisi         ──▶  kredi tutarı + aylık taksit
```

## Hızlı başlangıç

İki terminal gerekir.

**1) Backend**

```bash
cd backend && uv sync && uv run uvicorn app.main:app --reload --port 8000
```

**2) Frontend**

```bash
cd frontend && npm install && npm run dev
```

Ardından http://localhost:5173 adresini açın, bir araç fotoğrafı yükleyin.
Swagger dokümantasyonu: http://localhost:8000/docs

> **Backend olmadan çalışmak isterseniz:** `frontend/.env` içinde `VITE_USE_MOCK=true` yapın.
> Frontend o zaman hiç HTTP isteği atmaz, `src/api/mock.ts` içindeki veriyle çalışır.

## İş bölümü

| Kişi | Sorumluluk | Dosyalar |
|---|---|---|
| **Kişi 1** | Chat ekranı, fotoğraf yükleme, sonuç ve teklif kartları | `frontend/src/` |
| **Kişi 2** | Orchestrator, endpointler, hata yönetimi, oturum, loglama | `backend/app/routers/`, `main.py`, `session_store.py` |
| **Kişi 3** | VLM kontratı, prompt, clarification kuralları, test senaryoları | `contracts/`, `backend/app/services/vlm_client.py` |
| **Kişi 4** | Taşıt kredisi simülasyonu | `backend/app/services/loan_service.py`, `tests/test_loan_service.py` |

## Ortak kontrat — önce burayı okuyun

Projenin bel kemiği `contracts/` klasörü. 4 kişi de birbirini beklemeden çalışabilsin diye
model çıktısının formatı en baştan sabitlendi — serbest metin yok, sadece JSON:

- [`contracts/vehicle-analysis.schema.json`](contracts/vehicle-analysis.schema.json) — **kaynak doğru**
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

Şema değişirse şu iki dosya **birlikte** güncellenir:
`backend/app/models/vehicle.py` ve `frontend/src/types/contract.ts`.

## API

| Method | Yol | Ne yapar |
|---|---|---|
| `GET` | `/health` | Servis durumu, mock modu, faiz oranı |
| `POST` | `/api/v1/vehicle/analyze` | `multipart/form-data` (`image`, opsiyonel `sessionId`) → analiz + fiyat aralığı |
| `POST` | `/api/v1/vehicle/clarify` | Kullanıcının marka/model/sıfır-2.el yanıtını oturuma işler |
| `POST` | `/api/v1/loan/simulate` | Tek vade için taksit |
| `POST` | `/api/v1/loan/options` | Tüm vadeler (12/24/36/48) için taksit tablosu |

```bash
curl -s -F "image=@backend/tests/fixtures/bmw_3series.png;type=image/png" localhost:8000/api/v1/vehicle/analyze
```

```bash
curl -s -X POST localhost:8000/api/v1/loan/simulate -H 'Content-Type: application/json' -d '{"vehiclePrice":2400000,"downPayment":720000,"termMonths":36}'
```

## Gerçek VLM'e geçiş

Mentörlerden on-prem endpoint (vLLM · GPT-OSS 120B · Qwen-VL) geldiğinde:

1. `backend/.env` içinde `USE_MOCK_VLM=false` ve `VLM_BASE_URL=...` ayarlayın.
2. `backend/app/services/vlm_client.py` içindeki `RealVLMClient.analyze_vehicle` metodunu doldurun.
   Sistem prompt'u `contracts/prompts/vehicle_analysis_v1.md` dosyasından otomatik okunur.
3. Modelin ham yanıtını **asla doğrudan kullanmayın** — `parse_vlm_output()` ile çözün; bozuk çıktıda
   marka uydurmak yerine kullanıcıya soru soran güvenli bir fallback döner.

Kontrat aynı kaldığı için frontend, kredi servisi ve testlerde **hiçbir değişiklik gerekmez.**

## Testler

```bash
cd backend && uv run pytest -v
```

```bash
cd frontend && npx tsc --noEmit && npm run build
```

Mock istemci dosya adına göre deterministik senaryo döndürür — demo ve test için:

| Dosya adı içeriyorsa | Senaryo |
|---|---|
| `bmw` (veya eşleşme yok) | BMW 3 Series, yüksek güven |
| `corolla` / `toyota` | Toyota Corolla, yüksek güven |
| `blurry` / `bulanik` | Düşük güven → marka sorar |
| `logo` | Marka net, model sorar |
| `nologo` / `rear` | Marka sorar |
| `night` / `gece` | Düşük güven → marka sorar |
| `shoe` / `ayakkabi` | Araç değil → marka sorar |
| `parking` / `otopark` | Birden fazla araç → doğrulama ister |

## Ayarlar

Backend `backend/.env` (bkz. `.env.example`): `LOAN_MONTHLY_RATE`, `LOAN_TERM_OPTIONS`,
`USE_MOCK_VLM`, `VLM_BASE_URL`, `MAX_UPLOAD_MB`, `CORS_ORIGINS`.
Frontend `frontend/.env`: `VITE_API_BASE`, `VITE_USE_MOCK`.

## Sorumlu bankacılık notu

- Asistan kullanıcıyı borçlanmaya **yönlendirmez**; alabilirlik olumsuzsa dürüstçe söyler ve
  alternatif sunar (birikim planı, daha uygun ürün).
- Fiyat tahminleri her zaman **aralık** olarak sunulur ve kullanıcı doğrulaması istenir.
- Model emin değilse tahmin uydurmaz, **soru sorar** (bkz. clarification kuralları).
- Buradaki fiyatlar ve faiz oranları **mock** verilerdir; vergiler (KKDF/BSMV) hesaba katılmamıştır
  ve bağlayıcı teklif oluşturmaz.

## Sonraki adımlar

- [ ] Gerçek VLM endpointinin bağlanması (`RealVLMClient`)
- [ ] Senaryo A (Ayakkabı — brief'te *Must*) aynı desenle eklenmesi
- [ ] Karar motoru: gelir-gider ve mevcut limite göre alabilirlik değerlendirmesi
- [ ] Yarım kalan sohbet için oturum saklama + mock push bildirimi
- [ ] Oturumların Redis'e taşınması (şu an in-memory, process yeniden başlarsa kaybolur)
