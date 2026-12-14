// The service worker's push handling (1 Dec: a notification for the chat he was reading, which then stayed).
// sw.js runs here in Node with a stand-in `self`: windows on screen are asked whether they show that chat; one in
// front that does means no notification; otherwise it is shown, tagged by its chat so a newer one replaces it.
// Also, in a real browser, the page's answer (push.js showing) for the chat it shows and for another one.
import { readFileSync } from 'fs';
import vm from 'vm';
import { createRequire } from 'module';
import { fileURLToPath } from 'url';
const require = createRequire(import.meta.url);
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const src = readFileSync(fileURLToPath(new URL('../../../gateway/ui/sw.js', import.meta.url)), 'utf8');

function worker(wins) {
  const shown = [], listeners = {}, opened = [];
  const self = {
    addEventListener: (t, f) => { listeners[t] = f; }, skipWaiting: () => {}, location: { origin: 'https://logos.test' },
    clients: { matchAll: async () => wins, claim: async () => {}, openWindow: async (u) => { opened.push(u); } },
    registration: { showNotification: async (title, o) => { shown.push({ title, ...o }); },
      getNotifications: async (q) => shown.filter((n) => !n.closed && (!q || !q.tag || n.tag === q.tag)).map((n) => ({ tag: n.tag, close: () => { n.closed = true; } })) },
  };
  vm.runInNewContext(src, { self, caches: {}, fetch: () => {}, URL, MessageChannel, setTimeout, Promise, console });
  return { api: self.__logosPush, shown, opened, click: async (data) => { let p = null, closed = false;
    listeners.notificationclick({ notification: { data, close: () => { closed = true; } }, waitUntil: (x) => { p = x; } }); await p; return closed; } };
}
// A window: on screen or not, and what it answers (or never answers).
const win = (visibilityState, answer) => ({ visibilityState, got: [],
  postMessage(msg, ports) { this.got.push(msg); if (msg.type === 'logos-showing' && answer !== undefined && ports) ports[0].postMessage(answer); } });
const msg = { title: "Gary's agent", body: 'Done.', room: '!dm:test', link: '#/chat/room/!dm:test' };

{ const { api } = worker([]);
  ok(api.shouldShow(msg, []) === true, 'pure: no window on screen: shown');
  ok(api.shouldShow(msg, [{ showing: false }, null]) === true, 'pure: windows elsewhere or silent: shown');
  ok(api.shouldShow(msg, [{ showing: false }, { showing: true }]) === false, 'pure: one window showing that chat: not shown');
  ok(api.shouldShow({ clear: '!dm:test' }, []) === false, 'pure: a "clear" message shows nothing');
  ok(api.tagOf(msg) === '!dm:test' && api.tagOf({}) === 'logos', 'tagged by its chat');
}
{ const w = win('visible', { showing: true }); const { api, shown } = worker([w]);
  ok(await api.onPush(msg) === false && shown.length === 0, 'the chat is in front: no notification');
  ok(w.got.some((m) => m.type === 'logos-push'), 'and the page is still told a push came (its stall check)');
}
{ const { api, shown } = worker([win('visible', { showing: false })]);
  await api.onPush(msg);
  ok(shown.length === 1 && shown[0].tag === '!dm:test' && shown[0].renotify === true, 'another chat in front: shown, tagged by chat');
}
{ const w = win('hidden', { showing: true }); const { api, shown } = worker([w]);
  await api.onPush(msg);
  ok(shown.length === 1 && !w.got.length, 'a window not on screen is not asked: shown');
}
{ const { api, shown } = worker([win('visible')]);            // never answers (an old page)
  const t0 = Date.now(); await api.onPush(msg);
  ok(shown.length === 1 && Date.now() - t0 < 2000, `a window that does not answer: shown after a short wait (${Date.now() - t0} ms)`);
}

// A tapped agent reply opens the chat at that message (4 Dec): the link (gateway/push.py) carries its event id.
const jump = { ...msg, link: '#/chat/room/!dm:test?event=%24e2', event: '$e2' };
{ const { api, shown } = worker([]);
  await api.onPush(jump);
  ok(shown.length === 1 && shown[0].data.link === jump.link, `the notification keeps the link to the message (${shown[0] && shown[0].data.link})`);
}
{ const { opened, click } = worker([]);
  ok(await click({ link: jump.link, room: '!dm:test' }) === true && opened[0] === `/${jump.link}`, `no Logos open: tapping opens it at the message (${opened[0]})`);
}
{ const mk = (focused, visibilityState) => ({ url: 'https://logos.test/#/home', focused, visibilityState, got: [], focusCalls: 0,
    postMessage(m) { this.got.push(m); }, async focus() { this.focusCalls += 1; return this; } });
  const back = mk(false, 'hidden'), front = mk(true, 'visible');
  const { opened, click } = worker([back, front]);
  await click({ link: jump.link, room: '!dm:test' });
  ok(!opened.length && front.focusCalls === 1 && !back.focusCalls, 'Logos open: the window in front is brought forward, no second window');
  ok(front.got.length === 1 && front.got[0].type === 'logos-open' && front.got[0].link === jump.link, 'and told to go to the message (logos-open with its link)');
}

// 14 Dec: a push that takes a draft's alert back closes the notification with that tag, shows nothing, tells no page.
{ const w = win('visible', { showing: false }); const { api, shown } = worker([w]);
  await api.onPush({ title: 'A reply to Sam is ready to send', room: 'n-maildraft:k1', link: '#/settings/email/draft-k1' });
  await api.onPush({ title: 'Other', room: 'n-maildraft:k2', link: '#/settings/email/draft-k2' });
  const told = w.got.length;
  ok(await api.onPush({ clear: 'n-maildraft:k1' }) === false && shown.length === 2, 'clear: nothing new is shown');
  ok(shown[0].closed === true && !shown[1].closed, 'clear: only the notification with that tag is closed');
  ok(w.got.length === told, 'clear: no page is told a push came');
}

// The page's side, in a real browser: it answers yes only for the chat it shows, and only while it has the focus.
const { chromium } = require('playwright-core');
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(2500);
await page.bringToFront();
const ans = (room, link) => page.evaluate(async ([room, link]) => { const p = await import('/ui/push.js');
  // (headless Chrome may not report focus: stand in for a focused page)
  const had = document.hasFocus; document.hasFocus = () => true; try { return p.showing(room, link); } finally { document.hasFocus = had; } }, [room, link]);
ok(await ans('!dm:test', '') === true, 'page: showing its own chat says yes');
ok(await ans('!group:test', '') === false, 'page: another chat says no');
ok(await page.evaluate(async () => { const p = await import('/ui/push.js'); const had = document.hasFocus; document.hasFocus = () => false;
  try { return p.showing('!dm:test', ''); } finally { document.hasFocus = had; } }) === false, 'page: without the focus says no');
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(1500);
ok(await ans('!dm:test', '') === false, 'page: once the chat is left, no again');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
