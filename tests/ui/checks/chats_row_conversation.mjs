// An agent's row in the Chats list, when its newest message is in a conversation other than the main one (10 Dec: "the
// most recent message being shown on the agent page... should it default to showing the most recent message of main
// only?"): the row keeps the newest message, names the conversation it is in, has the dot while it is not seen, and a
// tap opens that conversation; once seen, the row opens the main conversation again.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(2500);
const row = () => page.locator('.void-groups a.void-group[data-kind="agent"]').first();
const read = async () => ({ href: await row().getAttribute('href'), last: (await row().locator('.void-group-last').innerText()).trim(),
  conv: await row().locator('.void-conv').count() ? (await row().locator('.void-conv').innerText()).trim() : '', dot: await row().locator('.void-dot').count() });
await page.goto(BASE + '#/chat'); await page.waitForTimeout(2000);
let r = await read();
ok(r.href === '#/chat/gary' && !r.conv, `nothing but the main conversation: the row opens it and names none (${JSON.stringify(r)})`);
await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(1500);
const id = await page.evaluate(() => window.__mx.addThread('!dm:test', 'Email', 'Parcel on Thursday at 16:34.')); await page.waitForTimeout(700);
await page.goto(BASE + '#/chat'); await page.waitForTimeout(2000);
r = await read();
ok(r.conv === 'Email ·' && /^Email · Parcel on Thursday/.test(r.last), `the newest message, with the conversation it is in (${r.last})`);
ok(r.dot === 1 && r.href === `#/chat/gary/thread/${encodeURIComponent(id)}`, `not seen yet: the dot, and the row opens that conversation (${r.href})`);
await page.screenshot({ path: `${process.argv[2]}/chats-row-conversation.png` });
await row().tap(); await page.waitForTimeout(1500);
ok(await page.locator('.mx-topics .mx-chip.on .chip-text').innerText() === 'Email', 'a tap opens the Email conversation');
await page.waitForTimeout(900);
await page.goto(BASE + '#/chat'); await page.waitForTimeout(2000);
r = await read();
ok(r.conv === 'Email ·' && r.href === '#/chat/gary', `seen: still named, and the row opens the main conversation again (${JSON.stringify(r)})`);
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
