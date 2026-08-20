import { useEffect, useMemo, useState } from "react";
import { evaluateVehicle, fetchLoanOptions } from "../api/client";
import { formatTL, formatTLKurus } from "../format";
import { DecisionCard } from "./DecisionCard";
import { TermCurve } from "./TermCurve";
import type {
  Decision,
  LoanSimulation,
  PriceRange,
  VehicleCondition,
} from "../types/contract";

interface Props {
  price: PriceRange;
  condition: VehicleCondition;
}

/** Peşinat + vade seçimiyle taşıt kredisi taksitini gösterir (Kişi 4'ün servisi). */
export function LoanSimulatorCard({ price, condition }: Props) {
  const vehiclePrice = useMemo(() => {
    const [min, max] =
      condition === "new" ? [price.newMin, price.newMax] : [price.usedMin, price.usedMax];
    if (min == null || max == null) return 0;
    return Math.round((min + max) / 2);
  }, [price, condition]);

  const [downPayment, setDownPayment] = useState(() => Math.round(vehiclePrice * 0.3));
  const [options, setOptions] = useState<LoanSimulation[]>([]);
  const [decision, setDecision] = useState<Decision | null>(null);
  const [selectedTerm, setSelectedTerm] = useState(36);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (vehiclePrice <= 0) return;
    let cancelled = false;

    setLoading(true);
    setError(null);
    // Taksit tablosu ve alabilirlik birlikte: peşinat değiştikçe karar da güncellenir.
    Promise.all([
      fetchLoanOptions(vehiclePrice, downPayment),
      evaluateVehicle(vehiclePrice, downPayment),
    ])
      .then(([taksitler, karar]) => {
        if (cancelled) return;
        setOptions(taksitler.options);
        setDecision(karar.decision);
      })
      .catch((err: Error) => !cancelled && setError(err.message))
      .finally(() => !cancelled && setLoading(false));

    return () => {
      cancelled = true;
    };
  }, [vehiclePrice, downPayment]);

  const selected = options.find((o) => o.termMonths === selectedTerm);

  return (
    <div className="card">
      <div className="card__head">
        <span className="card__title">Taşıt kredisi simülasyonu</span>
      </div>

      <div className="field">
        <label htmlFor="vehiclePrice">Araç fiyatı (aralık ortası)</label>
        <output id="vehiclePrice" className="field__static">{formatTL(vehiclePrice)}</output>
      </div>

      <div className="field">
        <label htmlFor="downPayment">Peşinat</label>
        <input
          id="downPayment"
          type="number"
          min={0}
          max={vehiclePrice - 1}
          step={10000}
          value={downPayment}
          onChange={(e) => {
            // Fiyattan büyük peşinat anlamsız; kutuda kıstır ki 422 turuna girmesin.
            const ham = Number(e.target.value) || 0;
            setDownPayment(Math.max(0, Math.min(ham, vehiclePrice - 1)));
          }}
        />
      </div>

      <div className="field">
        <span className="field__label">Vade</span>
        <div className="chips">
          {options.map((o) => (
            <button
              key={o.termMonths}
              type="button"
              className={`chip ${o.termMonths === selectedTerm ? "chip--active" : ""}`}
              onClick={() => setSelectedTerm(o.termMonths)}
            >
              {o.termMonths} ay
            </button>
          ))}
        </div>
      </div>

      {options.length > 1 && (
        <TermCurve
          options={options}
          selectedTerm={selectedTerm}
          onSelect={setSelectedTerm}
        />
      )}

      {loading && <p className="card__note">Hesaplanıyor…</p>}
      {error && <p className="card__error">{error}</p>}

      {selected && (
        <>
          <div className="result">
            <span className="result__label">Aylık taksit</span>
            <strong className="result__value">{formatTLKurus(selected.monthlyPayment)}</strong>
          </div>
          <dl className="pricelist">
            <div className="pricelist__row">
              <dt>Kredi tutarı</dt>
              <dd>{formatTL(selected.loanAmount)}</dd>
            </div>
            <div className="pricelist__row">
              <dt>Toplam geri ödeme</dt>
              <dd>{formatTL(selected.totalPayment)}</dd>
            </div>
            <div className="pricelist__row">
              <dt>Toplam faiz</dt>
              <dd>{formatTL(selected.totalInterest)}</dd>
            </div>
          </dl>
          <p className="card__note">
            Aylık %{(selected.monthlyRate * 100).toFixed(2)} sabit oran üzerinden hesaplanmıştır.
            Örnek simülasyondur; vergiler dahil değildir ve bağlayıcı teklif oluşturmaz.
          </p>
        </>
      )}

      {decision && <DecisionCard decision={decision} />}
    </div>
  );
}
