// S6.6 Activity (Greg, 30 Nov): an agent's runs by day, from the agent's pill; times, kinds and outcomes only. Your own
// chat replies open their chat; the admin's view of someone else's agent opens nothing. Desktop and phone.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2], base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const WORDS = new Set(['Done', 'Failed', 'Queued', 'Stopped', 'Missed', 'Working…']);

const desk = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'en-US' });
await desk.goto(`${base}/#/agents/greg`); await desk.waitForTimeout(1800);
await desk.locator('.agent-menu > summary').first().click();
const items = (await desk.locator('.agent-menu-list a').allInnerTexts()).map((t) => t.replace(/[↗\s]+$/, ''));
ok(items.includes('Activity'), `desktop: the agent's pill offers Activity (${items.join(', ')})`);
await desk.locator('.agent-menu-list a', { hasText: 'Activity' }).click(); await desk.waitForTimeout(1500);
ok(desk.url().endsWith('#/agents/greg/activity'), `desktop: it opens #/agents/greg/activity (${desk.url().split('#')[1]})`);
ok((await desk.locator('.agent-menu > summary').first().innerText()).startsWith('Activity'), 'desktop: the pill names Activity');
const rows = desk.locator('.run-row');
ok(await rows.count() === 9, `desktop: nine runs (${await rows.count()})`);
const pills = await desk.locator('.run-outcome').allInnerTexts();
ok(pills.every((p) => WORDS.has(p)), `desktop: outcomes in the one set of words (${[...new Set(pills)].join(', ')})`);
const heads = await desk.locator('.run-day-head').allInnerTexts();
ok(heads[0] === 'Today' && heads[1] === 'Yesterday', `desktop: grouped by day (${heads.join(', ')})`);
ok(/7 messages sent/.test(await desk.locator('.activity-today').innerText()), 'desktop: today\'s counts beside the runs');
ok((await desk.locator('.run-checks').first().innerText()).includes('212 quick checks'), 'desktop: quick checks counted, not listed');
const first = await desk.locator('.run-row').nth(1).innerText();
ok(/14 s/.test(first) && /3 tools/.test(first), `desktop: a row shows how long and how many tools ("${first.replace(/\n/g, ' | ')}")`);
ok(/the AI computer was off/.test(await desk.locator('.run-row', { hasText: 'Tidy the brain' }).innerText()), 'desktop: a failure says why');
ok(/runs when the AI computer is back/.test(await desk.locator('.run-row', { hasText: 'Queued' }).innerText()), 'desktop: queued says when it runs');
ok(await desk.locator('a.run-row[href="#/chat/greg/abc"]').count() === 1, 'desktop: your chat reply opens its chat');
ok(await desk.locator('a.run-row.kind-job').count() === 0, 'desktop: a job does not open a chat');
const same = await desk.$$eval('.run-row', (els) => els.every((e) => { const t = e.querySelector('.run-time').getBoundingClientRect(), o = e.querySelector('.run-outcome').getBoundingClientRect(); return Math.abs((t.top + t.height / 2) - (o.top + o.height / 2)) < 12; }));
ok(same, 'desktop: time and outcome on one line');
await desk.screenshot({ path: `${out}/desk/activity.png`, fullPage: true });
// The household admin: every agent, someone else's too, with nothing to open.
const chips = await desk.locator('.activity-agents .chip-pill').allInnerTexts();
ok(chips.includes("Béré's agent"), `admin: every agent's activity can be opened (${chips.join(', ')})`);
await desk.locator('.activity-agents .chip-pill', { hasText: "Béré's agent" }).click(); await desk.waitForTimeout(1500);
ok(desk.url().endsWith('#/agents/bere/activity'), 'admin: another person\'s agent opens');
ok(await desk.locator('a.run-row').count() === 0 && await desk.locator('.run-row').count() === 9, 'admin: its runs are shown, none opens');
ok(/never what was said/.test(await desk.locator('.activity-top').innerText()), 'admin: says it never shows what was said');
ok((await desk.locator('.run-label').allInnerTexts()).includes('A routine someone asked for'), 'admin: someone\'s own routine is not named');
await desk.screenshot({ path: `${out}/desk/activity-admin.png`, fullPage: true });
await desk.locator('button', { hasText: 'Show earlier days' }).click(); await desk.waitForTimeout(1200);
ok(await desk.locator('button', { hasText: 'Show earlier days' }).count() === 0, 'Show earlier days loads the week');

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
await phone.screenshot({ path: `${out}/activity-phone.png`, fullPage: true });
await browser.close();
