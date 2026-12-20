// Logos's own settings decide what moves; the device's reduce-motion hint (battery saver, Remove animations) changes nothing.
// Every case runs in a browser that reports reduced motion. Calm: the Agents circles drift and the Agents/Groups panes slide.
// Motion Still: the circles hold still and the panes switch at once. Animations off: the panes switch at once
// while the circles still drift under Calm. Pages shown before any setting is known (sign-in, the first splash) follow the
// device and are not tested here (boot_logo.mjs).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
import { withPrefs } from '../prefs.mjs';
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });

const open = async (size, prefs, hint = 'reduce') => {
  const phone = size.width < 600;
  const ctx = await browser.newContext({ viewport: size, isMobile: phone, hasTouch: phone, deviceScaleFactor: 1, reducedMotion: hint });
  await withPrefs(ctx, { tips_seen: ['home', 'agents', 'agents.more', 'agents.3', 'agents.4', 'chat'], ...prefs });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(URL + '#/chat'); await page.waitForTimeout(2500);
  return { ctx, page, errs };
};
// How far each circle travels over ms: the largest distance between its first and later places.
const travel = (page, ms) => page.evaluate((span) => new Promise((res) => {
  const at = () => [...document.querySelectorAll('.void-field > .agent-mark .mark-top')].map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top]; });
  const a = at(); let far = 0; const t0 = performance.now();
  const loop = () => { const b = at(); for (let i = 0; i < a.length; i += 1) far = Math.max(far, Math.hypot(b[i][0] - a[i][0], b[i][1] - a[i][1])); if (performance.now() - t0 < span) requestAnimationFrame(loop); else res({ n: a.length, far }); };
  loop();
}), ms);
// Tap Groups and watch the track slide: how many positions it passes through.
const slide = (page) => page.evaluate(() => new Promise((res) => {
  const xs = new Set(), t0 = performance.now(); document.querySelector('.void-tab-groups').click();
  const loop = () => { xs.add(Math.round(new DOMMatrix(getComputedStyle(document.querySelector('.void-track')).transform).m41)); if (performance.now() - t0 < 400) requestAnimationFrame(loop); else res(xs.size); };
  loop();
}));

for (const [label, size] of [['phone', { width: 412, height: 915 }], ['desktop', { width: 1000, height: 800 }]]) {
  // Calm (the default), animations on, the device asking for less motion
  { const { ctx, page, errs } = await open(size, {});
    const t = await travel(page, 2500);
    ok(t.n >= 2 && t.far > 8, `${label}: the device asks for less motion, Calm: the circles drift (${t.far.toFixed(0)} px)`);
    ok(await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches), `${label}: (the browser does report reduced motion)`);
    const s = await slide(page);
    ok(s >= 4, `${label}: and the Agents / Groups panes slide (${s} positions)`);
    await page.screenshot({ path: `${OUT}/motion-decide-${label}-calm.png` });
    ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
    await ctx.close(); }
  // Full
  { const { ctx, page } = await open(size, { motion: 'full' });
    const t = await travel(page, 2500);
    ok(t.far > 8, `${label}: Full: the circles move (${t.far.toFixed(0)} px)`); await ctx.close(); }
  // Still: the circles hold, and the panes switch at once
  { const { ctx, page, errs } = await open(size, { motion: 'still' });
    const t = await travel(page, 2500);
    ok(t.n >= 2 && t.far < 1.5, `${label}: Still: nothing moves (${t.far.toFixed(1)} px)`);
    ok(await slide(page) <= 2, `${label}: Still: the panes switch at once (Still also ties the slide off)`);
    ok(errs.length === 0, `${label}: Still: no page errors`); await ctx.close(); }
  // Animations off: panes switch at once, circles still drift under Calm
  { const { ctx, page, errs } = await open(size, { animations: 'off' });
    ok(await slide(page) <= 2, `${label}: Animations off: the panes switch at once`);
    const t = await travel(page, 2500);
    ok(t.far > 8, `${label}: Animations off, Calm: the circles still drift (${t.far.toFixed(0)} px)`);
    ok(errs.length === 0, `${label}: Animations off: no page errors`); await ctx.close(); }
}
await browser.close();
