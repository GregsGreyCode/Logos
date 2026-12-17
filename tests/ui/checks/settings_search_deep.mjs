// Settings search finds rows inside the pages, not just the pages (3 Dec: "That's not right"). At a desktop and
// a phone: a row two levels deep (Email › Calendar events from email) and three (an agent's own page › Context window), whatever
// the case and accents, by word starts and a synonym; a result shows its path, opens its page scrolled to the row,
// highlighted for a moment. And the Email page's "Calendar events from email" switch (C6): saved as the agent's setting, then
// the agent restarted, "about a minute".
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const MAIL = { agent: 'gary', outlook_ready: true, is_admin: false, signin: null,
  mailboxes: [{ id: 'aaaa0001', kind: 'gmail', address: 'someone@mail.example', exclude: [], health: { synced: new Date().toISOString(), error: null } }],
  calendar: { agent: 'gary', person: 'gary', value: false, default: false, locked: null, pending: false, apply: { state: 'idle' } } };

for (const [n, mob] of [['desktop', false], ['phone', true]]) {
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const sent = [];
  await page.route('**/api/v2/mail', (r) => r.fulfill({ json: MAIL }));
  page.on('request', (r) => { if (['PUT', 'POST'].includes(r.method()) && r.url().includes('/api/v2/agents/')) sent.push([r.method(), new URL(r.url()).pathname, r.postData()]); });
  const tap = (loc) => (mob ? loc.tap() : loc.click());
  const hits = () => page.$$eval('.set-hit', (as) => as.filter((a) => a.offsetParent).map((a) => [a.querySelector('.set-hit-title').textContent, a.querySelector('.set-hit-path').textContent, a.getAttribute('href')]));
  const search = async (q) => {
    if ((mob && !page.url().endsWith('#/settings')) || !(await page.locator('.set-search input').count())) {
      await page.goto(`${BASE}/#/settings${mob ? '' : '/tips'}`); await page.waitForTimeout(1500);
    }
    await page.locator('.set-search input').fill(q); await page.waitForTimeout(250);
    return hits();
  };
  await page.goto(`${BASE}/#/settings${mob ? '' : '/tips'}`);
  await page.waitForSelector('.set-index a.set-skills', { timeout: 15000 }).catch(() => {});

  // Two levels: a row on a page.
  let got = await search('DÂTES from Email');
  ok(got.length && got[0][0] === 'Calendar events from email' && got[0][1] === 'Email › Calendar events from email', `${n}: a row inside a page, any case and accents, with its path (${JSON.stringify(got[0])})`);
  ok(await page.locator('.set-hits h2', { hasText: 'In the pages' }).isVisible(), `${n}: under "In the pages"`);
  await page.screenshot({ path: `${OUT}/settings-search-${n}.png` });
  got = await search('never sends');                     // Email's privacy line, over its page in no row
  ok(got.some(([t]) => t === 'Email'), `${n}: a page found by the line that stays over it (${got.map((x) => x[0]).join(' | ')})`);
  got = await search('lower some cells');                // Permissions' own line over its page
  ok(got.some(([t]) => t === 'Permissions'), `${n}: a page found by its explanation's words (${got.map((x) => x[0]).join(' | ')})`);
  got = await search('color');
  ok(got.some(([t, p]) => p.startsWith('Appearance ›') && t === 'Primary and glow'), `${n}: by a synonym (color: ${got.slice(0, 3).map((x) => x[1]).join(' | ')})`);
  got = await search('ntext');
  ok(!got.some(([t]) => t === 'Context window'), `${n}: words match at their start, not in the middle`);
  got = await search('zzqq');
  ok(got.length === 0 && await page.locator('.set-nomatch').isVisible(), `${n}: nothing found says so`);

  // Three levels: Settings › Agents › an agent › a row of its page.
  got = await search('cont win');
  const agentHit = got.find(([t, p]) => t === 'Context window' && p.startsWith("Gary's agent"));
  ok(!!agentHit && agentHit[1] === "Gary's agent › Context window" && agentHit[2] === '#/agents/gary/settings', `${n}: a row on an agent's own page, its path the agent's name (${JSON.stringify(agentHit)})`);
  ok(got.filter(([t]) => t === 'Context window').length === 2, `${n}: once for each agent one may change`);
  await tap(page.locator('.set-hit', { hasText: "Gary's agent › Context window" }));
  await page.waitForTimeout(900);
  ok(page.url().endsWith('#/agents/gary/settings'), `${n}: the result opens that page`);
  const inView = (sel) => page.$eval(sel, (e) => { const r = e.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }).catch(() => false);
  await page.waitForSelector('.window-row.st-found', { timeout: 4000 }).catch(() => {});
  ok(await page.locator('.window-row.st-found').count() === 1 && await inView('.window-row'), `${n}: scrolled to the row, and it is highlighted`);
  await page.screenshot({ path: `${OUT}/settings-search-found-agent-${n}.png` });
  await page.waitForTimeout(2900);
  ok(await page.locator('.st-found').count() === 0, `${n}: the highlight goes after a moment`);

  // Two levels, from the search to the Email page, and the switch there.
  got = await search('calendar suggestions email');
  const mailHit = got.find(([t]) => t === 'Calendar events from email');
  ok(!!mailHit, `${n}: the switch found by its words (${got.map((x) => x[1]).slice(0, 3).join(' | ')})`);
  await tap(page.locator('.set-hit', { hasText: 'Email › Calendar events from email' }));
  await page.waitForSelector('.mail-calendar.st-found', { timeout: 5000 }).catch(() => {});
  ok(page.url().endsWith('#/settings/email') && await page.locator('.mail-calendar.st-found').count() === 1 && await inView('.mail-calendar'),
    `${n}: Email opens at "Calendar events from email", highlighted`);
  await page.screenshot({ path: `${OUT}/email-dates-switch-${n}.png` });
  const sw = page.locator('#mail-calendar');
  ok(await sw.isVisible() && !(await sw.isChecked()), `${n}: a switch, off as the agent's file says`);
  await tap(page.locator('.mail-calendar label.switch'));
  await page.waitForTimeout(700);
  ok(sent.some(([m, p, b]) => m === 'PUT' && p === '/api/v2/agents/gary/settings' && b && JSON.parse(b).mail_calendar === true)
    && sent.some(([m, p]) => m === 'POST' && p === '/api/v2/agents/gary/settings/apply'), `${n}: turning it on saves it as the agent's setting, then restarts the agent (${JSON.stringify(sent)})`);
  ok(/about a minute/.test(await page.locator('.mail-cal-note').textContent()), `${n}: "applies in about a minute" (${await page.locator('.mail-cal-note').textContent()})`);
  await page.screenshot({ path: `${OUT}/email-dates-switch-on-${n}.png` });
  await page.waitForTimeout(3600);
  ok(/uses it now/.test(await page.locator('.mail-cal-note').textContent()), `${n}: and says when it is in use`);

  // Enter opens the first one found; Escape empties the search.
  if (!mob) {
    await page.goto(`${BASE}/#/settings/tips`); await page.waitForTimeout(1200);
    await page.locator('.set-search input').fill('show thinking'); await page.waitForTimeout(250);
    await page.locator('.set-search input').press('Enter'); await page.waitForTimeout(1200);
    ok(page.url().endsWith('#/settings/appearance') && await page.locator('.st-row.st-found').count() === 1, `${n}: Enter opens the first row found (${page.url()})`);
  }
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs.join(' | ')}` : ''}`);
  await ctx.close();
}
await browser.close();

// A row for one admin capability (Notifications › Logos health: Health's alert) is found only by whoever has it.
{
  const { entries, search } = await import('../../../gateway/ui/settings-search.js');
  const sections = [{ id: 'notifications', name: 'Notifications' }];
  const health = (can) => search('logos health', entries({ sections, can })).some((e) => e.title === 'Logos health');
  ok(health((c) => c === 'health'), 'Logos health is found by whoever has the health capability');
  ok(!health((c) => c === 'updates'), 'and not by anyone else, a household admin included');
  ok(!health(null), 'nor by someone who manages nothing');
  // 7 Dec review: an admin page's rows go by its capability, so a household admin with Updates finds them.
  const upd = [{ id: 'updates', name: 'Updates', admin: 'updates' }];
  ok(search('up to date', entries({ sections: upd, can: (c) => c === 'updates' })).some((e) => e.title === 'Up to date'), 'Updates rows are found by whoever has updates');
  ok(!search('up to date', entries({ sections: upd, can: () => false })).some((e) => e.title === 'Up to date'), 'and not by anyone without it');
}
