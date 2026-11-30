// The Calendar's on/off switches are kept with your login (F53, the "calendar_hidden" pref): a calendar switched off
// stays off on the next visit and on another device, and the morning briefing skips it too. What this browser kept
// before (localStorage "logos-cal-hidden") is moved to the login once, then forgotten here. Phone and desktop. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

let kept = null, puts = 0;
async function watchPrefs(page) {
  await page.route('**/api/v2/me/prefs', async (r) => {
    const b = JSON.parse(r.request().postData() || '{}');
    if ('calendar_hidden' in b) { kept = b.calendar_hidden; puts += 1; }
    r.fulfill({ json: {} });
  });
  await page.route('**/api/v2/me', async (r) => {
    const res = await r.fetch(); const me = await res.json();
    if (kept) me.prefs = { ...(me.prefs || {}), calendar_hidden: kept };
    r.fulfill({ json: me });
  });
}
const pressed = (page, name) => page.locator('.cal-legend .cal-chip', { hasText: name }).first().getAttribute('aria-pressed');
const local = (page) => page.evaluate(() => localStorage.getItem('logos-cal-hidden'));

for (const [n, vp, touch] of [['phone', { width: 390, height: 844 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  kept = null; puts = 0;
  await watchPrefs(page);
  // A switch from before, kept only in this browser.
  await page.addInitScript(() => { if (!sessionStorage.getItem('seeded')) { sessionStorage.setItem('seeded', '1'); localStorage.setItem('logos-cal-hidden', '["bere"]'); } });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1200);
  ok(await pressed(page, 'Béré') === 'false', `${n}: the calendar switched off in this browser is still off`);
  ok(JSON.stringify(kept) === '["bere"]', `${n}: it is moved to your login (${JSON.stringify(kept)})`);
  ok(await local(page) === null, `${n}: and forgotten in this browser once saved`);
  await page.locator('.cal-legend .cal-chip', { hasText: 'Household' }).first().click(); await page.waitForTimeout(300);
  ok(JSON.stringify([...(kept || [])].sort()) === '["bere","household"]', `${n}: switching Household off is saved with your login (${JSON.stringify(kept)})`);
  await page.reload(); await page.waitForTimeout(1200);
  ok(await pressed(page, 'Household') === 'false' && await pressed(page, 'Béré') === 'false', `${n}: both stay off on the next visit`);
  const before = puts;
  await page.locator('.cal-legend .cal-chip', { hasText: 'Béré' }).first().click(); await page.waitForTimeout(300);
  ok(JSON.stringify(kept) === '["household"]' && puts === before + 1, `${n}: switching Béré back on is saved too (${JSON.stringify(kept)})`);
  // Another device: nothing in its browser, the login's switches apply.
  const other = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page2 = await other.newPage();
  await watchPrefs(page2);
  await page2.goto(`${BASE}/#/calendar`); await page2.waitForTimeout(1200);
  ok(await pressed(page2, 'Household') === 'false' && await pressed(page2, 'Béré') === 'true', `${n}: another device shows the same switches`);
  await other.close();
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
