// Activity's top (9 Dec; one line since 13 Dec): "Now:", this agent's own requests to the model in words, from
// /api/v2/models/queue?agent=<name> (the picture of the queue is on Models › Live, not here); then four figures; what Activity
// never shows is behind an ⓘ. "This agent" (disk, files, prompt) is on the agent's own Settings, for whoever manages Logos.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [label, opts] of [['desktop', { viewport: { width: 1280, height: 860 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  let stage = 'run'; const asked = [];
  await page.route('**/api/v2/models/queue?*', (r) => {
    asked.push(new URL(r.request().url()).searchParams.get('agent'));
    const one = { key: 7, who: 'person', agent: "Gary's agent", seconds: 12, est_tokens: 4000 };
    r.fulfill({ json: stage === 'run' ? { known: true, off: false, running: [{ ...one, phase: 'thinking' }], waiting: [], recent: [], ahead: 0 }
      : stage === 'wait' ? { known: true, off: false, running: [], waiting: [one], recent: [], ahead: 2 }
        : { known: true, off: false, running: [], waiting: [], recent: [{ ...one, ended: 1, status: 'done' }], ahead: 0 } });
  });
  await page.goto(`${BASE}/#/agents/gary/activity`); await page.waitForSelector('.act-now'); 
  await page.waitForFunction(() => /thinking: a message, 12 s/.test(document.querySelector('.act-now-words').textContent));
  ok(asked.every((a) => a === 'gary'), `${label}: asks for this agent's requests only`);
  ok(/^Now:/.test(await page.locator('.act-now').innerText()) && await page.locator('.act-now .mdp').count() === 0, `${label}: one "Now:" line, no queue picture`);
  await page.screenshot({ path: `${OUT}/activity-now-${label}.png` });
  stage = 'wait';
  await page.waitForFunction(() => /waiting for the model, 2 ahead/.test(document.querySelector('.act-now-words').textContent), null, { timeout: 8000 });
  ok(await page.locator('.act-now.busy').count() === 1, `${label}: waiting counts as busy`);
  stage = 'idle';
  await page.waitForFunction(() => document.querySelector('.act-now-words').textContent === 'idle', null, { timeout: 8000 });
  ok(!(await page.locator('.act-now.busy').count()), `${label}: idle is not busy`);
  ok(await page.locator('.activity-today .act-fig').count() === 4 && await page.locator('.act-glance').count() === 0, `${label}: four figures, and no "This agent" block here`);
  ok(!(await page.locator('.act-now-line + .st-tip').isVisible()), `${label}: no line of advice until the ⓘ is pressed`);
  await page.locator('.act-now-line .st-info').click();
  ok(/never what was said/.test(await page.locator('.act-now-line + .st-tip').innerText()), `${label}: the ⓘ says what Activity never shows`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
{
  // "This agent": on the agent's Settings, for whoever manages Logos.
  const page = await browser.newPage({ viewport: { width: 1280, height: 860 } });
  await page.goto(`${BASE}/#/agents/gary/settings`); await page.waitForSelector('.agent-glance .act-glance:not([hidden]) .act-fig', { timeout: 10000 }).catch(() => {});
  ok(await page.locator('.agent-glance .act-fig').count() === 8, 'agent settings: "This agent" holds its figures (disk, files, brain, routines, memory, processor, restarts, prompt)');
  const own = (await page.locator('.agent-glance .act-glance').innerText()).replace(/\s+/g, ' ');
  ok(/429 MB of memory, of 2.1 GB/.test(own) && /0.7% of a processor core now/.test(own) && /9 restarts in 30 days, 2 after a crash/.test(own), `agent settings: what its sandbox uses, and its restarts (${own})`);
  await page.locator('.agent-glance').scrollIntoViewIfNeeded(); await page.screenshot({ path: `${process.env.OUT || process.argv[2]}/agent-glance.png` });
  await page.close();
}
await browser.close();
