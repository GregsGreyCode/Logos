// The Calendar as an app of its own (4 Dec): /calendar is the same dashboard with the calendar's manifest, so a phone
// installs it beside Logos; it opens on the Calendar, every other screen is still there, and the offer to install it
// shows only in a browser at that address.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const manifestOf = (page) => page.evaluate(() => [...document.querySelectorAll('link[rel=manifest]')].map((l) => l.getAttribute('href')));

for (const [name, viewport] of [['phone', { width: 390, height: 844 }], ['desktop', { width: 1440, height: 900 }]]) {
  const mobile = viewport.width < 600;
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${base}/calendar`); await page.waitForTimeout(2500);
  ok(JSON.stringify(await manifestOf(page)) === '["/static/calendar.webmanifest"]', `${name}: /calendar links the calendar's manifest, and only it`);
  ok(new URL(page.url()).pathname === '/calendar' && new URL(page.url()).hash.startsWith('#/calendar'), `${name}: it opens on the Calendar (${page.url().replace(base, '')})`);
  ok(await page.locator('.page.calendar').count() === 1, `${name}: the Calendar screen is drawn`);
  const man = await page.evaluate(async () => (await fetch('/static/calendar.webmanifest')).json());
  ok(man.id === '/calendar' && man.scope === '/calendar' && man.start_url === '/calendar' && man.display === 'standalone', `${name}: its manifest is its own app (${man.id}, ${man.scope})`);
  const icons = await page.evaluate(async (srcs) => Promise.all(srcs.map(async (s) => { const r = await fetch(s); return r.ok && r.headers.get('content-type'); })), man.icons.map((i) => i.src));
  ok(icons.every((t) => t && t.startsWith('image/')), `${name}: its icons are served (${icons})`);
  const hint = page.locator('.cal-app-hint');
  ok(await hint.isVisible(), `${name}: the offer to install it is shown`);
  ok(!(await page.locator('.cal-app-install').isVisible()) && /Add to Home screen/.test(await hint.textContent()), `${name}: without the browser's own offer it says how`);
  const hb = await hint.boundingBox();
  ok(hb && hb.x >= 0 && hb.x + hb.width <= viewport.width + 1 && !(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)), `${name}: it fits (${hb && Math.round(hb.width)} px)`);
  if (mobile) {
    const acts = await page.locator('.cal-app-no').boundingBox();
    ok(acts.height >= 43.5, `${name}: Not now is a 44 px target (${acts.height})`);
  }
  await page.screenshot({ path: `${process.argv[2]}/${mobile ? '' : 'desk/'}calendar-app-${name}.png` });
  // The browser says it can be installed: an Install button that asks the browser's own question.
  await page.evaluate(() => { const e = new Event('beforeinstallprompt', { cancelable: true });
    e.prompt = () => { window.__asked = true; return Promise.resolve(); }; e.userChoice = Promise.resolve({ outcome: 'dismissed' });
    window.dispatchEvent(e); window.__prevented = e.defaultPrevented; });
  await page.waitForTimeout(200);
  ok(await page.locator('.cal-app-install').isVisible() && await page.evaluate(() => window.__prevented), `${name}: with the browser's offer there is an Install button`);
  await page.locator('.cal-app-install').click(); await page.waitForTimeout(300);
  ok(await page.evaluate(() => window.__asked === true) && await hint.isVisible(), `${name}: Install asks the browser; declined, the offer stays`);
  // The rest of Logos, without leaving the app's address.
  await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(1500);
  ok(new URL(page.url()).pathname === '/calendar' && await page.locator('.page.calendar').count() === 0 && await page.locator('.home-ask, .home-widgets, .page.home').count() > 0, `${name}: Home opens inside the same address (${page.url().replace(base, '')})`);
  const nav = page.locator(mobile ? '.tabbar a[href="#/calendar"], .phone-tabs a[href="#/calendar"], nav a[href="#/calendar"]' : '.nav a[href="#/calendar"], nav a[href="#/calendar"]').first();
  if (await nav.count() && await nav.isVisible()) { await nav.click(); await page.waitForTimeout(1200);
    ok(new URL(page.url()).pathname === '/calendar' && await page.locator('.page.calendar').count() === 1, `${name}: and the menu's Calendar comes back to it`); }
  else { await page.evaluate(() => { location.hash = '#/calendar'; }); await page.waitForTimeout(1200); }
  ok(await page.evaluate(async () => (await import('/ui/util.js')).loginPath()) === '/calendar/login', `${name}: signing in again happens at the app's own sign-in address`);
  // Not now: put away on this device.
  await page.locator('.cal-app-no').click(); await page.waitForTimeout(200);
  ok(await page.locator('.cal-app-hint').count() === 0, `${name}: Not now puts the offer away`);
  await page.reload(); await page.waitForTimeout(2200);
  ok(await page.locator('.page.calendar').count() === 1 && await page.locator('.cal-app-hint').count() === 0, `${name}: and it stays away`);
  // An address with its own screen keeps it.
  await page.goto(`${base}/calendar#/lists`); await page.waitForTimeout(1800);
  ok(new URL(page.url()).hash === '#/lists', `${name}: /calendar#/lists opens Lists, not the Calendar`);
  ok(!errs.length, `${name}: no page errors (${errs.join('; ')})`);
  await ctx.close();

  // Installed (opened as an app): no offer.
  const ctx2 = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile });
  const app = await ctx2.newPage();
  // (the browser under test cannot be put in an app window, so it is told it is in one)
  await app.addInitScript(() => { const real = window.matchMedia.bind(window);
    window.matchMedia = (q) => (/display-mode:\s*standalone/.test(q) ? { matches: true, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} } : real(q)); });
  await app.goto(`${base}/calendar`); await app.waitForTimeout(2200);
  ok(await app.evaluate(() => matchMedia('(display-mode: standalone)').matches), `${name}: (opened as an installed app)`);
  ok(await app.locator('.page.calendar').count() === 1 && await app.locator('.cal-app-hint').count() === 0, `${name}: the installed app opens on the Calendar with no offer`);
  await ctx2.close();

  // Logos itself is as it was.
  const ctx3 = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile });
  const main = await ctx3.newPage();
  await main.goto(`${base}/#/calendar`); await main.waitForTimeout(2200);
  ok(JSON.stringify(await manifestOf(main)) === '["/static/manifest.webmanifest"]', `${name}: Logos at / still links its own manifest`);
  ok(await main.locator('.page.calendar').count() === 1 && await main.locator('.cal-app-hint').count() === 0, `${name}: and its Calendar has no offer`);
  ok(await main.evaluate(async () => (await import('/ui/util.js')).loginPath()) === '/login', `${name}: and it signs in at /login`);
  await main.goto(`${base}/`); await main.waitForTimeout(1500);
  ok(!new URL(main.url()).hash.startsWith('#/calendar'), `${name}: and / still starts where it did (${main.url().replace(base, '') || '/'})`);
  const mm = await main.evaluate(async () => (await fetch('/static/manifest.webmanifest')).json());
  ok(mm.id === '/' && mm.start_url === '/?source=app' && mm.scope === '/' && mm.shortcuts.some((s) => s.url === '/#/calendar'), `${name}: its manifest is unchanged but for a Calendar shortcut`);
  await ctx3.close();
}

// The sign-in page at the app's address goes back to the app.
{
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await page.route('**/auth/**', (r) => r.fulfill({ status: 401, json: {} }));
  await page.goto(`${base}/calendar/login`); await page.waitForTimeout(800);
  ok(await page.evaluate(() => typeof appHome === 'function' && appHome()) === '/calendar', 'sign-in at /calendar/login returns to /calendar');
  await page.goto(`${base}/login`); await page.waitForTimeout(800);
  ok(await page.evaluate(() => typeof appHome === 'function' && appHome()) === '/', 'sign-in at /login returns to /');
}
await browser.close();
