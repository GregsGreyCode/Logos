// Agent settings, 10 Dec: the context window says what the agent runs with ("Automatic" follows the window the model
// is loaded with; the page had shown the definition's fallback number), whoever manages Logos sets its clock, the hour a
// new conversation starts and the nightly tidy-up (Day and night, 16 Dec, in place of the raw definition that was shown
// to read), and the speaker name row is switched off, with the reason, while "Answers at the speaker" is off.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/#/agents/gary/settings`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const admin of [true, false]) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const puts = [];
  await page.route('**/api/v2/agents/gary/settings', async (route) => {
    if (route.request().method() === 'PUT') { puts.push(route.request().postDataJSON()); return route.fulfill({ json: { saved: true, changed: ['model'], pending: true } }); }
    const r = await route.fetch(); const d = await r.json();
    d.model = { ...d.model, auto: true, auto_offered: true, auto_now: 118784, loaded: 135168, running: 118784 };
    d.chat.speaker_name = { value: 'Gus', default: 'Gus', locked: null, off: true, wake: [] };
    d.chat.speaker_think = { value: 'asked', default: 'asked', locked: null };
    if (!admin) delete d.day;
    await route.fulfill({ response: r, json: d });
  });
  await page.goto(URL); await page.waitForSelector('.agent-settings .window-row'); await page.waitForTimeout(600);
  const who = admin ? 'who manages Logos' : 'someone else';
  if (admin) {
    const opts = await page.locator('#model-window option').allInnerTexts();
    ok(opts[0].startsWith('Automatic (118,784 tokens)') && !opts.some((t) => /default/.test(t)), `the window offers Automatic first, with what it gives now (${opts[0]})`);
    ok(await page.locator('#model-window').inputValue() === 'auto', 'and it is what is chosen when no size was picked');
    ok(/Running with 118,784 tokens/.test(await page.locator('.window-row').innerText()), 'the row says what the agent runs with');
    await page.locator('#model-window').selectOption('65536'); await page.waitForTimeout(400);
    ok(puts.length === 1 && puts[0].model.context_length === 65536, `a size picked is sent as a number (${JSON.stringify(puts[0])})`);
    await page.locator('#model-window').selectOption('auto'); await page.waitForTimeout(400);
    ok(puts.length === 2 && puts[1].model.context_length === 'auto', `Automatic is sent as "auto" (${JSON.stringify(puts[1])})`);
    // 16 Dec: the raw definition is gone; what was file-only of it has a control (Day and night)
    ok(await page.locator('.agent-made').count() === 0 && await page.locator('.agent-settings pre.agent-made-text').count() === 0
      && !/What it is made from|\.yaml/.test(await page.locator('.agent-settings').innerText()), 'no raw definition on the page, no file names');
    const day = page.locator('.agent-day');
    ok(/Day and night/.test(await day.innerText()) && await day.locator('.st-row').count() === 3, 'Day and night: three rows');
    ok(await page.locator('#agent-timezone').inputValue() === 'Europe/London' && await page.locator('#agent-timezone option').count() > 50, 'the timezone, with the others to pick');
    await page.locator('#agent-timezone').selectOption('Europe/Paris'); await page.waitForTimeout(400);
    ok(puts.at(-1).timezone === 'Europe/Paris', `a timezone picked is sent (${JSON.stringify(puts.at(-1))})`);
    ok(await page.locator('#agent-reset').inputValue() === '3' && (await page.locator('#agent-reset option').allInnerTexts()).slice(0, 2).join('|') === 'Off|After 00:00', 'a new conversation each day: Off or an hour');
    await page.locator('#agent-reset').selectOption('5'); await page.waitForTimeout(300);
    ok(JSON.stringify(puts.at(-1).session_reset) === '{"on":true,"hour":5}', `an hour picked is sent (${JSON.stringify(puts.at(-1))})`);
    await page.locator('#agent-reset').selectOption('off'); await page.waitForTimeout(300);
    ok(puts.at(-1).session_reset.on === false, 'Off is sent as off');
    const tidy = page.locator('.agent-tidy-open');
    ok(/01:40/.test(await tidy.innerText()), `the nightly tidy-up shows its time (${(await tidy.innerText()).trim()})`);
    await tidy.click(); await page.waitForTimeout(400);
    const sheet = page.locator('.agent-tidy-sheet');
    ok(await sheet.locator('#agent-tidy-on').isChecked() && await sheet.locator('#agent-tidy-time').inputValue() === '01:40', 'its sheet: on, at the time now');
    await sheet.locator('#agent-tidy-time').fill('02:15'); await sheet.locator('.fs-save').click(); await page.waitForTimeout(500);
    ok(JSON.stringify(puts.at(-1).tidy) === '{"on":true,"time":"02:15"}' && /02:15/.test(await tidy.innerText()) && await sheet.count() === 0, `a new time is sent and shown (${JSON.stringify(puts.at(-1))})`);
    await tidy.click(); await page.waitForTimeout(400);
    await sheet.locator('#agent-tidy-on').uncheck();
    ok(!(await sheet.locator('#agent-tidy-time').isVisible()), 'switched off, the time goes');
    await sheet.locator('.fs-save').click(); await page.waitForTimeout(500);
    ok(JSON.stringify(puts.at(-1).tidy) === '{"on":false}' && /Off/.test(await tidy.innerText()), 'off is sent, and the row says Off');
    ok(await page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1), 'nothing wider than the screen');
    await page.screenshot({ path: `${process.argv[2]}/agent_settings_window.png`, fullPage: true });
  } else {
    ok(await page.locator('.agent-day').count() === 0 && await page.locator('.agent-made').count() === 0, 'no Day and night for someone who does not manage Logos');
  }
  const spk = page.locator('.chat-speaker-row');
  ok(await spk.locator('button').first().isDisabled() && /Turned off in Settings › Permissions by an admin\./.test(await spk.innerText()), `${who}: the speaker name cannot be opened, and says why`);
  ok(await page.locator('#speaker-think').isDisabled(), `${who}: nor thinking at the speaker`);
  ok(errs.length === 0, `${who}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
