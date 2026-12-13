// In any conversation but the main one, the agent's name stays on screen (an agent's request, 3 Dec: "the agent's name
// no longer appears in the UI"). Wide: first in the way back, "<Agent> · Main conversation ›". Phone: a small line over
// the conversation's title, beside the ‹ back.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [name, viewport, mobile] of [['desktop', { width: 1440, height: 900 }, false], ['phone', { width: 390, height: 844 }, true], ['small phone', { width: 340, height: 720 }, true]]) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.addInitScript(() => { try { localStorage.setItem('logos.rail', 'hidden'); } catch (e) { /* about:blank */ } });   // the thread's header (13 Dec: with the chats column showing there is none: agents_rail)
  await page.goto(BASE + '#/chat/gary'); await page.waitForTimeout(2500);
  const agent = (await page.locator('.chat-head h1').first().textContent()).trim();   // the main conversation's (hidden) heading: the agent's name
  ok(agent.length > 0, `${name}: the main conversation names its agent ("${agent}")`);
  await page.goto(BASE + '#/chat/gary/thread/new'); await page.waitForTimeout(2500);
  const r = await page.evaluate(() => {
    const seen = (el) => { if (!el) return null; const b = el.getBoundingClientRect(), s = getComputedStyle(el);
      return { text: el.textContent.trim(), w: b.width, h: b.height, t: b.top, b: b.bottom, l: b.left, r: b.right, size: parseFloat(s.fontSize),
        shown: s.display !== 'none' && s.visibility !== 'hidden' && b.width > 0 && b.height > 0 && parseFloat(s.fontSize) > 0 }; };
    const q = (s) => seen(document.querySelector(s));
    return { crumb: q('.chat-head .mx-crumb-agent'), line: q('.chat-head .mx-thread-agent'), title: q('.chat-head .mx-conv-title'), head: q('.chat-head'),
      back: q('.chat-head .mx-crumb'), label: document.querySelector('.chat-head .mx-crumb')?.getAttribute('aria-label'), wide: document.documentElement.scrollWidth > innerWidth + 1 };
  });
  const where = mobile ? r.line : r.crumb, other = mobile ? r.crumb : r.line;
  ok(where && where.shown && where.text === agent, `${name}: the thread's header shows the agent's name (${JSON.stringify(where && { text: where.text, shown: where.shown })})`);
  ok(!other || !other.shown, `${name}: and shows it once`);
  ok(where && r.head && where.l >= r.head.l && where.r <= r.head.r + 1 && where.t >= r.head.t - 1 && where.b <= r.head.b + 1, `${name}: inside the header`);
  ok(r.title && r.title.shown && r.title.text.length > 0, `${name}: the conversation's title is still there ("${r.title && r.title.text}")`);
  ok(r.label === `Main conversation with ${agent}`, `${name}: the way back says where it goes ("${r.label}")`);
  if (mobile) {
    ok(where.b <= r.title.t + 1, `${name}: the name sits over the title (${Math.round(where.b)} ≤ ${Math.round(r.title.t)})`);
    ok(r.back && r.back.w >= 43.5 && r.back.h >= 43.5, `${name}: ‹ back is still a 44 px target`);
    ok(r.head.h <= 60, `${name}: the header is no taller for it (${Math.round(r.head.h)} px)`);
  } else ok(/Main conversation ›$/.test(r.back.text), `${name}: the way back still reads "Main conversation ›" ("${r.back.text}")`);
  ok(!r.wide, `${name}: nothing sideways`);
  ok(!errs.length, `${name}: no page errors (${errs.join('; ')})`);
  await page.screenshot({ path: `${process.argv[2]}/${mobile ? '' : 'desk/'}chat-thread-agent-name-${name.replace(' ', '-')}.png` });
  await ctx.close();
}
await browser.close();
