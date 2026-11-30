// Béré, 30 Nov: on a phone a tapped day in the month shows in a pop-up over the month (as Google Calendar does), a tap
// outside closing it; on a desktop the month's ‹ and › stay where they are whatever the month's name. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });

// Phone: the pop-up.
{
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/calendar/month`); await page.waitForTimeout(1200);
  const y0 = await page.evaluate(() => window.scrollY);
  await page.locator('.cal-day.today').tap(); await page.waitForTimeout(400);
  const pop = page.locator('.cal-day-popup');
  ok(await pop.isVisible(), 'phone: a tapped day opens in a pop-up');
  const txt = await pop.innerText();
  ok(/Today/.test(txt) && /Call Jo/.test(txt) && await pop.locator('.cal-side-add').count() === 1 && await pop.locator('a', { hasText: 'Open day' }).count() === 1,
    `phone: with its events, Add and Open day (${txt.replace(/\n/g, ' | ').slice(0, 120)})`);
  ok(Math.abs((await page.evaluate(() => window.scrollY)) - y0) < 2, 'phone: the page under it did not scroll');
  await page.screenshot({ path: `${OUT}/calendar-day-popup-phone.png` });
  await pop.locator('.cal-event', { hasText: 'Call Jo' }).first().tap(); await page.waitForTimeout(400);
  ok(await page.locator('.cal-panel', { hasText: 'Call Jo' }).filter({ hasNot: page.locator('.cal-list') }).count() >= 1, 'phone: a tap on an event opens it over the day');
  await page.locator('.cal-panel .cal-x').last().tap(); await page.waitForTimeout(300);
  ok(await pop.isVisible(), 'phone: closing the event leaves the day');
  await page.mouse.click(195, 60); await page.waitForTimeout(400);        // on the scrim, above the sheet
  ok(await page.locator('.cal-day-popup').count() === 0 && (await page.evaluate(() => location.hash)).startsWith('#/calendar/month'),
    'phone: a tap outside closes it, back on the month');
  ok(!(await page.evaluate(() => document.documentElement.classList.contains('dialog-open'))), 'phone: and the page scrolls again');
  await page.locator('.cal-day.today').tap(); await page.waitForTimeout(300);
  await page.locator('.cal-day-popup .cal-side-add').tap(); await page.waitForTimeout(400);
  ok(await page.locator('.cal-day-popup').count() === 0 && await page.isVisible('#cal-f-title'), 'phone: its Add opens the form in its place');
  ok(!errs.length, `phone: no page errors (${errs.join('; ')})`);
  await ctx.close();
}

// Desktop: the arrows stay put.
for (const [w, hgt] of [[1280, 800], [1440, 900]]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt } });
  const page = await ctx.newPage();
  const xs = [];
  for (const m of ['2028-05-01', '2027-09-01', '2027-10-01', '2026-07-01', '2026-02-01']) {
    await page.goto(`${BASE}/#/calendar/month/${m}`); await page.waitForTimeout(700);
    const [p, n] = [await page.locator('.cal-nav .cal-step').first().boundingBox(), await page.locator('.cal-nav .cal-step').last().boundingBox()];
    xs.push([Math.round(p.x), Math.round(n.x), (await page.locator('.cal-title').innerText()).trim()]);
  }
  ok(new Set(xs.map(([a]) => a)).size === 1 && new Set(xs.map(([, b]) => b)).size === 1, `${w}: ‹ and › stay put from month to month (${JSON.stringify(xs)})`);
  await ctx.close();
}
await browser.close();
