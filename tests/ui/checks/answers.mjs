// What Logos answers on a page is a coloured card everywhere (10 Dec; gateway/ui/answers.js): a status line given
// words after you did something becomes the card, with its kind read from the words; a line that is simply part of the
// page, or that changes with nobody touching anything, stays small print.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
for (const [tag, opts] of [['desktop', { viewport: { width: 1280, height: 900 } }], ['phone', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }]]) {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(BASE + '#/settings/appearance'); await page.waitForSelector('.chat-mine-row');
  // Nobody has touched anything: words put in a line now are a state, not an answer.
  const quiet = await page.evaluate(async () => { const el = document.querySelector('.chat-style-group').appendChild(Object.assign(document.createElement('p'), { className: 'when probe-a' })); el.setAttribute('role', 'status');
    el.textContent = 'Saved.'; await new Promise((r) => setTimeout(r, 100)); const was = el.classList.contains('st-answer'); el.remove(); return was; });
  ok(quiet === false, `${tag}: a line that changes with nobody touching anything stays small print`);
  // The kinds, read from the words.
  const tones = await page.evaluate(async () => { const { toneOf } = await import('/ui/answers.js');
    return [['Saved: it follows you to your other devices.', 'good'], ['Used here, but could not be saved just now.', 'bad'], ['Not saved: Logos did not answer.', 'bad'], ['Saving…', 'wait'],
      ['Jo is invited.', 'good'], ['That name is already used.', 'bad'], ['Music plays on Echo Studio.', ''], ['Address copied.', ''], ['Copied.', 'good']].map(([t, want]) => [t, want, toneOf(t)]); });
  ok(tones.every(([, want, got]) => want === got), `${tag}: the kind is read from the words (${tones.filter(([, w, g]) => w !== g).map(([t, w, g]) => `${t} → ${g || 'plain'}, wanted ${w || 'plain'}`).join('; ') || 'all as expected'})`);
  // A real one: change a setting, and the "Saved" line under the group is a green card.
  if (tag === 'desktop') await page.locator('select[data-choice="motion"]').selectOption('still');
  else { await page.locator('[data-choice="motion"]').tap(); await page.locator('.st-option', { has: page.locator('input[value="still"]') }).tap(); }
  const card = page.locator('.appearance-note.st-answer').first();
  await card.waitFor({ timeout: 4000 }).catch(() => {});
  const a = await card.evaluate((el) => { const c = getComputedStyle(el); return { tone: el.dataset.tone, text: el.textContent, bar: parseFloat(c.borderLeftWidth), size: parseFloat(c.fontSize), bg: c.backgroundColor, mark: getComputedStyle(el, '::before').content, wide: el.scrollWidth <= el.clientWidth + 1 }; }).catch(() => null);
  ok(!!a && a.tone === 'good' && a.bar >= 3 && a.size >= 15 && a.bg !== 'rgba(0, 0, 0, 0)' && a.mark === '"✓"', `${tag}: after a change, "Saved" is a green card with a tick (${JSON.stringify(a)})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${tag}: nothing wider than the screen`);
  await card.scrollIntoViewIfNeeded().catch(() => {}); await page.waitForTimeout(1000); await page.screenshot({ path: `${OUT}/answers-saved-${tag}.png` });
  // Words in progress stay small print; emptied, the card is gone.
  const more = await page.evaluate(async () => { const el = document.querySelector('.appearance-note.st-answer'); el.textContent = 'Saving…'; await new Promise((r) => setTimeout(r, 100));
    const wait = el.dataset.tone, size = getComputedStyle(el).fontSize; el.textContent = ''; await new Promise((r) => setTimeout(r, 100)); return { wait, size, gone: !el.classList.contains('st-answer') }; });
  ok(more.wait === 'wait' && parseFloat(more.size) <= 13 && more.gone, `${tag}: "Saving…" stays small print, and an emptied line is no card (${JSON.stringify(more)})`);
  ok(errs.length === 0, `${tag}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
