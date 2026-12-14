// What handled each request (6 Dec, gateway/request_record.py): Activity says, for a request at the house speaker and
// for a chat message Logos answered itself, who handled it and how it ended, in one line, and opens to its stages in
// order; the chat marks what Logos did itself "Done by Logos". Fixed words only, never what was said.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2], base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const flat = (t) => t.replace(/\s+/g, ' ').trim();
try {
  await fetch(`${base}/__timeline/requests`);
  const desk = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'en-US' });
  const errs = []; desk.on('pageerror', (e) => errs.push(e.message));
  await desk.goto(`${base}/#/agents/household/activity?range=1`); await desk.waitForTimeout(2500);
  const row = (text) => desk.locator('.run-item', { hasText: text }).first();
  const quick = row('Done by Logos (quick command)');
  ok(await quick.count() === 1, 'a request Logos did itself is a row');
  const quickText = flat(await quick.locator('.run-row').innerText());
  ok(/House speaker.*Done by Logos \(quick command\) · 0\.3 s/.test(quickText) && !/Done$/.test(quickText), `one line: where, who handled it, how long, the outcome only when it did not end well ("${quickText}")`);
  const answered = flat(await row('Answered by Household agent').locator('.run-row').innerText());
  ok(/House speaker.*Answered by Household agent · 7 s · 2 tools/.test(answered), `the agent's answer says so, with its time and tools ("${answered}")`);
  const game = row('busy with a game');
  const gameText = flat(await game.locator('.run-row').innerText());
  ok(/Not answered: the AI computer was busy with a game/.test(gameText) && /Failed$/.test(gameText), `not answered says why, and counts as failed ("${gameText}")`);
  ok(!/the AI computer was off/.test(gameText), 'the reason is said once, and it is the one Logos knew');
  const stray = flat(await row('without the wake word').locator('.run-row').innerText());
  ok(/Not answered$/.test(stray), `a request nobody was meant to answer is "Not answered", not a failure ("${stray}")`);
  const chat = row('Done by Logos (timer)');
  ok(/^\S+ (AM |PM )?Chat message/.test(flat(await chat.locator('.run-row').innerText())), 'a chat message Logos answered is a row of its own');
  ok(/1 failed/.test(await desk.locator('.activity-today').innerText()) || /failed/.test(await desk.locator('.activity-today').innerText()), 'the failure is counted in today\'s summary');
  // Opening one shows its stages in order.
  ok(!(await quick.locator('.run-steps').isVisible()), 'the stages wait until the row is opened');
  await quick.locator('button.run-row').click(); await desk.waitForTimeout(200);
  const steps = await quick.locator('.run-steps li').allInnerTexts();
  ok(steps.join(' | ') === 'Heard: 2.1 s of speech | Woken by its name | Logos did it: quick command | Answer: said aloud', `the stages, in order (${steps.join(' | ')})`);
  ok(await quick.locator('.run-used').count() === 0, 'no "No tools used." under a request Logos did');
  // Why listening stopped, and what was dropped from the end (a TV after the request), in plain words.
  const tv = row('Answered by Household agent');
  await tv.locator('button.run-row').click(); await desk.waitForTimeout(200);
  const tvHeard = (await tv.locator('.run-steps li').allInnerTexts())[0];
  ok(tvHeard === 'Heard: 2.1 s of speech. Listened 14.9 s, stopped at the limit; dropped the last 11.6 s (quieter than the request)',
    `the heard stage says how long was listened to, why it stopped and what was dropped (${tvHeard})`);
  await game.locator('button.run-row').click(); await desk.waitForTimeout(200);
  const gameSteps = await game.locator('.run-steps li').allInnerTexts();
  ok(gameSteps.length === 5 && /None matched: it sounded like a quick command/.test(gameSteps[2]) && gameSteps[3] === 'Not handed to Household agent: the AI computer was busy with a game',
    `the failed one shows where it stopped (${gameSteps.slice(2, 4).join(' | ')})`);
  await chat.locator('button.run-row').click(); await desk.waitForTimeout(200);
  ok(await chat.locator('a.run-open[href="#/chat/household"]').count() === 1, 'the chat message opens its chat');
  await desk.screenshot({ path: `${out}/desk/request-record.png`, fullPage: true });
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);

  const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
  await phone.goto(`${base}/#/agents/household/activity?range=1`); await phone.waitForTimeout(2500);
  const tap = phone.locator('.run-item', { hasText: 'busy with a game' }).first();
  await tap.locator('button.run-row').tap(); await phone.waitForTimeout(300);
  const box = await tap.locator('.run-steps').boundingBox();
  ok(box && box.x >= 0 && box.x + box.width <= 390, 'phone: the stages stay on the screen');
  const wide = await phone.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  ok(wide <= 0, `phone: nothing runs off the side (${wide}px)`);
  const inside = await phone.$$eval('.run-outcome', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth - 8));
  ok(inside, 'phone: every outcome is on the screen');
  await phone.screenshot({ path: `${out}/request-record-phone.png`, fullPage: true });
  await fetch(`${base}/__timeline/plain`);
  await phone.goto(`${base}/#/agents/gary/activity`); await phone.waitForTimeout(1500);
  ok(await phone.locator('.run-steps').count() === 0 && await phone.locator('.run-day:nth-child(-n+2) .run-row').count() === 9, 'runs without a record look as they did');

  // The chat: what Logos did itself is marked, quietly; the agent's own replies are not.
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  await page.goto(`${base}/#/chat/gary`); await page.waitForTimeout(2500);
  const add = (content, sender) => page.evaluate(([c, s]) => window.__mx.addEvent('!dm:test', c, s), [content, sender]);
  await add({ msgtype: 'm.text', body: 'Timer set: 10 minutes.', 'org.logos.by': 'logos' }, '@gary-agent:test');
  await add({ msgtype: 'm.text', body: 'Here is what I found about ferries.' }, '@gary-agent:test');
  await add({ msgtype: 'm.text', body: 'my own words', 'org.logos.by': 'logos' }, '@gary:test');
  await add({ msgtype: 'm.notice', body: '🔊 Heard at the house speaker:\n> “Study lights off”\n\nDone: study lights off.',
    'org.logos.speaker': { heard: 'Study lights off', late: false, by: 'logos' } }, '@gary-agent:test');
  await add({ msgtype: 'm.notice', body: '🔊 Heard at the house speaker:\n> “Any ferries today?”\n\nTwo this afternoon.',
    'org.logos.speaker': { heard: 'Any ferries today?', late: false } }, '@gary-agent:test');
  await page.waitForTimeout(900);
  const turn = (text) => page.locator('.mx-turn', { hasText: text }).last();
  const mark = turn('Timer set: 10 minutes.').locator('.mx-by-logos');
  ok(await mark.count() === 1 && await mark.innerText() === 'Done by Logos', 'a chat message Logos answered says "Done by Logos" under it');
  const size = await mark.evaluate((e) => parseFloat(getComputedStyle(e).fontSize));
  const bodySize = await turn('Timer set: 10 minutes.').locator('.msg').evaluate((e) => parseFloat(getComputedStyle(e).fontSize));
  ok(size < bodySize, `the mark is smaller than the message (${size}px under ${bodySize}px)`);
  ok(await turn('what I found about ferries').locator('.mx-by-logos').count() === 0, "the agent's own reply is not marked");
  ok(await turn('my own words').locator('.mx-by-logos').count() === 0, "a person's message is never marked");
  // (12 Dec, chat clarity: the label no longer says "done by Logos"; a result line under the words heard does, as in
  // speaker_chat.mjs)
  const lights = turn('Done: study lights off.'), ferries = turn('Two this afternoon.');
  ok(await lights.locator('.mx-speaker-label').innerText() === 'Heard at the house speaker'
    && await lights.locator('.mx-outcome[data-outcome="done"]').count() === 1 && (await lights.locator('.mx-outcome').innerText()).trim() === 'Done',
    'a speaker exchange Logos did itself has its "Done" result line');
  ok(await ferries.locator('.mx-speaker-label').innerText() === 'Heard at the house speaker' && await ferries.locator('.mx-outcome').count() === 0,
    "the agent's own speaker answer keeps its label, with no result line");
  await turn('Timer set: 10 minutes.').screenshot({ path: `${out}/request-record-chat.png` });
} finally {
  await fetch(`${base}/__timeline/plain`).catch(() => {});
  await browser.close();
}
