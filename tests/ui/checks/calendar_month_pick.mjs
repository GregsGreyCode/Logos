// Béré, 30 Nov: on a phone a tapped day in the month shows in a pop-up over the month (as Google Calendar does), a tap
// outside closing it (Greg, 2 Dec: with Add, and no Open day); on a desktop the month's ‹ and › stay where they are whatever the month's name. Honours $PORT.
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
  ok(/Today/.test(txt) && /Call Jo/.test(txt) && await pop.locator('.cal-card-add').count() === 1 && !/Open day/.test(txt),
    `phone: with its events and Add, no Open day (${txt.replace(/\n/g, ' | ').slice(0, 120)})`);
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
  await page.locator('.cal-day-popup .cal-card-add').tap(); await page.waitForTimeout(400);
  ok(await page.locator('.cal-day-popup').count() === 0 && await page.isVisible('#cal-f-title'), 'phone: its Add opens the form in its place');
  ok(!errs.length, `phone: no page errors (${errs.join('; ')})`);
  await ctx.close();
}

// Go to a date (Greg, 30 Nov): the picker opens centred under the month's name, inside the screen, on a phone and on a
// desktop; a month picked goes there; in List a day is picked; Escape and a click outside close it.
for (const [n, vp, touch] of [['phone', { width: 390, height: 844 }, true], ['narrow phone', { width: 340, height: 720 }, true],
  ['desktop', { width: 1440, height: 900 }, false], ['desktop 1280', { width: 1280, height: 800 }, false]]) {
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/calendar/month/2026-11-30`); await page.waitForTimeout(1200);
  const btn = page.locator('.cal-title-btn');
  await btn.click(); await page.waitForTimeout(250);
  const [b, j] = [await btn.boundingBox(), await page.locator('.cal-jump').boundingBox()];
  const centred = b && j && Math.abs((j.x + j.width / 2) - (b.x + b.width / 2)) < 2;
  const inside = j && j.x >= 7 && j.x + j.width <= vp.width - 7 && j.y >= b.y + b.height;
  ok(inside && (centred || j.x <= 9 || j.x + j.width >= vp.width - 9), `${n}: the picker opens under the month's name, centred on it, on the screen (${JSON.stringify(b)} ${JSON.stringify(j)})`);
  if (n === 'desktop' || n === 'phone') await page.screenshot({ path: `${OUT}/calendar-jump-${n}.png` });
  ok((await page.locator('.cal-jump .cal-jump-head').innerText()).trim() === '2026' && await page.locator('.cal-jump .cal-jump-cell.on').innerText() === 'Nov',
    `${n}: in Month it offers this year's months, November marked`);
  await page.locator('.cal-jump .cal-jump-cell', { hasText: /^Feb/ }).click(); await page.waitForTimeout(600);
  ok(/February 2026/.test(await page.locator('.cal-title').textContent()) && await page.locator('.cal-jump').count() === 0, `${n}: a month picked goes there and the picker closes`);
  await btn.click(); await page.waitForTimeout(200);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  ok(await page.locator('.cal-jump').count() === 0 && await page.evaluate(() => document.activeElement && document.activeElement.classList.contains('cal-title-btn')),
    `${n}: Escape closes it, back on the month's name`);
  await btn.click(); await page.waitForTimeout(200);
  await page.mouse.click(vp.width / 2, vp.height - 120); await page.waitForTimeout(200);
  ok(await page.locator('.cal-jump').count() === 0 && /February 2026/.test(await page.locator('.cal-title').textContent()), `${n}: a click outside closes it, nothing changed`);
  await page.goto(`${BASE}/#/calendar/list/2026-11-30`); await page.waitForTimeout(1000);
  await page.locator('.cal-title-btn').click(); await page.waitForTimeout(200);
  ok(/November 2026/.test(await page.locator('.cal-jump .cal-jump-head').innerText()) && await page.locator('.cal-jump .cal-jump-days').count() === 1, `${n}: in List it offers the days`);
  await page.locator('.cal-jump [aria-label="Next month"]').click();
  await page.locator('.cal-jump .cal-jump-cell', { hasText: /^17$/ }).click(); await page.waitForTimeout(600);
  ok(/#\/calendar\/list\/2026-12-17/.test(page.url()), `${n}: a day picked starts the list there (${page.url()})`);
  ok(!errs.length, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}

// Desktop: both arrows stay put from month to month (Béré, 30 Nov), hugging the name (Greg, 3 Dec: on the Fold they
// were far apart): the name keeps the width of the year's longest month.
for (const [w, hgt] of [[1280, 800], [1440, 900]]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt } });
  const page = await ctx.newPage();
  const xs = [];
  for (const m of ['2028-05-01', '2027-09-01', '2027-10-01', '2026-07-01', '2026-02-01']) {
    await page.goto(`${BASE}/#/calendar/month/${m}`); await page.waitForTimeout(700);
    const [p, n] = [await page.locator('.cal-nav .cal-step').first().boundingBox(), await page.locator('.cal-nav .cal-step').last().boundingBox()];
    const t = await page.locator('.cal-title').boundingBox();
    xs.push([Math.round(p.x), Math.round(n.x), (await page.locator('.cal-title').innerText()).trim(), Math.round(n.x - (t.x + t.width))]);
  }
  const nx = xs.map(([, b]) => b);
  ok(new Set(xs.map(([a]) => a)).size === 1 && Math.max(...nx) - Math.min(...nx) <= 3 && xs.every(([, , , gap]) => gap >= 0 && gap < 10),
    `${w}: ‹ and › stay put from month to month, hugging the name (${JSON.stringify(xs)})`);
  await ctx.close();
}
await browser.close();
