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
  Eşikler backend ile birebir aynı (%30 taksit/gelir, %50 DTI, nefes payı > 0).
- `src/api/demoChat.ts` — sohbet durum makinesi, `routers/chat.py`nin tarayıcı hali.

Backend'deki kurallar değişirse bu iki dosya da güncellenmeli — kasıtlı bir kopya,
tek kaynak değil.
