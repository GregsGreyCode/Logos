// Models › Manage › Model fixes (15 Dec, gateway/ui/model-fixes.js): each model profile is a panel, the agents' model first
// (In use), then the candidates' (Candidate), then any other model; each fix a row with how often it acted this week, a switch
// for what the guard does, and what/why/since behind its ⓘ. A switch saves in place: the page keeps its place and the focus;
// a failed save puts the switch back and says why. 44 px to tap on a phone; no sideways scroll on a phone or a wide desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = (fail = false, improvement = false) => fetch(`${BASE}/__model_fixes`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ fail, improvement }) });
const asked = async () => (await fetch(`${BASE}/__model_fixes`)).json();
const SEC = 'section[aria-label="Model fixes"]';
const PANEL = (name) => `${SEC} section[aria-label="${name} fixes"]`;
const ROW = (name, fix) => `${PANEL(name)} .st-row[data-fix="${fix}"]`;

for (const [w, hgt, mob, n] of [[390, 844, true, 'phone'], [1920, 1080, false, 'wide']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob, locale: 'en-US' });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await reset();
  await page.goto(`${BASE}/#/models/manage`);
  await page.waitForSelector(SEC);
  await page.waitForTimeout(300);

  // Model improvement off (every install's start): no Proposed rows, no Last review
  ok(await page.locator(`${SEC} .mf-proposed`).count() === 0 && await page.locator(`${SEC} .mi-panel .mi-backend`).count() === 0, `${n}: with Model improvement off, only its switch shows`);
  const heads = await page.locator(`${SEC} .md-panel:not(.mi-panel) h3`).allInnerTexts();
  ok(heads.join('|') === 'Qwen3.6|Qwen4|Any other model', `${n}: the agents' model first, then the candidate's, then any other (${heads.join('|')})`);
  ok((await page.locator(`${PANEL('Qwen3.6')} .mf-tag`).innerText()) === 'In use' && (await page.locator(`${PANEL('Qwen4')} .mf-tag`).innerText()) === 'Candidate'
    && await page.locator(`${PANEL('Any other model')} .mf-tag`).count() === 0, `${n}: In use and Candidate are marked, nothing else`);
  // a row's words, its ⓘ's letter left out
  const text = async (sel) => (await page.locator(sel).evaluate((e) => { const c = e.cloneNode(true); c.querySelectorAll('.st-info').forEach((b) => b.remove()); document.body.append(c); const t = c.innerText; c.remove(); return t; })).replace(/\s+/g, ' ').trim();
  ok(/Presence penalty 1,204 requests/.test(await text(ROW('Qwen3.6', 'guard-presence-penalty'))), `${n}: how often a fix acted this week`);
  ok(/Loop watch 2 cut/.test(await text(ROW('Qwen3.6', 'guard-loop-watch'))), `${n}: loop cuts counted`);
  ok(/Heal tool calls written as text 4 healed/.test(await text(ROW('Qwen4', 'guard-heal-tool-calls'))), `${n}: healed tool calls counted`);
  ok(/Heal tool calls written as text Off/.test(await text(ROW('Qwen3.6', 'guard-heal-tool-calls')))
    && !(await page.locator(`${ROW('Qwen3.6', 'guard-heal-tool-calls')} [role="switch"]`).isChecked()), `${n}: a fix the profile has off shows off`);
  ok(/When a tool refuses In instructions/.test(await text(ROW('Qwen4', 'rule-refused-tool')))
    && await page.locator(`${ROW('Qwen4', 'rule-refused-tool')} [role="switch"]`).count() === 0, `${n}: a rule is named, with no switch (it is not the guard's)`);
  // no explanatory paragraphs in view: what/why/since are behind the ⓘ; no "you"
  const all = await page.locator(SEC).innerText();
  ok(!/The model guard adds presence_penalty/.test(all) && !/Why:/.test(all), `${n}: what and why are not in view`);
  ok(!/\byou\b|\byour\b/i.test(all), `${n}: no "you" on the page`);
  await page.locator(`${ROW('Qwen3.6', 'guard-presence-penalty')} .st-info`).evaluate((e) => e.scrollIntoView({ block: 'center' }));
  await page.locator(`${ROW('Qwen3.6', 'guard-presence-penalty')} .st-info`).click();
  const more = await text(`${ROW('Qwen3.6', 'guard-presence-penalty')} .st-more`);
  ok(/The model guard adds presence_penalty 1\.5/.test(more) && /Why: four replies lost/.test(more) && /Since 20 Nov\./.test(more), `${n}: the ⓘ holds what, why and since`);
  await page.locator(`${ROW('Qwen3.6', 'guard-presence-penalty')} .st-info`).click();
  await page.locator(`${PANEL('Qwen4')} .md-hh .st-info`).click();
  ok(/For qwen\/qwen4\*\./.test(await text(PANEL('Qwen4'))) && /temperature 1, top p 0\.95/.test(await text(PANEL('Qwen4'))), `${n}: the profile's ⓘ says its models and sampling`);
  await page.locator(`${PANEL('Qwen4')} .md-hh .st-info`).click();

  // 44 px to tap: the switches and the ⓘ
  const sizes = await page.locator(`${SEC} .mf-list .switch`).evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height));
  ok(sizes.length >= 10 && sizes.every((x) => x >= 44), `${n}: every switch is at least 44 px tall (${Math.min(...sizes)})`);
  if (mob) {
    // the ⓘ is drawn 22 px; the place to tap is its ::before, around it
    const infos = await page.locator(`${SEC} .mf-list .st-info`).evaluateAll((els) => els.map((e) => {
      const r = e.getBoundingClientRect(), b = getComputedStyle(e, '::before');
      return Math.min(r.width - parseFloat(b.left) - parseFloat(b.right), r.height - parseFloat(b.top) - parseFloat(b.bottom)); }));
    ok(infos.every((x) => x >= 44), `${n}: every ⓘ has 44 px to tap (${Math.min(...infos)})`);
  }
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  if (!mob) {
    const tops = await page.locator(`${SEC} .md-panel:not(.mi-panel)`).evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
    ok(new Set(tops).size === 1, `${n}: the three profiles side by side on a wide screen`);
  }

  // a switch: saved in place, the page keeps its place and the focus
  const sw = page.locator(`${ROW('Qwen3.6', 'guard-loop-watch')} [role="switch"]`);
  const swl = page.locator(`${ROW('Qwen3.6', 'guard-loop-watch')} label.switch`);
  await sw.evaluate((e) => e.scrollIntoView({ block: 'center' }));
  const y0 = await sw.evaluate((e) => e.getBoundingClientRect().top);
  await swl.click();
  const got = await until(async () => (await asked()).at(-1));
  ok(got && got.profile === 'qwen3.6' && got.fix === 'guard-loop-watch' && got.on === false, `${n}: the switch is saved (${JSON.stringify(got)})`);
  ok(await until(async () => /Loop watch Off/.test(await text(ROW('Qwen3.6', 'guard-loop-watch')))), `${n}: the row says Off`);
  ok(Math.abs((await sw.evaluate((e) => e.getBoundingClientRect().top)) - y0) < 1, `${n}: the page did not move`);
  ok(await sw.evaluate((e) => document.activeElement === e), `${n}: the focus stays on the switch`);
  await page.locator(`${ROW('Qwen3.6', 'guard-loop-watch')} .st-info`).click();
  ok(/Switched off by gary on/.test(await text(`${ROW('Qwen3.6', 'guard-loop-watch')} .st-more`)), `${n}: the ⓘ says who switched it off`);
  await page.screenshot({ path: `${OUT}/model-fixes-${n}-page.png`, fullPage: false });
  await page.locator(SEC).screenshot({ path: `${OUT}/model-fixes-${n}.png` });

  // a save that fails: the switch goes back, and the panel says why
  await reset(true);
  const heal = page.locator(`${ROW('Qwen4', 'guard-heal-tool-calls')} [role="switch"]`);
  await heal.evaluate((e) => e.scrollIntoView({ block: 'center' }));
  await page.locator(`${ROW('Qwen4', 'guard-heal-tool-calls')} label.switch`).click();
  ok(await until(async () => /did not get it/.test(await text(`${PANEL('Qwen4')} .mf-status`))), `${n}: a failed save says why`);
  ok(await heal.isChecked(), `${n}: and the switch is back on`);

  // Model improvement on (15 Dec): the last review's line, a Proposed row in its profile's panel with Approve and Reject
  await reset(false, true);
  await page.goto(`${BASE}/#/models/manage?at=fixes`);
  await page.waitForSelector(`${SEC} .mf-proposed`);
  await page.waitForTimeout(400);
  ok(await page.locator('section[data-panel="fixes"] .mi-switch').count() === 1, `${n}: Model improvement's own panel heads the fixes`);
  const PROP = (name, id) => `${PANEL(name)} .st-row[data-proposal="${id}"]`;
  ok(/Cooler sampling while thinking Proposed · new settings for The card's sampling/.test(await text(PROP('Qwen4', 'rv-1'))), `${n}: a proposed fix is a Proposed row in its profile's panel`);
  ok(/Heal tool calls on Qwen3.6 Proposed/.test(await text(PROP('Qwen3.6', 'rv-2'))), `${n}: each proposal in its own profile's panel`);
  const shown = await page.locator(SEC).innerText();
  ok(!/A lower temperature keeps/.test(shown) && !/Pattern:/.test(shown), `${n}: the reviewer's reasoning is not in view`);
  ok(!/\byou\b|\byour\b/i.test(shown), `${n}: no "you" with the proposals either`);
  await page.locator(`${PROP('Qwen4', 'rv-1')} .st-info`).evaluate((e) => e.scrollIntoView({ block: 'center' }));
  await page.locator(`${PROP('Qwen4', 'rv-1')} .st-info`).click();
  const why = await text(`${PROP('Qwen4', 'rv-1')} .st-more`);
  ok(/Pattern: Thinking wanders on long checks \(our setup: sampling, 60% sure\)/.test(why) && /A lower temperature keeps/.test(why) && /Settings: thinking: temperature 0\.8/.test(why),
    `${n}: the ⓘ holds the pattern, the reasoning and the settings`);
  await page.locator(`${PROP('Qwen4', 'rv-1')} .st-info`).click();
  const btns = await page.locator(`${SEC} .mf-proposed .mf-acts button`).evaluateAll((els) => els.map((e) => { const r = e.getBoundingClientRect(); return Math.min(r.width, r.height); }));
  ok(btns.length === 6 && btns.every((x) => x >= 44), `${n}: Approve and Reject are 44 px to tap (${btns.join(',')})`);
  // 18 Dec: a candidate's setting on the model PC is a Proposed row too; what it changes and how it is tried behind its ⓘ
  const PC = PROP('Qwen4', 'rv-3');
  ok(/Expert layers on the CPU 14 → 18 Proposed · on the model PC, for /.test(await text(PC)), `${n}: a PC setting is a Proposed row in its model's panel (${await text(PC)})`);
  ok(!/Four more expert layers/.test(await page.locator(SEC).innerText()), `${n}: its reasoning is not in view`);
  await page.locator(`${PC} .st-info`).evaluate((e) => e.scrollIntoView({ block: 'center' }));
  await page.locator(`${PC} .st-info`).click();
  const pcWhy = await text(`${PC} .st-more`);
  ok(/runs with n_cpu_moe 18 instead of 14/.test(pcWhy) && /Pattern: The graphics card filled \(our setup: hardware, 70% sure\)/.test(pcWhy)
    && /with and without it; kept only for fewer dropped or timed-out requests/.test(pcWhy) && /own model is never changed/.test(pcWhy), `${n}: the ⓘ says what it changes and how it is tried`);
  await page.locator(`${PC} .st-info`).click();
  ok(/Slots 1 → 2 Kept · now its setting on the model PC/.test(await text(`${PANEL('Qwen4')} .st-row[data-config="rv-0"]`)), `${n}: a PC setting kept by its proof says so`);
  await page.locator(PC).screenshot({ path: `${OUT}/model-fixes-${n}-pc-config-row.png` });
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll with the proposals`);
  // Stage 2: how each fix in use does in real use, a word or two in view, the counts behind its ⓘ; a doubtful one can be
  // proven again on a test night (never switched off by itself); a proof's verdict behind the ⓘ
  ok(/Presence penalty 1,204 requests · fine in use/.test(await text(ROW('Qwen3.6', 'guard-presence-penalty'))), `${n}: a fix fine in real use says so`);
  ok(/Cost of a picture .* · too little use to judge/.test(await text(ROW('Qwen3.6', 'image-tokens'))), `${n}: too little use says so`);
  ok(/· doubtful in use/.test(await text(ROW('Qwen3.6', 'guard-loop-watch'))) && await page.locator(`${ROW('Qwen3.6', 'guard-loop-watch')}.mf-doubt`).count() === 1,
    `${n}: a doubtful one is marked`);
  ok(await page.locator(`${ROW('Qwen3.6', 'guard-loop-watch')} [role="switch"]`).isChecked(), `${n}: a doubtful fix stays on until the owner decides`);
  ok(!/cut again/.test(await page.locator(SEC).innerText()), `${n}: the counts are not in view`);
  const lw = ROW('Qwen3.6', 'guard-loop-watch');
  await page.locator(`${lw} .st-info`).evaluate((e) => e.scrollIntoView({ block: 'center' }));
  await page.locator(`${lw} .st-info`).click();
  const lwWhy = await text(`${lw} .st-more`);
  ok(/In real use: Doubtful in use: a cut was mostly followed by another \(7 of 9\)/.test(lwWhy) && /2 good replies, 7 cut again/.test(lwWhy) && /prove it again on a test night/.test(lwWhy),
    `${n}: the ⓘ holds the counts and the suggestion`);
  await page.locator(`${lw} .st-info`).click();
  const hq = ROW('Qwen4', 'guard-heal-tool-calls');
  await page.locator(`${hq} .st-info`).evaluate((e) => e.scrollIntoView({ block: 'center' }));
  await page.locator(`${hq} .st-info`).click();
  ok(/Last proof \(1[56] Dec\): it helps, 9 points better with it/.test(await text(`${hq} .st-more`)), `${n}: a proof's verdict behind the ⓘ`);
  await page.locator(`${hq} .st-info`).click();
  // Prove again is there exactly when the server would take it: switched off, it goes; on again, it is back
  const lsw = page.locator(`${lw} label.switch`);
  await lsw.evaluate((e) => e.scrollIntoView({ block: 'center' }));
  ok(await page.locator(`${lw} .mf-reprove`).count() === 1, `${n}: a doubtful fix that is on can be proven again`);
  await lsw.click();
  ok(await until(async () => await page.locator(`${lw} .mf-reprove`).count() === 0 && /Off/.test(await text(lw))), `${n}: switched off, no Prove again`);
  await lsw.click();
  ok(await until(async () => await page.locator(`${lw} .mf-reprove`).count() === 1), `${n}: switched on again, Prove again is back`);
  const again = page.locator(`${lw} .mf-reprove`);
  const ab = await again.evaluate((e) => { const r = e.getBoundingClientRect(); return Math.min(r.width, r.height); });
  ok(ab >= 44, `${n}: Prove again is 44 px to tap (${ab})`);
  await page.locator(lw).screenshot({ path: `${OUT}/model-fixes-${n}-doubtful-row.png` });
  await again.evaluate((e) => e.scrollIntoView({ block: 'center' }));
  const yr = await page.locator(PANEL('Qwen3.6')).evaluate((e) => e.getBoundingClientRect().top);
  await again.click();
  ok(await until(async () => (await asked()).some((x) => x.reprove === 'qwen3.6/guard-loop-watch')), `${n}: Prove again is sent`);
  ok(await until(async () => /proven again on the next test night/.test(await text(`${PANEL('Qwen3.6')} .mf-status`)) && await page.locator(`${lw} .mf-reprove`).count() === 0),
    `${n}: it says so, and the button goes`);
  ok(await page.locator(`${lw} [role="switch"]`).isChecked() && Math.abs((await page.locator(PANEL('Qwen3.6')).evaluate((e) => e.getBoundingClientRect().top)) - yr) < 1,
    `${n}: the fix stays on, the page did not move`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll with the real-use lines`);
  await page.locator(PROP('Qwen4', 'rv-1')).screenshot({ path: `${OUT}/model-fixes-${n}-proposed-row.png` });
  await page.locator(SEC).screenshot({ path: `${OUT}/model-fixes-${n}-proposed.png` });
  // Approve: the row becomes the fix it made, in place; the page does not move
  const ap = page.locator(`${PROP('Qwen4', 'rv-1')} .mf-approve`);
  await ap.evaluate((e) => e.scrollIntoView({ block: 'center' }));
  const y1 = await page.locator(PANEL('Qwen4')).evaluate((e) => e.getBoundingClientRect().top);
  await ap.click();
  const said = await until(async () => (await asked()).find((x) => x.proposal === 'rv-1'));
  ok(said && said.decide === 'approve', `${n}: Approve is sent (${JSON.stringify(said)})`);
  ok(await until(async () => /Approved/.test(await text(PROP('Qwen4', 'rv-1'))) && /on now/.test(await text(`${PANEL('Qwen4')} .mf-status`))), `${n}: the row says Approved, and the panel says it is on now`);
  ok(await page.locator(`${ROW('Qwen4', 'guard-sampling-qwen4')} [role="switch"]`).isChecked(), `${n}: the approved fix is on`);
  ok(Math.abs((await page.locator(PANEL('Qwen4')).evaluate((e) => e.getBoundingClientRect().top)) - y1) < 1, `${n}: the page did not move`);
  // Approve a PC setting: the row says it is tried on the next test night; nothing is on yet
  const pa = page.locator(`${PROP('Qwen4', 'rv-3')} .mf-approve`);
  await pa.evaluate((e) => e.scrollIntoView({ block: 'center' }));
  const y2 = await page.locator(PANEL('Qwen4')).evaluate((e) => e.getBoundingClientRect().top);
  await pa.click();
  ok(await until(async () => (await asked()).some((x) => x.proposal === 'rv-3' && x.decide === 'approve')), `${n}: Approve of a PC setting is sent`);
  ok(await until(async () => /Approved · tried on the next test night/.test(await text(PROP('Qwen4', 'rv-3')))
    && /tried on .* on the next test night/.test(await text(`${PANEL('Qwen4')} .mf-status`))), `${n}: the row and the panel say it is tried on the next test night`);
  ok(Math.abs((await page.locator(PANEL('Qwen4')).evaluate((e) => e.getBoundingClientRect().top)) - y2) < 1, `${n}: the page did not move`);
  // Reject
  await page.locator(`${PROP('Qwen3.6', 'rv-2')} .mf-reject`).evaluate((e) => e.scrollIntoView({ block: 'center' }));
  await page.locator(`${PROP('Qwen3.6', 'rv-2')} .mf-reject`).click();
  ok(await until(async () => /Rejected/.test(await text(PROP('Qwen3.6', 'rv-2')))), `${n}: a rejected one says Rejected`);
  ok(!(await page.locator(`${ROW('Qwen3.6', 'guard-heal-tool-calls')} [role="switch"]`).isChecked()), `${n}: and its fix stays off`);
  await page.screenshot({ path: `${OUT}/model-fixes-${n}-answered.png`, fullPage: false });
  ok(errs.length === 0, `${n}: no page errors ${errs.join('; ')}`);
  await ctx.close();
}
await browser.close();
