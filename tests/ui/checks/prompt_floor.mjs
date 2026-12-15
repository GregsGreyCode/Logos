// The fixed prompt size and the window the agents need (11 Dec; gateway/model_stats.py, gateway/model_fit.py,
// gateway/ui/models-week.js "Fixed prompt size", Settings > Model > Context window, Model PC cards, Activity).
// Figures are those of the real rule (model_fit.window_need) for a fixed prompt of 50,240 tokens, hermes summarising a
// chat at 80 % of the context: context 69,632 at least, 83,968 comfortable; window 86,016 at least, 100,352 comfortable.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const IDS = ['week', 'usage', 'context', 'prompt', 'busy', 'tools', 'there', 'gpu'];
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = (set = {}) => fetch(`${BASE}/__model_pc`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reset: true, set }) });
const NEED = { fixed: 50240, agent: 'gary', context_min: 69632, context_comfortable: 83968, window_min: 86016, window_comfortable: 100352,
  rules: { turn: 8192, conversation: 16384, reply: 16384, compress_at: 0.8, least: 64000 } };
const SEC = 'section[aria-label="Model PC"]';

for (const [label, opts] of [['desktop', { viewport: { width: 1600, height: 1000 } }], ['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const tap = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  // ── the Models page: the block ──
  await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); d.prefs.models_shown = IDS; await route.fulfill({ json: d }); });
  await page.goto(`${BASE}/#/models/manage`); await page.waitForSelector('[data-panel="prompt"]'); await page.waitForTimeout(1500);
  const block = page.locator('[data-panel="prompt"]');
  const text = async () => (await block.innerText()).replace(/\s+/g, ' ');
  ok(/Minimum window 86k tokens/i.test(await text()) && /comfortable from 100k/i.test(await text()) && /Largest fixed prompt 50,240/i.test(await text()), `${label}: the block says the least window and the comfortable one (${(await text()).slice(0, 120)})`);
  // 13 Dec: one stacked bar per agent, the length of its window; the figure and a tag at its right, the parts in words on the bar
  const rowOf = (name) => block.locator('.vz-stack-r', { hasText: name }).first();
  const gary = (await rowOf('gary').innerText().catch(() => '')).replace(/\s+/g, ' ');
  const garyBar = await rowOf('gary').locator('.vz-stack-bar').getAttribute('aria-label').catch(() => '');
  ok(/50,240/.test(gary) && /tight/.test(gary) && /30,640 tool descriptions/.test(garyBar) && /14,200 rules/.test(garyBar), `${label}: Gary's bar: the fixed prompt, "tight", and its parts said in words (${gary} | ${garyBar})`);
  ok(await rowOf('gary').locator('.vz-stack-cut').count() === 1, `${label}: a dashed mark where older messages are summarised`);
  ok(/estimated from its files/.test((await rowOf('bela').innerText().catch(() => '')) || (await text())), `${label}: an agent that has not answered yet is said to be estimated`);
  ok(/speaker's short prompt 7,480/.test(await text()), `${label}: the speaker's short prompt is its own figure`);
  ok(await block.locator('.vz-stack-leg > span').count() >= 5, `${label}: one legend names the parts`);
  const tools = page.locator('[data-panel="tools"]');
  ok(/Largest tool descriptions/i.test(await tools.innerText()) && /mail send/i.test(await tools.innerText()), `${label}: the largest tool descriptions are named, in the Fixed prompt size panel (15 Dec: no card of their own)`);
  // the tip
  const info = block.locator(':scope > .md-hh .st-info');
  await info.focus(); await page.keyboard.press('Enter'); await page.waitForTimeout(150);
  ok(await info.getAttribute('aria-expanded') === 'true' && /80 % of its window/.test(await block.locator(':scope > .st-more').innerText()), `${label}: the (i) opens, from the keyboard, and says when older messages are summarised`);
  const long = await block.evaluate((el) => [...el.querySelectorAll('p')].filter((p) => !p.closest('.st-more') && !p.closest('[hidden]') && p.textContent.trim().length > 90).map((p) => p.textContent.trim().slice(0, 40)));
  ok(long.length === 0, `${label}: no explanatory paragraph in view (${long.join('|') || 'none'})`);
  const tb = block.locator('.vz-tbtn').first();
  await tap(tb); await page.waitForTimeout(150);
  ok(await block.locator('table tbody tr').count() === 8 && /Tool descriptions/i.test(await block.locator('table').innerText()), `${label}: the same as a table, a row for each part`);
  const spill = await page.$$eval('.md-panel', (els) => els.filter((e) => { const R = e.getBoundingClientRect(); return [...e.querySelectorAll('*')].some((d) => { const r = d.getBoundingClientRect(); return r.width && !d.closest('[hidden], .visually-hidden, .chart-tip, .table-box, .vz-tbl-scroll, .pc-table-box') && (r.right > R.right + 1 || r.left < R.left - 1); }); }).map((e) => e.dataset.panel));
  ok(spill.length === 0 && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: nothing spills out of a panel or the screen (${spill.join(', ') || 'none'})`);
  await page.screenshot({ path: `${OUT}/prompt_floor_models_${label}.png`, fullPage: true });
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// ── Settings: the window row and its sizes ──
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/agents/gary/settings', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    const r = await route.fetch(); const d = await r.json();
    d.model = { ...d.model, running: 118784 };
    await route.fulfill({ response: r, json: d });
  });
  await page.goto(`${BASE}/#/agents/gary/settings`); await page.waitForSelector('.agent-settings .window-row'); await page.waitForTimeout(600);
  const row = (await page.locator('.window-row').innerText()).replace(/\s+/g, ' ');
  ok(/Running with 118,784 tokens · fixed prompt 50,240/.test(row), `Settings: the window row says what the agent runs with and its fixed prompt (${row})`);
  const tips = await page.locator('#model-window option').evaluateAll((os) => os.map((o) => `${o.textContent}|${o.title}`));
  ok(tips[0] === '16,384 tokens|Too small for this agent' && tips[1] === '32,768 tokens|Too small for this agent' && tips[2] === '65,536 tokens|Too small for this agent', `Settings: the sizes under what it needs say so (${tips.join(' ; ')})`);
  ok(tips[3] === '96,512 tokens|' && tips[4] === '131,072 tokens|', `Settings: a size over the comfortable one says nothing`);
  ok(errs.length === 0, `Settings: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// ── Model PC: the cards ──
for (const [label, opts] of [['desktop', { viewport: { width: 1440, height: 900 } }], ['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await reset({ need: NEED });
  await page.goto('about:blank'); await page.goto(`${BASE}/#/models/manage`); await page.waitForSelector(SEC); await page.waitForTimeout(500);
  await page.getByRole('button', { name: 'Download a model' }).click();
  const sheet = page.locator('.pc-sheet.pc-pick'); await sheet.waitFor(); await page.waitForTimeout(500);
  const offer = sheet.locator('.pc-pick-out .pc-cards > .pc-card');
  const cards = await offer.evaluateAll((els) => els.map((el) => ({ name: el.querySelector('.pc-card-name').textContent, window: el.querySelector('.pc-fact-window dd').textContent.replace(/\s+/g, ' ').trim(),
    mark: el.dataset.window || '', off: el.classList.contains('pc-card-off'), note: (el.querySelector('.pc-card-mark') || {}).textContent || '' })));
  const small = cards.filter((c) => c.mark === 'small');
  ok(small.length === 2 && small.every((c) => /^66k tokens · too small$/.test(c.window)), `${label}: the 65k windows read "66k tokens · too small" (${small.map((c) => c.window).join(', ')})`);
  ok(small.every((c) => c.off && /they need 86k/.test(c.note)), `${label}: they are set back, with why (${small.map((c) => c.note).join(' | ')})`);
  const order = cards.map((c) => c.mark === 'small');
  ok(JSON.stringify(order) === JSON.stringify([...order].sort((a, b) => a - b)) && cards[0].mark !== 'small', `${label}: the small ones come after the rest (${cards.map((c) => c.name).join(', ')})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: no sideways scroll`);
  await sheet.screenshot({ path: `${OUT}/prompt_floor_pc_${label}.png` });
  // the first offer, on a PC that has no model: the only ones that fit are too small
  await ctx.close();
  const ctx2 = await browser.newContext(opts);
  const p2 = await ctx2.newPage(); const errs2 = []; p2.on('pageerror', (e) => errs2.push(e.message));
  await reset({ models: [], files: [], need: { ...NEED, window_min: 150000, window_comfortable: 170000 } });
  await p2.goto(`${BASE}/#/models/manage`); await p2.waitForSelector(SEC); await p2.waitForTimeout(600);
  const first = (await p2.locator(`${SEC} .pc-first`).innerText()).replace(/\s+/g, ' ');
  ok(/too small for these agents \(150k needed\)/.test(first), `${label}: the first offer says when its window is too small (${first})`);
  ok(errs.length === 0 && errs2.length === 0, `${label}: no page errors ${errs.concat(errs2).join('|')}`);
  await ctx2.close();
}
await reset();

// ── Agent settings: the agent at a glance (13 Dec: moved here from Activity, admins only) ──
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/agents/gary/settings`); await page.waitForSelector('.act-glance:not([hidden])'); await page.waitForTimeout(500);
  const glance = (await page.locator('.act-glance').innerText()).replace(/\s+/g, ' ');
  ok(/50k/.test(glance) && /tokens before every request/.test(glance), `Settings: the glance shows the fixed prompt (${glance})`);
  const info = page.locator('.act-glance .st-info');
  await info.click(); await page.waitForTimeout(150);
  ok(await info.getAttribute('aria-expanded') === 'true' && /window of at least 86,016 tokens/.test(await page.locator('.act-glance .st-more').innerText()), 'Settings: the (i) opens and names the window it needs');
  ok(errs.length === 0, `Settings: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
