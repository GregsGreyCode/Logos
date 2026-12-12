// Chat clarity: the three text tiers (--text-1 primary, --text-2 secondary, --text-3 meta) pass WCAG AA (4.5:1)
// on the ground, surface and raised colours of every look in every mode it has (amber also on its glow, #2a1b0b).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const lin = (v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
const parse = (c) => {                       // rgb(…), rgba(…) or color(srgb r g b) -> 0..1 channels
  const n = c.match(/-?\d*\.?\d+(e-?\d+)?/g).map(Number);
  return c.startsWith('color(') ? n.slice(0, 3) : n.slice(0, 3).map((v) => v / 255);
};
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 1200, height: 800 } });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings/look`); await page.waitForTimeout(1500);
const looks = await page.evaluate(async () => (await import('/ui/appearance.js')).LOOKS.map((l) => ({ id: l.id, modes: l.modes })));
ok(looks.length >= 10, `${looks.length} looks found`);
for (const l of looks) for (const mode of l.modes.filter((m) => m !== 'auto')) {
  const v = await page.evaluate(([look, mode]) => {
    const d = document.documentElement; d.dataset.look = look; d.dataset.mode = mode; d.dataset.theme = mode;
    ['--accent', '--accent-ink', '--accent-soft', '--accent-text', '--warn-ink', '--warn-bg'].forEach((p) => d.style.removeProperty(p));
    const col = (css) => { const s = document.createElement('span'); s.style.color = css; document.body.append(s); const c = getComputedStyle(s).color; s.remove(); return c; };
    return { t1: col('var(--text-1)'), t2: col('var(--text-2)'), t3: col('var(--text-3)'), ground: col('var(--ground)'), surface: col('var(--surface)'), raised: col('var(--raised)'), glow: col('#2a1b0b') };
  }, [l.id, mode]);
  const grounds = { ground: v.ground, surface: v.surface, raised: v.raised, ...(l.id === 'amber' ? { glow: v.glow } : {}) };
  for (const t of ['t1', 't2', 't3']) {
    const worst = Math.min(...Object.values(grounds).map((g) => ratio(parse(v[t]), parse(g))));
    ok(worst >= 4.5, `${l.id} ${mode}: --text-${t[1]} is readable on every ground (worst ${worst.toFixed(2)}:1)`);
  }
}
ok(errs.length === 0, `no page errors ${errs.slice(0, 2).join('; ')}`);
await browser.close();
