// People on a wide screen (Greg, 29 Nov: "when a screen is wide enough every page should take advantage of it"): from
// 1280 px the People, Invited/Removed and Sites groups sit side by side instead of one 760 px column; below that they
// stay one under the other. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, side] of [[1920, 1080, true], [1440, 900, true], [1024, 768, false], [412, 915, false]]) {
  const n = `${w}`;
  const page = await browser.newPage(w < 600 ? { viewport: { width: w, height: hgt }, isMobile: true, hasTouch: true } : { viewport: { width: w, height: hgt } });
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/people`); await page.waitForTimeout(1500);
  const at = (sel) => page.locator(sel).first().evaluate((e) => { const r = e.getBoundingClientRect(); return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width) }; });
  const people = await at('.people-list'), invited = await at('.set-group[aria-label="Invited"]'), sites = await at('.set-group[aria-label="Sites"]');
  if (side) {
    ok(invited.x > people.x && sites.x > invited.x && Math.abs(invited.y - people.y) < 2 && Math.abs(sites.y - people.y) < 2, `${n}: People, Invited and Sites side by side`);
    const first = async (sel) => page.locator(`${sel} .set-row`).first().evaluate((e) => Math.round(e.getBoundingClientRect().top));
    ok(Math.abs((await first('.people-list')) - (await first('.set-group[aria-label="Sites"]'))) < 3, `${n}: their first rows line up (${await first('.people-list')} vs ${await first('.set-group[aria-label="Sites"]')})`);
  } else {
    ok(invited.x === people.x && invited.y > people.y && sites.y > invited.y, `${n}: one under the other, as before`);
  }
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing spills sideways`);
  await page.screenshot({ path: `${OUT}/people-wide-${w}.png`, fullPage: true });
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
