// The four leftovers of the 11 Dec look review: skill-store tiles readable, the Brain page filling a short window,
// the phone gesture tip covering nothing, and no Models heading spilling past its box.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'en-US' });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));

// 1. Skill-store tiles: white letters on every hue reach 4.5:1.
await page.goto(`${base}/#/skills`); await page.waitForTimeout(1800);
const tiles = await page.evaluate(() => {
  const lum = (c) => { const [r, g, b] = c.match(/[\d.]+/g).slice(0, 3).map((v) => v / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const view = document.querySelector('#view'); const out = [];
  for (let i = 0; i < 8; i++) {
    const t = document.createElement('span'); t.className = 'store-tile'; t.dataset.hue = String(i); t.textContent = 'K'; view.append(t);
    const s = getComputedStyle(t); const a = lum(s.color), b = lum(s.backgroundColor);
    out.push((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)); t.remove();
  }
  return out;
});
tiles.forEach((r, i) => ok(r >= 4.5, `skill tile hue ${i} is readable (${r.toFixed(1)}:1)`));

// 2. Brain: the page pane reaches the bottom of the window.
for (const r of ['brain/gary', 'brain/gary/projects/House/Kitchen%20refit/Quotes.md']) {
  await page.goto(`${base}/#/${r}`); await page.waitForTimeout(1800);
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight)); await page.waitForTimeout(300);
  const m = await page.evaluate(() => ({ h: innerHeight, doc: document.querySelector('.brain .doc')?.getBoundingClientRect().bottom, ask: document.querySelector('.doc .ask')?.getBoundingClientRect().bottom }));
  ok(m.doc !== undefined && m.doc >= m.h - 2, `${r}: the page pane reaches the window's bottom (${m.doc} of ${m.h})`);
  ok(m.ask !== undefined && m.ask >= m.h - 40, `${r}: the ask bar sits at the bottom (${m.ask} of ${m.h})`);
}

// 3. Phone: the gesture tip and "Earlier messages" do not overlap, in glass, paper and pop.
for (const look of [null, 'paper', 'pop']) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
  const p = await ctx.newPage(); p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(`${base}/#/chat/gary`);
  if (look) await p.evaluate((l) => { document.documentElement.dataset.look = l; }, look);
  await p.waitForTimeout(1500);
  const m = await p.evaluate(() => {
    const tip = document.querySelector('.gesture-tip'); const old = document.querySelector('.mx-older');
    if (!tip) return { tip: false };
    const a = tip.getBoundingClientRect(); if (!old) return { tip: true, old: false };
    const b = old.getBoundingClientRect();
    const hit = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
    return { tip: true, old: true, apart: a.bottom <= b.top || b.bottom <= a.top || a.right <= b.left || b.right <= a.left, top: !!hit && old.contains(hit) };
  });
  ok(m.tip, `phone ${look || 'glass'}: the gesture tip is shown`);
  if (m.old) ok(m.apart && m.top, `phone ${look || 'glass'}: "Earlier messages" is not covered by the tip`);
  await ctx.close();
}

// 4. Models: no heading wider than its box, desktop and phone.
const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
for (const [name, pg] of [['desktop', page], ['phone', phone]]) {
  await pg.goto(`${base}/#/models`); await pg.waitForTimeout(2500);
  const spill = await pg.evaluate(() => [...document.querySelectorAll('.models-page h2')].filter((h) => h.scrollWidth > h.clientWidth + 2).map((h) => h.textContent.trim()));
  ok(spill.length === 0, `${name}: no Models heading spills (${spill.join('; ')})`);
}
ok(errs.length === 0, `no page errors ${errs.slice(0, 2).join('; ')}`);
await browser.close();
