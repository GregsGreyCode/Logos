// Models › Testing ground (7 Dec, gateway/ui/testing-ground.js): off by default; a candidate is picked from the models
// the PC offers and the weekly test turned on; the last nights show each model's score, speed, plumbing signs, the
// verdict and the llama.cpp build; a proposal lists what changes and is approved (or declined) in one action.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = (set = {}) => fetch(`${BASE}/__testing_ground`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ set }) });
const asked = async () => (await fetch(`${BASE}/__testing_ground`)).json();
const SEC = 'section[aria-label="Testing ground"]';

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const open = async () => { await page.goto('about:blank'); await page.goto(`${BASE}/#/models`); await page.waitForSelector(SEC); await page.waitForTimeout(400); };
  const text = () => page.locator(SEC).innerText();

  // Off by default, nothing picked; the last nights.
  await reset(); await open();
  let t = await text();
  ok(/Is there a better model\?/.test(t) && /\bOff\b/.test(t) && /None picked/.test(t), `${n}: off by default, no candidate`);
  ok(await page.locator(`${SEC} [role="switch"]`).isChecked() === false, `${n}: the weekly switch is off`);
  ok(/Sunday night, 01:00 to 06:00 · 2 rounds/.test(t), `${n}: the night, the window and the rounds`);
  ok(/Mon 30 Nov, 01:00/.test(t) && /Model A: 91% · 65 tokens\/s · 12\.5 s a reply/.test(t), `${n}: a night's score and speed per model`);
  ok(/Model B: 85% · 55 tokens\/s · 14 s a reply · tool calls not understood: 3 · timeouts: 1/.test(t), `${n}: the candidate's plumbing signs`);
  ok(/Keep the current model\. .*filing 68% vs 95%/.test(t) && /not counted: noticeboard \(crashed 2 times\)/.test(t), `${n}: the verdict, crashed suites named`);
  ok(/llama\.cpp b7100-0abc123 \(new this week\)/.test(t), `${n}: the build, and that it changed`);
  // 8 Dec: the last night is in view; earlier ones are behind one line
  const earlier = page.locator('.tg-earlier');
  ok(!/Skipped: the AI computer was busy/.test(t) && /1 earlier night/.test(await earlier.locator('summary').innerText()), `${n}: earlier nights are behind one line`);
  await earlier.locator('summary').click(); await page.waitForTimeout(200);
  ok(/Skipped: the AI computer was busy/.test(await earlier.innerText()), `${n}: a skipped night says why`);
  ok(await page.locator(`${SEC} .tg-files a`).first().getAttribute('href') === '/api/v2/models/testing-ground/results/2026-11-30_0100_example-model-a.json', `${n}: the full results are linked`);
  ok(!/A candidate meets the bar when/.test(t), `${n}: the explanation is behind the ⓘ`);
  await page.locator(`${SEC} .card-title .st-info`).click();
  ok(/A candidate meets the bar when/.test(await text()) && /Nothing switches by itself/.test(await text()), `${n}: the ⓘ opens the bar and the rule`);
  await page.locator(`${SEC} .card-title .st-info`).click();
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.locator(SEC).screenshot({ path: `${OUT}/testing-ground-${n}.png` });

  // Pick a candidate from what the PC offers (never the current model), then turn it on.
  await page.locator(SEC).getByRole('button', { name: 'Change' }).click();
  const sheet = page.locator('.tg-sheet');
  await sheet.waitFor();
  const offered = await sheet.locator('.tg-cand').allInnerTexts();
  ok(offered.map((s) => s.trim()).join('|') === 'Model A Low|Model B', `${n}: the PC's models are offered, not the current one (${offered.join('|')})`);
  await sheet.screenshot({ path: `${OUT}/testing-ground-sheet-${n}.png` });
  await sheet.locator('input[value="example/model-b"]').check();
  await sheet.getByRole('button', { name: 'Save' }).click();
  await sheet.waitFor({ state: 'detached' }); await page.waitForTimeout(500);
  let last = (await asked()).at(-1);
  ok(last[0] === 'put' && JSON.stringify(last[1].candidates) === '["example/model-b"]' && last[1].on === false, `${n}: the candidate saved, still off`);
  ok(/Candidates\s*Model B/.test(await text()), `${n}: the candidate shows`);
  await page.locator(`${SEC} .switch`).click(); await page.waitForTimeout(600);
  t = await text();
  ok((await asked()).at(-1)[1].on === true && /\bOn\b/.test(t) && /Next: Mon 14 Dec, 01:00, against Model A/.test(t), `${n}: turned on, the next night shown`);

  // A proposal: what changes, then Approve.
  await reset({ proposal: true }); await open();
  t = await text();
  ok(/Switch the agents to example\/model-b\?/.test(t) && /meets the bar: 95% vs 91%/.test(t), `${n}: the proposal and why`);
  ok(/The agents' model: Model A to Model B/.test(t) && /On the PC: 135,168-token window/.test(t), `${n}: the model change and the PC settings it needs`);
  ok(/Needed for the new model\s*Thinking levels/.test(t) && /No longer needed\s*Presence penalty/.test(t) && /To measure again/.test(t), `${n}: needed, no longer needed, measure again`);
  ok(await page.locator(`${SEC} .tg-list li[title="gateway/model_guard.py"]`).count() > 0, `${n}: where each lives, on hover only`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll with a proposal`);
  await page.locator(SEC).screenshot({ path: `${OUT}/testing-ground-proposal-${n}.png` });
  await page.locator(SEC).getByRole('button', { name: 'Approve' }).click();
  ok(/Each agent restarts when it is idle/.test(await page.locator('.ask-panel').last().innerText()), `${n}: approving says what happens`);
  await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(600);
  t = await text();
  ok(JSON.stringify((await asked()).at(-1)) === '["approve"]' && /The agents now use Model B/.test(t), `${n}: approved in one action`);
  ok(/bela: waiting until idle/.test(t) && /Pick the next/.test(t) && /\bOff\b/.test(t), `${n}: after the switch: the agents' progress, pick the next or leave it off`);

  // Decline keeps the current model.
  await reset({ proposal: true }); await open();
  await page.locator(SEC).getByRole('button', { name: 'Decline' }).click(); await page.waitForTimeout(500);
  ok(JSON.stringify((await asked()).at(-1)) === '["decline"]' && !/Switch the agents to/.test(await text()), `${n}: declined`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? ': ' + errs.join('; ') : ''}`);
  await ctx.close();
}
await browser.close();
