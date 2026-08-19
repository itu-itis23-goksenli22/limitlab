import { useRef, useState } from "react";

interface Props {
  disabled?: boolean;
  onSend: (message: string) => void;
  onPhoto: (file: File) => void;
}

/** Sohbet giriş alanı: serbest metin + fotoğraf. */
export function Composer({ disabled, onSend, onPhoto }: Props) {
  const [text, setText] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const submit = () => {
    const trimmed = text.trim();
    if (!trimmed || disabled) return;
    onSend(trimmed);
    setText("");
  };

  return (
    <div className="composer">
      <input
        ref={inputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        hidden
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) onPhoto(file);
          e.target.value = "";
        }}
      />

      <div className="composer__row">
        <button
          type="button"
          className="composer__attach"
          disabled={disabled}
          aria-label="Fotoğraf yükle"
          title="Fotoğraf yükle"
          onClick={() => inputRef.current?.click()}
        >
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path
              d="M21 15V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10"
              stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"
            />
            <circle cx="8.5" cy="8.5" r="1.8" stroke="currentColor" strokeWidth="1.8" />
            <path d="m4 17 4.5-4.5 3.5 3.5 3-3 2.5 2.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            <path d="M19 17v5m2.5-2.5h-5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
          </svg>
        </button>

        <textarea
          className="composer__input"
          rows={1}
          value={text}
          disabled={disabled}
          placeholder="Bir şey yaz ya da fotoğraf yükle…"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submit();
            }
          }}
        />

        <button
          type="button"
          className="composer__send"
          disabled={disabled || !text.trim()}
          aria-label="Gönder"
          onClick={submit}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M4 12h15m0 0-6-6m6 6-6 6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </div>
    </div>
  );
}
