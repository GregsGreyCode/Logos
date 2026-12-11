// Activity's top (9 Dec): "Now", this agent's own requests moving through the model as on the Models page (in line,
// the model, done) and the same in words, from /api/v2/models/queue?agent=<name>; then Today and This agent as
// blocks of figures, not lines of text; what Activity never shows is behind an ⓘ.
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
  await page.waitForFunction(() => /Thinking: a message, 12 s/.test(document.querySelector('.act-now-words').textContent));
  ok(asked.every((a) => a === 'gary'), `${label}: asks for this agent's requests only`);
  ok(await page.locator('.act-now .mdp-run .mdp-chip.run').count() === 1 && /Message/.test(await page.locator('.act-now .mdp-run .mdp-chip').textContent()), `${label}: its request is in the model, named by its kind`);
  await page.screenshot({ path: `${OUT}/activity-now-${label}.png` });
  stage = 'wait';
  await page.waitForFunction(() => /Waiting for the model, 2 ahead/.test(document.querySelector('.act-now-words').textContent), null, { timeout: 8000 });
  ok(await page.locator('.act-now .mdp-wait .mdp-chip').count() === 1, `${label}: waiting, it is in the line, with how many are ahead`);
  stage = 'idle';
  await page.waitForFunction(() => document.querySelector('.act-now-words').textContent === 'Idle', null, { timeout: 8000 });
  ok(await page.locator('.act-now .mdp-done .mdp-chip').count() === 1 && !(await page.locator('.act-now.busy').count()), `${label}: done, the chip is in Done and the words say Idle`);
  ok(await page.locator('.activity-today .act-fig').count() >= 2 && await page.locator('.act-glance .act-fig').count() === 5, `${label}: Today and This agent are blocks of figures`);
  ok(!(await page.locator('.activity-today .st-tip').isVisible()), `${label}: no line of advice until the ⓘ is pressed`);
  await page.locator('.activity-today .st-info').click();
  ok(/never what was said/.test(await page.locator('.activity-today .st-tip').innerText()), `${label}: the ⓘ says what Activity never shows`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing wider than the screen`);
  ok(!errs.length, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
