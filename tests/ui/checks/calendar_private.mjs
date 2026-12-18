// Private events (the "Private" tick): in the Add and Edit pop-up only for an event in your own calendar (never Household,
// Other, Birthdays or an event type); its owner sees it with a small lock and can open, change and untick it; another
// signed-in person is given a "Busy" block with the time only (the server answers that way: tests/unit/test_calendar_private.py),
// which shows as "Busy", opens to no title and has no Change or Cancel; Home shows no title for it. Phone and desktop.
// The stand-in serves one person, so the two views are the same page answered two ways. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const TITLE = 'Surprise party for Béla';

for (const who of ['owner', 'other']) for (const [n, vp, touch] of [['phone', { width: 390, height: 844 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const tag = `${who} ${n}`;
  const ctx = await browser.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const sent = [];
  let answers = [];
  await page.route('**/api/v2/calendar?*', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    answers.push(JSON.stringify(d));
    d.calendars.push({ key: 'birthdays', name: 'Birthdays', busy_only: false }, { key: 'training', name: 'Training', busy_only: false, extra: true, colour: '#0ea5e9', mine: true });
    d.can_change = [...d.can_change, 'birthdays', 'training'];
    if (d.today >= d.start && d.today <= d.end) {
      if (who === 'owner') d.events.push({ id: 'personal/party.ics', calendar: 'personal', title: TITLE, start: `${d.today} 19:00`, end: `${d.today} 20:00`,
        all_day: false, location: 'Example Clinic', notes: 'Hide the cake', repeats: false, private: true });
      else d.busy = [{ who: 'Béla', busy_from: `${d.today} 19:00`, busy_until: `${d.today} 20:00` }];
    }
    r.fulfill({ json: d });
  });
  // The service says "private" back when it kept it: the stand-in does too, unless this run plays an older service that does not.
  let older = false;
  await page.route('**/api/v2/calendar/add', async (r) => { const b = JSON.parse(r.request().postData() || '{}'); sent.push(['add', b]); r.fulfill({ json: { added: b.private === 'true' && !older ? { private: true } : {} } }); });
  await page.route('**/api/v2/calendar/update', async (r) => { const b = JSON.parse(r.request().postData() || '{}'); sent.push(['update', b]); r.fulfill({ json: { updated: b.private === 'true' && !older ? { private: true } : {} } }); });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1200);
  const tap = async (loc) => { await (touch ? loc.tap() : loc.click()); };

  const num = page.locator('.cal-day.today .cal-num');
  const popup = page.locator('.cal-day-popup');
  const openDay = async () => { if (!(await popup.isVisible().catch(() => false))) { await tap(num); await page.waitForTimeout(350); } };
  await openDay();
  if (who === 'owner') {
    const row = popup.locator('.cal-event', { hasText: TITLE }).first();
    ok(await row.locator('.cal-ev-lock').count() === 1, `${tag}: its owner sees the event with a lock`);
    await page.screenshot({ path: `${OUT}/private-owner-day-${n}.png` });
    await tap(row); await page.waitForTimeout(300);
    const dlg = page.locator('.cal-panel:not(.cal-day-popup)');
    const text = await dlg.textContent();
    ok(/Private/.test(text) && text.includes(TITLE) && text.includes('Example Clinic'), `${tag}: it opens in full and says it is private`);
    ok(await dlg.locator('button', { hasText: 'Change' }).count() === 1 && await dlg.locator('button', { hasText: 'Cancel event' }).count() === 1, `${tag}: its owner can change and cancel it`);
    await dlg.locator('button', { hasText: 'Change' }).click(); await page.waitForTimeout(400);
    const ed = page.locator('.cal-editor');
    ok(await ed.locator('#cal-f-private').isVisible() && await ed.locator('#cal-f-private').isChecked(), `${tag}: Edit offers the tick, ticked`);
    await ed.locator('label[for="cal-f-private"]').click(); await page.waitForTimeout(150);
    ok(!(await ed.locator('#cal-f-private').isChecked()), `${tag}: it can be unticked`);
    await ed.locator('.fs-save').click(); await page.waitForTimeout(400);
    ok(sent.length === 1 && sent[0][0] === 'update' && sent[0][1].private === 'false' && sent[0][1].id === 'personal/party.ics', `${tag}: unticking sends private false (${JSON.stringify(sent[0] || {})})`);
    sent.length = 0;
    // moving it to Household: not private there; the tick goes and the change says so
    await openDay();
    await tap(popup.locator('.cal-event', { hasText: TITLE }).first()); await page.waitForTimeout(300);
    await page.locator('.cal-panel:not(.cal-day-popup) button', { hasText: 'Change' }).click(); await page.waitForTimeout(400);
    await page.selectOption('#cal-f-cal', 'household'); await page.waitForTimeout(150);
    ok(!(await page.locator('#cal-f-private').isVisible()), `${tag}: no tick once Household is picked`);
    await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
    const askBox = page.locator('dialog[open], .ask-layer').filter({ hasText: 'Make it public?' });
    ok(await askBox.count() > 0 && /This makes it visible to everyone who sees/.test(await askBox.first().textContent()), `${tag}: moving it asks first ("This makes it visible to everyone who sees ...")`);
    ok(sent.length === 0, `${tag}: nothing is sent while it asks`);
    await askBox.locator('.ask-no').first().click(); await page.waitForTimeout(300);
    ok(sent.length === 0 && await page.locator('.cal-editor').isVisible(), `${tag}: "Cancel" leaves it as it is and the form open`);
    await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
    await page.locator('dialog[open], .ask-layer').filter({ hasText: 'Make it public?' }).locator('button[type=submit]').first().click(); await page.waitForTimeout(400);
    ok(sent.length === 1 && sent[0][1].calendar === 'household' && sent[0][1].private === 'false', `${tag}: after a yes, moving it to Household says it is no longer private (${JSON.stringify(sent[0] || {})})`);
    sent.length = 0;

    // Add: the tick only for your own calendar
    await openDay();
    await popup.locator('.cal-card-add').click(); await page.waitForTimeout(400);
    const tick = page.locator('#cal-f-private');
    ok(await tick.isVisible() && !(await tick.isChecked()), `${tag}: Add offers the tick, not ticked, in your own calendar`);
    for (const key of ['household', 'other', 'birthdays', 'training']) {
      await page.selectOption('#cal-f-cal', key); await page.waitForTimeout(120);
      ok(!(await tick.isVisible()), `${tag}: no tick in ${key}`);
    }
    await page.selectOption('#cal-f-cal', 'personal'); await page.waitForTimeout(120);
    ok(await tick.isVisible(), `${tag}: the tick is back in your own calendar`);
    // the few words: the ⓘ opens them in place and the pop-up stays where it is
    const scroller = await page.locator('.cal-editor').evaluate((el) => { let x = el; while (x && x.scrollHeight <= x.clientHeight + 1) x = x.parentElement; return !!x; });
    const before = await page.evaluate(() => [...document.querySelectorAll('.cal-editor, .cal-editor *')].map((e) => e.scrollTop).join(','));
    await page.locator('.cal-private-line .st-info').click(); await page.waitForTimeout(200);
    ok(/Others see only that you are busy/.test(await page.locator('.cal-editor').textContent()), `${tag}: the ⓘ says "Others see only that you are busy"`);
    ok(await page.evaluate(() => [...document.querySelectorAll('.cal-editor, .cal-editor *')].map((e) => e.scrollTop).join(',')) === before, `${tag}: the pop-up keeps its place (${scroller ? 'scrolls' : 'fits'})`);
    await page.fill('#cal-f-title', 'Therapy');
    await page.locator('label[for="cal-f-private"]').click(); await page.waitForTimeout(150);
    await page.screenshot({ path: `${OUT}/private-add-${n}.png` });
    await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
    ok(sent.length === 1 && sent[0][0] === 'add' && sent[0][1].calendar === 'personal' && sent[0][1].private === 'true', `${tag}: adding with the tick sends private true (${JSON.stringify(sent[0] || {})})`);
    sent.length = 0;
    await openDay();
    await popup.locator('.cal-card-add').click(); await page.waitForTimeout(400);
    await page.fill('#cal-f-title', 'Dentist');
    await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(400);
    ok(sent.length === 1 && sent[0][1].private === undefined, `${tag}: without the tick nothing about it is sent (${JSON.stringify(sent[0] || {})})`);
    // an older service saves without Private: the screen says so, and does not pretend
    older = true;
    await openDay();
    await popup.locator('.cal-card-add').click(); await page.waitForTimeout(400);
    await page.fill('#cal-f-title', 'Therapy 2');
    await page.locator('label[for="cal-f-private"]').click(); await page.waitForTimeout(150);
    await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(500);
    ok(/NOT private/.test(await page.locator('body').innerText()), `${tag}: when the answer does not say private, the screen says it is not`);
    older = false; sent.length = 0;
    // a reminder has no tick
    await openDay();
    await popup.locator('.cal-card-add').click(); await page.waitForTimeout(400);
    await page.locator('.cal-editor [data-kind="reminder"]').click(); await page.waitForTimeout(150);
    ok(!(await page.locator('#cal-f-private').isVisible()), `${tag}: no tick on a reminder`);
  } else {
    const row = popup.locator('.cal-event.busy').first();
    ok(await row.count() === 1 && /Busy/.test(await row.textContent()) && !(await row.textContent()).includes('Surprise'), `${tag}: another person sees "Busy" with no title`);
    ok(await popup.locator('.cal-ev-lock').count() === 0, `${tag}: no lock for them`);
    await page.screenshot({ path: `${OUT}/private-other-day-${n}.png` });
    await tap(row); await page.waitForTimeout(300);
    const dlg = page.locator('.cal-panel:not(.cal-day-popup)');
    const text = await dlg.textContent();
    ok(/Busy/.test(text) && !/Surprise|Example Clinic|cake/.test(text), `${tag}: it opens to the time only`);
    ok(await dlg.locator('button', { hasText: /Change|Cancel event|Share|Directions/ }).count() === 0, `${tag}: no Change, Cancel, Share or Directions`);
    await dlg.locator('.cal-x').click(); await page.waitForTimeout(200);
    ok(!/Surprise|Example Clinic|cake/.test(await page.locator('body').innerText()), `${tag}: the screen has no title, place or note anywhere`);
    ok(answers.every((a) => !/Surprise|Example Clinic|cake/.test(a)), `${tag}: the answers the screen got hold none either`);
    // Home
    await page.route('**/api/v2/home/coming', (r) => r.fulfill({ json: { date: '2026-01-01', from: '2026-01-02', events: [], calendars: {}, listed: [] } }));
    await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1500);
    ok(!/Surprise|Example Clinic|cake/.test(await page.locator('body').innerText()), `${tag}: Home shows no title`);
    await page.screenshot({ path: `${OUT}/private-other-home-${n}.png` });
  }
  ok(!errs.length, `${tag}: no page errors (${errs.join('; ')})`);
  await page.unrouteAll({ behavior: 'ignoreErrors' });
  await ctx.close();
}

// Another person's repeating event that has one private date (they see it as a plain series): Change and a new title saves.
// The form sends its times and the series' own start, never a repeat rule unless it was changed, never "private".
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const sent = [];
  await page.route('**/api/v2/calendar?*', async (r) => {
    const res = await r.fetch(); const d = await res.json();
    d.can_change = [...d.can_change, 'bela'];
    if (d.today >= d.start && d.today <= d.end) d.events.push({ id: 'bela/choir.ics', calendar: 'bela', title: 'Choir', start: `${d.today} 18:00`, end: `${d.today} 19:00`,
      all_day: false, location: '', notes: '', repeats: true, rule: 'weekly' });
    r.fulfill({ json: d });
  });
  await page.route('**/api/v2/calendar/update', async (r) => { const b = JSON.parse(r.request().postData() || '{}'); sent.push(b); r.fulfill({ json: { updated: { id: b.id, title: b.title } } }); });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1200);
  await page.locator('.cal-day.today .cal-num').click(); await page.waitForTimeout(350);
  await page.locator('.cal-day-popup .cal-event', { hasText: 'Choir' }).first().click(); await page.waitForTimeout(300);
  await page.locator('.cal-panel:not(.cal-day-popup) button', { hasText: 'Change' }).click(); await page.waitForTimeout(400);
  await page.locator('.cal-editor input[type="text"]').first().fill('Choir (new hall)');
  await page.locator('.cal-editor .fs-save').click(); await page.waitForTimeout(500);
  ok(sent.length === 1 && sent[0].title === 'Choir (new hall)' && sent[0].id === 'bela/choir.ics', 'a rename of another person\'s series is sent to be saved');
  ok(sent.length === 1 && !('repeat' in sent[0]) && !('private' in sent[0]) && !('calendar' in sent[0]) && !!sent[0].start && !!sent[0].occurrence,
     `the form sends its times and the series' own start, no repeat rule, no private tick and no calendar (${JSON.stringify(sent[0] || {})})`);
  await ctx.close();
}
await browser.close();
