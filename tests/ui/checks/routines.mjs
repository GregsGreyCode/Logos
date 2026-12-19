// Routines (7 Dec): one page for every routine the viewer may see, across agents (gateway/ui/routines-home.js; the
// list from GET /api/v2/routines, serve.py routines_home). At a phone (412, and 320 for no sideways scroll) and a
// desktop (1440): one list with a filter by agent, the old agent page coming here filtered, each card saying what it
// does, who does it and its last run, the switch on the right and the card opening it, one New button going straight to the builder (14 Dec), a timed one's times in a sheet, an admin's view of someone else's agent naming nothing they chose,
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

  if (phone) {
    // 13 Dec (density): the default list scrolls under about 2,300 px (14 Dec: every row, no Show all; 1,800 before) on a phone, with the fake data (it was 2,619).
    await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(500);
    const tall = await page.evaluate(() => Math.max(document.documentElement.scrollHeight, ...[...document.querySelectorAll('*')].filter((e) => e.scrollHeight > e.clientHeight + 50 && /auto|scroll/.test(getComputedStyle(e).overflowY)).map((e) => e.scrollHeight)));
    ok(tall < 2300, `${n}: Routines scrolls ${tall} px on a phone (under 2,300; every row is shown since 14 Dec)`);
  }
  // All: one list across agents, grouped by how they start; the agent-managed ones in it, not in a fold.
  await whoseIs('');
  ok(/#\/agents$/.test(page.url()) && await page.locator('.rc-card[data-agent="bela"]').count() === 0, `${n}: Mine and household drops the filter from the address, and the admin's other rows`);
  await whoseIs('__all');
  ok(/#\/agents\?agent=all$/.test(page.url()), `${n}: Everyone is in the address`);
  const heads = await page.$$eval('.rc-group .st-h', (els) => els.map((e) => e.textContent));
  // 13 Dec: Ready-made is its own tab (checks/routines_built_in.mjs); the Routines tab has the two groups.
  ok(JSON.stringify(heads) === JSON.stringify(['When I say', 'At a time']), `${n}: grouped by how they start (${heads})`);
  ok(JSON.stringify(await page.$$eval('.rc-tab', (els) => els.map((e) => e.firstChild.textContent))) === JSON.stringify(['Routines', 'Ready-made', 'History']), `${n}: tabs Routines, Ready-made, History`);
  const agentsShown = await page.$$eval('.rc-card[data-agent]', (els) => [...new Set(els.map((e) => e.dataset.agent))].sort());
  ok(JSON.stringify(agentsShown) === JSON.stringify(['bela', 'gary', 'household']), `${n}: every agent's in one list (${agentsShown})`);
  ok(await page.locator('.rc-group .st-info, .rc-group .st-more').count() === 0 && await page.locator('.rc-page > p:not(.rc-note):not(.rc-none)').count() === 0, `${n}: no explanations on the page`);
  // 7 Dec: Logos's upkeep jobs fold away at the end of At a time. 14 Dec: its label says how many failed and it opens by itself then.
  const keepFold = page.locator('.rc-time .rc-subfold');
  const keepN = await page.locator('.rc-time .rc-keep').count();
  const keepBad = await page.locator('.rc-time .rc-keep:has(.rc-flag)').count();
  ok(keepN > 0 && keepBad > 0 && (await keepFold.locator('.rc-sub-word').textContent()) === 'Logos’s own jobs' && (await keepFold.locator('.rc-count').textContent()) === String(keepN)
    && (await keepFold.locator('.rc-keep-bad').textContent()) === `· ${keepBad} failed`, `${n}: the upkeep fold says its count and how many failed (${await keepFold.innerText()})`);
  ok(await keepFold.getAttribute('aria-expanded') === 'true' && await card('Save brain history').isVisible(), `${n}: it opens by itself when one failed`);
  const lastKids = await page.locator('.rc-time .rc-cards').evaluate((g) => [...g.children].slice(-2).map((e) => e.className));
  ok(/rc-subfold/.test(lastKids[0]) && /rc-keep-body/.test(lastKids[1]), `${n}: Upkeep is the last thing in At a time (${lastKids})`);
  ok(/Gary's agent/.test(await card('Save brain history').locator('.rc-who').textContent()) && !/Upkeep/.test(await card('Save brain history').textContent()),
    `${n}: an upkeep job says whose it is, plainly`);
  await tap(keepFold); await page.waitForTimeout(200);
  ok(!(await card('Save brain history').isVisible()) && await keepFold.getAttribute('aria-expanded') === 'false', `${n}: a tap folds it`);
  await page.reload(); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-time .rc-subfold').getAttribute('aria-expanded') === 'true', `${n}: and a failure opens it again when the page does`);
  // No pills (7 Dec): whose and the last run are plain words; the count too.
  const pills = await page.$$eval('.rc-who, .rc-last, .rc-count', (els) => els.filter((e) => {
    const c = getComputedStyle(e); return c.backgroundColor !== 'rgba(0, 0, 0, 0)' && c.backgroundColor !== 'transparent' || parseFloat(c.borderRadius) > 4;
  }).map((e) => e.className));
  ok(pills.length === 0, `${n}: no pills: whose, the last run and the counts are plain text (${pills.slice(0, 3)})`);
  ok(await page.locator('.rc-same, .rc-same-n').count() === 0, `${n}: no boxes of "N agents"`);
  // The household's quick commands are rows of When you say (7 Dec), whose "Household", with how often used and
  // "learned" when the agent taught it; the page never says "quick command".
 
  const desk = page.locator('.rc-say .rc-quick', { hasText: 'The disk lights on' });
  ok(await desk.count() === 1 && await desk.locator('.rc-tag').count() === 0 && await desk.evaluate((e) => !!e.closest('.rc-household-sec')) && !/Used|learned/.test(await desk.textContent()),
    `${n}: a household phrase is a row of the Household’s section, with no tag and no use count (${(await desk.innerText()).replace(/\n/g, ' / ')})`);
  ok((await page.locator('.rc-household-sec .rc-sub-h').textContent()) === 'Household’s' && await page.locator('.rc-say > .rc-group-body > .rc-cards .rc-quick').count() === 0, `${n}: under a "Household’s" heading, apart from the person's own`);
  ok(/“the disk lights on” \(\+4 more\): Office lights on, 80%/.test(await desk.locator('.rc-line').textContent()), `${n}: its phrase and what it does, in one sentence`);
  ok(!/learned/i.test(await page.locator('.rc-say .rc-quick', { hasText: 'We are out of milk' }).textContent()), `${n}: no "learned" word on a row`);
  // 7 Dec: a wording learnt when a request was said again says so; its page has it with Remove.
  const retry = page.locator('.rc-say .rc-quick', { hasText: 'Turn of the kitchen' });
  ok(await retry.count() === 1, `${n}: one learnt from a retry is a row`);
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
  await tap(page.locator('.rc-tab[data-tab=routines]')); await page.waitForTimeout(300);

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
  ok(again.every((g) => g.seen), `${n}: every row keeps its name in view (the household agent's is told by its agent's name)`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `${n}: no sideways scroll with the rows`);
  {
    // One row per routine: flat rows between hairlines, no boxed cards, the switch at the right end (13 Dec).
    const rows = await page.$$eval('.rc-sent', (els) => els.map((r) => ({ h: r.getBoundingClientRect().height, boxed: getComputedStyle(r).borderLeftWidth !== '0px' || getComputedStyle(r).backgroundColor !== 'rgba(0, 0, 0, 0)' })));
    ok(rows.length > 5 && rows.every((r) => r.h < 100 && !r.boxed), `${n}: rows, not boxed cards (${rows.length}, tallest ${Math.round(Math.max(...rows.map((r) => r.h)))} px)`);
    const tsw = await card('Tea time').locator('.rc-switch').boundingBox(), tnm = await card('Tea time').locator('.rc-name').boundingBox(), trow = await card('Tea time').boundingBox();
    ok(tsw && tnm && tsw.x > tnm.x && tsw.x + tsw.width > trow.x + trow.width - 8 && Math.abs((tsw.y + tsw.height / 2) - (trow.y + trow.height / 2)) < 20, `${n}: the switch is at the right end of the row`);
    ok(await page.locator('.rc-bit, .rc-arrow, .rc-test, .rc-tag, .rc-chain').count() === 0, `${n}: no step chips, arrows, Test buttons or tags on the list`);
  }
  await page.screenshot({ path: `${OUT}/routines-all-rows-${n}.png`, fullPage: true });
  await whoseIs('gary');
  ok(await page.locator('.rc-card.rc-again').count() === 0 && await page.locator('.rc-who').count() === 0, `${n}: one agent's list has no such rows, and no line of whose`);
  ok(await page.locator('.rc-say .rc-quick').count() > 0, `${n}: the household's phrases show for one of your own agents`);
  await page.goto(`${BASE}/#/agents?agent=bela`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-quick').count() === 0, `${n}: not for another person's agent`);
  await page.goto(`${BASE}/#/agents?agent=all`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);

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

  // 14 Dec: no folds for the two main sections; each heading has its count; every row shown (no "Show all").
  ok(await page.locator('.rc-fold, .rc-showall').count() === 0 && await page.locator('.rc-say .rc-group-head button, .rc-time .rc-group-head button').count() === 0, `${n}: When I say and At a time have no fold and no "Show all"`);
  const counts = await page.$$eval('.rc-group-head', (els) => els.map((e) => `${e.querySelector('.st-h').textContent} ${e.querySelector('.rc-count').textContent}`));
  ok(JSON.stringify(counts) === JSON.stringify(['When I say 9', 'At a time 8']) || counts.length === 2 && counts.every((c) => /^(When I say|At a time) \d+$/.test(c)), `${n}: each heading carries its count (${counts})`);
  const shownSay = await page.locator('.rc-say .rc-card').count(), headSay = Number((await page.locator('.rc-say .rc-group-head .rc-count').textContent()));
  ok(shownSay === headSay && await page.locator('.rc-say .rc-card:visible').count() === headSay, `${n}: every When I say row is shown (${shownSay} of ${headSay})`);
  const timedShown = await page.locator('.rc-time .rc-card:visible').count(), timedHead = Number((await page.locator('.rc-time .rc-group-head .rc-count').textContent()));
  ok(timedShown === timedHead, `${n}: every At a time row is shown, the upkeep ones included while open (${timedShown} of ${timedHead})`);
  const bs = await page.locator('.rc-say').boundingBox(), bt = await page.locator('.rc-time').boundingBox();
  if (phone) ok(bt.y > bs.y + bs.height - 2 && Math.abs(bt.x - bs.x) < 2, `${n}: on a phone the two sections stack`);
  else ok(Math.abs(bt.y - bs.y) < 4 && bt.x > bs.x + bs.width - 2 && bs.width > 400 && bt.width > 400, `${n}: on a desktop the two sections are side by side as two cards (${Math.round(bs.x)}+${Math.round(bs.width)} | ${Math.round(bt.x)}+${Math.round(bt.width)})`);
  if (phone) await page.screenshot({ path: `${OUT}/routines-phone-top.png` });
  await page.locator('.rc-search').fill('a'); await page.waitForTimeout(200);
  ok(await page.locator('.rc-say').count() === 1, `${n}: a search still shows the sections`);
  await page.locator('.rc-search').fill(''); await page.waitForTimeout(200);
  // Tabs, search and Whose on one row on a desktop; search and Whose on one row on a phone.
  const rowOf = async (sel) => (await page.locator(sel).boundingBox()).y;
  const tabY = await rowOf('.rc-tabs'), searchY = await rowOf('.rc-search'), whoseY = await rowOf('.rc-whose');
  if (!phone) ok(Math.abs(tabY - searchY) < 30 && Math.abs(searchY - whoseY) < 30, `${n}: tabs, search and Whose are on one row (${Math.round(tabY)}, ${Math.round(searchY)}, ${Math.round(whoseY)})`);
  else ok(Math.abs(searchY - whoseY) < 30 && searchY > tabY + 20, `${n}: search and Whose share a row under the tabs`);
  const txt = (await page.locator('.rc-page').innerText()).replace(/History\n?\d+\b/, 'History');       // the History tab's count is not a time
  ok(!/\bStop\b/.test(txt) && !txt.includes('null') && !/\d(am|pm)\b/i.test(txt), `${n}: no bare Stop, no "null", no am/pm`);
  ok(!/\bnext\b/i.test(txt), `${n}: no "next …" on some and not others`);
  // Filter to the household agent.
  await whoseIs('household');
  ok(await page.locator('.rc-card[data-agent]:not([data-agent="household"])').count() === 0 && await card('Weekly digest').isVisible(), `${n}: the filter shows one agent's`);
  await whoseIs('__all');

  // A routine is its name, one sentence and a switch (13 Dec); a word only when the last run went wrong.
  const tea = card('Tea time');
  const line = await tea.locator('.rc-line').textContent();
  ok(/it's tea time” \(\+1 more\): 3 min tea timer, Say “Your teas are ready”/.test(line) && await tea.locator('.rc-who').textContent() === "Gary's agent" && await tea.locator('.rc-flag, .rc-last').count() === 0,
  `${n}: a row reads name, one sentence (and whose agent, under Everyone), and no status word when all is well (${(await tea.innerText()).replace(/\n/g, ' / ')})`);
  const movieCard = card('Movie time');
  ok(/Kitchen light off, Ask Gary's agent: what is on tonight$/.test((await movieCard.locator('.rc-line').textContent()).trim()), `${n}: the agent's step is the last of the sentence`);
  ok(await card('Eggs').locator('.rc-conflict').count() === 0, `${n}: a phrase shared with a household phrase is warned about in its own page, not on the row`);
  ok(/^1 of \d failed$/.test((await movieCard.locator('.rc-flag').textContent()).trim()) && /rc-last-partial/.test(await movieCard.locator('.rc-flag').getAttribute('class')),
    `${n}: a failure behind a later good run shows as one word (${(await movieCard.innerText()).replace(/\n/g, ' / ')})`);
  ok(await page.locator('.rc-alerts, .rc-alert-more').count() === 0 && !/had a problem lately/.test(await page.locator('.rc-page').innerText()), `${n}: no "had a problem" banner`);
  const histCount = Number((await page.locator('.rc-tab[data-tab=history] .rc-tab-count').textContent()).trim());
  ok(histCount > 0 && await page.locator('.rc-tab-count').evaluate((e) => { const p = document.createElement('p'); p.className = 'notice'; document.body.append(p); const same = getComputedStyle(e).color === getComputedStyle(p).color; p.remove(); return same; }), `${n}: the History tab shows an amber count (${histCount})`);
  ok(/^Failed \S/.test((await card('Tidy the brain').locator('.rc-flag').textContent()).trim()), `${n}: a failed last run is one word on its row, Failed and the time`);
  ok((await card('Morning briefing').innerText()).includes('Weekdays 07:00, weekends 09:00') && (await card('Daily question').innerText()).includes('Daily 10:00'),
    `${n}: times in 24-hour form, one way`);
  // Test lives in the routine's own page (the builder), Run now in a timed one's sheet.
  await tap(tea.locator('.rc-open')); await page.waitForSelector('.rb-test:visible', { timeout: 8000 });
  await tap(page.locator('.rb-test:visible').first()); await page.waitForSelector('.rt-steps');
  await page.waitForFunction(() => /All done/.test((document.querySelector('.rt-note') || {}).textContent || ''), null, { timeout: 8000 }).catch(() => {});
  ok(reqs.some((r) => /^POST \/api\/v2\/agents\/gary\/routines\/spoken\/a[0-9a-f]+\/run/.test(r)) && await page.locator('.rt-step[data-outcome="done"]').count() === 2, `${n}: Test in the routine's page runs it and ticks the steps`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(500);
  await page.goto(`${BASE}/#/agents?agent=all`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);
  // The History tab with its count: History, problems only, and as many rows as the count says; a row opens the routine at that run.
  const tabCount = Number((await page.locator('.rc-tab[data-tab=history] .rc-tab-count').textContent()).trim());
  await tap(page.locator('.rc-tab[data-tab=history]')); await page.waitForSelector('.rc-h-row');
  ok(/tab=history/.test(page.url()) && await page.locator('.rc-only-problems.on').count() === 1, `${n}: tapping History with a count opens it on Only problems`);
  ok(await page.locator('.rc-h-row').count() === tabCount && await page.locator('.rc-h-row.bad').count() === tabCount, `${n}: the History count (${tabCount}) is what Only problems shows (${await page.locator('.rc-h-row').count()})`);
  ok(await page.locator('.rc-h-row .rc-h-what', { hasText: /did not run well|timed|chat ·/ }).count() === 0 && /failed/.test(await page.locator('.rc-h-row.bad').first().innerText()), `${n}: History says failed, in the page's one word`);
  await tap(page.locator('.rc-only-problems')); await page.waitForTimeout(150);
  ok(await page.locator('.rc-tab[data-tab=history] .rc-tab-count').textContent() === String(tabCount), `${n}: the count stays when Only problems goes off`);
  await tap(page.locator('.rc-only-problems')); await page.waitForTimeout(150);
  await tap(page.locator('.rc-h-row.bad', { hasText: 'Movie time' }).first()); await page.waitForSelector('.rb-run-picked', { timeout: 8000 });
  ok(/\?run=r[0-9a-f]+$/.test(page.url()) && /Kitchen light off: The house refused it/.test(await page.locator('.rb-run-picked').textContent()), `${n}: a failed run opens that routine at it, with the step and why`);
  await page.goto(`${BASE}/#/agents?agent=all`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);
  // History: every run, newest first, only problems on request.
  await tap(page.locator('.rc-tab[data-tab=history]')); await page.waitForSelector('.rc-h-row');
  if (await page.locator('.rc-only-problems.on').count()) { await tap(page.locator('.rc-only-problems')); await page.waitForTimeout(150); }
  const hist = await page.$$eval('.rc-h-row', (els) => els.map((e) => e.textContent));
  ok(hist.length >= 4 && hist.some((t) => /Movie time/.test(t) && /1 step failed/.test(t)) && hist.some((t) => /Weekly digest/.test(t)), `${n}: History lists the runs of every routine (${hist.length})`);
  await tap(page.locator('.rc-only-problems')); await page.waitForTimeout(200);
  ok((await page.$$eval('.rc-h-row', (els) => els.every((e) => e.classList.contains('bad') && e.textContent.length))) && await page.locator('.rc-h-row').count() >= 2, `${n}: Only problems keeps the failures`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `${n}: no sideways scroll in History`);
  await tap(page.locator('.rc-tab[data-tab=routines]')); await page.waitForTimeout(300);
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
  // 14 Dec: the same button as New list (btn small, the page band's end, the same size), straight to the builder.
  ok(/\bbtn\b/.test(await page.locator('.rc-new').getAttribute('class')) && /\bsmall\b/.test(await page.locator('.rc-new').getAttribute('class')) && (phone || await page.locator('.page-band .rc-new').count() === 1), `${n}: New routine is a "btn small" in the page band, as New list`);
  const rcSize = await page.locator('.rc-new').boundingBox();
  await tap(page.locator('.rc-new')); await page.waitForSelector('.rb-chain', { timeout: 8000 });
  ok(/#\/agents\/gary\/routines\/new$/.test(page.url()) && await page.locator('.rc-kinds').count() === 0, `${n}: it opens the builder for your own agent, with no sheet first`);
  ok(await page.locator('.rb-starts-say').count() === 1 && await page.locator('.rb-starts-time').count() === 1, `${n}: the builder asks When I say / At a time`);
  await page.goto(`${BASE}/#/lists`); await page.waitForSelector('.lists-new', { timeout: 8000 }); await page.waitForTimeout(400);
  const listSize = await page.locator('.lists-new').boundingBox();
  ok(Math.abs(listSize.height - rcSize.height) <= 1 && (phone ? Math.abs(listSize.width - rcSize.width) <= 1 : Math.abs(listSize.width - rcSize.width) <= 40) && Math.abs(listSize.height - 36) <= 8 + (phone ? 20 : 0), `${n}: New routine is New list's size (${Math.round(rcSize.width)}x${Math.round(rcSize.height)} vs ${Math.round(listSize.width)}x${Math.round(listSize.height)})`);
  await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card');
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

// Down with nobody having stopped it (19 Dec): where "is not running" leads, Start is the first thing on the page.
for (const [n, width] of [['phone', 412], ['desktop', 1440]]) {
  const page = await browser.newPage({ viewport: { width, height: 915 } });
  const posts = []; page.on('request', (r) => { if (r.method() === 'POST') posts.push(new URL(r.url()).pathname); });
  let set = { running: false, state: 'error', stopped: false, can_power: true, restarting: false };
  await page.route('**/api/v2/agents', async (r) => { const d = await (await r.fetch()).json(); for (const a of d.agents) Object.assign(a, set); await r.fulfill({ json: d }); });
  await page.route('**/api/v2/agents/gary/start', (r) => { set = { ...set, running: true }; return r.fulfill({ json: { state: 'done', message: "Gary's agent is running again." } }); });
  const open = async () => { await page.goto('about:blank'); await page.goto(`${BASE}/#/agents/gary/settings`); await page.waitForSelector('.agent-settings .agent-name', { timeout: 10000 }); };
  set.restarting = true; await open();
  ok(await page.locator('.agent-power').count() === 0 && /is restarting/.test(await page.locator('.agent-down').innerText()), `${n}: while Logos restarts it, it says so and offers no Start`);
  set.restarting = false; set.can_power = false; await open();
  ok(await page.locator('.agent-power').count() === 0 && /Household Admin can start it/.test(await page.locator('.agent-down').innerText()), `${n}: someone who may not start it reads who can`);
  set.can_power = true; await open();
  const at = await page.locator('.agent-power button').boundingBox(), nameAt = await page.locator('.agent-name').boundingBox();
  ok(/Start Gary's agent/.test(await page.locator('.agent-power').innerText()) && at.y < nameAt.y && at.y < 915, `${n}: a crashed agent has Start at the top`);
  await page.screenshot({ path: `${OUT}/agent-down-${n}.png` });
  await page.locator('.agent-power button').click(); await page.waitForFunction(() => /Stop Gary/.test((document.querySelector('.agent-power') || {}).innerText || ''));
  ok(posts.some((p) => p.endsWith('/agents/gary/start')) && /running again/.test(await page.locator('.agent-power-group').innerText()), `${n}: Start starts it without asking, and says it is back`);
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
