// Send it from the mail app (10 Dec: the mail provider refused every email Logos sent from one inbox, while the same
// email from the mail app went). A draft for such an inbox has no Send: it says where the draft is, and "Send from
// Logos anyway" brings Send back and tells the service so. A made-up mail service.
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
  const sends = [];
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
    if (path.endsWith('/mail/outbox')) return route.fulfill({ json: { drafts: [{ key: 'k1', inbox: 'alex@hotmail.example', ...D }] } });
    return route.fulfill({ json: { agent: 'gary', agent_name: 'Quill', mailboxes: [{ id: 'aaaa0001', kind: 'outlook', address: 'alex@hotmail.example', drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] } });
  });
  await page.goto(`${BASE}/#/email`); await page.waitForSelector('.em-item'); await press(page.locator('.em-item .em-open').first());
  await page.waitForSelector('.mail-draft-in-app'); await page.waitForTimeout(400);
  ok(await page.locator('.mail-draft-send').isHidden() && /send it from your mail app/.test(await page.locator('.mail-draft-in-app').innerText()), `${label}: the draft has no Send; it says to send it from the mail app`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  await page.locator('.mail-draft-in-app').scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${process.argv[2]}/email-send-in-app-${label}.png` });
  await press(page.locator('.mail-send-anyway')); await page.waitForTimeout(200);
  ok(await page.locator('.mail-draft-send').isVisible() && await page.locator('.mail-draft-in-app').isHidden(), `${label}: "Send from Logos anyway" brings Send back`);
  await press(page.locator('.mail-draft-send')); await page.waitForTimeout(600);
  ok(sends.length === 1 && sends[0].anyway === true && sends[0].version === 'v1', `${label}: and the send says so (${JSON.stringify(sends[0])})`);
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
