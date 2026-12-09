// Draft events on the Calendar screen (C6): what agents found in screenshots, photos, forwarded messages and emails,
// above the calendar with Add and Discard; events added on their own this week with Undo; the senders trusted, each
// with "Ask first again". Nothing shows when there is nothing. Phone and desktop. Honours $PORT.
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
  await page.route('**/api/v2/calendar/senders/forget', async (r) => { posts.push(['forget', JSON.parse(r.request().postData()).address]); r.fulfill({ json: { forgotten: 'x' } }); });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1300);

  const box = page.locator('#cal-drafts'), added = page.locator('#cal-added');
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
  ok(await added.locator('details', { hasText: 'Added on their own this week (1)' }).count() === 1
    && await added.locator('details', { hasText: 'Added without asking, from one sender' }).count() === 1, `${n}: the automatic adds and trusted senders fold away`);
  // 9 Dec: they stood above the calendar; they belong below it, and the drafts box holds only what waits for an answer.
  { const [a, c] = [await added.boundingBox(), await page.locator('.cal-body').boundingBox()];
    ok(a && c && a.y >= c.y + c.height - 1 && await box.locator('details').count() === 0, `${n}: and they are below the calendar, not above it`); }

  await d1.locator('button', { hasText: 'Add' }).click(); await page.waitForTimeout(500);
  ok(posts.at(-1).join() === 'd1,accept' && /From now on, events from info@dentist.example go straight in/.test(await page.locator('.cal-note').innerText()),
    `${n}: Add adds it and says when a sender becomes trusted`);
  ok((await box.locator('.label').textContent()) === 'To add?' && await box.locator('[data-draft="d1"]').count() === 0, `${n}: and it leaves the list`);
  let counted = 0;
  page.on('request', (q) => { if (/\/api\/v2\/notifications(\?|$)/.test(q.url())) counted++; });
  await box.locator('[data-draft="d2"] button', { hasText: 'Discard' }).click(); await page.waitForTimeout(500);
  ok(posts.at(-1).join() === 'd2,discard', `${n}: Discard throws it away`);
  ok(counted > 0, `${n}: and the bell's number is counted again at once (2 Dec), not on the next minute`);

  await added.locator('summary', { hasText: 'Added on their own' }).click();
  await added.locator('button', { hasText: 'Undo' }).click(); await page.waitForTimeout(500);
  ok(posts.at(-1).join() === 'd3,undo' && /club@yoga.example is asked about again/.test(await page.locator('.cal-note').innerText()), `${n}: Undo takes it out and the sender is asked about again`);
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
