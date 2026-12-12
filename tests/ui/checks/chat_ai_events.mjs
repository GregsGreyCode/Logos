// The AI computer going off and coming back is a line across the chat, not an agent's message (12 Dec): an off
// directly followed by its on is ONE line with the hours; with a message between, two lines; a latest off alone says
// "since". Messages with org.logos.event and the older plain words both work. The name shows again after a line, and
// a chat scrolled up does not move when the "on" arrives.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const G = '!group:test', HH = '@household-agent:test', BELA = '@bela:test';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}#/chat/household/group/${encodeURIComponent(G)}`); await page.waitForSelector('.mx-turn'); await page.waitForTimeout(1200);
const add = (content, sender, ago = 0) => page.evaluate(([c, s, a]) => window.__mx.addEvent('!group:test', c, s, a), [content, sender, ago]);
const text = (body, sender = HH, ago = 0) => add({ msgtype: 'm.text', body }, sender, ago);
const events = () => page.locator('.log .mx-event.ai');
const OFF = "**The AI computer is off.** The agents can't reply until it's back on; messages wait.", ON = '**The AI computer is back on.** The agents are answering what was waiting.';

// 1. Text-only off, then on: one line with a range; no message bubble says it.
await add({ msgtype: 'm.notice', body: OFF }, HH, 2); await page.waitForTimeout(500);
ok(await events().count() === 1 && /^AI computer off since /.test(await events().first().innerText()), `a latest off alone says since (${await events().first().innerText()})`);
const offId = await events().first().getAttribute('data-evs');
await add({ msgtype: 'm.notice', body: ON }, HH, 1); await page.waitForTimeout(500);
ok(await events().count() === 1, 'off then on: one line');
const t1 = await events().first().innerText();
ok(/^AI computer off \d.*–.*\d/.test(t1), `with the hours of both (${t1})`);
ok((await events().first().getAttribute('data-evs')).startsWith(offId.split(' ')[0]) && (await events().first().getAttribute('data-evs')).includes(' '), 'the line stands for both events');
ok(await page.locator('.log .msg', { hasText: 'The AI computer' }).count() === 0, 'no bubble says it');
ok(await events().first().getAttribute('role') === 'note', 'it is a note');

// 2. The name shows again after the line.
await text('Back to normal, the bins are out.'); await page.waitForTimeout(500);
const after = page.locator('.mx-turn', { hasText: 'Back to normal' }).last();
ok(await after.locator('.mx-head .mx-sender').count() === 1, 'the agent name shows again after a line');
ok(/\d/.test(await after.locator('.mx-head .when').innerText()), 'with its time beside it');

// 3. A message between: two lines.
await add({ msgtype: 'm.notice', body: OFF }, HH, 0.5); await text('Anyone home?', BELA, 0.4);
await add({ msgtype: 'm.notice', body: ON }, HH, 0.3); await page.waitForTimeout(500);
const all = await events().allInnerTexts();
ok(all.length === 3 && /^AI computer off · /.test(all[1]) && /^AI computer back · /.test(all[2]), `with a message between: two lines (${all.join(' | ')})`);

// 4. Structured events work whoever sends them, and an old-style message from a person is left alone.
const now = Math.floor(Date.now() / 1000);
await add({ msgtype: 'm.notice', body: 'Model watch', 'org.logos.event': { kind: 'ai', state: 'off', since: now - 3600 } }, HH, 0.2);
await add({ msgtype: 'm.notice', body: 'Model watch', 'org.logos.event': { kind: 'ai', state: 'on', since: now } }, HH, 0.1);
await text('The AI computer is off. (a person quoting)', BELA, 0.05); await page.waitForTimeout(500);
const last = (await events().allInnerTexts()).at(-1);
ok(/^AI computer off .*–/.test(last), `structured pair: one line (${last})`);
ok(await page.locator('.log .msg', { hasText: 'a person quoting' }).count() === 1, "a person's words are a message");

// 5. Scrolled up, the "on" arriving moves nothing.
await page.evaluate(() => { for (let i = 0; i < 40; i++) window.__mx.addEvent('!group:test', { msgtype: 'm.text', body: `Filler ${i + 1}, a line with some words in it to take room.` }, i % 2 ? '@bela:test' : '@gary:test'); });
await text('Another quiet one.', HH, 0.02);
await add({ msgtype: 'm.notice', body: OFF }, HH, 0.01); await page.waitForTimeout(600);
await page.evaluate(() => { const l = document.querySelector('.log'); l.scrollTop = l.scrollHeight - l.clientHeight - 700; });
await page.waitForTimeout(300);
const probe = () => page.evaluate(() => { const l = document.querySelector('.log'), top = l.getBoundingClientRect().top;
  const m = [...l.querySelectorAll('.msg')].find((e) => e.getBoundingClientRect().bottom > top + 10); return m ? { id: m.dataset.ev, y: m.getBoundingClientRect().top } : null; });
const before = await probe();
await add({ msgtype: 'm.notice', body: ON }, HH, 0); await page.waitForTimeout(700);
const afterOn = await probe();
ok(before && afterOn && before.id === afterOn.id && Math.abs(before.y - afterOn.y) < 1, `scrolled up: the arriving "on" moves the top message less than 1px (${before && afterOn ? (afterOn.y - before.y).toFixed(2) : 'none'})`);
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
