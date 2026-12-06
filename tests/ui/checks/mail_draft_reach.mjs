// Drafts to send, reachable beyond Settings, and the wait before sending (4 Dec).
// 1. Notifications: one item per draft that waits ("A reply to Sam is ready to send": the sender's name, nothing of the
//    email); Open brings that draft's own sheet (Settings › Email, #/settings/email/draft-<key>).
// 2. The chat with the agent that saved it: a line over the box, "Open draft": the same sheet.
// 3. Settings › Email › Wait before sending: five minutes unless you choose. After Send the sheet may be closed: the
//    row says "Sending at 14:32" with Undo and Send now.
// A made-up mail service: nothing here sends anything.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const sizes = [['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }],
               ['desktop', { viewport: { width: 1280, height: 860 } }]];
for (const [label, opts] of sizes) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const shot = (name) => page.screenshot({ path: `${process.argv[2]}/${opts.isMobile ? '' : 'desk/'}mail-reach-${name}-${label}.png` });
  const S = { agent: 'gary', agent_name: 'Quill', outlook_ready: true, is_admin: true, signin: null, mailboxes: [
    { id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', exclude: [], health: { synced: '2026-12-04T09:00:00Z', error: null },
      drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] };
  const D = {
    k1: { agent: 'gary', reply_from: 'Sam', inbox: 'alex@gmail.example', to: ['sam@example.org'], cc: [], bcc: [], subject: 'Re: Dinner on Friday', text: 'Yes, Friday works.\n\nAlex',
      v: 1, state: 'saved', why: '', can_send: true, outside: [], due: null, replying_to: { from: 'Sam', address: 'sam@example.org', subject: 'Dinner on Friday', date: '2026-12-03T18:00:00Z' } },
    k2: { agent: 'someone-else', reply_from: 'Lea', inbox: 'alex@gmail.example', to: ['lea@example.org'], cc: [], bcc: [], subject: 'Re: The invoice', text: 'Attached as asked.',
      v: 1, state: 'saved', why: '', can_send: true, outside: [], due: null, replying_to: null },
  };
  const asked = [], prefs = [];
  const left = (d) => (d.state === 'waiting' && d.due ? Math.max(0, Math.round(d.due - Date.now() / 1000)) : 0);
  const view = (k) => { const d = D[k]; return { key: k, ...d, version: `v${d.v}`, undo_s: left(d), saved: '2026-12-04T08:30:00Z' }; };
  const open = () => Object.entries(D).filter(([, d]) => d.state !== 'discarded');
  // The feed as the dashboard builds it (gateway/mail_connect.py draft_items): the sender's name only.
  const feed = () => open().filter(([, d]) => ['saved', 'waiting'].includes(d.state)).map(([k, d]) => ({ id: `maildraft:${k}`, kind: 'mail_draft', type: 'needs', ts: 1796371200, agent: d.agent,
    title: d.state === 'waiting' ? `A reply to ${d.reply_from} is waiting to be sent` : `A reply to ${d.reply_from} is ready to send`,
    text: d.state === 'waiting' ? 'It leaves shortly. Open it to undo, or to send it now.' : 'Read it, change it, then send it or discard it. Only you can send it.', link: `#/settings/email/draft-${k}` }));
  await page.route('**/api/v2/notifications', (route) => route.fulfill({ json: { items: feed(), seen_until: 0 } }));
  await page.route('**/api/v2/me/prefs', (route) => { if (route.request().method() === 'PUT') { prefs.push(JSON.parse(route.request().postData())); return route.fulfill({ json: { ok: true } }); } return route.fallback(); });
  await page.route('**/api/v2/mail**', async (route) => {
    const r = route.request(), u = new URL(r.url()), body = r.postData() ? JSON.parse(r.postData()) : null;
    const m = u.pathname.match(/\/mail\/outbox(?:\/([^/]+))?(?:\/(send|undo|now))?$/);
    if (!m) return r.method() === 'GET' ? route.fulfill({ json: S }) : route.fulfill({ status: 404, json: {} });
    const [, key, act] = m;
    if (!key) return route.fulfill({ json: { undo_s: 300, drafts: open().map(([k, d]) => ({ key: k, inbox: d.inbox, to: d.to.join(', '), subject: d.subject, saved: '2026-12-04T08:30:00Z',
      state: d.state, why: d.why, undo_s: left(d), due: d.state === 'waiting' ? d.due : null, sent: d.state === 'sent' ? '2026-12-04T09:10:00Z' : null, agent: d.agent, reply_from: d.reply_from })) } });
    const d = D[key];
    if (!d || d.state === 'discarded') return route.fulfill({ status: 409, json: { error: 'refused', code: 'gone', message: 'That draft is not here any more.' } });
    asked.push([r.method(), `${key}${act ? '/' + act : ''}`, body]);
    if (r.method() === 'GET') return route.fulfill({ json: view(key) });
    if (r.method() === 'DELETE') { d.state = 'discarded'; return route.fulfill({ json: { state: 'discarded' } }); }
    if (act === 'undo') { d.state = 'saved'; d.due = null; return route.fulfill({ json: { state: 'saved' } }); }
    if (act === 'now') { d.state = 'sent'; d.due = null; return route.fulfill({ json: { state: 'waiting', undo_s: 0 } }); }
    if (act === 'send') { d.state = 'waiting'; d.due = Date.now() / 1000 + 300; return route.fulfill({ json: { state: 'waiting', undo_s: 300, due: d.due } }); }
    return route.fulfill({ status: 400, json: {} });
  });
  const sheetOpen = async (subject) => await page.locator('.mail-draft').count() === 1 && await page.locator('#mail-draft-subject').inputValue() === subject;
  const closeSheet = async () => { await page.keyboard.press('Escape'); await page.waitForTimeout(500); if (await page.locator('.mail-draft').count()) { await press(page.locator('.mail-draft-close, .sheet-close').first()); await page.waitForTimeout(500); } };

  // 1. Notifications.
  await page.goto(`${BASE}#/noticeboard`); await page.waitForTimeout(2200);
  const items = page.locator('.notifications .feed-item', { hasText: 'ready to send' });
  ok(await items.count() === 2, `${label}: Notifications has one item per draft that waits (${await items.count()})`);
  const first = page.locator('.notifications .feed-item', { hasText: 'A reply to Sam is ready to send' }).first();
  const feedText = await page.locator('.notifications').textContent();
  ok(await first.count() === 1 && !/on Friday|Friday works|example\.org|Dinner/.test(feedText), `${label}: it names who the reply is to and nothing of the email`);
  await press(first); await page.waitForTimeout(400);
  await shot('bell');
  await press(first.locator('.feed-go')); await page.waitForTimeout(1800);
  ok(await sheetOpen('Re: Dinner on Friday'), `${label}: Open brings that draft's sheet (${await page.evaluate(() => location.hash)})`);
  ok(await page.evaluate(() => location.hash) === '#/settings/email', `${label}: on Settings › Email, the address tidied`);
  ok(await page.locator('.mail-draft-send').isEnabled() && await page.locator('.mail-draft-discard').isEnabled(), `${label}: the same sheet: Send and Discard`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing sideways`);
  await shot('bell-sheet');
  await closeSheet();
  ok(await page.locator('.mail-draft').count() === 0, `${label}: the sheet closes`);
  await page.reload(); await page.waitForTimeout(1800);
  ok(await page.locator('.mail-draft').count() === 0, `${label}: and does not come back by itself`);
  // A draft that is gone says so.
  await page.goto(`${BASE}#/settings/email/draft-nope`); await page.waitForTimeout(1800);
  ok(/not here any more/.test(await page.locator('.mail-draft-gone').textContent().catch(() => '')), `${label}: a link to a draft that is gone says so`);
  await closeSheet();

  // 2. The chat with the agent that saved it.
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2500);
  const strip = page.locator('.chat-drafts .chat-draft');
  ok(await strip.count() === 1 && /A reply to Sam is ready to send/.test(await strip.first().textContent()), `${label}: the chat has a line for the draft this agent saved, and not for another agent's (${await strip.count()})`);
  const box = await page.evaluate(() => { const a = document.querySelector('.chat-draft-open').getBoundingClientRect(), f = document.querySelector('form.composer, .chat form').getBoundingClientRect();
    return { h: a.height, above: a.bottom <= f.top + 1, wide: document.documentElement.scrollWidth > innerWidth + 1 }; });
  ok(box.above && !box.wide, `${label}: over the box you type in, nothing sideways`);
  ok(!opts.isMobile || box.h >= 43.5, `${label}: "Open draft" is a 44 px target (${Math.round(box.h)})`);
  await shot('chat');
  await press(page.locator('.chat-draft-open').first()); await page.waitForTimeout(900);
  ok(await sheetOpen('Re: Dinner on Friday') && /^#\/chat\/gary/.test(await page.evaluate(() => location.hash)), `${label}: "Open draft" opens the same sheet, over the chat`);
  await shot('chat-sheet');

  // 3. Send with a five-minute wait: the sheet says when, and may be closed.
  await press(page.locator('.mail-draft-send')); await page.waitForTimeout(700);
  const said = await page.locator('.mail-draft-msg').textContent();
  ok(/Sending at \d\d:\d\d\. You can close this/.test(said), `${label}: after Send the sheet says when it leaves ("${said}")`);
  ok(await page.locator('.mail-draft-undo').isVisible() && await page.locator('.mail-draft-now').isVisible() && await page.locator('.mail-draft-close').isVisible(), `${label}: Undo, Send now and Close`);
  await shot('waiting-sheet');
  await press(page.locator('.mail-draft-close')); await page.waitForTimeout(900);
  ok(D.k1.state === 'waiting' && await page.locator('.mail-draft').count() === 0, `${label}: closing it leaves it on its way`);
  ok(await page.locator('.chat-drafts .chat-draft').count() === 0, `${label}: the chat's line goes once it is on its way`);
  await page.goto(`${BASE}#/noticeboard`); await page.waitForTimeout(2000);
  ok(await page.locator('.notifications .feed-item', { hasText: 'A reply to Sam is waiting to be sent' }).count() === 1, `${label}: Notifications says it is waiting to be sent`);

  // The list: "Sending at …", Undo, Send now.
  await page.goto(`${BASE}#/settings/email`); await page.waitForTimeout(1800);
  const row = page.locator('.mail-outbox-row[data-draft="k1"]');
  ok(/Sending at \d\d:\d\d/.test(await row.textContent()), `${label}: the row says "Sending at …" (${(await row.textContent()).slice(0, 80)})`);
  ok(await row.locator('.mail-outbox-undo').isVisible() && await row.locator('.mail-outbox-now').isVisible(), `${label}: with Undo and Send now`);
  const fit = await page.evaluate(() => { const r = document.querySelector('.mail-outbox-row[data-draft="k1"]').getBoundingClientRect(); return [...document.querySelectorAll('.mail-outbox-acts .btn')].every((b) => { const x = b.getBoundingClientRect(); return x.left >= r.left - 1 && x.right <= r.right + 1; }) && document.documentElement.scrollWidth <= innerWidth + 1; });
  ok(fit, `${label}: the buttons fit the row, nothing sideways`);
  await shot('waiting-row');
  await press(row.locator('.mail-outbox-undo')); await page.waitForTimeout(900);
  ok(D.k1.state === 'saved' && await page.locator('.mail-outbox-row[data-draft="k1"] .st-open').count() === 1, `${label}: Undo makes it a draft again`);
  await press(page.locator('.mail-outbox-row[data-draft="k1"] .st-open')); await page.waitForTimeout(700);
  await press(page.locator('.mail-draft-send')); await page.waitForTimeout(600);
  await press(page.locator('.mail-draft-close')); await page.waitForTimeout(900);
  await press(page.locator('.mail-outbox-row[data-draft="k1"] .mail-outbox-now')); await page.waitForTimeout(900);
  ok(D.k1.state === 'sent' && asked.some((a) => a[1] === 'k1/now') && await page.locator('.mail-outbox-row[data-draft="k1"][data-state="sent"]').count() === 1, `${label}: Send now sends it, and the row says Sent`);

  // The setting.
  const wait = page.locator('.mail-wait');
  ok(await wait.count() === 1 && /Wait before sending/.test(await wait.textContent()), `${label}: Settings › Email has "Wait before sending"`);
  const pick = wait.locator('[data-choice="mail_send_wait"]');
  if (opts.isMobile) {
    ok(/5 minutes/.test(await pick.textContent()), `${label}: five minutes unless you choose ("${(await pick.textContent()).trim()}")`);
    await pick.tap(); await page.waitForTimeout(500);
    const names = await page.locator('.st-option').allTextContents();
    ok(names.length === 7 && /Send at once/.test(names[0]) && /30 minutes/.test(names[6]), `${label}: seven choices, from at once to 30 minutes (${names.length})`);
    await shot('wait');
    await page.locator('.st-option', { hasText: '10 minutes' }).tap(); await page.waitForTimeout(700);
  } else {
    ok(await pick.inputValue() === '300', `${label}: five minutes unless you choose (${await pick.inputValue()})`);
    ok(await pick.locator('option').count() === 7, `${label}: seven choices`);
    await pick.selectOption('600'); await page.waitForTimeout(700);
    await shot('wait');
  }
  ok(prefs.some((p) => p.mail_send_wait === '600'), `${label}: choosing saves it with your login (${JSON.stringify(prefs.at(-1))})`);
  ok(/Saved/.test(await page.locator('.mail-wait-note').textContent()), `${label}: and says so`);
  ok(!errs.length, `${label}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
