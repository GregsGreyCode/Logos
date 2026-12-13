// Column heads (13 Dec): the chats column has two section heads (Agents, Groups), 44 px each, and no "Chats" head; the chat's own
// Chats panel (slim menu, where the column is not) keeps its head.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const bottom = (page, s) => page.evaluate((s) => { const e = [...document.querySelectorAll(s)].find((x) => x.offsetParent); return e ? Math.round(e.getBoundingClientRect().bottom) : null; }, s);
// 13 Dec: the column in the app shell has no head of its own any more (two sections: Agents, Groups) and a chat has no top bar
// while it shows. The chat's own Chats panel, where the column is not (the slim menu, 600-1099 px), keeps its head.
{
  const page = await (await browser.newContext({ viewport: { width: 1024, height: 800 } })).newPage();
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2500);
  await page.locator('.chat-head .agent-menu > summary').click(); await page.locator('.chat-head .agent-tab-chats').click(); await page.waitForTimeout(900);
  const words = await page.locator('#chat-side .col-head').innerText().catch(() => '');
  ok(/Chats/i.test(words) && words.includes('+ New'), `1024 chat: "Chats" and "+ New chat" in it (${JSON.stringify(words)})`);
  await page.context().close();
}
for (const w of [1440, 1920]) {
  const on = await (await browser.newContext({ viewport: { width: w, height: 900 } })).newPage();
  await on.goto(`${BASE}#/chat/gary`); await on.waitForTimeout(2500);
  ok(await on.locator('#rooms-rail .col-head').count() === 0 && await on.locator('#rooms-rail .void-sec-head').count() === 2, `${w} chat: the column has section heads (Agents, Groups), no "Chats" head`);
  const heads = await on.evaluate(() => [...document.querySelectorAll('#rooms-rail .void-sec-head')].map((e) => { const r = e.getBoundingClientRect(); return [e.querySelector('.void-sec-title').textContent, r.height]; }));
  ok(heads.every(([, hh]) => hh >= 43.5), `${w} chat: each section head is a 44 px row (${JSON.stringify(heads)})`);
  await on.screenshot({ path: `${out}/wide/column-heads-chat-${w}.png` });
  await on.context().close();
}
await browser.close();
