// The house speaker, sooner (3 Dec): Settings › Speaker › Tests shows how fast it answered over the last 7 days (typical
// and slow per kind of answer, with and without thinking; numbers only, no chart, and not on the Speaker page itself); an agent's settings have "Think before
// answering at the speaker", saved at once and used from the next question, without a restart.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const puts = [];
  page.on('request', (r) => { if (r.method() === 'PUT' && r.url().includes('/settings')) puts.push(r.postData() || ''); });

  // Settings › Speaker: the speed block (16 Dec: it stood in Settings › Metrics, which is about Prometheus)
  await page.goto(`${BASE}/#/settings/metrics`); await page.waitForTimeout(2000);
  ok(await page.locator('section.speaker-speed').count() === 0 && await page.locator('#metrics-on, .settings-body .st-intro').count() >= 1, `${n}: Settings › Metrics no longer has the speaker's speed`);
  await page.goto(`${BASE}/#/settings/speaker`); await page.waitForTimeout(2000);
  ok(await page.locator('section.speaker-speed').count() === 0, `${n}: Settings › Speaker has no speed block: it is a page of settings`);
  await page.goto(`${BASE}/#/settings/speaker/tests`); await page.waitForTimeout(2000);
  const speed = page.locator('section.speaker-speed');
  ok(await speed.count() === 1 && /House speaker speed/i.test(await speed.innerText()), `${n}: Settings › Speaker › Tests has "House speaker speed"`);
  if (!mob) {
    const crumb = page.locator('.set-crumbs a.set-crumb-back');
    ok(await crumb.count() === 1 && /Speaker/.test(await crumb.innerText()), `${n}: "Speaker" in the crumbs is a link`);
  }
  const rows = await speed.locator('.speed-row .st-title, .speed-row .st-text > :first-child').allInnerTexts();
  const text = await speed.innerText();
  ok(/Answered by the model, no thinking/.test(text) && /Answered by the model, thinking first/.test(text) && /Quick commands/.test(text) && /Timers/.test(text),
    `${n}: one row per kind of answer, thinking apart (${rows.length})`);
  ok(/Typical 4\.6 s · slow 8\.9 s · first words 1\.8 s · 26 turns/.test(text), `${n}: typical, slow and first words for the model without thinking`);
  ok(/Typical 0\.1 s · slow 0\.3 s · 12 turns/.test(text) && !/Typical 0\.1 s · slow 0\.3 s · first words/.test(text), `${n}: a quick command: no separate "first words"`);
  ok(/From the wake word to Logos/.test(text) && /Typical 4\.2 s · slow 6\.0 s/.test(text), `${n}: the wake word to Logos, as one number`);
  ok(await speed.locator('svg, .legend').count() === 0, `${n}: no chart`);
  const box = await speed.boundingBox();
  ok(box && box.width <= w, `${n}: it fits the screen (${box && Math.round(box.width)})`);
  await speed.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/speaker-speed-${n}.png`, fullPage: !mob });

  // The agent's settings: Think before answering at the speaker
  await page.goto(`${BASE}/#/agents/household/settings`); await page.waitForTimeout(2000);
  const row = page.locator('.speaker-think-row');
  ok(await row.count() === 1 && /Think before answering at the speaker/.test(await row.innerText()), `${n}: the household agent has "Think before answering at the speaker"`);
  if (n === 'desktop') {
    ok(await page.locator('#speaker-think').inputValue() === 'asked', `${n}: "Only when asked" by default`);
    await page.selectOption('#speaker-think', 'always');
  } else {
    await page.locator('#speaker-think-pick').tap(); await page.waitForTimeout(300);
    const opts = await page.locator('.ask-panel .st-option').allInnerTexts();
    ok(opts.length === 2 && /Only when asked/.test(opts[0]) && /Always/.test(opts[1]), `${n}: two choices (${opts.map((o) => o.split('\n')[0])})`);
    await page.locator('.ask-panel .st-option', { hasText: 'Always' }).tap();
  }
  await page.waitForTimeout(600);
  ok(puts.some((p) => p.includes('"speaker_think":"always"')), `${n}: the choice is saved at once`);
  ok(/Saved\.$/m.test(await row.innerText()) || /Saved\./.test(await row.innerText()), `${n}: its row says Saved`);
  ok(!(await page.locator('.apply-banner').isVisible()), `${n}: no "Applies when it restarts" banner: used from the next question`);
  await row.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/speaker-think-${n}.png` });
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
