// Routines (7 Dec): one page for every routine the viewer may see, across agents (gateway/ui/routines-home.js; the
// list from GET /api/v2/routines, serve.py routines_home). At a phone (412, and 320 for no sideways scroll) and a
// desktop (1440): one list with a filter by agent, the old agent page coming here filtered, each card saying what it
// does, who does it and its last run, the switch on the right and the card opening it, one New button asking "at a time
// or when you say", a timed one's times in a sheet, an admin's view of someone else's agent naming nothing they chose,
// a non-admin's list without it, and the empty state with templates. Screenshots: $OUT/routines-*.png. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SEED = await (await fetch(`${BASE}/api/v2/routines`)).json();
const clone = (x) => JSON.parse(JSON.stringify(x));

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop', width = phone ? 412 : 1440;
  const page = await browser.newPage(phone ? { viewport: { width, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const reqs = []; page.on('request', (r) => { if (r.method() !== 'GET' && r.url().includes('/api/')) reqs.push(`${r.method()} ${new URL(r.url()).pathname} ${r.postData() || ''}`); });
  const whoseIs = async (v) => { await page.selectOption('.rc-whose', v); await page.waitForTimeout(300); };
  const showAll = async () => { for (let i = 0; i < 4 && await page.locator('.rc-showall').count(); i++) { await page.locator('.rc-showall').first().click(); await page.waitForTimeout(150); } };
  const card = (name) => page.locator('.rc-card', { has: page.locator('.rc-name', { hasText: name }) }).first();

  // The old address of one agent's Routines comes to the one page, filtered to that agent.
  await page.goto(`${BASE}/#/agents/gary`); await page.waitForSelector('.rc-card', { timeout: 10000 }); await page.waitForTimeout(300);
  ok(/#\/agents\?agent=gary$/.test(page.url()), `${n}: #/agents/gary goes to the page filtered to that agent (${page.url()})`);
  ok(await page.inputValue('.rc-whose') === 'gary', `${n}: its filter is on`);
  ok(await page.locator('.rc-card[data-agent]:not([data-agent="gary"])').count() === 0, `${n}: only that agent's routines`);
  ok(await page.locator('.agent-bar').count() === 0 || !(await page.locator('.agent-bar').first().isVisible()), `${n}: no agent bar: it is one page, not an agent's`);
  if (phone) {
    // 7 Dec review: cron lines past one plain time on plain days show as written, never "undefineds".
    const said = await page.evaluate(async () => {
      const { schedule } = await import('/ui/routines-home.js');
      return ['0 9 * * 1,3,5', '0 9 * * 1-3', '0 9 * * mon', '0 */2 * * *', '0 9,18 * * *', '0 9 * * 1', '30 7 * * 1-5'].map(schedule);
    });
    ok(JSON.stringify(said) === JSON.stringify(['Mon, Wed, Fri 09:00', '0 9 * * 1-3', '0 9 * * mon', '0 */2 * * *', '0 9,18 * * *', 'Mondays 09:00', 'Weekdays 07:30']),
      `${n}: odd cron lines read right (${said})`);
  }

  // All: one list across agents, grouped by how they start; the agent-managed ones in it, not in a fold.
  await whoseIs(''); await showAll();
  ok(/#\/agents$/.test(page.url()) && await page.locator('.rc-card[data-agent="bela"]').count() === 0, `${n}: Mine and household drops the filter from the address, and the admin's other rows`);
  await whoseIs('__all'); await showAll();
  ok(/#\/agents\?agent=all$/.test(page.url()), `${n}: Everyone is in the address`);
  const heads = await page.$$eval('.rc-group .st-h', (els) => els.map((e) => e.textContent));
  // 13 Dec: Ready-made is its own tab (checks/routines_built_in.mjs); the Routines tab has the two groups.
  ok(JSON.stringify(heads) === JSON.stringify(['When I say', 'At a time']), `${n}: grouped by how they start (${heads})`);
  ok(JSON.stringify(await page.$$eval('.rc-tab', (els) => els.map((e) => e.textContent))) === JSON.stringify(['Routines', 'Ready-made', 'History']), `${n}: tabs Routines, Ready-made, History`);
  const agentsShown = await page.$$eval('.rc-card[data-agent]', (els) => [...new Set(els.map((e) => e.dataset.agent))].sort());
  ok(JSON.stringify(agentsShown) === JSON.stringify(['bela', 'gary', 'household']), `${n}: every agent's in one list (${agentsShown})`);
  ok(await page.locator('.rc-group .st-info, .rc-group .st-more').count() === 0 && await page.locator('.rc-page > p:not(.rc-note):not(.rc-none)').count() === 0, `${n}: no explanations on the page`);
  // 7 Dec: Logos's upkeep jobs fold away at the end of At a time, "Upkeep (N)", opened by a tap and kept open.
  const keepFold = page.locator('.rc-time .rc-subfold');
  const keepN = await page.locator('.rc-time .rc-keep').count();
  ok(keepN > 0 && await keepFold.getAttribute('aria-expanded') === 'false' && (await keepFold.locator('.rc-sub-word').textContent()) === 'Logos’s own jobs' && (await keepFold.locator('.rc-count').textContent()) === String(keepN)
    && !(await card('Save brain history').isVisible()), `${n}: the upkeep jobs are folded at the end of At a time, with their count (${await keepFold.innerText()})`);
  const lastKids = await page.locator('.rc-time .rc-cards').evaluate((g) => [...g.children].slice(-2).map((e) => e.className));
  ok(/rc-subfold/.test(lastKids[0]) && /rc-keep-body/.test(lastKids[1]), `${n}: Upkeep is the last thing in At a time (${lastKids})`);
  await tap(keepFold); await page.waitForTimeout(200);
  ok(await card('Save brain history').isVisible() && await keepFold.getAttribute('aria-expanded') === 'true', `${n}: tapped, Upkeep opens`);
  ok(/Gary's agent/.test(await card('Save brain history').locator('.rc-who').textContent()) && !/Upkeep/.test(await card('Save brain history').textContent()),
    `${n}: an upkeep job says whose it is, plainly`);
  await page.reload(); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-time .rc-subfold').getAttribute('aria-expanded') === 'true', `${n}: Upkeep stays open when the page opens again`);
  await tap(page.locator('.rc-time .rc-subfold')); await page.waitForTimeout(200);
  ok(!(await card('Save brain history').isVisible()), `${n}: and folds again with a tap`);
  // No pills (7 Dec): whose and the last run are plain words; the count too.
  const pills = await page.$$eval('.rc-who, .rc-last, .rc-count', (els) => els.filter((e) => {
    const c = getComputedStyle(e); return c.backgroundColor !== 'rgba(0, 0, 0, 0)' && c.backgroundColor !== 'transparent' || parseFloat(c.borderRadius) > 4;
  }).map((e) => e.className));
  ok(pills.length === 0, `${n}: no pills: whose, the last run and the counts are plain text (${pills.slice(0, 3)})`);
  ok(await page.locator('.rc-same, .rc-same-n').count() === 0, `${n}: no boxes of "N agents"`);
  // The household's quick commands are rows of When you say (7 Dec), whose "Household", with how often used and
  // "learned" when the agent taught it; the page never says "quick command".
  await showAll();
  const desk = page.locator('.rc-say .rc-quick', { hasText: 'The disk lights on' });
  ok(await desk.count() === 1 && (await desk.locator('.rc-tag').textContent()) === 'Household' && /Used 4×/.test(await desk.textContent()) && !/learned/.test(await desk.textContent()),
    `${n}: a household phrase is a When I say row, tagged Household, used 4× (${(await desk.innerText()).replace(/\n/g, ' / ')})`);
  ok(/“the disk lights on” \+4/.test(await desk.locator('.rc-bit-trig').textContent()) && /Office lights on, 80%/.test(await desk.locator('.rc-bit:not(.rc-bit-trig)').textContent()),
    `${n}: its phrase and what it does`);
  ok(/learned/i.test(await page.locator('.rc-say .rc-quick', { hasText: 'We are out of milk' }).textContent()), `${n}: one the agent taught says learned`);
  // 7 Dec: a wording learnt when a request was said again says so; its page has it with Remove.
  const retry = page.locator('.rc-say .rc-quick', { hasText: 'Turn of the kitchen' });
  ok(await retry.count() === 1 && /earned from a retry/.test(await retry.textContent()), `${n}: one learnt from a retry says so`);
  await tap(retry.locator('a.rc-open').first()); await page.waitForSelector('.qc-phrase', { timeout: 10000 }); await page.waitForTimeout(300);
  const said = page.locator('.qc-phrase[data-key="turn of kitchen"]');
  ok(await said.count() === 1 && /Learnt from a retry/.test(await said.textContent()) && await said.locator('button', { hasText: 'Remove' }).count() === 1,
    `${n}: its page shows the wording, learnt from a retry, with Remove`);
  await page.screenshot({ path: `${OUT}/routines-retry-learned-${n}.png` });
  ok(/Household phrase/.test(await page.locator('body').innerText()) && !/quick command/i.test(await page.locator('body').innerText()), `${n}: its page is called Household phrase`);
  await page.goBack(); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);
  const banned = /quick command|spoken routine|upkeep|logos answers|made by gary\b/i;
  ok(!banned.test(await page.locator('.rc-page').innerText()), `${n}: the page never says “quick command”, “Upkeep”, “Logos answers”`);
  await tap(page.locator('.rc-tab[data-tab=ready-made]')); await page.waitForTimeout(300);
  ok(await page.locator('.rc-built .rc-card.rc-bi').count() === 7 && await page.locator('.rc-say').count() === 0 && /tab=ready-made/.test(page.url()), `${n}: Ready-made is its own tab`);
  ok(!banned.test(await page.locator('.rc-page').innerText()) && !/\bLogos (does|answers|understands)\b/.test(await page.locator('.rc-page').innerText()), `${n}: no banned words there either; Logos is never named as the one answering`);
  await tap(page.locator('.rc-tab[data-tab=routines]')); await page.waitForTimeout(300); await showAll();

  // The same routine of more than one agent: separate rows, together (7 Dec); under All the rows after the first leave
  // the name out of view (kept for screen readers and the search), and what only one agent has is not marked.
  const order = await page.$$eval('.rc-time .rc-card', (els) => els.map((e) => `${e.querySelector('.rc-name').textContent}|${e.dataset.agent}`));
  const at = (x) => order.indexOf(x);
  ok(at('Morning briefing|bela') === at('Morning briefing|gary') + 1 && at('Weekly digest|household') === at('Weekly digest|gary') + 1,
    `${n}: Morning briefing and Weekly digest of different agents are next to each other (${order.slice(0, 6).join(', ')})`);
  const again = await page.$$eval('.rc-card.rc-again', (els) => els.map((e) => ({ name: e.querySelector('.rc-name').textContent, agent: e.dataset.agent,
    seen: getComputedStyle(e.querySelector('.rc-name')).color !== 'rgba(0, 0, 0, 0)', prev: e.previousElementSibling && e.previousElementSibling.querySelector('.rc-name').textContent })));
  ok(again.some((g) => g.name === 'Morning briefing' && g.agent === 'bela') && again.some((g) => g.name === 'Weekly digest' && g.agent === 'household')
    && again.every((g) => g.prev && g.prev.toLowerCase() === g.name.toLowerCase()), `${n}: the second of a name follows the first (${again.map((g) => `${g.name}|${g.agent}`)})`);
  if (!phone) ok(again.every((g) => !g.seen), `${n}: on a computer its name cell is empty to the eye`);
  else ok(again.every((g) => g.seen), `${n}: on a phone each card keeps its name`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `${n}: no sideways scroll with the rows`);
  if (!phone) {
    // One row per routine, in columns that line up within a section; no boxed cards.
    const cols = await page.$$eval('.rc-group', (gs) => gs.map((g) => {
      const xs = (sel) => [...new Set([...g.querySelectorAll(`.rc-cards > .rc-card ${sel}`)].filter((e) => e.getBoundingClientRect().width).map((e) => Math.round(e.getBoundingClientRect().left)))];
      const rows = [...g.querySelectorAll('.rc-cards > .rc-card')];
      return { cls: g.className, name: xs('.rc-name'), chain: xs('.rc-chain'), end: xs('.rc-end'),
        short: rows.every((r) => r.getBoundingClientRect().height < 130), boxed: rows.some((r) => getComputedStyle(r).borderLeftWidth !== '0px') };
    }));
    ok(cols.every((c) => c.name.length === 1 && c.chain.length === 1 && c.end.length === 1),
      `${n}: the name, the sentence and the state cells of a section share their x (${JSON.stringify(cols.map((c) => [c.name, c.chain, c.end]))})`);
    ok(cols.every((c) => c.short && !c.boxed), `${n}: rows, not boxed cards`);
    const tsw = await card('Tea time').locator('.rc-switch').boundingBox(), tnm = await card('Tea time').locator('.rc-name').boundingBox();
    ok(tsw && tnm && tsw.x < tnm.x && Math.abs((tsw.y + tsw.height / 2) - (tnm.y + tnm.height / 2)) < 12, `${n}: the switch is first in the row, level with the name (${JSON.stringify([tsw, tnm])})`);
  }
  await page.screenshot({ path: `${OUT}/routines-all-rows-${n}.png`, fullPage: true });
  await whoseIs('gary');
  ok(await page.locator('.rc-card.rc-again').count() === 0 && await page.locator('.rc-who').count() === 0, `${n}: one agent's list has no such rows, and no line of whose`);
  ok(await page.locator('.rc-say .rc-quick').count() > 0, `${n}: the household's phrases show for one of your own agents`);
  await page.goto(`${BASE}/#/agents?agent=bela`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-quick').count() === 0, `${n}: not for another person's agent`);
  await page.goto(`${BASE}/#/agents?agent=all`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300); await showAll();

  // Search (7 Dec): over every card's words; a group with nothing that matches goes, and both come back when cleared.
  const all = await page.locator('.rc-card').count();
  await page.locator('.rc-search').fill('brain'); await page.waitForTimeout(200);
  const hits = await page.$$eval('.rc-card', (els) => els.map((e) => e.textContent.toLowerCase()));
  ok(hits.length > 0 && hits.length < all && hits.every((t) => t.includes('brain')), `${n}: a search keeps only the routines with those words (${hits.length} of ${all})`);
  ok(await page.locator('.rc-search').evaluate((e) => e === document.activeElement), `${n}: the search keeps its focus while the list changes`);
  await page.locator('.rc-search').fill('zzqx'); await page.waitForTimeout(200);
  ok(await page.locator('.rc-card').count() === 0 && /No routine matches “zzqx”/.test(await page.locator('.rc-none').textContent()), `${n}: nothing matches: it says so`);
  await page.locator('.rc-search').fill(''); await page.waitForTimeout(200);
  ok(await page.locator('.rc-card').count() === all && await page.locator('.rc-group').count() === 2, `${n}: cleared, every routine is back`);

  // A routine someone asked the agent for is changed here (7 Dec): name, when, what it does; only what changed is sent.
  await fetch(`${BASE}/__job_edits`, { method: 'POST' });
  await tap(card('Daily question').locator('.rc-open')); await page.waitForSelector('.rj-sheet');
  ok(await page.inputValue('#rj-name') === 'Daily question' && await page.inputValue('#rj-repeat') === 'daily' && await page.inputValue('#rj-time') === '10:00'
    && /one question a day/.test(await page.inputValue('#rj-what')), `${n}: Daily question opens with its name, Every day 10:00 and what it does`);
  ok(await page.locator('.rj-sheet .fs-save').isDisabled() && await page.locator('.rj-date').isHidden(), `${n}: Save waits for a change; no day field for a daily one`);
  await page.selectOption('#rj-repeat', 'weekdays'); await page.fill('#rj-time', '09:00');
  if (phone) await page.screenshot({ path: `${OUT}/routines-edit-phone.png` });
  await tap(page.locator('.rj-sheet .fs-save')); await page.waitForTimeout(600);
  let edits = await (await fetch(`${BASE}/__job_edits`)).json();
  ok(edits.length === 1 && JSON.stringify(edits[0]) === JSON.stringify({ job: '5b621202444f', action: 'edit', schedule: '0 9 * * 1-5' }) && await page.locator('.rj-sheet').count() === 0,
    `${n}: Weekdays 09:00 saved as a time only, and the sheet closes (${JSON.stringify(edits)})`);
  ok(await card('Daily question').locator('.rc-saved').count() === 1, `${n}: the card says Saved`);
  await tap(card('Birthday restaurant booking').locator('.rc-open')); await page.waitForSelector('.rj-sheet');
  ok(await page.inputValue('#rj-repeat') === 'once' && await page.locator('.rj-date').isVisible() && await page.inputValue('#rj-date') === '2026-11-27',
    `${n}: a once-only one opens as Once, with its day`);
  ok(await page.inputValue('#rj-time') === '14:37', `${n}: its time as the agent's clock says it, any minute (not this browser's zone)`);
  await page.fill('#rj-what', `Book a table for six (${n}).`);
  await tap(page.locator('.rj-sheet .rj-run')); await page.waitForTimeout(300);
  ok(/runs it in the next minute/.test(await page.locator('.rj-sheet .fs-msg').textContent()), `${n}: Run now says when`);
  await tap(page.locator('.rj-sheet .fs-save')); await page.waitForTimeout(600);
  edits = await (await fetch(`${BASE}/__job_edits`)).json();
  ok(JSON.stringify(edits.slice(1)) === JSON.stringify([{ job: 'ea3114aa4471', action: 'run' }, { job: 'ea3114aa4471', action: 'edit', prompt: `Book a table for six (${n}).` }]), `${n}: Run now, then what it does saved alone (${JSON.stringify(edits.slice(1))})`);

  // Each group folds to its heading and count, and stays folded on this device.
  await showAll();
  const sayCount = await page.locator('.rc-say .rc-count').textContent();
  ok(sayCount === String(await page.locator('.rc-say .rc-card').count()), `${n}: When you say shows how many (${sayCount})`);
  await tap(page.locator('.rc-say .rc-fold')); await page.waitForTimeout(200);
  ok(await page.locator('.rc-say .rc-card:visible').count() === 0 && await page.locator('.rc-say .rc-fold').getAttribute('aria-expanded') === 'false', `${n}: tapped, When you say folds`);
  if (phone) await page.screenshot({ path: `${OUT}/routines-folded-phone.png` });
  await page.reload(); await page.waitForSelector('.rc-group'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-say .rc-fold').getAttribute('aria-expanded') === 'false', `${n}: still folded when the page opens again`);
  await page.locator('.rc-search').fill('a'); await page.waitForTimeout(200);
  ok(await page.locator('.rc-say .rc-fold').getAttribute('aria-expanded') !== 'false', `${n}: a search opens a folded group`);
  await page.locator('.rc-search').fill(''); await page.waitForTimeout(200);
  await tap(page.locator('.rc-say .rc-fold')); await page.waitForTimeout(200); await showAll();
  ok(await page.locator('.rc-say .rc-card:visible').count() > 0, `${n}: tapped again, it opens`);
  const txt = await page.locator('.rc-page').innerText();
  ok(!/\bStop\b/.test(txt) && !txt.includes('null') && !/\d(am|pm)\b/i.test(txt), `${n}: no bare Stop, no "null", no am/pm`);
  ok(!/\bnext\b/i.test(txt), `${n}: no "next …" on some and not others`);
  // Filter to the household agent.
  await whoseIs('household'); await showAll();
  ok(await page.locator('.rc-card[data-agent]:not([data-agent="household"])').count() === 0 && await card('Weekly digest').isVisible(), `${n}: the filter shows one agent's`);
  await whoseIs('__all'); await showAll();

  // A routine reads as a sentence: what starts it, then each step, the agent's step last; its state and Test at the end.
  const tea = card('Tea time');
  const chain = await tea.locator('.rc-chain').innerText();
  ok(/it's tea time” \+1/.test(await tea.locator('.rc-bit-trig').textContent()) && /3 min tea timer/.test(chain) && /Say “Your teas are ready”/.test(chain)
    && chain.indexOf('tea time') < chain.indexOf('3 min') && chain.indexOf('3 min') < chain.indexOf('Say “Your')
    && await tea.locator('.rc-arrow').count() === 2 && await tea.locator('.rc-who').textContent() === "Gary's agent" && /Not run yet|Done today/.test(await tea.locator('.rc-last').textContent()),
  `${n}: a card reads trigger, steps, whose agent, and its state (${(await tea.innerText()).replace(/\n/g, ' / ')})`);
  const movieCard = card('Movie time');
  ok(await movieCard.locator('.rc-bit-ask').count() === 1 && /^Ask Gary's agent: what is on tonight$/.test((await movieCard.locator('.rc-bit-ask').textContent()).trim()), `${n}: the agent's step is its own chip, last`);
  ok(/same words as a household phrase: “film night”/i.test(await card('Eggs').locator('.rc-conflict').textContent()), `${n}: a phrase shared with a household phrase says so on the row`);
  const movie = await movieCard.innerText();
  ok(/Gary's agent/.test(movie) && /^1 of 2 failed$/.test((await movieCard.locator('.rc-last').textContent()).trim()) && /rc-last-partial/.test(await movieCard.locator('.rc-last').getAttribute('class')),
    `${n}: a failure behind a later good run shows as "1 of 2 failed" (${movie.replace(/\n/g, ' / ')})`);
  const alert = page.locator('.rc-alert', { hasText: 'Movie time' });
  ok(await alert.count() === 1 && /Kitchen light off failed/.test(await alert.textContent()) && /refused it or did not answer/.test(await alert.textContent()) && await alert.locator('a', { hasText: 'See run' }).count() === 1,
    `${n}: the alert row shows the failure the later run hides, with why and See run (${(await page.locator('.rc-alerts').innerText()).replace(/\n/g, ' / ')})`);
  ok(/Failed \S+( \S+)? \d\d:\d\d/.test(await card('Tidy the brain').innerText()), `${n}: a failed last run says so`);
  ok((await card('Morning briefing').innerText()).includes('Weekdays 07:00, weekends 09:00') && (await card('Daily question').innerText()).includes('Daily 10:00'),
    `${n}: times in 24-hour form, one way`);
  // Test: on every row of yours; Run now on a timed one.
  ok(await tea.locator('.rc-test').textContent() === 'Test' && await card('Daily question').locator('.rc-test').textContent() === 'Run now', `${n}: Test on a routine, Run now on a timed one`);
  await tap(tea.locator('.rc-test')); await page.waitForSelector('.rt-steps');
  await page.waitForFunction(() => /All done/.test((document.querySelector('.rt-note') || {}).textContent || ''), null, { timeout: 8000 }).catch(() => {});
  ok(reqs.some((r) => /^POST \/api\/v2\/agents\/gary\/routines\/spoken\/a[0-9a-f]+\/run/.test(r)) && await page.locator('.rt-step[data-outcome="done"]').count() === 2, `${n}: Test on the row runs it and ticks the steps`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(500);
  ok(/Done today/.test(await tea.locator('.rc-last').textContent()), `${n}: its state follows`);
  // The alert's See run opens the routine at that run.
  await tap(page.locator('.rc-alert', { hasText: 'Movie time' }).locator('a', { hasText: 'See run' })); await page.waitForSelector('.rb-run-picked', { timeout: 8000 });
  ok(/\?run=r[0-9a-f]+$/.test(page.url()) && /Kitchen light off: The house refused it/.test(await page.locator('.rb-run-picked').textContent()), `${n}: See run opens that routine at its failed run, with the step and why`);
  await page.goto(`${BASE}/#/agents?agent=all`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300); await showAll();
  // History: every run, newest first, only problems on request.
  await tap(page.locator('.rc-tab[data-tab=history]')); await page.waitForSelector('.rc-h-row');
  const hist = await page.$$eval('.rc-h-row', (els) => els.map((e) => e.textContent));
  ok(hist.length >= 4 && hist.some((t) => /Movie time/.test(t) && /1 step failed/.test(t)) && hist.some((t) => /Weekly digest/.test(t)), `${n}: History lists the runs of every routine (${hist.length})`);
  await tap(page.locator('.rc-only-problems')); await page.waitForTimeout(200);
  ok((await page.$$eval('.rc-h-row', (els) => els.every((e) => e.classList.contains('bad') && e.textContent.length))) && await page.locator('.rc-h-row').count() >= 2, `${n}: Only problems keeps the failures`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `${n}: no sideways scroll in History`);
  await tap(page.locator('.rc-tab[data-tab=routines]')); await page.waitForTimeout(300); await showAll();
  const sw = await tea.locator('.rc-switch').boundingBox(), nm = await tea.locator('.rc-name').boundingBox(), tb = await tea.boundingBox();
  if (phone) ok(sw && nm && sw.x > nm.x + 100 && sw.x + sw.width > tb.x + tb.width - 40, `${n}: the switch is on the right of the card`);
  else ok(sw && nm && sw.x < nm.x && sw.x < tb.x + 40, `${n}: the switch is the row's first column (${JSON.stringify([sw, nm, tb])})`);
  await tap(tea.locator('.rc-switch'));
  await page.waitForTimeout(400);
  ok(reqs.some((r) => r.startsWith('PUT /api/v2/agents/gary/routines/spoken/') && r.includes('"enabled":false')) && /#\/agents(\?agent=all)?$/.test(page.url()), `${n}: the switch switches it and does not open it`);
  await tap(card('Daily question').locator('.rc-switch')); await page.waitForTimeout(400);
  ok(reqs.some((r) => r.includes('/jobs/5b621202444f/pause')), `${n}: the switch pauses one asked of the agent`);
  // An admin's view of someone else's agent: no switch, nothing they chose.
  const theirs = page.locator('.rc-card[data-agent="bela"]');
  ok(await theirs.locator('.rc-switch').count() === 0 && await page.locator('.rc-card[data-agent="bela"].rc-unnamed').count() === 2
    && (await theirs.allInnerTexts()).join(' ').includes('A routine someone asked for'), `${n}: another person's agent, as an admin sees it: read only, unnamed`);
  await page.screenshot({ path: `${OUT}/routines-list-${n}.png`, fullPage: true });

  // A timed card opens its times in a sheet: Save puts them.
  await tap(card('Morning briefing').locator('.rc-open')); await page.waitForSelector('.form-sheet input[type=time]');
  const tf = page.locator('.form-sheet input[type=time]').first();
  await tf.fill('06:30'); await tf.dispatchEvent('input');
  await tap(page.locator('.form-sheet .fs-save')); await page.waitForTimeout(500);
  ok(reqs.some((r) => r.startsWith('PUT /api/v2/agents/gary/routines ') && r.includes('"weekdays":"06:30"')) && (await card('Morning briefing').innerText()).includes('Weekdays 06:30'),
    `${n}: a built-in one's times are changed in its sheet, and the card follows`);
  ok(await page.locator('.form-sheet').count() === 0 && await card('Morning briefing').locator('.rc-saved').count() === 1, `${n}: the sheet closes and the card says Saved`);
  // One asked of the agent: changed in its sheet (above), and Delete.
  await tap(card('Birthday').locator('.rc-open')); await page.waitForSelector('.rc-delete');
  ok(await page.locator('.rj-sheet #rj-what').count() === 1, `${n}: one asked of the agent opens to be changed`);
  await tap(page.locator('.rc-delete')); await tap(page.locator('.ask-panel:not(.form-sheet) button[type=submit]').last()); await page.waitForTimeout(500);
  ok(reqs.some((r) => r.includes('/jobs/ea3114aa4471/remove')) && await card('Birthday').count() === 0, `${n}: Delete asks, then deletes`);

  // A spoken card opens its builder.
  await tap(card('Movie time').locator('.rc-open')); await page.waitForSelector('.rb-chain', { timeout: 8000 });
  ok(/#\/agents\/gary\/routines\/a[0-9a-f]{10}$/.test(page.url()), `${n}: tapping a spoken card opens it`);
  await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card');

  // One New routine; on a phone in reach without scrolling. It asks which kind, then opens the builder.
  ok(await page.locator('.rc-new').count() === 1 && await page.locator('.ro-col-add, .routine-new, .ro-new').count() === 0, `${n}: one New routine button`);
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await page.waitForTimeout(200);
  const nb = await page.locator('.rc-new').boundingBox();
  if (phone) ok(nb && nb.y > 0 && nb.y + nb.height < 915 && nb.x + nb.width <= width, `${n}: New is in view after scrolling (y=${nb && Math.round(nb.y)})`);
  else ok(nb && nb.y < 80, `${n}: New is at the head of the page`);
  await tap(page.locator('.rc-new')); await page.waitForSelector('.rc-kinds');
  const kindsOffered = (await page.$$eval('.rc-kind strong', (els) => els.map((e) => e.textContent))).join('|');
  ok(kindsOffered === 'When I say|At a time', `${n}: it asks "when I say, or at a time?" (${kindsOffered})`);
  ok(!/quick command/i.test(await page.locator('.rc-kinds').innerText()) && await page.locator('.rc-kinds .when').count() === 0, `${n}: two choices, without saying “quick command” or explaining them`);
  await tap(page.locator('.rc-kind-say')); await page.waitForSelector('.rb-chain', { timeout: 8000 });
  ok(/#\/agents\/gary\/routines\/new$/.test(page.url()), `${n}: "when you say" opens the builder for your own agent`);
  await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card');
  await tap(page.locator('.rc-new')); await tap(page.locator('.rc-kind-time')); await page.waitForSelector('#nr-text');
  ok(await page.locator('#nr-agent option').count() === 2 && await page.locator('.nr-sheet textarea').evaluate((e) => getComputedStyle(e).borderTopWidth !== '0px'), `${n}: "at a time" asks the agent, and which of yours, in a styled sheet`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  await page.goto(`${BASE}/#/agents/gary/routines/new`); await page.waitForSelector('.rb-starts-time'); await tap(page.locator('.rb-starts-time')); await page.waitForSelector('#nr-text', { timeout: 8000 });
  ok(/#\/agents$/.test(page.url()), `${n}: the builder's At a time opens that sheet on the list`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);

  // Someone who is not an admin: their own agent and the household's only (the server decides; this is its answer).
  const member = clone(SEED); member.agents = member.agents.filter((a) => a.name !== 'bela');
  await page.route('**/api/v2/routines', (r) => r.fulfill({ json: member }));
  await page.goto('about:blank'); await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-card[data-agent="bela"]').count() === 0 && await page.locator('.rc-whose option').count() === 3, `${n}: a member sees no one else's agent, nor an Everyone choice`);
  // Nothing spoken yet and no household commands: a short line, and no templates pushed (7 Dec).
  const empty = clone(member); for (const a of empty.agents) a.spoken = [];
  await page.unroute('**/api/v2/routines'); await page.route('**/api/v2/routines', (r) => r.fulfill({ json: empty }));
  await page.route('**/api/v2/understood', async (r) => { const d = await (await r.fetch()).json(); await r.fulfill({ json: { ...d, commands: [] } }); });
  await page.goto('about:blank'); await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-empty'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-say .rc-empty').innerText() === 'Nothing yet.' && await page.locator('.rc-template, .rb-chips').count() === 0, `${n}: empty: “Nothing yet.” and nothing more`);
  await page.screenshot({ path: `${OUT}/routines-empty-${n}.png`, fullPage: true });
  await page.unroute('**/api/v2/understood');

  // The household agent's, to someone who is not its household admin (7 Dec): seen, with no switch, read only.
  const ro = clone(SEED); for (const a of ro.agents) if (a.name === 'household') a.editable = false;
  await page.unroute('**/api/v2/routines'); await page.route('**/api/v2/routines', (r) => r.fulfill({ json: ro }));
  await page.goto('about:blank'); await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);
  const hcard = page.locator('.rc-card[data-agent="household"]').first();
  ok(await page.locator('.rc-card[data-agent="household"] .rc-switch').count() === 0 && await page.locator('.rc-card[data-agent="gary"] .rc-switch').count() > 0, `${n}: the household agent's have no switch; his own do`);
  await tap(hcard.locator('.rc-open')); await page.waitForSelector('.pick-panel');
  ok(/Only a household admin can change Household agent’s routines/.test(await page.locator('.pick-panel').innerText()) && await page.locator('.pick-panel input, .pick-panel .fs-save').count() === 0, `${n}: opened, it says who may change it, with nothing to change`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  await page.unroute('**/api/v2/routines');
  ok(errs.length === 0, `${n}: no page errors ${errs.join(' | ')}`);
  await page.close();
}

// Stop and Start left the top of Routines (7 Dec) for the agent's Settings, saying what they do, Stop asking first.
{
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const posts = []; page.on('request', (r) => { if (r.method() === 'POST') posts.push(new URL(r.url()).pathname); });
  await page.route('**/api/v2/agents', async (r) => { const d = await (await r.fetch()).json(); for (const a of d.agents) a.can_power = true; await r.fulfill({ json: d }); });
  await page.route('**/api/v2/agents/gary/stop', (r) => r.fulfill({ json: { state: 'done', message: "Gary's agent is stopped." } }));
  await page.goto(`${BASE}/#/agents/gary/settings`); await page.waitForSelector('.agent-power', { timeout: 10000 });
  const row = await page.locator('.agent-power').innerText();
  ok(/Stop Gary's agent/.test(row) && /does neither until started; nothing is deleted/.test(row), `Stop is in the agent's settings, saying what it does (${row.replace(/\n/g, ' / ')})`);
  await page.locator('.agent-power button').tap(); await page.waitForSelector('.ask-panel');
  ok(posts.every((p) => !p.endsWith('/stop')), 'Stop asks before stopping');
  await page.locator('.ask-panel button[type=submit]').tap(); await page.waitForTimeout(800);
  ok(posts.some((p) => p.endsWith('/agents/gary/stop')), 'then stops it');
  await page.close();
}

// The narrowest phone: nothing wider than the screen.
const small = await browser.newPage({ viewport: { width: 320, height: 700 }, isMobile: true, hasTouch: true });
await small.goto(`${BASE}/#/agents`); await small.waitForSelector('.rc-card', { timeout: 10000 }); await small.waitForTimeout(300);
ok(await small.evaluate(() => document.documentElement.scrollWidth <= 320), 'phone 320: no sideways scroll on the list');
await small.goto(`${BASE}/#/agents/gary/routines/new?t=leaving`); await small.waitForSelector('.rb-step', { timeout: 10000 }); await small.waitForTimeout(300);
ok(await small.evaluate(() => document.documentElement.scrollWidth <= 320), 'phone 320: no sideways scroll in the builder');
await small.screenshot({ path: `${OUT}/routines-320.png`, fullPage: true });
for (const [w, hgt] of [[390, 844], [1100, 800]]) {
  const pg = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: w < 600, hasTouch: w < 600 });
  for (const hash of ['#/agents?agent=all', '#/agents?tab=history', '#/agents?tab=ready-made', '#/agents/gary/routines/new?t=goodnight']) {
    await pg.goto('about:blank'); await pg.goto(`${BASE}/${hash}`); await pg.waitForSelector('.rc-card, .rb-step, .rc-h-row', { timeout: 10000 }); await pg.waitForTimeout(400);
    ok(await pg.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `${w}px: no sideways scroll on ${hash}`);
  }
  await pg.close();
}
await browser.close();
