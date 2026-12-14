// Back from the mail app (14 Dec: a draft sent from Gmail still said "ready to send" in Logos). After Open Outlook /
// Gmail on a draft, coming back to Logos asks the mail service about that one draft at once; sent or deleted there,
// the draft says so and Notifications look again. Coming back without having pressed it asks nothing.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
for (const [label, opts] of [['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }], ['desktop', { viewport: { width: 1280, height: 800 } }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const checks = [];
  let answer = { pending: true, state: 'saved' };
  const D = { to: 'pat@example.org', subject: 'Re: Keys', state: 'saved', saved: '2026-12-10T09:00:00Z', text: 'Yes, under the mat.' };
  await page.route('**/api/v2/mail**', async (route) => {
    const r = route.request(), path = decodeURIComponent(new URL(r.url()).pathname);
    if (/\/mail\/outbox\/k1\/check$/.test(path)) { checks.push(r.method()); return route.fulfill({ json: { key: 'k1', ...answer } }); }
    if (/\/mail\/outbox\/k1$/.test(path)) return route.fulfill({ json: { key: 'k1', ...D, to: [D.to], cc: [], bcc: [], version: 'v1', inbox: 'alex@gmail.example', kind: 'gmail', can_send: false, send_in_app: true, outside: [], undo_s: 0 } });
    if (path.endsWith('/mail/outbox')) return route.fulfill({ json: { drafts: [{ key: 'k1', inbox: 'alex@gmail.example', ...D }], send_off: [] } });
    return route.fulfill({ json: { agent: 'gary', agent_name: 'Quill', outlook_ready: true, is_admin: true, signin: null, mailboxes: [
      { id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', exclude: [], health: { synced: '2026-12-10T09:00:00Z', error: null }, drafts: true, can_draft: true, drafts_state: 'on', can_send: false }] } });
  });
  await page.goto(`${BASE}/#/settings/email/draft-k1`);
  await page.waitForSelector('.mail-draft-open-app'); await page.waitForTimeout(300);
  // The mail app is not really opened here: the link is followed no further than its click.
  await page.evaluate(() => document.addEventListener('click', (e) => { if (e.target.closest('.mail-draft-open-app')) e.preventDefault(); }, true));
  const comeBack = () => page.evaluate(() => { window.dispatchEvent(new Event('focus')); document.dispatchEvent(new Event('visibilitychange')); });
  await comeBack(); await page.waitForTimeout(300);
  ok(checks.length === 0, `${label}: back without having opened the mail app: nothing asked`);
  await press(page.locator('.mail-draft-open-app'));
  await comeBack(); await page.waitForTimeout(400);
  ok(checks.length === 1 && checks[0] === 'POST', `${label}: back from the mail app: that draft is checked once (${checks.length})`);
  ok(await page.locator('.mail-draft-gone').count() === 0 && await page.locator('.mail-draft-open-app').count() === 1, `${label}: still in Drafts: the draft stays as it was`);
  answer = { pending: false, state: 'sent' };
  const told = page.evaluate(() => new Promise((done) => { window.addEventListener('logos-mail-drafts', () => done(true), { once: true }); setTimeout(() => done(false), 3000); }));
  await press(page.locator('.mail-draft-open-app'));
  await comeBack();
  ok(await told, `${label}: sent there: Notifications are told to look again`);
  await page.waitForSelector('.mail-draft-gone');
  ok((await page.locator('.mail-draft-gone').innerText()) === 'Sent from your mail app.', `${label}: the draft says it was sent from the mail app`);
  await page.screenshot({ path: `${process.argv[2]}/mail-draft-back-${label}.png` });
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
