/**
 * Backend olmadan çalışabilmek için mock adapter (VITE_USE_MOCK=true).
 * Kişi 1'in Kişi 2'yi beklemeden ilerleyebilmesi için var; kontrat birebir aynı.
 */

import type {
  ClarificationField,
  LoanOptionsResponse,
  LoanSimulation,
  VehicleAnalyzeResponse,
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
    },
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
