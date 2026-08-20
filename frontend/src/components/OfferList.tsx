import type { Offer, OfferAction, OfferType } from "../types/contract";
import { formatTL, formatTLKurus } from "../format";

interface Props {
  offers: Offer[];
  outcome: { type: OfferType; action: OfferAction } | null;
  disabled?: boolean;
  onDecide: (offer: Offer, action: OfferAction) => void;
}

/**
 * Teklif kartları. Taksit seçenekleri ayrı teklif değil, seçilen teklifin vade
 * varyantlarıdır; bu yüzden kabul/ret düğmeleri yalnızca asıl teklifte olur.
 *
 * Kullanıcı kabul edebilir, reddedebilir veya hiç yanıtlamayabilir — üçü de
 * geçerli sonuçtur, ısrar edilmez.
 */
export function OfferList({ offers, outcome, disabled, onDecide }: Props) {
  const primary = offers.filter((o) => o.type !== "installment");
  const installments = offers.filter((o) => o.type === "installment");

  return (
    <div className="offers">
      {primary.map((offer, index) => {
        const secildi = outcome?.type === offer.type;
        // Yalnızca ilk teklif öne çıkar: hepsi vurgulanınca hiçbiri vurgulanmıyor.
        const onerilen = index === 0;

        return (
          <div
            key={offer.type}
            className={`offer ${onerilen ? "offer--primary" : ""} ${secildi ? "offer--chosen" : ""}`}
          >
            {/* Tür etiketi kaldırıldı: başlık zaten aynı şeyi söylüyordu
                ("Hazır limit" rozeti + "Hazır limitini kullan" başlığı). */}
            <div className="offer__head">
              <p className="offer__title">{offer.title}</p>
              {offer.amount != null && (
                <span className="offer__amount">{formatTL(offer.amount)}</span>
              )}
            </div>

            <p className="offer__desc">{offer.description}</p>

            {!outcome && (
              <div className="offer__actions">
                <button
                  type="button"
                  className={`btn ${onerilen ? "btn--primary" : "btn--outline"}`}
                  disabled={disabled}
                  onClick={() => onDecide(offer, "accept")}
                >
                  Kabul et
                </button>
                <button
                  type="button"
                  className="btn"
                  disabled={disabled}
                  onClick={() => onDecide(offer, "reject")}
                >
                  İlgilenmiyorum
                </button>
              </div>
            )}

            {secildi && (
              <p className="offer__outcome">
                {outcome.action === "accept" ? "Kabul edildi" : "Kapatıldı"}
              </p>
            )}
          </div>
        );
      })}

      {installments.length > 0 && (
        /* Bir teklif değil, seçilen teklifin vade varyantları — bu yüzden
           kart yüzeyi değil, sessiz bir bilgi bloğu. */
        <div className="offer offer--info">
          <p className="offer__title">Vade seçenekleri</p>
          <dl className="pricelist">
            {installments.map((o) => (
              <div key={o.termMonths} className="pricelist__row">
                <dt>{o.termMonths} ay</dt>
                <dd>{o.monthlyPayment != null ? formatTLKurus(o.monthlyPayment) : "-"}</dd>
              </div>
            ))}
          </dl>
          <p className="card__note">
            Kısa vade daha az faiz demektir; sana en uygun olanı yukarıdaki teklifi
            kabul ederken seçebilirsin.
          </p>
        </div>
      )}
    </div>
  );
}
