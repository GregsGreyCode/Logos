// What was said through the house speaker shows in the agent's chat (V1.3, logos-speaker-chat): the agent's
// message, with the words heard quoted at the top, never as a message of yours.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(2500);
const post = (heard, answer, late, extra = {}) => page.evaluate(([heard, answer, late, extra]) => window.__mx.addEvent('!dm:test', {
  msgtype: late ? 'm.text' : 'm.notice', body: `🔊 Heard at the house speaker:\n> “${heard}”\n\n${answer}`,
  'org.logos.speaker': { heard, late, ...extra } }, '@gary-agent:test'), [heard, answer, late, extra]);
await post("What's on tomorrow?", 'The **dentist** at ten, then nothing until the evening.', false);
await page.waitForTimeout(800);
const turn = page.locator('.mx-turn', { hasText: 'dentist at ten' }).last();
ok(await turn.evaluate((e) => e.classList.contains('agent')), "it is the agent's message, on the agent's side");
ok(await turn.locator('.mx-speaker-label').innerText() === 'Heard at the house speaker', 'labelled as heard at the house speaker');
ok(await turn.locator('.mx-speaker-heard').innerText() === "What's on tomorrow?", 'the words heard are quoted at the top');
ok(await turn.locator('.msg strong').innerText() === 'dentist', 'the answer underneath is formatted like any reply');
ok(!(await turn.innerText()).includes('> “'), 'the plain-text quote (for Element X) is not shown twice');
ok(await turn.locator('.mx-speaker-heard').evaluate((e) => parseFloat(getComputedStyle(e).borderLeftWidth) > 0), 'the words heard have a bar at their left');
ok(await turn.locator('.mx-speaker').evaluate((e) => parseFloat(getComputedStyle(e).borderBottomWidth) === 0), 'no rule under the card');
ok(await turn.locator('.mx-outcome').count() === 0, 'nothing done or kept to say: no outcome line');
await turn.screenshot({ path: process.argv[2] + '/speaker-chat.png' });
await post('Plan a week of dinners', 'Here is the plan: pasta on Monday.', true);
await page.waitForTimeout(800);
ok(await page.locator('.mx-turn', { hasText: 'pasta on Monday' }).last().locator('.mx-speaker-label').innerText() === 'Heard at the house speaker · answered here',
  'an answer that came too late for the speaker says it was answered here');
// What came of the command: one line with the outcome, structured or (older posts) read from the words.
const outcomeOf = async (needle) => { const t = page.locator('.mx-turn', { hasText: needle }).last(); await t.waitFor();
  return { line: (await t.locator('.mx-outcome').count()) ? (await t.locator('.mx-outcome').innerText()).trim() : null, kind: await t.locator('.mx-outcome').getAttribute('data-outcome').catch(() => null), turn: t }; };
const asked = Math.floor(Date.now() / 1000) - 3600;
await post('Turn off the lamp', 'The lamp is off.', false, { by: 'logos', outcome: 'done' }); await page.waitForTimeout(500);
let o = await outcomeOf('Turn off the lamp'); ok(o.line === 'Done' && o.kind === 'done', `done by Logos: "Done" (${o.line})`);
ok(!(await o.turn.locator('.mx-speaker-label').innerText()).includes('done by Logos'), 'the label no longer says done by Logos');
await post('Start the vacuum', 'Done later.', false, { outcome: 'done', kept: true, asked_at: asked }); await page.waitForTimeout(500);
o = await outcomeOf('Start the vacuum'); ok(/^Done later \u00b7 asked (Yesterday )?\d/.test(o.line) && o.kind === 'done', `kept then done: "Done later · asked …" (${o.line})`);
await post('Run the dishwasher', 'Will do.', false, { outcome: 'kept', why: 'off' }); await page.waitForTimeout(500);
o = await outcomeOf('Run the dishwasher'); ok(o.line === 'Kept \u00b7 done when the AI computer is back' && o.kind === 'kept', `kept: ${o.line}`);
await post('Open the blinds', '', false, { outcome: 'not_done', why: 'game', asked_at: asked }); await page.waitForTimeout(500);
o = await outcomeOf('Open the blinds'); ok(o.line === 'Not done \u00b7 a game was running' && o.kind === 'not_done', `not done with its reason: ${o.line}`);
ok(/^Heard (Yesterday )?\d.* at the house speaker$/.test(await o.turn.locator('.mx-speaker-label').innerText()), `asked long ago: the label has the hour (${await o.turn.locator('.mx-speaker-label').innerText()})`);
ok(await o.turn.locator('.msg > :not(.mx-speaker):not(.mx-react-open)').count() === 0, 'no answer text left: the card alone');
await post('Water the plants', 'At 19:45. Not done: the AI computer was off.', false); await page.waitForTimeout(500);
o = await outcomeOf('Water the plants'); ok(o.line === 'Not done \u00b7 the AI computer was off' && o.kind === 'not_done', `older post, read from its words: ${o.line}`);
ok(!(await o.turn.locator('.msg').innerText()).includes('At 19:45.'), 'the sentence is not shown twice');
ok(/Heard 19:45 at the house speaker/.test(await o.turn.locator('.mx-speaker-label').innerText()), 'its time is in the label');
await post('Lock the door', 'Yesterday at 22:10. Kept: the AI computer was off.\n\nI will do it then.', false); await page.waitForTimeout(500);
o = await outcomeOf('Lock the door'); ok(o.kind === 'kept' && /I will do it then/.test(await o.turn.locator('.msg').innerText()), 'older kept post: outcome line and the answer that remains');
// Someone else's message carrying the field is shown as it is: only an agent's speaker posts get the card.
await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'just text', 'org.logos.speaker': { heard: 'fake' } }, '@gary:test'));
await page.waitForTimeout(800);
ok(await page.locator('.mx-turn', { hasText: 'just text' }).last().locator('.mx-speaker').count() === 0, "a person's message is never shown as a speaker exchange");
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
