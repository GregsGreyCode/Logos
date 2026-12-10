// Not delivered (10 Dec: a reply bounced, and the page showed the mail system's note as one more email). The list
// says "Not delivered"; opened, the note is named for what it is, and the bar offers to send the same email again:
// that makes it a draft answering the email first answered. A made-up mail service.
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
  const wrote = [];
  const m = (i, mine, from, address, text, extra = {}) => ({ id: `aaaa0001:m${i}`, date: `2026-12-10T1${i}:00:00Z`, mine, from, address, to: mine ? 'pat@example.org' : 'alex@gmail.example', cc: '', text, attachments: '', ...extra });
  await page.route('**/api/v2/mail**', async (route) => {
    const u = new URL(route.request().url()), path = decodeURIComponent(u.pathname);
    if (path.endsWith('/mail/inbox')) return route.fulfill({ json: { mailboxes: 1, conversations: [{ id: 'aaaa0001:m3', from: 'postmaster', subject: 'Undeliverable: RE: Keys', date: '2026-12-10T13:00:00Z', inbox: 'alex@gmail.example', snippet: 'Delivery has failed to these recipients.', suggestion: 'failed', count: 2 }] } });
    if (/\/html$/.test(path)) return route.fulfill({ json: { designed: false, html: '', pictures: 0, always: false } });
    if (/\/files$/.test(path)) return route.fulfill({ json: { files: [] } });
    if (/\/mail\/inbox\/.+/.test(path)) return route.fulfill({ json: { id: 'aaaa0001:m3', subject: 'Undeliverable: RE: Keys', inbox: 'alex@gmail.example', draft: '', can_write: true,
      failed: { text: 'Yes, under the mat.', to: 'pat@example.org', cc: '', subject: 'RE: Keys', reply_to: 'aaaa0001:m1' },
      messages: [m(1, false, 'Pat', 'pat@example.org', 'Could you leave the keys?'), m(2, true, 'Alex', 'alex@gmail.example', 'Yes, under the mat.'),
        m(3, false, 'postmaster', 'postmaster@mail.example', 'Delivery has failed to these recipients.', { bounce: true })] } });
    if (path.endsWith('/mail/outbox')) { if (route.request().method() === 'POST') { wrote.push(route.request().postDataJSON()); return route.fulfill({ json: { key: 'w1' } }); } return route.fulfill({ json: { drafts: [] } }); }
    return route.fulfill({ json: { agent: 'gary', agent_name: 'Quill', mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] } });
  });
  await page.goto(`${BASE}/#/email`); await page.waitForSelector('.em-item'); await page.waitForTimeout(400);
  ok(/Not delivered/.test(await page.locator('.em-item .em-chip').textContent()) && await page.locator('.em-tab[aria-selected="true"]').textContent().then((t) => /Needs you/.test(t)), `${label}: the list says "Not delivered", under Needs you`);
  await press(page.locator('.em-item .em-open')); await page.waitForSelector('.em-msg[open]'); await page.waitForTimeout(500);
  ok((await page.locator('.em-msg.bounce .em-msg-who').textContent()).trim() === 'Not delivered', `${label}: opened, the mail system's note is named "Not delivered"`);
  ok(/Not delivered to pat@example\.org/.test(await page.locator('.em-reply').textContent()) && await page.locator('.em-again').isVisible() && await page.locator('.em-ask-go').count() === 0, `${label}: the bar says who it did not reach and offers "Send again", not a reply to the mail system`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  await page.screenshot({ path: `${process.argv[2]}/email-not-delivered-${label}.png` });
  ok(await page.locator('.em-failed .em-own-go').isVisible(), `${label}: and a different reply can still be written`);
  await press(page.locator('.em-again')); await page.waitForTimeout(600);
  ok(wrote.length === 1 && wrote[0].id === 'aaaa0001:m1' && wrote[0].text === 'Yes, under the mat.', `${label}: Send again makes the same words a draft answering the first email (${JSON.stringify(wrote[0])})`);
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
