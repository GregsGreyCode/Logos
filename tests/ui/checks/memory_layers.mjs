// Models › Manage, "Memory and brain": one bar per agent, as long as its built-in memory's limit, cut into the list of
// its brain's pages and its own notes; beside it the figure, how many notes and how many brain pages. A memory with
// little room left says "full". No explanatory paragraph in view: the words are behind the (i). Desktop and phone.
// Picture: $OUT/memory-layers-<size>.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [label, opts] of [['desktop', { viewport: { width: 1600, height: 1000 } }], ['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true }]]) {
  const page = await (await browser.newContext(opts)).newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/models/manage`); await page.waitForSelector('[data-panel="keeps"]', { timeout: 15000 }).catch(() => {}); await page.waitForTimeout(1200);
  const block = page.locator('[data-panel="keeps"]');
  ok(await block.count() === 1 && /Memory and brain/.test(await block.innerText()), `${label}: the panel is there, after the fixed prompt's`);
  const row = (name) => block.locator('.vz-stack-r', { hasText: name }).first();
  const gary = (await row('gary').innerText().catch(() => '')).replace(/\s+/g, ' ');
  const bar = await row('gary').locator('.vz-stack-bar').getAttribute('aria-label').catch(() => '');
  ok(/7,400 of 12,000/.test(gary) && /8 notes/.test(gary) && /brain: 143 pages/.test(gary), `${label}: Gary's row: the figure, the notes, the brain's pages (${gary})`);
  ok(/5,000 list of brain pages/.test(bar) && /2,400 its own notes/.test(bar) && /of a 12,000 limit/.test(bar), `${label}: its bar says its parts in words (${bar})`);
  const widths = await row('gary').locator('.vz-seg').evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().width)));
  const whole = await row('gary').locator('.vz-stack-bar').evaluate((e) => Math.round(e.getBoundingClientRect().width));
  ok(widths.length === 2 && Math.abs(widths[0] / whole - 5000 / 12000) < 0.03 && Math.abs(widths[1] / whole - 2400 / 12000) < 0.03, `${label}: the parts are as long as their share of the limit (${widths} of ${whole})`);
  const home = (await row('household').innerText().catch(() => '')).replace(/\s+/g, ' ');
  ok(/full/.test(home) && /1 note\b/.test(home) && /brain: 1 page\b/.test(home) && !/full/.test(gary), `${label}: a memory with little room left says so, one note and one page are singular (${home})`);
  ok(await block.locator('.vz-stack-leg > span').count() === 2, `${label}: the legend names the two parts, no conversation`);
  const long = await block.evaluate((el) => [...el.querySelectorAll('p')].filter((p) => !p.closest('.st-more') && !p.closest('[hidden]') && p.textContent.trim().length > 90).length);
  ok(long === 0, `${label}: no explanatory paragraph in view`);
  const info = block.locator(':scope > .md-hh .st-info');
  await info.focus(); await page.keyboard.press('Enter'); await page.waitForTimeout(150);
  ok(/sent with every request/.test(await block.locator(':scope > .st-more').innerText().catch(() => '')), `${label}: the (i) says what the built-in memory is`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${label}: nothing wider than the screen`);
  await block.scrollIntoViewIfNeeded(); await block.screenshot({ path: `${OUT}/memory-layers-${label}.png` });
  ok(errs.length === 0, `${label}: no page errors (${errs.join(' | ')})`);
}
await browser.close();
