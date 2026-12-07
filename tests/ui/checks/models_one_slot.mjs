// Models › Local model (4 Dec): one reply at a time. The warning while the PC still runs 3 slots, each
// agent's context (and one still running with another number until restarted), the queue in order,
// and the note that config.yaml changes need llama-swap restarted (7 Dec: behind an ⓘ, docs/ui-text.md).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/#/models`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// 7 Dec: with the model PC linked the card points at Models › Model PC instead (checks/model_pc.mjs); this is the PC nobody linked.
await fetch(`http://127.0.0.1:${process.env.PORT || 8779}/__model_pc`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reset: true, set: { linked: false, models: [] } }) });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(URL); await page.waitForTimeout(2000);
  const f = await page.evaluate(() => {
    const out = {};
    for (const dt of document.querySelectorAll('section[aria-label^="Local model on"] dl.facts dt')) out[dt.textContent] = dt.nextElementSibling.textContent;
    return out;
  });
  const warn = await page.locator('section[aria-label^="Local model on"] li.check.warn').allTextContents();
  ok(warn.some((t) => t.includes('The model PC still runs 3 slots: set --parallel 1 in config.yaml and Restart the model')), `${n}: the 3-slot warning (${warn.join(' | ')})`);
  ok(/^3 · they split the one window/.test(f['Parallel slots'] || ''), `${n}: the slots, with what they do (${f['Parallel slots']})`);
  ok(f['Context: gary'] === '101,376 tokens', `${n}: an agent's context (${f['Context: gary']})`);
  ok(/^101,376 tokens · runs with 118,784 until restarted$/.test(f['Context: household'] || ''), `${n}: one still on another number says it waits for a restart (${f['Context: household']})`);
  let body = await page.evaluate(() => document.body.innerText);
  ok(/Now: 1 running, 2 waiting · one at a time/.test(body), `${n}: the queue, one at a time`);
  ok(/In line: 1\. house speaker \(3 s\), 2\. a scheduled job \(3 min\)/.test(body), `${n}: who is in line, in order`);
  ok(!/house speaker first/.test(body), `${n}: the queue's order rule is folded away`);
  await page.locator('section[aria-label="Replies this week"] h2 .st-info').click();
  ok(/the house speaker first, then messages in order, scheduled jobs last/.test(await page.evaluate(() => document.body.innerText)), `${n}: its ⓘ gives the order`);
  ok(/Its settings are in config\.yaml on that PC/.test(body) && !/Changes to config\.yaml need llama-swap restarted/.test(body), `${n}: one line on where the settings are; the restart rule folded away`);
  await page.locator('section[aria-label^="Local model on"] .config-note .st-info').click();
  body = await page.evaluate(() => document.body.innerText);
  ok(/Changes to config\.yaml need llama-swap restarted/.test(body), `${n}: the ⓘ gives the config.yaml note`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.locator('section[aria-label^="Local model on"] .card').first().screenshot({ path: `${OUT}/models-one-slot-${n}.png` });
  ok(!errs.length, `${n}: no page errors ${errs.join('; ')}`);
  await ctx.close();
}
await browser.close();
