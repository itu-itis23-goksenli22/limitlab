import { describe, expect, it } from "vitest";
import rules from "@contracts/decision-rules.json";
import { DEMO_PROFILE, detectIntent, evaluateAffordability, normalize } from "./demoEngine";

/**
 * Demo motoru sunum derlemesinin çalıştırdığı kod. Backend'le aynı kuralları
 * uyguladığını burada doğruluyoruz — eşikler ortak dosyadan gelse de formüller
 * ve niyet tablosu iki tarafta ayrı yazılmış durumda.
 */

describe("niyet tespiti", () => {
  it.each([
    // "oto" kökü "fotoğraf"ın içinde geçiyordu; ürün fotoğrafı araç sanılıyordu.
    ["fotoğrafı yükledim, bu ayakkabıyı alabilir miyim", "product"],
    ["fotoğraf yükledim", null],
    ["otomatik olarak yapılır mı", null],
    // "masa" kökü "masaüstü"nün, "bot" kökü "robot"un içinde geçiyordu.
    ["masaüstü bilgisayar almak istiyorum", "product"],
    ["bu robot süpürgeyi alabilir miyim", null],
    ["bardak almak istiyorum", null],
    // Kelime olarak geçtiğinde eşleşmeye devam etmeli.
    ["sifir km oto", "vehicle"],
    ["kadıköy'de bar", "restaurant"],
    ["bu arabayı almayı düşünüyorum", "vehicle"],
    ["limitim ne kadar", "limit_question"],
    ["merhaba", "greeting"],
    ["bugün hava çok güzel", null],
  ])("%s -> %s", (metin, beklenen) => {
    expect(detectIntent(metin as string)).toBe(beklenen);
  });

  it.each([
    // Regresyon: "ürün" kelimesi bir şikâyetin içinde geçtiği için asistan
    // ürün fotoğrafı istiyordu.
    ["ben bir şey almak istemiyorum", "decline"],
    ["ürün almak istemiyorum", "decline"],
    ["araba almak istemiyorum", "decline"],
    ["borçlarıma zor yetişiyorum", "financial_stress"],
    ["maaşım yetmiyor", "financial_stress"],
    ["beni almaya zorluyorsun", "pushback"],
    [
      "niye beni ürün almaya ve tüketmeye zorluyorsun zaten borçlarıma zor yetişiyorum",
      "financial_stress",
    ],
  ])("alışverişten uzaklaşan mesaj: %s -> %s", (metin, beklenen) => {
    expect(detectIntent(metin as string)).toBe(beklenen);
  });

  it("boş metinde niyet aramaz", () => {
    expect(detectIntent("   ")).toBeNull();
  });

  it("Türkçe aksanları sadeleştirir", () => {
    expect(normalize("ARAÇ Fiyatı")).toBe("arac fiyati");
  });
});

describe("ortak karar kuralları", () => {
  it("eşikleri ve profili contracts/decision-rules.json'dan alır", () => {
    // Sürüklenme koruması: backend de aynı dosyayı okuyor.
    const varsayilan = rules.personas.find((p) => p.profileId === rules.defaultPersonaId)!;

    expect(DEMO_PROFILE.monthlyIncome).toBe(varsayilan.monthlyIncome);
    expect(DEMO_PROFILE.availableLimit).toBe(varsayilan.availableLimit);
    expect(DEMO_PROFILE.disposableIncome).toBe(
      varsayilan.monthlyIncome - varsayilan.monthlyExpenses - varsayilan.existingMonthlyDebt,
    );
  });

  it("kararda kullanılan eşikleri metriklerde taşır", () => {
    const karar = evaluateAffordability(4_500);

    expect(karar.metrics.dtiLimit).toBe(rules.thresholds.dtiLimit);
    expect(karar.metrics.installmentToIncomeLimit).toBe(
      rules.thresholds.installmentToIncomeLimit,
    );
  });
});

describe("alabilirlik", () => {
  it("limit içindeki tutarı hazır limitle karşılar", () => {
    const karar = evaluateAffordability(4_500);

    expect(karar.verdict).toBe("affordable");
    expect(karar.offers[0].type).toBe("ready_limit");
  });

  it("limiti aşan ama bütçeye uyan tutarda artırım önerir", () => {
    const karar = evaluateAffordability(40_000);

    expect(karar.verdict).toBe("needs_limit_increase");
    expect(karar.offers[0].type).toBe("limit_increase");
  });

  it("bütçeyi zorlayan tutarda teklif yerine birikim planı sunar", () => {
    const karar = evaluateAffordability(350_000);

    expect(karar.verdict).toBe("not_affordable");
    expect(karar.offers.map((o) => o.type)).toEqual(["savings_plan"]);
  });

  it("en kısa uyan vadeyi seçer — gereksiz faiz yok", () => {
    const karar = evaluateAffordability(4_500);
    const vadeler = karar.offers.filter((o) => o.type === "installment").map((o) => o.termMonths);

    expect(karar.metrics.selectedTermMonths).toBe(Math.min(...(vadeler as number[])));
  });

  it("taksit/gelir oranı eşiğin altında kalır", () => {
    const karar = evaluateAffordability(30_000);

    expect(karar.metrics.installmentToIncome).toBeLessThanOrEqual(
      rules.thresholds.installmentToIncomeLimit,
    );
  });

  it("olumsuz kararda gerekçe her zaman gösterilir", () => {
    expect(evaluateAffordability(350_000).reasons.length).toBeGreaterThan(0);
  });
});
