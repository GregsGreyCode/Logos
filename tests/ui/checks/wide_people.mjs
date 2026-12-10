// The Household page on a wide screen (29 Nov: "when a screen is wide enough every page should take advantage of it";
// 10 Dec: the page is laid out like a Settings page, setting.js blocks): with room its groups flow into columns
// (People and the household, Invited and Removed, Manage); on a small laptop and a phone they are one under the
// other. Honours $PORT.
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
  await page.goto(`${BASE}/#/people`); await page.waitForSelector('.people-manage:not([hidden])'); await page.waitForTimeout(600);
  const at = (sel) => page.locator(sel).first().evaluate((e) => { const r = e.getBoundingClientRect(); return { x: Math.round(r.left), y: Math.round(r.top), r: Math.round(r.right) }; });
  const people = await at('.st-group[aria-label="People"]:not([hidden])'), manage = await at('.people-manage');
  if (side) ok(manage.x > people.r && manage.y < people.y + 400, `${n}: the groups flow into columns (People at ${people.x}, Manage at ${manage.x})`);
  else ok(manage.x === people.x && manage.y > people.y, `${n}: one under the other`);
  const lefts = await page.locator('.people-blocks .st-h').evaluateAll((hs) => hs.map((e) => { const row = e.parentElement.querySelector('.st-row'); return [Math.round(e.getBoundingClientRect().left), row ? Math.round(row.getBoundingClientRect().left) : null]; }));
  ok(lefts.length >= 4 && lefts.every(([a, b]) => b === null || a === b), `${n}: each heading starts where its rows do (${lefts.join(' ')})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing spills sideways`);
  await page.screenshot({ path: `${OUT}/people-wide-${w}.png`, fullPage: true });
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
