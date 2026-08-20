import type { Confidence } from "../types/contract";

const LABEL: Record<Confidence, string> = {
  high: "Yüksek güven",
  medium: "Orta güven",
  low: "Düşük güven",
};

/**
 * Model güveni — tanımaya dair bir yan bilgi, kararın kendisi değil.
 * Bu yüzden karar rozetinden (.badge) kasıtlı olarak daha sessiz: renk
 * yalnızca küçük bir noktada, metin nötr.
 */
export function ConfidenceChip({ level }: { level: Confidence }) {
  return (
    <span className={`confidence confidence--${level}`}>
      <i className="confidence__dot" aria-hidden="true" />
      {LABEL[level]}
    </span>
  );
}
