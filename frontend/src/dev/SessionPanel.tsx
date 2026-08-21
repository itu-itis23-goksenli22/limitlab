/**
 * DEMO KONTROLÜ — ÜRÜNÜN PARÇASI DEĞİL.
 *
 * Sunum sırasında "şu an mock mu, canlı mı?", "oturum açıldı mı?" sorularının
 * cevabı lazım oluyor. Eskiden bunun tek izi başlıktaki "mock veri" rozetiydi;
 * o rozet ürünün başlığında durmamalı. Buraya taşındı.
 *
 * Sohbet kaydını dışa aktarma da burada: kayıt oturumun tamamı (mesajlar +
 * tur izleri), yani doğal yeri oturum paneli. Kurgu ve biçimlendirme
 * `exportLog.ts` içinde.
 */

import type { Message } from "../App";
import type { TurnTrace, UserProfile } from "../types/contract";
import { buildLog, download, fileName, toMarkdown } from "./exportLog";

interface Props {
  useMock: boolean;
  sessionId?: string;
  profile: UserProfile | null;
  messages: Message[];
  traces: TurnTrace[];
  busy: boolean;
  onNewSession: () => void;
}

export function SessionPanel({
  useMock,
  sessionId,
  profile,
  messages,
  traces,
  busy,
  onNewSession,
}: Props) {
  /** Karşılama mesajı tek başınaysa ortada sıfırlanacak bir sohbet yok. */
  const bosSohbet = messages.length <= 1;

  const disaAktar = (bicim: "json" | "markdown") => {
    const kayit = buildLog({ messages, traces, profile, sessionId, useMock });
    if (bicim === "json") {
      download(fileName(kayit, "json"), "application/json", JSON.stringify(kayit, null, 2));
    } else {
      download(fileName(kayit, "md"), "text/markdown", toMarkdown(kayit));
    }
  };

  return (
    <section className="lab__panel">
      <h2 className="lab__title">Oturum</h2>
      <p className="lab__hint">Sunum içi durum bilgisi; ürün ekranında yeri yok.</p>

      <dl className="lab__stats">
        <div className="lab__stat">
          <dt>Veri kaynağı</dt>
          <dd>
            <span className={`lab__flag${useMock ? " lab__flag--mock" : ""}`}>
              {useMock ? "mock veri" : "canlı API"}
            </span>
          </dd>
        </div>
        <div className="lab__stat">
          <dt>Durum</dt>
          <dd>{busy ? "yanıt bekleniyor" : "hazır"}</dd>
        </div>
        <div className="lab__stat">
          <dt>Mesaj</dt>
          <dd>{messages.length}</dd>
        </div>
        <div className="lab__stat">
          <dt>Tur</dt>
          <dd>{traces.length}</dd>
        </div>
        <div className="lab__stat">
          <dt>Aktif profil</dt>
          <dd>{profile ? profile.displayName : "—"}</dd>
        </div>
      </dl>

      <p className="lab__id" title={sessionId ?? undefined}>
        <span className="lab__id-label">Oturum kimliği</span>
        <code>{sessionId ?? "henüz açılmadı"}</code>
      </p>

      {/* Dışa aktarma: JSON eksiksiz (istemler dahil), Markdown okunur özet. */}
      <div className="lab__export">
        <span className="lab__id-label">Sohbet kaydı</span>
        <div className="lab__export-row">
          <button
            type="button"
            className="labbtn labbtn--primary"
            disabled={bosSohbet}
            onClick={() => disaAktar("json")}
          >
            JSON indir
          </button>
          <button
            type="button"
            className="labbtn"
            disabled={bosSohbet}
            onClick={() => disaAktar("markdown")}
          >
            Markdown
          </button>
        </div>
        <p className="lab__export-hint">
          Mesajlar, kart verileri ve tur izleri (niyet, adımlar, istemler).
          JSON istemlerin tamamını taşır.
        </p>
      </div>

      {/* Sıfırlama en altta ve tek başına: dışa aktarma düğmesine uzanırken
          yanlışlıkla sohbet silinmesin. */}
      <div className="lab__export">
        <button
          type="button"
          className="labbtn labbtn--danger"
          disabled={busy || bosSohbet}
          onClick={onNewSession}
        >
          Yeni oturum başlat
        </button>
        <p className="lab__export-hint">
          Sohbeti ve tur izlerini temizler. Persona seçimi korunur.
        </p>
      </div>
    </section>
  );
}
