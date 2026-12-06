// 2 Dec: "on desktop I don't think my home ever stays the same... I definitely did not put the widgets like this".
// A Home arranged on one desktop width is shown as arranged on another (the 12 columns stretch with the board): it is
// re-tidied only when a widget would be squeezed under its minimum there. Nothing is saved just by looking.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const URL_HOME = `http://127.0.0.1:${process.env.PORT || 8779}/#/home`;
const TIPS = ['home', 'home.phone', 'home.2', 'agents', 'chat', 'notifications', 'routines'];
const browser = await chromium.launch({ executablePath: process.env.CHROME });

// The widgets Home shows, to arrange them by hand: two columns of half width, not what Tidy gives at 1600 (four columns)
let ids, board1600;
{
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); d.prefs.tips_seen = TIPS; await route.fulfill({ json: d }); });
  await page.goto(URL_HOME); await page.waitForTimeout(2500);
  ids = await page.$$eval('.home-widgets.free > .home-widget', (els) => els.filter((e) => e.offsetParent).map((e) => e.dataset.widget));
  board1600 = Math.round((await page.locator('.home-widgets').boundingBox()).width);
  await page.close();
}
const grid = Object.fromEntries(ids.map((id, i) => [id, { x: (i % 2) * 6, y: Math.floor(i / 2) * 40, w: 6, h: 0 }]));

for (const [vw, arrangedAt, tag] of [[1600, 1900, 'narrower'], [1900, 1300, 'wider'], [1600, board1600 - 20, 'about the same']]) {
  const posts = [];
  const page = await browser.newPage({ viewport: { width: vw, height: 1000 } });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/me/prefs', async (route) => { posts.push(JSON.parse(route.request().postData() || '{}')); await route.fulfill({ json: { ok: true } }); });
  await page.route('**/api/v2/me', async (route) => {
    const r = await route.fetch(); const d = await r.json();
    Object.assign(d.prefs, { tips_seen: TIPS, widget_grid: grid, widget_grid_width: arrangedAt, widgets: ids });
    await route.fulfill({ json: d });
  });
  await page.goto(URL_HOME); await page.waitForTimeout(2500);
  const cols = await page.$$eval('.home-widgets.free > .home-widget', (els) => Object.fromEntries(els.filter((e) => e.offsetParent).map((e) => [e.dataset.widget, e.style.gridColumn])));
  const wrong = ids.filter((id) => cols[id] !== `${grid[id].x + 1} / span 6`);
  ok(ids.length >= 3 && wrong.length === 0, `${tag} (${vw} px, arranged at a ${arrangedAt} px board): each widget in the column it was put in ${wrong.map((id) => `${id}=${cols[id]}`).join(' ')}`);
  ok(!posts.some((b) => b.widget_grid || b.widget_grid_width), `${tag}: nothing saved just by opening Home`);
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await page.close();
}
await browser.close();
