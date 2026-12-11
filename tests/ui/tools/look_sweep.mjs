// Every screen in every look (11 Dec, the owner: "pages of themes where lines cross over and break UI elements. Do a
// full review"). Not a check: a tool for a review by eye. For a phone and a desktop it draws each main screen and every
// Settings page in each look and mode, saves a picture of each (the top of the page, and its foot when it is long), and
// writes what it can measure to <out>/findings.json:
//   overlap   two pieces of text drawn over each other
//   covered   a button, link or field whose middle is under something else
//   spill     text wider than the box that holds it, not cut with an ellipsis
//   stray     the word "null" or "undefined" drawn on the page
//   sideways  the page scrolls sideways
//   cross     a button, link, field, picture or piece of text that a rule runs through: it sits across the top or bottom line
//             of a bar or a heading (a rule: a line with no sides, at least 120px long) by more than 1px on both sides
//   tight     a drawn button or field (one with an outline or a fill) less than 4px from such a rule without crossing it
//   doubled   two rules of different parts within 12px of each other, one over the other
//   stage     Agents: an agent's figure, name or state outside the stage when put at each corner a person can drag it to,
//             with the room its drift takes (the labels hung over the rule above Chats on a phone, 11 Dec)
// (11 Dec, later: the first five measured nothing wrong on two screens the owner photographed: a round button sitting on
// the rule under a chat's top bar, and an agent's "Awake" under the stage with a rule through it.)
// Run against the fake server (tests/ui/serve.py):   node tests/ui/tools/look_sweep.mjs <out> [look,look]
import { createRequire } from 'module';
import fs from 'fs';
const require = createRequire(new URL('../checks/', import.meta.url));
const { chromium } = require('playwright-core');
const OUT = process.argv[2] || 'sweep';
const ONLY = process.argv[3] ? process.argv[3].split(',') : null;
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
// For a second look at a few screens: ROUTES=chat,chat/gary (only those; no Settings pages), VIEW=phone or desktop.
const ROUTES = process.env.ROUTES ? process.env.ROUTES.split(',') : null;
const LOOKS = [['glass', 'dark'], ['glass', 'light'], ['hud', 'dark'], ['warm', 'dark'], ['warm', 'light'], ['paper', 'light'], ['paper', 'dark'], ['pop', 'light'], ['pop', 'dark'], ['blueprint', 'dark'], ['broadsheet', 'light'], ['clay', 'light'], ['clay', 'dark'], ['contrast', 'light'], ['contrast', 'dark'], ['amber', 'dark']]
  .filter(([l]) => !ONLY || ONLY.includes(l));
const MAIN = ['home', 'chat', 'chat/gary', 'chat/gary/thread/new', 'chat/household/group/%21group%3Atest', 'calendar/month', 'calendar/list', 'lists', 'brain/gary', 'brain/gary/projects/House/',
  'brain/gary/projects/House/Kitchen%20refit/Quotes.md', 'noticeboard', 'noticeboard/log', 'agents', 'agents/gary', 'agents/gary/settings',
  'agents/gary/activity', 'people', 'settings', 'skills', 'skills/home', 'email', 'models', 'advisor',
  'updates', 'settings/speaker/guide', 'settings/notifications/services', 'settings/quick/new'];
// The set-up comes last: once opened it leaves its "Back to set-up" bar on every Settings page after it.
const KINDS = ['overlap', 'covered', 'spill', 'stray', 'cross', 'tight', 'doubled'];
const LAST = ['setup/welcome', 'setup/yours'];
const STILL = '*, *::before, *::after { transition: none !important; animation-duration: 0s !important; animation-delay: 0s !important; caret-color: transparent !important; }';

function measure() {
  const vw = document.documentElement.clientWidth;
  const out = { overlap: [], covered: [], spill: [], sideways: document.documentElement.scrollWidth > innerWidth + 1 };
  const name = (el) => `${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}${typeof el.className === 'string' && el.className ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : ''}`;
  const words = (el) => (el.innerText || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 40);
  const shown = (el) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  const clipped = (el, r) => {           // not really on screen: scrolled out of, or cut by, its own box or a parent's
    for (let a = el; a && a !== document.body; a = a.parentElement) {
      const s = getComputedStyle(a);
      if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
      const p = a.getBoundingClientRect();
      if (r.right <= p.left + 1 || r.left >= p.right - 1 || r.bottom <= p.top + 1 || r.top >= p.bottom - 1) return true;
    }
    return false;
  };
  // Text: every element that holds words of its own.
  const texts = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const seen = new Set();
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (!n.nodeValue.trim()) continue;
    const el = n.parentElement;
    if (!el || seen.has(el) || !shown(el) || el.closest('script, style, template, option, .visually-hidden, [aria-hidden="true"]')) continue;
    seen.add(el);
    const range = document.createRange(); range.selectNodeContents(n);
    for (const r of range.getClientRects()) {
      if (r.width < 3 || r.height < 3 || r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > vw) continue;
      if (clipped(el, r)) continue;
      texts.push({ el, r });
    }
  }
  for (let i = 0; i < texts.length; i += 1) for (let j = i + 1; j < texts.length; j += 1) {
    const a = texts[i], b = texts[j];
    if (a.el === b.el || a.el.contains(b.el) || b.el.contains(a.el)) continue;
    const w = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left), hgt = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
    if (w > 3 && hgt > Math.min(a.r.height, b.r.height) * 0.4) {
      const fixed = (el) => { for (let x = el; x && x !== document.body; x = x.parentElement) if (/fixed|sticky/.test(getComputedStyle(x).position)) return true; return false; };
      if (fixed(a.el) !== fixed(b.el)) continue;                 // a bar the page scrolls under
      const key = `${name(a.el)} "${words(a.el)}" × ${name(b.el)} "${words(b.el)}"`;
      if (!out.overlap.includes(key)) out.overlap.push(key);
    }
  }
  for (const el of document.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea, [role=switch], [role=radio], [role=tab]')) {
    if (!shown(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4 || r.top < 0 || r.bottom > innerHeight || r.left < 0 || r.right > vw || clipped(el, r)) continue;
    const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (t && !el.contains(t) && !t.contains(el) && !(el.labels && [...el.labels].some((l) => l.contains(t))) && !t.closest('label')?.contains(el)) {
      let fixed = false;
      for (let x = t; x && x !== document.body; x = x.parentElement) if (/fixed|sticky/.test(getComputedStyle(x).position)) { fixed = true; break; }
      if (!fixed) out.covered.push(`${name(el)} "${words(el)}" under ${name(t)}`);
    }
  }
  for (const { el } of texts) {
    const s = getComputedStyle(el);
    if (s.display === 'inline' || s.textOverflow === 'ellipsis' || /auto|scroll/.test(s.overflowX)) continue;
    if (el.scrollWidth > el.clientWidth + 2 && el.clientWidth > 0) { const key = `${name(el)} "${words(el)}" ${el.scrollWidth} in ${el.clientWidth}`; if (!out.spill.includes(key)) out.spill.push(key); }
  }
  // Rules, and what crosses them. A rule is the top or bottom line of a part that has no side lines (a bar, a heading, a strip;
  // not a box: things sit on a box's corner on purpose), drawn, at least 120px long and not under something else.
  const fixedOf = (el) => { for (let x = el; x && x !== document.body; x = x.parentElement) if (/fixed|sticky/.test(getComputedStyle(x).position)) return x; return null; };
  const scrollerOf = (el) => { for (let x = el.parentElement; x && x !== document.body; x = x.parentElement) { if (/auto|scroll/.test(getComputedStyle(x).overflowY) && x.scrollHeight > x.clientHeight + 1) return x; } return null; };
  const seeThrough = (c) => !c || c === 'transparent' || /,\s*0\)$/.test(c);
  // a sheet, a menu, a tip: something laid over the page on purpose (placed out of the flow, with a fill of its own)
  const laidOver = (el, stop) => { for (let x = el; x && x !== stop && x !== document.body; x = x.parentElement) { const s = getComputedStyle(x); if (/absolute|fixed/.test(s.position) && !seeThrough(s.backgroundColor)) return true; } return false; };
  const rules = [];
  for (const el of document.querySelectorAll('body *')) {
    if (!shown(el) || el.closest('[aria-hidden="true"], svg')) continue;
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    if (r.width < 120 || r.bottom < 0 || r.top > innerHeight || r.right <= 0 || r.left >= vw) continue;
    if (parseFloat(s.borderLeftWidth) || parseFloat(s.borderRightWidth)) continue;
    for (const [side, y0, wid] of [['top', r.top, parseFloat(s.borderTopWidth)], ['bottom', r.bottom - parseFloat(s.borderBottomWidth), parseFloat(s.borderBottomWidth)]]) {
      if (!wid || (seeThrough(s[side === 'top' ? 'borderTopColor' : 'borderBottomColor']) && s.borderImageSource === 'none')) continue;
      const rect = { left: Math.max(r.left, 0), right: Math.min(r.right, vw), top: y0, bottom: y0 + wid };
      if (rect.top < 0 || rect.bottom > innerHeight || clipped(el.parentElement || el, rect)) continue;
      const onTop = [0.1, 0.3, 0.5, 0.7, 0.9].some((f) => { return [y0, y0 + wid / 2].some((y) => { const t = document.elementFromPoint(rect.left + (rect.right - rect.left) * f, y); return t && (t === el || el.contains(t)); }); });
      if (onTop) rules.push({ el, side, ...rect });
    }
  }
  const things = [];
  for (const el of document.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea, summary, [role=switch], [role=radio], [role=tab], [role=link], [role=button], img, canvas, .avatar, .mark-glyph')) {
    if (!shown(el) || el.closest('[aria-hidden="true"]')) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 6 || r.height < 6 || r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > vw || clipped(el, r)) continue;
    const s = getComputedStyle(el);
    things.push({ el, r, drawn: el.matches('button, a[href], input, select, textarea, summary') && (!seeThrough(s.backgroundColor) || (parseFloat(s.borderTopWidth) > 0 && !seeThrough(s.borderTopColor))) });
  }
  // text: the middle seven tenths of a line's box is about where its letters are
  for (const { el, r } of texts) things.push({ el, r: { left: r.left, right: r.right, top: r.top + r.height * 0.15, bottom: r.bottom - r.height * 0.15 }, text: true });
  out.cross = []; out.tight = []; out.doubled = [];
  const said = new Set();
  for (const rule of rules) for (const t of things) {
    if (t.el === rule.el || t.el.contains(rule.el)) continue;
    if (Math.min(t.r.right, rule.right) - Math.max(t.r.left, rule.left) < 4) continue;
    if (fixedOf(t.el) !== fixedOf(rule.el)) continue;                // a bar the page scrolls under
    const over = rule.top - t.r.top, under = t.r.bottom - rule.bottom;
    const gap = t.r.top >= rule.bottom ? t.r.top - rule.bottom : t.r.bottom <= rule.top ? rule.top - t.r.bottom : -1;
    const crosses = over > 1 && under > 1, close = !crosses && t.drawn && gap >= 0 && gap < 4;
    if (!crosses && !close) continue;
    if (laidOver(t.el, rule.el.contains(t.el) ? rule.el : null)) continue;
    if (scrollerOf(t.el) !== scrollerOf(rule.el)) continue;          // a list that scrolls under a bar
    // rows of one list, each with its own line: a row reaches the next row's line on purpose
    if (close && t.el.parentElement === rule.el.parentElement && name(t.el) === name(rule.el)) continue;
    // a cell of the bar itself, as tall as the bar (a tab in the tab bar): it reaches the bar's line on purpose
    if (close && rule.el.contains(t.el) && t.r.bottom - t.r.top >= rule.el.clientHeight - 2) continue;
    const key = `${name(t.el)} "${words(t.el)}" ${crosses ? `across the ${rule.side} line of` : `${gap.toFixed(1)}px from the ${rule.side} line of`} ${name(rule.el)} (line at ${Math.round(rule.top)}, it ${Math.round(t.r.top)}-${Math.round(t.r.bottom)})`;
    const once = `${crosses}${name(rule.el)}${rule.side}${[...things].find((o) => o !== t && o.el.contains(t.el) && said.has(`${crosses}${name(rule.el)}${rule.side}${name(o.el)}`)) ? 'in' : name(t.el)}`;
    if (once.endsWith('in') || said.has(once)) continue;
    said.add(once); (crosses ? out.cross : out.tight).push(key);
  }
  for (let i = 0; i < rules.length; i += 1) for (let j = i + 1; j < rules.length; j += 1) {
    const [a, b] = rules[i].top <= rules[j].top ? [rules[i], rules[j]] : [rules[j], rules[i]];
    if (a.el === b.el || fixedOf(a.el) !== fixedOf(b.el)) continue;
    const w = Math.min(a.right, b.right) - Math.max(a.left, b.left), gap = b.top - a.bottom;
    if (w < 0.5 * Math.min(a.right - a.left, b.right - b.left) || gap < -0.5 || gap > 12) continue;
    if (laidOver(a.el, null) !== laidOver(b.el, null)) continue;
    const key = `${name(a.el)} ${a.side} line at ${Math.round(a.top)} and ${name(b.el)} ${b.side} line at ${Math.round(b.top)}`;
    if (!out.doubled.includes(key)) out.doubled.push(key);
  }
  out.cross = out.cross.slice(0, 12); out.tight = out.tight.slice(0, 12); out.doubled = out.doubled.slice(0, 12);
  // The word a browser writes for a part that was missing (replaceChildren(null) draws "null").
  out.stray = texts.filter(({ el }) => /^\s*(null|undefined|NaN|\[object Object\])\s*$/.test(el.textContent)).map(({ el }) => `${name(el.parentElement || el)} shows "${el.textContent.trim()}"`).slice(0, 6);
  out.overlap = out.overlap.slice(0, 12); out.covered = out.covered.slice(0, 12); out.spill = out.spill.slice(0, 12);
  return out;
}

// Agents: each agent put at the corners a person can drag it to (agents-void.js keeps a dropped one within 14-86% across and
// 12-88% down), with the room its drift takes; what then lies outside the stage is told.
function stage() {
  const field = document.querySelector('.void-field'); if (!field || !field.checkVisibility()) return [];
  const out = [], marks = [...field.querySelectorAll(':scope > .agent-mark')];
  const was = marks.map((m) => [m.style.getPropertyValue('--x'), m.style.getPropertyValue('--y')]);
  for (const [x, y] of [[null, null], [14, 88], [86, 88], [14, 12], [86, 12]]) {
    if (x !== null) for (const m of marks) { m.style.setProperty('--x', `${x}%`); m.style.setProperty('--y', `${y}%`); }
    const f = field.getBoundingClientRect(), after = field.nextElementSibling?.getBoundingClientRect();
    const foot = after && after.top > f.top + 40 && after.left < f.right && after.right > f.left ? Math.min(f.bottom, after.top) : f.bottom;   // what follows it, when that is under it
    for (const m of marks) {
      const who = m.dataset.agent, at = x === null ? 'where it is' : `at ${x}% across, ${y}% down`;
      for (const [part, sel] of [['figure', '.mark-glyph'], ['name', '.mark-label strong'], ['state', '.mark-label > span']]) {
        const el = m.querySelector(sel); if (!el || !el.checkVisibility()) continue;
        const r = el.getBoundingClientRect();
        const below = r.bottom + 13 - foot, above = f.top - (r.top - 15);
        if (below > 1) out.push(`${who} ${at}: its ${part} ${Math.round(below)}px under the stage`);
        if (above > 1) out.push(`${who} ${at}: its ${part} ${Math.round(above)}px over the stage`);
      }
    }
  }
  marks.forEach((m, i) => { m.style.setProperty('--x', was[i][0]); m.style.setProperty('--y', was[i][1]); });
  return [...new Set(out)].slice(0, 12);
}

const browser = await chromium.launch({ executablePath: process.env.CHROME });
const findings = {};
for (const [vp, viewport] of [['desktop', { width: 1440, height: 1000 }], ['phone', { width: 412, height: 915 }]].filter(([v]) => !process.env.VIEW || process.env.VIEW === v)) {
  const ctx = await browser.newContext({ viewport, isMobile: vp === 'phone', hasTouch: vp === 'phone' });
  const page = await ctx.newPage();
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  await page.addStyleTag({ content: STILL });
  const fromList = await page.$$eval('a[href^="#/settings/"]', (as) => [...new Set(as.map((a) => a.getAttribute('href').slice(2)))]);
  const routes = ROUTES || [...new Set([...MAIN, ...fromList, ...LAST])];
  for (const route of routes) {
    const file = route.replace(/[^a-z0-9]+/gi, '_');
    await page.evaluate(() => { location.hash = '#/x'; });
    await page.evaluate((h) => { location.hash = h; }, '#/' + route);
    await page.waitForTimeout(1200);
    for (const [look, mode] of LOOKS) {
      await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.mode = t; d.dataset.theme = t; }, [look, mode]);
      await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(150);
      const dir = `${OUT}/${look}-${mode}/${vp}`; fs.mkdirSync(dir, { recursive: true });
      await page.screenshot({ path: `${dir}/${file}.png` });
      const m = await page.evaluate(measure);
      const long = await page.evaluate(() => { const s = document.scrollingElement; if (s.scrollHeight > innerHeight * 1.25) { s.scrollTo(0, s.scrollHeight); return true; } return false; });
      if (long) { await page.waitForTimeout(150); await page.screenshot({ path: `${dir}/${file}__foot.png` });
        const f = await page.evaluate(measure); for (const k of KINDS) m[k] = [...new Set([...m[k], ...f[k]])];
        await page.evaluate(() => window.scrollTo(0, 0)); }
      m.stage = route === 'chat' ? await page.evaluate(stage) : [];
      if (KINDS.some((k) => m[k].length) || m.stage.length || m.sideways) ((findings[`${look}-${mode}`] ||= {})[vp] ||= {})[route] = m;
    }
  }
  await ctx.close();
}
await browser.close();
fs.writeFileSync(`${OUT}/findings.json`, JSON.stringify(findings, null, 1));
for (const [look, vps] of Object.entries(findings)) console.log(look, Object.entries(vps).map(([v, r]) => `${v}: ${Object.keys(r).length} pages flagged`
  + ` (${[...KINDS, 'stage'].map((k) => [k, Object.values(r).filter((m) => m[k].length).length]).filter(([, n]) => n).map(([k, n]) => `${k} ${n}`).join(', ')})`).join(', '));
