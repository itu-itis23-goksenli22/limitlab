import { formatTL } from "../format";

interface Props {
  label: string;
  min: number;
  max: number;
  /** İşaretlenecek değer (ör. doğrulanan fiyat). Aralık dışıysa kenara kıstırılır. */
  marker?: number | null;
}

/**
 * Fiyat aralığı çubuğu.
 *
 * Tek sayı yerine aralık göstermek halüsinasyon yönetiminin arayüzdeki hali:
 * kullanıcı "tahmin bir bant" mesajını sayı okumadan görür.
 */
export function RangeBar({ label, min, max, marker }: Props) {
  const oran =
    marker == null || max <= min
      ? null
      : Math.min(97, Math.max(3, ((marker - min) / (max - min)) * 100));

  return (
    <div className="rangebar">
      <div className="rangebar__head">
        <span className="rangebar__label">{label}</span>
        {marker != null && <span className="rangebar__marker-value">{formatTL(marker)}</span>}
      </div>
      <div className="rangebar__track">
        <div className="rangebar__band" />
        {oran != null && <div className="rangebar__tick" style={{ left: `${oran}%` }} />}
      </div>
      <div className="rangebar__ends">
        <span>{formatTL(min)}</span>
        <span>{formatTL(max)}</span>
      </div>
    </div>
  );
}
