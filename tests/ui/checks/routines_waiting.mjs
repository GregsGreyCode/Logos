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
      if (r.name === 'Movie time') r.last = parked(r.steps);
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
  const last = card.locator('.rc-last');
  const text = (await last.textContent()).trim();
  ok(/^Waits for the model \S+( \S+)? \d\d:\d\d$|^Waits for the model (today|yesterday) \d\d:\d\d$/.test(text) || /^Waits for the model /.test(text), `${n}: the card says it waits (${text})`);
  ok(/rc-last-waiting/.test(await last.getAttribute('class')), `${n}: with its own mark`);
  ok(await noSideways(), `${n}: no sideways scroll on the list`);
  await page.screenshot({ path: `${OUT}/routines-waiting-${n}-list.png` });

  await tap(card.locator('.rc-open')); await page.waitForSelector('.rb-runs', { timeout: 8000 });
  const first = (await page.locator('.rb-run').first().locator('.when').textContent()).trim();
  ok(/3 Ask: waits for the model, the model was being tested$/.test(first), `${n}: Last runs says what it waits for (${first})`);
  ok(!(await page.locator('.rb-run').first().getAttribute('class')).includes('rb-run-bad'), `${n}: a wait is not shown as a failure`);
  ok(await noSideways(), `${n}: no sideways scroll on its page`);
  await page.screenshot({ path: `${OUT}/routines-waiting-${n}-page.png` });
  ok(errs.length === 0, `${n}: no page errors (${errs.slice(0, 2)})`);
  await page.close();
}
await browser.close();
