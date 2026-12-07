// The server out of reach (23 Nov: Tailscale off on his phone, and the app failed quietly). The line waits for 10 s
// without one answer (7 Dec: it came up too often as the app opened).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(1500);
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload(); await page.waitForTimeout(1500);              // now under the worker: the app is kept
  ok(await page.locator('.reach-bar').count() === 0, `${n}: no line while the server answers`);

  // Open, then out of reach: a request fails and the line comes up.
  await ctx.setOffline(true);
  await page.evaluate(() => import('/ui/util.js').then((u) => u.api('/api/v2/activity')).catch(() => {}));
  await page.waitForTimeout(6000);
  ok(await page.locator('.reach-bar').count() === 0, `${n}: not for the first seconds (7 Dec: a phone's Tailscale waking, a restart)`);
  await page.waitForSelector('.reach-bar', { timeout: 9000 }).catch(() => {});
  ok(/Can.t reach Logos/.test(await page.locator('.reach-bar').textContent().catch(() => '')), `${n}: says it cannot reach Logos`);
  const box = await page.locator('.reach-bar').boundingBox();
  ok(box && box.x >= 10 && box.x + box.width <= w - 10, `${n}: fits the screen`);
  await page.screenshot({ path: `${OUT}/out-of-reach-${n}.png` });
  await page.click('.reach-again'); await page.waitForTimeout(500);
  ok(await page.locator('.reach-bar').count() === 1, `${n}: Try again while still out of reach keeps it`);

  // Back: the phone says it is online again, and the line goes by itself.
  await ctx.setOffline(false);
  await page.waitForTimeout(800);
  ok(await page.locator('.reach-bar').count() === 0, `${n}: gone once the server answers`);

  // Out of reach for a few seconds only (a phone opening the app as its Tailscale link wakes): nothing is said.
  await ctx.setOffline(true);
  await page.evaluate(() => import('/ui/util.js').then((u) => u.api('/api/v2/activity')).catch(() => {}));
  await page.waitForTimeout(5000);
  await ctx.setOffline(false);
  await page.waitForTimeout(7000);
  ok(await page.locator('.reach-bar').count() === 0, `${n}: five seconds out of reach, then back: the line never shows`);

  // Reopening the app (7 Dec, later): a line up from before it went to the background is gone at once, and comes
  // back only after a full 10 s without an answer; a server that answers on return never shows it.
  const vis = (state) => page.evaluate((st) => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => st });
    document.dispatchEvent(new Event('visibilitychange'));
  }, state);
  await ctx.setOffline(true);
  await page.evaluate(() => import('/ui/util.js').then((u) => u.api('/api/v2/activity')).catch(() => {}));
  await page.waitForSelector('.reach-bar', { timeout: 16000 }).catch(() => {});
  ok(await page.locator('.reach-bar').count() === 1, `${n}: (set-up) the line is up`);
  await vis('hidden'); await page.waitForTimeout(12000);
  await page.evaluate(() => import('/ui/util.js').then((u) => u.api('/api/v2/activity')).catch(() => {}));
  await vis('visible'); await page.waitForTimeout(300);
  ok(await page.locator('.reach-bar').count() === 0, `${n}: back in the app, the old line is gone at once`);
  await page.waitForTimeout(6000);
  ok(await page.locator('.reach-bar').count() === 0, `${n}: and not back within the first seconds`);
  await page.waitForSelector('.reach-bar', { timeout: 9000 }).catch(() => {});
  ok(await page.locator('.reach-bar').count() === 1, `${n}: still out of reach after 10 s: it comes back`);
  await vis('hidden'); await ctx.setOffline(false); await vis('visible'); await page.waitForTimeout(1500);
  ok(await page.locator('.reach-bar').count() === 0, `${n}: back in the app with the server answering: no line`);

  // Opening the app while out of reach: the kept copy opens and says why.
  await ctx.setOffline(true);
  await page.reload().catch(() => {}); await page.waitForTimeout(500);
  await page.waitForSelector('.reach-bar', { timeout: 16000 }).catch(() => {});
  ok(await page.locator('.topbar, .nav-links').count() > 0, `${n}: the app still opens`);
  ok(await page.locator('.reach-bar').count() === 1, `${n}: and says it cannot reach Logos`);
  await ctx.setOffline(false);
  await page.waitForTimeout(3000);
  ok(await page.locator('.reach-bar').count() === 0 && await page.locator('.home-date, main .view-box *').count() > 0, `${n}: and starts properly once back`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
