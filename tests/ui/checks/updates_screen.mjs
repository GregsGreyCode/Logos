// Settings › Updates (30 Nov: "the update section looks awful on mobile and desktop"): laid out like the other
// Settings pages, one status line on top, in each state (up to date, changes waiting, updating, done, problems), on a
// phone and a desktop, in all five looks. The dates are real dates (not 21 Jan 1970), and the log box scrolls.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
// Narrow the new looks with ONLY_LOOKS=blueprint,clay (the old five always run).
const ONLY = process.env.ONLY_LOOKS ? process.env.ONLY_LOOKS.split(',') : null;
const keepLook = (l) => !ONLY || ['glass', 'hud', 'warm', 'paper', 'pop'].includes(l) || ONLY.includes(l);
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const setState = (s) => fetch(`${BASE}/__updates/${s}`);
const SIZES = [['phone', { width: 390, height: 844 }, true], ['desk', { width: 1440, height: 900 }, false]];

async function open(state, [tag, viewport, mobile], look = null, theme = null) {
  await setState(state);
  const page = await browser.newPage({ viewport, isMobile: mobile, hasTouch: mobile });
  page.errs = []; page.on('pageerror', (e) => page.errs.push(e.message));
  await page.goto(`${BASE}/#/settings/updates`);
  // drawn first as "Checking for updates…", then with the server's answer (a fixed pause missed it on a busy machine)
  await until(async () => !/^Checking/.test(await page.locator('.upd-status strong').innerText()), 15000);
  if (look) {
    await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.theme = t; d.dataset.mode = t; }, [look, theme]);
  }
  return page;
}
const shot = (page, name, tag) => page.screenshot({ path: `${OUT}/${tag === 'desk' ? 'desk/' : ''}updates-${name}-${tag}.png`, fullPage: true });
const status = (page) => page.locator('.upd-status strong').innerText();
const sub = (page) => page.locator('.upd-status .when').innerText();
const noScrollX = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);

for (const size of SIZES) {
  const tag = size[0];
  // Up to date (the last update's time is in epoch seconds, as the old fixture had it)
  let page = await open('current', size);
  ok(await status(page) === 'Up to date', `${tag} up to date: one clear line`);
  ok(/^Logos of (\d+ \w+|\w+ \d+)/.test(await sub(page)) && !/abc1234/.test(await sub(page)), `${tag}: with the running version, by its date (${await sub(page)})`);
  ok(await page.locator('.upd-status .btn').innerText() === 'Check again' && await page.locator('.upd-status .btn.quiet').count() === 1, `${tag}: one quiet "Check again"`);
  // What's new is its own page for everyone (4 Dec): a small link to it here.
  ok(await page.locator('.upd-whatsnew a[href="#/settings/whatsnew"]', { hasText: "See what's new" }).isVisible(), `${tag}: a small "See what's new" link`);
  const text = await page.locator('.upd').innerText();
  const titles = await page.$$eval('.upd [title]', (els) => els.map((e) => e.title).join(' '));
  ok(!/1970/.test(text + titles), `${tag}: no date in 1970 (${await page.locator('.upd-result .set-name').innerText()} / ${await page.locator('.upd-result .set-value').getAttribute('title')})`);
  ok(await page.locator('.upd details, .upd summary').count() === 0, `${tag}: no native ▶ details`);
  ok(await page.locator('.upd-new').isHidden() && await page.locator('.upd-steps').isHidden(), `${tag}: nothing waiting, no steps`);
  ok(await page.locator('.upd-history .upd-past').count() === 3, `${tag}: recent updates listed`);
  ok(await page.locator('.upd-last').isHidden() && await page.locator('.upd h2', { hasText: 'Last update' }).count() === 0, `${tag}: the last update is the first of them, not a list of its own`);
  { const vals = await page.locator('.upd-history .upd-past .set-value').allInnerTexts();
    ok(vals[0] === '3 changes' && vals[1] === '1 change' && /had problems/.test((await page.locator('.upd-history .upd-past .set-name').allInnerTexts())[1]) && vals[2] === '9999999 → 0000000', `${tag}: each by how many changes it brought (${vals.join(' | ')})`);
    ok(!/[0-9a-f]{7} → /.test(vals[0] + vals[1]), `${tag}: no commit ids where the count is known`); }
  ok(await noScrollX(page), `${tag}: no sideways scroll`);
  await shot(page, 'current', tag);
  // the log: closed, then a styled box that scrolls on its own and can be copied
  ok(await page.locator('.upd-log').isHidden(), `${tag}: the log starts closed`);
  await page.locator('.upd-log-toggle').click();
  ok(await until(async () => await page.locator('.upd-log').isVisible() && await page.locator('.upd-log-toggle').getAttribute('aria-expanded') === 'true'), `${tag}: "Show the log" opens it`);
  await page.close();

  // Changes waiting
  page = await open('waiting', size);
  ok(await status(page) === '12 changes waiting', `${tag} waiting: ${await status(page)}`);
  ok(await page.locator('.upd-new h2').innerText() === 'Waiting' && (await page.locator('.upd-change .set-value').count()) === 0, `${tag}: the list is "Waiting", its changes without commit ids`);
  ok(await page.locator('.upd-whatsnew').count() === 0, `${tag}: no "See what's new" while changes wait (it lists what is installed)`);
  ok(await page.locator('.upd-status .btn').innerText() === 'Update now' && await page.locator('.upd-status .btn:not(.quiet)').count() === 1, `${tag}: one primary "Update now"`);
  const changes = await page.locator('.upd-change .set-name').allInnerTexts();
  ok(changes.length === 10 && changes[0] === 'A calmer Updates screen', `${tag}: ten changes in plain words, newest first (${changes[0]})`);
  // 11 Dec: the rest on a second page (pager.js), not "and 2 more" that could not be opened.
  { const pg = page.locator('.upd-new .pager');
    ok(await page.locator('.upd-more').count() === 0 && (await pg.locator('.pager-status').innerText()).trim() === '1–10 of 12', `${tag}: "1–10 of 12" under them`);
    if (tag === 'phone') await page.screenshot({ path: `${OUT}/updates-pager-phone.png`, fullPage: true });
    await pg.getByRole('button', { name: 'Next page' }).click();
    ok(await until(async () => (await page.locator('.upd-change').count()) === 2) && (await pg.locator('.pager-status').innerText()).trim() === '11–12 of 12', `${tag}: the next page has the last two`);
    await pg.getByRole('button', { name: 'Previous page' }).click();
    ok(await until(async () => (await page.locator('.upd-change').count()) === 10), `${tag}: and back`); }
  const restarts = await page.locator('.upd-restart .set-name').allInnerTexts();
  ok(restarts.includes("Gary's agent") && restarts.includes('Household agent') && restarts.includes('The dashboard') && restarts.some((r) => /agent image/.test(r)),
    `${tag}: what will restart, agents by name (${restarts.join(', ')})`);
  ok(/about a minute without replies/.test(await page.locator('.upd-restart').innerText()), `${tag}: with how long`);
  ok(!/1970/.test(await page.locator('.upd').innerText()), `${tag}: epoch milliseconds read right too`);
  ok(await noScrollX(page), `${tag}: no sideways scroll`);
  await shot(page, 'waiting', tag);
  // the log box scrolls inside itself
  await page.locator('.upd-log-toggle').click(); await page.locator('.upd-log-text').waitFor();
  const log = await page.locator('.upd-log-text').evaluate((el) => { el.scrollTop = 200; return { sh: el.scrollHeight, ch: el.clientHeight, top: el.scrollTop, ws: getComputedStyle(el).whiteSpace, ff: getComputedStyle(el).fontFamily, sw: el.scrollWidth, cw: el.clientWidth }; });
  ok(log.sh > log.ch && log.ch <= 330 && log.top > 0, `${tag}: the log box scrolls on its own (${log.ch} of ${log.sh} px)`);
  ok(log.ws === 'pre-wrap' && log.sw <= log.cw + 1, `${tag}: long lines wrap`);
  ok(/mono|courier|consol/i.test(log.ff), `${tag}: monospace (${log.ff.slice(0, 40)})`);
  ok(await page.locator('.upd-copy').isVisible(), `${tag}: a Copy button`);
  await shot(page, 'log', tag);
  // Update now: the screen goes to the steps
  await page.locator('.upd-status .btn').click();
  ok(await until(async () => /^Updating…/.test(await status(page))), `${tag}: Update now starts it (${await status(page)})`);
  await page.close();

  // Updating: the steps as a checklist, the current one marked, the page still while it polls
  page = await open('running', size);
  ok(await status(page) === 'Updating… step 2 of 5', `${tag} running: ${await status(page)}`);
  const steps = await page.locator('.upd-step').evaluateAll((els) => els.map((e) => e.className.split(' ').pop()));
  ok(JSON.stringify(steps) === JSON.stringify(['done', 'now', 'todo', 'todo', 'todo']), `${tag}: a checklist (${steps.join(' ')})`);
  ok(await page.locator('.upd-step[aria-current="step"]').count() === 1, `${tag}: the current step is marked`);
  ok(await page.locator('.upd-status .btn').count() === 0, `${tag}: no button while it runs`);
  await page.locator('.upd-log-toggle').click();
  const before = await page.$$eval('.upd > *', (els) => els.map((e) => Math.round(e.getBoundingClientRect().height)).join(','));
  await page.waitForTimeout(4500);    // two polls
  const after = await page.$$eval('.upd > *', (els) => els.map((e) => Math.round(e.getBoundingClientRect().height)).join(','));
  ok(before === after && await page.locator('.upd-log').isVisible(), `${tag}: no layout jump while it polls, the log stays open (${before})`);
  ok(await noScrollX(page), `${tag}: no sideways scroll`);
  await shot(page, 'running', tag);
  await page.close();

  // Done
  page = await open('done', size);
  ok(await status(page) === 'Up to date', `${tag} done: up to date`);
  ok(await page.locator('.upd-result .upd-dot.ok').count() === 1 && /Finished/.test(await page.locator('.upd-result .set-value').getAttribute('title')), `${tag}: last update finished, in green`);
  ok(/(\d+ minutes?|a minute) ago|just now/.test(await page.locator('.upd-result .set-name').innerText()) && !!(await page.locator('.upd-result .set-value').getAttribute('title')), `${tag}: when, relative, the date on hover`);
  ok(await page.locator('.upd-result .set-value').innerText() === '12 changes' && /2222222 → 3333333/.test(await page.locator('.upd-result .set-value').getAttribute('title')), `${tag}: what it brought, the ids on hover`);
  await shot(page, 'done', tag);
  await page.close();

  // Problems
  page = await open('problems', size);
  ok(await status(page) === 'Last update had problems', `${tag} problems: ${await status(page)}`);
  ok(await page.locator('.upd-top.bad .upd-dot.bad').count() === 1 && await page.locator('.upd-result .upd-dot.bad').count() === 1, `${tag}: in red`);
  ok(/had problems$/.test(await page.locator('.upd-result .set-name').innerText()) && await page.locator('.upd-result .set-value').innerText() === '12 changes', `${tag}: last update: had problems`);
  await shot(page, 'problems', tag);
  ok(page.errs.length === 0, `${tag}: no page errors ${page.errs.join('|')}`);
  await page.close();
}

// All five looks, light and dark, on a phone: nothing spills sideways, the primary button stays readable.
for (const look of ['glass', 'hud', 'warm', 'paper', 'pop', 'blueprint', 'broadsheet', 'clay', 'contrast', 'amber'].filter(keepLook)) {
  for (const theme of ({ hud: ['dark'], blueprint: ['dark'], amber: ['dark'], broadsheet: ['light'] })[look] || ['light', 'dark']) {
    const page = await open('waiting', SIZES[0], look, theme);
    await page.locator('.upd-log-toggle').click(); await page.locator('.upd-log-text').waitFor();
    const b = await page.locator('.upd-status .btn').boundingBox();
    const row = await page.locator('.upd-status').boundingBox();
    ok(await noScrollX(page) && b.x + b.width <= row.x + row.width + 4, `${look} ${theme}: fits a phone, the button inside its row`);
    await page.screenshot({ path: `${OUT}/updates-look-${look}-${theme}.png`, fullPage: true });
    await page.close();
  }
}

// Changes waiting in whole days (pager.js dayPages, 11 Dec): a page never cuts a day; a day bigger than a page is one page.
for (const [tag, viewport, mobile] of SIZES) {
  const noon = (back) => Math.floor(new Date(new Date().setHours(12, 0, 0, 0) - back * 86400000).getTime() / 1000);
  const days = async (counts) => {
    await setState('waiting');
    const page = await browser.newPage({ viewport, isMobile: mobile, hasTouch: mobile });
    page.errs = []; page.on('pageerror', (e) => page.errs.push(e.message));
    await page.route('**/api/v2/updates*', async (route) => {
      if (route.request().method() !== 'GET' || /\/back/.test(route.request().url())) return route.continue();
      const r = await route.fetch(), d = await r.json();
      let n = 0;
      d.plan.commits = counts.flatMap((c, day) => Array.from({ length: c }, () => ({ sha: `${(0xc0de00 + n).toString(16)}`, subject: `Change ${n + 1}`, title: `Change ${(n += 1)}`, at: noon(day) - n * 60 })));
      await route.fulfill({ response: r, json: d });
    });
    await page.goto(`${BASE}/#/settings/updates`);
    await until(async () => (await page.locator('.upd-change').count()) > 0, 15000);
    return page;
  };
  const words = (page) => page.locator('.upd-new .pager .pager-status').innerText().then((t) => t.trim());
  const titles = (page) => page.locator('.upd-change .set-name').allInnerTexts();
  // 4, 7 and 1 changes on three days: the old page of ten would cut the second.
  let page = await days([4, 7, 1]);
  ok(await words(page) === '1–4 of 12' && (await titles(page)).length === 4, `${tag}: a day that would be cut goes to the next page whole ("1–4 of 12")`);
  await page.locator('.upd-new .pager').getByRole('button', { name: 'Next page' }).click();
  ok(await until(async () => (await titles(page)).length === 8) && await words(page) === '5–12 of 12', `${tag}: the next page: two whole days ("5–12 of 12")`);
  await page.close();
  // 2, 13 and 2: the 13 is a page of its own.
  page = await days([2, 13, 2]);
  ok(await words(page) === '1–2 of 17', `${tag}: first a small day (${await words(page)})`);
  await page.locator('.upd-new .pager').getByRole('button', { name: 'Next page' }).click();
  ok(await until(async () => (await titles(page)).length === 13) && await words(page) === '3–15 of 17', `${tag}: a day of thirteen is one page, not split ("3–15 of 17")`);
  await page.locator('.upd-new .pager').getByRole('button', { name: 'Next page' }).click();
  ok(await until(async () => (await titles(page)).length === 2) && await words(page) === '16–17 of 17', `${tag}: and the last day after it`);
  await page.close();
}
await setState('current');
await browser.close();
