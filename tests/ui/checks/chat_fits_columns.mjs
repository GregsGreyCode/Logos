// The conversation fits the room the menu and the chats column leave it (14 Dec, Béré: "a horizontal scroll bar appears
// at the bottom"). With wide columns the main area used to fall onto a line of its own under them; and in a page-style
// answer the keyboard's reactions button sat past the conversation's right edge, so the conversation scrolled sideways.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [w, nav, chats] of [[1280, 216, 300], [1280, 216, 544], [1280, 380, 380], [1100, 380, 560], [1920, 380, 560]]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: 800 } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.addInitScript(([n, c]) => { localStorage.setItem('logos.col.nav', String(n)); localStorage.setItem('logos.col.chats', String(c)); }, [nav, chats]);
  await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2500);
  const r = await page.evaluate(() => {
    const de = document.documentElement, b = (s) => document.querySelector(s).getBoundingClientRect();
    const log = document.querySelector('.chat .log');
    return { sw: de.scrollWidth, cw: de.clientWidth, main: b('.main'), rail: b('#rooms-rail'), logSw: log.scrollWidth, logCw: log.clientWidth };
  });
  const tag = `${w} (menu ${nav}, chats ${chats})`;
  ok(Math.abs(r.main.left - r.rail.right) <= 1 && r.main.top === 0, `${tag}: the conversation is beside the chats column, not under it`);
  ok(Math.abs(r.main.right - w) <= 1, `${tag}: and reaches the window's right edge`);
  ok(r.logSw <= r.logCw + 1, `${tag}: the conversation does not scroll sideways (${r.logSw} in ${r.logCw})`);
  ok(r.sw <= r.cw, `${tag}: nor does the page`);
  ok(!errs.length, `${tag}: no page errors ${errs.join(' | ')}`);
  await page.screenshot({ path: `${out}/wide/chat-fits-${w}-${nav}-${chats}.png` });
  await ctx.close();
}
await browser.close();
