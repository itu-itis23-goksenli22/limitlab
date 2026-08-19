import type { ProductAnalysis } from "../types/contract";
import { formatRange } from "../format";

const CONFIDENCE_LABEL: Record<string, string> = {
  high: "Yüksek güven",
  medium: "Orta güven",
  low: "Düşük güven",
};

export function ProductResultCard({ analysis }: { analysis: ProductAnalysis }) {
  const urun = [analysis.brand, analysis.productName].filter(Boolean).join(" ");
  const fiyatVar = analysis.estimatedPriceMin != null && analysis.estimatedPriceMax != null;

  return (
    <div className="card">
      <div className="card__head">
        <span className="card__title">{urun || "Ürün tanınamadı"}</span>
        <span className={`badge badge--${analysis.confidence}`}>
          {CONFIDENCE_LABEL[analysis.confidence]}
        </span>
      </div>

      {analysis.attributes.length > 0 && (
        <div className="chips chips--static">
          {analysis.attributes.map((a) => (
            <span key={a} className="tag">{a}</span>
          ))}
        </div>
      )}

      {fiyatVar && (
        <dl className="pricelist">
          <div className="pricelist__row">
            <dt>Tahmini fiyat</dt>
            <dd>{formatRange(analysis.estimatedPriceMin, analysis.estimatedPriceMax)}</dd>
          </div>
        </dl>
      )}

      <p className="card__note">
        {fiyatVar
          ? "Tahmini aralıktır — birlikte doğrulayalım."
          : "Fiyatı senden öğrenmem gerekiyor."}
      </p>
    </div>
  );
}
