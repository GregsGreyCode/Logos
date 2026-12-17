// Separate (its own) is the default (2 Dec: "make sure both are unique as default"): a phone keeps what it first shows, the
// desktop's then. The switch is in Home's Edit on a phone only (on a desktop it changed nothing you could see).
// Home's phone layout (28 Nov; 5 Dec words): "Same as computer" (the desktop's widgets, sizes and order) or "Separate" (a list of its
// own: which widgets, their order, Compact or Full each). Switched in Home's Edit, on a phone and on a desktop, and in
// Settings › Layout: one pref. The first switch to Separate copies what the phone showed; switching back keeps the list, so
// switching again restores it; editing one never touches the other.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// One login's prefs, kept here: what the page saves comes back with /api/v2/me, as on the server.
const store = {};
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
await ctx.route('**/api/v2/me/prefs', async (route) => { Object.assign(store, JSON.parse(route.request().postData() || '{}')); await route.fulfill({ json: { ok: true } }); });
await ctx.route('**/api/v2/me', async (route) => { const res = await route.fetch(); const d = await res.json(); d.prefs = { ...d.prefs, ...JSON.parse(JSON.stringify(store)) }; await route.fulfill({ json: d }); });
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const shown = () => page.$$eval('.home-widgets > .home-widget:not(.off)', (els) => els.filter((e) => getComputedStyle(e).display !== 'none')
  .map((e) => ({ id: e.dataset.widget, size: e.classList.contains('size-compact') ? 'compact' : 'full' })));
const ids = (l) => l.map((i) => i.id);
const pressed = () => page.$eval('.home-phone-mode', (g) => (g.hidden ? null : g.querySelector('button[aria-pressed="true"]')?.dataset.mode));
const edit = async () => { await page.locator('.home-edit-link:visible, .home-edit-foot:visible').click(); await page.waitForTimeout(500); };
const done = async () => { await page.locator('.home-edit-link:visible, .home-edit-foot:visible').click(); await page.waitForTimeout(300); };
const wid = (id) => page.locator(`.home-widget[data-widget="${id}"]`);
// On a phone a widget's controls show once it is picked (2 Dec: Edit is a true preview): as a tap on it, or the focus on its tag
const show = async (pg, id) => { const t = pg.locator(`.home-widget[data-widget="${id}"] > .widget-tag`); if (await t.count()) { await t.focus(); await pg.waitForTimeout(100); } };

// ── a phone, its own by default: what it first shows is the desktop's, kept as the phone's ──
await page.goto(`${BASE}#/home`); await page.waitForTimeout(2500);
const cloned = await shown();
ok(cloned.length >= 4 && !('phone_layout' in store), `phone: the desktop's widgets at first (${ids(cloned).join(' ')})`);
ok(same(store.widget_phone, cloned), `and kept as the phone's own list (${JSON.stringify(store.widget_phone)})`);
ok(await page.locator('.home-phone-mode').isHidden(), 'phone: no switch until Edit');
await edit();
ok(await pressed() === 'own', 'phone Edit: Separate on');
ok((await page.locator('.home-phone-mode').innerText()).replace(/\s+/g, ' ').trim() === 'Phone layout: Same as computer Separate',
  `phone Edit: the bar reads "Phone layout: Same as computer | Separate" (${await page.locator('.home-phone-mode').innerText()})`);
ok(await page.locator('.home-phone-mode').evaluate((g) => { const r = g.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; }), 'phone Edit: the switch fits the screen');
ok(await wid('lists').locator('.widget-step').count() === 2, 'phone Edit: each widget has Up and Down');

{ const now = await shown(), on = await pressed();
  ok(same(now, cloned) && on === 'own', `and the phone looks the same at first, Separate on (${JSON.stringify(now)} ${on})`); }
await page.screenshot({ path: `${out}/home-phone-own-edit.png` });

// ── editing the phone's own list: remove, Compact/Full, Up and Down, add ──
const desk0 = JSON.stringify({ widgets: store.widgets, widget_sizes: store.widget_sizes, widget_grid: store.widget_grid });
const first = cloned[0].id, gone = cloned[1].id;
await show(page, gone); await wid(gone).locator('.widget-remove').click(); await page.waitForTimeout(400);
await show(page, 'lists'); await wid('lists').locator('.widget-size button', { hasText: 'Full' }).click(); await page.waitForTimeout(400);
await wid('lists').locator('.widget-step[aria-label$=" up"]').click(); await page.waitForTimeout(400);
ok(await page.evaluate(() => document.activeElement?.matches('.home-widget[data-widget="lists"] .widget-step')), 'Up keeps the focus on the moved widget');
await show(page, first); await wid(first).locator('.widget-step[aria-label$=" down"]').click(); await page.waitForTimeout(400);
const addable = page.locator('.home-tray .home-add', { hasText: 'Month' });
const added = (await addable.textContent()).replace('+ ', '').trim();
await addable.click(); await page.waitForTimeout(600);
const mine = await shown();
ok(!ids(mine).includes(gone) && mine.find((i) => i.id === 'lists').size === 'full' && ids(mine)[1] === first, `the phone's list: one taken off, Lists Full, moved up and down (${ids(mine).join(' ')})`);
ok(mine.length === cloned.length, `and one added from the Add list (${added})`);
ok(same(store.widget_phone, mine), 'all of it kept in the phone\'s own list');
ok(JSON.stringify({ widgets: store.widgets, widget_sizes: store.widget_sizes, widget_grid: store.widget_grid }) === desk0, 'the desktop layout is untouched by the phone\'s edits');
await done();

// ── a reload keeps it ──
await page.reload(); await page.waitForTimeout(2500);
ok(same(await shown(), mine), 'a reload shows the phone\'s own list');

// ── back to Same as computer: the cloned view, the phone's list kept ──
await edit();
await page.locator('.home-phone-mode button[data-mode="same"]').click(); await page.waitForTimeout(500);
ok(store.phone_layout === 'same' && same(await shown(), cloned), 'Same as computer: the phone shows the desktop\'s view again');
ok(same(store.widget_phone, mine), 'and its own list is kept');
await page.locator('.home-phone-mode button[data-mode="own"]').click(); await page.waitForTimeout(500);
ok(store.phone_layout === 'own' && same(await shown(), mine) && same(store.widget_phone, mine), 'Separate again: the list comes back as it was (not copied again)');
await done();

// ── the desktop: its own grid, its own edits ──
await page.setViewportSize({ width: 1440, height: 900 }); await page.waitForTimeout(1000);
ok(same(ids(await shown()).sort(), ids(cloned).sort()), 'a window made desktop-wide shows the desktop\'s widgets');
await page.setViewportSize({ width: 412, height: 915 }); await page.waitForTimeout(1000);
ok(same(await shown(), mine), 'and phone-narrow again, the phone\'s own');
const desk = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await desk.route('**/api/v2/me/prefs', async (route) => { Object.assign(store, JSON.parse(route.request().postData() || '{}')); await route.fulfill({ json: { ok: true } }); });
await desk.route('**/api/v2/me', async (route) => { const res = await route.fetch(); const d = await res.json(); d.prefs = { ...d.prefs, ...JSON.parse(JSON.stringify(store)) }; await route.fulfill({ json: d }); });
const dp = await desk.newPage(); dp.on('pageerror', (e) => errs.push(e.message));
await dp.goto(`${BASE}#/home`); await dp.waitForTimeout(2500);
const deskShown = await dp.$$eval('.home-widgets > .home-widget:not(.off)', (els) => els.map((e) => e.dataset.widget));
ok(deskShown.includes(gone) && await dp.locator('.home-widgets.free').count() === 1, 'desktop: the grid, with the widget the phone took off');
await dp.locator('.home-edit-link:visible, .home-edit-foot:visible').click(); await dp.waitForTimeout(600);
ok(await dp.locator('.home-phone-mode').isHidden(), 'desktop Edit: no phone switch in the bar (Settings › Layout has it)');
ok(await dp.locator('.home-widget .widget-step').count() === 0, 'desktop Edit: no Up and Down (widgets are dragged on the grid)');
await dp.screenshot({ path: `${out}/home-desktop-edit-switch.png` });
const phone0 = JSON.stringify(store.widget_phone);
await dp.locator(`.home-widget[data-widget="${gone}"] .widget-size button`, { hasText: 'Compact' }).click(); await dp.waitForTimeout(400);
await dp.locator('.home-widget[data-widget="weather"] .widget-remove').click(); await dp.waitForTimeout(600);
ok(store.widget_sizes?.[gone] === 'compact' && Array.isArray(store.widgets) && !store.widgets.includes('weather'), 'desktop edits are kept in the desktop layout');
ok(JSON.stringify(store.widget_phone) === phone0, 'and never change the phone\'s own list');
await dp.locator('.home-edit-link:visible, .home-edit-foot:visible').click(); await dp.waitForTimeout(300);

// ── Settings › Layout: the same pref ──
await page.goto(`${BASE}#/settings/layout`); await page.waitForTimeout(1500);
ok(await page.locator('.st-pick[data-choice="phone_layout"]').getAttribute('data-value') === 'own', 'Settings › Layout shows Separate, as switched on Home');
await page.locator('.st-pick[data-choice="phone_layout"]').click(); await page.waitForTimeout(300);
await page.locator('.pick-panel .st-option', { hasText: 'Same as computer' }).click(); await page.waitForTimeout(500);
ok(store.phone_layout === 'same', 'Settings: Same as computer (from the row\'s sheet) saves the same pref');
await page.screenshot({ path: `${out}/settings-home-phone.png` });
await page.goto(`${BASE}#/home`); await page.reload(); await page.waitForTimeout(2500);     // a fresh load: the desktop's edits too
ok(!ids(await shown()).includes('weather') && ids(await shown()).includes(gone), 'and Home on the phone follows the desktop again');
await edit();
ok(await pressed() === 'same', 'with Same as computer on in its Edit bar');
// 5 Dec: the page is Layout (it holds no widgets, so the list shows no count beside it), and an old link still lands.
await page.goto(`${BASE}#/settings`); await page.waitForTimeout(1500);
{ const row = page.locator('.set-row[href="#/settings/layout"]');
  ok(await row.locator('.set-name').textContent() === 'Layout', 'the Settings list has Layout');
  ok(!((await row.locator('.set-value').textContent().catch(() => '')) || '').trim(), 'with nothing beside it (no widget count)');
  ok(!(await page.locator('.set-row .set-name', { hasText: /^Home$/ }).count()), 'and no Home row'); }
await page.goto(`${BASE}#/settings/home`); await page.waitForTimeout(1500);
ok(page.url().endsWith('#/settings/layout') && await page.locator('.st-pick[data-choice="phone_layout"]').isVisible(), 'an old #/settings/home link opens Layout');
// Arrange Home: on a phone, in "Your phone", under Phone layout (5 Dec: Phone hand comes after it); it opens Home in its Edit.
{ const rows = await page.$$eval('.st-group', (gs) => gs.map((g) => [g.querySelector('.st-h')?.textContent, [...g.querySelectorAll('.st-title')].map((t) => t.textContent)]));
  ok(JSON.stringify(rows) === JSON.stringify([['Start', ['Opens on']], ['Your phone', ['Phone layout', 'Arrange Home', 'Phone hand', 'The + button', 'A place on each page', 'Bottom bar']], ['Your computer', ['Sidebar']]]), `the phone's Layout page: ${JSON.stringify(rows)}`); }
await page.locator('.arrange-home a').click(); await page.waitForTimeout(2000);
ok(page.url().endsWith('#/home') && await page.locator('.home-widgets.editing').count() === 1, 'Arrange Home opens Home, arranging (and the link is plain #/home again)');
await page.locator('.home-edit-link:visible').click(); await page.waitForTimeout(300);
// A fresh login on the desktop: Settings › Layout shows Separate; Same as computer and back copies what the phone would show.
for (const k of Object.keys(store)) delete store[k];
await dp.goto(`${BASE}#/settings/layout`); await dp.reload(); await dp.waitForTimeout(1500);
ok(await dp.locator('select[name="phone_layout"]').inputValue() === 'own', 'a fresh login: Settings › Layout shows Separate (a dropdown on a desktop)');
await dp.locator('select[name="phone_layout"]').selectOption('same'); await dp.waitForTimeout(300);
await dp.locator('select[name="phone_layout"]').selectOption('own'); await dp.waitForTimeout(500);
ok(store.phone_layout === 'own' && same(store.widget_phone, cloned), 'switched in Settings (on a desktop), the phone\'s list starts as its cloned view');
// On a computer, Arrange Home is under "Your computer": Home's Edit there arranges the computer's Home.
{ const rows = await dp.$$eval('.settings-body .st-group', (gs) => gs.map((g) => [g.querySelector('.st-h')?.textContent, [...g.querySelectorAll('.st-title')].map((t) => t.textContent)]));
  ok(JSON.stringify(rows) === JSON.stringify([['Start', ['Opens on']], ['Your phone', ['Phone layout', 'Phone hand', 'The + button', 'A place on each page', 'Bottom bar']], ['Your computer', ['Arrange Home', 'Side menu', 'Sidebar']]]), `the computer's Layout page: ${JSON.stringify(rows)}`); }
// ── 1 Dec: a change made on a phone that shows the desktop's layout gives it its own; the desktop stays ──
{
  const st2 = { phone_layout: 'same' };
  const c2 = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  await c2.route('**/api/v2/me/prefs', async (route) => { Object.assign(st2, JSON.parse(route.request().postData() || '{}')); await route.fulfill({ json: { ok: true } }); });
  await c2.route('**/api/v2/me', async (route) => { const res = await route.fetch(); const d = await res.json(); d.prefs = { ...d.prefs, ...JSON.parse(JSON.stringify(st2)) }; await route.fulfill({ json: d }); });
  const p2 = await c2.newPage(); p2.on('pageerror', (e) => errs.push(e.message));
  await p2.goto(`${BASE}#/home`); await p2.waitForTimeout(2500);
  const before = await p2.$$eval('.home-widgets > .home-widget:not(.off)', (els) => els.map((e) => e.dataset.widget));
  const desk2 = JSON.stringify([st2.widgets, st2.widget_sizes]);      // as opened (Ask added to the list once, 2 Dec)
  await p2.locator('.home-edit-link:visible, .home-edit-foot:visible').click(); await p2.waitForTimeout(500);
  await show(p2, before[0]); await p2.locator(`.home-widget[data-widget="${before[0]}"] .widget-step`).nth(1).click(); await p2.waitForTimeout(600);
  const mineNow = (st2.widget_phone || []).map((i) => i.id);
  ok(st2.phone_layout === 'own' && mineNow[1] === before[0] && mineNow[0] === before[1],
    `moved on a phone showing the desktop's layout: the phone has its own, with the move (${mineNow.join(' ')})`);
  ok(JSON.stringify([st2.widgets, st2.widget_sizes]) === desk2 && !('widget_sizes' in st2), 'and the desktop layout is not touched');
  ok(/separate layout/.test(await p2.locator('.home-phone-note').innerText()) && await p2.$eval('.home-phone-mode', (g) => g.querySelector('button[aria-pressed="true"]')?.dataset.mode) === 'own',
    'the edit bar says so, Separate on');
  await c2.close();
}
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await browser.close();
