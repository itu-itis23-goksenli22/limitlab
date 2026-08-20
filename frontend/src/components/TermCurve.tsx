import type { LoanSimulation } from "../types/contract";
import { formatTL } from "../format";

interface Props {
  options: LoanSimulation[];
  selectedTerm: number;
  onSelect?: (term: number) => void;
}

/**
 * Vade eğrisi: vade uzadıkça taksit düşer, toplam faiz artar.
 *
 * Karar motoru "uyan en kısa vadeyi" seçiyor; bu grafik o tercihin nedenini
 * tek bakışta gösteriyor. İki seri farklı büyüklükte olduğu için her biri
 * kendi içinde normalize edilir — okunan şey mutlak değer değil, EĞİLİM.
 * Sayılar zaten alttaki tabloda tam olarak yazıyor.
 */
export function TermCurve({ options, selectedTerm, onSelect }: Props) {
  if (options.length < 2) return null;

  const W = 260;
  const H = 92;
  const PAD = 10;

  const taksitler = options.map((o) => o.monthlyPayment);
  const faizler = options.map((o) => o.totalInterest);

  const norm = (v: number, seri: number[]) => {
    const min = Math.min(...seri);
    const max = Math.max(...seri);
    return max === min ? 0.5 : (v - min) / (max - min);
  };

  const x = (i: number) => PAD + (i / (options.length - 1)) * (W - PAD * 2);
  const y = (t: number) => H - PAD - t * (H - PAD * 2);

  const cizgi = (seri: number[]) =>
    seri.map((v, i) => `${i === 0 ? "M" : "L"} ${x(i)} ${y(norm(v, seri))}`).join(" ");

  const secili = options.findIndex((o) => o.termMonths === selectedTerm);

  return (
    <div className="curve">
      <div className="curve__legend">
        <span className="curve__key curve__key--payment">Aylık taksit</span>
        <span className="curve__key curve__key--interest">Toplam faiz</span>
      </div>

      <svg
        className="curve__svg"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label="Vade uzadıkça aylık taksit düşer, toplam faiz artar"
      >
        {secili >= 0 && (
          <line
            className="curve__marker"
            x1={x(secili)} y1={PAD - 6} x2={x(secili)} y2={H - PAD + 6}
          />
        )}
        <path className="curve__line curve__line--interest" d={cizgi(faizler)} />
        <path className="curve__line curve__line--payment" d={cizgi(taksitler)} />

        {options.map((o, i) => (
          <g key={o.termMonths}>
            <circle
              className="curve__dot curve__dot--interest"
              cx={x(i)} cy={y(norm(o.totalInterest, faizler))} r={3}
            />
            <circle
              className="curve__dot curve__dot--payment"
              cx={x(i)} cy={y(norm(o.monthlyPayment, taksitler))} r={3}
            />
          </g>
        ))}
      </svg>

      <div className="curve__axis">
        {options.map((o) => (
          <button
            key={o.termMonths}
            type="button"
            className={`curve__tick ${o.termMonths === selectedTerm ? "curve__tick--active" : ""}`}
            onClick={() => onSelect?.(o.termMonths)}
          >
            {o.termMonths} ay
          </button>
        ))}
      </div>

      {secili >= 0 && (
        <p className="curve__note">
          {selectedTerm} ayda aylık {formatTL(options[secili].monthlyPayment)}, toplam faiz{" "}
          {formatTL(options[secili].totalInterest)}.
          {secili > 0 && (
            <>
              {" "}
              {options[0].termMonths} ay seçseydin faiz{" "}
              {formatTL(options[secili].totalInterest - options[0].totalInterest)} daha az olurdu.
            </>
          )}
        </p>
      )}
    </div>
  );
}
