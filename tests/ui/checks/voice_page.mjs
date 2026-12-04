// Settings › Your voice, laid out (3 Dec: "just text galore with no structure"; gateway/ui/voice-page.js):
//   - a status card on top in each state: Not set up (Record your voice print), Learning (a ring of how far along,
//     "What it heard"), Recognising you (a full ring, nothing to do); and "Not on yet" when speech to text is off;
//   - the privacy line under it, always in view, and "How it works ›": a sheet on a phone, the side panel on a desktop;
//   - four tabs (Voice print, Learning, Wake words, Household): one part shown at a time, by click or arrow keys;
//     on a wide desktop (1920) no tabs, the four parts side by side in columns;
//   - Wake words: each agent's names, your own agents' rows leading to their settings (to rename them);
//   - Household: names and states only for someone who is not an admin;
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
  ok(/Not set up/.test(c) && await card(page).getByRole('button', { name: 'Record your voice print' }).isVisible(), `${size}: not set up, with Record your voice print as the next thing to do`);
  await card(page).getByRole('button', { name: 'Record your voice print' }).click(); await page.waitForTimeout(300);
  ok(await page.locator('.voiceprint-rec').isVisible() && (await tab(page, 'Voice print').getAttribute('aria-selected')) === 'true', `${size}: it opens the recorder, under Voice print`);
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
  ok(await card(page).getByRole('button', { name: 'What it heard' }).isVisible(), `${size}: the next thing to do: what it heard`);
  await page.route('**/api/v2/voiceprint/heard', (r) => r.fulfill({ json: { heard: [] } }));
  await card(page).getByRole('button', { name: 'What it heard' }).click(); await page.waitForTimeout(500);
  ok((await tab(page, 'Learning').getAttribute('aria-selected')) === 'true' && await page.locator('.voiceprint-heard-none').isVisible(), `${size}: it opens Learning and checks what the speaker heard`);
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
  const names = await page.locator('.st-tabs [role="tab"]').allTextContents();
  ok(JSON.stringify(names) === JSON.stringify(['Voice print', 'Learning', 'Wake words', 'Household']), `phone: four tabs (${names})`);
  const row = await page.locator('.st-tabs').evaluate((e) => ({ scroll: e.scrollWidth - e.clientWidth, right: e.getBoundingClientRect().right }));
  ok(row.scroll <= 1 && row.right <= 412, `phone: the four tabs fit the screen (${JSON.stringify(row)})`);
  const shown = () => page.$$eval('.st-pane', (ps) => ps.filter((p) => p.getClientRects().length).map((p) => p.dataset.tab));
  ok(JSON.stringify(await shown()) === '["print"]', 'phone: one part at a time, Voice print first');
  await tab(page, 'Wake words').click(); await page.waitForTimeout(500);
  ok(JSON.stringify(await shown()) === '["wake"]' && (await tab(page, 'Wake words').getAttribute('aria-selected')) === 'true', 'phone: a tab shows its part');
  const wake = page.locator('section[aria-label="Wake words"]');
  const mine = wake.locator('.vp-wake a.st-open');
  const wt = await wake.textContent();
  ok(/“Hey Quill” or “Quill”/.test(wt) && /Household agent/.test(wt) && /“Hey Home”/.test(wt) && /“Hey Wren”/.test(wt), `phone: each agent's wake words (${wt.slice(0, 160)})`);
  ok(await mine.count() === 2 && (await mine.first().getAttribute('href')) === '#/agents/quill/settings' && await wake.locator('.vp-wake:not(:has(a))').count() === 1,
    'phone: your own agents lead to their settings (to rename them), not someone else\'s');
  ok(await page.locator('section[aria-label="Wake word sensitivity"]').isHidden(), 'phone: no tuning for someone who is not an admin');
  await page.locator('.st-tabs [aria-selected="true"]').focus();
  await page.keyboard.press('ArrowRight'); await page.waitForTimeout(300);
  ok(JSON.stringify(await shown()) === '["household"]', 'phone: the arrow keys move along the tabs');
  const ppl = await page.locator('section[aria-label="People\'s voices"]').textContent();
  ok(/Alex/.test(ppl) && /Recognising/.test(ppl) && !/from the speaker/.test(ppl) && !/\bMe\b/.test(ppl), `phone: Household, names and states only, without you (${ppl})`);
  ok(/A voice it does not know/.test(await page.locator('section[aria-label="Guests"]').textContent()), 'phone: and what a guest gets');
  await page.screenshot({ path: `${OUT}/voice-page-household-phone.png`, fullPage: true });
  await tab(page, 'Voice print').click(); await page.waitForTimeout(300);
  const n = await words(page);
  ok(n < 190, `phone: little text in view (${n} words; the learning card's counts add ~25, was about 341 before the redesign)`);
  ok(await fits(page), 'phone: nothing wider than the screen');
  ok(errs.length === 0, `phone: no page errors ${errs.join('|')}`);
  await page.screenshot({ path: `${OUT}/voice-page-phone.png`, fullPage: true });
  await ctx.close();
}

// Desktop (1440): the tabs, and How it works in the side panel.
{
  const { ctx, page, errs } = await open('desktop', 'learning');
  ok(await page.locator('.st-tabs').isVisible(), 'desktop: the tabs');
  ok(/How it works/.test(await page.locator('.st-panel').textContent()), 'desktop: the side panel shows How it works first');
  await page.locator('.vp-quality .st-main').hover(); await page.waitForTimeout(150);
  ok(/0\.81 to 0\.93/.test(await page.locator('.st-panel').textContent()), 'desktop: pointing at a row shows its words instead');
  await page.getByRole('button', { name: 'How it works ›' }).click(); await page.waitForTimeout(300);
  ok(/switches on with 50 recordings/.test(await page.locator('.st-panel').textContent()) && await page.locator('.pick-panel').count() === 0, 'desktop: How it works › shows it in the side panel again');
  await tab(page, 'Learning').click(); await page.waitForTimeout(300);
  ok(await page.locator('section[aria-label="Help the speaker learn"]').isVisible() && await page.locator('.voiceprint-now').isHidden(), 'desktop: a tab shows its part');
  ok(errs.length === 0, `desktop: no page errors ${errs.join('|')}`);
  await page.screenshot({ path: `${OUT}/voice-page-desktop.png` });
  await ctx.close();
}

// Wide desktop (1920): no tabs; the four parts in columns.
{
  const { ctx, page, errs } = await open('wide', 'learning');
  ok(await page.locator('.st-tabs').isHidden(), 'wide: no tabs');
  const panes = await page.$$eval('.st-pane', (ps) => ps.filter((p) => p.getClientRects().length).map((p) => ({ tab: p.dataset.tab, left: Math.round(p.getBoundingClientRect().left), w: Math.round(p.getBoundingClientRect().width) })));
  ok(panes.length === 4 && new Set(panes.map((p) => p.left)).size >= 2 && panes.every((p) => p.w <= 560), `wide: the four parts side by side in columns (${JSON.stringify(panes)})`);
  ok(await page.locator('.st-pane-h', { hasText: 'Wake words' }).isVisible(), 'wide: each part under its own heading');
  ok(errs.length === 0, `wide: no page errors ${errs.join('|')}`);
  await page.screenshot({ path: `${OUT}/voice-page-wide.png`, fullPage: true });
  await ctx.close();
}

// Several households (4 Dec): whoever manages Logos sees each person's household, and whose speaker the tuning is.
{
  const { ctx, page, errs } = await open('wide', 'learning');
  await page.route('**/api/v2/voiceprint/people', (r) => r.fulfill({ json: { admin: true, people: [
    { username: 'alex', display_name: 'Alex', state: 'active', speaker: 55, labelled: 55, days: 4, window: 50, hits: 50, held: 0, you: false, household: 'Household' },
    { username: 'sam', display_name: 'Sam', state: 'learning', speaker: 3, labelled: 3, days: 1, window: 0, hits: 0, held: 0, you: false, household: 'The Rivers' }] } }));
  await page.route('**/api/v2/voice-learn/wake', (r) => r.fulfill({ json: { admin: true, household: 'household', household_name: 'Household',
    phrases: [{ phrase: 'Hey Home', agent: 'household', id: 'p0', base: 0.1, threshold: 0.1, boost: 1, lowest: 0.07, highest: 0.25, wakes: 3, misses: 0, false: 0, maybes: 0, why: null, recent: [] }] } }));
  await page.reload(); await page.waitForTimeout(2000);
  const ppl = await page.locator('section[aria-label="People\'s voices"]').textContent();
  ok(/Alex.*Household/.test(ppl) && /Sam.*The Rivers/.test(ppl), `several households: each person's household named (${ppl.slice(0, 160)})`);
  ok(/The speaker belongs to Household\./.test(await page.locator('section[aria-label="Wake word sensitivity"]').textContent()), 'several households: whose speaker the tuning is');
  ok(errs.length === 0, `several households: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
