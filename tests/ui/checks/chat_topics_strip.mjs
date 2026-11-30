// The phone chat's row (Greg, 29 Nov: "the topics to the right of New cross into the Chats button"): + New, then the
// conversations in a strip of their own that scrolls sideways, then Chats; nothing runs under Chats, and the one you are in
// is scrolled into view.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
for (const w of [320, 390]) {
  const page = await browser.newPage({ viewport: { width: w, height: 800 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/greg'); await page.waitForTimeout(2500);
  await page.evaluate(() => { for (const t of ['Dentist on Thursday', 'Holiday ideas for spring', 'Boiler service quote', 'Birthday present for Alex']) window.__mx.addThread('!dm:test', t, 'Sure.'); });
  await page.waitForTimeout(1200);
  const geo = () => page.evaluate(() => {
    const b = (s) => document.querySelector(s).getBoundingClientRect();
    const t = document.querySelector('.mx-topics'), on = t.querySelector('.mx-chip.on').getBoundingClientRect(), tr = t.getBoundingClientRect();
    const p = document.querySelector('.mx-chips .mx-chip.panel');
    return { add: b('.mx-chips .mx-chip.add'), panel: p ? p.getBoundingClientRect() : null, strip: tr, n: t.querySelectorAll('.mx-chip').length,
      scrolls: t.scrollWidth > t.clientWidth, onIn: on.left >= tr.left - 1 && on.right <= tr.right + 1, cls: t.className, wide: document.documentElement.scrollWidth > innerWidth + 1 };
  });
  let g = await geo();
  // The main chat: no Chats chip (30 Nov: Chat in the view pill opens the list), the strip runs to the edge.
  ok(g.n === 5 && g.strip.left >= g.add.right && !g.panel && g.strip.right <= w, `${w}: + New, then the topics to the edge, no Chats chip`);
  ok(g.scrolls && /more-right/.test(g.cls) && !/more-left/.test(g.cls) && !g.wide, `${w}: the topics scroll on their own, faded at the right (${g.cls})`);
  await page.locator('.mx-topics .mx-chip').last().click(); await page.waitForTimeout(1500);
  g = await geo();
  ok(g.onIn && /more-left/.test(g.cls) && g.strip.right <= (g.panel ? g.panel.left : w), `${w}: the conversation you are in is in view, the strip faded at the left (${JSON.stringify({ on: g.onIn, cls: g.cls, s: g.strip })})`);
  ok(errs.length === 0, `${w}: no page errors ${errs.join('|')}`);
  await page.screenshot({ path: `${process.argv[2]}/chat-topics-${w}.png`, clip: { x: 0, y: 0, width: w, height: 160 } });
  await page.close();
}
await browser.close();
