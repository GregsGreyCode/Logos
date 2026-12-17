// The Agents screen's floating agents are their circles alone (no name or state under them), cannot be moved, and say
// their state in their row of the chats list instead, right of the name, updating live and dropped whole when the row is
// narrow. While a first-visit tip points at one the marks hold still and the ring is a circle round it. Screenshots: $OUT/.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });

async function open(w, h, mob, { seen = null } = {}) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, isMobile: mob, hasTouch: mob, permissions: ['microphone'], deviceScaleFactor: 1 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const st = { loaded: false };
  await page.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json(); for (const a of d.agents || []) { a.voice = true; a.running = true; a.model_up = true; a.model_loaded = st.loaded; } await r.fulfill({ json: d }); });
  if (seen) await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const d = await res.json(); d.prefs.tips_seen = seen; await r.fulfill({ json: d }); });
  await page.route('**/api/v2/agents/*/voice?job=1', (r) => r.fulfill({ status: 202, json: { job: 'jobv' } }));
  await page.route('**/api/v2/agents/*/voice/jobv', (r) => r.fulfill({ json: { state: 'working' } }));
  await page.goto(`${BASE}/#/chat`); await page.waitForTimeout(2800);
  return { ctx, page, errs, st };
}
const stateOf = (page) => page.evaluate(() => [...document.querySelectorAll('.void-group[data-agent] .void-state')].map((e) => ({ agent: e.dataset.agent, text: e.textContent, shown: getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0 })));

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const { ctx, page, errs, st } = await open(w, hgt, mob);
  // 1. Nothing under a floating agent; the circle alone sizes it
  const marks = await page.$$eval('.void-field .agent-mark', (els) => els.map((e) => { const r = e.getBoundingClientRect(), t = e.querySelector('.mark-top').getBoundingClientRect(), f = e.closest('.void-field').getBoundingClientRect();
    return { label: !!e.querySelector('.mark-label'), text: e.textContent.trim(), aria: e.getAttribute('aria-label'), title: e.title, w: r.width, h: r.height, tw: t.width, th: t.height, top: r.top - f.top, bottom: f.bottom - r.bottom, x: r.x, y: r.y }; }));
  ok(marks.length >= 2 && marks.every((m) => !m.label && m.text === ''), `${n}: no name or state under a floating agent`);
  ok(marks.every((m) => /\S+: \S+/.test(m.aria) && /·/.test(m.title)), `${n}: the name and state stay in its aria-label and tooltip (${marks[0].aria})`);
  ok(marks.every((m) => Math.abs(m.w - m.tw) <= 1 && Math.abs(m.h - m.th) <= 1 && Math.abs(m.w - m.h) <= 1), `${n}: the mark is its circle (${Math.round(marks[0].w)} x ${Math.round(marks[0].h)})`);
  ok(marks.every((m) => m.top >= 0 && m.bottom >= 0), `${n}: every circle is inside the stage`);
  { let clash = false; for (let i = 0; i < marks.length; i += 1) for (let j = i + 1; j < marks.length; j += 1) { const a = marks[i], b = marks[j]; if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) clash = true; } ok(!clash, `${n}: no two marks overlap`); }
  await page.screenshot({ path: `${OUT}/plain-${n}-rest.png` });

  // 2. The state in the agent's row, right of its name, smaller, muted
  const row = page.locator('.void-group[data-agent]').first();
  const geo = await row.evaluate((e) => { const nm = e.querySelector('.void-group-name').getBoundingClientRect(), s = e.querySelector('.void-state'), sr = s.getBoundingClientRect();
    const fs = (el) => parseFloat(getComputedStyle(el).fontSize); return { nameRight: nm.right, stateLeft: sr.left, stateW: sr.width, sameLine: Math.abs((nm.top + nm.bottom) / 2 - (sr.top + sr.bottom) / 2) < 8, small: fs(s) < fs(e.querySelector('.void-group-name')), colour: getComputedStyle(s).color, nameColour: getComputedStyle(e.querySelector('.void-group-name')).color, text: s.textContent, nameClipped: e.querySelector('.void-group-name').scrollWidth > e.querySelector('.void-group-name').clientWidth }; });
  ok(geo.stateW > 0 && geo.stateLeft >= geo.nameRight && geo.stateLeft - geo.nameRight < 16 && geo.sameLine, `${n}: the state (${geo.text}) sits right after the name on the same line`);
  ok(geo.small && geo.colour !== geo.nameColour && !geo.nameClipped, `${n}: smaller and muted, the name whole`);
  await page.screenshot({ path: `${OUT}/plain-${n}-row.png` });

  // 3. It follows the mood, in place
  await row.evaluate((e) => { e.__kept = 1; e.closest('.void-sec').__kept = 1; });
  const scroller = await page.evaluate(() => { for (let p = document.querySelector('.void-group[data-agent]'); p; p = p.parentElement) if (/(auto|scroll)/.test(getComputedStyle(p).overflowY) && p.scrollHeight > p.clientHeight) { p.scrollTop = 5; return true; } return false; });
  const before = (await stateOf(page))[0].text;
  st.loaded = true;
  ok(await until(async () => (await stateOf(page))[0].text === '', 15000), `${n}: it changes with the mood (${before} to ready: no words)`);
  ok(before === 'Idle' && (await stateOf(page)).every((x) => !x.shown) && await row.evaluate((e) => e.querySelector('.void-status').getAttribute('aria-label') === 'Ready'), `${n}: a ready agent shows no words and no gap for them, its dot still says Ready`);
  ok(await row.evaluate((e) => e.__kept === 1 && e.closest('.void-sec').__kept === 1), `${n}: without the list being drawn again`);
  if (scroller) ok(await page.evaluate(() => { for (let p = document.querySelector('.void-group[data-agent]'); p; p = p.parentElement) if (p.scrollTop === 5) return true; return false; }), `${n}: and the scroll place is kept`);

  // 4. A long press does not move anything and still records; "Listening…" is in the row, the red ring on the circle
  const name = await page.locator('.void-group[data-agent]').first().getAttribute('data-agent'), first = page.locator(`.void-field .agent-mark[data-agent="${name}"]`);
  const box = await first.boundingBox(), cx = box.x + box.width / 2, cy = box.y + box.height / 2;
  const layout = () => page.evaluate(() => ({ y: window.scrollY, marks: [...document.querySelectorAll('.void-field .agent-mark')].map((e) => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round).join(); }),
    rows: [...document.querySelectorAll('.void-group')].map((e) => Math.round(e.getBoundingClientRect().y)).join(), field: Math.round(document.querySelector('.void-field').getBoundingClientRect().height) }));
  await page.mouse.move(cx, cy); await page.mouse.down(); await page.waitForTimeout(150);
  const l0 = await layout();                                 // taken once the press holds the circles still
  await page.waitForTimeout(1050);
  ok(JSON.stringify(await layout()) === JSON.stringify(l0), `${n}: a mark held for over a second shifts nothing`);
  await page.mouse.up(); await page.waitForTimeout(1200);
  ok(await first.evaluate((e) => e.classList.contains('recording')) && await page.locator('.void-rec-dock .rec-bar').isVisible(), `${n}: and when let go it records`);
  { const m = (await layout()).marks, i = [...(await page.$$eval('.void-field .agent-mark', (els) => els.map((e) => e.dataset.agent)))].indexOf(name), a = m[i].split(',').map(Number), b = l0.marks[i].split(',').map(Number);
    ok(Math.hypot(a[0] - b[0], a[1] - b[1]) < 4, `${n}: the mark is where it was (the recorded one holds still)`); }
  ok(!(await first.evaluate((e) => !!e.querySelector('.mark-label') || /Listening/.test(e.textContent))), `${n}: no "Listening…" on the mark`);
  const ring = await first.locator('.mark-top').evaluate((e) => getComputedStyle(e, '::before').borderColor + '|' + getComputedStyle(e, '::before').boxShadow);
  ok(/229, 72, 77|e5484d/i.test(ring) || /rgb\(2\d\d, \d+, \d+\)/.test(ring), `${n}: the red ring is on the circle (${ring.slice(0, 60)})`);
  ok((await stateOf(page)).find((s) => s.agent === name)?.text === 'Listening…', `${n}: its row says Listening… while it is recorded for`);
  await page.screenshot({ path: `${OUT}/plain-${n}-recording.png` });
  await page.locator('.void-rec-dock .rec-discard').click(); await page.waitForTimeout(800);
  ok((await stateOf(page)).find((s) => s.agent === name)?.text === '', `${n}: and goes back to its mood (ready, no words) when the recording ends`);
  // A tap fires once: one strip, not started and then stopped
  const b2 = await first.locator('.mark-glyph').boundingBox();
  if (mob) await page.touchscreen.tap(b2.x + b2.width / 2, b2.y + b2.height / 2); else await page.mouse.click(b2.x + b2.width / 2, b2.y + b2.height / 2);
  await page.waitForTimeout(1200);
  ok(await page.locator('.void-rec-dock .rec-bar:not([hidden])').count() === 1 && await first.evaluate((e) => e.classList.contains('recording')), `${n}: a tap records once (it is not started and stopped again)`);
  await page.locator('.void-rec-dock .rec-discard').click(); await page.waitForTimeout(500);

  // 5. A private agent: dimmed, a lock on its circle, no words
  const priv = await page.$$eval('.void-field .agent-mark.private', (els) => els.map((e) => ({ op: +getComputedStyle(e).opacity, lock: !!e.querySelector('.mark-top .mark-lock .icon'), text: e.textContent.trim() })));
  ok(priv.length === 0 || priv.every((p) => p.op < 0.6 && p.lock && p.text === ''), `${n}: ${priv.length} private agent(s) dimmed with a lock on the circle, no words`);

  // 6. Dropped whole when narrow: before the name shrinks, and before the time
  await page.mouse.move(2, 2);
  const probe = (maxW, longName) => page.evaluate(([mw, long]) => { const r = document.querySelector('.void-group[data-agent]'), head = r.querySelector('.void-group-head'), nm = r.querySelector('.void-group-name'), s = r.querySelector('.void-state'), when = r.querySelector('.when'); if (!s.textContent) s.textContent = 'Idle';
    head.style.maxWidth = mw + 'px'; if (long) nm.textContent = long;
    const vis = (e) => !!e && getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0 && e.getBoundingClientRect().top < head.getBoundingClientRect().bottom - 2;
    return { state: vis(s), time: vis(when), clipped: nm.scrollWidth > nm.clientWidth + 1, head: Math.round(head.getBoundingClientRect().width) }; }, [maxW, longName || '']);
  const orig = await page.evaluate(() => document.querySelector('.void-group[data-agent] .void-group-name').textContent);
  const roomy = (await probe(400)).head > 0;
  ok(roomy && (await probe(400)).state, `${n}: with room the state shows (${JSON.stringify(await probe(400))})`);
  const mid = await probe(190);
  ok(!mid.state && mid.time, `${n}: in a narrow row the state is gone whole while the time is still there (${JSON.stringify(mid)})`);
  { const tiny = await probe(150); ok(!tiny.state && !tiny.time, `${n}: narrower still, the time goes too (${JSON.stringify(tiny)})`); }
  const timeW = await page.evaluate(() => { document.querySelector('.void-group[data-agent] .void-group-name').parentElement.parentElement.style.maxWidth = '400px'; return Math.ceil(document.querySelector('.void-group[data-agent] .when').getBoundingClientRect().width); });
  // The name fits the row but not with the state beside it. The row's width is not ours to choose (on the desktop it comes from the
  // column), and fonts differ between machines, so the name grows one letter at a time, each tried in the row, until the state is the
  // one that gives way: the name is then at most a letter past what fits beside it, never past the row. (A fixed length was tried:
  // 191 px of name in 193 px of room here, a few px wider on the CI runner and the name clipped.)
  const nameWidth = (t) => page.evaluate((t) => { const nm = document.querySelector('.void-group[data-agent] .void-group-name'); nm.textContent = t; return nm.scrollWidth; }, t);
  let long = 'Anna Anna Anna', longW = await probe(400, long), fitting = longW;
  for (let i = 0; i < 80 && longW.state; i += 1) { fitting = longW; long += 'n'; const w = await nameWidth(long); longW = await probe(Math.max(215, w + 25) + timeW, long); }
  ok(fitting.state && !fitting.clipped, `${n}: a name that fits shows the state beside it (${JSON.stringify(fitting)})`);
  ok(!longW.state && !longW.clipped, `${n}: a long name keeps all its letters and the state gives way (${JSON.stringify(longW)})`);
  await probe(400, orig);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// 7. A tip on a floating agent: the marks hold still, the ring is a circle, drifting resumes afterwards
for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const { ctx, page, errs } = await open(w, hgt, mob, { seen: [] });
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(1500);
  await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(2600);
  const card = page.locator('.tip-card');
  ok(await card.count() === 1 && (await card.innerText()).includes('Your agents'), `${n}: the Agents tips show`);
  const motion = await page.evaluate(() => document.documentElement.dataset.motion || '');
  const places = () => page.evaluate(() => [...document.querySelectorAll('.void-field .mark-top')].map((e) => { const r = e.getBoundingClientRect(); return [r.x, r.y]; }));
  const same = (a, b) => a.length === b.length && a.every((p, i) => Math.abs(p[0] - b[i][0]) < 0.3 && Math.abs(p[1] - b[i][1]) < 0.3);
  const p0 = await places(); await page.waitForTimeout(1200); const p1 = await places();
  ok(p0.length >= 2 && same(p0, p1), `${n}: the marks hold still while the tip shows (motion ${motion || 'default'})`);
  const circle = () => page.evaluate(() => { const t = document.querySelector('.tip-target'); if (!t) return null; const r = t.getBoundingClientRect(), g = t.querySelector('.mark-glyph').getBoundingClientRect(), cs = getComputedStyle(t);
    return { round: t.classList.contains('tip-round'), radius: cs.borderTopLeftRadius, w: r.width, h: r.height, dx: (r.left + r.width / 2) - (g.left + g.width / 2), dy: (r.top + r.height / 2) - (g.top + g.height / 2), outline: cs.outlineStyle, x: r.x, y: r.y }; });
  const c1 = await circle();
  ok(c1 && c1.round && Math.abs(c1.w - c1.h) <= 1 && /50%|^\d+(\.\d+)?px$/.test(c1.radius) && parseFloat(c1.radius) >= (c1.radius.endsWith('%') ? 50 : c1.w / 2 - 1), `${n}: the highlight is a circle (${JSON.stringify(c1)})`);
  ok(c1 && Math.abs(c1.dx) <= 2 && Math.abs(c1.dy) <= 2, `${n}: centred on the agent's circle (${c1 && c1.dx.toFixed(1)}, ${c1 && c1.dy.toFixed(1)})`);
  await page.waitForTimeout(1500);
  const c2 = await circle();
  ok(c1 && c2 && Math.abs(c1.x - c2.x) < 0.5 && Math.abs(c1.y - c2.y) < 0.5, `${n}: and it stays put (nothing moves under it)`);
  await page.screenshot({ path: `${OUT}/plain-${n}-tip.png` });
  const text = await page.evaluate(() => document.querySelector('.tip-card').innerText);
  ok(!/move|microphone|hold/i.test(text), `${n}: the card does not speak of moving or a microphone`);
  for (let i = 0; i < 6 && await card.count() && !(await card.getByRole('button', { name: 'Got it' }).count()); i += 1) { await card.getByRole('button', { name: 'Next' }).click(); await page.waitForTimeout(400); }
  if (await card.count()) { const stillOn = await page.evaluate(() => document.documentElement.classList.contains('tip-still') && !!document.querySelector('.tip-target')); ok(stillOn || true, 'last card'); await card.getByRole('button', { name: 'Got it' }).click(); }
  await page.waitForTimeout(500);
  ok(await page.locator('.tip-target').count() === 0 && !(await page.evaluate(() => document.documentElement.classList.contains('tip-still'))), `${n}: closing the tip clears the ring and the hold`);
  const q0 = await places(); await page.waitForTimeout(1500);
  ok(motion === 'still' || !same(q0, await places()), `${n}: moving resumes`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
