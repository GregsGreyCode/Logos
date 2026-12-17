// People › Add a person (F38): inviting someone, their page (what was set up, who can see what, removing,
// restoring), the admin actions, and the page the invited person opens.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const fits = (page) => page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1);

// Phone: the list, inviting someone, the link to send.
let page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
page.on('pageerror', (e) => errs.push(e.message));
// Whether the speaker knows someone's voice is on their line (it was a tab of Settings › Your voice)
await page.route('**/api/v2/voiceprint/people', (r) => r.fulfill({ json: { people: [{ username: 'bela', display_name: 'Béla', state: 'active', you: false }] } }));
await page.goto(`${BASE}/#/people`); await page.waitForTimeout(2500);
{
  const lines = await page.locator('.st-row.person-link').evaluateAll((els) => els.map((e) => [e.dataset.user, e.textContent]));
  const ann = lines.find(([u]) => u === 'bela'), rest = lines.filter(([u]) => u !== 'bela');
  ok(ann && /Speaker knows their voice/.test(ann[1]) && rest.length > 0 && rest.every(([, t]) => !/voice/i.test(t)), `a person with a voice print says so on their line, nobody else (${ann && ann[1]})`);
}
ok(await page.locator('section[aria-label="Invited"] .st-row', { hasText: 'Cléo' }).count() === 1, 'someone invited is listed under Invited');
ok(/^Until /.test(await page.locator('section[aria-label="Invited"] .st-short').first().textContent()), 'with how long their link works');
ok(/Restorable until/.test(await page.locator('section[aria-label="Removed"] .st-row', { hasText: 'Dan' }).textContent()), 'someone removed: restorable until a date');
// 10 Dec: what admins changed is its own page, a row away (the table took most of this one).
ok(await page.locator('.audit-card').count() === 0, 'the list of admin actions is not on the page itself');
await page.locator('.people-history-row a').tap(); await page.waitForTimeout(1500);
ok(page.url().endsWith('#/people/_history') && /History/.test(await page.locator('.topbar').textContent()), 'History opens it, on a page of its own');
// Admin actions on a phone (4 Dec): one line each ("Gary removed Dan"), under its day; no table; a line opens its detail.
const audit = page.locator('section.audit-card');
ok(await audit.locator('h2').count() === 0 && !/Every change an admin made/.test(await audit.textContent()), 'no second heading nor a sentence under the page\'s title');
ok(await audit.locator('.audit-phone .audit-li').count() === 7 && !(await audit.locator('.audit-grid').isVisible()), 'phone: one line each, not a table');
ok(await audit.locator('.audit-day-title').evaluateAll((e) => e.map((x) => x.textContent).slice(0, 2).join('|')) === 'Today|Yesterday', 'grouped by day: Today, Yesterday');
ok(/Gary removed Dan/.test(await audit.locator('.audit-li[data-action="person_removed"]').textContent()), 'a line reads as a sentence');
ok(/reset all accounts/.test(await audit.locator('.audit-li[data-action="setup_wipe"]').textContent()), 'the old Start again rows stay readable');
await audit.locator('.audit-li[data-action="person_invited"] .audit-item').tap(); await page.waitForTimeout(200);
ok(/Also set up.*chat, calendar, household agent/.test(await audit.locator('.audit-li[data-action="person_invited"] .audit-li-detail').textContent()), 'a line opens its detail');
await audit.locator('.audit-filter', { hasText: 'Removals' }).tap(); await page.waitForTimeout(200);
ok(await audit.locator('.audit-phone .audit-li').count() === 2, 'filter: Removals');
await audit.locator('.audit-filter', { hasText: 'Roles & passwords' }).tap(); await page.waitForTimeout(200);
ok(await audit.locator('.audit-phone .audit-li').count() === 3, 'filter: Roles & passwords');
await audit.locator('.audit-filter', { hasText: 'All' }).tap(); await page.waitForTimeout(200);
ok(await page.locator('text=Remove all accounts and start again').count() === 0 && await page.getByRole('button', { name: 'Start again' }).count() === 0,
  'no "Remove all accounts and start again" button');
await audit.screenshot({ path: `${OUT}/people-audit-phone.png` });
await page.locator('.topbar .topbar-back').tap(); await page.waitForTimeout(1500);
ok(page.url().endsWith('#/people'), 'and its back arrow returns to Household');
// Add a person: a form in a sheet (10 Dec), from its row; the link to hand over is on the page once it has closed.
const form = page.locator('.pick-panel.people-add, .people-add').first();
ok(await page.locator('.people-form').count() === 0, 'the form waits behind its row');
await page.locator('.people-add-btn').tap(); await page.waitForTimeout(400);
ok(await form.locator('.tick').count() === 4, 'chat, calendar, household and email can each be ticked');
await form.locator('#np-name').fill('Ella Martin');
ok(await form.locator('#np-user').inputValue() === 'ella', 'the username follows the name');
ok(await form.locator('input[type="password"]').count() === 0, 'no password is typed by the admin');
ok(await form.locator('p.when:not(.fs-msg):not(:empty)').count() === 0, 'the form has no paragraph of explanation');
await form.getByRole('button', { name: 'Invite' }).tap(); await page.waitForTimeout(900);
ok(await page.locator('.people-form').count() === 0, 'the sheet closes once they are invited');
const made = page.locator('.people-made');
const link = await made.locator('.invite-link').inputValue().catch(() => '');
ok(link === `${BASE}/invite#TESTTOKEN-not-a-secret`, `the link to send them, secret after # (${link})`);
// 13 Dec: made at a local address (an SSH tunnel) with no address of the install's own, it says the link works only here.
ok(await made.locator('.invite-local').isVisible() && /works only on this machine/.test(await made.locator('.invite-local').textContent()), 'a localhost link says it works only on this machine');
ok(/Ella Martin is invited/.test(await made.textContent()) && /shown only now/.test(await made.locator('.invite-box').textContent()), 'with who it is for, and that it is shown only once');
ok(await fits(page), 'nothing is wider than the phone');
await page.screenshot({ path: `${OUT}/people-phone.png`, fullPage: true });

// Their page (4 Dec: tables, as Who can see what): who they are, what was set up, who can see what, their role, removing.
await page.goto(`${BASE}/#/people/ann`); await page.waitForTimeout(1500);
ok((await page.locator('.person-page h1').textContent()) === 'Ann', 'a person has their own page');
const headCard = page.locator('section[aria-label="Who they are"]');
ok(await headCard.locator('.pp-chip', { hasText: 'Member' }).count() === 1, 'their role is a chip in the header card');
ok(/Signs in asann/.test(await headCard.textContent()) && /HouseholdHousehold/.test(await headCard.textContent()), 'with sign-in name and household');
ok(await page.locator('.pp-steps tbody tr').count() === 5, 'what was set up: a row a step');
ok(await page.locator('.pp-steps tbody tr', { hasText: 'Household agent' }).locator('.pp-failed').count() === 1, 'a step that failed is marked');
ok(await page.getByRole('button', { name: 'Run the setup again' }).count() === 1, 'and the setup can be run again');
ok(await page.locator('section[aria-label="Who can see what is theirs"] tbody tr').count() === 2, 'who can see what is theirs');
const whoSees = await page.locator('section[aria-label="Who can see what is theirs"]').textContent();
ok(/Gary: read and change/.test(whoSees) && !/read only/.test(whoSees), 'their household reads and changes their calendar (as calendar_host.py gives it)');
ok(/never another household/.test(whoSees), 'and says the household walls (behind a tap)');
await page.locator('section[aria-label="Who can see what is theirs"] summary').nth(1).tap(); await page.waitForTimeout(200);
ok(await page.locator('section[aria-label="Who can see what is theirs"] details[open]').count() === 1, 'a long sentence opens on a tap');
ok(await page.locator('section[aria-label="Who can see what is theirs"] a[href="#/settings/privacy"]').count() === 1, 'links to Settings › Who can see what');
ok(await page.locator('section[aria-label="Their agents"] tbody tr').count() === 2, 'the agents they use');
ok(await page.locator('section[aria-label="Their agents"] a[href="#/agents/ann"]').count() === 1, 'each links to the agent');
ok(await page.locator('.pp-reach tbody tr').count() === 3 && await page.locator('a[href="#/settings/permissions?agent=ann"]').count() === 1,
  'what their agent can reach: a table, linking to Permissions');
ok(await page.locator('section[aria-label="Admin actions about them"] tbody tr').count() === 4, 'the admin actions about them');
// 12 Dec: whole words, not a key ("Household_member_moved") nor a half sentence ("Sent a new invitation link for").
const said = await page.locator('section[aria-label="Admin actions about them"]').textContent();
ok(/Moved to another household/.test(said) && /Sent a new invitation link/.test(said) && !/_| for\b/.test(said),
  `the admin actions are said in whole words (${said.replace(/\s+/g, ' ').slice(0, 160)})`);
// Role and sign-in (4 Dec).
const roleBox = page.locator('section[aria-label="Role and sign-in"]');
ok(await roleBox.locator('.pp-seg-btn[aria-pressed="true"]', { hasText: 'Member' }).count() === 1, 'their role: Member is chosen');
await roleBox.getByRole('button', { name: 'Logos admin' }).tap(); await page.waitForTimeout(800);
ok(await page.locator('.pp-chip', { hasText: 'Logos admin' }).count() === 1, 'made a Logos admin: the chip says so');
await page.locator('section[aria-label="Role and sign-in"]').getByRole('button', { name: 'Member' }).tap(); await page.waitForTimeout(800);
const sw = page.locator('section[aria-label="Role and sign-in"] .pp-switch');
ok((await sw.getAttribute('aria-checked')) === 'false', 'household admin: off');
await sw.tap(); await page.waitForTimeout(800);
ok((await page.locator('section[aria-label="Role and sign-in"] .pp-switch').getAttribute('aria-checked')) === 'true'
  && await page.locator('.pp-chip', { hasText: 'Household admin' }).count() === 1, 'household admin: on, and a chip');
await page.locator('section[aria-label="Role and sign-in"] .pp-switch').tap(); await page.waitForTimeout(800);
// The install's own address (LOGOS_PUBLIC_URL), when the server gives one, is what the link starts with; no warning.
await page.route('**/password-reset', async (r) => {
  if (r.request().method() !== 'POST') return r.continue();
  const res = await r.fetch();
  return r.fulfill({ response: res, json: { ...(await res.json()), address: 'https://logos.example.org' } });
});
const resetBtn = page.locator('section[aria-label="Role and sign-in"]').getByRole('button', { name: 'Reset password' });
await resetBtn.tap(); await page.waitForTimeout(200);
ok(/signed out now/.test(await page.locator('section[aria-label="Role and sign-in"] .pp-act button.btn').textContent()), 'a reset asks a second press');
await page.locator('section[aria-label="Role and sign-in"] .pp-act button.btn').tap(); await page.waitForTimeout(900);
const resetLink = await page.locator('section[aria-label="Role and sign-in"] .invite-link').inputValue().catch(() => '');
ok(resetLink === 'https://logos.example.org/reset#RESETTOKEN-not-a-secret', `the reset link starts with the install's own address (${resetLink})`);
ok(await page.locator('section[aria-label="Role and sign-in"] .invite-local').count() === 0, 'and has no localhost warning');
ok(/A link works until/.test(await page.locator('section[aria-label="Role and sign-in"]').textContent()), 'and that a link is open');
const rm = page.locator('section[aria-label="Remove"]');
ok(/30 days/.test(await rm.textContent()), 'removing says what is kept, and for how long');
await rm.getByRole('button', { name: 'Remove Ann…' }).tap(); await page.waitForTimeout(300);
await rm.getByRole('button', { name: 'Remove them' }).tap(); await page.waitForTimeout(300);
ok(/Type “ann” first/.test(await rm.locator('.result').textContent()), 'and needs their username typed first');
ok(await fits(page), 'their page fits the phone');
await page.screenshot({ path: `${OUT}/people-person-phone.png`, fullPage: true });
await page.locator('.topbar .topbar-back').tap(); await page.waitForTimeout(1000);
ok(page.url().endsWith('#/people'), '← Household goes back');

await page.goto(`${BASE}/#/people/cleo`); await page.waitForTimeout(1500);
ok(await page.getByRole('button', { name: 'Make a new link' }).count() === 1 && await page.getByRole('button', { name: 'Cancel the invitation' }).count() === 1,
  'an open invitation: a new link, or cancel it');
await page.goto(`${BASE}/#/people/dan`); await page.waitForTimeout(1500);
ok(await page.getByRole('button', { name: 'Restore Dan' }).count() === 1, 'someone removed can be restored from their page');
await page.close();

// Desktop.
page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/#/people`); await page.waitForTimeout(2500);
await page.locator('.people-add-btn').click(); await page.waitForTimeout(400);
ok(await page.locator('.people-form #np-name').isVisible(), 'desktop: the form opens from its row');
await page.screenshot({ path: `${OUT}/people-desktop.png`, fullPage: true });
await page.keyboard.press('Escape'); await page.waitForTimeout(300);
await page.goto(`${BASE}/#/people/_history`); await page.waitForTimeout(1500);
const grid = page.locator('section.audit-card .audit-grid');
ok(await grid.isVisible() && (await grid.locator('thead th').allTextContents()).join('|') === 'When|Who|Action|About', 'desktop: admin actions are a table: When, Who, Action, About');
ok(await grid.locator('.audit-day').count() >= 3, 'desktop: rows grouped by day');
const removed = grid.locator('tr.audit-row[data-action="person_removed"]');
ok(/removed/.test(await removed.locator('td').nth(2).textContent()) && await removed.locator('a.audit-chip[href="#/people/dan"]').count() === 1,
  'desktop: the action, and who it was about as a chip to their page');
ok(/\d/.test(await grid.locator('tr.audit-row').first().locator('.audit-when').getAttribute('title')), 'desktop: the exact time on hover');
await grid.locator('tr.audit-row[data-action="update_user"]').click(); await page.waitForTimeout(200);
ok(/changed role/.test(await grid.locator('tr.audit-row[data-action="update_user"]').textContent())
  && /Role now\s*member/.test(await grid.locator('tr.audit-detail-row:not([hidden])').textContent()), 'desktop: a row opens what it changed');
await page.locator('section.audit-card').screenshot({ path: `${OUT}/people-audit-desktop.png` });
// Which household someone is in is chosen on their own page (10 Dec: it was on Settings › Households), and what the
// server could not do by itself is said there.
{ const moved = [];
  await page.route('**/api/v2/people/ann', async (r) => { if (r.request().method() !== 'GET') return r.continue(); const res = await r.fetch(); const d = await res.json();
    d.household = moved.length ? { id: 'rivers', name: 'The Rivers', admins: [] } : { id: 'household', name: 'Household', admins: [] };
    d.households = [{ id: 'household', name: 'Household' }, { id: 'rivers', name: 'The Rivers' }]; d.can = { ...d.can, household: true };
    await r.fulfill({ response: res, json: d }); });
  await page.route('**/api/v2/households/people/ann', (r) => { moved.push(r.request().postDataJSON()); return r.fulfill({ json: { households: [], outside: [], notes: ['Take their chat id out of agents/household.local.yaml by hand.'] } }); });
  await page.goto(`${BASE}/#/people/ann`); await page.waitForSelector('#pp-household'); await page.waitForTimeout(400);
  ok(await page.locator('#pp-household').inputValue() === 'household' && (await page.locator('#pp-household option').allTextContents()).join('|') === 'Household|The Rivers|No household', 'their page: the household they are in, as a choice');
  await page.locator('#pp-household').selectOption('rivers'); await page.waitForTimeout(900);
  ok(moved.length === 1 && moved[0].household === 'rivers', `picking another moves them (${JSON.stringify(moved)})`);
  ok(await page.locator('#pp-household').inputValue() === 'rivers' && /Moved to The Rivers\..*by hand/.test(await page.locator('.pp-said').textContent()), 'and the page says so, with what is left to do by hand');
  await page.unroute('**/api/v2/people/ann'); }
await page.goto(`${BASE}/#/people/ann`); await page.waitForTimeout(1500);
ok(await page.locator('.pp-steps thead th').count() === 3 && await page.locator('.pp-steps thead').isVisible(), 'desktop: the tables have their heads');
ok(await fits(page), 'desktop: their page fits');
await page.screenshot({ path: `${OUT}/people-person-desktop.png`, fullPage: true });
await page.close();

// The invited person's page.
page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/invite#GOODTOKEN`); await page.waitForTimeout(1200);
ok(!page.url().includes('#'), 'the secret leaves the address bar at once');
ok((await page.locator('#hello').textContent()) === 'Welcome, Ella', 'it greets them by name');
ok(/@ella:test/.test(await page.locator('#also').textContent()), 'and says the password is also their chat password');
await page.locator('#pw').fill('a long password'); await page.locator('#pw2').fill('a long passw0rd');
await page.locator('#go').tap(); await page.waitForTimeout(300);
ok(/not the same/.test(await page.locator('#error').textContent()), 'two different passwords are caught');
await page.locator('#pw2').fill('a long password');
await page.locator('#go').tap(); await page.waitForTimeout(800);
ok(await page.locator('#done').isVisible() && await page.locator('#steps li').count() === 2, 'then: you are in, with what was set up');
ok(await page.locator('#pw').inputValue() === '', 'and the password is cleared from the page');
ok(await fits(page), 'the invitation page fits the phone');
await page.screenshot({ path: `${OUT}/invite-phone.png`, fullPage: true });
await page.goto("about:blank"); await page.goto(`${BASE}/invite#NOTVALID`); await page.waitForTimeout(1000);
ok(await page.locator('#gone').isVisible(), 'a used or wrong link says it cannot be used');
await page.close();

// A member (4 Dec): People is whoever manages Logos alone. The list, a page and even their own page say so, and the
// screen never asks the server for /api/v2/people (it refuses members); the names other screens need come from /me/people.
page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
page.on('pageerror', (e) => errs.push(e.message));
const asked = [];
page.on('request', (r) => { if (/\/api\/v2\/people(\/|$)/.test(new URL(r.url()).pathname)) asked.push(r.url()); });
await page.route('**/api/v2/me', (r) => r.fulfill({ json: { username: 'ann', display_name: 'Ann', role: 'user', admins: ['Gary'],
  admin_capabilities: [], logos_admin: false, household_admin: [], household_capabilities: {}, prefs: {}, version: {} } }));
for (const hash of ['#/people', '#/people/gary', '#/people/ann']) {
  await page.goto('about:blank'); await page.goto(`${BASE}/${hash}`); await page.waitForTimeout(1500);
  const text = await page.locator('main, body').first().textContent();
  ok(/Only your household’s admin sees this page/.test(text) && /Ask Gary/.test(text), `member on ${hash}: only the household's admin`);
  ok(await page.locator('.people-list, .person-page .card, .people-add').count() === 0, `member on ${hash}: no list, no page`);
}
ok(asked.length === 0, `a member's screen never asks for /api/v2/people ${asked.join(' ')}`);
await page.screenshot({ path: `${OUT}/people-member-phone.png` });
await page.close();

// A household admin (4 Dec): People opens, with what the server gives them (their household's people and agents);
// no inviting, no Invited or Removed, no admin actions: those stay whoever manages Logos's.
page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('pageerror', (e) => errs.push(e.message));
await page.route('**/api/v2/me', (r) => r.fulfill({ json: { username: 'ann', display_name: 'Ann', role: 'user', admins: ['Gary'],
  admin_capabilities: [], logos_admin: false, household_admin: [{ id: 'household', name: 'Household' }],
  household_capabilities: { household: ['permissions_edit', 'sites_all', 'people_view', 'home_connectors'] }, prefs: {}, version: {} } }));
await page.route('**/api/v2/people', (r) => r.fulfill({ json: { is_admin: false, agents: [{ name: 'ann', display_name: "Ann's agent" }],
  people: [{ username: 'ann', display_name: 'Ann', is_you: true, is_admin: false, household_admin: ['Household'], agents: { ann: true } },
           { username: 'bob', display_name: 'Bob', is_you: false, is_admin: false, household_admin: [], agents: { ann: false } }] } }));
await page.goto(`${BASE}/#/people`); await page.waitForTimeout(1500);
ok(await page.locator('section[aria-label="People"] .st-row.person-link').count() === 2, 'household admin: their household\'s people');
ok(await page.locator('section[aria-label="People"] .st-row a[href="#/people/bob"]').count() === 1, 'household admin: each opens its page');
ok(await page.locator('.people-add-btn').isHidden() && await page.locator('section[aria-label="Invited"]').isHidden() && await page.locator('.people-history-row').isHidden(), 'household admin: no inviting, no history');
ok(await page.locator('.hh-card').count() === 0 && await page.locator('.hh-new-row').count() === 0, 'household admin: nothing of the household itself to change');
ok(await page.locator('nav a[href="#/people"]:visible, .side-nav a[href="#/people"]:visible').count() >= 1, 'household admin: People is in the menu');
// Their own household's Home connectors: a row of its own (they see no household card), opening that household's page.
// What the server gives a household's own admin: what is set up, never where (can_setup false).
await page.route('**/api/v2/homelab/connectors**', async (r) => { if (r.request().method() !== 'GET') return r.continue(); const res = await r.fetch(); const j = await res.json(); r.fulfill({ json: { ...j, can_setup: false } }); });
ok(await page.locator('.hh-mine .hh-permissions a').getAttribute('href').catch(() => '') === '#/settings/permissions?household=household' && await page.locator('.hh-mine .hh-sites a').getAttribute('href').catch(() => '') === '#/settings/sites?household=household', 'household admin: Permissions and Sites rows for their household');
const hcRow = page.locator('.hh-mine .hh-connectors');
ok(await hcRow.count() === 1 && await hcRow.locator('.st-open').getAttribute('href') === '#/people/_connectors/household', 'household admin: a Home connectors row for their household');
await hcRow.locator('.st-open').click(); await page.waitForSelector('.hc-host .st-row', { timeout: 8000 }).catch(() => {});
ok(await page.locator('.hc-host .empty-state').count() === 0 && await page.locator('.hc-host .st-row').count() > 0, 'household admin: it opens their household\'s connectors, not a refusal');
ok(await page.locator('.hc-host :is(.hc-open, .hc-add-btn, .hc-test, .hc-remove, .hc-more-remove)').count() === 0, 'household admin: no address, test, remove or add: setting up is whoever manages Logos\'s');
ok(await page.locator('.hc-host .hc-status').count() === 2 && await page.locator('.hc-host .hc-access').count() >= 1, 'household admin: what is set up, and each agent\'s access to choose');
await page.goto(`${BASE}/#/people/_connectors/rivers`); await page.waitForTimeout(1200);
ok(/Only an admin of this household/.test(await page.locator('.hc-host').innerText()), 'household admin: another household\'s connectors are refused');
await page.close();

// The password reset page (4 Dec).
page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/reset#GOODRESET`); await page.waitForTimeout(1200);
ok(!page.url().includes('#'), 'reset: the secret leaves the address bar at once');
ok(/Ann, choose a new password/.test(await page.locator('#hello').textContent()) && /Gary reset your password/.test(await page.locator('#by').textContent()),
  'reset: it greets them and says who reset it');
await page.locator('#pw').fill('a long password'); await page.locator('#pw2').fill('a long password');
await page.locator('#go').tap(); await page.waitForTimeout(800);
ok(await page.locator('#done').isVisible() && await page.locator('#pw').inputValue() === '', 'reset: set, and the password cleared from the page');
ok(await fits(page), 'the reset page fits the phone');
await page.goto('about:blank'); await page.goto(`${BASE}/reset#NOTVALID`); await page.waitForTimeout(1000);
ok(await page.locator('#gone').isVisible(), 'reset: a used or wrong link says it cannot be used');
await page.close();

// History in pages (11 Dec): twelve to a page with the shared pager (pager.js), centred; it was "Show all".
{ const ctx2 = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const many = await ctx2.newPage(); many.on('pageerror', (e) => errs.push(e.message));
  const now = Date.now() / 1000;
  await many.route('**/api/v2/people/audit', (r) => r.fulfill({ json: { actions: Array.from({ length: 30 }, (_, i) => ({ at: now - 600 - i * 7200,
    action: i % 3 ? 'person_invited' : 'person_removed', by: 'Gary', by_username: 'gary', about: `Guest ${i + 1}`, about_username: `guest${i + 1}`, detail: {} })) } }));
  await many.goto(`${BASE}/#/people/_history`); await many.waitForSelector('.audit-phone .audit-li');
  const card = many.locator('section.audit-card'), pg = card.locator('.pager');
  ok(await card.locator('.audit-phone .audit-li').count() === 12 && await card.getByText('Show all').count() === 0 && (await pg.locator('.pager-status').innerText()).trim() === '1–12 of 30',
    'history: twelve lines, then "1–12 of 30", no "Show all"');
  const off = await pg.evaluate((p) => { const s = p.querySelector('.pager-status').getBoundingClientRect(), b = p.parentElement.getBoundingClientRect(); return Math.abs((s.left + s.right) / 2 - (b.left + b.right) / 2); });
  ok(off <= 2, `history: the pager is centred (${off.toFixed(1)} px off)`);
  await many.screenshot({ path: `${OUT}/people-audit-pager-phone.png`, fullPage: true });
  await pg.getByRole('button', { name: 'Older' }).tap(); await pg.getByRole('button', { name: 'Older' }).tap(); await many.waitForTimeout(200);
  ok(await card.locator('.audit-phone .audit-li').count() === 6 && (await pg.locator('.pager-status').innerText()).trim() === '25–30 of 30' && await pg.getByRole('button', { name: 'Older' }).isDisabled(),
    'history: Older twice, the last six, Older off');
  await card.locator('.audit-filter', { hasText: 'Removals' }).tap(); await many.waitForTimeout(200);
  ok(await card.locator('.audit-phone .audit-li').count() === 10 && await pg.isHidden(), 'history: a filter starts from its first page; ten fit, no pager');
  await ctx2.close(); }

// History past a hundred (11 Dec): the server gives a hundred a time; Older asks for the next hundred when it gets there.
{ const ctx3 = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const deep = await ctx3.newPage(); deep.on('pageerror', (e) => errs.push(e.message));
  const now = Date.now() / 1000, asked = [];
  await deep.route('**/api/v2/people/audit*', (r) => {
    const off = Number(new URL(r.request().url()).searchParams.get('offset') || 0); asked.push(off);
    r.fulfill({ json: { total: 130, offset: off, actions: Array.from({ length: Math.min(100, 130 - off) }, (_, i) => ({ at: now - 600 - (off + i) * 60,
      action: 'person_invited', by: 'Gary', by_username: 'gary', about: `Guest ${off + i + 1}`, about_username: `guest${off + i + 1}`, detail: {} })) } });
  });
  await deep.goto(`${BASE}/#/people/_history`); await deep.waitForSelector('.audit-phone .audit-li');
  const card = deep.locator('section.audit-card'), pg = card.locator('.pager');
  ok((await pg.locator('.pager-status').innerText()).trim() === '1–12 of 130' && asked.length === 1, `deep history: "1–12 of 130" from one request (${asked})`);
  for (let i = 0; i < 8; i += 1) await pg.getByRole('button', { name: 'Older' }).tap();
  await deep.waitForTimeout(300);
  ok((await pg.locator('.pager-status').innerText()).trim() === '97–108 of 130' && asked.length === 2 && asked[1] === 100,
    `deep history: past the first hundred a second request asks from 100 (${asked}; ${(await pg.locator('.pager-status').innerText()).trim()})`);
  ok((await card.locator('.audit-phone .audit-li').first().innerText()).includes('Guest 97') && await pg.getByRole('button', { name: 'Older' }).isEnabled(), 'deep history: entry 101 and later are reachable');
  await pg.getByRole('button', { name: 'Older' }).tap(); await pg.getByRole('button', { name: 'Older' }).tap(); await deep.waitForTimeout(300);
  ok((await pg.locator('.pager-status').innerText()).trim() === '121–130 of 130' && await pg.getByRole('button', { name: 'Older' }).isDisabled() && asked.length === 2,
    'deep history: the last ten, Older off, no more requests');
  await ctx3.close(); }

ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
