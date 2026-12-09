// 9 Dec: Home and the Models page lay themselves out by the same rules (gateway/ui/board.js). A Home nobody arranged
// is laid out for the window it is in: its widgets in their own order, every row widened to the board's edge, nothing
// overlapping, Ask the whole width below everything; again when the window changes; and none of it is saved as an
// arrangement. Tidy up does the same for one that was arranged.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const puts = [];
await page.route('**/api/v2/prefs**', async (route) => { if (route.request().method() !== 'GET') { puts.push(route.request().postData() || ''); } return route.continue(); });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForSelector('.home-widgets [data-widget]'); await page.waitForTimeout(2500);
const look = () => page.evaluate(() => { const b = document.querySelector('.home-widgets'), br = b.getBoundingClientRect();
  const bx = [...b.children].filter((e) => e.dataset.widget && getComputedStyle(e).display !== 'none').map((e) => { const r = e.getBoundingClientRect(); return { id: e.dataset.widget, x: Math.round(r.left - br.left), y: Math.round(r.top - br.top), w: Math.round(r.width), h: Math.round(r.height) }; });
  const ragged = bx.filter((x) => x.x + x.w < br.width - 3 && !bx.some((y) => y !== x && y.x > x.x + x.w - 3 && y.x < x.x + x.w + 40 && y.y < x.y + x.h && y.y + y.h > x.y)).map((x) => x.id);
  const over = bx.filter((x) => bx.some((y) => y !== x && x.x < y.x + y.w - 2 && y.x < x.x + x.w - 2 && x.y < y.y + y.h - 2 && y.y < x.y + x.h - 2)).map((x) => x.id);
  const ask = bx.find((x) => x.id === 'ask'), lowest = Math.max(...bx.filter((x) => x.id !== 'ask').map((x) => x.y + x.h));
  return { board: Math.round(br.width), free: b.classList.contains('free'), ragged, over, cols: new Set(bx.map((x) => x.x)).size, ask: ask ? { ...ask, below: ask.y >= lowest - 2 } : null }; });
for (const w of [1280, 1920, 2560, 1500]) {
  await page.setViewportSize({ width: w, height: 1000 }); await page.waitForTimeout(1500);
  const g = await look();
  ok(g.free && g.ragged.length === 0 && g.over.length === 0, `${w}px, not arranged: every row is filled to the edge, nothing overlaps (${g.cols} columns; ragged: ${g.ragged.join(', ') || 'none'}; over: ${g.over.join(', ') || 'none'})`);
  if (g.ask) ok(g.ask.below && g.ask.w >= g.board - 2, `${w}px: Ask stays the whole width below everything (${g.ask.w} of ${g.board})`);
}
ok(!puts.some((p) => /widget_grid"?\s*:\s*\{\s*"/.test(p)), `nothing was saved as an arrangement (${puts.length} prefs kept)`);
await page.screenshot({ path: `${OUT}/home_fills.png`, fullPage: true });
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
