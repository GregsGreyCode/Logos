// Items in another order (Béré, 1 Dec: "drag or otherwise change the order of items in any list"): each item still to
// do has a grip at its left; a finger (phone, real touches) or a mouse drags it up or down, the arrow keys move it a
// place, and the house is told where it now sits (just after the item above it, or at the top). One item alone, and a
// ticked one, have no grip; a tap on the grip that does not move changes nothing. Made-up lists from serve.py.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const eventually = async (f) => { for (let i = 0; i < 50; i++) { if (await f()) return true; await new Promise((r) => setTimeout(r, 100)); } return false; };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.request.get(`${BASE}/api/v2/lists?reset=1`);
  const reorders = async () => (await (await page.request.get(`${BASE}/api/v2/lists`)).json()).reorders || [];
  const card = (name) => page.locator(`.list-card[aria-label="${name}"]`);
  const texts = (name) => card(name).locator('.list-items').first().locator('.list-text > span:first-child').allTextContents();
  const grip = (name, item) => card(name).locator('.list-item', { hasText: item }).locator('.item-handle');

  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1500);
  await card('Shopping list').locator('.list-add input').fill('Eggs');
  await card('Shopping list').locator('.list-add button').click();
  ok(await eventually(async () => same(await texts('Shopping list'), ['Oat milk', 'Lemons', 'Eggs'])), `${n}: three items to do`);

  ok(await card('Shopping list').locator('.list-items').first().locator('.item-handle').count() === 3, `${n}: each item to do has a grip`);
  ok(await card('To do').locator('.item-handle').count() === 0, `${n}: an item alone on its list has none`);
  ok(await card('Shopping list').locator('.list-done .item-handle').count() === 0, `${n}: a ticked item has none`);
  ok((await grip('Shopping list', 'Eggs').getAttribute('aria-label')) === 'Move Eggs', `${n}: the grip says what it moves`);
  const g = await grip('Shopping list', 'Eggs').boundingBox();
  const row = await card('Shopping list').locator('.list-item', { hasText: 'Eggs' }).boundingBox();
  ok(g && row && g.x < row.x + 30 && g.height >= 32, `${n}: at the row's left, big enough for a thumb (${g && g.height}px)`);

  // A tap that does not move: nothing sent, nothing opened.
  if (phone) await grip('Shopping list', 'Eggs').tap(); else await grip('Shopping list', 'Eggs').click();
  await page.waitForTimeout(400);
  ok((await reorders()).length === 0 && await page.locator('.list-item.editing').count() === 0, `${n}: a tap on the grip changes nothing`);

  // Drag Eggs to the top.
  const first = await card('Shopping list').locator('.list-item', { hasText: 'Oat milk' }).boundingBox();
  const from = { x: g.x + g.width / 2, y: g.y + g.height / 2 }, to = { x: from.x, y: first.y + 4 };
  if (phone) {
    const cdp = await page.context().newCDPSession(page);
    const touch = (type, p) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: p ? [{ x: p.x, y: p.y }] : [] });
    await touch('touchStart', from);
    for (let i = 1; i <= 10; i++) { await touch('touchMove', { x: from.x, y: from.y + (to.y - from.y) * i / 10 }); await page.waitForTimeout(30); }
    await page.waitForTimeout(100);
    ok(await page.locator('.list-item.item-dragging').count() === 1, `${n}: the row is lifted while the finger holds it`);
    await touch('touchEnd');
  } else {
    await page.mouse.move(from.x, from.y); await page.mouse.down();
    for (let i = 1; i <= 10; i++) { await page.mouse.move(from.x, from.y + (to.y - from.y) * i / 10); await page.waitForTimeout(30); }
    ok(await page.locator('.list-item.item-dragging').count() === 1, `${n}: the row is lifted while dragged`);
    await page.mouse.up();
  }
  ok(await eventually(async () => same(await texts('Shopping list'), ['Eggs', 'Oat milk', 'Lemons'])), `${n}: dragged to the top (${await texts('Shopping list')})`);
  ok(await eventually(async () => (await reorders()).length === 1), `${n}: the house is told once`);
  const r1 = (await reorders())[0] || {};
  ok(r1.item === 'Eggs' && r1.to === 'top' && !r1.after, `${n}: …that Eggs goes to the top (${JSON.stringify(r1)})`);
  ok(await page.locator('.list-item.item-dragging').count() === 0 && await page.locator('.list-item.editing').count() === 0, `${n}: let go: put down, nothing opened`);
  await page.screenshot({ path: `${OUT}/lists-reorder-${n}.png` });

  // The arrow keys on the grip: one place down, still on the same grip.
  await grip('Shopping list', 'Eggs').focus();
  await page.keyboard.press('ArrowDown');
  ok(await eventually(async () => same(await texts('Shopping list'), ['Oat milk', 'Eggs', 'Lemons'])), `${n}: the down arrow moves it one place`);
  ok(await eventually(async () => (await reorders()).length === 2), `${n}: and tells the house`);
  const r2 = (await reorders())[1] || {};
  ok(r2.item === 'Eggs' && r2.after === 'Oat milk', `${n}: …that Eggs goes after Oat milk (${JSON.stringify(r2)})`);
  ok(await eventually(() => page.evaluate(() => document.activeElement?.getAttribute('aria-label') === 'Move Eggs')), `${n}: the grip keeps the focus`);
  await page.keyboard.press('ArrowUp'); await page.waitForTimeout(100);
  ok(await eventually(async () => same(await texts('Shopping list'), ['Eggs', 'Oat milk', 'Lemons'])), `${n}: the up arrow moves it back`);

  // Kept: the order comes back from the house after a reload.
  await page.reload(); await page.waitForTimeout(1500);
  ok(same(await texts('Shopping list'), ['Eggs', 'Oat milk', 'Lemons']), `${n}: the new order is kept`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
