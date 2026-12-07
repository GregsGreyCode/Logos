// Settings › Households (F50): an admin-only row; its page lists each household with its agent and people;
// Add household (a name, in a sheet) makes an empty one ("No household agent yet"); a person is moved with the choice
// on their row (a dropdown on a desktop, a sheet on a phone: the same rows as every Settings page, 3 Dec);
// an empty household without an agent can be deleted; someone who does not manage Logos sees no row.
// Household admins (docs/roles.md): a "Household admin" switch under each person in a household saves at once, the
// person's row then says so; moving them out ends it.
// Made-up names. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

function fakeServer() {
  const s = {
    households: [{ id: 'household', name: 'Household', first: true, agent: 'household', agent_name: 'Household agent', agent_state: 'running',
      addons: { house: true, lists: true, voice: true, email: true, drafts: true, widgets: true }, lists_mode: 'live', members: [{ username: 'alex', display_name: 'Alex' }, { username: 'sam', display_name: 'Sam' }] }],
    outside: [{ username: 'kim', display_name: 'Kim' }], calls: [],
  };
  const ADDONS = [['house', 'Home Assistant: lights and scenes', 'Needs its own Home Assistant: not possible yet for another household.'],
    ['lists', 'Shared lists', ''], ['voice', 'House speaker and voice', 'Needs its own speaker: not possible yet for another household.'],
    ['email', 'Email for its people’s agents', ''], ['drafts', 'Calendar drafts from email', ''], ['widgets', 'Home widgets', '']]
    .map(([id, label, first_only]) => ({ id, label, first_only }));
  // ``broken`` (7 Dec): the households file cannot be read: nothing is listed, the server's words say why.
  const out = () => ({ walls: true, saved: true, addons: ADDONS, households: s.broken ? [] : s.households, outside: s.broken ? [] : s.outside, broken: s.broken || '' });
  const everyone = () => [...s.households.flatMap((x) => x.members), ...s.outside];
  s.handle = (r) => {
    const req = r.request(); const m = req.method(); const url = new URL(req.url());
    const body = req.postData() ? JSON.parse(req.postData()) : null;
    s.calls.push([m, url.pathname, body]);
    if (m === 'POST' && url.pathname.endsWith('/agent')) {
      const x = s.households.find((y) => url.pathname.includes(`/${y.id}/`));
      Object.assign(x, { agent_state: 'setting_up', setup: [{ id: 'definition', label: 'Its definition', state: 'ok', detail: 'Written outside the repo' },
        { id: 'room', label: 'The household’s group chat', state: 'running', detail: '' }, { id: 'agent', label: 'The household agent', state: 'waiting', detail: '' }] });
      s.agentCalls = (s.agentCalls || 0) + 1;
      return r.fulfill({ status: 202, json: { ok: true, agent: `household-${x.id}` } });
    }
    if (m === 'POST') {
      if (s.households.some((x) => x.name.toLowerCase() === body.name.toLowerCase())) return r.fulfill({ status: 400, json: { message: `There is already a household called ${body.name}.` } });
      s.households.push({ id: 'rivers', name: body.name, first: false, agent: null, agent_name: '', agent_state: 'none', addons: { house: false, lists: true, voice: false, email: true, drafts: true, widgets: true }, lists_mode: 'prepared', members: [] });
      return r.fulfill({ status: 201, json: { id: 'rivers', ...out() } });
    }
    const adm = url.pathname.match(/\/households\/([^/]+)\/admins\/(.+)$/);
    if (m === 'PUT' && adm) {
      const p = s.households.find((x) => x.id === adm[1]).members.find((y) => y.username === adm[2]);
      p.household_admin = body.on;
      return r.fulfill({ json: out() });
    }
    const move = url.pathname.match(/\/people\/(.+)$/);
    if (m === 'PUT' && move) {
      const p = everyone().find((x) => x.username === move[1]);
      p.household_admin = false;                        // leaving a household ends being its admin
      for (const x of s.households) x.members = x.members.filter((y) => y.username !== p.username);
      s.outside = s.outside.filter((y) => y.username !== p.username);
      if (body.household) s.households.find((x) => x.id === body.household).members.push(p); else s.outside.push(p);
      return r.fulfill({ json: { ...out(), notes: s.notes || [] } });
    }
    if (m === 'PATCH' && body.addons) {
      const x = s.households.find((y) => url.pathname.endsWith(`/${y.id}`));
      Object.assign(x.addons, body.addons);
      x.lists_mode = !x.addons.lists ? 'off' : x.addons.house ? 'live' : 'prepared';
      return r.fulfill({ json: out() });
    }
    if (m === 'DELETE') { s.households = s.households.filter((x) => !url.pathname.endsWith(`/${x.id}`)); return r.fulfill({ json: out() }); }
    return r.fulfill({ json: out() });
  };
  return s;
}

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const s = fakeServer();
  // Move someone: the dropdown on a desktop, the sheet of choices on a phone.
  const move = async (user, label) => {
    const row = page.locator(`.hh-person[data-user="${user}"]`);
    if (!phone) { await row.locator('select').selectOption({ label }); return; }
    await tap(row.locator('.st-pick')); await page.waitForTimeout(250);
    await tap(page.locator('.pick-panel .st-option').filter({ has: page.locator('strong', { hasText: new RegExp(`^${label}$`) }) })); await page.waitForTimeout(100);
  };
  const addHousehold = async (name) => {
    await tap(page.locator('.hh-add')); await page.waitForTimeout(250);
    await page.locator('#hh-new-name').fill(name);
    await tap(page.locator('form.hh-new button[type="submit"]')); await page.waitForTimeout(500);
  };
  await page.route('**/api/v2/households**', s.handle);

  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const row = page.locator('a.set-row[href="#/settings/households"]');
  ok(await row.count() === 1 && /Households/.test(await row.textContent()), `${n}: a Households row in Settings, under Logos`);
  ok(/1 household/.test(await row.locator('.set-value').textContent()), `${n}: it says how many`);
  await tap(row); await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/settings/households'), `${n}: the row opens its page`);
  const first = page.locator('.hh-card[data-household="household"]');
  ok(/Household agent · Running/.test(await first.locator('.hh-agent').textContent()), `${n}: the household's agent and whether it runs`);
  ok(await first.locator('.hh-person').count() === 2, `${n}: its people listed`);
  ok(/Not in a household/.test(await page.locator('.hh-outside').textContent()) && /Kim/.test(await page.locator('.hh-outside').textContent()), `${n}: who is in none`);
  if (phone) ok(await page.locator('.topbar .topbar-back[href="#/settings"]').isVisible(), `${n}: a back arrow to Settings`);
  const box = await page.locator('.hh-move').first().boundingBox();
  ok(box && box.height >= (phone ? 44 : 36), `${n}: the move picker is a ${phone ? 44 : 36} px target`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/households-${n}.png`, fullPage: phone });

  // A new household.
  await addHousehold('The Rivers');
  const rivers = page.locator('.hh-card[data-household="rivers"]');
  ok(await rivers.count() === 1 && /No household agent yet/.test(await rivers.textContent()), `${n}: Add household makes an empty one with no agent yet`);
  ok(/No one yet/.test(await rivers.textContent()), `${n}: and says no one is in it`);
  await addHousehold('the rivers');
  ok(/already a household called/.test(await page.locator('.hh-page > [role="status"]').textContent())
    && /already a household called/.test(await page.locator('form.hh-new [role="status"]').textContent()), `${n}: the same name twice is refused, with why`);
  await tap(page.locator('form.hh-new button', { hasText: 'Cancel' })); await page.waitForTimeout(300);
  ok(await page.locator('.fs-discard').count() === 1, `${n}: Cancel with a name typed asks before it is lost`);
  await tap(page.locator('.fs-discard button', { hasText: 'Discard' })); await page.waitForTimeout(300);

  // Move people.
  await move('kim', 'The Rivers'); await page.waitForTimeout(500);
  await move('sam', 'The Rivers'); await page.waitForTimeout(500);
  ok(s.calls.some(([m, p, b]) => m === 'PUT' && p.endsWith('/people/sam') && b.household === 'rivers'), `${n}: the picker moves them`);
  ok(await rivers.locator('.hh-person').count() === 2 && await first.locator('.hh-person').count() === 1, `${n}: and the page shows them in their new household`);
  ok(/Sam moved to The Rivers/.test(await page.locator('.hh-page > [role="status"]').textContent()), `${n}: it says what happened`);
  // What the server could not do by itself comes after it (7 Dec: a chat id written by hand it cannot tell is theirs).
  s.notes = ['Sam’s Matrix ID could not be found in the allowed users of Household agent, so it may still answer them: take it out by hand in agents/household.local.yaml (matrix: allowed_users), then start that agent again.'];
  await move('sam', 'Household'); await page.waitForTimeout(500);
  ok(/Sam moved to Household\..*could not be found in the allowed users.*household\.local\.yaml/.test(await page.locator('.hh-page > [role="status"]').textContent()), `${n}: and what is left to do by hand`);
  s.notes = [];
  await move('sam', 'The Rivers'); await page.waitForTimeout(500);
  ok(await page.locator('.hh-outside').count() === 0, `${n}: no "Not in a household" when everyone is in one`);
  ok(await first.locator('.hh-setup').count() === 0, `${n}: the first household's agent is not set up from here`);
  await page.screenshot({ path: `${OUT}/households-moved-${n}.png`, fullPage: phone });

  // Household admins: a switch under each person, saved at once.
  const samAdmin = rivers.locator('.hh-admin[data-user="sam"]');
  ok(await samAdmin.count() === 1 && /Household admin/.test(await samAdmin.textContent()) && !(await samAdmin.locator('input').isChecked()),
    `${n}: a "Household admin" switch under each person, off`);
  ok(await first.locator('.hh-admin').count() === await first.locator('.hh-person').count(), `${n}: one for each person in a household`);
  ok(await page.locator('.hh-outside .hh-admin').count() === 0, `${n}: none for someone in no household`);
  const adminBox = await samAdmin.boundingBox();
  ok(adminBox && adminBox.height >= 44, `${n}: the switch's row is a 44 px target`);
  await tap(samAdmin.locator('.switch')); await page.waitForTimeout(500);
  ok(s.calls.some(([m, p, b]) => m === 'PUT' && p.endsWith('/households/rivers/admins/sam') && b.on === true), `${n}: the switch saves it`);
  ok(await rivers.locator('.hh-admin[data-user="sam"] input').isChecked()
    && /household admin/.test(await rivers.locator('.hh-person[data-user="sam"]').textContent()), `${n}: the switch is on and the person's row says so`);
  ok(/Sam now manages the agents and permissions of The Rivers/.test(await page.locator('.hh-page > [role="status"]').textContent()), `${n}: it says what it means`);
  await page.screenshot({ path: `${OUT}/households-admin-${n}.png`, fullPage: phone });
  await tap(rivers.locator('.hh-admin[data-user="sam"] .switch')); await page.waitForTimeout(500);
  ok(s.calls.some(([m, p, b]) => m === 'PUT' && p.endsWith('/households/rivers/admins/sam') && b.on === false)
    && !(await rivers.locator('.hh-admin[data-user="sam"] input').isChecked()), `${n}: and off again`);

  // Phase 2: set up the new household's agent; the steps show while it works.
  const setupBtn = rivers.locator('.hh-setup');
  ok(/Set up this household’s agent/.test(await setupBtn.getAttribute('aria-label')), `${n}: a new household offers to set up its agent`);
  ok((await setupBtn.boundingBox()).height >= 36, `${n}: a 36 px target (a small button on its row)`);
  await tap(setupBtn); await page.waitForTimeout(900);
  ok(s.agentCalls === 1, `${n}: it asks for the agent once`);
  ok(await rivers.locator('.hh-step').count() === 3 && /Working…/.test(await rivers.locator('.hh-steps').textContent()), `${n}: the steps show while it is set up`);
  ok(await rivers.locator('.hh-setup').count() === 0 && !/No household agent yet/.test(await rivers.textContent()), `${n}: no second button while it works`);
  await page.screenshot({ path: `${OUT}/households-agent-${n}.png`, fullPage: phone });

  // Phase 4: add-ons. The first household has them all; another cannot have Home Assistant or the speaker yet.
  ok(await first.locator('.hh-addon input:checked').count() === 6, `${n}: the first household has every add-on`);
  ok(await rivers.locator('.hh-addon[data-addon="house"] input').isDisabled()
    && /Needs its own Home Assistant/.test(await rivers.locator('.hh-addon[data-addon="house"]').textContent()), `${n}: another household cannot switch Home Assistant on, and says why`);
  ok(/kept by Logos/.test(await rivers.locator('.hh-lists-mode').textContent()), `${n}: its lists are prepared (kept by Logos)`);
  const trackBox = await rivers.locator('.hh-addon[data-addon="lists"]').boundingBox();
  ok(trackBox && trackBox.height >= 44, `${n}: each add-on row is a 44 px target`);
  await tap(rivers.locator('.hh-addon[data-addon="lists"] .switch')); await page.waitForTimeout(500);
  ok(s.calls.some(([m, p, b]) => m === 'PATCH' && p.endsWith('/rivers') && b.addons && b.addons.lists === false), `${n}: a switch saves that add-on`);
  ok(await rivers.locator('.hh-lists-mode').count() === 0 && /Its agents restart/.test(await page.locator('.hh-page > [role="status"]').textContent()), `${n}: and says what happens`);
  await page.screenshot({ path: `${OUT}/households-addons-${n}.png`, fullPage: phone });
  Object.assign(s.households[1], { agent_state: 'none', setup: [] });   // as if it never happened, for the rest

  // Delete: only an empty household without an agent.
  ok(await first.locator('button', { hasText: 'Delete' }).count() === 0 && await rivers.locator('button', { hasText: 'Delete' }).count() === 0, `${n}: no Delete on a household with people`);
  await move('kim', 'No household'); await page.waitForTimeout(400);
  await move('sam', 'Household'); await page.waitForTimeout(400);
  await tap(rivers.locator('button', { hasText: 'Delete' })); await page.waitForTimeout(300);
  await tap(page.locator('.ask-panel button[type="submit"]')); await page.waitForTimeout(500);
  ok(await page.locator('.hh-card[data-household="rivers"]').count() === 0, `${n}: an empty one can be deleted`);

  // The households file cannot be read (7 Dec): the page says so in the server's words and offers no change.
  s.broken = 'The households file cannot be read, so nothing was changed and nobody sees across households until it is put right: mend /home/x/.logos/people/households.json by hand, or put back the copy kept beside it (households.json.bak).';
  await page.reload(); await page.waitForSelector('.hh-broken', { timeout: 10000 }); await page.waitForTimeout(300);
  ok(/cannot be read.*households\.json\.bak/.test(await page.locator('.hh-broken').textContent()) && await page.locator('.hh-broken').getAttribute('role') === 'alert', `${n}: a file that cannot be read is said, with where its copy is`);
  ok(await page.locator('.hh-card').count() === 0 && await page.locator('.empty-state').count() === 0, `${n}: nothing is listed, and not as "no households"`);
  ok(!(await page.locator('.hh-add').isVisible()), `${n}: and no change is offered`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), `${n}: the long path does not widen the page`);
  await page.screenshot({ path: `${OUT}/households-broken-${n}.png`, fullPage: phone });
  s.broken = '';
  await page.reload(); await page.waitForSelector('.hh-card', { timeout: 10000 });
  ok(await page.locator('.hh-broken').count() === 0 && await page.locator('.hh-add').isVisible(), `${n}: mended, the page is as before`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}

// Someone who does not manage Logos: no row, and the page is not theirs.
const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
await page.route('**/api/v2/me', (r) => r.fulfill({ json: { username: 'sam', display_name: 'Sam', role: 'user', admins: ['Alex'], prefs: {}, version: {} } }));
await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1500);
ok(await page.locator('a.set-row[href="#/settings/households"]').count() === 0, 'member: no Households row');
await page.close();
await browser.close();
