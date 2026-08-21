import { formatRange } from "../format";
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
  //
  // Kural backend'de (models/vehicle.py `trustworthy`): gerçek veriye dayanmak
  // YETMİYOR, bandın çıpa olacak kadar dar olması da gerekiyor. Burada aynı
  // kural `basis` listesinden yeniden türetiliyordu ve genişlik denetimi
  // eklenince iki taraf ayrıştı.
  const guvenilir = price != null && price.trustworthy;
  const emsal = price?.basis === "market";
  // Gerçek veriye dayanan ama çıpa olamayacak kadar geniş bant. Genişlik,
  // `trustworthy`yi düşüren TEK sebep olduğu için buradan türetilebiliyor:
  // dayanak gerçek veri + güvenilir değil => bant geniş.
  const cokGenis = price != null && !price.trustworthy && price.basis !== "category";

  return (
    <div className="card">
      <div className="card__head">
        <span className="card__title">
          {arac
            ? `${analysis.modelYear ? `${analysis.modelYear} ` : ""}${arac} olarak tahmin edildi`
            : "Araç tanınamadı"}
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
          {emsal
            ? ` Aralık, satıştaki ${price.sampleSize} ilandan${
                price.modelYear ? ` (${price.modelYear} model)` : ""
              } türetildi.`
            : price.source === "gercek_ilan" && " Aralık gerçek ilan verisinden türetildi."}
        </p>
      )}

      {/* Bant gerçek veriden geliyor ama üst sınırı alt sınırın iki katından
          fazla. Böyle bir aralığı çizmek bilgi vermiyor, yalnızca kesinlik
          izlenimi bırakıyor — sayıyı saklamadan neden çizmediğimizi söylüyoruz. */}
      {cokGenis && price.usedMin != null && price.usedMax != null && (
        <p className="card__note">
          Elimdeki aralık ({formatRange(price.usedMin, price.usedMax)}) bu araç için
          çok geniş: modelin bütün üretim yıllarını kapsıyor. Çıpa diye göstermek
          yerine fiyatı sana soruyorum.
        </p>
      )}

      {/* Tablo satırının bilinen sınırı: yılı ayırmaz. Aynı model on yıl
          satılıyor ve bandın ağırlığını en eski kasalar veriyor — kart bunu
          söylemezse aralık "bu aracın fiyatı" gibi okunuyor. */}
      {guvenilir && price.basis === "model" && (
        <p className="card__note">
          Bu aralık modelin bütün üretim yıllarını kapsıyor; model yılına göre
          belirgin biçimde değişir.
        </p>
      )}

      {guvenilir && price.basis === "brand" && (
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
