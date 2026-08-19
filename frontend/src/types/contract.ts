/**
 * contracts/vehicle-analysis.schema.json dosyasının TypeScript karşılığı.
 * Şema değişirse burası ve backend/app/models/vehicle.py birlikte güncellenir.
 */

export type Confidence = "high" | "medium" | "low";

export type VehicleCategory =
  | "sedan"
  | "suv"
  | "hatchback"
  | "station_wagon"
  | "pickup"
  | "coupe"
  | "van"
  | "unknown";

export type ClarificationField = "brand" | "model" | "condition";

export type VehicleCondition = "new" | "used";

export interface VehicleAnalysis {
  brand: string | null;
  model: string | null;
  vehicleCategory: VehicleCategory;
  confidence: Confidence;
  needsClarification: boolean;
  clarificationField: ClarificationField | null;
  clarificationQuestion: string | null;
}

export interface PriceRange {
  newMin: number | null;
  newMax: number | null;
  usedMin: number | null;
  usedMax: number | null;
  currency: string;
  source: string;
}

export interface VehicleAnalyzeResponse {
  sessionId: string;
  analysis: VehicleAnalysis;
  price: PriceRange | null;
  message: string;
  needsClarification: boolean;
  clarificationField: ClarificationField | null;
  clarificationQuestion: string | null;
}

export interface LoanSimulation {
  vehiclePrice: number;
  downPayment: number;
  termMonths: number;
  loanAmount: number;
  monthlyPayment: number;
  totalPayment: number;
  totalInterest: number;
  monthlyRate: number;
  currency: string;
}

export interface LoanOptionsResponse {
  options: LoanSimulation[];
}
