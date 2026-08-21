/**
 * DEMO KONTROLÜ — ÜRÜNÜN PARÇASI DEĞİL.
 *
 * Sunum sırasında "şu an mock mu, canlı mı?", "oturum açıldı mı?" sorularının
 * cevabı lazım oluyor. Eskiden bunun tek izi başlıktaki "mock veri" rozetiydi;
 * o rozet ürünün başlığında durmamalı. Buraya taşındı.
 */

import type { UserProfile } from "../types/contract";

interface Props {
  useMock: boolean;
  sessionId?: string;
  profile: UserProfile | null;
  messageCount: number;
  busy: boolean;
}

export function SessionPanel({ useMock, sessionId, profile, messageCount, busy }: Props) {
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
          <dd>{messageCount}</dd>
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
    </section>
  );
}
