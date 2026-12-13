// Models › Local model (4 Dec): one reply at a time. The warning while the PC still runs 3 slots, each
// agent's context (and one still running with another number until restarted), the queue in order,
// and the note that config.yaml changes need llama-swap restarted (7 Dec: behind an ⓘ, docs/ui-text.md).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/#/models/live`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// 7 Dec: with the model PC linked the card points at Models › Model PC instead (checks/model_pc.mjs); this is the PC nobody linked.
await fetch(`http://127.0.0.1:${process.env.PORT || 8779}/__model_pc`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reset: true, set: { linked: false, models: [] } }) });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(URL); await page.waitForTimeout(2000);
  await page.waitForSelector('.ml-alert');
  const f = await page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.ml .m-fact')].map((e) => [e.querySelector('.l').textContent, e.innerText.replace(/\s+/g, ' ')])));
  const warn = await page.locator('.ml-alert').allTextContents();
  ok(warn.some((t) => t.includes('The model PC still runs 3 slots: set --parallel 1 in config.yaml and Restart the model')), `${n}: the 3-slot warning, an alert row (${warn.join(' | ')})`);
  ok(await page.locator('.ml-alert .btn', { hasText: 'Restart the model' }).count() === 1, `${n}: its action is Restart the model`);
  ok(/3 split the window · want 1/.test(f['Slots'] || ''), `${n}: the slots, with what they do (${f['Slots']})`);
  ok(/101,376 tokens/.test(f["Gary's agent"] || ''), `${n}: an agent's context (${f["Gary's agent"]})`);
  ok(/101,376 tokens runs 118,784 until restarted$/.test(f['Household agent'] || ''), `${n}: one still on another number says it waits for a restart (${f['Household agent']})`);
  let body = await page.evaluate(() => document.body.innerText);
  // 8 Dec: the queue is its own card (model-queue.js): what has the model, who waits, what held it lately.
  const mq = page.locator('[data-panel="now"] .mdq-section');
  ok(/the house speaker first, then messages in order, scheduled jobs and sub-agents last/.test(await page.locator('[data-panel="now"]').textContent()), `${n}: the queue panel gives the order (behind its ⓘ)`);
  ok(/Household · a scheduled job · reading the conversation · about 35k tokens to read/.test(await mq.locator('.mdq-run').textContent()) && /95 s|2 min/.test(await mq.locator('.mdq-run .w-meta').textContent()),
    `${n}: what has the model now: whose, what kind, what it is at and for how long`);
  const line = await mq.locator('.mdq-wait').allTextContents();
  ok(line.length === 2 && /1\.Household · the house speaker.*waiting 3 s/.test(line[0]) && /2\.Gary's agent · a message.*waiting 3 min/.test(line[1]), `${n}: who is in line, in order (${line.join(' | ')})`);
  const done = await mq.locator('.mdq-done').allTextContents();
  ok(done.length === 2 && /Gary's agent · a message.*9 s · waited 85 s/.test(done[0]) && /Household · a scheduled job.*2 min, 2 min of it reading/.test(done[1]), `${n}: lately: what each took and waited (${done.join(' | ')})`);
  ok(await mq.locator('.mdq-done.slow').count() === 1, `${n}: the long one stands out`);
  // The pipeline: the same queue as a picture; the running chip in its kind's colour, done ones drained of colour.
  ok(await mq.locator('.mdp-wait .mdp-chip').count() === 2 && await mq.locator('.mdp-run .mdp-chip.run.job').count() === 1 && await mq.locator('.mdp-done .mdp-chip.done').count() === 2, `${n}: the pipeline: two in line, one in the model, two done`);
  ok(await mq.locator('.mdp-done .mdp-chip').first().evaluate((el) => getComputedStyle(el).filter.includes('grayscale')) && await mq.locator('.mdp-pips .now').count() === 1, `${n}: done ones lose their colour; the phase it is at is lit`);
  ok(await mq.locator('.mdp').getAttribute('aria-hidden') === 'true', `${n}: the picture is not read out (the rows say it)`);
  await mq.screenshot({ path: `${OUT}/models-queue-${n}.png` });
  // Stop: on what runs and on each one waiting, asked first; then it is gone from the card.
  ok(await mq.locator('.mdq-stop').count() === 3 && await mq.getByRole('button', { name: 'Stop Household: a scheduled job' }).isVisible(), `${n}: Stop on the running one and on each one in line`);
  await mq.getByRole('button', { name: 'Stop Household: a scheduled job' }).click(); await page.waitForTimeout(400);
  ok(/Stop this request\?/.test(await page.evaluate(() => document.body.innerText)) && /answers only “Stopped.”/.test(await page.evaluate(() => document.body.innerText)), `${n}: it asks first, and says what happens`);
  await page.getByRole('button', { name: 'Stop', exact: true }).last().click(); await page.waitForTimeout(700);
  const post = (b) => fetch(`http://127.0.0.1:${process.env.PORT || 8779}/__queue`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }).then((r) => r.json());
  ok(JSON.stringify((await post({})).stopped) === '[7]', `${n}: the request's id is sent`);
  ok(await mq.locator('.mdq-run').count() === 0 && /Idle/.test(await mq.textContent()) && await mq.locator('.mdq-wait').count() === 2, `${n}: and it is gone from the card`);
  await post({ reset: true });
  ok(/config\.yaml/.test(f['Settings'] || '') && !/Changes to config\.yaml need llama-swap restarted/.test(body), `${n}: one cell on where the settings are; the restart rule folded away`);
  await page.locator('.ml-loaded-box .m-fact .st-info').click();
  body = await page.evaluate(() => document.body.innerText);
  ok(/Changes to config\.yaml need llama-swap restarted/.test(body), `${n}: the ⓘ gives the config.yaml note`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.locator('.ml-loaded-box').first().screenshot({ path: `${OUT}/models-one-slot-${n}.png` });
  ok(!errs.length, `${n}: no page errors ${errs.join('; ')}`);
  await ctx.close();
}
await browser.close();
