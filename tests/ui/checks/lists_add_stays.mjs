// Adding to a long list keeps the page where it was (9 Dec: "when the list is very long and i add a new item and
// press enter the list ends up coming out the screen"). On a desktop the board is packed after it is drawn, and until
// then it is a few pixels tall: the page jumped to its top and the box being typed in was left far below the screen.
// Here: a list longer than the screen, scrolled to its Add box, an item typed and Enter pressed, three times; each time
// the box is still on screen, still the one typed in, and the page has moved by no more than the new row. And the end of
// the list shows ("the bottom of the list should still be visible (especially if the user wants to keep adding"): with
// the Add box at the very foot of the screen, after Enter the item just added, the box and the card's foot are all on
// screen, above a phone's tab bar. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

const r = await browser.newContext();
await r.request.get(`${BASE}/api/v2/lists?reset=1`);
await r.request.post(`${BASE}/api/v2/lists/create`, { data: { name: 'Long one', kind: 'personal' } });
for (let i = 1; i <= 40; i += 1) await r.request.post(`${BASE}/api/v2/lists/add`, { data: { list: 'Long one', kind: 'personal', item: `Thing ${i}` } });
await r.close();

for (const [n, viewport] of [['desktop 1440', { width: 1440, height: 900 }], ['narrow 700', { width: 700, height: 900 }], ['phone 390', { width: 390, height: 844 }]]) {
  const page = await browser.newPage({ viewport });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/me/prefs', (rt) => rt.fulfill({ json: {} }));
  await page.route('**/api/v2/me', async (rt) => {
    const res = await rt.fetch(); const me = await res.json();
    me.prefs = { ...(me.prefs || {}), lists_open: [...((me.prefs || {}).lists_open || []), 'personal/Long one'] };
    rt.fulfill({ json: me });
  });
  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1500);
  const box = page.locator('.list-card[data-key="personal/Long one"] .list-add input');
  await box.scrollIntoViewIfNeeded(); await box.click();
  const at = () => page.evaluate(() => {
    const s = document.scrollingElement, b = document.querySelector('.list-card[data-key="personal/Long one"] .list-add input').getBoundingClientRect();
    return { y: s.scrollTop, top: b.top, bottom: b.bottom, focused: document.activeElement?.closest('.list-card')?.dataset.key || '' };
  });
  ok((await at()).y > 200, `${n}: the list is longer than the screen (the page is scrolled to its Add box)`);
  for (let i = 1; i <= 3; i += 1) {
    const was = await at();
    await page.keyboard.type(`New ${i}`); await page.keyboard.press('Enter');
    await page.waitForFunction((t) => [...document.querySelectorAll('.list-item, .list-items li')].some((li) => li.textContent.includes(t)), `New ${i}`);
    await page.waitForTimeout(400);
    const now = await at();
    ok(now.top >= 0 && now.bottom <= viewport.height, `${n}, item ${i}: the Add box is still on screen (${Math.round(now.top)}–${Math.round(now.bottom)} of ${viewport.height})`);
    ok(Math.abs(now.y - was.y) <= 80, `${n}, item ${i}: the page stayed where it was (${Math.round(was.y)} → ${Math.round(now.y)})`);
    ok(now.focused === 'personal/Long one', `${n}, item ${i}: the Add box is ready for the next item`);
  }
  // The Add box at the very foot of the screen: after Enter the end of the list has come up into view.
  await page.evaluate(() => {
    const b = document.querySelector('.list-card[data-key="personal/Long one"] .list-add').getBoundingClientRect();
    document.scrollingElement.scrollTop += b.bottom - innerHeight + 2;
  });
  await page.keyboard.type('Last one'); await page.keyboard.press('Enter');
  await page.waitForFunction(() => [...document.querySelectorAll('.list-items li')].some((li) => li.textContent.includes('Last one')));
  await page.waitForTimeout(400);
  const end = await page.evaluate(() => {
    const c = document.querySelector('.list-card[data-key="personal/Long one"]'), bar = document.querySelector('.tabbar');
    const floor = bar && bar.getClientRects().length ? bar.getBoundingClientRect().top : innerHeight;
    const li = [...c.querySelectorAll('.list-items li')].find((x) => x.textContent.includes('Last one')).getBoundingClientRect();
    return { floor, card: c.getBoundingClientRect().bottom, box: c.querySelector('.list-add').getBoundingClientRect().bottom, item: li.top };
  });
  ok(end.card <= end.floor, `${n}: the card's foot is on screen after adding at the screen's edge (${Math.round(end.card)} of ${Math.round(end.floor)})`);
  ok(end.box <= end.floor && end.item >= 0, `${n}: so are the Add box and the item just added`);
  await page.screenshot({ path: `${OUT}/lists_add_stays_${viewport.width}.png` });
  ok(!errs.length, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}
await browser.close();
