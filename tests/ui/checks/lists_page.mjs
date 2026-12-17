// (4 Dec: one board, no "Yours" and "Shared" sections; whose a list is is on its badge. tests/ui/checks/lists_fold.mjs
// has the folding, the badge and the pin; here the lists are open, as someone who opened each has them.)
// The Lists screen (28 Nov): your personal lists (only you see them) and the shared ones, on a phone
// and a desktop. Reached from the menu (desktop), the tab bar (phone, 29 Nov) and Home's Lists label. Add, tick, edit,
// remove items; make a list; share one, make a shared one yours, delete one (each asked first); empty states.
// Made-up lists from serve.py (reset at the start of each size). Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// A change shows once the server has answered: looked for again for up to 5 s, not once after a fixed pause (which a
// busy machine missed: "a ticked item can be put back").
const eventually = async (f) => { for (let i = 0; i < 50; i++) { if (await f()) return true; await new Promise((r) => setTimeout(r, 100)); } return false; };

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.request.get(`${BASE}/api/v2/lists?reset=1`);
  const whose = (name) => page.locator(`.list-card[aria-label="${name}"] .list-owner`).getAttribute('aria-label');
  const MINE = 'Yours: only you see it', OURS = 'Household: everyone sees it';
  const card = (name) => page.locator(`.list-card[aria-label="${name}"]`);
  const texts = async (name) => card(name).locator('.list-items').first().locator('.list-text > span:first-child').allTextContents();
  const confirm = async () => { await page.locator('.ask-panel button[type="submit"]').click(); await page.waitForTimeout(700); };

  // How you get there
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1800);
  ok(await page.locator('.home-lists h2 a.label-link[href="#/lists"]').count() === 1, `${n}: Home's Lists label opens the Lists screen`);
  if (phone) {
    // A tab of its own since 29 Nov (Notifications moved to the bell, top right), no longer in the account panel.
    const tab = page.locator('.tabbar a[href="#/lists"]');
    ok(await tab.isVisible() && (await tab.getAttribute('aria-label')) === 'Lists', `${n}: Lists is a tab`);
    ok(await page.locator('#acct-sheet a[href="#/lists"]').count() === 0 && await page.locator('.tabbar a').count() === 4, `${n}: four tabs; Lists left the account panel`);
    await tap(tab);
  } else {
    const link = page.locator('.nav-links a[href="#/lists"]');
    ok(await link.isVisible() && (await link.textContent()).trim() === 'Lists', `${n}: Lists is in the menu`);
    await link.click();
  }
  await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/lists'), `${n}: it opens the Lists screen`);
  // New list on the row of the line that says what the badges mean, at its right, with no row of its own above (30 Nov; 4 Dec).
  // On a phone it is a round + over the bottom corner, as the Calendar's (9 Dec; checks/add_each.mjs).
  if (phone) {
    const nb = await page.locator('.lists-new').boundingBox(), vp = page.viewportSize();
    ok(Math.round(nb.width) === 56 && nb.x + nb.width > vp.width - 24 && nb.y > vp.height / 2, `${n}: New list is a round + in the bottom corner`);
    ok(!(await page.locator('.lists-top').isVisible()), `${n}: no row above the lists while there is nothing to say`);
  } else {
    // 9 Dec: in the header row, at its end; who sees a list opens from the ⓘ beside the title.
    const band = await page.locator('.lists-page > .page-band').boundingBox(), nb = await page.locator('.lists-new').boundingBox();
    ok(nb && nb.y >= band.y && nb.y + nb.height <= band.y + band.height && nb.x > band.x + band.width / 2, `${n}: New list in the header row, at its end`);
    ok(!(await page.locator('.lists-top').isVisible()), `${n}: no row above the lists while there is nothing to say`);
    await page.mouse.move(900, 600);     // off the side menu, which opens over the page's left edge while the pointer is on it
    await page.locator('.page-band .st-info').click();
    ok(await page.locator('.lists-whose').isVisible(), `${n}: the ⓘ opens the line about the badges`);
    await page.locator('.page-band .st-info').click();
    await page.screenshot({ path: `${OUT}/lists-new-row-${n}.png` });
  }
  if (phone) ok((await page.locator('#screen-name').textContent()) === 'Lists', `${n}: the top bar says Lists`);
  else ok(await page.locator('.lists-page .page-band h1').textContent() === 'Lists', `${n}: the page is titled Lists`);

  // Yours and the household's, on one board
  ok(await page.locator('.lists-board').count() === 1 && await page.locator('.lists-board > .list-card').count() === 3, `${n}: one board, three lists`);
  ok(await whose('Video games') === MINE, `${n}: your own list says it is yours`);
  ok(await whose('Shopping list') === OURS && await whose('To do') === OURS, `${n}: the two shared lists say they are the household's`);
  ok(JSON.stringify(await texts('Video games')) === '["Hollow Knight","Celeste"]', `${n}: open items, ticked ones folded away: ${await texts('Video games')}`);
  ok(/the farewell chapter/.test(await card('Video games').textContent()) && /Due 2026-12-01/.test(await card('Shopping list').textContent()), `${n}: details and due dates shown`);
  ok(/Ticked \(1\)/.test(await card('Video games').locator('.list-done summary').textContent()), `${n}: how many are ticked`);
  ok(await card('Video games').locator('.list-delete').count() === 1 && await card('Shopping list').locator('.list-delete').count() === 1, `${n}: every list can be deleted, the household's too (4 Dec; lists_delete_edit.mjs)`);
  const fits = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
  ok(fits, `${n}: it fits the screen`);
  await page.screenshot({ path: `${OUT}/lists-${n}.png`, fullPage: true });

  // Add, tick, edit, remove
  const add = card('Video games').locator('.list-add input');
  await add.fill('Outer Wilds'); await add.press('Enter'); await page.waitForTimeout(800);
  ok(await eventually(async () => (await texts('Video games')).includes('Outer Wilds')), `${n}: an item is added`);
  await tap(card('Video games').getByRole('checkbox', { name: 'Tick off Hollow Knight' })); await page.waitForTimeout(800);
  ok(await eventually(async () => !(await texts('Video games')).includes('Hollow Knight') && /Ticked \(2\)/.test(await card('Video games').locator('.list-done summary').textContent())), `${n}: ticking it off moves it to Ticked`);
  await tap(card('Video games').locator('.list-done summary')); await page.waitForTimeout(300);
  await tap(card('Video games').getByRole('checkbox', { name: 'Put back Tetris' })); await page.waitForTimeout(800);
  ok(await eventually(async () => (await texts('Video games')).includes('Tetris')), `${n}: a ticked item can be put back`);
  await tap(card('Video games').locator('.list-text', { hasText: 'Celeste' })); await page.waitForTimeout(300);
  const edit = page.locator('.form-sheet.list-edit-sheet #list-edit-text');
  ok(await edit.count() === 1 && await page.locator('.list-edit-sheet .fs-save').isDisabled(), `${n}: tapping an item edits it in a form sheet, Save greyed until changed`);
  await edit.fill('Celeste B-sides'); await page.locator('.list-edit-sheet .fs-save').click(); await page.waitForTimeout(800);
  ok(await eventually(async () => (await texts('Video games')).includes('Celeste B-sides')), `${n}: the new words are saved`);
  await tap(card('Shopping list').getByRole('button', { name: 'Remove Oat milk' })); await page.waitForTimeout(800);
  ok(await eventually(async () => !(await texts('Shopping list')).includes('Oat milk')), `${n}: an item is removed`);

  // A new list: yours by default
  await tap(page.locator('.lists-new')); await page.waitForTimeout(400);
  const dlg = page.locator('.ask-panel.lists-dialog');
  ok(await dlg.isVisible() && await dlg.locator('input[value="personal"]').isChecked(), `${n}: New list asks for a name, "Just you" chosen`);
  await dlg.locator('#list-new-name').fill('Books'); await dlg.locator('button[type="submit"]').click(); await page.waitForTimeout(900);
  ok(await whose('Books') === MINE && /only you see it/.test(await page.locator('.lists-msg').textContent()), `${n}: it is made, yours`);

  // Share it, asked first
  await tap(card('Books').locator('.list-move')); await page.waitForTimeout(400);
  ok(/Share “Books”\?/.test(await page.locator('.ask-panel h2').textContent()), `${n}: sharing asks first`);
  await confirm();
  ok(await whose('Books') === OURS, `${n}: Books is shared now`);
  ok(await card('Books').locator('.list-actions .list-home').getAttribute('aria-pressed') === 'false', `${n}: and still off your Home: the pin goes with the list (4 Dec)`);
  // A shared one made yours, asked first (in red)
  await tap(card('To do').locator('.list-move')); await page.waitForTimeout(400);
  ok(await page.locator('.ask-panel button.danger[type="submit"]').count() === 1, `${n}: making a shared list yours asks first, in red`);
  await confirm();
  ok(await whose('To do') === MINE && /“To do” is yours now/.test(await page.locator('.lists-msg').textContent())
    && await page.locator('.list-card[aria-label="To do"]').count() === 1,
    `${n}: To do is yours, and only yours: no copy is left behind`);
  ok(await card('To do').locator('.list-actions .list-home').getAttribute('aria-pressed') === 'true', `${n}: and still on your Home, as it was when shared`);
  // Cancel keeps it; Delete asks, then deletes
  await tap(card('Video games').locator('.list-delete')); await page.waitForTimeout(400);
  await page.locator('.ask-panel button.quiet').click(); await page.waitForTimeout(400);
  ok(await card('Video games').count() === 1, `${n}: Cancel keeps the list`);
  await tap(card('Video games').locator('.list-delete')); await page.waitForTimeout(400);
  await confirm();
  ok(await card('Video games').count() === 0, `${n}: Delete deletes it`);

  // A refusal is said in plain words
  await page.route('**/api/v2/lists/add', (r) => r.fulfill({ status: 409, json: { error: 'refused', message: 'Home Assistant is not answering, so nothing was changed.' } }));
  const add2 = card('Shopping list').locator('.list-add input');
  await add2.fill('Eggs'); await add2.press('Enter'); await page.waitForTimeout(800);
  ok(/not answering/.test(await page.locator('.lists-msg').textContent()), `${n}: a refusal is shown in plain words`);
  await page.unroute('**/api/v2/lists/add');

  // Empty states
  await page.route('**/api/v2/lists', (r) => r.fulfill({ json: { personal: true, lists: [] } }));
  await page.goto(`${BASE}/#/home`); await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1200);
  ok(await page.locator('.lists-sec .empty-state').count() === 1 && /No lists yet/.test(await page.locator('.lists-sec .empty-state').textContent()), `${n}: one empty state when there are no lists`);
  ok(await page.locator('.lists-sec .empty-state .btn').count() === 0 && await page.locator('.lists-new').isVisible(), `${n}: one way to make one, New list above (not a second in the empty state)`);
  await page.screenshot({ path: `${OUT}/lists-empty-${n}.png`, fullPage: true });
  await page.unroute('**/api/v2/lists');
  await page.route('**/api/v2/lists', (r) => r.fulfill({ json: { personal: false, lists: [{ name: 'Shopping list', kind: 'shared', items: [] }] } }));
  await page.reload(); await page.waitForTimeout(1200);
  ok((await page.locator('.lists-whose').textContent()) === 'Everyone in the household sees these.' && await page.locator('.list-owner.person').count() === 0 && await page.locator('.list-move').count() === 0, `${n}: without your own agent, no personal lists and nothing to move`);
  await page.unroute('**/api/v2/lists');
  await page.route('**/api/v2/lists', (r) => r.fulfill({ json: { error: 'house_unavailable', message: 'The house service did not answer.', personal: true, lists: [] } }));
  await page.reload(); await page.waitForTimeout(1200);
  ok(/could not be loaded/.test(await page.locator('.lists-body').textContent()) && await page.locator('.lists-body .empty-state button').count() === 1, `${n}: when it cannot load, it says so, with Try again`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
