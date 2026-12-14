// S6.6 Activity (30 Nov): an agent's runs by day, from the agent's pill; times, kinds and outcomes only. Your own
// chat replies open their chat; the admin's view of someone else's agent opens nothing. Desktop and phone.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2], base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const WORDS = new Set(['Done', 'Failed', 'Queued', 'Stopped', 'Missed', 'Working…']);

const desk = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'en-US' });
await desk.goto(`${base}/#/brain/gary`); await desk.waitForTimeout(1800);      // (an agent page with its pill; Routines is one page for all since 7 Dec)
await desk.locator('.agent-menu > summary').first().click();
const items = (await desk.locator('.agent-menu-list a').allInnerTexts()).map((t) => t.replace(/[↗\s]+$/, ''));
ok(items.includes('Activity'), `desktop: the agent's pill offers Activity (${items.join(', ')})`);
await desk.locator('.agent-menu-list a', { hasText: 'Activity' }).click(); await desk.waitForTimeout(1500);
ok(desk.url().endsWith('#/agents/gary/activity'), `desktop: it opens #/agents/gary/activity (${desk.url().split('#')[1]})`);
ok((await desk.locator('.agent-menu > summary').first().innerText()).startsWith('Activity'), 'desktop: the pill names Activity');
const rows = desk.locator('.run-row');
const two = '.run-day:nth-child(-n+2) .run-row';              // today's and yesterday's (11 Dec: the page goes on to twenty runs, pager.js)
ok(await desk.locator(two).count() === 9, `desktop: nine runs today and yesterday (${await desk.locator(two).count()})`);
const pills = await desk.locator('.run-outcome').allInnerTexts();
ok(pills.every((p) => WORDS.has(p)), `desktop: outcomes in the one set of words (${[...new Set(pills)].join(', ')})`);
const heads = await desk.locator('.run-day-head').allInnerTexts();
ok(heads[0].startsWith('Today') && heads[1].startsWith('Yesterday'), `desktop: grouped by day (${heads.join(', ')})`);
ok(/7\s+runs today/.test(await desk.locator('.activity-today').innerText()), 'desktop: today\'s counts above the runs');
ok((await desk.locator('.run-checks').first().innerText()).includes('212 quick checks'), 'desktop: quick checks counted, not listed');
const first = await desk.locator('.run-row').nth(1).innerText();
ok(/14 s/.test(first) && /3 tools/.test(first), `desktop: a row shows how long and how many tools ("${first.replace(/\n/g, ' | ')}")`);
ok(/the AI computer was off/.test(await desk.locator('.run-row', { hasText: 'Tidy the brain' }).innerText()), 'desktop: a failure says why');
ok(/runs when the AI computer is back/.test(await desk.locator('.run-row', { hasText: 'Queued' }).innerText()), 'desktop: queued says when it runs');
// 30 Nov ("both"): the count in the row; opening one of your runs says which tools, in words, and offers its chat.
const reply = desk.locator('button.run-row', { hasText: '3 tools' });
ok(!(await desk.locator('.run-used', { hasText: 'Used: calendar, mail, web search' }).first().isVisible()), 'desktop: tool names wait until the row is opened');
await reply.click(); await desk.waitForTimeout(200);
ok(await reply.getAttribute('aria-expanded') === 'true', 'desktop: the row opens');
const opened = desk.locator('.run-item', { has: reply });
ok((await opened.locator('.run-used').innerText()) === 'Used: calendar, mail, web search', `desktop: it says which tools ("${await opened.locator('.run-used').innerText()}")`);
ok(await opened.locator('a.run-open[href="#/chat/gary/abc"]').count() === 1, 'desktop: your chat reply opens its chat from there');
ok(await desk.locator('.run-item.kind-job a.run-open').count() === 0, 'desktop: a job does not open a chat');
await desk.screenshot({ path: `${out}/desk/activity-open.png`, fullPage: true });
await reply.click(); await desk.waitForTimeout(200);
ok(!(await opened.locator('.run-more').isVisible()), 'desktop: and closes again');
const same = await desk.$$eval('.run-row', (els) => els.filter((e) => e.querySelector('.run-outcome')).every((e) => { const t = e.querySelector('.run-time').getBoundingClientRect(), o = e.querySelector('.run-outcome').getBoundingClientRect(); return Math.abs((t.top + t.height / 2) - (o.top + o.height / 2)) < 12; }));
ok(same, 'desktop: time and outcome on one line');
await desk.screenshot({ path: `${out}/desk/activity.png`, fullPage: true });
// The household admin: every agent, someone else's too, with nothing to open.
const chips = await desk.locator('.activity-agents .chip-pill').allInnerTexts();
ok(chips.includes("Béla's agent"), `admin: every agent's activity can be opened (${chips.join(', ')})`);
await desk.locator('.activity-agents .chip-pill', { hasText: "Béla's agent" }).click(); await desk.waitForTimeout(1500);
ok(desk.url().endsWith('#/agents/bela/activity'), 'admin: another person\'s agent opens');
ok(await desk.locator('button.run-row').count() === 0 && await desk.locator(two).count() === 9, 'admin: its runs are shown, none opens');
ok(await desk.locator('.run-used').count() === 0 && /3 tools/.test(await desk.locator('.run-days').innerText()), 'admin: tool counts, never tool names');
ok(/never what was said/.test(await desk.locator('.activity-page').textContent()) && await desk.locator('.act-now-line .st-info').isVisible(), 'admin: says it never shows what was said');
ok((await desk.locator('.run-label').allInnerTexts()).includes('A routine someone asked for'), 'admin: someone\'s own routine is not named');
await desk.screenshot({ path: `${out}/desk/activity-admin.png`, fullPage: true });
// 11 Dec: the list is in pages of twenty runs (the shared pager, pager.js), not two days and "Load more".
{ const pg = desk.locator('.activity-page .pager'), total = Number(((await pg.locator('.pager-status').innerText()).match(/of (\d+)/) || [])[1]);
  const first = await desk.locator('.run-row').count();
  ok(first <= 20 && first > 0 && await desk.locator('button', { hasText: 'Load more' }).count() === 0 && new RegExp(`^1–${first} of \\d+$`).test((await pg.locator('.pager-status').innerText()).trim()),
    `the week's runs: whole days, twenty at most to a page, no "Load more" (${(await pg.locator('.pager-status').innerText()).trim()})`);
  let seen = first, days = new Set(await desk.locator('.run-day').evaluateAll((e) => e.map((x) => x.getAttribute('aria-label'))));
  while (await pg.getByRole('button', { name: 'Older' }).isEnabled()) {
    await pg.getByRole('button', { name: 'Older' }).click(); await desk.waitForTimeout(500);
    seen += await desk.locator('.run-row').count();
    for (const d of await desk.locator('.run-day').evaluateAll((e) => e.map((x) => x.getAttribute('aria-label')))) days.add(d);
  }
  ok(seen === total && days.size === 7, `turning to the end shows every run once and all seven days (${seen} of ${total}, ${days.size} days)`); }
// Many runs, whole days to a page (pager.js dayPages): twenty to a page, a page never starts mid-day and a day heading is
// never repeated; a day of more than twenty runs is a page of its own. A phone shows ten to a page (13 Dec,
// density; twenty on a computer). Runs 6, 7, 5 and 5 on four days (a boundary at ten must not cut the second day), then 25 on
// one day and 3 on the one before.
const noon = (back) => { const d = new Date(); d.setHours(12, 0, 0, 0); d.setDate(d.getDate() - back); return d.getTime() / 1000; };
async function manyRuns(perDay) {
  const many = await browser.newPage({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
  await many.route('**/api/v2/agents/household/timeline*', async (route) => {
    const r = await route.fetch(), d = await r.json();
    const one = d.runs[0];
    d.runs = perDay.flatMap((n, day) => Array.from({ length: n }, (_, i) => ({ ...one, id: `many-${day}-${i}`, start: noon(day + 1) - i * 600, end: noon(day + 1) - i * 600 + 60, outcome: 'done' })));
    d.checks = {}; d.before = [];
    await route.fulfill({ response: r, json: d });
  });
  await many.goto(`${base}/#/agents/household/activity`); await many.waitForTimeout(2000);
  return many;
}
const dayLabels = (p) => p.locator('.run-day').evaluateAll((e) => e.map((x) => x.getAttribute('aria-label')));
{ const many = await manyRuns([6, 7, 5, 5]);
  const pg = many.locator('.activity-page .pager');
  ok(await many.locator('.run-row').count() === 6 && (await pg.locator('.pager-status').innerText()).trim() === '1–6 of 23' && await pg.getByRole('button', { name: 'Newer' }).isDisabled(),
    `many runs: the first day only, "1–6 of 23", Newer off (${await many.locator('.run-row').count()})`);
  const off = await pg.evaluate((p) => { const s = p.querySelector('.pager-status').getBoundingClientRect(), b = p.parentElement.getBoundingClientRect(); return Math.abs((s.left + s.right) / 2 - (b.left + b.right) / 2); });
  ok(off <= 2, `many runs: the pager is centred under the list (${off.toFixed(1)} px off)`);
  await pg.scrollIntoViewIfNeeded(); await many.waitForTimeout(200);
  await many.screenshot({ path: `${out}/activity-pager-phone.png` });
  const seenDays = [...await dayLabels(many)];
  await pg.getByRole('button', { name: 'Older' }).tap(); await many.waitForTimeout(600);
  ok(await many.locator('.run-row').count() === 7 && await many.locator('.run-day').count() === 1 && (await pg.locator('.pager-status').innerText()).trim() === '7–13 of 23',
    `the second page starts with its day, whole (7 runs, one heading: ${(await pg.locator('.pager-status').innerText()).trim()})`);
  seenDays.push(...await dayLabels(many));
  await pg.getByRole('button', { name: 'Older' }).tap(); await many.waitForTimeout(600);
  ok(await many.locator('.run-row').count() === 10 && await many.locator('.run-day').count() === 2 && (await pg.locator('.pager-status').innerText()).trim() === '14–23 of 23' && await pg.getByRole('button', { name: 'Older' }).isDisabled(),
    `the last page takes two whole days (10 runs, "14–23 of 23", Older off)`);
  seenDays.push(...await dayLabels(many));
  ok(seenDays.length === 4 && new Set(seenDays).size === 4, `no day heading on two pages (${seenDays.join(' | ')})`);
  const top = await many.locator('.act-list-head').evaluate((e) => e.getBoundingClientRect().top);
  ok(top >= 0 && top < 915, `the top of the list is still in view after turning pages (${Math.round(top)} px)`);
  await many.close(); }
{ const big = await manyRuns([25, 3]);
  const pg = big.locator('.activity-page .pager');
  ok(await big.locator('.run-row').count() === 25 && await big.locator('.run-day').count() === 1 && (await pg.locator('.pager-status').innerText()).trim() === '1–25 of 28',
    `a day of more than twenty runs is a page on its own ("1–25 of 28", ${await big.locator('.run-row').count()} runs)`);
  await pg.getByRole('button', { name: 'Older' }).tap(); await big.waitForTimeout(600);
  ok(await big.locator('.run-row').count() === 3 && (await pg.locator('.pager-status').innerText()).trim() === '26–28 of 28', 'and the day before it is the next page');
  await big.close(); }

const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
await phone.goto(`${base}/#/agents/household/activity`); await phone.waitForTimeout(2000);
ok(await phone.locator(two).count() === 9, 'phone: the runs are listed');
const wide = await phone.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
ok(wide <= 0, `phone: nothing runs off the side (${wide}px)`);
const inside = await phone.$$eval('.run-outcome', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth - 8));
ok(inside, 'phone: every outcome is on the screen');
ok(await phone.locator('.agent-menu > summary').first().isVisible(), 'phone: the agent bar with its pill is the header');
const tall = await phone.$$eval('.run-row', (els) => Math.min(...els.map((e) => e.getBoundingClientRect().height)));
ok(tall >= 44, `phone: rows big enough to tap (${Math.round(tall)}px)`);
const tap = phone.locator('button.run-row', { hasText: '3 tools' });
await tap.tap(); await phone.waitForTimeout(300);
const used = phone.locator('.run-item', { has: tap }).locator('.run-used');
ok(await used.isVisible() && (await used.innerText()) === 'Used: calendar, mail, web search', 'phone: tapping a row says which tools it used');
const usedBox = await used.boundingBox();
ok(usedBox && usedBox.x + usedBox.width <= 390, 'phone: the tools line stays on the screen');
await phone.screenshot({ path: `${out}/activity-phone.png`, fullPage: true });
await browser.close();
