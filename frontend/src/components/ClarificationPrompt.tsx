import { useState } from "react";
import type {
  ClarificationField,
  ProductClarificationField,
} from "../types/contract";

type AnyField = ClarificationField | ProductClarificationField;

const PLACEHOLDER: Record<string, string> = {
  brand: "Marka yaz…",
  model: "Model yaz…",
  productName: "Ürün adını yaz…",
};

interface Props {
  field: AnyField;
  question: string;
  disabled?: boolean;
  onAnswer: (value: string, label: string) => void;
}

const BRAND_SUGGESTIONS = ["BMW", "Toyota", "Renault", "Volkswagen"];

/** Model emin olmadığında sorulan sorunun yanıt alanı. */
export function ClarificationPrompt({ field, question, disabled, onAnswer }: Props) {
  const [value, setValue] = useState("");

  if (field === "condition") {
    return (
      <div className="clarify">
        <p className="clarify__question">{question}</p>
        <div className="chips">
          <button
            type="button"
            className="chip"
            disabled={disabled}
            onClick={() => onAnswer("new", "Sıfır")}
          >
            Sıfır
          </button>
          <button
            type="button"
            className="chip"
            disabled={disabled}
            onClick={() => onAnswer("used", "2. el")}
          >
            2. el
          </button>
        </div>
      </div>
    );
  }

  const submit = () => {
    const trimmed = value.trim();
    if (trimmed) {
      onAnswer(trimmed, trimmed);
      setValue("");
    }
  };

  return (
    <div className="clarify">
      <p className="clarify__question">{question}</p>

      {field === "brand" && (
        <div className="chips">
          {BRAND_SUGGESTIONS.map((brand) => (
            <button
              key={brand}
              type="button"
              className="chip"
              disabled={disabled}
              onClick={() => onAnswer(brand, brand)}
            >
              {brand}
            </button>
          ))}
        </div>
      )}

      <div className="clarify__input">
        <input
          type="text"
          value={value}
          disabled={disabled}
          placeholder={PLACEHOLDER[field] ?? "Yanıtını yaz…"}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && submit()}
        />
        <button type="button" className="btn" disabled={disabled || !value.trim()} onClick={submit}>
          Gönder
        </button>
      </div>
    </div>
  );
}
