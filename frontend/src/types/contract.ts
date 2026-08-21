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

export type ClarificationField = "brand" | "model" | "year" | "condition" | "price";

/**
 * Fiyat aralığının dayanağı.
 * - "market"   : marka + model + MODEL YILI için bugünün ilanlarından canlı
 *                aranmış aralık. Elimizdeki en iyi dayanak.
 * - "model"    : tablodaki marka+model satırı. Gerçek veri ama YIL BİLGİSİZ:
 *                modelin bütün üretim yıllarını tek banda katlar.
 * - "brand"    : model bulunamadı ama markanın gerçek ilan aralığı var.
 * - "category" : yalnızca gövde tipinden kaba tahmin. Bu ARACIN fiyatı değildir;
 *                kullanıcıya "bu aracın fiyatı" diye gösterilmez.
 *
 * Dayanağı ne olursa olsun tutar kullanıcıya doğrulatılır — kilometre, hasar
 * kaydı ve donanım fotoğraftan okunamaz.
 */
export type PriceBasis = "market" | "model" | "brand" | "category";

export type VehicleCondition = "new" | "used";

export interface VehicleAnalysis {
  brand: string | null;
  model: string | null;
  /** Kasadan okunan model yılı; null ise asistan kullanıcıya sorar. */
  modelYear: number | null;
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
  basis: PriceBasis;
  /** Üretimin bittiği yıl. Doluysa sıfır fiyatı yoktur. */
  productionEndedYear: number | null;
  /** Aralığın ait olduğu model yılı — yalnızca basis="market" iken dolu. */
  modelYear: number | null;
  /** Aralığın türetildiği ilan sayısı — yalnızca basis="market" iken dolu. */
  sampleSize: number | null;
  /** Emsal aramasında kullanılan sorgu. */
  query: string | null;
  /**
   * Bu aralık "bu aracın fiyatı" diye gösterilebilir mi? Backend hesaplar
   * (models/vehicle.py `trustworthy`). Kart eskiden aynı kuralı `basis`
   * listesinden yeniden türetiyordu; kurala bant genişliği denetimi eklenince
   * iki taraf ayrıştı — gerçek ama 2 kattan geniş bantlar kartta kesin bilgi
   * gibi çizilmeye devam etti. Kural artık tek yerde.
   */
  trustworthy: boolean;
}

export interface VehicleAnalyzeResponse {
  sessionId: string;
  analysis: VehicleAnalysis;
  price: PriceRange | null;
  /** Kullanıcının doğruladığı araç fiyatı; elimizde veri olmadığında kredi bunun üzerinden. */
  confirmedPrice: number | null;
  /** Kullanıcının seçtiği sıfır/2. el tercihi — kredi simülasyonu buna göre fiyatlar. */
  condition: VehicleCondition | null;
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

// --- Senaryo A: ürün ---------------------------------------------------

export type ProductCategory =
  | "sneaker"
  | "boot"
  | "formal_shoe"
  | "bag"
  | "watch"
  | "clothing"
  | "electronics"
  | "unknown";

export type ProductClarificationField = "brand" | "productName" | "price";

/** Fiyat aralığının dayanağı — kullanıcıya nasıl sunulacağını belirler. */
export type ProductPriceBasis = "market" | "model" | "brand" | "category";

export interface ProductPriceRange {
  min: number;
  max: number;
  currency: string;
  basis: ProductPriceBasis;
  source: string;
  sampleSize: number | null;
  query: string | null;
}

/**
 * `basis === "category"` ise aralık "bir spor ayakkabının" aralığıdır, BU
 * ürünün fiyatı değil: fiyat gibi gösterilmez.
 */
export function isTrustworthyPrice(price: ProductPriceRange | null): boolean {
  return price != null && price.basis !== "category";
}

export interface ProductAnalysis {
  category: ProductCategory;
  brand: string | null;
  productName: string | null;
  attributes: string[];
  /** Emsal araması için model tarafından üretilen kısa alışveriş sorgusu. */
  searchQuery: string | null;
  /** Modelin KENDİ tahmini — kullanıcıya gösterilmez, karşılaştırma için durur. */
  estimatedPriceMin: number | null;
  estimatedPriceMax: number | null;
  confidence: Confidence;
  needsClarification: boolean;
  clarificationField: ProductClarificationField | null;
  clarificationQuestion: string | null;
}

export type Verdict = "affordable" | "needs_limit_increase" | "not_affordable";

export type OfferType =
  | "ready_limit"
  | "limit_increase"
  | "installment"
  | "savings_plan"
  | "personal_loan"
  | "vehicle_loan"
  | "higher_down_payment"
  | "lower_price_range";

export interface Offer {
  type: OfferType;
  title: string;
  description: string;
  amount: number | null;
  termMonths: number | null;
  monthlyPayment: number | null;
}

export interface AffordabilityMetrics {
  requestedAmount: number;
  monthlyIncome: number;
  disposableIncome: number;
  availableLimit: number;
  selectedTermMonths: number | null;
  monthlyPayment: number | null;
  installmentToIncome: number | null;
  debtToIncome: number | null;
  /** Kararda kullanılan eşikler — arayüz bunları yazar, sabit metin tutmaz. */
  dtiLimit: number;
  installmentToIncomeLimit: number;
}

export interface Decision {
  verdict: Verdict;
  headline: string;
  reasons: string[];
  metrics: AffordabilityMetrics;
  offers: Offer[];
}

export interface ProductAnalyzeResponse {
  sessionId: string;
  analysis: ProductAnalysis;
  price: ProductPriceRange | null;
  message: string;
  needsClarification: boolean;
  clarificationField: ProductClarificationField | null;
  clarificationQuestion: string | null;
  suggestedPrice: number | null;
  decision: Decision | null;
}

export type OfferAction = "accept" | "reject";

export interface OfferDecisionResponse {
  sessionId: string;
  message: string;
  action: OfferAction;
}

export interface UserProfile {
  profileId: string;
  /** Adı soyadı — persona seçicide ve dışa aktarılan kayıtta görünür. */
  displayName: string;
  /** Asistanın hitap ettiği ad ("Zeynep"). */
  firstName: string;
  /** Personanın uzmanlığı: "Üniversite öğrencisi", "Emekli öğretmen"… */
  segment?: string;
  monthlyIncome: number;
  monthlyExpenses: number;
  existingMonthlyDebt: number;
  totalLimit: number;
  availableLimit: number;
  maxLimitIncrease: number;
  disposableIncome: number;
  /** Personanın demoda ne gösterdiği — yalnızca demo panelinde kullanılır. */
  note?: string;
}

export interface VehicleEvaluateResponse {
  decision: Decision;
}

// --- Sohbet katmanı ----------------------------------------------------

export type ScenarioName = "product" | "vehicle" | "restaurant";

export type VenueType =
  | "restaurant" | "cafe" | "bar" | "street_food" | "fine_dining" | "unknown";

export interface RestaurantAnalysis {
  venueType: VenueType;
  venueName: string | null;
  district: string | null;
  cuisine: string | null;
  priceTier: "budget" | "mid" | "premium" | "unknown";
  peopleCount: number | null;
  perPersonMin: number | null;
  perPersonMax: number | null;
  clues: string[];
  confidence: Confidence;
  needsClarification: boolean;
  clarificationField: string | null;
  clarificationQuestion: string | null;
}

export interface QuickReply {
  label: string;
  value: string;
}

export interface ChatResponse {
  sessionId: string | null;
  message: string;
  scenario: ScenarioName | null;
  productAnalysis: ProductAnalysis | null;
  vehicleAnalysis: VehicleAnalysis | null;
  restaurantAnalysis: RestaurantAnalysis | null;
  price: PriceRange | null;
  productPrice: ProductPriceRange | null;
  confirmedPrice: number | null;
  condition: VehicleCondition | null;
  estimatedTotal: number | null;
  decision: Decision | null;
  needsClarification: boolean;
  clarificationField: string | null;
  clarificationQuestion: string | null;
  quickReplies: QuickReply[];
  /** Tur izi — ürün kartları OKUMAZ, yalnızca demo panelleri (src/dev/). */
  trace?: TurnTrace | null;
}

// --- İzleyici (demo/geliştirme aracı) ----------------------------------
// Backend karşılığı: backend/app/models/trace.py. Ürün akışının hiçbir
// parçası bu tipleri kullanmaz; sohbet bunlar olmadan da çalışır.

export interface TraceStep {
  label: string;
  detail: string | null;
}

/**
 * Fiyat aralığının arkasındaki tek bir ilan. "Bu rakam nereden geldi?"
 * sorusunun cevabı: aralık bir istatistik, bu ona en yakın gerçek ürün.
 */
export interface PriceMatch {
  title: string;
  price: number;
  link: string | null;
  /** Satıcı adı: Trendyol, FLO, BOA Ayakkabı… */
  source: string | null;
}

export interface PromptCall {
  /** scene_triage | vehicle_analysis | product_analysis | restaurant_analysis | compose */
  step: string;
  label: string;
  provider: string;
  model: string | null;
  /** false: istem hazırlandı ama dış çağrı yapılmadı (mock/template). */
  sent: boolean;
  systemPrompt: string | null;
  userPrompt: string | null;
  /** Ağa giden JSON gövdesi; görsel base64'ü gizlenmiş hâliyle. */
  payload: string | null;
  response: string | null;
  note: string | null;
  error: string | null;
  /** Gösterilen tutara en yakın ilan. Yalnızca fiyat aramalarında dolu. */
  closestMatch: PriceMatch | null;
  durationMs: number;
}

export interface TurnTrace {
  intent: string | null;
  intentSource: string;
  scenario: ScenarioName | null;
  sessionKind: string | null;
  sessionId: string | null;
  profileId: string | null;
  pendingField: string | null;
  verdict: string | null;
  userMessage: string | null;
  imageName: string | null;
  steps: TraceStep[];
  prompts: PromptCall[];
  textProvider: string;
  vlmProvider: string;
  durationMs: number;
}

export interface PendingNotification {
  sessionId: string;
  title: string;
  body: string;
}
