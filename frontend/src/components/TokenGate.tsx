import { useState } from "react";

interface Props {
  onSubmit: (token: string) => void;
  error?: string | null;
}

/**
 * Erişim anahtarı ekranı.
 *
 * Anahtar derleme sırasında pakete gömülmez — gömülse devtools'tan okunur ve
 * koruma anlamını yitirirdi. Ekip anahtarı bir kez girer, tarayıcıda saklanır.
 */
export function TokenGate({ onSubmit, error }: Props) {
  const [value, setValue] = useState("");

  return (
    <div className="gate">
      <div className="gate__card">
        <h1 className="gate__title">Limitini Konuştur</h1>
        <p className="gate__text">
          Bu demo erişim anahtarıyla korunuyor. Anahtar model kotasını korumak için var.
        </p>

        <form
          className="gate__form"
          onSubmit={(e) => {
            e.preventDefault();
            if (value.trim()) onSubmit(value);
          }}
        >
          <input
            type="password"
            className="gate__input"
            value={value}
            autoFocus
            placeholder="Erişim anahtarı"
            aria-label="Erişim anahtarı"
            onChange={(e) => setValue(e.target.value)}
          />
          <button type="submit" className="btn btn--primary" disabled={!value.trim()}>
            Devam
          </button>
        </form>

        {error && <p className="gate__error">{error}</p>}
      </div>
    </div>
  );
}
