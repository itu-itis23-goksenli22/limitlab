/**
 * Demo modunun tur izleyicisi — `backend/app/services/trace.py` karşılığı.
 *
 * Mock modda (VITE_USE_MOCK=true) backend hiç çağrılmadığı için iz de tarayıcıda
 * kurulur. Paylaşılabilir demoda izleyici panelinin boş kalmaması için var.
 *
 * DÜRÜSTLÜK KURALI: mock modda gerçek bir model çağrısı YOKTUR. Bu yüzden her
 * kayıt `sent: false` gelir ve notunda neden gönderilmediği yazar. Sistem
 * prompt'ları uydurulmaz — `contracts/prompts/*.md` dosyalarından, backend'in
 * okuduğu aynı bloktan alınır.
 */

import productPromptDoc from "@contracts/prompts/product_analysis_v1.md?raw";
import restaurantPromptDoc from "@contracts/prompts/restaurant_analysis_v1.md?raw";
import scenePromptDoc from "@contracts/prompts/scene_triage_v1.md?raw";
import vehiclePromptDoc from "@contracts/prompts/vehicle_analysis_v1.md?raw";
import type { ChatResponse, PromptCall, ScenarioName, TurnTrace } from "../types/contract";

/** Dokümandaki ilk ```text bloğu — `vlm_client._load_system_prompt` ile aynı kural. */
function systemPrompt(doc: string): string | null {
  const govde = doc.split("```text\n")[1];
  if (!govde) return null;
  const [prompt, ...kalan] = govde.split("\n```");
  return kalan.length ? prompt.trim() : null;
}

const PROMPTS: Record<string, string | null> = {
  scene_triage: systemPrompt(scenePromptDoc),
  vehicle_analysis: systemPrompt(vehiclePromptDoc),
  product_analysis: systemPrompt(productPromptDoc),
  restaurant_analysis: systemPrompt(restaurantPromptDoc),
};

const LABELS: Record<string, string> = {
  scene_triage: "Sahne ön elemesi",
  vehicle_analysis: "Araç analizi",
  product_analysis: "Ürün analizi",
  restaurant_analysis: "Mekân analizi",
  compose: "Metin üretimi",
};

const USER_PROMPT = "Bu fotoğrafı analiz et ve sadece JSON döndür. [görsel eklendi]";

let iz: TurnTrace | null = null;
let baslangic = 0;

export function start(input: { message?: string; image?: File }): void {
  baslangic = performance.now();
  iz = {
    intent: null,
    intentSource: "kural",
    scenario: null,
    sessionKind: null,
    sessionId: null,
    profileId: "orta",
    pendingField: null,
    verdict: null,
    userMessage: input.message?.trim() || null,
    imageName: input.image?.name ?? null,
    steps: [],
    prompts: [],
    textProvider: "template",
    vlmProvider: "mock",
    durationMs: 0,
  };
}

export function step(label: string, detail: string | null = null): void {
  iz?.steps.push({ label, detail });
}

export function setIntent(intent: string | null): void {
  if (iz) iz.intent = intent;
}

export function setScenario(scenario: ScenarioName | null): void {
  if (iz) iz.sessionKind = scenario;
}

/** Hazır senaryodan dönen "analiz" — gerçek çağrının duracağı yer. */
export function analysis(stepName: string, filename: string, caseId: string): void {
  record({
    step: stepName,
    label: LABELS[stepName] ?? stepName,
    provider: "mock",
    model: null,
    sent: false,
    systemPrompt: PROMPTS[stepName] ?? null,
    userPrompt: USER_PROMPT,
    payload: null,
    response: `(hazır senaryo: ${caseId})`,
    note: `Demo motoru: '${filename}' dosya adından senaryo seçildi, dış çağrı yok.`,
    error: null,
    closestMatch: null,
    durationMs: 0,
  });
}

function record(call: PromptCall): void {
  iz?.prompts.push(call);
}

/**
 * İzi yanıta iliştirir. Metin üretimi kaydı burada eklenir: demo motorunda
 * cümleyi kural motoru yazar, model değil — panelde de öyle görünür.
 */
export function finish(res: ChatResponse): ChatResponse {
  if (!iz) return res;

  const gercekler = [res.message, res.clarificationQuestion].filter(Boolean).join("\n\n");
  record({
    step: "compose",
    label: LABELS.compose,
    provider: "template",
    model: null,
    sent: false,
    systemPrompt: null,
    userPrompt:
      `GERÇEKLER:\n${gercekler}` +
      (iz.intent ? `\n\nNİYET:\n${iz.intent}` : "") +
      `\n\nKULLANICININ YAZDIĞI:\n${iz.userMessage ?? "(sadece fotoğraf gönderdi, metin yok)"}`,
    payload: null,
    response: null,
    note:
      "Demo motorunda metin kural motorundan çıkar; sistem prompt'u backend'de " +
      "(services/composer.py). Gerçek sağlayıcıda modele bu brief gider.",
    error: null,
    closestMatch: null,
    durationMs: 0,
  });

  iz.scenario = res.scenario;
  iz.sessionId = res.sessionId;
  iz.pendingField = res.clarificationField;
  iz.verdict = res.decision?.verdict ?? null;
  iz.durationMs = Math.round(performance.now() - baslangic);

  const tamamlanan = iz;
  iz = null;
  return { ...res, trace: tamamlanan };
}
