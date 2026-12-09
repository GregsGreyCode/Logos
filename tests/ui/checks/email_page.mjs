// Email (9 Dec): one page for what waits for you. The drafts to send with a tick each and one Send for the ticked
// ones (one that goes to a new address is left to open), the emails that may need an answer with their draft or
// "Draft a reply" (which asks your agent in its chat), and the way to the inboxes. A made-up mail service.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const sizes = [['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }],
               ['desktop', { viewport: { width: 1280, height: 860 } }]];
for (const [label, opts] of sizes) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const S = { agent: 'gary', agent_name: 'Quill', mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] };
  const D = {
    k1: { to: 'sam@example.org', subject: 'Re: Dinner on Friday', state: 'saved', saved: '2026-12-09T08:30:00Z' },
    k2: { to: 'clerk@council.example', subject: 'Bins on our street', state: 'saved', saved: '2026-12-09T08:40:00Z', new_email: true, outside: true },
    k3: { to: 'pat@example.org', subject: 'Re: The invoice', state: 'saved', saved: '2026-12-09T08:50:00Z' },
  };
  const sends = [];
  await page.route('**/api/v2/mail**', async (route) => {
    const r = route.request(), u = new URL(r.url());
    const m = u.pathname.match(/\/mail\/outbox(?:\/([^/]+))?(?:\/(send|undo|now))?$/);
    if (u.pathname.endsWith('/mail/inbox')) return route.fulfill({ json: { mailboxes: 1, emails: [
      { id: 'aaaa0001:m1', from: 'Sam', subject: 'Dinner on Friday', date: '2026-12-08T18:00:00Z', inbox: 'alex@gmail.example', suggestion: 'reply', draft: 'k1' },
      { id: 'aaaa0001:m2', from: 'Robin', subject: 'Keys for the weekend', date: '2026-12-08T12:00:00Z', inbox: 'alex@gmail.example', suggestion: 'maybe', draft: '' }] } });
    if (!m) return route.fulfill({ json: S });
    const [, key, act] = m;
    if (!key) return route.fulfill({ json: { drafts: Object.entries(D).map(([k, d]) => ({ key: k, ...d })) } });
    if (!act) return route.fulfill({ json: { key, ...D[key], to: [D[key].to], cc: [], bcc: [], text: 'Hello.', version: 'v1', inbox: 'alex@gmail.example', kind: 'gmail', can_send: true, outside: [], undo_s: 0 } });
    if (act === 'send') {
      sends.push(key);
      if (D[key].outside) return route.fulfill({ status: 409, json: { error: 'refused', code: 'confirm_outside', message: 'New address.', outside: [D[key].to] } });
      D[key].state = 'waiting'; D[key].due = Math.floor(Date.now() / 1000) + 300;
      return route.fulfill({ json: { ok: true } });
    }
    if (act === 'undo') { D[key].state = 'saved'; delete D[key].due; return route.fulfill({ json: { ok: true } }); }
    return route.fulfill({ json: { ok: true } });
  });
  await page.goto(`${BASE}/#/email`); await page.waitForSelector('.email-page .email-drafts');
  ok(await page.locator('.email-drafts .email-row[data-draft]').count() === 3 && /To send \(3\)/.test(await page.locator('.email-drafts h2').textContent()), `${label}: the three drafts to send`);
  ok(/New email/.test(await page.locator('[data-draft="k2"]').textContent()) && /Reply/.test(await page.locator('[data-draft="k1"]').textContent()), `${label}: a new email and a reply say which they are`);
  ok(await page.locator('.email-send').isDisabled(), `${label}: Send waits for a tick`);
  const fits = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
  ok(fits, `${label}: nothing wider than the screen`);
  await press(page.locator('.email-all'));
  await page.waitForFunction(() => /Send 3/.test(document.querySelector('.email-send').textContent));
  ok(await page.locator('.email-pick:checked').count() === 3, `${label}: All ticks every draft`);
  await press(page.locator('.email-send'));
  await page.waitForSelector('[data-draft="k1"][data-state="waiting"]');
  ok(sends.length === 3 && await page.locator('[data-state="waiting"]').count() === 2, `${label}: the ticked ones are sent, each waiting with Undo`);
  ok(await page.locator('[data-draft="k2"][data-state="saved"]').count() === 1 && /2 on their way\. 1 not sent: open it to look/.test(await page.locator('.email-said').textContent()),
    `${label}: the one to a new address is kept to open (${await page.locator('.email-said').textContent()})`);
  await press(page.locator('[data-draft="k1"] button', { hasText: 'Undo' }));
  await page.waitForSelector('[data-draft="k1"][data-state="saved"]');
  ok(true, `${label}: Undo brings one back`);
  ok(await page.locator('.email-needs .email-need').count() === 2 && await page.locator('[data-email="aaaa0001:m1"] .email-open').count() === 1, `${label}: emails that may need a reply; one has its draft`);
  await press(page.locator('[data-email="aaaa0001:m1"] .email-open'));
  await page.waitForSelector('.mail-draft #mail-draft-subject');
  ok(true, `${label}: its draft opens in the sheet`);
  await page.keyboard.press('Escape'); await page.waitForSelector('.mail-draft', { state: 'detached' });
  await press(page.locator('[data-email="aaaa0001:m2"] .email-ask'));
  await page.waitForFunction(() => location.hash.startsWith('#/chat/gary'));
  ok(true, `${label}: "Draft a reply" goes to the agent's chat`);
  if (label === 'desktop') {
    await page.goto(`${BASE}/#/home`); await page.waitForTimeout(600);
    ok(await page.locator('.nav-links a[data-view="email"]').isVisible(), 'desktop: Email is in the side menu');
  }
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
