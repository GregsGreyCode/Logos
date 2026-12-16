// Settings › Updates, going back (30 Nov): "Go back" on an earlier version in Recent updates, a confirm sheet
// that says what is taken off and exactly what restarts, and never past a bigger change: there the button is
// "Can't go back", with the reason on hover and on a tap. After an update with problems: "Go back to the previous
// version" under the status line (or why not). On a phone and a desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const setState = (s) => fetch(`${BASE}/__updates/${s}`);
const posts = async () => (await fetch(`${BASE}/__updates_posts`)).json();
const SIZES = [['phone', { width: 390, height: 844 }, true], ['desk', { width: 1440, height: 900 }, false]];

async function open(state, [, viewport, mobile]) {
  await setState(state);
  const page = await browser.newPage({ viewport, isMobile: mobile, hasTouch: mobile });
  page.errs = []; page.on('pageerror', (e) => page.errs.push(e.message));
  await page.goto(`${BASE}/#/settings/updates`);
  await page.waitForSelector('.upd-status strong'); await page.waitForTimeout(1200);
  return page;
}
// A desktop shot is the window (a full-page one resizes it, and Settings draws the section again).
const shot = (page, name, tag) => page.screenshot({ path: `${OUT}/${tag === 'desk' ? 'desk/' : ''}updates-${name}-${tag}.png`, fullPage: tag !== 'desk' });
const noScrollX = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);

for (const size of SIZES) {
  const tag = size[0];
  let page = await open('current', size);
  const rows = page.locator('.upd-history .upd-past');
  ok(await rows.count() === 3, `${tag}: three recent updates`);
  // the newest is what runs now: nothing to go back to
  ok(await rows.nth(0).locator('.upd-back, .upd-noback').count() === 0, `${tag}: no button on the version running now`);
  ok(await rows.nth(1).locator('.upd-back').innerText() === 'Go back', `${tag}: "Go back" on an earlier version`);
  ok(await rows.nth(2).locator('.upd-back').count() === 0 && /Can.t go back/.test(await rows.nth(2).locator('.upd-noback').innerText()),
    `${tag}: past a bigger change, no "Go back" but "Can't go back"`);
  const title = await rows.nth(2).locator('.upd-noback').getAttribute('title');
  ok(/^Can't go back past a bigger change: a database change/.test(title) && /stored format/.test(title), `${tag}: the reasons on hover (${title.split('\n')[0]})`);
  ok(await page.locator('.upd-why').isHidden(), `${tag}: the reason starts folded`);
  await rows.nth(2).locator('.upd-noback').click(); await page.waitForTimeout(150);
  ok(await page.locator('.upd-why').isVisible() && /a database change/.test(await page.locator('.upd-why').innerText()), `${tag}: a tap shows the reason under the row`);
  ok(await rows.nth(2).locator('.upd-noback').getAttribute('aria-expanded') === 'true', `${tag}: and says it is open`);
  ok(await page.locator('.upd-prev').count() === 0, `${tag}: no "previous version" line after a good update`);
  ok(await noScrollX(page), `${tag}: no sideways scroll`);
  await shot(page, 'go-back', tag);

  // the confirm sheet: what is taken off, what restarts; Cancel changes nothing
  await rows.nth(1).locator('.upd-back').click();
  await page.waitForSelector('.upd-back-panel .upd-undo li'); await page.waitForTimeout(400);
  const sheet = await page.locator('.upd-back-panel').innerText();
  ok(/Go back to version 1111111\?/.test(sheet), `${tag}: the sheet names the version`);
  ok(/takes off 2 changes/.test(sheet) && /Lists board: drag a list/.test(sheet) && !/Undo:/.test(sheet), `${tag}: the changes taken off, in plain words`);
  const restarts = await page.locator('.upd-sheet-restarts li').allInnerTexts();
  ok(restarts.length === 2 && /The dashboard/.test(restarts[0]) && /Household agent/.test(restarts[1]) && /about a minute without replies/.test(restarts[1]),
    `${tag}: exactly what restarts (${restarts.map((r) => r.replace(/\s+/g, ' ')).join(' | ')})`);
  ok(await page.locator('.upd-back-panel button[type=submit]').isEnabled(), `${tag}: "Go back" ready once the plan is in`);
  await shot(page, 'go-back-sheet', tag);
  await page.locator('.upd-back-panel .btn.quiet', { hasText: 'Cancel' }).click(); await page.waitForTimeout(200);
  ok(await page.locator('.upd-back-panel').count() === 0 && (await posts()).length === 0, `${tag}: Cancel closes it, nothing sent`);
  // Go back: the POST carries the version, then the screen follows the update
  await rows.nth(1).locator('.upd-back').click();
  await page.waitForSelector('.upd-back-panel .upd-undo li');
  await page.locator('.upd-back-panel button[type=submit]').click(); await page.waitForTimeout(1500);
  const sent = await posts();
  ok(sent.length === 1 && sent[0].to === '1111111aaaa', `${tag}: Go back sends that version (${JSON.stringify(sent)})`);
  ok(/^Updating…/.test(await page.locator('.upd-status strong').innerText()) && await page.locator('.upd-back-panel').count() === 0, `${tag}: and the screen follows it`);
  ok(page.errs.length === 0, `${tag}: no page errors ${page.errs.join('|')}`);
  await page.close();

  // After an update with problems: the previous version, under the status line
  page = await open('problems', size);
  ok(/Go back to the previous version/.test(await page.locator('.upd-prev .upd-back').innerText()), `${tag} problems: "Go back to the previous version"`);
  ok(/before the last update/.test(await page.locator('.upd-prev').innerText()) && /2222222/.test(await page.locator('.upd-prev .upd-back').getAttribute('title') || ''), `${tag}: which version that is (its id on hover)`);
  ok(await noScrollX(page), `${tag}: no sideways scroll`);
  await shot(page, 'problems-go-back', tag);
  await page.locator('.upd-prev .upd-back').click();
  await page.waitForSelector('.upd-back-panel .upd-undo li');
  ok(/Chat: reply to a photo/.test(await page.locator('.upd-back-panel').innerText()) && /Nothing restarts|The dashboard/.test(await page.locator('.upd-back-panel').innerText()), `${tag}: its sheet`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  await page.close();

  // ...unless the problem update was a bigger change
  page = await open('problems-major', size);
  ok(await page.locator('.upd-prev .upd-back').count() === 0 && await page.locator('.upd-prev .upd-noback').count() === 1, `${tag} problems past a bigger change: no button`);
  await page.locator('.upd-prev .upd-noback').click(); await page.waitForTimeout(150);
  ok(/Logos 1\.x to 2\.x/.test(await page.locator('.upd-prev .upd-why').innerText()), `${tag}: says why on a tap`);
  await shot(page, 'problems-major', tag);
  await page.close();

  // Refused by the server even so (the plan changed since): the sheet says why and offers no button
  page = await open('current', size);
  await page.evaluate(() => { document.querySelectorAll('.upd-noback').forEach((b) => b.remove()); });
  // the sheet for a guarded version, opened by hand: GET /updates/back refuses it
  const refused = await page.evaluate(async () => (await (await fetch('/api/v2/updates/back?to=0000000cccc')).json()).refused);
  ok(/^Can't go back past a bigger change/.test(refused || ''), `${tag}: the server refuses a guarded version too`);
  await page.close();
}
await setState('current');
await browser.close();
