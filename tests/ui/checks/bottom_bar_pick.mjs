// Settings › Layout › Bottom bar and Sidebar (3 Dec: the row "doesn't look great until you tap and it opens the
// pop-up"). Each row shows the menu itself, small, in order; tapping it opens the editor (sheet on a phone, dialog on a
// desktop) with the same small menu on top, the screens in the menu to drag (or move with the arrow keys / ↑ ↓) and take
// out, the rest to put in, a note when the bar is full, Reset to default. The real menu follows at once; the choice is
// kept with the login (it is there after a reload). Home's Edit has "Navbar…": the bar's editor on a phone, the side
// menu's on a desktop. Screens taken out of the side menu are under More, and still open from there.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const out = process.argv[2];
const browser = await chromium.launch({ executablePath: process.env.CHROME });

// A login that keeps what is saved: PUT /me/prefs merges into what /me answers next time.
async function open(viewport, mobile) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const saved = {}; const puts = [];
  await page.route('**/api/v2/me/prefs', (r) => { const b = r.request().postDataJSON(); puts.push(b); Object.assign(saved, b); r.fulfill({ json: { ok: true } }); });
  await page.route('**/api/v2/me', async (r) => {
    const me = await (await r.fetch()).json(); me.prefs = { ...me.prefs, ...saved }; r.fulfill({ json: me });
  });
  return { ctx, page, errs, saved, puts };
}
const center = async (loc) => { const b = await loc.boundingBox(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; };
async function mouseDrag(page, from, to) {
  const a = await center(from), b = await center(to);
  await page.mouse.move(a.x, a.y); await page.mouse.down();
  await page.mouse.move(a.x, (a.y + b.y) / 2, { steps: 6 });
  await page.mouse.move(a.x, b.y - 8, { steps: 6 });
  await page.mouse.up(); await page.waitForTimeout(300);
}
// A finger (touch events, as on a phone)
async function touchDrag(page, from, to) {
  const cdp = await page.context().newCDPSession(page);
  const a = await center(from), b = await center(to);
  const at = (y) => [{ x: a.x, y, id: 1 }];
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: at(a.y) });
  for (let i = 1; i <= 10; i++) { await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: at(a.y + ((b.y - 8 - a.y) * i) / 10) }); await page.waitForTimeout(16); }
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  await page.waitForTimeout(300);
}

// ── Phone: the bottom bar ────────────────────────────────────────────────────
{
  const { ctx, page, errs, saved } = await open({ width: 412, height: 915 }, true);
  const realBar = () => page.$$eval('.tabbar a', (as) => as.map((a) => a.dataset.view).join());
  const rowBar = () => page.$$eval('.tab-bar-row .bar-prev .bar-prev-tab', (ts) => ts.map((t) => t.dataset.tab || 'me').join());
  const topBar = () => page.$$eval('.pick-panel .bar-prev .bar-prev-tab', (ts) => ts.map((t) => t.dataset.tab || 'me').join());
  const onBar = () => page.$$eval('.pick-panel .nav-edit-list.on .nav-edit-row', (rs) => rs.map((r) => r.dataset.id).join());
  await page.goto(`${base}/#/settings/layout`); await page.waitForTimeout(1800);
  ok(await rowBar() === 'home,chat,calendar,lists,me', `phone: the row shows the bar, icons in order, your initial last (${await rowBar()})`);
  ok(await page.locator('.tab-bar-row .bar-prev .avatar').textContent() === 'G', 'phone: your initial at the end of the small bar');
  const pr = await page.locator('.tab-bar-row .bar-prev').boundingBox(), tt = await page.locator('.tab-bar-row .st-title').boundingBox();
  ok(pr.y > tt.y + tt.height && pr.width > 300, `phone: the small bar is under the title, full width (${Math.round(pr.width)} px)`);
  ok(await page.locator('.tab-bar-row input[type="checkbox"]').count() === 0, 'phone: no checkboxes');
  await page.locator('.tab-bar-row').screenshot({ path: `${out}/bottom-bar-row-phone.png` });

  await page.locator('.tab-bar-pick').click(); await page.waitForTimeout(400);
  ok(await page.locator('.pick-panel').isVisible() && await page.locator('.pick-panel input[type="checkbox"]').count() === 0, 'phone: the editor opens, no checkboxes');
  ok(await topBar() === 'home,chat,calendar,lists,me', 'phone: the same small bar at the top of the editor');
  ok(await onBar() === 'home,chat,calendar,lists' && await page.locator('.nav-edit-row.locked[data-id="home"]').count() === 1, 'phone: On the bar: Home locked first, then the chosen');
  ok(await page.locator('.pick-panel .nav-edit-list.rest .nav-edit-row').count() === 9, 'phone: the other nine under More screens (Skills too, with agents)');
  await page.screenshot({ path: `${out}/bottom-bar-editor-phone.png` });

  // Drag Lists above Agents with a finger: the sheet stays open, everything follows
  await touchDrag(page, page.locator('.nav-edit-row[data-id="lists"] .nav-edit-grip'), page.locator('.nav-edit-row[data-id="chat"]'));
  ok(await page.locator('.pick-panel').isVisible(), 'phone: dragging a row does not close the sheet');
  ok(await onBar() === 'home,lists,chat,calendar', `phone: a finger drag reorders (${await onBar()})`);
  ok(await topBar() === 'home,lists,chat,calendar,me' && await realBar() === 'home,lists,chat,calendar', `phone: the small bar and the real bar follow (${await realBar()})`);
  ok(JSON.stringify(saved.phone_tabs) === '["home","lists","chat","calendar"]', 'phone: kept with the login');
  ok(/Saved/.test(await page.locator('.nav-edit-note').textContent()), 'phone: "Saved" said');
  // The keyboard: the handle and an arrow key; the small ↓
  await page.locator('.nav-edit-row[data-id="calendar"] .nav-edit-grip').focus();
  await page.keyboard.press('ArrowUp'); await page.waitForTimeout(250);
  ok(await onBar() === 'home,lists,calendar,chat' && await realBar() === 'home,lists,calendar,chat', `phone: ArrowUp on a handle moves it (${await onBar()})`);
  ok(await page.evaluate(() => document.activeElement.closest('.nav-edit-row')?.dataset.id) === 'calendar', 'phone: the handle keeps the focus');
  await page.getByRole('button', { name: 'Move Lists down' }).click(); await page.waitForTimeout(250);
  ok(await onBar() === 'home,calendar,lists,chat', `phone: the small ↓ moves it (${await onBar()})`);
  // Take out, put in, full
  await page.getByRole('button', { name: 'Take Agents out' }).click(); await page.waitForTimeout(250);
  ok(await realBar() === 'home,calendar,lists' && await page.locator('.nav-edit-list.rest [data-id="chat"]').count() === 1, 'phone: − takes Agents off the bar, into More screens');
  await page.getByRole('button', { name: 'Put Brain in' }).click(); await page.waitForTimeout(200);
  await page.getByRole('button', { name: 'Put Settings in' }).click(); await page.waitForTimeout(250);
  ok(await realBar() === 'home,calendar,lists,brain,settings', `phone: + puts them on, at the end (${await realBar()})`);
  ok((await page.locator('.nav-edit-full').textContent()) === 'Full: 4 + Home. Remove one first.', 'phone: the full-bar note');
  ok(await page.getByRole('button', { name: 'Put Routines in' }).isDisabled(), 'phone: with the bar full, + is off');
  await page.screenshot({ path: `${out}/bottom-bar-editor-full-phone.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(await rowBar() === 'home,calendar,lists,brain,settings,me', `phone: the row follows (${await rowBar()})`);
  // After a reload
  await page.reload(); await page.waitForTimeout(1800);
  ok(await realBar() === 'home,calendar,lists,brain,settings' && await rowBar() === 'home,calendar,lists,brain,settings,me', 'phone: kept after a reload');
  // Reset
  await page.locator('.tab-bar-row .st-title').click(); await page.waitForTimeout(400);
  await page.getByRole('button', { name: 'Reset to default' }).click(); await page.waitForTimeout(250);
  ok(await realBar() === 'home,chat,calendar,lists' && await page.getByRole('button', { name: 'Reset to default' }).isDisabled(), 'phone: Reset to default (the title opens it too)');
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  // Home's Edit: Navbar… opens the bottom bar's editor
  await page.goto(`${base}/#/home`); await page.waitForTimeout(1500);
  await page.locator('.home-edit-foot').click(); await page.waitForTimeout(400);
  ok(await page.locator('.home-nav-link').isVisible(), 'phone: Navbar… while arranging Home');
  await page.screenshot({ path: `${out}/navbar-link-phone.png` });
  await page.locator('.home-nav-link').click(); await page.waitForTimeout(500);
  ok(await page.locator('.pick-panel h2').textContent() === 'Bottom bar', 'phone: Navbar… opens the bottom bar');
  ok(errs.length === 0, `phone: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// ── Desktop: the bottom bar's row, and the side menu ───────────────────────
{
  const { ctx, page, errs, saved } = await open({ width: 1440, height: 900 }, false);
  const side = () => page.$$eval('.nav-links > a[data-view]:not(.admin-only)', (as) => as.map((a) => a.dataset.view).join());
  const under = () => page.$$eval('.nav-more-list a', (as) => as.map((a) => a.dataset.view).join());
  const rowSide = () => page.$$eval('.side-nav-row .side-prev .side-prev-item', (ts) => ts.map((t) => t.dataset.tab).join());
  const inSide = () => page.$$eval('.pick-panel .nav-edit-list.on .nav-edit-row', (rs) => rs.map((r) => r.dataset.id).join());
  await page.goto(`${base}/#/settings/layout`); await page.waitForTimeout(1800);
  const bar = await page.locator('.tab-bar-row .bar-prev').boundingBox(), title = await page.locator('.tab-bar-row .st-title').boundingBox();
  ok(bar.x > title.x + 200 && Math.abs(bar.y - title.y) < 40, 'desktop: the small bar sits on the right of the row');
  ok(await page.$$eval('.tab-bar-row .bar-prev .bar-prev-tab', (ts) => ts.map((t) => t.dataset.tab || 'me').join()) === 'home,chat,calendar,lists,me', 'desktop: the bar row in order');
  ok(await rowSide() === 'home,chat,noticeboard,email,calendar,lists,brain,agents,skills,settings', `desktop: the Sidebar row shows the side menu (${await rowSide()})`);
  ok(await side() === 'home,chat,noticeboard,email,calendar,lists,brain,agents,skills,advisor,settings' && await page.locator('.nav-more').isHidden(), 'desktop: the menu as it was (with Skills since 5 Dec), no More');
  await page.screenshot({ path: `${out}/side-nav-row-desktop.png` });
  await page.locator('.tab-bar-pick').click(); await page.waitForTimeout(400);
  ok(await page.locator('.pick-panel h2').textContent() === 'Bottom bar' && await page.locator('.pick-panel .bar-prev').isVisible(), 'desktop: the bottom bar editor opens as a dialog');
  await page.screenshot({ path: `${out}/tab-bar-editor-desktop-after.png` });
  ok(await page.evaluate(() => { const b = document.querySelector('.pick-panel .pick-body'); return b.scrollHeight <= b.clientHeight + 1; }), 'desktop: the bottom bar editor does not scroll');
  await mouseDrag(page, page.locator('.nav-edit-row[data-id="calendar"] .nav-edit-grip'), page.locator('.nav-edit-row[data-id="chat"]'));
  ok(JSON.stringify(saved.phone_tabs) === '["home","calendar","chat","lists"]', `desktop: a mouse drag reorders the bar (${JSON.stringify(saved.phone_tabs)})`);
  await page.getByRole('button', { name: 'Reset to default' }).click(); await page.waitForTimeout(200);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);

  await page.locator('.side-nav-pick').click(); await page.waitForTimeout(400);
  ok(await page.locator('.pick-panel h2').textContent() === 'Sidebar', 'desktop: the Sidebar editor opens');
  ok(await inSide() === 'home,chat,noticeboard,email,calendar,lists,brain,agents,skills,settings', 'desktop: Home first, Settings last, locked');
  ok(await page.locator('.nav-edit-row.locked').count() === 2, 'desktop: two locked rows');
  await page.screenshot({ path: `${out}/side-nav-editor-desktop-after.png` });
  {
    // 12 Dec: the editor is two columns on a desktop (the menu left, the list right) and needs no scrolling.
    const g = await page.evaluate(() => {
      const r = (s) => { const b = document.querySelector(s).getBoundingClientRect(); return { x: b.x, r: b.right, y: b.y, b: b.bottom, w: b.width }; };
      const body = document.querySelector('.pick-panel .pick-body');
      return { sh: body.scrollHeight, ch: body.clientHeight, prev: r('.pick-panel .side-prev'), list: r('.pick-panel .nav-edit-list.on'), panel: r('.pick-panel') };
    });
    ok(g.sh <= g.ch + 1, `desktop: the Sidebar editor does not scroll (${g.sh} <= ${g.ch})`);
    ok(g.prev.r <= g.list.x && g.panel.w < 900, `desktop: the menu is left of the list, the dialog ${Math.round(g.panel.w)}px wide`);
  }
  await mouseDrag(page, page.locator('.nav-edit-row[data-id="lists"] .nav-edit-grip'), page.locator('.nav-edit-row[data-id="chat"]'));
  ok(await side() === 'home,lists,chat,noticeboard,email,calendar,brain,agents,skills,advisor,settings', `desktop: a drag reorders the real side menu (${await side()})`);
  await page.getByRole('button', { name: 'Take Brain out' }).click(); await page.waitForTimeout(200);
  await page.getByRole('button', { name: 'Take Routines out' }).click(); await page.waitForTimeout(250);
  ok(await side() === 'home,lists,chat,noticeboard,email,calendar,skills,advisor,settings', `desktop: taken out of the menu (${await side()})`);
  ok(await page.$$eval('.pick-panel .side-prev .side-prev-item', (ts) => ts.map((t) => t.dataset.tab).join()).then((s) => s.includes('more')), 'desktop: the small menu shows More');
  ok(JSON.stringify(saved.side_nav) === '["lists","chat","noticeboard","email","calendar","skills"]', `desktop: kept with the login (${JSON.stringify(saved.side_nav)})`);
  await page.screenshot({ path: `${out}/side-nav-editor-changed-desktop.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(await page.locator('.nav-more').isVisible() && await under() === 'brain,agents' && await page.locator('.nav-more-list').isHidden(), `desktop: Brain and Routines under More, closed (${await under()})`);
  await page.locator('.nav-more-btn').click(); await page.waitForTimeout(200);
  ok(await page.locator('.nav-more-list a[data-view="brain"]').isVisible(), 'desktop: More opens in place');
  await page.screenshot({ path: `${out}/side-nav-more-desktop.png` });
  await page.locator('.nav-more-list a[data-view="brain"]').click(); await page.waitForTimeout(800);
  ok((await page.evaluate(() => location.hash)).startsWith('#/brain') && await page.locator('.nav-more-list a[data-view="brain"]').getAttribute('aria-current') === 'page', 'desktop: Brain opens from More, lit up');
  await page.reload(); await page.waitForTimeout(1800);
  ok(await side() === 'home,lists,chat,noticeboard,email,calendar,skills,advisor,settings' && await page.locator('.nav-more-list').isVisible(), 'desktop: kept after a reload; on Brain, More is open');
  // Home's Edit: Navbar… opens the side menu's editor
  await page.goto(`${base}/#/home`); await page.waitForTimeout(1500);
  ok(await page.locator('.home-nav-link').isHidden(), 'desktop: no Navbar… until Edit');
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(400);
  await page.screenshot({ path: `${out}/navbar-link-desktop.png` });
  await page.locator('.home-nav-link').click(); await page.waitForTimeout(500);
  ok(await page.locator('.pick-panel h2').textContent() === 'Sidebar', 'desktop: Navbar… opens the Sidebar');
  await page.getByRole('button', { name: 'Reset to default' }).click(); await page.waitForTimeout(250);
  ok(await side() === 'home,chat,noticeboard,email,calendar,lists,brain,agents,skills,advisor,settings' && await page.locator('.nav-more').isHidden(), 'desktop: Reset brings the menu back, no More');
  ok(errs.length === 0, `desktop: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
