// Column heads (28 Nov: "the alignment sucks"): on a desktop the chats list's head is on the same row as the
// chat's head (and the Agents page's), one line under both, with "Chats" and "+ New" in it (from 1100 px the column in the app shell, 13 Dec: "+ New group").
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const bottom = (page, s) => page.evaluate((s) => { const e = [...document.querySelectorAll(s)].find((x) => x.offsetParent); return e ? Math.round(e.getBoundingClientRect().bottom) : null; }, s);
for (const w of [1440, 1920]) {
  const page = await (await browser.newContext({ viewport: { width: w, height: 900 } })).newPage();
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2500);
  const [col, head] = [await bottom(page, '#rooms-rail .col-head'), await bottom(page, 'section.chat .chat-head')];
  ok(col != null && head != null && Math.abs(col - head) <= 1, `${w} chat: the chats list's head ends where the chat's does (${col} / ${head})`);
  const words = await page.locator('#rooms-rail .col-head').innerText().catch(() => '');
  ok(/Chats/i.test(words) && words.includes('+ New'), `${w} chat: "Chats" and "+ New" in it (${JSON.stringify(words)})`);
  const mid = await page.evaluate(() => [...document.querySelectorAll('#rooms-rail .col-head > *')].map((e) => { const r = e.getBoundingClientRect(); return r.top + r.height / 2; }));
  ok(mid.length === 2 && Math.abs(mid[0] - mid[1]) <= 2, `${w} chat: "Chats" and "+ New" on one line (${mid.map(Math.round)})`);
  await page.screenshot({ path: `${out}/wide/column-heads-chat-${w}.png` });
  await page.goto(`${BASE}#/chat`); await page.waitForTimeout(2500);
  const [vcol, band] = [await bottom(page, '.void-groups .col-head'), await bottom(page, '.chat.void > .void-band')];
  ok(vcol != null && band != null && Math.abs(vcol - band) <= 1, `${w} agents: the chats list's head ends where the page's does (${vcol} / ${band})`);
  await page.screenshot({ path: `${out}/wide/column-heads-agents-${w}.png` });
  await page.context().close();
}
await browser.close();
