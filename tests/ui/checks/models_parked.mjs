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
    ok(/Kept for later \(3\)/.test(text) && await mq.locator('.mdq-park').count() === 3, `${n}: the section, a row each`);
    const first = await mq.locator('.mdq-park').first().innerText(), last = await mq.locator('.mdq-park').last().innerText();
    ok(/since \d/.test(first) && /Gary's agent · a message in Matrix/.test(first) && /when the AI computer is back/.test(first), `${n}: who, what, since when and when it is tried`);
    ok(/Household · weekly-digest/.test(last) && /today/.test(last), `${n}: a scheduled job by its name, tried again today`);
    ok(/The AI computer is off\./.test(text) && !/listed below/.test(text), `${n}: the off line says only that it is off`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
    // 9 Dec: the agents tell Logos themselves. A noticeboard check the outage stopped is a row; an agent not heard
    // from for half an hour has its rows as last told, and said so.
    const more = { ...PARKED, parked_n: 5, parked_kinds: { message: 3, job: 1, noticeboard: 1 }, parked: [...PARKED.parked,
      { agent: 'Household', kind: 'noticeboard', what: 'a noticeboard check', since: now - 900, next: 'within 30 minutes, by itself', gives_up: null, heard: now - 30, quiet: false },
      { agent: "Bela's agent", kind: 'message', what: 'a message in Matrix', since: now - 5000, next: 'when the AI computer is back', gives_up: now + 30000, heard: now - 2400, quiet: true }] };
    await post({ set: { ...more, names: true } }); await page.waitForTimeout(3000);
    const nb = await mq.locator('.mdq-park-noticeboard').innerText(), quiet = await mq.locator('.mdq-park.mdq-quiet').innerText();
    ok(/Household · a noticeboard check/.test(nb) && /within 30 minutes, by itself/.test(nb), `${n}: a noticeboard check the outage stopped is a row`);
    ok(/Bela's agent/.test(quiet) && /not heard from this agent since \d/.test(quiet) && await mq.locator('.mdq-quiet').count() === 1, `${n}: an agent not heard from is said so, its row as last told`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: still no sideways scroll`);
    // 11 Dec: parked for more than the AI computer being off (a model test has the model, its line was too long, a turn
    // gave up waiting): each row says when it is tried, in its own words; the AI computer is on meanwhile.
    const busy = { parked_n: 3, parked_kinds: { message: 2, job: 1 }, parked_more: 0, parked: [
      { agent: "Gary's agent", kind: 'message', what: 'a message in Matrix', why: 'testing', since: now - 2400, next: 'when the model test is done', gives_up: now + 40000 },
      { agent: 'Household', kind: 'message', what: 'a message in Matrix', why: 'timeout', since: now - 600, next: 'once more, when the model is free', gives_up: now + 42000 },
      { agent: 'Household', kind: 'job', what: 'weekly-digest', why: 'busy', since: now - 3000, next: 'when the model is free, today', gives_up: now + 20000 }] };
    await post({ set: { ...busy, off: false, names: true } }); await page.waitForTimeout(3000);
    const busyText = await mq.innerText();
    ok(/Gary's agent · a message in Matrix\s*when the model test is done/.test(busyText) && /once more, when the model is free/.test(busyText)
      && /Household · weekly-digest\s*when the model is free, today/.test(busyText), `${n}: held for a test, too slow, busy: each row says when it is tried`);
    ok(!/The AI computer is off/.test(busyText) && await mq.locator('.mdq-park').count() === 3, `${n}: and the AI computer is not said to be off`);
    await post({ set: { parked: [], names: false } }); await page.waitForTimeout(3000);
    ok(/2 messages, 1 scheduled job, tried again when the model is free/.test(await mq.innerText()), `${n}: busy, without names: tried again when the model is free`);
    await post({ set: { ...busy, names: true } }); await page.waitForTimeout(3000);
    await mq.screenshot({ path: `${OUT}/models-parked-busy-${n}.png` });
    await post({ set: { off: true } });
    await post({ set: { ...more, parked: [], names: false } }); await page.waitForTimeout(3000);
    ok(/3 messages, 1 scheduled job, 1 noticeboard check, tried again when the AI computer is back/.test(await mq.innerText()), `${n}: the count names noticeboard checks too`);
    await post({ set: { ...PARKED, names: true } }); await page.waitForTimeout(3000);
    await mq.screenshot({ path: `${OUT}/models-parked-${n}.png` });
    if (n === 'phone') {
      const cut = await mq.locator('.mdq-park .w-name').evaluateAll((els) => els.filter((e) => e.scrollWidth > e.clientWidth + 1).length);
      ok(cut === 0, `phone: no parked name is cut off (${cut} cut)`);
      ok(/Gary's agent · a message in Matrix/.test(await mq.locator('.mdq-park').first().innerText()), 'phone: the first row shows the whole name');
    }
    // Someone who may not see names: the count by kind only
    await post({ set: { parked: [], names: false } }); await page.waitForTimeout(3000);
    ok(/2 messages, 1 scheduled job, tried again when the AI computer is back/.test(await mq.innerText()) && await mq.locator('.mdq-park').count() === 0, `${n}: without names: how many of each kind`);
    // The small widget's rows (compact): the count line only
    const compact = await page.evaluate(async (d) => {
      const src = [...document.querySelectorAll('script[type="module"]')].map((s) => s.src).find(Boolean) || performance.getEntriesByType('resource').map((r) => r.name).find((x) => /model-queue\.js/.test(x));
      const url = performance.getEntriesByType('resource').map((r) => r.name).find((x) => /model-queue\.js/.test(x)) || src.replace(/[^/]+$/, 'model-queue.js');
      const m = await import(url);
      const box = document.createElement('div'); box.append(...m.queueRows({ known: true, off: true, running: [], waiting: [], recent: [], ...d }, { compact: true }));
      return { text: box.textContent, rows: box.querySelectorAll('.mdq-park').length };
    }, PARKED);
    ok(/Kept for later \(3\)/.test(compact.text) && /2 messages, 1 scheduled job/.test(compact.text) && compact.rows === 0, `${n}: the small widget says how many, no rows`);
    if (n === 'desktop') {      // folded: the line says how many wait
      await post({ set: PARKED }); await page.waitForTimeout(3000);
      await page.locator('.m-band .home-edit-link').click(); await page.waitForTimeout(400);
      await page.getByRole('button', { name: 'Fold to one line: The model now' }).click({ force: true }); await page.waitForTimeout(500);
      await page.waitForTimeout(3200);
      const line = await page.locator('.arr-board > [data-widget="queue"] .arr-fold-row').innerText().catch(() => '');
      ok(/3 kept for later/.test(line), `folded: the line says how many wait (${line.replace(/\s+/g, ' ').slice(0, 90)})`);
    }
    ok(!errs.length, `${n}: no page errors ${errs.join('; ')}`);
    await ctx.close();
  }
} finally { await post({ reset: true }); await browser.close(); }
