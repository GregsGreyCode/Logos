// The Agents screen on a computer: the recording strip (a tap on an agent's circle) is in the page's own room, right of the
// chats column, whole and on top, with the menu as icons or open, in a narrow window with a wide column too. It used to
// start 240 px in whatever was beside it: under the column (its bin hidden) or over it. Pictures: $OUT/rec-strip-{w}-{menu}.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
for (const [w, menu, cw] of [[1440, 'icons', 0], [1150, 'icons', 460], [1150, 'open', 460], [1440, 'open', 0]]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: 800 }, permissions: ['microphone'] });
  await ctx.addInitScript((m) => { try { localStorage.setItem('logos-side-menu', m); } catch (e) { /* none */ } }, menu);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json(); for (const a of d.agents || []) a.voice = true; await r.fulfill({ json: d }); });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat`); await page.waitForSelector('.void-field .agent-mark[data-href] .mark-glyph'); await page.waitForTimeout(1500);
  await page.evaluate(([m, v]) => { document.documentElement.classList.toggle('nav-icons', m === 'icons'); if (v) document.documentElement.style.setProperty('--chats-w', v + 'px'); }, [menu, cw]);
  await page.waitForTimeout(400);
  const g = await page.locator('.void-field .agent-mark[data-href] .mark-glyph').first().boundingBox();
  await page.mouse.click(g.x + g.width / 2, g.y + g.height / 2);
  await page.waitForSelector('.void-rec-dock .rec-bar:not([hidden])', { timeout: 8000 }).catch(() => {}); await page.waitForTimeout(500);
  const s = await page.evaluate(() => {
    const bar = document.querySelector('.void-rec-dock .rec-bar:not([hidden])'); if (!bar) return null;
    const r = bar.getBoundingClientRect(), col = document.getElementById('rooms-rail').getBoundingClientRect(), y = (r.top + r.bottom) / 2;
    const top = [r.left + 10, (r.left + r.right) / 2, r.right - 10].map((x) => !!document.elementFromPoint(x, y)?.closest('.rec-bar'));
    return { l: r.left, r: r.right, w: r.width, col: col.right, vw: innerWidth, top };
  });
  const tag = `${w} wide, menu ${menu}${cw ? `, column ${cw}` : ''}`;
  ok(!!s, `${tag}: a tap on an agent's circle shows the recording strip`);
  if (s) {
    ok(s.l >= s.col + 8 && s.r <= s.vw - 8, `${tag}: the strip is right of the chats column, on the screen (${Math.round(s.l)}–${Math.round(s.r)}, column ends ${Math.round(s.col)})`);
    ok(s.top.every(Boolean), `${tag}: nothing covers it, end to end`);
    ok(Math.abs((s.l + s.r) / 2 - (s.col + s.vw) / 2) <= 2 && s.w >= 300, `${tag}: in the middle of the page's room (${Math.round((s.l + s.r) / 2)} / ${Math.round((s.col + s.vw) / 2)}), ${Math.round(s.w)} wide`);
  }
  await page.screenshot({ path: `${OUT}/rec-strip-${w}-${menu}.png` });
  ok(!errs.length, `${tag}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
