/**
 * Backend istemcisi.
 *
 * VITE_USE_MOCK=true iken backend hiç çağrılmaz (bkz. mock.ts) — böylece frontend
 * tek başına geliştirilebilir ve demolanabilir.
 */

import type {
  ClarificationField,
  LoanOptionsResponse,
  VehicleAnalyzeResponse,
} from "../types/contract";
import { mockAnalyze, mockClarify, mockLoanOptions } from "./mock";

const API_BASE = import.meta.env.VITE_API_BASE ?? "http://localhost:8000";
export const USE_MOCK = import.meta.env.VITE_USE_MOCK === "true";

export class ApiError extends Error {}

async function parse<T>(response: Response): Promise<T> {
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
    await fetch(`${API_BASE}/api/v1/vehicle/analyze`, { method: "POST", body: form }),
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
      headers: { "Content-Type": "application/json" },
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
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ vehiclePrice, downPayment }),
    }),
  );
}
