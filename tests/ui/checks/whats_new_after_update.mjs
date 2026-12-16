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
// The calendar under it (15 Dec): how busy each day was; a day's lines come when it is picked (?day=).
const CAL = { calendar: [{ day: '2026-12-04', count: 2 }, { day: '2026-12-03', count: 1 }], weeks: 53, first: '2025-12-01', today: '2026-12-04' };
const dayOf = (r) => new URL(r.request().url()).searchParams.get('day');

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
    const day = dayOf(r);
    return r.fulfill({ json: since ? { ...CAL, groups: [], fresh: s.fresh, since_known: true, commit: s.commit }
      : { ...CAL, groups: day ? [...FRESH, ...EARLIER].filter((g) => g.day === day) : FRESH, commit: s.commit } }); });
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
    `${tag}: "New since your last update", with the changes`);
  const bg = await fresh.evaluate((el) => getComputedStyle(el).backgroundColor);
  ok(bg !== 'rgba(0, 0, 0, 0)', `${tag}: highlighted (${bg})`);
  const fb = await fresh.boundingBox();
  ok(fb && fb.y < viewport.height * 0.6, `${tag}: in view without scrolling (${fb && Math.round(fb.y)})`);
  ok(await page.locator('.wn-page + .wn-fresh').count() === 1 && await page.locator('.wn-fresh + .wn-switch').count() === 1 && await page.locator('.wn-page .wn-cal').isVisible() && await page.locator('.wn-cell[aria-pressed="true"]').count() === 0
    && !(await page.locator('.wn-day-view').isVisible()), `${tag}: under the calendar and above After updates; no day picked yet`);
  await page.locator('.wn-cell[data-day="2026-12-03"]').click(); await page.waitForTimeout(500);
  ok((await page.locator('.wn-day-view').innerText()).includes('who added it'), `${tag}: picking an earlier day shows its changes`);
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

// ── a wide screen (15 Dec): one column, top to bottom; nothing lands to the right of the calendar ──
for (const width of [1720, 2400]) {
  const { ctx, page, errs } = await setup({ width, height: 1100 }, false);
  await page.goto(`${BASE}/#/settings/whatsnew?since=0000abc`); await page.waitForTimeout(2200);
  await page.locator('.wn-cell[data-day="2026-12-03"]').click(); await page.waitForTimeout(500);
  const r = await page.evaluate(() => ['.wn-cal', '.wn-day-view', '.wn-fresh', '.wn-switch'].map((q) => { const b = document.querySelector(`.settings-body ${q}`).getBoundingClientRect();
    return [Math.round(b.left), Math.round(b.top), Math.round(b.bottom), Math.round(b.width)]; }));
  ok(r.every((b, i) => i === 0 || b[1] >= r[i - 1][2]), `${width} wide: the calendar, the day, what is new, the switch: each under the one before (${r.map((b) => b[1]).join(' ')})`);
  if (width > 2000) ok(r[3][3] <= 560, `${width} wide: the switch no wider than a column of settings (${r[3][3]})`);
  ok(r.every((b) => Math.abs(b[0] - r[0][0]) <= 14 && b[3] <= 1140), `${width} wide: from the same left edge (${r.map((b) => `${b[0]}+${b[3]}`).join(' ')})`);
  await page.screenshot({ path: `${OUT}/wide/whats-new-after-update-${width}.png` });
  // the page by itself: the calendar is as wide as the settings under it (After updates, Tips), not narrower (15 Dec)
  await page.evaluate(() => { location.hash = '#/settings/whatsnew'; }); await page.waitForTimeout(1800);
  const e = await page.evaluate(() => { const b = (q) => document.querySelector(`.settings-body ${q}`).getBoundingClientRect();
    const g = [...document.querySelectorAll('.settings-body .st-blocks > .st-group')].map((x) => x.getBoundingClientRect());
    return [Math.round(b('.wn-cal').left), Math.round(b('.wn-cal').right), Math.round(Math.min(...g.map((x) => x.left))), Math.round(Math.max(...g.map((x) => x.right)))]; });
  ok(Math.abs(e[0] - e[2]) <= 2 && e[3] <= e[1] + 2, `${width} wide: the switch under the calendar starts at its left edge and is no wider (${e})`);
  await page.screenshot({ path: `${OUT}/wide/whats-new-page-${width}.png` });
  ok(errs.length === 0, `${width} wide: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// ── Details, for whoever manages Logos (4 Dec) ──
// The server sends `details` to the admin only (tests/unit/test_whats_new.py); here: the admin's page shows a closed
// Details under each line that has one (one for a day's notes, under its last line), in "New since your last update"
// and in the day picked on the calendar, opening the commits as written with links; someone else's page (no details sent) shows none.
const GH = (c) => `https://github.com/Example/Logos/commit/${c.repeat(40)}`;
const det = (c, title, covers = 1) => ({ covers, commits: [{ sha: c.repeat(7), title, url: GH(c) }] });
const FRESH_D = [{ ...FRESH[0], details: [null, { covers: 2, commits: [det('a', 'F52 feat(lights): colour button (#41)').commits[0],
  det('b', 'E3 step 1: drafts via IMAP APPEND').commits[0]] }] }];
const EARLIER_D = [{ ...EARLIER[0], details: [det('c', 'feat(cal): created_by on events')] }];
for (const [tag, viewport, phone] of [['phone', { width: 412, height: 915 }, true], ['desktop', { width: 1366, height: 860 }, false]]) {
  for (const role of ['admin', 'user']) {
    const ctx = await browser.newContext({ viewport, ...(phone ? { isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : {}) });
    const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
      me.role = role; me.version = { commit: 'def5678', date: 1795392000 }; await r.fulfill({ json: me }); });
    await page.route('**/api/v2/whats-new?*', (r) => r.fulfill({ json: { show: false, groups: [], more: 0, commit: 'def5678', enabled: true, first: false } }));
    await page.route('**/api/v2/whats-new/history*', (r) => r.fulfill({ json: { ...CAL, fresh: role === 'admin' ? FRESH_D : FRESH, since_known: true, commit: 'def5678',
      groups: dayOf(r) === '2026-12-03' ? (role === 'admin' ? EARLIER_D : EARLIER) : [] } }));
    await page.route('**/api/v2/whats-new/s*', (r) => r.fulfill({ json: { ok: true } }));
    await page.goto(`${BASE}/#/settings/whatsnew?since=abc1234`); await page.waitForTimeout(2200);
    await page.locator('.wn-cell[data-day="2026-12-03"]').click(); await page.waitForTimeout(500);       // a day picked on the calendar
    const folds = page.locator('.wn-details');
    if (role === 'user') {
      ok(await page.locator('.wn-fresh').isVisible() && await folds.count() === 0 && await page.locator('.wn-commits').count() === 0,
        `${tag}: someone who does not manage Logos sees the plain lines, no Details`);
      ok(!/[0-9a-f]{7}/.test(await page.locator('.settings-body').innerText()), `${tag}: and no commit ids`);
      await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}whats-new-details-member-${tag}.png` });
    } else {
      ok(await folds.count() === 2, `${tag}: the admin sees Details: one for the day's notes, one for the line of the day picked (${await folds.count()})`);
      const inFresh = page.locator('.wn-fresh .wn-details'), inEarlier = page.locator('.wn-page .wn-details');
      ok(await inFresh.count() === 1 && await inEarlier.count() === 1, `${tag}: in "New since your last update" and under the calendar`);
      ok((await inFresh.getAttribute('aria-label')).includes('2 lines above'), `${tag}: the notes' Details says it covers the lines above`);
      ok(await inFresh.getAttribute('aria-expanded') === 'false' && !(await page.locator('.wn-fresh .wn-commits').isVisible()), `${tag}: closed at first`);
      ok((await page.locator('.wn-fresh li').first().innerText()).trim().indexOf('Details') === -1, `${tag}: the first notes line has no fold of its own`);
      await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}whats-new-details-closed-${tag}.png` });
      if (phone) await inFresh.tap(); else await inFresh.click();
      await page.waitForTimeout(250);
      const list = page.locator('.wn-fresh .wn-commits');
      ok(await inFresh.getAttribute('aria-expanded') === 'true' && await list.isVisible(), `${tag}: Details opens`);
      const text = await list.innerText();
      ok(text.includes('aaaaaaa') && text.includes('F52 feat(lights): colour button (#41)') && text.includes('bbbbbbb') && text.includes('E3 step 1'),
        `${tag}: the commit titles as written, with short ids`);
      const hrefs = await list.locator('a').evaluateAll((as) => as.map((a) => [a.href, a.target, a.rel]));
      ok(hrefs.length === 2 && hrefs[0][0] === GH('a') && hrefs[1][0] === GH('b') && hrefs.every((x) => x[1] === '_blank' && x[2].includes('noopener')),
        `${tag}: each id links to its commit (${hrefs.map((x) => x[0].slice(-12)).join(', ')})`);
      const lb = await list.boundingBox();
      ok(lb && lb.x + lb.width <= viewport.width + 1, `${tag}: fits the width (${lb && Math.round(lb.x + lb.width)})`);
      ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${tag}: no sideways scrolling`);
      await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}whats-new-details-open-${tag}.png` });
      // the keyboard: Enter on the Earlier one opens it, again closes it
      await inEarlier.focus(); await page.keyboard.press('Enter'); await page.waitForTimeout(150);
      ok(await inEarlier.getAttribute('aria-expanded') === 'true' && await page.locator('.wn-page .wn-commits').isVisible()
        && (await page.locator('.wn-page .wn-commits').innerText()).includes('feat(cal): created_by on events'), `${tag}: the keyboard opens Details under the calendar`);
      await page.keyboard.press('Space'); await page.waitForTimeout(150);
      ok(await inEarlier.getAttribute('aria-expanded') === 'false' && !(await page.locator('.wn-page .wn-commits').isVisible()), `${tag}: and closes it`);
    }
    ok(errs.length === 0, `${tag} (${role}): no page errors ${errs.join('|')}`);
    await ctx.close();
  }
}
await browser.close();
