import { describe, expect, it } from "vitest";
import { ENTRIES, lookup, render } from "./knowledge";
import { DEMO_PROFILES } from "./demoEngine";

/**
 * Bu testler `backend/tests/test_knowledge_service.py` ile aynı değişmezleri
 * kontrol eder. İki eşleştirici (Python ve TypeScript) aynı sözleşmeyi okuyor;
 * biri diğerinden sessizce ayrılırsa mock mod ile sunucu farklı cevap verir.
 */

describe("bilgi tabanı", () => {
  it("her kayıt kendi sorusuyla bulunabiliyor", () => {
    for (const entry of ENTRIES) {
      expect(lookup(entry.soru)?.id, `'${entry.id}' kendi sorusuyla bulunamıyor`).toBeTruthy();
    }
  });

  it("hiçbir cevapta doldurulmamış yer tutucu kalmıyor", () => {
    const profil = DEMO_PROFILES.find((p) => p.profileId === "genis")!;
    for (const entry of ENTRIES) {
      expect(render(entry, profil), `'${entry.id}'`).not.toContain("{");
    }
  });

  it("daha özgül kök kazanır", () => {
    expect(lookup("hazır limit nedir")?.id).toBe("hazir_limit_nedir");
    expect(lookup("hazır limitle ön onaylı limit farkı nedir")?.id).toBe(
      "hazir_limit_vs_on_onayli",
    );
  });

  it("kullanıcı araya kendi rakamlarını sıkıştırınca da eşleşir", () => {
    expect(lookup("O kalan 50000i nasıl kullanabiliyorum 300000deki")?.id).toBe(
      "toplam_vs_kullanilabilir_limit",
    );
  });

  it("alakasız metnin cevabı yok", () => {
    expect(lookup("bugün hava nasıl")).toBeNull();
    expect(lookup("")).toBeNull();
  });
});
