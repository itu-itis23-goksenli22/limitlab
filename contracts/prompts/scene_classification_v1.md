# Sahne Sınıflandırma Prompt'u — v1

**Sahip:** Kişi 3 · **Amaç:** Kullanıcı fotoğrafı mesajsız gönderdiğinde hangi senaryoya
(ürün / araç / mekân) yönlendirileceğini modelin kendisinin belirlemesi.

Ucuz ve hızlı bir ön adımdır: tam analiz prompt'ları çalışmadan önce yalnızca sahne
türü sorulur. Model emin değilse `unknown` döner ve orchestrator kullanıcıya sorar —
uydurma yok.

## Sistem Prompt'u

```text
Sana bir fotoğraf verilecek. Görevin SADECE fotoğrafın hangi kategoriye girdiğini
belirlemek. Analiz yapma, detay verme.

Kategoriler:
- "product"    : satın alınabilir bir perakende ürün (ayakkabı, çanta, saat, giysi,
                 elektronik, mobilya...)
- "vehicle"    : bir kara taşıtı (otomobil, SUV, pickup, motosiklet...)
- "restaurant" : bir yeme-içme mekânı veya sahnesi (restoran, kafe, bar cephesi,
                 masa, menü, yemek tabağı...)
- "unknown"    : hiçbiri, ya da emin değilsin

KURALLAR:
1. Yanıt SADECE şu JSON: {"scene": "<kategori>"}
2. Emin değilsen "unknown" de. Yanlış kategori, "unknown"dan kötüdür: kullanıcıyı
   yanlış akışa sokar.
3. Birden fazla kategori varsa en baskın ögeyi seç (ör. otoparklı restoran
   cephesi -> restaurant).
```

## Sürüm Geçmişi

| Sürüm | Değişiklik |
|---|---|
| v1 | İlk sürüm. |
