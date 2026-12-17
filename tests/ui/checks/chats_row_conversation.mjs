// An agent's row in the Chats list, when its newest message is in a conversation other than the main one (10 Dec: "the
// most recent message being shown on the agent page... should it default to showing the most recent message of main
// only?"): the row keeps the newest message, has the dot while it is not seen. 14 Dec ("sometimes chats in the wrong
// threads"): the row always opens the MAIN conversation; the thread with the new reply is opened from its own row in the
// list under the agent (or the Email chip), and a pressed notification still goes to its thread (notification_jump).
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
// An agent's row has its last message line at every width, with no conversation name in it; the row still
// opens the main conversation, whichever one has something new.
const read = async () => ({ href: await row().getAttribute('href'), last: await row().locator('.void-group-last').count(), conv: await row().locator('.void-conv').count(), dot: await row().locator('.void-dot').count() });
await page.goto(BASE + '#/chat'); await page.waitForTimeout(2000);
let r = await read();
ok(r.href === '#/chat/gary' && !r.conv && r.last === 1, `nothing but the main conversation: the row opens it (${JSON.stringify(r)})`);
await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(1500);
const id = await page.evaluate(() => window.__mx.addThread('!dm:test', 'Email', 'Parcel on Thursday at 16:34.')); await page.waitForTimeout(700);
await page.goto(BASE + '#/chat'); await page.waitForTimeout(2000);
r = await read();
ok(r.last === 1 && r.conv === 0, `the row has its last line and no conversation name (${JSON.stringify(r)})`);
ok(r.dot === 1 && r.href === '#/chat/gary', `not seen yet: the dot stays, and the row opens the main conversation (${r.href})`);
await page.screenshot({ path: `${process.argv[2]}/chats-row-conversation.png` });
await row().tap(); await page.waitForTimeout(1500);
ok(/#\/chat\/gary$/.test(page.url()) && await page.locator('.mx-topics .mx-chip.on .chip-text', { hasText: 'Email' }).count() === 0, `a tap opens the main conversation, not the Email one (${page.url().split('#')[1]})`);
const email = page.locator('.mx-topics .mx-chip', { hasText: 'Email' }).first();
ok(await email.getAttribute('href') === `#/chat/gary/thread/${encodeURIComponent(id)}`, 'the Email conversation is one chip away, and links to its own thread');
await email.tap(); await page.waitForTimeout(1500);
ok(await page.locator('.mx-topics .mx-chip.on .chip-text').innerText() === 'Email', 'its own entry opens the Email conversation');
await page.waitForTimeout(900);
await page.goto(BASE + '#/chat'); await page.waitForTimeout(2000);
r = await read();
ok(r.href === '#/chat/gary', `seen: the row opens the main conversation again (${JSON.stringify(r)})`);
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
