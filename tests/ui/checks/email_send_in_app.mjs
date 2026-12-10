// Send it from the mail app (10 Dec: the mail provider refused every email Logos sent from one inbox, while the same
// email from the mail app went). A draft for such an inbox has no Send and no explanation: one button, Open Outlook,
// to the drafts in the mail app. Settings › Email says so and has "Try again". A made-up mail service.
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
  const sends = [], again = [];
  const D = { to: 'pat@example.org', subject: 'Re: Keys', state: 'saved', saved: '2026-12-10T09:00:00Z', text: 'Yes, under the mat.' };
  await page.route('**/api/v2/mail**', async (route) => {
    const r = route.request(), u = new URL(r.url()), path = decodeURIComponent(u.pathname);
    if (path.endsWith('/mail/inbox')) return route.fulfill({ json: { mailboxes: 1, conversations: [{ id: 'aaaa0001:m1', from: 'Pat', subject: 'Keys', date: '2026-12-10T08:00:00Z', inbox: 'alex@hotmail.example', snippet: 'Could you leave the keys?', suggestion: 'reply', count: 1, draft: 'k1' }] } });
    if (/\/html$/.test(path)) return route.fulfill({ json: { designed: false, html: '', pictures: 0, always: false } });
    if (/\/files$/.test(path)) return route.fulfill({ json: { files: [] } });
    if (/\/mail\/inbox\/.+/.test(path)) return route.fulfill({ json: { id: 'aaaa0001:m1', subject: 'Keys', inbox: 'alex@hotmail.example', draft: 'k1', can_write: true,
      messages: [{ id: 'aaaa0001:m1', date: '2026-12-10T08:00:00Z', mine: false, from: 'Pat', address: 'pat@example.org', to: 'alex@hotmail.example', cc: '', text: 'Could you leave the keys?', attachments: '' }] } });
    if (/\/mail\/outbox\/k1\/send$/.test(path)) { sends.push(r.postDataJSON()); return route.fulfill({ json: { state: 'waiting', undo_s: 10, due: Date.now() / 1000 + 10 } }); }
    if (/\/mail\/outbox\/k1$/.test(path)) return route.fulfill({ json: { key: 'k1', ...D, to: [D.to], cc: [], bcc: [], version: 'v1', inbox: 'alex@hotmail.example', kind: 'outlook', can_send: true, send_in_app: true, outside: [], undo_s: 0 } });
    if (path.endsWith('/mail/send-again')) { again.push(r.postDataJSON()); return route.fulfill({ json: { ok: true } }); }
    if (path.endsWith('/mail/outbox')) return route.fulfill({ json: { drafts: [{ key: 'k1', inbox: 'alex@hotmail.example', ...D }], send_off: again.length ? [] : ['alex@hotmail.example'] } });
    return route.fulfill({ json: { agent: 'gary', agent_name: 'Quill', mailboxes: [{ id: 'aaaa0001', kind: 'outlook', address: 'alex@hotmail.example', drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] } });
  });
  await page.goto(`${BASE}/#/email`); await page.waitForSelector('.em-item'); await press(page.locator('.em-item .em-open').first());
  await page.waitForSelector('.mail-draft-open-app'); await page.waitForTimeout(400);
  const open = page.locator('.mail-draft-actions .mail-draft-open-app');
  ok(await page.locator('.mail-draft-send').isHidden() && (await open.innerText()) === 'Open Outlook', `${label}: the draft has no Send; in its place, Open Outlook`);
  const href = await open.getAttribute('href');
  ok(/outlook\.live\.com\/mail\/0\/drafts/.test(decodeURIComponent(href)), `${label}: it goes to the drafts in Outlook (${href.slice(0, 60)})`);
  ok(await page.locator('.mail-send-anyway').count() === 0 && !/refused/.test(await page.locator('.mail-draft').first().innerText()), `${label}: no "send anyway", no explanation`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  await open.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${process.argv[2]}/email-send-in-app-${label}.png` });
  // Settings › Email: the mailbox is named, with Try again, which asks the service and the row goes.
  await page.unroute('**/api/v2/mail**');
  await page.route('**/api/v2/mail**', (route) => {
    const path = decodeURIComponent(new URL(route.request().url()).pathname);
    if (path.endsWith('/mail/send-again')) { again.push(route.request().postDataJSON()); return route.fulfill({ json: { ok: true } }); }
    if (path.endsWith('/mail/outbox')) return route.fulfill({ json: { drafts: [], send_off: again.length ? [] : ['alex@hotmail.example'] } });
    return route.fulfill({ json: { agent: 'gary', agent_name: 'Quill', outlook_ready: true, is_admin: true, signin: null, mailboxes: [
      { id: 'aaaa0001', kind: 'outlook', address: 'alex@hotmail.example', exclude: [], health: { synced: '2026-12-10T09:00:00Z', error: null }, drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] } });
  });
  await page.goto(`${BASE}/#/settings/email`); await page.waitForSelector('.mail-send-again');
  ok(/alex@hotmail\.example/.test(await page.locator('.mail-send-again-row').innerText()), `${label}: Settings names the mailbox`);
  await press(page.locator('.mail-send-again')); await page.waitForTimeout(700);
  ok(again.length === 1 && again[0].inbox === 'alex@hotmail.example' && await page.locator('.mail-send-again').count() === 0, `${label}: Try again tells the service, and the row is gone (${JSON.stringify(again[0])})`);
  await page.screenshot({ path: `${process.argv[2]}/email-send-again-${label}.png` });
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
