import { describe, expect, it } from "vitest";
import rules from "@contracts/decision-rules.json";
import {
  activeProfile,
  address,
  detectIntent,
  evaluateAffordability,
  normalize,
  setActiveProfile,
} from "./demoEngine";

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

  it.each([
    ["siktir git", "profanity"],
    ["ne biçim uygulama bu aq", "profanity"],
    ["salak mısın sen", "profanity"],
    // Küfür alışverişin önünde, şikâyetin ve retin arkasında.
    ["bu salak araba tavsiyelerini kes", "profanity"],
    ["beni almaya zorluyorsun salak bot", "pushback"],
    ["istemiyorum lan salak", "decline"],
    // Küfür kökleri masum kelimelerin içinde geçiyordu: "şikâyet" -> "sikayet",
    // "götür" -> "gotur", "ocak" -> "oc", "picnic" -> "pic".
    ["şikayet etmek istiyorum", null],
    ["bunu eve götürebilir miyim", null],
    ["bokser marka bir ayakkabı", "product"],
  ])("küfür: %s -> %s", (metin, beklenen) => {
    expect(detectIntent(metin as string)).toBe(beklenen);
  });

  it.each([
    ["kartım çalındı", "security_concern"],
    ["dolandırıldım", "security_concern"],
    ["müşteri temsilcisine bağlan", "agent_request"],
    ["iddaa için limit lazım", "gambling"],
    ["borçlarımı birleştirmek istiyorum", "debt_help"],
    ["50000 tl kredi çekersem ne öderim", "loan_question"],
    ["fotoğraflarım nereye gidiyor", "privacy_question"],
    ["canım çekti dayanamıyorum", "impulse"],
    ["teşekkürler", "thanks"],
    ["görüşürüz", "farewell"],
    ["evet", "affirm"],
    ["hayır", "negate"],
    // Güvenlik ve temsilci talebi sıkıntının önünde, kumar arkasında.
    ["borçlarıma zor yetişiyorum, kartım çalındı", "security_concern"],
    ["iddaa borçlarım yüzünden zor durumdayım", "financial_stress"],
    // Senaryolar dürtü sinyalinin önünde: ürün akışı kesilmemeli.
    ["bu ayakkabıyı çok istiyorum", "product"],
    // "araç kredisi" araç senaryosudur, kredi sorusu değil.
    ["araç kredisi hakkında", "vehicle"],
    // Onay sözcükleri başka kelimelerin içinde geçiyor.
    ["tamamen haklısın", null],
    ["olursa alırım", null],
    ["yokuş yukarı", null],
  ])("yeni niyet: %s -> %s", (metin, beklenen) => {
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

    expect(activeProfile().monthlyIncome).toBe(varsayilan.monthlyIncome);
    expect(activeProfile().availableLimit).toBe(varsayilan.availableLimit);
    expect(activeProfile().disposableIncome).toBe(
      varsayilan.monthlyIncome - varsayilan.monthlyExpenses - varsayilan.existingMonthlyDebt,
    );
  });

  it("seçilen personayla konuşur", () => {
    // Persona seçici mock modda da çalışmalı: sabit varsayılan dönerken
    // seçicide "Elif Demir" yazarken sohbet "Zeynep"in rakamlarını okuyordu.
    const dar = rules.personas.find((p) => p.profileId === "dar")!;
    setActiveProfile("dar");

    expect(activeProfile().firstName).toBe(dar.firstName);
    expect(activeProfile().availableLimit).toBe(dar.availableLimit);

    setActiveProfile("bilinmeyen");
    expect(activeProfile().profileId).toBe(rules.defaultPersonaId);
  });

  it("cümleyi müşterinin adıyla açar", () => {
    setActiveProfile("dar");

    expect(address("Bu alışverişi yapabilirsin.")).toBe("Elif, bu alışverişi yapabilirsin.");
    // Türkçe küçültme: JS'in toLowerCase()'i "I" harfini "i" yapıyor.
    expect(address("İstersen bakalım.")).toBe("Elif, istersen bakalım.");
    expect(address("Irak'a gider.")).toBe("Elif, ırak'a gider.");

    setActiveProfile(rules.defaultPersonaId);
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

  it("limit ürünleri yetmediğinde ihtiyaç kredisi dener", () => {
    // 350.000 TL hazır limit + artırım kapasitesini (57.000) aşıyor ama bütçe
    // 24 ay vadede kaldırıyor. Bu test eskiden "not_affordable" bekliyordu ve
    // backend'in aynı tutar için ürettiği cevapla çelişiyordu: iki test paketi
    // de yeşildi ama zıt şeyi doğruluyordu.
    const karar = evaluateAffordability(350_000);

    expect(karar.verdict).toBe("affordable");
    expect(karar.offers[0].type).toBe("personal_loan");
  });

  it("ihtiyaç kredisi de yetmediğinde dürüst ret + birikim planı", () => {
    const karar = evaluateAffordability(5_000_000);

    expect(karar.verdict).toBe("not_affordable");
    expect(karar.offers.map((o) => o.type)).toEqual(["savings_plan"]);
  });

  it("kapasitenin az üstündeki tutar reddedilmez — basamağın yaşadığı bant", () => {
    // 57.000-130.000 bandı: eski testler 4.500 / 40.000 / 350.000 deniyordu,
    // bu aralığa hiç girmiyordu ve basamağın yokluğu görülmüyordu.
    const karar = evaluateAffordability(60_000);

    expect(karar.verdict).toBe("affordable");
    expect(karar.offers[0].type).toBe("personal_loan");
  });

  it("ihtiyaç kredisi basamağı kapatılabilir — restoran akışı böyle çağırır", () => {
    const karar = evaluateAffordability(60_000, []);

    expect(karar.verdict).toBe("not_affordable");
    expect(karar.offers.map((o) => o.type)).toEqual(["savings_plan"]);
    expect(karar.reasons.join(" ")).not.toContain("İhtiyaç kredisi");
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
