// A routine's last step that waits for the model (11 Dec; gateway/routine_waits.py). The newest run of Movie time has its
// agent step "parked": the Routines page card reads "Waits for the model <day time>" (class rc-last-waiting), and the
// routine's page lists "3 Ask: waits for the model, the model was being tested" under Last runs. Phone and desktop, no
// sideways scroll. The fake server's answers are rewritten with page.route (routines.mjs needs Movie time to read
// "Done"). Screenshots: $OUT/routines-waiting-*.png. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const AT = Math.floor(Date.now() / 1000) - 600;
const parked = (steps) => ({ id: 'r00000ff1', at: AT, where: 'speaker', trigger: 'phrase', steps: [
  ...steps.slice(0, 2).map((s) => ({ ...s, outcome: 'done', reason: '' })),
  { kind: 'ask_agent', by: 'agent', outcome: 'parked', reason: 'the model was being tested' }] });

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop', width = phone ? 412 : 1440;
  const page = await browser.newPage(phone ? { viewport: { width, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/routines', async (route) => {
    const res = await route.fetch(); const body = await res.json();
    for (const a of body.agents) for (const r of a.spoken || []) {
      if (r.name === 'Movie time') { r.last = parked(r.steps); r.recent = [r.last]; }
    }
    await route.fulfill({ response: res, json: body });
  });
  await page.route('**/api/v2/agents/gary/routines/spoken', async (route) => {
    const res = await route.fetch(); const body = await res.json();
    for (const r of body.routines || []) if (r.name === 'Movie time') r.runs = [parked(r.steps), ...(r.runs || [])];
    await route.fulfill({ response: res, json: body });
  });
  const card = page.locator('.rc-card', { has: page.locator('.rc-name', { hasText: 'Movie time' }) }).first();
  const noSideways = async () => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

  await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card', { timeout: 10000 }); await page.waitForTimeout(300);
  // 13 Dec: a wait is no problem to act on, so the row shows no status word; History and the routine's page say it.
  ok(await card.locator('.rc-last, .rc-flag').count() === 0 || !/waits/i.test(await card.locator('.rc-flag').allInnerTexts().then((t) => t.join(' '))), `${n}: the row has no "waits" word`);
  ok(await noSideways(), `${n}: no sideways scroll on the list`);
  await page.screenshot({ path: `${OUT}/routines-waiting-${n}-list.png` });

  await tap(card.locator('.rc-open')); await page.waitForSelector('.rb-history .rb-run', { timeout: 8000 });
  const first = (await page.locator('.rb-run').first().innerText()).replace(/\s+/g, ' ').trim();
  ok(/waits for the model \(the model was being tested\)/.test(first), `${n}: History says what it waits for (${first})`);
  ok(!(await page.locator('.rb-run').first().getAttribute('class')).includes('rb-run-bad'), `${n}: a wait is not shown as a failure`);
  ok(await noSideways(), `${n}: no sideways scroll on its page`);
  await page.screenshot({ path: `${OUT}/routines-waiting-${n}-page.png` });
  ok(errs.length === 0, `${n}: no page errors (${errs.slice(0, 2)})`);
  await page.close();
}
await browser.close();
