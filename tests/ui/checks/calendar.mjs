// The Calendar (Béré's request, 27 Nov; a full app, Greg 27 Nov): month, week, day and list on a phone and a desktop,
// colours and switches per calendar, today marked, a day's events, an event in full, adding and changing through
// the person's own agent, one call per range; Home's Month widget, and Home's calendar widgets opening it.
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

// ── Phone ───────────────────────────────────────────────────────────────────────────────────
{
  const { ctx, page, errs, calls, posts } = await open({ width: 412, height: 915 }, true);
  await page.goto(BASE + '#/calendar'); await page.waitForTimeout(1500);
  ok((await page.locator('#screen-name').textContent()) === 'Calendar', 'the top bar names it');
  const cells = await page.locator('.cal-month .cal-day').count();
  ok(cells === 35 || cells === 42 || cells === 28, `a month grid of whole weeks (${cells} days)`);
  ok(await page.locator(`.cal-day.today[data-day="${today}"][aria-current="date"]`).count() === 1, 'today is marked');
  ok(calls.filter((c) => c === calls[0]).length === 1, `one call for the month shown (${calls.join(', ')})`);
  ok(calls.length === 5, `then two months either side, fetched ahead (${calls.length})`);
  const chips = await page.$$eval('.cal-legend .cal-chip:not(.cal-colours)', (els) => els.map((e) => e.textContent.trim()));
  ok(JSON.stringify(chips) === JSON.stringify(['Yours', 'Household', 'Other', 'Béré']), `a switch per calendar, yours first: ${chips}`);
  // A phone's month names the events (Béré, 28 Nov: dots did not say what was on), at most two lines each (Béré,
  // 30 Nov: "Anniv…" said nothing), inside the cell.
  ok(await page.locator('.cal-day.today .cal-pill[data-i]').count() >= 2, 'a phone month shows the day\'s events by name');
  const cut = await page.$$eval('.cal-day.today .cal-pill[data-i]:not(.span)', (els) => els.every((e) => e.getBoundingClientRect().height <= 27 && e.getBoundingClientRect().right <= e.closest('.cal-day').getBoundingClientRect().right + 1));
  ok(cut, 'each on at most two lines, inside its day');
  const lines = await page.$$eval('.cal-day.today .cal-pill[data-i]:not(.span)', (els) => els.map((e) => Math.round(e.getBoundingClientRect().height / 13)));
  ok(lines.some((n) => n === 2), `a longer title goes on to a second line (${lines})`);
  ok(!(await page.locator('.cal-month').innerText()).includes('[object'), 'every event shows its own words');
  // An event over several days is one bar: its title once where it starts in a week, the bar unbroken across the days.
  const barOf = () => page.$$eval('.cal-pill.span', (els) => els.filter((e) => e.title === 'Jo staying').map((e) => {
    const r = e.getBoundingClientRect(); return { day: e.closest('.cal-day').dataset.day, top: Math.round(r.top), left: r.left, right: r.right,
      text: e.innerText.trim(), starts: e.classList.contains('starts'), ends: e.classList.contains('ends'), col: [...e.closest('.cal-month').querySelectorAll('.cal-day')].indexOf(e.closest('.cal-day')) % 7 };
  }));
  const bar = await barOf();
  ok(bar.length >= 2, `a bar over several days is drawn (${bar.length} days)`);
  if (bar.length) {
    ok(bar.filter((b) => b.starts).length <= 1 && bar.filter((b) => b.ends).length <= 1 && bar.slice(1, -1).every((b) => !b.starts && !b.ends), `the bar starts and ends once (${bar.length} days in this month)`);
    ok(bar.every((b, i) => (b.text === 'Jo staying') === (b.starts || b.col === 0 || i === 0)), 'its title where it starts, and again at the start of a week');
    const sameRow = bar.filter((b, i) => i && b.col !== 0).every((b, i) => b.top === bar[bar.indexOf(b) - 1].top);
    ok(sameRow, 'the bar keeps its row through a week');
    const joined = bar.filter((b, i) => i && b.col !== 0).every((b) => Math.abs(b.left - bar[bar.indexOf(b) - 1].right) <= 2);
    ok(joined, 'and no gap between its days');
  }
  ok(await noSideScroll(page), 'nothing wider than the phone');
  const side = await page.locator('.cal-side').innerText();
  ok(side.includes('Call Jo') && side.includes('Rubbish bins'), 'today\'s events under the month');
  await page.screenshot({ path: `${OUT}/calendar-phone-month.png` });

  // A switch hides a calendar, and shows it again.
  await page.locator('.cal-chip', { hasText: 'Household' }).tap(); await page.waitForTimeout(150);
  ok(!(await page.locator('.cal-side').innerText()).includes('Rubbish bins') && (await page.locator('.cal-chip', { hasText: 'Household' }).getAttribute('aria-pressed')) === 'false', 'Household switched off');
  await page.locator('.cal-chip', { hasText: 'Household' }).tap(); await page.waitForTimeout(150);
  ok((await page.locator('.cal-side').innerText()).includes('Rubbish bins'), 'and on again');

  // Someone else's event, in full: seen, not changed.
  await page.locator('.cal-side .cal-event', { hasText: 'Call Jo' }).tap(); await page.waitForTimeout(300);
  const dlg = page.locator('.cal-panel');
  const dtext = await dlg.innerText();
  ok(dtext.includes('When') && (await dlg.locator('.cal-owner').innerText()) === 'Béré\'s calendar' && !/read.only|not change|can see it/i.test(dtext), 'an event in full says whose: "Béré\'s calendar", no read-only wording');
  ok(await dlg.locator('button', { hasText: 'Change' }).count() === 0 && await dlg.locator('button', { hasText: 'Cancel event' }).count() === 0, 'no Change or Cancel on someone else\'s');
  ok((await page.locator('.cal-side .cal-event', { hasText: 'Call Jo' }).locator('.cal-ev-who').innerText()) === 'Béré\'s calendar'
    && (await page.locator('.cal-side .cal-event', { hasText: 'Rubbish bins' }).locator('.cal-ev-who').innerText()) === 'Household', 'the day\'s list says whose the same way');
  // One close: ✕ in the top-right corner, in line with the title, labelled Close; no other Close button.
  const x = await dlg.locator('.cal-x').boundingBox(), pb = await dlg.boundingBox(), tb = await dlg.locator('.cal-panel-title h2').boundingBox();
  ok(x && pb.x + pb.width - (x.x + x.width) < 24 && x.y - pb.y < 30 && Math.abs((x.y + x.height / 2) - (tb.y + tb.height / 2)) < 8 && x.width >= 36,
    `phone: ✕ in the panel's top-right corner, in line with the title (${Math.round(x.x)},${Math.round(x.y)} ${Math.round(x.width)} px)`);
  ok((await dlg.locator('.cal-x').getAttribute('aria-label')) === 'Close' && await dlg.locator('.row button', { hasText: 'Close' }).count() === 0, 'it is labelled Close, and it is the only close');
  await page.screenshot({ path: `${OUT}/calendar-phone-event.png` });
  await dlg.locator('.cal-x').tap(); await page.waitForTimeout(150);
  ok(await page.locator('.cal-panel').count() === 0, '✕ closes it');

  // "Add on <day>" in the day's list: the form, that day filled in, only the calendars you can change.
  const sideAdd = page.locator('.cal-side .cal-side-add');
  ok(/^Add on (\S+ \d+|\d+ \S+)$/.test(await sideAdd.getAttribute('aria-label')) && (await sideAdd.innerText()).trim() === 'Add',
    `the day's list has "Add" (said "Add on <day>") beside its title (${await sideAdd.getAttribute('aria-label')})`);
  await sideAdd.tap(); await page.waitForTimeout(250);
  ok(await page.locator('.cal-form').isVisible() && (await page.inputValue('#cal-f-date')) === today && !(await page.isChecked('#cal-f-allday')), 'it opens the form on that day, not all day');
  const opts = await page.$$eval('#cal-f-cal option', (os) => os.map((o) => o.textContent));
  ok(JSON.stringify(opts) === JSON.stringify(['Your calendar', 'Household', 'Other']), `the form offers only yours, Household and Other (${opts})`);
  // The next hour as of now, not as of when this check started (it can take a minute; an hour may turn meanwhile).
  const from = await page.inputValue('#cal-f-from'), hr = Math.min(new Date().getHours() + 1, 23);
  ok([hr, Math.max(hr - 1, 1)].some((h) => from === `${pad(h)}:00`), `today, it starts at the next hour (${from})`);
  await page.screenshot({ path: `${OUT}/calendar-phone-add-on.png` });
  await page.locator('.cal-panel .cal-x').tap(); await page.waitForTimeout(150);
  ok((await page.evaluate(() => location.hash)).startsWith('#/calendar/month'), 'and the phone stays on the month');
  ok(await page.locator('.cal-day-add').first().isVisible() === false, 'no "+" in the cells on a phone');

  // A repeating one says where to change it.
  await page.locator('.cal-side .cal-event', { hasText: 'Rubbish bins' }).tap(); await page.waitForTimeout(250);
  ok(/repeating event/i.test(await page.locator('.cal-panel').innerText()) && await page.locator('.cal-panel button', { hasText: 'Change' }).count() === 0, 'a repeating event is changed on the phone');
  await page.keyboard.press('Escape'); await page.waitForTimeout(100);

  // Week: the days one under another.
  await page.locator('.cal-views button', { hasText: 'Week' }).tap(); await page.waitForTimeout(600);
  ok(await page.locator('.cal-week .cal-col').count() === 7, 'Week shows seven days');
  ok((await page.evaluate(() => location.hash)).startsWith('#/calendar/week/'), 'the address follows the view');
  const cols = await page.$$eval('.cal-week .cal-col', (els) => els.map((e) => Math.round(e.getBoundingClientRect().left)));
  ok(new Set(cols).size === 1, 'one day under another on a phone');
  ok(await noSideScroll(page), 'the week fits the phone');
  await page.screenshot({ path: `${OUT}/calendar-phone-week.png`, fullPage: true });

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
  await page.locator('.cal-form button[type=submit]').tap(); await page.waitForTimeout(600);
  ok(posts.some((p) => p.startsWith('/api/v2/calendar/add') && p.includes('"title":"Haircut"') && p.includes('"calendar":"personal"') && / 16:00"/.test(p) && / 16:45"/.test(p)),
    `added through the calendar service (${posts.join(' | ')})`);
  ok(await page.locator('.cal-panel').count() === 0 && /Haircut/.test(await page.locator('.cal-note').textContent()), 'the form closes and says so');

  // Your own event can be changed or cancelled.
  await page.goto(BASE + `#/calendar/day/${iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1))}`); await page.waitForTimeout(900);
  await page.locator('.cal-dayview .cal-event', { hasText: 'Dentist' }).tap(); await page.waitForTimeout(250);
  const mine = await page.locator('.cal-panel').innerText();
  ok(mine.includes('Change') && mine.includes('Cancel event') && mine.includes('Map') && mine.includes('Bring the form.'), 'your own event: where (as a Map link), notes, Change and Cancel');
  await page.locator('.cal-panel button', { hasText: 'Change' }).tap(); await page.waitForTimeout(250);
  ok((await page.inputValue('#cal-f-title')) === 'Dentist' && (await page.inputValue('#cal-f-from')) === '10:30', 'Change starts from the event as it is');
  await page.fill('#cal-f-from', '11:00'); await page.fill('#cal-f-to', '11:45');
  await page.locator('.cal-form button[type=submit]').tap(); await page.waitForTimeout(500);
  ok(posts.some((p) => p.startsWith('/api/v2/calendar/update') && p.includes('"id":"personal/dentist.ics"') && / 11:00"/.test(p) && !p.includes('"calendar"')), 'the change is sent for that event, its calendar left as it is');
  // Moving it to Household (Greg, 29 Nov): the calendar can be changed in the form.
  await page.goto(BASE + `#/calendar/day/${iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1))}`); await page.waitForTimeout(900);
  await page.locator('.cal-dayview .cal-event', { hasText: 'Dentist' }).tap(); await page.waitForTimeout(250);
  await page.locator('.cal-panel button', { hasText: 'Change' }).tap(); await page.waitForTimeout(250);
  ok(!(await page.isDisabled('#cal-f-cal')), 'the calendar can be changed when changing an event');
  await page.selectOption('#cal-f-cal', 'household');
  await page.locator('.cal-form button[type=submit]').tap(); await page.waitForTimeout(500);
  ok(posts.some((p) => p.startsWith('/api/v2/calendar/update') && p.includes('"id":"personal/dentist.ics"') && p.includes('"calendar":"household"')), 'moving it to Household sends the new calendar');
  // Share: with no share sheet (this browser), the words are copied and an .ics is offered.
  await page.goto(BASE + `#/calendar/day/${iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1))}`); await page.waitForTimeout(900);
  await page.evaluate(() => { delete Navigator.prototype.share; window.__copied = null; navigator.clipboard.writeText = async (t) => { window.__copied = t; }; });
  await page.locator('.cal-dayview .cal-event', { hasText: 'Dentist' }).tap(); await page.waitForTimeout(250);
  await page.locator('.cal-panel button', { hasText: 'Share' }).tap(); await page.waitForTimeout(300);
  const copied = await page.evaluate(() => window.__copied) || '';
  const ics = await page.locator('.cal-panel a.cal-ics').getAttribute('href').then((u) => u && page.evaluate((u) => fetch(u).then((r) => r.text()), u)).catch(() => '');
  ok(copied.startsWith('Dentist\n') && /10:30/.test(copied), `Share copies the event's words (${JSON.stringify(copied.slice(0, 60))})`);
  ok(/BEGIN:VEVENT/.test(ics) && /SUMMARY:Dentist/.test(ics) && /DTSTART:\d{8}T103000/.test(ics) && /DTEND:\d{8}T\d{6}/.test(ics), 'and offers the event as an .ics file');

  // Earlier and later: a call per new range, kept after that.
  await page.goto(BASE + '#/calendar/month/' + today); await page.waitForTimeout(800);
  const before = calls.slice(), t0 = await page.locator('.cal-title').textContent();
  await page.locator('.cal-step[aria-label="Next month"]').tap(); await page.waitForTimeout(500);
  const shown = calls.slice(before.length);
  // (At most one call: none when that month was fetched ahead already, as on a month's last day, where the check above
  // opened tomorrow, in the next month, and fetched two months either side of it.)
  ok((await page.locator('.cal-title').textContent()) !== t0 && shown.length <= 1 && !shown.some((s) => before.includes(s)), `Later: the next month at once (fetched ahead), at most the one after it asked for (${shown})`);
  await page.locator('.cal-step[aria-label="Previous month"]').tap(); await page.waitForTimeout(400);
  ok((await page.locator('.cal-title').textContent()) === t0, 'Earlier: back again');
  ok(errs.length === 0, `no page errors on the phone ${errs.join(' | ')}`);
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
  ok(await page.locator('.page-band h1', { hasText: 'Calendar' }).isVisible(), 'its title in the band');
  const grid = await page.locator('.cal-month').boundingBox(), side = await page.locator('.cal-side').boundingBox();
  ok(grid && side && side.x > grid.x + grid.width - 2, 'the picked day sits beside the month');
  ok(await page.locator('.cal-day.today .cal-pill').count() >= 2, 'a desktop month shows the events by name');
  ok(await page.locator('.cal-title-btn').isVisible(), 'the month\'s name is the way to go to a date');
  await page.locator('.cal-title-btn').click(); await page.waitForTimeout(200);
  for (let i = 0; i < 1; i++) await page.locator('.cal-jump [aria-label="Next year"]').click();
  await page.locator('.cal-jump .cal-jump-cell', { hasText: /^Mar/ }).click(); await page.waitForTimeout(500);
  // Next year's March, worked out from today (it said "March 2027", which fails from 1 January 2027).
  ok(new RegExp(`March ${new Date().getFullYear() + 1}`).test(await page.locator('.cal-title').textContent()) && await page.locator('.cal-jump').count() === 0, 'a month picked goes there');
  await page.locator('.cal-today').click(); await page.waitForTimeout(400);
  await page.screenshot({ path: `${OUT}/calendar-desk-month.png` });
  await page.locator('.cal-views button', { hasText: 'Week' }).click(); await page.waitForTimeout(600);
  const tops = await page.$$eval('.cal-week .cal-col', (els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
  ok(tops.length === 7 && new Set(tops).size === 1, 'a desktop week: seven columns side by side');
  await page.screenshot({ path: `${OUT}/calendar-desk-week.png` });
  await page.locator('.cal-views button', { hasText: 'Day' }).click(); await page.waitForTimeout(600);
  ok(await page.locator('.cal-dayview').isVisible(), 'Day');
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
  ok((await page.evaluate(() => location.hash)).startsWith(`#/calendar/day/${today}`), 'an event on Home opens its day');
  ok(/Call Jo/.test(await page.locator('.cal-panel').innerText().catch(() => '')), 'with the event open');
  await page.keyboard.press('Escape');
  await page.goto(BASE + '#/home'); await page.waitForTimeout(1200);
  await page.locator('.home-cal .sub-label [data-href]', { hasText: 'Tomorrow' }).tap(); await page.waitForTimeout(900);
  ok(/#\/calendar\/day\/\d{4}-\d\d-\d\d$/.test(await page.evaluate(() => location.hash)) && await page.locator('.cal-dayview').isVisible(), 'Tomorrow opens that day');
  await page.goto(BASE + '#/home'); await page.waitForTimeout(1200);
  await page.locator('.home-coming .home-row[data-href]').first().tap(); await page.waitForTimeout(900);
  ok((await page.evaluate(() => location.hash)).startsWith('#/calendar/day/'), 'a Coming up line opens its day');
  await page.goto(BASE + '#/home'); await page.waitForTimeout(1200);
  await w.locator('.cal-mini-day.today').tap(); await page.waitForTimeout(900);
  ok((await page.evaluate(() => location.hash)) === `#/calendar/day/${today}`, 'a day in the Month widget opens that day');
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
