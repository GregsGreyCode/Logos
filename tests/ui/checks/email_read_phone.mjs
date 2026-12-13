// Email reading view, content first (12 Dec): on a phone the subject is a heading of body size (three lines at most, the
// whole width), the tools are a row above it, the sender is "name · time" with the other recipients folded to "to me, +2"
// (a press opens the list), the pictures and plain-text controls are separate pills (no stray "·"), a blocked picture shows
// no broken-image glyph, the email goes edge to edge, and the reply is one "Reply" button that opens the controls.
// A made-up mail service. BEFORE=1 saves the *_before screenshot (the look before this change).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.env.OUT || 'tests/ui/out';
const SUBJECT = '[Example/Project] Run failed: Tests - v2 (4547fb2) and a long tail of words to make it wrap';
const HTML = '<table width="600"><tr><td><img src="https://pictures.example/logo.png" alt="Project logo" width="120" height="40"><h2>Run failed</h2><p>The Tests workflow failed on the v2 branch. Open the run to see which step.</p>'
  + '<img src="https://pictures.example/hero.png" alt="Banner" width="560" height="120"><p><a href="https://ci.example/run/1">View the run</a></p></td></tr></table>';
const conv = { id: 'aaaa0001:t1', from: 'CI Bot', subject: SUBJECT, date: '2026-12-12T08:00:00Z', inbox: 'alex@gmail.example', snippet: 'Run failed', suggestion: 'no', count: 1 };
const M = { id: 'aaaa0001:m1', date: '2026-12-12T08:00:00Z', mine: false, from: 'CI Bot', address: 'ci@example.org', to: 'alex@gmail.example', cc: 'Sam Lee <sam@team.example>, kim@team.example', text: 'The Tests workflow failed on the v2 branch.', attachments: '' };
const step = async (opts, label, looks) => {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await ctx.route('https://pictures.example/**', (r) => r.abort());
  await page.route('**/api/v2/mail**', async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname.endsWith('/mail/inbox')) return route.fulfill({ json: { mailboxes: 1, conversations: [conv] } });
    if (/\/html$/.test(u.pathname)) return route.fulfill({ json: { designed: true, html: HTML, pictures: 2, always: false } });
    if (/\/files$/.test(u.pathname)) return route.fulfill({ json: { files: [] } });
    if (/\/mail\/inbox\/.+/.test(u.pathname)) return route.fulfill({ json: { id: conv.id, subject: SUBJECT, inbox: 'alex@gmail.example', draft: '', can_write: true, messages: [M] } });
    if (u.pathname.endsWith('/mail/outbox')) return route.fulfill({ json: { drafts: [] } });
    return route.fulfill({ json: { agent: 'gary', agent_name: 'Finn', mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'alex@gmail.example', drafts: true, can_draft: true, drafts_state: 'on', can_send: true }] } });
  });
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const look = (l, m) => page.evaluate(([a, b]) => { const d = document.documentElement.dataset; d.look = a; d.mode = b; d.theme = b; d.read = 'sans'; }, [l, m]);
  await page.goto(`${BASE}/#/email`); await page.waitForSelector('.em-item'); await look(...looks[0]);
  if (opts.isMobile) await press(page.locator('.em-item .em-open'));
  await page.waitForSelector('.em-msg[open]'); await page.waitForTimeout(1200);
  const box = (sel) => page.locator(sel).first().evaluate((e) => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height }; });
  const shot = (name) => page.screenshot({ path: `${OUT}/${name}.png` });
  if (!opts.isMobile) {
    ok(await page.locator('.em-reply-open').count() === 0 && await page.locator('.em-how').isVisible() && await page.locator('.em-ask-go').isVisible(), 'desktop: the reply controls stay in view, no Reply button');
    ok(/to /.test(await page.locator('.em-msg[open] .em-msg-to').innerText()) && /sam@team\.example/.test(await page.locator('.em-msg[open] .em-msg-to').innerText()) && await page.locator('.em-to-sum').isHidden(), 'desktop: the recipients are listed in full');
    await shot('email_read_desktop'); ok(!errs.length, `no page errors ${errs.join(' | ')}`); await ctx.close(); return;
  }
  const bef = process.env.BEFORE ? '_before' : '';
  await shot(`email_read_phone_amber${bef}`);
  if (process.env.BEFORE) { await ctx.close(); return; }
  const H = opts.viewport.height, W = opts.viewport.width;
  const hd = await box('.em-head'), body = await box('.em-msg[open] .em-frame-bar'), t = await box('.em-title');
  ok(body.t - hd.t <= 0.22 * H, `the header (top of the page to the email's first control) is ${Math.round(body.t - hd.t)} px of ${H}, at most 22%`);
  const fs = await page.locator('.em-title').evaluate((e) => parseFloat(getComputedStyle(e).fontSize));
  ok(fs <= 17 && t.h <= 3 * fs * 1.35 + 8 && t.w >= W - 130, `the subject is body-size (${fs}px), across the screen, three lines at most (${Math.round(t.w)} x ${Math.round(t.h)})`);
  ok(!/mono/i.test(await page.locator('.em-title').evaluate((e) => getComputedStyle(e).fontFamily)), 'with the sans reading font the subject is proportional');
  const eye = await box('.em-head .em-mark-read').catch(() => null);
  ok(!eye || (eye.t < t.b && eye.l > t.r - 1), 'back and the tools share the subject\'s row');
  const who = await box('.em-msg[open] .em-msg-who'), when = await box('.em-msg[open] .em-msg-when');
  ok(Math.abs(who.t - when.t) < 6 && when.l - who.r < 30, 'sender and time are on one line, together');
  const sum = page.locator('.em-msg[open] .em-to-sum');
  ok(await sum.isVisible() && /^to me, \+2$/.test((await sum.innerText()).trim()) && await page.locator('.em-msg[open] .em-rest').isHidden(), `recipients are collapsed to "${(await sum.innerText()).trim()}"`);
  await press(sum); await page.waitForTimeout(200);
  ok(await page.locator('.em-msg[open] .em-rest').isVisible() && /kim@team\.example/.test(await page.locator('.em-msg[open] .em-rest').innerText()), 'a press shows the whole to/cc list');
  await press(page.locator('.em-msg[open] .em-rest')); await page.waitForTimeout(150);
  ok(await page.locator('.em-msg[open] .em-rest').isHidden() && await sum.isVisible(), 'and a press on the list folds it again');
  const bar = page.locator('.em-frame-bar'); const kids = await bar.locator('button').count();
  const bt = await bar.evaluate((e) => e.textContent), tops = await bar.locator('button').evaluateAll((a) => a.map((b) => Math.round(b.getBoundingClientRect().top)));
  ok(kids === 2 && !/·/.test(bt) && new Set(tops).size === 1, `pictures and plain text are two pills on one row, no stray separator ("${bt}")`);
  const fr = page.frameLocator('.em-read iframe.em-frame');
  const vis = await fr.locator('img').evaluateAll((a) => a.map((i) => getComputedStyle(i).visibility));
  ok(vis.length === 2 && vis.every((v) => v === 'hidden'), `blocked pictures draw no broken-image glyph (${vis})`);
  const frb = await box('.em-frame');
  ok(frb.l <= 1 && frb.r >= W - 1, `the email is edge to edge (${Math.round(frb.l)}-${Math.round(frb.r)} of ${W})`);
  await shot('email_read_phone_amber_expanded_none');
  const open = page.locator('.em-reply-open'), nav = await box('.tabbar'), rb = await box('.em-reply.docked');
  ok(await open.isVisible() && await page.locator('.em-how').isHidden() && rb.h <= 80 && Math.abs(rb.b - nav.t) <= 2, `the reply is one Reply button at the foot by default (${Math.round(rb.h)} px)`);
  await press(open); await page.waitForTimeout(250);
  const cl = await box('.em-reply-open'), al = await box('.em-all');
  ok(Math.abs((cl.t + cl.b) / 2 - (al.t + al.b) / 2) < 20 && cl.r > W - 40 && cl.l > al.r, 'Close is on the Reply-all row, at the right');
  // Whether the hint is whole, as the box itself draws it: the hint put in as the text, its width beside the room
  // (13 Dec: a canvas measure of the font passed here and failed on CI's Chrome, the screenshot the same pixels).
  const how = page.locator('.em-how'), fit = await how.evaluate((e) => {
    e.value = e.placeholder; const r = { need: e.scrollWidth, room: e.clientWidth }; e.value = ''; return r; }), fits = fit.need <= fit.room;
  ok(await how.isVisible() && await page.locator('.em-ask-go').isVisible() && await page.locator('.em-own-go').isVisible() && await page.locator('.em-all').isVisible() && /Finn/.test(await how.getAttribute('placeholder')) && fits, `Reply opens the switch, the box, the pencil and Draft; the hint is whole ("${await how.getAttribute('placeholder')}", ${fit.need} of ${fit.room} px)`);
  await shot('email_read_phone_amber_open');
  await press(open); await page.waitForTimeout(250);
  ok(await how.isHidden(), 'the same button closes it again');
  await look(...looks[1]); await page.waitForTimeout(400); await shot('email_read_phone_glass');
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing runs off the side');
  ok(!errs.length, `no page errors ${errs.join(' | ')}`);
  await ctx.close();
};
await step({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }, 'phone', [['amber', 'dark'], ['glass', 'dark']]);
if (!process.env.BEFORE) await step({ viewport: { width: 1280, height: 860 } }, 'desktop', [['glass', 'dark']]);
await browser.close();
