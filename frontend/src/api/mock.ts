/**
 * Backend olmadan çalışabilmek için mock adapter (VITE_USE_MOCK=true).
 * Kişi 1'in Kişi 2'yi beklemeden ilerleyebilmesi için var; kontrat birebir aynı.
 */

import rules from "@contracts/decision-rules.json";
import type {
  LoanOptionsResponse,
  LoanSimulation,
  OfferAction,
  OfferDecisionResponse,
  UserProfile,
  VehicleEvaluateResponse,
} from "../types/contract";
import { annuity } from "../finance";
import { DEMO_PROFILES, activeProfile } from "./demoEngine";

// Eşikler ve oran tek kaynaktan: contracts/decision-rules.json. Burası uzun süre
// kendi kopyasını taşıdı (MOCK_RATE = 0.0329) ve araç simülatörü, aynı oturumdaki
// diğer her yüzeyden %32 daha yüksek faizle çalışıyordu.
const MOCK_RATE = rules.loan.monthlyRate;
const TERMS = rules.loan.termOptions;
const DTI_LIMIT = rules.thresholds.dtiLimit;
const INSTALLMENT_TO_INCOME_LIMIT = rules.thresholds.installmentToIncomeLimit;

const delay = (ms = 600) => new Promise((r) => setTimeout(r, ms));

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

export async function mockProfile(): Promise<UserProfile> {
  await delay(200);
  // Seçili persona: canlı moddaki `?profileId=` karşılığı. Sabit varsayılanı
  // dönüyordu, yani mock modda persona seçmek başlıktaki limitleri de sohbetin
  // hitap ettiği adı da değiştirmiyordu.
  return activeProfile();
}

export async function mockProfiles(): Promise<UserProfile[]> {
  await delay(150);
  // Tek elemanlı liste dönüyordu; App.tsx persona seçicisini `profiles.length > 1`
  // şartına bağladığı için personaların tamamı demo yapısında görünmüyordu.
  return DEMO_PROFILES;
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
  const uygun = taksit <= activeProfile().monthlyIncome * INSTALLMENT_TO_INCOME_LIMIT;

  return {
    decision: {
      verdict: uygun ? "affordable" : "not_affordable",
      headline: uygun
        ? "Bu araç bütçene uyuyor."
        : "Bu aracı şu an rahat ödeyebileceğini söyleyemem.",
      reasons: [
        `Aylık ${activeProfile().monthlyIncome.toLocaleString("tr-TR")} TL gelirin var.`,
        `Bu araç için ${kredi.toLocaleString("tr-TR")} TL kredi gerekiyor.`,
      ],
      metrics: {
        requestedAmount: kredi,
        monthlyIncome: activeProfile().monthlyIncome,
        disposableIncome: activeProfile().disposableIncome,
        availableLimit: activeProfile().availableLimit,
        selectedTermMonths: uygun ? 48 : null,
        monthlyPayment: uygun ? taksit : null,
        installmentToIncome: uygun ? taksit / activeProfile().monthlyIncome : null,
        dtiLimit: DTI_LIMIT,
        installmentToIncomeLimit: INSTALLMENT_TO_INCOME_LIMIT,
        debtToIncome: uygun
          ? (activeProfile().existingMonthlyDebt + taksit) / activeProfile().monthlyIncome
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
