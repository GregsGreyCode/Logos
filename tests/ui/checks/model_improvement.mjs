// Model improvement, the first panel of Models › Manage › Model fixes (gateway/ui/model-improvement.js; a Settings page
// until 16 Dec, whose address still lands here): one optional feature, off on every install.
// Off: one row and its switch. On: the reviewer to pick (Claude Code or a paid model) with how to set each up behind its
// ⓘ; a paid model adds its model, its monthly limit and whether its key is there (a missing key in view). The privacy
// line stays in view while it is on. 44 px to tap; no sideways scroll on a phone or a wide desktop; the page keeps its place.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = (set = {}) => fetch(`${BASE}/__model_improvement`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ set }) });
const asked = async () => (await fetch(`${BASE}/__model_improvement`)).json();
const SEC = 'section[aria-label="Model improvement"]';
const ROW = (cls) => `${SEC} .st-row.${cls}`;

for (const [w, hgt, mob, n] of [[390, 844, true, 'phone'], [1920, 1080, false, 'wide']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob, locale: 'en-US' });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await reset();
  await page.goto(`${BASE}/#/settings/improvement`);
  await page.waitForSelector(ROW('mi-switch'));
  await page.waitForTimeout(300);
  const text = async (sel) => (await page.locator(sel).evaluate((e) => { const c = e.cloneNode(true); c.querySelectorAll('.st-info, .st-more').forEach((b) => b.remove()); document.body.append(c); const t = c.innerText; c.remove(); return t; })).replace(/\s+/g, ' ').trim();

  ok(/#\/models\/manage/.test(await page.evaluate(() => location.hash)), `${n}: the old Settings address lands on Models › Manage`);
  ok(/^Review each test night A stronger model reviews each test night and proposes model fixes\.$/.test(await text(ROW('mi-switch'))) && !(await page.locator(`${ROW('mi-switch')} [role="switch"]`).isChecked()), `${n}: off at first`);
  ok(await page.locator(ROW('mi-backend')).count() === 0, `${n}: off, nothing more to set`);
  if (!mob) {
    ok(await page.locator('section[data-panel="fixes"] h3').innerText() === 'Model improvement', `${n}: it heads Model fixes, as a panel`);
  }
  await page.screenshot({ path: `${OUT}/model-improvement-${n}-off.png`, fullPage: false });

  // on: the reviewer to pick, the privacy line in view, the set-up help behind the ⓘ
  await page.locator(`${ROW('mi-switch')} label.switch`).click();
  ok(await until(async () => (await asked()).some((b) => b.on === true)), `${n}: the switch is saved`);
  await page.waitForSelector(ROW('mi-backend'));
  ok(/never a chat, a brain or mail/.test(await text(ROW('mi-switch'))), `${n}: on, what leaves the server is said in view`);
  ok(/Reviewer On another machine that has it It has not asked for a night to review yet\./.test(await text(ROW('mi-backend'))), `${n}: Claude Code is the reviewer to begin with, and has not asked yet`);
  ok(/Last review None yet/.test(await text(ROW('mi-last'))), `${n}: no review yet`);
  // the reviewer asked 6 minutes ago and its last review proposed two fixes; then not seen for a day
  const now = Math.floor(Date.now() / 1000);
  await reset({ on: true, reviewer_seen: now - 360, last_review: { at: now - 7200, backend: 'claude-code', proposed: 2, needs_building: 1 } });
  await page.reload(); await page.waitForSelector(ROW('mi-backend'));
  ok(/Reviewer Asked for work 6 min ago/.test(await text(ROW('mi-backend'))), `${n}: when the reviewer last asked (${await text(ROW('mi-backend'))})`);
  ok(/· 2 fixes proposed, 1 to build/.test(await text(ROW('mi-last'))), `${n}: what the last review found (${await text(ROW('mi-last'))})`);
  // 17 Dec: a PC setting the review suggests: the exact change in view, made by hand on Models › Model PC
  await reset({ on: true, reviewer_seen: now - 360, last_review: { at: now - 7200, backend: 'claude-code', proposed: 0, needs_building: 1,
    pc_suggestions: [{ model: 'qwen/qwen3.6-35b-a3b-iq3', setting: 'n_cpu_moe', value: 30, now: 25, title: 'Keep more expert layers on the CPU', evidence: 'Stalls with the card almost full.' }] } });
  await page.reload(); await page.waitForSelector(ROW('mi-pc-suggest'));
  ok(/^Suggested: n_cpu_moe 30 for qwen\/qwen3\.6-35b-a3b-iq3 Now 25 · change it on Models › Model PC$/.test(await text(ROW('mi-pc-suggest'))),
    `${n}: a suggested PC setting, exactly, and where to change it (${await text(ROW('mi-pc-suggest'))})`);
  ok(!/Stalls with the card/.test(await text(ROW('mi-pc-suggest'))), `${n}: its evidence is behind the ⓘ`);
  await reset({ on: true, reviewer_seen: now - 86400 });
  await page.reload(); await page.waitForSelector(ROW('mi-backend'));
  ok(/Not seen since \d+ \w+ /.test(await text(ROW('mi-backend'))), `${n}: a reviewer gone quiet is said in view`);
  const all = await page.locator(SEC).innerText();
  ok(!/install-timer/.test(all), `${n}: the set-up is not in view`);
  await page.locator(`${ROW('mi-backend')} .st-info`).click();
  ok(/install-timer --host/.test(await page.locator(`${ROW('mi-backend')} .st-more, .st-side .st-more`).first().innerText().catch(() => '')) ||
    /install-timer --host/.test(await page.locator('body').innerText()), `${n}: the ⓘ says how to set Claude Code up`);
  ok(!/\byou\b|\byour\b/i.test(await page.locator(SEC).innerText()), `${n}: no "you"`);

  // a paid model: its model, its monthly limit, its key (missing: said in view)
  const pick = page.locator(`${ROW('mi-backend')} [data-choice="mi-backend"]`);
  if (mob) {
    await pick.click();
    await page.locator('.st-option', { hasText: 'Paid model' }).click();
  } else {
    await pick.selectOption('api');
  }
  ok(await until(async () => (await asked()).some((b) => b.backend === 'api')), `${n}: the reviewer is saved`);
  await page.waitForSelector(ROW('mi-key'));
  ok(/Key Missing No review runs until a key is saved\./.test(await text(ROW('mi-key'))), `${n}: a missing key is said in view`);
  await page.locator(`${SEC} input.mi-key-input`).fill('sk-example-0123456789');
  await page.locator(`${SEC} input.mi-key-input`).blur();
  ok(await until(async () => /^Key Saved$/.test(await text(ROW('mi-key')))), `${n}: the key is saved from the page`);
  ok(await page.locator(`${SEC} input.mi-key-input`).inputValue() === '' && !/sk-example/.test(await page.locator(SEC).innerHTML()), `${n}: the key is not shown again`);
  ok(/Monthly limit \$0\.00 spent this month/.test(await text(ROW('mi-cap-row'))), `${n}: the monthly limit and what was spent`);
  await page.locator(`${SEC} input.mi-model`).fill('claude');
  await page.locator(`${SEC} input.mi-model`).press('Enter');
  await page.locator(`${SEC} input.mi-model`).blur();
  ok(await until(async () => /provider\/model/.test(await page.locator(`${SEC} p[role="status"]`).innerText())), `${n}: a model not written provider/model is refused, with why`);
  const tall = await page.locator(`${SEC} .switch, ${SEC} input.mi-model, ${SEC} input.mi-cap, ${SEC} input.mi-key-input, ${SEC} [data-choice="mi-backend"]`)
    .evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height));
  ok(tall.length >= 5 && tall.every((x) => x >= 44), `${n}: everything to tap is 44 px tall (${tall.join(',')})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/model-improvement-${n}-api.png`, fullPage: false });
  // off again: back to one row
  await page.locator(`${ROW('mi-switch')} label.switch`).click();
  ok(await until(async () => await page.locator(ROW('mi-backend')).count() === 0), `${n}: off again, nothing more shows`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('; ')}`);
  await ctx.close();
}
await browser.close();
