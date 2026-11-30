// Agent conversations in pages (Greg, 30 Nov): the newest 50, the next 50 when you scroll near the end ("Loading…", then
// "That's everything"); on a desktop the column scrolls on its own, on a phone the log's page. A refresh adds what is new
// at the top without losing the pages loaded or where you are. "Today" and the column's heading look alike.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
const NAMES = { greg: "Alex's agent", bere: "Sam's agent", household: 'Household agent' };
const msg = (id) => ({ id, ts: now - (200 - id) * 1800, from: id % 2 ? 'bere' : 'household', to: 'greg', from_name: NAMES[id % 2 ? 'bere' : 'household'],
  to_name: NAMES.greg, kind: 'fyi', text: `Note number ${id}`, urgent: false, status: 'delivered', answer: null, to_mine: true, from_mine: id % 2 === 0 });
const LIVE = 11500;

async function open(opts, hash) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const s = { log: Array.from({ length: 130 }, (_, i) => msg(130 - i)), asked: [] };      // newest first
  await page.route(/\/api\/v2\/noticeboard(\?.*)?$/, (r) => {
    const u = new URL(r.request().url()), before = u.searchParams.get('before'), limit = u.searchParams.get('limit');
    s.asked.push(u.search);
    let l = s.log;
    if (!before && !limit) return r.fulfill({ json: { waiting: [], log: l } });
    if (before) l = l.filter((m) => m.id < Number(before));
    const n = Number(limit) || 50;
    return r.fulfill({ json: { waiting: [], log: l.slice(0, n), more: l.length > n } });
  });
  await page.goto(`${base}/${hash}`); await page.waitForTimeout(2500);
  return { ctx, page, s, errs };
}

// A desktop: the column.
{
  const { ctx, page, s, errs } = await open({ viewport: { width: 1440, height: 900 } }, '#/noticeboard');
  const col = page.locator('.nb-log-col'), rows = col.locator('.nb-log-row');
  // "Today" and "Agent conversations": one heading style
  const look = (l) => l.evaluate((e) => { const c = getComputedStyle(e); return [c.fontFamily, c.fontSize, c.fontWeight, c.textTransform, c.letterSpacing].join('|'); });
  const today = await look(page.locator('.feed-days section').first().locator('h2.label')), title = await look(col.locator('.nb-col-title'));
  ok(today === title, `desk: "Today" and "Agent conversations" in the same type (${today} / ${title})`);
  const fixed = await col.evaluate((e) => ({ oy: getComputedStyle(e).overflowY, h: Math.round(e.getBoundingClientRect().height), top: Math.round(e.getBoundingClientRect().top), sh: e.scrollHeight, ch: e.clientHeight }));
  ok(fixed.oy === 'auto' && fixed.top + fixed.h <= 900 + 1 && fixed.h > 600 && fixed.sh > fixed.ch, `desk: the column has the window's height less the title and scrolls on its own (${JSON.stringify(fixed)})`);
  ok(await rows.count() === 50 && s.asked.some((q) => q === '?limit=50'), `desk: the newest 50 first (${await rows.count()})`);
  ok(await col.locator('.nb-log-foot').isHidden(), 'desk: nothing said at the end while there is more');
  await col.evaluate((e) => { e.scrollTop = e.scrollHeight; }); await page.waitForTimeout(1200);
  ok(await rows.count() === 100 && s.asked.some((q) => /before=81&limit=50/.test(q)), `desk: near the end, the next 50 (${await rows.count()}; ${s.asked.filter((q) => q.includes('before'))})`);
  await col.evaluate((e) => { e.scrollTop = e.scrollHeight; }); await page.waitForTimeout(1200);
  ok(await rows.count() === 130, `desk: and the last ones (${await rows.count()})`);
  ok((await col.locator('.nb-log-foot').textContent()) === 'That’s everything' && await col.locator('.nb-log-foot').isVisible(), 'desk: "That’s everything" at the end');
  // Somewhere in the middle; a new one arrives: it goes on top, the pages stay and so does what you are looking at.
  await col.evaluate((e) => { e.scrollTop = e.scrollHeight / 2; }); await page.waitForTimeout(400);
  const mark = await col.evaluate((e) => { const r = [...e.querySelectorAll('.nb-log-row')].find((x) => x.getBoundingClientRect().top > e.getBoundingClientRect().top + 40);
    return { text: r.querySelector('.card-text').textContent, y: Math.round(r.getBoundingClientRect().top) }; });
  s.log.unshift(msg(131));
  await page.waitForTimeout(LIVE);
  ok(await rows.count() === 131, `desk: the new one is added, the pages loaded kept (${await rows.count()})`);
  ok((await rows.first().locator('.card-text').textContent()) === 'Note number 131', 'desk: on top');
  const after = await col.evaluate((e, t) => { const r = [...e.querySelectorAll('.nb-log-row')].find((x) => x.querySelector('.card-text').textContent === t);
    return Math.round(r.getBoundingClientRect().top); }, mark.text);
  ok(Math.abs(after - mark.y) <= 4, `desk: what you were looking at stays where it was (${mark.y} → ${after})`);
  await page.screenshot({ path: `${process.argv[2]}/desk/nb-pages-desk.png` });
  ok(errs.length === 0, `desk: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// A phone: the log's own page, with the page's scroll.
{
  const { ctx, page, s, errs } = await open({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }, '#/noticeboard/log');
  const rows = page.locator('.nb-log-row');
  ok(await rows.count() === 50, `phone: the newest 50 first (${await rows.count()})`);
  await page.evaluate(() => window.scrollTo(0, document.scrollingElement.scrollHeight)); await page.waitForTimeout(1200);
  ok(await rows.count() === 100, `phone: near the end, the next 50 (${await rows.count()})`);
  await page.evaluate(() => window.scrollTo(0, document.scrollingElement.scrollHeight)); await page.waitForTimeout(1200);
  ok(await rows.count() === 130 && (await page.locator('.nb-log-foot').textContent()) === 'That’s everything', `phone: then the last ones and "That’s everything" (${await rows.count()})`);
  const y = await page.evaluate(() => window.scrollY);
  s.log.unshift(msg(131));
  await page.waitForTimeout(LIVE);
  ok(await rows.count() === 131 && await page.evaluate(() => window.scrollY) >= y, `phone: a new one added without going back to the top (${await rows.count()})`);
  await page.screenshot({ path: `${process.argv[2]}/nb-pages-phone.png` });
  ok(errs.length === 0, `phone: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
