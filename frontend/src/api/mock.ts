/**
 * Backend olmadan çalışabilmek için mock adapter (VITE_USE_MOCK=true).
 *
 * Sohbet akışının tamamı `demoChat.ts` üzerinden yürüyor; burada yalnızca
 * sohbet zarfının dışında kalan uçların (profil, taksit tablosu, taşıt kredisi
 * değerlendirmesi, teklif yanıtı) karşılıkları var. Eşikler ve demo profili
 * `demoEngine.ts` üzerinden contracts/decision-rules.json'dan gelir.
 */

import type {
  LoanOptionsResponse,
  LoanSimulation,
  OfferAction,
  OfferDecisionResponse,
  UserProfile,
  VehicleEvaluateResponse,
} from "../types/contract";
import {
  annuity,
  DEMO_PROFILE,
  DTI_LIMIT,
  INSTALLMENT_TO_INCOME_LIMIT,
  LOAN_TERMS,
  MONTHLY_RATE,
  round2,
} from "./demoEngine";

const delay = (ms = 600) => new Promise((r) => setTimeout(r, ms));

function buildSimulation(
  vehiclePrice: number,
  downPayment: number,
  termMonths: number,
): LoanSimulation {
  const loanAmount = vehiclePrice - downPayment;
  const monthlyPayment = round2(annuity(loanAmount, MONTHLY_RATE, termMonths));
  const totalPayment = round2(monthlyPayment * termMonths);
  return {
    vehiclePrice,
    downPayment,
    termMonths,
    loanAmount,
    monthlyPayment,
    totalPayment,
    totalInterest: round2(totalPayment - loanAmount),
    monthlyRate: MONTHLY_RATE,
    currency: "TRY",
  };
}

export async function mockLoanOptions(
  vehiclePrice: number,
  downPayment: number,
): Promise<LoanOptionsResponse> {
  await delay(300);
  return { options: LOAN_TERMS.map((t) => buildSimulation(vehiclePrice, downPayment, t)) };
}

export async function mockProfile(): Promise<UserProfile> {
  await delay(200);
  return DEMO_PROFILE;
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
  const enUzun = LOAN_TERMS[LOAN_TERMS.length - 1];
  const taksit = round2(annuity(kredi, MONTHLY_RATE, enUzun));
  const uygun = taksit <= DEMO_PROFILE.monthlyIncome * INSTALLMENT_TO_INCOME_LIMIT;

  return {
    decision: {
      verdict: uygun ? "affordable" : "not_affordable",
      headline: uygun
        ? "Bu araç bütçene uyuyor."
        : "Bu aracı şu an rahat ödeyebileceğini söyleyemem.",
      reasons: [
        `Aylık ${DEMO_PROFILE.monthlyIncome.toLocaleString("tr-TR")} TL gelirin var.`,
        `Bu araç için ${kredi.toLocaleString("tr-TR")} TL kredi gerekiyor.`,
      ],
      metrics: {
        requestedAmount: kredi,
        monthlyIncome: DEMO_PROFILE.monthlyIncome,
        disposableIncome: DEMO_PROFILE.disposableIncome,
        availableLimit: DEMO_PROFILE.availableLimit,
        selectedTermMonths: uygun ? enUzun : null,
        monthlyPayment: uygun ? taksit : null,
        installmentToIncome: uygun ? taksit / DEMO_PROFILE.monthlyIncome : null,
        debtToIncome: uygun
          ? (DEMO_PROFILE.existingMonthlyDebt + taksit) / DEMO_PROFILE.monthlyIncome
          : null,
        dtiLimit: DTI_LIMIT,
        installmentToIncomeLimit: INSTALLMENT_TO_INCOME_LIMIT,
      },
      offers: uygun
        ? [{
            type: "vehicle_loan", title: `Taşıt kredisi · ${enUzun} ay`,
            description: `Aylık ${Math.round(taksit).toLocaleString("tr-TR")} TL`,
            amount: kredi, termMonths: enUzun, monthlyPayment: taksit,
          }]
        : [{
            type: "higher_down_payment", title: "Peşinatı artır",
            description: "Daha yüksek peşinatla bu araç bütçene uyar.",
            amount: null, termMonths: null, monthlyPayment: null,
          }],
    },
  };
}
