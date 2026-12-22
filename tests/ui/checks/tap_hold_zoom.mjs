// The Agents screen: a tap on an agent's circle records at once, but the recording strip and the red ring are shown only when
// a second tap (which opens the chat) can no longer come, 0.4 s on; until then the circle answers the tap with a small dip.
// Two quick taps never show the strip or the ring: the circle grows as its chat opens, and the recording is thrown away.
// With Still movement or Animations off the chat opens at once, with no growing. Watched frame by frame. Picture: $OUT/tap-zoom.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 800 }, permissions: ['microphone'] });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json(); for (const a of d.agents || []) a.voice = true; await r.fulfill({ json: d }); });
// What is on show, counted every frame since the last reset.
const watch = () => page.evaluate(() => {
  window.__seen = { bar: 0, ring: 0, zoom: 0, tapped: 0, listening: 0 };
  if (window.__watching) return; window.__watching = true;
  window.addEventListener('logos:listening', (e) => { if (e.detail.on) window.__seen.listening++; });
  const f = () => { const b = document.querySelector('.void-rec-dock .rec-bar:not([hidden])'), s = window.__seen;
    if (b && parseFloat(getComputedStyle(b).opacity) > 0.05) s.bar++;
    if (document.querySelector('.agent-mark.recording')) s.ring++;
    if (document.querySelector('.agent-mark.zoom-in')) s.zoom++;
    if (document.querySelector('.agent-mark.tapped')) s.tapped++;
    requestAnimationFrame(f); };
  f();
});
const seen = () => page.evaluate(() => window.__seen);
const open = async () => { await page.goto(BASE + '#/chat'); await page.waitForSelector('.void-field .agent-mark[data-href] .mark-glyph'); await page.waitForTimeout(1500); await watch();
  const g = await page.locator('.void-field .agent-mark[data-href] .mark-glyph').first().boundingBox(); return [g.x + g.width / 2, g.y + g.height / 2]; };

// 1. One tap.
let [x, y] = await open();
await page.mouse.click(x, y); await page.waitForTimeout(280);
let s = await seen();
ok(s.bar === 0 && s.ring === 0 && s.listening === 0, `one tap, 0.28 s on: no strip, no red ring, the list does not say listening yet (${JSON.stringify(s)})`);
ok(s.tapped > 0, 'the circle answers the tap at once');
ok(await page.evaluate(() => !!document.querySelector('.void-rec-dock .rec-bar:not([hidden])')), 'it is recording all the same (the strip is there, not seen)');
await page.waitForTimeout(700);
s = await seen();
ok(s.bar > 0 && s.ring > 0 && s.listening === 1 && page.url().endsWith('#/chat'), `1 s on: the strip and the ring show, the page stays (${JSON.stringify(s)})`);
ok(await page.evaluate(() => { const b = document.querySelector('.void-rec-dock .rec-bar:not([hidden])'); return parseFloat(getComputedStyle(b).opacity) > 0.95 && getComputedStyle(b).pointerEvents !== 'none' && !document.querySelector('.agent-mark.tapped'); }), 'the strip is whole and takes clicks');
await page.locator('.void-rec-dock .rec-discard').click(); await page.waitForTimeout(400);

// 2. Two quick taps.
[x, y] = await open();
const name = await page.locator('.void-field .agent-mark[data-href]').first().getAttribute('data-agent');
await page.mouse.click(x, y); await page.waitForTimeout(150); await page.mouse.click(x, y);
await page.waitForTimeout(110); await page.screenshot({ path: `${OUT}/tap-zoom.png` });
const mid = await page.evaluate(() => { const m = document.querySelector('.agent-mark.zoom-in .mark-top'); return m ? new DOMMatrix(getComputedStyle(m).transform).a : 0; });
await page.waitForTimeout(900);
s = await seen();
ok(page.url().endsWith(`#/chat/${name}`), `two quick taps open the agent's chat (${page.url()})`);
ok(s.bar === 0 && s.ring === 0 && s.listening === 0, `the strip and the ring never showed (${JSON.stringify(s)})`);
ok(s.zoom > 3 && mid > 1.1, `the circle grew as the chat opened (${s.zoom} frames, ${mid.toFixed(2)}x part way)`);

// 3. Still movement, then Animations off: at once, no growing. The device's own reduce-motion setting changes nothing.
for (const [what, set] of [['Still movement', ['motion', 'still']], ['Animations off', ['anim', 'off']]]) {
  [x, y] = await open();
  const was = await page.evaluate(([k, v]) => { const d = document.documentElement.dataset, old = d[k]; d[k] = v; return old; }, set);
  await page.mouse.click(x, y); await page.waitForTimeout(150); await page.mouse.click(x, y); await page.waitForTimeout(600);
  s = await seen();
  ok(page.url().endsWith(`#/chat/${name}`) && s.zoom === 0 && s.bar === 0 && s.ring === 0, `${what}: the chat opens with no growing, and still no strip (${JSON.stringify(s)})`);
  await page.evaluate(([k, v]) => { const d = document.documentElement.dataset; if (v === undefined) delete d[k]; else d[k] = v; }, [set[0], was]);
}
await page.emulateMedia({ reducedMotion: 'reduce' });
[x, y] = await open();
await page.mouse.click(x, y); await page.waitForTimeout(150); await page.mouse.click(x, y); await page.waitForTimeout(900);
s = await seen();
ok(page.url().endsWith(`#/chat/${name}`) && s.zoom > 3 && s.bar === 0, `the device asking for less motion changes nothing: the circle still grows (${JSON.stringify(s)})`);
ok(!errs.length, `no page errors (${errs.join('; ')})`);
await browser.close();
