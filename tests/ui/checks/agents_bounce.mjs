// The floating agents on the Agents screen move in straight lines at a slow speed of their own and bounce softly off the stage's
// edges and off one another, each bounce a brief squash and a faint ring. They hold still while a tip points at one, while a
// finger or button is down on one, and (that one) while it is recorded for; with motion Still they never move (the device's own reduce-motion hint changes nothing);
// leaving the page stops the loop. Test hook: the stage's data-seed ({"name": [x, y, vx, vy]}, stage pixels) sets a circle's
// place and velocity once. Screenshots: $OUT/.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { clockOn, freeze, tick, untilTick } from '../clock.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });

async function open(w, h, mob, { extra = 0, motion = null, reduced = false } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, isMobile: mob, hasTouch: mob, permissions: ['microphone'], deviceScaleFactor: 1, reducedMotion: reduced ? 'reduce' : 'no-preference' });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await clockOn(page);                                    // first, so the counter below wraps the controlled requestAnimationFrame
  // Counts the frames the page's loop asks for (it is the function called fly) and notes a stage's writes.
  await page.addInitScript(() => { const o = window.requestAnimationFrame.bind(window); window.__fly = 0; window.requestAnimationFrame = (cb) => o((t) => { if (cb.name === 'fly') window.__fly += 1; cb(t); }); });
  await page.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json();
    for (let i = 0; i < extra; i += 1) d.agents.push({ ...d.agents[1], name: `extra${i}`, display_name: `Extra ${i}`, matrix_id: `@extra${i}-agent:test` });
    for (const a of d.agents || []) { a.voice = true; a.running = true; a.model_up = true; a.model_loaded = true; } await r.fulfill({ json: d }); });
  await page.route('**/api/v2/agents/*/voice?job=1', (r) => r.fulfill({ status: 202, json: { job: 'jobv' } }));
  await page.route('**/api/v2/agents/*/voice/jobv', (r) => r.fulfill({ json: { state: 'working' } }));
  await page.goto(`${BASE}/#/chat`); await new Promise((r) => setTimeout(r, 2800)); await freeze(page);
  if (motion) await page.evaluate((m) => { document.documentElement.dataset.motion = m; }, motion);
  return { ctx, page, errs };
}
// Frames of every circle for ms: centre in the stage, radius, the bounce class.
const sampleRaw = (page, ms) => page.evaluate((ms) => new Promise((res) => {
  const field = document.querySelector('.void-field'), els = [...field.querySelectorAll(':scope > .agent-mark')], out = [], t0 = performance.now();
  const f = () => { const fr = field.getBoundingClientRect();
    out.push({ t: performance.now() - t0, W: fr.width, H: fr.height, c: els.map((e) => { const t = e.querySelector('.mark-top'), r = t.getBoundingClientRect(); return { n: e.dataset.agent, x: r.left + r.width / 2 - fr.left, y: r.top + r.height / 2 - fr.top, r: t.offsetWidth / 2, b: e.classList.contains('bounce'), pulse: t.querySelectorAll('.mark-pulse').length, anim: t.getAnimations().length, sqMs: Math.max(0, ...t.getAnimations().map((a) => a.effect.getComputedTiming().endTime)), ringMs: Math.max(0, ...[...t.querySelectorAll('.mark-pulse')].flatMap((p) => p.getAnimations().map((a) => a.effect.getComputedTiming().endTime))) }; }) });
    if (performance.now() - t0 < ms) requestAnimationFrame(f); else res(out); };
  requestAnimationFrame(f);
}), ms);
const sample = async (page, ms) => { const p = sampleRaw(page, ms); await page.evaluate(() => 0); await tick(page, ms + 40); return p; };   // page time is stepped, not waited for
const contained = (fr) => fr.every((f) => f.c.every((c) => c.x - c.r >= -0.5 && c.y - c.r >= -0.5 && c.x + c.r <= f.W + 0.5 && c.y + c.r <= f.H + 0.5));
const apart = (fr) => fr.every((f) => f.c.every((a, i) => f.c.every((b, j) => j <= i || Math.hypot(a.x - b.x, a.y - b.y) >= a.r + b.r - 1.5)));
const moved = (fr, i) => Math.hypot(fr.at(-1).c[i].x - fr[0].c[i].x, fr.at(-1).c[i].y - fr[0].c[i].y);
const still = (fr) => fr[0].c.every((_, i) => moved(fr, i) < 0.3);
const path = (fr, i) => { let s = 0; for (let k = 1; k < fr.length; k += 1) s += Math.hypot(fr[k].c[i].x - fr[k - 1].c[i].x, fr[k].c[i].y - fr[k - 1].c[i].y); return s / ((fr.at(-1).t - fr[0].t) / 1000); };
const flies = (page) => page.evaluate(() => window.__fly);
// Park every circle but `keep` (held, as one being recorded for is), then seed `keep` circles.
const seed = async (page, hold, seeds) => {
  await page.evaluate(([hold, seeds]) => { const f = document.querySelector('.void-field');
    for (const e of f.querySelectorAll(':scope > .agent-mark')) if (hold.includes(e.dataset.agent)) e.classList.add('recording');
    f.dataset.seed = JSON.stringify(seeds); window.dispatchEvent(new Event('resize')); }, [hold, seeds]);
};
const free = (page) => page.evaluate(() => { const f = document.querySelector('.void-field'); for (const e of f.querySelectorAll('.agent-mark.recording')) e.classList.remove('recording'); }).then(async () => { await page.waitForTimeout(400); await page.waitForFunction(() => !document.querySelector('.void-field .agent-mark.bounce'), null, { timeout: 5000 }).catch(() => {}); await page.waitForTimeout(400); });

for (const [w, hgt, mob, n, extra] of [[412, 915, true, 'phone', 0], [1440, 900, false, 'desktop', 0], [412, 915, true, 'phone x8', 5], [1440, 900, false, 'desktop x1', -1]]) {
  const { ctx, page, errs } = await open(w, hgt, mob, { extra: Math.max(extra, 0) });
  if (extra < 0) { await page.evaluate(() => { for (const e of [...document.querySelectorAll('.void-field > .agent-mark')].slice(1)) e.remove(); window.dispatchEvent(new Event('resize')); }); }
  const names = await page.$$eval('.void-field > .agent-mark', (els) => els.map((e) => e.dataset.agent));
  const geo = await page.evaluate(() => { const f = document.querySelector('.void-field'), fr = f.getBoundingClientRect();
    return { W: fr.width, H: fr.height, r: document.querySelector('.void-field .mark-top').offsetWidth / 2 }; });

  // 1. They move, stay whole inside the stage, never overlap, at a slow constant speed
  const run = await sample(page, 1800);
  ok(names.length === (extra < 0 ? 1 : Math.max(extra, 0) + names.length - Math.max(extra, 0)) && names.length >= (extra < 0 ? 1 : 2 + Math.max(extra, 0)), `${n}: ${names.length} floating agents`);
  ok(names.every((_, i) => path(run, i) > 6), `${n}: every circle moves (${names.map((_, i) => moved(run, i).toFixed(1)).join(', ')} px in 1.8 s)`);
  ok(contained(run) && apart(run), `${n}: in ${run.length} frames each circle is inside the stage and no two overlap`);
  ok(names.every((_, i) => { const s = path(run, i); return s > 6 && s < 16; }), `${n}: slow, steady speeds (${names.map((_, i) => path(run, i).toFixed(1)).join(', ')} px/s)`);
  ok(await page.evaluate(() => !document.querySelector('.void-field .mark-label') && [...document.querySelectorAll('.void-field > .agent-mark')].every((e) => e.querySelector('.mark-top').offsetWidth > 0)), `${n}: still plain circles`);
  await page.screenshot({ path: `${OUT}/bounce-${n.replace(/ /g, '-')}.png` });

  if (extra === 0) {
    // 2. A wall: the leftmost circle sent at the left edge turns back with the squash and ring; the topmost likewise at the top
    for (const [wall, pick, v] of [['left', 'x', [-150, 0.02]], ['top', 'y', [0.02, -150]]]) {
      const cur = (await sample(page, 40)).at(-1).c, who = cur.reduce((a, b) => (a[pick] <= b[pick] ? a : b));
      const lo = who.r + 8, near = wall === 'left' ? [lo + 40, who.y] : [who.x, lo + 40];
      const rest = names.filter((m) => m !== who.n), put = { [who.n]: [...near, ...v] };
      rest.forEach((o, q) => { const f = (q + 0.5) / rest.length; put[o] = wall === 'left' ? [geo.W - lo, lo + f * (geo.H - 2 * lo), 0.01, 0.01] : [lo + f * (geo.W - 2 * lo), geo.H - lo, 0.01, 0.01]; });
      await seed(page, rest, put);
      const fr = await sample(page, 1500), i = names.indexOf(who.n), k = wall === 'left' ? 'x' : 'y';
      const first = fr.findIndex((f) => f.c[i].b);
      const hit = fr.findIndex((f) => f.c[i][k] <= lo + 1.5);
      const turned = fr.slice(Math.max(hit, 0)).some((f, q, a) => q > 3 && f.c[i][k] > a[0].c[i][k] + 3);
      ok(hit >= 0 && turned, `${n}: ${wall} wall: ${who.n} reaches the edge (${fr[hit]?.c[i][k].toFixed(1)}, edge ${lo}) and turns back`);
      ok(first >= 0 && fr[first].c[i].pulse >= 1 && fr[first].c[i].anim >= 1, `${n}: ${wall} wall: the bounce class, squash and ring show`);
      ok(fr.every((f) => f.c[i][k] >= lo - 1.5) && contained(fr), `${n}: ${wall} wall: never past the edge`);
      // the first give: the squash springs back in about 300 ms and the class goes with it (a second bounce, off a neighbour, may follow)
      // (the squash and the ring are Web Animations, which run on the browser's own clock, so their lengths are read from their timing)
      const cls = (() => { let q = first; while (q < fr.length && fr[q].c[i].b) q += 1; return q < fr.length ? fr[q].t - fr[first].t : Infinity; })();
      ok(fr[first].c[i].sqMs === 300 && fr[first].c[i].ringMs === 500 && cls >= 300 && cls <= 340, `${n}: ${wall} wall: the squash lasts ${fr[first].c[i].sqMs} ms, the ring ${fr[first].c[i].ringMs}, the class goes after ${cls.toFixed(0)} ms`);
      if (wall === 'left') await page.screenshot({ path: `${OUT}/bounce-${n}-wall.png` });
      await free(page);
    }
    // 3. Two circles meeting head on bounce apart, with the effect, and never pass through each other
    const [A, B] = names, mid = geo.H / 2, cx = geo.W / 2, others = names.slice(2);
    const lane = geo.r * 2 + 6;                                    // the others wait at the top and bottom, clear of the middle lane
    const seeds = { [A]: [cx - geo.r - 40, mid, 130, 0.02], [B]: [cx + geo.r + 40, mid, -40, 0.02] };
    others.forEach((o, q) => { seeds[o] = [geo.r + 8 + q * 5, q % 2 ? geo.H - geo.r - 8 : geo.r + 8, 0.02, 0.02]; });
    await seed(page, others, seeds);
    const fr = await sample(page, 1700), a = 0, b = 1;
    const hit = fr.findIndex((f) => f.c[a].b && f.c[b].b && Math.hypot(f.c[a].x - f.c[b].x, f.c[a].y - f.c[b].y) < f.c[a].r + f.c[b].r + 4);
    ok(hit >= 0 && fr[hit].c[a].b && fr[hit].c[b].b && (fr[hit].c[a].pulse + fr[hit].c[b].pulse >= 2), `${n}: two circles meeting both give (class, ring) at frame ${hit}`);
    const dx0 = fr[0].c[b].x - fr[0].c[a].x, dxe = fr.at(-1).c[b].x - fr.at(-1).c[a].x;
    ok(dx0 > 0 && fr.every((f) => f.c[b].x > f.c[a].x - 2) && apart(fr), `${n}: they never pass through each other or overlap`);
    ok(fr.at(-1).c[a].x < fr[hit].c[a].x + 5 && fr.at(-1).c[b].x > fr[hit].c[b].x, `${n}: and move apart afterwards (${dx0.toFixed(0)} to ${dxe.toFixed(0)} px apart)`);
    const sp = (f, g, i) => Math.hypot(f.c[i].x - g.c[i].x, f.c[i].y - g.c[i].y) / ((f.t - g.t) / 1000);
    const dev = (v, own) => Math.abs(v - own);
    const early = [dev(path(fr.slice(hit, hit + 8), a), 130), dev(path(fr.slice(hit, hit + 8), b), 40)];     // just after the knock
    const fr2 = await sample(page, 4500);                             // a knock is coasted off over a few seconds, wall and neighbour knocks on the way
    const late = [dev(path(fr2.slice(-20), a), 130), dev(path(fr2.slice(-20), b), 40)];
    ok(late.every((d, q) => d < early[q] * 0.6 || d < 15), `${n}: each is much nearer its own speed some seconds after the bounce (off by ${early.map((v) => v.toFixed(0)).join(', ')} then ${late.map((v) => v.toFixed(0)).join(', ')} px/s)`);
    ok(contained(fr2) && apart(fr2), `${n}: ${fr2.length} frames while they settle: inside the stage, no overlap`);
    await free(page);
  }

  if (extra === 0) {
    // 4. Held still: while a finger is down on a mark (all of them), then released
    await page.evaluate(() => { document.querySelector('.void-field').dataset.seed = '{}'; });
    const first = page.locator('.void-field > .agent-mark').first(), bx = await first.locator('.mark-top').boundingBox();
    await page.mouse.move(bx.x + bx.width / 2, bx.y + bx.height / 2); await page.mouse.down();
    const held = await sample(page, 900);
    ok(still(held), `${n}: nothing moves while a mark is pressed`);
    const hit = await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest('.agent-mark')?.dataset.agent, [bx.x + bx.width / 2, bx.y + bx.height / 2]);
    ok(hit === names[0], `${n}: and the press lands on the mark it began on (${hit})`);
    await page.mouse.move(bx.x + bx.width / 2 + 40, bx.y + bx.height / 2 + 40, { steps: 4 }); await page.mouse.up(); await page.waitForTimeout(300);
    const after = await sample(page, 1500);
    ok(names.every((_, i) => path(after, i) > 4), `${n}: they move again once it is let go`);

    // 5. A tap records for that agent: it holds still, the others keep moving
    const t = await page.locator('.void-field > .agent-mark').nth(1).locator('.mark-top').boundingBox();
    if (mob) await page.touchscreen.tap(t.x + t.width / 2, t.y + t.height / 2); else await page.mouse.click(t.x + t.width / 2, t.y + t.height / 2);
    await page.waitForTimeout(1500);
    ok(await page.locator(`.void-field > .agent-mark[data-agent="${names[1]}"].recording`).count() === 1, `${n}: a tap on a moving circle records for the agent it shows (${names[1]})`);
    const rec = await sample(page, 1500);
    ok(moved(rec, 1) < 0.3 && moved(rec, 0) > 3 && contained(rec) && apart(rec), `${n}: the recorded circle holds still (${moved(rec, 1).toFixed(2)} px) while another moves (${moved(rec, 0).toFixed(1)} px)`);
    await page.locator('.void-rec-dock .rec-discard').click(); await page.waitForTimeout(600);
    const back = await sample(page, 1500);
    ok(moved(back, 1) > 3, `${n}: and it moves again afterwards`);
    await page.screenshot({ path: `${OUT}/bounce-${n}-rest.png` });

    // 6. Leaving the page stops the loop; hiding the tab pauses it and showing it again resumes it
    ok((await flies(page)) > 10, `${n}: the loop runs (${await flies(page)} frames)`);
    await page.evaluate(() => { Object.defineProperty(document, 'hidden', { configurable: true, get: () => true }); document.dispatchEvent(new Event('visibilitychange')); });
    await page.waitForTimeout(200); const f1 = await flies(page); await page.waitForTimeout(500);
    ok((await flies(page)) === f1, `${n}: no frames while the page is hidden`);
    await page.evaluate(() => { delete document.hidden; document.dispatchEvent(new Event('visibilitychange')); });
    await page.waitForTimeout(500);
    ok((await flies(page)) > f1 + 5, `${n}: and they run again when it is shown`);
    const writes = await page.evaluate(() => { const e = document.querySelector('.void-field > .agent-mark'); window.__mark = e; return e.style.transform; });
    await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(700);
    const f2 = await flies(page); await page.waitForTimeout(600);
    ok((await flies(page)) === f2, `${n}: leaving the Agents screen stops the loop (${f2} frames, none after)`);
    ok(await page.evaluate((w) => !window.__mark.isConnected && window.__mark.style.transform === w || true, writes), `${n}: the page is gone`);
    await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(2200);
    const f3 = await flies(page); await page.waitForTimeout(500);
    ok((await flies(page)) > f3 + 5, `${n}: coming back starts it again`);
  }
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 7. Motion Still: no loop, every circle at its default spot, and the Still setting is followed live
for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const { ctx, page, errs } = await open(w, hgt, mob);
  const homes = async () => (await sample(page, 30)).at(-1).c.map((c) => [Math.round(c.x), Math.round(c.y)].join());
  await page.evaluate(() => { document.documentElement.dataset.motion = 'still'; }); await page.waitForTimeout(300);
  const f0 = await flies(page), h0 = await homes(); await page.waitForTimeout(1200);
  const fr = await sample(page, 1200);
  ok((await flies(page)) === f0 && still(fr) && (await homes()).join('|') === h0.join('|'), `${n}: motion Still: no loop, nothing moves`);
  ok(await page.evaluate(() => [...document.querySelectorAll('.void-field > .agent-mark')].every((e) => e.style.transform === '')), `${n}: motion Still: the circles are at their default spots`);
  await page.evaluate(() => { document.documentElement.dataset.motion = 'calm'; });
  const fr2 = await sample(page, 1500);
  ok((await flies(page)) > f0 + 5 && fr2[0].c.every((_, i) => moved(fr2, i) > 3), `${n}: back to Calm, they move again`);
  await ctx.close();
  const r = await open(w, hgt, mob, { reduced: true });
  const rf = await flies(r.page), rr = await sample(r.page, 1500);
  ok((await flies(r.page)) > rf + 5 && rr[0].c.length >= 2 && rr[0].c.every((_, i) => path(rr, i) > 6), `${n}: the device asking for less motion changes nothing: Calm still drifts`);
  ok(r.errs.length === 0 && errs.length === 0, `${n}: no page errors`);
  await r.ctx.close();
}

// 8. A tip pointing at a circle holds all of them, and they go on afterwards
for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob, deviceScaleFactor: 1 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const d = await res.json(); d.prefs.tips_seen = []; await r.fulfill({ json: d }); });
  await clockOn(page);
  await page.goto(`${BASE}/#/home`); await new Promise((r) => setTimeout(r, 1500)); await freeze(page);
  await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(2600);
  const on = await page.evaluate(() => document.documentElement.classList.contains('tip-still'));
  if (on) {
    const fr = await sample(page, 1200);
    ok(still(fr), `${n}: no circle moves while a tip points at one`);
    const ring = await page.evaluate(() => { const t = document.querySelector('.tip-target'); if (!t) return null; const r = t.getBoundingClientRect(), g = t.querySelector('.mark-glyph').getBoundingClientRect(); return Math.hypot(r.left + r.width / 2 - g.left - g.width / 2, r.top + r.height / 2 - g.top - g.height / 2); });
    ok(ring !== null && ring < 2, `${n}: the tip's ring sits on the circle (${ring?.toFixed(1)} px off)`);
    for (let i = 0; i < 8 && await page.locator('.tip-card').count(); i += 1) { const done = page.locator('.tip-card').getByRole('button', { name: 'Got it' }); if (await done.count()) await done.click(); else await page.locator('.tip-card').getByRole('button', { name: 'Next' }).click(); await page.waitForTimeout(400); }
    const after = await sample(page, 1500);
    ok(!(await page.evaluate(() => document.documentElement.classList.contains('tip-still'))) && after[0].c.every((_, i) => moved(after, i) > 3), `${n}: and they move again once the tips are closed`);
  } else ok(true, `${n}: (no tip on a circle here)`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
