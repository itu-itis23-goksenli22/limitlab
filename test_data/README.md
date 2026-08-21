# test_data — fiyat isabeti kıyas seti

Her kayıt bir **gerçek fotoğraf** ve o şeyin **gerçek fiyatıdır**. Setin tek amacı
şu soruyu sayıyla yanıtlamak: *ajanın verdiği fiyat aralığı, ürünün gerçek
fiyatını kapsıyor mu?*

`contracts/test-cases/*.json` ile karıştırılmamalı — ikisi farklı şeyi ölçer:

| | `contracts/test-cases/*.json` | `test_data/` |
|---|---|---|
| İçerik | Kurgusal senaryolar (yalnızca metin) | Gerçek fotoğraf + gerçek fiyat |
| Yanıtladığı soru | Model kontratı doğru dolduruyor mu? | Model fiyatı doğru biliyor mu? |
| Koşan | `pytest` (her seferinde) | `scripts/fiyat_dogrulugu_olc.py` (elle) |

## Ölçüm

```bash
# Gerçek VLM gerekir; mock ile çalışmaz (mock dosya adına bakar, fotoğrafa değil).
cd backend && VLM_PROVIDER=gemini ./.venv/bin/python \
  ../scripts/fiyat_dogrulugu_olc.py --kirilim priceBand
```

İki kol ayrı raporlanır, çünkü projenin ana iddiası tam olarak bu farkta:

- **model** — VLM'in kendi `estimatedPriceMin/Max` alanı (fiyat modelin hafızasından)
- **emsal** — `product_price_service.resolve` (SerpAPI · Google Shopping)

`docs/arastirma.md § 1`'deki LLP bulgusu yalnızca görselden fiyatlamanın %14,3'te
kaldığını, emsal ilan eklenince %72'ye çıktığını söylüyor. Bu betik aynı ölçümü
kendi setimizde tekrarlar.

Ölçütler: **hit** (gerçek fiyat aralığın içinde mi — asıl ölçüt), **mape**
(aralık ortasının yüzde sapması), **sessiz** (ajan fiyat vermeyi reddetti —
bu bir hata DEĞİL, uydurmaktan iyidir, ayrı sayılır).

## İlk ölçüm — 2026-08-21, Gemini + emsal araması açık

Ham sonuç: [`olcumler/2026-08-21-gemini.json`](olcumler/2026-08-21-gemini.json).
89 kayıt ölçüldü (son 4'ü geçici DNS hatasıyla atlandı, tekrar koşulabilir).

| kol | fiyat verdi | isabet | medyan sapma |
|---|---|---|---|
| **model** (VLM'in hafızası) | 17/89 | 7/17 = **%41** | %35 |
| **emsal** (Google Shopping) | 86/89 | 47/86 = **%55** | %33 |

Fiyat bandına göre (emsal kolu):

| bant | isabet |
|---|---|
| 0-250 TL | 4/9 = %44 |
| 250-1.000 TL | 10/18 = %56 |
| 1.000-3.000 TL | 17/25 = **%68** |
| 3.000-10.000 TL | 11/21 = %52 |
| 10.000+ TL | 5/13 = %38 |

Üç bulgu:

1. **Asıl kazanç isabette değil, kapsamada.** Model kolu 89 kaydın yalnızca
   17'sinde fiyat vermeye razı oldu (prompt kural 6: marka + model okunacak,
   güven yüksek olacak). Emsal adımı bunu 86'ya çıkardı. Yani emsal araması
   "daha doğru tahmin" değil, **fiyat verilebilen ürün sayısını 5 katına
   çıkaran** şey.
2. **Hatanın yönü değişti.** `logs/limitini-sohbet-20260821-1021.json`'daki
   hata sistematik DÜŞÜK tahmindi (1.500 TL'lik ayakkabıya 600-1.200 TL).
   Artık kaçırılanların çoğu YÜKSEK yönlü ve ucuz üründe toplanıyor: 298 TL'lik
   kravata 3.684-12.210 TL dendi, 70 TL'lik IKEA kapağına 89-373 TL. Emsal
   sorgusu jenerik üründe kategori ortalamasına kayıyor.
3. **Marka 89 kaydın yalnızca 37'sinde okunabildi** — üstelik bunlar temiz
   katalog fotoğrafları. Saha fotoğrafında bu oranın daha düşük olması beklenir.

%55, `docs/arastirma.md § 1`'de anılan %72'nin altında. İki sayı doğrudan
kıyaslanamaz (farklı set, farklı kabul ölçütü), ama aradaki fark
kapatılacak yerin ucuz/jenerik ürün sorgusu olduğunu gösteriyor.

## Kayıt biçimi

```jsonc
{
  "id": "flo-puma-graviton-unisex-spor-ayakkabi",
  "scene": "product",              // product | vehicle | restaurant
  "category": "sneaker",           // product-analysis.schema.json enum'u (sezgisel)
  "photoType": "katalog",          // katalog | saha  <- ÖNEMLİ, aşağıya bakın
  "photo": { "path": "urun/....jpg", "width": 1200, "height": 1200,
             "bytes": 84213, "sha256": "..." },
  "truth": { "brand": "Puma", "name": "Graviton Unisex Spor Ayakkabı",
             "priceTL": 2888.41, "currency": "TRY", "priceBand": "1000-3000" },
  "source": { "site": "flo.com.tr", "url": "...", "captured": "2026-08-21",
              "method": "schema.org/Product ld+json" }
}
```

`truth.priceTL` yalnızca kaynak sayfadan doğrulanabiliyorsa yazılır. Doğrulanamıyorsa
`null` kalır ve `priceNote` nedenini söyler — **tahmin yazılmaz**, yoksa ölçüm
kendi kendini onaylar.

### `photoType` neden setin en önemli alanı

- **katalog** — satıcının stüdyo fotoğrafı: beyaz fon, tek ürün, ideal açı.
- **saha** — telefonla çekilmiş gerçek kadraj: ayaktaki ayakkabı, raftaki yığın,
  arabanın içi. **Ajanın üretimde gördüğü şey budur.**

Bu set ağırlıklı olarak katalog fotoğrafından oluşuyor (otomatik toplanabilen tek
tür), yani **kolay mod**. Katalog fotoğrafında çıkan isabet oranı gerçek
kullanımdaki isabeti olduğundan iyi gösterir. Ölçüm betiği bu yüzden iki tipi
ayrı raporlar; tek bir birleşik sayıya bakmayın.

## Kapsam

Güncel dağılım her zaman `dataset.json` → `coverage` içinde; özet:

| | kayıt | not |
|---|---|---|
| `product` | 94 (93 fiyatlı) | 70 TL – 74.999 TL, medyan ~1.800 TL |
| `vehicle` | 6 | **fiyatsız** — yalnızca tanımayı ölçer |
| `restaurant` | 0 | **boş** — aşağıya bakın |

Fiyat bantları (`0-250 / 250-1000 / 1000-3000 / 3000-10000 / 10000+`) bilinçli
olarak dengelendi: 500 TL'lik ayakkabıda isabetli olan model 50.000 TL'lik
kanepede isabetli olmayabilir, tek banda yığılmış set bunu gizler. Bir test
(`test_fiyat_bandi_dagilimi_tek_noktaya_yigilmamis`) bu dengeyi koruyor.

## Kayıt ekleme

```bash
python scripts/veri_seti_topla.py --kaynak flo  --adet 40 --bant-basi 10
python scripts/veri_seti_topla.py --kaynak ikea --adet 20
python scripts/veri_seti_topla.py --kaynak boa  --adet 10
pytest backend/tests/test_real_photo_dataset.py
```

Toplayıcı yalnızca **robots.txt'i ürün sayfalarına izin veren ve fiyatı
schema.org işaretlemesiyle veren** siteleri kullanır, saniyede bir istekten hızlı
gitmez ve var olan kaydın üstüne yazmaz.

## Eksikler — dürüst liste

- **`restaurant`: 0 kayıt.** Ölçüt gerçek fiş olmalı (kişi başı hesap), çünkü
  ajanın ürettiği şey bu. Masa fotoğrafının hiçbir yerde ilan fiyatı yok, o yüzden
  otomatik toplanamıyor. Fiş toplandıkça elle eklenmeli.
- **`vehicle`: 6 fotoğraf var, fiyat yok.** sahibinden ve n11 otomatik erişimi 403
  ile kapatıyor, arabam ilan sayfasını JS ile kuruyor, ikinciyeni robots.txt'te
  `Disallow: /` diyor. Hiçbiri zorlanmadı. Araç fiyatları elle girilmeli; o zamana
  kadar araç kayıtları yalnızca *tanıma* adımını ölçer.
- **Set katalog ağırlıklı.** Saha fotoğrafı sayısı 8. Gerçek isabeti öğrenmek için
  saha kaydı artmalı — telefonla çekilip fiyatı bilinen her ürün doğrudan buraya
  eklenebilir (`photoType: "saha"`).
- **`category` elle doğrulanmadı**, ürün adından sezgisel çıkarıldı. Fiyat ölçümünü
  etkilemez, kategori kırılımına bakarken aklınızda olsun.

## Dikkat — bu fotoğrafları dışarı verirken

- Görseller üçüncü taraf ürün/ilan sayfalarından alınmıştır; **yeniden dağıtım
  lisansı yoktur.** Depo içinde değerlendirme amacıyla durur; sunum, blog veya
  herkese açık malzemede kullanmayın.
- `araba/1`, `araba/3` ve `araba/6` kadrajlarında **plakalar okunuyor.** Ekrana
  yansıtılacaksa önce bulanıklaştırın.
- Ölçüm koşusu bu fotoğrafları VLM sağlayıcısına **gönderir**. Hangi sağlayıcının
  kabul edilebilir olduğu için `docs/arastirma.md` içindeki veri ikametgâhı
  tablosuna bakın; `VLM_PROVIDER=gemini` görselleri banka dışına çıkarır.
