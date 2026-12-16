// Nothing vanishes in another look (4 Dec): picking Terminal HUD hid every other look, because a rule hid the
// section that held the Light-or-dark row, and after a redesign that section held the looks too. A look only restyles:
// every control and heading shown in Calm glass (dark, the default) is shown in every other look and mode as well.
//   For a phone and a desktop, each main screen and every Settings page (read off the Settings list itself) is drawn,
// then each look × mode is put on the page and the visible buttons, links, fields, radios, switches, tabs and headings
// are listed by a stable key (aria-label, text, id, name, title or class). Anything shown in glass dark and not in another
// look (display none, no size, visibility hidden, outside the page, cut off by a parent, or covered by something else) is
// a FAIL, but for the few in ALLOW. Each look is also picked once with the real control, Settings › Appearance, as Gary did.
// Visible buttons with nothing visible in them (no words, no picture) fail too: `.btn .icon { display: none }` once
// left an empty circle.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const ONLY = process.env.LOOK_ROUTES ? process.env.LOOK_ROUTES.split(',') : null;   // to try a few: LOOK_ROUTES=home,settings/appearance

// appearance.js LOOKS, with the modes each has (Auto is light or dark by the device: the same two).
const LOOKS = [['glass', 'light'], ['hud', 'dark'], ['warm', 'dark'], ['warm', 'light'], ['paper', 'light'], ['paper', 'dark'], ['pop', 'light'], ['pop', 'dark'], ['blueprint', 'dark'], ['broadsheet', 'light'], ['clay', 'light'], ['clay', 'dark'], ['contrast', 'light'], ['contrast', 'dark'], ['amber', 'dark']]
  .filter(([l]) => !process.env.ONLY_LOOKS || process.env.ONLY_LOOKS.split(',').includes(l));
const BASE_LOOK = ['glass', 'dark'];
// Shown in glass and not in some other look, on purpose (look: only in that one). Keys are tag|words, with the look
// and mode names as ~ (see norm).
const ALLOW = [
  { route: /^settings\/(look|appearance)$/, key: /~ or ~|\|mode$/, looks: ['hud', 'blueprint', 'broadsheet', 'amber'], why: 'a look with one mode has no Light-or-dark row' },
  { route: /^settings\/(look|appearance)$/, key: /^a\|Appearance~ · ~$/, looks: ['hud', 'blueprint', 'broadsheet', 'amber'], why: 'the Appearance row names a one-mode look without its mode' },
];
const allowed = (route, key, look) => ALLOW.some((a) => a.route.test(route) && a.key.test(key) && (!a.looks || a.looks.includes(look)));

// The side panel (13 Dec): a Compare opened by its link (a column on a desktop, a full-screen sheet on a phone); made by the
// fake server for the chat's first offers below, before the routes are visited.
const PANEL_ROUTE = 'chat/gary?panel=pn_000000000000000000000001';
const MAIN = ['home', 'chat', 'chat/gary', 'calendar/month', 'calendar/list', 'lists', 'brain/gary', 'brain/gary/projects/House/',
  'brain/gary/projects/House/Kitchen%20refit/Quotes.md', 'noticeboard', 'noticeboard/log', 'agents',
  'agents/gary', 'agents/gary/settings', 'agents/gary/activity', 'agents/household/vault', 'people', 'settings', 'skills', 'skills/home', 'skills/wanted', 'models', 'models/live', 'models/manage',
  PANEL_ROUTE];
const EXTRA_SETTINGS = ['settings/notifications/services', 'settings/quick/new', 'settings/permissions#open'];
// Something to do on a screen before it is read: Permissions with an area's page opened.
const PREP = { [PANEL_ROUTE]: async (page) => {    // visit() pressed Escape, which closed the phone's sheet: open it again
    if (await page.locator('.panel .pc-col').count()) return;
    await page.evaluate((r) => { location.hash = `#/${r}&again=1`; }, PANEL_ROUTE); await page.waitForSelector('.panel .pc-col', { timeout: 5000 }).catch(() => {}); await page.waitForTimeout(900); },
  'settings/permissions#open': async (page) => { await page.evaluate(() => { location.hash = '#/settings/permissions/calendar'; }); await page.waitForSelector('.perm-area-table', { timeout: 5000 }).catch(() => {}); await page.waitForTimeout(300); } };

// Shown whole, without scrolling anything, in glass dark and every other look (5 Dec): the calendar's Event types button
// sat at the end of the calendars' sideways row, past a phone's edge under the fade once four names were a little long,
// in glass dark as well, so comparing with glass dark never saw it. Route → selectors.
const WHOLE = { 'calendar/month': ['.cal-types'], 'calendar/list': ['.cal-types'] };
function wholeIn(sels) {
  const vw = document.documentElement.clientWidth, vh = innerHeight, bad = [];
  for (const sel of sels) {
    const el = document.querySelector(sel);
    if (!el) { bad.push(`${sel} not drawn`); continue; }
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || r.left < -0.5 || r.top < -0.5 || r.right > vw + 0.5 || r.bottom > vh + 0.5) { bad.push(`${sel} not all on the screen`); continue; }
    let cut = '';
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      const s = getComputedStyle(a);
      if (s.overflowX === 'visible' && s.overflowY === 'visible' && (!s.maskImage || s.maskImage === 'none') && (!s.webkitMaskImage || s.webkitMaskImage === 'none')) continue;
      const p = a.getBoundingClientRect();
      if (r.left < p.left - 0.5 || r.right > p.right + 0.5 || r.top < p.top - 0.5 || r.bottom > p.bottom + 0.5) { cut = `${sel} cut off by ${a.className || a.tagName}`; break; }
      if (s.maskImage && s.maskImage !== 'none' || s.webkitMaskImage && s.webkitMaskImage !== 'none') { cut = `${sel} under ${a.className || a.tagName}'s fade`; break; }
    }
    if (cut) { bad.push(cut); continue; }
    const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!t || !(el === t || el.contains(t))) bad.push(`${sel} covered by ${t ? t.className || t.tagName : 'nothing'}`);
  }
  return bad;
}

// In the page: every visible interactive element and heading, by key → how many; why the others are not seen.
function snapshot() {
  const SEL = 'button, a[href], input:not([type=hidden]), select, textarea, summary, [role=radio], [role=switch], [role=tab], [role=button], [role=checkbox], [role=menuitem], h1, h2, h3, h4, h5, h6';
  // Numbers change by themselves, and a row may name the look in use (Settings › Appearance: "Glass · Dark"): neither is part of the key.
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim().replace(/\d+/g, '#')
    .replace(/Calm glass|Terminal HUD|Warm & personal|Paper & ink|Sorbet pop|Blueprint|Broadsheet|Soft clay|High contrast|Console amber|(glass|hud|warm|paper|pop|blueprint|broadsheet|clay|contrast|amber|dark|light|auto)\b/gi, '~').slice(0, 48);
  const vw = document.documentElement.clientWidth, vh = innerHeight;
  const why = (el) => {
    const r = el.getBoundingClientRect();
    if (!el.checkVisibility({ opacityProperty: true, visibilityProperty: true, contentVisibilityAuto: true })) return 'hidden';
    if (r.width < 1 || r.height < 1) return 'no size';
    let scroller = false;
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      const s = getComputedStyle(a);
      const sx = /auto|scroll/.test(s.overflowX), sy = /auto|scroll/.test(s.overflowY);
      if (sx || sy) { scroller = true; continue; }                                      // reachable by scrolling it
      // Inside something that scrolls, where it sits now says nothing: it is reached by scrolling (11 Dec: a heading
      // below a side panel's fold, and the last Settings link in a look with taller rows, were "cut off by shell").
      if (!scroller && (s.overflowX !== 'visible' || s.overflowY !== 'visible')) {
        const p = a.getBoundingClientRect();
        if (p.width >= 1 && p.height >= 1 && (r.right <= p.left || r.left >= p.right || r.bottom <= p.top || r.top >= p.bottom)) return 'cut off by ' + (a.className || a.tagName);
      }
    }
    if (!scroller && (r.right <= 0 || r.left >= vw)) return 'outside the page';
    if (r.bottom + scrollY <= 0) return 'above the page';
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (cx > 0 && cx < vw && cy > 0 && cy < vh) {
      const t = document.elementFromPoint(cx, cy);
      if (t && !el.contains(t) && !t.contains(el) && !(el.labels && [...el.labels].some((l) => l.contains(t)))) {
        let fixed = false;
        for (let a = t; a && a !== document.body; a = a.parentElement) if (/fixed|sticky/.test(getComputedStyle(a).position)) { fixed = true; break; }
        if (!fixed) return 'covered by ' + (t.className && typeof t.className === 'string' ? t.className.split(' ')[0] : t.tagName);
      }
    }
    return '';
  };
  // A button with nothing visible in it: no words, no picture, no drawn mark (a pseudo-element, a mask, a filled dot).
  const clear = (c) => c === 'rgba(0, 0, 0, 0)' || c === 'transparent';
  const empty = (el) => {
    if (!/^(BUTTON|A)$/.test(el.tagName) && el.getAttribute('role') !== 'button') return false;
    if ((el.innerText || '').trim()) return false;
    for (const x of [el, ...el.querySelectorAll('*')]) {
      if (x !== el && !x.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
      const r = x.getBoundingClientRect(); if (r.width < 4 || r.height < 4) continue;
      if (/^(svg|img|canvas|video)$/i.test(x.tagName)) return false;
      const s = getComputedStyle(x);
      if (s.backgroundImage !== 'none' || (parseFloat(s.borderTopWidth) > 0 && !clear(s.borderTopColor)) || (s.webkitMaskImage && s.webkitMaskImage !== 'none') || !clear(s.backgroundColor)) return false;
      for (const p of ['::before', '::after']) { const c = getComputedStyle(x, p).content; if (c && !['none', 'normal', '""', "''"].includes(c)) return false; }
    }
    return true;
  };
  const seen = {}, gone = {}, blank = [];
  for (const el of document.querySelectorAll(SEL)) {
    if (el.closest('#agent-colours, script, template')) continue;
    const key = el.tagName.toLowerCase() + '|' + norm(el.getAttribute('aria-label') || el.textContent || el.id || el.getAttribute('name') || el.getAttribute('title')
      || ('.' + [...el.classList].sort().join('.')));
    const w = why(el);
    if (!w) { seen[key] = (seen[key] || 0) + 1; if (empty(el)) blank.push(key + ' ' + (el.className || '')); }
    else (gone[key] = gone[key] || []).push(w);
  }
  return { seen, gone, blank };
}

async function setLook(page, [look, theme]) {
  await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.mode = t; d.dataset.theme = t; }, [look, theme]);
  await page.waitForTimeout(120);
}
const tag = ([l, t]) => `${l} ${t}`;

async function visit(page, route) {
  const hash = '#/' + route.split('#')[0];
  if (page.url().endsWith(hash)) await page.evaluate(() => { location.hash = '#/x'; });
  await page.evaluate((h) => { location.hash = h; }, hash);
  await page.waitForTimeout(1100);
  await page.keyboard.press('Escape').catch(() => {});
  if (PREP[route]) await PREP[route](page);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(100);
}

const problems = [];      // every FAIL, also counted per look and viewport for the summary
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const STILL = '*, *::before, *::after { transition: none !important; animation-duration: 0s !important; animation-delay: 0s !important; caret-color: transparent !important; }';

async function runViewport(vpName, viewport) {
  const ctx = await browser.newContext({ viewport });
  const page = await ctx.newPage();
  let at = 'settings';
  const errs = []; page.on('pageerror', (e) => errs.push(`${at}: ${e.message}`));
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  await page.addStyleTag({ content: STILL });
  await page.evaluate(() => fetch('/api/v2/panels', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
    room: '!dm:test', thread: '', kind: 'compare', from_event: '$looks', offers: ['of_' + 'a'.repeat(24), 'of_' + '2'.repeat(24)] }) }));
  // Every Settings page from the Settings list (desktop: the side list; the phone's list is the same links).
  const fromList = await page.$$eval('a[href^="#/settings/"], a[href^="#/agents/"][href$="/settings"]', (as) => [...new Set(as.map((a) => a.getAttribute('href').slice(2)))]);
  const settings = fromList.filter((r) => r.startsWith('settings/'));
  if (vpName === 'desktop') ok(settings.length >= 15, `${vpName}: the Settings list names its pages (${settings.length})`);
  let routes = [...new Set([...MAIN, ...settings, ...fromList.filter((r) => r.startsWith('agents/')), ...EXTRA_SETTINGS])];
  if (ONLY) routes = routes.filter((r) => ONLY.includes(r));
  const vanished = {};    // look → count
  for (const route of routes) {
    at = route;
    await visit(page, route);
    await setLook(page, BASE_LOOK);
    const base = await page.evaluate(snapshot);
    if (!Object.keys(base.seen).length) { problems.push(`${vpName} ${route}: nothing drawn`); continue; }
    const per = [];
    const notWhole = [];
    if (WHOLE[route]) { const b = await page.evaluate(wholeIn, WHOLE[route]); if (b.length) notWhole.push(`${tag(BASE_LOOK)}: ${b.join('; ')}`); }
    for (const look of LOOKS) { await setLook(page, look); per.push([look, await page.evaluate(snapshot)]);
      if (WHOLE[route]) { const b = await page.evaluate(wholeIn, WHOLE[route]); if (b.length) notWhole.push(`${tag(look)}: ${b.join('; ')}`); } }
    if (WHOLE[route]) {
      ok(!notWhole.length, `${vpName} ${route}: ${WHOLE[route].join(', ')} shown whole in every look${notWhole.length ? ' — ' + notWhole.join(' | ') : ''}`);
      if (notWhole.length) problems.push(`${vpName} ${route}`);
    }
    await setLook(page, BASE_LOOK);
    const again = await page.evaluate(snapshot);      // glass dark once more: what came and went by itself is not a look's doing
    const lost = [];
    for (const [look, snap] of per) {
      const miss = Object.entries(base.seen).filter(([k, n]) => (again.seen[k] || 0) >= n && (snap.seen[k] || 0) < n && !allowed(route, k, look[0]));
      if (miss.length) { vanished[tag(look)] = (vanished[tag(look)] || 0) + miss.length;
        lost.push(`${tag(look)}: ${miss.slice(0, 6).map(([k]) => `${k} (${(snap.gone[k] || ['not drawn'])[0]})`).join('; ')}${miss.length > 6 ? ` …+${miss.length - 6}` : ''}`); }
      const newBlank = snap.blank.filter((b) => !base.blank.includes(b));
      if (newBlank.length) lost.push(`${tag(look)}: empty button ${newBlank.slice(0, 3).join('; ')}`);
    }
    if (base.blank.length) lost.push(`glass dark: empty button ${base.blank.slice(0, 3).join('; ')}`);
    ok(!lost.length, `${vpName} ${route}: everything shown in glass dark is shown in every look${lost.length ? ' — ' + lost.join(' | ') : ''}`);
    if (lost.length) problems.push(`${vpName} ${route}`);
  }
  // The real control, as Gary did: Settings › Appearance, each look picked (and each of its modes), and nothing on that page or
  // on Home is lost against glass dark.
  const real = {};
  for (const route of ['settings/appearance', 'home']) { await visit(page, route); await setLook(page, BASE_LOOK); real[route] = await page.evaluate(snapshot); }
  for (const [look, theme] of LOOKS) {
    await visit(page, 'settings/appearance');
    const offered = await page.locator(`.look-option.look-${look}`).click({ timeout: 3000 }).then(() => true, () => false);
    ok(offered, `${vpName}: Settings › Appearance offers ${look} to pick`);
    if (!offered) continue;
    await page.waitForTimeout(300);
    const modes = await page.locator('[data-choice="mode"]').count();
    if (modes && await page.locator('[data-choice="mode"]').isVisible()) {
      const ctl = page.locator('[data-choice="mode"]');
      if (await ctl.evaluate((e) => e.tagName === 'SELECT')) await ctl.selectOption(theme);
      else { await ctl.click(); await page.waitForTimeout(250); await page.locator(`.settings-choices[aria-label="Light or dark"] .st-option:has(input[value="${theme}"])`).click(); await page.waitForTimeout(300); }
    }
    await page.waitForTimeout(200);
    if (process.env.DEBUG) console.log('#', look, theme, modes, await page.evaluate(() => document.querySelector('[data-choice="mode"]')?.outerHTML.slice(0, 120)));
    const on = await page.evaluate(() => [document.documentElement.dataset.look, document.documentElement.dataset.theme]);
    ok(on[0] === look && on[1] === theme, `${vpName}: Settings › Appearance picks ${look} ${theme} (${on.join(' ')})`);
    for (const route of ['settings/appearance', 'home']) {
      if (route !== 'settings/appearance') await visit(page, route);
      else await page.evaluate(() => window.scrollTo(0, 0));
      const snap = await page.evaluate(snapshot);
      // Home: glass dark again on the same screen at once, as what came and went by itself (a message arriving) is not the
      // look's doing. Not on Settings › Appearance, where the page's own state of the pick (.look-mode.single) is what is tested.
      let now = real[route];
      if (route === 'home') { await setLook(page, BASE_LOOK); now = await page.evaluate(snapshot); await setLook(page, [look, theme]); }
      const miss = Object.entries(real[route].seen).filter(([k, n]) => (now.seen[k] || 0) >= n && (snap.seen[k] || 0) < n && !allowed(route, k, look));
      ok(!miss.length, `${vpName}: picked in Settings, ${look} ${theme} keeps everything on ${route}${miss.length ? ' — ' + miss.slice(0, 6).map(([k]) => `${k} (${(snap.gone[k] || ['not drawn'])[0]})`).join('; ') : ''}`);
    }
  }
  await visit(page, 'settings/appearance');
  await page.evaluate(() => { const d = document.documentElement; d.dataset.look = 'glass'; d.dataset.mode = 'dark'; d.dataset.theme = 'dark'; });
  await page.locator('.look-option.look-glass').click({ timeout: 3000 }).catch(() => {}); await page.waitForTimeout(200);
  ok(errs.length === 0, `${vpName}: no page errors ${errs.slice(0, 2).join('; ')}`);
  console.log(`# ${vpName}: ${routes.length} screens; lost per look: ${JSON.stringify(vanished)}`);
  await ctx.close();
}

const t0 = Date.now();
await Promise.all([runViewport('phone', { width: 390, height: 844 }), runViewport('desktop', { width: 1440, height: 900 })]);
console.log(`# ${((Date.now() - t0) / 1000).toFixed(0)} s; ${problems.length} screens with something lost`);
await browser.close();
