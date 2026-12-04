// The Calendar app on a host of its own (4 Dec; gateway/calendar_app.py, LOGOS_CALENDAR_HOST): on that host "/" is the
// Calendar app, with a manifest whose identity and scope are that host's root, so a phone that has Logos installed
// from the main address is still offered it. The main address is untouched. The host here is made up: Chrome is told
// that calendar.example.org is this machine.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const port = process.env.PORT || 8779;
const main = `http://127.0.0.1:${port}`, own = `http://calendar.example.org:${port}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--host-resolver-rules=MAP calendar.example.org 127.0.0.1'] });
const manifestOf = (page) => page.evaluate(() => [...document.querySelectorAll('link[rel=manifest]')].map((l) => l.getAttribute('href')));

for (const [name, viewport] of [['phone', { width: 390, height: 844 }], ['desktop', { width: 1440, height: 900 }]]) {
  const mobile = viewport.width < 600;
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const bad = []; page.on('console', (m) => { if (m.type() === 'error' && !/favicon|Failed to load resource/.test(m.text())) bad.push(m.text()); });
  await page.goto(`${own}/`); await page.waitForTimeout(2500);
  ok(JSON.stringify(await manifestOf(page)) === '["/static/calendar-host.webmanifest"]', `${name}: on its own host "/" links that host's calendar manifest, and only it`);
  ok(new URL(page.url()).pathname === '/' && new URL(page.url()).hash.startsWith('#/calendar'), `${name}: it opens on the Calendar (${page.url().replace(own, '')})`);
  ok(await page.locator('.page.calendar').count() === 1, `${name}: the Calendar screen is drawn`);
  ok(/<title>Logos Calendar<\/title>/.test(await page.evaluate(async () => (await fetch('/')).text())), `${name}: the page is named Logos Calendar`);
  const man = await page.evaluate(async () => (await fetch(document.querySelector('link[rel=manifest]').href)).json());
  ok(man.id === '/' && man.scope === '/' && man.start_url === '/' && man.display === 'standalone' && man.name === 'Logos Calendar',
    `${name}: its manifest is that host's own app (${man.id}, ${man.scope}, ${man.name})`);
  ok(await page.locator('.cal-app-hint').isVisible(), `${name}: the offer to install it is shown`);
  ok(await page.evaluate(async () => (await import('/ui/util.js')).loginPath()) === '/login', `${name}: its sign-in page is the plain /login, inside the app`);
  // the rest of Logos is inside it: same page, same address
  await page.evaluate(() => { location.hash = '#/lists'; }); await page.waitForTimeout(1200);
  ok(new URL(page.url()).pathname === '/' && await page.locator('.page.lists, .lists-body').count() >= 1, `${name}: Lists opens inside it, at the same address`);
  await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(1200);
  ok(new URL(page.url()).pathname === '/' && new URL(page.url()).host.startsWith('calendar.example.org'), `${name}: and Home too`);
  ok(!errs.length && !bad.length, `${name}: no errors on the way (${[...errs, ...bad].join('; ').slice(0, 300)})`);
  // its sign-in page carries the same manifest; the old /calendar address on this host is the same app
  await page.goto(`${own}/login`); await page.waitForTimeout(600);
  ok(JSON.stringify(await manifestOf(page)) === '["/static/calendar-host.webmanifest"]', `${name}: /login on that host links the same manifest`);
  await page.goto(`${own}/calendar`); await page.waitForTimeout(1500);
  ok(JSON.stringify(await manifestOf(page)) === '["/static/calendar-host.webmanifest"]', `${name}: /calendar on that host is that same app`);
  // the main address is as it was
  await page.goto(`${main}/`); await page.waitForTimeout(1500);
  ok(JSON.stringify(await manifestOf(page)) === '["/static/manifest.webmanifest"]' && /<title>Logos<\/title>/.test(await page.evaluate(async () => (await fetch('/')).text())), `${name}: the main address is still Logos`);
  ok(await page.evaluate(() => !window.LOGOS_ENTRY), `${name}: and is not the Calendar app`);
  await page.goto(`${main}/calendar`); await page.waitForTimeout(1500);
  ok(JSON.stringify(await manifestOf(page)) === '["/static/calendar.webmanifest"]', `${name}: /calendar there is the Calendar app as before`);
  await page.goto(`${main}/login`); await page.waitForTimeout(600);
  ok((await manifestOf(page)).every((m) => !/calendar/.test(m)), `${name}: and its sign-in page is Logos's`);
  await ctx.close();
}
await browser.close();
