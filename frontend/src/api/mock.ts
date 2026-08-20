/**
 * Backend olmadan çalışabilmek için mock adapter (VITE_USE_MOCK=true).
 * Kişi 1'in Kişi 2'yi beklemeden ilerleyebilmesi için var; kontrat birebir aynı.
 */

import type {
  ClarificationField,
  LoanOptionsResponse,
  LoanSimulation,
  OfferAction,
  OfferDecisionResponse,
  ProductAnalyzeResponse,
  ProductClarificationField,
  UserProfile,
  VehicleAnalyzeResponse,
  VehicleEvaluateResponse,
} from "../types/contract";

const MOCK_RATE = 0.0329;
const TERMS = [12, 24, 36, 48];

const delay = (ms = 600) => new Promise((r) => setTimeout(r, ms));

export async function mockAnalyze(file: File): Promise<VehicleAnalyzeResponse> {
  await delay();
  const bulanik = /blurry|bulanik/i.test(file.name);

  if (bulanik) {
    return {
      sessionId: "mock-session",
      analysis: {
        brand: null,
        model: null,
        vehicleCategory: "unknown",
        confidence: "low",
        needsClarification: true,
        clarificationField: "brand",
        clarificationQuestion:
          "Fotoğraf biraz bulanık çıkmış, aracın markasını yazar mısın?",
      },
      price: null,
      confirmedPrice: null,
      condition: null,
      message: "Fotoğraftaki aracı net olarak tanıyamadım. Bu tahminden emin değilim.",
      needsClarification: true,
      clarificationField: "brand",
      clarificationQuestion:
        "Fotoğraf biraz bulanık çıkmış, aracın markasını yazar mısın?",
    };
  }

  return {
    sessionId: "mock-session",
    analysis: {
      brand: "BMW",
      model: "3 Series",
      vehicleCategory: "sedan",
      confidence: "high",
      needsClarification: false,
      clarificationField: null,
      clarificationQuestion: null,
    },
    price: {
      newMin: 3_450_000,
      newMax: 4_250_000,
      usedMin: 1_600_000,
      usedMax: 3_200_000,
      currency: "TRY",
      source: "mock",
      basis: "model",
      productionEndedYear: null,
    },
    confirmedPrice: null,
    condition: null,
    message:
      "BMW 3 Series olarak tahmin edildi.\n" +
      "Sıfır fiyat aralığı: 3.450.000 TL – 4.250.000 TL\n" +
      "2. el fiyat aralığı: 1.600.000 TL – 3.200.000 TL\n" +
      "Bunlar tahmini aralıklardır.",
    needsClarification: true,
    clarificationField: "condition",
    clarificationQuestion: "Sıfır mı, ikinci el mi düşünüyorsun?",
  };
}

export async function mockClarify(
  field: ClarificationField,
  value: string,
): Promise<VehicleAnalyzeResponse> {
  await delay(400);
  const base = await mockAnalyze(new File([], "bmw.jpg"));

  if (field === "condition") {
    const sifir = value === "new";
    return {
      ...base,
      message: sifir
        ? "Sıfır BMW 3 Series için tahmini aralık: 3.450.000 TL – 4.250.000 TL.\nPeşinat ve vadeyi seçersen taksitini hesaplayabilirim."
        : "2. el BMW 3 Series için tahmini aralık: 1.600.000 TL – 3.200.000 TL.\nPeşinat ve vadeyi seçersen taksitini hesaplayabilirim.",
      needsClarification: false,
      clarificationField: null,
      clarificationQuestion: null,
    };
  }

  return { ...base, message: `Teşekkürler — ${value} olarak güncelledim.` };
}

function annuity(principal: number, rate: number, n: number): number {
  if (rate === 0) return principal / n;
  const growth = (1 + rate) ** n;
  return (principal * rate * growth) / (growth - 1);
}

function buildSimulation(
  vehiclePrice: number,
  downPayment: number,
  termMonths: number,
): LoanSimulation {
  const loanAmount = vehiclePrice - downPayment;
  const monthlyPayment = Math.round(annuity(loanAmount, MOCK_RATE, termMonths) * 100) / 100;
  const totalPayment = Math.round(monthlyPayment * termMonths * 100) / 100;
  return {
    vehiclePrice,
    downPayment,
    termMonths,
    loanAmount,
    monthlyPayment,
    totalPayment,
    totalInterest: Math.round((totalPayment - loanAmount) * 100) / 100,
    monthlyRate: MOCK_RATE,
    currency: "TRY",
  };
}

export async function mockLoanOptions(
  vehiclePrice: number,
  downPayment: number,
): Promise<LoanOptionsResponse> {
  await delay(300);
  return { options: TERMS.map((t) => buildSimulation(vehiclePrice, downPayment, t)) };
}


// --- Senaryo A: ürün ---------------------------------------------------

const MOCK_PROFILE: UserProfile = {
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

export async function mockProfile(): Promise<UserProfile> {
  await delay(200);
  return MOCK_PROFILE;
}

export async function mockProfiles(): Promise<UserProfile[]> {
  await delay(150);
  return [MOCK_PROFILE];
}

const MOCK_PRODUCT: ProductAnalyzeResponse = {
  sessionId: "mock-product-session",
  analysis: {
    category: "sneaker",
    brand: "Nike",
    productName: "Air Force 1",
    attributes: ["beyaz", "deri", "bilek altı"],
    estimatedPriceMin: 4000,
    estimatedPriceMax: 5200,
    confidence: "high",
    needsClarification: false,
    clarificationField: null,
    clarificationQuestion: null,
  },
  message:
    "Nike Air Force 1 olarak tanıdım.\n" +
    "Gördüklerim: beyaz, deri, bilek altı.\n" +
    "Tahmini fiyat aralığı: 4.000 TL – 5.200 TL.",
  needsClarification: true,
  clarificationField: "price",
  clarificationQuestion: "Nike Air Force 1 yaklaşık 4.600 TL, doğru mu?",
  suggestedPrice: 4600,
  decision: null,
};

export async function mockAnalyzeProduct(): Promise<ProductAnalyzeResponse> {
  await delay();
  return structuredClone(MOCK_PRODUCT);
}

export async function mockConfirmPrice(price: number): Promise<ProductAnalyzeResponse> {
  await delay(500);
  const affordable = price <= MOCK_PROFILE.availableLimit;
  const term = 3;
  const monthly = Math.round(annuity(price, MOCK_RATE, term) * 100) / 100;

  return {
    ...structuredClone(MOCK_PRODUCT),
    needsClarification: false,
    clarificationField: null,
    clarificationQuestion: null,
    suggestedPrice: price,
    message: affordable
      ? "Bu alışverişi rahatlıkla yapabilirsin."
      : "Bütçen uygun, ama mevcut limitin biraz yetersiz.",
    decision: {
      verdict: affordable ? "affordable" : "needs_limit_increase",
      headline: affordable
        ? "Bu alışverişi rahatlıkla yapabilirsin."
        : "Bütçen uygun, ama mevcut limitin biraz yetersiz.",
      reasons: [
        "Aylık 65.000 TL gelirin var; gider ve mevcut taksitler sonrası 20.500 TL nefes payı kalıyor.",
        affordable
          ? "Bu tutar kullanılabilir hazır limitinin içinde."
          : "Bu alışveriş için ek limit gerekiyor.",
      ],
      metrics: {
        requestedAmount: price,
        monthlyIncome: MOCK_PROFILE.monthlyIncome,
        disposableIncome: MOCK_PROFILE.disposableIncome,
        availableLimit: MOCK_PROFILE.availableLimit,
        selectedTermMonths: term,
        monthlyPayment: monthly,
        installmentToIncome: monthly / MOCK_PROFILE.monthlyIncome,
        dtiLimit: 0.5,
      installmentToIncomeLimit: 0.3,
      debtToIncome:
          (MOCK_PROFILE.existingMonthlyDebt + monthly) / MOCK_PROFILE.monthlyIncome,
      },
      offers: [
        {
          type: affordable ? "ready_limit" : "limit_increase",
          title: affordable ? "Hazır limitini kullan" : "Limitini artır",
          description: `${term} ayda öde, aylık ${Math.round(monthly).toLocaleString("tr-TR")} TL`,
          amount: price,
          termMonths: term,
          monthlyPayment: monthly,
        },
      ],
    },
  };
}

export async function mockClarifyProduct(
  field: ProductClarificationField,
  value: string,
): Promise<ProductAnalyzeResponse> {
  await delay(400);
  if (field === "price") return mockConfirmPrice(Number(value.replace(/\./g, "")));
  return structuredClone(MOCK_PRODUCT);
}

export async function mockDecideOffer(action: OfferAction): Promise<OfferDecisionResponse> {
  await delay(300);
  return {
    sessionId: "mock-product-session",
    action,
    message:
      action === "accept"
        ? "Harika — hazır limitini bu alışveriş için kullanıma hazırladım."
        : "Anlaşıldı, bu teklifi kapatıyorum. Fikrin değişirse buradayım.",
  };
}

export async function mockEvaluateVehicle(
  vehiclePrice: number,
  downPayment: number,
): Promise<VehicleEvaluateResponse> {
  await delay(300);
  const kredi = vehiclePrice - downPayment;
  const taksit = Math.round(annuity(kredi, MOCK_RATE, 48) * 100) / 100;
  const uygun = taksit <= MOCK_PROFILE.monthlyIncome * 0.3;

  return {
    decision: {
      verdict: uygun ? "affordable" : "not_affordable",
      headline: uygun
        ? "Bu araç bütçene uyuyor."
        : "Bu aracı şu an rahat ödeyebileceğini söyleyemem.",
      reasons: [
        `Aylık ${MOCK_PROFILE.monthlyIncome.toLocaleString("tr-TR")} TL gelirin var.`,
        `Bu araç için ${kredi.toLocaleString("tr-TR")} TL kredi gerekiyor.`,
      ],
      metrics: {
        requestedAmount: kredi,
        monthlyIncome: MOCK_PROFILE.monthlyIncome,
        disposableIncome: MOCK_PROFILE.disposableIncome,
        availableLimit: MOCK_PROFILE.availableLimit,
        selectedTermMonths: uygun ? 48 : null,
        monthlyPayment: uygun ? taksit : null,
        installmentToIncome: uygun ? taksit / MOCK_PROFILE.monthlyIncome : null,
        dtiLimit: 0.5,
      installmentToIncomeLimit: 0.3,
      debtToIncome: uygun
          ? (MOCK_PROFILE.existingMonthlyDebt + taksit) / MOCK_PROFILE.monthlyIncome
          : null,
      },
      offers: uygun
        ? [{
            type: "vehicle_loan", title: "Taşıt kredisi · 48 ay",
            description: `Aylık ${Math.round(taksit).toLocaleString("tr-TR")} TL`,
            amount: kredi, termMonths: 48, monthlyPayment: taksit,
          }]
        : [{
            type: "higher_down_payment", title: "Peşinatı artır",
            description: "Daha yüksek peşinatla bu araç bütçene uyar.",
            amount: null, termMonths: null, monthlyPayment: null,
          }],
    },
  };
}
