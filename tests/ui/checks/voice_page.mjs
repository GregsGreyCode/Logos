// Settings › Your voice, laid out (3 Dec: "just text galore with no structure"; gateway/ui/voice-page.js):
//   - a status card on top in each state: Not set up (Record your voice print), Learning (a ring of how far along,
//     "What it heard"), Recognising you (a full ring, nothing to do); and "Not on yet" when speech to text is off;
//   - the privacy line under it, always in view, and "How it works ›": a sheet on a phone, the side panel on a desktop;
//   - the card as wide as the rows (or columns) under it; what is seldom wanted under More;
//   - the wake words are on Settings › Speaker: each agent's names, your own agents' rows leading to their settings;
//   - little text in view, nothing wider than a phone, no page errors.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
const RULES = { samples: 50, days: 3, window: 50, rate: 0.99, off: 0.95 };
const PROGRESS = { labelled: 23, days: 2, window: 20, hits: 19, rate: 0.95, held: 2, ready: false, missing: ['27 more commands at the speaker'] };
const LEARNING = { samples: 28, learned: 23, speaker: 23, threshold: 0.56, speaker_threshold: 0.52, own: [0.81, 0.93], others: 120, others_top: 0.43,
  tested_others: 0, state: 'learning', since: now - 3 * 86400, progress: PROGRESS };
const ACTIVE = { ...LEARNING, samples: 60, speaker: 55, state: 'active', progress: { ...PROGRESS, labelled: 55, days: 4, window: 50, hits: 50, rate: 1, ready: true, missing: [] } };
const SUMMARY = { none: null, learning: LEARNING, active: ACTIVE };
const SIZES = { phone: { width: 412, height: 915 }, desktop: { width: 1440, height: 900 }, wide: { width: 1920, height: 1080 } };

async function open(size, state, { admin = true, on = true } = {}) {
  const mob = size === 'phone';
  const ctx = await browser.newContext({ viewport: SIZES[size], isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/voiceprint', (r) => r.fulfill({ json: { on, enrolled: state !== 'none', summary: SUMMARY[state], seconds: 25, need: 6, admin, rules: RULES,
    prompt: 'Read this aloud.' } }));
  await page.route('**/api/v2/voiceprint/people', (r) => r.fulfill({ json: admin
    ? { admin, people: [{ username: 'alex', display_name: 'Alex', state: 'active', speaker: 55, labelled: 55, days: 4, window: 50, hits: 50, held: 0, you: false },
      { username: 'me', display_name: 'Me', state: 'learning', speaker: 9, labelled: 9, days: 1, window: 7, hits: 6, held: 0, you: true }] }
    : { admin, people: [{ username: 'alex', display_name: 'Alex', state: 'active', you: false }, { username: 'me', display_name: 'Me', state: 'learning', you: true }] } }));
  await page.route('**/api/v2/voice-learn', (r) => r.fulfill({ json: { on: false, available: true, admin, clips: [],
    doing: { week: '2026-W49', turns: 4, misheard: 0, rate: 0, wake_misses: 0, kept: 0 }, proposals: [], rules: { days: 90 } } }));
  // Agents: Quill and the household's are yours, Wren is someone else's.
  const AG = (name, display_name) => ({ name, display_name, matrix_id: `@${name}-agent:test`, running: true, model_up: true, voice: true, shared: name === 'household' });
  await page.route('**/api/v2/agents', (r) => r.fulfill({ json: { agents: [AG('household', 'Household agent'), AG('quill', 'Quill')], others: [AG('wren', 'Wren')] } }));
  const phrases = [{ phrase: 'Hey Quill', agent: 'quill' }, { phrase: 'Quill', agent: 'quill' }, { phrase: 'Hey Home', agent: 'household' }, { phrase: 'Hey Wren', agent: 'wren' }];
  await page.route('**/api/v2/voice-learn/wake', (r) => r.fulfill({ json: admin
    ? { admin, phrases: phrases.map((p, i) => ({ ...p, id: `p${i}`, base: 0.1, threshold: 0.1, boost: 1, lowest: 0.07, highest: 0.25, wakes: 3, misses: 0, false: 0, maybes: 0, why: null, recent: [] })) }
    : { admin, phrases } }));
  await page.goto(`${BASE}/#/settings/voice`);
  await page.waitForFunction(() => document.querySelector('.vp-status .vp-state'), null, { timeout: 15000 }).catch(() => {});
  await page.waitForTimeout(1200);
  return { ctx, page, errs };
}
const card = (page) => page.locator('.vp-status');
const tab = (page, name) => page.getByRole('tab', { name, exact: true });
const words = (page) => page.evaluate(() => document.querySelector('.settings-body').innerText.split(/\s+/).filter(Boolean).length);
const fits = (page) => page.$$eval('.settings-body *', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth + 1));

// The status card, in each state, on a phone and a desktop.
for (const size of ['phone', 'desktop']) {
  let { ctx, page, errs } = await open(size, 'none');
  let c = await card(page).textContent();
  ok(/Not set up/.test(c) && await card(page).locator('button:not(.st-info)').count() === 0 && await page.locator('.voiceprint-record').count() === 0, `${size}: not set up, with no button on the card and no row to open the recorder`);
  ok(await page.locator('.voiceprint-rec').isVisible() && await page.locator('.vp-more').isHidden(), `${size}: the recorder is there: one way to record, and nothing else yet`);
  ok(errs.length === 0, `${size} not set up: no page errors ${errs.join('|')}`);
  if (size === 'phone') await page.screenshot({ path: `${OUT}/voice-page-none-phone.png`, fullPage: true });
  await ctx.close();

  ({ ctx, page, errs } = await open(size, 'learning'));
  c = await card(page).textContent();
  const facts = card(page).locator('.vp-facts');
  ok(/Learning your voice/.test(c) && /nothing private is said out loud/.test(c), `${size}: learning, and what that means meanwhile, in view`);
  const ft = (await facts.textContent()) || '';
  ok(await facts.count() === 1 && /Recordings\s*\d+ of \d+/.test(ft) && /Different days\s*\d+ of \d+/.test(ft) && /Recognised/.test(ft) && /needs \d+% of the last \d+/.test(ft)
    && !/\d+% of the way/.test(c) && await card(page).locator('.vp-ring').count() === 0, `${size}: the server's counts beside its targets, no blended score (${ft.replace(/\s+/g, ' ').slice(0, 140)})`);
  const tb = await card(page).locator('.st-title').boundingBox(), cb = await card(page).boundingBox(), fb = await card(page).locator('.vp-facts').boundingBox();
  ok(tb.height < 40 && fb.y >= tb.y + tb.height && fb.width > cb.width * 0.6, `${size}: the card's title is one line, its counts under the words across the card (title ${Math.round(tb.height)} px high)`);
  ok(await card(page).getByRole('button', { name: 'What it heard' }).count() === 0 && await page.locator('.vp-counts').count() === 0, `${size}: What it heard is once, under Learning; the counts once, on the card`);
  await page.route('**/api/v2/voiceprint/heard', (r) => r.fulfill({ json: { heard: [] } }));
  await page.getByRole('button', { name: 'Check what it heard' }).click(); await page.waitForTimeout(500);
  ok(await page.locator('.voiceprint-heard-none').isVisible(), `${size}: Learning checks what the speaker heard`);
  await page.screenshot({ path: `${OUT}/voice-page-learning-${size}.png` });
  ok(errs.length === 0, `${size} learning: no page errors ${errs.join('|')}`);
  await ctx.close();

  ({ ctx, page, errs } = await open(size, 'active'));
  c = await card(page).textContent();
  ok(/Recognising you/.test(c) && /50 of the last 50/.test(c) && await card(page).locator('.vp-facts').count() === 0 && await card(page).locator('.vp-next').count() === 0,
    `${size}: recognising you, a full ring, nothing to do (${c.slice(0, 80)})`);
  ok(errs.length === 0, `${size} recognising: no page errors ${errs.join('|')}`);
  await ctx.close();
}
{
  const { ctx, page, errs } = await open('phone', 'learning', { on: false });
  ok(/Not on yet/.test(await card(page).textContent()), 'speech to text off: the card says it is not on yet');
  ok(errs.length === 0, `not on: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// Phone: the privacy line, How it works in a sheet, the tabs.
{
  const { ctx, page, errs } = await open('phone', 'learning', { admin: false });
  const priv = await page.locator('.vp-privacy').textContent();
  ok(/never the recording/.test(priv) && /could fool it/.test(priv) && await page.locator('.vp-privacy').isVisible(), 'phone: the privacy line, in view');
  await page.getByRole('button', { name: 'How it works ›' }).click(); await page.waitForTimeout(400);
  const how = page.locator('.pick-panel');
  ok(await how.isVisible() && /How it works/.test(await how.textContent()) && /switches on with 50 recordings from the speaker on 3 different days/.test(await how.textContent()),
    'phone: How it works opens a sheet with the long words');
  await how.locator('.pick-close').click(); await page.waitForTimeout(400);
  ok(await page.locator('.st-tabs, [role="tab"]').count() === 0, 'phone: no tabs: one column');
  ok(await page.locator('section[aria-label="People\'s voices"], section[aria-label="Guests"], section[aria-label="Wake words"]').count() === 0, 'phone: no wake words and no list of other people here');
  // The wake words are the speaker's: Settings › Speaker
  await page.goto(`${BASE}/#/settings/speaker`); await page.waitForSelector('section[aria-label="Wake words"] .vp-wake'); await page.waitForTimeout(400);
  const wake = page.locator('section[aria-label="Wake words"]');
  const mine = wake.locator('.vp-wake a.st-open');
  const wt = await wake.textContent();
  ok(/“Hey Quill” or “Quill”/.test(wt) && /Household agent/.test(wt) && /“Hey Home”/.test(wt) && /“Hey Wren”/.test(wt), `Speaker: each agent's wake words (${wt.slice(0, 160)})`);
  ok(await mine.count() === 2 && (await mine.first().getAttribute('href')) === '#/agents/quill/settings' && await wake.locator('.vp-wake:not(:has(a))').count() === 1,
    'Speaker: your own agents lead to their settings (to rename them), not someone else\'s');
  ok(await page.locator('section[aria-label="Wake word sensitivity"]').isHidden(), 'Speaker: no tuning for someone who is not an admin');
  await wake.evaluate((e) => e.scrollIntoView({ block: 'center' })); await page.waitForTimeout(200);
  await page.screenshot({ path: `${OUT}/speaker-wake-words-phone.png` });
  await page.goto(`${BASE}/#/settings/voice`); await page.waitForSelector('.vp-status .vp-state'); await page.waitForTimeout(800);
  const n = await words(page);
  ok(n < 220, `phone: little text on the whole page, which now holds what two tabs held (${n} words; one tab alone was about 341 before the redesign)`);
  ok(await fits(page), 'phone: nothing wider than the screen');
  ok(errs.length === 0, `phone: no page errors ${errs.join('|')}`);
  await page.screenshot({ path: `${OUT}/voice-page-phone.png`, fullPage: true });
  await ctx.close();
}

// Desktop (1440) and wide (1920): the card as wide as the rows or columns under it; How it works in the side panel.
for (const size of ['desktop', 'wide']) {
  const { ctx, page, errs } = await open(size, 'learning');
  const boxes = await page.$$eval('.voice-page > :is(.st-group, .st-block)', (els) => els.filter((e) => e.getClientRects().length).map((e) => { const r = e.getBoundingClientRect(); return { l: Math.round(r.left), r: Math.round(r.right) }; }));
  const cb = await card(page).boundingBox();
  const left = Math.min(...boxes.map((b) => b.l)), right = Math.max(...boxes.map((b) => b.r));
  ok(Math.abs(cb.x - left) <= 1 && Math.abs(cb.x + cb.width - right) <= 1, `${size}: the card is as wide as what is under it (${Math.round(cb.x)} to ${Math.round(cb.x + cb.width)}; the rows ${left} to ${right})`);
  ok(await page.locator('.st-tabs, [role="tab"]').count() === 0 && await page.locator('.vp-quality, .vp-made').count() === 0, `${size}: no tabs and no status rows`);
  ok(!(await page.locator('.st-panel').isVisible()), `${size}: no side panel until an ⓘ is pressed`);
  await card(page).locator('.st-info').click(); await page.waitForTimeout(150);
  ok(/0\.81 to 0\.93/.test(await page.locator('.st-panel').textContent()), `${size}: the card's ⓘ shows its scores in the panel`);
  await page.getByRole('button', { name: 'How it works ›' }).click(); await page.waitForTimeout(300);
  ok(/switches on with 50 recordings/.test(await page.locator('.st-panel').textContent()) && await page.locator('.pick-panel').count() === 0, `${size}: How it works › shows it in the side panel again`);
  ok(errs.length === 0, `${size}: no page errors ${errs.join('|')}`);
  await page.screenshot({ path: `${OUT}/voice-page-${size}.png`, fullPage: size === 'wide' });
  await ctx.close();
}

// Several households: whose speaker the tuning is, on Settings › Speaker.
{
  const { ctx, page, errs } = await open('wide', 'learning');
  await page.route('**/api/v2/voice-learn/wake', (r) => r.fulfill({ json: { admin: true, household: 'household', household_name: 'Household',
    phrases: [{ phrase: 'Hey Home', agent: 'household', id: 'p0', base: 0.1, threshold: 0.1, boost: 1, lowest: 0.07, highest: 0.25, wakes: 3, misses: 0, false: 0, maybes: 0, why: null, recent: [] }] } }));
  await page.goto(`${BASE}/#/settings/speaker`); await page.waitForSelector('section[aria-label="Wake word sensitivity"]:not([hidden])'); await page.waitForTimeout(300);
  ok(/The speaker belongs to Household\./.test(await page.locator('section[aria-label="Wake word sensitivity"]').textContent()), 'several households: whose speaker the tuning is');
  ok(errs.length === 0, `several households: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
