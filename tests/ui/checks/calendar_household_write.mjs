// Greg, 30 Nov: people in one household may change each other's own calendars themselves on the Calendar screen
// (Béré may write in Greg's). The calendar service says which ones in can_change; here the fake answers as it would
// for a household member: Béré's calendar is in can_change and her events come without read_only. The form then
// offers "Béré's calendar", and her event has Change and Cancel. Phone and desktop. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [n, vp, touch] of [['phone', { width: 390, height: 844 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const sent = [];
  await page.route('**/api/v2/calendar?*', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    d.can_change = ['personal', 'household', 'other', 'bere'];
    d.events = (d.events || []).map(({ read_only, ...e }) => e);
    r.fulfill({ json: d });
  });
  await page.route('**/api/v2/calendar/add', async (r) => { sent.push(JSON.parse(r.request().postData() || '{}')); r.fulfill({ json: { added: {} } }); });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1200);

  const num = page.locator('.cal-day.today .cal-num');
  await (touch ? num.tap() : num.click()); await page.waitForTimeout(350);       // today's card
  const ev = page.locator('.cal-day-popup .cal-event', { hasText: 'Call Jo' }).first();
  await (touch ? ev.tap() : ev.click()); await page.waitForTimeout(300);
  const dlg = page.locator('.cal-panel:not(.cal-day-popup)');
  ok(await dlg.locator('button', { hasText: 'Change' }).count() === 1 && await dlg.locator('button', { hasText: 'Cancel event' }).count() === 1,
    `${n}: an event in Béré's calendar can be changed and cancelled`);
  await dlg.locator('.cal-x').click(); await page.waitForTimeout(200);

  await page.locator('.cal-day-popup .cal-card-add').click(); await page.waitForTimeout(300);
  const opts = await page.$$eval('#cal-f-cal option', (os) => os.map((o) => o.textContent));
  ok(JSON.stringify(opts) === JSON.stringify(['Your calendar', 'Household', 'Other', "Béré's calendar"]), `${n}: the form offers Béré's calendar too (${opts})`);
  await page.fill('#cal-f-title', 'Dinner');
  await page.selectOption('#cal-f-cal', 'bere');
  await page.locator('.cal-form button[type=submit]').click(); await page.waitForTimeout(400);
  ok(sent.length === 1 && sent[0].calendar === 'bere' && sent[0].title === 'Dinner', `${n}: adding to it sends calendar "bere" (${JSON.stringify(sent[0] || {})})`);
  ok(!errs.length, `${n}: no page errors (${errs.join('; ')})`);
  await page.unrouteAll({ behavior: 'ignoreErrors' });     // (the months fetched ahead may still be coming)
  await ctx.close();
}
await browser.close();
