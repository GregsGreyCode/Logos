// While an agent works (the .busy class on the logo), only the glyph inside the circled logo cycles colour: the logo image
// stays still and unfiltered, and the bare glyph (glyph.svg) is drawn over the glyph in it, in a box the logo's size, so it
// carries the hover scale. Not busy: nothing drawn over it. Motion Still or Animations off: no animation at all.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
import { withPrefs } from '../prefs.mjs';
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/#/home`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const probe = () => {
  const logo = [...document.querySelectorAll('.logo-link .logo')].find((e) => e.getClientRects().length);
  const link = logo.parentElement, r = logo.getBoundingClientRect(), a = getComputedStyle(link, '::after');
  const painted = a.content !== 'none' && a.content !== 'normal';
  const rect = painted ? { w: parseFloat(a.width), h: parseFloat(a.height) } : null;
  // where the glyph is drawn inside the ::after box
  const size = painted ? a.backgroundSize.split(' ').map(parseFloat) : [];
  const pos = painted ? a.backgroundPosition.split(' ').map(parseFloat) : [];
  const box = link.getBoundingClientRect();
  const left = painted ? box.left + box.width / 2 + parseFloat(a.marginLeft) + 0 : 0, top = painted ? box.top + box.height / 2 + parseFloat(a.marginTop) : 0;
  return { logoW: r.width, logoH: r.height, logoX: r.left, logoY: r.top, logoAnim: getComputedStyle(logo).animationName, logoFilter: getComputedStyle(logo).filter,
    painted, boxX: left, boxY: top, boxW: rect && rect.w, boxH: rect && rect.h, gw: size[0], gh: size[1], gx: pos[0], gy: pos[1],
    anim: painted ? a.animationName : 'none', events: a.pointerEvents, link: { w: link.getBoundingClientRect().width, h: link.getBoundingClientRect().height } };
};
for (const [n, vp, mob] of [['phone', { width: 390, height: 844 }, true], ['phone 360', { width: 360, height: 740 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  for (const [mode, ctxOpts] of [['', {}], ['motion Still', { reducedMotion: 'reduce', prefs: { motion: 'still' } }], ['Animations off', { reducedMotion: 'reduce', prefs: { animations: 'off' } }]]) {
    const ctx = await browser.newContext({ viewport: vp, isMobile: mob, hasTouch: mob, deviceScaleFactor: 2, serviceWorkers: 'block', reducedMotion: ctxOpts.reducedMotion });
    if (ctxOpts.prefs) await withPrefs(ctx, ctxOpts.prefs);
    const page = await ctx.newPage(); await page.goto(URL); await page.waitForTimeout(2000);
    const t = `${n}${mode ? ', ' + mode : ''}`;
    const idle = await page.evaluate(probe);
    ok(!idle.painted && idle.logoAnim === 'none', `${t}: not busy: nothing drawn over the logo, and it does not animate`);
    await page.evaluate(() => document.querySelectorAll('.logo').forEach((e) => e.classList.add('busy'))); await page.waitForTimeout(300);
    const b = await page.evaluate(probe);
    const S = b.logoW, near = (x, y) => Math.abs(x - y) <= 0.5;
    ok(b.logoAnim === 'none' && b.logoFilter === 'none', `${t}: busy: the logo itself stays still and unfiltered (${b.logoAnim}, ${b.logoFilter})`);
    ok(b.painted && near(b.boxW, S) && near(b.boxH, S) && near(b.boxX, b.logoX) && near(b.boxY, b.logoY), `${t}: the overlay box is the logo's box (${b.boxX},${b.boxY} ${b.boxW}x${b.boxH} on ${b.logoX},${b.logoY} ${S})`);
    ok(near(b.gw, S * 394 / 690) && near(b.gh, S * 450 / 690) && near(b.gx, S * 148 / 690) && near(b.gy, S * 120 / 690), `${t}: the glyph sits at 148, 120, 394 x 450 of 690 (${b.gx},${b.gy} ${b.gw}x${b.gh} for ${S} px)`);
    ok(b.events === 'none', `${t}: it takes no taps`);
    if (mode) ok(b.anim === 'none', `${t}: no animation (${b.anim})`);
    else ok(b.anim === 'logo-cycle', `${t}: the glyph cycles (${b.anim})`);
    ok(b.link.w === idle.link.w && b.link.h === idle.link.h && b.logoX === idle.logoX && b.logoY === idle.logoY, `${t}: nothing moves when it goes busy`);
    if (!mode && n === 'phone') {
      await page.addStyleTag({ content: '.logo-link:has(.logo.busy)::after { animation-play-state: paused !important; }' });
      for (const [i, d] of [[0, '0s'], [1, '-2s'], [2, '-4s']]) {
        await page.addStyleTag({ content: `.logo-link:has(.logo.busy)::after { animation-delay: ${d} !important; }` }); await page.waitForTimeout(150);
        await page.screenshot({ path: `${OUT}/logo-busy-${i}.png`, clip: { x: 0, y: 0, width: 80, height: 60 } });
      }
    }
    if (!mode && n === 'phone 360') {   // (the desktop rail's logo takes no pointer: only the top bar's does)
      await page.addStyleTag({ content: '.logo-link:has(.logo.busy)::after { animation-play-state: paused !important; animation-delay: 0s !important; }' });
      await page.mouse.move(300, 300);
      const rail = page.locator('.topbar .logo-link'); await rail.hover(); await page.waitForTimeout(400);
      const h = await page.evaluate(() => { const l = document.querySelector('.topbar .logo-link'), a = getComputedStyle(l, '::after'), i = getComputedStyle(l.querySelector('.logo'));
        return { a: a.transform, i: i.transform, hov: l.matches(':hover') }; });
      ok(h.a === h.i && h.a !== 'none', `${t}: hovered, the overlay scales with the logo (${h.a} / ${h.i}, hover ${h.hov})`);
    }
    await ctx.close();
  }
}
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' });
  const page = await ctx.newPage(); await page.addInitScript(() => localStorage.setItem('logos.motion', 'still')); await page.goto(URL); await page.waitForTimeout(1500);
  await page.evaluate(() => { document.documentElement.dataset.motion = 'still'; document.querySelectorAll('.logo').forEach((e) => e.classList.add('busy')); }); await page.waitForTimeout(300);
  const b = await page.evaluate(probe);
  ok(b.painted && b.anim === 'none' && b.logoAnim === 'none', `motion Still: the glyph is drawn but does not cycle (${b.anim})`);
  await ctx.close();
}
await browser.close();
