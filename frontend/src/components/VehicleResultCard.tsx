import type { PriceRange, VehicleAnalysis } from "../types/contract";
import { formatRange } from "../format";
import { ConfidenceChip } from "./ConfidenceChip";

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
        <ConfidenceChip level={analysis.confidence} />
      </div>

      {/*
        Fiyat tablosu YALNIZCA bu model için gerçek verimiz varsa çizilir.
        basis="category" gövde tipinden kaba bir tahmindir; onu bu aracın fiyatı
        gibi göstermek Murat 131'e "sıfır 1.800.000 TL" dedirtiyordu. O durumda
        asistan zaten kullanıcıya fiyatı soruyor.
      */}
      {price?.basis === "model" && (
        <>
          <dl className="pricelist">
            {price.newMin != null ? (
              <div className="pricelist__row">
                <dt>Sıfır</dt>
                <dd>{formatRange(price.newMin, price.newMax)}</dd>
              </div>
            ) : (
              price.productionEndedYear != null && (
                <div className="pricelist__row">
                  <dt>Sıfır</dt>
                  <dd className="muted">{price.productionEndedYear}'de üretimden kalktı</dd>
                </div>
              )
            )}
            {price.usedMin != null && (
              <div className="pricelist__row">
                <dt>2. el</dt>
                <dd>{formatRange(price.usedMin, price.usedMax)}</dd>
              </div>
            )}
          </dl>
          <p className="card__note">Fiyatlar tahmini aralıktır, kesin teklif değildir.</p>
        </>
      )}

      {price?.basis === "category" && (
        <p className="card__note">
          Bu model için fiyat verim yok — tahmin uydurmak yerine sana soruyorum.
        </p>
      )}
    </div>
  );
}
