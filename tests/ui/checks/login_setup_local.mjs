// Nothing leaves the machine before you sign in (privacy audit, 4 Dec): the login and setup pages loaded Alpine from
// unpkg / jsdelivr, unpinned, and the dashboard asked Google Fonts for its fonts. Now Alpine (gateway/ui/vendor/alpine)
// and the fonts (gateway/ui/vendor/fonts) are Logos's own copies. For the login page, the setup page and the dashboard:
// every request the browser makes goes to this server; Alpine starts (x-cloak parts stay hidden, the form is drawn);
// the dashboard's text is drawn in Inter from the local copy. Screenshots: login.png, setup.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [path, ready] of [['/login', 'input[type=password]'], ['/setup', '[x-data]'], ['/', '#app, main, body']]) {
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage();
  const away = []; const errs = [];
  page.on('request', (r) => { const u = new URL(r.url()); if (!['127.0.0.1', 'localhost'].includes(u.hostname) && !['data:', 'blob:'].includes(u.protocol)) away.push(r.url()); });
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}${path}`, { waitUntil: 'networkidle' }).catch(() => {});
  await page.waitForSelector(ready, { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(600);
  ok(away.length === 0, `${path}: every request goes to this server${away.length ? ` (not: ${away.slice(0, 3).join(', ')})` : ''}`);
  if (path !== '/') {
    const alpine = await page.evaluate(() => !!window.Alpine && typeof window.Alpine.version === 'string' ? window.Alpine.version : '');
    ok(alpine === '3.17.6', `${path}: Alpine 3.17.6 starts from Logos's own copy (${alpine || 'none'})`);
    const cloaked = await page.$$eval('[x-cloak]', (els) => els.length);
    ok(cloaked === 0, `${path}: Alpine took over the page (no x-cloak left: ${cloaked})`);
    await page.screenshot({ path: `${OUT}/${path.slice(1)}.png` });
  } else {
    await page.waitForFunction(() => document.fonts.status === 'loaded', null, { timeout: 5000 }).catch(() => {});
    const fonts = await page.evaluate(async () => {
      await document.fonts.ready;
      return ['Inter', 'Space Grotesk', 'JetBrains Mono', 'Nunito'].map((f) => [f, document.fonts.check(`16px "${f}"`) && [...document.fonts].some((ff) => ff.family.replace(/"/g, '') === f && ff.status === 'loaded')]);
    });
    ok(fonts.find(([f]) => f === 'Inter')[1], `/: the dashboard's text is in Inter, from the local copy (${JSON.stringify(fonts)})`);
  }
  ok(errs.length === 0, `${path}: no page errors${errs.length ? ` (${errs[0]})` : ''}`);
  await ctx.close();
}
await browser.close();
