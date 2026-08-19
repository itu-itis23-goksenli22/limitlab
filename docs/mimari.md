# Mimari Notu — Araç Senaryosu

## Bileşenler

```
┌─────────────────────────────────────────────┐
│ Frontend (React + Vite + TS)                │
│  ChatWindow · PhotoUpload · VehicleResult   │
│  ClarificationPrompt · LoanSimulator        │
└──────────────────┬──────────────────────────┘
                   │ multipart/form-data + JSON
┌──────────────────▼──────────────────────────┐
│ Orchestrator (FastAPI)                      │
│  routers/vehicle.py · routers/loan.py       │
│  session_store (sessionId) · conversation   │
└───┬───────────────┬──────────────────┬──────┘
    │               │                  │
┌───▼──────┐  ┌─────▼───────┐  ┌───────▼──────┐
│ VLM      │  │ Fiyat       │  │ Kredi        │
│ (mock)   │  │ servisi     │  │ servisi      │
│          │  │ (mock DB)   │  │ (saf Python) │
└──────────┘  └─────────────┘  └──────────────┘
```

## Neden bu şekilde

**Kontrat önce.** 4 kişi paralel çalışacağı ve gerçek VLM endpointi elimizde olmadığı için önce
JSON şeması sabitlendi. Herkes aynı kontrata karşı kod yazdı; hiç kimse bir diğerini beklemedi.

**VLM tek bir dosyanın arkasında.** `vlm_client.py` bir `Protocol` tanımlar; orchestrator sadece
`analyze_vehicle(bytes, filename) -> VehicleAnalysis` görür. Mock'tan gerçeğe geçiş tek dosyayı
etkiler.

**Kredi servisi framework'ten bağımsız.** `loan_service.py` saf Python; FastAPI, pydantic veya HTTP
bilmez. Bu sayede Kişi 4 backend ayağa kalkmadan da çalışabildi ve testleri milisaniyeler sürüyor.

**Frontend backend'siz çalışabilir.** `VITE_USE_MOCK=true` ile `api/mock.ts` devreye girer. Aynı
kontrat, aynı bileşenler.

## Veri akışı — mutlu yol

1. Kullanıcı fotoğraf seçer → `POST /api/v1/vehicle/analyze` (multipart).
2. Orchestrator dosyayı doğrular (tip, ≤10 MB) ve VLM'e verir.
3. VLM `VehicleAnalysis` JSON döner (`brand`, `model`, `confidence`, `needsClarification`…).
4. Fiyat servisi marka+modelden sıfır/2. el aralığını üretir.
5. Oturum `sessionId` ile saklanır; yanıt kullanıcıya gösterilecek mesajla birlikte döner.
6. Model emin ise orchestrator ayrı bir adımda sıfır/2. el tercihini sorar
   (`clarificationField="condition"`).
7. Kullanıcı seçince kredi kartı açılır → `POST /api/v1/loan/options` → vade tablosu.

## Belirsizlik yönetimi

VLM'in güveni düşükse ya da marka/model okunamıyorsa tahmin **uydurulmaz**:
`needsClarification=true` döner ve frontend hızlı yanıt butonlarıyla soruyu sorar. Model bozuk çıktı
verirse `parse_vlm_output()` güvenli fallback'e düşer — yine soru sorulur.

## Bilinen sınırlar (prototip)

| Konu | Durum |
|---|---|
| VLM | Mock; gerçek endpoint bekleniyor |
| Fiyat verisi | Elle girilmiş mock tablo, gerçek piyasa değil |
| Faiz | Sabit aylık oran, vergiler (KKDF/BSMV) yok |
| Oturum | In-memory; process yeniden başlarsa kaybolur |
| Alabilirlik | Karar motoru henüz yok (gelir-gider/DTI hesabı eklenecek) |
| Kimlik doğrulama | Yok; prototip herkese açık |
