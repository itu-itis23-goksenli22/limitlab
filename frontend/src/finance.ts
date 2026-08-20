import type { LoanSimulation } from "./types/contract";

/**
 * Eşit taksitli (anüite) ödeme — backend'deki formülün birebir karşılığı.
 *
 * Daha önce yalnızca demoEngine içinde tanımlıydı; arayüzün de aynı hesabı
 * yapması gerekince ortak yere alındı. demoEngine, mock ve arayüz üçü de
 * buradan alır — ayrı kopyalar sessizce birbirinden ayrılmasın diye.
 */
export function annuity(principal: number, rate: number, months: number): number {
  if (months <= 0) return 0;
  if (rate === 0) return principal / months;
  const growth = (1 + rate) ** months;
  return (principal * rate * growth) / (growth - 1);
}

const round2 = (v: number) => Math.round(v * 100) / 100;

/**
 * Sunucu yanıtıyla aynı şekli üreten yerel hesap.
 *
 * Peşinat değiştiği anda ekrandaki sayıların oynaması için kullanılır; oran
 * sunucudan öğrenilir, dolayısıyla sonuç sunucununkiyle aynı çıkar. Yanıt
 * gelince yerini kesin değere bırakır.
 */
export function simulateLoan(
  vehiclePrice: number,
  downPayment: number,
  termMonths: number,
  monthlyRate: number,
  currency: string,
): LoanSimulation {
  const loanAmount = Math.max(vehiclePrice - downPayment, 0);
  const monthlyPayment = round2(annuity(loanAmount, monthlyRate, termMonths));
  const totalPayment = round2(monthlyPayment * termMonths);
  return {
    vehiclePrice,
    downPayment,
    termMonths,
    loanAmount,
    monthlyPayment,
    totalPayment,
    totalInterest: round2(totalPayment - loanAmount),
    monthlyRate,
    currency,
  };
}
