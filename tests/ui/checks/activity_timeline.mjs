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
ok(await rows.count() === 9, `desktop: nine runs (${await rows.count()})`);
const pills = await desk.locator('.run-outcome').allInnerTexts();
ok(pills.every((p) => WORDS.has(p)), `desktop: outcomes in the one set of words (${[...new Set(pills)].join(', ')})`);
const heads = await desk.locator('.run-day-head').allInnerTexts();
ok(heads[0].startsWith('Today') && heads[1].startsWith('Yesterday'), `desktop: grouped by day (${heads.join(', ')})`);
ok(/7\s+messages sent/.test(await desk.locator('.activity-today').innerText()), 'desktop: today\'s counts beside the runs');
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
const same = await desk.$$eval('.run-row', (els) => els.every((e) => { const t = e.querySelector('.run-time').getBoundingClientRect(), o = e.querySelector('.run-outcome').getBoundingClientRect(); return Math.abs((t.top + t.height / 2) - (o.top + o.height / 2)) < 12; }));
ok(same, 'desktop: time and outcome on one line');
await desk.screenshot({ path: `${out}/desk/activity.png`, fullPage: true });
// The household admin: every agent, someone else's too, with nothing to open.
const chips = await desk.locator('.activity-agents .chip-pill').allInnerTexts();
ok(chips.includes("Béla's agent"), `admin: every agent's activity can be opened (${chips.join(', ')})`);
await desk.locator('.activity-agents .chip-pill', { hasText: "Béla's agent" }).click(); await desk.waitForTimeout(1500);
ok(desk.url().endsWith('#/agents/bela/activity'), 'admin: another person\'s agent opens');
ok(await desk.locator('button.run-row').count() === 0 && await desk.locator('.run-row').count() === 9, 'admin: its runs are shown, none opens');
ok(await desk.locator('.run-used').count() === 0 && /3 tools/.test(await desk.locator('.run-days').innerText()), 'admin: tool counts, never tool names');
ok(/never what was said/.test(await desk.locator('.activity-top').textContent()) && await desk.locator('.activity-today .st-info').isVisible(), 'admin: says it never shows what was said');
ok((await desk.locator('.run-label').allInnerTexts()).includes('A routine someone asked for'), 'admin: someone\'s own routine is not named');
await desk.screenshot({ path: `${out}/desk/activity-admin.png`, fullPage: true });
await desk.locator('button', { hasText: 'Load more' }).click(); await desk.waitForTimeout(800);
ok(await desk.locator('.run-day').count() === 7 && await desk.locator('button', { hasText: 'Load more' }).count() === 0, `Load more shows the rest of the week (${await desk.locator('.run-day').count()} days)`);

const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
await phone.goto(`${base}/#/agents/household/activity`); await phone.waitForTimeout(2000);
ok(await phone.locator('.run-row').count() === 9, 'phone: the runs are listed');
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
