// The phone laid out like a photo-sharing app (29 Nov): the tab bar is icons only (Home, Agents,
// Calendar, Lists), each with its name for screen readers and as a tooltip, comfortable to tap; the one
// you are on is accented and filled in. Your initial is the last tab, a small round avatar at the bottom
// right, and opens the account panel. Notifications are a bell at the top right of the top bar, with its
// number. Nothing overlaps at 360, 390 and 430 px; the foldable and the desktop keep their side menu.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const overlap = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;

for (const [w, hgt] of [[360, 780], [390, 844], [430, 932]]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1800);
  const r = await page.evaluate(() => {
    const box = (el) => { const b = el.getBoundingClientRect(); return { left: b.left, right: b.right, top: b.top, bottom: b.bottom, w: b.width, h: b.height }; };
    const items = [...document.querySelectorAll('.tabbar > a, .tabbar > button')];
    const bell = document.querySelector('.topbar .topbar-bell'), acct = document.getElementById('acct-btn');
    const badge = bell && bell.querySelector('.nb-badge');
    const top = document.querySelector('.topbar');
    return {
      names: items.map((a) => a.getAttribute('aria-label')),
      titles: items.map((a) => a.title),
      words: items.map((a) => a.innerText.trim()).filter((t, i) => i < items.length - 1 && t),
      boxes: items.map(box),
      icons: items.slice(0, -1).map((a) => !!a.querySelector('svg')),
      last: items.at(-1) === acct,
      avatar: acct && box(acct.querySelector('.avatar')),
      round: acct && getComputedStyle(acct.querySelector('.avatar')).borderRadius,
      vw: document.documentElement.clientWidth, vh: innerHeight,
      bar: box(document.querySelector('.tabbar')),
      bell: bell && box(bell), bellName: bell && bell.getAttribute('aria-label'), bellVisible: bell && getComputedStyle(bell).display !== 'none',
      badge: badge && { text: badge.textContent, hidden: badge.hidden, box: box(badge), label: badge.getAttribute('aria-label') },
      top: box(top),
      inTab: !!document.querySelector('.tabbar a[href="#/noticeboard"]'),
      inTopAcct: !!document.querySelector('.topbar #acct-btn'),
      name: box(document.getElementById('screen-name')), logo: box(document.querySelector('.topbar .logo-link')),
      current: items.filter((a) => a.getAttribute('aria-current') === 'page').map((a) => a.getAttribute('aria-label')),
      pad: getComputedStyle(document.querySelector('.tabbar')).paddingBottom,
      scroll: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
    };
  });
  ok(JSON.stringify(r.names.slice(0, 4)) === '["Home","Agents","Calendar","Lists"]' && /^Your account/.test(r.names[4] || ''), `${w}px: Home, Agents, Calendar, Lists, then your account (${r.names})`);
  ok(r.names.every((n, i) => n && r.titles[i] && r.titles[i].startsWith(n.split(' (')[0])), `${w}px: every tab has an accessible name and a tooltip`);
  ok(r.words.length === 0 && r.icons.every(Boolean), `${w}px: icons only, no words under them (${r.words})`);
  ok(r.boxes.every((b) => b.w >= 44 && b.h >= 44), `${w}px: every tab is at least 44 px to tap (${r.boxes.map((b) => `${Math.round(b.w)}x${Math.round(b.h)}`)})`);
  ok(r.boxes.every((b, i) => i === 0 || r.boxes[i - 1].right <= b.left + 0.5) && r.boxes.every((b) => b.left >= -0.5 && b.right <= r.vw + 0.5) && !r.scroll, `${w}px: the tabs sit side by side, inside the screen`);
  ok(r.last && !r.inTopAcct && r.avatar.right > r.vw * 0.8 && r.avatar.top >= r.bar.top && r.avatar.w <= 32 && r.round === '50%', `${w}px: your initial is a small round avatar at the bottom right (${Math.round(r.avatar.left)}, ${Math.round(r.avatar.top)}, ${Math.round(r.avatar.w)} px)`);
  ok(r.bell && r.bellVisible && r.bellName === 'Notifications' && r.bell.right > r.vw - 60 && r.bell.bottom <= r.top.bottom + 0.5 && r.bell.w >= 44 && !r.inTab, `${w}px: Notifications is a bell at the top right, out of the tab bar`);
  ok(r.badge && !r.badge.hidden && Number(r.badge.text) >= 1 && /need|unread|look/.test(r.badge.label || '') && overlap(r.badge.box, r.bell) && r.badge.box.right <= r.vw, `${w}px: the bell carries its number (${r.badge && r.badge.text})`);
  ok(!overlap(r.name, r.bell) && !overlap(r.name, r.logo) && r.name.right <= r.bell.left + 0.5, `${w}px: the top bar's title clears the logo and the bell`);
  ok(JSON.stringify(r.current) === '["Home"]', `${w}px: Home is lit on Home (${r.current})`);
  ok(r.pad !== '' && r.bar.bottom <= r.vh + 0.5, `${w}px: the bar keeps the safe-area padding (${r.pad}) and sits at the bottom`);
  // the lit tab: accented and filled in; the others outlined, muted
  const look = await page.evaluate(() => [...document.querySelectorAll('.tabbar > a')].map((a) => { const s = getComputedStyle(a.querySelector('svg')); return { fill: s.fill, color: getComputedStyle(a).color }; }));
  ok(look[0].fill !== 'none' && look.slice(1).every((l) => l.fill === 'none') && look.slice(1).every((l) => l.color !== look[0].color), `${w}px: the lit tab is filled and accented (${look[0].fill} / ${look[1].fill})`);
  await page.screenshot({ path: `${OUT}/phone-icon-nav-${w}.png` });
  // the bell opens Notifications and lights up; no tab is lit then
  await page.locator('.topbar-bell').tap(); await page.waitForTimeout(1200);
  const nb = await page.evaluate(() => ({ hash: location.hash, bell: document.querySelector('.topbar-bell').getAttribute('aria-current'),
    lit: [...document.querySelectorAll('.tabbar > a[aria-current="page"]')].length, title: document.getElementById('screen-name').textContent }));
  ok(nb.hash === '#/noticeboard' && nb.bell === 'page' && nb.lit === 0 && nb.title === 'Notifications', `${w}px: the bell opens Notifications and is lit (${JSON.stringify(nb)})`);
  if (w === 390) await page.screenshot({ path: `${OUT}/phone-icon-nav-bell-${w}.png` });
  // Lists is a tab now
  await page.locator('.tabbar a[aria-label="Lists"]').tap(); await page.waitForTimeout(1200);
  ok((await page.evaluate(() => location.hash)) === '#/lists' && await page.locator('.tabbar a[aria-label="Lists"][aria-current="page"]').count() === 1, `${w}px: the Lists tab opens Lists and lights up`);
  // the avatar opens the account panel, which holds Settings and Routines, and no longer Lists
  await page.locator('#acct-btn').tap(); await page.waitForTimeout(500);
  const sheet = await page.evaluate(() => ({ open: !document.getElementById('acct-sheet').hidden, expanded: document.getElementById('acct-btn').getAttribute('aria-expanded'),
    rows: [...document.querySelectorAll('#acct-sheet .sheet-row')].filter((r) => !r.hidden).map((r) => r.textContent.trim()) }));
  ok(sheet.open && sheet.expanded === 'true' && sheet.rows.includes('Settings') && sheet.rows.includes('Routines') && sheet.rows.includes('Sign out') && !sheet.rows.includes('Lists'), `${w}px: the avatar opens the account panel (${sheet.rows})`);
  if (w === 390) await page.screenshot({ path: `${OUT}/phone-icon-nav-sheet-${w}.png` });
  await page.locator('#acct-sheet a[href="#/settings"]').tap(); await page.waitForTimeout(1200);
  ok(await page.locator('#acct-btn[aria-current="page"]').count() === 1 && await page.locator('.tabbar > a[aria-current="page"]').count() === 0, `${w}px: on Settings the avatar is lit, no tab is`);
  await page.goto(`${BASE}/#/agents`); await page.waitForTimeout(1200);
  ok(await page.locator('.tabbar a[aria-label="Agents"][aria-current="page"]').count() === 1, `${w}px: Routines (from the account panel) lights the Agents tab, as before`);
  ok(errs.filter((e) => !/model_server/.test(e)).length === 0, `${w}px: no page errors ${errs.join('|')}`);
  await page.close();
}

// The foldable and the desktop: the side menu as before, words and all; no phone bars.
for (const [w, hgt] of [[700, 900], [884, 1104], [1440, 900]]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt } });
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1500);
  const r = await page.evaluate(() => ({
    side: getComputedStyle(document.querySelector('.nav')).display !== 'none',
    labels: [...document.querySelectorAll('.nav-links a:not([hidden]) .nav-label')].map((s) => s.textContent),
    bar: getComputedStyle(document.querySelector('.tabbar')).display, top: getComputedStyle(document.querySelector('.topbar')).display,
    bell: document.querySelector('.topbar-bell').getBoundingClientRect().width,
  }));
  ok(r.side && r.labels.slice(0, 11).join() === 'Home,Agents,Notifications,Email,Calendar,Lists,Brain,Routines,Skills,Claude Advisor,Settings' && r.bar === 'none' && r.top === 'none' && r.bell === 0,
    `${w}px: the side menu as before (${r.labels.slice(0, 9)}), no phone bars`);
  await page.close();
}
await browser.close();
