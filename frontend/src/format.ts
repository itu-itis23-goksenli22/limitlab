/** Para ve aralık biçimlendirme yardımcıları. */

const TL = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 0 });
const TL_KURUS = new Intl.NumberFormat("tr-TR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export const formatTL = (value: number | null | undefined): string =>
  value == null ? "-" : `${TL.format(value)} TL`;

export const formatTLKurus = (value: number): string => `${TL_KURUS.format(value)} TL`;

/**
 * Oranları yüzde olarak yazar. %10'un altında tek ondalık kullanır: karar
 * gerekçelerindeki "%2,7" ile tablodaki değer aynı sayıyı göstersin diye
 * (toFixed(0) bunu "%3" yapıyordu).
 */
export const formatPct = (value: number | null | undefined): string => {
  if (value == null) return "-";
  const p = value * 100;
  const digits = Math.abs(p) < 10 ? 1 : 0;
  return `%${new Intl.NumberFormat("tr-TR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(p)}`;
};

export const formatRange = (low: number | null, high: number | null): string =>
  low == null || high == null ? "-" : `${TL.format(low)} – ${TL.format(high)} TL`;
