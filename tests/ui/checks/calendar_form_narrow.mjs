// The event form on a narrow phone (6 Dec): at 360px the two date boxes side by side were wider than the
// form, which scrolled sideways on a real phone. On a phone they have less space at their sides; under 350px the start is one line (date, then time) and the end the next;
// the whole date shows and nothing scrolls sideways. A regular phone keeps start and end side by side.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const w of [320, 344, 360, 390]) {
  const page = await (await browser.newContext({ viewport: { width: w, height: 740 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 })).newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/calendar`); await page.waitForSelector('.cal-add'); await page.waitForTimeout(700);
  await page.locator('.cal-add').tap(); await page.waitForSelector('.cal-editor'); await page.waitForTimeout(500);
  const r = await page.evaluate(() => {
    const ed = document.querySelector('.cal-editor'), box = ed.getBoundingClientRect();
    const b = (id) => document.getElementById(id).getBoundingClientRect();
    const d = document.getElementById('cal-f-date');
    return { sideways: [ed, ...ed.querySelectorAll('.fs-body, .cal-form, .cal-when')].some((e) => e.scrollWidth > e.clientWidth + 1),
      past: [...ed.querySelectorAll('input, select, textarea')].some((e) => e.getBoundingClientRect().right > box.right - 8),
      cut: d.scrollWidth > d.clientWidth + 1, dateW: b('cal-f-date').width,
      startOneLine: Math.abs(b('cal-f-date').top - b('cal-f-from').top) < 4, endBelow: b('cal-f-enddate').top > b('cal-f-date').bottom,
      pad: parseFloat(getComputedStyle(d).paddingLeft), room: b('cal-f-date').width - 2 * parseFloat(getComputedStyle(d).paddingLeft),
      sideBySide: Math.abs(b('cal-f-date').top - b('cal-f-enddate').top) < 4 };
  });
  ok(!r.sideways && !r.past, `${w}px: the form does not scroll sideways and no box reaches past it`);
  if (w < 350) {
    ok(r.startOneLine && r.endBelow, `${w}px: the start is one line, date then time, and the end the next`);
    // The box is 129 to 132px wide with the CI runner's fonts (140 or more here): a width of 130 failed there on 7 Dec.
    // What matters is that the date is not cut, which is said on its own; this is only a floor against a squashed box.
    ok(!r.cut, `${w}px: the date is not cut`);
    ok(r.dateW >= 120, `${w}px: the whole date shows (${Math.round(r.dateW)}px)`);
  } else {
    ok(r.sideBySide, `${w}px: start and end stay side by side`);
    // A phone's date box needs about 117px inside its sides (the date and its ⌄, measured on a 360px phone).
    ok(r.pad <= 6 && r.room >= 120, `${w}px: each date box has room for its date (${Math.round(r.room)}px inside)`);
  }
  ok(!errs.length, `${w}px: no page errors (${errs.join('; ').slice(0, 120)})`);
}
await browser.close();
