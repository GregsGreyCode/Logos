// Settings > Chat > "Debug details" (10 Dec, docs/debug-details.md): off unless chosen. On, the chat with your agent
// shows what Logos already counts of its requests to the model: a second line under "… is thinking" (the request's
// kind, its number in the turn, what it is at and for how long, its size against the window, the tool last called),
// and one line under a finished answer (time, requests, tokens in and out, speed, tools). From
// /api/v2/models/queue?agent=<name>&debug=1, the agent's own view; a turn the record does not hold shows nothing.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const D = '!dm:test', ME = '@gary:test';
const now = Date.now() / 1000;
// One finished turn the record holds whole: asked four minutes ago, answered three minutes ago.
const TURN = { started: now - 239, ended: now - 181, seconds: 58, requests: 3, prompt_tokens: 61200, completion_tokens: 412, tok_s: 13.1,
  tools: [{ name: 'mcp__calendar__list_events', n: 2 }, { name: 'search_web', n: 1 }] };
const NOW = { window: 101376, tool: 'mcp__calendar__list_events', requests: 3, who: 'person', seconds: 20, est_tokens: 25400, state: 'thinking', waited_s: 4 };
const SUM = '58 s · 3 requests · in 61,200 · out 412 · 13.1 tok/s · tools: mcp__calendar__list_events ×2, search_web';
const LINE = 'message · request 3 · thinking 20 s · ~25,400 of 101,376 tokens · waited 4 s · tool mcp__calendar__list_events';

async function open(on, viewport, phone) {
  const page = await (await browser.newContext(phone ? { viewport, isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : { viewport })).newPage();
  const errs = [], asked = []; page.on('pageerror', (e) => errs.push(e.message));
  const st = { stage: 'run' };
  if (on) await page.route('**/api/v2/me', async (r) => { const me = await (await r.fetch()).json(); r.fulfill({ json: { ...me, prefs: { ...me.prefs, debug: true } } }); });
  await page.route('**/api/v2/models/queue?*', (r) => {
    const u = new URL(r.request().url()); asked.push(u.search);
    const run = { known: true, off: false, running: st.stage === 'run' ? [{ key: 7, who: 'person', seconds: 20, phase: 'thinking', est_tokens: 25400 }] : [], waiting: [], recent: [], ahead: 0 };
    const debug = { now: st.stage === 'run' ? NOW : st.stage === 'tool' ? { window: 101376, tool: 'search_web', requests: 3, state: 'tool' }
      : st.stage === 'line' ? { window: 101376, tool: '', requests: 1, who: 'person', seconds: 75, est_tokens: 9000, state: 'waiting', ahead: 2 } : null, turns: [TURN] };
    r.fulfill({ json: u.searchParams.get('debug') === '1' ? { ...run, debug } : run });
  });
  await page.route('**/api/v2/models/progress', (r) => r.fulfill({ json: { live: [{ who: 'person', answer_chars: 0, thinking_chars: 0 }], waiting: [] } }));
  await page.goto(`${BASE}/#/chat/gary`); await page.waitForTimeout(2500);
  await page.evaluate(([room, me]) => {
    window.__mx.addEvent(room, { msgtype: 'm.text', body: 'An older answer, from before the record.' }, undefined, 300);
    window.__mx.addEvent(room, { msgtype: 'm.text', body: 'What is on this week?' }, me, 4);
    window.__mx.addEvent(room, { msgtype: 'm.text', body: 'Two things: the dentist on Tuesday and the school play on Thursday.' }, undefined, 3.05);
  }, [D, ME]);
  await page.waitForTimeout(1200);
  return { page, errs, asked, st };
}
const sums = (page) => page.locator('.mx-debug-sum').allTextContents();
const line = (page) => page.locator('.mx-debug').textContent();
const until = (page, text) => page.waitForFunction((t) => document.querySelector('.mx-debug')?.textContent === t, text, { timeout: 12000 }).then(() => true, () => false);

// ── off unless chosen: nothing new on the page, nothing more asked ─────────────────────────────
{
  const { page, errs, asked } = await open(false, { width: 390, height: 844 }, true);
  ok((await sums(page)).length === 0, 'off: no line under an answer');
  await page.evaluate(([room, me]) => window.__mx.addEvent(room, { msgtype: 'm.text', body: 'And next week?' }, me), [D, ME]);
  await page.waitForFunction(() => / · 10 s/.test(document.querySelector('.mx-thinking-more').textContent), null, { timeout: 20000 }).catch(() => {});
  ok(/ · 10 s/.test(await page.locator('.mx-thinking-more').textContent()) && (await line(page)) === '', `off: the thinking line as it was, no second line (${await page.locator('.mx-thinking-text').textContent()})`);
  ok(await page.locator('.mx-debug').evaluate((el) => getComputedStyle(el).display === 'none'), 'off: the empty line takes no room');
  ok(asked.length > 0 && asked.every((q) => !/debug/.test(q)), `off: the debug figures are never asked for (${asked.length} asked)`);
  await page.locator('.chat').first().screenshot({ path: `${out}/debug-off-phone.png` }).catch(() => page.screenshot({ path: `${out}/debug-off-phone.png` }));
  ok(!errs.length, `off: no page errors ${errs.join(' | ')}`);
  await page.context().close();
}

// ── on: at a phone and at a desktop ────────────────────────────────────────────────────────────
for (const [name, viewport, phone] of [['phone', { width: 390, height: 844 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const { page, errs, asked, st } = await open(true, viewport, phone);
  await page.waitForFunction(() => document.querySelectorAll('.mx-debug-sum').length > 0, null, { timeout: 8000 }).catch(() => {});
  const got = await sums(page);
  ok(got.length === 1 && got[0] === SUM, `${name}: one line under the finished answer (${got.join(' / ')})`);
  const under = await page.evaluate(() => { const s = document.querySelector('.mx-debug-sum'); return s ? s.closest('.mx-turn').querySelector('.msg').textContent : ''; });
  ok(/dentist on Tuesday/.test(under), `${name}: under the answer of that turn, not the older one (${under.slice(0, 40)})`);
  ok(asked.length > 0 && asked.every((q) => /agent=gary/.test(q)), `${name}: asked of this agent's own view only`);
  await page.screenshot({ path: `${out}/debug-summary-${name}.png` });
  // a new message: the agent works
  await page.evaluate(([room, me]) => window.__mx.addEvent(room, { msgtype: 'm.text', body: 'And next week?' }, me), [D, ME]);
  ok(await until(page, LINE), `${name}: while it works, the request in numbers (${await line(page)})`);
  ok(await page.locator('.mx-thinking-more').textContent() === '', `${name}: before ten seconds only the debug line is added`);
  const box = await page.evaluate(() => { const d = document.querySelector('.mx-debug').getBoundingClientRect(), t = document.querySelector('.mx-thinking-text').firstChild;
    const r = document.createRange(); r.selectNode(t); return { below: d.top >= r.getBoundingClientRect().bottom - 1, wide: document.documentElement.scrollWidth <= innerWidth + 1, right: d.right <= innerWidth + 1 }; });
  ok(box.below && box.wide && box.right, `${name}: a line of its own under "is thinking", nothing wider than the screen (${JSON.stringify(box)})`);
  await page.screenshot({ path: `${out}/debug-working-${name}.png` });
  st.stage = 'tool';
  ok(await until(page, 'request 3 · between requests · tool search_web'), `${name}: while a tool runs (${await line(page)})`);
  st.stage = 'line';
  ok(await until(page, 'message · request 1 · in line 1 min 15 s, 2 ahead · ~9,000 of 101,376 tokens'), `${name}: waiting its turn (${await line(page)})`);
  ok(/ · \d+ s · waiting|^ · \d+ s/.test(await page.locator('.mx-thinking-more').textContent()), `${name}: the usual line is still there from ten seconds (${await page.locator('.mx-thinking-more').textContent()})`);
  st.stage = 'none';
  ok(await until(page, ''), `${name}: nothing known: no second line`);
  // the answer arrives: the line goes, and the turn's sums are asked for again
  const before = asked.length;
  await page.evaluate((room) => window.__mx.addEvent(room, { msgtype: 'm.text', body: 'Nothing yet next week.' }), D);
  await page.waitForTimeout(1500);
  ok(await page.locator('.mx-thinking').isHidden() && asked.length > before, `${name}: at the answer the line goes and the record is read again`);
  ok((await sums(page)).length === 1, `${name}: an answer whose turn the record does not hold gets no line`);
  ok(!errs.length, `${name}: no page errors ${errs.join(' | ')}`);
  await page.context().close();
}

// ── the switch, in Settings beside Show thinking ───────────────────────────────────────────────
{
  const page = await (await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 })).newPage();
  const errs = [], puts = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/me/prefs', (r) => { if (r.request().method() === 'PUT') puts.push(r.request().postDataJSON()); r.fulfill({ json: { ok: true } }); });
  await page.goto(`${BASE}/#/settings/appearance`); await page.waitForTimeout(2000);
  const sw = page.locator('#set-debug');
  ok(await sw.count() === 1 && !(await sw.isChecked()), 'Settings: Debug details is there, off');
  const order = await page.evaluate(() => { const a = document.getElementById('set-thinking'), b = document.getElementById('set-debug'); return !!a && !!b && !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING); });
  ok(order, 'Settings: right after Show thinking');
  await sw.scrollIntoViewIfNeeded(); await sw.click({ force: true }); await page.waitForTimeout(400);
  ok(JSON.stringify(puts) === JSON.stringify([{ debug: true }]), `Settings: switching it on saves it with your login (${JSON.stringify(puts)})`);
  await page.screenshot({ path: `${out}/debug-setting-phone.png` });
  ok(!errs.length, `Settings: no page errors ${errs.join(' | ')}`);
}
await browser.close();
