import type { PriceRange, VehicleAnalysis } from "../types/contract";
import { ConfidenceChip } from "./ConfidenceChip";
import { RangeBar } from "./RangeBar";

interface Props {
  analysis: VehicleAnalysis;
  price: PriceRange | null;
}

/** Analiz sonucu kartı — İlk task hedefi: "BMW 3 Series olarak tahmin edildi". */
export function VehicleResultCard({ analysis, price }: Props) {
  const arac = [analysis.brand, analysis.model].filter(Boolean).join(" ");
  // Fiyat YALNIZCA bu model için gerçek verimiz varsa çizilir. basis="category"
  // gövde tipinden kaba bir tahmindir; onu bu aracın fiyatı gibi göstermek
  // Murat 131'e "sıfır 1.800.000 TL" dedirtiyordu. O durumda asistan zaten
  // kullanıcıya fiyatı soruyor.
  // Gösterilebilir = gerçek veriye dayanıyor (tam model ya da marka aralığı).
  const guvenilir = price?.basis === "model" || price?.basis === "brand";

  return (
    <div className="card">
      <div className="card__head">
        <span className="card__title">
          {arac ? `${arac} olarak tahmin edildi` : "Araç tanınamadı"}
        </span>
        {/* Tanıma güveni fiyat hakkında bir şey söylemez; karar rozetinden
            (.badge) kasıtlı olarak daha sessiz. */}
        <ConfidenceChip level={analysis.confidence} />
      </div>

      {guvenilir && price.newMin != null && price.newMax != null && (
        <RangeBar label="Sıfır" min={price.newMin} max={price.newMax} />
      )}
      {guvenilir && price.newMin == null && price.productionEndedYear != null && (
        <p className="card__note">
          Bu model {price.productionEndedYear} yılında üretimden kalkmış, sıfırı bulunmuyor.
        </p>
      )}
      {guvenilir && price.usedMin != null && price.usedMax != null && (
        <RangeBar label="2. el" min={price.usedMin} max={price.usedMax} />
      )}

      {guvenilir && (
        <p className="card__note">
          Fiyatlar tahmini aralıktır, kesin teklif değildir.
          {price.source === "gercek_ilan" && " Aralık gerçek ilan verisinden türetildi."}
        </p>
      )}

      {price?.basis === "brand" && (
        <p className="card__note">
          Bu modeli tabloda bulamadım; aralık markanın genel ilan dağılımından.
          Model bazında değişir, o yüzden fiyatı senden alıyorum.
        </p>
      )}

      {price?.basis === "category" && (
        <p className="card__note">
          Bu model için fiyat verim yok — tahmin uydurmak yerine sana soruyorum.
        </p>
      )}
    </div>
  );
}
