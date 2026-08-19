# Model Entegrasyonu — Durum ve Geçiş Planı

## Üç sağlayıcı, tek kontrat

`VLM_PROVIDER` ayarı hangi modelin kullanılacağını belirler. Üçü de aynı arayüzü
(`analyze_vehicle` / `analyze_product`) uygular, dolayısıyla orchestrator, karar motoru
ve arayüz sağlayıcı değişiminden etkilenmez.

| Sağlayıcı | Ne yapar | Durum |
|---|---|---|
| `mock` | `contracts/test-cases/*.json` senaryolarını döndürür, dış çağrı yok | **varsayılan** |
| `vllm` | Bankanın on-prem modeli, OpenAI uyumlu API | hedef mimari — endpoint bekleniyor |
| `gemini` | Google Gemini `generateContent` | **geçici** — kontratı gerçek modelle sınamak için |

`VLM_PROVIDER=mock` olduğu sürece hiçbir istek dışarı çıkmaz.

### ⚠️ Gemini kullanırken

Bu sağlayıcı görselleri **banka dışına**, Google'ın sunucularına gönderir.

- Yalnızca **demo/geliştirme fotoğraflarıyla** kullanın. Gerçek müşteri fotoğrafı,
  ekran görüntüsü, belge veya kişisel veri **gönderilmemelidir**.
- Bankanın bulut/LLM kullanım politikası büyük olasılıkla dış model çağrısına izin
  vermez. Demoda bu sağlayıcıyı kullanacaksanız mentörlere önceden söyleyin.
- Anahtarı depoya koymayın. `backend/.env` git'e girmiyor (`.gitignore:16`).
- Prototip bittiğinde anahtarı iptal edin.

Hedef mimari `vllm` olmaya devam ediyor; `gemini` yalnızca "kontrat gerçek bir modelle
tutuyor mu" sorusunu yanıtlamak için var.

## Neye karar verildi, neye verilmedi

| Konu | Durum |
|---|---|
| Görsel analiz modeli | **Karar verildi:** bankanın on-prem VLM'i (Qwen-VL ailesi). Geçici olarak Gemini bağlı. |
| Sohbet / clarification modeli | **Karar verildi:** GPT-OSS 120B |
| Sunucu | **Karar verildi:** vLLM (OpenAI uyumlu API sunar) |
| Endpoint adresi | ❌ **Yok.** Mentör: "o aşamaya geldiğinizde diğer mentörleri de ekleyip endpointlerini isteriz" |
| Kimlik doğrulama | ❌ Bilinmiyor (API key mi, mTLS mi, ağ içi açık mı) |
| Model adı (`served-model-name`) | ❌ Bilinmiyor — `qwen2.5-vl-7b-instruct` sadece varsayılan tahmin |
| Qwen'in multimodal olup olmadığı | ❌ Belirsiz — mentör "Qwen modeli de var **sanırım**" dedi |
| Guided decoding desteği | ❌ Bilinmiyor (vLLM'de `--guided-decoding-backend` açık mı) |

> Sohbet tarafında hâlâ **hiçbir LLM yok**. Clarification soruları ve teklif metinleri
> `backend/app/services/conversation.py` içindeki kural tabanlı Türkçe cümlelerden geliyor.
> GPT-OSS 120B entegrasyonu henüz yazılmadı — ihtiyaç duyulursa aynı desen izlenecek.

## Yazılmış olan: `RealVLMClient`

Endpoint gelmeden entegrasyon hazır yazıldı ve ağ olmadan test edildi
(`backend/tests/test_real_vlm_client.py`, `httpx.MockTransport`).

**Gönderilen istek** — vLLM'in OpenAI uyumlu ucu:

```
POST {VLM_BASE_URL}/v1/chat/completions
Authorization: Bearer {VLM_API_KEY}      # anahtar verilmişse

{
  "model": "{VLM_MODEL}",
  "temperature": 0.1,
  "max_tokens": 512,
  "messages": [
    { "role": "system", "content": "<contracts/prompts/*.md içindeki prompt>" },
    { "role": "user", "content": [
        { "type": "text", "text": "Bu fotoğrafı analiz et ve sadece JSON döndür." },
        { "type": "image_url", "image_url": { "url": "data:image/jpeg;base64,..." } }
    ]}
  ],
  "guided_json": { "<contracts/*.schema.json - sadeleştirilmiş>" }
}
```

Uygulanmış detaylar:

- **Görsel küçültme:** uzun kenar 1024 px'e indirilip JPEG'e çevrilir
  (`services/image.py`). Telefondan gelen 4-5 MB'lık fotoğraf ~150 KB'a iner.
- **Yapılandırılmış çıktı:** `guided_json` gövdeye eklenir. Şema `contracts/` içinden okunur;
  guided decoding motorları (outlines / xgrammar) `allOf` + `if/then` desteklemediği için
  bu kurallar ayıklanır — zaten pydantic tarafında doğrulanıyorlar.
  Sunucu desteklemiyorsa `VLM_STRUCTURED_OUTPUT=json_object` ya da `none` yapılır.
- **Prompt tek yerde:** sistem prompt'u koda kopyalanmaz, `contracts/prompts/*.md`
  dosyasındaki `text` bloğundan okunur. Kişi 3 prompt'u değiştirince kod değişmez.
- **Ham çıktıya güvenilmez:** `parse_vlm_output` / `parse_product_output` yanıtı çözer.
  Model metne sarsa da JSON çıkarılır; bozuksa marka/fiyat **uydurulmaz**, kullanıcıya
  soru soran fallback döner.
- **Hata ayrımı:** ağ/timeout/HTTP hatası `VLMError` fırlatır ve endpoint **502** döner
  ("Görsel analiz servisine ulaşılamadı. Birazdan tekrar dener misin?").
  Bozuk model çıktısı hata değildir — fallback ile akış devam eder.

## Mentörlerden istenecekler

Endpoint talebinde bu maddeleri sorun:

1. **Temel URL** — ör. `https://vllm.banka.local:8000` (yol kısmı olmadan; `/v1/...` istemci ekliyor).
2. **Model adı** — `served-model-name` çıktısı. `GET /v1/models` erişilebilir mi?
3. **Kimlik doğrulama** — API key var mı? Varsa hangi header? mTLS/VPN gerekiyor mu?
4. **Multimodal mı** — VLM hangi model? `image_url` içerik parçasını kabul ediyor mu,
   yoksa farklı bir format mı bekliyor?
5. **Guided decoding** — `guided_json` destekleniyor mu? Değilse `response_format` çalışıyor mu?
6. **Sınırlar** — azami görsel boyutu/çözünürlüğü, istek başına token sınırı, rate limit.
7. **Sohbet modeli** — GPT-OSS 120B aynı sunucuda mı, ayrı bir URL mi?

## Gemini ile çalıştırma (geçici)

```bash
# backend/.env
VLM_PROVIDER=gemini
GEMINI_API_KEY=<anahtar>
GEMINI_MODEL=gemini-flash-latest
```

Kontrat şeması Gemini'nin `responseSchema` biçimine otomatik çevrilir
(`to_gemini_schema`): tipler büyükharfe, `["string","null"]` → `nullable: true`,
enum içindeki `null` ayrı ele alınır. Model kontrat dışına çıkamaz.

**Canlı doğrulama sonucu:** boş/anlamsız görselde Gemini marka ve fiyat *uydurmadı* —
`confidence="low"`, alanlar `null`, kullanıcıya soru sordu. Basit bir araç çiziminde
gövde tipini (`sedan`) doğru okudu ama marka/model tahmin etmeyi reddedip sordu.
Clarification kuralları gerçek modelde de tutuyor.

## On-prem'e geçiş — 3 adım

```bash
# 1) backend/.env
VLM_PROVIDER=vllm
VLM_BASE_URL=https://vllm.banka.local:8000
VLM_MODEL=<served-model-name>
VLM_API_KEY=<varsa>
```

```bash
# 2) Bağlantıyı doğrula
curl -s "$VLM_BASE_URL/v1/models" -H "Authorization: Bearer $VLM_API_KEY"
```

```bash
# 3) Uçtan uca dene
curl -s -F "image=@backend/tests/fixtures/nike_air_force.png;type=image/png" localhost:8000/api/v1/product/analyze
```

Kod değişikliği gerekmiyor. Sunucu guided decoding desteklemiyorsa tek satır:
`VLM_STRUCTURED_OUTPUT=json_object`.

## Geçiş sonrası kontrol listesi

- [ ] `contracts/test-cases/*.json` senaryolarını gerçek görsellerle çalıştırıp
      prompt dokümanındaki değerlendirme tablosunu doldurun (Kişi 3).
- [ ] Latency ölçün; 1024 px yeterli değilse `VLM_MAX_IMAGE_EDGE` ile oynayın.
- [ ] Geçersiz JSON oranını loglardan izleyin (`VLM çıktısı parse edilemedi` uyarısı).
- [ ] Fiyat aralıklarının 2 katı kuralına uyup uymadığını ölçün.
