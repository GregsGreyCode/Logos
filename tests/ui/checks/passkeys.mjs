// Fingerprint or face sign-in (passkeys, 5 Dec; gateway/auth/passkeys.py, gateway/ui/passkey.js, signin.js, the
// login page). A real browser with Chromium's virtual authenticator (a fingerprint reader that always says yes):
//   - with passkeys not set up, the login page and Settings are exactly as before;
//   - a password sign-in on a phone offers "Use your fingerprint next time?" once: No is remembered on the device,
//     Yes goes straight to the device's prompt and adds it;
//   - Settings › Sign-in lists the device, renames it, removes it, adds it again (asking for the password when it was
//     not typed lately);
//   - signed out, the button on the login page signs in with one touch and no typing, and returns to where the person
//     was; a removed device is told so.
// The server here is a stand-in (tests/ui/serve.py passkeys_api): it checks the challenge, the origin and the password
// rule; the signature checks are tests/gateway/test_passkeys.py. A passkey is tied to a host name, never an IP
// address, so this check opens the server as http://localhost (a browser treats that as secure).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://localhost:${process.env.PORT || 8779}`;
const PASSWORD = 'correct horse battery';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const server = (body) => fetch(`${BASE}/__passkeys`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).then((r) => r.json());
const PHONE = { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };
const DESK = { viewport: { width: 1440, height: 900 } };

async function open(opts, authenticator) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/setup/status', (r) => r.fulfill({ json: { completed: true } }));       // a Logos already set up
  if (authenticator) {
    const cdp = await ctx.newCDPSession(page);
    await cdp.send('WebAuthn.enable');
    await cdp.send('WebAuthn.addVirtualAuthenticator', { options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true,
      hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } });
  }
  return { ctx, page, errs };
}
// The login page starts on its splash: a tap anywhere shows the card.
async function loginPage(page, hash = '') {
  await page.goto(`${BASE}/login${hash}`); await page.waitForTimeout(700);
  await page.mouse.click(20, 20); await page.waitForTimeout(900);
}
const button = (page) => page.locator('#passkey-btn');
async function withPassword(page, password = PASSWORD) {
  await page.fill('#identifier', 'gary'); await page.fill('#password', password);
  await page.locator('form button[type=submit]').click();
}
const dialogTitle = (page) => page.locator('.ask-panel h2').first().textContent().catch(() => '');

try {
  // ── not set up: nothing changes ──────────────────────────────────────────────────────────────────────────────
  await server({ on: false, reset: true });
  {
    const { ctx, page, errs } = await open(PHONE, true);
    await page.route('**/auth/refresh', (r) => r.fulfill({ status: 401, json: {} }));      // signed out, as far as the page knows
    await loginPage(page);
    ok(await page.locator('#password').isVisible(), 'not set up: the login page has its password form');
    ok(!(await button(page).isVisible()), 'not set up: no fingerprint button, even on a device that could');
    await page.unroute('**/auth/refresh');
    await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1500);
    // Sign-in is still in Settings (the app lock with a PIN code lives there, checks/app_lock.mjs), with nothing about fingerprints.
    await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-pin-row', { timeout: 8000 }).catch(() => {});
    ok(await page.locator('.pk-pin-row').count() === 1 && await page.locator('.pk-row, .pk-none, .pk-add, .pk-lock-way-row').count() === 0,
      'not set up: Settings › Sign-in offers no fingerprint sign-in');
    ok(!/fingerprint|face/i.test(await page.locator('#view').innerText()), 'not set up: no word of fingerprints on that page');
    ok(!errs.length, `not set up: no page errors (${errs.join('; ')})`);
    await ctx.close();
  }

  // ── a phone ──────────────────────────────────────────────────────────────────────────────────────────────────
  await server({ on: true, reset: true, signed_out: true });
  const { ctx, page, errs } = await open(PHONE, true);
  await loginPage(page);
  ok(await button(page).isVisible(), 'phone: the login page offers "Sign in with fingerprint or face"');
  ok((await button(page).textContent()).includes('Sign in with fingerprint or face'), 'phone: in those words');
  const order = await page.evaluate(() => { const b = document.querySelector('#passkey-btn').getBoundingClientRect(), f = document.querySelector('form button[type=submit]').getBoundingClientRect(); return { above: b.top >= f.bottom, h: b.height, wide: document.documentElement.scrollWidth > innerWidth + 1 }; });
  ok(order.above && order.h >= 43.5 && !order.wide, `phone: under the password form's own button, a 44 px target, nothing sideways (${JSON.stringify(order)})`);
  ok(await page.locator('#identifier').isVisible() && await page.locator('#password').isVisible() && await page.locator('form button[type=submit]').isVisible(), 'phone: the password form is all still there');
  await page.screenshot({ path: `${OUT}/passkeys-login-phone.png` });
  // No passkey on this device yet: the prompt ends with nothing, and the page says what to do.
  await button(page).click(); await page.waitForTimeout(1500);
  const none = await page.locator('form .text-red-400').textContent().catch(() => '');
  ok(/No fingerprint sign-in was used/.test(none) && /Settings › Sign-in/.test(none), `phone: with no passkey on the device, it says so plainly ("${none.trim().slice(0, 60)}…")`);
  ok(new URL(page.url()).pathname === '/login', 'phone: and stays on the login page');

  // A wrong password, then the right one: the offer, once.
  await withPassword(page, 'not the password'); await page.waitForTimeout(600);
  ok(new URL(page.url()).pathname === '/login', 'phone: a wrong password stays on the login page');
  await withPassword(page);
  await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {}); await page.waitForSelector('.ask-panel.pk-offer', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(400);
  ok((await dialogTitle(page)) === 'Use your fingerprint next time?', `phone: after a password sign-in it offers "Use your fingerprint next time?" ("${await dialogTitle(page)}")`);
  await page.screenshot({ path: `${OUT}/passkeys-offer-phone.png` });
  await page.locator('.ask-panel .ask-no').click(); await page.waitForTimeout(400);
  ok((await server({})).passkeys.length === 0, 'phone: No adds nothing');
  // Signed in with the password again on this device: not asked twice.
  await server({ signed_out: true }); await loginPage(page); await withPassword(page);
  await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(2600);
  ok(await page.locator('.ask-panel').count() === 0, 'phone: No is remembered on this device (no offer the next time)');
  // Another device (nothing remembered): Yes goes straight to the device's prompt.
  await page.evaluate(() => localStorage.removeItem('logos.passkey.offer'));
  await server({ signed_out: true }); await loginPage(page); await withPassword(page);
  await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {}); await page.waitForSelector('.ask-panel', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(400);
  await page.locator('.ask-panel button[type=submit]').click();
  await page.waitForFunction(() => { const d = document.querySelector('.ask-panel h2'); return d && d.textContent === 'Done'; }, null, { timeout: 8000 }).catch(() => {});
  ok((await dialogTitle(page)) === 'Done', `phone: Yes adds this device with no password asked again ("${await dialogTitle(page)}")`);
  ok(await page.locator('.ask-panel #ask-pw').count() === 0, 'phone: (the password was typed a moment ago)');
  await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(300);
  let st = await server({});
  ok(st.passkeys.length === 1 && st.passkeys[0] === 'Android phone', `phone: one device kept, named for what it is (${JSON.stringify(st.passkeys)})`);

  // Settings › Sign-in.
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1500);
  const rowText = await page.locator('.set-index a[href="#/settings/signin"]').textContent().catch(() => '');
  ok(/Sign-in/.test(rowText) && /1 device/.test(rowText), `phone: Settings has Sign-in under You, saying "1 device" ("${rowText.trim()}")`);
  const group = await page.evaluate(() => document.querySelector('.set-index a[href="#/settings/signin"]')?.closest('.set-group')?.getAttribute('aria-label'));
  ok(group === 'You', `phone: in the You group (${group})`);
  await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-row', { timeout: 8000 }).catch(() => {});
  const line = await page.locator('.pk-row').first().textContent();
  ok(/Android phone/.test(line) && /This device/.test(line) && /not used yet/.test(line), `phone: the device is listed, marked "This device" ("${line.trim()}")`);
  const fit = await page.evaluate(() => ({ wide: document.documentElement.scrollWidth > innerWidth + 1, add: !!document.querySelector('.pk-add'), pw: !!document.querySelector('.pk-password-row .acc-pass-pick') }));
  ok(!fit.wide && !fit.add && fit.pw, `phone: no Add this device once it is added (5 Dec), the way to the password, nothing sideways (${JSON.stringify(fit)})`);
  // 11 Dec: the password is changed here, and nowhere else.
  await page.locator('.pk-password-row .acc-pass-pick').tap(); await page.waitForTimeout(500);
  ok(await page.locator('.acc-pass-sheet #acc-cur').count() === 1 && await page.locator('.acc-pass-sheet #acc-new').count() === 1, 'phone: Password › Change asks for the current and the new one');
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  if (await page.locator('.acc-pass-sheet').count()) await page.locator('.acc-pass-sheet button', { hasText: /Cancel|Close/ }).first().tap();
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${OUT}/passkeys-settings-phone.png` });
  // Rename.
  await page.locator('.pk-row .st-open').click(); await page.waitForSelector('#pk-name');
  await page.fill('#pk-name', 'Gary’s Pixel'); await page.locator('.ask-panel .fs-save').click(); await page.waitForTimeout(700);
  ok(/Gary’s Pixel/.test(await page.locator('.pk-row').first().textContent()), 'phone: renamed');
  // Add it again: it was not typed lately any more, so the password is asked; the device says it is there already.
  // (The page no longer offers Add for a device it knows is added, so it is made to forget which one this is,
  // as after site data was cleared: then the device itself says it is there already.)
  await server({ recent: false });
  await page.evaluate(() => localStorage.removeItem('logos.passkey.here'));
  await page.reload(); await page.waitForSelector('.pk-add', { timeout: 8000 }).catch(() => {});
  await page.locator('.pk-add').click(); await page.waitForSelector('.ask-panel #ask-pw', { timeout: 5000 }).catch(() => {});
  ok(await page.locator('.ask-panel #ask-pw').count() === 1, 'phone: adding later asks for the password first');
  await page.waitForTimeout(600);
  await page.screenshot({ path: `${OUT}/passkeys-password-phone.png` });
  await page.fill('#ask-pw', 'not the password'); await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(700);
  ok(/That is not your password/.test(await page.locator('.pk-msg').textContent()), 'phone: a wrong password adds nothing and says so');
  await page.locator('.pk-add').click(); await page.waitForSelector('.ask-panel #ask-pw');
  await page.fill('#ask-pw', PASSWORD); await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(1200);
  ok(/already added/.test(await page.locator('.pk-msg').textContent()), `phone: the same device twice: "This device is already added." ("${(await page.locator('.pk-msg').textContent()).trim()}")`);
  ok((await server({})).passkeys.length === 1, 'phone: still one');

  // Signed out: one touch, no typing, back where the person was.
  // (As straight after choosing Sign out: the page then waits for the button. On a later visit it asks for the
  // fingerprint by itself, checks/app_lock.mjs.)
  await page.evaluate(() => localStorage.setItem('logos.passkey.noauto', String(Date.now())));
  await server({ signed_out: true });
  await loginPage(page, '#/settings/signin');
  await button(page).click();
  await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {});
  st = await server({});
  ok(new URL(page.url()).pathname === '/' && st.signed_out === false, 'phone: signed out, the button signs in with one touch and no typing');
  ok(new URL(page.url()).hash === '#/settings/signin', `phone: and returns to where the person was (${new URL(page.url()).hash})`);
  await page.waitForSelector('.pk-row', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(1500);
  ok(/Last used/.test(await page.locator('.pk-row').first().textContent()), 'phone: the device now says when it was last used');
  ok(await page.locator('.ask-panel').count() === 0, 'phone: no offer after a fingerprint sign-in');

  // Remove: it stops working at the next try, and the login page says so.
  await page.locator('.pk-row .st-open').click(); await page.waitForSelector('.pk-remove');
  await page.locator('.pk-remove').click(); await page.waitForTimeout(800);
  ok(await page.locator('.pk-row').count() === 0 && await page.locator('.pk-none').count() === 0 && await page.locator('.pk-add').count() === 1, 'phone: removed: none listed, Add this device is back (removing the last one is allowed)');
  ok((await server({})).passkeys.length === 0, 'phone: gone at the server');
  await server({ signed_out: true }); await loginPage(page);
  await button(page).click(); await page.waitForTimeout(1500);
  const gone = await page.locator('form .text-red-400').textContent().catch(() => '');
  ok(/not on an account here any more/.test(gone) && new URL(page.url()).pathname === '/login', `phone: a removed device is told so and not signed in ("${gone.trim().slice(0, 50)}…")`);
  ok(!errs.length, `phone: no page errors (${errs.join('; ')})`);
  await ctx.close();

  // ── another address of the same Logos, not one passkeys were set up for ──────────────────────────────────────────
  {
    await server({ on: true, reset: true, signed_out: true, origins: ['https://logos.example.org'] });
    const { ctx, page, errs } = await open(PHONE, true);
    await loginPage(page);
    ok(await page.locator('#password').isVisible() && !(await button(page).isVisible()), 'another address: the login page has no button there (the device would refuse)');
    await withPassword(page); await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(2600);
    ok(await page.locator('.ask-panel').count() === 0, 'another address: no offer');
    await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-elsewhere', { timeout: 8000 }).catch(() => {});
    ok(await page.locator('.pk-elsewhere').count() === 1 && await page.locator('.pk-add').count() === 0, 'another address: Settings › Sign-in says to open Logos at its usual address');
    ok(!errs.length, `another address: no page errors (${errs.join('; ')})`);
    await ctx.close();
  }

  // ── a desktop ────────────────────────────────────────────────────────────────────────────────────────────────
  {
    // Without a fingerprint reader: the login page has no button; Settings says why this device cannot be added.
    await server({ on: true, reset: true, signed_out: true });
    const { ctx, page, errs } = await open(DESK, false);
    await loginPage(page);
    ok(await page.locator('#password').isVisible() && !(await button(page).isVisible()), 'desktop with no fingerprint reader: the login page has no button');
    await withPassword(page); await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(2600);
    ok(await page.locator('.ask-panel').count() === 0, 'desktop: no offer (it is for a phone that can)');
    await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-cannot', { timeout: 8000 }).catch(() => {});
    ok(await page.locator('.pk-cannot').count() === 1 && await page.locator('.pk-add').count() === 0, 'desktop with no fingerprint reader: Settings › Sign-in says this device cannot be added');
    ok(!errs.length, `desktop: no page errors (${errs.join('; ')})`);
    await ctx.close();
  }
  {
    // With one (a laptop's fingerprint reader): the same button and page, laid out for a wide screen.
    await server({ on: true, reset: true, signed_out: true });
    const { ctx, page, errs } = await open(DESK, true);
    await loginPage(page);
    ok(await button(page).isVisible(), 'desktop with a fingerprint reader: the button is there');
    await page.screenshot({ path: `${OUT}/desk/passkeys-login-desktop.png` });
    await withPassword(page); await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(1200);
    await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-add', { timeout: 8000 }).catch(() => {});
    await page.locator('.pk-add').click();
    await page.waitForSelector('.pk-row', { timeout: 8000 }).catch(() => {});
    ok(await page.locator('.pk-row').count() === 1 && await page.locator('.ask-panel').count() === 0, 'desktop: Add this device adds it (the password was typed a moment ago: not asked)');
    ok(/Added/.test(await page.locator('.pk-msg').textContent()), 'desktop: and says so');
    ok(/1 device/.test(await page.locator('.set-index a[href="#/settings/signin"] .set-value').textContent()), 'desktop: the Settings list beside it now says "1 device"');
    const crumbs = await page.locator('.set-crumb-page').textContent().catch(() => '');
    const wide = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
    ok(crumbs === 'Sign-in' && !wide, `desktop: Settings › Sign-in, nothing sideways ("${crumbs}")`);
    await page.screenshot({ path: `${OUT}/desk/passkeys-settings-desktop.png` });
    ok(!errs.length, `desktop: no page errors (${errs.join('; ')})`);
    await ctx.close();
  }
} finally {
  await server({ on: false, reset: true }).catch(() => {});       // as found, for the checks that follow
  await browser.close();
}
