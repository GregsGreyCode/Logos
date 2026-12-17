// E3 step 2 (4 Dec): "Drafts to send" in Settings › Email. A draft your agent saved opens in a sheet (from, to, the
// email it answers, subject and text); you can change it, discard it, or press Send: an Undo during the wait, a
// second question when someone outside the conversation would get it, a draft that changed since it was shown is
// shown again instead of sent, a failure says why and keeps it, and an Outlook mailbox that cannot send says
// "Reconnect to allow sending". A made-up mail service: nothing here sends anything.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const sizes = [['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }],
               ['desktop', { viewport: { width: 1280, height: 860 } }]];
for (const [label, opts] of sizes) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const S = { agent: 'gary', agent_name: 'Quill', outlook_ready: true, is_admin: true, signin: null, mailboxes: [
    { id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', exclude: [], health: { synced: '2026-12-04T09:00:00Z', error: null },
      drafts: true, can_draft: true, drafts_state: 'on', can_send: true },
    { id: 'bbbb0001', kind: 'outlook', address: 'alex@hotmail.example', exclude: [], health: { synced: '2026-12-04T09:00:00Z', error: null },
      drafts: true, can_draft: true, drafts_state: 'on', can_send: false }] };
  // The made-up service: the drafts as the mailbox has them, and what was asked of it.
  const D = {
    k1: { inbox: 'alex@gmail.example', kind: 'gmail', to: ['sam@example.org'], cc: [], bcc: [], subject: 'Re: Dinner on Friday', text: 'Yes, Friday works.\n\nAlex',
      v: 1, state: 'saved', why: '', can_send: true, outside: [], replying_to: { from: 'Sam', address: 'sam@example.org', subject: 'Dinner on Friday', date: '2026-12-03T18:00:00Z' } },
    k2: { inbox: 'alex@gmail.example', kind: 'gmail', to: ['sam@example.org'], cc: ['stranger@elsewhere.example'], bcc: [], subject: 'Re: The invoice', text: 'Attached as asked.',
      v: 1, state: 'saved', why: '', can_send: true, outside: ['stranger@elsewhere.example'], replying_to: null },
    k3: { inbox: 'alex@hotmail.example', kind: 'outlook', to: ['clerk@council.example'], cc: [], bcc: [], subject: 'RE: Giving notice', text: 'I will bring both.',
      v: 1, state: 'saved', why: '', can_send: false, outside: [], replying_to: null },
  };
  const asked = []; let failNext = false, undoS = 2;
  const view = (k) => { const d = D[k]; return { key: k, ...d, version: `v${d.v}`, undo_s: 0, saved: '2026-12-04T08:30:00Z' }; };
  const refuse = (route, code, message, more = {}) => route.fulfill({ status: 409, json: { error: 'refused', code, message, ...more } });
  await page.route('**/api/v2/mail**', async (route) => {
    const r = route.request(), u = new URL(r.url()), body = r.postData() ? JSON.parse(r.postData()) : null;
    const m = u.pathname.match(/\/mail\/outbox(?:\/([^/]+))?(?:\/(send|undo))?$/);
    if (!m) {
      if (r.method() === 'GET') return route.fulfill({ json: S });
      asked.push([r.method(), u.pathname, body]);
      if (u.pathname.endsWith('/outlook')) { S.signin = { state: 'waiting', code: 'ABCD1234', url: 'https://microsoft.example/devicelogin', expires: 9e9, send: body.send === true }; return route.fulfill({ json: S.signin }); }
      return route.fulfill({ status: 404, json: {} });
    }
    const [, key, act] = m;
    if (!key) return route.fulfill({ json: { undo_s: undoS, drafts: Object.entries(D).filter(([, d]) => d.state !== 'discarded' && d.state !== 'gone').map(([k, d]) => ({ key: k, inbox: d.inbox,
      to: [...d.to, ...d.cc].join(', '), subject: d.subject, saved: '2026-12-04T08:30:00Z', state: d.state, why: d.why, undo_s: 0, sent: d.state === 'sent' ? '2026-12-04T09:10:00Z' : null })) } });
    const d = D[key];
    if (!d || d.state === 'discarded' || d.state === 'gone') return refuse(route, 'gone', 'This draft is no longer in your Drafts.');
    asked.push([r.method(), `${key}${act ? '/' + act : ''}`, body]);
    if (r.method() === 'GET') return route.fulfill({ json: view(key) });
    if (r.method() === 'DELETE') { d.state = 'discarded'; return route.fulfill({ json: { state: 'discarded' } }); }
    if (r.method() === 'PUT') {
      if (body.version !== `v${d.v}`) return refuse(route, 'changed', 'This draft changed since you opened it.');
      d.subject = body.subject; d.text = body.text.trim(); d.v += 1; d.state = 'saved'; d.why = '';
      return route.fulfill({ json: view(key) });
    }
    if (act === 'undo') { if (d.state !== 'waiting') return refuse(route, '', 'Too late to undo: it has been sent.'); d.state = 'saved'; clearTimeout(d.timer); return route.fulfill({ json: { state: 'saved' } }); }
    if (act === 'send') {
      if (!d.can_send) return refuse(route, 'reconnect', 'This mailbox was connected without permission to send.');
      if (body.version !== `v${d.v}`) return refuse(route, 'changed', 'This draft changed since you opened it.');
      if (d.outside.length && body.confirm_outside !== true) return refuse(route, 'confirm_outside', 'This goes to someone who is not in the conversation.', { outside: d.outside });
      d.state = 'waiting';
      d.timer = setTimeout(() => { if (d.state !== 'waiting') return; if (failNext) { failNext = false; d.state = 'failed'; d.why = 'Gmail refused the login.'; } else d.state = 'sent'; }, undoS * 1000);
      return route.fulfill({ json: { state: 'waiting', undo_s: undoS } });
    }
    return route.fulfill({ status: 400, json: {} });
  });
  const sends = () => asked.filter((a) => a[1].endsWith('/send'));
  const shot = (name) => page.screenshot({ path: `${process.argv[2]}/${opts.isMobile ? '' : 'desk/'}mail-send-${name}-${label}.png` });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings/email`); await page.waitForTimeout(1800);

  // The list.
  const rows = page.locator('.mail-outbox .mail-outbox-row');
  ok(await rows.count() === 3, `${label}: Drafts to send lists the three drafts (${await rows.count()})`);
  ok(/Only you can send these; Quill never can/.test(await page.locator('.mail-outbox').textContent()), `${label}: the group says only you can send`);
  ok(/Re: Dinner on Friday/.test(await rows.nth(0).textContent()) && /To sam@example\.org/.test(await rows.nth(0).textContent()), `${label}: a row has the subject and who it is to`);
  const order = await page.evaluate(() => { const a = document.querySelector('.mail-outbox'), b = document.querySelector('.mail-list'); return a && b && !document.querySelector('.settings-body .mail-drafts-group, .page > * .mail-page > .mail-drafts-group') && b.getBoundingClientRect().top < a.getBoundingClientRect().top; });
  ok(order, `${label}: it sits under the mailboxes, with no Reply drafts group on the page`);
  ok(await page.getByRole('button', { name: 'Reconnect alex@hotmail.example to allow sending' }).count() === 1, `${label}: the Outlook mailbox that cannot send has "Reconnect to allow sending"`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing sideways`);
  await shot('list');
  // While Logos sends no email at all (as it ships: mail_service.SEND_FROM_LOGOS off), nobody is asked to reconnect.
  S.sends_from_logos = false;
  await page.reload(); await page.waitForTimeout(1800);
  ok(await page.locator('.mail-outbox-row').count() === 3 && await page.locator('.mail-send-reconnect-row').count() === 0, `${label}: no "Reconnect to allow sending" while Logos sends nothing`);
  delete S.sends_from_logos;
  await page.reload(); await page.waitForTimeout(1800);

  // Open one: what it says, who to, what it answers.
  await press(rows.nth(0).locator('.st-open')); await page.waitForTimeout(600);
  const sheetText = await page.locator('.mail-draft').textContent();
  ok(/From alex@gmail\.example/.test(sheetText) && await page.locator('#mail-draft-to').inputValue() === 'sam@example.org' && /Replying to Sam: Dinner on Friday/.test(sheetText), `${label}: the sheet shows the mailbox, who it goes to and the email it answers`);
  ok(!/null|undefined/.test(sheetText), `${label}: no stray "null" in the sheet`);
  ok(await page.locator('#mail-draft-subject').inputValue() === 'Re: Dinner on Friday' && (await page.locator('#mail-draft-text').inputValue()).startsWith('Yes, Friday works.'), `${label}: and the subject and text, in fields`);
  ok(await page.locator('.mail-draft-save').isDisabled() && await page.locator('.mail-draft-send').isEnabled(), `${label}: Save changes is greyed until something changed; Send is there`);
  const sizeOf = await page.evaluate(() => [...document.querySelectorAll('.mail-draft-actions .btn')].map((b) => b.getBoundingClientRect().height));
  ok(sizeOf.every((x) => x >= 43.5), `${label}: the buttons are 44 px targets (${sizeOf.map(Math.round)})`);
  await shot('draft');

  // Edit, then Send: the change is saved first, and what is sent is the new version.
  await page.locator('#mail-draft-text').fill('Yes, Friday works. 7 pm?\n\nAlex');
  ok(await page.locator('.mail-draft-save').isEnabled(), `${label}: typing turns Save changes on`);
  await press(page.locator('.mail-draft-send')); await page.waitForTimeout(500);
  const put = asked.find((a) => a[0] === 'PUT' && a[1] === 'k1');
  ok(put && put[2].version === 'v1' && /7 pm/.test(put[2].text) && sends().length === 1 && sends()[0][2].version === 'v2' && !sends()[0][2].confirm_outside, `${label}: Send saves the change, then sends that version (${JSON.stringify(sends()[0] && sends()[0][2])})`);
  ok(/Sending in \d s/.test(await page.locator('.mail-draft-msg').textContent()) && await page.locator('.mail-draft-undo').isVisible(), `${label}: a countdown and Undo`);
  ok(await page.locator('.mail-draft-send').count() === 0 && await page.locator('#mail-draft-text').isDisabled(), `${label}: nothing else to press meanwhile`);
  await shot('undo');
  await press(page.locator('.mail-draft-undo')); await page.waitForTimeout(600);
  ok(D.k1.state === 'saved' && /Not sent: it is still in your Drafts/.test(await page.locator('.mail-draft-msg').textContent()) && await page.locator('.mail-draft-send').isEnabled(), `${label}: Undo stops it, and the draft is back`);
  await press(page.locator('.mail-draft-send')); await page.waitForTimeout(undoS * 1000 + 2600);
  ok(D.k1.state === 'sent' && /Sent from alex@gmail\.example/.test(await page.locator('.mail-draft-sent').textContent()), `${label}: left alone, it is sent, and the sheet says so`);
  await shot('sent');
  await press(page.getByRole('button', { name: 'Done' })); await page.waitForTimeout(700);
  ok(await page.locator('.mail-outbox-row[data-state="sent"]').count() === 1 && await page.locator('.mail-outbox-row[data-state="sent"] .st-open').count() === 0, `${label}: the list shows it as sent, no longer to open`);

  // Someone outside the conversation: a second question; No sends nothing.
  await press(page.locator('.mail-outbox-row[data-draft="k2"] .st-open')); await page.waitForTimeout(600);
  ok(/Not in the conversation: stranger@elsewhere\.example/.test(await page.locator('.mail-draft-outside').textContent()), `${label}: someone outside the conversation is pointed out in the draft`);
  await shot('outside');
  const before = sends().length;
  await press(page.locator('.mail-draft-send')); await page.waitForTimeout(600);
  const dlg = page.locator('dialog[open], [role="dialog"], [role="alertdialog"]').filter({ hasText: 'Send outside this conversation?' }).last();
  ok(await dlg.count() === 1 && /stranger@elsewhere\.example is not in the conversation/.test(await dlg.textContent()), `${label}: Send asks once more, naming them`);
  await shot('outside-ask');
  await press(dlg.getByRole('button', { name: 'Cancel' })); await page.waitForTimeout(500);
  ok(D.k2.state === 'saved' && sends().length === before + 1 && !sends().some((a) => a[1] === 'k2/send' && a[2].confirm_outside), `${label}: Cancel sends nothing`);
  // A draft that changed since it was shown (in the mail app): not sent, shown again.
  D.k2.v += 1; D.k2.text = 'Changed in the mail app.'; D.k2.outside = []; D.k2.cc = [];
  await press(page.locator('.mail-draft-send')); await page.waitForTimeout(800);
  ok(D.k2.state === 'saved' && /changed since you opened it, so nothing was sent/.test(await page.locator('.mail-draft-msg').textContent())
    && await page.locator('#mail-draft-text').inputValue() === 'Changed in the mail app.', `${label}: a draft that changed since it was shown is not sent; it is shown as it is now`);
  await shot('changed');
  // A failure says why and keeps the draft.
  failNext = true;
  await press(page.locator('.mail-draft-send')); await page.waitForTimeout(undoS * 1000 + 2800);
  ok(D.k2.state === 'failed' && /Not sent: Gmail refused the login\./.test(await page.locator('.mail-draft-msg').textContent()) && await page.locator('.mail-draft-send').isEnabled(), `${label}: a failed send says why and keeps the draft to try again`);
  await shot('failed');
  // Discard asks first.
  await press(page.locator('.mail-draft-discard')); await page.waitForTimeout(400);
  const dd = page.locator('dialog[open], [role="dialog"], [role="alertdialog"]').filter({ hasText: 'Discard this draft?' }).last();
  ok(await dd.count() === 1, `${label}: Discard asks first`);
  await press(dd.getByRole('button', { name: 'Discard' })); await page.waitForTimeout(900);
  ok(D.k2.state === 'discarded' && await page.locator('.mail-outbox-row[data-draft="k2"]').count() === 0 && await page.locator('.mail-draft').count() === 0, `${label}: then it is gone from the list`);

  // The Outlook mailbox without permission to send: no Send, a way to reconnect, never a send request.
  await press(page.locator('.mail-outbox-row[data-draft="k3"] .st-open')); await page.waitForTimeout(600);
  ok(await page.locator('.mail-draft-send').isHidden() && /connected without permission to send/.test(await page.locator('.mail-draft-cannot').textContent()), `${label}: a mailbox that cannot send shows no Send, and says why`);
  await shot('reconnect');
  await press(page.locator('.mail-draft-cannot .mail-send-reconnect')); await page.waitForTimeout(1200);
  const rc = asked.find((a) => a[1].endsWith('/mail/outlook'));
  ok(rc && rc[2].box === 'bbbb0001' && rc[2].send === true && !sends().some((a) => a[1] === 'k3/send'), `${label}: "Reconnect to allow sending" starts the sign-in for that mailbox, asking to send (${JSON.stringify(rc && rc[2])})`);
  ok(/save reply drafts and send/.test(await page.locator('.mail-walk').textContent()) && /your agent never can/.test(await page.locator('.mail-walk').textContent()), `${label}: the sign-in step says what is asked, and that the agent never sends`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing sideways`);
  ok(!errs.length, `${label}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
