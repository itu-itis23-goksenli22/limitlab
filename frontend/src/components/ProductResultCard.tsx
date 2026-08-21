import type { ProductAnalysis, ProductPriceRange } from "../types/contract";
import { isTrustworthyPrice } from "../types/contract";
import { ConfidenceChip } from "./ConfidenceChip";
import { RangeBar } from "./RangeBar";

/**
 * Fiyat aralığı `analysis.estimatedPrice*` alanından GELMEZ — o, modelin kendi
 * tahminidir ve canlı kayıtta 1.500 TL'lik ayakkabıyı "600-1.200 TL" gösteren
 * kaynaktı. Gösterilen aralık emsal ilanlardan çözülür ve dayanağı zayıfsa
 * (`basis === "category"`) hiç gösterilmez: "bir spor ayakkabının" aralığı bu
 * ayakkabının fiyatı değildir.
 */
export function ProductResultCard({
  analysis,
  price = null,
}: {
  analysis: ProductAnalysis;
  price?: ProductPriceRange | null;
}) {
  const urun = [analysis.brand, analysis.productName].filter(Boolean).join(" ");
  const fiyatVar = isTrustworthyPrice(price);
  const emsal = fiyatVar && price!.basis === "market";

  return (
    <div className="card">
      <div className="card__head">
        <span className="card__title">{urun || "Ürün tanınamadı"}</span>
        {/* Tanıma güveni karar rozetinden (.badge) daha sessiz olmalı — ikisi
            farklı şeyler söylüyor. Bkz. ConfidenceChip. */}
        <ConfidenceChip level={analysis.confidence} />
      </div>

      {analysis.attributes.length > 0 && (
        <div className="chips chips--static">
          {analysis.attributes.map((a) => (
            <span key={a} className="tag">{a}</span>
          ))}
        </div>
      )}

      {fiyatVar && (
        <RangeBar
          label={emsal ? "Satıştaki ilanlara göre" : "Tahmini fiyat aralığı"}
          min={price!.min}
          max={price!.max}
        />
      )}

      <p className="card__note">
        {!fiyatVar
          ? "Fiyatı senden öğrenmem gerekiyor."
          : emsal
            ? `${price!.sampleSize} benzer ilandan hesaplandı — birlikte doğrulayalım.`
            : "Tahmini aralıktır — birlikte doğrulayalım."}
      </p>
    </div>
  );
}
