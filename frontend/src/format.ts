/** Para ve aralık biçimlendirme yardımcıları. */

const TL = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 0 });
const TL_KURUS = new Intl.NumberFormat("tr-TR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export const formatTL = (value: number | null | undefined): string =>
  value == null ? "-" : `${TL.format(value)} TL`;

export const formatTLKurus = (value: number): string => `${TL_KURUS.format(value)} TL`;

export const formatRange = (low: number | null, high: number | null): string =>
  low == null || high == null ? "-" : `${TL.format(low)} – ${TL.format(high)} TL`;
