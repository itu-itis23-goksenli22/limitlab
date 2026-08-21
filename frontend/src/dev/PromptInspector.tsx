/**
 * DEMO KONTROLÜ — ÜRÜNÜN PARÇASI DEĞİL.
 *
 * Tek bir model çağrısının tamamı: sistem prompt'u, kullanıcı istemi, ağa giden
 * JSON gövdesi ve modelin ham yanıtı. Prompt metinleri rayda okunamayacak kadar
 * uzun, o yüzden kendi çekmecesinde açılır.
 *
 * Çekmece ürünün üstüne değil ekranın sağ kenarına yerleşir ve `.app` ağacının
 * DIŞINDADIR; kapalıyken ortadaki ürün ekranın tam ortasında kalır.
 *
 * Portal ile `body`ye asılır: demo rayının `opacity` değeri bir yığın bağlamı
 * (stacking context) açıyor, çekmece o bağlamın içinde kalınca başlık bandının
 * ALTINDA çiziliyordu — z-index 20 olmasına rağmen. Portal bağlamdan çıkarır.
 */

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import type { PromptCall } from "../types/contract";

interface Props {
  call: PromptCall;
  onClose: () => void;
}

function Section({
  title,
  body,
  open = true,
}: {
  title: string;
  body: string | null;
  open?: boolean;
}) {
  if (!body) return null;
  return (
    <details className="inspect__section" open={open}>
      <summary className="inspect__summary">
        {title}
        <span className="inspect__size">{body.length.toLocaleString("tr-TR")} karakter</span>
      </summary>
      <pre className="inspect__pre">{body}</pre>
    </details>
  );
}

export function PromptInspector({ call, onClose }: Props) {
  const [kopyalandi, setKopyalandi] = useState(false);

  /** Esc ile kapanır: çekmece açıkken klavye ondadır. */
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  /** Modele giden metnin tamamı — panelde okunan neyse pano da onu alır. */
  const tamIstem = [
    call.systemPrompt && `--- SİSTEM PROMPT'U ---\n${call.systemPrompt}`,
    call.userPrompt && `--- KULLANICI İSTEMİ ---\n${call.userPrompt}`,
    call.payload && `--- İSTEK GÖVDESİ ---\n${call.payload}`,
  ]
    .filter(Boolean)
    .join("\n\n");

  const kopyala = () => {
    navigator.clipboard.writeText(tamIstem).then(
      () => {
        setKopyalandi(true);
        setTimeout(() => setKopyalandi(false), 1500);
      },
      () => setKopyalandi(false),
    );
  };

  return createPortal(
    <aside className="inspect" aria-label={`${call.label} istemi`}>
      <header className="inspect__head">
        <div className="inspect__id">
          <h2 className="inspect__title">{call.label}</h2>
          <p className="inspect__meta">
            <span className={`call__badge${call.sent ? "" : " call__badge--dry"}`}>
              {call.provider}
            </span>
            {call.model && <code>{call.model}</code>}
            {call.sent ? (
              <span>{Math.round(call.durationMs)} ms</span>
            ) : (
              <span>çağrı yapılmadı</span>
            )}
          </p>
        </div>
        <div className="inspect__actions">
          <button type="button" className="btn" onClick={kopyala} disabled={!tamIstem}>
            {kopyalandi ? "Kopyalandı" : "İstemi kopyala"}
          </button>
          <button type="button" className="inspect__close" aria-label="Kapat" onClick={onClose}>
            ✕
          </button>
        </div>
      </header>

      <div className="inspect__body">
        {call.note && <p className="inspect__note">{call.note}</p>}
        {call.error && <p className="inspect__error">{call.error}</p>}

        <Section title="Sistem prompt'u" body={call.systemPrompt} />
        <Section title="Kullanıcı istemi" body={call.userPrompt} />
        <Section title="İstek gövdesi (ağa giden JSON)" body={call.payload} open={false} />
        <Section title="Ham yanıt" body={call.response} />
      </div>
    </aside>,
    document.body,
  );
}
