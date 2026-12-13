// The Models header (13 Dec): the title band (name + Beta, one health chip) and the tool row under it (pages at the left; the range
// on Overview, the Live mark on Live, nothing on Manage). Nothing overlaps (title, tabs, chip, range, account button) at any width
// 600-1920 (the nav is the slim rail under 1100 px and the full list from 1100: both are covered), in the four looks; nothing is cut off; a phone has tabs full width, chip and range under them.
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
  return { title: one('.m-head > h1'), chip: one('.m-chip'), tabs: one('.m-tools > .m-tabs'), right: one('.m-tools-r > *'), acct: one('.acct-corner'),
    tools: one('.m-tools'), tab: one('.m-tab'), tabH: [...document.querySelectorAll('.m-tab')].map((e) => e.getBoundingClientRect().height),
    iw: innerWidth, sw: document.documentElement.scrollWidth };
});
const hit = (a, b) => a && b && a.l < b.r - 0.5 && b.l < a.r - 0.5 && a.t < b.b - 0.5 && b.t < a.b - 0.5;

for (const w of [600, 900, 1100, 1280, 1440, 1920]) for (const nav of ['a', 'b']) { // (twice, in two of the four looks)
  const [look, theme] = LOOKS[(w / 100 + (nav === 'a' ? 0 : 1)) % 4 | 0];
  for (const tab of ['overview', 'live', 'manage']) {
    const { ctx, page, errs } = await open({ width: w, height: 800 }, tab, look, theme, nav);
    const R = await rects(page), tag = `${w} ${nav} ${look} ${tab}`;
    ok(R.title && R.chip && R.tabs && R.tools, `${tag}: title, chip, tabs and tool row are there`);
    const pairs = [['title', 'chip'], ['title', 'acct'], ['chip', 'acct'], ['tabs', 'right'], ['tabs', 'acct'], ['right', 'acct'], ['tabs', 'title'], ['tabs', 'chip']];
    const bad = pairs.filter(([a, b]) => hit(R[a], R[b])).map((p) => p.join('/'));
    ok(!bad.length, `${tag}: nothing overlaps (${bad.join(' ') || 'none'})`);
    const cut = ['title', 'chip', 'tabs', 'right'].filter((k) => R[k] && (R[k].r > R.iw + 0.5 || R[k].l < -0.5));
    ok(!cut.length && R.sw <= R.iw + 1, `${tag}: nothing cut off or sideways (${cut.join(' ')} ${R.sw}/${R.iw})`);
    ok(R.chip && R.chip.h >= 43.5 && R.chip.h <= 45, `${tag}: the chip is 44 px tall (${R.chip && R.chip.h})`);
    ok(R.chip && R.title && R.chip.t >= 0 && R.chip.b <= 70, `${tag}: the chip sits in the title band`);
    ok(R.tools && R.chip && R.tools.t >= 68, `${tag}: the tool row is under the band (${R.tools && Math.round(R.tools.t)})`);
    const range = await page.locator('.m-tools .md-range').count(), live = await page.locator('.m-tools .m-live').count();
    ok(tab === 'overview' ? range === 1 && live === 0 : tab === 'live' ? range === 0 && live === 1 : range === 0 && live === 0, `${tag}: right side is ${tab === 'overview' ? 'the range' : tab === 'live' ? 'the Live mark' : 'empty'}`);
    if (w >= 1100 && R.right) ok(Math.abs((R.right.t + R.right.b) / 2 - (R.tabs.t + R.tabs.b) / 2) < 6, `${tag}: tabs and right item share a row`);
    if (w >= 1100 && !R.right) ok(R.tools.h < 60, `${tag}: one row`);
    ok(errs.length === 0, `${tag}: no page errors ${errs.join('; ')}`);
    if (tab === 'overview' && w === 1100 && nav === 'a') {
      await page.locator('.m-head .m-chip').click(); await page.waitForTimeout(150);
      const pop = await page.evaluate(() => { const p = document.querySelector('.m-head .m-health[open] > p'); if (!p) return null; const b = p.getBoundingClientRect(); return { l: b.left, r: b.right, t: b.top, text: p.textContent }; });
      ok(pop && pop.l >= 0 && pop.r <= 1100 && /up/.test(pop.text), `${tag}: the chip opens the details, inside the window`);
      await page.screenshot({ path: `${OUT}/models-head-popover.png`, clip: { x: 0, y: 0, width: 1100, height: 320 } });
    }
    await ctx.close();
  }
}
for (const [look, theme] of LOOKS) { // looks at 1100: every look, chip and tabs readable and clear of each other
  const { ctx, page } = await open({ width: 1100, height: 800 }, 'overview', look, theme, 'full');
  const R = await rects(page);
  ok(R.chip && R.tabs && !hit(R.chip, R.acct) && R.chip.h >= 43.5, `${look}: chip clear of the account button`);
  await ctx.close();
}
for (const tab of ['overview', 'live', 'manage']) { // phone
  const { ctx, page, errs } = await open({ width: 390, height: 844 }, tab, 'amber', 'dark', null, true);
  const R = await rects(page), tag = `phone ${tab}`;
  ok(R.tabs && R.tabs.w >= 390 - 40 && R.tabH.every((x) => x >= 43.5), `${tag}: tabs take the row, 44 px tall (${R.tabs && Math.round(R.tabs.w)}, ${R.tabH.map(Math.round)})`);
  ok(R.chip && R.chip.t >= R.tabs.b - 1 && R.chip.h >= 43.5 && R.chip.r <= 390, `${tag}: the chip is under the tabs, 44 px`);
  ok(!(await page.locator('.m-head').isVisible()) || (await page.locator('.m-head').boundingBox()).height <= 2, `${tag}: no title band`);
  if (R.right) ok(R.right.t >= R.tabs.b - 1 && R.right.l > R.chip.r - 1 && R.right.r <= 390 && (tab !== 'overview' || R.right.h >= 43.5), `${tag}: the ${tab === 'overview' ? 'range' : 'Live mark'} shares the chip's line`);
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
await browser.close();
