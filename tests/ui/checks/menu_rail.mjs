// The computer's side menu is a rail of icons that opens over the page (Settings › Layout › Side menu: Icons, or Open).
// Closed: about 64 px, the logo and an icon each, names visually hidden but still the links' names, unread counts on the icons.
// Opens after a short rest of the pointer, or with keyboard focus, over the page (the page's box does not move); Escape and leaving
// close it; a tap opens it on a touch screen. "Open" keeps the full menu and is kept across a reload. The phone is unchanged.
// Pictures: $OUT/menu-rail-{closed,open}-{default,glass}.png at 1440.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function boot(ctx, hash = '#/home') {
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  page.errs = errs;
  await page.goto(`${BASE}/${hash}`); await page.waitForTimeout(1800);
  return page;
}
// Something waiting on Notifications (a count) and on Lists (a dot), as the noticeboard draws them.
const unread = (page) => page.evaluate(() => {
  const b = document.querySelector('.nav-links .nb-badge'); b.textContent = '12'; b.hidden = false;
  const lists = document.querySelector('.nav-links a[data-view="lists"]');
  if (!lists.querySelector('.nav-dot')) { const d = document.createElement('span'); d.className = 'nav-dot'; lists.append(d); }
});
const navBox = (page) => page.locator('nav.nav').boundingBox();
const mainBox = (page) => page.locator('#view').boundingBox();
const isOpen = (page) => page.evaluate(() => document.querySelector('nav.nav').classList.contains('open'));

// ── A computer, 1440 wide, saved with the login (the fake server keeps nothing: the answer to /me is made to carry the pref).
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
let kept = null;
await ctx.route('**/api/v2/me/prefs', async (r) => {
  if (r.request().method() === 'PUT') { kept = { ...(kept || {}), ...r.request().postDataJSON() }; return r.fulfill({ json: { ok: true } }); }
  return r.fallback();
});
await ctx.route('**/api/v2/me', async (r) => {
  const res = await r.fetch(); const body = await res.json();
  if (kept) body.prefs = { ...body.prefs, ...kept };
  return r.fulfill({ response: res, json: body });
});
const page = await boot(ctx);
await unread(page);
await page.mouse.move(900, 400);
let nav = await navBox(page);
ok(nav.width >= 56 && nav.width <= 72, `closed: the menu is a rail about 64 px wide (${nav.width})`);
const closed = await page.evaluate(() => {
  const nav = document.querySelector('nav.nav'); const nr = nav.getBoundingClientRect();
  const links = [...nav.querySelectorAll('.nav-links a')].filter((a) => a.offsetParent !== null || getComputedStyle(a).position === 'absolute');
  const vis = links.filter((a) => !a.hidden && getComputedStyle(a).display !== 'none');
  const wordsShown = vis.map((a) => a.querySelector('.nav-label')).filter((l) => { const b = l.getBoundingClientRect(); return b.width > 2 && b.height > 2 && getComputedStyle(l).opacity !== '0'; });
  const cut = vis.filter((a) => { const b = a.getBoundingClientRect(); return b.left < nr.left - 0.5 || b.right > nr.right + 0.5 || (nav.classList.contains('open') && a.scrollWidth > a.clientWidth + 1); });   // closed, a name is cut off by its rail on purpose (and faded)
  const names = vis.map((a) => a.textContent.replace(/\s+/g, ' ').trim());
  const tips = vis.map((a) => a.title);
  const icons = vis.map((a) => !!a.querySelector('svg'));
  const badge = nav.querySelector('.nb-badge'); const bb = badge.getBoundingClientRect(); const bl = badge.closest('a').getBoundingClientRect();
  const dot = nav.querySelector('a[data-view="lists"] .nav-dot'); const db = dot.getBoundingClientRect();
  const cur = nav.querySelector('a[aria-current="page"]');
  const tags = [...nav.querySelectorAll('.beta-tag')].map((t) => { const b = t.getBoundingClientRect(); return b.width > 2 && b.height > 2 && getComputedStyle(t).opacity !== '0' && getComputedStyle(t).display !== 'none'; });
  const grp = [...nav.querySelectorAll('.nav-group:not([hidden]) .nav-group-name')].map((t) => { const b = t.getBoundingClientRect(); return b.height > 2; });
  const hs = nav.querySelectorAll('.nav-links a'); 
  return { n: vis.length, wordsShown: wordsShown.length, cut: cut.map((a) => a.textContent.trim()), names, tips, icons,
    badge: { text: badge.textContent, w: bb.width, h: bb.height, inside: bb.left >= nr.left && bb.right <= nr.right + 0.5 && bb.top >= bl.top - 4 && bb.width > 4,
      // whole: nothing from the count up to the rail clips it (its item's rounded corner cut the count's own corner off)
      clippedBy: (() => { for (let e = badge.parentElement; e && e !== nav; e = e.parentElement) { const cs = getComputedStyle(e); if (cs.overflow !== 'visible' && !(cs.overflow === 'clip' && parseFloat(cs.overflowClipMargin) >= 8)) return e.tagName; } return ''; })() },
    dot: { inside: db.left >= nr.left && db.right <= nr.right + 0.5 && db.width > 4 },
    cur: cur && cur.getAttribute('data-view'), curBg: cur && getComputedStyle(cur).backgroundColor, tags, grp, ovx: nav.scrollWidth > nav.clientWidth + 1, over: [...nav.querySelectorAll('*')].filter((e) => (e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > nr.right - 1.5) && !e.closest('.nav-links a')).slice(0, 6).map((e) => `${e.tagName}.${e.className}:${Math.round(e.getBoundingClientRect().right)}`).join(' '), sw: nav.scrollWidth };
});
ok(closed.n >= 8 && closed.icons.every(Boolean), `closed: every item (${closed.n}) shows an icon`);
ok(closed.wordsShown === 0, 'closed: no name is visible');
ok(closed.names.every((t) => t.length > 1) && closed.names.includes('Home') && closed.names.some((t) => t.startsWith('Notifications')), `closed: the links keep their names for assistive tech (${closed.names.join(' | ')})`);
ok(closed.tips.every((t, i) => t && closed.names[i].startsWith(t)), `closed: each icon has its name as a tooltip (${closed.tips.join(', ')})`);
ok(closed.cut.length === 0 && !closed.ovx, `closed: nothing cut off or half visible (${closed.cut}; ${closed.sw}px; ${closed.over})`);
ok(closed.badge.inside && closed.badge.text === '12', `closed: the count shows on the icon (${JSON.stringify(closed.badge)})`);
ok(closed.badge.clippedBy === '', `closed: the count is whole, not cut by its item's corner (${closed.badge.clippedBy || 'nothing clips it'})`);
ok(closed.dot.inside, 'closed: a dot shows on the icon');
ok(closed.cur === 'home' && closed.curBg !== 'rgba(0, 0, 0, 0)', `closed: the current page is still marked (${closed.cur}, ${closed.curBg})`);
ok(closed.tags.every((v) => !v) && closed.grp.every((v) => !v), 'closed: Beta tags and the Manage heading are hidden');
await page.screenshot({ path: `${OUT}/menu-rail-closed-default.png` });

// Opens after a rest of the pointer, not at once, over the page without moving it.
const m0 = await mainBox(page);
await page.mouse.move(30, 300);
await sleep(60);
ok(!(await isOpen(page)), 'pointer on the rail: not open at once (no flash when crossing)');
await sleep(400);
ok(await isOpen(page), 'pointer rests on the rail: it opens');
nav = await navBox(page);
ok(nav.width >= 160, `open: the full menu width (${nav.width})`);
const m1 = await mainBox(page);
ok(m0.x === m1.x && m0.y === m1.y && m0.width === m1.width && m0.height === m1.height, `open: the page does not move (${JSON.stringify(m0)} then ${JSON.stringify(m1)})`);
const openState = await page.evaluate(() => {
  const nav = document.querySelector('nav.nav'); const vis = [...nav.querySelectorAll('.nav-links a')].filter((a) => !a.hidden && getComputedStyle(a).display !== 'none');
  const shown = vis.filter((a) => { const b = a.querySelector('.nav-label').getBoundingClientRect(); return b.width > 20; });
  const home = nav.querySelector('a[data-view="home"]'); const t = home.querySelector('.nav-label');
  const cutLabels = vis.filter((a) => { const l = a.querySelector('.nav-label'); return l.scrollWidth > l.clientWidth + 1; }).map((a) => a.textContent.trim());
  const z = document.elementFromPoint(nav.getBoundingClientRect().right - 8, 450);
  return { n: vis.length, shown: shown.length, cutLabels, over: !!(z && z.closest('nav.nav')), tags: [...nav.querySelectorAll('.nav-links .beta-tag')].some((x) => x.getBoundingClientRect().width > 8),
    group: !!nav.querySelector('.nav-group:not([hidden]) .nav-group-name') ? nav.querySelector('.nav-group-name').getBoundingClientRect().width > 8 : true };
});
ok(openState.shown === openState.n && openState.cutLabels.length === 0, `open: every name is shown, none cut (${openState.shown}/${openState.n}; cut ${openState.cutLabels})`);
ok(openState.over, 'open: it is over the page content');
ok(openState.tags, 'open: Beta tags show');
await page.screenshot({ path: `${OUT}/menu-rail-open-default.png` });
// Leaving closes it.
await page.mouse.move(900, 400); await sleep(300);
ok(!(await isOpen(page)), 'pointer leaves: it closes');
// Crossing quickly does not open.
await page.mouse.move(30, 300); await sleep(40); await page.mouse.move(900, 400); await sleep(300);
ok(!(await isOpen(page)), 'crossing the rail quickly: it stays closed');

// Keyboard: Tab into the rail opens it; Escape closes it; Tab out closes it.
await page.mouse.move(900, 400);
await page.evaluate(() => document.querySelector('.nav-links a[data-view="home"]').focus());
await page.keyboard.press('Shift+Tab'); await page.keyboard.press('Tab');
await sleep(100);
ok(await isOpen(page), 'keyboard focus in the rail: it opens');
await page.keyboard.press('Escape'); await sleep(100);
ok(!(await isOpen(page)), 'Escape: it closes');
const kept1 = await page.evaluate(() => document.querySelector('nav.nav').contains(document.activeElement));
ok(kept1, 'Escape: focus stays where it was');
await page.keyboard.press('Tab'); await sleep(50);
await page.keyboard.press('Shift+Tab'); await sleep(50);
ok(await isOpen(page), 'moving focus with the keys opens it again');
await page.evaluate(() => document.activeElement.blur()); await sleep(100);
ok(!(await isOpen(page)), 'focus leaves: it closes');
const r2 = await page.evaluate(() => { const m = document.querySelector('.nav-more-btn'); return m && !m.hidden ? m.textContent.trim() : 'none'; });
console.log(`INFO More button: ${r2}`);

// Glass look.
await page.evaluate(() => { const d = document.documentElement; d.dataset.look = 'glass'; d.dataset.mode = 'dark'; d.dataset.theme = 'dark'; });
await page.mouse.move(900, 400); await sleep(250);
await page.screenshot({ path: `${OUT}/menu-rail-closed-glass.png` });
await page.mouse.move(30, 300); await sleep(500);
ok(await isOpen(page), 'Glass: it opens too');
await page.screenshot({ path: `${OUT}/menu-rail-open-glass.png` });
await page.mouse.move(900, 400); await sleep(300);
// Every look and mode: closed it fits its rail, opened it has a ground and its names fit.
const LOOKS = [['glass', ['dark', 'light']], ['hud', ['dark']], ['warm', ['dark', 'light']], ['paper', ['dark', 'light']], ['pop', ['dark', 'light']],
  ['blueprint', ['dark']], ['broadsheet', ['light']], ['clay', ['dark', 'light']], ['contrast', ['dark', 'light']], ['amber', ['dark']]];
for (const [look, modes] of LOOKS) for (const mode of modes) {
  await page.evaluate(([l, m]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.mode = m; d.dataset.theme = m; }, [look, mode]);
  await page.mouse.move(900, 400); await sleep(250);
  const c = await page.evaluate(() => { const nav = document.querySelector('nav.nav'), nr = nav.getBoundingClientRect();
    const bad = [...nav.querySelectorAll('.nav-links a')].filter((a) => !a.hidden && getComputedStyle(a).display !== 'none').filter((a) => { const b = a.getBoundingClientRect(); return b.left < nr.left - 0.5 || b.right > nr.right + 0.5; });
    const bb = nav.querySelector('.nb-badge').getBoundingClientRect();
    return { w: nr.width, bad: bad.length, badge: bb.right <= nr.right + 0.5 && bb.left >= nr.left }; });
  ok(c.bad === 0 && c.badge && c.w < 80, `${look} ${mode}: closed, items and count fit the rail`);
  await page.mouse.move(30, 300); await sleep(450);
  await page.evaluate(() => { document.querySelector('.nav-links .nb-badge').textContent = '9'; });
  const o = await page.evaluate(() => { const nav = document.querySelector('nav.nav'); const cs = getComputedStyle(nav);
    const cut = [...nav.querySelectorAll('.nav-links a .nav-label')].filter((l) => l.offsetParent && l.scrollWidth > l.clientWidth + 1).map((l) => l.textContent);
    return { bg: cs.backgroundColor, img: cs.backgroundImage, cut, w: nav.getBoundingClientRect().width }; });
  ok(o.w >= 160 && o.cut.length === 0, `${look} ${mode}: opened, names fit (${o.w}px; cut ${o.cut})`);
  ok(o.bg !== 'rgba(0, 0, 0, 0)' || o.img !== 'none', `${look} ${mode}: opened, it has a ground over the page (${o.bg})`);
  if (look === 'clay' || look === 'hud') await page.screenshot({ path: `${OUT}/menu-rail-open-${look}-${mode}.png`, clip: { x: 0, y: 0, width: 700, height: 900 } });
  await page.mouse.move(900, 400); await sleep(250);
}
await page.evaluate(() => { const d = document.documentElement; d.dataset.look = 'glass'; d.dataset.mode = 'dark'; d.dataset.theme = 'dark'; });

// The wide pages under a closed rail: no sideways scroll, the main column takes the room.
for (const hash of ['#/calendar', '#/lists', '#/home', '#/settings/permissions', '#/settings/layout', '#/chat/gary', '#/brain', '#/agents', '#/email', '#/models']) {
  await page.goto(`${BASE}/${hash}`); await page.waitForTimeout(1200); await page.mouse.move(900, 600);
  const w = await page.evaluate(() => ({ sx: document.documentElement.scrollWidth - document.documentElement.clientWidth, x: Math.round(document.querySelector('#view').getBoundingClientRect().left) }));
  ok(w.sx <= 1, `${hash}: no sideways scroll with the rail (${w.sx}); page starts at ${w.x}`);
}

// Settings › Layout › Side menu: Open puts the full menu back, kept after a reload.
await page.goto(`${BASE}/#/settings/layout`); await page.waitForTimeout(1500);
const row = page.locator('.st-row', { hasText: 'Side menu' }).first();
ok(await row.count() > 0, 'Settings › Layout has a Side menu row');
await row.locator('button, select, [role="combobox"]').first().click();
await page.waitForTimeout(300);
await page.getByRole('option', { name: /^Open/ }).or(page.getByRole('menuitem', { name: /^Open/ })).or(page.locator('.st-menu >> text=Open').first()).first().click();
await page.waitForTimeout(500);
await page.mouse.move(900, 600);
nav = await navBox(page);
ok(nav.width >= 160, `Open: the full menu, as before (${nav.width})`);
const op = await page.evaluate(() => ({ pos: getComputedStyle(document.querySelector('nav.nav')).position, cls: document.documentElement.classList.contains('nav-icons'), spacer: getComputedStyle(document.querySelector('.shell'), '::before').content,
  names: [...document.querySelectorAll('.nav-links a .nav-label')].filter((l) => l.offsetParent && l.getBoundingClientRect().width > 20).length, titles: [...document.querySelectorAll('.nav-links a[title]')].length,
  grip: getComputedStyle(document.querySelector('.col-grip.for-nav')).display }));
ok(op.pos === 'sticky' && !op.cls && op.names >= 8 && op.titles === 0, `Open: sticky menu, names shown, no rail tooltips (${JSON.stringify(op)})`);
ok(op.grip === 'block', 'Open: the menu width grip is back');
ok(kept && kept.side_menu === 'open', `Open: saved with the person's prefs (${JSON.stringify(kept)})`);
await page.reload(); await page.waitForTimeout(1800); await page.mouse.move(900, 600);
nav = await navBox(page);
ok(nav.width >= 160 && await page.evaluate(() => !document.documentElement.classList.contains('nav-icons')), `Open: kept after a reload (${nav.width})`);
await page.screenshot({ path: `${OUT}/menu-rail-setting-open.png` });
// And back to Icons.
await page.goto(`${BASE}/#/settings/layout`); await page.waitForTimeout(1200);
await page.locator('.st-row', { hasText: 'Side menu' }).first().locator('button, select, [role="combobox"]').first().click();
await page.waitForTimeout(300);
await page.getByRole('option', { name: /^Icons/ }).or(page.getByRole('menuitem', { name: /^Icons/ })).or(page.locator('.st-menu >> text=Icons').first()).first().click();
await page.waitForTimeout(500); await page.mouse.move(900, 600);
nav = await navBox(page);
ok(nav.width <= 72 && kept.side_menu === 'icons', `Icons: the rail again (${nav.width})`);
ok(page.errs.length === 0, `no script errors (${page.errs})`);
await ctx.close();

// ── A tablet on its side: a tap opens the rail, a tap on an item goes there and closes it, a tap outside closes it.
const tctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, hasTouch: true });
const tp = await boot(tctx);
nav = await navBox(tp);
ok(nav.width <= 72, `touch: closed at first (${nav.width})`);
await tp.touchscreen.tap(30, 300); await sleep(300);
ok(await isOpen(tp), 'touch: a tap on the rail opens it');
ok(new URL(tp.url()).hash === '#/home', 'touch: the opening tap did not go anywhere');
const cal = await tp.locator('.nav-links a[data-view="calendar"]').boundingBox();
await tp.touchscreen.tap(cal.x + 20, cal.y + 10); await sleep(500);
ok(new URL(tp.url()).hash.startsWith('#/calendar'), `touch: a tap on an item goes there (${tp.url()})`);
ok(!(await isOpen(tp)), 'touch: and closes the menu');
await tp.touchscreen.tap(30, 300); await sleep(300);
ok(await isOpen(tp), 'touch: opened again');
await tp.touchscreen.tap(900, 500); await sleep(300);
ok(!(await isOpen(tp)), 'touch: a tap outside closes it');
await tctx.close();

// ── A phone: no side menu, the bottom bar as it was.
const pctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const pp = await boot(pctx);
const ph = await pp.evaluate(() => ({ nav: getComputedStyle(document.querySelector('nav.nav')).display, bar: getComputedStyle(document.querySelector('.tabbar')).display,
  tabs: [...document.querySelectorAll('.tabbar > a')].map((a) => a.getAttribute('aria-label')), spacer: getComputedStyle(document.querySelector('.shell'), '::before').content,
  sx: document.documentElement.scrollWidth - document.documentElement.clientWidth }));
ok(ph.nav === 'none' && ph.bar !== 'none' && ph.tabs.join() === 'Home,Agents,Calendar,Lists' && ph.sx <= 1, `phone: no side menu, the bottom bar (${JSON.stringify(ph)})`);
ok(ph.spacer === 'none' || ph.spacer === 'normal', `phone: no spacer for a rail (${ph.spacer})`);
await pp.goto(`${BASE}/#/settings/layout`); await pp.waitForTimeout(1500);
ok(await pp.locator('.st-row', { hasText: 'Side menu' }).count() === 0, 'phone: Settings › Layout has no Side menu row');
await pctx.close();
await browser.close();
