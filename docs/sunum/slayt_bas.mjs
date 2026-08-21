/**
 * HTML slaytlarını yüksek çözünürlüklü PNG'ye basar.
 *
 * 1920x1080 tuval, deviceScaleFactor 2 -> 3840x2160 kare. Projeksiyon
 * çözünürlüğünün iki katı; slayt tam sayfa gösterildiğinde bile keskin kalır.
 *
 * Çalıştırma (proje kökünden):
 *   node docs/sunum/slayt_bas.mjs
 */

import { chromium } from "/tmp/pw/node_modules/playwright/index.mjs";
import { mkdirSync, rmSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const BURASI = dirname(fileURLToPath(import.meta.url));
const CIKTI = resolve(BURASI, "kare");
const KAYNAK = "file://" + resolve(BURASI, "slaytlar.html");

rmSync(CIKTI, { recursive: true, force: true });
mkdirSync(CIKTI, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({
  viewport: { width: 1920, height: 1080 },
  deviceScaleFactor: 2,
});

await page.goto(KAYNAK, { waitUntil: "networkidle" });
// Web fontlarının yüklenmesini bekle: aksi hâlde ilk kareler yedek fontla basılıyor.
await page.evaluate(() => document.fonts.ready);
await page.waitForTimeout(1200);

const slaytlar = page.locator(".slide");
const n = await slaytlar.count();

// Taşma denetimi: kare basmadan önce, sessiz kırpılma olmasın.
const tasan = await page.evaluate(() =>
  [...document.querySelectorAll(".slide")]
    .map((s, i) => ({ s: i + 1, fazla: s.querySelector(".ic").scrollHeight - s.querySelector(".ic").clientHeight }))
    .filter((x) => x.fazla > 0),
);
if (tasan.length) {
  console.error("TAŞMA VAR, basım durduruldu:", JSON.stringify(tasan));
  await browser.close();
  process.exit(1);
}

for (let i = 0; i < n; i++) {
  const ad = `slayt-${String(i + 1).padStart(2, "0")}.png`;
  await slaytlar.nth(i).screenshot({ path: resolve(CIKTI, ad) });
  console.log(`  ${ad}`);
}

await browser.close();
console.log(`\n${n} kare basıldı -> docs/sunum/kare/`);
