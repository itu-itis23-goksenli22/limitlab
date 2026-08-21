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
  ProductPriceRange,
  QuickReply,
  RestaurantAnalysis,
  VehicleAnalysis,
} from "../types/contract";
import { isTrustworthyPrice } from "../types/contract";
import { lookup as knowledgeLookup, render as renderKnowledge } from "./knowledge";
import * as demoTrace from "./demoTrace";
import {
  INTERRUPTING,
  type Intent,
  activeProfile,
  address,
  detectIntent,
  evaluateAffordability,
  normalize,
  range,
  readsAsName,
  readsAsUnknown,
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
  /** Ad sorusuna kaç kez ad olmayan yanıt geldi (backend: rejected_names). */
  rejectedNames?: number;
  /**
   * Kredi tutarı soruldu, yanıt bekleniyor (backend: `LoanSession.amount is None`).
   * Bu durum tutulmadan kredi akışı iki turda tamamlanamıyor: soruyu sorup
   * gelen çıplak rakamın nereye ait olduğunu unutuyorduk.
   */
  awaitingLoanAmount?: boolean;
  /** Tutar sorusuna kaç kez rakamsız yanıt geldi (backend: rejected_amounts). */
  rejectedAmounts?: number;
}

const session: Session = { scenario: null, pendingPhoto: null };

/**
 * Yeni oturum: demo motorunun durumunu sıfırlar.
 *
 * Mock modda oturum modül düzeyinde tutuluyor; sıfırlanmazsa "yeni sohbet"
 * eski senaryonun bekleyen sorusuyla devam eder — kullanıcı yeni bir fotoğraf
 * yüklemeden araç akışının ortasında bulur kendini.
 */
export function resetDemoSession(): void {
  session.scenario = null;
  session.pendingPhoto = null;
  session.product = undefined;
  session.vehicle = undefined;
  session.restaurant = undefined;
  session.districtConfirmed = undefined;
  session.confirmedAmount = undefined;
  session.rejectedNames = undefined;
  session.awaitingLoanAmount = undefined;
  session.rejectedAmounts = undefined;
}

const delay = (ms = 550) => new Promise((r) => setTimeout(r, ms));

// --- Hazır senaryolar (contracts/test-cases kopyası) --------------------

const PRODUCTS: Record<string, ProductAnalysis> = {
  nike: {
    category: "sneaker", brand: "Nike", productName: "Air Force 1",
    attributes: ["beyaz", "deri", "bilek altı"],
    searchQuery: "Nike Air Force 1 spor ayakkabı",
    estimatedPriceMin: 4000, estimatedPriceMax: 5200,
    confidence: "high", needsClarification: false,
    clarificationField: null, clarificationQuestion: null,
  },
  watch: {
    category: "watch", brand: "Omega", productName: "Seamaster",
    attributes: ["çelik kasa", "mavi kadran"],
    searchQuery: "Omega Seamaster kol saati",
    estimatedPriceMin: 280000, estimatedPriceMax: 420000,
    confidence: "medium", needsClarification: true,
    clarificationField: "price",
    clarificationQuestion: "Bu saatin fiyatı geniş bir aralıkta değişiyor — mağazada gördüğün fiyat neydi?",
  },
  nologo: {
    category: "sneaker", brand: null, productName: null,
    attributes: ["lacivert", "tekstil"],
    searchQuery: "lacivert tekstil spor ayakkabı",
    // Marka okunamıyorsa fiyat VERİLMEZ (kontrat v2 kural 5). Eskiden buradaki
    // 1.200-3.000 TL doğrudan kullanıcıya "tahmini fiyat" diye yazılıyordu.
    estimatedPriceMin: null, estimatedPriceMax: null,
    confidence: "low", needsClarification: true,
    clarificationField: "brand",
    clarificationQuestion: "Logoyu net seçemedim, ürünün markasını yazar mısın?",
  },
};

const VEHICLES: Record<string, { analysis: VehicleAnalysis; price: ChatResponse["price"] }> = {
  bmw: {
    analysis: {
      brand: "BMW", model: "3 Series", modelYear: null, vehicleCategory: "sedan",
      confidence: "high",
      needsClarification: false, clarificationField: null, clarificationQuestion: null,
    },
    price: {
      newMin: 3450000, newMax: 4250000, usedMin: 1600000, usedMax: 3200000,
      currency: "TRY", source: "mock", basis: "model", trustworthy: true, productionEndedYear: null,
      modelYear: null, sampleSize: null, query: null,
    },
  },
  blurry: {
    analysis: {
      brand: null, model: null, modelYear: null, vehicleCategory: "unknown", confidence: "low",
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
  productPrice: null,
  confirmedPrice: null,
  condition: null,
  estimatedTotal: null,
  decision: null,
  needsClarification: false,
  clarificationField: null,
  clarificationQuestion: null,
  quickReplies: [],
});

/**
 * Demo karşılığı: backend/app/services/product_price_service.py. Burada canlı
 * emsal araması YOK (demo motoru dış çağrı yapmaz), ama dayanak ayrımı aynı:
 * marka bilinmiyorsa aralık "bir spor ayakkabının" aralığıdır ve fiyat diye
 * gösterilmez.
 */
const DEMO_BRAND_RANGES: Record<string, [number, number]> = {
  nike: [4000, 12000], adidas: [4000, 12000], puma: [2500, 6000],
  boa: [900, 2500], jump: [900, 2500], kinetix: [900, 2500],
  omega: [200000, 900000], rolex: [200000, 900000],
};

const DEMO_CATEGORY_SPANS: Partial<Record<ProductAnalysis["category"], [number, number]>> = {
  sneaker: [900, 90000], boot: [1200, 120000], formal_shoe: [1000, 120000],
  bag: [800, 500000], watch: [1500, 900000], clothing: [500, 200000],
  electronics: [3000, 400000],
};

function resolveProductPrice(a: ProductAnalysis): ProductPriceRange | null {
  const wrap = (
    min: number, max: number, basis: ProductPriceRange["basis"], source = "tahmin",
  ): ProductPriceRange => ({ min, max, currency: "TRY", basis, source, sampleSize: null, query: a.searchQuery });

  // Marka+model net ve aralık 2 kattan darsa modelin kendi tahmini korunur.
  const dar =
    a.estimatedPriceMin != null && a.estimatedPriceMax != null &&
    a.estimatedPriceMin > 0 && a.estimatedPriceMax / a.estimatedPriceMin <= 2;
  if (a.confidence === "high" && a.brand && a.productName && dar)
    return wrap(a.estimatedPriceMin!, a.estimatedPriceMax!, "model", "model_tahmini");

  const band = a.brand ? DEMO_BRAND_RANGES[a.brand.trim().toLowerCase()] : undefined;
  if (band) return wrap(band[0], band[1], "brand");

  const span = DEMO_CATEGORY_SPANS[a.category];
  return span ? wrap(span[0], span[1], "category") : null;
}

function productMessage(a: ProductAnalysis, price: ProductPriceRange | null): string {
  const lines = [
    a.brand && a.productName
      ? `${a.brand} ${a.productName} olarak tanıdım.`
      : "Fotoğraftaki ürünü net olarak tanıyamadım.",
  ];
  // En fazla üç özellik — backend ile aynı sınır (conversation.build_product_message).
  if (a.attributes.length) lines.push(`Gördüklerim: ${a.attributes.slice(0, 3).join(", ")}.`);
  lines.push(
    isTrustworthyPrice(price)
      ? `Tahmini fiyat aralığı: ${range(price!.min, price!.max)}.`
      : "Bu ürün için elimde güvenilir bir fiyat yok; tahmin uydurmak istemiyorum.",
  );
  return lines.join("\n");
}

function productStep(): ChatResponse {
  const a = session.product!;
  const price = resolveProductPrice(a);
  const res = {
    ...base(productMessage(a, price)),
    scenario: "product" as const,
    productAnalysis: a,
    productPrice: price,
  };

  if (a.needsClarification) {
    return { ...res, needsClarification: true,
      clarificationField: a.clarificationField, clarificationQuestion: a.clarificationQuestion };
  }
  // Aralık güvenilir değilse çıpa sunulmaz: yanlış bir tutarı onaylatmak,
  // hiç sormamaktan kötüdür. Kullanıcı fiyatı kendisi yazar.
  if (!isTrustworthyPrice(price)) {
    return { ...res, needsClarification: true, clarificationField: "price",
      clarificationQuestion: "Bu ürünün fiyatını biliyor musun? Etiket fiyatını yazabilirsin." };
  }
  const mid = Math.round((price!.min + price!.max) / 2);
  const ad = [a.brand, a.productName].filter(Boolean).join(" ") || "Bu ürün";
  return { ...res, needsClarification: true, clarificationField: "price",
    clarificationQuestion: `${ad} yaklaşık ${tl(mid)}, doğru mu?`,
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
  // Kart başlığı ham kalır; ad yalnızca sohbet cümlesine girer.
  return { ...base(address(decision.headline)), scenario, decision, estimatedTotal: amount };
}

/**
 * Kredi tutarı sorusu (`chat._ask_loan_amount`).
 *
 * Soru `clarificationQuestion` alanında gider, metnin İÇİNDE değil: canlı
 * kurulumda gövdeye gömülen soruyu metin üretici kendi alanına ayırıyor ve
 * soru arayüze hiç ulaşmıyordu.
 */
const LOAN_AMOUNT_QUESTION = "Ne kadarlık bir tutar düşünüyorsun? Rakamı yazman yeterli.";
const LOAN_AMOUNT_FACTS = "Kredi tutarını senin için hesaplayabilirim.";
/** Tutar sorusu kaç rakamsız yanıttan sonra düşer (backend: _MAX_AMOUNT_RETRIES). */
const MAX_AMOUNT_RETRIES = 2;

/**
 * `facts` HAZIR cümledir: adı çağıran ekler. Burada `address()` uygulanmıyor,
 * çünkü nezaket metinleri adı zaten içeriyor ("Rica ederim Zeynep.") ve ikinci
 * kez eklemek "Zeynep, rica ederim Zeynep." üretiyordu.
 */
function askLoanAmount(facts: string): ChatResponse {
  // Kredi sorusu bir konu değişikliğidir: yeni bir fotoğrafın önceki oturumun
  // yerine geçmesiyle aynı kural (backend'de LoanSession önceki oturumu
  // değiştiriyor). Senaryo bırakılırsa gelen rakam ürün fiyatı sanılır.
  session.scenario = null;
  session.product = undefined;
  session.vehicle = undefined;
  session.restaurant = undefined;
  session.confirmedAmount = undefined;
  session.awaitingLoanAmount = true;
  return {
    ...base(facts),
    needsClarification: true,
    clarificationField: "loanAmount",
    clarificationQuestion: LOAN_AMOUNT_QUESTION,
  };
}

/**
 * Kredi kararı — KARTIYLA birlikte (`chat._decide_loan`).
 *
 * Daha önce yalnızca düz metin dönüyordu: karar motoru teklifleri hesaplıyor,
 * arayüz ikisini de `decision` alanından çizdiği için kullanıcı hiçbirini
 * göremiyordu.
 */
function loanDecision(amount: number): ChatResponse {
  session.awaitingLoanAmount = false;
  session.rejectedAmounts = 0;
  const decision = evaluateAffordability(amount);
  demoTrace.step("Kredi kararı", `${decision.verdict} · ${decision.offers.length} teklif`);
  return {
    ...base(address(`${tl(amount)} için hesap şöyle: ${decision.headline}`)),
    decision,
    estimatedTotal: amount,
  };
}

/**
 * Bekleyen tutar sorusunun yanıtı (`chat._answer_pending_loan`).
 * null dönerse bekleyen soru yok; mesaj normal akışta işlenir.
 */
function answerPendingLoan(text: string, intent: Intent | null): ChatResponse | null {
  if (!session.awaitingLoanAmount) return null;

  // Rakam geldiyse her koşulda işlenir — soru düşmüş olsa bile.
  const tutar = findAmount(text);
  if (tutar !== null && tutar >= MIN_LOAN_AMOUNT) return loanDecision(tutar);

  if ((session.rejectedAmounts ?? 0) >= MAX_AMOUNT_RETRIES) return null;

  const karsilik = courtesy(intent, false);
  if (karsilik !== null) return askLoanAmount(karsilik);

  if (tutar !== null) {
    // Rakam var ama kredi tutarı sayılmayacak kadar küçük; deneme hakkı yakılmaz.
    return askLoanAmount(
      address(`Kredi hesabını en az ${tl(MIN_LOAN_AMOUNT)} tutarından çıkarabiliyorum.`),
    );
  }

  session.rejectedAmounts = (session.rejectedAmounts ?? 0) + 1;
  if (session.rejectedAmounts >= MAX_AMOUNT_RETRIES) {
    demoTrace.step("Bekleyen soru düştü", "kredi · tutar iki kez yazılmadı");
    return base(
      address(
        "Kredi tutarını sonra da konuşabiliriz — aklına bir rakam geldiğinde yazman " +
          "yeterli. Dilersen almak istediğin şeyin fotoğrafını gönder, hesabı onun " +
          "üzerinden çıkaralım.",
      ),
    );
  }
  return askLoanAmount(
    address("Tutarı rakamla yazarsan hesabı hemen çıkarırım — örneğin 25.000."),
  );
}

function analyze(scenario: Scenario, filename: string): ChatResponse {
  session.scenario = scenario;
  session.districtConfirmed = false;
  session.confirmedAmount = undefined;
  // Fotoğraf da bir konu değişikliğidir: bekleyen kredi tutarı sorusu düşer,
  // yoksa ürün akışına yazılan "evet" kredi tutarı sorusunun yanıtı sanılıyor.
  session.awaitingLoanAmount = false;
  session.rejectedAmounts = 0;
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

const thanksMessage = () =>
  `Rica ederim ${activeProfile().firstName}. Başka bir şeye bakmak istersen buradayım.`;

const IMPULSE_MESSAGE =
  "Çok istediğin belli, bunda yanlış bir şey yok.\n" +
  "Yine de bu harcamayı 24 saat bekletmeyi dene; ertesi gün hâlâ istiyorsan " +
  "hesabı birlikte yaparız. Şimdi bakmak istersen fiyatı söylemen yeterli.";

/**
 * Bilgi tabanındaki yazılı cevap; yoksa dürüst "bilmiyorum"
 * (`chat._knowledge_answer`). Metin sözleşmeden gelir, burada uydurulmaz.
 */
function knowledgeAnswer(text: string): string {
  const entry = knowledgeLookup(text);
  if (!entry) {
    demoTrace.step("Bilgi tabanı", "eşleşme yok");
    return (
      "Bunu tam olarak yanıtlayacak bilgim yok, uydurmak istemiyorum.\n" +
      "Limitini, nefes payını, taksitlerin nasıl hesaba katıldığını ya da bir " +
      "alışverişin bütçene uyup uymadığını sorarsan anlatabilirim."
    );
  }
  demoTrace.step("Bilgi tabanı", `${entry.id} — ${entry.soru}`);
  return address(renderKnowledge(entry, activeProfile()));
}

/**
 * Sınır cümlesinin ardına, mesajdaki sorunun cevabını ekler
 * (`chat._with_knowledge`).
 *
 * Küfür ve şikâyet birer TON sinyali, konu değil. Niyet olarak ele alınınca
 * kullanıcının aynı cümledeki sorusu düşüyordu; logdaki kullanıcı soruyu üç kez
 * sordu ve her seferinde daha çok sinirlendi.
 */
function withKnowledge(facts: string, text: string): string {
  const entry = knowledgeLookup(text);
  if (!entry) return facts;
  demoTrace.step("Bilgi tabanı", `${entry.id} — sınır cümlesine eklendi`);
  return `${facts}\n${renderKnowledge(entry, activeProfile())}`;
}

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
  if (intent === "thanks") return thanksMessage();
  if (intent === "greeting") return `Merhaba ${activeProfile().firstName}!`;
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
        "Bu bir güvenlik konusu, benim halledebileceğim bir şey değil ve beklemeye gelmez.\n" +
          "Kartını uygulamanın kart ayarlarından hemen kapat, sonra müşteri hizmetleri " +
          "hattından işlem itirazını başlat.\n" +
          "Burada yazdıkların bir işlem başlatmaz.",
      );
    }
    if (intent === "agent_request") {
      return base(
        "Seni buradan bir temsilciye bağlayamıyorum; ben yalnızca harcama planlaması " +
          "yapıyorum. Uygulamadaki müşteri hizmetlerinden ya da şubeden gerçek bir " +
          "kişiye ulaşabilirsin.",
      );
    }
    if (intent === "gambling") {
      return base(
        "Bahis ya da kumar harcaması için planlama yapmıyorum — seni yargıladığım " +
          "için değil.\n" +
          "Zorlandığını düşünüyorsan Yeşilay'ın YEDAM merkezi ücretsiz destek veriyor. " +
          "Bütçene bakmak istersen buradayım.",
      );
    }
    if (intent === "debt_help") {
      return base(
        address(`Şu an aylık ${tl(activeProfile().existingMonthlyDebt)} taksit yükün var; `) +
          `gelirin ${tl(activeProfile().monthlyIncome)}, ay sonunda ` +
          `${tl(activeProfile().disposableIncome)} kalıyor.\n` +
          "Yapılandırma gerçek bir başvuru gerektiriyor, onu buradan başlatamam — " +
          "uygulamadaki başvuru adımlarından ilerleyebilirsin.\n" +
          "Bir tutar ve vade söyle, aylık ne ödeyeceğini birlikte görelim.",
      );
    }
    if (intent === "loan_question") {
      const tutar = findAmount(text);
      if (tutar === null || tutar < MIN_LOAN_AMOUNT) return askLoanAmount(address(LOAN_AMOUNT_FACTS));
      return loanDecision(tutar);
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
      return base(`Görüşürüz ${activeProfile().firstName}, kendine iyi bak.`);
    }
    if (intent === "financial_stress") {
      return base(
        address("Sana bir şey satmaya çalışmıyorum, tam tersi.\n") +
          `Şu an aylık ${tl(activeProfile().monthlyIncome)} gelire karşılık ` +
          `${tl(activeProfile().monthlyExpenses)} gider ve ` +
          `${tl(activeProfile().existingMonthlyDebt)} taksit var; ay sonunda ` +
          `${tl(activeProfile().disposableIncome)} kalıyor.\n` +
          "İstersen taksitlerine birlikte bakarız; alışveriş konuşmak zorunda değiliz.",
      );
    }
    // Küfür: sınır konur ama oturum ve bekleyen fotoğraf yerinde kalır —
    // kullanıcı devam etmek isterse kaldığı yerden devam edebilsin.
    if (intent === "profanity") {
      return base(
        withKnowledge(
          "Kızdıysan anlarım ama bu dille ilerlemeyelim. " +
            "Bir aksilik olduysa yaz, düzeltmeye çalışayım.",
          text,
        ),
      );
    }
    if (intent === "pushback") {
      return base(
        withKnowledge(
          "Haklısın, öyle görünmüş olabilir. Bir şey almak zorunda değilsin — " +
            "istersen sadece bütçene bakarız, istersen burada bırakırız.",
          text,
        ),
      );
    }
    session.pendingPhoto = null;
    return base(
      "Tamam, ısrar etmiyorum. İstersen bütçene bakarız, istemezsen de buradayım.",
    );
  }

  // Bekleyen soruya yanıt
  const krediYaniti = answerPendingLoan(text, intent);
  if (krediYaniti) return krediYaniti;

  if (session.scenario === "product" && session.product && !session.confirmedAmount) {
    const a = session.product;
    // "yaklaşık 4.600 TL, doğru mu?" sorusunda onaylanacak tutar.
    const cozulen = resolveProductPrice(a);
    const oneri =
      a.needsClarification || !isTrustworthyPrice(cozulen)
        ? null
        : Math.round((cozulen!.min + cozulen!.max) / 2);
    const nezaket = courtesy(intent, oneri !== null);
    if (nezaket) return { ...productStep(), message: nezaket };
    if (intent === "affirm" && oneri) return decisionResponse(oneri, "product");
    if (a.needsClarification && a.clarificationField !== "price") {
      // Ad sorusuna gelen metni alana YAZMADAN önce ele (backend:
      // chat._guard_name_answer). Yoksa "SerpAPI ne bokuma yarıyor o zaman"
      // marka oluyor ve ürün adının parçası hâline geliyordu.
      if (readsAsUnknown(text)) {
        a.needsClarification = false;
        a.clarificationField = null;
        a.clarificationQuestion = null;
        return { ...productStep(), message: "Sorun değil, bu bilgi olmadan devam edelim." };
      }
      if (!readsAsName(text)) {
        session.rejectedNames = (session.rejectedNames ?? 0) + 1;
        if (session.rejectedNames >= 2) {
          a.needsClarification = false;
          a.clarificationField = null;
          a.clarificationQuestion = null;
          return {
            ...productStep(),
            message: "Adını geçelim, gerisini birlikte netleştirelim.",
          };
        }
        return {
          ...productStep(),
          message: "Bunu ad olarak kaydetmedim, yanlış anlamış olabilirim.",
        };
      }
      if (a.clarificationField === "brand") a.brand = text;
      else a.productName = text;
      // Marka yanıtı KİMLİĞİ kesinleştirir, fiyat tahminini değil. Fiyat
      // `resolveProductPrice` ile yeniden çözülür (backend: flow.refresh_product_price).
      a.confidence = a.brand && a.productName ? "high" : "medium";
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
      if (!readsAsName(text)) {
        return {
          ...vehicleStep(),
          message: "Bunu ad olarak kaydetmedim, yanlış anlamış olabilirim.",
        };
      }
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
    // Araç oturumu açıkken hiçbir dala uymayan metin genel sohbete düşüyordu ve
    // orada "bu konuda sana yardımcı olamam" cevabını alıyordu — canlı kayıttaki
    // (logs/limitini-sohbet-20260821-1412.json) hatanın demo tarafındaki eşi.
    // Sunucu tarafındaki karşılığı: chat._resume_open_session.
    return {
      ...vehicleStep(),
      message: "Sıfır mı 2. el mi seçmedin, 2. el üzerinden ilerliyorum.",
      condition: "used",
    };
  }

  // Genel sohbet
  if (intent === "knowledge_question") return base(knowledgeAnswer(text));
  if (intent === "affirm") {
    // Buraya yalnızca bekleyen soru YOKKEN gelinir; varsa `courtesy` yanıtladı.
    return base("Onayını aldım ama neyi onayladığımız net değil — neye bakalım?");
  }
  if (intent === "negate") return base("Anladım — neyi düzeltmem gerekiyor?");
  if (intent === "impulse") return base(IMPULSE_MESSAGE);
  if (intent === "thanks") return base(thanksMessage());
  if (intent === "limit_question") {
    // Rakamlar personadan türetilir; elle yazıldığında persona değişince
    // sessizce eskiyordu.
    const p = activeProfile();
    return base(
      address(`Kullanılabilir hazır limitin ${tl(p.availableLimit)} (toplam ${tl(p.totalLimit)}).\n`) +
      `Aylık ${tl(p.monthlyIncome)} gelirin var; gider ve mevcut taksitler sonrası ` +
      `${tl(p.disposableIncome)} nefes payı kalıyor.\n` +
      `Ön onaylı limit artırım kapasiten ${tl(p.maxLimitIncrease)}.`,
    );
  }
  if (intent === "greeting") {
    return base(
      `Merhaba ${activeProfile().firstName}! Ne almayı düşündüğünü yaz ya da ` +
      "fotoğrafını gönder; bütçene uyup uymadığına birlikte bakalım.",
    );
  }
  if (intent === "help") {
    return base(
      "Ürün, araç ya da mekân fotoğrafı gönder: ne olduğunu tanıyıp fiyatını " +
      "doğrular, bütçene uyup uymadığını hesaplarım. Limitini de sorabilirsin.",
    );
  }
  if (scenario) {
    const etiket = { product: "ürünün", vehicle: "aracın", restaurant: "mekânın" }[scenario];
    return { ...base(`Tamam — ${etiket} fotoğrafını yükleyebilirsin.`), scenario };
  }

  return base(
    "Bu konuda sana yardımcı olamam — ben harcama, bütçe ve limit tarafındayım. " +
      "Aklında bir alışveriş varsa hesabını birlikte çıkarabiliriz.",
  );
}
