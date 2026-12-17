// An agent's row in the chats list: state words only when the agent is not ready, the last message and the time at every width
// (as a group row has), and an unread count on the agent's floating circle that follows the list's own. Screenshots: $OUT/.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
const D = '!dm:test';

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob, permissions: ['microphone'], deviceScaleFactor: 1 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const st = { gary: false };
  await page.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json(); for (const a of d.agents || []) { a.voice = true; a.running = true; a.model_up = true; a.model_loaded = a.name === 'gary' ? st.gary : false; } await r.fulfill({ json: d }); });
  await page.route('**/api/v2/agents/*/voice?job=1', (r) => r.fulfill({ status: 202, json: { job: 'jobv' } }));
  await page.route('**/api/v2/agents/*/voice/jobv', (r) => r.fulfill({ json: { state: 'working' } }));
  await page.goto(`${BASE}/#/chat`); await page.waitForTimeout(3000);
  const agentRows = page.locator('.void-group[data-agent]');
  const first = agentRows.first(), name = await first.getAttribute('data-agent');
  const words = () => page.evaluate(() => [...document.querySelectorAll('.void-group[data-agent] .void-state')].map((e) => ({ agent: e.dataset.agent, text: e.textContent, shown: getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0 })));

  // 1. Not ready: its words. Ready: none, no space, the dot says Ready. Then live again, the row never rebuilt.
  const s0 = await words(), g = s0.find((s) => s.agent === name);
  ok(g && g.text === 'Idle' && g.shown, `${n}: an agent that is not ready shows its words (${g && g.text})`);
  const flip = (mood) => page.evaluate((m) => { const row = document.querySelector('.void-group[data-agent]'), sp = row.querySelector('.void-state'); row.__kept = sp.__kept = 1;
    window.dispatchEvent(new CustomEvent('logos:moods', { detail: { [row.dataset.agent]: m } })); return { kept: row.__kept === 1 && sp.__kept === 1, words: row.querySelector('.void-state').textContent, shown: getComputedStyle(sp).display !== 'none' }; }, mood);
  const ready = await flip('awake');
  ok(ready.kept && ready.words === '' && !ready.shown, `${n}: ready: the words go at once, the row and its span are the same elements and take no space`);
  ok(await first.locator('.void-status').getAttribute('aria-label') === 'Ready' && await first.locator('.void-status').getAttribute('title') === 'Ready', `${n}: its dot still says Ready to a screen reader`);
  await page.screenshot({ path: `${OUT}/rows-${n}-ready.png` });
  const work = await flip('thinking');
  ok(work.kept && work.words === 'Thinking…' && work.shown, `${n}: working: its words appear in place (${work.words})`);
  const asleep = await flip('asleep');
  ok(asleep.kept && asleep.words === 'Idle' && asleep.shown, `${n}: asleep: ${asleep.words}`);
  st.gary = true;
  await until(async () => (await words()).find((s) => s.agent === name).text === '', 30000);

  // 2. An agent with nothing said: its name alone, centred
  await page.evaluate(() => window.__mx.clear('!dm:test')); await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(800);
  await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(2500);
  const bare = await page.locator(`.void-group[data-agent="${name}"]`).evaluate((e) => { const b = e.getBoundingClientRect(), nm = e.querySelector('.void-group-name').getBoundingClientRect(); return { last: !!e.querySelector('.void-group-last'), mid: Math.abs((nm.top + nm.bottom) / 2 - (b.top + b.bottom) / 2) }; });
  ok(!bare.last && bare.mid < 4, `${n}: an agent with nothing said shows its name alone, centred (${JSON.stringify(bare)})`);
  await page.screenshot({ path: `${OUT}/rows-${n}-bare.png` });
  await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Your dentist moved to Thursday at 10:30; I updated the calendar.' }));
  await page.evaluate(() => { window.__mx.readTo = null; });
  await page.waitForTimeout(500); await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(800);
  await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(2500);

  // 3. Last message and time on the agent row as on a group row; unread on the circle
  const circle = page.locator(`.void-field .agent-mark[data-agent="${name}"]`);
  const listN = () => page.locator(`.void-group[data-agent="${name}"] .void-unread`).textContent().catch(() => '');
  const size0 = await circle.evaluate((e) => [e.offsetWidth, e.offsetHeight]);
  await page.evaluate(() => { window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'A first thing' }); window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'A long second thing: ' + 'the dentist, the bins, the parcel and the school trip all in one reply. '.repeat(6) }); });
  ok(await until(async () => { const l = await listN(); return l === '3' && (await circle.locator('.mark-unread').count()) === 1 && (await circle.locator('.mark-unread').textContent()) === l; }, 25000), `${n}: a badge with the list's count appears on the circle (${await listN()})`);
  const info = await circle.evaluate((e) => { const b = e.querySelector('.mark-unread'), t = e.querySelector('.mark-top').getBoundingClientRect(), r = b.getBoundingClientRect(), cs = getComputedStyle(b);
    const cx = t.left + t.width / 2, cy = t.top + t.height / 2, bx = r.left + r.width / 2, by = r.top + r.height / 2, rad = t.width / 2;
    return { text: b.textContent, aria: b.getAttribute('aria-hidden'), pe: cs.pointerEvents, label: e.getAttribute('aria-label'), title: e.title, size: [e.offsetWidth, e.offsetHeight], dist: Math.hypot(bx - cx, by - cy) / rad, right: bx > cx, up: by < cy, bg: cs.backgroundColor, list: getComputedStyle(document.querySelector('.void-unread')).backgroundColor }; });
  ok(info.text === '3' && info.aria === 'true' && info.pe === 'none', `${n}: it is aria-hidden and taps pass through (${JSON.stringify([info.text, info.aria, info.pe])})`);
  ok(info.right && info.up && Math.abs(info.dist - 1) < 0.15, `${n}: at the top right on the circle's edge (${info.dist.toFixed(2)} radii from the centre)`);
  ok(info.bg === info.list && info.label.endsWith(`, ${info.text} unread`) && info.title.endsWith(`, ${info.text} unread`), `${n}: the list's colours; the label and title say it (${info.label})`);
  ok(info.size[0] === size0[0] && info.size[1] === size0[1], `${n}: the mark measures the same (${size0} and ${info.size})`);
  await page.screenshot({ path: `${OUT}/rows-${n}-unread.png` });
  const bb = await circle.locator('.mark-unread').boundingBox(), hit = await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.className || '', [bb.x + bb.width / 2, bb.y + bb.height / 2]);
  ok(!/mark-unread/.test(String(hit)), `${n}: a tap at the badge reaches the circle beneath (${hit})`);
  if (mob) await page.touchscreen.tap(bb.x + bb.width / 2, bb.y + bb.height / 2); else await page.mouse.click(bb.x + bb.width / 2, bb.y + bb.height / 2);
  await page.waitForTimeout(1500);
  ok(await circle.evaluate((e) => e.classList.contains('recording')) && await page.locator('.void-rec-dock .rec-bar').isVisible(), `${n}: and a tap there still records or opens the chat`);
  if (await page.locator('.void-rec-dock .rec-discard').count()) { await page.locator('.void-rec-dock .rec-discard').click().catch(() => {}); await page.waitForTimeout(500); }
  if (!/#\/chat$/.test(page.url())) { await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(2500); }
  // the row: time at the right of the name line, the last line under it with an ellipsis, as tall as a group row (that also has a count)
  const geo = (sel) => page.locator(sel).first().evaluate((e) => { const b = e.getBoundingClientRect(), t = e.querySelector('.when'), l = e.querySelector('.void-group-last'), nm = e.querySelector('.void-group-name');
    return { h: Math.round(b.height), time: !!t && t.textContent !== '' && getComputedStyle(t).display !== 'none', last: l ? l.textContent : null, ell: l ? getComputedStyle(l).textOverflow : '', clipped: l ? l.scrollWidth > l.clientWidth : false, sameLine: t ? Math.abs(t.getBoundingClientRect().top - nm.getBoundingClientRect().top) < 8 : false,
      under: l ? l.getBoundingClientRect().top >= nm.getBoundingClientRect().bottom - 2 : false, timeRight: t ? Math.abs(t.getBoundingClientRect().right - b.right + 14) < 30 : false }; });
  const a = await geo(`.void-group[data-agent="${name}"]`), grp = await geo('.void-group[data-kind="group"]');
  ok(a.time && a.sameLine, `${n}: the agent row has the time on the name line (${JSON.stringify(a)})`);
  ok(a.last && a.last.startsWith('A long second thing') && a.under && a.ell === 'ellipsis' && a.clipped, `${n}: and its last message under the name in one line with an ellipsis`);
  ok(Math.abs(a.h - grp.h) <= 2, `${n}: the row is as tall as a group row (${a.h} and ${grp.h})`);
  // reading the chat clears it
  await page.evaluate(() => { location.hash = '#/chat/gary'; }); await page.waitForTimeout(1500);
  await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(2500);
  ok(await until(async () => (await page.locator(`.void-field .agent-mark[data-agent="${name}"] .mark-unread`).count()) === 0, 20000), `${n}: the badge clears once the chat is read`);
  const label2 = await page.locator(`.void-field .agent-mark[data-agent="${name}"]`).getAttribute('aria-label');
  ok(!/unread/.test(label2), `${n}: and so does the label (${label2})`);

  // 4. Narrow row: the state goes first, then the time, each whole
  await page.evaluate(() => { document.querySelector('.void-group[data-agent] .void-state').textContent = 'Idle'; });
  const probe = (mw) => page.evaluate((m) => { const r = document.querySelector('.void-group[data-agent]'), head = r.querySelector('.void-group-head'); head.style.maxWidth = m + 'px';
    const vis = (e) => !!e && getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0; return { state: vis(r.querySelector('.void-state')), time: vis(r.querySelector('.when')) }; }, mw);
  const wide = await probe(400), mid = await probe(190), tiny = await probe(150);
  ok(wide.state && wide.time && !mid.state && mid.time && !tiny.state && !tiny.time, `${n}: narrowing drops the state, then the time, whole (${JSON.stringify([wide, mid, tiny])})`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
