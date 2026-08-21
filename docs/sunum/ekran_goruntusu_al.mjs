/**
 * Sunum için ekran görüntülerini otomatik çeker.
 *
 * Neden betik: kareler elle çekilince her seferinde biraz farklı oluyor
 * (kaydırma konumu, oturum artığı, pencere boyutu). Betikle çekilince
 * içerik değişince tek komutla hepsi yenilenir ve hepsi aynı ölçüde olur.
 *
 * Ön koşul: backend (8000) ve frontend (5173) ayakta olmalı, ayrıca
 * geçici demo görselleri frontend/public/_gecici_*.{jpg,png} içinde bulunmalı.
 *
 * Çalıştırma (proje kökünden):
 *   node docs/sunum/ekran_goruntusu_al.mjs
 */

import { chromium } from "/tmp/pw/node_modules/playwright/index.mjs";
import { mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const BURASI = dirname(fileURLToPath(import.meta.url));
const CIKTI = resolve(BURASI, "img");
const ADRES = "http://localhost:5173";

// Telefon genişliği: uygulamanın asıl hedef biçimi, ayrıca şablonun dikey
// görsel alanına tam oturuyor. deviceScaleFactor 2 -> retina keskinlik.
const GORUNUM = { width: 430, height: 940 };
const OLCEK = 2;

const bekle = (ms) => new Promise((r) => setTimeout(r, ms));

/** Dosya girdisine, aynı origin'den indirilen bir görseli enjekte eder. */
async function fotografGonder(page, yol, dosyaAdi) {
  await page.evaluate(
    async ([yol, ad]) => {
      const b = await (await fetch(yol)).blob();
      const f = new File([b], ad, { type: b.type });
      const dt = new DataTransfer();
      dt.items.add(f);
      const inp = document.querySelector("input[type=file]");
      inp.files = dt.files;
      inp.dispatchEvent(new Event("change", { bubbles: true }));
    },
    [yol, dosyaAdi],
  );
}

/** Modelin yanıtı gelene kadar bekler.
 *
 * Baloncuk sayısını saymak YETMİYOR: "yazıyor" göstergesi de bir baloncuk,
 * o yüzden sayı istek gider gitmez artıyor ve kare yanıt gelmeden çekiliyordu.
 * Doğru sinyal: gösterge önce belirmeli, SONRA kaybolmalı.
 */
async function yanitBekle(page, _oncekiSayi, azami = 60000) {
  const gosterge = page.locator(".typing");
  try {
    await gosterge.first().waitFor({ state: "visible", timeout: 8000 });
  } catch {
    // Yanıt çok hızlı geldiyse gösterge hiç görünmemiş olabilir.
  }
  try {
    await gosterge.first().waitFor({ state: "detached", timeout: azami });
  } catch {
    console.warn("  ! yanıt zaman aşımına uğradı");
  }
  await bekle(1500); // kartların ve grafiklerin çizilmesi için pay
  return page.locator(".bubble, [class*='bubble']").count();
}

async function mesajYaz(page, metin) {
  const kutu = page.locator("textarea, input[type=text]").first();
  await kutu.fill(metin);
  await kutu.press("Enter");
}

async function temizOturum(page) {
  await page.goto(ADRES, { waitUntil: "networkidle" });
  await page.evaluate(() => localStorage.clear());
  await page.reload({ waitUntil: "networkidle" });
  await bekle(700);
}

async function kaydet(page, ad) {
  const yol = resolve(CIKTI, `${ad}.png`);
  await page.screenshot({ path: yol, fullPage: false });
  console.log(`  kaydedildi: img/${ad}.png`);
}

async function main() {
  mkdirSync(CIKTI, { recursive: true });
  const browser = await chromium.launch();
  const page = await browser.newPage({
    viewport: GORUNUM,
    deviceScaleFactor: OLCEK,
    colorScheme: "light",
  });

  // --- 1. Açılış ekranı -------------------------------------------------
  console.log("1) Açılış");
  await temizOturum(page);
  await kaydet(page, "acilis");

  // --- 2. Araç: gerçek ilan fotoğrafı -----------------------------------
  console.log("2) Araç senaryosu");
  await temizOturum(page);
  let n = await page.locator(".bubble, [class*='bubble']").count();
  await fotografGonder(page, "/_gecici_arac.jpg", "opel_astra_ilan.jpg");
  n = await yanitBekle(page, n);
  await kaydet(page, "demo-arac");

  // --- 3. Restoran: gerçek mekân fotoğrafı ------------------------------
  console.log("3) Restoran senaryosu");
  await temizOturum(page);
  n = await page.locator(".bubble, [class*='bubble']").count();
  await fotografGonder(page, "/_gecici_restoran.jpg", "huqqa_restoran.jpg");
  n = await yanitBekle(page, n);
  await kaydet(page, "demo-restoran");

  // --- 4. Ürün: karar ve teklifler --------------------------------------
  console.log("4) Ürün senaryosu");
  await temizOturum(page);
  n = await page.locator(".bubble, [class*='bubble']").count();
  await fotografGonder(page, "/_gecici_urun.png", "nike_air_force.png");
  n = await yanitBekle(page, n);
  await kaydet(page, "demo-urun-tanima");

  // Elimizdeki ürün görseli bir çizim; model bunu doğru biçimde tanımıyor ve
  // uydurmak yerine soruyor. Bu kare "halüsinasyon yönetimi" slaydına gidiyor.
  // Karar kartını görebilmek için akışı metinle tamamlıyoruz: önce ürün adı,
  // sonra fiyat. (Gerçek bir ürün fotoğrafı gelirse bu iki adım gerekmez.)
  await mesajYaz(page, "Nike Air Force 1");
  n = await yanitBekle(page, n);
  await mesajYaz(page, "4600");
  n = await yanitBekle(page, n);
  await page.evaluate(() => {
    const k = document.querySelector(".chat, main, [class*='chat']") || document.body;
    k.scrollTop = k.scrollHeight;
    window.scrollTo(0, document.body.scrollHeight);
  });
  await bekle(700);
  await kaydet(page, "demo-urun-karar");

  await browser.close();
  console.log("\nBitti.");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
