// Compact or Full on the desktop grid (Greg, 29 Nov: "plenty of wasted space below weather and next"): a widget made taller
// by hand, then switched to the other size, is as tall as its new content, not the old height with a gap under it.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const store = { widget_grid: { weather: { x: 0, y: 0, w: 4, h: 17 }, next: { x: 0, y: 17, w: 4, h: 19 }, messages: { x: 4, y: 0, w: 4, h: 0 } },
  widget_sizes: { next: 'full' } };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
await ctx.route('**/api/v2/me/prefs', async (r) => { Object.assign(store, JSON.parse(r.request().postData() || '{}')); await r.fulfill({ json: { ok: true } }); });
await ctx.route('**/api/v2/me', async (route) => { const res = await route.fetch(); const d = await res.json(); d.prefs = { ...d.prefs, ...JSON.parse(JSON.stringify(store)) }; await route.fulfill({ json: d }); });
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}#/home`); await page.waitForTimeout(2500);
const gap = () => page.$eval('.home-widget[data-widget="next"]', (e) => {
  const b = e.getBoundingClientRect(), kids = [...e.children].filter((c) => !c.classList.contains('widget-bar') && getComputedStyle(c).position !== 'absolute');
  return Math.round(b.bottom - Math.max(...kids.map((k) => k.getBoundingClientRect().bottom)));
});
await page.locator('.home-edit-link:visible, .home-edit-foot:visible').click(); await page.waitForTimeout(500);
await page.locator('.home-widget[data-widget="next"] .widget-size button', { hasText: 'Compact' }).click(); await page.waitForTimeout(600);
await page.locator('.home-edit-link:visible, .home-edit-foot:visible').click(); await page.waitForTimeout(500);
const g = await gap();
ok(g < 24, `Next switched to Compact is as tall as what it shows (gap under it ${g} px)`);
ok(store.widget_grid.next && store.widget_grid.next.h === 0, `and its place is kept as "as tall as its content" (h ${store.widget_grid.next && store.widget_grid.next.h})`);
// Greg, 30 Nov: a Compact widget that comes with an older, taller saved height (from before heights said which size they
// were stretched at) opens as tall as what it shows, without switching sizes first.
store.widget_grid = { weather: { x: 0, y: 0, w: 4, h: 0 }, next: { x: 0, y: 20, w: 4, h: 40 }, messages: { x: 4, y: 0, w: 4, h: 0 } };
store.widget_sizes = { next: 'compact' };
await page.reload(); await page.waitForTimeout(2500);
const g2 = await gap();
ok(g2 < 24, `a Compact widget with an old, taller saved height opens as tall as what it shows (gap ${g2} px)`);
ok(errs.length === 0, `no page errors (${errs.join('; ')})`);
await browser.close();
