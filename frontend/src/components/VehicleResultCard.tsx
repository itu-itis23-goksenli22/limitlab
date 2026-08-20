import type { PriceRange, VehicleAnalysis } from "../types/contract";
import { RangeBar } from "./RangeBar";

const CONFIDENCE_LABEL: Record<string, string> = {
  high: "Yüksek güven",
  medium: "Orta güven",
  low: "Düşük güven",
};

interface Props {
  analysis: VehicleAnalysis;
  price: PriceRange | null;
}

/** Analiz sonucu kartı — İlk task hedefi: "BMW 3 Series olarak tahmin edildi". */
export function VehicleResultCard({ analysis, price }: Props) {
  const arac = [analysis.brand, analysis.model].filter(Boolean).join(" ");

  return (
    <div className="card">
      <div className="card__head">
        <span className="card__title">
          {arac ? `${arac} olarak tahmin edildi` : "Araç tanınamadı"}
        </span>
        <span className={`badge badge--${analysis.confidence}`}>
          {CONFIDENCE_LABEL[analysis.confidence]}
        </span>
      </div>

      {price && price.newMin != null && price.newMax != null && (
        <RangeBar label="Sıfır" min={price.newMin} max={price.newMax} />
      )}
      {price && price.usedMin != null && price.usedMax != null && (
        <RangeBar label="2. el" min={price.usedMin} max={price.usedMax} />
      )}

      {price && (
        <p className="card__note">
          Fiyatlar tahmini aralıktır, kesin teklif değildir.
        </p>
      )}
    </div>
  );
}
