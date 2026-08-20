/**
 * Backend istemcisi.
 *
 * VITE_USE_MOCK=true iken backend hiç çağrılmaz (bkz. mock.ts) — böylece frontend
 * tek başına geliştirilebilir ve demolanabilir.
 */

import type {
  ChatResponse,
  ClarificationField,
  LoanOptionsResponse,
  OfferAction,
  OfferDecisionResponse,
  OfferType,
  PendingNotification,
  ProductAnalyzeResponse,
  ProductClarificationField,
  UserProfile,
  VehicleAnalyzeResponse,
  VehicleEvaluateResponse,
} from "../types/contract";
import { demoChat } from "./demoChat";
import {
  mockAnalyze,
  mockAnalyzeProduct,
  mockClarify,
  mockClarifyProduct,
  mockConfirmPrice,
  mockDecideOffer,
  mockEvaluateVehicle,
  mockLoanOptions,
  mockProfile,
  mockProfiles,
} from "./mock";

/**
 * Boş bırakılırsa istekler aynı origin'e gider — backend derlenmiş arayüzü
 * kendisi sunduğunda (tek port) ve Vite dev sunucusunda (proxy üzerinden) bu
 * doğru davranış. Farklı bir adres gerekiyorsa VITE_API_BASE ile ezilir.
 */
const API_BASE = import.meta.env.VITE_API_BASE ?? "";
export const USE_MOCK = import.meta.env.VITE_USE_MOCK === "true";

export class ApiError extends Error {}

/** Sunucu erişim anahtarı istiyor — arayüz kullanıcıdan alıp saklar. */
export class UnauthorizedError extends ApiError {}

const TOKEN_KEY = "limitini.accessToken";
const PROFILE_KEY = "limitini.profileId";

/** Demo personası. Gerçek üründe profil bankadan gelir, seçilmez. */
export const getActiveProfileId = (): string =>
  localStorage.getItem(PROFILE_KEY) ?? "orta";

export const setActiveProfileId = (id: string): void =>
  localStorage.setItem(PROFILE_KEY, id);

export const getAccessToken = (): string =>
  localStorage.getItem(TOKEN_KEY) ?? "";

export const setAccessToken = (token: string): void =>
  localStorage.setItem(TOKEN_KEY, token.trim());

/** Anahtar varsa her isteğe eklenir; yoksa başlık hiç gönderilmez. */
function authHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const token = getAccessToken();
  return token ? { ...extra, "x-access-token": token } : extra;
}

async function parse<T>(response: Response): Promise<T> {
  if (response.status === 401) {
    throw new UnauthorizedError("Erişim anahtarı gerekli.");
  }
  if (!response.ok) {
    let detail = `İstek başarısız (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* gövde JSON değilse varsayılan mesajı kullan */
    }
    throw new ApiError(detail);
  }
  return response.json() as Promise<T>;
}

export async function analyzeVehicle(
  file: File,
  sessionId?: string,
): Promise<VehicleAnalyzeResponse> {
  if (USE_MOCK) return mockAnalyze(file);

  const form = new FormData();
  form.append("image", file);
  if (sessionId) form.append("sessionId", sessionId);

  return parse<VehicleAnalyzeResponse>(
    await fetch(`${API_BASE}/api/v1/vehicle/analyze`, {
      method: "POST", body: form, headers: authHeaders(),
    }),
  );
}

export async function clarifyVehicle(
  sessionId: string,
  field: ClarificationField,
  value: string,
): Promise<VehicleAnalyzeResponse> {
  if (USE_MOCK) return mockClarify(field, value);

  return parse<VehicleAnalyzeResponse>(
    await fetch(`${API_BASE}/api/v1/vehicle/clarify`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ sessionId, field, value }),
    }),
  );
}

export async function fetchLoanOptions(
  vehiclePrice: number,
  downPayment: number,
): Promise<LoanOptionsResponse> {
  if (USE_MOCK) return mockLoanOptions(vehiclePrice, downPayment);

  return parse<LoanOptionsResponse>(
    await fetch(`${API_BASE}/api/v1/loan/options`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ vehiclePrice, downPayment }),
    }),
  );
}

// --- Senaryo A: ürün ---------------------------------------------------

export async function analyzeProduct(
  file: File,
  sessionId?: string,
): Promise<ProductAnalyzeResponse> {
  if (USE_MOCK) return mockAnalyzeProduct();

  const form = new FormData();
  form.append("image", file);
  if (sessionId) form.append("sessionId", sessionId);

  return parse<ProductAnalyzeResponse>(
    await fetch(`${API_BASE}/api/v1/product/analyze`, {
      method: "POST", body: form, headers: authHeaders(),
    }),
  );
}

export async function clarifyProduct(
  sessionId: string,
  field: ProductClarificationField,
  value: string,
): Promise<ProductAnalyzeResponse> {
  if (USE_MOCK) return mockClarifyProduct(field, value);

  return parse<ProductAnalyzeResponse>(
    await fetch(`${API_BASE}/api/v1/product/clarify`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ sessionId, field, value }),
    }),
  );
}

export async function confirmPrice(
  sessionId: string,
  price: number,
): Promise<ProductAnalyzeResponse> {
  if (USE_MOCK) return mockConfirmPrice(price);

  return parse<ProductAnalyzeResponse>(
    await fetch(`${API_BASE}/api/v1/product/confirm-price`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ sessionId, price }),
    }),
  );
}

export async function decideOffer(
  sessionId: string,
  offerType: OfferType,
  action: OfferAction,
): Promise<OfferDecisionResponse> {
  if (USE_MOCK) return mockDecideOffer(action);

  return parse<OfferDecisionResponse>(
    await fetch(`${API_BASE}/api/v1/product/offer`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ sessionId, offerType, action }),
    }),
  );
}

export async function fetchUserProfile(): Promise<UserProfile> {
  if (USE_MOCK) return mockProfile();

  const url = `${API_BASE}/api/v1/user/profile?profileId=${getActiveProfileId()}`;
  return parse<UserProfile>(await fetch(url, { headers: authHeaders() }));
}

export async function fetchProfiles(): Promise<UserProfile[]> {
  if (USE_MOCK) return mockProfiles();

  return parse<UserProfile[]>(
    await fetch(`${API_BASE}/api/v1/user/profiles`, { headers: authHeaders() }),
  );
}

export async function evaluateVehicle(
  vehiclePrice: number,
  downPayment: number,
  sessionId?: string,
): Promise<VehicleEvaluateResponse> {
  if (USE_MOCK) return mockEvaluateVehicle(vehiclePrice, downPayment);

  return parse<VehicleEvaluateResponse>(
    await fetch(`${API_BASE}/api/v1/vehicle/evaluate`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        sessionId, vehiclePrice, downPayment,
        profileId: getActiveProfileId(),
      }),
    }),
  );
}

/** Sohbetin tek giriş noktası: metin, fotoğraf ya da ikisi birden. */
export async function sendChat(input: {
  message?: string;
  image?: File;
  sessionId?: string;
}): Promise<ChatResponse> {
  if (USE_MOCK) return demoChat(input);

  const form = new FormData();
  if (input.message) form.append("message", input.message);
  if (input.image) form.append("image", input.image);
  if (input.sessionId) form.append("sessionId", input.sessionId);
  form.append("profileId", getActiveProfileId());

  return parse<ChatResponse>(
    await fetch(`${API_BASE}/api/v1/chat`, {
      method: "POST", body: form, headers: authHeaders(),
    }),
  );
}

export async function fetchPendingNotification(
  sessionId?: string,
): Promise<PendingNotification | null> {
  if (USE_MOCK) return null;

  const url = new URL(`${API_BASE}/api/v1/notifications`);
  if (sessionId) url.searchParams.set("sessionId", sessionId);

  const body = await parse<{ notification: PendingNotification | null }>(
    await fetch(url, { headers: authHeaders() }),
  );
  return body.notification;
}

export async function dismissNotification(sessionId: string): Promise<void> {
  if (USE_MOCK) return;
  await fetch(`${API_BASE}/api/v1/notifications/dismiss`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ sessionId }),
  });
}

/** Konum izniyle gelen koordinatı semte çevirir (Senaryo B semt sorusu). */
export async function sendLocation(
  sessionId: string,
  lat: number,
  lon: number,
): Promise<ChatResponse> {
  if (USE_MOCK) return demoChat({ message: "Kadıköy", sessionId });

  const form = new FormData();
  form.append("sessionId", sessionId);
  form.append("lat", String(lat));
  form.append("lon", String(lon));

  return parse<ChatResponse>(
    await fetch(`${API_BASE}/api/v1/chat/location`, {
      method: "POST", body: form, headers: authHeaders(),
    }),
  );
}
