// What's new after an update (gateway/ui/whats-new.js, 1 Dec): the sheet on the first visit of the day with something
// new, not again after Got it, not while typing, a bottom sheet on a phone and a dialog on a desktop, See everything,
// Settings › What's new as a calendar of the last year (15 Dec): a square a day, darker for a busier day, a day's changes
// under it when it is picked. Made-up changes; the server's own decisions are tested in test_whats_new.py.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2];
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const GROUPS = [
  { day: '2026-12-01', label: 'Today', items: ['Lights at once: say "lights off" and they go off without waiting for the model',
    'Calendar: one bar for an event over several days; a Directions link'] },
  { day: '2026-11-30', label: 'Yesterday', items: ['Calendar: birthdays show the date of birth and age', 'Brain: one person, one page',
    'Lists widget: each list sits right under the one above it'] },
];
const HISTORY = [...GROUPS, { day: '2026-11-27', label: 'Friday 27 November', items: ['Phone: the bottom bar is yours to choose'] },
  { day: '2026-03-09', label: 'Monday 9 March', items: ['Brain: pages open faster'] }];
// A busy day: thirty lines, each with its commit for whoever manages Logos.
const BUSY = { day: '2026-11-19', label: 'Thursday 19 November', items: Array.from({ length: 30 }, (_, i) => `Lights: change number ${i + 1} of the day`),
  details: Array.from({ length: 30 }, (_, i) => ({ covers: 1, commits: [{ sha: `${i}`.padStart(7, 'a'), title: `feat(lights): step ${i + 1}`, url: '' }] })) };
HISTORY.splice(3, 0, BUSY);
const COUNTS = { '2026-11-19': 30, '2026-12-01': 40, '2026-11-30': 9, '2026-11-27': 1, '2026-03-09': 3 };
// The server's answer (gateway/whats_new.py handle_history): how busy each day was, and one day's lines (the newest's at first).
const history = (url, asked) => { const day = new URL(url).searchParams.get('day'); if (day) asked.push(day);
  return { calendar: HISTORY.map((g) => ({ day: g.day, count: COUNTS[g.day] })), groups: HISTORY.filter((g) => (day ? g.day === day : g === HISTORY[0])),
    weeks: 53, first: '2025-12-01', today: '2026-12-01', commit: 'b'.repeat(40) }; };
const cell = (page, day) => page.locator(`.wn-cell[data-day="${day}"]`);
const shown = (page) => page.locator('.wn-day-view').innerText();

async function setup(viewport, phone, look = null, prefs = {}) {
  const ctx = await browser.newContext({ viewport, ...(phone ? { isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : {}) });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const s = { show: true, posts: [], gets: 0, days: [] };
  await page.route('**/api/v2/whats-new?*', (r) => { s.gets++; return r.fulfill({ json: { show: s.show, groups: s.show ? GROUPS : [], more: 4, commit: 'b'.repeat(40), day: '2026-12-01', enabled: true, first: false } }); });
  await page.route('**/api/v2/whats-new/history?*', (r) => r.fulfill({ json: history(r.request().url(), s.days) }));
  await page.route('**/api/v2/whats-new/s*', (r) => { const p = new URL(r.request().url()).pathname; s.posts.push([p.split('/').pop(), JSON.parse(r.request().postData() || '{}')]);
    if (p.endsWith('/seen')) s.show = false; return r.fulfill({ json: { ok: true } }); });
  if (look) await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const d = await res.json(); d.look = look; d.prefs = { ...(d.prefs || {}), ...prefs }; await r.fulfill({ json: d }); });
  return { ctx, page, errs, s };
}
const panel = (page) => page.locator('.wn-panel');
// Settings › What's new: the calendar and its day come first, near the top; the "After updates" switch under them (15 Dec).
const calendarFirst = (page) => page.evaluate(() => {
  const sw = document.querySelector('.settings-body .wn-switch'), cal = document.querySelector('.settings-body .wn-page');
  if (!sw || !cal) return false;
  return cal.getBoundingClientRect().top - document.querySelector('.settings-body').getBoundingClientRect().top < 90
    && cal.getBoundingClientRect().bottom <= sw.getBoundingClientRect().top;
});

// ── a phone ──
{
  const { ctx, page, errs, s } = await setup({ width: 412, height: 915 }, true);
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(2600);
  ok(await panel(page).count() === 1 && await panel(page).isVisible(), 'phone: the first visit with something new opens What\'s new');
  const text = await panel(page).innerText();
  ok(text.includes("What's new in Logos") && /today/i.test(text) && /yesterday/i.test(text) && text.includes('and 4 more'),
    'by day, in plain words, with "and 4 more"');
  ok(!/[0-9a-f]{7,}/.test(text), 'no commit ids');
  const box = await panel(page).boundingBox();
  ok(Math.abs(box.y + box.height - 915) < 2 && box.width >= 410, `a bottom sheet the width of the phone (${Math.round(box.y)}+${Math.round(box.height)})`);
  ok(s.posts.some(([k]) => k === 'shown'), 'opening it tells the server (not again today)');
  await page.screenshot({ path: `${OUT}/whats-new-phone.png` });
  await page.getByRole('button', { name: 'Got it' }).tap(); await page.waitForTimeout(400);
  ok(await panel(page).count() === 0, 'Got it closes it');
  const seen = s.posts.find(([k]) => k === 'seen');
  ok(seen && seen[1].commit === 'b'.repeat(40), 'and marks the version shown as seen');
  await page.reload(); await page.waitForTimeout(2600);
  ok(await panel(page).count() === 0, 'not again after Got it');

  // Not while typing: it waits for the text field to let go.
  s.show = true;
  await page.evaluate(() => { location.hash = '#/settings'; }); await page.waitForTimeout(1200);
  const search = page.locator('.set-search input');
  await search.focus(); await search.type('look');
  await page.evaluate(async () => { const w = await import('/ui/whats-new.js'); await w.check(true); });
  await page.waitForTimeout(2500);
  ok(await panel(page).count() === 0, 'never while a text field has the focus');
  await search.evaluate((el) => el.blur()); await page.waitForTimeout(2200);
  ok(await panel(page).count() === 1, 'and shows once typing is over');
  await page.getByRole('button', { name: 'See everything' }).tap(); await page.waitForTimeout(1500);
  ok(page.url().endsWith('#/settings/whatsnew') && await panel(page).count() === 0, 'See everything opens Settings › What\'s new');
  const pageText = await page.locator('.settings-body').innerText();
  // The calendar: a square for each day with changes, darker for a busier one; it opens on the newest day.
  ok(await page.locator('button.wn-cell').count() === 5 && await page.locator('.wn-grid span.wn-cell').count() === 366 - 5,
    `a calendar of the last year: a square a day, the days with changes to pick (${await page.locator('button.wn-cell').count()} of ${await page.locator('.wn-grid .wn-cell').count()})`);
  const levels = await page.locator('button.wn-cell').evaluateAll((els) => Object.fromEntries(els.map((e) => [e.dataset.day, [e.dataset.level, getComputedStyle(e).backgroundColor]])));
  ok(levels['2026-12-01'][0] === '4' && levels['2026-11-27'][0] === '1' && levels['2026-11-30'][0] > levels['2026-11-27'][0]
    && new Set(Object.values(levels).map((x) => x[1])).size >= 3, `darker for a busier day (${Object.values(levels).map((x) => x[0]).join(' ')})`);
  ok(await cell(page, '2026-12-01').getAttribute('aria-pressed') === 'true' && /today/i.test(await shown(page)) && (await shown(page)).includes('lights off'),
    'it opens on the newest day, with its changes');
  ok(!pageText.includes('Phone: the bottom bar is yours to choose') && !/yesterday/i.test(pageText), 'and no long list of every day');
  const inView = await cell(page, '2026-12-01').evaluate((el) => { const r = el.getBoundingClientRect(); return r.left >= 0 && r.right <= window.innerWidth; });
  // 15 Dec: "I don't want to scroll across it": the weeks that fit, over the whole width, nothing to scroll sideways.
  const flat = await page.evaluate(() => { const g = document.querySelector('.wn-grid'), b = document.querySelector('.wn-page').getBoundingClientRect(), r = g.getBoundingClientRect();
    return [[g, g.parentElement, document.documentElement].every((e) => e.scrollWidth <= e.clientWidth + 1) && getComputedStyle(g).overflowX === 'visible', Math.round(r.left - b.left), Math.round(b.right - r.right)]; });
  ok(inView && flat[0] && flat[1] <= 1 && flat[2] <= 1, `the newest weeks are in view, the calendar as wide as the page, nothing scrolls sideways (${flat})`);
  const size = await cell(page, '2026-11-27').boundingBox();
  ok(size.width >= 22 && Math.abs(size.width - size.height) < 1, `a phone: squares a finger can hit (${Math.round(size.width)})`);
  ok(!(await cell(page, '2026-03-09').isVisible()) && await page.getByRole('button', { name: 'Later weeks' }).isDisabled(), 'the weeks before are a turn away, not squeezed in');
  await page.getByRole('button', { name: 'Earlier weeks' }).tap(); await page.waitForTimeout(200);
  ok(!(await cell(page, '2026-12-01').isVisible()) && await page.locator('.wn-grid .wn-cell:visible').count() > 60, 'Earlier weeks turns to the weeks before');
  await page.getByRole('button', { name: 'Later weeks' }).tap(); await page.waitForTimeout(200);
  ok(await cell(page, '2026-12-01').isVisible(), 'Later weeks comes back');
  const says = await cell(page, '2026-11-27').getAttribute('aria-label');      // the date in the browser's own way ("27 November", "November 27")
  ok(/Friday/.test(says) && /November/.test(says) && /\b27\b/.test(says) && says.endsWith('2026: 1 change'), `each says its day and how much changed (${says})`);
  await cell(page, '2026-11-27').tap(); await page.waitForTimeout(500);
  ok(/friday 27 november/i.test(await shown(page)) && (await shown(page)).includes('Phone: the bottom bar is yours to choose') && !(await shown(page)).includes('lights off'),
    'tapping a day shows that day\'s changes instead');
  ok(s.days.join() === '2026-11-27' && await cell(page, '2026-11-27').getAttribute('aria-pressed') === 'true' && await cell(page, '2026-12-01').getAttribute('aria-pressed') === 'false',
    `asked for once, and marked on the calendar (${s.days.join()})`);
  await page.getByRole('button', { name: 'The day with changes before this one' }).tap(); await page.waitForTimeout(500);
  await page.screenshot({ path: `${OUT}/whats-new-busy-day-phone.png` });
  await page.getByRole('button', { name: 'The day with changes before this one' }).tap(); await page.waitForTimeout(500);
  ok((await shown(page)).includes('Brain: pages open faster') && await page.getByRole('button', { name: 'The day with changes before this one' }).isDisabled(),
    'the arrow steps to the day with changes before it (months back), and stops at the oldest');
  const march = await cell(page, '2026-03-09').evaluate((el) => { const r = el.getBoundingClientRect(); return r.left >= 0 && r.right <= window.innerWidth; });
  ok(march, 'the calendar turns to its weeks');
  for (let i = 0; i < 3; i++) { await page.getByRole('button', { name: 'The day with changes after this one' }).tap(); await page.waitForTimeout(400); }
  ok(/yesterday/i.test(await shown(page)) && s.days.join() === '2026-11-27,2026-11-19,2026-03-09,2026-11-30', `and forward again; a day already read is not asked for twice (${s.days.join()})`);
  ok(pageText.includes("Show what's new after updates"), 'with the switch');
  ok(await calendarFirst(page), 'the calendar comes first, the switch under the day');
  await page.screenshot({ path: `${OUT}/whats-new-page-phone.png`, fullPage: false });
  ok(errs.length === 0, `phone: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// ── a desktop, and not over another pop-up ──
{
  const { ctx, page, errs, s } = await setup({ width: 1366, height: 860 }, false);
  s.show = false;
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(2200);
  ok(await panel(page).count() === 0, 'desktop: nothing new, nothing shown');
  s.show = true;
  await page.evaluate(async () => {
    const u = await import('/ui/util.js'); window.__d = u.dialog({ label: 'Another' }, u.h('p', {}, 'Another pop-up'));
    const w = await import('/ui/whats-new.js'); await w.check(true);
  });
  await page.waitForTimeout(2000);
  ok(await panel(page).count() === 0, 'never over another pop-up');
  await page.evaluate(() => window.__d.close()); await page.waitForTimeout(2000);
  ok(await panel(page).count() === 1, 'and shows when it closes');
  const box = await panel(page).boundingBox();
  ok(Math.abs(box.x + box.width / 2 - 683) < 4 && Math.abs(box.y + box.height / 2 - 430) < 30 && box.width <= 520, `a dialog in the middle (${Math.round(box.x)},${Math.round(box.y)} ${Math.round(box.width)}w)`);
  await page.screenshot({ path: `${OUT}/whats-new-desktop.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(await panel(page).count() === 0 && s.posts.some(([k]) => k === 'seen'), 'Escape closes it, as seen');
  await page.evaluate(() => { location.hash = '#/settings/notifications'; }); await page.waitForTimeout(1500);
  ok(await page.getByText("Show what's new after updates").count() === 0, "Settings › Notifications no longer repeats the after-updates switch (11 Dec: on What's new only)");
  await page.evaluate(() => { location.hash = '#/settings/whatsnew'; }); await page.waitForTimeout(1500);
  ok(await page.locator('.set-row[href="#/settings/whatsnew"]').count() === 1, "Settings lists What's new");
  ok(await calendarFirst(page), 'desktop: the calendar comes first, the switch under the day');
  const fit = await page.evaluate(() => { const g = document.querySelector('.wn-grid').getBoundingClientRect(), b = document.querySelector('.settings-body').getBoundingClientRect();
    const sc = document.querySelector('.wn-cal'); return [g.right <= b.right + 1, sc.scrollWidth <= sc.clientWidth + 1 && document.documentElement.scrollWidth <= window.innerWidth + 1, Math.round(document.querySelector('button.wn-cell').getBoundingClientRect().width)]; });
  ok(fit[0] && fit[1] && fit[2] >= 10, `desktop: as wide as the page, nothing to scroll (squares of ${fit[2]})`);
  // the keyboard: one Tab stop, the arrows between days with changes, Enter picks
  const stops = await page.locator('button.wn-cell').evaluateAll((els) => els.filter((e) => e.tabIndex === 0).map((e) => e.dataset.day));
  ok(stops.join() === '2026-12-01', `one stop for Tab, on the day shown (${stops.join()})`);
  await cell(page, '2026-12-01').focus(); await page.keyboard.press('ArrowLeft'); await page.keyboard.press('ArrowLeft'); await page.keyboard.press('Enter'); await page.waitForTimeout(500);
  ok((await shown(page)).includes('Phone: the bottom bar is yours to choose'), 'the arrows go between days with changes, Enter shows one');
  await page.locator('.wn-page').screenshot({ path: `${OUT}/whats-new-calendar-desktop.png` });
  const cols = await page.evaluate(() => new Set([...document.querySelectorAll('.wn-day-lines .wn-items > li')].map((l) => Math.round(l.getBoundingClientRect().left))).size);
  ok(cols === 1, `a day of a few lines: one under the other, none to the right (${cols})`);
  // A busy day stays short: its first lines, Details at the end of each line (not a row of its own), the lines one under the other.
  await cell(page, '2026-11-19').click(); await page.waitForTimeout(500);
  const rows = () => page.locator('.wn-day-lines .wn-items > li');
  ok(await rows().count() === 10 && await page.locator('.wn-all-day', { hasText: 'Show all 30' }).count() === 1 && !/30 changes/.test(await shown(page)), `a busy day opens on its first lines (${await rows().count()} of 30)`);
  const tight = await page.evaluate(() => { const lis = [...document.querySelectorAll('.wn-day-lines .wn-items > li')];
    const r = lis.map((l) => l.getBoundingClientRect()), b = lis[0].querySelector('.wn-details').getBoundingClientRect();
    return [Math.max(...r.map((x) => x.height)), new Set(r.map((x) => Math.round(x.left))).size, b.top >= r[0].top - 3 && b.bottom <= r[0].bottom + 3,
      Math.round(document.querySelector('.wn-switch').getBoundingClientRect().top)]; });
  ok(tight[0] <= 30 && tight[2], `Details sits at the end of its line (rows of ${tight[0]})`);
  ok(tight[1] === 1, `desktop: one under the other, none to the right (${tight[1]})`);
  ok(tight[3] < 860, `the switch under it is still on the screen (${tight[3]})`);
  await page.locator('.wn-page').screenshot({ path: `${OUT}/whats-new-busy-day-desktop.png` });
  await rows().first().locator('.wn-details').click(); await page.waitForTimeout(200);
  ok((await rows().first().innerText()).includes('feat(lights): step 1'), 'and still opens the commit as written');
  await page.getByRole('button', { name: 'Show all 30' }).click(); await page.waitForTimeout(200);
  ok(await rows().count() === 30 && await page.getByRole('button', { name: 'Show all 30' }).count() === 0, 'Show all 30 shows the rest');
  await page.screenshot({ path: `${OUT}/whats-new-page-desktop.png` });
  ok(errs.length === 0, `desktop: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// ── every look, and Animations off (the device's own hint changes nothing) ──
for (const [look, mode] of [['glass', 'dark'], ['hud', 'dark'], ['warm', 'light'], ['paper', 'light'], ['pop', 'light']]) {
  const { ctx: c2, page, errs } = await setup({ width: 412, height: 915 }, true, { look, mode }, { animations: 'off' });   // Animations off: shown without motion
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(2600);
  const anim = await panel(page).evaluate((el) => getComputedStyle(el).animationName).catch(() => '');
  ok(await panel(page).count() === 1 && anim === 'none', `${look}: shown, without motion with Animations off (${anim})`);
  const colours = await panel(page).evaluate((el) => { const s = getComputedStyle(el); return [s.backgroundColor, s.color]; });
  ok(colours[0] !== colours[1] && colours[0] !== 'rgba(0, 0, 0, 0)', `${look}: drawn in the look's own colours (${colours.join(' on ')})`);
  await page.screenshot({ path: `${OUT}/whats-new-${look}.png` });
  ok(errs.length === 0, `${look}: no page errors ${errs.join('|')}`);
  await c2.close();
}
await browser.close();
