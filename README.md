# Limitini Konuştur

Mobil bankacılıktaki statik "Hazır Limitim" ekranını, **fotoğraf + metin** ile çalışan bir sohbet
asistanına dönüştüren staj projesinin prototipi.

**Senaryo A — Ürün (Must):** ürün fotoğrafı → tanıma → fiyat doğrulaması → gelir/gider ve limit
üzerinden alabilirlik değerlendirmesi → hazır limit / limit artırımı / taksit teklifi → kabul-ret.

**Senaryo C — Araç (Could):** araç fotoğrafı → tanıma → sıfır/2. el fiyat aralığı → peşinat ve
vade ile taşıt kredisi taksiti.

**Senaryo B — Restoran (Should):** mekân fotoğrafı → mekân/semt tahmini → semt doğrulaması
→ kişi başı ortalama × kişi sayısı → hesap doğrulaması → ödeme çözümleri.

Üçü de tek bir **sohbet** üzerinden: yazabilir, fotoğraf yükleyebilir ya da ikisini birden
gönderebilirsiniz; orchestrator niyeti kendisi tespit eder.

Fotoğrafın hangi senaryoya ait olduğu **kullanıcıya sorulmaz**: asistan önce fotoğrafa bakar.
Soru yalnızca kadrajda gerçekten birden fazla konu varsa sorulur — "arabanın kaputundaki
ayakkabı" gibi — ve o zaman da gördüğünü isimlendirerek sorar.

```
Fotoğraf ──▶ Orchestrator ──▶ Sahne ön elemesi ──▶ ürün? araç? mekân?
                  │                 (VLM)          └─ belirsizse SORAR
                  │                                   (yalnızca kadrajda
                  ▼                                    iki konu varsa)
             Uzman analiz (VLM) ──▶ ProductAnalysis / VehicleAnalysis / … JSON
                  │
                  ├──▶ Fiyat servisi (mock)  ──▶ fiyat aralığı ──▶ kullanıcı doğrular
                  │
                  ├──▶ Karar motoru          ──▶ alabilirlik + gerekçeler + teklifler
                  │
                  ├──▶ Kredi servisi         ──▶ kredi tutarı + aylık taksit
                  │
                  └──▶ Composer              ──▶ gerçekleri doğal cümleye çevirir
```

> **Model sağlayıcısı `VLM_PROVIDER` ile seçilir:** `mock` (varsayılan, dış çağrı yok),
> `vllm` (bankanın on-prem modeli — hedef mimari, endpoint bekleniyor) veya `gemini`
> (geçici gerçek model). Üçü de aynı kontratı uygular; orchestrator, karar motoru ve
> arayüz sağlayıcı değişiminden etkilenmez.
>
> ⚠️ `gemini` görselleri **banka dışına** gönderir — yalnızca demo fotoğraflarıyla kullanın.
> Ayrıntı: **[docs/vlm-entegrasyon.md](docs/vlm-entegrasyon.md)**

## Hızlı başlangıç

İki terminal gerekir.

**1) Backend**

```bash
cd backend && uv sync && uv run uvicorn app.main:app --reload --reload-include .env --port 8000
```

> `--reload-include .env` olmadan **çalışan sunucu `.env` değişikliklerini görmez**:
> `--reload` yalnızca `*.py` izler ve ayarlar süreç başına bir kez okunur
> (`get_settings()` `lru_cache`li). Anahtar ekleyip "neden hâlâ çalışmıyor" diye
> bakarken bir tur kaybedildi — sunucu, anahtar eklenmeden önce açılmış bir
> worker ile yanıt veriyordu.

> **Oturumlar `--reload`a dayanıklı.** Her `.py` kaydı süreci yeniden başlatıyor;
> oturumlar bellekte tutulduğunda bu, sohbetin ortasında bağlamın silinmesi
> demekti — kullanıcı fotoğraf gönderiyor, biri kodu kaydediyor ve asistan bir
> sonraki mesajda az önce aldığı fotoğrafı yeniden istiyordu. Oturumlar artık
> `SESSION_STORE_PATH` (varsayılan `backend/.sessions.json`) dosyasında duruyor.
> Dosya `*.py` olmadığı için yeniden yükleme döngüsü tetiklemez; yine de emin
> olmak isterseniz `--reload-exclude .sessions.json` ekleyebilirsiniz.

**2) Frontend**

```bash
cd frontend && npm install && npm run dev
```

Ardından http://localhost:5173 adresini açın, bir araç fotoğrafı yükleyin.
Swagger dokümantasyonu: http://localhost:8000/docs

> **Backend olmadan çalışmak isterseniz:** `frontend/.env` içinde `VITE_USE_MOCK=true` yapın.
> Frontend o zaman hiç HTTP isteği atmaz, `src/api/demoChat.ts` içindeki veriyle çalışır.

## İş bölümü

| Kişi | Sorumluluk | Dosyalar |
|---|---|---|
| **Kişi 1** | Chat ekranı, fotoğraf yükleme, sonuç / karar / teklif kartları | `frontend/src/` |
| **Kişi 2** | Orchestrator, endpointler, hata yönetimi, oturum, loglama | `backend/app/routers/`, `main.py`, `session_store.py` |
| **Kişi 3** | VLM kontratları, promptlar, clarification kuralları, test senaryoları | `contracts/`, `backend/app/services/vlm_client.py` |
| **Kişi 4** | Kredi simülasyonu ve karar motoru | `backend/app/services/loan_service.py`, `decision_service.py` |

## Ortak kontrat — önce burayı okuyun

Projenin bel kemiği `contracts/` klasörü. 4 kişi de birbirini beklemeden çalışabilsin diye
model çıktısının formatı en baştan sabitlendi — serbest metin yok, sadece JSON:

**Senaryo A — ürün**
- [`contracts/product-analysis.schema.json`](contracts/product-analysis.schema.json) — **kaynak doğru**
- [`contracts/prompts/product_analysis_v1.md`](contracts/prompts/product_analysis_v1.md)
- [`contracts/test-cases/product_cases.json`](contracts/test-cases/product_cases.json) — 8 senaryo

**Senaryo B — restoran**
- [`contracts/restaurant-analysis.schema.json`](contracts/restaurant-analysis.schema.json)
- [`contracts/prompts/restaurant_analysis_v1.md`](contracts/prompts/restaurant_analysis_v1.md)
- [`contracts/test-cases/restaurant_cases.json`](contracts/test-cases/restaurant_cases.json) — 6 senaryo

**Senaryo C — araç**
- [`contracts/vehicle-analysis.schema.json`](contracts/vehicle-analysis.schema.json) — **kaynak doğru**
- [`contracts/prompts/vehicle_analysis_v1.md`](contracts/prompts/vehicle_analysis_v1.md)
- [`contracts/test-cases/vehicle_cases.json`](contracts/test-cases/vehicle_cases.json) — 8 senaryo

**Sahne ön elemesi — hangi uzmana gidilecek**
- [`contracts/scene-triage.schema.json`](contracts/scene-triage.schema.json)
- [`contracts/prompts/scene_triage_v1.md`](contracts/prompts/scene_triage_v1.md)
- [`contracts/test-cases/scene_cases.json`](contracts/test-cases/scene_cases.json) — 6 senaryo
  (mock istemcilerin dosya adı eşleşme tablosu da burada; backend ve frontend demo
  motoru aynı tabloyu okur)

**Fiyat isabeti kıyas seti — kurgusal senaryoların dışı**
- [`test_data/dataset.json`](test_data/dataset.json) — 100 gerçek fotoğraf, 93'ünde
  kaynağından doğrulanmış gerçek fiyat (70 TL – 74.999 TL). Yukarıdaki senaryolar
  modelin *kontratı* doğru doldurduğunu sınar; bu set *fiyatı* doğru bilip bilmediğini
  sınar. Ölçüm: [`scripts/fiyat_dogrulugu_olc.py`](scripts/fiyat_dogrulugu_olc.py)
  (model kolu vs emsal kolu, ayrı ayrı). Toplama:
  [`scripts/veri_seti_topla.py`](scripts/veri_seti_topla.py). Kapsam boşlukları
  (restoran fişi, araç fiyatı) ve dağıtım kısıtı: [`test_data/README.md`](test_data/README.md).

**Karar kuralları — her iki taraf da buradan okur**
- [`contracts/knowledge-base.json`](contracts/knowledge-base.json) — asistanın
  cevaplayabildiği soruların **yazılı** cevapları (nefes payı, hazır limit/ön onaylı
  limit farkı, taksitlerin neden ayrı satırda durduğu…). Backend ve frontend demo
  motoru aynı dosyayı okur.
- [`contracts/decision-rules.json`](contracts/decision-rules.json) — faiz oranı, vadeler,
  eşikler ve demo profili. Backend ([`config.py`](backend/app/config.py),
  [`user_profile.py`](backend/app/services/user_profile.py)) varsayılanlarını buradan alır;
  frontend demo motoru ([`demoEngine.ts`](frontend/src/api/demoEngine.ts)) aynı dosyayı
  import eder. Eşik değiştirmek isteyen tek bir yeri değiştirir.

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
`backend/app/models/{vehicle,product}.py` ve `frontend/src/types/contract.ts`.

### Fiyat: bilmediğini uydurmaz

`price_service` mock bir tablodur ve her aracı bilemez. Önemli olan **bilmediğini
söylemesi**: dönen her aralık nereden geldiğini `basis` ile taşır.

| `basis` | Anlamı | Asistan ne yapar |
|---|---|---|
| `model` | Bu marka+model için tabloda satır var | Aralığı gösterir |
| `category` | Yalnızca gövde tipinden kaba tahmin | **Göstermez** — fiyatı kullanıcıya sorar |

Önceden ikisi ayırt edilmiyordu: tabloda olmayan bir araç gövde tipinin rakamlarını
kendi fiyatıymış gibi alıyordu. Tofaş Murat 131 fotoğrafına "sıfır 1.800.000 –
3.200.000 TL" denmesinin sebebi buydu — o rakamlar "bir sedan"ın rakamlarıydı.

Üretimi biten modellerde sıfır fiyatı **yoktur**: `newMin`/`newMax` null kalır,
kart "2002'de üretimden kalktı" yazar ve "sıfır mı, 2. el mi?" sorusu hiç sorulmaz.
Kullanıcı fiyatı kendisi verdiğinde kredi hesabı tahmin üzerinden değil o tutar
üzerinden yürür (`confirmedPrice`) — ürün akışındaki kuralın aynısı.

### Asistanın dili

Kullanıcıya giden her cümle [`composer.py`](backend/app/services/composer.py) üzerinden geçer.
`TEXT_PROVIDER` ile seçilir:

| Sağlayıcı | Ne yapar |
|---|---|
| `template` (varsayılan) | Kural motorunun metni olduğu gibi gider. Dış çağrı yok, demo tekrarlanabilir. |
| `vllm` | On-prem sohbet modeli (GPT-OSS) cümleyi yeniden yazar. |
| `gemini` | Geçici gerçek model. Metin banka **dışına** gider. |

> **Gemini kullanacaksanız `GEMINI_THINKING_BUDGET=0` bırakın.** `gemini-flash-latest`
> bir "thinking" modeli ve düşünme token'ları `maxOutputTokens` bütçesinden düşüyor;
> açık kalırsa yanıt JSON'u yarıda kesilir ve her çağrı sessizce kalıp metne düşer.
> Belirtisi: log'da `finishReason=MAX_TOKENS` uyarısı ve hiç değişmeyen cümleler.

**Model yalnızca ifadeyi yazar, gerçekleri değil.** Tutarlar, oranlar, vadeler ve kararın
kendisi kural motorundan gelir; modele "bunları değiştirme, yenisini uydurma" denir ve
çıktıda gerçeklerde geçmeyen bir sayı belirirse metin **reddedilip** kalıp metne dönülür.
Ağ hatası, bozuk JSON, boş yanıt — hepsi aynı yere düşer. Sohbet hiçbir koşulda modelin
ayakta olmasına bağlı değildir.

### Demo personaları

Karar motorunun aynı fotoğrafla farklı sonuçlar vermesini gösterebilmek için yedi
persona var ([`contracts/decision-rules.json`](contracts/decision-rules.json) →
`personas`). Seçici ürünün içinde değil, ekranın kenarındaki demo rayındadır
([`frontend/src/dev/`](frontend/src/dev/)): ortadaki sütun sevk edilecek arayüzün
birebir kendisi kalsın, test kolları onunla karışmasın.

**Profil oturum başlayınca kilitlenir.** İlk mesajdan sonra seçici kapanır ve
sunucu da sonradan gelen `profileId`yi yok sayar ([`routers/chat.py`](backend/app/routers/chat.py));
değişebildiğinde aynı sohbetin ilk turları bir kişiye, sonrakiler başkasına ait
oluyordu — "limitin 8.000 TL" dedikten iki mesaj sonra 250.000 TL üzerinden
taksit hesaplanabiliyordu. Profil değiştirmek için demo rayındaki **Yeni oturum
başlat** düğmesi kullanılır; seçim yeni oturuma taşınır.

Her personanın bir **adı** ve bir **uzmanlığı** var: rakam yığını yerine tanınabilir
bir müşteri. Asistan da kullanıcıya bu adla seslenir (aşağı bkz.).

| Müşteri | Uzmanlık | Gelir | Nefes payı | Ne gösterir |
|---|---|---|---|---|
| Elif Demir | Üniversite öğrencisi | 28.000 | 3.500 | Orta ölçekli alışverişte dürüst ret |
| Mehmet Yıldırım | Emekli öğretmen | 21.000 | 6.000 | Sabit gelir, borç yok, temkinli limit |
| Can Özkan | Yeni mezun · ilk iş | 32.000 | 9.000 | Bütçe rahat ama limit küçük — kısıt limit tarafında |
| Zeynep Aydın *(varsayılan)* | Sigorta uzmanı | 65.000 | 20.500 | Limit merdiveninin her basamağı |
| Serkan Kaya | Satış temsilcisi | 60.000 | 13.000 | Kısıt DTI eşiği; geliri iyi ama borcu çok |
| Deniz Arslan | Serbest tasarımcı | 75.000 | 24.000 | Düzensiz gelir, gelire göre temkinli limit |
| Ayla Korkmaz | Şirket ortağı | 180.000 | 75.000 | Çoğu alışveriş doğrudan hazır limitten |

> Gerçek üründe profil çekirdek bankacılıktan gelir ve kullanıcı **seçmez**;
> persona seçici yalnızca demo içindir ve sunumda bu ayrım söylenmelidir.
> Adlar ve meslekler kurgudur, gerçek müşteri verisi değildir.

**Asistan müşteriye adıyla seslenir.** Ad kural motorunun metnine girer
(`conversation.address` → "Zeynep, bu alışverişi rahatlıkla yapabilirsin"), yani
`template` sağlayıcısında da çalışır; model sağlayıcısı seçiliyse ad brief'e
`MÜŞTERİ ADI` olarak konur ve modelden **yalnızca bir kez**, ad uydurmadan
kullanması istenir (`services/composer.py`). Hitap sohbetin sayılı anlarında var —
karşılama, limit özeti, karar cümlesi, teklif kabulü, parasal zorluk/borç yanıtı
ve veda — her cümlenin başında değil.

### İzleyici: ajan durumu ve modele giden istem

Sunumda ve hata ayıklarken iki soru soruluyor: *ajan şu an hangi durumda?* ve
*modele tam olarak ne gitti?* İkisinin de cevabı artık ekranın sağ kenarındaki
izleyicide — log'a bakmadan, sohbeti bozmadan.

- **Ajan durumu:** tespit edilen niyet, açık senaryo, bekleyen clarification
  alanı, karar motorunun sonucu ve turun adım zinciri (niyet → yönlendirme →
  analiz → yanıt). Turlar arasında ileri geri gezinilir.
- **Model çağrıları:** o turdaki her çağrı — sağlayıcı, model, süre. Bir çağrıya
  tıklayınca çekmece açılır: **sistem prompt'u, kullanıcı istemi, ağa giden JSON
  gövdesi ve modelin ham yanıtı**. Gövdedeki görsel base64'ü boyutuyla
  değiştirilir; fotoğraf izleyiciye taşınmaz.

`VLM_PROVIDER=mock` / `TEXT_PROVIDER=template` iken çağrı yapılmaz ama istem yine
de gösterilir — kayıt "çağrı yok" diye işaretlenir, prompt metni
[`contracts/prompts/`](contracts/prompts/) dosyalarından okunur. Böylece panel
gerçek kurulumda ne gideceğini demo kurulumda da gösterir.

Panelin altındaki iki düğme sunumu toparlar: **sohbet kaydını dışa aktar** ve
**yeni oturum başlat**. Kayıt iki biçimde iner — `json` eksiksizdir (mesajlar,
kart verileri, tur izleri ve istemlerin tam metni; hata raporuna eklenir),
`md` okunur özettir (konuşma + tur başlıkları, istem gövdesi yok). Fotoğrafın
kendisi taşınmaz, dosya adı yazılır. Yeni oturum sohbeti ve izleri temizler,
persona seçimini korur; mock modda tarayıcıdaki demo motorunu da sıfırlar
(yoksa "yeni sohbet" eski akışın bekleyen sorusuyla devam ediyordu).

Kayıt request-scoped tutulur ([`services/trace.py`](backend/app/services/trace.py))
ve yanıta `trace` alanıyla iliştirilir; `TRACE_ENABLED=false` olduğunda alan boş
gelir ve akış birebir aynı çalışır. İz kullanıcının yazdığı metni içerir — gerçek
müşteriye açılan bir kurulumda kapatın.

**Ret gerekçesi hangi kuralın bağladığını söyler.** Üç eşik de "bütçe yetmiyor"
sonucunu verir ama kullanıcının yapabileceği şey farklıdır: taksit tek başına
gelirin %30'unu aşıyorsa sorun tutarın büyüklüğüdür, mevcut borçla toplanınca
%50'yi aşıyorsa sorun borç yüküdür. Karar motoru ikisini ayırt edip öyle yazar
(bkz. `_binding_reason`).

### Karar motoru

Alabilirlik kural tabanlı ve açıklanabilirdir — kara kutu skor yok, üç eşik var
([`decision_service.py`](backend/app/services/decision_service.py)):

| Kural | Eşik |
|---|---|
| Yeni taksit / aylık gelir | ≤ %30 |
| Toplam borç / aylık gelir (DTI) | ≤ %50 |
| Taksit sonrası kalan nefes payı | > 0 |

Uyan **en kısa** vade seçilir (gereksiz faizden kaçınmak için). Her karar gerekçe listesiyle döner
ve arayüzde olduğu gibi gösterilir. Kullanılan eşikler karar çıktısının `metrics` alanında
taşınır; arayüz "eşik %30" yazısını oradan yazar, sabit metinden değil.

Akış adımları (sıradaki soru, zarf üretimi, tutar doğrulama) `backend/app/services/flow.py`
içinde tek yerde durur: hem REST uçları hem `/chat` aynı mantığı çağırır, kopyası yoktur.

## API

| Method | Yol | Ne yapar |
|---|---|---|
| `GET` | `/health` | Servis durumu, mock modu, faiz oranı |
| `GET` | `/api/v1/user/profile` | Mock gelir/gider/limit profili |
| `POST` | `/api/v1/chat` | **Sohbetin tek giriş noktası** — metin, fotoğraf ya da ikisi |
| `GET` | `/api/v1/notifications?sessionId=…` | Yarım kalan sohbet bildirimi (tek seferlik, oturuma özel) |
| `POST` | `/api/v1/notifications/dismiss` | Bildirimi kapat |
| `POST` | `/api/v1/restaurant/analyze` | Mekân tanıma + kişi başı tahmini |
| `POST` | `/api/v1/restaurant/clarify` | Mekân / semt / kişi sayısı / fiyat yanıtı |
| `POST` | `/api/v1/restaurant/confirm-bill` | Doğrulanan hesapla karar motoru |
| `POST` | `/api/v1/vehicle/evaluate` | Taşıt kredisi alabilirliği |
| `POST` | `/api/v1/product/analyze` | `multipart/form-data` → ürün tanıma + tahmini fiyat aralığı |
| `POST` | `/api/v1/product/clarify` | Marka / ürün adı / fiyat yanıtı |
| `POST` | `/api/v1/product/confirm-price` | Doğrulanmış fiyatla karar motorunu çalıştırır |
| `POST` | `/api/v1/product/offer` | Teklif kabul / ret (ürün **ve** restoran oturumları) |
| `POST` | `/api/v1/vehicle/analyze` | `multipart/form-data` → araç analizi + fiyat aralığı |
| `POST` | `/api/v1/vehicle/clarify` | Marka / model / sıfır-2.el yanıtı |
| `POST` | `/api/v1/loan/simulate` | Tek vade için taksit |
| `POST` | `/api/v1/loan/options` | Tüm vadeler için taksit tablosu |

```bash
curl -s -F "image=@backend/tests/fixtures/nike_air_force.png;type=image/png" localhost:8000/api/v1/product/analyze
```

```bash
curl -s -X POST localhost:8000/api/v1/loan/simulate -H 'Content-Type: application/json' -d '{"vehiclePrice":2400000,"downPayment":720000,"termMonths":36}'
```

## Model sağlayıcısını değiştirme

Kod değişikliği gerekmiyor, `backend/.env` yeterli.

**Geçici gerçek model (Gemini)** — demo fotoğraflarıyla:

```bash
VLM_PROVIDER=gemini
GEMINI_API_KEY=<anahtar>
GEMINI_MODEL=gemini-flash-latest
```

**Bankanın on-prem modeli (hedef mimari)** — endpoint geldiğinde:

```bash
VLM_PROVIDER=vllm
VLM_BASE_URL=https://vllm.banka.local:8000
VLM_MODEL=<served-model-name>
VLM_API_KEY=<varsa>
```

`RealVLMClient` vLLM'in OpenAI uyumlu `/v1/chat/completions` ucunu kullanır: görseli 1024 px'e
küçültüp JPEG data-URI olarak gönderir, sistem prompt'unu `contracts/prompts/*.md` dosyasından
okur, şemayı `guided_json` ile iletir. Ağ/timeout hatası **502** döner; bozuk model çıktısında
marka veya fiyat uydurulmaz, kullanıcıya soru soran fallback devreye girer.

Kontrat aynı kaldığı için frontend, karar motoru ve kredi servisinde **hiçbir değişiklik gerekmez.**
Ayrıntı ve mentörlerden istenecekler: **[docs/vlm-entegrasyon.md](docs/vlm-entegrasyon.md)**

## Testler

```bash
cd backend && uv run pytest -v
```

```bash
cd frontend && npx tsc --noEmit && npm run build
```

Mock istemci dosya adına göre deterministik senaryo döndürür — demo ve test için:

**Ürün akışı (`/product/analyze`)**

| Dosya adı içeriyorsa | Senaryo |
|---|---|
| `nike` / `sneaker` (veya eşleşme yok) | Nike Air Force 1, yüksek güven, 4.000–5.200 TL |
| `adidas` / `samba` | Adidas Samba, yüksek güven |
| `logo` | Marka net, model sorar |
| `generic` / `nologo` | Marka sorar |
| `bag` / `canta` | Fiyat bilinmiyor → fiyat sorar |
| `watch` / `luxury` | Omega Seamaster, 280–420 bin TL → fiyat sorar (alabilirlik reddi demosu) |
| `blurry` / `bulanik` | Düşük güven → ne almak istediğini sorar |
| `landscape` / `manzara` | Ürün değil |

**Araç akışı (`/vehicle/analyze`)**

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

Varsayılan kredi/eşik değerleri [`contracts/decision-rules.json`](contracts/decision-rules.json)
dosyasından gelir; `backend/.env` bunları ezebilir (bkz. `.env.example`):
`LOAN_MONTHLY_RATE`, `LOAN_TERM_OPTIONS`, `RETAIL_TERM_OPTIONS`, `DTI_LIMIT`,
`INSTALLMENT_TO_INCOME_LIMIT`, `SAVINGS_RATE`, `VLM_PROVIDER`, `VLM_BASE_URL`,
`MAX_UPLOAD_MB`, `CORS_ORIGINS`, `CONTRACTS_DIR`, `TRACE_ENABLED`.
Frontend `frontend/.env`: `VITE_API_BASE`, `VITE_USE_MOCK`.

> **`.env` depoya girmez** — kök dizindeki `.gitignore` bunu güvenceye alıyor. Gemini
> anahtarı yalnızca kendi `.env` dosyanızda dursun; paylaşıldıysa Google konsolundan
> yenileyin. Rutin geliştirmede `VLM_PROVIDER=mock` kullanın: bedava ve deterministik.

## Sorumlu bankacılık notu

- Asistan kullanıcıyı borçlanmaya **yönlendirmez**; alabilirlik olumsuzsa dürüstçe söyler ve
  alternatif sunar (birikim planı, daha uygun ürün).
- **Alışverişin dışındaki mesajların her biri ayrı bir niyettir** (`intent_service.py`).
  Bunlar olmadan eşleşmeyen her mesaj "ne almak istediğini yazabilirsin"e düşüyor, yani
  asistan almak istemediğini söyleyen kullanıcıyı bile alışverişe davet ediyordu:

  | Niyet | Örnek | Asistan ne yapar |
  |---|---|---|
  | `security_concern` | "kartım çalındı" | Sohbeti uzatmaz, kartı kapatma + itiraz adımlarına yönlendirir. İşlem yaptığını **söylemez**. |
  | `agent_request` | "müşteri temsilcisine bağla" | Bağlayamayacağını dürüstçe söyler, gerçek kanalı gösterir. |
  | `financial_stress` | "borçlarıma zor yetişiyorum" | Ürün/araç/mekân önermez, fotoğraf istemez; tabloyu gösterir. |
  | `gambling` | "iddaa için limit lazım" | Finanse etmez. Yargılamaz, YEDAM'ı hatırlatır. |
  | `pushback` / `decline` | "beni zorluyorsun" / "istemiyorum" | Geri çekilir, ısrar etmez. |
  | `profanity` | "salak bot" | Aynı dille karşılık vermez, ahlak dersi vermez: bir cümlelik sınır, açık kapı. |
  | `debt_help` | "borçlarımı birleştir" | Mevcut yükü gösterir; başvuru açabildiğini **iddia etmez**. |
  | `loan_question` | "50.000 çekersem ne öderim" | Tutarı karar motorundan geçirir — eşiksiz "çekebilirsin" yok. |
  | `privacy_question` | "fotoğrafım nereye gidiyor" | Yanıtı `VLM_PROVIDER`dan okur; güvence uydurmaz. |
  | `impulse` | "hemen almalıyım" | Satmaz: 24 saat bekleme önerir. |
  | `thanks` / `farewell` | "teşekkürler" | Kısa karşılık, teklif iliştirmez. |
  | `affirm` / `negate` | "evet" / "hayır" | Yalnızca ortada bir öneri varsa değere dönüşür. |
  | `knowledge_question` | "nefes payı nedir" | Yazılı cevabı `contracts/knowledge-base.json`dan okur; tanım uydurmaz. |

- **Sorunun cevabı varsa verilir — "alanım dışında" denmez** (`knowledge_service.py`).
  Asistan "ne yapabilirim" tarafını biliyordu, "bu ne demek" tarafını bilmiyordu:
  "nefes payı nedir" yazan kullanıcı *"bu konuda sana yardımcı olamam — ben harcama,
  bütçe ve limit tarafındayım"* cevabını alıyordu, oysa soru tam da o alanın içinde.
  Cevaplar [`contracts/knowledge-base.json`](contracts/knowledge-base.json) içinde
  **yazılı** durur ve composer'a GERÇEKLER olarak verilir; rakamları aktif personadan
  doldurulur. Bu dosya olmadan tanımı **model** uyduruyordu ve sayı koruma denetimi
  (`composer._numbers_preserved`) yalnızca sayıya baktığı için uydurma tanım
  yakalanmıyordu. Cevabı olmayan soruda niyet verilmez; verilirse "bilmiyorum" denir,
  konu alan dışı **ilan edilmez**.
- **Küfür ve şikâyet birer ton sinyali, konu değil:** aynı mesajdaki sorunun cevabı
  düşmez. Sınır cümlesi konur, ardından soru yanıtlanır — kızgın kullanıcının sorusunu
  yanıtlamak onu susturmaktan iyi bir bankacılık davranışı.
- **Öncelik sırası bilinçli:** güvenlik ve temsilci talebi her şeyin önünde; parasal zorluk
  kumarın önünde ("iddaa borçlarım yüzünden zor durumdayım" mesajına doğru yanıt ret değil,
  bütçeye birlikte bakmak); küfür ise şikâyet ve retin arkasında ("beni zorluyorsun salak bot"
  mesajına doğru yanıt geri çekilmek). Senaryolar dürtü sinyalinin önünde: "bu ayakkabıyı çok
  istiyorum" ürün akışını başlatır.
- **Yüksek öncelikli niyetler bekleyen soruyu geçer ama oturumu silmez** (`INTERRUPTING`):
  akışın ortasında "kartım çalındı" diyen kullanıcıya "Tutarı sayı olarak yazar mısın?"
  denmez; kullanıcı devam etmek isterse bekleyen soru yerinde durur.
- **"evet" bir tutar değildir:** onay ancak ortada onaylanacak bir öneri varken (ürün fiyatı,
  tahmini hesap, tahmin edilen semt) değere dönüşür. Eskiden "evet" restoran akışında semt
  adı olarak kaydediliyor, ürün akışında 422 ile karşılanıyordu.
- Olumsuzlama alışveriş niyetini iptal eder: "ürün almak istemiyorum" cümlesindeki
  "ürün" kelimesi senaryo başlatmaz.
- Anlaşılmayan mesajda bile alışverişe davet edilmez; asistan hem bütçe hem fotoğraf
  yolunu açık bırakır.
- Fiyat tahminleri her zaman **aralık** olarak sunulur ve kullanıcı doğrulaması istenir.
- Model emin değilse tahmin uydurmaz, **soru sorar** (bkz. clarification kuralları).
- Buradaki fiyatlar ve faiz oranları **mock** verilerdir; vergiler (KKDF/BSMV) hesaba katılmamıştır
  ve bağlayıcı teklif oluşturmaz.

## Sonraki adımlar

- [x] Senaryo A (ürün) uçtan uca
- [x] Karar motoru: gelir-gider ve mevcut limite göre alabilirlik
- [x] `RealVLMClient` (on-prem vLLM) yazıldı ve test edildi — endpoint bekleniyor
- [x] Gemini sağlayıcısı — kontratın gerçek modelle tuttuğu canlı doğrulandı
- [x] Senaryo B (Restoran) uçtan uca
- [x] Araç akışında taşıt kredisi alabilirliği
- [x] Sohbet katmanı: serbest metin + niyet tespiti
- [x] Yarım kalan sohbet bildirimi (tek seferlik, kapatılabilir)
- [x] Fotoğrafın senaryosunu kullanıcıya sormak yerine modele sormak (sahne ön elemesi)
- [x] Cümleleri kural motorundan ayırmak — `composer.py` sağlayıcı arayüzü hazır
- [ ] `TEXT_PROVIDER=vllm` ile GPT-OSS 120B'yi bağlamak (endpoint bekleniyor)
- [ ] Niyet tespitini de modele taşımak — kelime sınırı eşleşmesi bugünkü tabanı
      (`intent_service.py`); kural yolu yedek olarak kalmalı
- [x] Kapanış sunumu — **[docs/sunum/index.html](docs/sunum/index.html)** (23 slayt, tarayıcıda açılır)
- [ ] Test raporu — 28 kontrat senaryosunun gerçek fotoğraflarla koşulması
- [ ] Oturumların Redis'e taşınması (şu an in-memory: TTL ve kapasite sınırı var,
      ama process yeniden başlarsa kaybolur)
