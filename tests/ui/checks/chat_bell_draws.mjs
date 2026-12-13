// The chat's bell draws (1 Dec: on the phone it was an empty circle). Its svg carries .icon, and
// `.btn .icon { display: none }` hid it. In every look, light and dark, on a phone and a desktop, plain and struck
// through: the svg has a size, is shown, its stroke differs from what is behind it, and the button is a 44 px target.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

// Narrow the new looks with ONLY_LOOKS=blueprint,clay (the old five always run).
const ONLY = process.env.ONLY_LOOKS ? process.env.ONLY_LOOKS.split(',') : null;
const keepLook = (l) => !ONLY || ['glass', 'hud', 'warm', 'paper', 'pop'].includes(l) || ONLY.includes(l);
const LOOKS = [['glass', 'dark'], ['glass', 'light'], ['hud', 'dark'], ['warm', 'light'], ['warm', 'dark'], ['paper', 'light'], ['paper', 'dark'], ['pop', 'light'], ['pop', 'dark'], ['blueprint', 'dark'], ['broadsheet', 'light'], ['clay', 'light'], ['clay', 'dark'], ['contrast', 'light'], ['contrast', 'dark'], ['amber', 'dark']].filter(([l]) => keepLook(l));

const measure = (b) => {
  const svg = b.querySelector('svg'); const r = svg ? svg.getBoundingClientRect() : { width: 0, height: 0 };
  const ss = svg ? getComputedStyle(svg) : {}; const br = b.getBoundingClientRect();
  // What is behind the bell: the button's background, else the first (mostly) solid ancestor's (a glass tint is see-through).
  let bg = 'rgb(0, 0, 0)';
  for (let el = b; el; el = el.parentElement) {
    const c = getComputedStyle(el).backgroundColor; const a = c.startsWith('rgba') ? Number(c.match(/[\d.]+/g)[3]) : 1;
    if (c && c !== 'transparent' && a >= 0.5) { bg = c; break; }
  }
  const path = svg && svg.querySelector('path'); const stroke = path ? getComputedStyle(path).stroke : '';
  return { w: r.width, h: r.height, display: ss.display, vis: ss.visibility, op: Number(ss.opacity), stroke, bg, bw: br.width, bh: br.height,
    paths: svg ? svg.querySelectorAll('path').length : 0 };
};
const rgb = (c) => (c.match(/[\d.]+/g) || []).slice(0, 3).map(Number);
const far = (a, b) => { const x = rgb(a), y = rgb(b); return x.length === 3 && y.length === 3 && x.reduce((s, v, i) => s + Math.abs(v - y[i]), 0) > 60; };

for (const [label, vp] of [['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }],
  ['desktop', { viewport: { width: 1280, height: 860 } }]]) {
  const page = await browser.newPage(vp);
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/me/prefs', (r) => r.fulfill({ json: {} }));
  if (label === 'desktop') await page.addInitScript(() => { try { localStorage.setItem('logos.rail', 'hidden'); } catch (e) { /* about:blank */ } });   // the bar's ⋯ and bell (13 Dec: with the chats column showing they are on the row)
  await page.goto(`${base}/#/chat/gary`); await page.waitForTimeout(2500);
  // 5 Dec: unmuted, the header has the ⋯ menu button and no bell (muting is in that menu); muted, the struck-through
  // bell shows beside it. Both are measured the same way: ⋯ is three strokes, and so is the struck-through bell.
  const dots = page.locator('.chat-head .agent-menu > summary').first();
  for (const muted of [false, true]) {
    if (muted) { await dots.click(); await page.waitForTimeout(300); await page.locator('.agent-menu-mute').click(); await page.waitForTimeout(300);
      await page.locator('.mute-item', { hasText: 'For 1 hour' }).click(); await page.waitForTimeout(400); }
    const bell = muted ? page.locator('.chat-head .chat-mute-btn').first() : dots;
    const bad = [];
    for (const [look, theme] of LOOKS) {
      await page.evaluate(([l, t]) => { const d = document.documentElement.dataset; d.look = l; d.mode = t; d.theme = t; }, [look, theme]);
      await page.waitForTimeout(80);
      const m = await bell.evaluate(measure);
      const why = [];
      if (!(m.w >= 16 && m.h >= 16)) why.push(`svg ${m.w}x${m.h}`);
      if (m.display === 'none' || m.vis !== 'visible' || !(m.op > 0.3)) why.push(`hidden (${m.display}/${m.vis}/${m.op})`);
      if (!far(m.stroke, m.bg)) why.push(`stroke ${m.stroke} on ${m.bg}`);
      if (m.bw < 44 || m.bh < 44) why.push(`button ${m.bw}x${m.bh}`);
      if (m.paths !== 3) why.push(`${m.paths} strokes`);
      if (why.length) bad.push(`${look}/${theme}: ${why.join(', ')}`);
    }
    ok(bad.length === 0, `${label}, ${muted ? 'the struck-through bell' : 'the ⋯ menu button'} draws in every look${bad.length ? ' — ' + bad.join('; ') : ''}`);
    await page.evaluate(() => { const d = document.documentElement.dataset; d.look = 'glass'; d.mode = 'dark'; d.theme = 'dark'; });
    await bell.screenshot({ path: `${process.argv[2]}/bell-${label}-${muted ? 'muted' : 'plain'}.png` });
  }
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
