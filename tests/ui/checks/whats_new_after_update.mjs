// What's new after an update (4 Dec: "when a user hits update in Logos they should always be provided with a What's new
// page"; gateway/ui/whats-new.js noteUpdate/afterLoad, app.js). Reload on "Logos has been updated" starts over on
// Settings › What's new?since=<the version before>, "New since your last update" highlighted, Done back to the screen
// it was on; Update now in Settings › Updates does the same; an update that reloads by itself shows only a small card.
// Phone and desktop. Made-up versions and changes; the server's side is in tests/unit/test_whats_new.py.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2];
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const FRESH = [{ day: '2026-12-04', label: 'Today', items: ['Lights on Home: a light that can change colour has a small colour button',
  'Email: your agent can save a reply as a draft in your own Drafts folder'] }];
const EARLIER = [{ day: '2026-12-03', label: 'Yesterday', items: ['Calendar: each event says who added it'] }];

async function setup(viewport, phone) {
  const ctx = await browser.newContext({ viewport, ...(phone ? { isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : {}) });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const s = { commit: 'abc1234', auto: false, fresh: FRESH, sinces: [], seen: [], loads: 0 };
  page.on('load', () => { s.loads += 1; });
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    me.version = { commit: s.commit, date: 1795392000 }; me.prefs = { ...(me.prefs || {}), update_reload: s.auto ? 'auto' : 'ask' };
    await r.fulfill({ json: me }); });
  await page.route('**/api/v2/whats-new?*', (r) => r.fulfill({ json: { show: false, groups: [], more: 0, commit: s.commit, enabled: true, first: false } }));
  await page.route('**/api/v2/whats-new/history*', (r) => { const since = new URL(r.request().url()).searchParams.get('since');
    if (since) s.sinces.push(since);
    return r.fulfill({ json: since ? { groups: EARLIER, fresh: s.fresh, since_known: true, days: 30, commit: s.commit } : { groups: [...FRESH, ...EARLIER], days: 30, commit: s.commit } }); });
  await page.route('**/api/v2/whats-new/s*', (r) => { if (r.request().url().includes('/seen')) s.seen.push(JSON.parse(r.request().postData() || '{}')); return r.fulfill({ json: { ok: true } }); });
  return { ctx, page, errs, s };
}
const visible = (page) => page.evaluate(() => { Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' });
  document.dispatchEvent(new Event('visibilitychange')); });
const hash = (page) => page.evaluate(() => location.hash);

for (const [tag, viewport, phone] of [['phone', { width: 412, height: 915 }, true], ['desktop', { width: 1366, height: 860 }, false]]) {
  const { ctx, page, errs, s } = await setup(viewport, phone);
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(2000);
  ok(await page.locator('.updated-note').count() === 0, `${tag}: a first start notes the version, no card`);

  // ── Reload on "Logos has been updated" ──
  s.commit = 'def5678';
  await visible(page); await page.waitForTimeout(1200);
  const bar = page.locator('.update-bar').filter({ hasText: 'Logos has been updated' });
  ok(await bar.isVisible(), `${tag}: a newer Logos while on the page: the bar offers Reload`);
  const before = s.loads;
  await bar.getByRole('button', { name: 'Reload' }).click();
  await page.waitForFunction((n) => document.readyState === 'complete', before); await page.waitForTimeout(2500);
  ok(s.loads > before, `${tag}: Reload starts over`);
  ok((await hash(page)) === '#/settings/whatsnew?since=abc1234', `${tag}: and opens What's new since the version before (${await hash(page)})`);
  ok(s.sinces.includes('abc1234'), `${tag}: asking for what is new since it`);
  const fresh = page.locator('.wn-fresh');
  ok(await fresh.isVisible() && (await fresh.innerText()).includes('New since your last update') && (await fresh.innerText()).includes('Drafts folder'),
    `${tag}: "New since your last update" first, with the changes`);
  const bg = await fresh.evaluate((el) => getComputedStyle(el).backgroundColor);
  ok(bg !== 'rgba(0, 0, 0, 0)', `${tag}: highlighted (${bg})`);
  const fb = await fresh.boundingBox();
  ok(fb && fb.y < viewport.height * 0.6, `${tag}: in view without scrolling (${fb && Math.round(fb.y)})`);
  const pageText = await page.locator('.settings-body').innerText();
  ok(pageText.includes('Earlier') && pageText.includes('who added it'), `${tag}: the earlier changes below`);
  ok(s.seen.some((x) => x.commit === 'def5678'), `${tag}: the version is marked seen (no morning pop-up for it again)`);
  ok(await page.locator('.wn-panel').count() === 0, `${tag}: no pop-up over it`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}whats-new-after-update-${tag}.png` });
  if (phone) {
    const backHref = await page.locator('.topbar-back').getAttribute('href').catch(() => '');
    ok((backHref || '').startsWith('#/calendar'), `${tag}: the top bar's back arrow goes where you were (${backHref})`);
  }
  await page.getByRole('button', { name: /^Done/ }).click(); await page.waitForTimeout(1200);
  ok((await hash(page)).startsWith('#/calendar'), `${tag}: Done returns to where you were (${await hash(page)})`);

  // ── by itself: only the small card ──
  s.commit = '0123fed'; s.auto = true; s.fresh = [];
  await page.reload();       // opened again on a newer version (the "reload by itself" choice comes with /me)
  // That reload was itself a start on a new version (def5678 -> 0123fed) without asking: the card, not the page.
  await page.waitForTimeout(2200);
  ok((await hash(page)).startsWith('#/calendar'), `${tag}: an update that came by itself stays on the screen`);
  const card = page.locator('.updated-note');
  ok(await card.isVisible() && (await card.innerText()).includes('Logos was updated'), `${tag}: a small "Logos was updated" card instead`);
  ok(await page.locator('.wn-fresh, .wn-panel').count() === 0, `${tag}: and no What's new page or pop-up`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}whats-new-updated-card-${tag}.png` });
  // auto: a newer one while on the page starts over by itself, and says so with the card again
  const b2 = s.loads;
  s.commit = '4567abc';
  await visible(page); await page.waitForTimeout(3000);
  ok(s.loads > b2 && (await hash(page)).startsWith('#/calendar') && await page.locator('.updated-note').isVisible(),
    `${tag}: reloading by itself: the same screen, the card (${await hash(page)})`);
  await page.locator('.updated-note').getByRole('button', { name: "See what's new" }).click(); await page.waitForTimeout(1500);
  ok((await hash(page)) === '#/settings/whatsnew?since=0123fed', `${tag}: See what's new opens it since that version`);
  ok((await page.locator('.wn-fresh').innerText()).includes('Small fixes and improvements'), `${tag}: nothing worth a line: "Small fixes and improvements"`);
  await page.getByRole('button', { name: /^Done/ }).click(); await page.waitForTimeout(1000);
  ok((await hash(page)).startsWith('#/calendar'), `${tag}: and Done comes back`);

  // ── Update now in Settings › Updates (whoever manages Logos) ──
  s.auto = false; s.fresh = FRESH;
  await page.evaluate(() => { location.hash = '#/settings/updates'; }); await page.reload(); await page.waitForTimeout(1800);
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('logos:update-started')));
  // the dashboard restarts on the new version; the screen sees the job finish
  s.commit = '89abcde';
  const b3 = s.loads;
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('logos:update-finished'))); await page.waitForTimeout(3000);
  ok(s.loads > b3 && (await hash(page)) === '#/settings/whatsnew?since=4567abc', `${tag}: Update now, once finished: What's new (${await hash(page)})`);
  await page.getByRole('button', { name: /^Done/ }).click(); await page.waitForTimeout(1000);
  ok((await hash(page)) === '#/settings/updates', `${tag}: Done goes back to Updates`);
  ok(errs.length === 0, `${tag}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
