// A page left open runs old code (23 Nov: a phone still had the chat from before the fixes). It asks which Logos
// the server runs when it comes back to the screen, and starts over if that is not the one it loaded.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until, still } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });

async function run({ typed = '', newer = true, away = 61000 }) {
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  let commit = 'abc1234', loads = 0, asked = 0;
  page.on('load', () => { loads += 1; });
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    me.version = { commit, date: 1795392000 }; await r.fulfill({ json: me }); asked += 1; });
  await page.clock.install();
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`);
  // started: the app is drawn (its listeners are set), and the first questions answered
  await page.locator('.topbar').waitFor({ state: 'attached', timeout: 15000 }); await page.waitForLoadState('networkidle', { timeout: 8000 }).catch(() => {});
  if (typed) await page.evaluate((t) => { const x = document.createElement('textarea'); x.value = t; document.body.append(x); }, typed);
  const before = loads, askedBefore = asked;
  if (newer) commit = 'def5678';
  // away from the page for `away` ms, then back (0: still on it, only the ten-minute check)
  const vis = (v) => page.evaluate((v) => { Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => v });
    document.dispatchEvent(new Event('visibilitychange')); }, v);
  if (away) { await vis('hidden'); await page.clock.runFor(away); await vis('visible'); } else await page.clock.runFor(10 * 60000 + 1000);
  // it asks the server which Logos runs; a newer one ends in a reload or the bar, the same one in nothing
  const barUp = () => page.locator('.update-bar').isVisible().catch(() => false);
  if (newer) await until(async () => loads > before || await barUp(), 10000);
  else { await until(() => asked > askedBefore, 10000); await page.waitForTimeout(300); }
  const bar = away ? false : await barUp();
  if (bar) await still(page.locator('.update-bar'));
  // where it sits (Greg, 2 Dec: in the page's message stack, notices.js; on a phone just under the top bar)
  const box = bar ? await page.locator('.update-bar').boundingBox() : null;
  const tabs = bar ? await page.locator('.tabbar').boundingBox() : null;
  const top = bar ? await page.locator('.topbar').boundingBox() : null;
  const out = { reloaded: loads > before, bar, box, tabs, top, vw: page.viewportSize(), errs };
  await page.unrouteAll({ behavior: 'ignoreErrors' });     // a reload's own questions may still be on their way
  await page.close();
  return out;
}
let r = await run({});
ok(r.reloaded, 'a newer Logos on the server: the page starts over when it comes back');
r = await run({ newer: false });
ok(!r.reloaded, 'the same Logos: nothing happens');
r = await run({ away: 0 });
ok(!r.reloaded && r.bar, 'a newer Logos while you are on the page: no reload, a bar offers Reload (Greg, 30 Nov)');
const pr = r;
ok(pr.box && pr.top && pr.box.y >= pr.top.y + pr.top.height && pr.box.y <= pr.top.y + pr.top.height + 16 && pr.box.y + pr.box.height <= pr.tabs.y - 8,
  `phone: just under the top bar, clear of the tab bar (${pr.box && [pr.box.x, pr.box.y, pr.box.width, pr.box.height].map(Math.round)}; tabs at ${pr.tabs && Math.round(pr.tabs.y)})`);
r = await run({ away: 5000 });
ok(!r.reloaded, 'away only a few seconds: no reload either');
r = await run({ typed: 'half a message' });
ok(!r.reloaded, 'a newer Logos but something is being typed: it waits');
ok(r.errs.length === 0, `no page errors ${r.errs.join('|')}`);
// Where the card sits, seen without the fake clock (it stalls a desktop page's ten minutes): the same card app.js makes,
// in the page's message stack (notices.js; Greg, 2 Dec): top right below the header band on a computer, under the top
// bar on a phone.
for (const [w, hgt, mobile, tag] of [[1440, 900, false, 'desk'], [412, 915, true, 'phone']]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: mobile, hasTouch: mobile });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`);
  await page.locator('.topbar').waitFor({ state: 'attached', timeout: 15000 }); await page.waitForLoadState('networkidle', { timeout: 8000 }).catch(() => {});
  await page.evaluate(() => import('/ui/notices.js').then((n) => { const s = document.createElement('strong'); s.textContent = 'Logos has been updated.';
    n.show('update', { cls: 'update-bar', text: [s, ' Reload to get the new version.'], actions: [{ label: 'Reload', onClick() {} }], dismiss: () => {}, dismissLabel: 'Later' }); }));
  await still(page.locator('.update-bar'));
  const b = await page.locator('.update-bar').boundingBox();
  if (mobile) {
    const tabs = await page.locator('.tabbar').boundingBox(), top = await page.locator('.topbar').boundingBox();
    ok(b.y >= top.y + top.height && b.y + b.height <= tabs.y - 8 && b.x >= 10 && b.x + b.width <= w - 10, `${tag}: the card under the top bar, clear of the tabs (${Math.round(b.y)} / ${Math.round(top.y + top.height)})`);
  } else ok(Math.abs(b.x + b.width - (w - 16)) <= 2 && b.y >= 76 && b.y <= 90 && b.width <= 380, `${tag}: a small card at the top right, below the header band (${[b.x, b.y, b.width, b.height].map(Math.round)})`);
  await page.screenshot({ path: `${process.argv[2]}/${mobile ? '' : 'desk/'}update-card-${tag}.png` });
  await page.close();
}
await browser.close();
