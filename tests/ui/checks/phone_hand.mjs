// Settings › Layout › Phone hand (5 Dec): Right (the default) or Left. With Left, a phone's thumb controls are on the left:
// a list's handle, New list, the Calendar's round Add and Home's edit buttons over a picked widget. Right changes nothing;
// a computer keeps them where they are. One class on <html> ("handles-left"), set from the login's "hand" pref.
// Screenshots of each screen in both hands: $OUT/hand-<screen>-<right|left>.png. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

async function open(hand, viewport = { width: 412, height: 915 }, mobile = true) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const put = {};
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    me.prefs = { ...(me.prefs || {}), ...(hand ? { hand } : {}), ...put };
    await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/prefs', (r) => { if (r.request().method() === 'PUT') { Object.assign(put, r.request().postDataJSON()); return r.fulfill({ json: { prefs: put } }); } return r.continue(); });
  return { page, errs, put, ctx };
}
const box = (page, sel) => page.locator(sel).first().evaluate((e) => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right, w: innerWidth }; });
const onLeft = (b) => b.l < b.w / 2 && b.r < b.w / 2;
const onRight = (b) => b.l > b.w / 2;

await (await browser.newPage()).request.get(`${BASE}/api/v2/lists?reset=1`);
const seen = {};
for (const hand of [null, 'left']) {
  const tag = hand || 'right';
  const { page, errs, ctx } = await open(hand);
  // Lists: each card's handle, and New list
  await page.goto(`${BASE}/#/lists`); await page.waitForSelector('.list-card .list-handle'); await page.waitForTimeout(400);
  ok(await page.evaluate(() => document.documentElement.classList.contains('handles-left')) === (hand === 'left'),
    `${tag}: <html> ${hand === 'left' ? 'has' : 'has no'} handles-left`);
  const handle = await box(page, '.list-card .list-handle'), newBtn = await box(page, '.lists-new');
  const name = await box(page, '.list-card .list-toggle');
  seen[tag] = { handle, newBtn };
  if (hand === 'left') {
    ok(onLeft(handle) && handle.r <= name.l + 1, `left: a list's handle is at the card's left, before its name (${Math.round(handle.l)})`);
    ok(onLeft(newBtn), `left: New list is on the left (${Math.round(newBtn.l)})`);
  } else {
    ok(onRight(handle), `right: a list's handle is at the card's right (${Math.round(handle.l)})`);
    ok(onRight(newBtn), `right: New list is on the right (${Math.round(newBtn.l)})`);
  }
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${tag}: Lists: nothing spills sideways`);
  await page.screenshot({ path: `${OUT}/hand-lists-${tag}.png` });

  // Calendar: the round Add over the bottom, one button's width in from the corner (6 Dec)
  await page.goto(`${BASE}/#/calendar`); await page.waitForSelector('.cal-add'); await page.waitForTimeout(600);
  const add = await box(page, '.cal-add');
  ok(hand === 'left' ? onLeft(add) && Math.abs(add.l - 72) <= 2 : onRight(add) && Math.abs(add.w - add.r - 72) <= 2, `${tag}: Calendar's round Add is at the bottom ${tag} (${Math.round(add.l)}–${Math.round(add.r)})`);
  await page.screenshot({ path: `${OUT}/hand-calendar-${tag}.png` });

  // Home, in Edit: a picked widget's buttons
  await page.goto(`${BASE}/#/home?edit=1`); await page.waitForSelector('.home-widgets.editing'); await page.waitForTimeout(600);
  const w = page.locator('.home-widget[data-widget="weather"]');
  await w.tap({ position: { x: 60, y: 60 } }); await page.waitForTimeout(300);
  const pill = await box(page, '.home-widget[data-widget="weather"] > .widget-pill');
  const wb = await w.evaluate((e) => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right }; });
  ok(hand === 'left' ? Math.abs(pill.l - wb.l) <= 8 : Math.abs(wb.r - pill.r) <= 8,
    `${tag}: Home's edit buttons sit at the widget's ${tag} (${Math.round(pill.l)}–${Math.round(pill.r)} of ${Math.round(wb.l)}–${Math.round(wb.r)})`);
  const tagBox = await box(page, '.home-widget[data-widget="weather"] > .widget-tag');
  ok(tagBox.r <= pill.l || tagBox.l >= pill.r, `${tag}: the widget's name is not under its edit buttons (${Math.round(tagBox.l)}–${Math.round(tagBox.r)})`);
  await page.screenshot({ path: `${OUT}/hand-home-edit-${tag}.png` });
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
ok(Math.abs(seen.right.handle.l - seen.left.handle.l) > 200, `the handle moved across the card (${Math.round(seen.right.handle.l)} → ${Math.round(seen.left.handle.l)})`);

// Settings › Layout: the row, and picking Left moves the controls at once and saves it with the login
{
  const { page, errs, put, ctx } = await open(null);
  await page.goto(`${BASE}/#/settings/layout`); await page.waitForTimeout(1200);
  const row = page.locator('.st-row', { hasText: 'Phone hand' });
  ok(await row.count() === 1, 'Settings › Layout has a Phone hand row');
  await page.screenshot({ path: `${OUT}/hand-settings.png`, fullPage: true });
  ok(await row.locator('.st-pick').getAttribute('data-value') === 'right', 'Right until chosen');
  await row.locator('.st-pick').tap(); await page.waitForSelector('.st-options');
  await page.screenshot({ path: `${OUT}/hand-settings-sheet.png` });
  await page.locator('.st-options .st-option', { hasText: 'Left' }).tap(); await page.waitForTimeout(500);
  ok(put.hand === 'left', `picking Left saves it with the login (${JSON.stringify(put)})`);
  ok(await page.evaluate(() => document.documentElement.classList.contains('handles-left') && localStorage.getItem('logos-hand') === 'left'),
    'picking Left puts the controls on the left at once, and this phone remembers it for the next opening');
  await page.screenshot({ path: `${OUT}/hand-settings-left.png`, fullPage: true });
  ok(errs.length === 0, `settings: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// A computer: Left changes nothing there
{
  const { page, errs, ctx } = await open('left', { width: 1440, height: 900 }, false);
  await page.goto(`${BASE}/#/lists`); await page.waitForSelector('.list-card .list-handle'); await page.waitForTimeout(400);
  const hb = await box(page, '.list-card .list-handle'), cb = await page.locator('.list-card').first().evaluate((e) => e.getBoundingClientRect().right);
  ok(cb - hb.r < 20, `desktop: a list's handle stays at the card's right with Left (${Math.round(hb.r)} of ${Math.round(cb)})`);
  ok(errs.length === 0, `desktop: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
