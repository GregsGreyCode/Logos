// The Lists screen's layout on a desktop, and whole lists moved (2 Dec). At 1440 wide: a card's title keeps one
// line (Share and Delete go under it when they do not fit beside it), every row's box starts at the same place in its card
// with a grip or without (alone on its list, ticked), New list sits just after the Yours heading, on its row, and the
// cards fill the width, three or more to a row. Whole lists are moved by their handle ("lists can't be re-ordered, they
// should be able to be"): with a mouse across the board's columns, with a finger on a phone, and the order is kept with
// your login (the "lists_order" pref) after a reload. Made-up lists from serve.py, two more added here. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// What the page saves (PUT /api/v2/me/prefs), and what it is given back on the next visit (GET /api/v2/me).
let kept = null;
async function watchPrefs(page) {
  await page.route('**/api/v2/me/prefs', async (r) => {
    const b = JSON.parse(r.request().postData() || '{}');
    if ('lists_order' in b) kept = b.lists_order;
    r.fulfill({ json: {} });
  });
  await page.route('**/api/v2/me', async (r) => {
    const res = await r.fetch(); const me = await res.json();
    // Every list open, as someone who opened each has them (4 Dec: a list never opened is folded; lists_fold.mjs).
    me.prefs = { ...(me.prefs || {}), lists_open: [...me.prefs.lists_open, 'personal/Books', 'shared/Garden'], ...(kept ? { lists_order: kept } : {}) };
    r.fulfill({ json: me });
  });
}
// One board since 4 Dec, yours and the household's together: the names of one kind, in the board's order.
const names = (page, kind) => page.locator(`.lists-board > .list-card[data-key^="${kind}/"]`).evaluateAll((els) => els.map((e) => e.getAttribute('aria-label')));

async function setUp() {
  kept = null;
  const r = await browser.newContext();
  await r.request.get(`${BASE}/api/v2/lists?reset=1`);
  for (const [name, kind] of [['Books', 'personal'], ['Garden', 'shared']]) await r.request.post(`${BASE}/api/v2/lists/create`, { data: { name, kind } });
  await r.request.post(`${BASE}/api/v2/lists/add`, { data: { list: 'Garden', kind: 'shared', item: 'Rake the leaves' } });
  await r.close();
}

// ── Desktop, 1440 × 900 ──
{
  const n = 'desktop 1440';
  await setUp();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await watchPrefs(page);
  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1500);
  // The ticked items open, so their rows are measured too.
  for (const d of await page.locator('.list-done').all()) await d.evaluate((e) => { e.open = true; });
  await page.waitForTimeout(300);

  // 1. Titles on one line, whole (no ellipsis for an ordinary name), the buttons not over them.
  const heads = await page.locator('.list-card').evaluateAll((cards) => cards.map((c) => {
    const t = c.querySelector('.list-head .list-name'), lh = parseFloat(getComputedStyle(t).lineHeight) || 24;
    const tr = t.getBoundingClientRect(), a = c.querySelector('.list-actions')?.getBoundingClientRect();
    const overlaps = a && a.width ? !(a.left >= tr.right || a.top >= tr.bottom || a.bottom <= tr.top) : false;
    return { name: c.getAttribute('aria-label'), h: tr.height, lh, whole: t.scrollWidth <= t.clientWidth + 1, overlaps };
  }));
  ok(heads.length === 5 && heads.every((x) => x.h <= x.lh * 1.3), `${n}: every card title on one line: ${heads.map((x) => `${x.name} ${Math.round(x.h)}px`).join(', ')}`);
  ok(heads.every((x) => x.whole), `${n}: …and whole, not cut: ${heads.filter((x) => !x.whole).map((x) => x.name)}`);
  ok(heads.every((x) => !x.overlaps), `${n}: the buttons never over a title`);

  // 2. Every row's box at the same place in its card, with a grip or without (To do's one item; ticked items).
  const offs = await page.locator('.list-card').evaluateAll((cards) => cards.map((c) => {
    const cl = c.getBoundingClientRect().left;
    return { name: c.getAttribute('aria-label'), boxes: [...c.querySelectorAll('.list-item .list-box')].map((b) => Math.round(b.getBoundingClientRect().left - cl)) };
  }));
  const all = offs.flatMap((o) => o.boxes);
  ok(all.length >= 7 && new Set(all).size === 1, `${n}: every row's box ${all[0]} px into its card, grip or not: ${JSON.stringify(offs.map((o) => [o.name, o.boxes]))}`);
  const textOffs = await page.locator('.list-card').evaluateAll((cards) => cards.flatMap((c) => {
    const cl = c.getBoundingClientRect().left;
    return [...c.querySelectorAll('.list-item .list-text')].map((b) => Math.round(b.getBoundingClientRect().left - cl));
  }));
  ok(new Set(textOffs).size === 1, `${n}: and every row's words too (${[...new Set(textOffs)]})`);

  // 3. New list on the first row, just after the line that says what the badges mean, in the content area.
  // 9 Dec: New list is at the end of the header row, as the Calendar's Add; who sees a list is behind the ⓘ by the title.
  const head = await page.locator('.lists-page > .page-band > h1').boundingBox(), nb = await page.locator('.lists-new').boundingBox();
  const content = await page.locator('.lists-body').boundingBox();
  const mid = (b) => b.y + b.height / 2;
  ok(nb && Math.abs(mid(nb) - mid(head)) <= 6, `${n}: New list on the header row, with the title (${Math.round(mid(head))}/${Math.round(mid(nb))})`);
  ok(nb.x + nb.width > content.x + content.width - 60 && !(await page.locator('.lists-whose').isVisible()) && await page.locator('.page-band .st-info').isVisible(), `${n}: at the row's end; the line about the badges is behind an ⓘ`);
  ok(nb.x >= content.x && nb.x + nb.width <= content.x + content.width, `${n}: within the content area`);

  // 4. The cards fill the width: three or more to a row.
  const cols = await page.locator('.lists-board').first().evaluate((b) => getComputedStyle(b).gridTemplateColumns.split(' ').length);
  const tops = await page.locator('.lists-board > .list-card').evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
  ok(cols >= 3 && tops.length === 5 && new Set(tops.slice(0, cols)).size === 1, `${n}: ${cols} cards to a row, the first ${cols} side by side`);
  const board = await page.locator('.lists-board').boundingBox();
  ok(board.width >= content.width - 2, `${n}: the board as wide as the content (${Math.round(board.width)}/${Math.round(content.width)} px)`);
  await page.screenshot({ path: `${OUT}/lists-layout-1440.png`, fullPage: true });

  // 5. A whole list moved with the mouse: Shopping list (first) after Garden (third), across the columns.
  const h1 = await page.locator('.list-card[aria-label="Shopping list"] .list-handle').boundingBox();
  const gb = await page.locator('.list-card[aria-label="Garden"]').boundingBox();
  await page.mouse.move(h1.x + h1.width / 2, h1.y + h1.height / 2); await page.mouse.down();
  await page.mouse.move(gb.x + gb.width * 0.75, gb.y + 60, { steps: 20 });
  ok(await page.locator('.list-card.dragging').count() === 1, `${n}: the list is picked up by its handle`);
  await page.mouse.move(gb.x + gb.width * 0.8, gb.y + 64, { steps: 4 });     // a little more over the same card: it stays put
  await page.mouse.up(); await page.waitForTimeout(400);
  ok(same(await names(page, 'shared'), ['To do', 'Garden', 'Shopping list']), `${n}: dropped after Garden: ${await names(page, 'shared')}`);
  ok(Array.isArray(kept) && kept.indexOf('shared/Shopping list') > kept.indexOf('shared/Garden'), `${n}: the order is saved with your login`);
  await page.reload(); await page.waitForTimeout(1500);
  ok(same(await names(page, 'shared'), ['To do', 'Garden', 'Shopping list']), `${n}: and kept after a reload`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}

// ── Phone, 412 × 915: one column as before, the handle drags a list with a finger, the arrow keys move it ──
{
  const n = 'phone';
  await setUp();
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await watchPrefs(page);
  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1500);
  const xs = await page.locator('.list-card').evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().left)));
  ok(new Set(xs).size === 1, `${n}: one column, as before`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing spills sideways`);
  const hb = await page.locator('.list-card[aria-label="Shopping list"] .list-handle').boundingBox();
  ok(hb && hb.height >= 32 && hb.width >= 24, `${n}: each list has a handle big enough for a thumb (${hb && Math.round(hb.width)}×${hb && Math.round(hb.height)})`);
  const titles = await page.locator('.list-card .list-head .list-name').evaluateAll((els) => els.map((t) => t.getBoundingClientRect().height <= (parseFloat(getComputedStyle(t).lineHeight) || 24) * 1.3));
  ok(titles.every(Boolean), `${n}: titles on one line`);

  // Shopping list (first shared) dragged down past To do, with a finger.
  await page.locator('.list-card[aria-label="Shopping list"] .list-handle').scrollIntoViewIfNeeded();
  const from0 = await page.locator('.list-card[aria-label="Shopping list"] .list-handle').boundingBox();
  const td = await page.locator('.list-card[aria-label="To do"]').boundingBox();
  const from = { x: from0.x + from0.width / 2, y: from0.y + from0.height / 2 }, to = { x: from.x, y: td.y + td.height * 0.8 };
  const cdp = await page.context().newCDPSession(page);
  const touch = (type, p) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: p ? [{ x: p.x, y: p.y }] : [] });
  await touch('touchStart', from);
  for (let i = 1; i <= 12; i++) { await touch('touchMove', { x: from.x, y: from.y + (to.y - from.y) * i / 12 }); await page.waitForTimeout(30); }
  ok(await page.locator('.list-card.dragging').count() === 1, `${n}: the list is lifted while the finger holds its handle`);
  await touch('touchEnd'); await page.waitForTimeout(400);
  ok(same(await names(page, 'shared'), ['To do', 'Shopping list', 'Garden']), `${n}: dragged after To do: ${await names(page, 'shared')}`);
  ok(Array.isArray(kept) && kept.indexOf('shared/Shopping list') > kept.indexOf('shared/To do'), `${n}: the order is saved with your login`);
  ok(await page.locator('.list-item.editing').count() === 0 && !(await page.locator('.ask-layer, dialog[open]').count()), `${n}: nothing opened by the drag`);
  await page.screenshot({ path: `${OUT}/lists-layout-phone.png`, fullPage: true });

  // The arrow keys on the handle, as on a desktop.
  await page.locator('.list-card[aria-label="Garden"] .list-handle').focus();
  // Twice: on the one board Books (yours) is between them, so once goes before Books, twice before Shopping list.
  await page.keyboard.press('ArrowUp'); await page.waitForTimeout(300);
  await page.keyboard.press('ArrowUp'); await page.waitForTimeout(300);
  ok(same(await names(page, 'shared'), ['To do', 'Garden', 'Shopping list']), `${n}: ↑ moves a list up, a place at a time: ${await names(page, 'shared')}`);
  await page.reload(); await page.waitForTimeout(1500);
  ok(same(await names(page, 'shared'), ['To do', 'Garden', 'Shopping list']), `${n}: and kept after a reload`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
