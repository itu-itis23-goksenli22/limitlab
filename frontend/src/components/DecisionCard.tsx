import type { Decision } from "../types/contract";
import { formatTL, formatTLKurus } from "../format";
import { Gauge } from "./Gauge";

const VERDICT: Record<Decision["verdict"], { label: string; tone: string }> = {
  affordable: { label: "Uygun", tone: "high" },
  needs_limit_increase: { label: "Limit artırımı gerekli", tone: "medium" },
  not_affordable: { label: "Şimdilik uygun değil", tone: "low" },
};

/** Alabilirlik değerlendirmesi — kararın gerekçeleri her zaman gösterilir.
 *
 * Eşikler karar çıktısının metrics alanından gelir, sabit yazılmaz: .env'de
 * DTI_LIMIT değişince arayüzün yalan söylememesi için.
 */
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
      </dl>

      {(m.installmentToIncome != null || m.debtToIncome != null) && (
        <div className="gauges">
          {m.installmentToIncome != null && (
            <Gauge
              label="Taksit / gelir"
              ratio={m.installmentToIncome}
              threshold={m.installmentToIncomeLimit}
            />
          )}
          {m.debtToIncome != null && (
            <Gauge label="Toplam borç / gelir" ratio={m.debtToIncome} threshold={m.dtiLimit} />
          )}
        </div>
      )}
    </div>
  );
}
