// Shaking the phone scatters the floating agents on the Agents screen: a strong reversal in the device's motion (not a single bump,
// a tilt or a walk) throws every free circle in its own direction at 500 to 1300 px/s, and the usual rules (bounces, knocks, easing
// back to the drift speed) take over. Not the circle recorded for, a down agent's, or any circle with motion Still or reduced motion,
// during a tip, or after leaving the page. Where the device must be asked first (iOS) it is asked once, on the first throw, never by a
// tap, and never again after a refusal. Motion events are synthetic (DeviceMotionEvent dispatched on window).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { clockOn, freeze, tick, untilTick } from '../clock.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });

// Input reaches the page on the browser's own clock: a touch call waits until the page has seen its event.
const touch = async (page, cdp, params) => { const n0 = await page.evaluate(() => window.__pe); await cdp.send('Input.dispatchTouchEvent', params);
  for (let i = 0; i < 200 && (await page.evaluate(() => window.__pe)) === n0; i += 1) await new Promise((r) => setTimeout(r, 5)); };
async function open({ perm = null, video = null, extra = 3 } = {}) {
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, permissions: ['microphone'], deviceScaleFactor: 1,
    ...(video ? { recordVideo: { dir: video, size: { width: 412, height: 915 } } } : {}) });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.addInitScript((perm) => {
    let seed = 20240607; Math.random = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed / 4294967296; };   // the same spread of directions every run
    window.__dm = 0; const add = window.addEventListener.bind(window), rem = window.removeEventListener.bind(window);
    window.addEventListener = (t, ...r) => { if (t === 'devicemotion') window.__dm += 1; return add(t, ...r); };
    window.removeEventListener = (t, ...r) => { if (t === 'devicemotion') window.__dm -= 1; return rem(t, ...r); };
    if (perm) { window.__asked = 0; DeviceMotionEvent.requestPermission = async () => { window.__asked += 1; return perm; }; }
  }, perm);
  const down = {};
  await page.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json();
    for (let i = 0; i < extra; i += 1) d.agents.push({ ...d.agents[1], name: `extra${i}`, display_name: `Extra ${i}`, matrix_id: `@extra${i}-agent:test` });
    for (const a of d.agents || []) { a.voice = true; a.running = down[a.name] !== 'off'; a.model_up = true; a.model_loaded = true; } await r.fulfill({ json: d }); });
  await page.route('**/api/v2/agents/*/voice?job=1', (r) => r.fulfill({ status: 202, json: { job: 'jobv' } }));
  await page.route('**/api/v2/agents/*/voice/jobv', (r) => r.fulfill({ json: { state: 'working' } }));
  await clockOn(page);
  await page.goto(`${BASE}/#/chat`); await new Promise((r) => setTimeout(r, 2800)); await freeze(page);
  await page.evaluate(() => { window.__pe = 0; for (const t of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel']) window.addEventListener(t, () => { window.__pe += 1; }, true); });
  await page.evaluate(() => { window.__pe = 0; for (const t of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel']) window.addEventListener(t, () => { window.__pe += 1; }, true); });
  const cdp = await ctx.newCDPSession(page);
  const hand = { swipe: async (x, y, dx, dy, ms = 66, steps = 3) => {
    await touch(page, cdp, { type: 'touchStart', touchPoints: [{ x, y, id: 1 }] });
    for (let i = 1; i <= steps; i += 1) { await touch(page, cdp, { type: 'touchMove', touchPoints: [{ x: x + dx * i / steps, y: y + dy * i / steps, id: 1 }] }); await page.waitForTimeout(ms / steps); }
    await touch(page, cdp, { type: 'touchEnd', touchPoints: [] }); } };
  return { ctx, page, errs, hand, down };
}
const sampleRaw = (page, ms) => page.evaluate((ms) => new Promise((res) => {
  const field = document.querySelector('.void-field'), els = [...field.querySelectorAll(':scope > .agent-mark')], out = [], t0 = performance.now();
  const f = () => { const fr = field.getBoundingClientRect();
    out.push({ t: performance.now() - t0, W: fr.width, H: fr.height, c: els.map((e) => { const t = e.querySelector('.mark-top'), r = t.getBoundingClientRect();
      return { n: e.dataset.agent, x: r.left + r.width / 2 - fr.left, y: r.top + r.height / 2 - fr.top, r: t.offsetWidth / 2 }; }) });
    if (performance.now() - t0 < ms) requestAnimationFrame(f); else res(out); };
  requestAnimationFrame(f);
}), ms);
const sample = async (page, ms) => { const p = sampleRaw(page, ms); await page.evaluate(() => 0); await tick(page, ms + 40); return p; };   // page time is stepped, not waited for
const contained = (fr) => fr.every((f) => f.c.every((c) => c.x - c.r >= -0.5 && c.y - c.r >= -0.5 && c.x + c.r <= f.W + 0.5 && c.y + c.r <= f.H + 0.5));
const apart = (fr, tol = 1.5) => fr.every((f) => f.c.every((a, i) => f.c.every((b, j) => j <= i || Math.hypot(a.x - b.x, a.y - b.y) >= a.r + b.r - tol)));
const worst = (fr) => { let ov = 0, out = 0; for (const f of fr) for (const [i, a] of f.c.entries()) { out = Math.max(out, -(a.x - a.r), -(a.y - a.r), a.x + a.r - f.W, a.y + a.r - f.H);
  for (const b of f.c.slice(i + 1)) ov = Math.max(ov, a.r + b.r - Math.hypot(a.x - b.x, a.y - b.y)); } return `overlap ${ov.toFixed(1)} px, outside ${out.toFixed(1)} px`; };
// Speed over a stretch (path length over time), steadier than a chord for a slow circle.
const pathSpeed = (fr, i, from, to) => { const k = fr.filter((f) => f.t >= from && f.t <= to); let s = 0; for (let q = 1; q < k.length; q += 1) s += Math.hypot(k[q].c[i].x - k[q - 1].c[i].x, k[q].c[i].y - k[q - 1].c[i].y); return k.length > 1 ? s / ((k.at(-1).t - k[0].t) / 1000) : 0; };
const speedAt = (fr, i, t) => { const a = fr.find((f) => f.t >= t - 60) || fr[0], b = [...fr].reverse().find((f) => f.t <= t + 60) || fr.at(-1);
  return b.t > a.t ? Math.hypot(b.c[i].x - a.c[i].x, b.c[i].y - a.c[i].y) / ((b.t - a.t) / 1000) : 0; };
const peak = (fr, i, from = 0, to = 1e9) => Math.max(...fr.filter((f) => f.t >= from && f.t <= to).map((f) => speedAt(fr, i, f.t)));
const moved = (fr, i) => Math.hypot(fr.at(-1).c[i].x - fr[0].c[i].x, fr.at(-1).c[i].y - fr[0].c[i].y);
const centre = (page, i) => page.evaluate((i) => { const e = document.querySelectorAll('.void-field > .agent-mark')[i].querySelector('.mark-top').getBoundingClientRect(); return { x: e.left + e.width / 2, y: e.top + e.height / 2 }; }, i);
const SHAKE = { n: 7, gap: 80, mag: 24 };
const bg = async (page, ms) => { const raw = sampleRaw(page, ms); await page.evaluate(() => 0); const t0 = await page.evaluate(() => performance.now());   // frames from now; call the result once what happens meanwhile is done
  return async () => { const used = (await page.evaluate(() => performance.now())) - t0; if (used < ms + 40) await tick(page, ms + 40 - used); return raw; }; };
// Events from the page itself, in order, `gap` ms apart: alternating strong pushes along x. kind: 'plain' (acceleration), 'gravity' (only with gravity).
const shake = async (page, o = {}) => { const { n, gap, mag, kind, axis } = { ...SHAKE, kind: 'plain', ...o };
  for (let i = 0; i < n; i += 1) {
    const sg = (i % 2 ? -1 : 1) * mag, v = axis === 'y' ? { x: 0, y: sg, z: 0 } : { x: sg, y: 0, z: 0 };
    await page.evaluate(([v, kind]) => window.dispatchEvent(new DeviceMotionEvent('devicemotion', kind === 'gravity'
      ? { acceleration: null, accelerationIncludingGravity: { x: v.x, y: v.y + 9.8, z: v.z }, interval: 16 } : { acceleration: v, accelerationIncludingGravity: { x: v.x, y: v.y + 9.8, z: 0 }, interval: 16 })), [v, kind]);
    if (i < n - 1) await tick(page, gap);
  } };
const events = async (page, list, gap = 16) => { for (let i = 0; i < list.length; i += 1) {
  await page.evaluate((e) => window.dispatchEvent(new DeviceMotionEvent('devicemotion', { ...e, interval: 16 })), list[i]); if (i < list.length - 1) await tick(page, gap); } };
const rest = (page) => events(page, [{ acceleration: null, accelerationIncludingGravity: { x: 0, y: 9.8, z: 0 } }]);
// A shake at 100 ms into a sampling run of `ms`; returns the frames.
const shaken = async (page, ms, o) => { const p = await bg(page, ms); await page.waitForTimeout(100); await shake(page, o); return p(); };
const maxSpeed = (fr, from = 0) => Math.max(...fr[0].c.map((_, i) => peak(fr, i, from)));
const drifts = async (page) => { const fr = await sample(page, 1500); return fr[0].c.map((_, i) => { let s = 0; for (let k = 1; k < fr.length; k += 1) s += Math.hypot(fr[k].c[i].x - fr[k - 1].c[i].x, fr[k].c[i].y - fr[k - 1].c[i].y); return s / ((fr.at(-1).t - fr[0].t) / 1000); }); };
const state = (page) => page.evaluate(() => ({ hash: location.hash, rec: document.querySelectorAll('.void-rec-dock .rec-bar:not([hidden])').length, recording: document.querySelectorAll('.void-field .agent-mark.recording').length }));

{
  const { ctx, page, errs, down } = await open();
  const names = await page.$$eval('.void-field > .agent-mark', (els) => els.map((e) => e.dataset.agent));
  ok(await page.evaluate(() => window.__dm) === 1, 'one devicemotion listener while the Agents page is open');
  await rest(page);
  const d0 = await drifts(page), n = names.length;

  // 1. A shake scatters every free circle; they settle; never outside the stage or overlapping
  const fr = await shaken(page, 8400), end = 100 + (SHAKE.n - 1) * SHAKE.gap;
  const pk = fr[0].c.map((_, i) => peak(fr, i, 100, end + 600));
  ok(pk.every((v, i) => v > 6 * d0[i] && v > 400 && v < 1700), `a shake throws every circle (${pk.map((v) => v.toFixed(0)).join(', ')} px/s against drift ${d0.map((v) => v.toFixed(0)).join(', ')})`);
  const dir = fr[0].c.map((_, i) => { const a = fr.find((f) => f.t >= 100 + 40), b = fr.find((f) => f.t >= 100 + 140); return Math.atan2(b.c[i].y - a.c[i].y, b.c[i].x - a.c[i].x); });
  const spread = Math.max(...dir.flatMap((a, i) => dir.map((b, j) => (j > i ? Math.abs(Math.atan2(Math.sin(a - b), Math.cos(a - b))) : 0))));
  ok(spread > Math.PI / 2, `in differing directions (widest gap ${(spread * 180 / Math.PI).toFixed(0)} degrees over ${n} circles)`);
  ok(contained(fr.filter((f) => f.t > 100)) && apart(fr.filter((f) => f.t > 100)), `${fr.length} frames: inside the stage, no overlap, after the shake`);
  const late = fr[0].c.map((_, i) => pathSpeed(fr, i, end + 5500, end + 6500));
  ok(late.every((v, i) => Math.abs(v - d0[i]) < d0[i] * 0.1 + 1), `each settles back to within 10% of its drift speed inside 6 s (${late.map((v) => v.toFixed(1)).join(', ')} vs ${d0.map((v) => v.toFixed(1)).join(', ')})`);
  ok(Math.max(...fr[0].c.map((_, i) => peak(fr, i, end + 5400))) < 40, 'and stays at drift afterwards');
  const st = await state(page);
  ok(st.rec === 0 && st.recording === 0 && st.hash === '#/chat', 'a shake records nothing and opens nothing');
  await page.screenshot({ path: `${OUT}/shake-after.png` });

  // 2. Not shakes: a single bump, a slow tilt, walking
  await page.waitForTimeout(300);
  let p = await bg(page, 2200); await page.waitForTimeout(100);
  await events(page, [{ acceleration: { x: 30, y: 0, z: 0 }, accelerationIncludingGravity: { x: 30, y: 9.8, z: 0 } }]);
  await events(page, [{ acceleration: { x: 0, y: 0, z: 0 }, accelerationIncludingGravity: { x: 0, y: 9.8, z: 0 } }]);
  let f2 = await p(); ok(maxSpeed(f2) < 40, `a single bump does not scatter (${maxSpeed(f2).toFixed(0)} px/s)`);
  p = await bg(page, 3000); await page.waitForTimeout(100);
  await events(page, Array.from({ length: 120 }, (_, k) => { const t = k / 60 * 1.2; return { acceleration: null, accelerationIncludingGravity: { x: 9.8 * Math.sin(t), y: 9.8 * Math.cos(t), z: 0 } }; }), 16);
  f2 = await p(); ok(maxSpeed(f2) < 40, `a slow tilt (gravity turning smoothly) does not scatter (${maxSpeed(f2).toFixed(0)} px/s)`);
  p = await bg(page, 3200); await page.waitForTimeout(100);
  await events(page, Array.from({ length: 60 }, (_, k) => { const a = 2 * Math.sin(k / 60 * 2 * Math.PI * 6); return { acceleration: { x: a, y: a / 2, z: a }, accelerationIncludingGravity: { x: a, y: 9.8 + a / 2, z: a } }; }), 50);
  f2 = await p(); ok(maxSpeed(f2) < 40, `a walking-like 2 m/s2 swing does not scatter (${maxSpeed(f2).toFixed(0)} px/s)`);
  p = await bg(page, 2200); await page.waitForTimeout(100);
  await events(page, [{ acceleration: { x: 30, y: 0, z: 0 } }, { acceleration: { x: 28, y: 0, z: 0 } }, { acceleration: { x: 33, y: 0, z: 0 } }], 200);
  f2 = await p(); ok(maxSpeed(f2) < 40, `strong readings the same way, 200 ms apart (not one push), do not scatter (${maxSpeed(f2).toFixed(0)} px/s)`);

  // 3. Only accelerationIncludingGravity (acceleration null): gravity is filtered out
  await rest(page); await page.waitForTimeout(100);
  const fg = await shaken(page, 2500, { kind: 'gravity' });
  ok(maxSpeed(fg, 100) > 400, `a shake with only accelerationIncludingGravity still scatters (${maxSpeed(fg, 100).toFixed(0)} px/s)`);
  await page.waitForTimeout(5000);

  // 3a. One hard jolt (a sustained push) scatters, the way loose things in a box would go: opposite to the acceleration
  const push = (v, n, k = 'plain') => Array.from({ length: n }, () => (k === 'plain' ? { acceleration: v, accelerationIncludingGravity: { x: v.x, y: v.y + 9.8, z: v.z } }
    : { acceleration: null, accelerationIncludingGravity: { x: v.x, y: v.y + 9.8, z: v.z } }));
  const calm = [{ acceleration: { x: 0, y: 0, z: 0 }, accelerationIncludingGravity: { x: 0, y: 9.8, z: 0 } }];
  const at = (fr, t) => fr.find((f) => f.t >= t) || fr.at(-1);
  const heading = (fr, from, to) => { const a = at(fr, from), b = at(fr, to); let x = 0, y = 0; fr[0].c.forEach((_, i) => { x += b.c[i].x - a.c[i].x; y += b.c[i].y - a.c[i].y; }); return [x, y]; };
  const within = ([x, y], [ex, ey], deg) => Math.acos((x * ex + y * ey) / ((Math.hypot(x, y) * Math.hypot(ex, ey)) || 1)) < deg * Math.PI / 180;
  const jolt = async (evs, ms = 1800, gap = 16, pre = []) => { const p = await bg(page, ms); await page.waitForTimeout(100); await events(page, pre, 16); const off = Math.max(pre.length - 1, 0) * 16;   // (a device streams: the gravity estimate is never left idle)
    await events(page, evs, gap); const fr = await p(); fr.off = off; return fr; };
  await page.waitForTimeout(5000); await rest(page);
  for (const [name, v, want, kind] of [['to the right', { x: 30, y: 0, z: 0 }, [-1, 0], 'plain'], ['upward', { x: 0, y: 30, z: 0 }, [0, 1], 'plain'], ['to the right, with gravity only', { x: 34, y: 0, z: 0 }, [-1, 0], 'gravity']]) {
    const fj = await jolt([...push(v, kind === 'gravity' ? 8 : 6, kind), ...calm], 2400, 16, kind === 'gravity' ? Array.from({ length: 20 }, () => ({ acceleration: null, accelerationIncludingGravity: { x: 0, y: 9.8, z: 0 } })) : []);
    const go = fj.findIndex((f, q) => q > 0 && f.c.some((c, i) => Math.hypot(c.x - fj[q - 1].c[i].x, c.y - fj[q - 1].c[i].y) / ((f.t - fj[q - 1].t) / 1000) > 250));   // the frame it takes off
    const hd = go > 0 ? heading(fj, fj[go - 1].t, fj[Math.min(go + 3, fj.length - 1)].t) : [0, 0];   // the first few frames of flight, before a wall can turn anyone
    ok(maxSpeed(fj, 100) > 400 && fj[0].c.every((_, i) => peak(fj, i, 100, 700) > 250) && within(hd, want, 60), `one hard jolt ${name} scatters every circle the other way (${maxSpeed(fj, 100).toFixed(0)} px/s, mean heading ${hd.map((v) => v.toFixed(0)).join(',')})`);
    ok(contained(fj) && apart(fj), `${fj.length} frames after the jolt: inside the stage, no overlap (${worst(fj)})`);
    await page.waitForTimeout(5500); await rest(page);
  }
  { const sp = await jolt([{ acceleration: { x: 36, y: 0, z: 0 } }, ...calm], 2200);
    ok(maxSpeed(sp) < 40, `a one-sample spike of the same strength does not scatter (${maxSpeed(sp).toFixed(0)} px/s)`); }
  { const sp = await jolt([{ acceleration: { x: 36, y: 0, z: 0 } }, { acceleration: { x: -36, y: 0, z: 0 } }, ...calm], 2200);
    ok(maxSpeed(sp) < 40, `a knock and its rebound, one sample each, do not scatter (${maxSpeed(sp).toFixed(0)} px/s)`); }
  { const sp = await jolt([...push({ x: 17, y: 0, z: 0 }, 14), ...calm], 2400);
    ok(maxSpeed(sp) < 40, `a sustained push under the threshold does not scatter (${maxSpeed(sp).toFixed(0)} px/s)`); }
  { const fj = await jolt([...push({ x: 20.5, y: 0, z: 0 }, 6), ...push({ x: -40, y: 0, z: 0 }, 8), ...calm], 1800);
    const slow = fj[0].c.every((_, i) => peak(fj, i, 100 + 700, 100 + 900) < 600);
    ok(maxSpeed(fj, 100) > 250 && slow, `a jolt and its rebound scatter once (the rebound's own kick would be 1300 px/s; peak after it ${Math.max(...fj[0].c.map((_, i) => peak(fj, i, 800, 1000))).toFixed(0)})`); }
  await page.waitForTimeout(3000); await rest(page);

  // 3b. Stronger shake, stronger kick; vertical shake works; repeated shaking keeps them flying
  const fw = await shaken(page, 1500, { mag: 14.5, n: 3 }), fs = await (async () => { await page.waitForTimeout(5500); return shaken(page, 1500, { mag: 45, n: 3 }); })();
  ok(maxSpeed(fs, 100) > maxSpeed(fw, 100) + 150, `a stronger shake kicks harder (${maxSpeed(fw, 100).toFixed(0)} then ${maxSpeed(fs, 100).toFixed(0)} px/s, cap 1300)`);
  ok(maxSpeed(fs, 100) <= 1650, `and nothing goes past the throw cap (${maxSpeed(fs, 100).toFixed(0)} px/s; a knock can pass a kick on, the cap is 1600)`);
  await page.waitForTimeout(5500);
  const fl = await shaken(page, 4200, { n: 40, gap: 80 });
  ok(fl[0].c.every((_, i) => peak(fl, i, 2500, 3300) > 300), 'shaking on keeps them flying');
  ok(contained(fl) && apart(fl), `${fl.length} frames of repeated shaking: inside the stage, no overlap (${worst(fl)})`);
  await page.waitForTimeout(5500);

  // 4. A recorded circle and a down agent are not thrown
  await page.evaluate((n) => document.querySelector(`.void-field > .agent-mark[data-agent="${n}"]`).classList.add('recording'), names[0]);
  const dn = (await page.$$eval('.void-field > .agent-mark', (els) => els.map((e) => e.dataset.agent)))[1];
  down[dn] = 'off';
  ok(await untilTick(page, () => page.evaluate(() => document.querySelectorAll('.void-field > .agent-mark')[1].className.match(/mood-(unplugged|off)/)), 15000), 'a down agent takes its mood');
  await page.waitForTimeout(1800);
  const f4 = await shaken(page, 1500);
  ok(moved(f4, 0) < 1 && moved(f4, 1) < 1 && maxSpeed(f4, 100) > 400, `the recorded circle (${moved(f4, 0).toFixed(1)} px) and the down agent (${moved(f4, 1).toFixed(1)} px) stay; the others fly (${maxSpeed(f4, 100).toFixed(0)} px/s)`);
  ok(contained(f4) && apart(f4), 'no overlap or escape');
  await page.evaluate(() => document.querySelector('.void-field > .agent-mark.recording').classList.remove('recording'));
  delete down[dn];
  await untilTick(page, () => page.evaluate(() => !document.querySelectorAll('.void-field > .agent-mark')[1].className.match(/mood-(unplugged|off)/)), 15000);
  await page.waitForTimeout(6000);

  // 5. A grabbed circle is not thrown by a shake (the hand holds it)
  const c0 = await centre(page, 2);
  const cdp = await ctx.newCDPSession(page);
  await touch(page, cdp, { type: 'touchStart', touchPoints: [{ x: c0.x, y: c0.y, id: 1 }] });
  for (let k = 1; k <= 4; k += 1) { await touch(page, cdp, { type: 'touchMove', touchPoints: [{ x: c0.x + 4 * k, y: c0.y + 6 * k, id: 1 }] }); await page.waitForTimeout(40); }
  const held = await page.evaluate(() => document.querySelectorAll('.void-field .agent-mark.grabbed').length);
  const f5 = await shaken(page, 1200);
  await touch(page, cdp, { type: 'touchEnd', touchPoints: [] });
  ok(held === 1 && Math.hypot(f5.at(-1).c[2].x - f5[0].c[2].x, f5.at(-1).c[2].y - f5[0].c[2].y) < 30, 'a circle held in a hand is not thrown');
  await page.waitForTimeout(6000);

  // 6. Nothing with motion Still, reduced motion, a tip
  for (const [what, on, off] of [
    ['motion Still', () => { document.documentElement.dataset.motion = 'still'; }, () => { document.documentElement.dataset.motion = 'calm'; }],
    ['a tip', () => document.documentElement.classList.add('tip-still'), () => document.documentElement.classList.remove('tip-still')]]) {
    await page.evaluate(on); await page.waitForTimeout(400);
    const f = await shaken(page, 1200);
    ok(f[0].c.every((_, i) => moved(f, i) < 1.5), `nothing moves in a shake during ${what} (${f[0].c.map((_, i) => moved(f, i).toFixed(1)).join(', ')} px)`);
    await page.evaluate(off); await page.waitForTimeout(500);
    const g = await sample(page, 800);
    ok(maxSpeed(g) < 60, `and none is thrown when ${what} ends (${maxSpeed(g).toFixed(0)} px/s)`);
  }
  await page.emulateMedia({ reducedMotion: 'reduce' }); await page.waitForTimeout(500);
  { const f = await shaken(page, 1200); ok(f[0].c.every((_, i) => moved(f, i) < 1.5), 'nothing moves in a shake with reduced motion'); }
  await page.emulateMedia({ reducedMotion: 'no-preference' }); await page.waitForTimeout(800);
  { const f = await shaken(page, 1200); ok(maxSpeed(f, 100) > 400, 'and a shake works again once it is lifted'); await page.waitForTimeout(5500); }

  // 7. Leaving the page: the listener goes, a shake does nothing and throws no errors; back again it works
  await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(900);
  ok(await page.evaluate(() => window.__dm) === 0, 'no devicemotion listener once the Agents page is left');
  await shake(page); await page.waitForTimeout(300);
  ok(errs.length === 0, `a shake away from the page throws no errors ${errs.join('|')}`);
  await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(2600);
  ok(await page.evaluate(() => window.__dm) === 1, 'one listener again on coming back (none left over)');
  await rest(page);
  { const f = await shaken(page, 1500); ok(maxSpeed(f, 100) > 400, 'and a shake works again'); }
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 9. Stress: eight circles, max-strength shakes and jolts one after another for 20 s of page time, every frame checked
{
  const { ctx, page, errs } = await open({ extra: 6 });
  const n = await page.locator('.void-field > .agent-mark').count();
  const p = await bg(page, 24000);   // (12 rounds of about 1.9 s: a little over 20 s of page time)
  const hard = (ax, ay, k = 6) => Array.from({ length: k }, () => ({ acceleration: { x: ax, y: ay, z: 0 } }));
  const aim = [[60, 0], [0, 60], [-60, 0], [0, -60], [45, 45], [-45, 45], [-45, -45], [45, -45]];   // jolts toward each wall and each corner, so everything is thrown into the same place
  for (let round = 0; round < 12; round += 1) {
    await shake(page, { n: 12, gap: 80, mag: 60, axis: round % 2 ? 'y' : 'x' });             // about 0.9 s
    for (let k = 0; k < 3; k += 1) {                                                        // then three hard jolts the same way, 300 ms apart
      await events(page, [...hard(aim[(round + 3) % 8][0], aim[(round + 3) % 8][1]), { acceleration: { x: 0, y: 0, z: 0 } }], 16);
      await tick(page, 300);
    }
  }
  const fr = await p();
  const r = fr[0].c[0].r, dt = 1 / 60, sub = Math.min(40, Math.ceil(1600 * dt / (r / 3)));
  ok(n === 8 && fr.length > 1000, `${n} circles over ${fr.length} frames (${(fr.at(-1).t / 1000).toFixed(1)} s of page time)`);
  ok(Math.max(...fr.flatMap((f, q) => (q ? f.c.map((c, i) => Math.hypot(c.x - fr[q - 1].c[i].x, c.y - fr[q - 1].c[i].y) / ((f.t - fr[q - 1].t) / 1000)) : [0]))) > 900, 'they fly at high speed in it');
  ok(contained(fr) && apart(fr), `no frame has a circle outside the stage or two overlapping by more than 1.5 px (${worst(fr)}; ${sub} sub-steps a frame at 1600 px/s, radius ${r.toFixed(0)} px)`);
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 8. Where the device asks first (iOS): never by a tap, once by the first throw, never again after a refusal
for (const [answer, runs] of [['denied', 2], ['granted', 1]]) {
  const { ctx, page, errs, hand } = await open({ perm: answer });
  const asked = () => page.evaluate(() => window.__asked);
  ok(await page.evaluate(() => window.__dm) === 1, `${answer}: one listener from the start (a device that needs leave sends nothing until given)`);
  const t = await centre(page, 1);
  await page.touchscreen.tap(t.x, t.y); await page.waitForTimeout(1200);
  ok(await asked() === 0, `${answer}: a tap (which records) does not ask`);
  await page.evaluate(() => document.querySelector('.void-rec-dock .rec-discard')?.click()); await page.waitForTimeout(600);
  await page.evaluate(() => document.querySelectorAll('.void-field .agent-mark.recording').forEach((e) => e.classList.remove('recording')));
  await page.waitForTimeout(2000);
  for (let r = 0; r < runs; r += 1) {
    const c = await centre(page, 0);
    await hand.swipe(c.x, c.y, -130, -80, 66, 3); await page.waitForTimeout(700);
    ok(await asked() === 1, `${answer}: throw ${r + 1}: asked ${await asked()} time(s) in all`);
  }
  await page.waitForTimeout(500);
  if (answer === 'denied') {
    ok(await page.evaluate(() => localStorage.getItem('logos.shake-denied')) === '1', 'denied: the refusal is kept');
    await page.reload(); await page.waitForTimeout(2800);
    const c = await centre(page, 0); await hand.swipe(c.x, c.y, 130, 80, 66, 3); await page.waitForTimeout(700);
    ok(await asked() === 0, 'denied: after a reload it never asks again');
  } else {
    ok(await page.evaluate(() => sessionStorage.getItem('logos.shake-asked')) === '1', 'granted: remembered for the session');
    await page.waitForTimeout(2500);
    const f = await shaken(page, 1500); ok(maxSpeed(f, 100) > 400, 'granted: a shake scatters');
  }
  ok(errs.length === 0, `${answer}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
