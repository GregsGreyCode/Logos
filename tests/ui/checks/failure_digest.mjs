// What failed and why (7 Dec, gateway/failure_digest.py): the card on Activity. For yesterday, today or the last
// 7 days: what was not done or not answered, one line per fixed reason with its count, the layer it belongs to and
// the count against the period before; a line opens the rows behind it in the timeline below. Fixed words only.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2], base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const flat = (t) => t.replace(/\s+/g, ' ').trim();
try {
  await fetch(`${base}/__digest/full`); await fetch(`${base}/__timeline/requests`);
  const desk = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'en-US' });
  const errs = []; desk.on('pageerror', (e) => errs.push(e.message));
  await desk.goto(`${base}/#/agents/household/activity`); await desk.waitForTimeout(2500);
  const card = desk.locator('details.act-digest');
  ok(await card.count() === 1 && await card.locator('h2').innerText() === 'What failed and why', 'the card is on Activity, by its plain name');
  // 9 Dec: one line until opened, just above the list of runs (it took the top of the page).
  const place = await desk.evaluate(() => { const top = (q) => document.querySelector(q).getBoundingClientRect().top, c = document.querySelector('.act-digest');
    return { below: top('.act-digest') > top('.act-filters') && top('.act-digest') > top('.act-tiles, .act-tile'), above: top('.act-digest') < top('.act-list-head'), tall: c.getBoundingClientRect().height, open: c.open }; });
  ok(place.below && place.above, 'it sits under the tiles and charts, just above the list of runs');
  ok(!place.open && place.tall <= 80, `folded to one line to start with (${Math.round(place.tall)}px)`);
  ok(/^14 things were not done or not answered yesterday/.test(await card.locator('.act-digest-short').innerText()), 'the folded line says the count');
  await card.locator('summary.act-digest-head').click(); await desk.waitForTimeout(200);
  ok(await card.locator('.act-digest-seg.on').innerText() === 'Yesterday', 'it opens on the day that just ended');
  const head = await card.locator('.act-digest-headline').innerText();
  ok(/^14 things were not done or not answered yesterday: 3 more than the day before\.$/.test(head), `the headline counts, against the day before ("${head}")`);
  const lines = card.locator('.act-digest-body > .act-digest-lines > .act-digest-line');
  ok(await lines.count() === 5, 'the five biggest reasons are shown at once');
  const rest = card.locator('details.act-digest-rest');
  ok(flat(await rest.locator('summary').innerText()) === '2 more reasons' && !(await rest.locator('.act-digest-line').first().isVisible()), 'the others wait behind "2 more reasons"');
  await rest.locator('summary').click(); await desk.waitForTimeout(150);
  const texts = (await card.locator('.act-digest-body > .act-digest-lines .act-digest-text, .act-digest-rest .act-digest-text').allInnerTexts()).map(flat);
  ok(texts[0] === 'House speaker: 6 requests not answered because the AI computer was busy with a game', `the biggest reason first, in plain words ("${texts[0]}")`);
  ok(texts.includes('House speaker: 4 quick commands went to the agent because nothing matched'), 'a quick command Logos nearly had is its own line');
  ok(texts.includes('Routines: 2 scene steps were not done') && texts.includes('Scheduled jobs: 1 job did not run at its time'), 'routine steps and scheduled jobs are lines too');
  const first = lines.first();
  ok(await first.locator('.act-digest-layer').innerText() === 'The agent', 'each line says which layer it belongs to');
  ok(await lines.filter({ hasText: 'quick commands went to the agent' }).locator('.act-digest-layer').innerText() === 'Logos', "a miss by Logos's fixed commands says Logos");
  const trend = first.locator('.act-trend');
  ok(await trend.innerText() === '▲ 2 more than the day before' && await trend.evaluate((e) => e.classList.contains('up-bad')), 'the trend: an arrow, the words, and more failures is the bad way');
  const fewer = lines.filter({ hasText: 'the AI computer was off' }).filter({ hasText: 'House speaker' }).locator('.act-trend');
  ok(await fewer.innerText() === '▼ 3 fewer than the day before' && await fewer.evaluate((e) => e.classList.contains('up-good')), 'fewer is the good way');
  const whose = (await first.locator('.act-digest-open').allInnerTexts()).map(flat);
  ok(whose.join(' | ') === 'Household agent: 4 › | Gary\'s agent: 2 ›', `whoever manages Logos sees every agent's, each with its count (${whose.join(' | ')})`);
  ok(/Counted for Béla's agent, Gary's agent, Household agent\./.test(await card.locator('.act-digest-foot').innerText()), 'the card says whose failures are counted');
  ok(/never what was said/.test(await card.locator('.act-digest-foot').innerText()), 'and that it holds no words');
  ok(/The AI computer was off for 1 h 35 min: 1 h 15 min more than the day before/.test(await card.locator('.act-digest-context').innerText()), 'beside the lines: how long the AI computer was off');
  // Not answered on purpose: apart, folded, never in the count.
  const purpose = card.locator('details.act-digest-more', { hasText: 'Not answered on purpose' });
  ok(flat(await purpose.locator('summary').innerText()) === 'Not answered on purpose (8)' && !(await purpose.locator('.act-digest-line').first().isVisible()), 'what was not answered on purpose is folded, with its count');
  await purpose.locator('summary').click(); await desk.waitForTimeout(150);
  ok((await purpose.locator('.act-digest-text').allInnerTexts()).some((t) => /7 times something was heard without the wake word/.test(t)), 'opened, it lists the wake word and the refusals');
  ok(await purpose.locator('.act-trend').first().evaluate((e) => !e.classList.contains('up-bad') && !e.classList.contains('up-good')), 'a rule that fired more often is not coloured as worse');
  const gone = card.locator('details.act-digest-more', { hasText: 'No longer happening' });
  await gone.locator('summary').click(); await desk.waitForTimeout(150);
  ok(/1 answer took too long to say aloud and went to the chat the day before, none yesterday/.test(await gone.innerText()), 'what stopped happening is said too');
  await desk.screenshot({ path: `${out}/desk/failure-digest.png`, fullPage: false });
  // The other periods.
  await card.locator('.act-digest-seg', { hasText: '7 days' }).click(); await desk.waitForTimeout(600);
  ok(/in the last 7 days/.test(await card.locator('.act-digest-headline').innerText()), 'the last 7 days, against the 7 before');
  ok((await lines.first().locator('.act-digest-text').innerText()).includes('11 requests not answered because the AI computer was busy with a game'), 'its counts are the week\'s');
  await card.locator('.act-digest-seg', { hasText: 'Today' }).click(); await desk.waitForTimeout(600);
  ok(/^1 thing was not done or not answered today/.test(await card.locator('.act-digest-headline').innerText()), 'today so far');
  // A line opens the rows behind it: the timeline, filtered to that kind and reason.
  await lines.first().locator('.act-digest-open').first().click(); await desk.waitForTimeout(2500);
  ok(/#\/agents\/household\/activity\?range=1&kind=voice&why=model_off_game$/.test(desk.url()), `a line opens this agent's timeline, filtered (${desk.url().split('#')[1]})`);
  const rows = (await desk.locator('.run-row').allInnerTexts()).map(flat);
  ok(rows.length === 1 && /Not answered: the AI computer was busy with a game/.test(rows[0]), `only the rows behind the line are listed (${rows.length})`);
  ok(/Runs that match \(1\)/.test(await desk.locator('.act-list-head').innerText()), 'the list says it is filtered');
  ok(/^Filters · 2$/.test((await desk.locator('.act-fold').innerText()).trim()), 'the Filters button counts the kind and the reason that are on');
  if (!await desk.locator('.act-filter-more').isVisible()) await desk.locator('.act-fold').click();  // the chips sit behind Filters (13 Dec)
  const one = desk.locator('.act-chip', { hasText: 'One reason only' });
  ok(await one.count() === 1 && await one.getAttribute('aria-pressed') === 'true', 'the filter shows as a chip that is on');
  await one.click(); await desk.waitForTimeout(400);
  ok(!/why=/.test(desk.url()) && await desk.locator('.run-row').count() > 1, 'taking it off shows the other speaker rows again');
  ok(await desk.locator('details.act-digest .act-digest-seg.on').count() === 1, 'the card is still there after the list is redrawn');
  // One agent only (a person who is not the admin): no names, one "Show these".
  await fetch(`${base}/__digest/one`);
  await desk.goto(`${base}/#/agents/gary/activity`); await desk.waitForTimeout(300);
  await desk.goto(`${base}/#/agents/household/activity`); await desk.waitForTimeout(2500);
  const solo = desk.locator('.act-digest .act-digest-body > .act-digest-lines > .act-digest-line').first();
  ok(flat(await solo.locator('.act-digest-open').innerText()) === 'Show these ›' && !/Counted for/.test(await desk.locator('.act-digest-foot').innerText()), 'with one agent a line just says "Show these"');
  ok(/4 requests not answered because the AI computer was busy with a game/.test(await solo.innerText()), "and counts only that agent's");
  // Nothing failed.
  await fetch(`${base}/__digest/empty`);
  await desk.goto(`${base}/#/agents/gary/activity`); await desk.waitForTimeout(300);
  await desk.goto(`${base}/#/agents/household/activity`); await desk.waitForTimeout(2500);
  const quiet = desk.locator('.act-digest');
  ok(await quiet.locator('.act-digest-headline').innerText() === 'Nothing failed yesterday: nothing was asked, and nothing ran.', 'nothing to count says so plainly');
  ok(await quiet.locator('.act-digest-line').count() === 0 && await quiet.locator('details').count() === 0, 'and shows no empty lists');
  ok(errs.length === 0, `no page errors ${errs.join('|')}`);

  await fetch(`${base}/__digest/full`);
  const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
  await phone.goto(`${base}/#/agents/household/activity`); await phone.waitForTimeout(2500);
  await phone.locator('.act-digest > summary').click(); await phone.waitForTimeout(200);
  const box = await phone.locator('.act-digest').boundingBox();
  ok(box && box.x >= 0 && box.x + box.width <= 390, 'phone: the card is on the screen');
  const wide = await phone.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  ok(wide <= 0, `phone: nothing runs off the side (${wide}px)`);
  const inside = await phone.$$eval('.act-digest-line *', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth));
  ok(inside, 'phone: every line wraps inside the card');
  const tall = await phone.$$eval('.act-digest-seg, .act-digest-open', (els) => Math.min(...els.map((e) => e.getBoundingClientRect().height)));
  ok(tall >= 32, `phone: the buttons and links are big enough to tap (${Math.round(tall)}px)`);
  await phone.locator('.act-digest').screenshot({ path: `${out}/failure-digest-phone.png` });
} finally {
  await fetch(`${base}/__digest/full`).catch(() => {});
  await fetch(`${base}/__timeline/plain`).catch(() => {});
  await browser.close();
}
