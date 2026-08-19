import { useRef } from "react";

interface Props {
  disabled?: boolean;
  scenario: "product" | "vehicle";
  onSelect: (file: File) => void;
}

/** Fotoğraf seçme alanı — multipart/form-data ile gönderilecek dosyayı alır. */
export function PhotoUpload({ disabled, scenario, onSelect }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);

  return (
    <div className="composer">
      <input
        ref={inputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        hidden
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) onSelect(file);
          e.target.value = "";
        }}
      />
      <button
        type="button"
        className="btn btn--primary btn--block"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
      >
        {scenario === "vehicle" ? "Araç fotoğrafı yükle" : "Ürün fotoğrafı yükle"}
      </button>
      <p className="composer__hint">JPEG, PNG veya WEBP · en fazla 10 MB</p>
    </div>
  );
}
