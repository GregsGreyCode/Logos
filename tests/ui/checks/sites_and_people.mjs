// People in one row style, and Sites the agents may reach as one row opening its own page (28 Nov): by agent,
// a search, ten rows then "more"; a site opens its details to remove it or lift a Deny (3 Dec), and one is added in a sheet.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  page.on('pageerror', (e) => errs.push(e.message));
  const sent = [];
  page.on('request', (r) => { if (r.method() === 'POST' && r.url().includes('/network-sites/')) sent.push(`${r.url().replace(/^https?:\/\/[^/]+/, '')} ${r.postData()}`); });

  // People: rows, no table (but the admin actions, 4 Dec); the form behind a button; Sites as one row.
  await page.goto(`${BASE}/#/people`); await page.waitForTimeout(2500);
  ok(await page.locator('#view table:not(.audit-grid)').count() === 0, `${n}: People: no table`);
  const people = page.locator('section[aria-label="People"] .set-row');
  ok(await people.count() === 2 && await people.locator('.people-face').count() === 2 && await people.locator('.set-chevron').count() === 2, `${n}: each person a row: their initial, name, chevron`);
  // 9 Dec: the line is what the person is here (role, agent) and what needs you; never "@name" or "you".
  { const lines = await people.locator('.set-value').allTextContents();
    ok(lines.length === 2 && lines.every((t) => t && !/@|\byou\b/i.test(t)) && /No agent/.test(lines[0]) && /^Has not signed in yet/.test(lines[1]),
      `${n}: with a line that says their role, agent and what needs you, no username and no "you" (${lines.join(' | ')})`);
    ok(await page.locator('section[aria-label="People"] .set-group-title').count() === 0, `${n}: no second "People" heading under the page's own`); }
  ok(await page.locator('section[aria-label="Invited"] .set-row.two-line').count() === 1, `${n}: invited people in the same row style`);
  ok(!(await page.locator('form[aria-label="Add a person"]').isVisible()) && await page.getByRole('button', { name: 'Add a person' }).isVisible(), `${n}: Add a person is a button`);
  ok(await page.locator('.network-sites').count() === 0, `${n}: the sites are no longer listed in full here`);
  const sitesRow = page.locator('section[aria-label="Sites"] .set-row');
  ok(/14 allowed, 1 denied/.test(await sitesRow.textContent()), `${n}: one row sums them up`);
  if (phone) {
    ok(await page.locator('.topbar .topbar-back[href="#/settings"]').isVisible(), `${n}: a back arrow to Settings`);
    await page.screenshot({ path: `${OUT}/people-rows-${n}.png`, fullPage: true });
  } else await page.screenshot({ path: `${OUT}/people-rows-${n}.png` });

  // Sites: its own page.
  await tap(sitesRow); await page.waitForTimeout(1800);
  ok(page.url().endsWith('#/settings/sites'), `${n}: the row opens the Sites page`);
  // 3 Dec (lists one line each): a group per agent; a site opens its details, where it is taken away or a deny lifted.
  const gary = page.locator('section[data-agent="gary"]'), home = page.locator('section[data-agent="household"]');
  ok(await gary.count() === 1 && await home.count() === 1, `${n}: grouped by agent`);
  ok(/13 allowed, 1 denied/.test(await gary.locator('.st-h').textContent()), `${n}: each with its count`);
  ok(await gary.locator('.site-row').count() === 10, `${n}: ten rows, then…`);
  const more = gary.locator('.sites-more');
  ok(/4 more/.test(await gary.locator('.st-row', { has: page.locator('.sites-more') }).textContent()), `${n}: "4 more"`);
  await tap(more); await page.waitForTimeout(200);
  ok(await gary.locator('.site-row').count() === 14, `${n}: then all of them`);
  ok(/Allowed once · until/.test(await gary.locator('.site-once').textContent()) && /Denied · until/.test(await gary.locator('.site-deny').textContent()), `${n}: allowed once and denied say until when`);
  await page.locator('.sites-tools input').fill('tracker'); await page.waitForTimeout(200);
  ok(await page.locator('.site-row').count() === 1 && /tracker\.example\.net/.test(await page.locator('.site-row').textContent()), `${n}: the search finds a site`);
  await page.locator('.sites-tools input').fill(''); await page.waitForTimeout(200);
  ok(await gary.locator('button', { hasText: 'Remove' }).count() === 0, `${n}: no Remove on the page itself: one line a site`);
  if (phone) await page.screenshot({ path: `${OUT}/sites-edit-${n}.png`, fullPage: true });
  else await page.screenshot({ path: `${OUT}/sites-edit-${n}.png` });
  await tap(gary.locator('.site-row', { hasText: 'site01.example.org' }).locator('.st-open')); await page.waitForTimeout(300);
  await tap(page.locator('.pick-panel').getByRole('button', { name: /^Remove site01/ })); await page.waitForTimeout(400);
  ok(sent.some((s) => s.startsWith('/api/v2/network-sites/gary/remove') && s.includes('site01.example.org')), `${n}: Remove takes it away`);
  await tap(gary.locator('.site-deny .st-open')); await page.waitForTimeout(300);
  await tap(page.locator('.pick-panel').getByRole('button', { name: /^Lift/ })); await page.waitForTimeout(400);
  ok(sent.some((s) => s.startsWith('/api/v2/network-sites/gary/undeny') && s.includes('tracker.example.net')), `${n}: Lift ends the deny early`);
  const addSite = async (v) => {
    await tap(gary.locator('.site-add-open')); await page.waitForTimeout(300);
    const add = page.locator('.pick-panel .site-add');
    await add.locator('input').fill(v); await tap(add.getByRole('button', { name: 'Add' })); await page.waitForTimeout(400);
  };
  await addSite('https://news.example.com/today');
  ok(sent.some((s) => s.startsWith('/api/v2/network-sites/gary/add') && s.includes('"host":"news.example.com"') && s.includes('"port":443')), `${n}: Add sends the site's name alone`);
  // A refusal is said as the server says it.
  await page.route('**/network-sites/gary/add', (r) => r.fulfill({ status: 400, json: { error: 'refused', message: 'nas.local cannot be allowed: a name inside a home network.' } }));
  await addSite('nas.local');
  ok(/cannot be allowed: a name inside a home network/.test(await page.locator('.pick-panel [role=status]').last().textContent()), `${n}: a site that may not be allowed says why`);
  await tap(page.locator('.pick-panel .pick-close')); await page.waitForTimeout(300);
  const fits = await page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1);
  ok(fits, `${n}: nothing wider than the screen`);
  await page.close();
}

// Someone who is not an admin sees only their own agents' sites (the server lists those), and no Edit for others'.
{
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/network', (r) => r.fulfill({ json: { requests: [], is_admin: false, agents: [
    { name: 'household', display_name: 'Household agent', yours: true, people: ['gary', 'bela'], always: [{ host: 'weather.example.org', port: 443, by: 'bela' }], once: [], deny: [] }] } }));
  await page.goto(`${BASE}/#/settings/sites`); await page.waitForTimeout(1800);
  ok(await page.locator('section.site-agent').count() === 1 && await page.locator('.site-row').count() === 1, 'member: their one agent, its sites in view');
  await page.close();
}
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
