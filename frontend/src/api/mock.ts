/**
 * Backend olmadan çalışabilmek için mock adapter (VITE_USE_MOCK=true).
 * Kişi 1'in Kişi 2'yi beklemeden ilerleyebilmesi için var; kontrat birebir aynı.
 */

import type {
  LoanOptionsResponse,
  LoanSimulation,
  OfferAction,
  OfferDecisionResponse,
  UserProfile,
  VehicleEvaluateResponse,
} from "../types/contract";

const MOCK_RATE = 0.0329;
const TERMS = [12, 24, 36, 48];

const delay = (ms = 600) => new Promise((r) => setTimeout(r, ms));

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
