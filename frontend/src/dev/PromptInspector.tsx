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
import type { PriceMatch, PromptCall } from "../types/contract";

interface Props {
  call: PromptCall;
  onClose: () => void;
}

/** Bu uzunluğun üstündeki metinler kısaltılmış bir pencerede açılır. */
const UZUN_METIN = 700;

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

  /* Başlangıç boyu satır içi veriliyor ki tutamaç onu ezebilsin: CSS'te
     `max-height` olsaydı kullanıcı bölümü büyütemezdi. Kısa metinler kendi
     boyunda kalır — 60 karakterlik istem için 400px'lik kutu israf. */
  const uzun = body.length > UZUN_METIN;

  return (
    <details className="inspect__section" open={open}>
      <summary className="inspect__summary">
        {title}
        <span className="inspect__size">{body.length.toLocaleString("tr-TR")} karakter</span>
      </summary>
      <pre className="inspect__pre" style={uzun ? { height: "min(52vh, 460px)" } : undefined}>
        {body}
      </pre>
    </details>
  );
}

const tl = (n: number) =>
  new Intl.NumberFormat("tr-TR", { style: "currency", currency: "TRY",
    maximumFractionDigits: 0 }).format(n);

/**
 * Aralığa en yakın gerçek ilan. Aralık bir istatistik; hata ayıklarken asıl
 * sorulan "bu rakam hangi üründen geldi?" oluyor. Bağlantı yeni sekmede açılır
 * ve `rel="noreferrer"` ile gider — dış satıcı sayfasına referrer sızmasın.
 */
function ClosestMatch({ match }: { match: PriceMatch }) {
  const baslik = match.title.length > 90 ? `${match.title.slice(0, 90)}…` : match.title;
  return (
    <div className="inspect__match">
      <p className="inspect__match-head">
        <strong>{tl(match.price)}</strong>
        {match.source && <span className="inspect__match-source">{match.source}</span>}
      </p>
      {match.link ? (
        <a href={match.link} target="_blank" rel="noreferrer" className="inspect__match-link">
          {baslik}
        </a>
      ) : (
        <span>{baslik}</span>
      )}
      <p className="inspect__match-note">Gösterilen tutara en yakın ilan.</p>
    </div>
  );
}

export function PromptInspector({ call, onClose }: Props) {
  const [kopyalandi, setKopyalandi] = useState(false);
  /* Bölümler kendi açık/kapalı durumunu DOM'da tutar (native <details>).
     "Tümünü aç/kapat" bunu ezmek için sayacı artırıp bölümleri yeni varsayılanla
     yeniden kurar; React ile DOM arasında durum çekişmesi olmaz. */
  const [hepsi, setHepsi] = useState<{ acik: boolean; nesil: number }>({ acik: true, nesil: 0 });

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
          <button
            type="button"
            className="btn"
            onClick={() => setHepsi((h) => ({ acik: !h.acik, nesil: h.nesil + 1 }))}
          >
            {hepsi.acik ? "Tümünü kapat" : "Tümünü aç"}
          </button>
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
        {call.closestMatch && <ClosestMatch match={call.closestMatch} />}

        <Section
          key={`system-${hepsi.nesil}`}
          title="Sistem prompt'u"
          body={call.systemPrompt}
          open={hepsi.acik}
        />
        <Section
          key={`user-${hepsi.nesil}`}
          title="Kullanıcı istemi"
          body={call.userPrompt}
          open={hepsi.acik}
        />
        <Section
          key={`payload-${hepsi.nesil}`}
          title="İstek gövdesi (ağa giden JSON)"
          body={call.payload}
          /* Gövde en az okunan bölüm: açıkken diğerlerini aşağı itiyor. */
          open={hepsi.acik && hepsi.nesil > 0}
        />
        <Section
          key={`response-${hepsi.nesil}`}
          title="Ham yanıt"
          body={call.response}
          open={hepsi.acik}
        />
      </div>
    </aside>,
    document.body,
  );
}
