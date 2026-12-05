// Each screen's script loads when it is first opened (5 Dec), not with the app: opening on Home fetches neither
// Settings nor the chats; opening Settings then fetches it and draws it, with its style sheets put back in the
// place they had in the page (before the looks', so a look still dresses them); the others follow while idle.
// A screen whose script cannot be loaded says so, with Try again, instead of staying blank.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const asked = (list, file) => list.some((u) => new URL(u).pathname.endsWith(`/${file}`));

{
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const urls = [];
  page.on('request', (r) => urls.push(r.url()));
  await page.goto(`${BASE}/#/home`);
  await page.waitForSelector('#view .home-days', { timeout: 15000 });
  const atHome = [...urls];
  ok(asked(atHome, 'home.js') && asked(atHome, 'calendar.js'), 'Home and the Calendar it draws from load with the app');
  for (const f of ['settings.js', 'brain.js', 'lists.js', 'people.js', 'models.js', 'permissions.js', 'brain.css', 'permissions.css'])
    ok(!asked(atHome, f), `${f} is not fetched before Home is drawn`);
  await page.evaluate(() => { location.hash = '#/settings'; });
  await page.waitForSelector('#view .page, #view .set-search', { timeout: 15000 });
  ok(asked(urls, 'settings.js'), 'opening Settings fetches its script, and it is drawn');
  const order = await page.evaluate(() => [...document.querySelectorAll('link[rel="stylesheet"]')].map((l) => new URL(l.href).pathname.split('/').pop()));
  const at = (f) => order.indexOf(f);
  ok(at('brain.css') > -1 && at('permissions.css') > -1, `the screens' own style sheets are in the page (${order.join(' ')})`);
  ok(at('brain.css') < at('whats-new.css') && at('permissions.css') > at('setting.css') && at('permissions.css') < at('glass.css'),
    'each in its old place: before the looks');
  // The rest follow quietly once the first screen is in.
  await page.waitForTimeout(4500);
  for (const f of ['brain.js', 'lists.js', 'chat.js']) ok(asked(urls, f), `${f} is loaded while idle, before it is opened`);
  await page.close();
}

{
  // A screen's script that cannot be fetched (the server out of reach just then): the screen says so. (No service
  // worker here: what it fetches is not seen by page.route.)
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, serviceWorkers: 'block' });
  const page = await ctx.newPage();
  await page.route(/\/models\.js(\?|$)/, (r) => r.abort());
  await page.goto(`${BASE}/#/home`);
  await page.waitForSelector('#view .home-days', { timeout: 15000 });
  await page.evaluate(() => { location.hash = '#/models'; });
  const said = await page.waitForSelector('#view h1:has-text("This screen did not load")', { timeout: 8000 }).then(() => true).catch(() => false);
  ok(said, 'a screen that cannot be loaded says so');
  ok(await page.locator('#view button', { hasText: 'Try again' }).count() === 1, 'with Try again');
  await ctx.close();
}
await browser.close();
