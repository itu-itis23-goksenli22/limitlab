/**
 * Paylaşılabilir demo motoru — backend olmadan çalışır.
 *
 * `VITE_USE_MOCK=true` ile derlendiğinde bütün sohbet buradan yürür: niyet
 * tespiti, senaryo yönlendirme, clarification akışı ve karar motoru.
 *
 * Backend'deki kuralların TypeScript karşılığıdır; eşikler ve formüller birebir
 * aynıdır (`decision_service.py`, `intent_service.py`, `loan_service.py`).
 * Amaç sunum/demo — gerçek model çağrısı yoktur, analizler hazır senaryolardır.
 */

import type { Decision, Offer, UserProfile } from "../types/contract";

// --- Sabitler (backend config.py ile aynı) ------------------------------

const MONTHLY_RATE = 0.0249; // Yapı Kredi taşıt bandının üst ucu (bkz. docs/arastirma.md)
const RETAIL_TERMS = [3, 6, 9, 12];
const DTI_LIMIT = 0.5;
const INSTALLMENT_TO_INCOME_LIMIT = 0.3;
const SAVINGS_RATE = 0.3;

export const DEMO_PROFILE: UserProfile = {
  profileId: "orta",
  displayName: "Orta Gelir",
  monthlyIncome: 65_000,
  monthlyExpenses: 38_000,
  existingMonthlyDebt: 6_500,
  totalLimit: 50_000,
  availableLimit: 32_000,
  maxLimitIncrease: 25_000,
  disposableIncome: 20_500,
};

const tl = (v: number) => `${Math.round(v).toLocaleString("tr-TR")} TL`;
const pct = (v: number) => `%${Math.round(v * 100)}`;
const range = (a: number, b: number) =>
  `${Math.round(a).toLocaleString("tr-TR")} TL – ${Math.round(b).toLocaleString("tr-TR")} TL`;

// --- Kredi (loan_service.py) --------------------------------------------

function annuity(principal: number, rate: number, months: number): number {
  if (rate === 0) return principal / months;
  const growth = (1 + rate) ** months;
  return (principal * rate * growth) / (growth - 1);
}

const round2 = (v: number) => Math.round(v * 100) / 100;

// --- Karar motoru (decision_service.py) ---------------------------------

interface TermFit {
  term: number;
  payment: number;
  installmentToIncome: number;
  dti: number;
}

function fits(amount: number, term: number): TermFit | null {
  const payment = round2(annuity(amount, MONTHLY_RATE, term));
  const p = DEMO_PROFILE;
  const installmentToIncome = payment / p.monthlyIncome;
  const dti = (p.existingMonthlyDebt + payment) / p.monthlyIncome;

  if (installmentToIncome > INSTALLMENT_TO_INCOME_LIMIT) return null;
  if (dti > DTI_LIMIT) return null;
  if (p.disposableIncome - payment <= 0) return null;

  return { term, payment, installmentToIncome, dti };
}

const BUDGET_LINE =
  `Aylık ${tl(DEMO_PROFILE.monthlyIncome)} gelirin var; gider ve mevcut taksitler ` +
  `sonrası ${tl(DEMO_PROFILE.disposableIncome)} nefes payı kalıyor.`;

function metrics(amount: number, best: TermFit | null) {
  return {
    requestedAmount: amount,
    monthlyIncome: DEMO_PROFILE.monthlyIncome,
    disposableIncome: DEMO_PROFILE.disposableIncome,
    availableLimit: DEMO_PROFILE.availableLimit,
    selectedTermMonths: best?.term ?? null,
    monthlyPayment: best?.payment ?? null,
    installmentToIncome: best?.installmentToIncome ?? null,
    debtToIncome: best?.dti ?? null,
  };
}

function savingsOffer(amount: number): Offer {
  const monthly = Math.max(DEMO_PROFILE.disposableIncome, 0) * SAVINGS_RATE;
  if (monthly <= 0) {
    return {
      type: "savings_plan",
      title: "Önce bütçene bakalım",
      description:
        "Şu anki gelir-gider dengende birikim için pay kalmıyor. İstersen harcamalarını birlikte gözden geçirelim.",
      amount: null, termMonths: null, monthlyPayment: null,
    };
  }
  const months = Math.ceil(amount / monthly);
  return {
    type: "savings_plan",
    title: "Birikim planı",
    description: `Ayda ${tl(monthly)} kenara koyarsan yaklaşık ${months} ayda ${tl(amount)} biriktirirsin — faiz ödemeden.`,
    amount, termMonths: months, monthlyPayment: monthly,
  };
}

/** Perakende alabilirlik — hazır limit / limit artırımı / birikim planı. */
export function evaluateAffordability(amount: number): Decision {
  const all = RETAIL_TERMS.map((t) => fits(amount, t)).filter(Boolean) as TermFit[];
  const best = all[0] ?? null;
  const p = DEMO_PROFILE;
  const capacity = p.availableLimit + p.maxLimitIncrease;

  if (!best) {
    return {
      verdict: "not_affordable",
      headline: "Bu alışverişi şu an rahat ödeyebileceğini söyleyemem.",
      reasons: [
        BUDGET_LINE,
        `En uzun vadede bile taksit/gelir oranı ${pct(INSTALLMENT_TO_INCOME_LIMIT)} eşiğini veya kalan bütçe payını aşıyor.`,
        "Seni zorlayacak bir teklif sunmayı doğru bulmuyorum.",
      ],
      metrics: metrics(amount, null),
      offers: [savingsOffer(amount)],
    };
  }

  if (amount > capacity) {
    return {
      verdict: "not_affordable",
      headline: "Bütçen uygun ama limitin bu tutara yetmiyor.",
      reasons: [
        BUDGET_LINE,
        `Kullanılabilir limitin ${tl(p.availableLimit)}, ön onaylı artırımla birlikte ${tl(capacity)}'ye çıkıyor.`,
        `Talep edilen tutar ${tl(amount)}.`,
      ],
      metrics: metrics(amount, best),
      offers: [savingsOffer(amount)],
    };
  }

  const installmentOffers: Offer[] = all.map((f) => ({
    type: "installment",
    title: `${f.term} ay taksit`,
    description: `Aylık ${tl(f.payment)}`,
    amount, termMonths: f.term, monthlyPayment: f.payment,
  }));

  if (amount <= p.availableLimit) {
    return {
      verdict: "affordable",
      headline: "Bu alışverişi rahatlıkla yapabilirsin.",
      reasons: [
        BUDGET_LINE,
        `${tl(amount)} tutarı, ${tl(p.availableLimit)} kullanılabilir hazır limitinin içinde.`,
        `${best.term} ay vadede aylık ${tl(best.payment)} taksit; taksit/gelir oranı ${pct(best.installmentToIncome)} (eşiğimiz ${pct(INSTALLMENT_TO_INCOME_LIMIT)}).`,
      ],
      metrics: metrics(amount, best),
      offers: [
        {
          type: "ready_limit",
          title: "Hazır limitini kullan",
          description: `${tl(amount)} tutarı hazır limitinden karşıla, ${best.term} ayda öde.`,
          amount, termMonths: best.term, monthlyPayment: best.payment,
        },
        ...installmentOffers,
      ],
    };
  }

  const needed = amount - p.availableLimit;
  return {
    verdict: "needs_limit_increase",
    headline: "Bütçen uygun, ama mevcut limitin biraz yetersiz.",
    reasons: [
      BUDGET_LINE,
      `Kullanılabilir limitin ${tl(p.availableLimit)}; bu alışveriş için ${tl(needed)} ek limit gerekiyor.`,
      `Ön onaylı artırım kapasiten ${tl(p.maxLimitIncrease)}.`,
      `${best.term} ay vadede aylık ${tl(best.payment)} taksit; taksit/gelir oranı ${pct(best.installmentToIncome)}.`,
    ],
    metrics: metrics(amount, best),
    offers: [
      {
        type: "limit_increase",
        title: `Limitini ${tl(needed)} artır`,
        description: `Artırım sonrası ${tl(amount)} tutarını hazır limitinden karşılayabilirsin.`,
        amount: needed, termMonths: best.term, monthlyPayment: best.payment,
      },
      ...installmentOffers,
    ],
  };
}

// --- Niyet tespiti (intent_service.py) ----------------------------------

export type Intent =
  | "product" | "vehicle" | "restaurant" | "limit_question" | "greeting" | "help";

const KEYWORDS: Record<Intent, string[]> = {
  vehicle: ["araba", "arac", "otomobil", "oto", "tasit", "bmw", "mercedes", "audi",
            "toyota", "renault", "volkswagen", "fiat", "honda", "sifir km", "ikinci el", "2. el"],
  restaurant: ["restoran", "restaurant", "lokanta", "kafe", "cafe", "yemek", "hesap",
               "aksam yemegi", "kahvalti", "menu", "garson", "masa", "bar", "mekan"],
  product: ["ayakkabi", "sneaker", "bot", "canta", "saat", "telefon", "laptop",
            "bilgisayar", "kiyafet", "ceket", "urun", "magaza", "vitrin", "alisveris"],
  limit_question: ["limit", "butce", "harcayabilir", "gelirim", "borcum", "taksitim", "odeyebilir"],
  greeting: ["merhaba", "selam", "gunaydin", "iyi aksamlar", "hey"],
  help: ["yardim", "nasil calis", "ne yapabilir", "neler yapabilir"],
};

const PRIORITY: Intent[] = ["vehicle", "restaurant", "product", "limit_question", "help", "greeting"];

/** Türkçe aksanları sadeleştirir — "araç" da "arac" da eşleşsin. */
export function normalize(text: string): string {
  return text
    .toLocaleLowerCase("tr")
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/ı/g, "i").replace(/ğ/g, "g").replace(/ş/g, "s")
    .replace(/ö/g, "o").replace(/ü/g, "u").replace(/ç/g, "c");
}

export function detectIntent(text: string): Intent | null {
  if (!text.trim()) return null;
  const n = normalize(text);
  const matched = new Set<Intent>();
  (Object.keys(KEYWORDS) as Intent[]).forEach((intent) => {
    if (KEYWORDS[intent].some((k) => n.includes(normalize(k)))) matched.add(intent);
  });
  return PRIORITY.find((i) => matched.has(i)) ?? null;
}

export { tl, range, MONTHLY_RATE, RETAIL_TERMS };
