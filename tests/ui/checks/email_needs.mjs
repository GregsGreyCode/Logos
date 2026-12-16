// Email (9 Dec: "you can't unmark emails that can't be right?"): an email Logos thinks needs a reply has
// "Dismiss" (10 Dec; it was "No reply needed"); it then leaves Needs you, says so in the Inbox, and "Mark as needing a reply" takes it back.
// Kept in Logos only (POST /api/v2/mail/inbox/{id}/needs): nothing in the mailbox changes.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
for (const [label, opts] of [['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }], ['desktop', { viewport: { width: 1280, height: 860 } }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const S = { agent: 'gary', agent_name: 'Quill', mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] };
  let aside = false; const posts = [];
  const conv = () => ({ id: 'aaaa0001:m2', from: 'Robin', subject: 'Keys for the weekend', date: '2026-12-08T12:00:00Z', inbox: 'alex@gmail.example', snippet: 'Could you leave the keys with me?',
    suggestion: aside ? 'no' : 'maybe', ...(aside ? { set_aside: true, was: 'maybe' } : {}), count: 1, draft: '' });
  await page.route('**/api/v2/mail**', async (route) => {
    const r = route.request(), u = new URL(r.url());
    if (u.pathname.endsWith('/needs')) { const b = JSON.parse(r.postData()); posts.push(b); aside = !b.needs; return route.fulfill({ json: { ok: true, needs: b.needs } }); }
    if (u.pathname.endsWith('/mail/inbox')) return route.fulfill({ json: { mailboxes: 1, conversations: [conv()] } });
    if (/\/mail\/inbox\/.+/.test(u.pathname)) return route.fulfill({ json: { id: 'aaaa0001:m2', subject: 'Keys for the weekend', inbox: 'alex@gmail.example', draft: '', can_write: true,
      messages: [{ id: 'c', date: '2026-12-08T12:00:00Z', mine: false, from: 'Robin', address: 'robin@example.org', to: 'alex@gmail.example', cc: '', text: 'Could you leave the keys with me?' }] } });
    if (/\/mail\/outbox$/.test(u.pathname)) return route.fulfill({ json: { drafts: [] } });
    return route.fulfill({ json: S });
  });
  const tab = (name) => press(page.locator('.email-page [role="tab"], .em-tab', { hasText: name }).first());
  const open = async () => { if (!(await page.locator('.em-needs').count())) { await press(page.locator('.em-item .em-open').first()); } await page.waitForSelector('.em-needs'); };
  await page.goto(`${BASE}/#/email`); await page.waitForSelector('.em-item'); await page.waitForTimeout(500);
  ok(/May need a reply/.test(await page.locator('.email-page, .em-page, .page').first().textContent()), `${label}: the email may need a reply`);
  await open();
  // A desktop: "Dismiss"; a phone (14 Dec): the label with its ×, under the subject.
  const nw = (await page.locator('.em-needs').textContent()).trim(), na = await page.locator('.em-needs').getAttribute('aria-label') || '';
  ok(nw === 'No reply needed' && na === '' && await page.locator('.em-reply .em-needs-no').count() === 1 && await page.locator('.em-head .em-needs-no').count() === 0, `${label}: opened, "No reply needed" is a button of words with the other ways to answer, not beside the subject (${nw})`);
  await press(page.locator('.em-needs'));
  await page.waitForFunction(() => !document.querySelector('.em-needs-no')); await page.waitForTimeout(500);
  ok(posts.length === 1 && posts[0].needs === false, `${label}: that is kept (${JSON.stringify(posts)})`);
  if (opts.hasTouch && !(await page.locator('.em-tabs, [role="tablist"]').first().isVisible().catch(() => false))) { await page.goto(`${BASE}/#/email`); await page.waitForTimeout(800); }
  await tab('Needs you'); await page.waitForTimeout(400);
  ok(!/Keys for the weekend/.test(await page.locator('.em-list').first().textContent()), `${label}: it has left Needs you`);
  await tab('Inbox'); await page.waitForTimeout(400);
  ok(/No reply needed/.test(await page.locator('.em-list').first().textContent()), `${label}: the Inbox says no reply needed`);
  await press(page.locator('.em-list .em-item .em-open').first()); await page.waitForSelector('.em-needs-back');
  await press(page.locator('.em-needs-back'));
  await page.waitForFunction(() => !document.querySelector('.em-needs-back')); await page.waitForTimeout(500);
  ok(posts.length === 2 && posts[1].needs === true && !aside, `${label}: "Mark as needing a reply" takes it back`);
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
