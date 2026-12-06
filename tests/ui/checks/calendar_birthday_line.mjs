// A birthday in a phone's month (4-5 Dec: "🎂 Sam" is short, but with a name of four words the cake stood alone on
// its line and the name was cut on the next). At 360 and 390 px: in the month a birthday is the first name and
// then the cake ("Sam 🎂"), going on over the second line when the name is long, the cake beside its last line; the month runs from
// edge to edge of the screen (6 Dec). In List and a day's sheet the whole name shows, wrapping as any title; opened, it is there in
// full. Home's lines are one line as before. A desktop is as it was: the whole title in the month. The names are
// made up. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2];
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const next = (d, n = 1) => { const x = new Date(`${d}T12:00:00`); x.setDate(x.getDate() + n); return x.toISOString().slice(0, 10); };
const NAME = 'Alexandrina Marigold Van Der Bergstrom', TITLE = `🎂 ${NAME}`, SHORT = 'Bo Li';

// How many lines the words of an element take (the ones that show: lines past a "…" are not counted), and whether
// it is cut with "…".
const lines = (loc) => loc.evaluate((el) => {
  const r = document.createRange(); r.selectNodeContents(el); const box = el.getBoundingClientRect();
  const tops = new Set([...r.getClientRects()].filter((x) => x.width > 0 && x.top < box.bottom - 1).map((x) => Math.round(x.top)));
  return { n: tops.size, cut: el.scrollWidth > el.clientWidth + 1, text: el.innerText.trim() };
});

for (const [n, vp, touch] of [['phone-360', { width: 360, height: 800 }, true], ['phone-390', { width: 390, height: 844 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  let day = '';
  await page.route('**/api/v2/calendar?*', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    day = next(d.today);
    d.calendars = [...(d.calendars || []), { key: 'birthdays', name: 'Birthdays', busy_only: false }];
    d.events = [...(d.events || []),
      { id: 'birthdays/long.ics', calendar: 'birthdays', title: TITLE, start: day, end: next(day), all_day: true, repeats: true, birthday: NAME, born: 1990 },
      { id: 'birthdays/short.ics', calendar: 'birthdays', title: `🎂 ${SHORT}`, start: day, end: next(day), all_day: true, repeats: true, birthday: SHORT }];
    r.fulfill({ json: d });
  });
  const bday = { start: '', all_day: true, title: TITLE, calendar: 'birthdays' };
  await page.route('**/api/v2/home', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    if (d.today && d.today.events) d.today.events.push({ ...bday, start: next(d.today.date) });
    r.fulfill({ json: d });
  });
  await page.route('**/api/v2/home/coming*', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    if (d.events) d.events.unshift({ ...bday, start: d.from || next(new Date().toISOString().slice(0, 10)) });
    r.fulfill({ json: d });
  });

  // The month
  await page.goto(`${BASE}/#/calendar/month`); await page.waitForTimeout(1500);
  await page.goto(`${BASE}/#/calendar/month/${day}`); await page.waitForTimeout(1200);
  const pill = page.locator(`.cal-day[data-day="${day}"] .cal-pill`, { hasText: 'Alexandrina' }).first();
  const m = await lines(pill);
  if (touch) {
    // The name's own lines (5 Dec: the cake is beside the name; with CI's wider emoji it had gone to a third line,
    // which was cut). A cake as wide as a colour emoji is tried too, since the machine may have no emoji font.
    const nm = await lines(pill.locator('.cal-bday-name'));
    ok(nm.n === 2, `${n} month: the long first name goes over two lines (${nm.n})`);
    const cakeIn = () => pill.evaluate((el) => { const c = el.querySelector('.cal-bday-cake'), p = el.getBoundingClientRect(), r = c && c.getBoundingClientRect();
      return !!r && r.width > 0 && r.left >= p.left - 0.5 && r.right <= p.right + 0.5 && r.top >= p.top - 0.5 && r.bottom <= p.bottom + 0.5; });
    ok(await cakeIn(), `${n} month: the cake shows, inside the pill`);
    await page.addStyleTag({ content: '.cal-bday-cake { min-width: 15px; }' });
    const wide = await lines(pill.locator('.cal-bday-name'));
    ok(wide.n <= 2 && (await cakeIn()), `${n} month: with a wide cake, the name is on two lines at most and the cake still shows (${wide.n})`);
    await page.evaluate(() => document.querySelectorAll('style').forEach((x) => { if (x.textContent.includes('min-width: 15px')) x.remove(); }));
    const short = await lines(page.locator(`.cal-day[data-day="${day}"] .cal-pill`, { hasText: 'Bo' }).first());
    ok(short.n === 1 && !short.cut, `${n} month: a short birthday is whole on one line ("${short.text}")`);
    const edge = await page.locator('.cal-month').evaluate((el) => { const r = el.getBoundingClientRect(); return [r.left, innerWidth - r.right]; });
    ok(edge.every((x) => Math.abs(x) < 0.5), `${n} month: from edge to edge of the screen (${edge.map(Math.round)})`);
    ok(m.text.replace(/\s+/g, ' ') === 'Alexandrina 🎂', `${n} month: the first name, then the cake ("${m.text}")`);
    ok(short.text.replace(/\s+/g, ' ') === 'Bo 🎂', `${n} month: a short one too ("${short.text}")`);
    ok((await pill.getAttribute('title')) === TITLE, `${n} month: the whole name is still its title`);
  } else {
    ok(m.text === TITLE, `${n} month: the whole title, as before ("${m.text}")`);
  }
  await page.screenshot({ path: `${OUT}/calendar-birthday-${n}-month.png` });

  // A day's sheet (a phone) or card (a desktop)
  await page.goto(`${BASE}/#/calendar/day/${day}`); await page.waitForTimeout(1200);
  const row = page.locator('.cal-day-popup .cal-event', { hasText: 'Alexandrina' }).locator('.cal-ev-title');
  const dl = await lines(row);
  ok(dl.text === TITLE, `${n} day: the whole title is in the page ("${dl.text}")`);
  if (touch) {
    const other = await lines(page.locator('.cal-day-popup .cal-event', { hasText: 'Parents' }).locator('.cal-ev-title'));
    ok(other.n > 1 && !other.cut, `${n} day: another long event still wraps, nothing cut (${other.n} lines)`);
  }
  await page.screenshot({ path: `${OUT}/calendar-birthday-${n}-day.png` });
  // Opened: the name in full, on as many lines as it needs
  await page.locator('.cal-day-popup .cal-event', { hasText: 'Alexandrina' }).click(); await page.waitForTimeout(400);
  const head = page.locator('.cal-panel:not(.cal-day-popup) h2');
  const hl = await lines(head);
  ok(hl.text === TITLE && !hl.cut, `${n} opened: the name in full, not cut ("${hl.text}")`);
  await page.screenshot({ path: `${OUT}/calendar-birthday-${n}-opened.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(150);
  await page.keyboard.press('Escape'); await page.waitForTimeout(150);

  // List
  await page.goto(`${BASE}/#/calendar/list/${day}`); await page.waitForTimeout(1200);
  const li = page.locator('.cal-agenda .cal-event', { hasText: 'Alexandrina' }).first().locator('.cal-ev-title');
  const ll = await lines(li);
  ok(!ll.cut, `${n} list: the whole name shows, nothing cut (${ll.n} lines)`);
  ok(ll.text === TITLE, `${n} list: the whole title is in the page ("${ll.text}")`);
  const sl = await lines(page.locator('.cal-agenda .cal-event', { hasText: SHORT }).first().locator('.cal-ev-title'));
  ok(sl.n === 1 && !sl.cut, `${n} list: a short birthday is whole on its line`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n} list: nothing wider than the screen`);
  await page.locator('.cal-agenda .cal-event', { hasText: 'Alexandrina' }).first().scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/calendar-birthday-${n}-list.png` });

  // Home: Today and tomorrow, Coming up
  if (touch) {
    await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1800);
    const rows = page.locator('.home-row', { hasText: 'Alexandrina' });
    const count = await rows.count();
    ok(count > 0, `${n} Home: the birthday is listed (${count})`);
    for (let i = 0; i < count; i++) {
      if (!(await rows.nth(i).isVisible())) continue;
      const hl2 = await lines(rows.nth(i).locator('.home-title'));
      ok(hl2.n === 1, `${n} Home line ${i + 1}: one line (${hl2.n})`);
    }
    if (count) await rows.first().scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${OUT}/calendar-birthday-${n}-home.png` });
  }
  ok(errs.length === 0, `${n}: no script errors${errs.length ? ' (' + errs.join('; ') + ')' : ''}`);
  await ctx.close();
}
await browser.close();
