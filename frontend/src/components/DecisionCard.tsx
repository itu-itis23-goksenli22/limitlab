import type { Decision } from "../types/contract";
import { formatPct, formatTL, formatTLKurus } from "../format";

const VERDICT: Record<Decision["verdict"], { label: string; tone: string }> = {
  affordable: { label: "Uygun", tone: "high" },
  needs_limit_increase: { label: "Limit artırımı gerekli", tone: "medium" },
  not_affordable: { label: "Şimdilik uygun değil", tone: "low" },
};


/** Alabilirlik değerlendirmesi — kararın gerekçeleri her zaman gösterilir. */
export function DecisionCard({ decision }: { decision: Decision }) {
  const { label, tone } = VERDICT[decision.verdict];
  const m = decision.metrics;

  return (
    <div className="card">
      <div className="card__head">
        <span className="card__title">{decision.headline}</span>
        <span className={`badge badge--${tone}`}>{label}</span>
      </div>

      <ul className="reasons">
        {decision.reasons.map((reason) => (
          <li key={reason}>{reason}</li>
        ))}
      </ul>

      <dl className="pricelist">
        <div className="pricelist__row">
          <dt>Tutar</dt>
          <dd>{formatTL(m.requestedAmount)}</dd>
        </div>
        <div className="pricelist__row">
          <dt>Kullanılabilir limit</dt>
          <dd>{formatTL(m.availableLimit)}</dd>
        </div>
        {m.monthlyPayment != null && (
          <div className="pricelist__row">
            <dt>Aylık taksit ({m.selectedTermMonths} ay)</dt>
            <dd>{formatTLKurus(m.monthlyPayment)}</dd>
          </div>
        )}
        <div className="pricelist__row">
          <dt>Taksit / gelir</dt>
          <dd>
            {formatPct(m.installmentToIncome)}{" "}
            <span className="muted">· eşik {formatPct(m.installmentToIncomeLimit)}</span>
          </dd>
        </div>
        <div className="pricelist__row">
          <dt>Toplam borç / gelir</dt>
          <dd>
            {formatPct(m.debtToIncome)} <span className="muted">· eşik {formatPct(m.dtiLimit)}</span>
          </dd>
        </div>
      </dl>
    </div>
  );
}
