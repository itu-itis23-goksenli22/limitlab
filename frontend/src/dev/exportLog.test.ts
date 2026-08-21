import { describe, expect, it } from "vitest";
import type { Message } from "../App";
import type { TurnTrace } from "../types/contract";
import { buildLog, fileName, toMarkdown } from "./exportLog";

/**
 * Sohbet kaydı dışa aktarma (dev/exportLog.ts).
 *
 * İki söz veriyoruz: JSON eksiksiz (istemler dahil), Markdown okunur (istem
 * gövdesi yok). Testler ikisini de tutuyor.
 */

const MESAJLAR: Message[] = [
  { id: 1, role: "assistant", kind: "text", text: "Merhaba!" },
  { id: 2, role: "user", kind: "text", text: "araba almak istiyorum" },
  { id: 3, role: "user", kind: "image", imageUrl: "blob:http://x/9f", fileName: "bmw.png" },
  {
    id: 4,
    role: "assistant",
    kind: "vehicle",
    text: "BMW 3 Series olarak tahmin edildi.",
    analysis: {
      brand: "BMW", model: "3 Series", modelYear: null, vehicleCategory: "sedan",
      confidence: "high",
      needsClarification: false, clarificationField: null, clarificationQuestion: null,
    },
    price: {
      newMin: 3_450_000, newMax: 4_250_000, usedMin: 1_600_000, usedMax: 3_200_000,
      currency: "TRY", source: "table", basis: "model", trustworthy: true, productionEndedYear: null,
      modelYear: null, sampleSize: null, query: null,
    },
  },
];

const IZ: TurnTrace = {
  intent: "vehicle",
  intentSource: "kural",
  scenario: "vehicle",
  sessionKind: "vehicle",
  sessionId: "s-1",
  profileId: "orta",
  pendingField: "condition",
  verdict: null,
  userMessage: "araba almak istiyorum",
  imageName: "bmw.png",
  steps: [{ label: "Niyet tespiti", detail: "vehicle (kural motoru)" }],
  prompts: [
    {
      step: "vehicle_analysis",
      label: "Araç analizi",
      provider: "gemini",
      model: "gemini-flash-latest",
      sent: true,
      systemPrompt: "SİSTEM PROMPT GÖVDESİ".repeat(20),
      userPrompt: "Bu fotoğrafı analiz et.",
      payload: '{"model":"gemini-flash-latest"}',
      response: '{"brand":"BMW"}',
      note: null,
      error: null,
      closestMatch: null,
      durationMs: 1978.7,
    },
  ],
  textProvider: "gemini",
  vlmProvider: "gemini",
  durationMs: 5093.5,
};

const kayit = () =>
  buildLog({
    messages: MESAJLAR,
    traces: [IZ],
    profile: {
      profileId: "orta", displayName: "Zeynep Aydın", firstName: "Zeynep",
      segment: "Sigorta uzmanı", monthlyIncome: 65_000,
      monthlyExpenses: 38_000, existingMonthlyDebt: 6_500, totalLimit: 50_000,
      availableLimit: 32_000, maxLimitIncrease: 25_000, disposableIncome: 20_500,
    },
    sessionId: "s-1",
    useMock: false,
  });

describe("sohbet kaydı", () => {
  it("mesajları sırasıyla ve rolleriyle taşır", () => {
    const log = kayit();

    expect(log.messages.map((m) => [m.index, m.role, m.kind])).toEqual([
      [1, "assistant", "text"],
      [2, "user", "text"],
      [3, "user", "image"],
      [4, "assistant", "vehicle"],
    ]);
    expect(log.messages[1].text).toBe("araba almak istiyorum");
  });

  it("fotoğrafın blob adresini değil dosya adını yazar", () => {
    // Blob adresi oturum kapanınca geçersiz; dosyada yeri yok.
    const log = kayit();

    expect(log.messages[2].fileName).toBe("bmw.png");
    expect(JSON.stringify(log)).not.toContain("blob:");
  });

  it("kartların ardındaki yapısal veriyi de alır", () => {
    const arac = kayit().messages[3].data as { analysis: { brand: string } };

    expect(arac.analysis.brand).toBe("BMW");
  });

  it("oturum ve profil künyesini yazar", () => {
    const log = kayit();

    expect(log.session).toMatchObject({
      sessionId: "s-1",
      profileId: "orta",
      profileName: "Zeynep Aydın",
      availableLimit: 32_000,
    });
    expect(log.dataSource).toBe("live");
    expect(Date.parse(log.exportedAt)).not.toBeNaN();
  });

  it("tur izlerini istemleriyle birlikte taşır", () => {
    const log = kayit();

    expect(log.turns).toHaveLength(1);
    expect(log.turns[0].intent).toBe("vehicle");
    expect(JSON.stringify(log)).toContain("SİSTEM PROMPT GÖVDESİ");
  });

  it("boş sohbette bile geçerli bir kayıt üretir", () => {
    const bos = buildLog({ messages: [], traces: [], profile: null, useMock: true });

    expect(bos.messages).toEqual([]);
    expect(bos.session.sessionId).toBeNull();
    expect(bos.dataSource).toBe("mock");
  });
});

describe("markdown özeti", () => {
  it("konuşmayı ve kart özetlerini okunur yazar", () => {
    const md = toMarkdown(kayit());

    expect(md).toContain("**Kullanıcı:** araba almak istiyorum");
    expect(md).toContain("[fotoğraf: bmw.png]");
    expect(md).toContain("[araç kartı: BMW 3 Series]");
  });

  it("tur başlığında niyeti ve çağrı özetini verir", () => {
    const md = toMarkdown(kayit());

    expect(md).toContain("### Tur 1 — niyet: vehicle");
    expect(md).toContain("Araç analizi · gemini (gemini-flash-latest) · 1979 ms");
  });

  it("istem gövdelerini markdown'a koymaz", () => {
    // 3 KB'lık sistem prompt'ları özeti okunmaz hâle getiriyordu; tam metin JSON'da.
    const md = toMarkdown(kayit());

    expect(md).not.toContain("SİSTEM PROMPT GÖVDESİ");
    expect(md).toContain("İstemlerin tam metni JSON dosyasında.");
  });
});

describe("dosya adı", () => {
  it("zaman damgası taşır ve uzantıyı korur", () => {
    const log = kayit();

    expect(fileName(log, "json")).toMatch(/^limitini-sohbet-\d{8}-\d{4}\.json$/);
    expect(fileName(log, "md")).toMatch(/\.md$/);
  });

  it("damga yerel saati gösterir, UTC'yi değil", () => {
    // 10:18'de alınan kayıt "0718" diye inerse hangi deneme olduğu kaybolur.
    const log = { ...kayit(), exportedAt: "2026-08-21T07:18:21.830Z" };
    const yerel = new Date(log.exportedAt);
    const bekleneni =
      String(yerel.getHours()).padStart(2, "0") + String(yerel.getMinutes()).padStart(2, "0");

    expect(fileName(log, "json")).toContain(`-${bekleneni}.json`);
  });
});
