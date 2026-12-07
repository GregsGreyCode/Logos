// "Calendar events from email" (4 Dec, renamed from "Dates from email") and its second switch, "Update events when a
// later email changes them": off unless the person switches it on, saved with their own key (no restart). With it off a
// later email's change waits on the Calendar screen as a suggestion: the new time, the old one under it, Change it /
// Discard. The Settings text says what happens after 3 Adds from one sender. Phone and desktop. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const MAIL = { agent: 'gary', outlook_ready: true, is_admin: false, signin: null, drafts_lowered: false,
  mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'someone@mail.example', exclude: [], drafts: false, can_draft: true, drafts_state: 'off',
    health: { synced: new Date().toISOString(), error: null } }],
  calendar: { agent: 'gary', person: 'gary', value: true, default: false, locked: null, pending: false, lowered: false, apply: { state: 'idle' } } };

for (const [n, mob] of [['desktop', false], ['phone', true]]) {
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  let on = false;
  const puts = [];
  await page.route('**/api/v2/mail', (r) => r.fulfill({ json: MAIL }));
  await page.route('**/api/v2/me/calendar-email-updates', (r) => {
    if (r.request().method() === 'PUT') { on = JSON.parse(r.request().postData()).on; puts.push(on); }
    r.fulfill({ json: { on } });
  });
  await page.goto(`${BASE}/#/settings/email`);
  await page.waitForSelector('.mail-calendar-group', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(600);
  const group = await page.locator('.mail-calendar-group').innerText();
  ok(/Calendar events from email/.test(group) && !/Dates from email/.test(group), `${n}: the plain name, not "Dates from email"`);
  const upd = page.locator('#mail-calendar-update');
  ok(await page.locator('.mail-calendar-update').isVisible() && !(await upd.isChecked()), `${n}: "Update events when a later email changes them" is there, off`);
  const more = await page.locator('.mail-calendar .st-more').evaluate((el) => el.textContent);
  ok(/After you have added 3 suggestions from the same email address/.test(more) && /Undo/.test(more), `${n}: the 3-Adds rule is told as it works`);
  await page.locator('.mail-calendar-update .switch').click(); await page.waitForTimeout(400);
  ok(puts.join() === 'true' && await upd.isChecked() && /without asking/.test(await page.locator('.mail-cal-note').innerText()), `${n}: switched on with your own PUT, and said so`);
  await page.screenshot({ path: `${OUT}/email-updates-${n}.png`, fullPage: true });

  // The Calendar screen: a change waiting.
  let state = { drafts: [{ id: 'c1', calendar: 'personal', title: 'Parcel delivery', start: '2026-12-04 12:00', end: '2026-12-04 16:00', all_day: false,
    status: 'open', sender: 'shop@shop.example', replaces: 'personal/abc.ics', location: 'Back door', was: { start: '2026-12-03 08:00', end: '2026-12-03 22:00', location: 'Front door' } }],
    added_on_their_own: [], trusted_senders: [], counting: {}, trust_after: 3 };
  const posts = [];
  await page.route('**/api/v2/calendar/drafts', (r) => r.fulfill({ json: state }));
  await page.route('**/api/v2/calendar/drafts/*/*', (r) => {
    const [, id, action] = new URL(r.request().url()).pathname.match(/drafts\/([^/]+)\/([^/]+)$/);
    posts.push([id, action]); state = { ...state, drafts: [] };
    r.fulfill({ json: { added: {}, note: '“Parcel delivery” is changed to the new time.' } });
  });
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1300);
  const box = page.locator('.cal-drafts');
  const card = box.locator('[data-draft="c1"]');
  const t = await card.innerText().catch(() => '');
  ok((await box.locator('.label').textContent()) === 'To change?' && /Change “Parcel delivery”\?/.test(t) && /Now /.test(t) && /Was /.test(t), `${n}: a change shows the new time and the old one`);
  ok(/, Front door/.test(await card.locator('.cal-draft-was').innerText()) && !/object/.test(t), `${n}: and the old place, as words (7 Dec review)`);
  await card.locator('button', { hasText: 'Change it' }).click(); await page.waitForTimeout(500);
  ok(posts.at(-1)?.join() === 'c1,accept' && /changed to the new time/.test(await page.locator('.cal-note').innerText()), `${n}: Change it accepts it`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
