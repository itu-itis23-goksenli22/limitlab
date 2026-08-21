/**
 * Bilgi tabanı — backend'deki `knowledge_service.py` karşılığı.
 *
 * Cevaplar burada YAZILMAZ: ikisi de `contracts/knowledge-base.json` dosyasını
 * okur. Metnin iki kopyası olsaydı biri güncellenip diğeri unutulurdu ve mock
 * mod sessizce sunucudan ayrılırdı — personalarda ve eşiklerde tam olarak bu
 * yaşandığı için ikisi de sözleşmeye taşınmıştı (bkz. demoEngine.ts).
 *
 * Eşleşme mantığı da birebir aynı: kelime sınırında kök arama, en özgül kök
 * kazanır. `matches`/`phrase` demoEngine'den gelir, ikinci bir kopyası yok.
 */

import kb from "@contracts/knowledge-base.json";
import type { UserProfile } from "../types/contract";
import { DTI_LIMIT, INSTALLMENT_TO_INCOME_LIMIT, MONTHLY_RATE, RETAIL_TERMS, matches, phrase, tl } from "./demoEngine";

/**
 * Tek kök: ya bir ifade ("nefes payi"), ya da HEPSİ birden geçmesi gereken
 * ifadeler (["kalan", "nasil kullan"]). Grup biçimi, kullanıcının araya kendi
 * rakamlarını sıkıştırdığı cümleler için: "O kalan 50000i nasıl kullanabiliyorum
 * 300000deki" cümlesinde bitişik hiçbir kalıp tutmuyor.
 */
type Root = string | string[];

export interface KnowledgeEntry {
  id: string;
  soru: string;
  kokler: Root[];
  cevap: string;
  etiketler?: string[];
}

export const ENTRIES = kb.entries as KnowledgeEntry[];

/** 0.5 -> "50". Oranlar sözleşmede kesir, metinde yüzde yazılıyor. */
function percent(rate: number): string {
  const deger = rate * 100;
  return Number.isInteger(deger) ? String(deger) : deger.toFixed(1).replace(".", ",");
}

/** Kök metne uyuyorsa özgüllüğü, uymuyorsa 0. Grup kökte HEPSİ eşleşmeli. */
function rootScore(root: Root, haystack: string): number {
  const parcalar = typeof root === "string" ? [root] : root;
  let toplam = 0;
  for (const parca of parcalar) {
    if (!matches(parca, haystack)) return 0;
    toplam += phrase(parca).length;
  }
  return toplam;
}

/** Metne en iyi uyan kayıt; eşleşme yoksa null (mevcut davranışa düşülür). */
export function lookup(text: string): KnowledgeEntry | null {
  if (!text.trim()) return null;
  const haystack = phrase(text);
  if (!haystack) return null;

  let enIyi: KnowledgeEntry | null = null;
  let enIyiPuan = 0;
  for (const entry of ENTRIES) {
    const puan = Math.max(0, ...entry.kokler.map((k) => rootScore(k, haystack)));
    // Kesin ">": eşit puanda dosyadaki ilk kayıt kazanır, yani sıralama
    // sözleşmeden okunabilir kalır (backend'deki kararlı `sorted` ile aynı).
    if (puan > enIyiPuan) {
      enIyi = entry;
      enIyiPuan = puan;
    }
  }
  return enIyi;
}

/**
 * Yer tutucuları aktif personadan ve eşiklerden doldurur.
 *
 * Rakamlar metne elle yazılmaz: persona değiştiğinde ya da eşik güncellendiğinde
 * cevabın sessizce eskimemesi için hepsi tek kaynaktan okunur.
 */
export function render(entry: KnowledgeEntry, p: UserProfile): string {
  const degerler: Record<string, string> = {
    ad: p.firstName,
    gelir: tl(p.monthlyIncome),
    gider: tl(p.monthlyExpenses),
    taksit: tl(p.existingMonthlyDebt),
    nefes_payi: tl(p.disposableIncome),
    hazir_limit: tl(p.availableLimit),
    toplam_limit: tl(p.totalLimit),
    kullanilan_limit: tl(p.totalLimit - p.availableLimit),
    artirim: tl(p.maxLimitIncrease),
    toplam_kapasite: tl(p.availableLimit + p.maxLimitIncrease),
    aylik_faiz: percent(MONTHLY_RATE),
    // Basit yıllık karşılık: aylık x 12 (backend: Settings.loan_annual_rate).
    yillik_faiz: percent(MONTHLY_RATE * 12),
    dti_limit: percent(DTI_LIMIT),
    taksit_gelir_limiti: percent(INSTALLMENT_TO_INCOME_LIMIT),
    perakende_vadeler: RETAIL_TERMS.join("/"),
  };
  // Tanımsız yer tutucu sohbeti düşürmez: ham hâliyle bırakılır. Eksik
  // doldurma, yanlış rakamdan iyidir (backend: knowledge_service.render).
  return entry.cevap.replace(/\{(\w+)\}/g, (ham, anahtar: string) =>
    anahtar in degerler ? degerler[anahtar] : ham,
  );
}

/** Niyet tespitinin sorması için: bu metnin yazılı bir cevabı var mı? */
export function hasAnswer(text: string): boolean {
  return lookup(text) !== null;
}
