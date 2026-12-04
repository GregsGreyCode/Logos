// (4 Dec: one board for every list, yours and the household's together, in one order; a card goes anywhere among the
// others. Whose a list is changes only with Share and Make mine.)
// The Lists screen on a wide screen (29 Nov: "in the home page we can move widgets but not the lists yet? when a
// screen is wide enough every page should take advantage of it"). From 820 px each section is a board of cards in
// columns, packed (no card over another, no hole under a short one), using the screen's width; a card is dragged into
// your order by its handle or its head, or moved with the arrow keys on the handle; the order is kept with your login
// (the "lists_order" pref) and a phone shows the lists in that order, one under the other, each with a handle to move
// it there too (2 Dec).
// Made-up lists from serve.py (reset at the start of each size), two more added here. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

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
    if (kept) me.prefs = { ...(me.prefs || {}), lists_order: kept };
    r.fulfill({ json: me });
  });
}
const boxes = (page) => page.locator('.lists-board > .list-card').evaluateAll((els) => els.map((e) => {
  const r = e.getBoundingClientRect(); return { name: e.getAttribute('aria-label'), key: e.dataset.key, x: Math.round(r.left), y: Math.round(r.top), r: Math.round(r.right), b: Math.round(r.bottom) };
}));
const names = async (page) => (await boxes(page)).map((b) => b.name);
const overlap = (bs) => bs.some((a, i) => bs.some((c, j) => j > i && a.x < c.r && c.x < a.r && a.y < c.b && c.y < a.b));

for (const [w, hgt] of [[1440, 900], [1920, 1080]]) {
  const n = `desktop ${w}`;
  const page = await browser.newPage({ viewport: { width: w, height: hgt } });
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  kept = null;
  await watchPrefs(page);
  await page.request.get(`${BASE}/api/v2/lists?reset=1`);
  for (const [name, kind] of [['Books', 'personal'], ['Garden', 'shared']]) await page.request.post(`${BASE}/api/v2/lists/create`, { data: { name, kind } });
  await page.request.post(`${BASE}/api/v2/lists/add`, { data: { list: 'Garden', kind: 'shared', item: 'Rake the leaves' } });
  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1500);

  // The board: the width of the screen, cards side by side
  const bodyW = await page.locator('.lists-body').evaluate((e) => e.getBoundingClientRect().width);
  ok(bodyW > 1000, `${n}: the lists use the screen's width (${Math.round(bodyW)} px, was 760)`);
  const all = await boxes(page);
  ok(await page.locator('.lists-board').count() === 1 && all.length === 5, `${n}: one board with all five lists, yours and the household's`);
  const row1 = all.filter((b) => Math.abs(b.y - all[0].y) < 2);
  ok(row1.length >= 3 && new Set(row1.map((b) => b.x)).size === row1.length, `${n}: the lists side by side: ${JSON.stringify(all.map((b) => [b.x, b.y]))}`);
  ok(!overlap(all), `${n}: no card over another`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing spills sideways`);
  const handle = (name) => page.locator(`.list-card[aria-label="${name}"] .list-handle`);
  ok(await handle('Shopping list').isVisible() && (await handle('Shopping list').getAttribute('aria-label')) === 'Move Shopping list', `${n}: each card has a handle to move it`);
  await page.screenshot({ path: `${OUT}/lists-board-${w}.png`, fullPage: true });

  // Drag by the handle: Garden (the household's, last) onto the first card (yours): anywhere on the one board
  const g = await handle('Garden').boundingBox(), s = (await boxes(page))[0];
  await page.mouse.move(g.x + g.width / 2, g.y + g.height / 2); await page.mouse.down();
  await page.mouse.move(g.x - 200, g.y + 20, { steps: 6 });
  await page.mouse.move(s.x + 60, s.y + 20, { steps: 12 });
  ok(await page.locator('.list-card.dragging').count() === 1, `${n}: the card is picked up and follows the pointer`);
  await page.screenshot({ path: `${OUT}/lists-board-drag-${w}.png` });
  await page.mouse.up(); await page.waitForTimeout(400);
  ok((await names(page))[0] === 'Garden', `${n}: dropped, Garden is first, before a list of your own: ${await names(page)}`);
  ok(Array.isArray(kept) && kept[0] === 'shared/Garden' && kept.length === 5 && kept.includes('personal/Books'),
    `${n}: the order is saved with your login, yours and the household's in one: ${JSON.stringify(kept)}`);
  ok(await page.locator('.list-card.dragging').count() === 0 && !overlap(await boxes(page)), `${n}: put down neatly`);
  ok(await page.locator('.list-card[aria-label="Garden"] .list-owner').getAttribute('aria-label') === 'Household: everyone sees it', `${n}: moving it does not change whose it is`);

  // Drag by the card's head (a mouse, on the head beside the name): Books before Video games
  const head = page.locator('.list-card[aria-label="Books"] .list-count'), hb = await head.boundingBox();
  const v = (await boxes(page)).find((b) => b.name === 'Video games');
  await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2); await page.mouse.down();
  await page.mouse.move(v.x + 40, v.y + 20, { steps: 12 }); await page.mouse.up(); await page.waitForTimeout(400);
  { const now = await names(page);
    ok(now.indexOf('Books') === now.indexOf('Video games') - 1, `${n}: a card can be picked up by its head too: ${now}`);
    ok(kept.indexOf('personal/Books') === kept.indexOf('personal/Video games') - 1, `${n}: that order is saved too`); }

  // The keyboard: arrows on the handle
  await handle('Shopping list').focus();
  const before = await names(page);
  await page.keyboard.press('ArrowRight'); await page.waitForTimeout(300);
  const after = await names(page);
  ok(after.indexOf('Shopping list') === before.indexOf('Shopping list') + 1, `${n}: → moves it one place later: ${after}`);
  ok(await page.evaluate(() => document.activeElement?.closest('.list-card')?.getAttribute('aria-label')) === 'Shopping list', `${n}: the handle keeps the focus`);
  ok(/Shopping list: \d of 5/.test(await page.locator('.lists-msg').textContent()), `${n}: and says where it is now: ${await page.locator('.lists-msg').textContent()}`);
  await page.keyboard.press('ArrowLeft'); await page.waitForTimeout(300);
  ok(JSON.stringify(await names(page)) === JSON.stringify(before), `${n}: ← moves it back`);

  // Your order on the next visit (from your login), and on a phone
  const order = await names(page);
  await page.reload(); await page.waitForTimeout(1500);
  ok(JSON.stringify(await names(page)) === JSON.stringify(order), `${n}: the order is the same next time: ${await names(page)}`);
  // A list that is not in your order yet (a new one) goes after the rest
  await page.request.post(`${BASE}/api/v2/lists/create`, { data: { name: 'Films', kind: 'personal' } });
  await page.reload(); await page.waitForTimeout(1500);
  ok(JSON.stringify(await names(page)) === JSON.stringify([...order, 'Films']), `${n}: a new list goes after the rest`);
  const order2 = [...order, 'Films'];

  if (w === 1440) {
    const phone = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
    await watchPrefs(phone);
    await phone.goto(`${BASE}/#/lists`); await phone.waitForTimeout(1500);
    const pb = await boxes(phone);
    ok(JSON.stringify(pb.map((b) => b.name)) === JSON.stringify(order2), `phone: the lists in your order: ${pb.map((b) => b.name)}`);
    ok(new Set(pb.map((b) => b.x)).size === 1 && pb.every((b, i) => !i || b.y > pb[i - 1].b - 1), `phone: one under the other, as before`);
    ok(await phone.locator('.list-handle').first().isVisible(), `phone: a handle on each card, to move it (2 Dec)`);
    ok(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `phone: nothing spills sideways`);
    await phone.screenshot({ path: `${OUT}/lists-board-phone.png`, fullPage: true });
    // An unfolded foldable: two columns
    const fold = await browser.newPage({ viewport: { width: 884, height: 1104 }, hasTouch: true });
    await watchPrefs(fold);
    await fold.goto(`${BASE}/#/lists`); await fold.waitForTimeout(1500);
    const fb = await boxes(fold);
    ok(new Set(fb.map((b) => b.x)).size === 2 && !overlap(fb), `foldable: the lists in two columns: ${JSON.stringify(fb.map((b) => [b.x, b.y]))}`);
    ok(await fold.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `foldable: nothing spills sideways`);
    await fold.screenshot({ path: `${OUT}/lists-board-foldable.png`, fullPage: true });
    await phone.close(); await fold.close();
  }
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
