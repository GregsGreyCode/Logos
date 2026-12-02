// Edit on the desktop grid (Greg, 2 Dec: "when I restrict a widget down to its lowest size (take lights for instance) it looks
// great when I click done but the preview in edit looks like it'll scroll"): the edit bar makes a fixed-height widget taller
// while arranging, so what it shows is not pushed out of it; after Done its saved height is the same as before.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const store = { widgets: ['lights', 'weather', 'next'], widget_grid: { lights: { x: 0, y: 0, w: 3, h: 15, hs: 'compact' }, weather: { x: 3, y: 0, w: 4, h: 0 }, next: { x: 0, y: 15, w: 3, h: 0 } },
  widget_sizes: { lights: 'compact' } };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
await ctx.route('**/api/v2/me/prefs', async (r) => { Object.assign(store, JSON.parse(r.request().postData() || '{}')); await r.fulfill({ json: { ok: true } }); });
await ctx.route('**/api/v2/me', async (route) => { const res = await route.fetch(); const d = await res.json(); d.prefs = { ...d.prefs, ...JSON.parse(JSON.stringify(store)) }; await route.fulfill({ json: d }); });
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}#/home`); await page.waitForTimeout(2500);
const spill = () => page.$eval('.home-widget[data-widget="lights"]', (e) => ({ over: e.scrollHeight - e.clientHeight, h: Math.round(e.getBoundingClientRect().height) }));
const done = await spill();
// (the fake server has more rooms than one row: some scroll at this height whatever happens; Edit must not add to it)
await page.locator('.home-edit-link:visible, .home-edit-foot:visible').click(); await page.waitForTimeout(600);
const ed = await spill();
ok(ed.over <= done.over + 1 && ed.h > done.h, `Lights at its smallest spills no more while editing than after Done (${ed.over} vs ${done.over} px; ${done.h} → ${ed.h} px tall with its edit bar)`);
const below = await page.$eval('.home-widget[data-widget="next"]', (n) => { const l = document.querySelector('.home-widget[data-widget="lights"]').getBoundingClientRect(); return Math.round(n.getBoundingClientRect().top - l.bottom); });
ok(below >= 0, `the widget under it moves down to make room (${below} px apart)`);
await page.screenshot({ path: `${process.argv[2] || 'tests/ui/out'}/home_edit_no_scroll.png` });
await page.locator('.home-edit-link:visible, .home-edit-foot:visible').click(); await page.waitForTimeout(600);
const after = await spill();
ok(after.h === done.h, `after Done it is as tall as before (${after.h} px)`);
ok(!store.widget_grid.lights || store.widget_grid.lights.h === 15, `and its saved height is unchanged (h ${store.widget_grid.lights && store.widget_grid.lights.h})`);
ok(errs.length === 0, `no page errors (${errs.join('; ')})`);
await browser.close();
