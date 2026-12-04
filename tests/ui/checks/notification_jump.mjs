// A tapped agent reply opens the chat at that message (Greg, 4 Dec): the phone alert's link (gateway/push.py) and a
// Notifications item (notify.js) carry its event id, #/chat/…?event=<id>. The chat goes back through the room until it
// has that message (fake-mx.js holds 300 older ones back, given out a page per scrollback), shows it in the
// middle, lit for about 2 s, and keeps it there when a newer message comes. One it cannot find: the newest, and a line.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const OUT = process.argv[2];
const browser = await chromium.launch({ executablePath: process.env.CHROME });

const where = (page, id) => page.evaluate((id) => {
  const log = document.querySelector('section.chat .log') || document.querySelector('.log');
  const el = log && log.querySelector(`[data-ev="${CSS.escape(id)}"]`);
  if (!el) return { found: false, hash: location.hash, note: document.querySelector('.mx-note')?.textContent || '' };
  const l = log.getBoundingClientRect(), b = el.getBoundingClientRect();
  return { found: true, hash: location.hash, lit: el.classList.contains('flash'), inView: b.top >= l.top - 1 && b.bottom <= l.bottom + 1,
    off: Math.round((b.top + b.height / 2) - (l.top + l.height / 2)), atBottom: log.scrollHeight - log.scrollTop - log.clientHeight < 80,
    note: document.querySelector('.mx-note')?.textContent || '', scrolled: window.__mx.scrolled || 0 };
}, id);

for (const [name, viewport, mobile] of [['desktop', { width: 1440, height: 900 }, false], ['phone', { width: 390, height: 844 }, true]]) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2 });
  await ctx.addInitScript(() => { try { localStorage.setItem('fake.history', '300'); } catch (e) {} });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const shot = (n) => page.screenshot({ path: `${OUT}/${mobile ? '' : 'desk/'}notification-jump-${n}.png` });

  // 1. The phone alert's link: the room, and the message far back ($old40 of 300: three pages back, then some).
  await page.goto(`${BASE}#/chat/room/${encodeURIComponent('!dm:test')}?event=${encodeURIComponent('$old40')}`);
  await page.waitForTimeout(1200);
  let r = await where(page, '$old40');
  ok(r.found, `${name}: the alert opens the agent's chat with that message in it (${r.hash})`);
  ok(r.found && r.scrolled >= 3, `${name}: it went back through the room for it (${r.scrolled} scrollbacks)`);
  ok(r.found && r.inView && Math.abs(r.off) < viewport.height * 0.2, `${name}: the message is on screen, in the middle (${r.off} px off centre)`);
  ok(r.found && r.lit, `${name}: and lit`);
  ok(r.hash === '#/chat/greg', `${name}: the address loses ?event= once there (${r.hash})`);
  await shot('found');
  // A newer message arrives: the chat stays where it is (no jump to the bottom).
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'A newer reply, just now.' }));
  await page.waitForTimeout(600);
  r = await where(page, '$old40');
  ok(r.found && r.inView && !r.atBottom, `${name}: a newer message does not pull it away (${r.off} px off centre)`);
  await page.waitForTimeout(1800);
  r = await where(page, '$old40');
  ok(r.found && !r.lit, `${name}: the light goes after about 2 s`);

  // 2. A Notifications item: its link carries the message too, and opens at it.
  const links = await page.evaluate(async () => {
    const n = await import('/ui/notify.js');
    const agents = (await (await fetch('/api/v2/agents')).json()).agents || [];
    return (await n.unreadFromAgents(agents)).map((i) => [i.event, i.link]);
  });
  const mine = links.find(([ev]) => ev && ev.startsWith('$'));
  ok(links.length && links.every(([ev, l]) => l.endsWith(`?event=${encodeURIComponent(ev)}`)), `${name}: Notifications items link to their message (${JSON.stringify(links.slice(0, 2))})`);
  if (mine) {
    await page.goto(`${BASE}#/home`); await page.waitForTimeout(600);
    await page.goto(`${BASE}${mine[1]}`); await page.waitForTimeout(1200);
    r = await where(page, mine[0]);
    ok(r.found && r.inView && r.lit, `${name}: a Notifications item opens the chat at its message`);
  }

  // 3. A message it cannot find: the newest, and a short line saying so.
  await page.goto(`${BASE}#/home`); await page.waitForTimeout(600);
  await page.goto(`${BASE}#/chat/greg?event=${encodeURIComponent('$not-here')}`);
  await page.waitForTimeout(2000);
  r = await page.evaluate(() => { const log = document.querySelector('section.chat .log') || document.querySelector('.log');
    return { atBottom: log.scrollHeight - log.scrollTop - log.clientHeight < 80, note: document.querySelector('.mx-note')?.textContent || '', hash: location.hash }; });
  ok(r.atBottom, `${name}: not found: the chat opens at the newest`);
  ok(/further back/.test(r.note), `${name}: and says so ("${r.note}")`);
  await shot('not-found');

  // 3b. A reply inside a conversation (thread): that conversation opens, at it.
  await page.evaluate(() => window.__mx.addThread('!dm:test', 'Plan the weekend', 'Saturday looks dry.'));
  const threadReply = await page.evaluate(async () => { const m = await import('/ui/mx.js'); const c = await m.get();
    const evs = c.getRoom('!dm:test').getLiveTimeline().getEvents(); const e = evs.filter((x) => x.threadRootId && x.threadRootId !== x.getId()).pop();
    return e ? [e.getId(), e.threadRootId] : null; });
  if (threadReply) {
    await page.goto(`${BASE}#/home`); await page.waitForTimeout(600);
    await page.goto(`${BASE}#/chat/greg?event=${encodeURIComponent(threadReply[0])}`); await page.waitForTimeout(1500);
    r = await where(page, threadReply[0]);
    ok(r.found && r.inView && r.hash === `#/chat/greg/thread/${encodeURIComponent(threadReply[1])}`, `${name}: a reply in a conversation opens that conversation at it (${r.hash})`);
  } else ok(false, `${name}: the fixture's conversation reply`);

  // 4. Plain chat (no ?event=): still opens at the newest, no line.
  await page.goto(`${BASE}#/home`); await page.waitForTimeout(600);
  await page.goto(`${BASE}#/chat/greg`); await page.waitForTimeout(1500);
  r = await page.evaluate(() => { const log = document.querySelector('section.chat .log') || document.querySelector('.log');
    return { atBottom: log.scrollHeight - log.scrollTop - log.clientHeight < 80, note: document.querySelector('.mx-note')?.textContent || '' }; });
  ok(r.atBottom && !r.note, `${name}: without ?event= the chat opens at the newest as before`);

  ok(!errs.length, `${name}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
