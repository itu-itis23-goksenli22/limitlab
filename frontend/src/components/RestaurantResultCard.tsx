import type { RestaurantAnalysis } from "../types/contract";
import { formatRange, formatTL } from "../format";
import { ConfidenceChip } from "./ConfidenceChip";

const VENUE_LABEL: Record<string, string> = {
  restaurant: "Restoran",
  cafe: "Kafe",
  bar: "Bar",
  street_food: "Ayaküstü",
  fine_dining: "Üst segment",
  unknown: "Bilinmiyor",
};

interface Props {
  analysis: RestaurantAnalysis;
  estimatedTotal: number | null;
}

export function RestaurantResultCard({ analysis, estimatedTotal }: Props) {
  const baslik = analysis.venueName ?? VENUE_LABEL[analysis.venueType];
  const aralikVar = analysis.perPersonMin != null && analysis.perPersonMax != null;

  return (
    <div className="card">
      <div className="card__head">
        <span className="card__title">
          {baslik}
          <span className="muted">
            {" · "}
            {VENUE_LABEL[analysis.venueType]}
            {analysis.district && ` · ${analysis.district}`}
          </span>
        </span>
        <ConfidenceChip level={analysis.confidence} />
      </div>

      {analysis.clues.length > 0 && (
        <div className="chips chips--static">
          {analysis.clues.map((c) => (
            <span key={c} className="tag">{c}</span>
          ))}
        </div>
      )}

      <dl className="pricelist">
        {aralikVar && (
          <div className="pricelist__row">
            <dt>Kişi başı</dt>
            <dd>{formatRange(analysis.perPersonMin, analysis.perPersonMax)}</dd>
          </div>
        )}
        {analysis.peopleCount != null && (
          <div className="pricelist__row">
            <dt>Kişi sayısı</dt>
            <dd>{analysis.peopleCount}</dd>
          </div>
        )}
        {estimatedTotal != null && (
          <div className="pricelist__row">
            <dt>Tahmini toplam</dt>
            <dd>{formatTL(estimatedTotal)}</dd>
          </div>
        )}
      </dl>

      <p className="card__note">Tahmini aralıktır — birlikte doğrulayalım.</p>
    </div>
  );
}
