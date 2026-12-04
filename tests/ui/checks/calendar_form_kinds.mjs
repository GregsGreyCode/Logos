// The Calendar form (30 Nov): an event switches between all-day and timed when changed; a timed event may end
// on a later day ("Ends on"); birthdays are added, changed and removed from the Calendar screen (Whose birthday,
// the date, "Year of birth not known"). The fake answers as for a household member who may change Birthdays.
// Phone and desktop. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const next = (d, n = 1) => { const x = new Date(`${d}T12:00:00`); x.setDate(x.getDate() + n); return x.toISOString().slice(0, 10); };

for (const [n, vp, touch] of [['phone', { width: 390, height: 844 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const sent = [];
  let today = '';
  await page.route('**/api/v2/calendar?*', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    today = d.today;
    d.can_change = ['personal', 'household', 'other', 'birthdays', 'anniversaries'];
    d.calendars = [...(d.calendars || []), { key: 'birthdays', name: 'Birthdays', busy_only: false },
      { key: 'anniversaries', name: 'Anniversaries', busy_only: false }];
    d.events = [...(d.events || []),
      { id: 'personal/trip.ics', calendar: 'personal', title: 'Trip day', start: d.today, end: next(d.today), all_day: true },
      { id: 'other/open-day.ics', calendar: 'other', title: "Allotment open day", start: d.today, end: next(next(d.today)), all_day: true,
        repeats: true, rule: 'yearly' },
      { id: 'personal/mattress.ics', calendar: 'personal', title: 'Turn the mattress', start: d.today, end: next(d.today), all_day: true,
        repeats: true, rule: 'monthly', every: 3 },
      { id: 'birthdays/jo.ics', calendar: 'birthdays', title: "Jo's birthday", start: d.today, end: next(d.today), all_day: true,
        repeats: true, birthday: 'Jo', born: 1990 },
      { id: 'birthdays/kim.ics', calendar: 'birthdays', title: "Kim's birthday", start: d.today, end: next(d.today), all_day: true,
        repeats: true, birthday: 'Kim'  },
      { id: 'anniversaries/wed.ics', calendar: 'anniversaries', title: "Parents' wedding", start: d.today, end: next(d.today), all_day: true,
        repeats: true, anniversary: "Parents' wedding", since: 1986 }];
    r.fulfill({ json: d });
  });
  for (const a of ['add', 'update', 'cancel']) {
    await page.route(`**/api/v2/calendar/${a}`, async (r) => { sent.push([a, JSON.parse(r.request().postData() || '{}')]); r.fulfill({ json: { ok: true } }); });
  }
  const tap = (loc) => (touch ? loc.tap() : loc.click());
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1200);
  // The form: its Cancel, and Discard when it asks (3 Dec: a form sheet); an event's own panel: its ✕.
  const close = async () => {
    if (await page.locator('.cal-editor .fs-cancel').count()) {
      await page.locator('.cal-editor .fs-cancel').last().click(); await page.waitForTimeout(250);
      if (await page.locator('.fs-discard').count()) { await page.locator('.fs-discard button[type=submit]').click(); await page.waitForTimeout(200); }
      return;
    }
    await page.locator('.cal-panel .cal-x[aria-label="Close"]').last().click(); await page.waitForTimeout(200);
  };
  // Today's card over the month (2 Dec): its Add, and its events.
  const openToday = async () => { if (!(await page.locator('.cal-day-popup').count())) { await tap(page.locator('.cal-day.today .cal-num')); await page.waitForTimeout(350); } };
  const dayAdd = async () => { await openToday(); await tap(page.locator('.cal-day-popup .cal-card-add')); };
  const dayEvent = async (text) => { await openToday(); await tap(page.locator('.cal-day-popup .cal-event', { hasText: text }).first()); };

  // 0. A new start time moves the end with it, keeping the length (2 Dec).
  await dayAdd(); await page.waitForTimeout(300);
  await page.fill('#cal-f-from', '11:00'); await page.fill('#cal-f-to', '12:00');
  await page.fill('#cal-f-from', '14:30'); await page.waitForTimeout(100);
  ok(await page.inputValue('#cal-f-to') === '15:30', `${n}: start 11:00 → 14:30 moves the end to 15:30 (${await page.inputValue('#cal-f-to')})`);
  await page.fill('#cal-f-to', '17:00'); await page.fill('#cal-f-from', '15:00'); await page.waitForTimeout(100);
  ok(await page.inputValue('#cal-f-to') === '17:30', `${n}: a 2½-hour event stays 2½ hours (${await page.inputValue('#cal-f-to')})`);
  await page.fill('#cal-f-from', '23:00'); await page.waitForTimeout(100);
  ok(await page.inputValue('#cal-f-to') === '01:30', `${n}: late, it ends after midnight (${await page.inputValue('#cal-f-to')})`);
  await close();

  // 0b. Mira's layout (2 Dec): placeholders, no labels; repeat words from the day; an alert off unless switched on.
  await dayAdd(); await page.waitForTimeout(300);
  ok(await page.getAttribute('#cal-f-title', 'placeholder') === 'Title' && await page.getAttribute('#cal-f-where', 'placeholder') === 'Location'
    && await page.getAttribute('#cal-f-notes', 'placeholder') === 'Notes' && !(await page.isVisible('label[for=cal-f-title] span')),
    `${n}: Title, Location and Notes are placeholders, not labels`);
  const [, mm, dd] = today.split('-').map(Number);
  const yearly = await page.locator('#cal-f-repeat option[value=yearly]').innerText();
  ok(await page.locator('#cal-f-repeat option[value=""]').innerText() === "Don't repeat" && yearly.startsWith('Every year on the ') && yearly.includes(String(dd)),
    `${n}: repeat says "Don't repeat" and "${yearly}"`);
  ok(!(await page.isChecked('#cal-f-alert')) && !(await page.isVisible('.cal-alert-pick')), `${n}: no alert unless switched on`);
  await page.fill('#cal-f-title', 'Dentist');
  await page.locator('#cal-f-alert').check(); await page.waitForTimeout(100);
  ok(await page.isVisible('.cal-alert-pick') && (await page.locator('.cal-alert-toggle').innerText()).includes('30 mins before'), `${n}: switched on, 30 mins before`);
  await tap(page.locator('.cal-alert-chip', { hasText: '1 hour' })); await page.waitForTimeout(100);
  ok((await page.locator('.cal-alert-toggle').innerText()).includes('1 hour before'), `${n}: "1 hour before"`);
  await tap(page.locator('.cal-alert-chip', { hasText: 'Custom' })); await page.waitForTimeout(100);
  ok(await page.inputValue('#cal-f-alert-n') === '5' && (await page.locator('.cal-alert-toggle').innerText()).includes('5 mins before'), `${n}: Custom starts at 5 minutes`);
  await page.fill('#cal-f-alert-n', '2'); await page.selectOption('#cal-f-alert-unit', '60'); await page.waitForTimeout(100);
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [aa, pa] = sent.at(-1) || [];
  ok(aa === 'add' && pa.alert === '120', `${n}: sent with an alert 2 hours before (${JSON.stringify(pa.alert)})`);

  // 0c. A reminder (2 Dec): the switch at the top; a title, a day and time, repeat and the calendar only.
  await dayAdd(); await page.waitForTimeout(300);
  ok(await page.locator('.cal-kind-btn[data-kind=event]').getAttribute('aria-checked') === 'true', `${n}: + opens an event`);
  await tap(page.locator('.cal-kind-btn[data-kind=reminder]')); await page.waitForTimeout(150);
  ok((await page.locator('.cal-panel:not(.cal-day-popup) h2').first().innerText()) === 'Add a reminder' && await page.isVisible('#cal-f-from')
    && !(await page.isVisible('#cal-f-to')) && !(await page.isVisible('#cal-f-enddate')) && !(await page.isVisible('#cal-f-allday'))
    && !(await page.isVisible('#cal-f-where')) && !(await page.isVisible('#cal-f-notes')) && !(await page.isVisible('#cal-f-alert'))
    && await page.isVisible('#cal-f-repeat') && await page.isVisible('#cal-f-cal'),
    `${n}: a reminder has a title, its day and time, repeat and the calendar`);
  const offered = await page.locator('#cal-f-cal option:not([disabled])').evaluateAll((os) => os.map((o) => o.value));
  ok(!offered.includes('birthdays') && !offered.includes('anniversaries') && offered.includes('personal') && offered.includes('household')
    && offered.includes('other'), `${n}: a reminder goes in your calendar, Household or Other, never Birthdays or Anniversaries (${offered})`);
  await page.fill('#cal-f-title', 'Call the school'); await page.fill('#cal-f-from', '09:00');
  await page.selectOption('#cal-f-cal', 'household');
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [ra, rp] = sent.at(-1) || [];
  ok(ra === 'add' && rp.reminder === 'true' && rp.start === `${today} 09:00` && !('end' in rp) && !('energy' in rp) && !('alert' in rp)
    && rp.calendar === 'household', `${n}: sent as a reminder at 09:00 in Household (${JSON.stringify(rp)})`);
  await dayAdd(); await page.waitForTimeout(300);
  await page.selectOption('#cal-f-cal', 'birthdays'); await page.waitForTimeout(100);
  await tap(page.locator('.cal-kind-btn[data-kind=reminder]')); await page.waitForTimeout(150);
  ok(await page.inputValue('#cal-f-cal') === 'personal' && await page.isVisible('#cal-f-from'), `${n}: Birthdays picked, then Reminder: back to your calendar`);
  await tap(page.locator('.cal-kind-btn[data-kind=event]')); await page.waitForTimeout(150);
  ok(await page.isVisible('#cal-f-to') && await page.isVisible('#cal-f-where') && await page.isVisible('#cal-f-alert')
    && (await page.locator('.cal-panel:not(.cal-day-popup) h2').first().innerText()) === 'Add an event', `${n}: back to an event, everything is there again`);
  await close();

  // 0. A new start keeps the event as long as it was (Greg, 4 Dec): the last day and the end time follow.
  await dayAdd(); await page.waitForTimeout(300);
  const val = (id) => page.inputValue(id);
  await page.fill('#cal-f-date', next(today, 5));
  ok(await val('#cal-f-enddate') === next(today, 5), `${n}: one day stays one day: a later start takes the end day with it`);
  await page.fill('#cal-f-date', next(today, 3));
  ok(await val('#cal-f-enddate') === next(today, 3), `${n}: and an earlier start too`);
  await page.fill('#cal-f-enddate', next(today, 5));
  await page.fill('#cal-f-date', next(today, 1));
  ok(await val('#cal-f-enddate') === next(today, 3), `${n}: two days longer stays two days longer (start two days earlier, end two days earlier)`);
  await page.fill('#cal-f-from', '10:00'); await page.fill('#cal-f-to', '12:00');
  await page.fill('#cal-f-from', '15:30');
  ok(await val('#cal-f-to') === '17:30' && await val('#cal-f-enddate') === next(today, 3), `${n}: over several days the end time moves by as much as the start (${await val('#cal-f-to')})`);
  await page.fill('#cal-f-to', '22:00'); await page.fill('#cal-f-from', '18:30');
  ok(await val('#cal-f-to') === '01:00' && await val('#cal-f-enddate') === next(today, 4), `${n}: past midnight it ends the day after (${await val('#cal-f-enddate')} ${await val('#cal-f-to')})`);
  await page.fill('#cal-f-enddate', next(today, 1)); await page.fill('#cal-f-from', '09:00'); await page.fill('#cal-f-to', '10:00');
  await page.fill('#cal-f-from', '13:00');
  ok(await val('#cal-f-to') === '14:00' && await val('#cal-f-enddate') === next(today, 1), `${n}: on one day an hour stays an hour`);
  await close();

  // 1. A timed event over several days.
  await dayAdd(); await page.waitForTimeout(300);
  ok(await page.isVisible('#cal-f-enddate') && (await page.getAttribute('#cal-f-enddate', 'aria-label')) === 'Ends on',
    `${n}: a timed event has "Ends on"`);
  await page.fill('#cal-f-title', 'Weekend away');
  await page.fill('#cal-f-from', '14:00'); await page.fill('#cal-f-to', '18:00');
  await page.fill('#cal-f-enddate', next(today, 2));
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [a1, p1] = sent.at(-1) || [];
  ok(a1 === 'add' && p1.start === `${today} 14:00` && p1.end === `${next(today, 2)} 18:00`, `${n}: it is sent from ${today} 14:00 to two days later at 18:00 (${JSON.stringify(p1)})`);

  // 2. An all-day event given times.
  await dayEvent('Trip day'); await page.waitForTimeout(300);
  await page.locator('.cal-panel:not(.cal-day-popup) button', { hasText: /^Change$/ }).click(); await page.waitForTimeout(300);
  ok(!(await page.isDisabled('#cal-f-allday')) && await page.isChecked('#cal-f-allday'), `${n}: "All day" can be unticked when changing`);
  await page.locator('#cal-f-allday').uncheck(); await page.waitForTimeout(100);
  ok(await page.isVisible('#cal-f-from') && (await page.inputValue('#cal-f-enddate')) === today, `${n}: times show, ending the same day`);
  await page.fill('#cal-f-from', '10:00'); await page.fill('#cal-f-to', '11:30');
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [a2, p2] = sent.at(-1) || [];
  ok(a2 === 'update' && p2.id === 'personal/trip.ics' && p2.start === `${today} 10:00` && p2.end === `${today} 11:30`, `${n}: sent as timed (${JSON.stringify(p2)})`);

  // 2b. Any event in any calendar can repeat every month or every year (1 Dec): a new one, and one changed.
  ok(a1 === 'add' && !('repeat' in p1) && !('alert' in p1), `${n}: an event that does not repeat sends no repeat, no alert`);
  await dayAdd(); await page.waitForTimeout(300);
  await page.selectOption('#cal-f-cal', 'other'); await page.waitForTimeout(100);
  ok(await page.isVisible('#cal-f-repeat') && !(await page.isVisible('.cal-repeat-note')), `${n}: the form has Repeats, nothing said until one is picked`);
  await page.fill('#cal-f-title', 'Wedding anniversary dinner'); await page.locator('#cal-f-allday').check();
  const weekly = await page.locator('#cal-f-repeat option[value=weekly]').innerText();
  ok(/^Every week on (Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day$/.test(weekly), `${n}: repeat offers "${weekly}"`);
  await page.selectOption('#cal-f-repeat', 'yearly'); await page.waitForTimeout(100);
  ok(!(await page.isVisible('.cal-repeat-note')), `${n}: a new one says nothing of changing it on a phone`);
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [ar1, pr1] = sent.at(-1) || [];
  ok(ar1 === 'add' && pr1.calendar === 'other' && pr1.repeat === 'yearly', `${n}: sent every year, in Other (${JSON.stringify(pr1)})`);
  await dayEvent('Trip day'); await page.waitForTimeout(300);
  await page.locator('.cal-panel:not(.cal-day-popup) button', { hasText: /^Change$/ }).click(); await page.waitForTimeout(300);
  await page.selectOption('#cal-f-repeat', 'monthly');
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [ar2, pr2] = sent.at(-1) || [];
  ok(ar2 === 'update' && pr2.id === 'personal/trip.ics' && pr2.repeat === 'monthly', `${n}: a one-off event changed to every month (${JSON.stringify(pr2)})`);

  // 2c. A repeating event is changed or cancelled here, as a whole (2 Dec: one made two days long by mistake).
  await dayEvent("Allotment open day"); await page.waitForTimeout(300);
  const nd = page.locator('.cal-panel:not(.cal-day-popup)').last();
  ok(await nd.locator('button', { hasText: /^Change$/ }).isVisible() && await nd.locator('button', { hasText: /^Cancel event$/ }).isVisible()
    && !/on your phone/i.test(await nd.innerText()) && /Every year/.test(await nd.innerText()),
    `${n}: a repeating event has Change and Cancel, says Every year, and nothing about a phone`);
  await nd.locator('button', { hasText: /^Change$/ }).click(); await page.waitForTimeout(300);
  ok(await page.inputValue('#cal-f-repeat') === 'yearly' && await page.isVisible('.cal-repeat-note'),
    `${n}: its form says Every year, and that a change is made to every one`);
  await page.fill('#cal-f-enddate', today); await page.waitForTimeout(100);
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [an, pn] = sent.at(-1) || [];
  ok(an === 'update' && pn.id === 'other/open-day.ics' && pn.occurrence === today && !('repeat' in pn) && pn.start === today && pn.end === today,
    `${n}: sent for the series, from the one opened, its rule kept (${JSON.stringify(pn)})`);
  await dayEvent("Allotment open day"); await page.waitForTimeout(300);
  await page.locator('.cal-panel:not(.cal-day-popup)').last().locator('button', { hasText: /^Change$/ }).click(); await page.waitForTimeout(300);
  await page.selectOption('#cal-f-repeat', ''); await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  ok((sent.at(-1) || [])[1].repeat === 'none', `${n}: Don't repeat stops the series`);
  // 2d. Custom (4 Dec): every so many days, weeks, months or years. One every 3 months opens as that, not "Every month".
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  await dayEvent('Turn the mattress'); await page.waitForTimeout(300);
  const md = page.locator('.cal-panel:not(.cal-day-popup)').last();
  ok(/Every 3 months/.test(await md.innerText()), `${n}: an event every 3 months says so`);
  await md.locator('button', { hasText: /^Change$/ }).click(); await page.waitForTimeout(300);
  ok(await page.inputValue('#cal-f-repeat') === 'custom' && await page.inputValue('#cal-f-every-n') === '3'
    && await page.inputValue('#cal-f-every-unit') === 'monthly' && await page.isVisible('.cal-every'),
    `${n}: its form opens on Custom: every 3 months`);
  await page.fill('#cal-f-title', '🛏 Turn the mattress');
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const pm = (sent.at(-1) || [])[1];
  ok(pm.title === '🛏 Turn the mattress' && !('repeat' in pm) && !('every' in pm), `${n}: a new title leaves its rule alone (${JSON.stringify(pm)})`);
  await dayEvent('Turn the mattress'); await page.waitForTimeout(300);
  await page.locator('.cal-panel:not(.cal-day-popup)').last().locator('button', { hasText: /^Change$/ }).click(); await page.waitForTimeout(300);
  await page.fill('#cal-f-every-n', '6'); await page.selectOption('#cal-f-every-unit', 'weekly');
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const pm2 = (sent.at(-1) || [])[1];
  ok(pm2.repeat === 'weekly' && pm2.every === '6', `${n}: changed to every 6 weeks (${JSON.stringify(pm2)})`);
  for (let i = 0; i < 4 && await page.locator('.cal-layer').count(); i++) { await page.keyboard.press('Escape'); await page.waitForTimeout(300); }
  await page.locator('.cal-add').first().click(); await page.waitForTimeout(300);
  ok(!(await page.isVisible('.cal-every')), `${n}: a new event shows no "every" until Custom is picked`);
  await page.fill('#cal-f-title', 'Water the cactus');
  await page.selectOption('#cal-f-repeat', 'custom'); await page.waitForTimeout(100);
  ok(await page.isVisible('#cal-f-every-n') && await page.isVisible('#cal-f-every-unit'), `${n}: Custom asks every how many of what`);
  await page.fill('#cal-f-every-n', '10'); await page.selectOption('#cal-f-every-unit', 'daily');
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [aw, pw] = sent.at(-1) || [];
  ok(aw === 'add' && pw.repeat === 'daily' && pw.every === '10', `${n}: added every 10 days (${JSON.stringify(pw)})`);
  await dayEvent("Allotment open day"); await page.waitForTimeout(300);
  await page.locator('.cal-panel:not(.cal-day-popup)').last().locator('button', { hasText: /^Cancel event$/ }).click(); await page.waitForTimeout(300);
  ok(await page.getByText(/every time it repeats/).isVisible(),
    `${n}: cancelling says it goes every time it repeats`);
  await page.locator('button', { hasText: /^Cancel them all$/ }).click(); await page.waitForTimeout(400);
  ok((sent.at(-1) || [])[0] === 'cancel' && (sent.at(-1) || [])[1].id === 'other/open-day.ics', `${n}: and the series is cancelled`);

  // 3. A birthday added from the Calendar screen.
  await dayAdd(); await page.waitForTimeout(300);
  await page.selectOption('#cal-f-cal', 'birthdays'); await page.waitForTimeout(100);
  ok((await page.locator('label[for=cal-f-title]').innerText()).startsWith('Whose birthday') && !(await page.isVisible('#cal-f-allday'))
    && !(await page.isVisible('#cal-f-where')) && await page.isVisible('#cal-f-noyear') && !(await page.isVisible('#cal-f-repeat')),
    `${n}: Birthdays asks whose, the date and whether the year is known (no Repeats: every year already)`);
  await page.fill('#cal-f-title', 'Sam'); await page.fill('#cal-f-date', '2026-06-03'); await page.locator('#cal-f-noyear').check();
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [a3, p3] = sent.at(-1) || [];
  ok(a3 === 'add' && p3.calendar === 'birthdays' && p3.title === 'Sam' && p3.start === '06-03', `${n}: sent as a birthday without a year (${JSON.stringify(p3)})`);

  // 4. A birthday changed and removed.
  await dayEvent("Jo's birthday"); await page.waitForTimeout(300);
  const dlg = page.locator('.cal-panel:not(.cal-day-popup)');
  ok(await dlg.locator('button', { hasText: /^Change$/ }).count() === 1 && await dlg.locator('button', { hasText: 'Remove birthday' }).count() === 1
    && !/change it on your phone/i.test(await dlg.innerText()), `${n}: a birthday has Change and Remove birthday`);
  // 30 Nov: a birthday with its year shows the date of birth in full and the age that day.
  const facts = await dlg.locator('.cal-facts').innerText();
  const born = new Date(1990, Number(today.slice(5, 7)) - 1, Number(today.slice(8, 10))).toLocaleDateString([], { day: 'numeric', month: 'long', year: 'numeric' });
  ok(facts.includes(born) && facts.includes(`${Number(today.slice(0, 4)) - 1990} that day`), `${n}: it says when Jo was born and how old that day (${facts.replace(/\n/g, ' | ')})`);
  await dlg.locator('button', { hasText: /^Change$/ }).click(); await page.waitForTimeout(300);
  ok((await page.inputValue('#cal-f-title')) === 'Jo' && (await page.inputValue('#cal-f-date')) === `1990-${today.slice(5)}` && await page.isDisabled('#cal-f-cal')
    && !(await page.isChecked('#cal-f-noyear')), `${n}: its form has the name, the date of birth and Birthdays only`);
  await page.fill('#cal-f-title', 'Jo M');
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [a4, p4] = sent.at(-1) || [];
  ok(a4 === 'update' && p4.id === 'birthdays/jo.ics' && p4.title === 'Jo M' && p4.start === `1990-${today.slice(5)}` && !p4.calendar, `${n}: changed as a birthday (${JSON.stringify(p4)})`);
  await dayEvent("Jo's birthday"); await page.waitForTimeout(300);
  await page.locator('.cal-panel:not(.cal-day-popup) button', { hasText: 'Remove birthday' }).click(); await page.waitForTimeout(300);
  const yes = page.locator('button', { hasText: /^Remove birthday$/ }).last();
  await yes.click(); await page.waitForTimeout(400);
  ok((sent.at(-1) || [])[0] === 'cancel' && sent.at(-1)[1].id === 'birthdays/jo.ics', `${n}: and removed`);

  await dayEvent("Kim's birthday"); await page.waitForTimeout(300);
  const kim = await page.locator('.cal-panel:not(.cal-day-popup) .cal-facts').innerText();
  ok(!/Born|Age|that day/.test(kim) && /Every year/.test(kim), `${n}: without a year, no date of birth or age (${kim.replace(/\n/g, ' | ')})`);
  await close();

  // 5. Anniversaries (30 Nov): their own calendar; "Since" and "years", never "Born".
  await dayEvent("Parents' wedding"); await page.waitForTimeout(300);
  const wed = await page.locator('.cal-panel:not(.cal-day-popup) .cal-facts').innerText();
  const years = Number(today.slice(0, 4)) - 1986;
  ok(/Since/.test(wed) && wed.includes('1986') && wed.includes(`${years} years that day`) && !/Born|Age/.test(wed) && /Anniversaries/.test(wed)
    && await page.locator('.cal-panel:not(.cal-day-popup) button', { hasText: 'Remove anniversary' }).count() === 1, `${n}: an anniversary says since when and how many years (${wed.replace(/\n/g, ' | ')})`);
  await page.locator('.cal-panel:not(.cal-day-popup) button', { hasText: /^Change$/ }).click(); await page.waitForTimeout(300);
  ok((await page.locator('label[for=cal-f-title]').innerText()).startsWith('What anniversary') && await page.isDisabled('#cal-f-cal')
    && (await page.inputValue('#cal-f-date')) === `1986-${today.slice(5)}`, `${n}: its form says what anniversary, from 1986, Anniversaries only`);
  await close();
  await dayAdd(); await page.waitForTimeout(300);
  await page.selectOption('#cal-f-cal', 'anniversaries'); await page.waitForTimeout(100);
  ok((await page.locator('label[for=cal-f-noyear]').innerText()).includes('Year not known') && !(await page.isVisible('#cal-f-where')),
    `${n}: adding one asks what, the date and whether the year is known`);
  await page.fill('#cal-f-title', 'Our wedding'); await page.fill('#cal-f-date', '2019-07-06');
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
  const [a5, p5] = sent.at(-1) || [];
  ok(a5 === 'add' && p5.calendar === 'anniversaries' && p5.title === 'Our wedding' && p5.start === '2019-07-06', `${n}: sent to Anniversaries (${JSON.stringify(p5)})`);
  ok(/“Our wedding” is in Anniversaries/.test(await page.locator('.cal-note').innerText()), `${n}: and said so`);

  // An ordinary event is never offered Birthdays when changed.
  await dayEvent('Trip day'); await page.waitForTimeout(300);
  await page.locator('.cal-panel:not(.cal-day-popup) button', { hasText: /^Change$/ }).click(); await page.waitForTimeout(300);
  const opts = await page.$$eval('#cal-f-cal option', (os) => os.map((o) => o.value));
  ok(!opts.includes('birthdays') && !opts.includes('anniversaries'), `${n}: changing an event never offers Birthdays or Anniversaries (${opts})`);
  await close();
  ok(!errs.length, `${n}: no page errors (${errs.join('; ')})`);
  await page.unrouteAll({ behavior: 'ignoreErrors' });     // (the months fetched ahead may still be coming)
  await ctx.close();
}
await browser.close();
