// The smooth reveal (docs/streaming.md, "The words between two edits"): an agent that writes its answer into the chat
// edits its message about every 1.5 s, and a fast model adds a hundred words or more per edit. The page shows those
// words a few at a time, paced to be all there when the next edit is expected, and quickly once the agent has stopped.
// Marks of bold, links and tables never show as text on the way; the chat follows at the end and stays put when
// scrolled up; with Animations off or the tab not on screen each edit shows at once; an answer that
// arrives whole is never animated; a tap, a selection and Copy on the message being written act on what is shown.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
import { withPrefs } from '../prefs.mjs';
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const D = '!dm:test';
const para = (k, n = 6) => Array.from({ length: n }, (_, i) => `Part ${k}.${i + 1} of the plan has **two bold words** in it, a [link to the list](https://example.org/list/${k}/${i}) and then an ordinary run of words to its end.`).join(' ');
const A1 = 'Here is the plan for the week.\n\n' + para(1) + '\n\n' + para(2);
const A2 = A1 + '\n\n## The second half\n\n- First, ' + para(3, 2) + '\n- Then, ' + para(4, 2) + '\n- Last, ' + para(5, 2);
const A3 = A2 + '\n\n' + para(6) + '\n\n| Day | Plan |\n|---|---|\n| Friday | The plumber at nine |\n| Saturday | The market and then lunch |\n| Sunday | Not';
const A4 = A2 + '\n\n' + para(6) + '\n\n| Day | Plan |\n|---|---|\n| Friday | The plumber at nine |\n| Saturday | The market and then lunch |\n| Sunday | Nothing at all |\n\n' + para(7) + '\n\nThat is all of it.';
const LONG = Array.from({ length: 24 }, (_, i) => para(10 + i, 4)).join('\n\n');       // about 15,000 characters

// In the page: the message looked at once a frame (after the frame's own work) for `ms`, while `run` plays the edits.
const WATCH = `window.__watch = (id, ms, run) => new Promise((done) => {
  const out = [], t0 = performance.now(), log = document.querySelector('.log');
  let was = null, draws = 0;
  const look = () => {
    const el = document.querySelector('.log .msg.assistant[data-ev="' + id + '"]');
    if (el !== was) { draws += 1; was = el; }
    const txt = el ? el.innerText : '';
    out.push({ t: Math.round(performance.now() - t0), n: txt.length, marks: /\\*\\*|\\]\\(|\\| |\\|-/.test(txt),
      cells: el ? [...el.querySelectorAll('tr')].every((r) => r.children.length === 2) : true,
      end: Math.round(log.scrollHeight - log.scrollTop - log.clientHeight), top: Math.round(log.scrollTop), h: el ? el.offsetHeight : 0, draws });
    if (performance.now() - t0 < ms) requestAnimationFrame(() => setTimeout(look, 0)); else done(out);
  };
  requestAnimationFrame(() => setTimeout(look, 0));
  run((b, after) => setTimeout(() => window.__mx.editEvent('${D}', id, b), after || 0));
});`;
const grown = (s) => new Set(s.map((x) => x.n)).size;
const rising = (s) => s.every((x, i) => !i || x.n >= s[i - 1].n);
const at = (s, t) => [...s].reverse().find((x) => x.t <= t) || s[0];
const doneAt = (s) => { const n = s[s.length - 1].n; return s.find((x) => x.n === n).t; };
const biggest = (s) => Math.max(...s.map((x, i) => (i ? x.n - s[i - 1].n : 0)));

async function open(opts, before) {
  const { animations, ...ctxOpts } = opts;
  const ctx = await browser.newContext(ctxOpts); if (animations) await withPrefs(ctx, { animations }); const page = await ctx.newPage();
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write']).catch(() => {});
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.addInitScript(WATCH);
  if (before) await page.addInitScript(before);
  await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(800);
  // You ask, the agent starts, its first words arrive as a message.
  const begin = async (first = 'Here') => {
    await page.evaluate((d) => { window.__mx.addMine(d, 'What is the plan?', null); window.__mx.typing(d, true); }, D);
    await page.waitForTimeout(300);
    const id = await page.evaluate(([d, b]) => window.__mx.addEvent(d, { msgtype: 'm.text', body: b }), [D, first]);
    await page.waitForTimeout(300);
    return id;
  };
  const text = (id) => page.locator(`.log .msg.assistant[data-ev="${id}"]`).innerText();
  return { ctx, page, errs, begin, text };
}

const SIZES = [['desktop', { viewport: { width: 1440, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]];
for (const [label, opts] of SIZES) {
  const { ctx, page, errs, begin, text } = await open(opts);
  const id = await begin();
  const answer = page.locator(`.log .msg.assistant[data-ev="${id}"]`);

  // One edit with a lot of text: it comes over many frames, and is whole when the next edit is expected (1.5 s).
  let s = await page.evaluate(([i, b]) => window.__watch(i, 2100, (edit) => edit(b)), [id, A1]);
  const whole1 = s[s.length - 1].n, added1 = whole1 - s[0].n;
  ok(whole1 > 1500 && (await text(id)).includes('to its end.') && (await answer.locator('strong').count()) === 12, `${label}: the edit's text is all there in the end (${whole1} characters)`);
  ok(grown(s) >= 10 && rising(s), `${label}: it comes over many steps, never back (${grown(s)} lengths seen)`);
  ok(at(s, 300).n < s[0].n + added1 * 0.4 && at(s, 750).n > s[0].n + added1 * 0.3 && at(s, 750).n < s[0].n + added1 * 0.7, `${label}: evenly: ${at(s, 300).n - s[0].n} of ${added1} after 0.3 s, ${at(s, 750).n - s[0].n} after 0.75 s`);
  ok(biggest(s) < added1 * 0.2, `${label}: no step is a block (the biggest adds ${biggest(s)} of ${added1} characters)`);
  ok(doneAt(s) > 1100 && doneAt(s) < 1750, `${label}: whole about when the next edit is expected (after ${doneAt(s)} ms)`);
  ok(!s.some((x) => x.marks), `${label}: no ** or ]( shown as text on the way`);
  // The chat scrolls in the frame after the words are put in, before that frame is painted (chat-mx.js: logGrows), so a
  // look that lands between the two sees a line or two not yet followed that no one is shown (11 Dec: 26 and 51 px
  // on CI's phone, one look of about 120). Short is what is still short at the next look.
  const short = Math.max(...s.map((x, i) => Math.min(x.end, (s[i + 1] || x).end)));
  ok(short < 4, `${label}: at the end of the chat, it follows the answer as it grows (at most ${short} px short for two looks running)`);
  const perSec = (s[s.length - 1].draws - 1) / (doneAt(s) / 1000);
  ok(perSec <= 15, `${label}: the message is drawn again at most about 12 times a second (${perSec.toFixed(1)})`);
  await page.evaluate(([i, b]) => window.__watch(i, 520, (edit) => edit(b)), [id, A1 + ' ' + para(8, 3)]);
  await page.screenshot({ path: `${OUT}/stream-smooth-${label}-1-part.png` });
  await page.waitForTimeout(1600);

  // Edits 0.7 s apart: the pace follows the time between them, and the page is never more than one edit behind.
  s = await page.evaluate(([i, a, b, c]) => window.__watch(i, 3300, (edit) => { edit(a); edit(b, 700); edit(c, 1400); }), [id, A2, A3, A4]);
  ok(rising(s) && grown(s) >= 20, `${label}: three edits 0.7 s apart: one steady growth (${grown(s)} lengths seen)`);
  ok(doneAt(s) < 1400 + 1250, `${label}: the last of them is whole within the time between edits, as measured (${doneAt(s) - 1400} ms after it)`);
  // At each edit's arrival what the one before brought is nearly all shown: not seconds of text waiting.
  const whole = s[s.length - 1].n;
  ok(at(s, 2150).n > whole * 0.8, `${label}: not falling behind: ${at(s, 2150).n} of ${whole} characters 0.75 s after the last edit`);
  ok(!s.some((x) => x.marks) && s.every((x) => x.cells), `${label}: the table comes a whole row at a time, never as | bars or a row with a cell missing`);
  ok((await answer.locator('.md-table tbody tr').count()) === 3 && (await text(id)).includes('That is all of it.'), `${label}: and ends whole, three rows`);

  // The agent stops just after its last edit: what is left comes quickly.
  s = await page.evaluate(([i, b, d]) => window.__watch(i, 900, (edit) => { edit(b); setTimeout(() => window.__mx.typing(d, false), 60); }), [id, A4 + '\n\n' + para(9, 8), D]);
  ok(doneAt(s) < 520 && grown(s) >= 3 && (await text(id)).includes('Part 9.8'), `${label}: the agent stops: the last words are there in ${doneAt(s)} ms, still in steps (${grown(s)})`);
  const hEnd = s[s.length - 1].h;
  // The same answer arriving whole (as from an agent that does not write as it goes): shown at once, and the same.
  // (after a message of the person's: the same words from the agent twice running are shown once, 19 Dec)
  const wholeId = await page.evaluate(([d, b]) => { window.__mx.addEvent(d, { msgtype: 'm.text', body: 'Say that again' }, '@gary:test'); return window.__mx.addEvent(d, { msgtype: 'm.text', body: b }); }, [D, A4 + '\n\n' + para(9, 8)]);
  await page.waitForTimeout(150);
  const twin = page.locator(`.log .msg.assistant[data-ev="${wholeId}"]`);
  ok((await twin.innerText()).includes('Part 9.8'), `${label}: an answer that arrives whole is shown at once`);
  await page.waitForTimeout(300);
  const same = await page.evaluate(([a, b]) => { const q = (i) => document.querySelector(`.log .msg.assistant[data-ev="${i}"]`); return { html: q(a).innerHTML === q(b).innerHTML, h: [q(a).offsetHeight, q(b).offsetHeight] }; }, [id, wholeId]);
  ok(same.html && same.h[0] === same.h[1] && same.h[0] === hEnd, `${label}: written out, it is exactly what the same answer arriving whole is, and nothing moved when it finished (${JSON.stringify(same)}, ${hEnd})`);

  // Scrolled up to read: the words keep coming below, the chat does not move.
  const id2 = await begin('And');
  await page.evaluate(([i, b]) => window.__mx.editEvent('!dm:test', i, b), [id2, 'And one more thing. ' + para(20, 4)]);
  await page.waitForTimeout(1700);
  await page.locator('.log').evaluate((l) => { l.scrollTop = Math.max(0, l.scrollTop - 700); l.dispatchEvent(new Event('scroll')); });
  await page.waitForTimeout(200);
  s = await page.evaluate(([i, b]) => window.__watch(i, 1900, (edit) => edit(b)), [id2, 'And one more thing. ' + para(20, 4) + '\n\n' + para(21, 8)]);
  const tops = s.map((x) => x.top);
  ok(Math.max(...tops) - Math.min(...tops) <= 2 && grown(s) >= 10 && s[s.length - 1].end > 100, `${label}: scrolled up, the chat stays where you are reading while the words come (${Math.min(...tops)} to ${Math.max(...tops)}, ${grown(s)} steps)`);
  await page.locator('.log').evaluate((l) => { l.scrollTop = l.scrollHeight; l.dispatchEvent(new Event('scroll')); });
  await page.waitForTimeout(200);

  // A tap on the message while it is written: its row opens, and Copy takes what is shown.
  const body3 = 'And one more thing. ' + para(20, 4) + '\n\n' + para(21, 8) + '\n\n' + para(22, 10);
  await page.evaluate(([i, b]) => window.__mx.editEvent('!dm:test', i, b), [id2, body3]);
  await page.waitForTimeout(350);
  const msg2 = page.locator(`.log .msg.assistant[data-ev="${id2}"]`);
  // (a place on plain words of it that is on screen: not a link, which a tap would follow)
  const box = await page.evaluate((i) => { const m = document.querySelector(`.log .msg.assistant[data-ev="${i}"]`), l = document.querySelector('.log').getBoundingClientRect(), r = m.getBoundingClientRect();
    for (let y = Math.max(r.top, l.top) + 12; y < Math.min(r.bottom, l.bottom) - 12; y += 9) for (let x = r.left + 12; x < r.right - 12; x += 23) { const el = document.elementFromPoint(x, y); if (el && el.tagName === 'P' && m.contains(el)) return { x, y }; }
    return null; }, id2);
  if (label === 'phone') await page.touchscreen.tap(box.x, box.y); else await page.mouse.click(box.x, box.y);
  await page.waitForTimeout(250);
  ok(await page.locator('.mx-picker').count() === 1, `${label}: a tap on the answer while it is written opens its row`);
  const shownThen = (await msg2.innerText()).length;
  await page.waitForTimeout(350);
  ok((await msg2.innerText()).length === shownThen && await page.locator('.mx-picker').count() === 1, `${label}: with the row open the words wait (the row is not drawn again under the hand)`);
  await page.locator('.mx-picker .mx-copy').click();
  await page.waitForTimeout(100);
  const clip = await page.evaluate(() => navigator.clipboard.readText()).catch(() => null);
  ok(clip === null || (clip.length > 100 && clip.length < body3.length && body3.startsWith(clip.slice(0, 200))), `${label}: Copy takes what is shown (${clip === null ? 'clipboard not readable here' : `${clip.length} of ${body3.length} characters`})`);
  await page.waitForTimeout(1600);
  ok((await msg2.innerText()).includes('Part 22.10'), `${label}: and the rest comes once the row is closed`);

  // Words selected in the message while it is written stay selected until the next edit (a mouse: on a touch screen
  // the words of a message are not selectable, app.css).
  await page.evaluate(([i, b]) => window.__mx.editEvent('!dm:test', i, b), [id2, body3 + '\n\n' + para(23, 10)]);
  await page.waitForTimeout(300);
  await page.evaluate((i) => { const p = document.querySelector(`.log .msg.assistant[data-ev="${i}"] p`); const r = document.createRange(); r.selectNodeContents(p); const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); }, id2);
  await page.waitForTimeout(600);
  if (label === 'desktop') ok(await page.evaluate(() => String(getSelection()).length > 50), `${label}: words selected in it stay selected while the rest waits`);
  await page.evaluate(() => getSelection().removeAllRanges());
  await page.waitForTimeout(1500);
  ok((await msg2.innerText()).includes('Part 23.10'), `${label}: and the rest comes when the selection is let go`);

  // The tab not on screen: nothing is paced; what was on its way is whole when the tab is back.
  await page.evaluate(([i, b]) => window.__mx.editEvent('!dm:test', i, b), [id2, body3 + '\n\n' + para(23, 10) + '\n\n' + para(24, 10)]);
  await page.waitForTimeout(250);
  const mid = (await msg2.innerText()).includes('Part 24.10');
  await page.evaluate(() => { Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' }); document.dispatchEvent(new Event('visibilitychange')); });
  await page.waitForTimeout(60);
  ok(!mid && (await msg2.innerText()).includes('Part 24.10'), `${label}: the tab leaves the screen: the answer so far is whole at once`);
  await page.evaluate(([i, b]) => window.__mx.editEvent('!dm:test', i, b), [id2, body3 + '\n\n' + para(23, 10) + '\n\n' + para(24, 10) + '\n\n' + para(25, 10)]);
  await page.waitForTimeout(120);
  ok((await msg2.innerText()).includes('Part 25.10'), `${label}: and an edit while it is away shows at once`);
  await page.evaluate(() => { delete document.visibilityState; document.dispatchEvent(new Event('visibilitychange')); });

  // Settings › Animations off: each edit at once, as before.
  await page.evaluate(() => { document.documentElement.dataset.anim = 'off'; });
  await page.evaluate(([i, b]) => window.__mx.editEvent('!dm:test', i, b), [id2, body3 + '\n\n' + para(23, 10) + '\n\n' + para(24, 10) + '\n\n' + para(25, 10) + '\n\n' + para(26, 10)]);
  await page.waitForTimeout(120);
  ok((await msg2.innerText()).includes('Part 26.10'), `${label}: Animations off: an edit shows at once`);
  await page.evaluate(() => { document.documentElement.dataset.anim = 'on'; });
  await page.evaluate((d) => window.__mx.typing(d, false), D);
  await page.waitForTimeout(300);

  // A long answer (about 15,000 characters): what a second of it costs.
  const id3 = await begin('Long');
  await page.evaluate(([i, b]) => window.__mx.editEvent('!dm:test', i, b), [id3, 'Long answer.\n\n' + LONG]);
  await page.waitForTimeout(1700);
  const cost = await page.evaluate(async ([i, b]) => {
    const longest = []; const po = new PerformanceObserver((l) => longest.push(...l.getEntries().map((e) => e.duration))); po.observe({ entryTypes: ['longtask'] });
    const s = await window.__watch(i, 1700, (edit) => edit(b));
    po.disconnect();
    const { markdown } = await import('/ui/util.js'); const t = performance.now(); for (let k = 0; k < 20; k++) markdown(b); const render = (performance.now() - t) / 20;
    return { draws: s[s.length - 1].draws - 1, frames: s.length, gap: Math.max(...s.map((x, k) => (k ? x.t - s[k - 1].t : 0))), render, long: longest.length };
  }, [id3, 'Long answer.\n\n' + LONG + '\n\n' + para(40, 12)]);
  ok(cost.draws <= 24 && cost.gap < 120, `${label}: a long answer: ${cost.draws} redraws in 1.7 s, markdown of all ${LONG.length} characters takes ${cost.render.toFixed(1)} ms, the longest wait between frames ${cost.gap} ms (${cost.frames} frames, ${cost.long} long tasks)`);
  await page.evaluate((d) => window.__mx.typing(d, false), D);
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// Animations off (the device's own hint changes nothing): each edit at once.
for (const [label, opts] of SIZES) {
  const { ctx, page, errs, begin, text } = await open({ ...opts, reducedMotion: 'reduce', animations: 'off' });
  const id = await begin();
  const s = await page.evaluate(([i, b]) => window.__watch(i, 400, (edit) => edit(b)), [id, A1]);
  ok(doneAt(s) < 150 && grown(s) <= 2 && (await text(id)).includes('to its end.'), `${label}, Animations off: the edit shows at once (${doneAt(s)} ms, ${grown(s)} lengths)`);
  ok(errs.length === 0, `${label}, Animations off: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// The growth, a picture every 150 ms (desktop and phone, the dark look too).
for (const [label, opts] of [...SIZES, ['desktop-dark', { viewport: { width: 1440, height: 900 }, colorScheme: 'dark' }]]) {
  const { ctx, page, begin } = await open(opts);
  const id = await begin();
  await page.evaluate(([i, b]) => { window.__mx.editEvent('!dm:test', i, b); }, [id, A1]);
  for (let k = 1; k <= 10; k++) { await page.waitForTimeout(150); await page.screenshot({ path: `${OUT}/stream-smooth-${label}-grow-${String(k).padStart(2, '0')}.png` }); }
  await ctx.close();
}
await browser.close();
