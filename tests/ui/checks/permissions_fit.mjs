// Settings › Permissions, the review fixes (serve.py draws the page with the real derivation): no introduction that
// repeats the title (the levels sit behind its ⓘ with what "…" means), the household picker only with two households,
// the grid fitting a phone at 412 and 360 px with one to four agents (four scroll inside their own box, the area names
// staying put; the page never scrolls sideways), "· the default" in the change sheet, and the switches cell leading to
// Settings › Switches and plugs.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

// The page's data with `n` agents (the made-up ones copy the cells of the real ones), and `many` households.
const shape = (n, many) => (d) => {
  const base = d.agents.slice(), extra = ['juno', 'sam2', 'ivy'];
  while (d.agents.length < n) {
    const src = base[d.agents.length % base.length], nm = extra[d.agents.length - base.length];
    d.agents.push({ ...src, name: nm, display_name: `${nm[0].toUpperCase()}${nm.slice(1, 3)}'s agent` });
    for (const ar of d.areas) for (const ab of ar.abilities) ab.cells[nm] = ab.cells[src.name];
  }
  d.agents = d.agents.slice(0, n);
  if (many) d.households = [{ id: 'household', name: 'Household' }, { id: 'rivers', name: 'The Rivers' }];
  return d;
};
async function open(w, { n = 3, many = false, phone = w < 600 } = {}) {
  const ctx = await browser.newContext(phone ? { viewport: { width: w, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: w, height: 900 } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route(/\/api\/v2\/permissions(\?.*)?$/, async (r) => {
    if (r.request().method() !== 'GET') return r.fallback();
    const res = await r.fetch();
    r.fulfill({ response: res, json: shape(n, many)(await res.json()) });
  });
  return { ctx, page, errs };
}
const go = async (page, hash = '') => {
  await page.goto(`${BASE}/#/settings/permissions${hash}`);
  await page.waitForSelector('.perm-table', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(500);
};
// Nothing of a cell's words is cut: its level name fits its chip, and (scrolled as far as it goes) the chip lies inside the box.
const clipped = (page, sel) => page.evaluate((s) => {
  const box = document.querySelector('.perm-scroll');
  const bad = [];
  box.scrollLeft = box.scrollWidth;
  const b = box.getBoundingClientRect();
  for (const el of document.querySelectorAll(s)) {
    const name = el.querySelector('.perm-level-name'), r = el.getBoundingClientRect();
    if (name.scrollWidth > name.clientWidth + 1 || el.scrollWidth > el.clientWidth + 1) bad.push(`${name.textContent}: its words are wider than the chip`);
    if (r.right > b.right + 1 || r.left < b.left - 1) bad.push(`${name.textContent}: outside the box`);
    if (r.bottom - r.top < 20) bad.push(`${name.textContent}: squashed`);
  }
  box.scrollLeft = 0;
  return bad;
}, sel);

// ── the head of the page ──
{
  const { ctx, page, errs } = await open(412);
  await go(page);
  const intro = await page.locator('.st-intro').innerText();
  ok(!/What each agent may read and do/.test(intro) && /You can lower some cells; a lock marks the fixed ones\./.test(intro), `no sentence that repeats the title; the lock line stays (${intro.trim()})`);
  ok(await page.locator('.st-intro .st-more-btn').count() === 0 && await page.locator('.st-intro .st-info').count() === 1, 'the levels sit behind an ⓘ, not a "More" link');
  const legend = page.locator('.perm-legend');
  const vh = await page.evaluate(() => innerHeight);
  ok(await legend.count() === 1 && /Some rules in the area are lower/.test(await legend.innerText()) && (await legend.boundingBox()).y < vh, 'phone: what … means is on the main grid, in view without scrolling');
  ok((await legend.boundingBox()).y < (await page.locator('.perm-overview').boundingBox()).y, '… is explained above the grid');
  await page.locator('.st-intro .st-info').tap();
  await page.waitForTimeout(300);
  const more = await page.locator('.st-intro > .st-more').first().innerText();
  const line = (name) => (more.split('\n').find((l) => l.startsWith(`${name}: `)) || '');
  ok(line('Act and tell') && line('Act') && line('Act and tell') !== line('Act') && /then says/.test(line('Act and tell')) && /without saying/.test(line('Act')), `ⓘ: Act and Act and tell are two levels, each said (${line('Act and tell')} | ${line('Act')})`);
  ok(['No access', 'Read', 'Suggest'].every((l) => line(l)), 'ⓘ: every level of the scale is named');
  ok(/ends in …, some of the rules are lower/.test(more), 'ⓘ: says what … means');
  await page.screenshot({ path: `${OUT}/permissions-info-phone.png` });
  ok(errs.length === 0, `head: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}

// ── one household: no picker; two: a picker ──
for (const many of [false, true]) {
  const { ctx, page } = await open(412, { many });
  await go(page);
  ok(await page.locator('.perm-household').count() === (many ? 1 : 0), `${many ? 'two households: a picker' : 'one household: no picker'}`);
  await ctx.close();
}

// ── the grid fits ──
for (const w of [412, 360]) {
  for (const n of [1, 2, 3, 4]) {
    const { ctx, page, errs } = await open(w, { n });
    await go(page);
    const side = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    const sc = await page.locator('.perm-scroll').evaluate((e) => ({ sc: e.scrollWidth, cl: e.clientWidth }));
    const bad = await clipped(page, '.perm-overview .perm-chip');
    ok(side <= 0, `${w}px, ${n} agents: the page does not scroll sideways (${side})`);
    ok(bad.length === 0, `${w}px, ${n} agents: no chip text is cut${bad.length ? `: ${bad.slice(0, 3)}` : ''}`);
    if (n <= 3) ok(sc.sc <= sc.cl + 1, `${w}px, ${n} agents: the grid fits without scrolling (${sc.sc} in ${sc.cl})`);
    else {
      ok(sc.sc > sc.cl, `${w}px, ${n} agents: the grid scrolls inside its own box (${sc.sc} in ${sc.cl})`);
      const pos = await page.evaluate(() => { const b = document.querySelector('.perm-scroll'), th = document.querySelector('.perm-overview tbody th.perm-rule'); b.scrollLeft = 80;
        const r = [th.getBoundingClientRect().left - b.getBoundingClientRect().left, getComputedStyle(th).position]; b.scrollLeft = 0; return r; });
      ok(pos[1] === 'sticky' && pos[0] >= -1 && pos[0] <= 1, `${w}px, ${n} agents: the area names stay on the left while it scrolls (${pos})`);
    }
    // the same on an area's own page
    await go(page, '/email');
    const sideA = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    const badA = await clipped(page, '.perm-area-table .perm-cell');
    ok(sideA <= 0 && badA.length === 0, `${w}px, ${n} agents: an area's page fits too${badA.length ? `: ${badA.slice(0, 3)}` : ''}`);
    if (w === 412 && (n === 2 || n === 4)) { await go(page); await page.screenshot({ path: `${OUT}/permissions-grid-${n}-phone.png` }); }
    ok(errs.length === 0, `${w}px, ${n} agents: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
    await ctx.close();
  }
}
{
  const { ctx, page } = await open(1440);
  await go(page);
  ok(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth) <= 0, 'desktop: the page does not scroll sideways');
  await page.screenshot({ path: `${OUT}/permissions-grid-desktop.png` });
  await ctx.close();
}

// ── the change sheet, and the switches cell ──
for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const { ctx, page } = await open(phone ? 412 : 1440);
  const tap = (l) => (phone ? l.tap() : l.click());
  await go(page, '/calendar');
  await tap(page.locator('.perm-cell.perm-can').first());
  await page.waitForSelector('.perm-edit-sheet', { timeout: 5000 });
  const opts = await page.locator('.perm-edit-sheet .st-option').allInnerTexts();
  ok(opts.some((t) => /· the default/.test(t)) && !opts.some((t) => /definition/.test(t)), `${n}: the sheet says "· the default" (${opts.map((t) => t.split('\n')[0]).join(' | ')})`);
  if (phone) { await page.waitForTimeout(800); await page.screenshot({ path: `${OUT}/permissions-sheet-phone.png` }); }
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  await go(page, '/devices');
  ok(await page.locator('.perm-switches-link').count() === 0, `${n}: no link row on the page itself`);
  await tap(page.locator('.perm-cell[data-ability="devices.switches"]').first());
  await page.waitForSelector('.perm-edit-sheet', { timeout: 5000 });
  const link = page.locator('.perm-edit-sheet a[href="#/settings/switches"]');
  ok(await link.count() === 1 && /which switches and plugs/i.test(await link.innerText()), `${n}: the switches cell's sheet leads to Settings › Switches and plugs`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  await page.waitForSelector('.perm-edit-sheet', { state: 'detached', timeout: 3000 }).catch(() => {});
  await tap(page.locator('.perm-cell[data-ability="devices.never"]').first());
  await page.waitForTimeout(400);
  ok(await page.locator('.perm-switches-link').count() === 0, `${n}: other cells of the area carry no such link`);
  await ctx.close();
}
await browser.close();
