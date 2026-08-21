interface Props {
  available: number;
  total: number;
}

/**
 * Limit halkası: kullanılabilir limitin toplam limite oranı.
 *
 * Kredi kartı uygulamalarındaki yaygın desen — kullanıcı "32.000 / 50.000"
 * bölmesini kafasında yapmadan doluluk algısını tek bakışta edinir.
 *
 * Üründeki yeri başlıktaki ölçere devredildi; halka artık demo rayındaki
 * persona listesinde, yedi personayı yan yana karşılaştırmak için.
 */
export function LimitRing({ available, total }: Props) {
  if (total <= 0) return null;

  const oran = Math.max(0, Math.min(1, available / total));
  const R = 9;
  const cevre = 2 * Math.PI * R;

  return (
    <svg
      className="limitring"
      viewBox="0 0 24 24"
      role="img"
      aria-label={`Toplam limitin %${Math.round(oran * 100)}'i kullanılabilir`}
    >
      <circle className="limitring__bg" cx="12" cy="12" r={R} />
      <circle
        className="limitring__fill"
        cx="12"
        cy="12"
        r={R}
        strokeDasharray={cevre}
        strokeDashoffset={cevre * (1 - oran)}
        transform="rotate(-90 12 12)"
      />
    </svg>
  );
}
