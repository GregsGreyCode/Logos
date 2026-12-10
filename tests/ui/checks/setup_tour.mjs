// The set-up's walk through the Settings pages (9 Dec; gateway/ui/setup-tour.js; 10 Dec one thing with the first-run
// pages of onboarding.js, see checks/onboarding.mjs for the whole run). Here: the bar itself. Nobody is offered it on
// Home; Settings › Tips › Set up again starts it; after its own first pages the bar is over the real Settings pages,
// says where they are in one count, goes on and back, stays with a way back when Settings is left, keeps its place over
// a reload, ends at the Done page or with Leave, and tips do not show over it. Run this way it writes nothing.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [label, opts] of [['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true }], ['desktop', { viewport: { width: 1440, height: 900 } }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const st = { prefs: { tips_seen: [] }, puts: [] };
  await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); delete d.prefs.onboarded; Object.assign(d.prefs, st.prefs); await route.fulfill({ json: d }); });
  await page.route('**/api/v2/me/prefs', async (route) => { if (route.request().method() !== 'PUT') return route.continue(); const b = JSON.parse(route.request().postData()); st.puts.push(b); Object.assign(st.prefs, b); await route.fulfill({ json: { ok: true } }); });
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const bar = page.locator('.tour-bar');
  const onPage = (id) => until(async () => new RegExp(`#/settings/${id}$`).test(page.url()) && await bar.locator('.tour-count').count() === 1);
  // Through the set-up's own first pages, with Next, until the bar is there.
  const ownPages = async () => {
    for (let k = 0; k < 4 && !(await bar.count()); k += 1) {
      const was = await page.locator('.setup').getAttribute('data-step');
      await press(page.locator(`.setup[data-step="${was}"] .setup-next`));
      await until(async () => await bar.count() === 1 || (await page.locator('.setup').getAttribute('data-step').catch(() => was)) !== was);
    }
  };
  await page.goto(`${BASE}/#/home`); await page.waitForSelector('.home-widgets [data-widget]'); await page.waitForTimeout(1500);
  ok(await bar.count() === 0, `${label}: nobody is offered it on Home (a new person gets the set-up by itself; see onboarding.mjs)`);
  // From Settings › Tips: its own first pages, then the bar over the Settings pages.
  await page.evaluate(() => { location.hash = '#/settings/tips'; });
  await page.waitForSelector('.setup-again a');
  st.prefs.tips_seen = ['home', 'settings', 'settings/tips']; st.puts.length = 0;
  await press(page.locator('.setup-again a'));
  await until(() => page.locator('.setup[data-step="welcome"]').count());
  ok(await bar.count() === 0, `${label}: Set up again starts at Welcome, the whole screen, with no bar`);
  await ownPages();
  ok(await onPage('appearance') && /Step \d+ of \d+/.test(await bar.innerText()) && /Appearance/.test(await bar.innerText()), `${label}: then the first Settings page, Appearance, with the bar (${(await bar.innerText()).replace(/\s+/g, ' ').slice(0, 60)})`);
  const [, first, total] = (await bar.innerText()).match(/Step (\d+) of (\d+)/).map(Number);
  ok(first > 1 && total > first, `${label}: one count for its own pages and the Settings pages (step ${first} of ${total})`);
  const box = await bar.boundingBox(), vp = page.viewportSize();
  ok(box && box.x >= 0 && box.x + box.width <= vp.width + 1 && box.y + box.height <= vp.height, `${label}: the bar is inside the screen`);
  if (label === 'phone') { const tb = await page.locator('.tabbar, nav.tabs, .tab-bar').first().boundingBox().catch(() => null); if (tb) ok(box.y + box.height <= tb.y + 1, `${label}: above the bottom bar`); }
  st.prefs.tips_seen = [];
  await press(bar.locator('.tour-next'));
  ok(await onPage('layout') && new RegExp(`Step ${first + 1} of`).test(await bar.innerText()), `${label}: Next goes to the next page, Layout`);
  await page.waitForTimeout(1200);
  ok(await page.locator('.tip-card').count() === 0, `${label}: no first-visit tip over the walk`);
  st.prefs.tips_seen = ['home', 'settings', 'lists'];
  await press(bar.locator('.tour-back'));
  ok(await onPage('appearance'), `${label}: Back goes back`);
  await press(bar.locator('.tour-back'));
  ok(await until(() => page.locator('.setup').count()) && await bar.count() === 0, `${label}: Back from the first Settings page is the set-up's own page before it`);
  await press(page.locator('.setup-next')); await onPage('appearance');
  await press(bar.locator('.tour-next')); await onPage('layout');
  // Away from Settings: the bar stays, with the way back.
  await page.evaluate(() => { location.hash = '#/lists'; });
  ok(await until(() => bar.locator('.tour-return').count()) && await bar.locator('.tour-next').count() === 0, `${label}: elsewhere, the bar offers the way back to the step`);
  await press(bar.locator('.tour-return'));
  ok(await onPage('layout'), `${label}: and it returns`);
  await page.reload();
  ok(await onPage('layout') && new RegExp(`Step ${first + 1} of ${total}`).test(await bar.innerText()), `${label}: a reload keeps the place`);
  const seen = ['appearance', 'layout'];
  for (let i = 0; i < 14 && await bar.locator('.tour-next').count(); i += 1) {
    const u = page.url(); await press(bar.locator('.tour-next')); await until(() => page.url() !== u);
    if (/#\/settings\//.test(page.url())) seen.push(page.url().split('/settings/')[1]);
    if (seen.length === 3) { ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`); await page.screenshot({ path: `${OUT}/setup_tour_${label}.png` }); }
  }
  ok(new Set(seen).size === seen.length && seen.length === total - first, `${label}: every page once (${seen.join(', ')})`);
  ok(await until(() => page.locator('.setup[data-step="done"]').count()) && await bar.count() === 0 && new RegExp(`Step ${total} of ${total}`).test(await page.locator('.setup-count').textContent()), `${label}: then the Done page, the whole screen, the last of the count`);
  await press(page.locator('.setup-next'));
  ok(await until(() => /#\/home$/.test(page.url())) && await bar.count() === 0, `${label}: Open Home, with no bar`);
  // Again, and Leave on the bar.
  await page.evaluate(() => { location.hash = '#/setup/welcome'; });
  await until(() => page.locator('.setup[data-step="welcome"]').count());
  await ownPages();
  await onPage('appearance');
  ok(/^Leave$/.test(await bar.locator('.tour-leave').textContent()), `${label}: run again, the bar has Leave`);
  await press(bar.locator('.tour-leave'));
  ok(await until(async () => await bar.count() === 0) && /#\/settings\/appearance/.test(page.url()), `${label}: Leave ends it, where they are`);
  ok(!st.puts.some((b) => 'onboarded' in b || 'onboard_step' in b || 'setup_tour' in b), `${label}: run again, it keeps nothing with the login (${JSON.stringify(st.puts).slice(0, 80)})`);
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
