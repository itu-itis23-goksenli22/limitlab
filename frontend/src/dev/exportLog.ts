/**
 * DEMO ARACI — ÜRÜNÜN PARÇASI DEĞİL.
 *
 * Sohbet kaydını dışa aktarır: kullanıcı/asistan mesajları, kartların ardındaki
 * yapısal veri (analiz, karar, teklifler) ve her turun izi (niyet, adımlar,
 * modele giden istemler). Sunumdan sonra "şu turda niyet neydi, modele ne
 * gitti?" sorusu ekran görüntüsüyle değil dosyayla cevaplansın diye.
 *
 * İki biçim, iki iş:
 *   json     — eksiksiz. Prompt'ların tamamı burada; hata raporuna eklenir.
 *   markdown — okunur özet. Konuşma + tur başlıkları; prompt gövdeleri YOK,
 *              yoksa 3 KB'lık sistem prompt'ları metni okunmaz hâle getiriyor.
 *
 * Gizlilik: fotoğrafın kendisi değil dosya adı taşınır (blob adresi oturum
 * kapanınca zaten geçersiz). İstek gövdelerindeki görsel base64'ü backend
 * tarafında zaten gizleniyor (services/trace.py `redact`).
 */

import type { Message } from "../App";
import type { TurnTrace, UserProfile } from "../types/contract";

/** Mesajın dosyaya yazılan hâli — React'e özgü alanlar (id, blob adresi) düşer. */
export interface LoggedMessage {
  index: number;
  role: "user" | "assistant";
  kind: Message["kind"];
  text?: string;
  fileName?: string;
  /** Kartın ardındaki yapısal veri: analiz, karar, teklifler, kredi girdisi. */
  data?: unknown;
}

export interface ChatLog {
  app: string;
  exportedAt: string;
  dataSource: "mock" | "live";
  session: {
    sessionId: string | null;
    profileId: string | null;
    profileName: string | null;
    availableLimit: number | null;
    totalLimit: number | null;
  };
  messages: LoggedMessage[];
  /** Tur izleri — niyet, adımlar ve model çağrıları (bkz. dev/AgentTracker). */
  turns: TurnTrace[];
}

function messageData(m: Message): unknown {
  switch (m.kind) {
    case "product":
      return { analysis: m.analysis };
    case "vehicle":
      return { analysis: m.analysis, price: m.price };
    case "restaurant":
      return { analysis: m.analysis, estimatedTotal: m.estimatedTotal };
    case "decision":
      return { decision: m.decision };
    case "offers":
      return { offers: m.offers };
    case "quickReplies":
      return { replies: m.replies };
    case "loan":
      return { price: m.price, condition: m.condition, confirmedPrice: m.confirmedPrice };
    default:
      return undefined;
  }
}

export function buildLog(input: {
  messages: Message[];
  traces: TurnTrace[];
  profile: UserProfile | null;
  sessionId?: string;
  useMock: boolean;
}): ChatLog {
  return {
    app: "Limitini Konuştur",
    exportedAt: new Date().toISOString(),
    dataSource: input.useMock ? "mock" : "live",
    session: {
      sessionId: input.sessionId ?? null,
      profileId: input.profile?.profileId ?? null,
      profileName: input.profile?.displayName ?? null,
      availableLimit: input.profile?.availableLimit ?? null,
      totalLimit: input.profile?.totalLimit ?? null,
    },
    messages: input.messages.map((m, i) => {
      const kayit: LoggedMessage = { index: i + 1, role: m.role, kind: m.kind };
      if ("text" in m && m.text) kayit.text = m.text;
      if (m.kind === "image") kayit.fileName = m.fileName;
      const veri = messageData(m);
      if (veri !== undefined) kayit.data = veri;
      return kayit;
    }),
    turns: input.traces,
  };
}

const ROLE_LABEL = { user: "Kullanıcı", assistant: "Asistan" } as const;

/**
 * Yerel saat. `exportedAt` UTC (makine için doğru olan bu), ama dosya adı ve
 * başlık kullanıcının saatini göstermeli: 10:18'de aldığı kayıt "0718" diye
 * inince hangi denemenin dosyası olduğu anlaşılmıyor.
 */
function localTime(iso: string): { stamp: string; pretty: string } {
  const t = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return {
    stamp: `${t.getFullYear()}${p(t.getMonth() + 1)}${p(t.getDate())}-${p(t.getHours())}${p(t.getMinutes())}`,
    pretty: t.toLocaleString("tr-TR"),
  };
}

/** Kart mesajlarının tek satırlık özeti — konuşmanın akışı bozulmasın. */
function cardSummary(m: LoggedMessage): string | null {
  const d = m.data as Record<string, any> | undefined;
  if (!d) return m.kind === "locate" ? "[konum kısayolu sunuldu]" : null;

  switch (m.kind) {
    case "product":
      return `[ürün kartı: ${[d.analysis.brand, d.analysis.productName].filter(Boolean).join(" ") || "tanınamadı"}]`;
    case "vehicle":
      return `[araç kartı: ${[d.analysis.brand, d.analysis.model].filter(Boolean).join(" ") || "tanınamadı"}]`;
    case "restaurant":
      return `[mekân kartı: ${d.analysis.venueName ?? d.analysis.venueType ?? "tanınamadı"}]`;
    case "decision":
      return `[karar kartı: ${d.decision.verdict} — ${d.decision.headline}]`;
    case "offers":
      return `[teklifler: ${d.offers.map((o: any) => o.type).join(", ") || "yok"}]`;
    case "quickReplies":
      return `[hızlı yanıtlar: ${d.replies.map((r: any) => r.label).join(" · ")}]`;
    case "loan":
      return `[kredi simülasyonu: ${d.condition}, doğrulanan fiyat ${d.confirmedPrice ?? "—"}]`;
    default:
      return null;
  }
}

export function toMarkdown(log: ChatLog): string {
  const satirlar = [
    `# ${log.app} — sohbet kaydı`,
    "",
    `- **Dışa aktarma:** ${localTime(log.exportedAt).pretty}`,
    `- **Veri kaynağı:** ${log.dataSource === "mock" ? "mock veri" : "canlı API"}`,
    `- **Profil:** ${log.session.profileName ?? "—"} (${log.session.profileId ?? "—"})`,
    `- **Oturum:** ${log.session.sessionId ?? "açılmadı"}`,
    "",
    "## Sohbet",
    "",
  ];

  for (const m of log.messages) {
    const kim = ROLE_LABEL[m.role];
    if (m.kind === "image") {
      satirlar.push(`**${kim}:** [fotoğraf: ${m.fileName}]`, "");
      continue;
    }
    if (m.text) satirlar.push(`**${kim}:** ${m.text.replace(/\n/g, "\n> ")}`, "");
    const ozet = cardSummary(m);
    if (ozet) satirlar.push(`> ${ozet}`, "");
  }

  if (log.turns.length > 0) {
    satirlar.push("## Turlar", "");
    log.turns.forEach((iz, i) => {
      satirlar.push(
        `### Tur ${i + 1} — niyet: ${iz.intent ?? "eşleşme yok"}`,
        "",
        `- senaryo: ${iz.scenario ?? iz.sessionKind ?? "—"} · bekleyen soru: ${iz.pendingField ?? "—"} · karar: ${iz.verdict ?? "—"}`,
        `- süre: ${Math.round(iz.durationMs)} ms · sağlayıcı: metin ${iz.textProvider}, görsel ${iz.vlmProvider}`,
        "",
        "Adımlar:",
        // Numaralar açık yazılıyor: dosya çoğu zaman ham metin olarak okunuyor,
        // markdown'ın tembel "1." numaralandırması orada sıra göstermiyor.
        ...iz.steps.map((a, n) => `${n + 1}. ${a.label}${a.detail ? ` — ${a.detail}` : ""}`),
        "",
      );
      if (iz.prompts.length > 0) {
        satirlar.push(
          "Model çağrıları:",
          ...iz.prompts.map(
            (k) =>
              `- ${k.label} · ${k.provider}${k.model ? ` (${k.model})` : ""} · ` +
              (k.sent ? `${Math.round(k.durationMs)} ms` : "çağrı yapılmadı") +
              (k.error ? ` · HATA: ${k.error}` : ""),
          ),
          "",
          "> İstemlerin tam metni JSON dosyasında.",
          "",
        );
      }
    });
  }

  return satirlar.join("\n");
}

/** Zaman damgalı dosya adı: aynı sunumdan iki kayıt birbirini ezmesin. */
export function fileName(log: ChatLog, extension: string): string {
  return `limitini-sohbet-${localTime(log.exportedAt).stamp}.${extension}`;
}

/**
 * Dosyayı indirir. Blob adresi hemen serbest bırakılmaz: bazı tarayıcılar
 * indirmeyi başlatmadan önce adresi çözüyor, erken revoke boş dosya üretiyor.
 */
export function download(name: string, mime: string, body: string): void {
  const url = URL.createObjectURL(new Blob([body], { type: `${mime};charset=utf-8` }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
