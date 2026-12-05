// The conversations are listed at once, whatever the page holds (5 Dec: after a reload only "Main conversation" showed;
// "Daily question" and another appeared only after going to another chat and back a few times). Which conversations
// there are was worked out from the room's loaded messages, and a conversation whose last reply was further back than
// those was not listed. The server is asked for the list, and for an opened conversation's own messages.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const titles = () => page.locator('.convs .conv-title').allTextContents();
const GA = '@gary-agent:test';

await page.goto(BASE + '#/chat/household'); await page.waitForTimeout(2000);
const ids = await page.evaluate((ga) => ({
  course: window.__mx.addListedThread('!dm:test', 'Course help', null, 4, 3),
  daily: window.__mx.addListedThread('!dm:test', 'Hermes — daily-question', ga, 3, 2),
  brief: window.__mx.addListedThread('!dm:test', 'Hermes — morning-briefing', ga, 1, 1),
  old: window.__mx.addListedThread('!dm:test', 'Long ago', null, 2, 45) }), GA);
await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(1200);
let t = await titles();
ok(t.includes('Course help') && t.includes('Daily question'), `on the first visit the conversations are listed, none of their messages loaded (${t.join(' | ')})`);
ok(t.indexOf('Daily question') < t.indexOf('Course help'), 'newest first, by the last reply the server gave');
ok(!t.includes('Morning briefing'), 'a scheduled message nobody answered is still not a conversation');
ok(!t.includes('Long ago'), 'one quiet for over 30 days is still left out');
ok(!t.includes('Conversation'), 'none is called "Conversation"');
await page.screenshot({ path: `${OUT}/convs-from-server.png` });

await page.goto(`${BASE}#/chat/gary/thread/${encodeURIComponent(ids.course)}`); await page.waitForTimeout(1200);
ok((await page.locator('.mx-conv-title').textContent()) === 'Course help', 'opened, its header says its title');
const msgs = await page.locator('.mx-turn .msg').allTextContents();
ok(msgs[0]?.includes('Course help') && msgs.filter((m) => m.includes('Old reply')).length === 4, `and all its messages are there, in order (${msgs.map((m) => m.slice(0, 14)).join(' | ')})`);
ok(msgs.findIndex((m) => m.includes('Old reply 1')) < msgs.findIndex((m) => m.includes('Old reply 4')), 'oldest first');

// A server that has no such list: the conversations among the loaded messages, as before, and no error.
await page.evaluate(() => { window.__mx.noThreadList = true; });
await page.goto(BASE + '#/chat/household'); await page.waitForTimeout(300);
await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(1000);
ok((await titles()).includes('Main conversation'), 'without the server list the chat still opens');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
