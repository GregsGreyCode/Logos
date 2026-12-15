// Draft events on the Calendar screen (C6): what agents found in screenshots, photos, forwarded messages and emails,
// above the calendar with Add and Discard; events added on their own this week with Undo and the senders trusted, each
// with "Ask first again", in Calendar settings (the gear; 16 Dec). Nothing shows when there is nothing. Phone and desktop. Honours $PORT.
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
  let state = {
    drafts: [{ id: 'd1', calendar: 'personal', title: 'Dentist check-up', start: '2026-12-02 10:30', end: '', all_day: false,
               status: 'open', source: 'email from the dentist', sender: 'info@dentist.example', location: 'High Street' },
             { id: 'd2', calendar: 'household', title: 'Jo staying', start: '2026-12-05', end: '2026-12-07', all_day: true,
               status: 'open', source: 'your screenshot' }],
    added_on_their_own: [{ id: 'd3', calendar: 'personal', title: 'Yoga class', start: '2026-12-01 18:00', end: '2026-12-01 19:00',
                           all_day: false, status: 'added', automatic: true, sender: 'club@yoga.example' }],
    trusted_senders: ['club@yoga.example'], counting: {}, trust_after: 3 };
  const posts = [];
  await page.route('**/api/v2/calendar/drafts', (r) => r.fulfill({ json: state }));
  await page.route('**/api/v2/calendar/drafts/*/*', async (r) => {
    const [, id, action] = new URL(r.request().url()).pathname.match(/drafts\/([^/]+)\/([^/]+)$/);
    posts.push([id, action]);
    if (action !== 'undo') state = { ...state, drafts: state.drafts.filter((d) => d.id !== id) };
    else state = { ...state, added_on_their_own: [], trusted_senders: [] };
    r.fulfill({ json: action === 'accept' && id === 'd1' ? { added: {}, trusted: 'info@dentist.example', note: 'From now on, events from info@dentist.example go straight in (each one can be undone).' }
      : action === 'undo' ? { undone: id, untrusted: 'club@yoga.example' } : { ok: true } });
  });
  // The calendars' history (16 Dec), as calendar_service.history answers.
  const asked = [];
  const HIST = [
    { id: 9, at: '2026-12-02 08:15', calendar: 'personal', shows: 'Gary', action: 'added', title: 'Yoga class', start: '2026-12-01 18:00', by: "Gary's agent", draft: 'd3', note: 'without asking, from email from the yoga club' },
    { id: 8, at: '2026-12-02 07:40', calendar: 'household', shows: 'Household', action: 'changed', title: 'Dinner out', start: '2026-12-05 19:30', by: 'Gary', was: { title: 'Dinner', start: '2026-12-04 19:00', location: 'Home' } },
    { id: 7, at: '2026-12-01 21:05', calendar: 'household', shows: 'Household', action: 'moved_in', title: 'Boiler service', start: '2026-12-09', by: 'Béla', was: { from: 'Yours' } },
    { id: 6, at: '2026-12-01 09:00', calendar: 'personal', shows: 'Gary', action: 'removed', title: 'Old plan', start: '2026-12-03 10:00', by: 'Gary' }];
  await page.route('**/api/v2/calendar/history*', (r) => { const c = new URL(r.request().url()).searchParams.get('calendar') || ''; asked.push(c);
    r.fulfill({ json: { history: HIST.filter((x) => !c || x.calendar === c), days: 90, more: false } }); });
  await page.route('**/api/v2/calendar/senders/forget', async (r) => { posts.push(['forget', JSON.parse(r.request().postData()).address]); r.fulfill({ json: { forgotten: 'x' } }); });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1300);

  const box = page.locator('#cal-drafts'), added = page.locator('.cal-settings');
  ok(await box.isVisible() && (await box.locator('.label').textContent()) === 'To add? (2)', `${n}: two drafts above the calendar`);
  const d1 = box.locator('[data-draft="d1"]');
  const t1 = await d1.innerText();
  ok(t1.includes('Dentist check-up') && t1.includes('From email from the dentist · info@dentist.example') && /10:30/.test(t1), `${n}: a draft says what, when and where it came from`);
  ok((await box.locator('[data-draft="d2"]').innerText()).includes('Household'), `${n}: and which calendar`);
  const [b1, bx] = [await d1.locator('button', { hasText: 'Add' }).boundingBox(), await box.boundingBox()];
  ok(b1 && bx && b1.x + b1.width <= bx.x + bx.width + 1, `${n}: its buttons fit the screen`);
  // 1 Dec: on a phone the card stood ~400 px tall, its lines spread apart (.card is a column, so the text's
  // 16rem basis became its height). The lines sit together and the card is no taller than its content needs.
  const geo = await d1.evaluate((el) => {
    const r = el.getBoundingClientRect(), what = el.querySelector('.cal-draft-what');
    const lines = [...what.children].map((c) => c.getBoundingClientRect());
    const gaps = lines.slice(1).map((l, i) => l.top - lines[i].bottom);
    return { h: Math.round(r.height), gap: Math.round(Math.max(0, ...gaps)) };
  });
  ok(geo.gap <= 8 && geo.h <= 220, `${n}: a draft card is compact, its lines together (${geo.h} px tall, widest gap ${geo.gap} px)`);
  // 16 Dec: what was added without asking is not on the Calendar page (two folded lines under it): it is in Calendar
  // settings, the gear.
  ok(await page.locator('#cal-added, .cal-draft-more').count() === 0 && !(await page.locator('.page.calendar').innerText()).includes('on their own'),
    `${n}: the automatic adds and trusted senders are not on the page`);
  ok(await page.locator('.cal-title-btn svg').count() === 0, `${n}: the month's name has no arrow after it`);

  await d1.locator('button', { hasText: 'Add' }).click(); await page.waitForTimeout(500);
  ok(posts.at(-1).join() === 'd1,accept' && /From now on, events from info@dentist.example go straight in/.test(await page.locator('.cal-note').innerText()),
    `${n}: Add adds it and says when a sender becomes trusted`);
  ok((await box.locator('.label').textContent()) === 'To add?' && await box.locator('[data-draft="d1"]').count() === 0, `${n}: and it leaves the list`);
  let counted = 0;
  page.on('request', (q) => { if (/\/api\/v2\/notifications(\?|$)/.test(q.url())) counted++; });
  await box.locator('[data-draft="d2"] button', { hasText: 'Discard' }).click(); await page.waitForTimeout(500);
  ok(posts.at(-1).join() === 'd2,discard', `${n}: Discard throws it away`);
  ok(counted > 0, `${n}: and the bell's number is counted again at once (2 Dec), not on the next minute`);

  // Calendar settings (the gear): the senders added without asking, and History, where what email added keeps its Undo.
  await page.locator('button[aria-label="Calendar settings"]:visible').first().click(); await page.waitForTimeout(700);
  const senders = added.locator('.cal-set-senders');
  ok((await senders.innerText()).includes('Senders added without asking') && await senders.getByRole('button', { name: 'Ask first again' }).count() === 1
    && await added.locator('.cal-set-added').count() === 0, `${n}: Calendar settings lists the senders with Ask first again`);
  await page.screenshot({ path: `${process.argv[2]}/calendar-settings-added-${n}.png` });
  await added.locator('.cal-set-history').click(); await page.waitForTimeout(900);
  const hist = page.locator('.cal-history');
  const text = await hist.innerText();
  ok(/Added\s+Yoga class/.test(text) && text.includes('Without asking, from email from the yoga club') && text.includes("Gary's agent · 08:15"),
    `${n}: History says what was added, where it came from and who did it`);
  ok(/Changed\s+Dinner out/.test(text) && text.includes('Was “Dinner”') && text.includes('at Home') && /Moved in\s+Boiler service/.test(text) && text.includes('From Yours')
    && /Removed\s+Old plan/.test(text), `${n}: a change says what it was before, a move where from, and what was removed`);
  ok(await hist.locator('.cal-hist-day').count() === 2 && await hist.locator('.cal-hist-row').count() === 4, `${n}: by day, newest first`);
  ok(await hist.locator('.cal-hist-undo').count() === 1 && await hist.locator('.cal-hist-added .cal-hist-undo').count() === 1, `${n}: Undo only on what was added without asking this week`);
  const hb = await hist.boundingBox();
  ok(hb && hb.x >= 0 && hb.x + hb.width <= vp.width + 1 && await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: it fits the screen`);
  await page.screenshot({ path: `${process.argv[2]}/calendar-history-${n}.png` });
  await hist.getByRole('button', { name: 'Household' }).click(); await page.waitForTimeout(600);
  ok(asked.at(-1) === 'household' && await hist.locator('.cal-hist-row').count() === 2 && await hist.getByRole('button', { name: 'Household' }).getAttribute('aria-pressed') === 'true',
    `${n}: a calendar's chip shows that calendar's history alone`);
  await hist.getByRole('button', { name: 'All' }).click(); await page.waitForTimeout(600);
  await hist.getByRole('button', { name: 'Undo' }).click(); await page.waitForTimeout(700);
  ok(posts.at(-1).join() === 'd3,undo' && /club@yoga.example is asked about again/.test(await hist.locator('.cal-hist-said').innerText()) && await hist.locator('.cal-hist-undo').count() === 0,
    `${n}: Undo takes it out and the sender is asked about again`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(400);
  ok(await box.isHidden(), `${n}: nothing left, nothing shown`);
  // #/calendar/drafts (30 Nov): a calendar suggestion in Notifications opens straight on the drafts.
  state = { ...state, drafts: [{ id: 'd9', calendar: 'personal', title: 'Concert', start: '2026-12-09 19:30', end: '', all_day: false, status: 'open', source: 'your screenshot' }] };
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(600);
  await page.goto(`${BASE}/#/calendar/drafts`); await page.waitForTimeout(1500);
  const bb = await box.boundingBox();
  ok(await box.isVisible() && bb && bb.y >= 0 && bb.y < vp.height / 2 && await page.evaluate(() => document.activeElement && document.activeElement.id === 'cal-drafts'),
    `${n}: #/calendar/drafts opens the Calendar on its drafts (${bb && Math.round(bb.y)})`);
  ok(/#\/calendar\/(month|week|day|list)\//.test(page.url()), `${n}: and keeps the Calendar's own address (${page.url()})`);
  state = { ...state, drafts: [] };
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(600);
  await page.goto(`${BASE}/#/calendar/drafts`); await page.waitForTimeout(1500);
  ok(/Nothing is waiting to be added/.test(await page.locator('.cal-note').innerText()), `${n}: with none, it says so`);
  ok(!errs.length, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
