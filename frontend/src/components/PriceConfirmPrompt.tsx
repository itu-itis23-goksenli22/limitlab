import { useState } from "react";
import { formatTL } from "../format";

interface Props {
  question: string;
  suggestedPrice: number | null;
  disabled?: boolean;
  onConfirm: (price: number, label: string) => void;
}

/**
 * Fiyat doğrulaması. Alabilirlik hesabı model tahmini üzerinden değil, burada
 * onaylanan fiyat üzerinden yapılır.
 */
export function PriceConfirmPrompt({ question, suggestedPrice, disabled, onConfirm }: Props) {
  const [duzeltiliyor, setDuzeltiliyor] = useState(suggestedPrice == null);
  const [value, setValue] = useState("");

  const submit = () => {
    const price = Number(value.replace(/[.\s]/g, "").replace(",", "."));
    if (Number.isFinite(price) && price > 0) {
      onConfirm(price, formatTL(price));
      setValue("");
    }
  };

  return (
    <div className="clarify">
      <p className="clarify__question">{question}</p>

      {!duzeltiliyor && suggestedPrice != null && (
        <div className="chips">
          <button
            type="button"
            className="chip"
            disabled={disabled}
            onClick={() => onConfirm(suggestedPrice, "Evet, doğru")}
          >
            Evet, doğru
          </button>
          <button
            type="button"
            className="chip"
            disabled={disabled}
            onClick={() => setDuzeltiliyor(true)}
          >
            Hayır, farklı
          </button>
        </div>
      )}

      {duzeltiliyor && (
        <div className="clarify__input">
          <input
            type="text"
            inputMode="numeric"
            value={value}
            disabled={disabled}
            placeholder="Etiket fiyatı, ör. 4500"
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && submit()}
          />
          <button
            type="button"
            className="btn"
            disabled={disabled || !value.trim()}
            onClick={submit}
          >
            Gönder
          </button>
        </div>
      )}
    </div>
  );
}
