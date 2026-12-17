// Progressive disclosure across Settings (2 Dec; gateway/ui/setting.js): each row a title and at most one short
// line; the longer words on a desktop in the side panel beside the page, for the row pointed at or focused (and read to
// a screen reader through aria-describedby); on a phone behind an ⓘ that opens them in place, never on hover alone.
// What must never be folded away (what voice learning keeps and for how long, that a recording could fool it, why a
// kind of notification cannot be turned off, deleting a voice print, what the email agent may not do) stays in view.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SUMMARY = { samples: 60, learned: 55, speaker: 55, threshold: 0.56, speaker_threshold: 0.52, own: [0.81, 0.93], others: 120, others_top: 0.43,
  tested_others: 0, state: 'learning', progress: { labelled: 23, days: 2, window: 20, hits: 19, rate: 0.95, held: 2, ready: false, missing: ['27 more commands at the speaker'] } };
// (7 Dec: Settings › Quick commands is no longer a page; a new command's page, which is, stands in for it.)
const PAGES = ['appearance', 'home', 'notifications', 'email', 'speaker', 'voice', 'words', 'quick/new', 'sites', 'agent'];
// Never folded away, page by page.
const KEEP = {
  voice: [/never the recording/, /a recording of your voice could fool it/, /nothing private is said out loud/, /deleted after 90 days/, /another voice is never kept/,
    /stops recognising you/],
  notifications: [/Cannot be turned off: a safety alert/, /Cannot be turned off: an agent waits for your answer/, /A request waiting on you always shows/],
  email: [/never sends, deletes or moves mail/],
  agent: [/about a minute without replies/],
};

async function open(mob, p) {
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/voiceprint', (r) => r.fulfill({ json: { on: true, enrolled: true, summary: SUMMARY, seconds: 25, need: 6, admin: true,
    rules: { samples: 50, days: 3, window: 50, rate: 0.99, off: 0.95 }, prompt: 'Read this aloud.' } }));
  await page.route('**/api/v2/voiceprint/people', (r) => r.fulfill({ json: { people: [] } }));
  await page.route('**/api/v2/voice-learn', (r) => r.fulfill({ json: { on: false, available: true, admin: true, clips: [],
    doing: { week: '2026-W49', turns: 4, misheard: 0, rate: 0, wake_misses: 0, kept: 0 }, proposals: [], rules: { days: 90 } } }));
  await page.route('**/api/v2/voice-learn/wake', (r) => r.fulfill({ json: { phrases: [] } }));
  // The agent's page with a change saved and waiting for a restart: the banner offers Restart now, with what it costs.
  if (p === 'agent') await page.route('**/api/v2/agents/gary/settings', async (r) => {
    if (r.request().method() !== 'GET') return r.continue();
    const res = await r.fetch(); r.fulfill({ response: res, json: { ...(await res.json()), pending: true } });
  });
  await page.goto(`${BASE}/${p === 'agent' ? '#/agents/gary/settings' : `#/settings/${p}`}`);
  // Each page fills in as its answers come: wait for its rows to settle.
  await page.waitForFunction(() => document.querySelectorAll('.st-row').length > 0, null, { timeout: 15000 }).catch(() => {});
  await page.waitForTimeout(p === 'notifications' ? 3500 : 1500);
  if (p === 'notifications') await page.waitForFunction(() => document.querySelectorAll('.notify-kind').length > 8, null, { timeout: 15000 }).catch(() => {});
  await page.evaluate(() => document.querySelectorAll('button.st-fold[aria-expanded="false"]').forEach((b) => b.click()));     // the kinds behind "More kinds" (13 Dec)
  await page.waitForTimeout(150);
  return { ctx, page, errs };
}

// The words in view: on a page in parts (setting.js tabs(): Your voice), each part's in turn, as each is shown (a line
// that must stay is in view whenever its setting is), then back to the first part.
async function keptText(page) {
  const tabs = page.locator('.st-tabs [role="tab"]');
  const n = await tabs.count();
  if (!n || !(await tabs.first().isVisible())) return page.locator('.page').innerText();
  let text = '';
  for (let i = 0; i < n; i++) { await tabs.nth(i).click(); await page.waitForTimeout(80); text += `\n${await page.locator('.page').innerText()}`; }
  await tabs.first().click(); await page.waitForTimeout(80);
  return text;
}

// What the rows look like now: per row, its visible short lines, whether its "more" shows in place, its ⓘ.
const rowsOf = (page) => page.$$eval('.st-row', (rows) => rows.map((r, i) => {
  r.dataset.ix = String(i);
  const vis = (e) => !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const main = r.querySelector(':scope > .st-main');
  const more = r.querySelector(':scope > .st-more');
  const info = main && main.querySelector('.st-info, .st-more-btn');
  return { ix: i, title: (main && main.querySelector('.st-title') || {}).textContent || '', shorts: [...(main ? main.querySelectorAll('.st-short') : [])].filter(vis).length,
    moreId: more ? more.id : '', moreText: more ? more.textContent.trim() : '', moreShown: vis(more), info: !!info && vis(info), shown: vis(r),
    controls: [...r.querySelectorAll('input, select, textarea, button:not(.st-info):not(.st-more-btn)')].filter((c) => c.closest('.st-row') === r)
      .map((c) => c.getAttribute('aria-describedby') || '') };
}));

// Desktop: one short line a row, the longer words in the side panel on hover and on focus, described for screen readers.
for (const p of PAGES) {
  const { ctx, page, errs } = await open(false, p);
  const rows = (await rowsOf(page)).filter((r) => r.shown);
  // Email with no agent that reads mail is an empty state under its privacy line: no rows to draw.
  ok(rows.length > 0 || (p === 'email' && await page.locator('.mail-page .empty-state').count() === 1), `desktop ${p}: drawn as setting rows (${rows.length})`);
  ok(rows.every((r) => r.shorts <= 1), `desktop ${p}: every row has at most one short line`);
  ok(rows.every((r) => !r.moreShown), `desktop ${p}: no long explanation open in the page itself`);
  const withMore = rows.filter((r) => r.moreId);
  // 13 Dec (density): the panel is not there until an ⓘ is pressed, and is not drawn idle.
  ok(!(await page.locator('.st-panel').isVisible()) && !(await page.locator('.st-panel-idle').count()), `desktop ${p}: no side panel, and no idle hint, until an ⓘ is pressed`);
  let shown = 0, described = 0;
  for (const r of withMore) {
    const info = page.locator(`.st-row[data-ix="${r.ix}"] > .st-main :is(.st-info, .st-more-btn)`).first();
    await info.click(); await page.waitForTimeout(60);
    const panel = (await page.locator('.st-panel').textContent()).replace(/\s+/g, ' ');
    if (await page.locator('.st-panel').isVisible() && panel.includes(r.moreText.replace(/\s+/g, ' ').slice(0, 40))) shown += 1;
    if (r.controls.length && r.controls.every((d) => d.split(' ').includes(r.moreId))) described += 1;
    else if (!r.controls.length) described += 1;
  }
  ok(shown === withMore.length, `desktop ${p}: pressing a row's ⓘ shows its explanation in the side panel (${shown} of ${withMore.length})`);
  ok(described === withMore.length, `desktop ${p}: each row's controls are described by its explanation (aria-describedby; ${described} of ${withMore.length})`);
  if (withMore.length) {
    const last = page.locator(`.st-row[data-ix="${withMore[withMore.length - 1].ix}"] > .st-main :is(.st-info, .st-more-btn)`).first();
    await last.click(); await page.waitForTimeout(60);
    ok(!(await page.locator('.st-panel').isVisible()), `desktop ${p}: pressing the same ⓘ again closes it`);
  }
  const text = await keptText(page);
  for (const re of KEEP[p] || []) ok(re.test(text), `desktop ${p}: always in view: ${re.source}`);
  if (p === 'voice') ok(await page.getByRole('button', { name: 'Delete my voice print' }).isVisible(), 'desktop voice: Delete my voice print in view');
  if (p === 'notifications' || p === 'voice') await page.screenshot({ path: `${OUT}/settings-disclosure-${p}-desk.png`, fullPage: true });
  ok(errs.length === 0, `desktop ${p}: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// Phone: ⓘ opens the words in place and closes them; nothing only on hover; the same lines always in view.
for (const p of PAGES) {
  const { ctx, page, errs } = await open(true, p);
  const rows = (await rowsOf(page)).filter((r) => r.shown);
  ok(rows.every((r) => r.shorts <= 1), `phone ${p}: every row has at most one short line`);
  const withMore = rows.filter((r) => r.moreId);
  ok(withMore.every((r) => r.info && !r.moreShown), `phone ${p}: every explanation is behind a visible ⓘ, closed at first (${withMore.length})`);
  ok(!(await page.locator('.st-panel').isVisible()), `phone ${p}: no side panel`);
  let toggled = 0;
  for (const r of withMore) {
    const info = page.locator(`.st-row[data-ix="${r.ix}"] > .st-main :is(.st-info, .st-more-btn)`).first();
    const more = page.locator(`#${r.moreId}`);
    if ((await info.getAttribute('aria-controls')) !== r.moreId) continue;
    await info.tap(); await page.waitForTimeout(80);
    const open1 = await more.isVisible() && (await info.getAttribute('aria-expanded')) === 'true';
    await info.tap(); await page.waitForTimeout(80);
    const shut = !(await more.isVisible()) && (await info.getAttribute('aria-expanded')) === 'false';
    if (open1 && shut) toggled += 1;
  }
  ok(toggled === withMore.length, `phone ${p}: ⓘ opens and closes the explanation in place (aria-expanded, aria-controls; ${toggled} of ${withMore.length})`);
  const text = await keptText(page);
  for (const re of KEEP[p] || []) ok(re.test(text), `phone ${p}: always in view: ${re.source}`);
  const fits = await page.$$eval('.st-row', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth + 0.5));
  ok(fits, `phone ${p}: every row fits the screen`);
  if (p === 'notifications' || p === 'voice') {
    const first = page.locator('.st-row .st-info').first();
    await first.tap(); await page.waitForTimeout(100);
    await page.screenshot({ path: `${OUT}/settings-disclosure-${p}-phone.png`, fullPage: true });
  }
  ok(errs.length === 0, `phone ${p}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
