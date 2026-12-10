// "Posts in" on a scheduled job (10 Dec; gateway/ui/routines-home.js postsIn): where it speaks, chosen on the Routines
// page and not asked of the agent. With stand-ins (serve.py JOB_PLACES: GET …/job-places, POST …/jobs/<id>/place), at a
// phone (412) and a desktop (1440): the row shows the place; a conversation that exists is chosen; a new one is made
// with a title; back to the main chat; a built-in routine and an upkeep job that speaks have the row, one that says
// nothing and the household agent's (a group chat) do not; a failure is said and changes nothing; no "nowhere".
// Screenshots: $OUT/posts-in-*.png. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const DAILY = '5b621202444f', BRIEFING = 'aaaaaaaaaaaa';

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop', width = phone ? 412 : 1440;
  const page = await browser.newPage(phone ? { viewport: { width, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const card = (name) => page.locator('.rc-card', { has: page.locator('.rc-name', { hasText: name }) }).first();
  const sent = async () => (await (await fetch(`${BASE}/__job_edits`)).json()).filter((e) => e.action === 'place');
  const places = async () => (await (await fetch(`${BASE}/api/v2/agents/gary/job-places`)).json());
  const value = (scope) => page.locator(`${scope} .rp-row .st-pick-value`).textContent();
  const options = () => page.$$eval('.rp-places .st-option', (els) => els.map((e) => e.textContent.replace(/[✓›]/g, '').trim()));
  const ticked = () => page.$$eval('.rp-places input:checked', (els) => els.map((e) => e.closest('.st-option').textContent.replace('✓', '').trim()));
  const closeTop = async () => { await page.keyboard.press('Escape'); await page.waitForTimeout(350); };
  await fetch(`${BASE}/__job_edits`, { method: 'POST' });
  await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card', { timeout: 10000 }); await page.waitForTimeout(300);

  // A routine someone asked for: the row is in its sheet, with the conversation it speaks in by its title.
  await tap(card('Daily question').locator('.rc-open')); await page.waitForSelector('.rj-sheet');
  const row = page.locator('.rj-sheet .rp-row');
  ok(await row.count() === 1 && (await row.locator('.st-title').textContent()) === 'Posts in' && await value('.rj-sheet') === 'Unit 4 revision',
    `${n}: the job's sheet has Posts in, with its conversation's title (${await value('.rj-sheet')})`);
  ok(await row.locator('p, .st-short, .st-info').count() === 0, `${n}: a label and a value, no explanation`);
  ok(await row.evaluate((el) => el.scrollWidth <= el.clientWidth + 1) && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${n}: nothing sideways`);
  await page.screenshot({ path: `${OUT}/posts-in-row-${n}.png` });

  // It opens a sheet: Main chat, each conversation of the chat by title, New conversation. Nothing that silences it.
  await tap(row.locator('.rp-open')); await page.waitForSelector('.rp-places');
  ok(JSON.stringify(await options()) === JSON.stringify(['Main chat', 'The trip in May', 'Unit 4 revision', 'New conversation']), `${n}: the choices (${await options()})`);
  ok(JSON.stringify(await ticked()) === JSON.stringify(['Unit 4 revision']), `${n}: where it speaks now is ticked`);
  ok(!/nowhere|silent|none|off|local/i.test((await options()).join(' ')), `${n}: no way to silence it`);
  await page.waitForTimeout(450);
  await page.screenshot({ path: `${OUT}/posts-in-choices-${n}.png` });

  // A conversation that exists.
  await tap(page.locator('.rp-places .st-option', { hasText: 'The trip in May' })); await page.waitForTimeout(500);
  let asked = await sent();
  ok(asked.length === 1 && JSON.stringify(asked[0]) === JSON.stringify({ job: DAILY, action: 'place', where: 'conversation', thread: '$trip' }),
    `${n}: choosing one sends its id, at once (${JSON.stringify(asked)})`);
  ok(await page.locator('.rp-places').count() === 0 && await page.locator('.rj-sheet').count() === 1 && await value('.rj-sheet') === 'The trip in May',
    `${n}: the choices close, the job's sheet stays and its row says the new place`);
  ok(await page.locator('.rj-sheet .fs-save').isDisabled(), `${n}: nothing left to Save: it was changed at once`);

  // A new one, with a title.
  await tap(row.locator('.rp-open')); await page.waitForSelector('.rp-places');
  await tap(page.locator('.rp-places .rp-new')); await page.waitForSelector('.rp-sheet');
  ok(await page.locator('.rp-sheet .fs-save').isDisabled() && (await page.locator('.rp-sheet .fs-save').textContent()) === 'Create'
    && await page.locator('#rp-title').getAttribute('maxlength') === '60', `${n}: New conversation asks for a title; Create waits for one`);
  await page.fill('#rp-title', 'Fails'); await tap(page.locator('.rp-sheet .fs-save')); await page.waitForTimeout(500);
  ok(/could not be made just now/.test(await page.locator('.rp-sheet .fs-msg').textContent()) && (await places()).jobs[DAILY].thread === '$trip',
    `${n}: one that could not be made says so, and the job stays where it was`);
  await page.fill('#rp-title', `Questions ${n}`);
  ok((await page.locator('.rp-sheet .fs-msg').textContent()) === '', `${n}: typing again clears what was said`);
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${OUT}/posts-in-new-${n}.png` });
  await tap(page.locator('.rp-sheet .fs-save')); await page.waitForTimeout(600);
  asked = await sent();
  ok(JSON.stringify(asked[asked.length - 1]) === JSON.stringify({ job: DAILY, action: 'place', where: 'new', title: `Questions ${n}` }), `${n}: the title is sent (${JSON.stringify(asked[asked.length - 1])})`);
  ok(await page.locator('.rp-sheet').count() === 0 && await page.locator('.rp-places').count() === 0 && await value('.rj-sheet') === `Questions ${n}`,
    `${n}: both sheets close and the row says the new conversation`);
  await tap(row.locator('.rp-open')); await page.waitForSelector('.rp-places');
  ok((await options())[1] === `Questions ${n}` && JSON.stringify(await ticked()) === JSON.stringify([`Questions ${n}`]), `${n}: it is among the choices from then on, ticked`);

  // Back to the main chat.
  await tap(page.locator('.rp-places .st-option', { hasText: 'Main chat' })); await page.waitForTimeout(500);
  asked = await sent();
  ok(JSON.stringify(asked[asked.length - 1]) === JSON.stringify({ job: DAILY, action: 'place', where: 'main' }) && await value('.rj-sheet') === 'Main chat'
    && (await places()).jobs[DAILY].place === 'main', `${n}: Main chat puts it back`);
  await closeTop();
  ok(await page.locator('.rj-sheet').count() === 0 && await page.locator('.fs-discard').count() === 0, `${n}: the job's sheet closes without asking: nothing was left unsaved`);
  // Opened again, it is read again from the agent.
  await tap(card('Daily question').locator('.rc-open')); await page.waitForSelector('.rj-sheet');
  ok(await value('.rj-sheet') === 'Main chat', `${n}: opened again, the row says Main chat`);
  await closeTop();

  // A built-in routine (one of Logos's own jobs) has it too.
  await tap(page.locator('.rc-card[data-key="time:gary:briefing"] .rc-open')); await page.waitForSelector('.rc-sheet');
  ok(await page.locator('.rc-sheet .rp-row').count() === 1 && await value('.rc-sheet') === 'Main chat', `${n}: the Morning briefing's sheet has Posts in: Main chat`);
  await tap(page.locator('.rc-sheet .rp-open')); await page.waitForSelector('.rp-places');
  await tap(page.locator('.rp-places .st-option', { hasText: 'The trip in May' })); await page.waitForTimeout(500);
  asked = await sent();
  ok(JSON.stringify(asked[asked.length - 1]) === JSON.stringify({ job: BRIEFING, action: 'place', where: 'conversation', thread: '$trip' }) && await value('.rc-sheet') === 'The trip in May',
    `${n}: the briefing's job is moved (${JSON.stringify(asked[asked.length - 1])})`);
  if (phone) await page.screenshot({ path: `${OUT}/posts-in-built-in-${n}.png` });
  await closeTop();

  // A job that says nothing has no row; nor has the household agent's (its chat is a group).
  const keepFold = page.locator('.rc-time .rc-subfold');
  if (await keepFold.getAttribute('aria-expanded') === 'false') { await tap(keepFold); await page.waitForTimeout(200); }
  await tap(card('Save brain history').locator('.rc-open')); await page.waitForSelector('.pick-panel');
  ok(await page.locator('.pick-panel .rp-row').count() === 0 && /nothing to change/.test(await page.locator('.pick-panel').textContent()), `${n}: an upkeep job that says nothing has no Posts in`);
  await closeTop();
  await tap(page.locator('.rc-card[data-key="time:household:digest"] .rc-open')); await page.waitForSelector('.rc-sheet');
  ok(await page.locator('.rc-sheet .rp-row').count() === 0 && await page.locator('.rc-sheet input[type=time]').count() === 1, `${n}: the household agent's digest has its time and no Posts in`);
  await closeTop();
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await page.close();
}
await browser.close();
