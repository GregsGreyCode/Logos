// Opening an agent's chat with no conversation named lands on the conversation whose newest unread message is the latest
// (Main counts as one), with the address saying so (replaced, not added). Nothing unread: Main, as before. A link that
// names a conversation or a message is followed as it is; a message arriving later, or Main chosen by hand, does not move
// the person; a muted chat does not pull; and Main's messages are never drawn on the way to another conversation, however
// late the chat library starts (fake-mx.js: localStorage fake.getDelay, fake.listDelay), nor is the person moved once they
// have touched the page.
import { createRequire } from 'module';
import { readFileSync } from 'fs';
const swSrc = readFileSync(new URL('../../../gateway/ui/sw.js', import.meta.url), 'utf8');
import { stored } from '../device-store.mjs';
import { until } from '../until.mjs';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test';
const MAIN_TEXT = 'dentist moved to Thursday';           // Main's newest message in the stand-in
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const pause = (ms) => new Promise((r) => setTimeout(r, ms));
const T = (id) => `#/chat/gary/thread/${encodeURIComponent(id)}`;

// A page that has been in gary's chat once (so what came before counts as seen), then on Home; `build` adds what is unread.
async function scene({ phone = true, delay = 0, listDelay = 0, mute = false, push = true, hh = false } = {}) {
  const ctx = await browser.newContext(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : { viewport: { width: 1440, height: 900 } });
  await ctx.addInitScript(([d, l]) => { try { if (d) localStorage.setItem('fake.getDelay', String(d)); if (l) localStorage.setItem('fake.listDelay', String(l)); } catch (e) {} }, [0, 0]);
  if (hh) await ctx.addInitScript(() => { try { localStorage.setItem('fake.hhDm', '1'); } catch (e) {} });
  if (push) await ctx.addInitScript(() => { try { Object.defineProperty(Notification, 'permission', { get: () => 'granted' }); } catch (e) {} });
  const page = await ctx.newPage();
  page.errs = []; page.on('pageerror', (e) => page.errs.push(e.message));
  if (mute) await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const j = await res.json(); j.prefs = { ...(j.prefs || {}), chat_mutes: { [D]: { mode: 'all', until: 0 } } }; r.fulfill({ response: res, json: j }); });
  await page.goto(BASE + '#/chat/gary');                                       // the first visit: the marks begin here
  await until(() => page.evaluate(async () => !!(await import('/ui/cache.js')).peek('chatlog:gary:main')), 15000);    // its copy is kept 1.5 s after it is drawn
  await page.evaluate(() => { location.hash = '#/home'; });
  await until(() => page.evaluate(() => location.hash === '#/home' && !document.querySelector('section.chat')));
  await page.evaluate(([d, l]) => { if (d) localStorage.setItem('fake.getDelay', String(d)); if (l) localStorage.setItem('fake.listDelay', String(l)); }, [delay, listDelay]);
  return page;
}
// A chat alert has reached the device (the service worker's note: when, and which conversation: "main", a thread's id, or none told).
const alertNow = (page, conv = null) => page.evaluate((conv) => navigator.serviceWorker.dispatchEvent(new MessageEvent('message', { data: { type: 'logos-alert', room: '!dm:test', at: Date.now(), conv } })), conv);
const thread = (page, title, reply) => page.evaluate(([t, r]) => window.__mx.addThread('!dm:test', t, r), [title, reply]);
const reply = (page, id, body) => page.evaluate(([i, b]) => window.__mx.addReply('!dm:test', i, b), [id, body]);
// Every node the chat adds from now on is looked at: has Main's newest message been drawn?
const watch = (page) => page.evaluate((txt) => {
  window.__drawnMain = false; window.__log = [];
  new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes) { if ((n.textContent || '').includes(txt)) window.__drawnMain = true; } }).observe(document.documentElement, { childList: true, subtree: true });
}, MAIN_TEXT);
const drawnMain = (page) => page.evaluate(() => window.__drawnMain);
const hash = (page) => page.evaluate(() => location.hash);
const title = (page) => page.evaluate(() => document.querySelector('.mx-thread-title .mx-conv-title')?.textContent || '');
// The chat on screen has its live messages (not the device's copy), or is a conversation's.
const live = (page, ms = 15000) => until(() => page.evaluate(() => !!document.querySelector('section.chat .log .msg, section.chat .log .mx-turn') && !document.querySelector('.log.mx-kept')), ms);
const open = async (page, to = '#/chat/gary') => {
  const len = await page.evaluate(() => history.length);
  if (!/thread|event=/.test(to)) await alertNow(page, null);          // an alert that names no conversation: the chat decides from the live room
  await watch(page);
  await page.evaluate((h) => { location.hash = h; }, to);
  await live(page);
  await pause(500);                      // and a moment more: a late move would show here
  return len;
};

const textOf = (page) => page.evaluate(() => document.querySelector('section.chat .log')?.innerText || '');
const kept = (page) => page.evaluate(() => ({ kept: !!document.querySelector('.log.mx-kept'), text: document.querySelector('.log')?.innerText || '', hash: location.hash, head: document.querySelector('.chat-head.thread-head') ? 'thread' : 'main' }));
const hintOf = (page) => page.evaluate(async () => { try { return (await import('/ui/cache.js')).peek('chat.open.gary').v; } catch (e) { return null; } });

// 1. Unread only in another conversation: it opens there, the address names it, Main was never drawn.
{
  const page = await scene();
  const t1 = await thread(page, 'Daily question', 'What made you smile today?');
  const len = await open(page);
  ok((await hash(page)) === T(t1), `unread only in a conversation: it opens there, and the address names it (${await hash(page)})`);
  ok(!(await drawnMain(page)), 'Main\'s messages were never drawn on the way');
  ok((await page.evaluate(() => history.length)) === len + 1, 'one history entry for the opening, not two (the address was replaced)');
  ok((await title(page)) === 'Daily question' && (await textOf(page)).includes('smile today'), 'it shows that conversation');
  await page.screenshot({ path: `${OUT}/opens-on-unread-thread-phone.png` });
  await page.goBack();
  ok(await until(async () => (await hash(page)) === '#/home', 4000), `Back leaves the chat, not through the plain address (${await hash(page)})`);
  await page.goForward();
  await until(async () => (await hash(page)) === T(t1), 4000);
  await page.reload();
  await until(() => page.evaluate(() => !!document.querySelector('section.chat')), 10000);
  ok((await hash(page)) === T(t1), `a reload stays in the conversation, address unchanged (${await hash(page)})`);
  ok(page.errs.length === 0, `no page errors ${page.errs.join('|')}`);
  await page.context().close();
}

// 2. Unread in two conversations: the one with the newer message.
{
  const page = await scene();
  const t1 = await thread(page, 'Daily question', 'What made you smile today?'); await pause(40);
  await thread(page, 'Holiday ideas', 'Portugal?'); await pause(40);
  await reply(page, t1, 'A later thought on the question.');             // t1 now holds the newest message
  await open(page);
  ok((await hash(page)) === T(t1) && !(await drawnMain(page)), `two unread: the newer one opens, Main never drawn (${await title(page)})`);
  const page2 = await scene();
  await thread(page2, 'Daily question', 'What made you smile today?'); await pause(40);
  const b = await thread(page2, 'Holiday ideas', 'Portugal?');
  await open(page2);
  ok((await hash(page2)) === T(b), 'two unread, the second newer: that one opens');
  await page.context().close(); await page2.context().close();
}

// 3. Main takes part on equal terms: newest unread in Main wins over an older one in a conversation.
{
  const page = await scene();
  await thread(page, 'Daily question', 'What made you smile today?'); await pause(40);
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'The plumber confirmed Friday.' }));
  await open(page);
  ok((await hash(page)) === '#/chat/gary' && (await textOf(page)).includes('plumber'), `unread in Main newer than one in a conversation: Main (${await hash(page)})`);
  await page.context().close();
}

// 4. Nothing unread: Main, as before.
{
  const page = await scene();
  await open(page);
  ok((await hash(page)) === '#/chat/gary' && await drawnMain(page), 'nothing unread: Main, the address plain');
  ok(page.errs.length === 0, `no page errors ${page.errs.join('|')}`);
  await page.context().close();
}

// 5. A link that names a conversation or a message wins.
{
  const page = await scene();
  const t1 = await thread(page, 'Daily question', 'What made you smile today?'); await pause(40);
  await thread(page, 'Holiday ideas', 'Portugal?');
  await open(page, T(t1));
  ok((await hash(page)) === T(t1), 'a link naming a conversation opens that one, not the newest unread');
  await page.context().close();
  const p2 = await scene();
  await thread(p2, 'Daily question', 'What made you smile today?');
  const evId = await p2.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Older than the thread? No: a message to open at.' }, '@gary-agent:test', 30));
  await open(p2, `#/chat/gary?event=${encodeURIComponent(evId || '$none')}`);
  ok(!/thread/.test(await hash(p2)), `a link naming a message stays in Main (${await hash(p2)})`);
  await p2.context().close();
}

// 6. Messages arriving after opening do not move the person; Main chosen by hand stays Main.
{
  const page = await scene();
  const t1 = await thread(page, 'Daily question', 'What made you smile today?');
  await open(page);
  ok((await hash(page)) === T(t1), 'landed in the conversation');
  await thread(page, 'Holiday ideas', 'Portugal?'); await pause(1000);
  ok((await hash(page)) === T(t1), 'a newer message in another conversation while it is open: not moved');
  // By hand to Main (its chip: the plain address): stays, though another conversation is unread.
  await page.locator('.mx-topics .mx-chip', { hasText: 'Main' }).first().tap();
  ok(await until(async () => (await hash(page)) === '#/chat/gary' && (await textOf(page)).includes('dentist'), 8000), `Main chosen by hand stays Main (${await hash(page)})`);
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Another one for Main.' })); await pause(800);
  ok((await hash(page)) === '#/chat/gary', 'and a message arriving there does not move it');
  await page.context().close();
  const p2 = await scene();
  await open(p2);
  await thread(p2, 'Late one', 'Hello.'); await pause(1000);
  ok((await hash(p2)) === '#/chat/gary', 'opened on Main, a conversation gets a message: stays');
  await p2.context().close();
}

// 6b. A quick switch from one agent's chat to another's, then Main by hand in the second: the first one's late clean-up does not
// make the second chat's plain address an opening again.
{
  const page = await scene({ hh: true });
  await page.evaluate(() => { location.hash = '#/chat/gary'; setTimeout(() => { location.hash = '#/chat/household'; }, 0); });
  await until(async () => (await hash(page)) === '#/chat/household' && (await live(page, 500)), 20000);
  const hh = await page.evaluate(() => window.__mx.addThread('!hhown:test', 'Bin days', 'Thursday.')); await pause(600);
  await page.evaluate((h) => { location.hash = h; }, `#/chat/household/thread/${encodeURIComponent(hh)}`);
  await until(() => page.evaluate(() => !!document.querySelector('.chat-head.thread-head')));
  await page.evaluate(() => { location.hash = '#/chat/household'; });
  await pause(1500);
  ok((await hash(page)) === '#/chat/household', `after a quick switch between chats, Main chosen by hand stays Main (${await hash(page)})`);
  await page.context().close();
}

// 7. A muted chat is not pulled anywhere (a mute is the whole chat's).
{
  const page = await scene({ mute: true });
  await thread(page, 'Daily question', 'What made you smile today?');
  await open(page);
  ok((await hash(page)) === '#/chat/gary', `a muted chat opens on Main (${await hash(page)})`);
  await page.context().close();
}

// 8. An alert that names no conversation, and the library starting late: nothing of Main until the wait is over (OPEN_WAIT, 2.5 s from
// the start); the conversation if the live room answers by then, else Main's device copy and no move.
{
  const page = await scene({ delay: 1800, listDelay: 300 });
  const t1 = await thread(page, 'Daily question', 'What made you smile today?');
  await alertNow(page, null);
  await watch(page);
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  await pause(300);
  ok(!(await drawnMain(page)) && (await hash(page)) === '#/chat/gary', 'while the chat library starts: no Main messages drawn, not moved yet');
  await page.screenshot({ path: `${OUT}/opens-on-unread-waiting-phone.png` });
  ok(await until(async () => (await hash(page)) === T(t1), 10000) && !(await drawnMain(page)), `then straight to the conversation, Main never drawn (${await hash(page)})`);
  await page.context().close();

  // The library later than the wait: Main's device copy at 2.5 s, before the library is ready; no move after.
  const p3 = await scene({ delay: 5000 });
  await thread(p3, 'Daily question', 'What made you smile today?');
  await alertNow(p3, null);
  const t0 = Date.now();
  await p3.evaluate(() => { location.hash = '#/chat/gary'; });
  const shown = await until(async () => { const k = await kept(p3); return k.kept && k.text.includes('dentist') ? k : false; }, 4500);
  ok(shown && Date.now() - t0 < 4600 && shown.hash === '#/chat/gary', `the wait ran out before the library was ready: Main's device copy at about 2.5 s (${Date.now() - t0} ms)`);
  await pause(5000);
  ok((await hash(p3)) === '#/chat/gary', 'and no move after the library is up');
  await p3.context().close();

  // A touch during the wait: Main's device copy at once, no move later.
  const p2 = await scene({ delay: 3000 });
  await thread(p2, 'Daily question', 'What made you smile today?');
  await alertNow(p2, null);
  await p2.evaluate(() => { location.hash = '#/chat/gary'; });
  await pause(700);
  const before = await kept(p2);
  await p2.touchscreen.tap(200, 400);
  const afterTouch = await until(async () => { const k = await kept(p2); return k.kept && k.text.includes('dentist') ? k : false; }, 2500);
  ok(!before.text.includes('dentist') && afterTouch, 'touched while waiting: Main\'s device copy at once, before the library is ready');
  await pause(4500);
  ok((await hash(p2)) === '#/chat/gary' && (await textOf(p2)).includes('dentist'), `and no late jump (${await hash(p2)})`);
  await p2.context().close();
}

// 9. Desktop: the same.
{
  const page = await scene({ phone: false });
  const t1 = await thread(page, 'Daily question', 'What made you smile today?');
  await open(page);
  ok((await hash(page)) === T(t1) && !(await drawnMain(page)), 'desktop: opens in the conversation with the unread message, Main never drawn');
  await page.screenshot({ path: `${OUT}/opens-on-unread-desktop.png` });
  await page.context().close();
}

// 10. Nothing known to the device: it opens as it always did. Alerts delivered, no alert since: Main's device copy at once.
{
  const page = await scene({ delay: 4000 });
  await watch(page);
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  const early = await until(async () => { const k = await kept(page); return k.kept && k.text.includes('dentist') && k.hash === '#/chat/gary' ? k : false; }, 3000);
  ok(early, 'nothing unread, the library late: Main\'s device copy is drawn at once, as ever');
  await page.screenshot({ path: `${OUT}/opens-on-unread-copy-phone.png` });
  // Something came while the page was closed with no alert reaching here: the live chat finds it later; the person is not moved.
  await thread(page, 'Daily question', 'What made you smile today?');
  await live(page, 15000);
  await pause(800);
  ok((await hash(page)) === '#/chat/gary' && (await page.locator('.mx-topics .mx-chip.unread, .convs .conv-link.unread').count()) > 0, 'no alert since, a conversation unread that the device did not know of: Main stays, its dot shows, no late jump');
  await page.context().close();
}
{
  // The live chat saw an unread conversation last time: the next opening goes straight to it, from its own device copy.
  const page = await scene();
  const t1 = await thread(page, 'Daily question', 'What made you smile today?');
  await page.evaluate((h) => { location.hash = h; }, T(t1));
  await until(async () => (await stored(page)).copies.some((k) => k.startsWith('chatlog:gary:$')), 15000);
  await page.evaluate(() => { location.hash = '#/chat/gary'; }); await live(page);                 // Main, by hand
  await reply(page, t1, 'A newer thought, seen arriving.');
  await until(async () => (await hintOf(page))?.key === t1, 6000);
  await page.evaluate(() => { location.hash = '#/home'; });
  await until(() => page.evaluate(() => !document.querySelector('section.chat')));
  await page.evaluate(() => localStorage.setItem('fake.getDelay', '4000'));
  await watch(page);
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  const e = await until(async () => { const k = await kept(page); return k.hash === T(t1) && k.kept && k.text.includes('smile today') ? k : false; }, 3000);
  ok(e && e.head === 'thread' && !(await drawnMain(page)), `the kept answer names a conversation: shown from its device copy before the library is ready, Main never drawn, the header the conversation's (${e && e.hash})`);
  await page.screenshot({ path: `${OUT}/opens-on-unread-signal-phone.png` });
  await page.context().close();
}

// 11. No alerts on this device (no permission): the feature is not active; Main opens from its device copy at once, as ever, and is not moved.
{
  const page = await scene({ push: false, delay: 4000 });
  await thread(page, 'Daily question', 'What made you smile today?');
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  const early = await until(async () => { const k = await kept(page); return k.kept && k.text.includes('dentist') && k.hash === '#/chat/gary' ? k : false; }, 3000);
  ok(early, 'no alerts on this device, the library late: Main\'s device copy at once');
  await live(page, 15000); await pause(800);
  ok((await hash(page)) === '#/chat/gary', 'and no move later: the dot shows the unread conversation instead');
  await page.context().close();
}

// 12. An alert since the device last knew says which conversation it was in: straight there, or Main at once, before the library is ready.
async function readCopy(page, title, first) {       // a conversation visited (so its device copy is kept), then left
  const id = await thread(page, title, first);
  await page.evaluate((h) => { location.hash = h; }, T(id));
  await until(async () => (await stored(page)).copies.includes('chatlog:gary:' + id), 15000);
  await page.evaluate(() => { location.hash = '#/home'; });
  await until(() => page.evaluate(() => !document.querySelector('section.chat')));
  return id;
}
{
  const page = await scene();
  const t1 = await readCopy(page, 'Daily question', 'What made you smile today?');
  await reply(page, t1, 'A new reply while the app was closed.');
  await alertNow(page, t1);
  await page.evaluate(() => localStorage.setItem('fake.getDelay', '4000'));
  await watch(page);
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  const e = await until(async () => { const k = await kept(page); return k.hash === T(t1) && k.kept && k.text.includes('smile today') ? k : false; }, 3000);
  ok(e && e.head === 'thread' && !(await drawnMain(page)), `an alert for a conversation since: it opens there from its device copy before the library is ready, Main never drawn (${e && e.hash})`);
  await page.context().close();
}
{
  const page = await scene();
  const t1 = await readCopy(page, 'Daily question', 'What made you smile today?');
  const t2 = await readCopy(page, 'Holiday ideas', 'Portugal?');
  await reply(page, t1, 'First while closed.'); await alertNow(page, t1); await pause(30);
  await reply(page, t2, 'Second while closed.'); await alertNow(page, t2);
  await page.evaluate(() => localStorage.setItem('fake.getDelay', '4000'));
  await watch(page);
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  ok(await until(async () => (await hash(page)) === T(t2), 3000) && !(await drawnMain(page)), `two alerts in different conversations: the newer one (${await hash(page)})`);
  await page.context().close();
}
{
  const page = await scene();
  const t1 = await readCopy(page, 'Daily question', 'What made you smile today?');
  await alertNow(page, t1);
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'The plumber confirmed Friday.' })); await pause(30);
  await alertNow(page, 'main');
  await page.evaluate(() => localStorage.setItem('fake.getDelay', '4000'));
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  const e = await until(async () => { const k = await kept(page); return k.kept && k.text.includes('dentist') && k.hash === '#/chat/gary' ? k : false; }, 3000);
  ok(e, 'the newest alert is for Main: Main\'s device copy at once');
  await page.context().close();
}
{
  // An alert naming a conversation the room does not have (its first message gone): Main, once the live room says so.
  const page = await scene();
  await alertNow(page, '$gone-for-good');
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  ok(await until(async () => (await hash(page)) === '#/chat/gary' && (await textOf(page)).includes('dentist') && !(await page.evaluate(() => document.querySelector('.log.mx-kept'))), 15000), `an alert naming a conversation that does not exist: Main (${await hash(page)})`);
  await page.context().close();
  // One that is not a conversation id at all tells nothing: the live room decides.
  const p2 = await scene();
  const t1 = await thread(p2, 'Daily question', 'What made you smile today?');
  await alertNow(p2, 'not an id');
  await open(p2);
  ok((await hash(p2)) === T(t1), 'an alert naming something that is not an id is no word at all: the live room decides');
  await p2.context().close();
}

// 14. A question handed over from Home goes to Main, whatever is unread.
{
  const page = await scene();
  await thread(page, 'Daily question', 'What made you smile today?');
  await alertNow(page, null);
  await page.evaluate(() => sessionStorage.setItem('logos-ask', JSON.stringify({ agent: 'gary', text: 'What is on today?' })));
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  ok(await until(() => page.evaluate(() => (window.__mx.sent || []).some(([, c]) => c.body === 'What is on today?')), 15000), 'a question handed over from Home is sent');
  ok((await hash(page)) === '#/chat/gary' && !(await page.evaluate(() => (window.__mx.sent || []).some(([, c]) => c['m.relates_to']))), `in Main, not in the unread conversation (${await hash(page)})`);
  await page.context().close();
}

// 15. The device's note of where a chat opens is never older than what the person saw live, and goes with the sign-out.
{
  const page = await scene();
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  await live(page);
  const a = (await hintOf(page)).at;
  await pause(300);
  await page.evaluate(() => navigator.serviceWorker.dispatchEvent(new MessageEvent('message', { data: { type: 'logos-push', room: '!dm:test' } })));
  const b = await until(async () => { const h = await hintOf(page); return h.at > a ? h.at : false; }, 3000);
  ok(b, 'a push reaching the chat on screen stamps the hint again');
  await pause(300);
  await page.evaluate(() => { location.hash = '#/home'; });
  ok(await until(async () => (await hintOf(page)).at > b, 3000), 'and leaving the chat stamps it');
  // Home's pull-to-refresh clears Home's copies, not the chat's hint.
  ok(await page.evaluate(async () => { const c = await import('/ui/cache.js'); c.clearAll('chat.open.'); c.keep('alert:!dm:test', { at: 1, conv: null }); c.keep('other', { a: 1 }); c.clearAll(['chat.open.', 'alert:']); return !!c.peek('chat.open.gary') && !!c.peek('alert:!dm:test') && !c.peek('other'); }), 'clearing Home\'s copies leaves the hint and the noted alerts');
  // Signing out: the hint and the noted alerts go.
  await alertNow(page, 'main');
  await page.route('**/auth/logout', (r) => r.fulfill({ json: { ok: true } }));
  await page.route('**/login', (r) => r.fulfill({ contentType: 'text/html', body: '<p id="login">login</p>' }));
  await page.evaluate(() => document.querySelector('.logout-btn').click());
  await until(() => page.locator('#ask-check').count(), 4000);
  if (await page.locator('#ask-check').count()) await page.locator('dialog[open] button[type=submit], .ask-layer button[type=submit]').first().click();
  ok(await until(() => stored(page).then((st) => !st.copies.some((k) => k.startsWith('chat.open.') || k.startsWith('alert:')) && !st.keys.length).catch(() => false), 8000), 'signing out clears the noted alerts and the hint');
  const mxSrc = readFileSync(new URL('../../../gateway/ui/mx.js', import.meta.url), 'utf8');
  ok(/forgetWhere\('chat\.open\.'\)/.test(mxSrc) && /forgetWhere\('alert:'\)/.test(mxSrc), 'disconnecting chat on this device clears them too (mx.js wipe; the stand-in has no wipe of its own)');
  await page.context().close();
}
// 16. A conversation gone to on the device's word is drawn at once when the page holds it: the server's list is not waited for,
// and a new message in it shows while that answer is still on its way. (The stand-in also draws on each event, so the wait itself is read from the source.)
{
  const cm = readFileSync(new URL('../../../gateway/ui/chat-mx.js', import.meta.url), 'utf8');
  ok(/if \(gone\(\) \|\| !here\(\)\) \{\s*\(async \(\) => \{\s*await Promise\.race\(\[threadsAsked, engagedP\]\)/.test(cm), 'the wait for the server\'s list happens in the background, and only when the page does not hold the conversation (source)');
  const page = await scene();
  const t1 = await readCopy(page, 'Daily question', 'What made you smile today?');
  await reply(page, t1, 'A new reply while the app was closed.');
  await alertNow(page, t1);
  await page.evaluate(() => localStorage.setItem('fake.listDelay', '9000'));
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  const t0 = Date.now();
  ok(await until(async () => (await hash(page)) === T(t1) && (await textOf(page)).includes('A new reply while the app was closed.') && !(await page.evaluate(() => document.querySelector('.log.mx-kept'))), 2200),
    `a conversation on the device's word: its new message is drawn live before the server's list answers, not after the 2.5 s wait (${Date.now() - t0} ms, list 9000 ms)`);
  await page.context().close();
}

// 17. A conversation whose first message was redacted counts as gone: Main (nothing touched).
{
  const page = await scene();
  const t1 = await readCopy(page, 'Daily question', 'What made you smile today?');
  await reply(page, t1, 'A new reply while the app was closed.');
  await alertNow(page, t1);
  await page.evaluate((id) => window.__mx.markRedacted('!dm:test', id), t1);
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  ok(await until(async () => (await hash(page)) === '#/chat/gary' && (await textOf(page)).includes('dentist'), 15000), `a redacted first message: the conversation is gone, Main (${await hash(page)})`);
  await page.context().close();
}

// 18. Leaving before the lists were first drawn stamps nothing ("nothing unread" would make the next opening Main and the older alert
// stop counting). The stand-in's chat draws its lists as soon as the room is there, so this one is read from the source.
{
  const src = readFileSync(new URL('../../../gateway/ui/chat-mx.js', import.meta.url), 'utf8');
  ok(/const stampHint = \(\) => \{ if \([^}]*listsDrawn\)/.test(src) && /if \(onThisChat\(\)\) listsDrawn = true;/.test(src), 'the stamp on leaving needs the lists to have been drawn for this mount, while on the chat (source)');
  const page = await scene();
  const t1 = await readCopy(page, 'Daily question', 'What made you smile today?');
  await reply(page, t1, 'A new reply while the app was closed.');
  await alertNow(page, t1);
  await page.evaluate(() => localStorage.setItem('fake.getDelay', '4000'));
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  await pause(300);
  await page.evaluate(() => { location.hash = '#/home'; });                // left before the chat library is up
  await pause(300);
  ok((await hintOf(page)).key === null && (await hintOf(page)).at < Date.now() - 250, 'left before the chat library was up: the hint is as it was');
  await page.context().close();
}

// 19. Main's newest message from someone else, arriving while a thread is also unread, makes Main the hint's answer.
{
  const page = await scene();
  const t1 = await thread(page, 'Daily question', 'What made you smile today?');
  const t2 = await thread(page, 'Holiday ideas', 'Portugal?');
  await page.evaluate((h) => { location.hash = h; }, T(t2));                 // reading another conversation: neither Main nor the first is seen
  await live(page);
  ok(await until(async () => (await hintOf(page))?.key === t1, 6000), 'the thread holds the newest unread message: the hint names it');
  await pause(30);
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'A newer line in Main.' }));
  ok(await until(async () => (await hintOf(page)) && (await hintOf(page)).key === null, 6000), 'Main\'s newer message from someone else: the hint now says Main');
  await page.context().close();
}

// 20. A note the service worker wrote while the app was closed is read by a cold start (the page's memory empty).
{
  const page = await scene();
  const t1 = await readCopy(page, 'Daily question', 'What made you smile today?');
  await pause(300);
  await reply(page, t1, 'A new reply while the app was closed.');
  await page.evaluate(async ([src, conv]) => {
    const self = { addEventListener() {}, skipWaiting() {}, location: { origin: location.origin }, crypto, indexedDB,
      clients: { matchAll: async () => [], claim: async () => {}, openWindow: async () => {} },
      registration: { showNotification: async () => {}, getNotifications: async () => [] } };
    new Function('self', 'caches', 'fetch', 'URL', 'MessageChannel', 'setTimeout', 'Promise', 'console', 'Response', 'TextEncoder', 'TextDecoder', src)(self, {}, () => {}, URL, MessageChannel, setTimeout, Promise, console, Response, TextEncoder, TextDecoder);
    await self.__logosPush.onPush({ title: 'Gary', body: 'Done.', room: '!dm:test', link: '#/chat/room/!dm:test', conv });
  }, [swSrc, t1]);
  await page.evaluate(() => localStorage.setItem('fake.getDelay', '4000'));
  await page.reload();
  await until(() => page.evaluate(() => location.hash === '#/home' && !document.querySelector('section.chat') && !!document.querySelector('main')), 15000);
  await page.evaluate(() => { location.hash = '#/chat/gary'; });
  ok(await until(async () => (await hash(page)) === T(t1), 3000), `a note written by the worker is found by a page that started cold (${await hash(page)})`);
  await page.context().close();
}

await browser.close();
