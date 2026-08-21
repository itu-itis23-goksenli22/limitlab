# Mimari Notu

> Güncel durum: 3 senaryo (ürün / restoran / araç) uçtan uca çalışıyor, Gemini Flash
> bağlı, Vercel'de canlı. 263 test yeşil.

## Bileşenler

```
┌────────────────────────────────────────────────────────────┐
│ Frontend (React + Vite + TS)                               │
│  TokenGate · ChatWindow · PhotoUpload · QuickReplies       │
│  DecisionCard · OfferList · LimitRing · PersonaPicker      │
│  "📍 Konumumu kullan" (tarayıcı geolocation)               │
└──────────────────────────┬─────────────────────────────────┘
                           │ multipart/form-data + JSON
                           │ (X-App-Token başlığı)
┌──────────────────────────▼─────────────────────────────────┐
│ Orchestrator (FastAPI)                                     │
│  AccessTokenMiddleware                                     │
│  routers/ chat · product · restaurant · vehicle            │
│           offer · loan · user · notifications              │
│  services/flow.py     (adım mantığı, tek kopya)            │
│  services/composer.py (gerçek -> cümle)                    │
│  session_store · conversation · intent_service · upload    │
└──┬─────────┬──────────┬──────────┬──────────┬──────────────┘
   │         │          │          │          │
┌──▼─────┐ ┌─▼──────┐ ┌─▼──────┐ ┌─▼──────┐ ┌─▼───────────┐
│ VLM    │ │ Fiyat  │ │Restoran│ │ Karar  │ │ Konum       │
│ Gemini │ │servisi │ │ fiyat  │ │ motoru │ │ (Nominatim) │
│ /mock  │ │(gerçek │ │ (mock) │ │(kurallı│ │             │
│ /vLLM  │ │ ilan)  │ │        │ │        │ │             │
└────────┘ └────────┘ └────────┘ └───┬────┘ └─────────────┘
                                     │
                              ┌──────▼──────┐
                              │ Kredi servisi│
                              │ (saf Python) │
                              └──────────────┘
```

## Neden bu şekilde

**Kontrat önce.** 4 kişi paralel çalışacağı ve gerçek VLM endpointi elimizde olmadığı için önce
JSON şeması sabitlendi (`contracts/`). Herkes aynı kontrata karşı kod yazdı; kimse diğerini beklemedi.

**Senaryoyu kullanıcı değil model seçer.** Orchestrator üç uzman prompt'tan hangisini
çağıracağını bilmek zorunda; bunu kullanıcıya sormak asistanı kör gösteriyordu. Araya ucuz
bir ön eleme çağrısı kondu (`scene-triage`): fotoğraftaki konu netse doğrudan uzmana gidilir,
soru yalnızca kadrajda farklı kategorilerden birden fazla konu varsa sorulur. Kullanıcı metninde
zaten niyet varsa ön eleme hiç çağrılmaz.

**Gerçekler kuraldan, cümleler modelden.** `composer.py` kural motorunun ürettiği metni doğal
dile çevirir ama sayıya dokunamaz: çıktıda gerçeklerde geçmeyen bir tutar belirirse metin
reddedilir. Böylece "açıklanabilir karar" iddiası modele emanet edilmiş olmuyor — model
kapalıyken de sohbet çalışır, sadece daha kalıp konuşur.

**VLM tek bir dosyanın arkasında.** `vlm_client.py` bir `Protocol` tanımlar; orchestrator sadece
`analyze_vehicle(bytes, filename) -> VehicleAnalysis` görür. Üç uygulama var — `MockVLMClient`,
`GeminiVLMClient` (şu an aktif), `RealVLMClient` (on-prem vLLM için hazır) — ve `VLM_PROVIDER`
ayarıyla seçilir. Sağlayıcı değiştirmek hiçbir router'ı etkilemez.

**Kredi servisi framework'ten bağımsız.** `loan_service.py` saf Python; FastAPI, pydantic veya HTTP
bilmez. Testleri milisaniyeler sürüyor.

**Karar motoru kural tabanlı.** Brief "basit ve açıklanabilir" istiyor — kara kutu skor yok.

## Veri akışı — tek sohbet endpointi

Kullanıcı senaryo seçmez; `POST /api/v1/chat` her şeyi karşılar:

1. Metin varsa `intent_service` anahtar kelimeyle senaryoyu çıkarmayı dener.
2. Çıkaramazsa ve fotoğraf varsa **sahne sınıflandırma** çalışır: ucuz bir Gemini çağrısı
   fotoğrafı `product | vehicle | restaurant | unknown` olarak etiketler.
3. Yine belirsizse kullanıcıya hızlı yanıt butonlarıyla sorulur ("Bu bir ürün mü, araç mı?").
4. Senaryo belli olunca ilgili router'a devredilir.

Serverless'ta işlev örnekleri arasında durum paylaşılamadığı için **bekleyen fotoğraf sunucuda
tutulmaz**; frontend `pendingPhotoRef` ile saklar ve takip mesajıyla birlikte yeniden gönderir.

## Veri akışı — Senaryo A (ürün)

1. Fotoğraf → VLM `ProductAnalysis` döner: kategori, marka, ürün adı, özellikler, **fiyat aralığı**.
2. Orchestrator fiyatı **kullanıcıya doğrulatır** — "yaklaşık 4.600 TL, doğru mu?".
3. `POST /confirm-price` → karar motoru **doğrulanmış fiyatla** çalışır.
4. Karar + gerekçeler + teklifler döner.
5. `POST /api/v1/offer` ile kabul/ret kaydedilir. Yanıtlanmayan oturum `pending_offers()`
   listesinde kalır — yarım kalan sohbet bildirimi bunu kullanır.

## Veri akışı — Senaryo B (restoran)

1. Fotoğraf → VLM mekân tipi, segment, varsa mekân adı ve semt tahmini döner.
2. **Semt her zaman doğrulatılır** — yanlış semt yanlış fiyat demektir. Kullanıcı yazabilir
   ya da "📍 Konumumu kullan" der: tarayıcı izniyle alınan koordinat
   `POST /api/v1/chat/location` üzerinden Nominatim ile ilçeye çevrilir (semt çıkmazsa uydurulmaz).
3. Kişi sayısı sorulur (dış cephe fotoğrafında sayılamaz).
4. Kişi başı tahmin × kişi sayısı = toplam; bu da kullanıcıya doğrulatılır.
5. Karar motoru çalışır. **İhtiyaç kredisi bu akışta kapalıdır** (`personal_loan_terms=[]`):
   akşam yemeği için borçlandırma teklif edilmez.
6. Hazır limit/taksit teklifi varsa kısa bir **kart avantajı** satırı eklenir; ret durumunda eklenmez.

## Veri akışı — Senaryo C (araç)

1. Fotoğraf → VLM `VehicleAnalysis` (`brand`, `model`, `confidence`, `needsClarification`…).
2. Fiyat servisi marka+modelden sıfır/2. el aralığını üretir (aşağıya bakınız).
3. Model emin ise orchestrator ayrı adımda sıfır/2. el tercihini sorar.
4. Seçim sonrası `POST /api/v1/loan/options` → vade tablosu.

## Araç fiyat verisi

Üç katmanlı, hepsi **önceden üretilir** — çalışma anında web/LLM çağrısı yoktur:

| Katman | Kaynak | Kapsam |
|---|---|---|
| 1. Model bazlı gerçek | Kaggle April 2026 ilan seti (53.514 ilan), marka+model p25-p75 | 180 model |
| 2. Model bazlı tahmin | Gemini + google_search grounding (tek seferlik) | 33 model (çoğu lüks) |
| 3. Marka bazlı yedek | Aynı ilan setinin marka geneli p25-p75 | 40 marka |

Model bulunamazsa 3'e düşülür (markanın gerçek dağılımı); marka da tanınmıyorsa en son çare
kategori aralığı × elle ayarlanmış çarpandır.

**Neden p25-p75:** "en düşük-en yüksek" aralığı uç ilanlar yüzünden anlamsız genişlikte çıkıyor.
Persentil bandı dar ve temsili: 2. el aralık genişliği medyanı **1.31x**.

Üretimi durmuş modellerde (Tofaş Doğan/Şahin/Kartal) `newMin/newMax` **null**'dur — sıfır fiyatı
diye bir şey yoktur.

Ham CSV'ler repoya girmez (`.gitignore`); yalnızca türetilmiş
`contracts/price-data/vehicle_prices.json` commit'lidir.

## Karar motoru

Üç eşik: taksit/gelir ≤ %30, toplam borç/gelir ≤ %50, taksit sonrası nefes payı > 0.
Uyan **en kısa** vade seçilir — kullanıcıyı gereksiz faize itmemek için.

Ürün merdiveni: **hazır limit → limit artırımı → ihtiyaç kredisi → birikim planı.**
Limit ürünleri tutarı karşılamıyorsa cevap "alamazsın" değil, "bu ürünle olur"; yalnızca
bütçe de yetmiyorsa dürüst ret verilir.

Karar üç sonuçtan biridir: `affordable`, `needs_limit_increase`, `not_affordable`.
Her karar bir gerekçe listesiyle döner ve bu liste arayüzde olduğu gibi gösterilir.

**Sorumlu bankacılık:** sonuç olumsuzsa daha büyük bir borç önerilmez; dürüst açıklama +
birikim planı sunulur ("ayda X TL koyarsan Y ayda alırsın — faiz ödemeden").

Demo için yedi persona var (`dar` … `genis`, bkz. `contracts/decision-rules.json`); aynı
tutar farklı profillerde farklı karar üretir. Her personanın adı ve uzmanlığı vardır
(Elif Demir · üniversite öğrencisi, Mehmet Yıldırım · emekli öğretmen …); asistan
kullanıcıya bu adla seslenir.

## Belirsizlik yönetimi

VLM'in güveni düşükse tahmin **uydurulmaz**: `needsClarification=true` döner ve frontend
hızlı yanıt butonlarıyla sorar. Bozuk çıktıda `parse_*_output()` güvenli fallback'e düşer.

Fiyat, halüsinasyona en açık alan olduğu için iki katmanlı korunur: model tek sayı değil
**aralık** döndürmek zorundadır ve alabilirlik hesabı **her zaman kullanıcının doğruladığı
fiyatla** yapılır.

**Kesme (truncation) ayrı ele alınır.** `finish_reason == "length"` / `MAX_TOKENS` görülürse
açık bir `VLMError` fırlatılır. Bu, sessizce fallback'e düşmeyi engeller — aksi halde bir token
limiti yanlış ayarı "model fotoğrafı anlayamadı" gibi görünüyordu ve bu hata canlıda iki kez ısırdı.

## Dağıtım

Vercel'de tek proje: `api/index.py` (Python işlevi) + `frontend/` (statik build).
`vercel.json` `builds`/`routes` kullanır — `rewrites` ile işlev orijinal yolu göremiyordu.

`/api/*` yolları `AccessTokenMiddleware` ile korunur; token bundle'a gömülmez, kullanıcı bir kez
`TokenGate` ekranından girer ve localStorage'da tutulur.

Tüm string ayarlar `field_validator("*", mode="before")` ile trim'lenir —
`echo "$X" | vercel env add` sona `\n` ekliyor ve bu hem token karşılaştırmasını hem
(daha sinsi biçimde) Gemini URL'ini bozmuştu.

## Bilinen sınırlar (prototip)

| Konu | Durum |
|---|---|
| Sohbet metinleri | Kural tabanlı Türkçe cümleler; GPT-OSS 120B henüz bağlı değil |
| Niyet tespiti | Anahtar kelime + sahne sınıflandırma; sohbet modeli bağlanınca değişecek |
| Oturum | In-memory — **serverless'ta örnekler arası kaybolabiliyor**; Redis kodu hazır, bağlanmadı |
| Restoran fiyatı | Mock semt × segment tablosu; gerçek kaynak banka POS verisidir |
| Araç sıfır fiyatı | 155 modelde null — ikinci el ilan setinden sıfır fiyatı çıkmaz |
| Faiz | Sabit aylık oran, vergiler (KKDF/BSMV) yok |
| Kullanıcı profili | 7 mock persona (adlı); çekirdek bankacılıktan gelmiyor |
| Bildirim | Mock push: arayüz sunucuyu yokluyor, gerçek push altyapısı yok |
| Kimlik doğrulama | Tek paylaşımlı token; gerçek kullanıcı kimliği yok |
