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
import * as demoTrace from "./demoTrace";
import {
  DEMO_PROFILE,
  INTERRUPTING,
  type Intent,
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

function pick<T>(
  table: Record<string, T>,
  filename: string,
  fallback: string,
): { value: T; caseId: string } {
  const n = normalize(filename);
  const key = Object.keys(table).find((k) => n.includes(k)) ?? fallback;
  return { value: structuredClone(table[key]), caseId: key };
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
  demoTrace.step("Senaryo", `${scenario} uzmanına yönlendirildi`);
  demoTrace.setScenario(scenario);

  if (scenario === "product") {
    const secim = pick(PRODUCTS, filename, "nike");
    demoTrace.analysis("product_analysis", filename, secim.caseId);
    session.product = secim.value;
    return productStep();
  }
  if (scenario === "vehicle") {
    const secim = pick(VEHICLES, filename, "bmw");
    demoTrace.analysis("vehicle_analysis", filename, secim.caseId);
    session.vehicle = secim.value.analysis;
    return vehicleStep();
  }
  const secim = pick(RESTAURANTS, filename, "kadikoy");
  demoTrace.analysis("restaurant_analysis", filename, secim.caseId);
  session.restaurant = secim.value;
  return restaurantStep();
}

const toAmount = (t: string) => Number(t.replace(/[.\s]/g, "").replace(",", "."));

/** Metindeki en büyük sayı — backend `flow.find_amount` karşılığı. */
function findAmount(text: string): number | null {
  const parcalar = text.match(/\d[\d.,\s]*/g);
  if (!parcalar) return null;
  const adaylar = parcalar
    .map((parca) => Number(parca.replace(/[\s.]/g, "").replace(",", ".")))
    .filter((n) => Number.isFinite(n));
  return adaylar.length ? Math.max(...adaylar) : null;
}

/** Kredi sorusunda tutar sayılacak alt sınır: "36 ay vade" 36 TL değildir. */
const MIN_LOAN_AMOUNT = 1_000;

const THANKS_MESSAGE = "Rica ederim. Başka bir şeye bakmak istersen buradayım.";

const IMPULSE_MESSAGE =
  "Çok istediğin belli — ve bunda yanlış bir şey yok.\n" +
  "Yine de bir öneri: bu harcamayı 24 saat bekletmeyi dene. Ertesi gün hâlâ " +
  "istiyorsan karar sağlam demektir, hesabı birlikte yaparız.\n" +
  "Şimdi bakmak istersen de sorun değil — fiyatı söyle, bütçene uyup uymadığını görelim.";

/**
 * Bekleyen soruya **değer sayılmayacak** mesajların karşılığı
 * (`chat._courtesy_text`). null dönerse mesaj sorunun yanıtı sayılır.
 */
function courtesy(intent: Intent | null, oneriVar: boolean): string | null {
  if (intent === "affirm") {
    // Ortada onaylanacak bir öneri varsa "evet" gerçek bir yanıttır.
    return oneriVar ? null : "Onayını aldım ama neyi onayladığımız net değil.";
  }
  if (intent === "negate") return "Tamam, düzeltelim.";
  if (intent === "thanks") return THANKS_MESSAGE;
  if (intent === "greeting") return "Merhaba!";
  if (intent === "impulse") return IMPULSE_MESSAGE;
  return null;
}

// --- Giriş noktası ------------------------------------------------------

export async function demoChat(input: {
  message?: string;
  image?: File;
  sessionId?: string;
}): Promise<ChatResponse> {
  // İzleyici sarmalı: yanıt hangi daldan dönerse dönsün turun izi iliştirilir
  // (backend'de aynı iş `routers/chat.py` içindeki `_attach_trace`in).
  demoTrace.start(input);
  return demoTrace.finish(await runDemoChat(input));
}

async function runDemoChat(input: {
  message?: string;
  image?: File;
  sessionId?: string;
}): Promise<ChatResponse> {
  await delay();
  const text = input.message?.trim() ?? "";
  const intent = detectIntent(text);
  demoTrace.setIntent(intent);
  demoTrace.step(
    "Niyet tespiti",
    intent ? `${intent} (kural motoru)` : "eşleşme yok — kural motoru",
  );
  const asScenario = (i: typeof intent): Scenario | null =>
    i === "product" || i === "vehicle" || i === "restaurant" ? i : null;

  // Fotoğraf geldi
  if (input.image) {
    demoTrace.step("Fotoğraflı mesaj", input.image.name);
    // Kullanıcı ne olduğunu yazdıysa doğrudan git — ön elemeye gerek yok.
    const scenario = asScenario(intent);
    if (scenario) return analyze(scenario, input.image.name);

    // Yazmadıysa sormadan önce fotoğrafa bak.
    const sahne = triage(input.image.name);
    demoTrace.analysis("scene_triage", input.image.name, sahne.scene);
    demoTrace.step(
      "Sahne ön elemesi",
      `${sahne.scene} · ${sahne.candidates.length} aday` +
        (sahne.needsClarification ? " · soru gerekiyor" : ""),
    );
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

  // Bekleyen soruyu geçen mesajlar: "borçlarıma zor yetişiyorum" diyen
  // kullanıcıya "tutarı sayı olarak yaz" denmemeli — "kartım çalındı" diyene hiç.
  if (intent && INTERRUPTING.includes(intent)) {
    if (intent === "security_concern") {
      return base(
        "Bu bir güvenlik konusu ve benim halledebileceğim bir şey değil — üstelik " +
          "beklemeye gelmez.\n" +
          "Kartını mobil uygulamanın kart ayarlarından hemen kullanıma kapatabilir, " +
          "ardından bankanın müşteri hizmetleri hattından işlem itirazını başlatabilirsin.\n" +
          "Ben yalnızca harcama planlaması için buradayım; burada yazdıkların bir işlem " +
          "başlatmaz.",
      );
    }
    if (intent === "agent_request") {
      return base(
        "Seni buradan bir temsilciye bağlayamıyorum — ben yalnızca harcama " +
          "planlaması yapan bir asistanım.\n" +
          "Mobil uygulamadaki müşteri hizmetleri hattından ya da şubeden gerçek bir " +
          "kişiye ulaşabilirsin. İstersen o arada burada kaldığımız yerden devam ederiz.",
      );
    }
    if (intent === "gambling") {
      return base(
        "Bahis ya da kumar harcaması için limit, taksit veya kredi planlaması " +
          "yapmıyorum — bunu bilerek yapmıyorum, seni yargıladığım için değil.\n" +
          "Bu konuda zorlandığını düşünüyorsan Yeşilay'ın danışmanlık merkezi (YEDAM) " +
          "ücretsiz destek veriyor.\n" +
          "Bütçene bakmak istersen buradayım.",
      );
    }
    if (intent === "debt_help") {
      return base(
        `Şu an aylık ${tl(DEMO_PROFILE.existingMonthlyDebt)} taksit yükün var; ` +
          `gelirin ${tl(DEMO_PROFILE.monthlyIncome)}, ay sonunda ` +
          `${tl(DEMO_PROFILE.disposableIncome)} kalıyor.\n` +
          "Yapılandırma, borç transferi ve ödeme erteleme gerçek bir başvuru gerektiriyor — " +
          "onu buradan başlatamam, mobil uygulamadaki başvuru adımlarından ilerleyebilirsin.\n" +
          "Burada yapabileceğim şey hesabı önden çıkarmak: bir tutar ve vade söyle, " +
          "aylık ne ödeyeceğini birlikte görelim.",
      );
    }
    if (intent === "loan_question") {
      const tutar = findAmount(text);
      if (tutar === null || tutar < MIN_LOAN_AMOUNT) {
        return base(
          "Hesaplayabilirim — ne kadarlık bir tutar düşünüyorsun? " +
            "Rakamı yazman yeterli, vadeleri ben karşılaştırırım.",
        );
      }
      // Kredi tutarı da her tutar gibi karar motorundan geçer.
      const karar = evaluateAffordability(tutar);
      return base(
        [`${tl(tutar)} için hesap şöyle:`, "", karar.headline, ...karar.reasons.map((r) => `• ${r}`)].join("\n"),
      );
    }
    if (intent === "privacy_question") {
      // Demo derlemesinde model çağrısı hiç yok; cevabın da bunu söylemesi gerek.
      return base(
        "Bu demo derlemesinde fotoğrafın hiçbir yere gitmiyor: model çağrısı kapalı, " +
          "yanıtlar tarayıcıdaki hazır senaryolardan geliyor.\n" +
          "Fotoğrafın kendisi hiçbir sunucuda saklanmıyor.\n" +
          "Bu bir prototip: gerçek hesap bilgisi kullanmıyor, örnek bir profille çalışıyor.",
      );
    }
    if (intent === "farewell") {
      return base("Görüşürüz, kendine iyi bak.");
    }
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
    // Küfür: sınır konur ama oturum ve bekleyen fotoğraf yerinde kalır —
    // kullanıcı devam etmek isterse kaldığı yerden devam edebilsin.
    if (intent === "profanity") {
      return base(
        "Kızdıysan anlarım ama bu dille ilerlemeyelim. " +
          "Bir aksilik olduysa yaz, düzeltmeye çalışayım; istersen kaldığımız " +
          "yerden devam ederiz, istersen sadece bütçene bakarız.",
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
    // "yaklaşık 4.600 TL, doğru mu?" sorusunda onaylanacak tutar.
    const oneri =
      a.needsClarification || !a.estimatedPriceMin || !a.estimatedPriceMax
        ? null
        : Math.round((a.estimatedPriceMin + a.estimatedPriceMax) / 2);
    const nezaket = courtesy(intent, oneri !== null);
    if (nezaket) return { ...productStep(), message: nezaket };
    if (intent === "affirm" && oneri) return decisionResponse(oneri, "product");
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
    const semtSoruluyor = !a.needsClarification && !session.districtConfirmed && !!a.district;
    const toplam = restaurantTotal(a);
    const oneri = a.needsClarification ? null : semtSoruluyor ? a.district : toplam;
    const nezaket = courtesy(intent, !!oneri);
    if (nezaket) return restaurantStep(nezaket);
    if (intent === "affirm" && semtSoruluyor) {
      session.districtConfirmed = true;
      return restaurantStep(`Teşekkürler — ${a.district} olarak aldım.`);
    }
    if (intent === "affirm" && toplam) return decisionResponse(toplam, "restaurant");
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
    // Araç akışında onaylanacak tek bir öneri yok: fiyat sorulur, sıfır/2. el
    // hızlı yanıt düğmeleriyle seçilir.
    const nezaket = courtesy(intent, false);
    if (nezaket) return { ...vehicleStep(), message: nezaket };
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
  if (intent === "impulse") return base(IMPULSE_MESSAGE);
  if (intent === "thanks") return base(THANKS_MESSAGE);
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
