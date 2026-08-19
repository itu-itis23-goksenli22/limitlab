# Mimari Notu

## Bileşenler

```
┌──────────────────────────────────────────────────────┐
│ Frontend (React + Vite + TS)                         │
│  ScenarioPicker · PhotoUpload · ChatWindow           │
│  ProductResult / VehicleResult · PriceConfirm        │
│  DecisionCard · OfferList · LoanSimulator            │
└─────────────────────────┬────────────────────────────┘
                          │ multipart/form-data + JSON
┌─────────────────────────▼────────────────────────────┐
│ Orchestrator (FastAPI)                               │
│  routers/product.py · vehicle.py · loan.py · user.py │
│  session_store (sessionId) · conversation · upload   │
└──┬────────────┬────────────┬────────────┬────────────┘
   │            │            │            │
┌──▼──────┐ ┌───▼───────┐ ┌──▼────────┐ ┌─▼──────────┐
│ VLM     │ │ Fiyat     │ │ Karar     │ │ Kredi      │
│ (mock)  │ │ servisi   │ │ motoru    │ │ servisi    │
│         │ │ (mock DB) │ │ (kurallı) │ │(saf Python)│
└─────────┘ └───────────┘ └─────┬─────┘ └─────▲──────┘
                                └─────────────┘
                            karar motoru taksiti
                            kredi servisinden alır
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

## Veri akışı — Senaryo A (ürün)

1. Kullanıcı ürün fotoğrafı seçer → `POST /api/v1/product/analyze`.
2. VLM `ProductAnalysis` döner: kategori, marka, ürün adı, özellikler ve **fiyat aralığı**.
3. Orchestrator fiyatı **kullanıcıya doğrulatır** — "yaklaşık 4.600 TL, doğru mu?".
   Model fiyattan emin değilse öneri sunulmaz, kullanıcıdan serbest giriş istenir.
4. `POST /confirm-price` → karar motoru **doğrulanmış fiyatla** çalışır.
5. Karar + gerekçeler + teklifler döner; arayüz karar kartı ve teklif kartlarını gösterir.
6. `POST /offer` ile kabul/ret kaydedilir. Kullanıcı hiç yanıtlamazsa oturum
   `pending_offers()` listesinde kalır — yarım kalan sohbet bildirimi bunu kullanacak.

## Veri akışı — Senaryo C (araç)

1. Kullanıcı fotoğraf seçer → `POST /api/v1/vehicle/analyze` (multipart).
2. Orchestrator dosyayı doğrular (tip, ≤10 MB) ve VLM'e verir.
3. VLM `VehicleAnalysis` JSON döner (`brand`, `model`, `confidence`, `needsClarification`…).
4. Fiyat servisi marka+modelden sıfır/2. el aralığını üretir.
5. Oturum `sessionId` ile saklanır; yanıt kullanıcıya gösterilecek mesajla birlikte döner.
6. Model emin ise orchestrator ayrı bir adımda sıfır/2. el tercihini sorar
   (`clarificationField="condition"`).
7. Kullanıcı seçince kredi kartı açılır → `POST /api/v1/loan/options` → vade tablosu.

## Karar motoru

Brief "basit ve açıklanabilir" istiyor; bu yüzden skor modeli değil üç eşik var:
taksit/gelir ≤ %30, toplam borç/gelir ≤ %50, taksit sonrası nefes payı > 0.
Uyan **en kısa** vade seçilir — kullanıcıyı gereksiz faize itmemek için.

Karar üç sonuçtan biridir: `affordable`, `needs_limit_increase`, `not_affordable`.
Her karar bir gerekçe listesiyle döner ve bu liste arayüzde olduğu gibi gösterilir;
kullanıcı neden öyle olduğunu görebilir.

**Sorumlu bankacılık:** sonuç olumsuzsa daha uzun vadeli/daha büyük bir borç önerilmez.
Bunun yerine dürüst bir açıklama ve birikim planı sunulur ("ayda X TL koyarsan Y ayda
alırsın — faiz ödemeden"). Reddedilen teklifte ısrar edilmez.

## Belirsizlik yönetimi

VLM'in güveni düşükse ya da marka/model okunamıyorsa tahmin **uydurulmaz**:
`needsClarification=true` döner ve frontend hızlı yanıt butonlarıyla soruyu sorar. Model bozuk çıktı
verirse `parse_vlm_output()` / `parse_product_output()` güvenli fallback'e düşer — yine soru sorulur.

Fiyat, halüsinasyona en açık alan olduğu için iki katmanlı korunur: model tek sayı değil **aralık**
döndürmek zorundadır (aralık 2 katından genişse `confidence="low"` sayılır) ve alabilirlik hesabı
**her zaman kullanıcının doğruladığı fiyatla** yapılır, model tahminiyle değil.

## Bilinen sınırlar (prototip)

| Konu | Durum |
|---|---|
| VLM | Mock; gerçek endpoint bekleniyor |
| Fiyat verisi | Elle girilmiş mock tablo, gerçek piyasa değil |
| Faiz | Sabit aylık oran, vergiler (KKDF/BSMV) yok |
| Oturum | In-memory; process yeniden başlarsa kaybolur |
| Kullanıcı profili | Tek mock profil; çekirdek bankacılıktan gelmiyor |
| Niyet tespiti | Kural tabanlı anahtar kelime eşleşmesi; sohbet modeli bağlanınca değişecek |
| Bildirim | Mock push: arayüz sunucuyu yokluyor, gerçek push altyapısı yok |
| Sohbet metinleri | Kural tabanlı Türkçe cümleler; GPT-OSS 120B henüz bağlı değil |
| Kimlik doğrulama | Yok; prototip herkese açık |
