// The chat library is asked for again when a load fails (5 Dec: a phone showed "This device could not connect to
// your chats (Failed to fetch dynamically imported module …/matrix.js)" and stayed so: one failed load, while the
// server restarted or the phone had no network, was kept as the answer until the whole page was loaded again).
// This drives the real mx.js (its address with a query, so the checks' stand-in is not put in its place).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;

async function run(failFirst) {
  const page = await browser.newPage({ serviceWorkers: 'block' });   // or the worker fetches it, unseen by route()
  let asked = 0;
  await page.route('**/ui/vendor/matrix/matrix.js*', (r) => (++asked <= failFirst ? r.abort() : r.continue()));
  await page.goto(BASE); await page.waitForTimeout(800);
  const out = await page.evaluate(async () => {
    const mx = await import('/ui/mx.js?real');
    const one = async () => { try { const m = await mx.sdk(); return typeof m.createClient; } catch (e) { return 'failed: ' + e.message; } };
    const first = await one(); const again = await one();
    return { first, again, same: first === 'function' && (await mx.sdk()) === (await mx.sdk()) };
  });
  await page.close();
  return { ...out, asked };
}

let r = await run(0);
ok(r.first === 'function' && r.asked === 1, `a load that works is asked for once (${r.first}, ${r.asked})`);
r = await run(2);
ok(r.first === 'function', `two failed loads and then the library: the chat has it without a reload (${r.first})`);
ok(r.same, 'and everything gets the one copy');
r = await run(3);
ok(String(r.first).startsWith('failed'), `three failed loads are reported (${r.first})`);
ok(r.again === 'function', `and the next time the chat is opened it is asked for again, and loads (${r.again})`);
await browser.close();
