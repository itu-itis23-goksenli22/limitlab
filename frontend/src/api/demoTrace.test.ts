import { describe, expect, it } from "vitest";
import { demoChat } from "./demoChat";

/**
 * Demo modunun tur izi (api/demoTrace.ts).
 *
 * İzleyici paneli paylaşılabilir demoda da dolu olmalı — ama uydurarak değil:
 * mock modda gerçek model çağrısı yoktur ve kayıtlar bunu açıkça söyler.
 */

const foto = (name: string) => new File([new Uint8Array([1])], name, { type: "image/png" });

describe("demo tur izi", () => {
  it("metin turunda niyeti ve adımları taşır", async () => {
    const res = await demoChat({ message: "limitim ne kadar" });

    expect(res.trace?.intent).toBe("limit_question");
    expect(res.trace?.userMessage).toBe("limitim ne kadar");
    expect(res.trace?.steps.map((a) => a.label)).toEqual(["Niyet tespiti"]);
  });

  it("fotoğraf turunda ön eleme ve senaryo adımlarını yazar", async () => {
    const res = await demoChat({ image: foto("bmw_3series.png") });
    const adimlar = res.trace?.steps.map((a) => a.label) ?? [];

    expect(adimlar).toContain("Fotoğraflı mesaj");
    expect(adimlar).toContain("Sahne ön elemesi");
    expect(res.trace?.sessionKind).toBe("vehicle");
  });

  it("kayıtlar mock modda çağrı yapılmadığını söyler", async () => {
    const res = await demoChat({ image: foto("bmw_3series.png") });
    const kayitlar = res.trace?.prompts ?? [];

    expect(kayitlar.every((k) => k.sent === false)).toBe(true);
    expect(kayitlar.map((k) => k.step)).toEqual([
      "scene_triage",
      "vehicle_analysis",
      "compose",
    ]);
    expect(kayitlar[0].note).toContain("dış çağrı yok");
  });

  it("analiz kayıtları gerçek sistem prompt'unu taşır", async () => {
    // Prompt uydurulmuyor: contracts/prompts/*.md içindeki blok okunuyor,
    // backend'in okuduğu metnin aynısı.
    const res = await demoChat({ image: foto("bmw_3series.png") });
    const arac = res.trace?.prompts.find((k) => k.step === "vehicle_analysis");

    expect(arac?.systemPrompt).toContain("JSON");
    expect(arac?.systemPrompt).not.toContain("```");
    expect(arac?.response).toContain("hazır senaryo");
  });

  it("metin üretimi kaydı kural motorunun brief'ini gösterir", async () => {
    const res = await demoChat({ message: "merhaba" });
    const metin = res.trace?.prompts.find((k) => k.step === "compose");

    expect(metin?.provider).toBe("template");
    expect(metin?.userPrompt).toContain("GERÇEKLER:");
    expect(metin?.userPrompt).toContain("KULLANICININ YAZDIĞI:\nmerhaba");
  });

  it("her tur kendi izini taşır, önceki turun kayıtları taşmaz", async () => {
    await demoChat({ image: foto("bmw_3series.png") });
    const ikinci = await demoChat({ message: "merhaba" });

    expect(ikinci.trace?.prompts.map((k) => k.step)).toEqual(["compose"]);
  });
});
