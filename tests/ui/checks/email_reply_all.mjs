// Reply all (10 Dec: "how do we distinguish reply to all and reply to just the sender?"). An email that came with
// other people on it has a switch in the reply bar, on until turned off; what you write yourself and what the agent
// is asked to draft both follow it. An email to you alone has no switch. A made-up mail service.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
for (const [label, opts] of [['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }], ['desktop', { viewport: { width: 1280, height: 800 } }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.addInitScript(() => { const set = Storage.prototype.setItem; Storage.prototype.setItem = function (k, v) { if (k === 'logos-ask') window.__asked = String(v); return set.call(this, k, v); }; });
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const wrote = [];
  const conv = (n, subject) => ({ id: `aaaa0001:t${n}`, from: 'Robin Shaw', subject, date: `2026-12-10T1${n}:00:00Z`, inbox: 'alex@gmail.example', snippet: 'Shall we say Thursday?', suggestion: 'reply', count: 1 });
  await page.route('**/api/v2/mail**', async (route) => {
    const u = new URL(route.request().url()), path = decodeURIComponent(u.pathname);
    if (path.endsWith('/mail/inbox')) return route.fulfill({ json: { mailboxes: 1, conversations: [conv(1, 'Thursday, all of us'), conv(2, 'Thursday, just us')] } });
    if (/\/html$/.test(path)) return route.fulfill({ json: { designed: false, html: '', pictures: 0, always: false } });
    if (/\/files$/.test(path)) return route.fulfill({ json: { files: [] } });
    if (/\/mail\/inbox\/.+/.test(path)) { const many = /t1$/.test(path);
      return route.fulfill({ json: { id: many ? 'aaaa0001:t1' : 'aaaa0001:t2', subject: many ? 'Thursday, all of us' : 'Thursday, just us', inbox: 'alex@gmail.example', draft: '', can_write: true,
        messages: [{ id: 'm', date: '2026-12-10T11:00:00Z', mine: false, from: 'Robin Shaw', address: 'robin@example.org', to: many ? 'alex@gmail.example, sam@example.org' : 'alex@gmail.example', cc: many ? 'pat@example.org' : '', text: 'Shall we say Thursday?', attachments: '' }] } }); }
    if (path.endsWith('/mail/outbox')) { if (route.request().method() === 'POST') { wrote.push(route.request().postDataJSON()); return route.fulfill({ json: { key: `w${wrote.length}` } }); } return route.fulfill({ json: { drafts: [] } }); }
    return route.fulfill({ json: { agent: 'gary', agent_name: 'Quill', mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] } });
  });
  const open = async (n) => { await page.goto(`${BASE}/#/email`); await page.waitForSelector('.em-item'); await press(page.locator(`[data-item="c/aaaa0001:t${n}"] .em-open`)); await page.waitForSelector('.em-msg[open]'); await page.waitForTimeout(500);
    const opener = page.locator('.em-reply-open'); if (await opener.count() && await opener.isVisible()) await press(opener); };       // a phone: Reply opens the controls
  const writeIt = async (text) => { await press(page.locator('.em-own-go')); await page.locator('.em-own-text').fill(text); await press(page.locator('.em-own .em-save')); await page.waitForTimeout(600); };

  await open(2);
  ok(await page.locator('.em-all').count() === 0, `${label}: an email to you alone has no switch`);
  await writeIt('Thursday works.');
  ok(wrote.length === 1 && !('reply_all' in wrote[0]), `${label}: and your reply says nothing of reply all`);

  await open(1);
  const sw = page.locator('.em-reply .em-all');
  ok(await sw.isVisible() && await sw.getAttribute('aria-checked') === 'true' && (await sw.innerText()).trim() === 'Reply all (3)', `${label}: an email with others on it has "Reply all (3)", on`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  await page.screenshot({ path: `${process.argv[2]}/email-reply-all-${label}.png` });
  await writeIt('Thursday works for me.');
  ok(wrote.length === 2 && wrote[1].reply_all === true, `${label}: what you write yourself goes to all (${JSON.stringify(wrote[1])})`);
  await open(1);
  await press(page.locator('.em-reply .em-all'));
  ok(await page.locator('.em-reply .em-all').getAttribute('aria-checked') === 'false', `${label}: pressed, it is off`);
  await writeIt('Just to you.');
  ok(wrote.length === 3 && wrote[2].reply_all === false, `${label}: and then it goes to the sender only`);
  await open(1);
  await press(page.locator('.em-ask-go')); await page.waitForTimeout(500);
  ok(/reply all/i.test(await page.evaluate(() => window.__asked || '')), `${label}: the agent is asked to reply to everyone`);
  await open(1);
  await press(page.locator('.em-reply .em-all')); await press(page.locator('.em-ask-go')); await page.waitForTimeout(500);
  ok(/sender only/i.test(await page.evaluate(() => window.__asked || '')), `${label}: switched off, to the sender only`);
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
