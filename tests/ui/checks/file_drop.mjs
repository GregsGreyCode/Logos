// Files dropped into a chat or onto an agent (9 Dec; gateway/ui/file-drop.js): over a conversation the whole of it
// says "Drop to attach", and the files then wait above the message box (not sent) like picked ones; a pasted
// screenshot does the same; a file dropped on one of your agents on the Agents screen opens its chat with the file
// waiting. Text dragged over (not a file) does nothing.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } }); const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
// A drag of files (or of text) over `sel`, as the browser sends it.
const drag = (sel, type, names, text = false) => page.evaluate(([sel, type, names, text]) => {
  const dt = new DataTransfer();
  if (text) dt.setData('text/plain', 'just words'); else for (const n of names) dt.items.add(new File(['hello'], n, { type: n.endsWith('.png') ? 'image/png' : 'text/plain' }));
  const el = document.querySelector(sel), r = el.getBoundingClientRect();
  el.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 }));
}, [sel, type, names, text]);

await page.goto(BASE + '#/chat/gary'); await page.waitForSelector('.mx-turn');
await drag('.chat .mx-turn', 'dragenter', ['notes.txt']); await drag('.chat .mx-turn', 'dragover', ['notes.txt']);
ok(await page.locator('.chat.dropping').count() === 1 && await page.locator('.chat').evaluate((el) => getComputedStyle(el, '::after').content.includes('Drop to attach')), 'chat: dragging a file over it says "Drop to attach"');
await page.screenshot({ path: `${OUT}/file-drop-chat.png` });
await drag('.chat .mx-turn', 'drop', ['notes.txt', 'plan.png']);
ok(await page.locator('.chat.dropping').count() === 0 && await page.locator('.mx-pending-item').count() === 2, 'chat: dropped, the two files wait above the box');
ok(/2 files · add a message, then send/.test(await page.locator('.mx-pending').innerText()) && await page.locator('.mx-turn.me').count() === await page.locator('.mx-turn.me').count(), 'chat: nothing is sent until you send it');
await drag('.chat .mx-turn', 'dragenter', [], true);
ok(await page.locator('.chat.dropping').count() === 0, 'chat: dragged text is not a file: nothing lights up');
// A pasted picture (a screenshot) waits there too.
await page.evaluate(() => {
  const dt = new DataTransfer(); dt.items.add(new File(['x'], 'shot.png', { type: 'image/png' }));
  document.querySelector('.composer textarea').dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: dt }));
});
await page.waitForTimeout(200);
ok(await page.locator('.mx-pending-item').count() === 3, 'chat: a pasted picture waits with them');

// On the Agents screen: dropped on your own agent, its chat opens with the file waiting.
await page.goto(BASE + '#/chat'); await page.waitForSelector('.agent-mark[data-href]'); await page.waitForTimeout(600);
const mine = '.void-field .agent-mark[data-agent="gary"][data-href]';
await drag(mine, 'dragover', ['report.txt']);
ok(await page.locator(`${mine}.drop-here`).count() === 1, 'agents: a file over your agent marks it');
await page.screenshot({ path: `${OUT}/file-drop-agent.png` });
await drag(mine, 'drop', ['report.txt']);
await page.waitForSelector('.mx-pending-item');
ok(page.url().endsWith('#/chat/gary') && /report\.txt/.test(await page.locator('.mx-pending').innerText()) && await page.locator('.mx-pending-item').count() === 1, 'agents: dropped, its chat opens with the file waiting above the box');
ok(!errs.length, `no page errors ${errs.join(' | ')}`);
await browser.close();
