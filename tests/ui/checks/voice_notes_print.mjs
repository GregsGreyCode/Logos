// Settings › Your voice › Learning › "In your voice notes" (5 Dec; gateway/ui/voice-page.js showNotes):
//   - the voice notes a person records in Logos teach their voice print: the switch for it, the count in plain
//     words ("12 voice notes on 2 days"), the facts beside what they need, and that they do not count for the speaker;
//   - once it is sure: "Recognised in your voice notes", whatever the speaker's own state is;
//   - switching it off and "Forget my voice notes" ask the server and show what came back;
//   - a print from before (no notes in its summary) and no print at all: the group is not there;
//   - nothing wider than a phone, no page errors.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
const RULES = { samples: 50, days: 3, window: 50, rate: 0.99, off: 0.95, notes: { notes: 30, days: 3, window: 30, rate: 0.95, off: 0.85, min_s: 2 } };
const PROGRESS = { labelled: 11, days: 2, window: 11, hits: 6, rate: 0.55, held: 4, ready: false, missing: ['39 more commands at the speaker'] };
const NOTES = { on: true, state: 'learning', since: 0, threshold: 0.55,
  progress: { notes: 12, samples: 30, days: 2, day_share: 0.6, window: 12, hits: 11, rate: 0.92, held: 1, false_accepts: 0, cohort_over: 0, ready: false,
    missing: ['18 more voice notes', 'voice notes on 1 more day', 'recognising you in 95% of the last 30'] } };
const BASE_SUMMARY = { samples: 38, learned: 21, speaker: 21, threshold: 0.5, speaker_threshold: 0.59, own: [0.81, 0.93], others: 120, others_top: 0.43,
  tested_others: 0, state: 'learning', since: now - 7 * 86400, progress: PROGRESS };
const SIZES = { phone: { width: 412, height: 915 }, desktop: { width: 1440, height: 900 } };

async function open(size, notes) {
  const mob = size === 'phone';
  const ctx = await browser.newContext({ viewport: SIZES[size], isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = [], posts = [];
  const st = { notes: notes === undefined ? undefined : notes && JSON.parse(JSON.stringify(notes)) };
  const summary = () => (notes === null ? null : { ...BASE_SUMMARY, ...(st.notes ? { notes: st.notes } : {}) });
  page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/voiceprint', (r) => r.fulfill({ json: { on: true, enrolled: notes !== null, summary: summary(), seconds: 25, need: 6, admin: false, rules: RULES,
    prompt: 'Read this aloud.' } }));
  await page.route('**/api/v2/voiceprint/notes', (r) => {
    const body = r.request().postDataJSON();
    posts.push(body);
    if (body.forget) st.notes = { ...st.notes, state: 'learning', progress: { ...st.notes.progress, notes: 0, samples: 0, days: 0, window: 0, hits: 0, held: 0, missing: ['30 more voice notes'] } };
    if (typeof body.on === 'boolean') st.notes = { ...st.notes, on: body.on };
    return r.fulfill({ json: { ok: true, summary: summary() } });
  });
  await page.route('**/api/v2/voiceprint/people', (r) => r.fulfill({ json: { admin: false, people: [{ username: 'me', display_name: 'Me', state: 'learning', you: true }] } }));
  await page.route('**/api/v2/voiceprint/heard', (r) => r.fulfill({ json: { heard: [] } }));
  await page.route('**/api/v2/voice-learn', (r) => r.fulfill({ json: { on: false, available: true, admin: false, clips: [],
    doing: { week: '2026-W49', turns: 4, misheard: 0, rate: 0, wake_misses: 0, kept: 0 }, proposals: [], rules: { days: 90 } } }));
  await page.route('**/api/v2/voice-learn/wake', (r) => r.fulfill({ json: { admin: false, phrases: [] } }));
  await page.goto(`${BASE}/#/settings/voice`);
  await page.waitForFunction(() => document.querySelector('.vp-status .vp-state'), null, { timeout: 15000 }).catch(() => {});
  await page.waitForTimeout(1000);
  const moreBtn = page.locator('.vp-more button.st-btn');          // Forget my voice notes is under More
  if (await moreBtn.count() && await moreBtn.isVisible()) { await moreBtn.click(); await page.waitForTimeout(200); }
  return { ctx, page, errs, posts };
}
const box = (page) => page.locator('section[aria-label="In your voice notes"]');
const fits = (page) => page.$$eval('.settings-body *', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth + 1));

for (const size of ['phone', 'desktop']) {
  // Learning from the notes.
  const { ctx, page, errs, posts } = await open(size, NOTES);
  ok(await box(page).isVisible(), `${size}: "In your voice notes" is on the page`);
  const count = await page.locator('.vp-notes-count').textContent();
  ok(/From your voice notes/.test(count) && !/12 voice notes on 2 days/.test(count) && /Voice notes\s*12 of/.test(await page.locator('.vp-notes-count .vp-facts').innerText()) && /11 of the last 12/.test(count), `${size}: the counts once, as the list beside what they need (${count.slice(0, 110)})`);
  const facts = await page.locator('.vp-notes-count .vp-facts li').allTextContents();
  ok(facts.length === 3 && /Voice notes\s+12 of 30/.test(facts[0]) && /Different days\s+2 of 3/.test(facts[1]) && /11 of the last 12 \(92%\).*needs 95% of the last 30/.test(facts[2]),
    `${size}: its own facts beside what it needs (${facts.join(' | ')})`);
  const sw = page.locator('#vp-notes-switch');
  ok(await sw.isChecked() && (await sw.getAttribute('aria-label')) === 'Learn from my voice notes', `${size}: the switch is on and named`);
  ok(/never the note/.test(await page.locator('.vp-notes-switch').textContent()), `${size}: says only numbers are kept, never the note`);
  // What counts towards what is one tap away, and the speaker's own count is untouched by the notes.
  await page.locator('.vp-notes-count .st-info').click().catch(() => {}); await page.waitForTimeout(500);
  const whole = await page.evaluate(() => document.body.innerText);
  ok(/do not count towards the house speaker switching on/.test(whole) && /1 voice note did not sound like you and was held back/.test(whole), `${size}: says they do not count for the speaker, and what was held back`);
  await page.locator('.vp-notes-count .st-info').click().catch(() => {}); await page.waitForTimeout(300);     // folded away again
  const back = page.getByRole('tab', { name: 'Learning', exact: true });
  if (await back.count() && (await back.getAttribute('aria-selected')) !== 'true') { await back.click(); await page.waitForTimeout(300); }
  ok(/Recordings\s*11 of/.test(await page.locator('.vp-status .vp-facts').innerText()), `${size}: the card still counts the speaker's own 11`);
  ok(await fits(page), `${size}: nothing wider than the screen`);
  // (A whole-page picture makes a desktop window taller for a moment, and the page then shows its first tab again.)
  await page.screenshot({ path: `${OUT}/voice-notes-print-${size}.png`, fullPage: size === 'phone' });
  if (await back.count() && (await back.getAttribute('aria-selected')) !== 'true') { await back.click(); await page.waitForTimeout(300); }
  // Off: asked of the server, what it learned is kept.
  await page.locator('.vp-notes-switch .switch').click(); await page.waitForTimeout(600);
  ok(posts.length === 1 && posts[0].on === false && !(await page.locator('#vp-notes-switch').isChecked()), `${size}: switching off asks the server (${JSON.stringify(posts)})`);
  ok(/no longer learned from/.test(await box(page).textContent()) && /12 voice notes/.test(await page.locator('.vp-notes-count').textContent())
    && await page.locator('.vp-notes-count .vp-facts').count() === 0, `${size}: says so, keeps the count, no targets while off`);
  // Forget: asked first.
  await page.locator('.vp-notes-forget button').click(); await page.waitForTimeout(400);
  ok(/Forget your voice notes\?/.test(await page.locator('.ask-panel').textContent()), `${size}: forgetting asks first`);
  await page.locator('.ask-panel .ask-yes, .ask-panel button.danger').first().click(); await page.waitForTimeout(700);
  ok(posts.length === 2 && posts[1].forget === true && await page.locator('.vp-notes-forget').count() === 0, `${size}: forgot, and nothing left to forget (${JSON.stringify(posts[1])})`);
  ok(errs.length === 0, `${size}: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// Recognised in voice notes, while the speaker is still learning.
{
  const { ctx, page, errs } = await open('phone', { ...NOTES, state: 'active', since: now - 86400,
    progress: { ...NOTES.progress, notes: 41, days: 6, window: 30, hits: 30, rate: 1, held: 0, ready: true, missing: [] } });
  const count = await page.locator('.vp-notes-count').textContent();
  ok(/Recognised in your voice notes/.test(count) && /41 voice notes on 6 days/.test(count) && await page.locator('.vp-notes-count .vp-facts').count() === 0,
    `recognised: the row says so, with no targets left (${count.slice(0, 100)})`);
  ok(/Learning your voice/.test(await page.locator('.vp-status').textContent()), 'recognised in notes: the card still says the speaker is learning');
  await page.screenshot({ path: `${OUT}/voice-notes-print-recognised-phone.png`, fullPage: true });
  ok(errs.length === 0, `recognised: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// A summary without notes (an older server), and no print at all: no group.
for (const [name, notes] of [['an older summary', undefined], ['no voice print', null]]) {
  const { ctx, page, errs } = await open('phone', notes);
  ok(await box(page).isHidden(), `${name}: no "In your voice notes"`);
  ok(errs.length === 0, `${name}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
