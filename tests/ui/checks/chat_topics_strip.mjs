// The phone chat's row (10 Dec: "how difficult it is for a mobile user to access other chats with the constrained
// width"): ☰ (every conversation) and + (a new one) are two small buttons that stay at the start, in the main
// conversation too; the conversations follow in a strip of their own that scrolls sideways, and the one you are in is
// scrolled into view.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
for (const w of [320, 390]) {
  const page = await browser.newPage({ viewport: { width: w, height: 800 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(2500);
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
  const first = (x) => x.n === 5 && x.panel && x.panel.left >= 0 && x.panel.width <= 46 && x.add.width <= 46 && x.add.left >= x.panel.right
    && x.strip.left >= x.add.right && x.strip.right <= w;
  ok(first(g), `${w}: ☰ and +, both small, then the conversations to the edge (${JSON.stringify({ p: g.panel, a: g.add, s: g.strip })})`);
  ok(g.strip.width >= w - 140, `${w}: the conversations have the row but for the two buttons (${Math.round(g.strip.width)} px)`);
  await page.locator('.mx-chips .mx-chip.panel').tap(); await page.waitForTimeout(500);
  ok(await page.evaluate(() => document.getElementById('chat-side').classList.contains('open')), `${w}: ☰ opens the list of every conversation, from the main one too`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(400);
  ok(g.scrolls && /more-right/.test(g.cls) && !/more-left/.test(g.cls) && !g.wide, `${w}: the topics scroll on their own, faded at the right (${g.cls})`);
  await page.locator('.mx-topics .mx-chip').last().click(); await page.waitForTimeout(1500);
  g = await geo();
  ok(g.onIn && /more-left/.test(g.cls) && first(g), `${w}: the conversation you are in is in view, the strip faded at the left, ☰ and + where they were (${JSON.stringify({ on: g.onIn, cls: g.cls, s: g.strip })})`);
  await page.screenshot({ path: `${process.argv[2]}/chat-topics-in-${w}.png`, clip: { x: 0, y: 0, width: w, height: 160 } });
  await page.goBack(); await page.waitForTimeout(1200);
  ok(errs.length === 0, `${w}: no page errors ${errs.join('|')}`);
  await page.screenshot({ path: `${process.argv[2]}/chat-topics-${w}.png`, clip: { x: 0, y: 0, width: w, height: 160 } });
  await page.close();
}
await browser.close();
