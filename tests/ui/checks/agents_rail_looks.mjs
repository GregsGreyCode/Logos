// The chats column in every look (13 Dec, chunk G): shown, its lit row differs from an unlit one by ground and a bar, the
// conversations under the agent's row are readable, nothing runs sideways. A screenshot per look in $OUT/wide.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const ONLY = process.env.ONLY_LOOKS ? process.env.ONLY_LOOKS.split(',') : null;
const LOOKS = [['glass', ['light', 'dark']], ['hud', ['dark']], ['warm', ['light', 'dark']], ['paper', ['light', 'dark']], ['pop', ['light', 'dark']],
  ['blueprint', ['dark']], ['broadsheet', ['light']], ['clay', ['light', 'dark']], ['contrast', ['light', 'dark']], ['amber', ['dark']]].filter(([l]) => !ONLY || ONLY.includes(l));
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}#/chat/gary`); await page.waitForTimeout(2800);
for (const [look, themes] of LOOKS) for (const theme of themes) {
  const tag = `${look} ${theme}`;
  await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.mode = t; d.dataset.theme = t; }, [look, theme]);
  await page.waitForTimeout(350);
  const r = await page.evaluate(() => {
    const aside = document.getElementById('rooms-rail'), lit = aside.querySelector('a.void-group[aria-current="page"]');
    const other = [...aside.querySelectorAll('a.void-group:not([aria-current])')].find((e) => e.offsetParent);
    const cs = (e) => getComputedStyle(e);
    const bar = lit && getComputedStyle(lit, '::before');
    const conv = aside.querySelector('.rail-nest .conv-link');
    const rect = aside.getBoundingClientRect();
    return { shown: aside.offsetParent !== null && rect.width > 200, litBg: lit && cs(lit).backgroundColor, otherBg: other && cs(other).backgroundColor,
      barW: bar && bar.width, barBg: bar && bar.backgroundColor, convH: conv && conv.getBoundingClientRect().height, convVisible: !!conv && conv.offsetParent !== null,
      convInk: conv && cs(conv).color, asideBg: cs(aside).backgroundColor, navBg: cs(document.querySelector('nav.nav')).backgroundColor, over: document.documentElement.scrollWidth > innerWidth || aside.scrollWidth > aside.clientWidth + 1,
      dots: (() => { const d = aside.querySelector('.rail-acts summary'); const b = d && d.getBoundingClientRect(); return b && { w: b.width, h: b.height, bg: cs(d).backgroundColor, ink: cs(d).color }; })(),
      dot: (() => { const d = aside.querySelector('.void-status'); return d && { w: d.getBoundingClientRect().width, bg: cs(d).backgroundColor }; })(),
      acct: (() => { const b = document.getElementById('acct-btn-desk').getBoundingClientRect(); const n = document.querySelector('.nav').getBoundingClientRect(); return b.left >= n.left && b.right <= n.right && b.bottom <= innerHeight; })() };
  });
  ok(r.shown, `${tag}: the column is on screen`);
  ok(r.litBg && r.otherBg && r.litBg !== r.otherBg, `${tag}: the lit row's ground differs from an unlit row's (${r.litBg} / ${r.otherBg})`);
  ok(parseFloat(r.barW) >= 2.5 && r.barBg !== 'rgba(0, 0, 0, 0)', `${tag}: the lit row also has a bar (${r.barW})`);
  ok(r.convVisible && r.convH >= 43.5, `${tag}: the conversations under the row are shown, 44 px high`);
  ok(r.asideBg !== 'rgba(0, 0, 0, 0)' || r.asideBg === r.navBg, `${tag}: the column has a ground, the menu's own (${r.asideBg})`);
  ok(!r.over, `${tag}: nothing runs sideways`);
  ok(r.dots && r.dots.w >= 43.5 && r.dots.bg !== 'rgba(0, 0, 0, 0)' && r.dots.ink !== r.dots.bg, `${tag}: the ⋯ on the lit row is a 44 px button with a ground`);
  ok(r.dot && r.dot.w >= 10 && r.dot.bg !== 'rgba(0, 0, 0, 0)', `${tag}: the agent's status dot shows`);
  ok(r.acct, `${tag}: the account initial is in the side menu, on screen`);
  await page.screenshot({ path: `${out}/wide/rail-look-${look}-${theme}.png` });
}
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
