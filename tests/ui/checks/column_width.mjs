// The menu and the chats column can be resized (10 Dec): a grip on the right edge of each, dragged or moved with the
// arrow keys; a double click puts the width back; the width is kept in the browser, and is the same on the Agents page
// and inside a chat. No grips below the full menu (1100 px) or on a phone.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const near = (a, b, by = 1.5) => Math.abs(a - b) <= by;
const box = (page, s) => page.locator(s).first().boundingBox();
const mid = (b) => b.x + b.width / 2;
async function drag(page, sel, toX) {
  const g = await box(page, sel);
  await page.mouse.move(mid(g), 400); await page.mouse.down();
  await page.mouse.move(toX, 400, { steps: 6 }); await page.mouse.up();
}

const ctx = await browser.newContext({ viewport: { width: 1600, height: 900 } });
const page = await ctx.newPage();
await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const b = await res.json(); b.prefs = { ...b.prefs, side_menu: 'open' }; r.fulfill({ response: res, json: b }); });   // these check the full menu (the rail is menu_rail.mjs)
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}#/chat`); await page.waitForTimeout(2500);
let nav = await box(page, '.nav'), list = await box(page, '#rooms-rail');
const cut = () => page.evaluate(() => [...document.querySelectorAll('.rooms-rail .conv-title, .rooms-rail .void-group-name')].filter((e) => e.offsetParent && e.scrollWidth > e.clientWidth).length);
const fitted = list.width;
// The chats list starts at 300 px, or wider so that no chat's name is cut short (13 Dec).
ok(nav.width === 216 && list.width >= 300 && await cut() === 0, `to start with: the menu 216 px, the chats list 300 px or wide enough for every name (${nav.width}, ${list.width})`);
let gn = await box(page, '.col-grip.for-nav'), gc = await box(page, '.col-grip.for-chats');
ok(gn && near(mid(gn), nav.x + nav.width) && near(gn.height, 900), `a grip on the menu's right edge (${gn && mid(gn)})`);
ok(gc && near(mid(gc), list.x + list.width), `and one on the chats list's (${gc && mid(gc)})`);

await drag(page, '.col-grip.for-nav', 280);
nav = await box(page, '.nav'); list = await box(page, '#rooms-rail');
ok(near(nav.width, 280) && near(list.x, 280) && list.width === fitted, `dragged to 280: the menu is 280 wide and the list moves along, still ${fitted} (${nav.width}, ${list.x}, ${list.width})`);
await drag(page, '.col-grip.for-chats', 280 + 420);
list = await box(page, '#rooms-rail'); const field = await box(page, '.void-field');
ok(near(list.width, 420) && field.x >= list.x + list.width, `the chats list dragged to 420 wide, the agents still to its right (${list.width})`);
gc = await box(page, '.col-grip.for-chats');
ok(near(mid(gc), list.x + list.width), 'its grip follows the edge');
await page.screenshot({ path: `${out}/wide/column-width-agents.png` });

// Limits: neither can be dragged away to nothing, nor across the page.
await drag(page, '.col-grip.for-nav', 20);
ok((await box(page, '.nav')).width === 168, `the menu stops at 168 px (${(await box(page, '.nav')).width})`);
await drag(page, '.col-grip.for-nav', 1500);
ok((await box(page, '.nav')).width === 380, `and at 380 px (${(await box(page, '.nav')).width})`);
await drag(page, '.col-grip.for-nav', 280);

// Into a chat: its own list has the same place and width. Kept over a reload.
await page.locator('#rooms-rail a.void-group', { hasText: "Gary's agent" }).click(); await page.waitForTimeout(2500);
let side = await box(page, '#rooms-rail');
ok(side && near(side.x, 280) && near(side.width, 420), `in a chat the list is in the same place, as wide (${side && side.x}, ${side && side.width})`);
ok(await page.locator('.col-grip.for-chats').isVisible(), 'with its grip');
await page.reload(); await page.waitForTimeout(2500);
nav = await box(page, '.nav'); side = await box(page, '#rooms-rail');
ok(near(nav.width, 280) && near(side.width, 420), `after a reload both widths are as left (${nav.width}, ${side.width})`);
await page.screenshot({ path: `${out}/wide/column-width-chat.png` });

// The keyboard: arrows move the edge; a double click puts the width back.
await page.locator('.col-grip.for-chats').focus();
await page.keyboard.press('ArrowLeft'); await page.keyboard.press('ArrowLeft');
ok(near((await box(page, '#rooms-rail')).width, 388), `two presses of the left arrow: 32 px narrower (${(await box(page, '#rooms-rail')).width})`);
ok(await page.locator('.col-grip.for-chats').getAttribute('aria-valuenow') === '388', 'the grip says its width');
await page.locator('.col-grip.for-chats').dblclick();
await page.locator('.col-grip.for-nav').dblclick();
nav = await box(page, '.nav'); side = await box(page, '#rooms-rail');
ok(nav.width === 216 && side.width >= 300 && await cut() === 0, `a double click on each: back to 216, and the list to 300 or its names' width (${nav.width}, ${side.width})`);
ok(await page.evaluate(() => localStorage.getItem('logos.col.nav') === null && localStorage.getItem('logos.col.chats') === null), 'and nothing is kept');

// Another page: the menu's grip only.
await page.goto(`${BASE}#/home`); await page.waitForTimeout(1800);
ok(await page.locator('.col-grip.for-nav').isVisible() && !(await page.locator('.col-grip.for-chats').isVisible()), 'Home: the menu\'s grip, none for a chats list');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await ctx.close();

// A width chosen on a big screen does not swallow a smaller one; the slim menu and the phone have no grips.
const small = await browser.newContext({ viewport: { width: 1120, height: 800 } });
const sp = await small.newPage();
await sp.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const b = await res.json(); b.prefs = { ...b.prefs, side_menu: 'open' }; r.fulfill({ response: res, json: b }); });   // these check the full menu (the rail is menu_rail.mjs)
await sp.goto(`${BASE}#/chat`); await sp.waitForTimeout(1500);
await sp.evaluate(() => { localStorage.setItem('logos.col.nav', '380'); localStorage.setItem('logos.col.chats', '560'); });
await sp.reload(); await sp.waitForTimeout(2500);
const sn = await box(sp, '.nav'), sl = await box(sp, '.void-groups'), sf = await box(sp, '.void-field');
ok(sn.width <= 336 && sl.width <= 448 && sf.width >= 200, `1120 wide with big widths kept: held to a share of the window (${sn.width}, ${sl.width}; the agents have ${Math.round(sf.width)})`);
await small.close();
for (const [w, opts] of [[1000, {}], [412, { isMobile: true, hasTouch: true }]]) {
  const p = await browser.newPage({ viewport: { width: w, height: 850 }, ...opts });
  await p.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const b = await res.json(); b.prefs = { ...b.prefs, side_menu: 'open' }; r.fulfill({ response: res, json: b }); });   // these check the full menu (the rail is menu_rail.mjs)
  await p.goto(`${BASE}#/chat`); await p.waitForTimeout(2200);
  ok(!(await p.locator('.col-grip.for-nav').isVisible()) && !(await p.locator('.col-grip.for-chats').isVisible()), `${w}: no grips`);
  await p.close();
}
await browser.close();
