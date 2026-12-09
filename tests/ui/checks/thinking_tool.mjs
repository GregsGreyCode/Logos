// The "… is thinking" line says what the agent is doing, by the tool its turn last called ("checking the calendar",
// 9 Dec): after the time, before the rest; nothing when it is not known, while its reply waits its turn, or once
// it writes the answer. From /api/v2/models/queue?agent=<name> (its own view only).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await (await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 })).newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
let stage = 'calendar'; const asked = [];
const one = { key: 7, who: 'person', agent: "Gary's agent", seconds: 12, est_tokens: 4000 };
await page.route('**/api/v2/models/queue?*', (r) => {
  asked.push(new URL(r.request().url()).searchParams.get('agent'));
  const run = { known: true, off: false, running: [{ ...one, phase: 'thinking' }], waiting: [], recent: [], ahead: 0 };
  r.fulfill({ json: stage === 'calendar' ? { ...run, tool: 'checking the calendar' } : stage === 'between' ? { ...run, running: [], tool: 'searching the web' }
    : stage === 'waits' ? { ...run, running: [], waiting: [one], ahead: 1, tool: 'searching the web' } : stage === 'answer' ? { ...run, tool: 'reading email' } : run });
});
await page.route('**/api/v2/models/progress', (r) => r.fulfill({ json: stage === 'answer'
  ? { live: [{ who: 'person', answer_chars: 40, thinking_chars: 900 }], waiting: [] }
  : { live: stage === 'between' || stage === 'waits' ? [] : [{ who: 'person', answer_chars: 0, thinking_chars: 0 }], waiting: [] } }));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(2500);
await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'What is on tomorrow?' }, '@gary:test'));
const more = () => page.locator('.mx-thinking:not([hidden]) .mx-thinking-more').textContent();
const until = (re) => page.waitForFunction((src) => new RegExp(src).test(document.querySelector('.mx-thinking-more').textContent), re.source, { timeout: 20000 }).then(() => true, () => false);
ok(await until(/^ · 10 s · checking the calendar$/), `after ten seconds the line says what the agent is doing (${await more()})`);
ok(asked.length && asked.every((a) => a === 'gary'), 'asked of this agent\'s own view only');
const box = await page.evaluate(() => { const t = document.querySelector('.mx-thinking-text'); return { h: t.getBoundingClientRect().height, lh: parseFloat(getComputedStyle(t).lineHeight), wide: document.documentElement.scrollWidth <= innerWidth + 1 }; });
ok(box.h <= box.lh * 2 + 2 && box.wide, `on a phone it stays one sentence, nothing wider than the screen (${Math.round(box.h)}px)`);
await page.locator('.mx-thinking').screenshot({ path: `${out}/thinking-tool.png` });
stage = 'between';
ok(await until(/^ · \d+ s · searching the web$/), `the next tool, while it runs and the model waits for it (${await more()})`);
stage = 'waits';
ok(await until(/^ · \d+ s · waiting its turn, 1 ahead$/), `waiting its turn: no tool (${await more()})`);
stage = 'answer';
ok(await until(/^ · \d+ s · writing the answer$/), `writing the answer: no tool (${await more()})`);
stage = 'unknown';
ok(await until(/^ · \d+ s$/), `nothing known: only the time (${await more()})`);
ok(!errs.length, `no page errors ${errs.join(' | ')}`);
await browser.close();
