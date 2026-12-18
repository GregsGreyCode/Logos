// Email (9 Dec, Beta): a mail page. Conversations in a list (Needs you, Inbox), the one picked beside it (a second
// screen on a phone): every email of it as it reads, and under it the draft that answers it, to change and send
// there; or a way to ask your agent for one. Drafts lists every draft; Refresh; Mark as read (11 Dec: no ticks to send).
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
    { id: 'aaaa0001:m2', from: 'Robin', subject: 'Keys for the weekend', date: '2026-12-08T12:00:00Z', inbox: 'alex@gmail.example', snippet: 'Could you leave the keys with me?', suggestion: 'maybe', count: 1, draft: '', unread: true },
    { id: 'aaaa0001:m4', from: 'Pat', subject: 'The invoice', date: '2026-12-08T10:00:00Z', inbox: 'alex@gmail.example', snippet: 'Could you send it again?', suggestion: 'reply', count: 1, draft: 'k3' },
    { id: 'aaaa0001:m3', from: 'Parcel Service', subject: 'Your parcel is on its way', date: '2026-12-07T09:00:00Z', inbox: 'alex@gmail.example', snippet: 'Expected Thursday.', suggestion: 'no', count: 1, draft: '' }];
  const M = { m1: [{ id: 'a', date: '2026-12-07T10:00:00Z', mine: true, from: 'Alex', address: 'alex@gmail.example', to: 'sam@example.org', cc: '', text: 'Where were you thinking?', attachments: '' },
                   { id: 'b', date: '2026-12-08T18:00:00Z', mine: false, from: 'Sam Carter', address: 'sam@example.org', to: 'alex@gmail.example', cc: '', text: 'We thought the new place by the river: https://example.org/menu.\n\nSam', whole: 'We thought the new place by the river: https://example.org/menu.\n\nSam\n\nOn Monday Alex wrote:\n> Where were you thinking?', attachments: 'menu.pdf' }],
              m3: [{ id: 'd', date: '2026-12-07T09:00:00Z', mine: false, from: 'Parcel Service', address: 'post@parcel.example', to: 'alex@gmail.example', cc: '', text: 'Expected Thursday.', attachments: '' }],
              m2: [{ id: 'c', date: '2026-12-08T12:00:00Z', mine: false, from: 'Robin', address: 'robin@example.org', to: 'alex@gmail.example', cc: '', text: 'Could you leave the keys with me?\n\n' + 'A long paragraph about the weekend. '.repeat(120), attachments: '' }] };
  const sends = [], wrote = [], edits = [], marked = []; let empty = false, refreshed = 0;
  await page.route('**/api/v2/mail**', async (route) => {
    const r = route.request(), u = new URL(r.url());
    if (u.pathname.endsWith('/mail/refresh')) { refreshed += 1; return route.fulfill({ json: { ok: true, refreshed: 1, failed: [] } }); }
    const rd = u.pathname.match(/\/mail\/inbox\/(.+)\/read$/);
    if (rd) { const id = decodeURIComponent(rd[1]); marked.push(id); C.find((c) => c.id === id).unread = false; return route.fulfill({ json: { ok: true, read: 1 } }); }
    if (u.pathname.endsWith('/mail/search')) return route.fulfill({ json: { conversations: /keys/i.test(u.searchParams.get('q')) ? [{ ...C[1], suggestion: 'no', unread: false }] : [] } });
    if (u.pathname.endsWith('/mail/inbox') && empty) return route.fulfill({ json: { mailboxes: 1, conversations: [C[3]] } });
    if (u.pathname.endsWith('/mail/inbox')) return route.fulfill({ json: { mailboxes: 1, conversations: C.map((c) => ({ ...c, draft: c.draft && ['saved', 'waiting'].includes(D[c.draft].state) ? c.draft : '' })) } });
    const cm = u.pathname.match(/\/mail\/inbox\/(.+)$/);
    if (cm) { const id = decodeURIComponent(cm[1]), c = C.find((x) => x.id === id), k = id.split(':')[1];
      return c && M[k] ? route.fulfill({ json: { id, subject: c.subject, inbox: c.inbox, draft: c.draft && ['saved', 'waiting'].includes(D[c.draft].state) ? c.draft : '', messages: M[k], can_write: true } }) : route.fulfill({ status: 409, json: { error: 'refused', code: 'gone', message: 'That email is no longer in Logos\'s copy of your mailbox.' } }); }
    const m = u.pathname.match(/\/mail\/outbox(?:\/([^/]+))?(?:\/(send|undo|now))?$/);
    if (!m) return route.fulfill({ json: S });
    const [, key, act] = m;
    const body = r.postData() ? JSON.parse(r.postData()) : null;
    if (!key && r.method() === 'POST') { wrote.push(body); const k = `w${wrote.length}`;
      D[k] = { to: body.to || 'robin@example.org', subject: body.subject || 'Re: Keys for the weekend', state: 'saved', saved: '2026-12-09T09:00:00Z', text: body.text, new_email: !body.id };
      return route.fulfill({ json: { key: k } }); }
    if (!key && empty) return route.fulfill({ json: { drafts: [] } });
    if (key && !act && r.method() === 'PUT') { edits.push(body); if (body.to) D[key].to = body.to; D[key].text = body.text; }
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
  // The menu's dot (11 Dec): Email has one while something there needs you; Notifications keeps its number.
  if (phone) {          // 18 Dec: the bottom bar too, under the icon; Chats stands for Agents (an agent's unread answer)
    const at = await page.evaluate(async () => { (await import('/ui/noticeboard.js')).setDots(['calendar', 'agents']);
      const of = (v) => { const a = document.querySelector(`.tabbar a[data-view="${v}"]`), d = a && a.querySelector('.nav-dot'), i = a && a.querySelector('svg');
        if (!d) return null; const r = d.getBoundingClientRect(), ir = i.getBoundingClientRect(), ar = a.getBoundingClientRect();
        return { under: r.top >= ir.bottom - 1, inside: r.bottom <= ar.bottom, mid: Math.abs((r.left + r.right) / 2 - (ir.left + ir.right) / 2) < 2, w: r.width }; };
      return { calendar: of('calendar'), chat: of('chat'), lists: !!document.querySelector('.tabbar a[data-view="lists"] .nav-dot') }; });
    ok(at.calendar && at.calendar.under && at.calendar.inside && at.calendar.mid && at.calendar.w >= 6, `${label}: the bottom bar has a dot under Calendar's icon when something waits there (${JSON.stringify(at.calendar)})`);
    ok(!!at.chat && !at.lists, `${label}: Chats shows one for an agent's unread answer; Lists, where nothing waits, has none`);
  }
  if (!phone) { await page.waitForSelector('.nav-links a[data-view="email"] .nav-dot');
    ok(await page.locator('.nav-links a[data-view="noticeboard"] .nav-dot').count() === 0 && await page.locator('.nav-links a[data-view="lists"] .nav-dot').count() === 0, `${label}: the menu has a dot on Email, none where nothing waits`); }
  const first = page.locator('.em-item').first();
  ok(/Sam Carter/.test(await first.textContent()) && /We thought the new place/.test(await first.textContent()) && /Draft ready/.test(await first.textContent()), `${label}: a row says who, the subject, how it starts and that a draft is ready`);
  ok(/New email ready/.test(await page.locator('[data-draft="k2"]').textContent()) && /May need a reply/.test(await page.locator('[data-item="c/aaaa0001:m2"]').textContent()), `${label}: a new email and a "may need a reply" say so`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  ok(await page.locator('.em-item.unread').count() === 1 && await page.locator('[data-item="c/aaaa0001:m2"] .em-dot').count() === 1, `${label}: an unread one is marked`);
  // Open the conversation: the emails as they read, the draft under them.
  if (phone) { ok(await page.locator('.em-read').count() === 0, 'phone: the list alone first'); await press(first.locator('.em-open')); }
  await page.waitForSelector('.em-read .em-msg[open]');
  ok(await page.locator('.em-read .em-msg').count() === 2 && await page.locator('.em-read .em-msg[open] .em-text').innerText().then((t) => /new place by the river/.test(t)), `${label}: the conversation opens: its emails, the newest one open to read`);
  ok(await page.locator('.em-msg[open] .em-text a[href="https://example.org/menu"][target="_blank"][rel~="noopener"]').count() === 1, `${label}: a link in an email can be pressed (the full stop after it left out)`);
  await press(page.locator('.em-msg[open] .em-whole'));
  ok(/On Monday Alex wrote/.test(await page.locator('.em-msg[open] .em-text').innerText()), `${label}: "Show quoted text" shows the whole email`);
  ok(/menu\.pdf/.test(await page.locator('.em-read .em-att').textContent()) && await page.locator('.em-msg.mine').count() === 1, `${label}: your own email is marked, an attachment is named`);
  await page.waitForSelector('.em-read .em-reply #mail-draft-text');
  ok(await page.locator('#mail-draft-text').inputValue() === 'Yes, Friday at seven works.' && await page.locator('.em-reply .mail-draft-send').isVisible(), `${label}: the draft that answers it is under it, with Send`);
  if (phone) { ok(await page.locator('.em-list').count() === 0, 'phone: the conversation is a screen of its own'); await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); ok(true, 'phone: Back returns to the list'); }
  // An email with no draft: ask the agent for one.
  await press(page.locator('[data-item="c/aaaa0001:m2"] .em-open'));
  await page.waitForSelector('.em-read .em-ask');
  ok(!/Ask Quill to draft a reply/.test(await page.locator('.em-ask').textContent()) && /draft a reply/.test(await page.locator('.em-how').getAttribute('aria-label')) && await page.locator('.em-ask .em-ask-go').count() === 1 && await page.locator('.em-read .em-msg[open]').count() === 1, `${label}: an email without a draft: read it, and ask the agent for a reply`);
  if (phone) { await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); }
  // Inbox: everything recent, the ones that need nothing too.
  await press(page.locator('.em-tab[data-tab="inbox"]'));
  await page.waitForFunction(() => document.querySelectorAll('.em-item').length === 4 && /Parcel Service/.test(document.querySelector('.em-list').textContent));
  ok(true, `${label}: Inbox lists every recent conversation`);
  await press(page.locator('.em-tab[data-tab="needs"]'));
  // 11 Dec: nothing is sent from the list (no mailbox sends from Logos): no ticks, no "Send ticked".
  ok(await page.locator('.em-pick, .em-send, .em-all-box').count() === 0, `${label}: no ticks and no Send in the list`);
  // Drafts: every draft that waits, in one place.
  await press(page.locator('.em-tab[data-tab="drafts"]'));
  await page.waitForFunction(() => document.querySelectorAll('.em-item').length === 3 && document.querySelectorAll('.em-item[data-draft]').length === 3);
  ok(await page.locator('.em-tab[data-tab="drafts"] .em-count').textContent() === '3', `${label}: Drafts lists the three drafts, counted`);
  await press(page.locator('.em-tab[data-tab="needs"]'));
  // Refresh: the mailboxes are copied again now, then the list is read again.
  const before = refreshed;
  await press(page.locator('.em-refresh'));
  await page.waitForFunction(() => !document.querySelector('.em-refresh').disabled);
  ok(refreshed === before + 1 && await page.locator('.em-item').count() === 4, `${label}: Refresh asks for the mailboxes again`);
  // Mark as read: there on an unread conversation, gone once pressed, and the list's dot with it.
  await press(page.locator('[data-item="c/aaaa0001:m2"] .em-open'));
  await page.waitForSelector('.em-head .em-mark-read');
  await press(page.locator('.em-head .em-mark-read'));
  await page.waitForFunction(() => !document.querySelector('.em-mark-read'));
  if (phone) { await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); }
  ok(marked.join() === 'aaaa0001:m2' && await page.locator('.em-item.unread').count() === 0, `${label}: Mark as read marks it (${marked.join()}) and its dot goes`);
  // The draft under its conversation: To, then Subject, then the text; Cc behind its button; no "Replying to".
  await press(page.locator('[data-draft="k1"] .em-open'));
  await page.waitForSelector('.em-reply #mail-draft-text');
  const order = await page.evaluate(() => ['#mail-draft-to', '#mail-draft-subject', '#mail-draft-text'].map((q) => document.querySelector(q).getBoundingClientRect().top));
  ok(order[0] < order[1] && order[1] < order[2], `${label}: To, Subject, then the text (${order.map(Math.round).join(', ')})`);
  ok(await page.locator('.mail-draft-cc').isHidden() && await page.locator('.mail-draft-re').count() === 0 && !/Replying to/.test(await page.locator('.em-reply').innerText()), `${label}: Cc is hidden and "Replying to" is gone`);
  const toBox = await page.locator('#mail-draft-to').boundingBox(), ccBox = await page.locator('.mail-draft-cc-btn').boundingBox();
  ok(ccBox.x >= toBox.x + toBox.width - 1 && Math.abs((ccBox.y + ccBox.height / 2) - (toBox.y + toBox.height / 2)) < 12, `${label}: the Cc button is to the right of To`);
  await press(page.locator('.mail-draft-cc-btn'));
  const ccTop = await page.evaluate(() => document.querySelector('#mail-draft-cc').getBoundingClientRect().top);
  const tops = await page.evaluate(() => ['#mail-draft-to', '#mail-draft-subject'].map((q) => document.querySelector(q).getBoundingClientRect().top));
  ok(await page.locator('.mail-draft-cc').isVisible() && await page.locator('.mail-draft-cc-btn').count() === 0 && tops[0] < ccTop && ccTop < tops[1], `${label}: pressed, the Cc line comes under To`);
  await page.screenshot({ path: `${process.env.OUT || '/tmp'}/email-draft-${label}.png` });
  // Send, from the draft (this made-up mailbox can still send from Logos): it waits, with Undo.
  await press(page.locator('.em-reply .mail-draft-send'));
  await page.waitForFunction(() => document.querySelector('.em-reply .mail-draft-undo'));
  ok(sends.join() === 'k1' && D.k1.state === 'waiting', `${label}: Send from the draft: it waits`);
  if (phone) { await press(page.locator('.em-back')); await page.waitForSelector('[data-draft="k1"][data-state="waiting"]'); }
  // A waiting one, opened: Undo is there.
  await press(page.locator('[data-draft="k1"] .em-open'));
  await page.waitForSelector('.em-reply .mail-draft-undo');
  await press(page.locator('.em-reply .mail-draft-undo'));
  await page.waitForFunction(() => /still in your Drafts/.test((document.querySelector('.mail-draft-msg') || {}).textContent || ''));
  ok(D.k1.state === 'saved', `${label}: Undo, from the conversation, brings it back`);
  // Search, over the mailbox's copy.
  if (phone) { await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); }
  await page.locator('.em-search-in').fill('keys');
  await page.waitForFunction(() => document.querySelectorAll('.em-item').length === 1 && /Robin/.test(document.querySelector('.em-list').textContent));
  ok(await page.locator('.em-tabs').isHidden(), `${label}: search lists what was found`);
  await page.locator('.em-search-in').fill('zzz');
  await page.waitForFunction(() => /Nothing found/.test(document.querySelector('.em-list').textContent));
  await page.locator('.em-search-in').fill('');
  await page.waitForFunction(() => document.querySelectorAll('.em-item').length === 4);
  // Write the reply yourself.
  await press(page.locator('[data-item="c/aaaa0001:m2"] .em-open'));
  await page.waitForSelector('.em-own-go', { state: 'attached' });
  if (await page.locator('.em-reply-open').count()) await press(page.locator('.em-reply-open'));       // a phone: Reply opens the controls
  await press(page.locator('.em-own-go'));
  await page.locator('.em-own-text').fill('Yes, I will leave them with you.');
  await press(page.locator('.em-own .em-save'));
  await page.waitForFunction(() => document.querySelector('.em-own-go'));
  ok(wrote.length === 1 && wrote[0].id === 'aaaa0001:m2' && wrote[0].text === 'Yes, I will leave them with you.', `${label}: "Write it yourself" saves your own reply as a draft`);
  // A new email, and who it goes to changed in the editor.
  if (phone) { await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); }
  await press(page.locator('.em-new'));
  await page.waitForSelector('.em-compose');
  await page.locator('#em-to').fill('clerk@council.example'); await page.locator('#em-subject').fill('Street lights'); await page.locator('#em-text').fill('Two are out.');
  await press(page.locator('.em-compose .em-save'));
  await page.waitForSelector('.em-reply #mail-draft-to');
  ok(wrote.length === 2 && wrote[1].to === 'clerk@council.example' && wrote[1].subject === 'Street lights' && wrote[1].inbox === 'alex@gmail.example'
    && await page.locator('#mail-draft-to').inputValue() === 'clerk@council.example' && await page.locator('.em-reply .mail-draft-send').isVisible(), `${label}: New email: written, saved as a draft, then shown with Send`);
  ok(await page.locator('.mail-draft-save').isDisabled(), `${label}: Save changes waits for a change`);
  await page.locator('#mail-draft-to').fill('clerk@council.example, mayor@council.example');
  await press(page.locator('.mail-draft-save'));
  await page.waitForFunction(() => /Saved/.test((document.querySelector('.mail-draft-msg') || {}).textContent || ''));
  ok(edits.length === 1 && edits[0].to === 'clerk@council.example, mayor@council.example' && edits[0].cc === '', `${label}: who it goes to can be changed in the draft`);
  // The agent is asked in its chat.
  if (phone) { await press(page.locator('.em-back')); await page.waitForSelector('.em-item'); }
  await press(page.locator('[data-item="c/aaaa0001:m2"] .em-open'));
  await page.waitForSelector('.em-ask');
  if (await page.locator('.em-reply-open').count()) await press(page.locator('.em-reply-open'));       // a phone: Reply opens the controls
  await page.locator('.em-how').fill('Yes, Friday morning');
  await press(page.locator('.em-ask-go'));
  await page.waitForFunction(() => location.hash.startsWith('#/chat/gary'));
  const asked = await page.evaluate(() => sessionStorage.getItem('logos-ask') || '');
  ok(true, `${label}: "Draft a reply" goes to the agent's chat`);
  if (!phone) {
    empty = true;
    await page.goto(`${BASE}/#/home`); await page.reload(); await page.goto(`${BASE}/#/email`);
    await page.waitForSelector('.em-read .em-head');
    ok(await page.locator('.em-tab[data-tab="inbox"]').getAttribute('aria-selected') === 'true' && /Your parcel/.test(await page.locator('.em-read').textContent()), 'desktop: with nothing needing you, the Inbox is shown, its first email open');
    await press(page.locator('.em-tab[data-tab="needs"]'));
    await page.waitForSelector('.em-none');
    ok((await page.locator('.email-page').textContent()).split('Nothing needs you').length === 2 && await page.locator('.em-read .em-msg').count() === 0, 'desktop: Needs you, chosen while empty, says so once and opens nothing');
    empty = false;
    await page.goto(`${BASE}/#/home`); await page.reload(); await page.setViewportSize({ width: 1280, height: 700 }); await page.goto(`${BASE}/#/email/c/${encodeURIComponent('aaaa0001:m2')}`);
    await page.waitForSelector('.em-read .em-ask-go');
    const fold = await page.evaluate(() => { const b = document.querySelector('.em-ask-go').getBoundingClientRect(); return b.bottom <= innerHeight && b.top > 0; });
    ok(fold, 'desktop: "Draft a reply" is in view without scrolling');
    await page.goto(`${BASE}/#/home`); await page.waitForTimeout(600);
    ok(await page.locator('.nav-links a[data-view="email"] .beta-tag').isVisible(), 'desktop: Email is in the side menu, marked Beta');
  }
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
