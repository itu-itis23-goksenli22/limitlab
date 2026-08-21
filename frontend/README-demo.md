# Paylaşılabilir demo derlemesi

Backend olmadan çalışan, tek dosyalık bir derleme üretir. Sunum ve paylaşım için;
gerçek model çağrısı yoktur, analizler `contracts/test-cases/*.json` senaryolarının
kopyasıdır.

```bash
cd frontend && VITE_USE_MOCK=true npm run build
```

Ardından `dist/` içindeki JS ve CSS tek bir HTML'e gömülür (bkz. sohbet geçmişindeki
paketleme adımı). Demo motoru:

- `src/api/demoEngine.ts` — karar motoru ve niyet tespitinin TypeScript karşılığı.
- `src/api/demoChat.ts` — sohbet durum makinesi, `routers/chat.py`nin tarayıcı hali.
- `src/api/demoTrace.ts` — tur izleyici, `services/trace.py`nin tarayıcı hali.
  Mock modda model çağrısı olmadığı için kayıtlar "çağrı yapılmadı" olarak
  işaretlenir; sistem prompt'ları `contracts/prompts/*.md` dosyalarından okunur,
  uydurulmaz.

Eşikler ve demo profili artık kopyalanmıyor: her ikisi de
[`contracts/decision-rules.json`](../contracts/decision-rules.json) dosyasından okunur,
backend de aynı dosyayı kullanır. Eşik değişince demo kendiliğinden aynı sonucu verir.

Kopya olan tek şey **formüller ve metinler** (anüite, gerekçe cümleleri). Karar
mantığında yapısal bir değişiklik olursa bu iki dosya da güncellenmeli.
