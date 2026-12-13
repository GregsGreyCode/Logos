// The chat keeps its bubbles (11 Dec): an event in the room draws only the messages whose own words, marks or state
// changed; the others stay the very same elements (so a selection, an open "Thinking", a playing voice note and the
// place being read stay as they are). Typing draws nothing. When anything is out of the ordinary the page falls back
// to drawing every bubble, which must look the same (case i). The list counts its draws (data-draw-*, chat-mx.js).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test', G = '!group:test';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const open = async (hash, opts = { viewport: { width: 1280, height: 900 } }, init = null) => {
  const ctx = await browser.newContext(opts);
  if (init) await ctx.addInitScript(init);
  const page = await ctx.newPage();
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}${hash}`); await page.waitForTimeout(2200);
  return page;
};
// Which bubbles are the same elements as before: mark every child of the list (mark2), then see which are new
// (changed) and which marked ones are gone (gone).
const changed = (page) => page.evaluate(() => {
  const log = document.querySelector('.log');
  const fresh = [...log.children].filter((el) => !el.__kept).map((el) => el.querySelector('.msg')?.dataset.ev || el.className || el.tagName);
  return { fresh, n: log.children.length };
});
// Marked nodes no longer on the page: the list of them is kept by the check (on the list's element), not by the page.
const mark2 = (page) => page.evaluate(() => { const log = document.querySelector('.log'); log.__all = [...log.children]; for (const el of log.children) el.__kept = true; });
const gone = (page) => page.evaluate(() => [...(document.querySelector('.log').__all || [])].filter((el) => !el.isConnected).map((el) => el.querySelector('.msg')?.dataset.ev || el.className));
const count = (page) => page.evaluate(() => { const l = document.querySelector('.log'); return { full: Number(l.dataset.drawFull), patched: Number(l.dataset.drawPatched), built: Number(l.dataset.drawBuilt) }; });
const lastMsgId = (page) => page.evaluate(() => [...document.querySelectorAll('.log .msg[data-ev]')].pop()?.dataset.ev);
const idsOf = (page) => page.evaluate(() => [...document.querySelectorAll('.log .msg[data-ev]')].map((m) => m.dataset.ev));
const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
const subset = (a, b) => a.every((x) => b.includes(x));
// What a person would read: every turn's classes and text, without the lit-up marks that come and go.
const snap = (page) => page.evaluate(() => [...document.querySelectorAll('.log .mx-turn')].map((t) => `${t.className.replace(/\b(flash|jumped)\b/g, '').replace(/\s+/g, ' ').trim()}|${t.innerText}`));
const reactTo = (page, roomId, id, key = '👍') => page.evaluate(async ([r, i, k]) => { const m = await import('/ui/mx.js'); const c = await m.get();
  await c.sendEvent(r, 'm.reaction', { 'm.relates_to': { rel_type: 'm.annotation', event_id: i, key: k } }); }, [roomId, id, key]);
const lots = (page) => page.evaluate(() => {
  const D = '!dm:test';
  for (let i = 0; i < 300; i++) {
    const agent = i % 2 === 0;
    window.__mx.addEvent(D, { msgtype: 'm.text', body: agent ? `Answer ${i}\n\n- one **bold** point\n- another point\n\nA closing line.` : `Question ${i}` },
      agent ? '@gary-agent:test' : '@gary:test', 400 - i);
  }
});

// ── the direct chat, desktop ────────────────────────────────────────────────────────────────────────
const page = await open('#/chat/gary');
// A few messages to work among: from the agent three or more minutes back (a fresher one counts as being written, and
// is drawn at every draw for its first four seconds), alternating with yours.
const seed = await page.evaluate(() => {
  const mx = window.__mx, D = '!dm:test', ids = [];
  const words = ['Here is the first answer.', 'Thanks, and the second?', 'The second answer, a little longer than the first.', 'And the third thing?', 'Third answer: all done.', 'Great, one more', 'Last answer for now.'];
  words.forEach((w, i) => ids.push(mx.addEvent(D, { msgtype: 'm.text', body: w }, i % 2 === 0 ? '@gary-agent:test' : '@gary:test', 60 - i * 3)));
  return ids;
});
await page.waitForTimeout(800);
const [X0, , X2, X3, , X5] = seed;

// (a) a new message
await mark2(page);
let c0 = await count(page);
const prevLast = await lastMsgId(page);
const newId = await page.evaluate(() => window.__mx.addMine('!dm:test', 'One more thing'));
await page.waitForTimeout(500);
let ch = await changed(page), c1 = await count(page);
ok(ch.fresh.includes(newId), 'a new message: its bubble is on the page');
// A new day's divider may come with a message sent just after midnight (12 Dec: the check ran at 00:20).
ok(subset(ch.fresh, [newId, prevLast, 'mx-event day']), `a new message: only it (and the one before it) is built (${ch.fresh.join(',')})`);
ok(subset(await gone(page), [prevLast]), 'a new message: no other bubble was taken away');
ok(c1.full === c0.full && c1.patched > c0.patched, `a new message is a patch, not a full draw (full ${c0.full}->${c1.full}, patched ${c0.patched}->${c1.patched})`);

// (b) a reaction put on, and taken back
const X = X2;
await mark2(page);
await reactTo(page, D, X);
await page.waitForTimeout(500);
ch = await changed(page);
ok(same(ch.fresh, [X]), `a reaction: only that message is built (${ch.fresh.join(',')})`);
const chip = page.locator(`.msg[data-ev="${X}"]`).locator('xpath=..').locator('.mx-react', { hasText: '👍' });
ok(await chip.count() === 1 && (await chip.getAttribute('aria-pressed')) === 'true', 'a reaction: its chip shows, as yours');
await mark2(page);
await chip.click(); await page.waitForTimeout(500);
ch = await changed(page);
ok(same(ch.fresh, [X]), `a reaction taken back: only that message is built (${ch.fresh.join(',')})`);
ok(await page.locator(`.msg[data-ev="${X}"]`).locator('xpath=..').locator('.mx-react').count() === 0, 'a reaction taken back: the chip is gone');

// (c) an edit of a message of yours
await mark2(page);
const mineId = X3;
await page.evaluate((id) => window.__mx.editEvent('!dm:test', id, 'Better words', '@gary:test'), mineId);
await page.waitForTimeout(500);
ch = await changed(page);
ok(same(ch.fresh, [mineId]), `an edit: only that message is built (${ch.fresh.join(',')})`);
ok(/edited/.test(await page.locator(`.msg[data-ev="${mineId}"]`).locator('xpath=..').locator('.mx-meta').innerText()) && /Better words/.test(await page.locator(`.msg[data-ev="${mineId}"]`).innerText()), 'an edit: the new words, and "edited"');

// (d) a message taken out of the room
await mark2(page);
const Y = X5;
await page.evaluate(async (y) => { const m = await import('/ui/mx.js'); const c = await m.get();
  const e = c.getRoom('!dm:test').events.find((x) => x.id === y); e.isRedacted = () => true;
  await c.sendEvent('!dm:test', 'm.room.redaction', { redacts: y }); }, Y);
await page.waitForTimeout(500);
const after = await idsOf(page);
ch = await changed(page);
const near = [seed[seed.indexOf(Y) - 1], seed[seed.indexOf(Y) + 1]];
ok(!after.includes(Y), 'a message taken out: it is gone from the page');
ok(subset(ch.fresh, near), `a message taken out: only its neighbours may be built (${ch.fresh.join(',')})`);
ok(same(await gone(page), [Y]), `a message taken out: no other bubble was taken away (${(await gone(page)).join(',')})`);

// (e) typing draws nothing
const agentLast = await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'An answer from a few minutes ago.' }, '@gary-agent:test', 3));
await page.waitForTimeout(4600);
await mark2(page);
c0 = await count(page);
await page.evaluate(() => window.__mx.typing('!dm:test', true)); await page.waitForTimeout(500);
ok(await page.locator('.mx-thinking:not([hidden])').count() === 1, 'typing: the "is thinking" line shows');
c1 = await count(page);
ok(c1.full === c0.full && c1.patched === c0.patched && c1.built === c0.built, `typing: nothing is drawn (${JSON.stringify(c0)} -> ${JSON.stringify(c1)})`);
await page.evaluate(() => window.__mx.typing('!dm:test', false)); await page.waitForTimeout(500);
c1 = await count(page);
ok(await page.locator('.mx-thinking:not([hidden])').count() === 0, 'typing: the line goes when it stops');
ok(c1.full === c0.full && c1.patched === c0.patched && c1.built === c0.built, 'typing stopped: nothing is drawn');
ok((await gone(page)).length === 0 && (await changed(page)).fresh.length === 0, 'typing: every bubble is the same element');

// (f) a message of yours going from sending to sent
const sendId = await page.evaluate(() => window.__mx.addMine('!dm:test', 'On its way', 'sending'));
await page.waitForTimeout(500);
ok(/sending/.test(await page.locator(`.msg[data-ev="${sendId}"]`).locator('xpath=..').innerText()), 'a message on its way says "sending…"');
await mark2(page);
await page.evaluate(async (id) => { const m = await import('/ui/mx.js'); const c = await m.get(); const r = c.getRoom('!dm:test');
  const ev = r.events.find((x) => x.id === id); ev.status = null; window.__mx.emit('Room.localEchoUpdated', ev, r); }, sendId);
await page.waitForTimeout(500);
ch = await changed(page);
ok(same(ch.fresh, [sendId]), `a message sent: only it is built (${ch.fresh.join(',')})`);
ok(!/sending/.test(await page.locator(`.msg[data-ev="${sendId}"]`).locator('xpath=..').innerText()), 'a message sent: no longer says "sending…"');

// (f2) a locked message unlocked: its bubble changes, nothing else
const lock = await page.evaluate(async () => {
  const m = await import('/ui/mx.js'); const c = await m.get(); const r = c.getRoom('!dm:test');
  const Ev = r.events[0].constructor;
  const ev = new Ev('!dm:test', 'm.room.encrypted', {}, '@gary-agent:test', 3);
  ev.isEncrypted = () => true; ev.isDecryptionFailure = () => true;
  r.events.push(ev); window.__mx.emit('Room.timeline', ev, r);
  window.__lock = ev; return ev.id;
});
await page.waitForTimeout(500);
ok(/Could not decrypt/.test(await page.locator(`.msg[data-ev="${lock}"]`).innerText()), 'a locked message says so');
await page.waitForTimeout(4200);
await mark2(page);
await page.evaluate(() => { const ev = window.__lock; ev.t = 'm.room.message'; ev.c = { msgtype: 'm.text', body: 'Now readable words' }; ev.isEncrypted = () => false; ev.isDecryptionFailure = () => false;
  window.__mx.emit('Event.decrypted', ev); });
await page.waitForTimeout(500);
ch = await changed(page);
ok(same(ch.fresh, [lock]), `a message unlocked: only it is built (${ch.fresh.join(',')})`);
ok(/Now readable words/.test(await page.locator(`.msg[data-ev="${lock}"]`).innerText()), 'a message unlocked: its words are shown');
await page.waitForTimeout(4200);

// (g) the time of the message before
await page.evaluate(() => window.__mx.addMine('!dm:test', 'First'));
await page.waitForTimeout(500);
const firstTurn = (t) => page.locator('.mx-turn.me', { hasText: t }).last();
ok(/\d\d:\d\d/.test(await firstTurn('First').locator('.mx-meta').innerText()), 'the newest message shows its time');
await page.evaluate(() => window.__mx.addMine('!dm:test', 'Second'));
await page.waitForTimeout(500);
ok(await firstTurn('First').evaluate((t) => t.classList.contains('grouped')), 'the message before is now grouped with it');
ok(!/\d\d:\d\d/.test(await firstTurn('First').locator('.mx-meta').innerText()), 'and no longer shows its time');
ok(/\d\d:\d\d/.test(await firstTurn('Second').locator('.mx-meta').innerText()), 'the newest one shows it');

// (h) words being selected stay selected
const midId = X0;
await page.evaluate((id) => { const b = document.querySelector(`.msg[data-ev="${id}"]`); const w = document.createTreeWalker(b, NodeFilter.SHOW_TEXT);
  const n = w.nextNode(); const r = document.createRange(); r.setStart(n, 0); r.setEnd(n, Math.min(8, n.length)); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }, midId);
const sel0 = await page.evaluate(() => getSelection().toString());
await mark2(page);
await page.evaluate(() => window.__mx.addMine('!dm:test', 'Another'));
await page.waitForTimeout(500);
const sel1 = await page.evaluate(() => ({ s: getSelection().toString(), on: !!getSelection().anchorNode?.isConnected }));
ok(sel0.length > 0 && sel1.s === sel0 && sel1.on, `words selected stay selected ("${sel1.s}")`);

// (i) every bubble drawn from the start looks the same as the patched ones
const before = await snap(page);
c0 = await count(page);
await page.locator('.mx-older').click(); await page.waitForTimeout(600);
c1 = await count(page);
const afterAll = await snap(page);
ok(c1.full === c0.full + 1, `Earlier messages draws everything once (full ${c0.full}->${c1.full})`);
ok(before.length === afterAll.length && before.every((t, i) => t === afterAll[i]), `drawn whole, the page reads the same as drawn bit by bit (${before.length} messages)`);
if (before.length === afterAll.length) before.forEach((t, i) => { if (t !== afterAll[i]) console.log(`  differs at ${i}:\n   ${JSON.stringify(t)}\n   ${JSON.stringify(afterAll[i])}`); });
ok(await page.locator('.mx-older').innerText() === 'Earlier messages', 'its button is back to its words');
await page.screenshot({ path: `${out}/chat_keeps_bubbles.png` });

// ── a group ─────────────────────────────────────────────────────────────────────────────────────────
const gp = await open(`#/chat/household/group/${encodeURIComponent(G)}`);
await mark2(gp);
const gPrev = await lastMsgId(gp);
const ng = await gp.evaluate(() => { const mx = window.__mx; return [mx.addEvent('!group:test', { msgtype: 'm.text', body: 'Are you there?' }, '@bela:test', 2), mx.addEvent('!group:test', { msgtype: 'm.text', body: 'I can hear you' }, '@bela:test', 1)]; });
await gp.waitForTimeout(600);
ch = await changed(gp);
ok(subset(ch.fresh, [...ng, gPrev]) && ng.every((x) => ch.fresh.includes(x)), `a group: the two new messages are built, the rest stay (${ch.fresh.join(',')})`);
ok(/Béla/.test(await gp.locator(`.msg[data-ev="${ng[0]}"]`).locator('xpath=..').locator('.mx-sender').innerText()), 'a group: the first of a run shows who said it');
ok(await gp.locator(`.msg[data-ev="${ng[1]}"]`).locator('xpath=..').locator('.mx-sender').count() === 0, 'a group: the second of the run does not');
const gb = await snap(gp);
await gp.locator('.mx-older').click(); await gp.waitForTimeout(600);
const ga = await snap(gp);
ok(gb.length === ga.length && gb.every((t, i) => t === ga[i]), `a group drawn whole reads the same as drawn bit by bit (${gb.length} messages)`);
await gp.context().close();

// ── a long chat ─────────────────────────────────────────────────────────────────────────────────────
const lp = await open('#/chat/gary');
await lots(lp); await lp.waitForTimeout(1200);
// (k) one reaction in 300 messages builds one bubble
let b0 = (await count(lp)).built;
const all = await idsOf(lp);
await reactTo(lp, D, all[150]); await lp.waitForTimeout(500);
let b1 = (await count(lp)).built;
ok(b1 - b0 <= 2 && b1 - b0 >= 1, `a reaction among ${all.length} messages builds ${b1 - b0} bubble`);
ok(Number(await lp.evaluate(() => document.querySelector('.log').dataset.drawMs)) < 100, `and its draw is quick (${await lp.evaluate(() => document.querySelector('.log').dataset.drawMs)} ms)`);

// (l) the place being read stays put when something above it changes
const place = async () => lp.evaluate(() => { const log = document.querySelector('.log'), top = log.getBoundingClientRect().top;
  const t = [...log.querySelectorAll('.mx-turn')].find((el) => el.getBoundingClientRect().top >= top); return { ev: t?.querySelector('.msg')?.dataset.ev, top: t?.getBoundingClientRect().top }; });
await lp.evaluate(() => { const log = document.querySelector('.log'); log.scrollTop = log.scrollHeight / 2; log.dispatchEvent(new Event('scroll')); });
await lp.waitForTimeout(300);
const v0 = await place();
const above = await lp.evaluate(() => { const log = document.querySelector('.log'), top = log.getBoundingClientRect().top;
  const els = [...log.querySelectorAll('.mx-turn')].filter((el) => el.getBoundingClientRect().bottom < top - 50); return els[els.length - 5]?.querySelector('.msg')?.dataset.ev; });
const h0 = await lp.evaluate(() => document.querySelector('.log').scrollHeight);
await reactTo(lp, D, above); await lp.waitForTimeout(600);
const v1 = await place(), h1 = await lp.evaluate(() => document.querySelector('.log').scrollHeight);
ok(h1 > h0, `a reaction above grew the list (${h0} -> ${h1})`);
ok(v1.ev === v0.ev && Math.abs(v1.top - v0.top) <= 1, `the message being read has not moved (${v0.top} -> ${v1.top})`);

// (m) at the bottom, a new message keeps it there
await lp.evaluate(() => { const log = document.querySelector('.log'); log.scrollTop = log.scrollHeight; log.dispatchEvent(new Event('scroll')); });
await lp.waitForTimeout(300);
await lp.evaluate(() => window.__mx.addMine('!dm:test', 'And at the end'));
await lp.waitForTimeout(600);
ok(await lp.evaluate(() => { const l = document.querySelector('.log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 4; }), 'at the bottom, a new message keeps the list at the bottom');
await lp.context().close();

// ── Earlier messages, with something to load ───────────────────────────────────────────────────────
const hp = await open('#/chat/gary', { viewport: { width: 1280, height: 900 } }, () => localStorage.setItem('fake.history', '100'));
const n0 = await hp.locator('.mx-turn').count();
c0 = await count(hp);
await hp.locator('.mx-older').click(); await hp.waitForTimeout(900);
const n1 = await hp.locator('.mx-turn').count();
c1 = await count(hp);
ok(n1 === n0 + 30, `Earlier messages brings 30 more (${n0} -> ${n1})`);
ok(c1.full === c0.full + 1, 'and draws everything once');
ok(await hp.locator('.mx-older').innerText() === 'Earlier messages', 'and its button is back to its words');
await hp.context().close();

// ── a phone ─────────────────────────────────────────────────────────────────────────────────────────
const pp = await open('#/chat/gary', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
const pseed = await pp.evaluate(() => { const mx = window.__mx; return ['One answer here.', 'A question?', 'Another answer there.', 'A last question?'].map((w, i) => mx.addEvent('!dm:test', { msgtype: 'm.text', body: w }, i % 2 === 0 ? '@gary-agent:test' : '@gary:test', 40 - i * 4)); });
await pp.waitForTimeout(800);
await mark2(pp);
const pPrev = await lastMsgId(pp);
const pNew = await pp.evaluate(() => window.__mx.addMine('!dm:test', 'From the phone'));
await pp.waitForTimeout(500);
ch = await changed(pp);
ok(ch.fresh.includes(pNew) && subset(ch.fresh, [pNew, pPrev, 'mx-event day']) && subset(await gone(pp), [pPrev]), `phone, a new message: only it is built (${ch.fresh.join(',')})`);
await mark2(pp);
await reactTo(pp, D, pseed[0]); await pp.waitForTimeout(500);
ch = await changed(pp);
ok(same(ch.fresh, [pseed[0]]), `phone, a reaction: only that message is built (${ch.fresh.join(',')})`);
await mark2(pp);
await pp.locator(`.msg[data-ev="${pseed[0]}"]`).locator('xpath=..').locator('.mx-react').evaluate((b) => b.click()); await pp.waitForTimeout(500);
ch = await changed(pp);
ok(same(ch.fresh, [pseed[0]]), `phone, a reaction taken back: only that message is built (${ch.fresh.join(',')})`);
await pp.context().close();

const pl = await open('#/chat/gary', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
await lots(pl); await pl.waitForTimeout(1200);
await pl.evaluate(() => { const log = document.querySelector('.log'); log.scrollTop = log.scrollHeight / 2; log.dispatchEvent(new Event('scroll')); });
await pl.waitForTimeout(300);
const p0 = await pl.evaluate(() => { const log = document.querySelector('.log'), top = log.getBoundingClientRect().top;
  const t = [...log.querySelectorAll('.mx-turn')].find((el) => el.getBoundingClientRect().top >= top); return { ev: t?.querySelector('.msg')?.dataset.ev, top: t?.getBoundingClientRect().top }; });
const pAbove = await pl.evaluate(() => { const log = document.querySelector('.log'), top = log.getBoundingClientRect().top;
  const els = [...log.querySelectorAll('.mx-turn')].filter((el) => el.getBoundingClientRect().bottom < top - 50); return els[els.length - 5]?.querySelector('.msg')?.dataset.ev; });
await reactTo(pl, D, pAbove); await pl.waitForTimeout(600);
const p1 = await pl.evaluate(() => { const log = document.querySelector('.log'), top = log.getBoundingClientRect().top;
  const t = [...log.querySelectorAll('.mx-turn')].find((el) => el.getBoundingClientRect().top >= top); return { ev: t?.querySelector('.msg')?.dataset.ev, top: t?.getBoundingClientRect().top }; });
ok(p1.ev === p0.ev && Math.abs(p1.top - p0.top) <= 1, `phone, the message being read has not moved (${p0.top} -> ${p1.top})`);
await pl.context().close();

ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
