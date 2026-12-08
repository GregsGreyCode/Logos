// The model now, "Waiting for the AI computer" (8 Dec, step 1 of the one queue; gateway/waiting_work.py): every agent's
// parked messages and scheduled jobs in one list under the live queue, a row each with since when and when it is tried;
// nothing when nothing waits; the folded block's line and the small widget say how many.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const post = (b) => fetch(`${BASE}/__queue`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }).then((r) => r.json());
const now = Math.floor(Date.now() / 1000);
const PARKED = { parked_n: 3, parked_kinds: { message: 2, job: 1 }, parked_more: 0, parked: [
  { agent: "Gary's agent", kind: 'message', what: 'a message in Matrix', since: now - 2400, next: 'when the AI computer is back', gives_up: now + 40000 },
  { agent: 'Household', kind: 'message', what: 'a message in Matrix', since: now - 600, next: 'when the AI computer is back', gives_up: now + 42000 },
  { agent: 'Household', kind: 'job', what: 'weekly-digest', since: now - 3000, next: 'when the AI computer is back, today', gives_up: now + 20000 }] };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
try {
  for (const [n, viewport] of [['desktop', { width: 1440, height: 900 }], ['phone', { width: 390, height: 844 }]]) {
    const ctx = await browser.newContext({ viewport, isMobile: n === 'phone', hasTouch: n === 'phone' });
    const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
    await post({ reset: true });
    await page.goto(`${BASE}/#/home`); await page.waitForTimeout(500);
    await page.goto(`${BASE}/#/models`); await page.waitForTimeout(3200);
    const mq = page.locator('.arr-board .mdq-section');
    ok(await mq.locator('.mdq-parked-head').count() === 0, `${n}: nothing waits: no such section`);
    await post({ set: { off: true, running: [], waiting: [] } }); await page.waitForTimeout(3000);
    ok(/A chat message sent now is answered when it is back; a scheduled job that fails runs again the same day/.test(await mq.innerText()), `${n}: off with nothing parked: what is true of each kind`);
    await post({ set: PARKED }); await page.waitForTimeout(3000);
    const text = await mq.innerText();
    ok(/Waiting for the AI computer \(3\)/.test(text) && await mq.locator('.mdq-park').count() === 3, `${n}: the section, a row each`);
    const first = await mq.locator('.mdq-park').first().innerText(), last = await mq.locator('.mdq-park').last().innerText();
    ok(/since \d/.test(first) && /Gary's agent · a message in Matrix/.test(first) && /when the AI computer is back/.test(first), `${n}: who, what, since when and when it is tried`);
    ok(/Household · weekly-digest/.test(last) && /today/.test(last), `${n}: a scheduled job by its name, tried again today`);
    ok(/What waits for it is listed below/.test(text), `${n}: the off line points at the list`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
    await mq.screenshot({ path: `${OUT}/models-parked-${n}.png` });
    // Someone who may not see names: the count by kind only
    await post({ set: { parked: [], names: false } }); await page.waitForTimeout(3000);
    ok(/2 messages, 1 scheduled job, tried again when it is back/.test(await mq.innerText()) && await mq.locator('.mdq-park').count() === 0, `${n}: without names: how many of each kind`);
    // The small widget's rows (compact): the count line only
    const compact = await page.evaluate(async (d) => {
      const src = [...document.querySelectorAll('script[type="module"]')].map((s) => s.src).find(Boolean) || performance.getEntriesByType('resource').map((r) => r.name).find((x) => /model-queue\.js/.test(x));
      const url = performance.getEntriesByType('resource').map((r) => r.name).find((x) => /model-queue\.js/.test(x)) || src.replace(/[^/]+$/, 'model-queue.js');
      const m = await import(url);
      const box = document.createElement('div'); box.append(...m.queueRows({ known: true, off: true, running: [], waiting: [], recent: [], ...d }, { compact: true }));
      return { text: box.textContent, rows: box.querySelectorAll('.mdq-park').length };
    }, PARKED);
    ok(/Waiting for the AI computer \(3\)/.test(compact.text) && /2 messages, 1 scheduled job/.test(compact.text) && compact.rows === 0, `${n}: the small widget says how many, no rows`);
    if (n === 'desktop') {      // folded: the line says how many wait
      await post({ set: PARKED }); await page.waitForTimeout(3000);
      await page.locator('.m-band .home-edit-link').click(); await page.waitForTimeout(400);
      await page.getByRole('button', { name: 'Fold to one line: The model now' }).click({ force: true }); await page.waitForTimeout(500);
      await page.waitForTimeout(3200);
      const line = await page.locator('.arr-board > [data-widget="queue"] .arr-fold-row').innerText().catch(() => '');
      ok(/3 waiting for the AI computer/.test(line), `folded: the line says how many wait (${line.replace(/\s+/g, ' ').slice(0, 90)})`);
    }
    ok(!errs.length, `${n}: no page errors ${errs.join('; ')}`);
    await ctx.close();
  }
} finally { await post({ reset: true }); await browser.close(); }
