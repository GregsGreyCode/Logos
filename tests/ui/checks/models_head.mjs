// The Models header (13 Dec): the title band (name + Beta only: no health chip, 13 Dec) and the tool row under it (pages at the left; the range
// on Overview, the Live mark on Live, nothing on Manage). Nothing overlaps (title, tabs, range, account button) at any width
// 600-1920 (the nav is the slim rail under 1100 px and the full list from 1100: both are covered), in the four looks; nothing is cut off; a phone has tabs full width and the range or Live mark under them. Something down: one row under the tool row on every tab.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
import { mkdirSync } from 'fs';
mkdirSync(`${process.argv[2] || 'out'}/models`, { recursive: true });
const LOOKS = [['glass', 'dark'], ['amber', 'dark'], ['paper', 'light'], ['contrast', 'light']];
const HASH = { overview: '#/models', live: '#/models/live', manage: '#/models/manage' };

async function open(vp, tab, look, theme, nav, phone) {
  const ctx = await browser.newContext(phone ? { viewport: vp, isMobile: true, hasTouch: true } : { viewport: vp });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(300);
  await page.evaluate(([l, t, n]) => { document.documentElement.dataset.look = l; document.documentElement.dataset.theme = t; document.documentElement.dataset.mode = t; void n; }, [look, theme, nav]);
  await page.evaluate((h) => { location.hash = h; }, HASH[tab]);
  await page.waitForSelector('.m-tools .m-tab', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(700);
  await page.evaluate(() => scrollTo(0, 0)); await page.waitForTimeout(100);   // (Home may have been scrolled a little before the page changed)
  return { ctx, page, errs };
}
const rects = (page) => page.evaluate(() => {
  const vis = (e) => e && e.getBoundingClientRect().width > 0 ? e : null;
  const r = (e) => { const b = e.getBoundingClientRect(); return { l: b.left, t: b.top, r: b.right, b: b.bottom, h: b.height, w: b.width }; };
  const one = (s) => { const e = [...document.querySelectorAll(s)].find(vis); return e ? r(e) : null; };
  return { title: one('.m-head > h1'), band: one('.m-head'), kids: document.querySelectorAll('.m-head > *').length, chips: document.querySelectorAll('.m-chip, .m-health').length, tabs: one('.m-tools > .m-tabs'), right: one('.m-tools-r > *'), acct: one('.acct-corner'),
    tools: one('.m-tools'), tab: one('.m-tab'), tabH: [...document.querySelectorAll('.m-tab')].map((e) => e.getBoundingClientRect().height),
    iw: innerWidth, sw: document.documentElement.scrollWidth };
});
const hit = (a, b) => a && b && a.l < b.r - 0.5 && b.l < a.r - 0.5 && a.t < b.b - 0.5 && b.t < a.b - 0.5;

for (const w of [600, 900, 1100, 1280, 1440, 1920]) for (const nav of ['a', 'b']) { // (twice, in two of the four looks)
  const [look, theme] = LOOKS[(w / 100 + (nav === 'a' ? 0 : 1)) % 4 | 0];
  for (const tab of ['overview', 'live', 'manage']) {
    const { ctx, page, errs } = await open({ width: w, height: 800 }, tab, look, theme, nav);
    const R = await rects(page), tag = `${w} ${nav} ${look} ${tab}`;
    ok(R.title && R.tabs && R.tools, `${tag}: title, tabs and tool row are there`);
    ok(R.chips === 0 && R.kids === 1 && (await page.locator('.m-head > h1').textContent()).trim() === 'ModelsBeta', `${tag}: the band holds only the title and Beta (no chip)`);
    const pairs = [['title', 'acct'], ['tabs', 'right'], ['tabs', 'acct'], ['right', 'acct'], ['tabs', 'title']];
    const bad = pairs.filter(([a, b]) => hit(R[a], R[b])).map((p) => p.join('/'));
    ok(!bad.length, `${tag}: nothing overlaps (${bad.join(' ') || 'none'})`);
    const cut = ['title', 'tabs', 'right'].filter((k) => R[k] && (R[k].r > R.iw + 0.5 || R[k].l < -0.5));
    ok(!cut.length && R.sw <= R.iw + 1, `${tag}: nothing cut off or sideways (${cut.join(' ')} ${R.sw}/${R.iw})`);
    ok(R.tools && R.tools.t >= 68, `${tag}: the tool row is under the band (${R.tools && Math.round(R.tools.t)})`);
    const range = await page.locator('.m-tools .md-range').count(), live = await page.locator('.m-tools .m-live').count();
    ok(tab === 'overview' ? range === 1 && live === 0 : tab === 'live' ? range === 0 && live === 1 : range === 0 && live === 0, `${tag}: right side is ${tab === 'overview' ? 'the range' : tab === 'live' ? 'the Live mark' : 'empty'}`);
    if (w >= 1100 && R.right) ok(Math.abs((R.right.t + R.right.b) / 2 - (R.tabs.t + R.tabs.b) / 2) < 6, `${tag}: tabs and right item share a row`);
    if (w >= 1100 && !R.right) ok(R.tools.h < 60, `${tag}: one row`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('; ')}`);
    await ctx.close();
  }
}
// Something down (13 Dec): one row under the tool row on every tab, with a link to Live (none on Live itself); nothing when all is up.
await fetch(`${BASE}/__status`, { method: 'POST', body: JSON.stringify({ down: ['Voice'] }) });
for (const [w, phone] of [[1440, false], [390, true]]) for (const tab of ['overview', 'live', 'manage']) {
  const { ctx, page, errs } = await open({ width: w, height: 800 }, tab, 'amber', 'dark', 'a', phone);
  const R = await rects(page), tag = `down ${w} ${tab}`;
  const row = await page.evaluate(() => { const e = document.querySelector('.m-down'); if (!e || e.hidden) return null; const b = e.getBoundingClientRect(), t = document.querySelector('.m-tools').getBoundingClientRect(), g = e.querySelector('.m-down-go'); return { text: e.innerText.replace(/\s+/g, ' '), top: b.top, tb: t.bottom, r: b.right, h: b.height, go: g ? g.getBoundingClientRect().height : 0 }; });
  ok(row && /^Voice is down/.test(row.text) && row.top >= row.tb - 1 && row.r <= w, `${tag}: the row says Voice is down, under the tool row (${row && row.text})`);
  ok(row && (tab === 'live' ? row.go === 0 : /See Live/.test(row.text) && row.go >= 43.5), `${tag}: ${tab === 'live' ? 'no link on Live' : 'a See Live link, 44 px'}`);
  ok(R.sw <= R.iw + 1 && !errs.length, `${tag}: no sideways scroll, no errors`);
  if (tab === 'overview' && w === 1440) await page.screenshot({ path: `${OUT}/models/down-row.png`, clip: { x: 0, y: 0, width: w, height: 260 } });
  await ctx.close();
}
await fetch(`${BASE}/__status`, { method: 'POST', body: '{}' });
{ const { ctx, page } = await open({ width: 1440, height: 800 }, 'overview', 'amber', 'dark', 'a'); // all up: no row
  ok(await page.locator('.m-down').isHidden(), 'all up: no row'); await ctx.close(); }
for (const tab of ['overview', 'live', 'manage']) { // phone
  const { ctx, page, errs } = await open({ width: 390, height: 844 }, tab, 'amber', 'dark', null, true);
  const R = await rects(page), tag = `phone ${tab}`;
  ok(R.tabs && R.tabs.w >= 390 - 40 && R.tabH.every((x) => x >= 43.5), `${tag}: tabs take the row, 44 px tall (${R.tabs && Math.round(R.tabs.w)}, ${R.tabH.map(Math.round)})`);
  ok(!(await page.locator('.m-head').isVisible()) || (await page.locator('.m-head').boundingBox()).height <= 2, `${tag}: no title band`);
  if (R.right) ok(R.right.t >= R.tabs.b - 1 && R.right.r <= 390 && (tab !== 'overview' || R.right.h >= 43.5), `${tag}: the ${tab === 'overview' ? 'range' : 'Live mark'} is under the tabs`);
  ok(R.sw <= R.iw + 1, `${tag}: no sideways scroll`);
  ok(errs.length === 0, `${tag}: no page errors`);
  if (tab === 'overview') await page.screenshot({ path: `${OUT}/models/phone-overview.png`, clip: { x: 0, y: 0, width: 390, height: 300 } });
  await ctx.close();
}
for (const [look, theme] of [['amber', 'dark'], ['paper', 'light']]) for (const w of [1100, 1440]) for (const tab of ['overview', 'live', 'manage']) { // screenshots to look at
  const { ctx, page } = await open({ width: w, height: 900 }, tab, look, theme, 'a');
  await page.screenshot({ path: `${OUT}/models/${tab}-${look}-${w}.png`, clip: { x: 0, y: 0, width: w, height: 420 } });
  await ctx.close();
}
for (const tab of ['live', 'manage']) {
  const { ctx, page } = await open({ width: 390, height: 844 }, tab, 'amber', 'dark', null, true);
  await page.screenshot({ path: `${OUT}/models/phone-${tab}.png`, clip: { x: 0, y: 0, width: 390, height: 300 } });
  await ctx.close();
}

// Manage (13 Dec, chunks 4-8): at every width and look nothing runs past its panel or the screen; on a phone every button, chip and day is 44 px.
// The screenshots of the whole page are in out/models (the owner's looks at 1100, 1440 and 1920, and a phone).
const MAN = [[600, false], [900, false], [1100, false], [1280, false], [1440, false], [1920, false], [390, true]];
for (const [w, phone] of MAN) for (const [look, theme] of [['amber', 'dark'], ['paper', 'light'], ['glass', 'dark'], ['contrast', 'light'], ['broadsheet', 'light']]) {
  if (!phone && w !== 1100 && w !== 1440 && look !== 'amber') continue;           // (every look at 1100, 1440 and the phone; the other widths in amber)
  if (look === 'broadsheet' && w !== 1440 && !phone) continue;
  const { ctx, page, errs } = await open({ width: w, height: 900 }, 'manage', look, theme, 'a', phone);
  await page.waitForSelector('[data-panel="cost"]', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(500);
  const tag = `manage ${w} ${look}`;
  const spill = await page.$$eval('.md-panel', (els) => els.filter((e) => { const R = e.getBoundingClientRect(); return e.offsetParent && [...e.querySelectorAll('*')].some((d) => { const r = d.getBoundingClientRect();
    return r.width && !d.closest('[hidden], .visually-hidden, .chart-tip, .table-box, .vz-tbl-scroll, .pc-table-box') && getComputedStyle(d).position !== 'fixed' && (r.right > R.right + 1 || r.left < R.left - 1); }); }).map((e) => e.dataset.panel));
  ok(spill.length === 0 && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${tag}: nothing runs past its panel or the screen (${spill.join(', ') || 'none'})`);
  ok(await page.locator('[data-panel="pc-models"]').count() === 1 && await page.locator('.pc-table-box').evaluate((e) => getComputedStyle(e).display !== 'none') === (await page.locator('.m-pc').first().evaluate((e) => e.clientWidth) >= 860),
    `${tag}: Models on the PC is a table when its panel is 860 px wide or more, cards under`);
  if (phone) {
    const small = await page.$$eval('.m-manage .md-panel .btn, .m-manage .pc-link, .m-manage .pc-chip, .m-manage .act-seg, .m-manage .tg-day, .m-manage .pc-chev, .m-manage .tg-earlier > summary', (els) => els.filter((e) => e.offsetParent && e.getBoundingClientRect().height < 43.5).map((e) => `${e.className} ${e.textContent.trim().slice(0, 14)} ${Math.round(e.getBoundingClientRect().height)}`));
    ok(small.length === 0, `${tag}: buttons, chips and days are 44 px tall (${small.slice(0, 4).join(' | ') || 'all'})`);
  }
  if ((w === 1100 || w === 1440 || w === 1920 || phone) && (look === 'amber' || look === 'paper')) { await page.evaluate(() => scrollTo(0, 0)); await page.screenshot({ path: `${OUT}/models/manage-full-${look}-${w}.png`, fullPage: true }); }
  ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
