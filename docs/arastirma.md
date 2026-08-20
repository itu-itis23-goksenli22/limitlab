# İlgili Çalışmalar ve Fikir Havuzu

Kapanış sunumunun "related work" bölümü ve proje yol haritası için. Yaşayan doküman —
yeni bulduklarınızı ekleyin.

## 1. Akademik çalışmalar

### LLP: LLM-based Product Pricing in E-commerce — en yakın iş
**https://arxiv.org/html/2510.09347v1**

C2C platformlarda (eBay, Xianyu) ikinci el ürün fiyatlama. Bizim problemimizle birebir
örtüşen tarafı: deneyimsiz kullanıcının elindeki şeyin fiyatını bilmemesi.

- **Yöntem:** iki aşama — (1) ürünün metin+görsel temsilinden en benzer 50 ilanı bul,
  (2) Qwen tabanlı LLM bu emsallerle fiyat + gerekçe üretsin (SFT + GRPO ile eğitilmiş).
- **Bizi doğrulayan bulgu:** yalnızca görsel özellik kullanan model, kabul oranının
  (%20 hata payıyla doğru fiyat) sadece **%14,3**'üne ulaşıyor; multimodal + emsal
  ilanlarla %72'ye çıkıyor. Yani **fotoğraf tek başına fiyat için yetmiyor** —
  bizim "aralık + kullanıcı doğrulaması" kuralımızın ampirik gerekçesi.
- **Projeye taşınabilecek fikir:** "benzer ürün emsalleri" adımı. Bizim mock fiyat
  tablomuzun gerçek karşılığı, ilan/emsal veritabanından benzerlik araması olurdu.

### Diğer paper'lar
| Çalışma | Ne anlatıyor | Bize dokunduğu yer |
|---|---|---|
| [Mercari — VLM ile görsel öneri](https://arxiv.org/abs/2510.13359) | 1M ürün görsel-başlık çiftiyle SigLIP ince ayarı | Ürün tanımanın üretim ölçeği |
| [Market ürünü tanımada açık kaynak VLM'ler](https://arxiv.org/pdf/2605.18029) | Açık VLM'lerin ürün tanıma karşılaştırması | On-prem Qwen-VL'ye geçince model seçimi |
| [VLM halüsinasyon azaltma çerçevesi](https://arxiv.org/pdf/2409.16494) | Halüsinasyon türleri ve azaltma stratejileri | "Emin değilse sor" kuralımızın literatür bağlamı |
| [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs) | Şema kısıtlı üretim geçersiz enum/alan uydurmayı engeller | `responseSchema`/`guided_json` tercihimizin gerekçesi |

## 2. GitHub projeleri

| Repo | Ne | Bize dokunduğu yer |
|---|---|---|
| [Finance-LLMs](https://github.com/kennethleungty/Finance-LLMs) | Finansta gerçek LLM uygulamaları derlemesi | Sunumda "sektörde durum" kaynağı |
| [llm-chatbot](https://github.com/frogcoder/llm-chatbot) | RAG'li banka chatbot konsepti | Ürün bilgisi RAG'i fikri |
| [distil-voice-assistant-banking](https://github.com/distil-labs/distil-voice-assistant-banking) | Küçük Qwen ince ayarıyla yerel bankacılık asistanı | On-prem küçük model yaklaşımı |
| [bolna](https://github.com/bolna-ai/bolna) | Sesli sohbet ajanı çatısı | Sese genişleme olursa |

**Konumlandırma:** fotoğraftan fiyat tahmini araştırılmış (LLP), bankacılık chatbot'u
araştırılmış (yukarıdakiler). İkisini **alabilirlik kararı + sorumlu bankacılık tonuyla**
birleştiren açık bir proje bulamadık — sunumdaki farklılaşma cümlesi bu.

## 3. Projeye eklenebilecekler

Öncelik sırası önerisi: ①–③ demo etkisi yüksek ve ucuz; ④–⑥ mimariyi güçlendirir; ⑦+ vitrin.

1. **Kullanıcı profili seçici** — demo başında 3 persona (dar/orta/yüksek bütçe).
   Karar motorunun üç farklı sonucunu (uygun / limit artışı / dürüst ret) tek demoda
   göstermeyi kolaylaştırır. Gerçek üründe profil çekirdek bankacılıktan gelir,
   seçilmez — sunumda bu ayrım söylenmeli.
2. ~~Fotoğraftan otomatik senaryo tespiti~~ ✅ eklendi (scene_classification_v1).
3. **"Kart avantajları" metinleri** — brief Senaryo B/3'te sayıyor, bizde yok.
   `conversation.py`'ye teklif metni eklemek yarım saatlik iş.
4. **Sohbet katmanını gerçek LLM'e taşımak** — niyet tespiti ve yanıt metinleri
   kural tabanlı; GPT-OSS 120B (veya geçici Gemini) slotu hazır.
5. **Emsal tabanlı fiyat** (LLP fikri) — mock tablo yerine ilan verisinden benzerlik.
6. **Redis oturumları** — kod hazır, Vercel'e REDIS_URL eklenecek (Upstash ücretsiz).
7. **Değerlendirme koşusu** — contracts/test-cases'i gerçek fotoğraflarla Gemini'ye
   karşı koşup prompt dokümanlarındaki ölçüt tablolarını doldurmak (test raporu olur).
8. **Konum sinyali** (Senaryo B) — EXIF/GPS varsa semt sorusunu atlama.

## 4. Sunuma eklenebilecekler

- **"Öğrenilenler" hikâyeleri (yaşandı, kanıtlı):** prompt'un kod bloğu işaretiyle
  ortadan kesilmesi · 512 token sınırının kesilen JSON'u "model anlamadı"ya
  çevirmesi ve fallback'in gerçek hatayı gizlemesi · `echo`'nun eklediği satır
  sonunun iki ayrı yerde patlaması · mock'un dosya adıyla deterministik olmasının
  4 kişiyi paralel çalıştırması.
- **Canlı demo anları:** Huqqa fotoğrafı (mesajsız → kendisi anlıyor → semt
  düzeltmesi fiyatı değiştiriyor) · 350k saat (dürüst ret + birikim planı) ·
  boş görselde marka/fiyat uydurmama.
- **Rakamlar:** 3 senaryo uçtan uca, 233 test, 3 model sağlayıcısı tek kontratta,
  canlı URL.
- **Related work:** yukarıdaki tablo + farklılaşma cümlesi.
