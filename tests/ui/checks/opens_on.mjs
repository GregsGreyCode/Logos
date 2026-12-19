// Settings › Layout › Opens on: the page Logos starts on when opened with no page in the address (a browser's plain
// address, the installed app's launch at /?source=app). Automatic = Home in a browser, Agents in the app. A link, a
// reload, a notification's target, Back never change; a page the person cannot open falls back; no other page is
// lit (painted) first. Screenshots of the row on a phone and a desktop go to $SHOTS when set.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

// A fresh phone window; `opens` is the saved choice (undefined: never chosen); `app`: shown as an installed app.
async function open(path, { opens, app = false, admin = true, keep = null, ref = '' } = {}) {
  const ctx = keep || await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  if (!keep) {
    await ctx.addInitScript((a) => {
      if (a) { const mm = window.matchMedia.bind(window);
        window.matchMedia = (q) => (/display-mode:\s*standalone/.test(q) ? { ...mm('all'), matches: true, media: q, addEventListener() {}, removeEventListener() {} } : mm(q)); }
      window.__lit = [];
      new MutationObserver(() => { const t = [...document.querySelectorAll('.tabbar a[aria-current="page"]')].map((x) => x.getAttribute('aria-label')).join(); if (t && window.__lit.at(-1) !== t) window.__lit.push(t); })
        .observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ['aria-current'] });
    }, app);
  }
  const page = await ctx.newPage();
  await page.route(/\/api\/v2\/me$/, async (r) => {
    const res = await r.fetch(); const j = await res.json();
    j.prefs = { ...j.prefs, ...(opens ? { opens_on: opens } : {}) };
    if (!admin) j.role = 'member';
    r.fulfill({ response: res, json: j });
  });
  await page.goto(`${base}${path}`, ref ? { referer: ref } : {}); await page.waitForTimeout(1600);
  return { page, ctx };
}
const where = (p) => p.evaluate(() => ({ hash: location.hash, search: location.search, lit: window.__lit }));
async function expectHash(label, path, want, o = {}) {
  const { page, ctx } = await open(path, o);
  const w = await where(page);
  ok(w.hash.startsWith(want) || (want === '#/home' && !w.hash), `${label}: ${path} -> ${want} (${w.hash})`);
  ok(!w.search, `${label}: the marker is gone from the address (${w.search || 'plain'})`);
  await ctx.close();
  return w;
}

// Browser, plain address: Automatic is Home; each choice opens its page.
let w = await expectHash('browser automatic', '/', '#/home');
ok(w.lit.every((t) => t === 'Home'), `no other page lit first (${w.lit})`);
for (const [v, h, tab] of [['home', '#/home', 'Home'], ['chat', '#/chat', 'Agents'], ['calendar', '#/calendar', 'Calendar'], ['lists', '#/lists', 'Lists']]) {
  w = await expectHash(`browser ${v}`, '/', h, { opens: v });
  ok(w.lit.length > 0 && w.lit.every((t) => t === tab), `${v}: only ${tab} is ever lit (${w.lit})`);
}
// The app's launch.
w = await expectHash('app automatic', '/?source=app', '#/chat', { app: true });
ok(w.lit.every((t) => t === 'Agents'), `app automatic: Home never lit (${w.lit})`);
for (const [v, h] of [['home', '#/home'], ['chat', '#/chat'], ['calendar', '#/calendar'], ['lists', '#/lists']]) await expectHash(`app ${v}`, '/?source=app', h, { app: true, opens: v });
await expectHash('app, plain address after sign-in', '/', '#/chat', { app: true });
// A link wins, in the app and the browser; so does a notification's target.
await expectHash('link in browser', '/#/lists', '#/lists', { opens: 'calendar' });
await expectHash('link in app', '/?source=app#/calendar', '#/calendar', { opens: 'lists', app: true });
await expectHash('notification target', '/#/settings/layout', '#/settings/layout', { opens: 'lists', app: true });
await expectHash('Home link', '/#/home', '#/home', { opens: 'lists' });
// Installed before the new start (/#/chat): a first load is a launch; a reload, a referrer or history is not.
await expectHash('old app launch', '/#/chat', '#/lists', { opens: 'lists', app: true });
await expectHash('old app launch, Automatic', '/#/chat', '#/chat', { app: true });
await expectHash('browser at #/chat is a link', '/#/chat', '#/chat', { opens: 'lists' });
// Its sign-in had run out: the launch comes back from the sign-in page with the same #/chat. From any other page it is a link.
await expectHash('old app launch through sign-in', '/#/chat', '#/home', { opens: 'home', app: true, ref: `${base}/login` });
await expectHash('old app, #/chat from another page is a link', '/#/chat', '#/chat', { opens: 'home', app: true, ref: `${base}/settings` });
{
  const { page, ctx } = await open('/#/chat', { opens: 'lists', app: true });
  await page.reload(); await page.waitForTimeout(1200);
  ok((await where(page)).hash.startsWith('#/lists'), 'a reload on the page chosen stays');
  await page.goto(`${base}/#/chat`); await page.reload(); await page.waitForTimeout(1200);
  ok((await where(page)).hash === '#/chat', `a reload on #/chat stays (${(await where(page)).hash})`);
  await ctx.close();
}
// Back: from a page opened on the choice, Back does not return to an empty address.
{
  const { page, ctx } = await open('/', { opens: 'calendar' });
  await page.evaluate(() => { location.hash = '#/lists'; }); await page.waitForTimeout(500);
  await page.goBack(); await page.waitForTimeout(600);
  ok((await where(page)).hash.startsWith('#/calendar'), `Back returns to the chosen page (${(await where(page)).hash})`);
  await ctx.close();
}
// A page the person has not got falls back to Automatic (the choice names a screen they cannot open: Lists is open to all,
// so a value outside the list is the case).
await expectHash('unknown choice falls back', '/', '#/home', { opens: 'models' });
// The set-up for a new person still wins on the plain address.

// Settings: the row, its choices, kept with the login and in this browser.
for (const [name, vp, mobile] of [['phone', { width: 412, height: 915 }, true], ['desktop', { width: 1280, height: 900 }, false]]) {
  const ctx = await browser.newContext({ viewport: vp, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2 });
  const page = await ctx.newPage(); const puts = []; const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/me/prefs', (r) => { puts.push(r.request().postDataJSON()); r.fulfill({ json: { ok: true } }); });
  await page.goto(`${base}/#/settings/layout`); await page.waitForTimeout(1800);
  const row = page.locator('.opens-on-row');
  ok(await row.count() === 1, `${name}: Settings › Layout has the Opens on row`);
  ok(/Automatic|^auto$/.test(await row.locator('[data-choice="opens_on"]').evaluate((e) => (e.tagName === 'SELECT' ? e.value : e.textContent))), `${name}: it shows Automatic first`);
  if (process.env.SHOTS) await row.screenshot({ path: `${process.env.SHOTS}/opens-on-${name}.png` }).catch(() => {});
  if (mobile) { await row.locator('[data-choice="opens_on"]').click(); await page.waitForTimeout(300);
    const opts = await page.$$eval('.st-options .st-option strong', (e) => e.map((x) => x.textContent));
    ok(JSON.stringify(opts) === '["Automatic","Home","Agents","Calendar","Lists"]', `phone: the choices (${opts})`);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/opens-on-phone-choices.png` });
    await page.getByText('Calendar', { exact: true }).last().click(); await page.waitForTimeout(500);
  } else {
    const opts = await row.locator('select option').allTextContents();
    ok(JSON.stringify(opts) === '["Automatic","Home","Agents","Calendar","Lists"]', `desktop: the choices (${opts})`);
    await row.locator('select').selectOption('calendar'); await page.waitForTimeout(500);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/opens-on-desktop-page.png` });
  }
  ok(JSON.stringify(puts.at(-1)) === '{"opens_on":"calendar"}', `${name}: kept with the login (${JSON.stringify(puts.at(-1))})`);
  ok(await page.evaluate(() => localStorage.getItem('logos-opens-on')) === 'calendar', `${name}: and copied in this browser`);
  ok(errs.length === 0, `${name}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
