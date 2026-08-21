/**
 * DEMO KONTROLÜ — ÜRÜNÜN PARÇASI DEĞİL.
 *
 * İki soruyu cevaplar:
 *   1. Ajan şu an hangi durumda? (niyet, senaryo, bekleyen soru, karar)
 *   2. Modele TAM olarak ne gitti? (sistem prompt'u, brief, ağ gövdesi, ham yanıt)
 *
 * Veriyi backend `ChatResponse.trace` alanında taşır (bkz. services/trace.py);
 * mock modda aynı izi tarayıcıdaki demo motoru kurar (api/demoTrace.ts).
 *
 * Turlar arasında gezinilebilir: sunumda "iki tur önce modele ne gitmişti?"
 * sorusu sohbeti geri kaydırmadan cevaplanabilsin.
 */

import { useState } from "react";
import type { PromptCall, TurnTrace } from "../types/contract";
import { PromptInspector } from "./PromptInspector";

interface Props {
  traces: TurnTrace[];
}

/** Alan boşsa tire — panelde hizayı bozmasın. */
const val = (v: string | null | undefined) => (v && v.length > 0 ? v : "—");

export function AgentTracker({ traces }: Props) {
  /** null = son turu izle. Kullanıcı geri gittiğinde sabitlenir; effect'le
      "yeni tur geldi, indeksi güncelle" kovalamacasına gerek kalmaz. */
  const [sabit, setSabit] = useState<number | null>(null);
  const [acikCagri, setAcikCagri] = useState<PromptCall | null>(null);

  if (traces.length === 0) {
    return (
      <section className="lab__panel">
        <h2 className="lab__title">Ajan durumu</h2>
        <p className="lab__hint">
          İlk mesajdan sonra burada niyet, senaryo ve modele giden istem görünür.
        </p>
      </section>
    );
  }

  const son = traces.length - 1;
  const indeks = sabit === null ? son : Math.min(Math.max(sabit, 0), son);
  const iz = traces[indeks];

  /** Son tura dönüldüyse takibi geri aç: yeni turlar yine kendiliğinden gelsin. */
  const git = (hedef: number) => setSabit(hedef >= son ? null : hedef);

  return (
    <>
      <section className="lab__panel">
        <div className="lab__head">
          <h2 className="lab__title">Ajan durumu</h2>
          <div className="turnpick">
            <button
              type="button"
              className="turnpick__btn"
              aria-label="Önceki tur"
              disabled={indeks === 0}
              onClick={() => git(indeks - 1)}
            >
              ‹
            </button>
            <span className="turnpick__label">
              tur {indeks + 1}/{traces.length}
            </span>
            <button
              type="button"
              className="turnpick__btn"
              aria-label="Sonraki tur"
              disabled={indeks === son}
              onClick={() => git(indeks + 1)}
            >
              ›
            </button>
          </div>
        </div>

        <dl className="lab__stats">
          <div className="lab__stat">
            <dt>Niyet</dt>
            <dd>
              {iz.intent ? (
                <span className="lab__flag lab__flag--intent">{iz.intent}</span>
              ) : (
                "eşleşme yok"
              )}
            </dd>
          </div>
          <div className="lab__stat">
            <dt>Senaryo</dt>
            <dd>{val(iz.scenario ?? iz.sessionKind)}</dd>
          </div>
          <div className="lab__stat">
            <dt>Bekleyen soru</dt>
            <dd>{val(iz.pendingField)}</dd>
          </div>
          <div className="lab__stat">
            <dt>Karar</dt>
            <dd>{val(iz.verdict)}</dd>
          </div>
          <div className="lab__stat">
            <dt>Tur süresi</dt>
            <dd>{Math.round(iz.durationMs)} ms</dd>
          </div>
        </dl>

        {/* Turun adımları: durum makinesinin okunur hâli. */}
        <ol className="steps">
          {iz.steps.map((adim, i) => (
            <li key={`${adim.label}-${i}`} className="steps__item">
              <span className="steps__label">{adim.label}</span>
              {adim.detail && <span className="steps__detail">{adim.detail}</span>}
            </li>
          ))}
        </ol>
      </section>

      <section className="lab__panel">
        <h2 className="lab__title">Model çağrıları</h2>
        <p className="lab__hint">
          Sağlayıcı: metin <code>{iz.textProvider}</code> · görsel <code>{iz.vlmProvider}</code>
        </p>

        {iz.prompts.length === 0 ? (
          <p className="lab__note">Bu turda istem hazırlanmadı.</p>
        ) : (
          <ul className="calls" role="list">
            {iz.prompts.map((cagri, i) => (
              <li key={`${cagri.step}-${i}`}>
                <button
                  type="button"
                  className={`call${cagri.error ? " call--error" : ""}`}
                  onClick={() => setAcikCagri(cagri)}
                >
                  <span className="call__head">
                    <span className="call__label">{cagri.label}</span>
                    <span className={`call__badge${cagri.sent ? "" : " call__badge--dry"}`}>
                      {cagri.provider}
                    </span>
                  </span>
                  <span className="call__meta">
                    {cagri.sent ? `${Math.round(cagri.durationMs)} ms` : "çağrı yok"}
                    {cagri.model ? ` · ${cagri.model}` : ""}
                    {cagri.error ? " · hata" : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {acikCagri && <PromptInspector call={acikCagri} onClose={() => setAcikCagri(null)} />}
    </>
  );
}
