// A phone. (1) Two quick taps on an agent's circle: it comes a little closer as its chat opens, and does not grow to
// fill the screen. (2) Going from one conversation to another, the row of conversations is there from the first moment
// the new one is on the page, with the conversation opened lit: it does not go and come back while the room is read.
// (3) With Animations off, the chip does not animate. Picture: $OUT/phone-transitions.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const base = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2, permissions: ['microphone'] });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.route('**/api/v2/me/prefs', (r) => r.fulfill({ json: {} }));

// 1. Two quick taps.
await page.goto(base + '#/chat'); await page.waitForSelector('.void-field .agent-mark[data-href] .mark-glyph'); await page.waitForTimeout(1500);
const mark = page.locator('.void-field .agent-mark[data-href]').first();
const rest = await mark.locator('.mark-top').evaluate((m) => m.getBoundingClientRect().width);
await page.evaluate(() => { window.__widest = 0; const f = () => { const m = document.querySelector('.agent-mark.zoom-in .mark-top'); if (m) window.__widest = Math.max(window.__widest, m.getBoundingClientRect().width); requestAnimationFrame(f); }; f(); });
const g = await mark.locator('.mark-glyph').boundingBox(), x = g.x + g.width / 2, y = g.y + g.height / 2;
await page.touchscreen.tap(x, y); await page.waitForTimeout(120); await page.touchscreen.tap(x, y);
await page.waitForTimeout(1200);
const widest = await page.evaluate(() => window.__widest);
ok(/#\/chat\/\w+/.test(page.url()), `two quick taps open the chat (${page.url()})`);
ok(widest > rest * 1.05 && widest <= rest * 1.35, `the circle came a little closer, no more (${Math.round(rest)} px to ${Math.round(widest)} px of a 412 px screen)`);

// 2. From Main to a new conversation and back: what the row holds the moment it is put on the page.
await page.goto(base + '#/chat/gary'); await page.waitForSelector('.mx-chips .mx-chip.on'); await page.waitForTimeout(800);
await page.evaluate(() => {
  window.__rows = [];
  new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes) {
    const row = n.nodeType === 1 && (n.matches('.mx-chips') ? n : n.querySelector('.mx-chips'));
    if (row) window.__rows.push({ hash: location.hash, chips: row.querySelectorAll('.mx-chip').length, on: row.querySelector('.mx-chip.on')?.getAttribute('href') || null, lit: !!row.querySelector('.mx-chip.lit') });
  } }).observe(document.body, { childList: true, subtree: true });
});
await page.locator('.mx-chips .mx-chip.add').tap(); await page.waitForTimeout(150);
await page.screenshot({ path: `${OUT}/phone-transitions.png` });
await page.waitForTimeout(1200);
let rows = await page.evaluate(() => window.__rows.splice(0));
ok(rows.length >= 1 && rows.every((r) => r.chips >= 3), `the new conversation's row has its chips from the start (${JSON.stringify(rows)})`);
ok(rows[0]?.on === '#/chat/gary/thread/new' && rows[0]?.lit, 'with the conversation just opened lit');
ok(await page.locator('.mx-chips .mx-chip.add.on').count() === 1 && await page.locator('.mx-chips .mx-chip.on').count() === 1, 'and the row drawn from the room agrees: one chip lit, the new one');
await page.locator('.mx-topics .mx-chip', { hasText: 'Main' }).tap(); await page.waitForTimeout(1200);
rows = await page.evaluate(() => window.__rows.splice(0));
ok(rows.length >= 1 && rows.every((r) => r.chips >= 3) && rows[0].on === '#/chat/gary', `back in Main the same (${JSON.stringify(rows)})`);
ok(await page.locator('.mx-chips .mx-chip.panel').isVisible(), 'the ☰ chip is there');

// 3. Animations off.
await page.evaluate(() => { document.documentElement.dataset.anim = 'off'; });
await page.locator('.mx-chips .mx-chip.add').tap();
const anim = await page.waitForFunction(() => { const c = document.querySelector('.mx-chips .mx-chip.add'); return c && location.hash.endsWith('/thread/new') ? getComputedStyle(c).animationName : null; }).then((v) => v.jsonValue());
ok(anim === 'none', `Animations off: the chip does not animate (${anim})`);
ok(errs.length === 0, `no page errors (${errs.join(' | ')})`);
await browser.close();
