// Your own calendar colours (Greg, 29 Nov: "per user color choice for the calendar ... people can make the calendar
// look however they want"). The Calendar's "Colours" chip opens a picker per calendar; a pick recolours that calendar's
// chip, dots and events at once, is saved with your login (the "calendar_colours" pref) and comes back on the next
// visit; Reset brings back the usual colours. Phone and desktop. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

let kept = null;
async function watchPrefs(page) {
  await page.route('**/api/v2/me/prefs', async (r) => {
    const b = JSON.parse(r.request().postData() || '{}');
    if ('calendar_colours' in b) kept = b.calendar_colours;
    r.fulfill({ json: {} });
  });
  await page.route('**/api/v2/me', async (r) => {
    const res = await r.fetch(); const me = await res.json();
    if (kept) me.prefs = { ...(me.prefs || {}), calendar_colours: kept };
    r.fulfill({ json: me });
  });
}
const chipColour = (page, name) => page.locator('.cal-legend .cal-chip', { hasText: name }).first().locator('.dot')
  .evaluate((d) => getComputedStyle(d).backgroundColor);
const pick = (page, key, hex) => page.locator(`#cal-col-${key}`).evaluate((i, v) => { i.value = v; i.dispatchEvent(new Event('change', { bubbles: true })); }, hex);

for (const [n, vp, touch] of [['phone', { width: 390, height: 844 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const page = await browser.newPage({ viewport: vp, hasTouch: touch, isMobile: touch });
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  kept = null;
  await watchPrefs(page);
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1200);
  const before = await chipColour(page, 'Other');
  const btn = page.locator('.cal-legend .cal-colours');
  ok(await btn.isVisible(), `${n}: the event types button beside the calendar switches`);
  await btn.click(); await page.waitForTimeout(250);
  await page.locator('.cal-types-pick[data-part="edit"]').click(); await page.waitForTimeout(250);   // 3 Dec: the colours are in Edit an event type
  const rows = await page.locator('.cal-colour-row').allInnerTexts();
  ok(rows.map((t) => t.trim()).join() === 'Yours,Household,Other,Béré', `${n}: a picker for each calendar (${rows.map((t) => t.trim())})`);
  await pick(page, 'other', '#ff00aa'); await page.waitForTimeout(300);
  ok(JSON.stringify(kept) === JSON.stringify({ other: '#ff00aa' }), `${n}: the pick is saved with your login (${JSON.stringify(kept)})`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  ok(await chipColour(page, 'Other') === 'rgb(255, 0, 170)' && before !== 'rgb(255, 0, 170)', `${n}: Other's chip takes the new colour at once`);
  const ev = page.locator('.cal-event, .cal-pill', { hasText: 'Pub quiz' }).first();
  if (await ev.count()) ok(/255, 0, 170/.test(await ev.evaluate((e) => getComputedStyle(e).getPropertyValue('--cal') + getComputedStyle(e).borderColor + getComputedStyle(e).backgroundColor + (e.querySelector('.dot') ? getComputedStyle(e.querySelector('.dot')).backgroundColor : ''))) || /#ff00aa/i.test(await ev.getAttribute('style') || ''), `${n}: and its events`);
  await page.reload(); await page.waitForTimeout(1200);
  ok(await chipColour(page, 'Other') === 'rgb(255, 0, 170)', `${n}: it comes back on the next visit`);
  await page.locator('.cal-legend .cal-colours').click(); await page.waitForTimeout(250);
  await page.locator('.cal-types-pick[data-part="edit"]').click(); await page.waitForTimeout(250);
  await page.locator('.cal-colours-panel button', { hasText: 'Reset' }).click(); await page.waitForTimeout(300);
  ok(JSON.stringify(kept) === '{}', `${n}: Reset clears your colours`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  ok(await chipColour(page, 'Other') === before, `${n}: and the usual colour is back (${before})`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
