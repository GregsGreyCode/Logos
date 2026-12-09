// The set-up walkthrough (9 Dec; gateway/ui/setup-tour.js): a new person is offered it once on Home; it takes them
// through the Settings pages of their own choices, one after another, with a bar that says where they are; leaving
// Settings keeps the bar with a way back; Done or Leave is kept with the login; Settings › Tips starts it again; someone
// who knows their way round (a tip seen) is not offered it. Tips do not show over it.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [label, opts] of [['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true }], ['desktop', { viewport: { width: 1440, height: 900 } }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const st = { prefs: { tips_seen: [] }, puts: [] };
  await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); delete d.prefs.setup_tour; Object.assign(d.prefs, st.prefs); await route.fulfill({ json: d }); });
  await page.route('**/api/v2/me/prefs', async (route) => { const b = JSON.parse(route.request().postData()); st.puts.push(b); Object.assign(st.prefs, b); await route.fulfill({ json: { ok: true } }); });
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const bar = page.locator('.tour-bar');
  await page.goto(`${BASE}/#/home`); await page.waitForSelector('.home-widgets [data-widget]'); await page.waitForTimeout(1500);
  ok(await bar.count() === 1 && /Set up Logos your way/.test(await bar.innerText()) && await page.locator('.tip-card').count() >= 0, `${label}: a new person is offered the walkthrough on Home`);
  const box = await bar.boundingBox(), vp = page.viewportSize();
  ok(box && box.x >= 0 && box.x + box.width <= vp.width + 1 && box.y + box.height <= vp.height, `${label}: the bar is inside the screen`);
  if (label === 'phone') { const tb = await page.locator('.tabbar, nav.tabs, .tab-bar').first().boundingBox().catch(() => null); if (tb) ok(box.y + box.height <= tb.y + 1, `${label}: above the bottom bar`); }
  await press(bar.locator('.tour-start')); await page.waitForTimeout(1500);
  ok(/#\/settings\/appearance/.test(page.url()) && /Step 1 of \d+/.test(await bar.innerText()) && /Appearance/.test(await bar.innerText()), `${label}: Start opens the first page, Appearance (${(await bar.innerText()).replace(/\s+/g, ' ').slice(0, 60)})`);
  ok(st.prefs.setup_tour === 'started', `${label}: kept with the login, so it is not offered again`);
  ok(await page.locator('.tip-card').count() === 0, `${label}: no first-visit tip over the walkthrough`);
  const total = Number((await bar.innerText()).match(/of (\d+)/)[1]);
  ok(await bar.locator('.tour-back').count() === 0, `${label}: no Back on the first step`);
  await press(bar.locator('.tour-next')); await page.waitForTimeout(1200);
  ok(/#\/settings\/layout/.test(page.url()) && /Step 2 of/.test(await bar.innerText()), `${label}: Next goes to the second page, Layout`);
  await press(bar.locator('.tour-back')); await page.waitForTimeout(900);
  ok(/#\/settings\/appearance/.test(page.url()), `${label}: Back goes back`);
  await press(bar.locator('.tour-next')); await page.waitForTimeout(900);
  // Away from Settings: the bar stays, with the way back.
  await page.evaluate(() => { location.hash = '#/lists'; }); await page.waitForTimeout(1200);
  ok(await bar.locator('.tour-return').count() === 1 && await bar.locator('.tour-next').count() === 0, `${label}: elsewhere, the bar offers the way back to the step`);
  await press(bar.locator('.tour-return')); await page.waitForTimeout(1200);
  ok(/#\/settings\/layout/.test(page.url()), `${label}: and it returns`);
  await page.reload(); await page.waitForTimeout(2000);
  ok(await bar.count() === 1 && /Step 2 of/.test(await bar.innerText()), `${label}: a reload keeps the place`);
  const seen = ['layout'];
  for (let i = 2; i < total; i += 1) { await press(bar.locator('.tour-next')); await page.waitForTimeout(900); seen.push(page.url().split('/settings/')[1]); }
  ok(new Set(seen).size === seen.length && await bar.locator('.tour-done').count() === 1 && new RegExp(`Step ${total} of ${total}`).test(await bar.innerText()), `${label}: every page once, then Done (${seen.join(', ')})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  await page.screenshot({ path: `${OUT}/setup_tour_${label}.png` });
  await press(bar.locator('.tour-done')); await page.waitForTimeout(1200);
  ok(await bar.count() === 0 && st.prefs.setup_tour === 'done' && /#\/home/.test(page.url()), `${label}: Done ends it, kept, and goes Home with no bar`);
  // Again, from Settings › Tips.
  await page.evaluate(() => { location.hash = '#/settings/tips'; }); await page.waitForTimeout(1500);
  await press(page.getByRole('button', { name: 'Go through the set-up walkthrough again' })); await page.waitForTimeout(1500);
  ok(/#\/settings\/appearance/.test(page.url()) && /Step 1 of/.test(await bar.innerText()), `${label}: Settings › Tips starts it again`);
  await press(bar.locator('.tour-leave')); await page.waitForTimeout(600);
  ok(await bar.count() === 0 && st.prefs.setup_tour === 'left', `${label}: Leave ends it`);
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
{ // someone who knows their way round is not offered it
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  await page.goto(`${BASE}/#/home`); await page.waitForSelector('.home-widgets [data-widget]'); await page.waitForTimeout(1500);
  ok(await page.locator('.tour-bar').count() === 0, 'someone who has seen the tips is not offered the walkthrough');
  await ctx.close();
}
await browser.close();
