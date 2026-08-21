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

### Konum ve mekân tanıma (Senaryo B'nin geleceği)

| Kaynak | Ne | Bize dokunduğu yer |
|---|---|---|
| [PIGEON: Predicting Image Geolocations (CVPR 2024)](https://openaccess.thecvf.com/content/CVPR2024/papers/Haas_PIGEON_Predicting_Image_Geolocations_CVPR_2024_paper.pdf) · [kod](https://github.com/LukasHaas/PIGEON) | Fotoğraftan konum tahmini; tahminlerinin %40'ından fazlası 25 km içinde | "Fotoğraftan semt tahmini"nin literatürdeki en bilinen hali — ama şehir içi *semt* hassasiyeti hâlâ zor, tabela/OCR daha güvenilir |
| [Google Places API `price_level`](https://developers.google.com/maps/documentation/places/ios-sdk/reference/swift/Enums/PriceLevel.html) | Her mekân için 0–4 fiyat segmenti + ad + konum | GPS + Places = mekân adı ve segmenti tahmin değil **veri** olur; kişi başı tutar için en sağlam yol |

**Senaryo B için önerilen mimari evrimi:** EXIF/GPS varsa → Places'tan mekân adayları +
`price_level` → model yalnızca doğrulama sorar. GPS yoksa bugünkü akış (tabela/dekor +
semt doğrulatma) devam eder.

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

### Araç fiyat tablosu — artık gerçek ilan verisinden (basitleştirildi)

İlk deneme: Kaggle'ın Ağustos 2020 seti (6 yıl eski, kullanıcı reddetti — haklı
olarak: enflasyon + yapısal değişiklikler oranları bile bozabilir). Sonra 2020
setinde "yaşa göre değer kaybı eğrisi + marka bazlı interpolasyon" mimarisi
kuruldu ve doğrulandı (marka sapması gerçek: Mercedes 9 yaşında %25'e düşerken
Toyota %58'de kalıyor) — ama kullanıcı daha güncel bir set bulununca bu
karmaşıklığın gereksiz olduğuna karar verdi ve haklıydı.

**Kullanılan:** [Kaggle: turkey-used-car-prices-april-2026](https://www.kaggle.com/datasets/oguzarar/turkey-used-car-prices-april-2026)
(~53.500 ilan, Kaggle API token ile indirildi). Sadece birkaç ay eski olduğu
için enflasyon düzeltmesi gerekmiyor — mutlak fiyatlar doğrudan kullanılıyor,
yaşa göre oran/interpolasyon mimarisi tamamen kaldırıldı.

**Yöntem** (`scripts/fiyat_tablosu_gercek_veriden_uret.py`): marka+model
başına "sıfır" = en yeni 2 model yılının 25-75. persentili, "2. el" = 3-8 yaş
arası ilanların 25-75. persentili. Yeterli örneklem (≥10) olmayan modeller
tabloya girmiyor — 18 model gerçek veriyle güncellendi (Renault Clio/Megane,
Toyota Corolla, Fiat Egea, VW Golf, Honda Civic, Ford Focus, Opel Corsa...).
Kapsam dışı kalan markalar (BMW, Mercedes gibi düşük hacimli ama yüksek
fiyatlı) koddaki elle yazılmış çekirdek tabloda kalmaya devam ediyor.

Ham CSV (`contracts/price-data/raw2026/`) commit edilmiyor — büyük ve lisansı
yeniden dağıtıma uygun değil; yalnızca türetilmiş `vehicle_prices.json` commit
ediliyor.

Ders: "daha doğru" mimari her zaman "daha iyi" değildir — veri kalitesi
(güncellik) yeterince iyiyse basit yaklaşım karmaşık olandan daha sağlam olur.

### Ürün fiyatı: emsal ilan adımı canlıya bağlandı (SerpAPI · Google Shopping)

**Tetikleyen kayıt:** `logs/limitini-sohbet-20260821-1021.json`. Gerçek ürün BOA
BA0354, **1.500 TL** (`test_data/ayakkabı/2.jpg`); asistan "600 – 1.200 TL" dedi.
İki ayrı hata üst üste binmişti:

1. **Fiyat modelin hafızasından geliyordu.** VLM'in `estimatedPriceMin/Max` alanı
   doğrudan kullanıcıya yazılıyordu. TL fiyatları enflasyonla eskidiği için hata
   her zaman AŞAĞI yönlü. Yukarıdaki LLP bulgusu (§ 1) tam olarak bunu ölçüyor:
   yalnızca görselden fiyatlama %14,3, emsal ilan eklenince %72.
2. **Güvenilmez aralık gösteriliyordu.** Model `brand: null`, `confidence: "low"`
   demişti; aralık yine de kesin bilgi gibi sunulup kullanıcıya onaylatılıyordu.
   Araç tarafında bu ayrım (`PriceBasis`) zaten vardı, üründe yoktu.

**Neden araçtaki "önceden çek, kaydet" yöntemi buraya uymuyor:** Türkiye'de
satılan araç modeli birkaç yüz, hepsi bir tabloya sığıyor. Perakende ürün evreni
sığmıyor — üstelik ürün fiyatları araç fiyatlarından daha hızlı değişiyor.

| Yol | Ölçeklenir mi | Not |
|---|---|---|
| **Google Shopping (metin sorgusu)** | ✅ | **Seçilen yol.** Fotoğraf gitmez, yalnızca "beyaz siyah kalın taban spor ayakkabı" gibi bir sorgu. Aralık = ilan fiyatlarının 25-75. persentili (araç tablosundaki ölçünün aynısı). |
| Google Lens (ters görsel arama) | ✅ | En isabetli: bu fotoğrafta muhtemelen boa.com.tr ilanını bulurdu. Ama görselin herkese açık bir URL'de barındırılmasını şart koşuyor — banka fotoğrafı için kabul edilebilir değil (bkz. § veri ikametgâhı tablosu). **Reddedildi.** |
| Statik marka × segment tablosu | Kısmen | Yedek olarak duruyor: anahtar yok/kota doldu/arama başarısız durumunda devreye girer. Gerçek veri değil. |
| Bankanın kendi ürün/POS verisi | ✅ | Gerçek üründeki doğru cevap; prototipte erişim yok. |

**Bilinçli istisna:** `price_service.py` "çalışma anında hiçbir web/LLM çağrısı
yapılmaz" diyor ve restoranda Places API bu gerekçeyle reddedilmişti. Ürün
akışında bu kural bilerek deliniyor; gerekçesi yukarıdaki ölçek farkı. Çağrı
önbellekli (aynı sorgu iki kez aranmaz), zaman aşımlı ve **düşerse akışı
durdurmaz** — statik tabloya inilir, orada da dayanak zayıfsa fiyat sorulur.

**Sonuç (aynı fotoğraf, arama kapalıyken bile):** artık tutar yazılmıyor, marka
soruluyor; kullanıcı "BOA" deyince aralık 900 – 2.500 TL oluyor ve gerçek fiyat
1.500 TL'yi kapsıyor. Arama açıkken aralık doğrudan satıştaki ilanlardan geliyor.

### Restoran fiyatı: neden araçtaki çözüm buraya uymuyor

Araçta "önceden çek, kaydet" işe yaradı çünkü Türkiye'de satılan **model**
sayısı sınırlı (birkaç yüz) — hepsi bir tabloya sığıyor. Restoranda ölçek
tamamen farklı: yüz binlerce işletme. "Hepsinin fiyatını kaydet" mümkün değil.

Araştırılan yollar ve değerlendirme:

| Yol | Ölçeklenir mi | Not |
|---|---|---|
| **Bankanın kart/POS verisi** | ✅ | **Gerçek üründeki doğru cevap.** Banka zaten "bu işyerinde ortalama ne harcanıyor"u biliyor (MCC + işyeri kodu). Prototipte erişimimiz yok; sunumda "gerçek üründe bu veri zaten var" denmeli. Literatürde de bu yön çalışılıyor: [TransactionGPT](https://arxiv.org/pdf/2511.08939) işlem verisinden gelecek harcama yeri tahminini %69 (top-10) doğrulukla yapıyor. |
| **Google Places `price_level`** | Kısmen | Mekân başına sorgu; segment (0-4) verir, TL vermez. Önceden toptan kaydedilemez (milyonlarca mekân), çalışma anında ücretli çağrı gerekir. |
| **Popüler zincirler için mini tablo** | Kısmen | Huqqa, Starbucks gibi 50-100 zinciri araçtaki script mantığıyla bir kez tarayıp kaydetmek. Küçük/bilinmeyen işletme yine mock'a düşer. |
| **Menü fotoğrafından okuma** | ✅ | **En ölçeklenebilir**, çünkü kaynak kullanıcının kendi fotoğrafı — dış veri gerekmez. VLM zaten yapıyor ("menüde ana yemek 400-600 TL" ipucu). Geliştirilmeye en açık yön. |

Karar: şu an mock semt×segment tablosu kalıyor (brief prototip için bunu kabul
ediyor), sunumda "gerçek üründe kaynak POS verisidir" net söylenecek. Geliştirme
yapılacaksa öncelik menüden fiyat okumada.

### İhtiyaç kredisi basamağı — canlıda yakalanan gerçek eksik (kapsam içi)

Kullanıcı sorusu üzerine test ederken bulundu: 180.000 TL gelirli bir kullanıcıya
600.000 TL'lik bir alışveriş için "alamazsın" deniyordu — oysa bütçesi ihtiyaç
kredisini rahatça kaldırıyordu. Brief zaten finansman merdivenini "hazır limit,
limit artırımı, **ihtiyaç/taşıt kredisi**" olarak sayıyor; taşıt kredisi zaten
vardı, ihtiyaç kredisi eksikti. Ürün merdiveni artık: hazır limit → limit
artırımı → ihtiyaç kredisi → (hiçbiri yetmezse) dürüst ret + birikim planı.

Önemli sınır: **restoran/kahve faturasında ihtiyaç kredisi teklif edilmez** —
günlük harcamayı borçlandırmak sorumlu bankacılık ilkesine aykırı olurdu. Sadece
ürün (yüksek tutarlı eşya) akışında var. Bu, kod incelemesi + test yeniden
yazımıyla ortaya çıktı; demo senaryosu 40.000 TL → 100.000 TL'ye taşındı çünkü
40.000 TL artık her üç personada da bir şekilde karşılanabiliyor.

### Yapı Kredi kamuya açık verileri

- [Taşıt kredisi sayfası](https://www.yapikredi.com.tr/bireysel-bankacilik/krediler/tasit-kredisi/) ve [kredi hesaplama aracı](https://www.yapikredi.com.tr/bireysel-bankacilik/hesaplama-araclari/kredi-hesaplama) — Ocak 2026 bandı **aylık %1,89–2,49**, 48 aya varan vade. Config varsayılanımız bu bandın üst ucuna çekildi (0.0249).
- Oranlar sık değişir: canlı çekmek yerine config'te tutup kaynağı not etmek prototip için doğru; gerçek üründe bankanın fiyatlama servisi bağlanır.

## 3. Yapılacaklar sırası (fikir havuzu)

Sıra kullanıcı kararıyla. ✅ = bitti.

1. ✅ Persona seçici — "aynı 40.000 TL: dar=ret, orta=limit artışı, geniş=hazır limit"
2. ✅ Fotoğraftan otomatik senaryo tespiti (scene_triage_v1)
3. ✅ UX-1: Fiyat aralığı çubuğu
4. ✅ UX-2: Eşik göstergeleri (taksit/gelir, DTI)
5. ✅ UX-4: Vade eğrisi — taksit ↓ / toplam faiz ↑, seçili vade işaretli, "X ay seçseydin faiz Y daha az" notu
6. ✅ Emsal adım 1 — önceden üretilmiş tablo mimarisi (13 → 33 model, çalışma anında dış çağrı yok)
7. ✅ UX-5: Limit halkası — başlıkta kullanılabilir/toplam oranı
8. ✅ Konum yardımı (Senaryo B) — "Konumumu kullan" butonu → OSM/Nominatim ters
   geokodlama → semt otomatik dolar. Ücretsiz; Google Places `price_level`
   opsiyonel ikinci adım. Semt çıkmazsa uydurulmaz.
9. **Emsal adım 2: gerçek ilan verisi** — melez plan:
   Kaggle seti = ŞEKİL (alt model/yıl/km kırılımı, göreli fiyatlar) +
   güncel çapa = SEVİYE (üretici listeleri / tek seferlik grounded script ile kalibrasyon).
   Kartta 2-3 gerçek emsal gösterimi. Scraping'i kendimiz YAPMAYIZ (ToS);
   Kaggle zaten toplanmış: [arabam.com seti](https://www.kaggle.com/datasets/mehmettanriverdi/used-car-prices-dataset-turkey-arabam-com),
   [Ağustos 2025 seti](https://www.kaggle.com/datasets/oguzarar/turkey-used-car-prices-august-2025)
10. ✅ **Kart avantajları metinleri** — brief Senaryo B/3. `conversation.card_perk_line()`
    venueType'a göre kısa World kartı metni üretir; sadece hazır limit/taksit teklifi
    varken gösterilir (`build_decision_message`'a eklendi), ret durumunda borçlanmaya
    yönlendirme olmasın diye ASLA eklenmez. 2 yeni test (`test_restaurant_endpoint.py`).
11. **Sohbeti gerçek LLM'e taşıma** — niyet + yanıt metinleri
12. **Redis** — kod hazır, Vercel'e REDIS_URL. ÖNCELİK ARTTI: serverless'ta
    oturum kaybı canlıda görülmeye başladı.
13. **Değerlendirme koşusu** — 22 senaryo × gerçek foto → test raporu
14. **UX-3: Gizli demo ayar paneli** — SONA ALINDI (kullanıcı kararı); yapılırsa
    `?demo=1` arkasında, "üründe olmayacak" etiketiyle
15. **Gemini grounding** — bilinçli kapalı

### Fiyat aralığı çok geniş / çok yüksek sorunu — ÇÖZÜLDÜ

Canlıda yakalandı: **Tofaş Murat 131** → 120.000-450.000 TL bekleniyordu, milyonlar
gösteriliyordu.

İlk teşhisim yanlıştı ("veri sette yok, çarpan ekleyelim"). Ham CSV'yi açıp
baktığımda Tofaş **687 ilanla sette mevcuttu** (Doğan 411, Şahin 239, Kartal 37).
Veriyi atan bizim script'imizdi. İki ayrı hata:

1. **Yıl alt sınırı 2000** — Tofaş üretimi 1980-2003 arası; ilanların çoğu eleniyordu.
2. **"Sıfır havuzu" zorunluluğu** — script bir modeli tabloya almak için hem sıfır
   hem 2. el havuzunda ≥10 örneklem arıyordu. Ama kaynak zaten bir **ikinci el ilan
   seti**; sıfır fiyatı beklemek kavramsal olarak yanlış. Bu tek şart 2.718 ilanlı
   Opel Astra dahil **36 modeli** çöpe atıyordu.

Düzeltme: yıl alt sınırı kaldırıldı, havuzlar birbirinden bağımsız değerlendiriliyor,
üretimi durmuş modelde `newMin/newMax` **null** kalıyor (sıfır fiyatı diye bir şey yok).

**Sonuç: gerçek veriden gelen model sayısı 18 → 180.** 2. el aralık genişliği
medyanı **1.31x** (p25-p75 zaten dar bir bant üretiyor; "en düşük-en yüksek" değil).

Ayrıca **marka düzeyi yedek aralık** eklendi (`brands` alanı, 40 marka): model
tabloda bulunamazsa artık kategori × elle ayarlanmış çarpan yerine **markanın kendi
ilan dağılımı** kullanılıyor. VLM "Murat 131" der, set "Doğan/Şahin/Kartal" tutar —
marka yedeği ikisini de kurtarıyor (Tofaş: 140.000-225.000 TL).

Marka çarpanları sadece sette hiç olmayan markalar için güvenlik ağı olarak kaldı.

> **Script sırası önemli:** `fiyat_tablosu_uret.py` (Gemini, taban) önce,
> `fiyat_tablosu_gercek_veriden_uret.py` (gerçek veri, üst katman) sonra.
> İkisi de artık birbirinin katmanını koruyor — eskiden hangisi son çalışırsa
> diğerini komple siliyordu ve bu bir kez canlıda ısırdı.

### Scraping neden gerekmiyor (ve neden yapmıyoruz)

Ham veri ihtiyacı bu düzeltmeyle büyük ölçüde kapandı: 53.514 ilanın 180 model +
40 marka karşılığı zaten elimizde. Scraping'i ayrıca **yapmıyoruz**: arabam.com ve
sahibinden.com kullanım şartları otomatik veri çekmeyi yasaklıyor, ölçekli scraping
IP engeli/hukuki risk demek. Kaggle setleri zaten toplanmış ve yeniden dağıtılabilir
durumda. Eksik kalan tek şey **sıfır (0 km) fiyatları** — ikinci el setinden çıkmaz;
onun doğru kaynağı üretici/distribütör fiyat listeleri (tek seferlik, grounded
script) ya da gerçek üründe bankanın eksper/fiyat servisi.

Küçük düzeltme adayı: marka sorusuna "Togg T10X" gibi iki kelimeli yanıt gelince
tamamı marka sanılıyor; "marka model" ayrıştırması eklenebilir.

### UX-3 notu: config'i arayüze taşıma
Taşınacaklar: `LOAN_MONTHLY_RATE`, `DTI_LIMIT`, `INSTALLMENT_TO_INCOME_LIMIT`,
vade seçenekleri — hepsi zaten istek başına parametreleşebilir durumda.
Taşınmayacaklar: VLM sağlayıcısı/anahtarlar (güvenlik), upload sınırı (operasyonel).
Sunum değeri: "eşik %30 yerine %25 olsaydı bu teklif reddedilirdi"yi canlı gösterme.

### Emsal-lite planı (LLP'nin yapılabilir hali)
Paper'ın tamamı (SigLIP embedding + GSID + GRPO eğitimi) staj kapsamı dışı; ama
fikrin %80'i eğitimsiz alınır:
1. Küçük bir ilan CSV'si (araç: model/yıl/km/fiyat — 200-500 satır yeter)
2. Model analizinden gelen (marka, model, kategori) ile filtrele
3. Eşleşenlerin 25.–75. persentili = aralık; en yakın 3 ilan "emsal" olarak karta
4. Embedding araması ancak veri büyürse gerekir
Mock tablodan farkı: aralık *veriden* gelir ve emsaller gösterilebilir olur.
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

## 5. On-prem zorunlu mu? (dağıtım seçenekleri araştırması)

Kısa yanıt: **Türkiye'de banka müşteri verisi için fiilen evet.** BDDK mevzuatında
müşteri sırrı içeren birincil/ikincil sistemlerin genel bulutta barındırılması
fiilen yasak; bulut ancak müşteri verisi içermeyen test/geliştirme ve genel
sistemlerde kullanılabilir ([ProCompliance](https://www.procompliance.net/bulut-bilisimin-bankacilik-uygulamalarinda-kullanimi/),
[Siber Bülten BDDK analizi](https://siberbulten.com/makale-analiz/bddknin-siber-guvenlik-ve-yeni-teknolojilere-karsi-yeni-durusu/)).
KVKK da yurt dışına veri aktarımına ek izin süreçleri getiriyor
([local LLM ve KVKK](https://www.iletimerkezi.com/blog/kvkk-uyumu-icin-local-llm-kullanimi)).

Seçenek yelpazesi (uyum sırasıyla):
| Seçenek | Veri nerede | Banka için durum |
|---|---|---|
| On-prem vLLM (Qwen-VL, GPT-OSS) | Banka içinde | ✅ Hedef mimari — mevzuata tam uyum |
| Türkiye'de barındırılan özel bulut/GPU | Yurt içi | Sözleşme+denetimle mümkün olabilir |
| [Azure OpenAI](https://learn.microsoft.com/en-us/answers/questions/5550872/inquiry-on-data-residency-compliance-and-security) / [Vertex AI](https://www.premai.io/blog/ai-data-residency-requirements-by-region-the-complete-enterprise-compliance-guide/) bölgesel uç | Seçili bölge (AB vb.) | Eğitimde kullanılmama + bölge garantisi var; ama TR bankacılıkta müşteri verisi için yine sorunlu |
| Doğrudan Gemini/OpenAI API | Küresel | ❌ Müşteri verisiyle olmaz — bizde sadece demo fotoğrafı |

Sonuç: Gemini bizde *kontratı gerçek modelle sınamak* için doğru araçtı; üretim yolu
on-prem vLLM. Sunumda bu tabloyu göstermek "neden on-prem" sorusunun cevabı olur.
