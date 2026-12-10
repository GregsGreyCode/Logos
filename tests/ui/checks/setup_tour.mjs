// The set-up's bar (gateway/ui/setup-tour.js; see checks/onboarding.mjs for a whole run). Since 10 Dec the set-up does
// not stop at each Settings page: "Make it yours" is one short list, and a page opened from it has the bar with the
// way back. Here: nobody is offered it on Home; Settings › Tips › Set up again starts it; the bar says where the
// set-up is, has no Next or Back through pages, stays when another screen is opened, keeps its place over a reload,
// goes with Leave, and tips do not show over it. Run this way it writes nothing.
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
  const step = () => page.locator('.setup').getAttribute('data-step').catch(() => null);
  const at = (id) => until(async () => (await step()) === id);
  const onPage = (id) => until(async () => new RegExp(`#/settings/${id}$`).test(page.url()) && await bar.locator('.tour-count').count() === 1);
  // Through the set-up's first pages, with Next, to the list.
  const toList = async () => {
    for (let k = 0; k < 4 && (await step()) !== 'yours'; k += 1) {
      const was = await step();
      await press(page.locator(`.setup[data-step="${was}"] .setup-next`));
      await until(async () => (await step()) !== was);
    }
  };
  await page.goto(`${BASE}/#/home`); await page.waitForSelector('.home-widgets [data-widget]'); await page.waitForTimeout(1500);
  ok(await bar.count() === 0, `${label}: nobody is offered it on Home (a new person gets the set-up by itself; see onboarding.mjs)`);
  await page.evaluate(() => { location.hash = '#/settings/tips'; });
  await page.waitForSelector('.setup-again a');
  st.prefs.tips_seen = ['home', 'settings', 'settings/tips']; st.puts.length = 0;
  await press(page.locator('.setup-again a'));
  await until(() => page.locator('.setup[data-step="welcome"]').count());
  ok(await bar.count() === 0, `${label}: Set up again starts at Welcome, the whole screen, with no bar`);
  await toList();
  const [, first, total] = (await page.locator('.setup-count').textContent()).match(/Step (\d+) of (\d+)/).map(Number);
  ok(await at('yours') && await bar.count() === 0 && total <= 5 && first === total - 1, `${label}: then "Make it yours", the last step before Done (step ${first} of ${total})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  await page.screenshot({ path: `${OUT}/setup_tour_${label}.png` });
  st.prefs.tips_seen = [];
  await press(page.locator('.setup-more > summary'));
  await press(page.locator('.setup-choice-layout'));
  ok(await onPage('layout') && new RegExp(`Step ${first} of ${total}`).test(await bar.innerText()) && /Make it yours/.test(await bar.innerText()), `${label}: a row opens its Settings page, with the bar (${(await bar.innerText()).replace(/\s+/g, ' ').slice(0, 60)})`);
  ok(await bar.locator('.tour-return').count() === 1 && await bar.locator('.tour-next, .tour-back').count() === 0, `${label}: the bar has Back to set-up, no Next or Back through pages`);
  const box = await bar.boundingBox(), vp = page.viewportSize();
  ok(box && box.x >= 0 && box.x + box.width <= vp.width + 1 && box.y + box.height <= vp.height, `${label}: the bar is inside the screen`);
  if (label === 'phone') { const tb = await page.locator('.tabbar, nav.tabs, .tab-bar').first().boundingBox().catch(() => null); if (tb) ok(box.y + box.height <= tb.y + 1, `${label}: above the bottom bar`); }
  await page.waitForTimeout(1200);
  ok(await page.locator('.tip-card').count() === 0, `${label}: no first-visit tip over the set-up`);
  st.prefs.tips_seen = ['home', 'settings', 'lists'];
  // Another screen: the bar stays; a reload keeps it; Back to set-up returns to the list.
  await page.evaluate(() => { location.hash = '#/lists'; });
  ok(await until(() => /#\/lists/.test(page.url())) && await until(() => bar.locator('.tour-return').count()), `${label}: elsewhere, the bar is still there`);
  await page.reload();
  ok(await until(() => bar.locator('.tour-return').count()) && new RegExp(`Step ${first} of ${total}`).test(await bar.innerText()), `${label}: a reload keeps the place`);
  await press(bar.locator('.tour-return'));
  ok(await at('yours') && await bar.count() === 0, `${label}: Back to set-up returns to the list`);
  await press(page.locator('.setup-next'));
  ok(await at('done') && new RegExp(`Step ${total} of ${total}`).test(await page.locator('.setup-count').textContent()), `${label}: Next from the list is Done, the last of the count`);
  await press(page.locator('.setup-next'));
  ok(await until(() => /#\/home$/.test(page.url())) && await bar.count() === 0, `${label}: Open Home, with no bar`);
  // Again, and Leave on the bar.
  await page.evaluate(() => { location.hash = '#/setup/welcome'; });
  await until(() => page.locator('.setup[data-step="welcome"]').count());
  await toList();
  await press(page.locator('.setup-more > summary'));
  await press(page.locator('.setup-choice-appearance'));
  await onPage('appearance');
  ok(/^Leave$/.test(await bar.locator('.tour-leave').textContent()), `${label}: run again, the bar has Leave`);
  await press(bar.locator('.tour-leave'));
  ok(await until(async () => await bar.count() === 0) && /#\/settings\/appearance/.test(page.url()), `${label}: Leave ends it, where they are`);
  ok(!st.puts.some((b) => 'onboarded' in b || 'onboard_step' in b || 'setup_tour' in b), `${label}: run again, it keeps nothing with the login (${JSON.stringify(st.puts).slice(0, 80)})`);
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
