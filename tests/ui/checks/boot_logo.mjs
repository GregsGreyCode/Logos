// While the app's scripts load, the logo breathes lightly in the middle of the page (5 Dec); it is in the page
// itself (no script needed), still for someone who asked for less motion, and gone the moment a
// screen is drawn, without anything moving.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const boot = () => { const s = getComputedStyle(document.querySelector('#view'), '::before'); const b = document.querySelector('.tabbar, .nav');
  return { name: s.animationName, dur: s.animationDuration, count: s.animationIterationCount, content: s.content, pos: s.position, events: s.pointerEvents,
    w: s.width, img: s.backgroundImage, empty: !document.querySelector('#view').childElementCount, wide: document.documentElement.scrollWidth > innerWidth + 1 }; };
for (const [w, hgt, mob, n, motion] of [[412, 915, true, 'phone', 'no-preference'], [1440, 900, false, 'desktop', 'no-preference'], [412, 915, true, 'phone, less motion', 'reduce']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob, reducedMotion: motion, serviceWorkers: 'block' });
  const page = await ctx.newPage();
  let release; const held = new Promise((r) => { release = r; });
  // The app's own script is held back: the logo needs no script (it is drawn by a style in the page itself).
  await page.route('**/ui/app.js', async (r) => { await held; r.continue(); });
  page.goto(`${BASE}/#/home`).catch(() => {});
  await page.waitForSelector('#view', { state: 'attached', timeout: 10000 });
  await page.waitForTimeout(400);
  const a = await page.evaluate(boot);
  if (motion === 'reduce') {
    ok(a.empty && a.name === 'none' && a.content !== 'none' && /logo\.svg/.test(a.img), `${n}: the logo is there and still (${a.name})`);
  } else {
    const secs = parseFloat(a.dur);
    ok(a.empty && a.name === 'boot-breathe' && a.count === 'infinite' && secs >= 1.6 && secs <= 2, `${n}: the logo breathes while the app loads, one breath in ${a.dur} (${a.name})`);
    ok(/logo\.svg/.test(a.img) && a.w === '96px', `${n}: it is the Logos logo (${a.w})`);
    ok(a.pos === 'fixed' && a.events === 'none' && !a.wide, `${n}: drawn over the page, so nothing moves when it goes, and it takes no taps`);
    await page.screenshot({ path: `${OUT}/boot-logo-${n}.png` });
  }
  release();
  await page.waitForFunction(() => document.querySelector('#view').childElementCount > 0, null, { timeout: 15000 }).catch(() => {});
  const b = await page.evaluate(boot);
  ok(!b.empty && b.content === 'none', `${n}: gone the moment a screen is drawn (${b.content})`);
  await ctx.close();
}
await browser.close();
