import { useEffect, useMemo, useState, type CSSProperties } from "react";
import { evaluateVehicle, fetchLoanOptions } from "../api/client";
import { simulateLoan } from "../finance";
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
  /** Kullanıcı fiyatı kendisi verdiyse hesap aralık ortasından değil bundan yürür. */
  confirmedPrice?: number | null;
}

/** Sunucuya gitmeden önceki bekleme (ms). Ekrandaki sayılar bunu beklemez. */
const DEBOUNCE_MS = 400;

const digitsOnly = (s: string) => s.replace(/\D/g, "");
const grup = new Intl.NumberFormat("tr-TR");

/** Peşinat + vade seçimiyle taşıt kredisi taksitini gösterir (Kişi 4'ün servisi). */
export function LoanSimulatorCard({ price, condition, confirmedPrice }: Props) {
  const vehiclePrice = useMemo(() => {
    if (confirmedPrice != null && confirmedPrice > 0) return Math.round(confirmedPrice);
    const [min, max] =
      condition === "new" ? [price.newMin, price.newMax] : [price.usedMin, price.usedMax];
    if (min == null || max == null) return 0;
    return Math.round((min + max) / 2);
  }, [price, condition, confirmedPrice]);

  // null = kullanıcı henüz dokunmadı. Böylece araç fiyatı değişince varsayılan
  // peşinat da onu takip ediyor; eskiden ilk render'daki değerde donup kalıyordu.
  const [istenenPesinat, setIstenenPesinat] = useState<number | null>(null);
  const [options, setOptions] = useState<LoanSimulation[]>([]);
  const [decision, setDecision] = useState<Decision | null>(null);
  const [selectedTerm, setSelectedTerm] = useState(36);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  /** Ekrandaki sunucu verisinin hangi girdilere ait olduğu. */
  const [sunucuAnahtari, setSunucuAnahtari] = useState<string | null>(null);
  const [duzenleniyor, setDuzenleniyor] = useState(false);
  const [taslak, setTaslak] = useState("");

  // Peşinat kredi tutarından büyük olamaz; backend aksi hâlde 422 döner.
  const enFazlaPesinat = Math.max(vehiclePrice - 1, 0);
  const downPayment = Math.min(
    Math.max(istenenPesinat ?? Math.round(vehiclePrice * 0.3), 0),
    enFazlaPesinat,
  );
  const oran = vehiclePrice > 0 ? downPayment / vehiclePrice : 0;
  const anahtar = `${vehiclePrice}|${downPayment}`;

  useEffect(() => {
    if (vehiclePrice <= 0) return;
    let cancelled = false;

    // Kullanıcı yazmayı bırakana kadar bekle: her tuş için iki istek gitmesin.
    const timer = setTimeout(() => {
      setPending(true);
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
          setSunucuAnahtari(`${vehiclePrice}|${downPayment}`);
        })
        .catch((err: Error) => !cancelled && setError(err.message))
        .finally(() => !cancelled && setPending(false));
    }, DEBOUNCE_MS);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [vehiclePrice, downPayment]);

  const vadeler = options.map((o) => o.termMonths);
  // Yapılandırmada seçili vade yoksa ilkine düş — kart boş kalmasın.
  const vade = vadeler.includes(selectedTerm) ? selectedTerm : (vadeler[0] ?? selectedTerm);
  const sunucuSatiri = options.find((o) => o.termMonths === vade);
  const guncel = sunucuAnahtari === anahtar;

  /**
   * Ekranda gösterilen hesap. Girdiler sunucu yanıtıyla eşleşiyorsa sunucunun
   * değeri; eşleşmiyorsa aynı oranla yapılan yerel hesap. Böylece kaydırıcıyı
   * sürüklerken sayılar anında oynuyor, yanıt gelince kesinleşiyor.
   */
  const gosterilen = useMemo<LoanSimulation | null>(() => {
    if (guncel && sunucuSatiri) return sunucuSatiri;
    const oranBilgisi = options[0];
    if (!oranBilgisi) return null;
    return simulateLoan(
      vehiclePrice,
      downPayment,
      vade,
      oranBilgisi.monthlyRate,
      oranBilgisi.currency,
    );
  }, [guncel, sunucuSatiri, options, vehiclePrice, downPayment, vade]);

  return (
    <div className="card">
      <div className="card__head">
        <span className="card__title">Taşıt kredisi simülasyonu</span>
      </div>

      <div className="field">
        <div className="field__row">
          <label htmlFor="vehiclePrice">
            {confirmedPrice != null ? "Araç fiyatı (senin verdiğin)" : "Araç fiyatı (aralık ortası)"}
          </label>
        </div>
        <output id="vehiclePrice" className="field__static">{formatTL(vehiclePrice)}</output>
      </div>

      <div className="field">
        <div className="field__row">
          <label htmlFor="downPayment">Peşinat</label>
          <span className="field__hint">
            %{Math.round(oran * 100)} · kredi {formatTL(vehiclePrice - downPayment)}
          </span>
        </div>

        {/* Odaktayken ham rakam (düzenlemesi kolay), odak dışındayken
            binlik ayraçlı (okuması kolay). */}
        <div className="amount">
          <input
            id="downPayment"
            className="amount__input"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            value={duzenleniyor ? taslak : grup.format(downPayment)}
            onFocus={() => {
              setTaslak(String(downPayment));
              setDuzenleniyor(true);
            }}
            onBlur={() => setDuzenleniyor(false)}
            onChange={(e) => {
              const d = digitsOnly(e.target.value);
              setTaslak(d);
              setIstenenPesinat(d === "" ? 0 : Number(d));
            }}
          />
          <span className="amount__suffix" aria-hidden="true">TL</span>
        </div>

        <input
          className="range"
          type="range"
          min={0}
          max={enFazlaPesinat}
          step={Math.max(1000, Math.round(vehiclePrice / 200))}
          value={downPayment}
          aria-label="Peşinat tutarı"
          onChange={(e) => setIstenenPesinat(Number(e.target.value))}
          style={
            {
              "--fill": `${enFazlaPesinat > 0 ? (downPayment / enFazlaPesinat) * 100 : 0}%`,
            } as CSSProperties
          }
        />
      </div>

      {vadeler.length > 0 && (
        <div className="field">
          <span className="field__label">Vade</span>
          <div className="chips">
            {options.map((o) => (
              <button
                key={o.termMonths}
                type="button"
                className={`chip ${o.termMonths === vade ? "chip--active" : ""}`}
                onClick={() => setSelectedTerm(o.termMonths)}
              >
                {o.termMonths} ay
              </button>
            ))}
          </div>
        </div>
      )}

      {error && <p className="card__error">{error}</p>}

      {gosterilen ? (
        <>
          <div className="result">
            <span className="result__label">
              Aylık taksit
              {pending && <span className="result__syncing" aria-label="güncelleniyor" />}
            </span>
            <strong className="result__value">{formatTLKurus(gosterilen.monthlyPayment)}</strong>
          </div>
          <dl className="pricelist">
            <div className="pricelist__row">
              <dt>Kredi tutarı</dt>
              <dd>{formatTL(gosterilen.loanAmount)}</dd>
            </div>
            <div className="pricelist__row">
              <dt>Toplam geri ödeme</dt>
              <dd>{formatTL(gosterilen.totalPayment)}</dd>
            </div>
            <div className="pricelist__row">
              <dt>Toplam faiz</dt>
              <dd>{formatTL(gosterilen.totalInterest)}</dd>
            </div>
          </dl>
          <p className="card__note">
            Aylık %{(gosterilen.monthlyRate * 100).toFixed(2)} sabit oran üzerinden
            hesaplanmıştır. Örnek simülasyondur; vergiler dahil değildir ve bağlayıcı
            teklif oluşturmaz.
          </p>
        </>
      ) : (
        <p className="card__note">Hesaplanıyor…</p>
      )}

      {options.length > 1 && (
        <TermCurve options={options} selectedTerm={selectedTerm} onSelect={setSelectedTerm} />
      )}

      {decision && <DecisionCard decision={decision} />}
    </div>
  );
}
