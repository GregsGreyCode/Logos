// Agent settings, 10 Dec: the context window says what the agent runs with ("Automatic" follows the window the model
// is loaded with; the page had shown the definition's fallback number), whoever manages Logos can read what the agent
// is made from, and the speaker name row is switched off, with the reason, while "Answers at the speaker" is off.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/#/agents/gary/settings`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const TEXT = 'name: gary\ndisplay_name: Gary\'s agent\nmodel:\n  provider: lmstudio\n  default: qwen/qwen3.6-35b-a3b\n  context_length: 65536\n';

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
    if (admin) d.definition = { files: ['gary.yaml', 'gary.local.yaml', 'Settings'], text: TEXT }; else delete d.definition;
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
    const made = page.locator('.agent-made');
    ok(/gary\.yaml · gary\.local\.yaml · Settings/.test(await made.innerText()) && !(await made.locator('pre').isVisible()), 'Definition: where it comes from, the text folded');
    await made.locator('summary').click(); await page.waitForTimeout(200);
    ok((await made.locator('pre').innerText()).includes('context_length: 65536') && await made.locator('textarea, input').count() === 0, 'opened, the definition to read, nothing to type in');
    await page.screenshot({ path: `${process.argv[2]}/agent_settings_window.png`, fullPage: true });
  } else {
    ok(await page.locator('.agent-made').count() === 0, 'no Definition for someone who does not manage Logos');
  }
  const spk = page.locator('.chat-speaker-row');
  ok(await spk.locator('button').first().isDisabled() && /Turned off in Settings › Permissions by an admin\./.test(await spk.innerText()), `${who}: the speaker name cannot be opened, and says why`);
  ok(await page.locator('#speaker-think').isDisabled(), `${who}: nor thinking at the speaker`);
  ok(errs.length === 0, `${who}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
