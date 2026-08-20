import type { Offer, OfferAction, OfferType } from "../types/contract";
import { formatTL, formatTLKurus } from "../format";

interface Props {
  offers: Offer[];
  outcome: { type: OfferType; action: OfferAction } | null;
  disabled?: boolean;
  onDecide: (offer: Offer, action: OfferAction) => void;
}

const OFFER_LABEL: Record<OfferType, string> = {
  ready_limit: "Hazır limit",
  limit_increase: "Limit artırımı",
  installment: "Taksit",
  savings_plan: "Birikim",
  personal_loan: "İhtiyaç kredisi",
  vehicle_loan: "Taşıt kredisi",
  higher_down_payment: "Peşinat",
  lower_price_range: "Alternatif",
};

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
      {primary.map((offer) => {
        const secildi = outcome?.type === offer.type;

        return (
          <div
            key={offer.type}
            className={`offer offer--primary ${secildi ? "offer--chosen" : ""}`}
          >
            <div className="offer__head">
              <span className="tag">{OFFER_LABEL[offer.type]}</span>
              {offer.amount != null && (
                <span className="offer__amount">{formatTL(offer.amount)}</span>
              )}
            </div>

            <p className="offer__title">{offer.title}</p>
            <p className="offer__desc">{offer.description}</p>

            {!outcome && (
              <div className="offer__actions">
                <button
                  type="button"
                  className="btn btn--primary"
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
        <div className="offer">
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
