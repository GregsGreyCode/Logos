// Every screen in every look (11 Dec, the owner: "pages of themes where lines cross over and break UI elements. Do a
// full review"). Not a check: a tool for a review by eye. For a phone and a desktop it draws each main screen and every
// Settings page in each look and mode, saves a picture of each (the top of the page, and its foot when it is long), and
// writes what it can measure to <out>/findings.json:
//   overlap   two pieces of text drawn over each other
//   covered   a button, link or field whose middle is under something else
//   spill     text wider than the box that holds it, not cut with an ellipsis
//   stray     the word "null" or "undefined" drawn on the page
//   sideways  the page scrolls sideways
// Run against the fake server (tests/ui/serve.py):   node tests/ui/tools/look_sweep.mjs <out> [look,look]
import { createRequire } from 'module';
import fs from 'fs';
const require = createRequire(new URL('../checks/', import.meta.url));
const { chromium } = require('playwright-core');
const OUT = process.argv[2] || 'sweep';
const ONLY = process.argv[3] ? process.argv[3].split(',') : null;
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const LOOKS = [['glass', 'dark'], ['glass', 'light'], ['hud', 'dark'], ['warm', 'dark'], ['warm', 'light'], ['paper', 'light'], ['paper', 'dark'], ['pop', 'light'], ['pop', 'dark']]
  .filter(([l]) => !ONLY || ONLY.includes(l));
const MAIN = ['home', 'chat', 'chat/gary', 'calendar/month', 'calendar/list', 'lists', 'brain/gary', 'brain/gary/projects/House/',
  'brain/gary/projects/House/Kitchen%20refit/Quotes.md', 'noticeboard', 'noticeboard/log', 'agents', 'agents/gary', 'agents/gary/settings',
  'agents/gary/activity', 'people', 'settings', 'skills', 'skills/home', 'email', 'models', 'advisor',
  'updates', 'settings/speaker/guide', 'settings/notifications/services', 'settings/quick/new'];
// The set-up comes last: once opened it leaves its "Back to set-up" bar on every Settings page after it.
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
  // The word a browser writes for a part that was missing (replaceChildren(null) draws "null").
  out.stray = texts.filter(({ el }) => /^\s*(null|undefined|NaN|\[object Object\])\s*$/.test(el.textContent)).map(({ el }) => `${name(el.parentElement || el)} shows "${el.textContent.trim()}"`).slice(0, 6);
  out.overlap = out.overlap.slice(0, 12); out.covered = out.covered.slice(0, 12); out.spill = out.spill.slice(0, 12);
  return out;
}

const browser = await chromium.launch({ executablePath: process.env.CHROME });
const findings = {};
for (const [vp, viewport] of [['desktop', { width: 1440, height: 1000 }], ['phone', { width: 412, height: 915 }]]) {
  const ctx = await browser.newContext({ viewport, isMobile: vp === 'phone', hasTouch: vp === 'phone' });
  const page = await ctx.newPage();
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  await page.addStyleTag({ content: STILL });
  const fromList = await page.$$eval('a[href^="#/settings/"]', (as) => [...new Set(as.map((a) => a.getAttribute('href').slice(2)))]);
  const routes = [...new Set([...MAIN, ...fromList, ...LAST])];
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
        const f = await page.evaluate(measure); for (const k of ['overlap', 'covered', 'spill', 'stray']) m[k] = [...new Set([...m[k], ...f[k]])]; }
      if (m.overlap.length || m.covered.length || m.spill.length || m.stray.length || m.sideways) ((findings[`${look}-${mode}`] ||= {})[vp] ||= {})[route] = m;
    }
  }
  await ctx.close();
}
await browser.close();
fs.writeFileSync(`${OUT}/findings.json`, JSON.stringify(findings, null, 1));
for (const [look, vps] of Object.entries(findings)) console.log(look, Object.entries(vps).map(([v, r]) => `${v}: ${Object.keys(r).length} pages flagged`).join(', '));
