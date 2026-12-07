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
  const card = (name) => page.locator('.rc-card', { has: page.locator('.rc-name', { hasText: name }) }).first();

  // The old address of one agent's Routines comes to the one page, filtered to that agent.
  await page.goto(`${BASE}/#/agents/gary`); await page.waitForSelector('.rc-card', { timeout: 10000 }); await page.waitForTimeout(300);
  ok(/#\/agents\?agent=gary$/.test(page.url()), `${n}: #/agents/gary goes to the page filtered to that agent (${page.url()})`);
  ok(await page.locator('.rc-chip[aria-pressed=true]').textContent() === "Gary's agent", `${n}: its filter is on`);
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
  await tap(page.locator('.rc-chip[data-agent=all]')); await page.waitForTimeout(300);
  ok(/#\/agents$/.test(page.url()), `${n}: All drops the filter from the address`);
  const heads = await page.$$eval('.rc-group .st-h', (els) => els.map((e) => e.textContent));
  // 7 Dec: Built in (what Logos understands by itself, the household's; checks/routines_built_in.mjs) between the two.
  ok(JSON.stringify(heads) === JSON.stringify(['When you say', 'Built in', 'At a time']), `${n}: grouped by how they start (${heads})`);
  const agentsShown = await page.$$eval('.rc-card[data-agent]', (els) => [...new Set(els.map((e) => e.dataset.agent))].sort());
  ok(JSON.stringify(agentsShown) === JSON.stringify(['bela', 'gary', 'household']), `${n}: every agent's in one list (${agentsShown})`);
  ok(await page.locator('details.routines-fold').count() === 0 && await card('Save brain history').isVisible(), `${n}: the built-in jobs are in the list, not in a fold`);
  ok(/Upkeep · Gary's agent/.test(await card('Save brain history').textContent()), `${n}: marked as upkeep, with whose they are`);
  ok(await page.locator('.rc-group .st-info').count() === 3 && await page.locator('.rc-group .st-more:not([hidden])').count() === 0, `${n}: the explanations are behind ⓘ`);

  // The same routine of more than one agent: separate cards, together (7 Dec); under All one row that says how many
  // agents have it, across the page on a computer, and what only one agent has is not marked.
  const order = await page.$$eval('.rc-time .rc-card', (els) => els.map((e) => `${e.querySelector('.rc-name').textContent}|${e.dataset.agent}`));
  const at = (x) => order.indexOf(x);
  ok(at('Morning briefing|bela') === at('Morning briefing|gary') + 1 && at('Weekly digest|household') === at('Weekly digest|gary') + 1,
    `${n}: Morning briefing and Weekly digest of different agents are next to each other (${order.slice(0, 6).join(', ')})`);
  const same = await page.$$eval('.rc-same', (els) => els.map((e) => ({ label: e.getAttribute('aria-label'), says: e.querySelector('.rc-same-n').textContent,
    names: [...e.querySelectorAll('.rc-name')].map((x) => x.textContent), agents: [...e.querySelectorAll('.rc-card')].map((x) => x.dataset.agent),
    tops: [...e.querySelectorAll('.rc-card')].map((x) => Math.round(x.getBoundingClientRect().top)) })));
  const brief = same.find((g) => g.names[0] === 'Morning briefing');
  ok(brief && brief.says === `${new Set(brief.agents).size} agents` && brief.agents.includes('gary') && brief.agents.includes('bela'),
    `${n}: the Morning briefings are one row that says how many agents (${brief && brief.says}: ${brief && brief.agents})`);
  ok(same.every((g) => new Set(g.agents).size > 1 && new Set(g.names.map((x) => x.toLowerCase())).size === 1), `${n}: a row is only what more than one agent has (${same.map((g) => g.label).join('; ')})`);
  if (!phone) ok(same.every((g) => g.agents.length > 4 || new Set(g.tops).size === 1), `${n}: its cards are on one line (${JSON.stringify(brief && brief.tops)})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `${n}: no sideways scroll with the rows`);
  await page.screenshot({ path: `${OUT}/routines-all-rows-${n}.png`, fullPage: true });
  await tap(page.locator('.rc-chip[data-agent=gary]')); await page.waitForTimeout(200);
  ok(await page.locator('.rc-same').count() === 0, `${n}: one agent's list has no such rows`);
  await tap(page.locator('.rc-chip[data-agent=all]')); await page.waitForTimeout(200);

  // Search (7 Dec): over every card's words; a group with nothing that matches goes, and both come back when cleared.
  const all = await page.locator('.rc-card').count();
  await page.locator('.rc-search').fill('brain'); await page.waitForTimeout(200);
  const hits = await page.$$eval('.rc-card', (els) => els.map((e) => e.textContent.toLowerCase()));
  ok(hits.length > 0 && hits.length < all && hits.every((t) => t.includes('brain')), `${n}: a search keeps only the routines with those words (${hits.length} of ${all})`);
  ok(await page.locator('.rc-search').evaluate((e) => e === document.activeElement), `${n}: the search keeps its focus while the list changes`);
  await page.locator('.rc-search').fill('zzqx'); await page.waitForTimeout(200);
  ok(await page.locator('.rc-card').count() === 0 && /No routine matches “zzqx”/.test(await page.locator('.rc-none').textContent()), `${n}: nothing matches: it says so`);
  await page.locator('.rc-search').fill(''); await page.waitForTimeout(200);
  ok(await page.locator('.rc-card').count() === all && await page.locator('.rc-group').count() === 3, `${n}: cleared, every routine is back`);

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
  await tap(page.locator('.rc-say .rc-fold')); await page.waitForTimeout(200);
  ok(await page.locator('.rc-say .rc-card:visible').count() > 0, `${n}: tapped again, it opens`);
  const txt = await page.locator('.rc-page').innerText();
  ok(!/\bStop\b/.test(txt) && !txt.includes('null') && !/\d(am|pm)\b/i.test(txt), `${n}: no bare Stop, no "null", no am/pm`);
  ok(!/\bnext\b/i.test(txt), `${n}: no "next …" on some and not others`);
  // Filter to the household agent.
  await tap(page.locator('.rc-chip[data-agent=household]')); await page.waitForTimeout(300);
  ok(await page.locator('.rc-card[data-agent]:not([data-agent="household"])').count() === 0 && await card('Weekly digest').isVisible(), `${n}: the filter shows one agent's`);
  await tap(page.locator('.rc-chip[data-agent=all]')); await page.waitForTimeout(300);

  // A card: name, the trigger in plain words, what it does, who does it, its last run; switch on the right.
  const tea = card('Tea time');
  const teaTxt = (await tea.innerText()).replace(/\n/g, ' / ');
  ok(/When you say “it's tea time” or “tea time” to Gary's agent/.test(teaTxt) && /3 min tea timer · say “Your teas are ready”/.test(teaTxt)
    && /Logos/.test(teaTxt) && /Not run yet/.test(teaTxt), `${n}: a spoken card says what starts it, what it does, who, and its last run (${teaTxt})`);
  const movie = await card('Movie time').innerText();
  ok(/Logos and Gary's agent/.test(movie) && /Done \S+ \S+ \d\d:\d\d|Done (today|yesterday|\w{3}) \d\d:\d\d/.test(movie), `${n}: who is involved, and a last run with its time (${movie.replace(/\n/g, ' / ')})`);
  ok(/Failed \S+( \S+)? \d\d:\d\d/.test(await card('Tidy the brain').innerText()), `${n}: a failed last run says so`);
  ok((await card('Morning briefing').innerText()).includes('Weekdays 07:00, weekends 09:00') && (await card('Daily question').innerText()).includes('Daily 10:00'),
    `${n}: times in 24-hour form, one way`);
  const sw = await tea.locator('.rc-switch').boundingBox(), nm = await tea.locator('.rc-name').boundingBox(), tb = await tea.boundingBox();
  ok(sw && nm && sw.x > nm.x + 100 && sw.x + sw.width > tb.x + tb.width - 40, `${n}: the switch is on the right`);
  await tap(tea.locator('.rc-switch'));
  await page.waitForTimeout(400);
  ok(reqs.some((r) => r.startsWith('PUT /api/v2/agents/gary/routines/spoken/') && r.includes('"enabled":false')) && /#\/agents$/.test(page.url()), `${n}: the switch switches it and does not open it`);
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
  ok((await page.$$eval('.rc-kind strong', (els) => els.map((e) => e.textContent))).join('|') === 'When you say…|At a time', `${n}: it asks "when you say, or at a time?"`);
  await tap(page.locator('.rc-kind-say')); await page.waitForSelector('.rb-chain', { timeout: 8000 });
  ok(/#\/agents\/gary\/routines\/new$/.test(page.url()), `${n}: "when you say" opens the builder for your own agent`);
  await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card');
  await tap(page.locator('.rc-new')); await tap(page.locator('.rc-kind-time')); await page.waitForSelector('#nr-text');
  ok(await page.locator('#nr-agent option').count() === 2, `${n}: "at a time" asks the agent, and which of yours`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);

  // Someone who is not an admin: their own agent and the household's only (the server decides; this is its answer).
  const member = clone(SEED); member.agents = member.agents.filter((a) => a.name !== 'bela');
  await page.route('**/api/v2/routines', (r) => r.fulfill({ json: member }));
  await page.goto('about:blank'); await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-card'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-card[data-agent="bela"]').count() === 0 && await page.locator('.rc-chip').count() === 3, `${n}: a member sees no one else's agent, nor a filter for it`);
  // Nothing spoken yet: a short line, and no templates pushed (7 Dec).
  const empty = clone(member); for (const a of empty.agents) a.spoken = [];
  await page.unroute('**/api/v2/routines'); await page.route('**/api/v2/routines', (r) => r.fulfill({ json: empty }));
  await page.goto('about:blank'); await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-empty'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-say .rc-empty').innerText() === 'Nothing yet.' && await page.locator('.rc-template, .rb-chips').count() === 0, `${n}: empty: “Nothing yet.” and nothing more`);
  await page.screenshot({ path: `${OUT}/routines-empty-${n}.png`, fullPage: true });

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
await browser.close();
