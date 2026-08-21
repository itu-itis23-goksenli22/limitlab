/**
 * Paylaşılabilir demo motoru — backend olmadan çalışır.
 *
 * `VITE_USE_MOCK=true` ile derlendiğinde bütün sohbet buradan yürür: niyet
 * tespiti, senaryo yönlendirme, clarification akışı ve karar motoru.
 *
 * Backend'deki kuralların TypeScript karşılığıdır; formüller birebir aynıdır
 * (`decision_service.py`, `intent_service.py`, `loan_service.py`). Eşikler ve
 * demo profili artık iki yerde ayrı ayrı yazılmıyor: ikisi de
 * `contracts/decision-rules.json` dosyasından okunuyor, böylece .env'de eşik
 * değişince mock mod sessizce backend'den ayrılmıyor.
 *
 * Amaç sunum/demo — gerçek model çağrısı yoktur, analizler hazır senaryolardır.
 */

import rules from "@contracts/decision-rules.json";
import { hasAnswer } from "./knowledge";
import type { Decision, Offer, UserProfile } from "../types/contract";
import { annuity } from "../finance";

// --- Sabitler (contracts/decision-rules.json ile ortak) -----------------

const MONTHLY_RATE = rules.loan.monthlyRate;
const RETAIL_TERMS = rules.loan.retailTermOptions;
const PERSONAL_LOAN_TERMS = rules.loan.personalLoanTermOptions;
const DTI_LIMIT = rules.thresholds.dtiLimit;
const INSTALLMENT_TO_INCOME_LIMIT = rules.thresholds.installmentToIncomeLimit;
const SAVINGS_RATE = rules.thresholds.savingsRate;

/** Sözleşmedeki persona kaydını arayüzün beklediği şekle çevirir. */
function toProfile(p: (typeof rules.personas)[number]): UserProfile {
  return {
    profileId: p.profileId,
    displayName: p.displayName,
    firstName: p.firstName,
    segment: p.segment,
    monthlyIncome: p.monthlyIncome,
    monthlyExpenses: p.monthlyExpenses,
    existingMonthlyDebt: p.existingMonthlyDebt,
    totalLimit: p.totalLimit,
    availableLimit: p.availableLimit,
    maxLimitIncrease: p.maxLimitIncrease,
    disposableIncome: p.monthlyIncome - p.monthlyExpenses - p.existingMonthlyDebt,
    note: p.note,
  };
}

export const DEMO_PROFILES: UserProfile[] = rules.personas.map(toProfile);

const VARSAYILAN =
  DEMO_PROFILES.find((p) => p.profileId === rules.defaultPersonaId) ?? DEMO_PROFILES[0];

/**
 * Mock modda "oturumu açan müşteri".
 *
 * Sabit bir persona olarak duruyordu; persona seçici canlı modda limitleri ve
 * kararları değiştirirken mock modda hiçbir şeyi değiştirmiyordu. Asistan
 * müşteriye adıyla seslenmeye başlayınca bu sessiz fark göze batar hâle geldi:
 * seçicide "Elif Demir" yazarken sohbette "Merhaba Zeynep" görünüyordu.
 */
let aktif: UserProfile = VARSAYILAN;

export const activeProfile = (): UserProfile => aktif;

export function setActiveProfile(profileId: string): void {
  aktif = DEMO_PROFILES.find((p) => p.profileId === profileId) ?? VARSAYILAN;
}

/**
 * Cümleyi müşterinin adıyla açar — backend `conversation.address` karşılığı.
 *
 * Baş harfi Türkçe kurallarıyla küçültür ("İstersen" -> "istersen"): JS'in
 * toLowerCase()'i "I" harfini "i" yapıyor, "İ"yi de birleşik noktalı bırakıyor.
 * Yalnızca kendi yazdığımız cümlelerde kullanılır; özel adla açılanlarda değil.
 */
export function address(sentence: string, name = activeProfile().firstName): string {
  if (!name) return sentence;
  const ilk = sentence.slice(0, 1);
  const kucuk = ilk === "I" ? "ı" : ilk === "İ" ? "i" : ilk.toLocaleLowerCase("tr");
  return `${name}, ${kucuk}${sentence.slice(1)}`;
}

const tl = (v: number) => `${Math.round(v).toLocaleString("tr-TR")} TL`;
const pct = (v: number) => `%${Math.round(v * 100)}`;
const range = (a: number, b: number) =>
  `${Math.round(a).toLocaleString("tr-TR")} TL – ${Math.round(b).toLocaleString("tr-TR")} TL`;

// --- Kredi (loan_service.py) --------------------------------------------


const round2 = (v: number) => Math.round(v * 100) / 100;

// --- Karar motoru (decision_service.py) ---------------------------------

interface TermFit {
  term: number;
  payment: number;
  installmentToIncome: number;
  dti: number;
}

function fits(amount: number, term: number): TermFit | null {
  const payment = round2(annuity(amount, MONTHLY_RATE, term));
  const p = activeProfile();
  const installmentToIncome = payment / p.monthlyIncome;
  const dti = (p.existingMonthlyDebt + payment) / p.monthlyIncome;

  if (installmentToIncome > INSTALLMENT_TO_INCOME_LIMIT) return null;
  if (dti > DTI_LIMIT) return null;
  if (p.disposableIncome - payment <= 0) return null;

  return { term, payment, installmentToIncome, dti };
}

const budgetLine = () =>
  `Aylık ${tl(activeProfile().monthlyIncome)} gelirin var; gider ve mevcut taksitler ` +
  `sonrası ${tl(activeProfile().disposableIncome)} nefes payı kalıyor.`;

function metrics(amount: number, best: TermFit | null) {
  return {
    requestedAmount: amount,
    monthlyIncome: activeProfile().monthlyIncome,
    disposableIncome: activeProfile().disposableIncome,
    availableLimit: activeProfile().availableLimit,
    selectedTermMonths: best?.term ?? null,
    monthlyPayment: best?.payment ?? null,
    installmentToIncome: best?.installmentToIncome ?? null,
    debtToIncome: best?.dti ?? null,
    dtiLimit: DTI_LIMIT,
    installmentToIncomeLimit: INSTALLMENT_TO_INCOME_LIMIT,
  };
}

function savingsOffer(amount: number): Offer {
  const monthly = Math.max(activeProfile().disposableIncome, 0) * SAVINGS_RATE;
  if (monthly <= 0) {
    return {
      type: "savings_plan",
      title: "Önce bütçene bakalım",
      description:
        "Şu anki gelir-gider dengende birikim için pay kalmıyor. İstersen harcamalarını birlikte gözden geçirelim.",
      amount: null, termMonths: null, monthlyPayment: null,
    };
  }
  const months = Math.ceil(amount / monthly);
  return {
    type: "savings_plan",
    title: "Birikim planı",
    description: `Ayda ${tl(monthly)} kenara koyarsan yaklaşık ${months} ayda ${tl(amount)} biriktirirsin — faiz ödemeden.`,
    amount, termMonths: months, monthlyPayment: monthly,
  };
}

/**
 * Reddi hangi kuralın doğurduğunu söyler (`decision_service._binding_reason`).
 *
 * Üç eşik de "bütçe yetmiyor" der ama kullanıcının yapabileceği şey farklıdır:
 * gelir azsa vade/tutar, mevcut borç çoksa önce o borçlar.
 */
function bindingReason(amount: number, longestTerm: number): string {
  const p = activeProfile();
  const payment = round2(annuity(amount, MONTHLY_RATE, longestTerm));
  const income = p.monthlyIncome;

  if (income <= 0) return "Gelir bilgin olmadan taksit önermek doğru olmaz.";

  if (payment / income > INSTALLMENT_TO_INCOME_LIMIT) {
    return (
      `En uzun vadede bile aylık taksit ${tl(payment)} oluyor; bu tek başına ` +
      `gelirinin ${pct(INSTALLMENT_TO_INCOME_LIMIT)} eşiğinin üstünde.`
    );
  }

  if (p.existingMonthlyDebt > 0 && (p.existingMonthlyDebt + payment) / income > DTI_LIMIT) {
    return (
      `Taksitin kendisi (${tl(payment)}) sınırların içinde, ama mevcut aylık ` +
      `${tl(p.existingMonthlyDebt)} borcunla toplanınca gelirinin ` +
      `${pct(DTI_LIMIT)} sınırını aşıyor. Kısıt gelirin değil, üzerindeki borç yükü.`
    );
  }

  return (
    `En uzun vadede bile aylık ${tl(payment)} taksit çıkıyor; gider ve mevcut ` +
    `taksitler sonrası kalan ${tl(p.disposableIncome)} bunu kaldırmıyor.`
  );
}

/**
 * Hazır limit + artırım kapasitesi yetmeyen tutarlar için ihtiyaç kredisi dener
 * (`decision_service._evaluate_personal_loan`).
 *
 * Bulunursa onaylı + ihtiyaç kredisi teklifi; bulunamazsa dürüst ret + birikim
 * planı. `personalLoanTerms` boş verilirse basamak tamamen atlanır — restoran
 * hesabı için ihtiyaç kredisi ASLA teklif edilmez (sorumlu bankacılık kuralı).
 */
function evaluatePersonalLoan(amount: number, personalLoanTerms: number[]): Decision {
  const p = activeProfile();
  const capacity = p.availableLimit + p.maxLimitIncrease;
  const terms = [...personalLoanTerms].sort((a, b) => a - b);
  const okFits = terms.map((t) => fits(amount, t)).filter(Boolean) as TermFit[];
  const best = okFits[0] ?? null;

  if (!best) {
    return {
      verdict: "not_affordable",
      headline: "Bu alışverişi şu an rahat ödeyebileceğini söyleyemem.",
      reasons: [
        budgetLine(),
        `Kullanılabilir limitin ${tl(p.availableLimit)}, ön onaylı artırımla birlikte ${tl(capacity)}'ye çıkıyor.`,
        // Basamak kapalıysa o basamak hakkında cümle kurulmaz; olmayan bir
        // seçeneği reddetmiş gibi görünürdü.
        ...(terms.length ? [bindingReason(amount, terms[terms.length - 1])] : []),
        "Seni zorlayacak bir teklif sunmayı doğru bulmuyorum.",
      ],
      metrics: metrics(amount, null),
      offers: [savingsOffer(amount)],
    };
  }

  return {
    verdict: "affordable",
    headline: "Hazır limitin yetmiyor ama ihtiyaç kredisiyle alabilirsin.",
    reasons: [
      budgetLine(),
      `Limit ürünlerin en fazla ${tl(capacity)}'ye kadar çıkıyor; talep edilen tutar ${tl(amount)}.`,
      `İhtiyaç kredisiyle ${best.term} ay vadede aylık ${tl(best.payment)} taksit; ` +
        `taksit/gelir oranı ${pct(best.installmentToIncome)} (eşiğimiz ${pct(INSTALLMENT_TO_INCOME_LIMIT)}).`,
    ],
    metrics: metrics(amount, best),
    offers: [
      {
        type: "personal_loan",
        title: `İhtiyaç kredisi · ${best.term} ay`,
        description: `${tl(amount)} kredi, aylık ${tl(best.payment)}`,
        amount, termMonths: best.term, monthlyPayment: best.payment,
      },
      ...okFits.map((f): Offer => ({
        type: "installment",
        title: `${f.term} ay vade`,
        description: `Aylık ${tl(f.payment)}`,
        amount, termMonths: f.term, monthlyPayment: f.payment,
      })),
    ],
  };
}

/**
 * Perakende alabilirlik — hazır limit / limit artırımı / ihtiyaç kredisi / birikim planı.
 *
 * `personalLoanTerms` boş dizi verilirse ihtiyaç kredisi basamağı atlanır
 * (restoran akışı böyle çağırır).
 */
export function evaluateAffordability(
  amount: number,
  personalLoanTerms: number[] = PERSONAL_LOAN_TERMS,
): Decision {
  const p = activeProfile();
  const capacity = p.availableLimit + p.maxLimitIncrease;

  // ÖNEMLİ SIRA: bu kontrol perakende vade denemesinden ÖNCE yapılır. Aksi halde
  // büyük bir tutar kısa perakende vadelerinde (3-12 ay) yüksek taksit ürettiği
  // için "best is None" dalına düşer ve ihtiyaç kredisi hiç denenmeden dürüst ret
  // dönerdi. Backend'de yakalanıp düzeltilen hata buydu; bu dosya uzun süre eski
  // (hatalı) sırayı taşıdı ve demo yapısı backend'den farklı cevap verdi.
  if (amount > capacity) {
    return evaluatePersonalLoan(amount, personalLoanTerms);
  }

  const all = RETAIL_TERMS.map((t) => fits(amount, t)).filter(Boolean) as TermFit[];
  const best = all[0] ?? null;

  if (!best) {
    return {
      verdict: "not_affordable",
      headline: "Bu alışverişi şu an rahat ödeyebileceğini söyleyemem.",
      reasons: [
        budgetLine(),
        `En uzun vadede bile taksit/gelir oranı ${pct(INSTALLMENT_TO_INCOME_LIMIT)} eşiğini veya kalan bütçe payını aşıyor.`,
        "Seni zorlayacak bir teklif sunmayı doğru bulmuyorum.",
      ],
      metrics: metrics(amount, null),
      offers: [savingsOffer(amount)],
    };
  }

  const installmentOffers: Offer[] = all.map((f) => ({
    type: "installment",
    title: `${f.term} ay taksit`,
    description: `Aylık ${tl(f.payment)}`,
    amount, termMonths: f.term, monthlyPayment: f.payment,
  }));

  if (amount <= p.availableLimit) {
    return {
      verdict: "affordable",
      headline: "Bu alışverişi rahatlıkla yapabilirsin.",
      reasons: [
        budgetLine(),
        `${tl(amount)} tutarı, ${tl(p.availableLimit)} kullanılabilir hazır limitinin içinde.`,
        `${best.term} ay vadede aylık ${tl(best.payment)} taksit; taksit/gelir oranı ${pct(best.installmentToIncome)} (eşiğimiz ${pct(INSTALLMENT_TO_INCOME_LIMIT)}).`,
      ],
      metrics: metrics(amount, best),
      offers: [
        {
          type: "ready_limit",
          title: "Hazır limitini kullan",
          description: `${tl(amount)} tutarı hazır limitinden karşıla, ${best.term} ayda öde.`,
          amount, termMonths: best.term, monthlyPayment: best.payment,
        },
        ...installmentOffers,
      ],
    };
  }

  const needed = amount - p.availableLimit;
  return {
    verdict: "needs_limit_increase",
    headline: "Bütçen uygun, ama mevcut limitin biraz yetersiz.",
    reasons: [
      budgetLine(),
      `Kullanılabilir limitin ${tl(p.availableLimit)}; bu alışveriş için ${tl(needed)} ek limit gerekiyor.`,
      `Ön onaylı artırım kapasiten ${tl(p.maxLimitIncrease)}.`,
      `${best.term} ay vadede aylık ${tl(best.payment)} taksit; taksit/gelir oranı ${pct(best.installmentToIncome)}.`,
    ],
    metrics: metrics(amount, best),
    offers: [
      {
        type: "limit_increase",
        title: `Limitini ${tl(needed)} artır`,
        description: `Artırım sonrası ${tl(amount)} tutarını hazır limitinden karşılayabilirsin.`,
        amount: needed, termMonths: best.term, monthlyPayment: best.payment,
      },
      ...installmentOffers,
    ],
  };
}

// --- Niyet tespiti (intent_service.py) ----------------------------------

export type Intent =
  | "product" | "vehicle" | "restaurant" | "limit_question" | "greeting" | "help"
  // Kullanıcı bir kavramı ya da kendi tablosundaki bir kalemi SORUYOR.
  // limit_question tabloyu OKUR, bu onu AÇIKLAR (bkz. knowledge.ts).
  | "knowledge_question"
  // Alışverişten uzaklaşan niyetler — bunlar olmadan her eşleşmeyen mesaj
  // "ne almak istediğini yazabilirsin"e düşüyordu.
  | "financial_stress" | "pushback" | "decline"
  // Küfür/hakaret: sınır konur, sohbet kapatılmaz.
  | "profanity" | "gambling"
  // Alışverişin dışına çıkan ama yanıtı olan niyetler.
  | "security_concern" | "agent_request" | "debt_help" | "loan_question"
  | "privacy_question" | "impulse"
  // Sohbet nezaketi.
  | "thanks" | "farewell" | "affirm" | "negate";

const KEYWORDS: Record<Intent, string[]> = {
  vehicle: ["araba", "arac", "otomobil", "oto", "tasit", "bmw", "mercedes", "audi",
            "toyota", "renault", "volkswagen", "fiat", "honda", "sifir km", "ikinci el", "2. el"],
  restaurant: ["restoran", "restaurant", "lokanta", "kafe", "cafe", "yemek", "yemeg",
               "hesap", "hesabi", "hesaba",
               "aksam yemegi", "kahvalti", "menu", "garson", "masa", "bar", "mekan"],
  product: ["ayakkabi", "sneaker", "bot", "canta", "saat", "telefon", "laptop",
            "bilgisayar", "kiyafet", "ceket", "urun", "magaza", "vitrin", "alisveris"],
  limit_question: ["limit", "butce", "harcayabilir", "gelirim", "borcum", "taksitim",
                   "odeyebilir", "hesabim"],
  // Kökleri burada DEĞİL: contracts/knowledge-base.json içindeki cevapların
  // kendi kökleri var ve eşleşme oradan geliyor (bkz. detectIntent).
  knowledge_question: [],
  greeting: ["merhaba", "selam", "gunaydin", "iyi aksamlar", "hey"],
  help: ["yardim", "nasil calis", "ne yapabilir", "neler yapabilir"],
  financial_stress: [
    "zor yetis", "yetisemiyorum", "odeyemiyorum", "gecinemiyorum", "param yok",
    "param bitti", "maasim yetmiyor", "borc batag", "borctan", "borcum cok",
    "borclarim cok", "sikintidayim", "zor durumda", "dar bogaz", "darbogaz",
    "issizim", "zar zor", "iflas", "kira bile", "faturalari odeyem",
  ],
  pushback: [
    "zorluyorsun", "zorlama", "baski yapiyorsun", "israr etme",
    "satmaya calis", "reklam yapma", "kandirmaya", "niye beni",
  ],
  decline: [
    "istemiyorum", "istemem", "almayacagim", "almam", "gerek yok",
    "vazgectim", "ilgilenmiyorum", "bosver",
  ],
  // Küfür ve hakaret. "sik" gibi çıplak kökler bilerek yok: normalize edilmiş
  // metinde "şikâyet" -> "sikayet" olduğu için masum cümleleri yakalıyorlardı.
  profanity: [
    "amk", "aq", "amina koy", "amcik", "aminakoy", "orospu", "oruspu", "kahpe",
    "pic", "pici", "picler", "pust", "ibne",
    "siktir", "hasiktir", "hassiktir", "sikeyim", "sikerim", "sikim", "sokayim",
    "yarrak", "yarak", "got", "gotver", "gotune", "gotunu", "gotlek", "gotveren",
    "serefsiz", "bok", "boktan", "defol",
    // Çıplak "bok" tam kelime aranıyor ("bokser" masum); çekimli hâlleri ayrı.
    "ne bok", "bokum", "bokun", "bok gibi", "bok ye", "bok yiy",
    "gerizekali", "gerzek", "salak", "aptal", "ahmak", "denyo", "yavsak",
    "mal misin", "oc",
  ],
  // Kart/hesap güvenliği. Çıplak "kart" bilerek yok: "kredi kartı taksiti"
  // güvenlik olayı değil.
  security_concern: [
    "kartim calindi", "kartimi calmis", "kartimi kaybettim", "kartim kayboldu",
    "dolandirildim", "dolandirici", "dolandirilmis", "supheli islem", "supheli harcama",
    "izinsiz cekim", "izinsiz harcama", "onaylamadigim islem", "benim yapmadigim",
    "hesabim hacklen", "hesabima girmis", "kartimi bloke", "kart bilgilerim",
    "sifremi caldilar", "param cekilmis",
  ],
  agent_request: [
    "musteri temsilci", "temsilci", "canli destek", "operator", "insanla gorus",
    "insana baglan", "birine baglan", "biriyle gorus", "gercek biri", "yetkiliye",
    "musteri hizmetleri", "sube",
  ],
  // Marka adları (bilyoner, misli…) bilerek yok: "iki misli" masum.
  gambling: [
    "iddaa", "bahis", "kumar", "casino", "kazino", "rulet", "poker",
    "sans oyun", "at yarisi", "bet sitesi", "kupon yat", "banko mac",
  ],
  debt_help: [
    "borclarimi birlestir", "borc birlestir", "yapilandir", "taksitlendir",
    "borc transferi", "borcumu kapat", "borcumu ertele", "odemeyi ertele",
    "asgari odeme", "refinans", "borc danismanlig",
  ],
  // Çıplak "vade"/"faiz" yok: "500.000, 36 ay vade düşünüyorum" bekleyen fiyat
  // sorusunun yanıtıdır, yeni bir kredi sorusu değil.
  loan_question: [
    "kredi", "cekersem", "taksit hesapla", "kac taksit", "ne oderim",
    "faiz oran", "vade secenek",
  ],
  // "veri" tek başına yok: "verildi" kelimesinin başına uyuyor.
  privacy_question: [
    "verilerim", "veri guvenlig", "kvkk", "gizlilik", "fotograflarim nereye",
    "fotografim nereye", "nereye gidiyor", "saklaniyor mu", "kaydediyor musun",
    "kaydediliyor mu", "paylasiyor musun", "kim goruyor", "silinecek mi", "siliniyor mu",
  ],
  // "kaçırmak istemiyorum" bilerek yok: "istemiyorum" niyeti rete düşürüyor.
  impulse: [
    "canim cekti", "hemen almak", "hemen almali", "dayanamiyorum", "bayildim",
    "asik oldum", "simdi almazsam", "son gun", "indirim bitiyor", "gozum kaldi",
    "cok istiyorum",
  ],
  thanks: ["tesekkur", "sagol", "sag ol", "eyvallah", "tsk", "thanks"],
  // "iyi günler" bilerek yok: Türkçede hem selam hem veda.
  farewell: [
    "gorusuruz", "hosca kal", "hoscakal", "bay bay", "baybay", "kendine iyi bak",
    "iyi geceler", "kapatiyorum",
  ],
  affirm: [
    "evet", "aynen", "dogru", "tamam", "olur", "tabii", "tabi", "onayliyorum",
    "kabul", "he", "oyle", "peki",
  ],
  negate: ["hayir", "yok", "degil", "yanlis", "olmaz"],
};

/** Alışveriş niyetini iptal eden ifadeler: "ürün almak istemiyorum". */
const NEGATION = [
  "istemiyorum", "istemem", "almayacagim", "almam", "gerek yok",
  "vazgectim", "ilgilenmiyorum",
];

const SHOPPING: Intent[] = ["product", "vehicle", "restaurant"];

/** Sohbeti alışverişten çıkaran niyetler — bekleyen soruyu bile geçerler. */
/** Küfür ve kumar da burada: akışın ortasında küfredene "tutarı yaz" denmez. */
export const DISENGAGING: Intent[] = [
  "financial_stress", "pushback", "decline", "profanity", "gambling",
];

/**
 * Bekleyen soruyu geçen niyetler: yanıt hemen verilir, oturum silinmez.
 * `loan_question` da burada — kökleri bu yüzden dar tutuldu (bkz. KEYWORDS).
 */
export const INTERRUPTING: Intent[] = [
  ...DISENGAGING,
  "security_concern", "agent_request", "debt_help", "loan_question",
  "privacy_question", "farewell",
];

/**
 * Başka kelimelerin içinde geçebilen kısa kökler — tam kelime aranır.
 * Ham substring araması "oto"yu "fotoğraf"ın, "masa"yı "masaüstü"nün içinde
 * bulup sohbeti yanlış senaryoya götürüyordu (bkz. intent_service.py).
 */
const EXACT_ONLY = new Set([
  "oto", "bar", "masa", "bot", "hesap", "hesabi", "hesaba", "hey", "saat",
  // Küfür kökleri: "göt" -> "götür" değil, "bok" -> "bokser" değil,
  // "aq" -> "aquapark" değil, "oç" -> "ocak" değil, "piç" -> "picnic" değil.
  "got", "bok", "aq", "oc", "pic",
  // Onay/ret sözcükleri kısa ve her yerde geçiyor: "tamam" -> "tamamen" değil,
  // "olur" -> "olursa" değil, "yok" -> "yokuş" değil.
  "tamam", "olur", "dogru", "tabi", "tabii", "he", "oyle", "peki", "yok", "hayir",
  "kabul", "tsk",
]);

// Parasal zorluk her şeyin önünde: "borçlarıma zor yetişiyorum" cümlesindeki
// "ürün" kelimesi yüzünden ürün senaryosu başlatılamaz.
// Küfür alışverişin önünde ama şikâyetin/retin arkasında: "beni zorluyorsun
// salak bot" cümlesine verilecek en iyi yanıt geri çekilmek, sınır koymak değil.
// Güvenlik her şeyin önünde; insan isteyen kullanıcı bota takılmaz. Kumar
// sıkıntının arkasında: "iddaa borçlarım yüzünden zor durumdayım" cümlesine
// doğru yanıt ret değil, bütçeye birlikte bakmak. Senaryolar dürtü sinyalinin
// önünde: "bu ayakkabıyı çok istiyorum" ürün akışını başlatmalı.
const PRIORITY: Intent[] = [
  "security_concern", "agent_request", "financial_stress", "gambling",
  "pushback", "decline", "profanity", "debt_help", "privacy_question",
  "vehicle", "restaurant", "product", "impulse", "loan_question",
  // Yazılı cevabı olan soru, tabloyu okuyan özetin ve kalıp yanıtların ÖNÜNDE:
  // "nefes payı nedir" sorusuna limit özeti göndermek konuyu değiştirmektir.
  // help'in de önünde — "kalan limiti nasıl kullanırım" cümlesindeki
  // "nasıl kullan" kökü yüzünden kullanıcı "fotoğraf gönder" yanıtı alıyordu.
  "knowledge_question", "limit_question", "help", "greeting",
  // Nezaket sözcükleri en sonda: başka bir şey eşleşmediyse anlamlılar.
  "thanks", "farewell", "affirm", "negate",
];

/** Türkçe aksanları sadeleştirir — "araç" da "arac" da eşleşsin. */
export function normalize(text: string): string {
  return text
    .toLocaleLowerCase("tr")
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/ı/g, "i").replace(/ğ/g, "g").replace(/ş/g, "s")
    .replace(/ö/g, "o").replace(/ü/g, "u").replace(/ç/g, "c");
}

/** Metni kelimelere bölüp tek boşlukla birleştirir — sınır aramasının zemini. */
export function phrase(text: string): string {
  return normalize(text).split(/[^0-9a-z]+/).filter(Boolean).join(" ");
}

const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Kök, metinde kelime sınırında geçiyor mu? Ek alabilir; EXACT_ONLY alamaz. */
export function matches(root: string, haystack: string): boolean {
  const kok = phrase(root);
  if (!kok) return false;
  const son = EXACT_ONLY.has(kok) ? "(?: |$)" : "";
  return new RegExp(`(?:^| )${escapeRe(kok)}${son}`).test(haystack);
}

/** Selamın ardından kaç kelime kalırsa mesaj "sadece selam" olmaktan çıkar. */
const GREETING_TAIL_LIMIT = 3;

/** Bir niyetin köklerini metinden düşürür — geriye kalan asıl konudur. */
function stripRoots(haystack: string, intent: Intent): string {
  let kalan = ` ${haystack} `;
  // Uzun kökler önce: "iyi sabahlar" tek parça düşsün, "iyi" ondan arta kalmasın.
  const kokler = KEYWORDS[intent].map(phrase).filter(Boolean).sort((a, b) => b.length - a.length);
  for (const kok of kokler) {
    const son = EXACT_ONLY.has(kok) ? "(?= |$)" : "\\S*";
    kalan = kalan.replace(new RegExp(` ${escapeRe(kok)}${son}`, "g"), " ");
  }
  return kalan.split(/\s+/).filter(Boolean).join(" ");
}

/** Kullanıcının "bilmiyorum" dediği biçimler (backend: flow._UNKNOWN_CUES). */
const UNKNOWN_CUES = [
  "bilmiyorum", "bilmem", "bilmiyom", "bilemedim", "emin degilim",
  "hatirlamiyorum", "fikrim yok", "bilgim yok", "farketmez", "fark etmez",
];

/** Ad yanıtında bulunmayacak sözcükler (backend: flow._NOT_A_NAME_CUES). */
const NOT_A_NAME_CUES = [
  "pahali", "ucuz", "fiyat", "fiyati", "zam", "para", "butce", "kaldi",
  "olmus", "etmis", "sacma", "fahis", "delilik", "rezalet",
];

const AMOUNT_LIKE = /\d+\s*(?:tl|lira|₺)\b|\d+['’][a-z]{1,3}\b/i;
const VERB_RE =
  /(?:yor|di|du|ti|tu|mis|mus|acak|ecek|acag|eceg|meli|mali)(?:um|im|un|in|uz|iz|sun|sin|sunuz|siniz|lar|ler|yim|yiz|m|n|k|z)?$/;

/** Kullanıcı "bilmiyorum" mu dedi? */
export function readsAsUnknown(text: string): boolean {
  const n = normalize(text).trim();
  return UNKNOWN_CUES.some((cue) => n.includes(cue));
}

/**
 * Bekleyen marka/model/mekân sorusuna verilen yanıt bir AD gibi mi okunuyor?
 * Backend'deki `flow.reads_as_name` ile aynı ölçüler — demo ile sunucu aynı
 * şeyi reddetsin. Temkinli: yalnızca ad OLMADIĞI açık olan metinler elenir.
 */
export function readsAsName(text: string): boolean {
  const ham = text.trim();
  if (!ham) return false;
  if (ham.includes("?") || ham.includes("!")) return false;

  const kelimeler = ham.split(/\s+/).filter(Boolean);
  if (kelimeler.length > 5) return false;

  const n = normalize(ham);
  if (NOT_A_NAME_CUES.some((cue) => n.split(/[^0-9a-z]+/).includes(cue))) return false;
  if (kelimeler.length >= 3 && AMOUNT_LIKE.test(ham)) return false;
  if (
    kelimeler.length >= 3 &&
    n.split(/[^0-9a-z]+/).some((k) => k.length >= 5 && VERB_RE.test(k))
  ) {
    return false;
  }
  return true;
}

export function detectIntent(text: string): Intent | null {
  if (!text.trim()) return null;
  const haystack = phrase(text);
  if (!haystack) return null;

  const matched = new Set<Intent>();
  (Object.keys(KEYWORDS) as Intent[]).forEach((intent) => {
    if (KEYWORDS[intent].some((k) => matches(k, haystack))) matched.add(intent);
  });

  // Bilgi tabanının kökleri KEYWORDS'te değil, sözleşmede duruyor: iki yerde
  // tutulsalardı biri güncellenip diğeri unutulurdu.
  if (hasAnswer(text)) matched.add("knowledge_question");

  // "araba almak istemiyorum" -> araç senaryosu başlatılmaz.
  if (NEGATION.some((k) => matches(k, haystack))) {
    SHOPPING.forEach((i) => matched.delete(i));
  }

  const secilen = PRIORITY.find((i) => matched.has(i)) ?? null;

  // Selam bir ÖNEKTİR, mesajın kendisi değil: "merhaba toplumsal sorunlar üzerine
  // düşünüyorum" yazan kullanıcıya kalıp selamla karşılık verilince asistan
  // cümlenin yarısını duymamış oluyor (backend: intent_service.detect_intent).
  if (secilen === "greeting" && stripRoots(haystack, "greeting").split(" ").filter(Boolean).length >= GREETING_TAIL_LIMIT) {
    return null;
  }

  return secilen;
}

export { tl, range, annuity, round2, MONTHLY_RATE, RETAIL_TERMS, PERSONAL_LOAN_TERMS, INSTALLMENT_TO_INCOME_LIMIT, DTI_LIMIT };
