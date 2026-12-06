// The Calendar (a household request, 27 Nov; a full app, 27 Nov): month and list on a phone and a desktop (2 Dec:
// no Week or Day; a day opens in a card over the month), colours and switches per calendar, today marked, a
// day's events, an event in full, adding and changing through the person's own agent, one call per range; Home's
// Month widget, and Home's calendar widgets opening it.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2];
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const pad = (n) => String(n).padStart(2, '0');
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const now = new Date(), today = iso(now);

async function open(viewport, mobile, { widgets } = {}) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  const errs = [], calls = [], posts = [];
  page.on('pageerror', (e) => errs.push(e.message));
  page.on('request', (r) => {
    const u = new URL(r.url());
    if (u.pathname === '/api/v2/calendar') calls.push(u.search);
    if (r.method() === 'POST' && u.pathname.startsWith('/api/v2/calendar/')) posts.push(`${u.pathname} ${r.postData() || ''}`);
  });
  if (widgets) {               // Home with the calendar widgets on it
    await page.route('**/api/v2/me', async (route) => {
      const res = await route.fetch(); const me = await res.json();
      me.prefs = { ...me.prefs, widgets };
      route.fulfill({ response: res, json: me });
    });
  }
  return { ctx, page, errs, calls, posts };
}
const noSideScroll = (page) => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
const CARD = '.cal-day-popup', EVENT = '.cal-panel:not(.cal-day-popup)';
// A day's card: a tap on the day's number (not on one of its events).
const openDay = async (page, key) => { await page.locator(`.cal-day[data-day="${key}"] .cal-num`).tap(); await page.waitForTimeout(350); };
const tomorrow = iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1));

// ── Phone ───────────────────────────────────────────────────────────────────────────────────
{
  const { ctx, page, errs, calls, posts } = await open({ width: 412, height: 915 }, true);
  await page.goto(BASE + '#/calendar'); await page.waitForTimeout(1500);
  ok((await page.locator('#screen-name').textContent()) === 'Calendar', 'the top bar names it');
  const cells = await page.locator('.cal-month .cal-day').count();
  ok(cells === 35 || cells === 42 || cells === 28, `a month grid of whole weeks (${cells} days)`);
  ok(await page.locator(`.cal-day.today[data-day="${today}"][aria-current="date"]`).count() === 1, 'today is marked');
  ok(calls.filter((c) => c === calls[0]).length === 1, `one call for the month shown (${calls.join(', ')})`);
  ok(calls.length === 13, `then six months either side, fetched ahead (${calls.length})`);
  const chips = await page.$$eval('.cal-legend .cal-chip:not(.cal-colours)', (els) => els.map((e) => e.textContent.trim()));
  ok(JSON.stringify(chips) === JSON.stringify(['Yours', 'Household', 'Other', 'Béla']), `a switch per calendar, yours first: ${chips}`);
  // A phone's month names the events (28 Nov: dots did not say what was on), at most two lines each (Béla,
  // 30 Nov: "Anniv…" said nothing), inside the cell.
  ok(await page.locator('.cal-day.today .cal-pill[data-i]').count() >= 2, 'a phone month shows the day\'s events by name');
  const cut = await page.$$eval('.cal-day.today .cal-pill[data-i]:not(.span)', (els) => els.every((e) => e.getBoundingClientRect().height <= 27 && e.getBoundingClientRect().right <= e.closest('.cal-day').getBoundingClientRect().right + 1));
  ok(cut, 'each on at most two lines, inside its day');
  const lines = await page.$$eval('.cal-day.today .cal-pill[data-i]:not(.span)', (els) => els.map((e) => Math.round(e.getBoundingClientRect().height / 13)));
  ok(lines.some((n) => n === 2), `a longer title goes on to a second line (${lines})`);
  ok(!(await page.locator('.cal-month').innerText()).includes('[object'), 'every event shows its own words');
  // An event over several days is one bar: its title once where it starts in a week, the bar unbroken across the days.
  // (one element per week row: calendar_bars.mjs checks it in full)
  const bar = await page.$$eval('.cal-pill.span', (els) => els.filter((e) => e.title === 'Jo staying').map((e) => ({ text: e.innerText.trim(), starts: e.classList.contains('starts'), ends: e.classList.contains('ends') })));
  ok(bar.length >= 1 && bar.every((b) => b.text === 'Jo staying'), `a bar over several days is drawn, its title once a row (${bar.length} rows)`);
  ok(bar.filter((b) => b.starts).length <= 1 && bar.filter((b) => b.ends).length <= 1, 'the bar starts and ends once');
  ok(await noSideScroll(page), 'nothing wider than the phone');
  ok(await page.locator('.cal-side').count() === 0, 'no list of the day under the month: a day opens over it');
  await page.screenshot({ path: `${OUT}/calendar-phone-month.png` });
  await openDay(page, today);
  const side = await page.locator(CARD).innerText();
  ok(side.includes('Call Jo') && side.includes('Rubbish bins'), 'today\'s events in its card');
  await page.locator(`${CARD} .cal-x[aria-label="Close"]`).tap(); await page.waitForTimeout(200);

  // A switch hides a calendar, and shows it again.
  await page.locator('.cal-chip', { hasText: 'Household' }).tap(); await page.waitForTimeout(150);
  ok(!(await page.locator('.cal-day.today').innerText()).includes('Rubbish') && (await page.locator('.cal-chip', { hasText: 'Household' }).getAttribute('aria-pressed')) === 'false', 'Household switched off');
  await page.locator('.cal-chip', { hasText: 'Household' }).tap(); await page.waitForTimeout(150);
  ok((await page.locator('.cal-day.today').innerText()).includes('Rubbish'), 'and on again');

  // Someone else's event, in full: seen, not changed.
  await openDay(page, today);
  await page.locator(`${CARD} .cal-event`, { hasText: 'Call Jo' }).tap(); await page.waitForTimeout(300);
  const dlg = page.locator(EVENT);
  const dtext = await dlg.innerText();
  ok(dtext.includes('When') && (await dlg.locator('.cal-owner').innerText()) === 'Béla\'s calendar' && !/read.only|not change|can see it/i.test(dtext), 'an event in full says whose: "Béla\'s calendar", no read-only wording');
  ok(await dlg.locator('button', { hasText: 'Change' }).count() === 0 && await dlg.locator('button', { hasText: 'Cancel event' }).count() === 0, 'no Change or Cancel on someone else\'s');
  ok((await page.locator(`${CARD} .cal-event`, { hasText: 'Call Jo' }).locator('.cal-ev-who').innerText()) === 'Béla\'s calendar'
    && (await page.locator(`${CARD} .cal-event`, { hasText: 'Rubbish bins' }).locator('.cal-ev-who').innerText()) === 'Household', 'the day\'s card says whose the same way');
  // One close: ✕ in the top-right corner, in line with the title, labelled Close; no other Close button.
  const x = await dlg.locator('.cal-x').boundingBox(), pb = await dlg.boundingBox(), tb = await dlg.locator('.cal-panel-title h2').boundingBox();
  ok(x && pb.x + pb.width - (x.x + x.width) < 24 && x.y - pb.y < 30 && Math.abs((x.y + x.height / 2) - (tb.y + tb.height / 2)) < 8 && x.width >= 36,
    `phone: ✕ in the panel's top-right corner, in line with the title (${Math.round(x.x)},${Math.round(x.y)} ${Math.round(x.width)} px)`);
  ok((await dlg.locator('.cal-x').getAttribute('aria-label')) === 'Close' && await dlg.locator('.row button', { hasText: 'Close' }).count() === 0, 'it is labelled Close, and it is the only close');
  await page.screenshot({ path: `${OUT}/calendar-phone-event.png` });
  await dlg.locator('.cal-x').tap(); await page.waitForTimeout(150);
  ok(await page.locator(EVENT).count() === 0 && await page.locator(CARD).isVisible(), '✕ closes it, back on the day');

  // "Add on <day>" in the day's card: the form, that day filled in, only the calendars you can change.
  const sideAdd = page.locator(`${CARD} .cal-card-add`);
  ok(/^Add on (\S+ \d+|\d+ \S+)$/.test(await sideAdd.getAttribute('aria-label')) && (await sideAdd.innerText()).trim() === 'Add',
    `the day's card has "Add" (said "Add on <day>") (${await sideAdd.getAttribute('aria-label')})`);
  await sideAdd.tap(); await page.waitForTimeout(250);
  ok(await page.locator('.cal-form').isVisible() && (await page.inputValue('#cal-f-date')) === today && !(await page.isChecked('#cal-f-allday')), 'it opens the form on that day, not all day');
  const opts = await page.$$eval('#cal-f-cal option', (os) => os.map((o) => o.textContent));
  ok(JSON.stringify(opts) === JSON.stringify(['Your calendar', 'Household', 'Other']), `the form offers only yours, Household and Other (${opts})`);
  // The next hour as of now, not as of when this check started (it can take a minute; an hour may turn meanwhile).
  const from = await page.inputValue('#cal-f-from'), hr = Math.min(new Date().getHours() + 1, 23);
  ok([hr, Math.max(hr - 1, 1)].some((h) => from === `${pad(h)}:00`), `today, it starts at the next hour (${from})`);
  await page.screenshot({ path: `${OUT}/calendar-phone-add-on.png` });
  await page.locator('.cal-editor .fs-cancel').tap(); await page.waitForTimeout(150);
  ok((await page.evaluate(() => location.hash)).startsWith('#/calendar/month'), 'and the phone stays on the month');
  ok(await page.locator('.cal-day-add').first().isVisible() === false, 'no "+" in the cells on a phone');

  // A repeating one is changed right here, on the phone too (2 Dec: "change it on your phone" said on a phone).
  await openDay(page, today);
  await page.locator(`${CARD} .cal-event`, { hasText: 'Rubbish bins' }).tap(); await page.waitForTimeout(250);
  ok(!/on your phone/i.test(await page.locator(EVENT).innerText()) && await page.locator(`${EVENT} button`, { hasText: 'Change' }).count() === 1, 'a repeating event has Change, and no word of another phone');
  await page.keyboard.press('Escape'); await page.waitForTimeout(100);
  await page.keyboard.press('Escape'); await page.waitForTimeout(100);

  // Month and List only (2 Dec); an old week's address is the month.
  ok(JSON.stringify(await page.$$eval('.cal-views button', (els) => els.map((e) => e.textContent.trim()))) === '["Month","List"]', 'the views are Month and List');
  await page.goto(BASE + `#/calendar/week/${today}`); await page.waitForTimeout(800);
  ok((await page.evaluate(() => location.hash)).startsWith('#/calendar/month/') && await page.locator('.cal-month').isVisible(), 'an old Week address opens the month');

  // List: only the days with something on.
  await page.locator('.cal-views button', { hasText: 'List' }).tap(); await page.waitForTimeout(600);
  const listText = await page.locator('.cal-agenda').innerText();
  ok(listText.includes('Weekend away') && listText.includes('Team dinner') && await page.locator('.cal-agenda .none').count() === 0, 'List: what is coming, day by day');

  // Add one: through your own agent, to your calendar.
  await page.locator('.cal-add').tap(); await page.waitForTimeout(300);
  ok(await page.locator('.cal-form').isVisible(), 'Add opens the form');
  await page.fill('#cal-f-title', 'Haircut');
  await page.fill('#cal-f-from', '16:00'); await page.fill('#cal-f-to', '16:45');
  await page.screenshot({ path: `${OUT}/calendar-phone-add.png` });
  await page.locator('.cal-editor .fs-save').tap(); await page.waitForTimeout(600);
  ok(posts.some((p) => p.startsWith('/api/v2/calendar/add') && p.includes('"title":"Haircut"') && p.includes('"calendar":"personal"') && / 16:00"/.test(p) && / 16:45"/.test(p)),
    `added through the calendar service (${posts.join(' | ')})`);
  ok(await page.locator('.cal-panel').count() === 0 && /Haircut/.test(await page.locator('.cal-note').textContent()), 'the form closes and says so');

  // Your own event can be changed or cancelled (a day's address opens the month with that day's card).
  await page.goto(BASE + `#/calendar/day/${tomorrow}`); await page.waitForTimeout(900);
  ok((await page.evaluate(() => location.hash)) === `#/calendar/month/${tomorrow}` && await page.locator(CARD).isVisible(), 'an old Day address opens the month, that day\'s card open');
  await page.locator(`${CARD} .cal-event`, { hasText: 'Dentist' }).tap(); await page.waitForTimeout(250);
  const mine = await page.locator(EVENT).innerText();
  ok(mine.includes('Change') && mine.includes('Cancel event') && mine.includes('Map') && mine.includes('Bring the form.'), 'your own event: where (as a Map link), notes, Change and Cancel');
  await page.locator(`${EVENT} button`, { hasText: 'Change' }).tap(); await page.waitForTimeout(250);
  ok((await page.inputValue('#cal-f-title')) === 'Dentist' && (await page.inputValue('#cal-f-from')) === '10:30', 'Change starts from the event as it is');
  await page.fill('#cal-f-from', '11:00'); await page.fill('#cal-f-to', '11:45');
  await page.locator('.cal-editor .fs-save').tap(); await page.waitForTimeout(500);
  ok(posts.some((p) => p.startsWith('/api/v2/calendar/update') && p.includes('"id":"personal/dentist.ics"') && / 11:00"/.test(p) && !p.includes('"calendar"')), 'the change is sent for that event, its calendar left as it is');
  // Moving it to Household (29 Nov): the calendar can be changed in the form.
  await page.goto(BASE + `#/calendar/day/${tomorrow}`); await page.waitForTimeout(900);
  await page.locator(`${CARD} .cal-event`, { hasText: 'Dentist' }).tap(); await page.waitForTimeout(250);
  await page.locator(`${EVENT} button`, { hasText: 'Change' }).tap(); await page.waitForTimeout(250);
  ok(!(await page.isDisabled('#cal-f-cal')), 'the calendar can be changed when changing an event');
  await page.selectOption('#cal-f-cal', 'household');
  await page.locator('.cal-editor .fs-save').tap(); await page.waitForTimeout(500);
  ok(posts.some((p) => p.startsWith('/api/v2/calendar/update') && p.includes('"id":"personal/dentist.ics"') && p.includes('"calendar":"household"')), 'moving it to Household sends the new calendar');
  // Share: with no share sheet (this browser), the words are copied and an .ics is offered.
  await page.goto(BASE + `#/calendar/day/${tomorrow}`); await page.waitForTimeout(900);
  await page.evaluate(() => { delete Navigator.prototype.share; window.__copied = null; navigator.clipboard.writeText = async (t) => { window.__copied = t; }; });
  await page.locator(`${CARD} .cal-event`, { hasText: 'Dentist' }).tap(); await page.waitForTimeout(250);
  await page.locator(`${EVENT} button`, { hasText: 'Share' }).tap(); await page.waitForTimeout(300);
  const copied = await page.evaluate(() => window.__copied) || '';
  const ics = await page.locator('.cal-panel a.cal-ics').getAttribute('href').then((u) => u && page.evaluate((u) => fetch(u).then((r) => r.text()), u)).catch(() => '');
  ok(copied.startsWith('Dentist\n') && /10:30/.test(copied), `Share copies the event's words (${JSON.stringify(copied.slice(0, 60))})`);
  ok(/BEGIN:VEVENT/.test(ics) && /SUMMARY:Dentist/.test(ics) && /DTSTART:\d{8}T103000/.test(ics) && /DTEND:\d{8}T\d{6}/.test(ics), 'and offers the event as an .ics file');

  // Earlier and later: a call per new range, kept after that.
  await page.goto(BASE + '#/calendar/list/' + today); await page.waitForTimeout(300);
  await page.goto(BASE + '#/calendar/month/' + today); await page.waitForTimeout(800);
  const before = calls.slice(), t0 = await page.locator('.cal-title').textContent();
  await page.locator('.cal-step[aria-label="Next month"]').tap(); await page.waitForTimeout(500);
  const shown = calls.slice(before.length);
  // (At most one call: the month six on, now in the window kept ahead; none when it was fetched already.)
  ok((await page.locator('.cal-title').textContent()) !== t0 && shown.length <= 1 && !shown.some((s) => before.includes(s)), `Later: the next month at once (fetched ahead), at most the one six on asked for (${shown})`);
  await page.locator('.cal-step[aria-label="Previous month"]').tap(); await page.waitForTimeout(400);
  ok((await page.locator('.cal-title').textContent()) === t0, 'Earlier: back again');
  ok(errs.length === 0, `no page errors on the phone ${errs.join(' | ')}`);
  await ctx.close();
}

// ── Phone: the month from edge to edge of the screen (6 Dec, a person asked) ────────────────────────────────
// At 320, 360 and 412 wide the month starts at the screen's left edge and ends at its right one, with no side
// border or rounded corner there; its seven days are as wide as each other, the weekday names over them; nothing
// in a day (its number, an event, a bar over several days) is outside the screen or its day's padding; the rows
// over the month keep the page's 16px; nothing spills sideways. At 600 wide it is as it was: inside the page, bordered.
for (const w of [320, 360, 412]) {
  const { ctx, page, errs } = await open({ width: w, height: 800 }, true);
  await page.goto(BASE + '#/calendar'); await page.waitForTimeout(1500);
  const m = await page.evaluate(() => {
    const box = (e) => e.getBoundingClientRect(), month = document.querySelector('.cal-month'), r = box(month), cs = getComputedStyle(month);
    const days = [...month.querySelectorAll('.cal-day')], week = days.slice(0, 7).map(box), dows = [...month.querySelectorAll('.cal-dow')].map(box);
    const inside = (sel) => [...month.querySelectorAll(sel)].every((e) => { const b = box(e); return b.width === 0 || (b.left >= 0 && b.right <= innerWidth); });
    // Words in the first and the last day of a week keep off the screen's edge: the day's own padding, and the event's.
    const off = days.filter((d, i) => i % 7 === 0 || i % 7 === 6).flatMap((d) => [...d.querySelectorAll('.cal-num, .cal-pill:not(.span):not(.gap):not(.lane)')].map((e) => {
      const b = box(e); return b.width ? Math.min(b.left, innerWidth - b.right) : 9; }));
    const views = box(document.querySelector('.cal-views'));
    return { left: r.left, right: r.right, vw: innerWidth, side: [cs.borderLeftWidth, cs.borderRightWidth], radius: cs.borderTopLeftRadius,
      widths: week.map((b) => b.width), first: week[0].left, last: week[6].right,
      dows: dows.length === 7 && dows.every((b, i) => Math.abs(b.left - week[i].left) <= 1 && Math.abs(b.right - week[i].right) <= 1),
      inside: inside('.cal-day, .cal-dow, .cal-pill, .cal-num'), off: Math.min(9, ...off), views: [views.left, innerWidth - views.right],
      spill: document.documentElement.scrollWidth > innerWidth };
  });
  ok(Math.abs(m.left) < 0.5 && Math.abs(m.right - m.vw) < 0.5, `${w}: the month runs from edge to edge of the screen (${m.left} to ${m.right} of ${m.vw})`);
  ok(m.side.every((x) => x === '0px') && m.radius === '0px', `${w}: no side borders, square corners (${m.side}, ${m.radius})`);
  ok(Math.max(...m.widths) - Math.min(...m.widths) <= 1 && Math.abs(m.first) < 0.5 && Math.abs(m.last - m.vw) < 0.5,
    `${w}: seven days of one width, the first at the left edge and the last at the right (${m.widths.map((x) => Math.round(x * 10) / 10)})`);
  ok(m.dows, `${w}: the weekday names are over their days`);
  ok(m.inside, `${w}: every day, number and event is inside the screen`);
  ok(m.off >= 2, `${w}: words in the first and last day keep off the screen's edge (${m.off}px)`);
  ok(m.views.every((x) => Math.abs(x - 16) <= 1), `${w}: Month · List keeps the page's 16px a side (${m.views})`);
  ok(!m.spill, `${w}: nothing spills sideways`);
  ok(errs.length === 0, `${w}: no script errors (${errs.join('; ')})`);
  await page.screenshot({ path: `${OUT}/calendar-edge-${w}.png` });
  if (w !== 320) {
    await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; document.documentElement.dataset.mode = 'light'; });
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${OUT}/calendar-edge-${w}-light.png` });
  }
  await ctx.close();
}
{
  const { ctx, page } = await open({ width: 600, height: 900 }, true);
  await page.goto(BASE + '#/calendar'); await page.waitForTimeout(1500);
  const m = await page.locator('.cal-month').evaluate((el) => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return { left: r.left, right: innerWidth - r.right, border: cs.borderLeftWidth, radius: parseFloat(cs.borderTopLeftRadius) }; });
  ok(m.left >= 12 && m.right >= 12 && m.border === '1px' && m.radius > 0, `600 wide: the month is inside the page, bordered and rounded, as before (${m.left}, ${m.right})`);
  await ctx.close();
}

// ── Desktop ─────────────────────────────────────────────────────────────────────────────────
{
  const { ctx, page, errs, calls } = await open({ width: 1440, height: 900 }, false);
  await page.goto(BASE + '#/home'); await page.waitForTimeout(1200);
  const link = page.locator('.nav-links a[data-view="calendar"]');
  ok(await link.isVisible() && (await link.innerText()).trim() === 'Calendar', 'Calendar in the side menu');
  await link.click(); await page.waitForTimeout(1200);
  ok((await link.getAttribute('aria-current')) === 'page', 'and lit while open');
  // (3 Dec: the side menu names the screen, so the band starts with the month; "Calendar" for a screen reader)
  ok(await page.locator('.page-band h1', { hasText: 'Calendar' }).count() === 1 && await page.locator('.page-band .cal-title').isVisible(), 'the band names it for a screen reader, the month shown');
  const grid = await page.locator('.cal-month').boundingBox(), band = await page.locator('.cal-body').boundingBox();
  ok(grid && band && grid.width >= band.width - 2 && await page.locator('.cal-side').count() === 0, `the month has the whole width, nothing beside it (${grid && Math.round(grid.width)} of ${band && Math.round(band.width)})`);
  ok(await page.locator('.cal-day.today .cal-pill').count() >= 2, 'a desktop month shows the events by name');
  ok(await page.locator('.cal-title-btn').isVisible(), 'the month\'s name is the way to go to a date');
  await page.locator('.cal-title-btn').click(); await page.waitForTimeout(200);
  for (let i = 0; i < 1; i++) await page.locator('.cal-jump [aria-label="Next year"]').click();
  await page.locator('.cal-jump .cal-jump-cell', { hasText: /^Mar/ }).click(); await page.waitForTimeout(500);
  // Next year's March, worked out from today (it said "March 2027", which fails from 1 January 2027).
  ok(new RegExp(`March ${new Date().getFullYear() + 1}`).test(await page.locator('.cal-title').textContent()) && await page.locator('.cal-jump').count() === 0, 'a month picked goes there');
  await page.locator('.cal-today').click(); await page.waitForTimeout(400);
  await page.screenshot({ path: `${OUT}/calendar-desk-month.png` });
  await page.locator('.cal-views button', { hasText: 'List' }).click(); await page.waitForTimeout(600);
  ok(await page.locator('.cal-agenda').isVisible() && (await page.evaluate(() => location.hash)).startsWith('#/calendar/list/'), 'List, the address following');
  await page.screenshot({ path: `${OUT}/calendar-desk-list.png` });
  // Light theme too.
  await page.evaluate(() => { document.documentElement.dataset.theme = 'light'; document.documentElement.dataset.mode = 'light'; });
  await page.locator('.cal-views button', { hasText: 'Month' }).click(); await page.waitForTimeout(600);
  await page.screenshot({ path: `${OUT}/calendar-desk-light.png` });
  ok(await noSideScroll(page), 'nothing wider than the window');
  ok(new Set(calls).size === calls.length, `one call per range (${calls.length})`);
  ok(errs.length === 0, `no page errors on the desktop ${errs.join(' | ')}`);
  await ctx.close();
}

// ── Home: the Month widget, and Today / Coming up opening the Calendar ───────────────────────────
{
  const { ctx, page, errs } = await open({ width: 412, height: 915 }, true, { widgets: ['month', 'calendar', 'coming'] });
  await page.goto(BASE + '#/home'); await page.waitForTimeout(1800);
  const w = page.locator('.home-month');
  ok(await w.isVisible(), 'the Month widget is on Home');
  ok(await w.locator(`.cal-mini-day.today[aria-current="date"]`).count() === 1 && (await w.innerText()).includes('Call Jo'), 'this month small, today marked, today\'s events under it');
  ok(await noSideScroll(page), 'Home still fits the phone');
  await page.screenshot({ path: `${OUT}/calendar-home-phone.png`, fullPage: true });
  ok((await page.locator('.home-coming h2 a').getAttribute('href')) === '#/calendar/list', 'Coming up\'s title opens the Calendar');
  await page.locator('.home-cal .home-row[data-href]', { hasText: 'Call Jo' }).tap(); await page.waitForTimeout(1300);
  ok((await page.evaluate(() => location.hash)).startsWith(`#/calendar/month/${today}`) && await page.locator(CARD).isVisible(), 'an event on Home opens its day over the month');
  ok(/Call Jo/.test(await page.locator(EVENT).innerText().catch(() => '')), 'with the event open');
  await page.keyboard.press('Escape');
  await page.goto(BASE + '#/home'); await page.waitForTimeout(1200);
  await page.locator('.home-cal .sub-label [data-href]', { hasText: 'Tomorrow' }).tap(); await page.waitForTimeout(900);
  ok((await page.evaluate(() => location.hash)) === `#/calendar/month/${tomorrow}` && await page.locator(CARD).isVisible(), 'Tomorrow opens that day');
  await page.goto(BASE + '#/home'); await page.waitForTimeout(1200);
  await page.locator('.home-coming .home-row[data-href]').first().tap(); await page.waitForTimeout(900);
  ok((await page.evaluate(() => location.hash)).startsWith('#/calendar/month/') && await page.locator(CARD).isVisible(), 'a Coming up line opens its day');
  await page.goto(BASE + '#/home'); await page.waitForTimeout(1200);
  await w.locator('.cal-mini-day.today').tap(); await page.waitForTimeout(900);
  ok((await page.evaluate(() => location.hash)) === `#/calendar/month/${today}` && await page.locator(CARD).isVisible(), 'a day in the Month widget opens that day');
  // 4 Dec: an event type's dot was grey in Coming up. It is the type's own colour, and a colour you picked wins.
  await page.route('**/api/v2/home/coming', (route) => route.fulfill({ json: { date: today, calendars: { 'x-sport-1': 'Sport', household: 'Household' },
    listed: [{ key: 'household', name: 'Household' }, { key: 'x-sport-1', name: 'Sport', extra: true, colour: '#ff0000', mine: true }, { key: 'x-new-2', name: 'Made later', extra: true, colour: '#00aa00', mine: true }],
    from: tomorrow,
    events: [{ start: `${today} 20:00`, end: `${tomorrow} 02:00`, title: 'Night shift', calendar: 'household' }, { start: `${tomorrow} 10:00`, title: 'Run', calendar: 'x-sport-1' }, { start: `${tomorrow} 11:00`, title: 'New kind', calendar: 'x-new-2' }, { start: `${tomorrow} 12:00`, title: 'Bins', calendar: 'household' }] } }));
  await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.includes('/home/coming')) localStorage.removeItem(k); });   // not the answer kept from before
  await page.goto(BASE + '#/home'); await page.reload(); await page.waitForTimeout(1800);
  const dotOf = (t) => page.locator('.home-coming .home-row', { hasText: t }).locator('.dot').evaluate((el) => getComputedStyle(el).backgroundColor).catch(() => '');
  const grey = await page.evaluate(() => { const el = document.body.appendChild(Object.assign(document.createElement('span'), { className: 'dot' })); const c = getComputedStyle(el).backgroundColor; el.remove(); return c; });
  ok(await dotOf('Run') === 'rgb(255, 0, 0)', `Coming up: an event type's dot is its own colour (${await dotOf('Run')})`);
  ok(await dotOf('New kind') === 'rgb(0, 170, 0)', `and so is one made later (${await dotOf('New kind')})`);
  const firstLine = (await page.locator('.home-coming .home-row').first().innerText()).replace(/\s+/g, ' ');
  const tmr = new Date(`${tomorrow}T12:00:00`).toLocaleDateString([], { weekday: 'short', day: 'numeric' });
  ok(firstLine.includes('Night shift') && firstLine.startsWith(tmr) && !firstLine.includes('20:00'), `Coming up starts tomorrow; an event under way is on that day, without its start time ("${firstLine}")`);
  ok(![grey, ''].includes(await dotOf('Bins')), `Household keeps its colour (${await dotOf('Bins')})`);
  ok(errs.length === 0, `no page errors on Home ${errs.join(' | ')}`);
  await ctx.close();
}
{
  const { ctx, page, errs } = await open({ width: 1440, height: 900 }, false, { widgets: ['weather', 'month', 'calendar', 'coming'] });
  await page.goto(BASE + '#/home'); await page.waitForTimeout(1800);
  ok(await page.locator('.home-month .cal-mini').isVisible(), 'the Month widget on a desktop Home');
  await page.screenshot({ path: `${OUT}/calendar-home-desk.png` });
  ok(errs.length === 0, `no page errors on the desktop Home ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
