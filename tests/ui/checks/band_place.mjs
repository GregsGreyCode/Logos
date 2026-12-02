// The Las Vegas sign's place in the title band (Greg, 2 Dec: "make people able to choose where the centre is in that section
// between the date and the Edit button, and how wide it is, by pulling on either side and it opening equally"). In Edit the sign
// is dragged left and right; an edge on each side opens or closes both sides alike; never over the date or the buttons; the
// keys too. Kept with the login as fractions of the free space, so another window width keeps it in proportion.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const kind = { widgets: [{ id: 'marquee', name: 'Las Vegas sign', who: 'home', refresh: 120, set_up: true, can_set_up: true, about: 'A sign.', fields: [] }] };
const DATA = { state: 'ok', summary: '', speed: 'medium', problems: [], at: Date.now() / 1000, items: [{ text: 'Welcome home', source: 'text' }, { text: 'Bins out tonight', source: 'x' }] };

const store = {};
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await ctx.route('**/api/v2/me/prefs', async (r) => { Object.assign(store, JSON.parse(r.request().postData() || '{}')); await r.fulfill({ json: { ok: true } }); });
await ctx.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const d = await res.json();
  d.prefs = { ...d.prefs, widgets: ['weather', 'next', 'lists', 'marquee'], widgets_v2: true, ...JSON.parse(JSON.stringify(store)) }; await r.fulfill({ json: d }); });
await ctx.route('**/api/v2/widgets', (r) => r.fulfill({ json: kind }));
await ctx.route('**/api/v2/widgets/marquee', (r) => r.fulfill({ json: DATA }));
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}#/home`); await page.waitForTimeout(2500);

// The sign, the free space it lives in, the date's end and the first button after it
const geo = () => page.evaluate(() => {
  const r = (s) => { const e = document.querySelector(s); if (!e) return null; const b = e.getBoundingClientRect(); return { l: b.left, r: b.right, w: b.width, c: b.left + b.width / 2, t: b.top, b: b.bottom }; };
  const tools = [...document.querySelectorAll('.home-date-row > .home-grid-tools, .home-date-row > .home-edit-link')].filter((e) => !e.hidden && e.getBoundingClientRect().width);
  return { sign: r('.home-band-widget'), slot: r('.home-band'), date: r('.home-date'), btn: Math.min(...tools.map((e) => e.getBoundingClientRect().left)) };
});
const drag = async (x0, y, x1) => { await page.mouse.move(x0, y); await page.mouse.down(); for (let i = 1; i <= 8; i++) await page.mouse.move(x0 + ((x1 - x0) * i) / 8, y); await page.mouse.up(); await page.waitForTimeout(200); };
const inside = (g) => g.sign.l >= g.date.r - 0.5 && g.sign.r <= g.btn + 0.5;

const g0 = await geo();
ok(g0.sign && inside(g0) && Math.abs(g0.sign.c - g0.slot.c) < 2, `not placed yet: centred between the date and Edit as before (${Math.round(g0.sign.l)}–${Math.round(g0.sign.r)})`);
await page.locator('.home-edit-link').click(); await page.waitForTimeout(500);
ok(await page.locator('.home-band-widget > .band-edge').count() === 2, 'Edit: an edge to pull on each side of the sign');

// At 1920 px there is room to move it about
await page.setViewportSize({ width: 1920, height: 900 }); await page.waitForTimeout(500);
let g = await geo();
const y = g.sign.t + (g.sign.b - g.sign.t) / 2;
// Pushing the left edge in: both sides close alike, the centre stays
await drag(g.sign.l + 1, y, g.sign.l + 101);
let h1 = await geo();
ok(Math.abs(h1.sign.c - g.sign.c) <= 1 && Math.abs(h1.sign.w - (g.sign.w - 200)) < 3, `pushing the left edge in 100 px closes both sides 100 px (width ${Math.round(g.sign.w)} → ${Math.round(h1.sign.w)}, centre ${g.sign.c.toFixed(1)} → ${h1.sign.c.toFixed(1)})`);
ok(store.band_place && store.band_place.marquee && Math.abs(store.band_place.marquee.w - h1.sign.w / h1.slot.w) < 0.005, `and it is kept as fractions of the free space (${JSON.stringify(store.band_place)})`);
// Pulling the left edge out: both sides open alike
const c0 = h1.sign.c;
await drag(h1.sign.l + 1, y, h1.sign.l - 39);
let h2 = await geo();
ok(Math.abs(h2.sign.c - c0) <= 1 && Math.abs(h2.sign.w - (h1.sign.w + 80)) < 3, `pulling the left edge out 40 px opens both sides 40 px (width ${Math.round(h1.sign.w)} → ${Math.round(h2.sign.w)}, centre ${c0.toFixed(1)} → ${h2.sign.c.toFixed(1)})`);
await drag(h2.sign.r - 1, y, h2.sign.r - 31);
let h3 = await geo();
ok(Math.abs(h3.sign.c - c0) <= 1 && Math.abs(h3.sign.w - (h2.sign.w - 60)) < 3, `pushing the right edge in closes both sides alike (width ${Math.round(h2.sign.w)} → ${Math.round(h3.sign.w)})`);
// Moving the centre
await drag(h3.sign.c - 60, y, h3.sign.c - 120);
let hm = await geo();
ok(Math.abs(hm.sign.c - (h3.sign.c - 60)) < 2 && Math.abs(hm.sign.w - h3.sign.w) < 2, `dragging the sign moves its centre (${Math.round(h3.sign.c)} → ${Math.round(hm.sign.c)}), the same width`);
ok(Math.abs(store.band_place.marquee.c - (hm.sign.c - hm.slot.l) / hm.slot.w) < 0.005, `and its centre is kept (${JSON.stringify(store.band_place.marquee)})`);
await page.screenshot({ path: `${OUT}/band-place-edit.png`, clip: { x: 0, y: 0, width: 1920, height: 90 } });

// Clamped: at the date, at the buttons, and the nearer side limits the width
await drag(hm.sign.c, y, 0);
let h4 = await geo();
ok(inside(h4) && h4.sign.l - h4.slot.l < 1 && h4.sign.l >= h4.date.r, `dragged far left it stops at the date (${Math.round(h4.date.r)} ≤ ${Math.round(h4.sign.l)})`);
const minW = h4.sign.w;
ok(minW >= 160, `and is still wide enough to read (${Math.round(minW)} px)`);
await drag(h4.sign.c, y, 1440);
let h5 = await geo();
ok(inside(h5) && h5.slot.r - h5.sign.r < 1 && h5.sign.r <= h5.btn, `dragged far right it stops before the buttons (${Math.round(h5.sign.r)} ≤ ${Math.round(h5.btn)})`);
await drag(h5.sign.c, y, h5.slot.c);
let h6 = await geo();
await drag(h6.sign.l + 1, y, 0);
let h7 = await geo();
ok(inside(h7) && Math.abs(h7.sign.c - h6.sign.c) <= 1 && h7.sign.w <= h7.slot.w + 0.5, `pulled out as far as it goes it fills the space, never over the date or Done (${Math.round(h7.sign.l)}–${Math.round(h7.sign.r)})`);
await drag(h7.sign.l + 1, y, h7.slot.c);
let h8 = await geo();
ok(Math.abs(h8.sign.w - minW) < 2, `pushed in as far as it goes it stops at its narrowest (${Math.round(h8.sign.w)} px)`);
await drag(h8.sign.l + 1, y, h8.sign.l - 120);
await drag((await geo()).sign.c, y, h8.slot.l + 200);
let h9 = await geo();
ok(inside(h9) && h9.sign.l - h9.slot.l < 1 && h9.sign.w < h8.sign.w + 240 - 2, `near the date the nearer side limits the width (${Math.round(h9.sign.l)}–${Math.round(h9.sign.r)})`);

// The keys
await drag(h9.sign.c, y, h9.slot.c);
await page.locator('.home-band-widget').focus();
let k0 = await geo();
await page.keyboard.press('ArrowRight'); await page.waitForTimeout(100);
let k1 = await geo();
ok(Math.abs(k1.sign.c - k0.sign.c - 20) < 1.5 && Math.abs(k1.sign.w - k0.sign.w) < 1, `→ moves it right (${Math.round(k0.sign.c)} → ${Math.round(k1.sign.c)})`);
await page.keyboard.press('ArrowLeft'); await page.keyboard.press('ArrowLeft'); await page.waitForTimeout(100);
let k2 = await geo();
ok(Math.abs(k2.sign.c - (k0.sign.c - 20)) < 1.5, '← moves it left');
await page.keyboard.press('Alt+ArrowRight'); await page.waitForTimeout(100);
let k3 = await geo();
ok(Math.abs(k3.sign.w - k2.sign.w - 40) < 1.5 && Math.abs(k3.sign.c - k2.sign.c) <= 1, `Alt+→ makes it wider, both sides alike (${Math.round(k2.sign.w)} → ${Math.round(k3.sign.w)})`);
await page.keyboard.press('-'); await page.keyboard.press('-'); await page.waitForTimeout(100);
let k4 = await geo();
ok(Math.abs(k4.sign.w - (k3.sign.w - 80)) < 1.5 && Math.abs(k4.sign.c - k2.sign.c) <= 1, `− makes it narrower (${Math.round(k3.sign.w)} → ${Math.round(k4.sign.w)})`);
await page.waitForTimeout(500);
const kept = { ...store.band_place.marquee };
ok(Math.abs(kept.c - (k4.sign.c - k4.slot.l) / k4.slot.w) < 0.003 && Math.abs(kept.w - k4.sign.w / k4.slot.w) < 0.003, `the keys' changes are kept too (${JSON.stringify(kept)})`);

// Done: at the same fractions of the (wider) free space; a reload keeps it
await page.locator('.home-edit-link').click(); await page.waitForTimeout(400);
const at = (q) => ({ c: (q.sign.c - q.slot.l) / q.slot.w, w: q.sign.w / q.slot.w });
let d1 = await geo();
ok(Math.abs(at(d1).c - kept.c) < 0.003 && Math.abs(at(d1).w - kept.w) < 0.003 && inside(d1) && await page.locator('.home-band-widget > .band-edge').count() === 0, `after Done: where it was put, no edges (${at(d1).c.toFixed(3)}, ${at(d1).w.toFixed(3)})`);
await page.screenshot({ path: `${OUT}/band-place-done.png`, clip: { x: 0, y: 0, width: 1440, height: 90 } });
await page.reload(); await page.waitForTimeout(2500);
let r1 = await geo();
ok(Math.abs(r1.sign.c - d1.sign.c) <= 1 && Math.abs(r1.sign.w - d1.sign.w) <= 1, `a reload shows it in the same place (${Math.round(r1.sign.l)}–${Math.round(r1.sign.r)})`);

// Other window widths: in proportion, never over the date or the buttons
for (const width of [1100, 1920, 1440]) {
  await page.setViewportSize({ width, height: 900 }); await page.waitForTimeout(500);
  const q = await geo();
  ok(inside(q) && Math.abs(at(q).c - kept.c) < 0.01 && (Math.abs(at(q).w - kept.w) < 0.01 || q.sign.w < 175), `${width} px wide: in proportion (centre ${at(q).c.toFixed(3)}, width ${at(q).w.toFixed(3)}), between the date and the buttons`);
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(400);
  const e = await geo();
  ok(inside(e), `${width} px, Edit: not over the date or Tidy up (${Math.round(e.date.r)} ≤ ${Math.round(e.sign.l)}–${Math.round(e.sign.r)} ≤ ${Math.round(e.btn)})`);
  if (width === 1100) await page.screenshot({ path: `${OUT}/band-place-1100-edit.png`, clip: { x: 0, y: 0, width, height: 90 } });
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(300);
}
// Placed right up against the date, then made a narrower window: still clear of the date and the buttons
store.band_place = { marquee: { c: 0, w: 1 } };
await page.reload(); await page.waitForTimeout(2500);
for (const width of [1100, 1920]) {
  await page.setViewportSize({ width, height: 900 }); await page.waitForTimeout(400);
  const q = await geo();
  ok(inside(q) && (q.sign.w >= 160 || q.sign.w >= q.slot.w - 0.5), `a place at the very edge still fits at ${width} px (${Math.round(q.sign.l)}–${Math.round(q.sign.r)})`);
}
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await browser.close();
