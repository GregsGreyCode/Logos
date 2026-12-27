// Opening the app on a connection that is not there (27 Dec: changed between Wi-Fi and mobile data, the logo went on breathing until
// the app was closed, even with Tailscale switched on again). Whether the first request fails or never ends, and whether
// or not the app was left meanwhile, it starts by itself once the server answers.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const base = `http://127.0.0.1:${process.env.PORT || 8779}/#/home`;
async function one(name, how, leave) {
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, serviceWorkers: 'block' });
  const page = await ctx.newPage();
  let out = true;
  const held = (r) => (out ? (how === 'fails' ? r.abort('connectionfailed') : undefined /* never answered */) : r.continue());
  await page.route('**/api/v2/me', held);
  await page.route('**/sw.js', held);
  await page.goto(base); await page.waitForTimeout(leave ? 1500 : 2500);
  const waiting = () => page.evaluate(() => !document.querySelector('#view').childElementCount);
  ok(await waiting(), `${name}: (set-up) the logo waits`);
  const vis = (state) => page.evaluate((st) => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => st });
    document.dispatchEvent(new Event('visibilitychange'));
  }, state);
  if (leave) await vis('hidden');
  out = false;
  if (leave) await vis('visible');
  // (Asked again and again: the page starts over meanwhile, and a question asked just then gets no answer.)
  let came = false;
  for (const until = Date.now() + 28000; !came && Date.now() < until; await page.waitForTimeout(200)) came = await page.evaluate(() => document.querySelector('#view').childElementCount > 0).catch(() => false);
  ok(came, `${name}: the app opens by itself`);
  await ctx.close();
}
await Promise.all([one('fails', 'fails', false), one('fails, left and back', 'fails', true), one('hangs', 'hangs', false), one('hangs, left and back', 'hangs', true)]);

// The session's renewal hanging: the other requests do not wait for it for ever.
{
  const page = await browser.newPage();
  await page.route('**/auth/refresh', () => {});
  await page.goto(base); await page.waitForTimeout(1200);
  const took = await page.evaluate(async () => { const u = await import('/ui/util.js'); const t = Date.now();
    const r = await Promise.race([u.refreshSession(), new Promise((k) => setTimeout(() => k('still waiting'), 16000))]); return [r, Date.now() - t]; });
  ok(took[0] === false, `a renewal that never ends is given up after ${Math.round(took[1] / 1000)} s`);
}
await browser.close();
