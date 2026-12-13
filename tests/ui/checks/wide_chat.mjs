// Big windows (28 Nov): one column for the whole chat (messages, "… is thinking", the message box, edges aligned);
// the chats list pinned on the left from 1400 px; two chats side by side from 1800 px; a wide table may use the column.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// Column edges of each chat on screen: the agent's bubble, the thinking mark and the box's first control on the left;
// your bubble and Send on the right.
const edges = (page) => page.evaluate(() => [...document.querySelectorAll('section.chat')].filter((s) => s.offsetParent).map((sec) => {
  const R = (e) => (e ? e.getBoundingClientRect() : null);
  const last = (s) => [...sec.querySelectorAll(s)].pop();
  return { agent: R(last('.log .msg.assistant'))?.left, user: R(last('.log .msg.user'))?.right, think: R(sec.querySelector('.mx-thinking-mark'))?.left,
    box: R(sec.querySelector('.composer > :not(label, input, .mx-ask[hidden])'))?.left, send: R(sec.querySelector('.composer .send-btn'))?.right };
}));
const near = (a, b) => a != null && b != null && Math.abs(a - b) <= 4;

for (const w of [1280, 1440, 1920, 2560]) {
  const page = await (await browser.newContext({ viewport: { width: w, height: 900 } })).newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2500);
  await page.evaluate(() => { document.querySelector('.mx-thinking').hidden = false; });
  // From 1100 px the chats list is the column in the app shell (rail.js, 13 Dec), at every one of these widths.
  const side = await page.locator('#rooms-rail').isVisible();
  const s = await page.locator('#rooms-rail').boundingBox(), c = await page.locator('section.chat').boundingBox();
  ok(side && s.x + s.width <= c.x + 1, `${w}px: the chats list stays open, on the left of the chat`);
  if (w === 1280) { await page.context().close(); continue; }
  const [e] = await edges(page);
  ok(near(e.agent, e.think) && near(e.agent, e.box), `${w}px: messages, thinking line and message box start at one edge (${e.agent} / ${e.think} / ${e.box})`);
  ok(near(e.user, e.send), `${w}px: your messages and Send end at one edge (${e.user} / ${e.send})`);
  const col = e.send - e.box;
  ok(col <= 1000 && col >= 700, `${w}px: a column of readable width (${Math.round(col)} px)`);
  await page.screenshot({ path: `${out}/wide/chat-${w}.png` });
  if (w === 1440) {
    // ≡ hides the pinned list; this device remembers it, and ≡ brings it back.
    // The chat's ⋯ menu is on its row in the column (13 Dec); with the column hidden it is in the bar again.
    const viaPill = async (where) => { await page.locator(`${where} .agent-menu > summary`).click(); await page.waitForTimeout(200);
      await page.locator(`${where} .agent-tab-chats`).click(); await page.waitForTimeout(600); };
    await viaPill('#rooms-rail .rail-acts');
    ok(!(await page.locator('#rooms-rail').isVisible()), '1440px: Chat in the pill hides the chats list');
    await page.reload(); await page.waitForTimeout(2500);
    ok(!(await page.locator('#rooms-rail').isVisible()), '1440px: still hidden after a reload (remembered here)');
    await viaPill('.chat-head');
    ok(await page.locator('#rooms-rail').isVisible(), '1440px: and shows it again');
  }
  if (w === 1920) {
    // A wide table: the bubble grows past its reading width to the column, text in it keeps its line length.
    const rows = Array.from({ length: 4 }, (_, i) => `| Day ${i + 1} | ${Array.from({ length: 14 }, (_, j) => `slot ${j + 1} sample text`).join(' | ')} |`);
    await page.evaluate((body) => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body }),
      `Here is the plan for the week, as a table to compare.\n\n| Day | ${Array.from({ length: 14 }, (_, j) => `Column ${j + 1}`).join(' | ')} |\n|${'---|'.repeat(15)}\n${rows.join('\n')}`);
    await page.waitForTimeout(800);
    const t = await page.evaluate(() => {
      const msg = [...document.querySelectorAll('.log .msg.assistant')].pop(), box = msg.querySelector('.md-table'), p = msg.querySelector('p');
      const sec = msg.closest('section.chat'), send = sec.querySelector('.send-btn').getBoundingClientRect(), first = sec.querySelector('.composer .mx-attach').getBoundingClientRect();
      return { msg: msg.getBoundingClientRect().width, col: send.right - first.left, scrolls: box.scrollWidth > box.clientWidth, pfs: parseFloat(getComputedStyle(p).fontSize), p: p.getBoundingClientRect().width };
    });
    ok(t.msg > t.col - 6 && t.msg <= t.col + 1, `1920px: a wide table's bubble uses the full column (${Math.round(t.msg)} / ${Math.round(t.col)})`);
    ok(t.scrolls, '1920px: still wider than the column, the table scrolls sideways inside it');
    await page.screenshot({ path: `${out}/wide/chat-table-1920.png` });
  }
  ok(errs.length === 0, `${w}px: no page errors ${errs.join('|')}`);
  await page.context().close();
}
await browser.close();
