// A list on Home opens the Lists page on that list, on a phone and a desktop alike (Greg, 4 Dec): not the Home Assistant
// app (the phone, before) and not the copy in the Brain (the desktop, before).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const PORT = process.env.PORT || 8779, URL = `http://127.0.0.1:${PORT}`;
const ok = (c, m) => { console.log(`${c ? 'PASS' : 'FAIL'} ${m}`); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--no-sandbox'] });
for (const [n, viewport] of [['phone', { width: 412, height: 915 }], ['desktop', { width: 1300, height: 900 }]]) {
  const ctx = await browser.newContext({ viewport, hasTouch: n === 'phone', isMobile: n === 'phone' });
  const page = await ctx.newPage();
  await page.goto(`${URL}/#/home`); await page.waitForSelector('.home-list-card');
  const hrefs = await page.$$eval('.home-lists a.home-list-card, .home-lists a.home-list-head, .home-lists a.home-list-more', (as) => as.map((a) => a.getAttribute('href')));
  ok(hrefs.length > 0 && hrefs.every((x) => x.startsWith('#/lists/')), `${n}: every list on Home links to the Lists page (${hrefs.length} links)`);
  const card = page.locator('.home-lists a.home-list-card, .home-lists a.home-list-head').first();        // Shopping list: on both screens' fixtures
  const name = await card.locator('strong').textContent();
  await card.click(); await page.waitForSelector('.lists-board .list-card');
  ok(new globalThis.URL(page.url()).hash === `#/lists/${encodeURIComponent(name)}`, `${n}: a click on ${name} goes to Lists, in Logos`);
  await page.waitForTimeout(500);
  const box = await page.locator(`.list-card[aria-label="${name}"]`).boundingBox();
  ok(box && box.y >= 0 && box.y < viewport.height - 60, `${n}: and ${name} is in view there (top at ${box && Math.round(box.y)} px)`);
  await page.screenshot({ path: `${process.argv[2]}/home-list-opens-${n}.png` });
  await ctx.close();
}
await browser.close();
