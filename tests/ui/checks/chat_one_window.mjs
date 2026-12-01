// One window runs the chat (Greg, 1 Dec): the installed app and a Chrome tab on one computer each ran it on the same
// encryption store, and Mira's library refused two of Béré's messages as replays ("Duplicate message index").
// Part 1, the real mx.js lock, two windows of one browser profile: the second does not start the chat and says so;
// its "Use here" takes the chat, and the first stops its own and says so. Part 2, the bar on the dashboard.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });   // one profile: shared storage and locks
const errs = [];
const open = async () => {
  const p = await ctx.newPage(); p.on('pageerror', (e) => errs.push(e.message));
  await p.route('**/_matrix/**', (r) => r.fulfill({ status: 500, json: {} }));     // the chat's server is not needed here
  await p.goto(`${base}/ui/sw.js`);                                                  // a plain page on the origin
  await p.evaluate(async () => {
    const mx = await import('/ui/mx.js?real&lock');
    localStorage.setItem('logos-mx-session:@me:test', JSON.stringify({ userId: '@me:test', accessToken: 't', deviceId: 'D' }));
    mx.bind('@me:test');
    window.__t = { mx, told: 0, reloads: 0 };
    window.addEventListener('logos:chat-elsewhere', () => { window.__t.told += 1; });
    mx.get().catch(() => {});                                                        // starts (its start may fail here)
  });
  await p.waitForTimeout(800);
  return p;
};
const a = await open();
const b = await open();
const st = (p) => p.evaluate(() => ({ elsewhere: window.__t.mx.elsewhere(), told: window.__t.told }));
let sa = await st(a), sb = await st(b);
ok(!sa.elsewhere && sa.told === 0, 'the first window has the chat');
ok(sb.elsewhere && sb.told === 1, 'the second does not start it, and says another window has it');
const lockOf = () => a.evaluate(async () => (await navigator.locks.query()).held.map((l) => l.name));
ok((await lockOf()).filter((n) => n === 'logos-chat-@me:test').length === 1, 'one chat lock is held, for this Matrix user');

await b.evaluate(() => window.__t.mx.useHere(() => { window.__t.reloads += 1; }));
await b.waitForTimeout(500);
sa = await st(a); sb = await st(b);
ok(sa.elsewhere && sa.told === 1, 'Use here in the second: the first stops its chat and says so');
ok(await b.evaluate(() => window.__t.reloads) === 1, 'and the second starts over with the chat');
const fresh = await (async () => { await b.close(); return open(); })();         // its fresh start, the first still open
ok(!(await st(fresh)).elsewhere, 'started over, it runs the chat (the first does not take it back by itself)');
ok(!(await st(a)).elsewhere === false, '(the first still says the chat is elsewhere)');
// The chat's window closes: the one showing the bar takes the chat back by itself (no Use here needed).
const freshLoads = [];
const c2 = await open();                                                           // a third window: the chat is elsewhere
ok((await st(c2)).elsewhere, '(a third window: the chat is elsewhere)');
c2.on('load', () => freshLoads.push(Date.now()));
await fresh.close(); await c2.waitForTimeout(1500);
ok(freshLoads.length === 1, 'the chat window closes: a window showing the bar starts over to take the chat back');
await c2.close(); await a.close();

// Part 2: the dashboard's bar.
const page = await ctx.newPage(); page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${base}/#/chat/greg`); await page.waitForTimeout(2000);
ok(await page.locator('.elsewhere-bar').count() === 0, 'no bar while this window has the chat');
await page.evaluate(() => window.__mx.goElsewhere()); await page.waitForTimeout(300);
const bar = page.locator('.elsewhere-bar');
ok(await bar.isVisible() && /open in another window/.test(await bar.textContent()), 'another window has it: the bar says so');
const box = await bar.boundingBox();
ok(box && box.y < 200, `across the top (y ${box && Math.round(box.y)})`);
await page.screenshot({ path: `${OUT}/chat-one-window.png` });
await bar.locator('button', { hasText: 'Use here' }).click(); await page.waitForTimeout(200);
ok(await page.evaluate(() => window.__mx.usedHere) === 1, 'Use here takes the chat');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
