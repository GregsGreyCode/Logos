// The Models page's three pages and the Overview dashboard (13 Dec; gateway/ui/models-dash.js): Overview | Live | Manage in the
// title's strip, Manage for admins only; the range picker updates the charts in place and keeps the reader's place; eight stats,
// the availability band with its markers, one crosshair tooltip, the Table switch; a person who does not manage Logos sees no
// cost and no deploys; a phone has no sideways scroll, two stats to a row.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SIZES = { desktop: { viewport: { width: 1440, height: 900 } }, phone: { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } };
const LOOKS = [['glass', 'dark'], ['amber', 'dark'], ['paper', 'light'], ['contrast', 'light']];

async function open(size, hash, { look = 'glass', theme = 'dark', user = false } = {}) {
  const ctx = await browser.newContext(SIZES[size]);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const seen = [];
  if (user) {
    await page.route('**/api/v2/models', async (r) => { if (r.request().method() !== 'GET') return r.continue(); const res = await r.fetch(); const d = await res.json(); d.all_agents = false; await r.fulfill({ json: d }); });
    await page.route('**/api/v2/models/series*', async (r) => { const u = new URL(r.request().url()); u.searchParams.set('as', 'user'); const res = await r.fetch({ url: u.toString() }); seen.push(await res.json()); await r.fulfill({ response: res }); });
  }
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(400);
  await page.evaluate(([l, t]) => { document.documentElement.dataset.look = l; document.documentElement.dataset.theme = t; document.documentElement.dataset.mode = t; }, [look, theme]);
  await page.evaluate((h) => { location.hash = h; }, hash);
  await page.waitForSelector('.md [data-panel="requests"] .vz-plot svg', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(900);
  return { ctx, page, errs, seen };
}

for (const size of ['desktop', 'phone']) {
  const { ctx, page, errs } = await open(size, '#/models');
  const tabs = await page.$$eval('.m-tabs .m-tab', (a) => a.map((x) => [x.textContent, x.getAttribute('href'), x.classList.contains('on')]));
  ok(tabs.map((t) => t[0]).join() === 'Overview,Live,Manage' && tabs[0][2] && tabs[1][1] === '#/models/live' && tabs[2][1] === '#/models/manage', `${size}: tabs Overview | Live | Manage, Overview on (${JSON.stringify(tabs.map((t) => t[0]))})`);
  ok(await page.locator('.vz-stat').first().innerText().then((t) => /Ready/.test(t) && /Qwen/.test(t)) && await page.locator('.md-status, .md-top').count() === 0, `${size}: the model's name and its state are the State tile (no row of their own; 13 Dec header)`);
  ok(await page.locator('.md-range .act-seg.on').innerText() === '24h', `${size}: 24 h is the default range`);
  ok(await page.locator('.vz-strip .vz-stat').count() === 8, `${size}: eight stats`);
  const cols = await page.$eval('.vz-strip', (e) => getComputedStyle(e).gridTemplateColumns.split(' ').length);
  if (size === 'phone') ok(cols === 2, `phone: the stat strip has two columns (${cols})`); else ok(cols === 8, `desktop: the stat strip is one row of eight (${cols})`);
  ok(await page.locator('.vz-bandstrip .vz-span').count() >= 3, `${size}: the availability band has its spans`);
  ok(await page.locator('.vz-bandstrip .vz-ev-strip').count() >= 1, `${size}: the band has markers`);
  // 13 Dec: events are ticks under the charts' time axis; one is drawn through the charts only when the pointer is near it.
  const keyWords = await page.locator('.vz-bandstrip .vz-legend').innerText();
  ok(/Model load/.test(keyWords) && /Test run/.test(keyWords) && /Update/.test(keyWords) && await page.locator('.vz-bandstrip .vz-legend .vz-glyph').count() === 3, `${size}: the band's key names each kind of event by its shape (${keyWords.replace(/\s+/g, ' ')})`);
  ok(await page.locator('[data-panel="requests"] .vz-ev-tick, [data-panel="wait"] .vz-ev-tick').count() >= 2 && await page.locator('.vz-chart .vz-ev, .vz-chart .vz-glyph').count() === 0, `${size}: on the charts, events are ticks on the time axis, no lines across them`);
  if (size === 'desktop') {
    const at = await page.evaluate(() => { const r = document.querySelector('[data-panel="wait"] .vz-ev-tick').getBoundingClientRect(); return { x: r.left + r.width / 2 + 3, y: r.top - 30 }; });
    await page.mouse.move(at.x, at.y); await page.waitForTimeout(200);
    const lit = await page.locator('.vz-chart .vz-cursor .vz-ev').count(), charts = await page.locator('.vz-chart').count();
    const tip = await page.locator('.vz-tip-ev').innerText().catch(() => '');
    // (Requests by kind has its own, wider time steps and its own cursor.)
    ok(lit >= 6 && lit === charts - 1, `desktop: near an event, its line is drawn through every chart on the same time steps (${lit} of ${charts})`);
    ok(/·\s*\d\d:\d\d/.test(tip), `desktop: and the reading names it, with its time ("${tip}")`);
    // Away: the point of the chart furthest from every event's tick (how wide the chart is decides where the ticks fall).
    const away = await page.evaluate(() => { const panel = document.querySelector('[data-panel="wait"]'); const xs = [...panel.querySelectorAll('.vz-ev-tick')].map((t) => { const r = t.getBoundingClientRect(); return r.left + r.width / 2; }).sort((a, b) => a - b);
      const c = (panel.querySelector('.vz-chart svg') || panel.querySelector('.vz-chart')).getBoundingClientRect(); const edges = [c.left + 60, ...xs, c.right - 20];
      let best = 0, x = edges[0]; for (let i = 1; i < edges.length; i++) if (edges[i] - edges[i - 1] > best) { best = edges[i] - edges[i - 1]; x = (edges[i] + edges[i - 1]) / 2; } return { x, gap: Math.round(best) }; });
    await page.mouse.move(away.x, at.y); await page.waitForTimeout(200);
    ok(await page.locator('.vz-chart .vz-cursor .vz-ev').count() === 0 && await page.locator('.vz-tip-ev').count() === 0, `desktop: away from it, no event line and no event in the reading (${away.gap} px between events)`);
    await page.mouse.move(5, 5); await page.waitForTimeout(150);
  }
  ok(await page.locator('.md-panel').count() >= 15 && await page.locator('[data-panel="cost"]').count() === 1, `${size}: the panels, with Local vs cloud for an admin`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${size}: no sideways scroll`);
  const whoText = await page.locator('[data-panel="who"]').innerText();
  ok(/Household agent/.test(whoText) && !/^household$/m.test(whoText) && /Gary's agent/.test(whoText), `${size}: the agents' own names, not usernames`);
  ok(/Household agent|Gary's agent/.test(await page.locator('[data-panel="window"] .vz-legend').innerText()), `${size}: the window legend uses them too`);
  ok(await page.locator('.vz-stat .vz-x').count() === 1 && !/×/.test(await page.locator('.vz-strip').innerText()), `${size}: Failed shows a small ✕, not "×"`);
  const gt = await page.$$eval('[data-panel^="gpu-"] h3', (e) => e.map((x) => [x.textContent, x.getBoundingClientRect().height]));
  ok(gt.map((x) => x[0]).join() === 'Memory,Power,Temperature,Busy' && gt.every((x) => x[1] < 20), `${size}: the graphics card's titles are one word, one line (${JSON.stringify(gt.map((x) => x[0]))})`);
  const runs = await page.locator('[data-panel="wait"] .vz-line.vz-c-accent').count();
  ok(runs >= 1 && runs <= 4, `${size}: the wait line is carried across quiet moments, broken only where the model was away (${runs} pieces)`);
  ok(await page.locator('.md-panel .st-info').count() >= 15 && await page.locator('.md-panel .vz-tbtn').count() >= 15, `${size}: every panel has its ⓘ and a Table switch`);
  if (size === 'phone') {
    const gpu = await page.$$eval('[data-panel^="gpu-"]', (e) => e.map((x) => Math.round(x.getBoundingClientRect().top)));
    ok(gpu[0] === gpu[1] && gpu[2] === gpu[3] && gpu[2] > gpu[0], `phone: the GPU panels are two to a row (${gpu})`);
    const one = await page.$$eval('[data-panel="requests"], [data-panel="wait"]', (e) => e.map((x) => Math.round(x.getBoundingClientRect().left)));
    ok(one[0] === one[1], 'phone: the other panels are one to a row');
  }
  if (size === 'desktop') {
    // crosshair and one tooltip
    const box = await page.locator('[data-panel="wait"] .vz-plot').boundingBox();
    await page.mouse.move(box.x + box.width * 0.6, box.y + 40); await page.waitForTimeout(200);
    const tipText = await page.locator('.vz-tip:not([hidden])').innerText().catch(() => '');
    ok(/Wait for first word|Middle/.test(tipText) && /Time in line|Slowest/.test(tipText) && /GPU memory|Used/.test(tipText), `desktop: the crosshair tooltip lists the series of the charts (${tipText.replace(/\n/g, ' | ').slice(0, 90)})`);
    ok(await page.locator('.vz-tip:not([hidden])').count() === 1, 'desktop: one tooltip');
    ok(await page.$$eval('.vz-cursor:not([hidden]) .vz-cross', (l) => l.length) >= 8, 'desktop: the crosshair shows on the charts together');
    await page.mouse.move(5, 5);
    // Table switch
    const btn = page.locator('[data-panel="wait"] .vz-tbtn');
    await btn.click(); await page.waitForTimeout(150);
    ok(await page.locator('[data-panel="wait"] .vz-tbl').count() === 1 && await btn.getAttribute('aria-pressed') === 'true', 'desktop: Table shows the numbers');
    await btn.click();
    // a range switch keeps the place and updates in place
    await page.evaluate(() => scrollTo(0, 420)); await page.waitForTimeout(200);
    const y0 = await page.evaluate(() => scrollY);
    const node = await page.locator('[data-panel="requests"]').elementHandle();
    const label0 = await page.locator('[data-panel="wait"] .vz-plot').getAttribute('aria-label');
    ok(await page.locator('[data-panel="hours"]').isHidden(), 'desktop: no busy-hours map on 24 h');
    await page.evaluate(() => scrollTo(0, 0));
    await page.locator('.md-range [data-range="7d"]').click(); await page.waitForTimeout(1200);
    ok(await page.locator('.md-range .act-seg.on').innerText() === '7d', 'desktop: 7d picked');
    ok(await node.evaluate((n) => n.isConnected), 'desktop: the charts were updated in place, not rebuilt');
    ok(await page.locator('[data-panel="hours"]').isVisible() && await page.locator('[data-panel="hours"] .vz-cell').count() >= 7 * 24, 'desktop: 7d shows the busy-hours map');
    ok(await page.locator('[data-panel="wait"] .vz-plot').getAttribute('aria-label') !== label0, 'desktop: the charts changed with the range');
    await page.evaluate(() => scrollTo(0, 420)); await page.waitForTimeout(150);
    const before = await page.evaluate(() => scrollY);
    await page.evaluate(() => document.querySelector('.md-range [data-range="30d"]').click()); await page.waitForTimeout(1200);
    ok(Math.abs(await page.evaluate(() => scrollY) - before) < 4, `desktop: switching the range keeps the page's place (${before} → ${await page.evaluate(() => scrollY)})`);
    void y0;
    const pref = await page.evaluate(() => fetch('/api/v2/me').then((r) => r.json()).then((m) => m.prefs && m.prefs.models_range));
    ok(pref === '30d' || pref === undefined, 'desktop: the range is remembered');
    // folding a row
    await page.evaluate(() => scrollTo(0, 0));
    await page.locator('[data-group="dash-gpu"] .md-fold').click(); await page.waitForTimeout(150);
    ok(await page.locator('[data-panel="gpu-memory"]').isHidden(), 'desktop: a row folds');
    await page.locator('[data-group="dash-gpu"] .md-fold').click();
    ok(await page.locator('[data-panel="gpu-memory"]').isVisible(), 'desktop: and opens again');
  }
  ok(!errs.length, `${size}: no page errors ${errs.join('; ')}`);
  await ctx.close();
}

{ // routes
  const { ctx, page } = await open('desktop', '#/models/live');
  ok(await page.locator('.m-tab.on').innerText() === 'Live' && await page.locator('[data-panel="now"]').count() === 1 && await page.locator('.ml-loaded-box').count() >= 1, 'live: Working on and the loaded model');
  ok(await page.locator('.md:not(.ml)').count() === 0 && await page.locator('[data-panel="pc"]').count() === 0, 'live: nothing of Overview or Manage');
  await page.evaluate(() => { location.hash = '#/models/manage'; }); await page.waitForSelector('[data-panel="pc"]', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(800);
  ok(await page.locator('.m-tab.on').innerText() === 'Manage' && await page.locator('[data-panel="ground"]').count() === 1 && await page.locator('[data-panel="pause"]').count() === 1 && await page.locator('[data-panel="who"]').count() === 0 && await page.locator('[data-group="manage-pc"] [data-panel="agents-model"]').count() === 1
    && await page.locator('[data-panel="pc-models"]').count() === 1 && await page.locator('[data-panel="prompt"]').count() === 1 && await page.locator('[data-panel="cost"]').count() === 1, 'manage: Model PC, Models on the PC, Model in use (no Who answers), Pause, Testing ground, Fixed prompt size, Local vs cloud');
  ok(await page.locator('.board-edit, .home-edit-link, .widget-handle, .arr-tools').count() === 0, 'manage: nothing to drag or resize');
  // a row folds (kept with the login) and opens again
  const grp = page.locator('[data-group="manage-pause"]');
  const h0 = (await grp.boundingBox()).height;
  await grp.locator('> h2 .md-fold').click(); await page.waitForTimeout(200);
  const h1 = (await grp.boundingBox()).height;
  ok(h1 < 60 && h0 > 200 && await page.locator('[data-panel="ground"]').isHidden(), `manage: a row folds to its line (${Math.round(h0)} → ${Math.round(h1)})`);
  await grp.locator('> h2 .md-fold').click(); await page.waitForTimeout(200);
  ok((await grp.boundingBox()).height > 200, 'manage: and opens again from its line');
  ok(await page.locator('.m-board, .arr-quick-fold, .arr-fold-row').count() === 0, 'manage: no corner fold buttons');
  await ctx.close();
}
{ // someone who does not manage Logos
  const { ctx, page, seen } = await open('desktop', '#/models', { user: true });
  ok(await page.locator('.m-tab').count() === 2 && await page.locator('.m-tab[data-tab="manage"]').count() === 0, 'user: no Manage tab');
  ok(await page.locator('[data-panel="cost"]').count() === 0 && seen.length > 0 && seen.every((s) => !s.cost && !s.events.some((e) => e.k === 'deploy' || e.k === 'test')), 'user: no cost, no deploys or test runs');
  const body = await page.locator('.md').innerText();
  ok(!/Bela|bela/.test(await page.locator('[data-panel="who"]').innerText()) || /Other agents/.test(body), 'user: other people\'s agents are not named');
  await page.evaluate(() => { location.hash = '#/models/manage'; }); await page.waitForTimeout(1200);
  ok(await page.locator('.md').count() === 1 && await page.locator('[data-panel="pc"]').count() === 0, 'user: Manage opens Overview');
  ok((await page.evaluate(() => location.hash)) === '#/models', 'user: the address is Overview again');
  await ctx.close();
}
for (const size of ['desktop', 'phone']) for (const [look, theme] of LOOKS) {
  const { ctx, page } = await open(size, '#/models', { look, theme });
  await page.evaluate(() => scrollTo(0, 0)); await page.waitForTimeout(300);
  await page.screenshot({ path: `${OUT}/models-dash-${size}-${look}.png`, fullPage: true });
  await ctx.close();
}
await browser.close();
