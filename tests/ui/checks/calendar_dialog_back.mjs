// Greg, 30 Nov: on a phone, the Add pop-up on the Calendar closed with the phone's Back gesture (a swipe in from
// the edge) took you off the Calendar instead, and the Calendar would not scroll after: the pop-up stayed open
// behind, holding the page still. Back now closes the pop-up and stays put (Chrome on Android sends it to the
// pop-up's CloseWatcher; here a stand-in records them, and its close is the gesture); where a browser has none,
// Back leaves the screen but closes the pop-up and lets the page scroll again. The same for a day's card over the
// month (Greg, 2 Dec). Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [n, vp, touch] of [['phone', { width: 390, height: 844 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  await page.addInitScript(() => {
    window.__watchers = [];
    window.CloseWatcher = class { constructor() { this.onclose = null; this.gone = false; window.__watchers.push(this); }
      destroy() { this.gone = true; } requestClose() { if (!this.gone) { this.gone = true; this.onclose && this.onclose(); } } };
  });
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(800);
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1200);
  const add = page.locator('.cal-add');
  if (n === 'phone') await page.screenshot({ path: `${OUT}/calendar-day-add-${n}.png` });
  ok(await add.isVisible(), `${n}: Add is there`);

  // 0. A day's card: Back closes it and stays on the month.
  const num = page.locator('.cal-day.today .cal-num');
  await (touch ? num.tap() : num.click()); await page.waitForTimeout(350);
  ok(await page.locator('.cal-day-popup').count() === 1, `${n}: a day opens its card`);
  const at = page.url();
  await page.evaluate(() => window.__watchers.at(-1).requestClose()); await page.waitForTimeout(400);
  ok(page.url() === at && await page.locator('.ask-layer').count() === 0 && !(await page.evaluate(() => document.documentElement.classList.contains('dialog-open'))),
    `${n}: Back closes the card, stays on the month, and frees the page`);

  // 1. The phone's Back gesture with the pop-up open closes it, and nothing else.
  await (touch ? add.tap() : add.click()); await page.waitForTimeout(300);
  ok(await page.locator('.ask-layer').count() === 1, `${n}: Add opens the pop-up`);
  const before = page.url();
  await page.evaluate(() => window.__watchers.at(-1).requestClose()); await page.waitForTimeout(400);
  ok(page.url() === before, `${n}: Back stays on the Calendar (${page.url()})`);
  ok(await page.locator('.ask-layer').count() === 0, `${n}: Back closes the pop-up`);
  ok(!(await page.evaluate(() => document.documentElement.classList.contains('dialog-open'))), `${n}: and the page is free to scroll`);

  // 1b. A browser's own Back (no CloseWatcher there): it leaves, but the pop-up goes too and the page scrolls.
  await (touch ? add.tap() : add.click()); await page.waitForTimeout(300);
  await page.goBack(); await page.waitForTimeout(600);
  ok(await page.locator('.ask-layer').count() === 0 && !(await page.evaluate(() => document.documentElement.classList.contains('dialog-open'))),
    `${n}: the browser's Back closes it too and frees the page (${page.url()})`);
  await page.goForward(); await page.waitForTimeout(800);
  const scrolls = await page.evaluate(() => { window.scrollTo(0, 400); return window.scrollY > 0 || document.documentElement.scrollHeight <= innerHeight; });
  ok(scrolls, `${n}: back on the Calendar, it scrolls`);

  // 2. Closed its own way (✕): its watcher is let go, and it stays.
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1000);
  await (touch ? add.tap() : add.click()); await page.waitForTimeout(300);
  await page.locator('.cal-editor .fs-cancel').first().click(); await page.waitForTimeout(400);
  ok(page.url().includes('#/calendar') && await page.locator('.ask-layer').count() === 0
    && await page.evaluate(() => window.__watchers.at(-1).gone), `${n}: Cancel closes it, lets its watcher go, and stays (${page.url()})`);

  // 3. Leaving the screen with a pop-up open closes it, and the next screen scrolls.
  await (touch ? add.tap() : add.click()); await page.waitForTimeout(300);
  await page.evaluate(() => { location.hash = '#/settings'; }); await page.waitForTimeout(800);
  ok(await page.locator('.ask-layer').count() === 0 && !(await page.evaluate(() => document.documentElement.classList.contains('dialog-open'))),
    `${n}: leaving the screen closes the pop-up and frees the page`);
  ok(page.url().includes('#/settings'), `${n}: and goes where it was sent (${page.url()})`);
  // 4. Closed, then straight on to another screen in the same step (a confirm, then off somewhere): the Back that
  // takes the pop-up's entry away must not undo that move.
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(800);
  await page.evaluate(async () => {
    const u = await import('/ui/util.js');
    const d = u.dialog({ label: 'x' }, u.h('p', {}, 'x'));
    d.close(); location.hash = '#/lists';
  });
  await page.waitForTimeout(600);
  ok(page.url().includes('#/lists'), `${n}: closing a pop-up and moving on in one step lands where it was sent (${page.url()})`);
  await page.evaluate(async () => {
    const u = await import('/ui/util.js');
    const ok_ = await new Promise((done) => { u.ask({ title: 'Sure?' }).then(done); setTimeout(() => document.querySelector('.ask-panel button[type=submit]').click(), 50); });
    if (ok_) location.hash = '#/settings';
  });
  await page.waitForTimeout(600);
  ok(page.url().includes('#/settings'), `${n}: and after a confirm too (${page.url()})`);
  await page.goBack(); await page.waitForTimeout(600);
  ok(page.url().includes('#/lists'), `${n}: Back from there goes to the screen before, not to a pop-up's leftover (${page.url()})`);
  ok(!errs.length, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
