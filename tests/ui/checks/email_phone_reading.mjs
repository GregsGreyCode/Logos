// Email on a phone (10 Dec, the review: "looks pretty horrendous"). A long thread whose newest email is one line over
// a whole quoted order confirmation: the subject keeps to two lines without its "RE:", the email opens as its own words,
// the ways to answer stay at the foot of the screen, a folded email shows its first words on a line of their own, and
// in the list an email that may need a reply can be dismissed without opening it. A made-up mail service.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const W = 390;
const ctx = await browser.newContext({ viewport: { width: W, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const SUBJECT = 'RE: Copy of invoice A25819780799. Please find your invoice attached.';
const QUOTE = Array.from({ length: 30 }, (_, i) => `<p>Order line ${i + 1}: forward planning, disclaimer and contact details of the shop.</p>`).join('');
const HTML = `<p>Alex</p><p>This reimbursement will be actioned for payment next week.</p><blockquote>${QUOTE}</blockquote>`;
const OWN = 'Alex\n\nThis reimbursement will be actioned for payment next week.';
let aside = false; const posts = [];
const conv = () => ({ id: 'aaaa0001:t1', from: 'Robin Shaw', subject: SUBJECT, date: '2026-12-10T12:58:00Z', inbox: 'alex@gmail.example', snippet: 'Alex This reimbursement will be actioned for payment next week', suggestion: aside ? 'no' : 'maybe', set_aside: aside, count: 5 });
const msg = (i, mine, text, extra = {}) => ({ id: `aaaa0001:m${i}`, date: `2026-12-09T1${i}:07:00Z`, mine, from: mine ? 'Alex' : 'Robin Shaw', address: mine ? 'alex@gmail.example' : 'robin@shop.example', to: mine ? 'robin@shop.example' : 'alex@gmail.example', cc: '', text, attachments: '', ...extra });
const MSGS = [msg(1, true, 'Afternoon Robin, I am looking for a copy of the invoice for the order placed last week.'), msg(2, false, 'Hi Alex. Thanks for getting in touch, could you send your bank details?'),
  msg(3, true, 'Hi Robin! My bank details are in the attached form.'), msg(4, false, 'Thank you! I have passed these on.'),
  msg(5, false, OWN, { whole: `${OWN}\n\n> ${'Order line: forward planning, disclaimer and contact details of the shop.\n> '.repeat(30)}` })];
await page.route('**/api/v2/mail**', async (route) => {
  const u = new URL(route.request().url());
  if (u.pathname.endsWith('/needs')) { const b = route.request().postDataJSON(); posts.push(b); aside = !b.needs; return route.fulfill({ json: { ok: true, needs: b.needs } }); }
  if (u.pathname.endsWith('/mail/inbox')) return route.fulfill({ json: { mailboxes: 1, conversations: [conv()] } });
  if (/\/html$/.test(u.pathname)) return route.fulfill({ json: /m5\/html$/.test(decodeURIComponent(u.pathname)) ? { designed: true, html: HTML, pictures: 0, always: false } : { designed: false, html: '', pictures: 0, always: false } });
  if (/\/files$/.test(u.pathname)) return route.fulfill({ json: { files: [] } });
  if (/\/mail\/inbox\/.+/.test(u.pathname)) return route.fulfill({ json: { id: 'aaaa0001:t1', subject: SUBJECT, inbox: 'alex@gmail.example', draft: '', can_write: true, messages: MSGS } });
  if (u.pathname.endsWith('/mail/outbox')) return route.fulfill({ json: { drafts: [] } });
  return route.fulfill({ json: { agent: 'gary', agent_name: 'Quill', mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] } });
});
const box = (sel) => page.locator(sel).first().evaluate((e) => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height }; });

// ── the list ──
await page.goto(`${BASE}/#/email`); await page.waitForSelector('.em-item'); await page.waitForTimeout(500);
const s = await box('.em-search-in'), n = await box('.em-new'), g = await box('.em-search .em-settings'), rf = await box('.em-search .em-refresh');
// 11 Dec: Refresh is a third icon beside it, so the search has a little less of the row.
ok(n.w <= 46 && g.w <= 46 && rf.w <= 46 && s.w >= W - 200 && await page.locator('.em-new-word').isHidden(), `the list: the search has the row; New email, Refresh and the settings are three icons (${Math.round(s.w)} px of ${W})`);
ok(await page.locator('.em-new').getAttribute('aria-label') === 'New email' && await page.locator('.em-search .em-settings').getAttribute('href') === '#/settings/email'
  && !/Inboxes and settings/.test(await page.locator('.em-side').innerText()), 'both are named for a screen reader, and no link stands under the list');
// 14 Dec: Dismiss is an × on the "Needs a reply" label (a tick read as "done"); small to see, a thumb's size to press.
const dx = await box('.em-item .em-dismiss');
const hit = await page.evaluate(([x, y]) => !!document.elementFromPoint(x, y)?.closest('.em-dismiss'), [dx.l + dx.w / 2 + 20, dx.t + dx.h / 2]);
ok(await page.locator('.em-item .em-chip.has-x .em-dismiss').count() === 1 && (await page.locator('.em-item .em-dismiss').innerText()).trim() === '\u00d7' && hit
  && /remove, no reply needed/.test(await page.locator('.em-item .em-dismiss').getAttribute('aria-label')), 'an email that may need a reply has an × on its label, pressable a thumb wide');
await page.screenshot({ path: `${process.argv[2]}/email-phone-list.png` });

// ── the conversation ──
await page.locator('.em-item .em-open').tap(); await page.waitForSelector('.em-msg[open]'); await page.waitForTimeout(1200);
const t = await box('.em-title'), hd = await box('.em-head');
ok(!/^RE:/i.test(await page.locator('.em-title').innerText()) && t.h <= 80 && t.w >= W - 130 && hd.h <= 125, `the subject: no "RE:", three lines at most across the screen (${Math.round(t.w)} × ${Math.round(t.h)} px; the head ${Math.round(hd.h)} px)`);
// 16 Dec: "No reply needed" is a button of words at the foot, beside Reply (it was an × on a label under the subject).
ok(await page.locator('.em-sub').count() === 0 && await page.locator('.em-head .em-needs').count() === 0 && (await page.locator('.em-foot-acts .em-needs-no').innerText()).trim() === 'No reply needed', 'nothing under the subject; No reply needed is a button at the foot');
const early = await box('.em-earlier'), newest = await box('.em-msg[open]');
ok((await page.locator('.em-earlier').innerText()).trim() === '4 earlier emails' && await page.locator('.em-msg:visible').count() === 1 && early.t >= hd.b - 1 && newest.t <= early.b + 2 && newest.t < 300,
  `the earlier emails are one row and the newest starts under it (at ${Math.round(newest.t)} px)`);
ok(await page.locator('.em-msg[open] .em-msg-to').isHidden(), "the sender's address is not shown");
await page.locator('.em-msg[open] .em-msg-who').tap();
ok(/robin@shop\.example/.test(await page.locator('.em-msg[open] .em-msg-to').innerText()) && await page.locator('.em-msg[open] .em-text').isVisible(), 'a press on the name shows it, the email still open');
await page.locator('.em-msg[open] .em-msg-who').tap();
const bar0 = await box('.em-reply.docked');
ok(await page.locator('.em-reply-open').isVisible() && await page.locator('.em-foot-acts .em-needs-no').isVisible() && await page.locator('.em-ask-go').isHidden() && bar0.h <= 80, `the reply starts as Reply and No reply needed, one row (${Math.round(bar0.h)} px)`);
await page.locator('.em-reply-open').tap(); await page.waitForTimeout(250);
const bar = await box('.em-reply.docked'), nav = await box('.tabbar');
ok(bar.l <= 0.5 && bar.r >= W - 0.5 && bar.b <= nav.t + 1 && bar.b >= nav.t - 2 && bar.t > 844 / 2 && await page.locator('.em-ask-go').isVisible(), `the ways to answer are a bar at the foot of the screen, on the tab bar (${Math.round(bar.t)} to ${Math.round(bar.b)}, tab bar at ${Math.round(nav.t)})`);
ok(bar.h <= 120 && await page.locator('.em-ask-row .em-own-go').getAttribute('aria-label') === 'Write it yourself' && (await page.locator('.em-ask-go').innerText()).trim() === 'Draft' && /Quill/.test(await page.locator('.em-how').getAttribute('placeholder'))
  && await page.locator('.em-reply .em-needs').isHidden(), `opened: what to say to Quill, a pencil to write it yourself, Draft (${Math.round(bar.h)} px)`);
const lastCard = page.locator('.em-msg').last();
ok(await lastCard.locator('.em-text').isVisible() && !(await lastCard.locator('.em-frame').isVisible()) && /actioned for payment/.test(await lastCard.locator('.em-text').innerText())
  && !/Order line/.test(await lastCard.locator('.em-text').innerText()), 'the newest email opens as its own words, not the quoted emails under them');
ok(await lastCard.locator('.em-whole').isVisible() && /As designed/.test(await lastCard.locator('.em-frame-bar').innerText()), '"Show quoted text" and "As designed" are a press away');
await page.screenshot({ path: `${process.argv[2]}/email-phone-read.png` });
await page.locator('.em-earlier').tap(); await page.waitForTimeout(300);
const newest2 = await box('.em-msg[open]');
ok(await page.locator('.em-msg:visible').count() === 5 && await page.locator('.em-earlier').isHidden() && (Math.abs(newest2.t - newest.t) <= 2 || await page.evaluate(() => scrollY + innerHeight >= document.documentElement.scrollHeight - 2)),
  `pressed, the four are above it in order and the email being read has not moved, as far as the page can scroll (${Math.round(newest.t)} to ${Math.round(newest2.t)})`);
const card = await box('.em-msg'), peek = await box('.em-msg .em-msg-peek'), whoB = await box('.em-msg .em-msg-who');
ok(card.w >= W - 34 && peek.t >= whoB.b - 1 && peek.w >= W - 60, `a folded email is the width of the screen, its first words on their own line (${Math.round(peek.w)} px)`);
ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing runs off the side');
await page.screenshot({ path: `${process.argv[2]}/email-phone-read-earlier.png` });
await lastCard.locator('.em-frame-bar button', { hasText: 'As designed' }).tap(); await page.waitForTimeout(900);
const fr = await box('.em-msg .em-frame');
ok(await lastCard.locator('.em-frame').isVisible() && fr.w >= W - 34, `As designed: the frame is the width of the screen (${Math.round(fr.w)} px)`);
await page.evaluate(() => scrollTo(0, 600)); await page.waitForTimeout(300);
// 11 Dec: Draft was pushed off the screen where the page's padding is not 16 px.
const go = await box('.em-ask-go');
ok(go.r <= W - 4 && go.l > W / 2, `Draft is whole, inside the screen (${Math.round(go.l)}-${Math.round(go.r)} of ${W})`);
// a long name for the agent, large words: the box to type in gives way, Draft does not move
await page.evaluate(() => { document.querySelector('.em-how').style.minWidth = ''; document.querySelector('.em-ask-row').style.fontSize = '22px'; document.querySelector('.em-ask-go').style.fontSize = '22px'; }); await page.waitForTimeout(200);
const go4 = await box('.em-ask-go');
ok(go4.r <= W - 4, `and with large words (${Math.round(go4.r)} of ${W})`);
await page.evaluate(() => { document.querySelector('.em-ask-row').style.fontSize = ''; document.querySelector('.em-ask-go').style.fontSize = ''; }); await page.waitForTimeout(200);
const bar2 = await box('.em-reply.docked');
ok(Math.abs(bar2.b - nav.t) <= 2, 'scrolled down the long email, the bar is still at the foot');
await page.screenshot({ path: `${process.argv[2]}/email-phone-read-designed.png` });
await page.locator('.em-own-go').tap(); await page.waitForSelector('.em-own-text'); await page.waitForTimeout(300);
ok(await page.locator('.em-reply.docked').evaluate((e) => getComputedStyle(e).position) !== 'sticky', 'Write it yourself: the bar lets go of the foot, the box to write in is the end of the page');
ok(await page.locator('.em-ask-go').isHidden() && await page.locator('.em-save').isVisible(), 'and it holds only the box and Save draft');
await page.screenshot({ path: `${process.argv[2]}/email-phone-read-write.png` });

// ── Dismiss, from the list ──
await page.locator('.em-back').tap(); await page.waitForSelector('.em-item');
await page.locator('.em-item .em-dismiss').tap(); await page.waitForFunction(() => !document.querySelector('.em-dismiss')); await page.waitForTimeout(400);
ok(posts.length === 1 && posts[0].needs === false && /No reply needed/.test(await page.locator('.em-list').innerText()), `Dismiss in the list is kept without opening the email; the Inbox says no reply needed (${JSON.stringify(posts)})`);
ok(!errs.length, `no page errors ${errs.join(' | ')}`);
await browser.close();
