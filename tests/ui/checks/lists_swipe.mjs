// Home's Lists widget on a phone, Full (4 Dec): one list at a time, a swipe left or right for the next, a dot for
// each; it opens on the list chosen on the Lists screen (each person's own); a desktop keeps every list in view.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const live = { lists: [
  { name: 'Shopping list', id: 'todo.shopping', items: ['pasta', 'lemon', 'oat milk'].map((t) => ({ text: t, due: '' })) },
  { name: 'To-do', id: 'todo.todo', items: Array.from({ length: 9 }, (_, i) => ({ text: `Job number ${i + 1}`, due: '' })) },
  { name: 'Empty one', id: 'todo.empty', items: [] },
  { name: 'Packing', id: 'todo.packing', items: [{ text: 'passports', due: '' }] }] };

async function open(viewport, mobile, prefs = {}) {
  const page = await browser.newPage({ viewport, isMobile: mobile, hasTouch: mobile });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const put = {};
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    Object.assign(me.prefs, { widgets: ['lists', 'weather'], widgets_v2: true, widget_sizes: { lists: 'full' }, widget_phone: [{ id: 'lists', size: 'full' }, { id: 'weather', size: 'full' }], ...prefs, ...put });
    await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/prefs', (r) => { if (r.request().method() === 'PUT') { Object.assign(put, r.request().postDataJSON()); return r.fulfill({ json: { prefs: put } }); } return r.continue(); });
  await page.route('**/api/v2/home/lists', (r) => r.fulfill({ json: live }));
  return { page, errs, put };
}
const inView = (page) => page.$$eval('.home-lists-row .home-list-card.full', (els) => els.filter((e) => { const r = e.getBoundingClientRect(); return r.left >= -1 && r.right <= innerWidth + 1; }).map((e) => e.getAttribute('aria-label')));
const swipe = async (page, dir) => {          // a finger across the list: the row scrolls and snaps to the next
  await page.locator('.home-lists-row').evaluate((el, d) => el.scrollTo({ left: el.scrollLeft + d * el.clientWidth, behavior: 'instant' }), dir);
  await page.waitForTimeout(500);
};

{ // a phone: one at a time
  const { page, errs } = await open({ width: 412, height: 915 }, true);
  await page.goto(BASE + '#/home'); await page.waitForTimeout(2500);
  const row = page.locator('.home-lists-row');
  ok(await row.evaluate((e) => e.classList.contains('pager')), 'phone, Full: the lists are one at a time');
  ok(JSON.stringify(await inView(page)) === '["Shopping list"]', `it opens on the first list, alone in view (${await inView(page)})`);
  ok(await page.locator('.home-lists-dots button').count() === 3 && await page.locator('.home-lists-dots button[aria-current="true"]').getAttribute('aria-label') === 'Show Shopping list', 'a dot for each list with something on it, the first lit');
  const h1 = (await row.boundingBox()).height;
  ok(Math.abs(h1 - (await page.locator('.home-list-card.full').first().boundingBox()).height) < 2, `the box is as tall as the list in view, not the longest (${Math.round(h1)} px)`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Home does not scroll sideways');
  await page.screenshot({ path: `${OUT}/lists-swipe-1.png` });
  await swipe(page, 1);
  ok(JSON.stringify(await inView(page)) === '["To-do"]', `a swipe left shows the next list (${await inView(page)})`);
  ok(await page.locator('.home-lists-dots button[aria-current="true"]').getAttribute('aria-label') === 'Show To-do', 'and its dot is lit');
  const h2 = (await row.boundingBox()).height;
  ok(h2 > h1 + 50, `the box grows for the longer list (${Math.round(h1)} → ${Math.round(h2)} px)`);
  ok(new URL(page.url()).hash === '#/home', 'the swipe did not change the tab');
  await page.screenshot({ path: `${OUT}/lists-swipe-2.png` });
  // a real finger across the widget must not start the swipe between tabs
  const box = await row.boundingBox();
  const cdp = await page.context().newCDPSession(page);
  const y = box.y + 30;
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: box.x + 60, y }] });
  for (let i = 1; i <= 8; i += 1) await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: box.x + 60 + i * 30, y }] });
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  await page.waitForTimeout(900);
  ok(new URL(page.url()).hash === '#/home' && JSON.stringify(await inView(page)) === '["Shopping list"]', `a finger dragged right goes back a list, Home stays (${await inView(page)})`);
  await swipe(page, 1);
  await page.locator('.home-list-card.full[aria-label="To-do"] .home-list-box.tick').first().click(); await page.waitForTimeout(1200);
  ok(JSON.stringify(await inView(page)) === '["To-do"]', 'ticking something off keeps the list you are on');
  await page.locator('.home-lists-dots button').nth(2).click(); await page.waitForTimeout(900);
  ok(JSON.stringify(await inView(page)) === '["Packing"]', 'a dot goes to its list');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await page.close();
}
{ // the list chosen on the Lists screen
  const { page, errs, put } = await open({ width: 412, height: 915 }, true);
  await page.goto(BASE + '#/lists'); await page.waitForTimeout(1500);
  const btn = page.locator('.list-card .list-home').first();
  const name = await btn.evaluate((b) => b.closest('.list-card').getAttribute('aria-label'));
  ok(await page.locator('.list-card[data-key^="personal/"] .list-home').count() === 0 && await page.locator('.list-card[data-key^="shared/"] .list-home').count() > 0, 'Lists: each shared list has the Home button, your own lists do not');
  await btn.click(); await page.waitForTimeout(500);
  ok(put.home_list_first === name && await page.locator('.list-card .list-home[aria-pressed="true"]').count() === 1, `choosing one is kept with your login (${put.home_list_first})`);
  ok((await page.locator('.lists-msg').innerText()).includes(name), 'and the screen says so');
  await page.screenshot({ path: `${OUT}/lists-home-first.png` });
  await page.locator('.list-card .list-home[aria-pressed="true"]').click(); await page.waitForTimeout(500);
  ok(put.home_list_first === '' && await page.locator('.list-card .list-home[aria-pressed="true"]').count() === 0, 'pressed again, it is the first list as before');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await page.close();
  const b = await open({ width: 412, height: 915 }, true, { home_list_first: 'Packing' });
  await b.page.goto(BASE + '#/home'); await b.page.waitForTimeout(2500);
  ok(JSON.stringify(await inView(b.page)) === '["Packing"]', `Home opens on the chosen list (${await inView(b.page)})`);
  ok(await b.page.locator('.home-lists-dots button[aria-current="true"]').getAttribute('aria-label') === 'Show Packing', 'its dot lit');
  await b.page.close();
  const c = await open({ width: 412, height: 915 }, true, { home_list_first: 'Gone since' });
  await c.page.goto(BASE + '#/home'); await c.page.waitForTimeout(2500);
  ok(JSON.stringify(await inView(c.page)) === '["Shopping list"]', 'a chosen list that is gone or empty: the first one');
  await c.page.close();
}
{ // compact on a phone, and a desktop: as before
  const a = await open({ width: 412, height: 915 }, true, { widget_sizes: { lists: 'compact' }, widget_phone: [{ id: 'lists', size: 'compact' }] });
  await a.page.goto(BASE + '#/home'); await a.page.waitForTimeout(2500);
  ok(!(await a.page.locator('.home-lists-row').evaluate((e) => e.classList.contains('pager'))) && await a.page.locator('.home-lists-dots').isHidden(), 'phone, Compact: the tiles as before, no dots');
  await a.page.close();
  const d = await open({ width: 1440, height: 900 }, false);
  await d.page.goto(BASE + '#/home'); await d.page.waitForTimeout(2500);
  ok(!(await d.page.locator('.home-lists-row').evaluate((e) => e.classList.contains('pager'))) && (await inView(d.page)).length === 3, 'desktop, Full: every list in view as before');
  await d.page.close();
}
await browser.close();
