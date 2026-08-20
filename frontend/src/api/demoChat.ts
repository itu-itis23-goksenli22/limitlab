/**
 * Demo sohbet durum makinesi — `routers/chat.py`nin tarayıcı karşılığı.
 *
 * Gerçek model çağrısı yoktur: analizler `contracts/test-cases/*.json`
 * senaryolarının kopyasıdır ve dosya adına göre seçilir — backend'in
 * MockVLMClient'ı ile aynı davranış.
 */

import sceneCases from "@contracts/test-cases/scene_cases.json";
import type {
  ChatResponse,
  ProductAnalysis,
  QuickReply,
  RestaurantAnalysis,
  VehicleAnalysis,
} from "../types/contract";
import {
  DEMO_PROFILE,
  DISENGAGING,
  detectIntent,
  evaluateAffordability,
  normalize,
  range,
  tl,
} from "./demoEngine";

type Scenario = "product" | "vehicle" | "restaurant";

interface Session {
  scenario: Scenario | null;
  pendingPhoto: string | null;
  product?: ProductAnalysis;
  vehicle?: VehicleAnalysis;
  restaurant?: RestaurantAnalysis;
  districtConfirmed?: boolean;
  confirmedAmount?: number;
}

const session: Session = { scenario: null, pendingPhoto: null };

const delay = (ms = 550) => new Promise((r) => setTimeout(r, ms));

// --- Hazır senaryolar (contracts/test-cases kopyası) --------------------

const PRODUCTS: Record<string, ProductAnalysis> = {
  nike: {
    category: "sneaker", brand: "Nike", productName: "Air Force 1",
    attributes: ["beyaz", "deri", "bilek altı"],
    estimatedPriceMin: 4000, estimatedPriceMax: 5200,
    confidence: "high", needsClarification: false,
    clarificationField: null, clarificationQuestion: null,
  },
  watch: {
    category: "watch", brand: "Omega", productName: "Seamaster",
    attributes: ["çelik kasa", "mavi kadran"],
    estimatedPriceMin: 280000, estimatedPriceMax: 420000,
    confidence: "medium", needsClarification: true,
    clarificationField: "price",
    clarificationQuestion: "Bu saatin fiyatı geniş bir aralıkta değişiyor — mağazada gördüğün fiyat neydi?",
  },
  nologo: {
    category: "sneaker", brand: null, productName: null,
    attributes: ["lacivert", "tekstil"],
    estimatedPriceMin: 1200, estimatedPriceMax: 3000,
    confidence: "low", needsClarification: true,
    clarificationField: "brand",
    clarificationQuestion: "Logoyu net seçemedim, ürünün markasını yazar mısın?",
  },
};

const VEHICLES: Record<string, { analysis: VehicleAnalysis; price: ChatResponse["price"] }> = {
  bmw: {
    analysis: {
      brand: "BMW", model: "3 Series", vehicleCategory: "sedan", confidence: "high",
      needsClarification: false, clarificationField: null, clarificationQuestion: null,
    },
    price: {
      newMin: 3450000, newMax: 4250000, usedMin: 1600000, usedMax: 3200000,
      currency: "TRY", source: "mock", basis: "model", productionEndedYear: null,
    },
  },
  blurry: {
    analysis: {
      brand: null, model: null, vehicleCategory: "unknown", confidence: "low",
      needsClarification: true, clarificationField: "brand",
      clarificationQuestion: "Fotoğraf biraz bulanık çıkmış, aracın markasını yazar mısın?",
    },
    price: null,
  },
};

const RESTAURANTS: Record<string, RestaurantAnalysis> = {
  kadikoy: {
    venueType: "restaurant", venueName: "Çiya Sofrası", district: "Kadıköy",
    cuisine: "Türk", priceTier: "mid", peopleCount: 2,
    perPersonMin: 600, perPersonMax: 950,
    clues: ["tabelada mekân adı", "menüde ana yemek 400-600 TL", "iki kuvert"],
    confidence: "high", needsClarification: false,
    clarificationField: null, clarificationQuestion: null,
  },
  fine: {
    venueType: "fine_dining", venueName: null, district: "Bebek",
    cuisine: "Akdeniz", priceTier: "premium", peopleCount: 2,
    perPersonMin: 2500, perPersonMax: 4000,
    clues: ["beyaz masa örtüsü", "boğaz manzarası", "tabak sunumu"],
    confidence: "medium", needsClarification: true,
    clarificationField: "district",
    clarificationQuestion: "Bebek civarı gibi görünüyor — doğru mu?",
  },
};

const DISTRICT_MULTIPLIERS: Record<string, number> = {
  bebek: 2.2, etiler: 2.0, nisantasi: 1.9, karakoy: 1.5, besiktas: 1.2,
  kadikoy: 1.0, moda: 1.15, beyoglu: 1.1, uskudar: 0.9, bakirkoy: 0.9,
};

function pick<T>(table: Record<string, T>, filename: string, fallback: string): T {
  const n = normalize(filename);
  const key = Object.keys(table).find((k) => n.includes(k));
  return structuredClone(table[key ?? fallback]);
}

// --- Sahne ön elemesi ---------------------------------------------------
//
// Backend'le aynı tabloyu okur (contracts/test-cases/scene_cases.json), böylece
// demo ve gerçek orchestrator aynı fotoğrafta aynı kararı verir. Amaç: apaçık bir
// araba fotoğrafına "bu bir ürün mü, araç mı?" diye sormamak.

interface SceneTriage {
  scene: Scenario | "unknown";
  summary: string | null;
  candidates: { scene: Scenario; label: string }[];
  needsClarification: boolean;
  clarificationQuestion: string | null;
}

const SCENE_WORD: Record<Scenario, string> = {
  product: "ürün",
  vehicle: "araç",
  restaurant: "restoran",
};

function triage(filename: string): SceneTriage {
  const n = normalize(filename);
  const bulunan =
    sceneCases.cases.find((c) => c.match.some((token) => n.includes(normalize(token)))) ??
    sceneCases.cases.find((c) => c.id === sceneCases.defaultCase) ??
    sceneCases.cases[0];
  return structuredClone(bulunan.expected) as SceneTriage;
}

// --- Yanıt kurucular ----------------------------------------------------

const base = (message: string): ChatResponse => ({
  sessionId: "demo",
  message,
  scenario: null,
  productAnalysis: null,
  vehicleAnalysis: null,
  restaurantAnalysis: null,
  price: null,
  confirmedPrice: null,
  condition: null,
  estimatedTotal: null,
  decision: null,
  needsClarification: false,
  clarificationField: null,
  clarificationQuestion: null,
  quickReplies: [],
});

function productMessage(a: ProductAnalysis): string {
  const lines = [
    a.brand && a.productName
      ? `${a.brand} ${a.productName} olarak tanıdım.`
      : "Fotoğraftaki ürünü net olarak tanıyamadım.",
  ];
  if (a.attributes.length) lines.push(`Gördüklerim: ${a.attributes.join(", ")}.`);
  if (a.estimatedPriceMin && a.estimatedPriceMax)
    lines.push(`Tahmini fiyat aralığı: ${range(a.estimatedPriceMin, a.estimatedPriceMax)}.`);
  return lines.join("\n");
}

function productStep(): ChatResponse {
  const a = session.product!;
  const res = { ...base(productMessage(a)), scenario: "product" as const, productAnalysis: a };

  if (a.needsClarification) {
    return { ...res, needsClarification: true,
      clarificationField: a.clarificationField, clarificationQuestion: a.clarificationQuestion };
  }
  const mid = Math.round(((a.estimatedPriceMin ?? 0) + (a.estimatedPriceMax ?? 0)) / 2);
  return { ...res, needsClarification: true, clarificationField: "price",
    clarificationQuestion: `${a.brand} ${a.productName} yaklaşık ${tl(mid)}, doğru mu?`,
    estimatedTotal: mid };
}

function restaurantTotal(a: RestaurantAnalysis): number | null {
  if (!a.perPersonMin || !a.perPersonMax || !a.peopleCount) return null;
  return Math.round(((a.perPersonMin + a.perPersonMax) / 2) * a.peopleCount);
}

function restaurantMessage(a: RestaurantAnalysis): string {
  const lines = [
    a.venueName && a.district
      ? `${a.venueName} — ${a.district} olarak tanıdım.`
      : "Bir mekân gibi görünüyor.",
  ];
  if (a.clues.length) lines.push(`Baktıklarım: ${a.clues.join(", ")}.`);
  if (a.perPersonMin && a.perPersonMax)
    lines.push(`Kişi başı tahmini: ${range(a.perPersonMin, a.perPersonMax)}.`);
  const total = restaurantTotal(a);
  if (total && a.peopleCount)
    lines.push(`${a.peopleCount} kişi için toplam yaklaşık ${tl(total)}.`);
  return lines.join("\n");
}

function restaurantStep(message?: string): ChatResponse {
  const a = session.restaurant!;
  const total = restaurantTotal(a);
  const res = {
    ...base(message ?? restaurantMessage(a)),
    scenario: "restaurant" as const,
    restaurantAnalysis: a,
    estimatedTotal: total,
  };

  if (a.needsClarification) {
    return { ...res, needsClarification: true,
      clarificationField: a.clarificationField, clarificationQuestion: a.clarificationQuestion };
  }
  if (a.district && !session.districtConfirmed) {
    return { ...res, needsClarification: true, clarificationField: "district",
      clarificationQuestion: `${a.district}'desin gibi görünüyor — doğru mu?` };
  }
  return { ...res, needsClarification: true, clarificationField: "price",
    clarificationQuestion: total ? `Toplam yaklaşık ${tl(total)}, doğru mu?` : "Hesap ne kadar tuttu?" };
}

function vehicleStep(): ChatResponse {
  const a = session.vehicle!;
  const price = VEHICLES.bmw.price;
  const lines = [
    a.brand && a.model ? `${a.brand} ${a.model} olarak tahmin edildi.` : "Fotoğraftaki aracı net olarak tanıyamadım.",
  ];
  if (price) {
    lines.push(`Sıfır fiyat aralığı: ${range(price.newMin!, price.newMax!)}`);
    lines.push(`2. el fiyat aralığı: ${range(price.usedMin!, price.usedMax!)}`);
    lines.push("Bunlar tahmini aralıklardır.");
  }
  const res = {
    ...base(lines.join("\n")),
    scenario: "vehicle" as const,
    vehicleAnalysis: a,
    price: a.needsClarification ? null : price,
  };
  if (a.needsClarification) {
    return { ...res, needsClarification: true,
      clarificationField: a.clarificationField, clarificationQuestion: a.clarificationQuestion };
  }
  return {
    ...res, needsClarification: true, clarificationField: "condition",
    clarificationQuestion: "Sıfır mı, ikinci el mi düşünüyorsun?",
    quickReplies: [{ label: "Sıfır", value: "new" }, { label: "2. el", value: "used" }],
  };
}

function decisionResponse(amount: number, scenario: Scenario): ChatResponse {
  // Restoran/kahve faturası için ihtiyaç kredisi ASLA teklif edilmez — günlük
  // harcama borçlandırmayla değil, ya savunulabilir taksitle ya da dürüst retle
  // çözülür (sorumlu bankacılık ilkesi). Backend'deki `personal_loan_terms=[]`
  // ile aynı kural (bkz. services/flow.py).
  const decision =
    scenario === "restaurant"
      ? evaluateAffordability(amount, [])
      : evaluateAffordability(amount);
  session.confirmedAmount = amount;
  return { ...base(decision.headline), scenario, decision, estimatedTotal: amount };
}

function analyze(scenario: Scenario, filename: string): ChatResponse {
  session.scenario = scenario;
  session.districtConfirmed = false;
  session.confirmedAmount = undefined;

  if (scenario === "product") {
    session.product = pick(PRODUCTS, filename, "nike");
    return productStep();
  }
  if (scenario === "vehicle") {
    session.vehicle = pick(VEHICLES, filename, "bmw").analysis;
    return vehicleStep();
  }
  session.restaurant = pick(RESTAURANTS, filename, "kadikoy");
  return restaurantStep();
}

const toAmount = (t: string) => Number(t.replace(/[.\s]/g, "").replace(",", "."));

// --- Giriş noktası ------------------------------------------------------

export async function demoChat(input: {
  message?: string;
  image?: File;
  sessionId?: string;
}): Promise<ChatResponse> {
  await delay();
  const text = input.message?.trim() ?? "";
  const intent = detectIntent(text);
  const asScenario = (i: typeof intent): Scenario | null =>
    i === "product" || i === "vehicle" || i === "restaurant" ? i : null;

  // Fotoğraf geldi
  if (input.image) {
    // Kullanıcı ne olduğunu yazdıysa doğrudan git — ön elemeye gerek yok.
    const scenario = asScenario(intent);
    if (scenario) return analyze(scenario, input.image.name);

    // Yazmadıysa sormadan önce fotoğrafa bak.
    const sahne = triage(input.image.name);
    if (!sahne.needsClarification && sahne.scene !== "unknown") {
      return analyze(sahne.scene, input.image.name);
    }

    // Gerçekten belirsiz: kadrajda birden fazla konu var ya da hiçbiri seçilemedi.
    session.pendingPhoto = input.image.name;
    const replies: QuickReply[] = sahne.candidates.map((c) => ({
      label: c.label,
      value: SCENE_WORD[c.scene],
    }));
    return {
      ...base(
        sahne.summary
          ? `Fotoğrafta ${sahne.summary} görüyorum.`
          : "Fotoğrafı aldım ama içindekini net seçemedim.",
      ),
      needsClarification: true,
      clarificationField: "scenario",
      clarificationQuestion:
        sahne.clarificationQuestion ??
        "Fotoğrafta ne var — bir ürün mü, araç mı, yoksa bir mekân mı?",
      quickReplies: replies.length
        ? replies
        : [
            { label: "Ürün", value: "ürün" },
            { label: "Araç", value: "araç" },
            { label: "Mekân", value: "restoran" },
          ],
    };
  }

  // Bekleyen fotoğrafın senaryosu soruldu
  const scenario = asScenario(intent);
  if (scenario && session.pendingPhoto) {
    const filename = session.pendingPhoto;
    session.pendingPhoto = null;
    return analyze(scenario, filename);
  }

  // Alışverişten uzaklaşan mesajlar bekleyen soruyu da geçer: "borçlarıma zor
  // yetişiyorum" diyen kullanıcıya "tutarı sayı olarak yaz" denmemeli.
  if (intent && DISENGAGING.includes(intent)) {
    if (intent === "financial_stress") {
      return base(
        "Öyle hissettirdiysem kusura bakma — sana bir şey satmaya çalışmıyorum. " +
          "İşim tam tersi: bütçeni zorlayacak bir adımı sana önermemek.\n" +
          `Şu an aylık ${tl(DEMO_PROFILE.monthlyIncome)} gelirine karşılık ` +
          `${tl(DEMO_PROFILE.monthlyExpenses)} gider ve ` +
          `${tl(DEMO_PROFILE.existingMonthlyDebt)} taksit görünüyor; ` +
          `ay sonunda ${tl(DEMO_PROFILE.disposableIncome)} kalıyor.\n` +
          "İstersen mevcut taksitlerine birlikte bakalım ya da hiçbir şey almadan " +
          "sadece harcama alışkanlıklarını gözden geçirelim. Alışveriş konuşmak " +
          "zorunda değiliz.",
      );
    }
    if (intent === "pushback") {
      return base(
        "Haklısın, öyle görünmüş olabilir — amacım bir şey aldırmak değil. " +
          "Bir şey almak zorunda değilsin; istersen sadece bütçene bakarız, " +
          "istersen burada bırakırız.",
      );
    }
    session.pendingPhoto = null;
    return base(
      "Tamam, ısrar etmiyorum. İstersen limitine ya da bütçene bakabiliriz; " +
        "istemezsen de sorun değil, buradayım.",
    );
  }

  // Bekleyen soruya yanıt
  if (session.scenario === "product" && session.product && !session.confirmedAmount) {
    const a = session.product;
    if (a.needsClarification && a.clarificationField !== "price") {
      if (a.clarificationField === "brand") a.brand = text;
      else a.productName = text;
      a.confidence = "high";
      a.needsClarification = false;
      a.clarificationField = null;
      a.clarificationQuestion = null;
      return { ...productStep(), message: `Teşekkürler — ${[a.brand, a.productName].filter(Boolean).join(" ")} olarak güncelledim.` };
    }
    const amount = toAmount(text);
    if (Number.isFinite(amount) && amount > 0) return decisionResponse(amount, "product");
  }

  if (session.scenario === "restaurant" && session.restaurant && !session.confirmedAmount) {
    const a = session.restaurant;
    if (a.needsClarification || !session.districtConfirmed) {
      const carpan = DISTRICT_MULTIPLIERS[normalize(text)];
      if (carpan !== undefined) {
        const taban = { min: 600, max: 950 };
        a.district = text;
        a.perPersonMin = Math.round(taban.min * carpan);
        a.perPersonMax = Math.round(taban.max * carpan);
        a.needsClarification = false;
        a.clarificationField = null;
        a.clarificationQuestion = null;
        session.districtConfirmed = true;
        return { ...restaurantStep(`Teşekkürler — ${text} olarak aldım.`) };
      }
      const amount = toAmount(text);
      if (!Number.isFinite(amount) || amount <= 0) {
        session.districtConfirmed = true;
        a.needsClarification = false;
        a.clarificationField = null;
        a.clarificationQuestion = null;
        return restaurantStep(`Teşekkürler — ${text} olarak aldım.`);
      }
    }
    const amount = toAmount(text);
    if (Number.isFinite(amount) && amount > 0) return decisionResponse(amount, "restaurant");
  }

  if (session.scenario === "vehicle" && session.vehicle) {
    const a = session.vehicle;
    if (a.needsClarification) {
      a.brand = text;
      a.model = "3 Series";
      a.confidence = "high";
      a.needsClarification = false;
      a.clarificationField = null;
      a.clarificationQuestion = null;
      return { ...vehicleStep(), message: `Teşekkürler — ${text} olarak güncelledim.` };
    }
    const secim = normalize(text);
    if (["new", "used", "sıfır", "sifir", "2. el", "ikinci el"].includes(secim)) {
      return {
        ...base("Peşinat ve vadeyi seçersen taksitini hesaplayabilirim."),
        scenario: "vehicle",
        price: VEHICLES.bmw.price,
        condition: ["new", "sifir", "sıfır"].includes(secim) ? "new" : "used",
      };
    }
  }

  // Genel sohbet
  if (intent === "limit_question") {
    // Rakamlar personadan türetilir; elle yazıldığında persona değişince
    // sessizce eskiyordu.
    const p = DEMO_PROFILE;
    return base(
      `Kullanılabilir hazır limitin ${tl(p.availableLimit)} (toplam ${tl(p.totalLimit)}).\n` +
      `Aylık ${tl(p.monthlyIncome)} gelirin var; gider ve mevcut taksitler sonrası ` +
      `${tl(p.disposableIncome)} nefes payı kalıyor.\n` +
      `Ön onaylı limit artırım kapasiten ${tl(p.maxLimitIncrease)}.`,
    );
  }
  if (intent === "greeting") {
    return base(
      "Merhaba! Gözüne kestirdiğin bir ürünün, aracın ya da oturduğun mekânın fotoğrafını " +
      "yükle; ne olduğunu tahmin edip bütçene uyup uymadığına bakalım.",
    );
  }
  if (intent === "help") {
    return base(
      "Üç şey yapabilirim:\n" +
      "• Ürün fotoğrafı → tanır, fiyatını doğrular, alabilirliğini hesaplar\n" +
      "• Araç fotoğrafı → sıfır/2. el aralığı ve taşıt kredisi taksiti\n" +
      "• Mekân fotoğrafı → kişi başı hesap tahmini ve ödeme çözümleri\n" +
      "Limitini de sorabilirsin.",
    );
  }
  if (scenario) {
    const etiket = { product: "ürünün", vehicle: "aracın", restaurant: "mekânın" }[scenario];
    return { ...base(`Tamam — ${etiket} fotoğrafını yükleyebilirsin.`), scenario };
  }

  return base(
    "Tam anlayamadım. İstersen bütçene ve limitine bakalım, istersen bir ürün, " +
      "araç ya da mekân fotoğrafı üzerinden hesap yapalım — hangisi işine yarıyorsa.",
  );
}
