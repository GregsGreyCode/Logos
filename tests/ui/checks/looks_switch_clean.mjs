// Switching looks leaves nothing behind (15 Dec: Broadsheet, Sorbet pop, Warm & personal, Calm glass ended on a white
// Calm glass, since Broadsheet's light-only mode stayed as the choice). Every look picked after every other ends the
// same as that look picked on a fresh page: <html>, <body> and the page's main panel, by their computed styles. The
// choice comes back after a reload, from this device and from the login.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const LOOKS = ['glass', 'hud', 'warm', 'paper', 'pop', 'blueprint', 'broadsheet', 'clay', 'contrast', 'amber'];
const snap = (page) => page.evaluate(() => {
  const d = document.documentElement;
  const of = (e) => { if (!e) return null; const s = getComputedStyle(e);
    return [s.backgroundColor, s.backgroundImage, s.color, s.colorScheme, s.fontFamily, s.borderTopColor, s.boxShadow].join(' | '); };
  const { look, mode, theme } = d.dataset;
  return JSON.stringify({ look, mode, theme, style: d.getAttribute('style'), html: of(d), body: of(document.body),
    panel: of(document.querySelector('#view > *')), bar: (document.querySelector('meta[name="theme-color"]') || {}).content });
});
const fresh = async () => {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${base}/#/settings/look`); await page.waitForSelector('.look-option.look-glass'); await page.waitForTimeout(800);
  return { ctx, page, errs };
};
const pickLook = async (page, id) => { await page.locator(`.look-option.look-${id}`).click(); await page.waitForTimeout(120); };

// Each look straight from a fresh page.
const want = {};
for (const id of LOOKS) { const { ctx, page } = await fresh(); await pickLook(page, id); await page.waitForTimeout(200); want[id] = await snap(page); await ctx.close(); }
ok(JSON.parse(want.glass).theme === 'dark' && JSON.parse(want.broadsheet).theme === 'light', 'fresh: Calm glass dark, Broadsheet light');

// The reported order.
let { ctx, page, errs } = await fresh();
for (const id of ['broadsheet', 'pop', 'warm', 'glass']) await pickLook(page, id);
await page.waitForTimeout(200);
ok(await snap(page) === want.glass, 'Broadsheet, Sorbet pop, Warm & personal, Calm glass: Calm glass as on a fresh page');

// Every ordered pair: one walk that goes from each look to each other (and so to each one again from every other).
const walk = ['glass'];
for (const a of LOOKS) for (const b of LOOKS) if (a !== b) walk.push(a, b);
const bad = [];
for (let i = 1; i < walk.length; i++) {
  if (walk[i] === walk[i - 1]) continue;
  await pickLook(page, walk[i]);
  const s = await snap(page);
  if (s !== want[walk[i]]) bad.push(`${walk[i - 1]} → ${walk[i]}`);
}
ok(bad.length === 0, `every pair of looks ends as the second picked fresh (${bad.length} differ${bad.length ? ': ' + [...new Set(bad)].slice(0, 6).join(', ') : ''})`);

// Light chosen in Calm glass, then through a dark-only look and back: still light.
await pickLook(page, 'glass'); await page.locator('.look-mode select[name="mode"]').selectOption('light'); await page.waitForTimeout(200);
await pickLook(page, 'hud'); await pickLook(page, 'warm');
ok(await page.evaluate(() => document.documentElement.dataset.mode) === 'light', 'light chosen, then Terminal HUD (dark only): Warm & personal opens light');
await page.locator('.look-option.look-glass').click(); await page.locator('.look-mode select[name="mode"]').selectOption('dark'); await page.waitForTimeout(200);

// Reload: this device's memory brings back the same look.
const saved = [];
page.on('request', (r) => { if (r.url().endsWith('/api/v2/me/look') && r.method() === 'PUT') saved.push(r.postDataJSON()); });
for (const id of ['broadsheet', 'pop', 'warm', 'glass']) await pickLook(page, id);
await page.waitForTimeout(400);
await page.reload(); await page.waitForSelector('.look-option.look-glass'); await page.waitForTimeout(800);
ok(await snap(page) === want.glass, 'after a reload Calm glass is as picked fresh');
ok(await page.locator('.look-option.look-glass input').isChecked(), 'the picker shows Calm glass after the reload');
const last = saved[saved.length - 1] || {};
ok(last.look === 'glass' && last.mode === 'dark', `the login keeps Calm glass, dark (${JSON.stringify(last)})`);
const sb = saved.find((b) => b.look === 'broadsheet') || {};
ok(sb.mode === 'dark', `Broadsheet is kept with the person's own mode, not its forced light (${JSON.stringify(sb)})`);
ok(errs.length === 0, `no page errors ${errs.slice(0, 2).join('; ')}`);
await ctx.close();

// A new device: the look saved with the login (Broadsheet kept with dark), then Calm glass picked opens dark.
const ctx2 = await browser.newContext({ viewport: { width: 1280, height: 800 } });
await ctx2.route('**/api/v2/me', async (route) => {
  const r = await route.fetch(); const j = await r.json(); j.look = { look: 'broadsheet', mode: 'dark' }; await route.fulfill({ response: r, json: j });
});
const p2 = await ctx2.newPage();
await p2.goto(`${base}/#/settings/look`); await p2.waitForSelector('.look-option.look-glass'); await p2.waitForTimeout(800);
ok(await p2.evaluate(() => document.documentElement.dataset.look + ':' + document.documentElement.dataset.mode) === 'broadsheet:light',
  'the login\'s Broadsheet opens light on a new device');
await pickLook(p2, 'glass'); await p2.waitForTimeout(200);
ok(await snap(p2) === want.glass, 'then Calm glass opens dark, as picked fresh');
await browser.close();
