// A conversation keeps its title (Béré, 3 Dec: "Daily question" and "Course help" both showed as "Conversation"
// until she had clicked between them a few times). The title is the conversation's first message, and the page holds
// only the room's recent messages: a first message further back is asked for by itself, and the title shown last
// time is used until it comes. A scheduled message nobody answered is still not listed.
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
const setUp = (wait) => page.evaluate((w) => {
  const GA = '@greg-agent:test';
  return { course: window.__mx.addFarThread('!dm:test', 'Course help', null, w),
    daily: window.__mx.addFarThread('!dm:test', 'Hermes — daily-question', GA, w, 3),
    brief: window.__mx.addFarThread('!dm:test', 'Hermes — morning-briefing', GA, w, 1) };
}, wait);

await page.goto(BASE + '#/chat/greg'); await page.waitForTimeout(2500);
let ids = await setUp(700);
await page.waitForTimeout(300);
let t = await titles();
ok(!t.includes('Conversation'), `while the first messages are on their way nothing is called "Conversation" (${t.join(' | ')})`);
await page.waitForTimeout(1500);
t = await titles();
ok(t.includes('Course help') && t.includes('Daily question'), `then each has its title (${t.join(' | ')})`);
ok(!t.includes('Morning briefing') && !t.includes('Conversation'), 'a scheduled message nobody answered is not listed');
const asked = await page.evaluate(() => Object.values(window.__mx.far).map((f) => f.asked));
ok(asked.every((n) => n === 1), `each first message was asked for once (${asked})`);

// Opened: the title in the header and the first message at the top, though the room does not hold it.
await page.goto(`${BASE}#/chat/greg/thread/${encodeURIComponent(ids.course)}`); await page.waitForTimeout(400);
ok((await page.locator('.mx-conv-title').textContent()) === 'Course help', 'opened, its header has the title at once (kept from the list)');
await page.waitForTimeout(1500);
ok((await page.locator('.mx-conv-title').textContent()) === 'Course help', 'opened, its header says its title');
const first = await page.locator('.mx-turn .msg').first().textContent();
ok(first.includes('Course help'), `and its first message is at the top (${first.slice(0, 40)})`);
await page.screenshot({ path: `${OUT}/conv-titles-far.png` });

// The page started over (the room is new, the first messages far back again and slow): the titles kept on this
// device show at once.
await page.reload(); await page.waitForTimeout(2500);
ids = await setUp(4000);
await page.waitForTimeout(400);
await page.goto(BASE + '#/chat/greg'); await page.waitForTimeout(600);
t = await titles();
ok(!t.includes('Conversation'), `after a reload nothing is called "Conversation" while they load (${t.join(' | ')})`);
await page.waitForTimeout(5000);
t = await titles();
ok(t.includes('Course help') && t.includes('Daily question') && !t.includes('Conversation'), `and the titles are there once loaded (${t.join(' | ')})`);
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
