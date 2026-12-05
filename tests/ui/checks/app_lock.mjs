// The app lock (5 Dec, part 2 of passkeys; gateway/auth/app_lock.py, gateway/ui/app-lock.js, signin.js) and the
// sign-in page asking for the fingerprint by itself. A real browser with Chromium's virtual authenticator:
//   - Settings › Sign-in offers "Lock Logos on this device": Off until chosen; opened with the fingerprint on a device
//     that has a passkey (turning it on asks for it), or with a PIN code anywhere, also with passkeys not set up;
//   - the PIN: set by typing it twice (and the password when it was not typed lately), in fields that show dots but
//     are not password fields; changed, removed;
//   - once the server says "locked", opening Logos shows the lock screen and nothing behind it: nothing of the
//     person's is drawn, every data request is refused, the fingerprint is asked for at once (or the number pad is
//     shown), and after it the person is where they were;
//   - the number pad: large keys, dots not digits, no text field; wrong PINs are counted down by the server and after
//     five only the password is left; a fingerprint lock shows "Use PIN instead" only when a PIN is set;
//   - "Every time": leaving the screen covers the page at once and tells the server; coming back asks, and the page is
//     as it was (no reload);
//   - "Use password instead" signs out and is a full sign-in; the session it starts is under this device's lock again;
//   - the sign-in page, on a device with a passkey, asks for the fingerprint as it opens: in with one touch and no tap;
//     not straight after signing out; closing the prompt leaves the password form with no complaint.
// The server here is a stand-in (tests/ui/serve.py lock_api); the real one's refusals are tests/gateway/test_app_lock.py.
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

async function open(opts) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/setup/status', (r) => r.fulfill({ json: { completed: true } }));
  const cdp = await ctx.newCDPSession(page);
  await cdp.send('WebAuthn.enable');
  const { authenticatorId } = await cdp.send('WebAuthn.addVirtualAuthenticator', { options: { protocol: 'ctap2', transport: 'internal', hasResidentKey: true,
    hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true } });
  // The reader says no (a finger it does not know) or yes.
  const finger = (yes) => cdp.send('WebAuthn.setUserVerified', { authenticatorId, isUserVerified: yes });
  return { ctx, page, errs, finger };
}
async function loginPage(page, hash = '') {
  await page.goto(`${BASE}/login${hash}`); await page.waitForTimeout(700);
  await page.mouse.click(20, 20); await page.waitForTimeout(900);
}
async function withPassword(page) {
  await page.fill('#identifier', 'gary'); await page.fill('#password', PASSWORD);
  await page.locator('form button[type=submit]').click();
}
// The page leaves the screen (the app switcher, another app) or comes back, as the browser would tell it.
const screenState = (page, state) => page.evaluate((s) => {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => s });
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => s === 'hidden' });
  document.dispatchEvent(new Event('visibilitychange'));
}, state);
const lockUp = (page) => page.evaluate(() => {
  const el = document.querySelector('.lock-screen'), shell = document.querySelector('.shell');
  return { up: !!el && getComputedStyle(el).display !== 'none', cls: document.documentElement.classList.contains('app-locked'),
    behind: shell ? getComputedStyle(shell).display : 'gone', words: document.body.innerText };
});
// A device with a passkey, signed in: password, the offer, Yes.
async function addDevice(page) {
  await loginPage(page); await withPassword(page);
  await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {}); await page.waitForSelector('.ask-panel.pk-offer', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(400);
  await page.locator('.ask-panel button[type=submit]').click();
  await page.waitForFunction(() => { const d = document.querySelector('.ask-panel h2'); return d && d.textContent === 'Done'; }, null, { timeout: 8000 }).catch(() => {});
  await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(300);
}
const lockRow = (page) => page.locator('.pk-lock-row');
async function choose(page, value, phone = true) {
  if (phone) {
    await page.locator('.pk-lock-row .st-pick').click(); await page.waitForSelector('.st-options');
    await page.locator(`.st-options .st-option:has(input[value="${value}"])`).click();
  } else await page.locator('.pk-lock-row select').selectOption(value);
  await page.waitForTimeout(900);
}

try {
  // ── a device with no passkey: the lock is offered with a PIN code, not with a fingerprint ────────────────────
  await server({ on: true, reset: true });
  {
    const { ctx, page, errs } = await open(PHONE);
    await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-lock-row', { timeout: 8000 }).catch(() => {});
    ok(await lockRow(page).count() === 1 && await page.locator('.pk-pin-row').count() === 1, 'no passkey on this device: the app lock and the PIN code are offered');
    ok(await page.locator('.pk-lock-way-row').count() === 0, 'no passkey on this device: no choice of fingerprint');
    ok(!errs.length, `no passkey: no page errors (${errs.join('; ')})`);
    await ctx.close();
  }

  // ── a phone with a passkey ────────────────────────────────────────────────────────────────────────────
  await server({ on: true, reset: true, signed_out: true });
  const { ctx, page, errs, finger } = await open(PHONE);
  await addDevice(page);
  ok((await server({})).passkeys.length === 1, 'phone: this device has a passkey');
  await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-lock-row', { timeout: 8000 }).catch(() => {});
  const rowWords = await lockRow(page).textContent().catch(() => '');
  ok(/Lock Logos on this device/.test(rowWords) && /fingerprint or PIN code/.test(rowWords), `phone: Settings › Sign-in offers the app lock ("${rowWords.trim().slice(0, 70)}")`);
  ok(/Off/.test(await page.locator('.pk-lock-row .st-pick').textContent()), 'phone: it is Off until chosen');
  ok(/Fingerprint/.test(await page.locator('.pk-lock-way-row .st-pick').textContent()), 'phone: a device with a passkey unlocks with the fingerprint unless you choose the PIN');
  let st = await server({});
  ok(st.lock.mode === '' && st.lock.locked === false, 'phone: and off at the server');
  // Off: leaving the screen covers nothing and locks nothing.
  await screenState(page, 'hidden'); await page.waitForTimeout(300);
  ok(!(await lockUp(page)).up, 'phone: with it off, leaving the screen shows no lock');
  await screenState(page, 'visible'); await page.waitForTimeout(300);
  st = await server({});
  ok(!(await lockUp(page)).up && st.lock.locked === false && st.lock.hidden === 0, 'phone: nor coming back; the server heard nothing');
  await page.locator('.pk-lock-row .st-pick').click(); await page.waitForSelector('.st-options');
  const offered = await page.locator('.st-options .st-option strong').allTextContents();
  ok(JSON.stringify(offered) === JSON.stringify(['Off', 'Every time', 'After 5 min', 'After 15 min', 'After 1 hour']), `phone: the choices (${offered.join(' / ')})`);
  await page.screenshot({ path: `${OUT}/app-lock-choices-phone.png` });
  // The reader says no: nothing is turned on.
  await finger(false);
  await page.locator('.st-options .st-option:has(input[value="5"])').click(); await page.waitForTimeout(1500);
  st = await server({});
  ok(st.lock.mode === '' && /Off/.test(await page.locator('.pk-lock-row .st-pick').textContent()), 'phone: a fingerprint that is not given turns nothing on, and the row says Off again');
  await finger(true);
  await choose(page, '5');
  st = await server({});
  ok(st.lock.mode === '5' && st.lock.method === 'finger' && st.lock.locked === false, `phone: chosen with the fingerprint: on at the server (${st.lock.mode}, ${st.lock.method})`);
  ok(/After 5 min/.test(await page.locator('.pk-lock-row .st-pick').textContent()) && /^On\./.test(await page.locator('.pk-lock-msg').textContent()), 'phone: the row says so');
  const fit = await page.evaluate(() => { const v = document.querySelector('.pk-lock-row .st-pick-value'); return { wide: document.documentElement.scrollWidth > innerWidth + 1, cut: v.scrollWidth > v.clientWidth + 1 }; });
  ok(!fit.wide && !fit.cut, `phone: nothing sideways, and the chosen time is not cut short (${JSON.stringify(fit)})`);
  await page.screenshot({ path: `${OUT}/app-lock-settings-phone.png` });

  // ── away for longer than that: opening Logos shows the lock and nothing behind it ────────────────────────────
  await finger(false);                                    // so the lock screen stays up to be looked at
  await server({ lock: { locked: true, refused: 0 } });
  await page.goto(`${BASE}/#/lists`); await page.reload(); await page.waitForSelector('.lock-screen', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(1500);
  let up = await lockUp(page);
  ok(up.up && up.cls, 'locked: opening Logos shows the lock screen');
  ok(up.behind === 'none', `locked: the app behind it is not drawn (${up.behind})`);
  ok(/Logos is locked/.test(up.words) && !/Shopping list|Gary|Video games|Household/.test(up.words), `locked: no names, lists or chats on the page ("${up.words.replace(/\s+/g, ' ').slice(0, 80)}")`);
  ok(await page.evaluate(() => document.querySelector('#view').children.length === 0), 'locked: nothing was drawn into the app at all');
  st = await server({});
  ok(st.lock.refused >= 1 && st.lock.locked === true, `locked: the server refused what was asked for (${st.lock.refused}) and is still locked`);
  ok(await page.locator('.lock-unlock').count() === 1 && await page.locator('.lock-password').count() === 1 && await page.locator('.lock-screen button').count() === 2,
    'locked: one button, and "Use password instead" (no "Use PIN instead": no PIN is set)');
  const tryText = await page.locator('.lock-unlock').textContent();
  ok(/Try again/.test(tryText) && /Nothing was used|could not/.test(await page.locator('.lock-msg').textContent()), `locked: the fingerprint was asked for at once; not given, the button says "${tryText}"`);
  const target = await page.locator('.lock-unlock').boundingBox();
  ok(target.height >= 44 && !(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)), `locked: a ${Math.round(target.height)} px button, nothing sideways`);
  await page.screenshot({ path: `${OUT}/app-lock-screen-phone.png` });
  await finger(true);
  await page.locator('.lock-unlock').click();
  await page.waitForSelector('.lock-screen', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(1500);
  up = await lockUp(page); st = await server({});
  ok(!up.up && !up.cls && st.lock.locked === false, 'unlocked: the fingerprint opens it');
  ok(new URL(page.url()).hash === '#/lists' && /Shopping list/.test(up.words), `unlocked: back where the person was (${new URL(page.url()).hash})`);

  // ── "Every time": leaving the screen covers the page at once; coming back asks, and the page is as it was ────
  await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-lock-row', { timeout: 8000 }).catch(() => {});
  await choose(page, 'always');
  st = await server({});
  ok(st.lock.mode === 'always', 'every time: chosen with no second fingerprint (it was on already)');
  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1200);
  await page.evaluate(() => { window.__same = 1; });
  await server({ lock: { refused: 0 } });
  await finger(false);
  await screenState(page, 'hidden'); await page.waitForTimeout(500);
  up = await lockUp(page); st = await server({});
  ok(up.up && up.behind === 'none', 'every time: leaving the screen covers the page at once');
  ok(st.lock.locked === true && st.lock.hidden === 1, 'every time: and the server locks the session there and then');
  await screenState(page, 'visible'); await page.waitForTimeout(1500);
  up = await lockUp(page);
  ok(up.up && /Try again/.test(await page.locator('.lock-unlock').textContent()), 'every time: coming back asks for the fingerprint at once (not given: still locked)');
  await finger(true);
  await page.locator('.lock-unlock').click();
  await page.waitForSelector('.lock-screen', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(600);
  up = await lockUp(page);
  ok(!up.up && await page.evaluate(() => window.__same === 1) && new URL(page.url()).hash === '#/lists', 'every time: unlocked, the page is as it was (not loaded again)');
  ok(/Shopping list/.test(up.words), 'every time: with what was on it');
  // In use on screen: the page keeps saying so, and a reload is not "put down".
  st = await server({ lock: { seen: 0, hidden: 0 } });
  await page.evaluate(() => { window.dispatchEvent(new Event('pagehide')); });
  await screenState(page, 'hidden'); await page.waitForTimeout(300);
  st = await server({});
  ok(st.lock.hidden === 0 && st.lock.locked === false, 'every time: a page being left for another (a reload) does not lock');
  await page.reload(); await page.waitForTimeout(1500);
  ok(!(await lockUp(page)).up && (await server({})).lock.seen >= 1, 'every time: the reloaded page is open, and says it is in use');

  // ── "Use password instead": a full sign-in, and the new session is under this device's lock again ──────────
  await finger(false);
  await screenState(page, 'hidden'); await page.waitForTimeout(300); await screenState(page, 'visible'); await page.waitForTimeout(1200);
  ok((await lockUp(page)).up, 'password instead: locked again');
  await page.locator('.lock-password').click();
  await page.waitForURL((u) => u.pathname === '/login', { timeout: 8000 }).catch(() => {});
  st = await server({});
  ok(new URL(page.url()).pathname === '/login' && st.signed_out === true, 'password instead: signs this session out and opens the sign-in page');
  ok(new URL(page.url()).hash === '#/lists', 'password instead: keeping the place');
  await finger(true);
  await page.waitForTimeout(2500);
  ok(new URL(page.url()).pathname === '/login' && (await server({})).signed_out === true, 'password instead: the sign-in page does not ask for the fingerprint by itself this time');
  await page.mouse.click(20, 20); await page.waitForTimeout(900);
  await withPassword(page);
  await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(2500);
  st = await server({}); up = await lockUp(page);
  ok(!up.up && st.signed_out === false && new URL(page.url()).hash === '#/lists', 'password instead: the password signs in, unlocked, back at the same place');
  ok(st.lock.mode === 'always' && st.lock.device !== '', `password instead: the new session is under this device's lock again (${st.lock.mode})`);
  ok(await page.locator('.ask-panel.pk-offer').count() === 0, 'password instead: no offer to add a device that is already added');

  // ── the sign-in page asks for the fingerprint by itself ───────────────────────────────────────────────────────
  await server({ signed_out: true });                      // the session ran out (nobody chose Sign out)
  await page.evaluate(() => localStorage.setItem('logos.passkey.noauto', String(Date.now() - 31000)));     // and "Use password instead" was a while ago
  await page.goto(`${BASE}/login#/calendar`);
  await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {});
  st = await server({});
  ok(new URL(page.url()).pathname === '/' && st.signed_out === false, 'sign-in page: on a device with a passkey it asks at once: in with one touch, no tap, nothing typed');
  ok(new URL(page.url()).hash === '#/calendar', `sign-in page: and back where the person was (${new URL(page.url()).hash})`);
  await page.waitForTimeout(1500);
  ok(!(await lockUp(page)).up, 'sign-in page: a fingerprint sign-in is not asked for the fingerprint a second time');
  // Closing the prompt: the password form, and no complaint.
  await server({ signed_out: true }); await finger(false);
  await page.goto(`${BASE}/login`); await page.waitForTimeout(2500);
  ok(new URL(page.url()).pathname === '/login' && await page.locator('.login-reveal.open #password').count() === 1, 'sign-in page: the prompt closed, the password form is there (no tap needed)');
  ok(((await page.locator('form .text-red-400').textContent().catch(() => '')) || '').trim() === '', 'sign-in page: with no complaint about a prompt the person did not ask for');
  ok(await page.locator('#passkey-btn').isVisible(), 'sign-in page: the fingerprint button is still there to tap');
  // Signing out with the app's own button: the page does not ask straight away.
  await finger(true);
  await page.locator('#passkey-btn').click();
  await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(1500);
  await page.evaluate(() => document.querySelector('.logout-btn').click());
  await page.waitForTimeout(600);
  if (await page.locator('.ask-panel button[type=submit]').count()) await page.locator('.ask-panel button[type=submit]').click();
  await page.waitForURL((u) => u.pathname === '/login', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(2500);
  st = await server({});
  ok(new URL(page.url()).pathname === '/login' && st.signed_out === true, 'sign-in page: straight after Sign out it does not ask by itself');
  // Half a minute on (the note is of when they signed out): it asks again.
  await page.evaluate(() => localStorage.setItem('logos.passkey.noauto', String(Date.now() - 31000)));
  await page.reload(); await page.waitForURL((u) => u.pathname === '/', { timeout: 8000 }).catch(() => {});
  ok(new URL(page.url()).pathname === '/', 'sign-in page: opened again later, it asks (the note is only for the moment after signing out)');
  ok(!errs.length, `phone: no page errors (${errs.join('; ')})`);
  await ctx.close();

  // ── the PIN code, on a Logos with fingerprint sign-in not set up at all ───────────────────────────────────────
  {
    await server({ on: false, reset: true });
    const { ctx, page, errs } = await open(PHONE);
    const tap = async (digits) => { for (const d of digits) await page.locator(`.lock-key[aria-label="${d}"]`).click(); };
    await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1500);
    ok(await page.locator('.set-index a[href="#/settings/signin"]').count() === 1, 'PIN: Settings has Sign-in also when fingerprint sign-in is not set up');
    await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-pin-row', { timeout: 8000 }).catch(() => {});
    ok(await page.locator('.pk-row, .pk-none, .pk-add').count() === 0 && await page.locator('.pk-lock-way-row').count() === 0, 'PIN: no devices, no fingerprint: the app lock with a PIN code only');
    ok(/Off/.test(await page.locator('.pk-lock-row .st-pick').textContent()), 'PIN: the lock is Off until chosen');
    // Choosing a time with no PIN yet: the sheet to make one, typed twice.
    await choose(page, 'always'); await page.waitForSelector('.pin-sheet #pin-one', { timeout: 5000 }).catch(() => {});
    const fields = await page.evaluate(() => [...document.querySelectorAll('.pin-sheet #pin-one, .pin-sheet #pin-two')].map((i) => ({ type: i.type, mode: i.inputMode, auto: i.autocomplete, sec: getComputedStyle(i).webkitTextSecurity })));
    ok(fields.length === 2 && fields.every((f) => f.type === 'text' && f.mode === 'numeric' && f.auto === 'off' && f.sec === 'disc'),
      `PIN: typed twice, in number fields that show dots and are not password fields (${JSON.stringify(fields[0])})`);
    ok(await page.locator('.pin-sheet .pin-pw-box').isHidden(), 'PIN: the password is not asked for until the server wants it');
    await page.fill('#pin-one', '40x7 1'); ok(await page.inputValue('#pin-one') === '4071', 'PIN: only digits go in');
    await page.fill('#pin-two', '4072'); await page.locator('.pin-sheet .fs-save').click(); await page.waitForTimeout(400);
    ok(/not the same/.test(await page.locator('.pin-sheet .fs-msg').textContent()), 'PIN: two different codes are not saved');
    await page.fill('#pin-two', '4071'); await page.locator('.pin-sheet .fs-save').click(); await page.waitForTimeout(500);
    ok(await page.locator('.pin-sheet .pin-pw-box').isVisible() && /password/.test(await page.locator('.pin-sheet .fs-msg').textContent()), 'PIN: the password was not typed lately: it is asked for');
    await page.screenshot({ path: `${OUT}/app-lock-pin-set-phone.png` });
    await page.fill('#pin-pw', 'not the password'); await page.locator('.pin-sheet .fs-save').click(); await page.waitForTimeout(500);
    ok(/not your password/.test(await page.locator('.pin-sheet .fs-msg').textContent()) && (await server({})).lock.has_pin === false, 'PIN: a wrong password sets nothing');
    await page.fill('#pin-pw', PASSWORD); await page.locator('.pin-sheet .fs-save').click();
    await page.waitForSelector('.pin-sheet', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(900);
    let st = await server({});
    ok(st.lock.has_pin && st.lock.mode === 'always' && st.lock.method === 'pin', `PIN: set, and the lock is on with it (${st.lock.mode}, ${st.lock.method})`);
    ok(/Every time/.test(await page.locator('.pk-lock-row .st-pick').textContent()) && /PIN code/.test(await page.locator('.pk-lock-msg').textContent()), 'PIN: the page says so');
    ok(/Change/.test(await page.locator('.pk-pin-set').textContent()) && await page.locator('.pk-pin-remove').count() === 1, 'PIN: the PIN row now offers Change, and Remove');
    const fit = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
    ok(!fit, 'PIN: nothing sideways');
    await page.screenshot({ path: `${OUT}/app-lock-pin-settings-phone.png`, fullPage: true });
    // A weak one is refused by the server, in its words.
    await page.locator('.pk-pin-set').click(); await page.waitForSelector('.pin-sheet #pin-one');
    await page.fill('#pin-one', '1234'); await page.fill('#pin-two', '1234'); await page.locator('.pin-sheet .fs-save').click(); await page.waitForTimeout(500);
    ok(/1234/.test(await page.locator('.pin-sheet .fs-msg').textContent()), 'PIN: 1234 is refused');
    await page.locator('.pin-sheet .fs-cancel').click(); await page.waitForTimeout(300);
    if (await page.locator('button.danger:has-text("Discard")').count()) await page.locator('button.danger:has-text("Discard")').click();
    await page.waitForTimeout(400);

    // Locked: the number pad.
    await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1200);
    await page.evaluate(() => { window.__same = 1; });
    await server({ lock: { refused: 0 } });
    await screenState(page, 'hidden'); await page.waitForTimeout(400);
    let up = await lockUp(page); st = await server({});
    ok(up.up && up.behind === 'none' && st.lock.locked === true, 'PIN: leaving the screen covers the page and locks the session');
    await screenState(page, 'visible'); await page.waitForTimeout(900);
    const pad = await page.evaluate(() => {
      const keys = [...document.querySelectorAll('.lock-key')].map((k) => k.getBoundingClientRect());
      return { keys: keys.length, small: Math.min(...keys.map((k) => Math.min(k.width, k.height))), inputs: document.querySelectorAll('.lock-screen input, .lock-screen textarea').length,
        dots: document.querySelectorAll('.lock-dot').length, on: document.querySelectorAll('.lock-dot.on').length, wide: document.documentElement.scrollWidth > innerWidth + 1,
        tall: document.querySelector('.lock-password').getBoundingClientRect().bottom <= innerHeight, pw: !!document.querySelector('.lock-password'), finger: !!document.querySelector('.lock-use-finger') };
    });
    ok(pad.keys === 11 && pad.small >= 56, `PIN pad: ten digits and a delete key, each at least ${Math.round(pad.small)} px`);
    ok(pad.inputs === 0 && pad.dots === 4 && pad.on === 0, 'PIN pad: no text field (nothing to fill in or save), and dots for the digits');
    ok(pad.pw && !pad.finger && !pad.wide && pad.tall, `PIN pad: "Use password instead" is there, on the screen without scrolling (${JSON.stringify(pad)})`);
    await page.screenshot({ path: `${OUT}/app-lock-pin-pad-phone.png` });
    await tap('111');
    ok(await page.locator('.lock-dot.on').count() === 3 && await page.locator('.lock-pin-ok').isDisabled() && !/1/.test(await page.locator('.lock-dots').textContent()), 'PIN pad: three typed: three dots, no digits shown, Unlock not yet');
    await page.locator('.lock-key-back').click(); await tap('11');
    await page.locator('.lock-pin-ok').click(); await page.waitForTimeout(700);
    st = await server({});
    ok(/4 tries left/.test(await page.locator('.lock-msg').textContent()) && st.lock.locked && st.lock.pin_left === 4, 'PIN pad: a wrong PIN: still locked, and the server counts the tries left');
    ok(await page.locator('.lock-dot.on').count() === 0, 'PIN pad: the dots are cleared for the next try');
    ok(st.lock.refused >= 0 && (await lockUp(page)).behind === 'none', 'PIN pad: nothing behind it meanwhile');
    await page.keyboard.type('4071'); await page.keyboard.press('Enter');
    await page.waitForSelector('.lock-screen', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(500);
    up = await lockUp(page); st = await server({});
    ok(!up.up && st.lock.locked === false && st.lock.pin_left === 5, 'PIN pad: the right PIN (typed on a keyboard, Enter) opens it');
    ok(await page.evaluate(() => window.__same === 1) && new URL(page.url()).hash === '#/lists' && /Shopping list/.test(up.words), 'PIN pad: the page is as it was');
    // Opening Logos locked (the time away has passed): the pad before anything else.
    await server({ lock: { locked: true, refused: 0 } });
    await page.reload(); await page.waitForSelector('.lock-pad', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(800);
    up = await lockUp(page); st = await server({});
    ok(up.up && up.behind === 'none' && st.lock.refused >= 1 && await page.evaluate(() => document.querySelector('#view').children.length === 0),
      'PIN: opening Logos locked shows the pad and draws nothing of the app');
    ok(!/Shopping list|Gary|Household/.test(up.words), 'PIN: no names or lists on the page');
    // Five wrong: the PIN is refused from then on; the password is the way in.
    for (let i = 0; i < 5; i++) { await tap('2580'); await page.locator('.lock-pin-ok').click(); await page.waitForTimeout(450); }
    st = await server({});
    ok(st.lock.pin_left === 0 && st.lock.locked && /Too many wrong PIN codes/.test(await page.locator('.lock-msg').textContent()), 'PIN: five wrong: no tries left, still locked, and it says to use the password');
    ok(await page.locator('.lock-pad.out').count() === 1 && await page.locator('.lock-pin-ok').isDisabled(), 'PIN: the pad is switched off');
    await page.keyboard.type('4071'); await page.keyboard.press('Enter'); await page.waitForTimeout(600);
    ok((await lockUp(page)).up && (await server({})).lock.locked, 'PIN: the right PIN no longer opens this session');
    await page.screenshot({ path: `${OUT}/app-lock-pin-out-phone.png` });
    ok(await page.locator('.lock-password').isVisible(), 'PIN: "Use password instead" is still there');
    // Unlocked again (as after a password sign-in): remove the PIN; its lock goes with it.
    await server({ lock: { locked: false, fails: 0 } });
    await page.goto(`${BASE}/#/settings/signin`); await page.reload(); await page.waitForSelector('.pk-pin-remove', { timeout: 8000 }).catch(() => {});
    await page.locator('.pk-pin-remove').click(); await page.waitForSelector('.ask-panel.pin-remove-ask');
    await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(900);
    if (await page.locator('.ask-panel #ask-pw').count()) { await page.fill('.ask-panel #ask-pw', PASSWORD); await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(900); }
    st = await server({});
    ok(st.lock.has_pin === false && st.lock.mode === '', 'PIN: removed, and the lock only it could open is off');
    ok(/Off/.test(await page.locator('.pk-lock-row .st-pick').textContent()) && /Set/.test(await page.locator('.pk-pin-set').textContent()) && await page.locator('.pk-pin-remove').count() === 0, 'PIN: the page says so');
    ok(!errs.length, `PIN: no page errors (${errs.join('; ')})`);
    await ctx.close();
  }

  // ── a fingerprint lock with a PIN set too: "Use PIN instead" ──────────────────────────────────────────────────
  {
    await server({ on: true, reset: true, signed_out: true });
    const { ctx, page, errs, finger } = await open(PHONE);
    await addDevice(page);
    await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-lock-row', { timeout: 8000 }).catch(() => {});
    await choose(page, '15');
    await page.locator('.pk-pin-set').click(); await page.waitForSelector('.pin-sheet #pin-one');
    await page.fill('#pin-one', '4071'); await page.fill('#pin-two', '4071'); await page.locator('.pin-sheet .fs-save').click();
    await page.waitForTimeout(600);
    if (await page.locator('.pin-sheet .pin-pw-box').isVisible().catch(() => false)) { await page.fill('#pin-pw', PASSWORD); await page.locator('.pin-sheet .fs-save').click(); }
    await page.waitForSelector('.pin-sheet', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(700);
    let st = await server({});
    ok(st.lock.mode === '15' && st.lock.method === 'finger' && st.lock.has_pin, 'both: a fingerprint lock, and a PIN set');
    ok(/PIN code opens it too/.test(await page.locator('.pk-lock-way-row').textContent()), 'both: the page says the PIN opens it too');
    await page.screenshot({ path: `${OUT}/app-lock-both-settings-phone.png`, fullPage: true });
    await finger(false);
    await server({ lock: { locked: true } });
    await page.goto(`${BASE}/#/lists`); await page.reload(); await page.waitForSelector('.lock-screen', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(1500);
    ok(await page.locator('.lock-use-pin').count() === 1 && /Try again/.test(await page.locator('.lock-unlock').textContent()), 'both: the fingerprint is asked for first; "Use PIN instead" is offered');
    await page.screenshot({ path: `${OUT}/app-lock-screen-with-pin-phone.png` });
    await page.locator('.lock-use-pin').click(); await page.waitForSelector('.lock-pad');
    ok(await page.locator('.lock-use-finger').count() === 1, 'both: the pad offers the way back to the fingerprint');
    for (const d of '4071') await page.locator(`.lock-key[aria-label="${d}"]`).click();
    await page.locator('.lock-pin-ok').click();
    await page.waitForSelector('.lock-screen', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(1200);
    st = await server({});
    ok(!(await lockUp(page)).up && st.lock.locked === false && st.lock.method === 'finger' && new URL(page.url()).hash === '#/lists', 'both: the PIN opens the fingerprint lock; it stays a fingerprint lock');
    // Changing how it opens, in Settings: to the PIN (typed once), no second lock.
    await finger(true);
    await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-lock-way-row', { timeout: 8000 }).catch(() => {});
    await page.locator('.pk-lock-way-row .st-pick').click(); await page.waitForSelector('.st-options');
    await page.locator('.st-options .st-option:has(input[value="pin"])').click(); await page.waitForSelector('.pin-sheet #pin-one');
    ok(await page.locator('.pin-sheet #pin-two').count() === 0, 'both: changing to the PIN asks for it once (it exists already)');
    await page.fill('#pin-one', '4071'); await page.locator('.pin-sheet .fs-save').click();
    await page.waitForSelector('.pin-sheet', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(900);
    st = await server({});
    ok(st.lock.method === 'pin' && st.lock.mode === '15' && /PIN code/.test(await page.locator('.pk-lock-way-row .st-pick').textContent()), `both: now opened with the PIN (${st.lock.method})`);
    ok(!errs.length, `both: no page errors (${errs.join('; ')})`);
    await ctx.close();
  }

  // ── a desktop ──────────────────────────────────────────────────────────────────────────────────────────────────
  {
    await server({ on: true, reset: true });
    const { ctx, page, errs, finger } = await open(DESK);
    await page.goto(`${BASE}/#/settings/signin`); await page.waitForSelector('.pk-add', { timeout: 8000 }).catch(() => {});
    await page.locator('.pk-add').click(); await page.waitForSelector('.ask-panel #ask-pw');
    await page.fill('.ask-panel #ask-pw', PASSWORD); await page.locator('.ask-panel button[type=submit]').click();
    await page.waitForSelector('.pk-lock-way-row', { timeout: 8000 }).catch(() => {});
    ok(await page.locator('.pk-lock-row select').count() === 1 && await page.locator('.pk-lock-way-row select').count() === 1, 'desktop: with this computer added, the app lock is offered with the fingerprint (dropdowns)');
    await choose(page, '15', false);
    let st = await server({});
    ok(st.lock.mode === '15', `desktop: chosen with the fingerprint (${st.lock.mode}; ${await page.locator('.pk-lock-msg').textContent().catch(() => '?')}; sheet ${await page.locator('.pin-sheet').count()}; ways ${await page.locator('.pk-lock-way-row select').count()}; ${errs.join('|')})`);
    await page.screenshot({ path: `${OUT}/app-lock-settings-desktop.png` });
    await finger(false);
    await server({ lock: { locked: true } });
    await page.reload(); await page.waitForSelector('.lock-screen', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(1500);
    const up = await lockUp(page);
    ok(up.up && up.behind === 'none' && !/Gary|Household/.test(up.words), 'desktop: locked: the lock screen and nothing else');
    await page.screenshot({ path: `${OUT}/app-lock-screen-desktop.png` });
    await finger(true);
    await page.locator('.lock-unlock').click();
    await page.waitForSelector('.lock-screen', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(800);
    ok(!(await lockUp(page)).up && new URL(page.url()).hash === '#/settings/signin', 'desktop: unlocked, back on the same page');
    // The PIN on a desktop: set in a dialog, the pad with a keyboard.
    await page.waitForSelector('.pk-pin-set', { timeout: 8000 }).catch(() => {});
    await page.locator('.pk-pin-set').click(); await page.waitForSelector('.pin-sheet #pin-one');
    await page.fill('#pin-one', '4071'); await page.fill('#pin-two', '4071'); await page.locator('.pin-sheet .fs-save').click(); await page.waitForTimeout(600);
    if (await page.locator('.pin-sheet .pin-pw-box').isVisible().catch(() => false)) { await page.fill('#pin-pw', PASSWORD); await page.locator('.pin-sheet .fs-save').click(); }
    await page.waitForSelector('.pin-sheet', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(700);
    await page.locator('.pk-lock-way-row select').selectOption('pin'); await page.waitForSelector('.pin-sheet #pin-one');
    await page.fill('#pin-one', '4071'); await page.locator('.pin-sheet .fs-save').click();
    await page.waitForSelector('.pin-sheet', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(900);
    st = await server({});
    ok(st.lock.method === 'pin' && st.lock.has_pin, `desktop: a PIN set and the lock changed to it (${st.lock.method})`);
    await page.screenshot({ path: `${OUT}/app-lock-pin-settings-desktop.png` });
    await server({ lock: { locked: true } });
    await page.reload(); await page.waitForSelector('.lock-pad', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(800);
    ok((await lockUp(page)).up && await page.locator('.lock-key').count() === 11, 'desktop: locked: the number pad');
    await page.keyboard.type('40'); await page.waitForTimeout(200);
    await page.screenshot({ path: `${OUT}/app-lock-pin-pad-desktop.png` });
    await page.keyboard.type('71'); await page.keyboard.press('Enter');
    await page.waitForSelector('.lock-screen', { state: 'detached', timeout: 8000 }).catch(() => {}); await page.waitForTimeout(800);
    ok(!(await lockUp(page)).up && (await server({})).lock.locked === false, 'desktop: the PIN typed on the keyboard opens it');
    // Off again: no fingerprint asked, and it stays off.
    await page.waitForSelector('.pk-lock-row select', { timeout: 8000 }).catch(() => {});
    await choose(page, '', false);
    st = await server({});
    ok(st.lock.mode === '' && /^Off/.test(await page.locator('.pk-lock-msg').textContent()), 'desktop: turned off again');
    ok(!errs.length, `desktop: no page errors (${errs.join('; ')})`);
    await ctx.close();
  }
} finally {
  await server({ on: false, reset: true }).catch(() => {});
  await browser.close();
}
