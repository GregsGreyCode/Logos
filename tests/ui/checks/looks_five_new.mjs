// The five newer looks (Blueprint, Broadsheet, Soft clay, High contrast, Console amber): chosen in Settings, readable
// colours (AA, and AAA for High contrast), all different, and the drawn text on the main screens clears the same bar.
// Narrow with ONLY_LOOKS=blueprint,clay.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const lum = (hex) => { const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const ONLY = process.env.ONLY_LOOKS ? process.env.ONLY_LOOKS.split(',') : null;
const NEW = [['blueprint', 'Blueprint', ['dark']], ['broadsheet', 'Broadsheet', ['light']], ['clay', 'Soft clay', ['light', 'dark']],
  ['contrast', 'High contrast', ['light', 'dark']], ['amber', 'Console amber', ['dark']]].filter(([id]) => !ONLY || ONLY.includes(id));
// Drawn text that is allowed below the bar, on purpose: { look, re, why }. Empty until a look needs one.
const ALLOW = [];
const ROUTES = ['home', 'chat/gary', 'chat/household/group/%21group%3Atest', 'settings', 'models', 'models/live', 'models/manage', 'brain/gary/projects/House/Kitchen%20refit/Quotes.md'];
const setLook = (page, l, t) => page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.mode = t; d.dataset.theme = t; }, [l, t]);

const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];

// 1. Settings > Appearance picks each look.
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/settings/appearance`); await page.waitForTimeout(2200);
  await page.locator('.look-option.look-glass').click(); await page.waitForTimeout(400);
  for (const [id, name, modes] of NEW) {
    // A look opens in the mode the person chose (dark here) when it allows it; otherwise in its own. A one-mode look
    // before it (Broadsheet, light) does not change that choice (15 Dec; checks/looks_switch_clean.mjs).
    const opens = modes.includes('dark') ? 'dark' : modes[0];
    await page.locator(`.look-option.look-${id}`).click(); await page.waitForTimeout(500);
    const s = await page.evaluate(() => ({ look: document.documentElement.dataset.look, theme: document.documentElement.dataset.theme,
      n: document.querySelectorAll('.look-option').length, modeShown: !!document.querySelector('.look-mode') && document.querySelector('.look-mode').offsetParent !== null,
      bar: document.querySelector('meta[name="theme-color"]').content, want: getComputedStyle(document.documentElement).getPropertyValue('--bar').trim() }));
    ok(s.look === id, `${name}: choosing it applies it`);
    ok(s.theme === opens, `${name}: opens in ${opens} (${s.theme})`);
    ok(s.n === 10, `${name}: ten looks are offered (${s.n})`);
    ok(s.modeShown === (modes.length > 1), `${name}: the Light-or-dark row is ${modes.length > 1 ? 'shown' : 'hidden'}`);
    ok(s.bar === s.want, `${name}: the phone bar colour is --bar (${s.bar})`);
  }
  await page.close();
}

// 2 and 3. Token pairs, and all grounds different.
const grounds = {};
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/settings/look`); await page.waitForTimeout(2000);
  const all = [['glass', ['dark', 'light']], ['hud', ['dark']], ['warm', ['dark', 'light']], ['paper', ['light', 'dark']], ['pop', ['light', 'dark']],
    ...['blueprint', 'broadsheet', 'clay', 'contrast', 'amber'].map((id) => [id, (NEW.find((n) => n[0] === id) || [0, 0, null])[2] || (({ blueprint: ['dark'], broadsheet: ['light'], clay: ['light', 'dark'], contrast: ['light', 'dark'], amber: ['dark'] })[id])])];
  for (const [look, modes] of all) for (const theme of modes) {
    await setLook(page, look, theme); await page.waitForTimeout(150);
    const v = await page.evaluate(() => { const s = getComputedStyle(document.documentElement); const g = (k) => s.getPropertyValue(k).trim();
      return { ground: g('--ground'), surface: g('--surface'), raised: g('--raised'), ink: g('--ink'), muted: g('--muted'), accent: g('--accent'), accentInk: g('--accent-ink'),
        accentText: g('--accent-text'), ok: g('--ok'), bad: g('--bad'), warnInk: g('--warn-ink'), warnBg: g('--warn-bg'), attn: g('--attn'), attnInk: g('--attn-ink') }; });
    grounds[`${look}-${theme}`] = v.ground;
    if (!NEW.some(([id]) => id === look)) continue;
    const need = look === 'contrast' ? 7 : 4.5, hex = (c) => (/^#[0-9a-f]{6}$/i.test(c) ? c : null);
    const pairs = [['ink/ground', v.ink, v.ground], ['ink/surface', v.ink, v.surface], ['ink/raised', v.ink, v.raised], ['muted/ground', v.muted, v.ground], ['muted/surface', v.muted, v.surface],
      ['accent-text/ground', v.accentText, v.ground], ['accent-text/surface', v.accentText, v.surface], ['accent-ink/accent', v.accentInk, v.accent], ['ok/ground', v.ok, v.ground],
      ['bad/ground', v.bad, v.ground], ['warn-ink/warn-bg', v.warnInk, v.warnBg], ['attn-ink/attn', v.attnInk, v.attn]];
    for (const [n, a, b] of pairs) if (hex(a) && hex(b)) { const r = ratio(a, b); ok(r >= need, `${look} ${theme}: ${n} is readable (${r.toFixed(1)}:1, needs ${need})`); }
  }
  const vals = Object.values(grounds);
  ok(new Set(vals).size === vals.length, `every look-mode has its own ground (${new Set(vals).size} of ${vals.length})`);
  await page.close();
}

// 5. Drawn text on the main screens, phone and desktop.
const audit = ({ need }) => {
  const SKIP = 'script,style,option,svg,[aria-hidden="true"],.visually-hidden,[style*="color"],[style*="background"],:disabled,[aria-disabled="true"],.dot,.store-tile,.avatar,.look-swatch';
  // color-mix() comes back as color(srgb r g b / a) with 0-1 channels (Soft clay's and Blueprint's muted text).
  const parse = (c) => { const s = c.match(/color\(srgb ([^)]+)\)/); if (s) { const p = s[1].split(/[ /]+/).filter(Boolean).map(Number); return [p[0] * 255, p[1] * 255, p[2] * 255, p[3] === undefined ? 1 : p[3]]; }
    const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return [0, 0, 0, 0]; const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p[3] === undefined ? 1 : p[3]]; };
  const over = (f, b) => { const a = f[3]; return [f[0] * a + b[0] * (1 - a), f[1] * a + b[1] * (1 - a), f[2] * a + b[2] * (1 - a), 1]; };
  const L = (c) => { const [r, g, b] = c.slice(0, 3).map((v) => v / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const rt = (a, b) => { const x = L(a), y = L(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const page = over(parse(getComputedStyle(document.documentElement).backgroundColor), [255, 255, 255, 1]);
  const root = over(parse(getComputedStyle(document.body).backgroundColor), page);
  const seen = new Set(), out = [];
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    if (!n.textContent.trim()) continue;
    const el = n.parentElement; if (!el || seen.has(el)) continue; seen.add(el);
    if (el.closest(SKIP)) continue;
    const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1 || r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) continue;
    const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    let op = 1; for (let e = el; e; e = e.parentElement) op *= Number(getComputedStyle(e).opacity);
    if (op < 0.05) continue;             // not drawn until hovered (the ☺ on a message, a fold's arrow): nothing to read
    const t = parse(cs.color); t[3] *= op;
    const layers = []; for (let e = el; e; e = e.parentElement) { const c = parse(getComputedStyle(e).backgroundColor); if (c[3] > 0) { layers.push(c); if (c[3] >= 0.99) break; } }
    let bg = layers.length && layers[layers.length - 1][3] >= 0.99 ? layers.pop() : root;
    while (layers.length) bg = over(layers.pop(), bg);
    const fg = over(t, bg), q = rt(fg, bg);
    if (q < need) out.push(`${el.tagName.toLowerCase()}${el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/)[0] : ''} "${n.textContent.trim().slice(0, 24)}" r:${q.toFixed(1)}`);
  }
  return out.slice(0, 8);
};
for (const [id, name, modes] of NEW) for (const theme of modes) for (const [dev, ctx] of [['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }], ['desktop', { viewport: { width: 1440, height: 900 } }]]) {
  const c = await browser.newContext(ctx); const page = await c.newPage();
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1500);
  await setLook(page, id, theme);
  for (const r of ROUTES) {
    await page.goto(`${BASE}/#/${r}`); await page.waitForTimeout(1500); await setLook(page, id, theme); await page.waitForTimeout(300);
    const len = (await page.locator('#view').innerText()).length;
    ok(len > 20, `${id} ${theme} ${dev}: ${r} draws`);
    const need = id === 'contrast' ? 7 : 4.5;
    const found = (await page.evaluate(audit, { need })).filter((f) => !ALLOW.some((a) => a.look === id && a.re.test(f)));
    ok(found.length === 0, `${id} ${theme} ${dev}: ${r} text is readable ${found.join(' | ')}`);
  }
  await c.close();
}
ok(errs.length === 0, `no page errors ${errs.slice(0, 2).join('; ')}`);
await browser.close();
