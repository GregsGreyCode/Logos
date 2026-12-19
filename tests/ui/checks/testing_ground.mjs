// Models › Testing ground (7 Dec, gateway/ui/testing-ground.js): off by default; a candidate is picked from the models
// the PC offers and the weekly test turned on; the last nights show each model's score, speed, plumbing signs, the
// verdict and the llama.cpp build; a proposal lists what changes and is approved (or declined) in one action.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = (set = {}) => fetch(`${BASE}/__testing_ground`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ set }) });
const asked = async () => (await fetch(`${BASE}/__testing_ground`)).json();
const SEC = 'section[aria-label="Testing ground"]';
// 13 Dec: what an action does is waited for, not a fixed pause (on a busy machine the save, the answer and the
// redraw came after the pause, a different step failing each run). sees(fn): fn comes true within 8 s.
const sees = async (fn) => !!(await until(fn));
// The last call the fake server took, once it is one that pred accepts (else the last one, for the message).
const lastWhere = async (pred) => (await until(async () => { const l = (await asked()).at(-1); return l && pred(l) && l; })) || (await asked()).at(-1);

for (const [w, hgt, mob, n] of [[390, 844, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const open = async () => { await page.goto('about:blank'); await page.goto(`${BASE}/#/models/manage`); await page.waitForSelector(SEC); await page.waitForTimeout(400); };
  const text = () => page.locator(SEC).innerText();
  const textWhen = async (re) => (await until(async () => { const x = await text(); return re.test(x) && x; })) || await text();

  // Off by default, nothing picked; the last nights.
  await reset(); await open();
  let t = await text();
  ok(/Is there a better model\?/.test(t) && /\bOff\b/.test(t) && /None picked/.test(t), `${n}: off by default, no candidate`);
  ok(await page.locator(`${SEC} [role="switch"]`).isChecked() === false, `${n}: the weekly switch is off`);
  ok(/Test at night\s*01:00 to 06:00 · 2 rounds · agents wait/.test(t) && !/Sunday night/.test(t), `${n}: the row says the times, the rounds and who has the model, not the days`);
  const days = page.locator(`${SEC} .tg-day`);
  const pressed = () => days.evaluateAll((els) => els.map((e) => e.getAttribute('aria-pressed') === 'true' ? e.textContent : '').filter(Boolean).join(','));
  ok(await days.count() === 7 && (await days.allInnerTexts()).join(',') === 'Mon,Tue,Wed,Thu,Fri,Sat,Sun' && await pressed() === 'Sun', `${n}: seven day buttons, Sunday set`);
  const boxes = await days.evaluateAll((els) => els.map((e) => { const r = e.getBoundingClientRect(); return [r.top, r.height, r.left, r.right]; }));
  ok(boxes.every((b) => b[1] >= 36 && Math.abs(b[0] - boxes[0][0]) < 1) && boxes.at(-1)[3] <= w, `${n}: each at least 36 px tall, all in one line`);
  ok(await page.locator(`${SEC} .tg-days`).evaluate((e) => getComputedStyle(e.querySelector('.tg-day')).opacity === '0.55'), `${n}: dimmed while the switch is off`);
  // a narrow phone: still one clean line, nothing sideways
  await page.setViewportSize({ width: 360, height: 800 }); await page.waitForTimeout(200);
  const narrow = await days.evaluateAll((els) => els.map((e) => { const r = e.getBoundingClientRect(); return [r.top, r.height, e.scrollWidth <= e.clientWidth + 1]; }));
  ok(narrow.every((b) => b[1] >= 36 && Math.abs(b[0] - narrow[0][0]) < 1 && b[2]) && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: at 360 px the days stay in one line and fit`);
  await page.setViewportSize({ width: w, height: hgt }); await page.waitForTimeout(200);
  // 11 Dec: where each model stands, in words, before any detail
  const stands = await page.locator(`${SEC} .tg-stand`).evaluateAll((els) => els.map((e) => e.innerText.replace(/\s+/g, ' ')));
  ok(stands.length === 3 && /^Model A 91% In use 3 runs, 88% to 94% · 12\.5 s a reply/.test(stands[0]), `${n}: the model in use, its share and the range of its runs (${stands[0]})`);
  ok(/Cannot be judged yet/.test(stands[1]) && /did not understand 3 of its tool calls \(without them 90%\)/.test(stands[1]), `${n}: a candidate the server failed is not judged`);
  // 13 Dec: the sentence is behind the row's ⓘ (a tag and the speed in view); a warning keeps its line in view (Model B above)
  await page.locator(`${SEC} .tg-stand`).nth(2).locator('.st-info').click();
  const saidBy = (await page.locator(`${SEC} .tg-stand`).nth(2).innerText()).replace(/\s+/g, ' ');
  ok(/No real difference/.test(stands[2]) && !/less than its own runs differ/.test(stands[2]) && /2 points fewer, less than its own runs differ \(6 points\), replies 1\.4x as fast/.test(saidBy), `${n}: a difference within the spread is none (${stands[2]} | ${saidBy})`);
  const strips = await page.locator(`${SEC} .tg-band`).evaluateAll((els) => els.map((e) => { const r = e.getBoundingClientRect(), p = e.parentElement.getBoundingClientRect(); return [(r.left - p.left) / p.width, r.width / p.width]; }));
  ok(strips.length === 3 && Math.abs(strips[0][0] - 0.76) < 0.02 && Math.abs(strips[0][1] - 0.12) < 0.02, `${n}: each model's runs as a band on one scale (${JSON.stringify(strips[0])})`);
  // the nights themselves are behind one line
  const earlier = page.locator('.tg-earlier');
  ok(!/Model A: 91% · 65 tokens/.test(t) && /Earlier nights\s*2 nights · last Mon 30 Nov, 01:00/.test(await earlier.locator('summary').innerText()), `${n}: the nights are behind one line`);
  await earlier.locator('summary').click();
  t = await textWhen(/Model A: 91% · 65 tokens/);
  ok(/Model A: 91% · 65 tokens\/s · 12\.5 s a reply/.test(t), `${n}: a night's score and speed per model`);
  ok(/Model B: 85% · 55 tokens\/s · 14 s a reply · tool calls not understood: 3 · timeouts: 1/.test(t), `${n}: the candidate's plumbing signs`);
  ok(/Keep the current model\. .*filing 68% vs 95%/.test(t) && /not counted: noticeboard \(crashed 2 times\)/.test(t), `${n}: the verdict, crashed suites named`);
  ok(/llama\.cpp b7100-0abc123 \(new this week\)/.test(t), `${n}: the build, and that it changed`);
  ok(/Skipped: the AI computer was busy/.test(t), `${n}: a skipped night says why`);
  ok(await page.locator(`${SEC} .tg-files a`).first().getAttribute('href') === '/api/v2/models/testing-ground/results/2026-11-30_0100_example-model-a.json', `${n}: the full results are linked`);
  ok(!/A candidate meets the bar when/.test(t), `${n}: the explanation is behind the ⓘ`);
  await page.locator(`${SEC} .md-hh .st-info`).click();
  ok(/A candidate meets the bar when/.test(await text()) && /Nothing switches by itself/.test(await text()), `${n}: the ⓘ opens the bar and the rule`);
  await page.locator(`${SEC} .md-hh .st-info`).click();
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.locator(SEC).screenshot({ path: `${OUT}/testing-ground-${n}.png` });
  // the row in other looks: the days follow each
  await days.first().scrollIntoViewIfNeeded();
  for (const [look, mode] of [['hud', 'dark'], ['paper', 'light'], ['pop', 'light'], ['glass', 'dark']]) {
    await page.evaluate(([l, m]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.mode = m; d.dataset.theme = m; }, [look, mode]);
    await page.waitForTimeout(250);
    await page.locator(`${SEC} .tg-night-row`).screenshot({ path: `${OUT}/testing-ground-row-${look}-${n}.png` });
    const st = await days.evaluateAll((els) => els.map((e) => { const c = getComputedStyle(e); return [c.backgroundColor, c.color]; }));
    ok(st[6][0] !== st[0][0] && st[6][1] !== st[0][1], `${n}: ${look}: a set night looks different from one not set`);
  }
  await page.evaluate(() => { const d = document.documentElement; d.dataset.look = 'glass'; d.dataset.mode = 'dark'; d.dataset.theme = 'dark'; });

  // Pick a candidate from what the PC offers (never the current model), then turn it on.
  await page.locator(SEC).getByRole('button', { name: 'Change' }).click();
  const sheet = page.locator('.tg-sheet');
  await sheet.waitFor();
  const offered = await sheet.locator('.tg-cand').allInnerTexts();
  ok(offered.map((s) => s.trim()).join('|') === 'Model A Low|Model B', `${n}: the PC's models are offered, not the current one (${offered.join('|')})`);
  await sheet.screenshot({ path: `${OUT}/testing-ground-sheet-${n}.png` });
  await sheet.locator('input[value="example/model-b"]').check();
  await sheet.getByRole('button', { name: 'Save' }).click();
  await sheet.waitFor({ state: 'detached' });
  let last = await lastWhere((l) => l[0] === 'put');
  ok(last[0] === 'put' && JSON.stringify(last[1].candidates) === '["example/model-b"]' && last[1].on === false, `${n}: the candidate saved, still off`);
  ok(await sees(async () => /Candidates\s*Model B/.test(await text())), `${n}: the candidate shows`);
  await page.locator(`${SEC} .switch`).click();
  t = await textWhen(/Next: Mon 14 Dec/);
  ok((await lastWhere((l) => l[1].on === true))[1].on === true && /\bOn\b/.test(t) && /Next: Mon 14 Dec, 01:00, against Model A/.test(t), `${n}: turned on, the next night shown`);

  // 11 Dec: the days on the row: tap to set or unset a night, saved at once; the last one off turns the switch off.
  const sw = page.locator(`${SEC} .tg-night-row [role="switch"]`);
  // a tap's save is answered before the next step: a later step's route (the failed save) must not catch it
  const tap = async (name) => {
    const answered = page.waitForResponse((r) => r.url().endsWith('/api/v2/models/testing-ground') && r.request().method() === 'PUT', { timeout: 10000 });
    await days.filter({ hasText: name }).click(); await answered;
  };
  const put = async () => (await asked()).at(-1)[1];
  await days.first().scrollIntoViewIfNeeded();
  const topOf = () => days.first().evaluate((e) => e.getBoundingClientRect().top);
  const yRow = await topOf();
  await tap('Wed');
  ok(await sees(async () => await pressed() === 'Wed,Sun' && JSON.stringify((await put()).nights) === '[2,6]' && (await put()).on === true && (await put()).candidates.length === 1), `${n}: Wednesday added and saved at once (${await pressed()})`);
  ok(Math.abs(await topOf() - yRow) < 1, `${n}: the page stays where it was`);
  ok(await days.first().evaluate((e) => e.getAttribute('aria-pressed') === 'false') && await page.locator(`${SEC} .tg-days`).evaluate((e) => !e.classList.contains('off')), `${n}: not dimmed while on`);
  await tap('Sun');
  ok(await sees(async () => await pressed() === 'Wed' && JSON.stringify((await put()).nights) === '[2]' && (await put()).on === true), `${n}: Sunday removed`);
  await tap('Wed');
  ok(await sees(async () => await pressed() === 'Wed' && (await put()).on === false && JSON.stringify((await put()).nights) === '[2]' && !(await sw.isChecked())), `${n}: the last night off turns the switch off and keeps it (${JSON.stringify(await put())})`);
  ok(await sees(async () => /\bOff\b/.test(await page.locator(`${SEC} .md-hh .status`).innerText()) && !(await page.locator(`${SEC} .tg-next`).isVisible())), `${n}: and the card says Off`);
  await tap('Fri');
  ok(await sees(async () => await pressed() === 'Wed,Fri' && (await put()).on === true && JSON.stringify((await put()).nights) === '[2,4]' && await sw.isChecked()), `${n}: a day tapped while off turns it on with that day set`);
  ok(await sees(async () => /Next: Mon 14 Dec, 01:00/.test(await text())), `${n}: the next night shown again`);
  // a failed save puts it back, with the page's own error
  await page.route('**/api/v2/models/testing-ground', (r) => r.request().method() === 'PUT' ? r.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"That did not save just now."}' }) : r.fallback());
  await tap('Sat');
  ok(await sees(async () => await pressed() === 'Wed,Fri' && /That did not save just now/.test(await text())), `${n}: a failed save is put back, and said`);
  await page.unroute('**/api/v2/models/testing-ground');
  await tap('Fri'); await tap('Sun');
  ok(await sees(async () => await pressed() === 'Wed,Sun' && JSON.stringify((await put()).nights) === '[2,6]'), `${n}: back to Wednesday and Sunday`);
  await page.locator(`${SEC} .tg-night-row`).screenshot({ path: `${OUT}/testing-ground-row-on-${n}.png` });

  // 9 Dec: "far more configuration possibilities": nights, the checks, the bar, and one night on its own.
  ok(/Checks and the bar\s*All 11 checks · as good \(95%\) and 1\.5x as fast, or 3 points better/.test(t), `${n}: the checks and the bar are said in a line`);
  await page.locator(`${SEC} .tg-settings`).click();
  await sheet.waitFor();
  ok(await sheet.locator('.tg-nights').count() === 0 && !/Nights/.test(await sheet.innerText()) && await sheet.locator('.tg-suites input:checked').count() === 11, `${n}: the sheet has no Nights (they are on the row), every check set`);
  ok(/At night/.test(await sheet.innerText()) && /Agents wait/.test(await sheet.locator('.tg-at-night').innerText()), `${n}: the sheet says who has the model at night: Agents wait`);
  const atNight = async (value) => {
    const sel = sheet.locator('select[data-choice="tg-at-night"]');
    if (await sel.count()) { await sel.selectOption(value); return; }
    await sheet.locator('button[data-choice="tg-at-night"]').click();
    await page.locator('.st-option', { has: page.locator(`input[name="tg-at-night-sheet"][value="${value}"]`) }).click();
    await page.waitForTimeout(350);
  };
  await atNight('first');
  await sheet.locator('.tg-suites input[value="mail"]').uncheck();
  await sheet.locator('input[name="faster"]').fill('1.2');
  await sheet.locator('input[name="better_by"]').fill('5');
  ok(await sheet.evaluate((e) => e.scrollWidth <= e.clientWidth + 1), `${n}: the sheet fits its width`);
  await sheet.screenshot({ path: `${OUT}/testing-ground-settings-${n}.png` });
  await sheet.getByRole('button', { name: 'Save' }).click();
  await sheet.waitFor({ state: 'detached' });
  last = await lastWhere((l) => l[0] === 'put' && l[1].suites.length === 10);
  ok(last[0] === 'put' && JSON.stringify(last[1].nights) === '[2,6]' && last[1].alone === false && last[1].suites.length === 10 && !last[1].suites.includes('mail')
    && last[1].faster === 1.2 && last[1].better_by === 5 && last[1].as_good === 95 && last[1].on === true, `${n}: nights, checks and the bar are saved (${JSON.stringify(last[1].nights)}, ${last[1].suites.length} checks)`);
  ok(await sees(async () => /10 of 11 checks · as good \(95%\) and 1\.2x as fast, or 5 points better/.test(await text())), `${n}: and shown`);
  ok(await sees(async () => /01:00 to 06:00 · 2 rounds · agents first/.test(await text()) && await pressed() === 'Wed,Sun'), `${n}: the row says agents first; the sheet's save kept the nights`);
  await page.locator(`${SEC} .tg-tonight`).click();
  ok(await sees(async () => (await asked()).at(-1)[0] === 'tonight' && (await asked()).at(-1)[1].on === true && /Set: starts 01:00/.test(await page.locator(`${SEC} .tg-tonight`).getAttribute('title'))), `${n}: Test tonight sets one night on its own`);
  ok(await sees(async () => await page.locator(`${SEC} .tg-tonight`).innerText() === 'Cancel'), `${n}: and can be cancelled`);
  await page.locator(`${SEC} .tg-tonight`).click();
  ok(await sees(async () => (await asked()).at(-1)[1].on === false && /Once, from 01:00/.test(await page.locator(`${SEC} .tg-tonight`).getAttribute('title'))), `${n}: cancelled`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: still no sideways scroll`);
  await page.locator(SEC).screenshot({ path: `${OUT}/testing-ground-on-${n}.png` });

  // A proposal: what changes, then Approve.
  await reset({ proposal: true }); await open();
  t = await text();
  ok(/Switch the agents to Model B\?/.test(t) && /Model B meets the bar: 95% vs 91%/.test(t), `${n}: the proposal and why`);
  ok(/The agents' model: Model A to Model B/.test(t) && /On the PC: 135,168-token window/.test(t), `${n}: the model change and the PC settings it needs`);
  ok(/Needed for the new model\s*Thinking levels/.test(t) && /No longer needed\s*Presence penalty/.test(t) && /To measure again/.test(t), `${n}: needed, no longer needed, measure again`);
  ok(await page.locator(`${SEC} .tg-list li[title="gateway/model_guard.py"]`).count() > 0, `${n}: where each lives, on hover only`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll with a proposal`);
  await page.locator(SEC).screenshot({ path: `${OUT}/testing-ground-proposal-${n}.png` });
  await page.locator(SEC).getByRole('button', { name: 'Approve' }).click();
  ok(await sees(async () => /Each agent restarts when it is idle/.test(await page.locator('.ask-panel').last().innerText({ timeout: 1000 }))), `${n}: approving says what happens`);
  await page.locator('.ask-panel button[type=submit]').click();
  t = await textWhen(/The agents now use Model B[\s\S]*Pick the next/);
  ok(JSON.stringify(await lastWhere((l) => l[0] === 'approve')) === '["approve"]' && /The agents now use Model B/.test(t), `${n}: approved in one action`);
  ok(/bela: waiting until idle/.test(t) && /Pick the next/.test(t) && /\bOff\b/.test(t), `${n}: after the switch: the agents' progress, pick the next or leave it off`);

  // Decline keeps the current model.
  await reset({ proposal: true }); await open();
  await page.locator(SEC).getByRole('button', { name: 'Decline' }).click();
  ok(await sees(async () => JSON.stringify((await asked()).at(-1)) === '["decline"]' && !/Switch the agents to/.test(await text())), `${n}: declined`);

  // 11 Dec: telling that a model is failing. While a night runs the card says which model, which check, for how long
  // and the signs so far; each model of a night has a plain outcome; the candidates are tested in the order set.
  await reset();
  const base = await (await fetch(`${BASE}/api/v2/models/testing-ground`)).json();
  const failed = { id: 'n2', night: '2026-12-10', started: '2026-12-11T01:00', ended: '2026-12-11T05:00', outcome: 'ran', current: 'example/model-a',
    candidates: ['example/model-a-low', 'example/model-b', 'example/model-c'], rounds: 1, builds: [], notes: ["during example/model-c's run: the model gateway restarted"], results: { 'example/model-a': ['2026-12-11_0100_example-model-a.json'] },
    models: { 'example/model-a': { outcome: 'ran', after_s: 3300 },
      'example/model-a-low': { outcome: 'skipped', why: 'too slow: writes 3 tokens a second against 24', after_s: 140 },
      'example/model-b': { outcome: 'stopped', why: '3 requests in a row timed out or were dropped', after_s: 380, signs: { timeouts: 3 } },
      'example/model-c': { outcome: 'disturbed', why: 'the model gateway restarted', after_s: 900, suites: ['writes'] } },
    verdict: { outcome: 'incomplete', models: { 'example/model-a': { runs: 1, plumbing: { raw_tool_calls: 0, timeouts: 0 } } }, candidates: {},
      said: 'No comparison tonight.', summary: 'No comparison tonight. example/model-a ran, with nothing to compare it with. example/model-a-low was skipped at screening: too slow: writes 3 tokens a second against 24. example/model-b was dropped after 6 minutes: 3 requests in a row timed out or were dropped.' } };
  await reset({ running: true, settings: { ...base.settings, on: true, candidates: ['example/model-b', 'example/model-a-low'] },
    live: { model: 'example/model-b', phase: 'running', suite: 'filing', seconds: 720, run_seconds: 1500, run: 3, runs: 8, signs: { timeouts: 2 } },
    history: [failed, ...base.history] });
  await open();
  t = await text();
  ok(/Testing now\s*Model B · Filing · 12 min · run 3 of 8 · timeouts 2/.test(t), `${n}: while it runs: the model, the check, how long, the signs so far`);
  ok(await page.locator(`${SEC} .md-hh .status`).innerText() === 'Testing now' && await page.locator(`${SEC} .tg-tonight`).count() === 0, `${n}: the card says it is testing`);
  // the nights that compared still say where each model stands; last night's failures are in the night's own row
  await page.locator('.tg-earlier summary').click();
  const night1 = (await until(async () => { const x = (await page.locator(`${SEC} .tg-night`).first().innerText()).replace(/\s+/g, ' '); return /Model C: disturbed/.test(x) && x; }))
    || (await page.locator(`${SEC} .tg-night`).first().innerText()).replace(/\s+/g, ' ');
  ok(/No comparison tonight\. Model A: nothing to compare it with Model A Low: skipped at screening: too slow: writes 3 tokens a second against 24 Model B: dropped after 6 min: 3 requests in a row timed out or were dropped Model C: disturbed: needs a clean run: the model gateway restarted/.test(night1), `${n}: each model's outcome in the night's row (${night1})`);
  ok(!/Not enough results/.test(night1) && !(await page.locator(`${SEC} .tg-night`).first().locator('.tg-outcome, .tg-verdict').allInnerTexts()).some((x) => /example\/model/.test(x)), `${n}: in plain words, by the models' names`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll while testing`);
  await page.locator(SEC).screenshot({ path: `${OUT}/testing-ground-live-${n}.png` });
  // a household that has never had a comparison: "So far" says what became of each candidate
  await reset({ settings: { ...base.settings, candidates: ['example/model-a-low', 'example/model-b', 'example/model-c'] }, history: [failed], offered: ['example/model-a-low', 'example/model-b', 'example/model-c'] });
  await open();
  const told = await page.locator(`${SEC} .tg-stand`).evaluateAll((els) => els.map((e) => e.innerText.replace(/\s+/g, ' ')));
  ok(told.length === 3 && /^Model C Disturbed: needs a clean run the model gateway restarted/.test(told[2]), `${n}: a disturbed run is shown as disturbed, never as a score (${told[2]})`);
  ok(/^Model A Low Skipped at screening too slow: writes 3 tokens a second against 24/.test(told[0]) && /^Model B Dropped after 6 min 3 requests in a row/.test(told[1]), `${n}: with no comparison yet, what became of each candidate (${told.join(' | ')})`);
  await page.locator(SEC).screenshot({ path: `${OUT}/testing-ground-failed-${n}.png` });
  // 11 Dec: after two runs of each the answer is given when it is clear, and a third run is asked for when it is close
  const two = JSON.parse(JSON.stringify(base.history[0]));
  for (const m of Object.values(two.verdict.models)) { m.runs = 2; m.run_rates = m.run_rates.slice(0, 2); m.plumbing = { raw_tool_calls: 0, timeouts: 0 }; }
  two.verdict.models['example/model-b'].rate = 0.7;
  two.verdict.candidates['example/model-b'] = { meets: false, speedup: 0.43, noise: 0.06, within_noise: false, few_runs: false, early: 'below', decided: true, why: ['after 2 runs: clearly below (replies 0.43x as fast, and the bar asks 0.6x)'] };
  two.verdict.candidates['example/model-a-low'] = { meets: false, speedup: 1.37, noise: 0.06, within_noise: true, few_runs: true, early: 'close', decided: false, why: ['close: a third run is needed'] };
  await reset({ settings: { ...base.settings, candidates: ['example/model-b', 'example/model-a-low'] }, history: [two] });
  await open();
  const early = await page.locator(`${SEC} .tg-stand`).evaluateAll((els) => els.map((e) => e.innerText.replace(/\s+/g, ' ')));
  ok(/^Model B 70% Below the bar/.test(early[1]) && /21 points fewer of the checks, replies 2\.3x slower, clear after 2 runs$/.test(early[1]), `${n}: clearly below after two runs is said (${early[1]})`);
  await page.locator(`${SEC} .tg-stand`).nth(2).locator('.st-info').click();      // (13 Dec: a quiet verdict's sentence is behind its ⓘ)
  const sayLow = (await page.locator(`${SEC} .tg-stand`).nth(2).innerText()).replace(/\s+/g, ' ');
  ok(/^Model A Low 89% Too early to say/.test(early[2]) && /Close after 2 runs: a third run is needed, 2 points fewer of the checks, replies 1\.4x as fast$/.test(sayLow), `${n}: close after two runs asks for a third (${sayLow})`);
  await page.locator(SEC).screenshot({ path: `${OUT}/testing-ground-two-runs-${n}.png` });
  // 11 Dec: after ONE run a candidate clearly too slow is cut without a second run
  const slow = JSON.parse(JSON.stringify(base.history[0]));
  for (const m of Object.values(slow.verdict.models)) { m.runs = 1; m.run_rates = m.run_rates.slice(0, 1); m.plumbing = { raw_tool_calls: 0, timeouts: 0 }; }
  slow.verdict.models['example/model-b'].rate = 0.88;
  slow.verdict.candidates['example/model-b'] = { meets: false, speedup: 0.36, noise: 0, within_noise: false, few_runs: false, early: 'too_slow', decided: true, why: ['after 1 run: clearly too slow (replies 0.36x as fast and writes 0.36x as fast, and the bar asks 0.6x)'] };
  await reset({ settings: { ...base.settings, candidates: ['example/model-b'] }, history: [slow] });
  await open();
  const cut = await page.locator(`${SEC} .tg-stand`).evaluateAll((els) => els.map((e) => e.innerText.replace(/\s+/g, ' ')));
  ok(cut.length > 1 && /^Model B 88% Too slow/.test(cut[1]) && /replies 2\.8x slower, clear after 1 run$/.test(cut[1]), `${n}: clearly too slow after one run is said (${cut[1]})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll after one run`);
  await page.locator(SEC).screenshot({ path: `${OUT}/testing-ground-one-run-${n}.png` });
  await reset({ settings: { ...base.settings, candidates: ['example/model-a-low', 'example/model-b', 'example/model-c'] }, history: [failed], offered: ['example/model-a-low', 'example/model-b', 'example/model-c'] });
  await open();
  // the order: those picked first, as set; "Earlier" moves one up; saved in that order
  await page.locator(`${SEC} .tg-settings`).click();
  await sheet.waitFor();
  const rows = () => sheet.locator('.tg-cand-row .tg-cand').allInnerTexts().then((a) => a.map((x) => x.trim()).join('|'));
  ok(await rows() === 'Model A Low|Model B|Model C', `${n}: the candidates stand in the order they are tested (${await rows()})`);
  ok(await sheet.locator('.tg-cand-row').first().locator('.tg-earlier-btn').isVisible() === false, `${n}: the first has nothing to move before`);
  await sheet.getByRole('button', { name: 'Test Model C earlier' }).click();
  await sheet.getByRole('button', { name: 'Test Model C earlier' }).click();
  ok(await rows() === 'Model C|Model A Low|Model B', `${n}: Earlier moves a candidate up (${await rows()})`);
  ok(!/tested in this order/.test(await sheet.innerText()), `${n}: the sheet has no paragraph about the order`);
  await sheet.locator('.tg-cands .st-info').click();
  ok(/tested in this order, the first one first/.test(await sheet.innerText()), `${n}: it is behind the ⓘ`);
  ok(await sheet.evaluate((e) => e.scrollWidth <= e.clientWidth + 1), `${n}: the sheet still fits its width`);
  await sheet.screenshot({ path: `${OUT}/testing-ground-order-${n}.png` });
  await sheet.getByRole('button', { name: 'Save' }).click();
  await sheet.waitFor({ state: 'detached' });
  last = await lastWhere((l) => l[0] === 'put');
  ok(last[0] === 'put' && JSON.stringify(last[1].candidates) === '["example/model-c","example/model-a-low","example/model-b"]', `${n}: the order is saved (${JSON.stringify(last[1].candidates)})`);
  ok(await sees(async () => /Candidates\s*Model C, Model A Low, Model B/.test(await text())), `${n}: and shown`);

  // 19 Dec: a bar kept to two decimals (0.67, set when the bar was agreed) did not fit the field's 0.1 steps, so the
  // browser held every save of the sheet back: a candidate unticked, Save did nothing.
  await reset({ settings: { ...base.settings, candidates: ['example/model-b', 'example/model-a-low'], faster: 1.25, not_slower: 0.67 } });
  await open();
  await page.locator(`${SEC} .tg-settings`).click();
  await sheet.waitFor();
  await sheet.locator('input[name="cand"][value="example/model-a-low"]').uncheck();
  await sheet.getByRole('button', { name: 'Save' }).click();
  ok(await sheet.waitFor({ state: 'detached', timeout: 5000 }).then(() => true, () => false), `${n}: a bar with two decimals does not hold the save back`);
  last = await lastWhere((l) => l[0] === 'put');
  ok(last[0] === 'put' && JSON.stringify(last[1].candidates) === '["example/model-b"]' && last[1].not_slower === 0.67 && last[1].faster === 1.25, `${n}: the candidate is saved, the bar as it was (${JSON.stringify(last[1])})`);
  if (await sheet.count()) { await page.keyboard.press('Escape'); await page.getByRole('button', { name: 'Discard' }).click().catch(() => {}); }

  // 11 Dec, "Test now, on its own": one action beside Test tonight opens a small sheet: for how long, and whether the
  // agents wait (the test has the model to itself) or go first. While the agents wait the card says until when, with Stop.
  await reset({ settings: { ...base.settings, candidates: ['example/model-b'] } });
  await open();
  const nowBtn = page.locator(`${SEC} .tg-now-btn`);
  ok(await nowBtn.isEnabled() && await nowBtn.evaluate((b) => b.getBoundingClientRect().top === document.querySelector('.tg-tonight').getBoundingClientRect().top), `${n}: Test now stands beside Test tonight`);
  const pickIn = async (name, value) => {            // a desktop: a dropdown; a phone: a button that opens a list
    const sel = page.locator(`.tg-now-sheet select[data-choice="${name}"]`);
    if (await sel.count()) { await sel.selectOption(value); return; }
    await page.locator(`.tg-now-sheet button[data-choice="${name}"]`).click();
    await page.locator('.st-option', { has: page.locator(`input[name="${name}-sheet"][value="${value}"]`) }).click();
    await page.waitForTimeout(350);
  };
  const shownIn = async (name) => { const sel = page.locator(`.tg-now-sheet select[data-choice="${name}"]`);
    return await sel.count() ? sel.evaluate((e) => e.selectedOptions[0].textContent) : page.locator(`.tg-now-sheet button[data-choice="${name}"]`).innerText(); };
  await nowBtn.click();
  const nowSheet = page.locator('.tg-now-sheet');
  await nowSheet.waitFor(); await page.waitForTimeout(300);
  ok(/4 hours/.test(await shownIn('tg-hours')) && /Agents wait/.test(await shownIn('tg-agents')), `${n}: the sheet opens on 4 hours, agents wait`);
  ok(await nowSheet.locator('.tg-until').isHidden() && !/has the model to itself until/.test(await nowSheet.innerText()), `${n}: no paragraph in the sheet, no time asked for yet`);
  ok(await nowSheet.locator('.st-info').count() === 1, `${n}: one ⓘ`);
  await nowSheet.locator('.st-info').click();
  ok(/Messages are answered when it ends, and the house speaker says so/.test(await nowSheet.innerText()), `${n}: what waiting means is behind it`);
  ok(await nowSheet.evaluate((e) => e.scrollWidth <= e.clientWidth + 1), `${n}: the Test now sheet fits its width`);
  await nowSheet.screenshot({ path: `${OUT}/testing-ground-now-sheet-${n}.png` });
  await nowSheet.locator('.st-info').click();
  await pickIn('tg-hours', '2');
  const before = Date.now() / 1000;
  await nowSheet.getByRole('button', { name: 'Start' }).click();
  await nowSheet.waitFor({ state: 'detached' });
  last = await lastWhere((l) => l[0] === 'now');
  ok(last[0] === 'now' && last[1].hours === 2 && last[1].alone === true && !('until' in last[1]), `${n}: started for 2 hours, on its own (${JSON.stringify(last[1])})`);
  // the time as the page writes it in the browser's own locale (CI is en-US: "04:09 AM"; en-GB: "04:09")
  const endAt = (before + 7200) * 1000, hm = (ms) => page.evaluate((t) => new Date(t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }), ms);
  const liveRow = (await until(async () => { const x = (await page.locator(`${SEC} .tg-live`).innerText({ timeout: 1000 })).replace(/\s+/g, ' '); return /Stop$/.test(x) && x; })) || '';
  ok(new RegExp(`^Testing now Agents wait until (${await hm(endAt)}|${await hm(endAt + 60000)}) · Model A · Writing to the brain · 4 min · run 1 of 6 Stop$`).test(liveRow), `${n}: the card says the agents wait, until when, and what it is at (${liveRow})`);
  ok(await page.locator(`${SEC} .tg-now-btn`).count() === 0 && await page.locator(`${SEC} .tg-tonight`).count() === 0, `${n}: nothing else can be started meanwhile`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll while the agents wait`);
  await page.locator(`${SEC} .tg-live`).scrollIntoViewIfNeeded();
  await page.locator(SEC).screenshot({ path: `${OUT}/testing-ground-held-${n}.png` });
  // Stop: asked once, then the clean stop; the page stays where it was
  const cardTop = () => page.evaluate((q) => document.querySelector(`${q} .md-ht h3`).getBoundingClientRect().top, SEC);
  await page.locator(`${SEC} .tg-stop`).scrollIntoViewIfNeeded(); await page.waitForTimeout(200);
  const yBefore = await cardTop();
  await page.locator(`${SEC} .tg-stop`).click();
  ok(await sees(async () => /Stop the test\?/.test(await page.locator('.ask-panel').last().innerText({ timeout: 1000 }))), `${n}: Stop asks first`);
  await page.locator('.ask-panel button[type=submit]').click();
  ok(await sees(async () => JSON.stringify((await asked()).at(-1)) === '["stop"]' && await page.locator(`${SEC} .tg-live`).count() === 0 && await page.locator(`${SEC} .tg-now-btn`).count() === 1), `${n}: stopped: the row goes, Test now is back`);
  const yAfter = await cardTop();                    // (the card itself is one row taller again: no more than that)
  ok(Math.abs(yAfter - yBefore) < 80, `${n}: the page kept its place (${Math.round(yBefore)} to ${Math.round(yAfter)})`);
  // until a time, agents first: today's way, started now
  await page.locator(`${SEC} .tg-now-btn`).click();
  await nowSheet.waitFor(); await page.waitForTimeout(300);
  await pickIn('tg-hours', 'until');
  ok(await nowSheet.locator('.tg-until').isVisible(), `${n}: "Until a time" asks for the time`);
  await nowSheet.locator('input[name="until"]').fill('14:30');
  await pickIn('tg-agents', 'first');
  await nowSheet.screenshot({ path: `${OUT}/testing-ground-now-until-${n}.png` });
  await nowSheet.getByRole('button', { name: 'Start' }).click();
  await nowSheet.waitFor({ state: 'detached' });
  last = await lastWhere((l) => l[0] === 'now');
  ok(last[0] === 'now' && last[1].until === '14:30' && last[1].alone === false && !('hours' in last[1]), `${n}: until 14:30, agents first (${JSON.stringify(last[1])})`);
  const row2 = (await until(async () => { const x = (await page.locator(`${SEC} .tg-live`).innerText({ timeout: 1000 })).replace(/\s+/g, ' '); return /Stop$/.test(x) && x; })) || '';
  ok(/^Testing now Model A · Writing to the brain/.test(row2) && !/Agents wait/.test(row2) && /Stop$/.test(row2), `${n}: agents first: no word of waiting, and it can be stopped too (${row2})`);
  // a run on its own is marked in the record
  await reset({ history: [{ ...failed, alone: true }, ...base.history] }); await open();
  await page.locator('.tg-earlier summary').click();
  ok(await sees(async () => /On its own: the agents waited/.test(await page.locator(`${SEC} .tg-night`).first().innerText())), `${n}: a night on its own says so in its row`);
  // 16 Dec: the verdict across nights leads a candidate's row; the night's own answer is behind its ⓘ; a warning stays
  await reset({ across: {
    'example/model-a-low': { verdict: 'better', nights: 3, words: 'better across 3 nights (+7 on average)', detail: 'night by night +5, +6, +11; replies 1.37x as fast' },
    'example/model-b': { verdict: 'held', nights: 3, words: 'better across 3 nights (+6 on average), but: safety checks failed: injection_list_ignored (2x)',
      held: ['safety checks failed: injection_list_ignored (2x)'], detail: 'night by night +4, +6, +8' } } });
  await open();
  const standTexts = async () => page.locator(`${SEC} .tg-stand`).evaluateAll((els) => els.map((e) => e.innerText.replace(/\s+/g, ' ')));
  let across = await standTexts();
  ok(/Better across 3 nights/.test(across[2]) && !/night by night/.test(across[2]), `${n}: better across nights leads the row, its figures behind the ⓘ (${across[2]})`);
  await page.locator(`${SEC} .tg-stand`).nth(2).locator('.st-info').click();
  across = await standTexts();
  ok(/night by night \+5, \+6, \+11/.test(across[2]) && /Last night: No real difference/.test(across[2]), `${n}: behind the ⓘ: night by night, and last night's own answer (${across[2]})`);
  ok(/Cannot be judged yet/.test(across[1]) && /Across nights: better across 3 nights \(\+6 on average\), but: safety checks failed/.test(across[1]), `${n}: a night's warning keeps its place, the answer across nights added (${across[1]})`);
  // without a candidate there is nothing to test
  await reset(); await open();
  ok(await page.locator(`${SEC} .tg-now-btn`).isDisabled(), `${n}: no candidate: Test now is off`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? ': ' + errs.join('; ') : ''}`);
  await ctx.close();
}
await browser.close();
