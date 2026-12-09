// Email (9 Dec, Beta): a mail page. Conversations in a list (Needs you, Inbox), the one picked beside it (a second
// screen on a phone): every email of it as it reads, and under it the draft that answers it, to change and send
// there; or a way to ask your agent for one. Ticked drafts are sent together; one to a new address is kept to open.
// A made-up mail service: nothing here sends anything.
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
  const phone = label === 'phone';
  const S = { agent: 'gary', agent_name: 'Quill', mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] };
  const D = {
    k1: { to: 'sam@example.org', subject: 'Re: Dinner on Friday', state: 'saved', saved: '2026-12-09T08:30:00Z', text: 'Yes, Friday at seven works.' },
    k2: { to: 'clerk@council.example', subject: 'Bins on our street', state: 'saved', saved: '2026-12-09T08:40:00Z', new_email: true, outside: true, text: 'Good afternoon.' },
    k3: { to: 'pat@example.org', subject: 'Re: The invoice', state: 'saved', saved: '2026-12-09T08:50:00Z', text: 'Attached.' },
  };
  const C = [
    { id: 'aaaa0001:m1', from: 'Sam Carter', subject: 'Dinner on Friday', date: '2026-12-08T18:00:00Z', inbox: 'alex@gmail.example', snippet: 'We thought the new place by the river.', suggestion: 'reply', count: 2, draft: 'k1' },
    { id: 'aaaa0001:m2', from: 'Robin', subject: 'Keys for the weekend', date: '2026-12-08T12:00:00Z', inbox: 'alex@gmail.example', snippet: 'Could you leave the keys with me?', suggestion: 'maybe', count: 1, draft: '' },
    { id: 'aaaa0001:m4', from: 'Pat', subject: 'The invoice', date: '2026-12-08T10:00:00Z', inbox: 'alex@gmail.example', snippet: 'Could you send it again?', suggestion: 'reply', count: 1, draft: 'k3' },
    { id: 'aaaa0001:m3', from: 'Parcel Service', subject: 'Your parcel is on its way', date: '2026-12-07T09:00:00Z', inbox: 'alex@gmail.example', snippet: 'Expected Thursday.', suggestion: 'no', count: 1, draft: '' }];
  const M = { m1: [{ id: 'a', date: '2026-12-07T10:00:00Z', mine: true, from: 'Alex', address: 'alex@gmail.example', to: 'sam@example.org', cc: '', text: 'Where were you thinking?', attachments: '' },
                   { id: 'b', date: '2026-12-08T18:00:00Z', mine: false, from: 'Sam Carter', address: 'sam@example.org', to: 'alex@gmail.example', cc: '', text: 'We thought the new place by the river.\n\nSam', attachments: 'menu.pdf' }],
              m2: [{ id: 'c', date: '2026-12-08T12:00:00Z', mine: false, from: 'Robin', address: 'robin@example.org', to: 'alex@gmail.example', cc: '', text: 'Could you leave the keys with me?', attachments: '' }] };
  const sends = [];
  await page.route('**/api/v2/mail**', async (route) => {
    const r = route.request(), u = new URL(r.url());
    if (u.pathname.endsWith('/mail/inbox')) return route.fulfill({ json: { mailboxes: 1, conversations: C.map((c) => ({ ...c, draft: c.draft && ['saved', 'waiting'].includes(D[c.draft].state) ? c.draft : '' })) } });
    const cm = u.pathname.match(/\/mail\/inbox\/(.+)$/);
    if (cm) { const id = decodeURIComponent(cm[1]), c = C.find((x) => x.id === id), k = id.split(':')[1];
      return c && M[k] ? route.fulfill({ json: { id, subject: c.subject, inbox: c.inbox, draft: c.draft, messages: M[k] } }) : route.fulfill({ status: 409, json: { error: 'refused', code: 'gone', message: 'That email is no longer in Logos\'s copy of your mailbox.' } }); }
    const m = u.pathname.match(/\/mail\/outbox(?:\/([^/]+))?(?:\/(send|undo|now))?$/);
    if (!m) return route.fulfill({ json: S });
    const [, key, act] = m;
    if (!key) return route.fulfill({ json: { drafts: Object.entries(D).map(([k, d]) => ({ key: k, inbox: 'alex@gmail.example', ...d })) } });
    if (!act) return route.fulfill({ json: { key, ...D[key], to: [D[key].to], cc: [], bcc: [], version: 'v1', inbox: 'alex@gmail.example', kind: 'gmail', can_send: true, outside: [], undo_s: D[key].state === 'waiting' ? 300 : 0 } });
    if (act === 'send') {
      sends.push(key);
      if (D[key].outside) return route.fulfill({ status: 409, json: { error: 'refused', code: 'confirm_outside', message: 'New address.', outside: [D[key].to], new_email: true } });
      D[key].state = 'waiting'; D[key].due = Math.floor(Date.now() / 1000) + 300;
      return route.fulfill({ json: { ok: true, undo_s: 300 } });
    }
    if (act === 'undo') { D[key].state = 'saved'; delete D[key].due; return route.fulfill({ json: { ok: true } }); }
    return route.fulfill({ json: { ok: true } });
  });
  await page.goto(`${BASE}/#/email`); await page.waitForSelector('.email-page .em-item');
  ok(await page.locator('.em-item').count() === 4 && await page.locator('.em-tab[aria-selected="true"] .em-count').textContent() === '4', `${label}: Needs you: three drafts and one email to answer, counted`);
  ok(!phone ? await page.locator('.email-page h1 .beta-tag').isVisible() : true, `${label}: marked Beta`);
  const first = page.locator('.em-item').first();
  ok(/Sam Carter/.test(await first.textContent()) && /We thought the new place/.test(await first.textContent()) && /Draft ready/.test(await first.textContent()), `${label}: a row says who, the subject, how it starts and that a draft is ready`);
  ok(/New email ready/.test(await page.locator('[data-draft="k2"]').textContent()) && /May need a reply/.test(await page.locator('[data-item="c/aaaa0001:m2"]').textContent()), `${label}: a new email and a "may need a reply" say so`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  // Open the conversation: the emails as they read, the draft under them.
  if (phone) { ok(await page.locator('.em-read').count() === 0, 'phone: the list alone first'); await press(first.locator('.em-open')); }
  await page.waitForSelector('.em-read .em-msg');
  ok(await page.locator('.em-read .em-msg').count() === 2 && await page.locator('.em-read .em-msg[open] .em-text').innerText().then((t) => /new place by the river/.test(t)), `${label}: the conversation opens: its emails, the newest one open to read`);
  ok(/menu\.pdf/.test(await page.locator('.em-read .em-att').textContent()) && await page.locator('.em-msg.mine').count() === 1, `${label}: your own email is marked, an attachment is named`);
  await page.waitForSelector('.em-read .em-reply #mail-draft-text');
  ok(await page.locator('#mail-draft-text').inputValue() === 'Yes, Friday at seven works.' && await page.locator('.em-reply .mail-draft-send').isVisible(), `${label}: the draft that answers it is under it, with Send`);
  if (phone) { ok(await page.locator('.em-list').count() === 0, 'phone: the conversation is a screen of its own'); await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); ok(true, 'phone: Back returns to the list'); }
  // An email with no draft: ask the agent for one.
  await press(page.locator('[data-item="c/aaaa0001:m2"] .em-open'));
  await page.waitForSelector('.em-read .em-ask');
  ok(/Ask Quill to draft a reply/.test(await page.locator('.em-ask').textContent()) && await page.locator('.em-read .em-msg[open]').count() === 1, `${label}: an email without a draft: read it, and ask the agent for a reply`);
  if (phone) { await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); }
  // Inbox: everything recent, the ones that need nothing too.
  await press(page.locator('.em-tab[data-tab="inbox"]'));
  await page.waitForFunction(() => document.querySelectorAll('.em-item').length === 4 && /Parcel Service/.test(document.querySelector('.em-list').textContent));
  ok(true, `${label}: Inbox lists every recent conversation`);
  await press(page.locator('.em-tab[data-tab="needs"]'));
  // Several at once.
  ok(await page.locator('.em-send').isDisabled(), `${label}: Send waits for a tick`);
  await press(page.locator('.em-all-box'));
  await page.waitForFunction(() => /Send 3/.test(document.querySelector('.em-send').textContent));
  await press(page.locator('.em-send'));
  await page.waitForSelector('[data-draft="k1"][data-state="waiting"]');
  ok(sends.length === 3 && await page.locator('.em-item[data-state="waiting"]').count() === 2 && /Sending at/.test(await page.locator('[data-draft="k1"]').textContent()), `${label}: the ticked ones are sent, each waiting`);
  ok(await page.locator('[data-draft="k2"][data-state="saved"]').count() === 1 && /2 on their way\. 1 not sent: open it \(a new address to check\)/.test(await page.locator('.em-said').textContent()),
    `${label}: the one to a new address is kept to open (${await page.locator('.em-said').textContent()})`);
  // A waiting one, opened: Undo is there.
  await press(page.locator('[data-draft="k1"] .em-open'));
  await page.waitForSelector('.em-reply .mail-draft-undo');
  await press(page.locator('.em-reply .mail-draft-undo'));
  await page.waitForFunction(() => /still in your Drafts/.test((document.querySelector('.mail-draft-msg') || {}).textContent || ''));
  ok(D.k1.state === 'saved', `${label}: Undo, from the conversation, brings it back`);
  // The agent is asked in its chat.
  if (phone) { await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); }
  await press(page.locator('[data-item="c/aaaa0001:m2"] .em-open'));
  await page.waitForSelector('.em-ask');
  await page.locator('.em-how').fill('Yes, Friday morning');
  await press(page.locator('.em-ask-go'));
  await page.waitForFunction(() => location.hash.startsWith('#/chat/gary'));
  const asked = await page.evaluate(() => sessionStorage.getItem('logos-ask') || '');
  ok(true, `${label}: "Draft a reply" goes to the agent's chat`);
  if (!phone) {
    await page.goto(`${BASE}/#/home`); await page.waitForTimeout(600);
    ok(await page.locator('.nav-links a[data-view="email"] .beta-tag').isVisible(), 'desktop: Email is in the side menu, marked Beta');
  }
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
