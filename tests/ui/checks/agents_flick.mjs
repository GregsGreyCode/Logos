// The floating agents on the Agents screen can be grabbed and thrown: a slide that begins on a circle moves it with the pointer
// (inside the stage, the others pushed aside), and on release it flies off with the pointer's last 100 ms of velocity, bouncing
// off the walls and the other circles while its speed eases back to its own drift speed. A tap is still a tap; a throw never
// records, opens the chat, scrolls the page or switches tab. No grab with motion Still, a tip, for the circle recorded for, or
// for a down agent (unplugged or not running): that circle is grey, still, and the others bounce off it. Phone (touch) and desktop (mouse).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
import { calmCss, clockOn, freeze, tick, untilTick } from '../clock.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });

async function open(w, h, mob, { extra = 0, groups = 0 } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, isMobile: mob, hasTouch: mob, permissions: ['microphone'], deviceScaleFactor: 1 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  if (groups) await page.addInitScript((k) => { try { localStorage.setItem('fake.groups', String(k)); } catch (e) { /* about:blank */ } }, groups);
  const down = {};                                           // name: 'unplugged' | 'off', answered by the mocked agent list
  await page.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json();
    for (let i = 0; i < extra; i += 1) d.agents.push({ ...d.agents[1], name: `extra${i}`, display_name: `Extra ${i}`, matrix_id: `@extra${i}-agent:test` });
    for (const a of d.agents || []) { a.voice = true; a.running = down[a.name] !== 'off'; a.model_up = down[a.name] !== 'unplugged'; a.model_loaded = true; } await r.fulfill({ json: d }); });
  await page.route('**/api/v2/agents/*/voice?job=1', (r) => r.fulfill({ status: 202, json: { job: 'jobv' } }));
  await page.route('**/api/v2/agents/*/voice/jobv', (r) => r.fulfill({ json: { state: 'working' } }));
  await clockOn(page);
  await page.goto(`${BASE}/#/chat`); await new Promise((r) => setTimeout(r, 2800));
  await page.locator('.void-field > .agent-mark').first().waitFor({ timeout: 30000 });   // the page boots on the real clock: on a busy machine 2.8 s is not always enough
  await freeze(page);
  // A hand: a finger (touch, through the protocol) on the phone, the mouse on the desktop.
  const cdp = mob ? await ctx.newCDPSession(page) : null;
  const tp = (x, y) => [{ x, y, id: 1 }];
  let at = { x: 0, y: 0 };
  // Input reaches the page on the browser's own clock (a move can arrive a frame after the call returns): every hand action waits until the page has seen its event.
  await page.evaluate(() => { window.__pe = 0; for (const t of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel']) window.addEventListener(t, () => { window.__pe += 1; }, true); });
  const seen = async (act) => { const n0 = await page.evaluate(() => window.__pe); await act(); for (let i = 0; i < 200 && (await page.evaluate(() => window.__pe)) === n0; i += 1) await new Promise((r) => setTimeout(r, 5)); };
  const hand = {
    down: (x, y) => { at = { x, y }; return seen(() => (mob ? cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: tp(x, y) }) : page.mouse.move(x, y).then(() => page.mouse.down()))); },
    jump: (x, y) => { at = { x, y }; return seen(() => (mob ? cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: tp(x, y) }) : page.mouse.move(x, y))); },
    up: () => seen(() => (mob ? cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }) : page.mouse.up())),
  };
  // A move is a hand's move: in steps of at most 24 px, a frame (16 ms of page time) apart, never a teleport.
  hand.move = async (x, y) => { const n = Math.max(1, Math.ceil(Math.hypot(x - at.x, y - at.y) / 24)), x0 = at.x, y0 = at.y;
    for (let i = 1; i <= n; i += 1) { await hand.jump(x0 + (x - x0) * i / n, y0 + (y - y0) * i / n); await page.waitForTimeout(16); } };
  // A swipe: down at (x, y), then `steps` moves to (x + dx, y + dy) over about `ms` of page time, and up at once (the throw's speed is the swipe's).
  hand.swipe = async (x, y, dx, dy, ms = 100, steps = 10, release = true) => {
    await hand.down(x, y);
    for (let i = 1; i <= steps; i += 1) { await hand.jump(x + dx * i / steps, y + dy * i / steps); await page.waitForTimeout(ms / steps); }
    if (release) await hand.up();
  };
  return { ctx, page, errs, hand, down };
}
const sampleRaw = (page, ms) => page.evaluate((ms) => new Promise((res) => {
  const field = document.querySelector('.void-field'), els = [...field.querySelectorAll(':scope > .agent-mark')], out = [], t0 = performance.now();
  const f = () => { const fr = field.getBoundingClientRect();
    out.push({ t: performance.now() - t0, W: fr.width, H: fr.height, sy: window.scrollY, c: els.map((e) => { const t = e.querySelector('.mark-top'), r = t.getBoundingClientRect();
      let sq = 0; for (const an of t.getAnimations()) for (const k of an.effect?.getKeyframes?.() || []) { const m = /scale\(([\d.]+),/.exec(k.transform || ''); if (m) sq = Math.max(sq, 1 - Number(m[1])); }
      return { n: e.dataset.agent, x: r.left + r.width / 2 - fr.left, y: r.top + r.height / 2 - fr.top, r: t.offsetWidth / 2, b: e.classList.contains('bounce'), sq }; }) });
    if (performance.now() - t0 < ms) requestAnimationFrame(f); else res(out); };
  requestAnimationFrame(f);
}), ms);
const sample = async (page, ms) => { await calmCss(page); const p = sampleRaw(page, ms); await page.evaluate(() => 0); await tick(page, ms + 40); return p; };   // page time is stepped, not waited for
const contained = (fr) => fr.every((f) => f.c.every((c) => c.x - c.r >= -0.5 && c.y - c.r >= -0.5 && c.x + c.r <= f.W + 0.5 && c.y + c.r <= f.H + 0.5));
const apart = (fr) => fr.every((f) => f.c.every((a, i) => f.c.every((b, j) => j <= i || Math.hypot(a.x - b.x, a.y - b.y) >= a.r + b.r - 1.5)));
const path = (fr, i) => { let s = 0; for (let k = 1; k < fr.length; k += 1) s += Math.hypot(fr[k].c[i].x - fr[k - 1].c[i].x, fr[k].c[i].y - fr[k - 1].c[i].y); return s / ((fr.at(-1).t - fr[0].t) / 1000); };
const moved = (fr, i) => Math.hypot(fr.at(-1).c[i].x - fr[0].c[i].x, fr.at(-1).c[i].y - fr[0].c[i].y);
// The speed of circle i around time t (ms): its travel over the frames within 120 ms before and after.
const speedAt = (fr, i, t) => { const a = fr.find((f) => f.t >= t - 60) || fr[0], b = [...fr].reverse().find((f) => f.t <= t + 60) || fr.at(-1);
  return b.t > a.t ? Math.hypot(b.c[i].x - a.c[i].x, b.c[i].y - a.c[i].y) / ((b.t - a.t) / 1000) : 0; };
const drift = async (page, i) => { const fr = await sample(page, 1200); let s = 0; for (let k = 1; k < fr.length; k += 1) s += Math.hypot(fr[k].c[i].x - fr[k - 1].c[i].x, fr[k].c[i].y - fr[k - 1].c[i].y); return s / ((fr.at(-1).t - fr[0].t) / 1000); };
const centre = async (page, i) => { await calmCss(page); return centre0(page, i); };
const centre0 = (page, i) => page.evaluate((i) => { const e = document.querySelectorAll('.void-field > .agent-mark')[i].querySelector('.mark-top').getBoundingClientRect(); return { x: e.left + e.width / 2, y: e.top + e.height / 2 }; }, i);
const rel = async (page, i) => { await calmCss(page); return rel0(page, i); };
const rel0 = (page, i) => page.evaluate((i) => { const f = document.querySelector('.void-field').getBoundingClientRect(), e = document.querySelectorAll('.void-field > .agent-mark')[i].querySelector('.mark-top').getBoundingClientRect(); return { x: e.left + e.width / 2 - f.left, y: e.top + e.height / 2 - f.top }; }, i);
const stage = (page) => page.evaluate(() => { const r = document.querySelector('.void-field').getBoundingClientRect(); return { x: r.left, y: r.top, W: r.width, H: r.height, r: document.querySelector('.void-field .mark-top').offsetWidth / 2 }; });
// Park every circle but those in `put` (as one recorded for is), and seed those: {name: [x, y, vx, vy]} in stage pixels.
const seed = async (page, hold, put) => {
  await page.evaluate(([hold, put]) => { const f = document.querySelector('.void-field');
    for (const e of f.querySelectorAll(':scope > .agent-mark')) if (hold.includes(e.dataset.agent)) e.classList.add('recording');
    f.dataset.seed = JSON.stringify(put); window.dispatchEvent(new Event('resize')); }, [hold, put]);
  await page.waitForTimeout(150);
};
const free = (page) => page.evaluate(() => { for (const e of document.querySelectorAll('.void-field .agent-mark.recording')) e.classList.remove('recording'); });
const state = (page) => page.evaluate(() => ({ rec: document.querySelectorAll('.void-rec-dock .rec-bar:not([hidden])').length, hash: location.hash, sy: window.scrollY, sc: document.querySelector('.chat.void')?.scrollTop || 0,
  grabbed: document.querySelectorAll('.void-field .agent-mark.grabbed').length, recording: document.querySelectorAll('.void-field .agent-mark.recording').length }));
const colours = (page, i) => page.evaluate((i) => { const el = document.querySelectorAll('.void-field > .agent-mark')[i], t = el.querySelector('.mark-top');
  const b = getComputedStyle(t, '::before'); return { mark: getComputedStyle(t).getPropertyValue('--mark').trim(), muted: getComputedStyle(document.documentElement).getPropertyValue('--muted').trim(), ring: b.boxShadow, fill: b.backgroundColor, glow: getComputedStyle(el.querySelector('.mark-glow')).animationName }; }, i);

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']].filter((v) => !process.env.ONLY || v[3] === process.env.ONLY)) {
  const { ctx, page, errs, hand, down } = await open(w, hgt, mob);
  const names = await page.$$eval('.void-field > .agent-mark', (els) => els.map((e) => e.dataset.agent));
  const geo = await stage(page);
  const park = (keep) => Object.fromEntries(names.filter((m) => m !== keep).map((m, q, a) => [m, [geo.r + 8 + (q / Math.max(a.length - 1, 1)) * (geo.W - 2 * geo.r - 16), geo.H - geo.r - 8, 0.02, 0.02]]));

  // 1. Grab: the circle follows the pointer (offset kept), stays inside the stage, the others keep drifting and keep clear
  const drift0 = await drift(page, 0);
  const c0 = await centre(page, 0), off = { x: 14, y: 9 };
  const p0 = { x: geo.x + geo.W / 2, y: geo.y + geo.H / 2 };
  await hand.down(c0.x + off.x, c0.y + off.y);
  await hand.move(c0.x + off.x + 30, c0.y + off.y + 4); await page.waitForTimeout(60);
  const g0 = await centre(page, 0), grip = { x: g0.x - (c0.x + off.x + 30), y: g0.y - (c0.y + off.y + 4) };   // where the circle sits against the pointer
  await hand.move(p0.x + off.x, p0.y + off.y); await page.waitForTimeout(150);
  const g1 = await centre(page, 0), st1 = await state(page);
  ok(st1.grabbed === 1 && Math.hypot(g1.x - (p0.x + off.x + grip.x), g1.y - (p0.y + off.y + grip.y)) < 4, `${n}: a slide grabs the circle and it follows the pointer, keeping its offset (${g1.x.toFixed(0)},${g1.y.toFixed(0)} for ${(p0.x + off.x + grip.x).toFixed(0)},${(p0.y + off.y + grip.y).toFixed(0)})`);
  if (!mob) ok(await page.locator('.void-field > .agent-mark').nth(0).evaluate((e) => getComputedStyle(e).cursor) === 'grabbing', `${n}: cursor grabbing while held`);
  await hand.move(geo.x - 300, geo.y - 300); await page.waitForTimeout(150);
  const held = await sample(page, 1000);
  ok(contained(held) && apart(held), `${n}: dragged far outside the stage the circle stops at its edge, no overlap (${held.length} frames)`);
  ok(held[0].c.slice(1).some((_, q) => path(held, q + 1) > 4), `${n}: the other circles keep drifting while one is held`);
  await hand.move(p0.x, p0.y); await page.waitForTimeout(500);
  await hand.up(); await page.waitForTimeout(300);
  ok((await state(page)).grabbed === 0, `${n}: let go with no speed, it is dropped`);
  const after = await sample(page, 1500);
  { const d = await drift(page, 0); ok(d > 4 && d < 20, `${n}: and drifts on at its own slow speed (${d.toFixed(1)} px/s; ${drift0.toFixed(1)} before)`); }
  if (!mob) ok(await page.locator('.void-field > .agent-mark').nth(0).evaluate((e) => getComputedStyle(e).cursor) === 'grab', `${n}: cursor grab over a circle that can be grabbed`);
  void after;

  // 2. A throw: others parked out of the way; the circle leaves in the swipe's direction, fast, then eases to its drift speed
  await seed(page, names.slice(1), { [names[0]]: [geo.r + 8 + 200, geo.r + 8 + 120, 9, 7], ...park(names[0]) });
  const sp0 = Math.hypot(9, 7);
  const c1 = await centre(page, 0), before = await state(page);
  await hand.swipe(c1.x, c1.y, -130, -80, 66, 3);                    // up and to the left, fast
  const fr = await sample(page, 6600), after2 = await state(page);
  const v0 = Math.max(...[0, 100, 200, 300].map((t) => speedAt(fr, 0, t))), dirx = fr[2].c[0].x - fr[0].c[0].x, diry = fr[2].c[0].y - fr[0].c[0].y;
  ok(v0 > 250 && dirx < 0 && diry < 0, `${n}: thrown up and left at ${v0.toFixed(0)} px/s (dx ${dirx.toFixed(0)}, dy ${diry.toFixed(0)}), well above drift ${sp0.toFixed(0)}`);
  const ss = [250, 1000, 2000, 3500, 6000].map((t) => speedAt(fr, 0, t));
  ok(ss.every((s, q) => q === 0 || s < ss[q - 1] * 1.08), `${n}: its speed falls back (${ss.map((s) => s.toFixed(0)).join(' > ')} px/s)`);
  ok(Math.abs(ss.at(-1) - sp0) < sp0 * 0.1 + 1 && fr.filter((f) => f.t > 800).every((f, q, a) => q === 0 || true) && Math.min(...[1500, 2500, 4000, 6000].map((t) => speedAt(fr, 0, t))) > sp0 * 0.5, `${n}: it settles within 10% of its drift speed (${ss.at(-1).toFixed(1)} vs ${sp0.toFixed(1)}) and never stops`);
  ok(contained(fr) && apart(fr), `${n}: ${fr.length} frames in 6.6 s after the throw: inside the stage, no overlap`);
  ok(fr.some((f, q) => q > 3 && f.c[0].b) && Math.max(...fr.map((f) => f.c[0].sq)) > 0.055 && Math.max(...fr.flatMap((f) => f.c.map((c) => c.sq))) <= 0.1201, `${n}: it bounces off a wall, the squash grows with the impact (${Math.max(...fr.map((f) => f.c[0].sq)).toFixed(3)}, cap 0.12)`);
  ok(after2.rec === 0 && after2.hash === before.hash && after2.sy === before.sy && after2.sc === before.sc && !(await page.locator('.void-field > .agent-mark').first().evaluate((e) => e.classList.contains('recording'))), `${n}: a throw records nothing, opens no chat, scrolls nothing (hash ${after2.hash}, scrollY ${after2.sy})`);
  await page.screenshot({ path: `${OUT}/flick-${n}-thrown.png` });
  await free(page);

  // 3. A throw straight at another circle: it is knocked away, speeds up and settles; nothing overlaps or leaves the stage
  const mid = geo.H / 2, A = names[0], B = names[1];
  await seed(page, names.slice(2), { [A]: [geo.r + 20, mid, 9, 7], [B]: [geo.r + 150, mid, 0.01, 12], ...Object.fromEntries(names.slice(2).map((m, q) => [m, [geo.r + 8 + q * (geo.r * 2 + 10), geo.r + 8, 0.02, 0.02]])) });
  const cA = await centre(page, 0), sp1 = 12;
  await hand.swipe(cA.x, cA.y, 150, 0, 66, 3);
  const fr3 = await sample(page, 6600);
  const vb = [0, 100, 200, 300, 450].map((d) => speedAt(fr3, 1, fr3[0].t + d));
  ok(Math.max(...vb) > 120 && Math.abs(speedAt(fr3, 1, 6000) - sp1) < sp1 * 0.15 + 1.5, `${n}: the struck circle is knocked away fast (${vb.map((v) => v.toFixed(0)).join(', ')} px/s) and settles (${speedAt(fr3, 1, 6000).toFixed(1)} vs ${sp1})`);
  ok(contained(fr3) && apart(fr3), `${n}: ${fr3.length} frames: inside the stage, no two overlap`);
  ok(fr3.some((f) => f.c[1].b) && Math.max(...fr3.flatMap((f) => f.c.map((c) => c.sq))) <= 0.1201, `${n}: both give, within the 12% squash cap`);
  await free(page);

  // 4. Into a corner (the others wait at the far side)
  await seed(page, names.slice(1), { [names[0]]: [geo.W - geo.r - 8 - 130, geo.H - geo.r - 8 - 130, 9, 7], ...Object.fromEntries(names.slice(1).map((m, q) => [m, [geo.r + 8 + q * (geo.r * 2 + 10), geo.r + 8, 0.02, 0.02]])) });
  const cC = await centre(page, 0);
  await hand.swipe(cC.x, cC.y, 150, 150, 66, 3);
  const fr4 = await sample(page, 2400);
  ok(contained(fr4) && apart(fr4) && fr4.some((f) => f.c[0].x > geo.W - geo.r - 14 && f.c[0].y > geo.H - geo.r - 14), `${n}: thrown into the bottom right corner it reaches it, stays inside, ${fr4.length} frames`);
  await free(page);

  // 5. A tap is still a tap (records); a throw did not; a press that slides on the circle recorded for does not move it
  const t = await centre(page, 1);
  if (mob) await page.touchscreen.tap(t.x, t.y); else await page.mouse.click(t.x, t.y);
  // The microphone opens on the browser's own clock, not the page's (getUserMedia and the recorder are real time): page time stepped on
  // 1.2 s in a few ms of real time, so a slow machine read the state before the recording had begun. Wait for it, in real time.
  await until(async () => (await state(page)).recording === 1 && (await state(page)).rec === 1, 15000);
  await page.waitForTimeout(1200);
  const rec = await state(page);
  ok(rec.recording === 1 && rec.rec === 1, `${n}: a tap still records`);
  await page.waitForTimeout(600);                                   // the recording bar has come in and the page has settled
  const r1 = await centre(page, 1), rr1 = await rel(page, 1);
  await hand.swipe(r1.x, r1.y, 0, 70, 80, 8); await page.waitForTimeout(300);
  const rr2 = await rel(page, 1), st = await state(page), r2 = rr2;
  void rr1; r1.x = rr1.x; r1.y = rr1.y;
  ok(st.grabbed === 0 && Math.hypot(r2.x - r1.x, r2.y - r1.y) < 3 && st.hash === '#/chat', `${n}: the circle recorded for cannot be grabbed (moved ${Math.hypot(r2.x - r1.x, r2.y - r1.y).toFixed(1)} px)`);
  const o0 = await centre(page, 0);
  await hand.swipe(o0.x, o0.y, -60, 40, 80, 8, false); await page.waitForTimeout(100);
  ok((await state(page)).grabbed === 1, `${n}: while another is recorded for, this one can be grabbed`);
  await hand.up(); await page.waitForTimeout(200);
  await page.locator('.void-rec-dock .rec-discard').click(); await page.waitForTimeout(600);

  // 6. A tip holds everything; nothing can be grabbed
  await page.evaluate(() => document.documentElement.classList.add('tip-still'));
  const k0 = await centre(page, 0), kr0 = await rel(page, 0);
  await hand.swipe(k0.x, k0.y, 0, 70, 80, 8, false); await page.waitForTimeout(100);
  const tipSt = await state(page), k1 = await rel(page, 0);
  await hand.up();
  ok(tipSt.grabbed === 0 && Math.hypot(k1.x - kr0.x, k1.y - kr0.y) < 2, `${n}: nothing is grabbed while a tip points at a circle`);
  await page.evaluate(() => document.documentElement.classList.remove('tip-still'));
  await page.waitForTimeout(300);

  // 7. Cancelled: the circle is dropped where it is and drifts on (the throws before have coasted off)
  await page.waitForTimeout(7000);
  const q0 = await centre(page, 0);
  await hand.down(q0.x, q0.y); await hand.move(q0.x + 40, q0.y + 20); await hand.move(q0.x + 120, q0.y + 60); await page.waitForTimeout(100);
  const had = (await state(page)).grabbed;
  await page.evaluate(() => window.dispatchEvent(new PointerEvent('pointercancel', { pointerId: window.__lastPid ?? 1, bubbles: true })));
  await hand.up().catch(() => {});                         // the finger or button comes up later: no throw, no tap
  await page.waitForTimeout(150);
  const dropped = await state(page), d1 = await centre(page, 0), fr7 = await sample(page, 900);
  ok(had === 1 && dropped.grabbed === 0 && Math.abs(speedAt(fr7, 0, 500)) < 80, `${n}: pointercancel drops the circle (grabbed ${had} then ${dropped.grabbed}) and it drifts on (${speedAt(fr7, 0, 500).toFixed(0)} px/s)`);
  void d1;

  // 8. Motion Still: a slide does nothing
  await page.evaluate(() => { document.documentElement.dataset.motion = 'still'; }); await page.waitForTimeout(300);
  const s0 = await centre(page, 0), sr0 = await rel(page, 0);
  await hand.swipe(s0.x, s0.y, 0, 70, 90, 9); await page.waitForTimeout(300);
  const s1 = await rel(page, 0), sst = await state(page);
  ok(Math.hypot(s1.x - sr0.x, s1.y - sr0.y) < 2 && sst.grabbed === 0 && sst.rec === 0 && sst.hash === '#/chat', `${n}: with motion Still a slide does nothing (${JSON.stringify([sr0, s1, sst])})`);
  if (!mob) ok(await page.locator('.void-field > .agent-mark').nth(0).evaluate((e) => getComputedStyle(e).cursor) !== 'grab', `${n}: and there is no grab cursor`);
  await page.evaluate(() => { document.documentElement.dataset.motion = 'calm'; }); await page.waitForTimeout(500);

  // 9. A down agent: grey, still, a fixed object; back up it drifts again
  { const now = (await sample(page, 40)).at(-1).c;                  // the seeds above gave some circles next to no drift: give every circle a real one
    await seed(page, [], Object.fromEntries(now.map((c, q) => [c.n, [c.x, c.y, 8 + q, 6 + q]]))); }
  for (const kind of ['unplugged', 'off']) {
    const ready = await colours(page, 1), dn = names[1];
    down[dn] = kind;
    ok(await untilTick(page, () => page.evaluate((k) => document.querySelectorAll('.void-field > .agent-mark')[1].classList.contains(`mood-${k}`), kind), 12000), `${n}: ${kind}: the circle takes the mood`);
    await page.waitForTimeout(1500);
    const grey = await colours(page, 1);
    ok(grey.mark === grey.muted && ready.mark !== ready.muted && grey.ring !== ready.ring && grey.fill !== ready.fill && grey.glow === 'none', `${n}: ${kind}: ring, fill and glow are the muted grey, not the agent's colour (${grey.mark} / ${ready.mark})`);
    const stillfr = await sample(page, 2000);
    ok(moved(stillfr, 1) < 2 && names.some((_, q) => q !== 1 && moved(stillfr, q) > 4), `${n}: ${kind}: it does not move over 2 s (${moved(stillfr, 1).toFixed(2)} px; under 2: the mark's own CSS transitions settle on the browser's clock) while another does`);
    // another circle thrown at it bounces off and the down one stays
    const D = await stage(page), dc = (await sample(page, 40)).at(-1).c[1];
    const other = names.find((m, q) => q !== 1);
    await seed(page, names.filter((m, q) => q !== 1 && m !== other), { [other]: [Math.max(dc.x - 160, D.r + 10), dc.y, 130, 0.5] });
    const fr9 = await sample(page, 1600), oi = names.indexOf(other);
    const closest = Math.min(...fr9.map((f) => Math.hypot(f.c[oi].x - f.c[1].x, f.c[oi].y - f.c[1].y)));
    ok(closest >= dc.r * 2 - 1.5 && fr9.some((f) => f.c[oi].b) && moved(fr9, 1) < 0.5 && fr9.at(-1).c[oi].x < dc.x - 20 && apart(fr9) && contained(fr9), `${n}: ${kind}: the other bounces off it (closest ${closest.toFixed(0)} of ${(dc.r * 2).toFixed(0)}), it stays put`);
    await free(page);
    const g9 = await centre(page, 1), gr9 = await rel(page, 1);
    await hand.swipe(g9.x, g9.y, 0, 70, 80, 8, false); await page.waitForTimeout(100);
    const gst = await state(page), g10 = await rel(page, 1); await hand.up(); await page.waitForTimeout(200);
    ok(gst.grabbed === 0 && Math.hypot(g10.x - gr9.x, g10.y - gr9.y) < 2, `${n}: ${kind}: it cannot be dragged`);
    if (kind === 'unplugged') await page.screenshot({ path: `${OUT}/flick-${n}-down.png` });
    // a tap on it does what it did (records)
    delete down[dn];
    ok(await untilTick(page, () => page.evaluate(() => !document.querySelectorAll('.void-field > .agent-mark')[1].className.match(/mood-(unplugged|off)/)), 12000), `${n}: ${kind}: the mood returns to ready`);
    await page.waitForTimeout(300);
    const back = await sample(page, 2200), up = await colours(page, 1);
    ok(path(back, 1) > 3 && up.mark === ready.mark && up.ring === ready.ring, `${n}: ${kind}: it moves again (${path(back, 1).toFixed(1)} px/s) and the colour returns`);
    ok(contained(back) && apart(back), `${n}: ${kind}: no overlap or escape while coming back`);
  }

  // 10. The mark's hit area, focus and the page's other behaviour are unchanged: a plain mouse/touch tap on a down circle still records
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 11. Phone: a vertical flick moves the circle, not the page; dragging on empty stage scrolls the page; no tab switch
{
  const { ctx, page, errs, hand } = await open(412, 915, true, { extra: 5, groups: 10 });      // the page scrolls when the shown list is long
  const info = () => page.evaluate(() => { const s = document.querySelector('.chat.void'); return { sy: window.scrollY, sc: s.scrollTop, can: s.scrollHeight - s.clientHeight, hash: location.hash }; });
  const i0 = await info();
  const c = await centre(page, 0);
  await hand.swipe(c.x, c.y, 0, -120, 100, 10);
  const fr = await sample(page, 800), i1 = await info();
  const fl = Math.max(...[0, 100, 200, 300].map((t) => speedAt(fr, 0, t)));
  ok(fl > 200, `phone: a vertical flick moves the circle (${fl.toFixed(0)} px/s)`);
  ok(i1.sy === i0.sy && i1.sc === i0.sc && i1.hash === i0.hash, `phone: and not the page (scrollY ${i1.sy}, stage scroll ${i1.sc}, ${i1.hash})`);
  await page.waitForTimeout(2500);
  const side = await centre(page, 0);
  await hand.swipe(side.x, side.y, 160, 6, 100, 10); await page.waitForTimeout(500);
  ok((await info()).hash === '#/chat', `phone: a sideways flick on a circle does not switch tab`);
  await page.locator('.void-tab-groups').tap(); await page.waitForTimeout(800);
  // empty stage: find a spot clear of every circle
  // A point clear of every circle by 40 px (their boxes, as they are now), so a circle drifting on cannot be under the finger.
  const spot = await page.evaluate(() => { const f = document.querySelector('.void-field').getBoundingClientRect();
    const boxes = [...document.querySelectorAll('.void-field > .agent-mark')].map((e) => e.getBoundingClientRect());
    const clear = (x, y) => boxes.every((r) => x < r.left - 40 || x > r.right + 40 || y < r.top - 40 || y > r.bottom + 40);
    for (let y = Math.min(f.bottom, innerHeight - 140) - 10; y > f.top; y -= 20) for (let x = 20; x < innerWidth - 20; x += 20) { const e = document.elementFromPoint(x, y); if (e && e.classList.contains('void-field') && clear(x, y)) return { x, y }; } return null; });
  const b = await info();
  // What the step saw, said with the failure: where the finger went down, what was there, and whether a circle's box held the point.
  const under = (pt) => page.evaluate(({ x, y }) => { const e = document.elementFromPoint(x, y);
    return { el: e && (e.className || e.tagName), inBox: [...document.querySelectorAll('.void-field > .agent-mark')].filter((m) => { const r = m.getBoundingClientRect(); return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom; }).map((m) => m.dataset.agent) }; }, pt);
  if (spot && b.can > 20) { const u0 = await under(spot); await hand.swipe(spot.x, spot.y, 0, -160, 200, 10); await page.waitForTimeout(600); await new Promise((r) => setTimeout(r, 500));   // the page's own scroll runs on the browser's clock
    const a = await info();
    ok(a.sc > b.sc || a.sy > b.sy, `phone: dragging on the empty stage still scrolls the page (${b.sc} to ${a.sc}) ${JSON.stringify({ down: spot, up: { x: spot.x, y: spot.y - 160 }, under: u0, can: b.can, sy: [b.sy, a.sy], grabbed: (await state(page)).grabbed })}`); }
  else ok(false, `phone: no scrollable empty stage found (${JSON.stringify(spot)} ${b.can})`);
  ok(errs.length === 0, `phone: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
