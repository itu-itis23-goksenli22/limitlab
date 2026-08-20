interface Props {
  label: string;
  /** Mevcut oran, 0–1 (ör. taksit/gelir = 0.02). */
  ratio: number;
  /** Karar eşiği, 0–1 (ör. 0.30). */
  threshold: number;
}

/**
 * Eşik göstergesi: kararın NEDEN olumlu/olumsuz olduğunu görselleştirir.
 *
 * Çubuk 0'dan eşiğin %125'ine uzanır; eşik çizgisi sabittir. Dolgu eşiğin
 * altındaysa yeşil, üstündeyse kırmızı — "eşiğimiz %30" cümlesinin resmi.
 */
export function Gauge({ label, ratio, threshold }: Props) {
  const tavan = threshold * 1.25;
  const doluluk = Math.min(100, (ratio / tavan) * 100);
  const esikKonum = (threshold / tavan) * 100;
  const asildi = ratio > threshold;

  return (
    <div className="gauge">
      <div className="gauge__head">
        <span className="gauge__label">{label}</span>
        <span className={`gauge__value ${asildi ? "gauge__value--over" : ""}`}>
          %{(ratio * 100).toFixed(0)}
          <span className="muted"> / eşik %{(threshold * 100).toFixed(0)}</span>
        </span>
      </div>
      <div
        className="gauge__track"
        role="meter"
        aria-label={label}
        aria-valuenow={Math.round(ratio * 100)}
        aria-valuemax={Math.round(threshold * 100)}
      >
        <div
          className={`gauge__fill ${asildi ? "gauge__fill--over" : ""}`}
          style={{ width: `${doluluk}%` }}
        />
        <div className="gauge__threshold" style={{ left: `${esikKonum}%` }} />
      </div>
    </div>
  );
}
