// The households on the Household page (F50; 10 Dec: they were a page of their own in Settings, and People another):
// each household lists its people (a row each, opening the person's page) and then itself: its name, its agent, its
// add-ons; Add household (a name, in a sheet) makes an empty one ("No household agent yet"); an empty household
// without an agent can be deleted. Which household a person is in, and whether they are its admin, are on the
// person's own page (people_admin.mjs). Someone who does not manage Logos is refused the page.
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
  // Someone is moved on their own page; here, as the server would have it afterwards.
  const move = async (user, label) => {
    const hid = label === 'No household' ? '' : s.households.find((x) => x.name === label).id;
    await page.evaluate(([u, h]) => fetch(`/api/v2/households/people/${u}`, { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ household: h }) }), [user, hid]);
    await page.reload(); await page.waitForSelector('.hh-card', { state: 'attached' }); await page.waitForTimeout(300);
  };
  const addHousehold = async (name) => {
    // With several households New household is in their list (on a phone: back to the list first).
    if (await page.locator('.hh-back').isVisible().catch(() => false)) { await tap(page.locator('.hh-back')); await page.waitForTimeout(150); }
    await tap(await page.locator('.hh-rail-new').count() ? page.locator('.hh-rail-new') : page.locator('.hh-add')); await page.waitForTimeout(250);
    await page.locator('#hh-new-name').fill(name);
    await tap(page.locator('form.hh-new button[type="submit"]')); await page.waitForTimeout(500);
  };
  await page.route('**/api/v2/households**', s.handle);
  // Who may use which agent (the people list says): Alex and Sam each their own, both the household's.
  const person = (u, name, own) => ({ username: u, display_name: name, is_admin: u === 'alex', is_you: false, household_admin: [], signed_in_before: true,
    agents: { household: u !== 'kim', 'alex-agent': own === 'alex-agent', 'sam-agent': own === 'sam-agent' } });
  await page.route(/\/api\/v2\/people$/, (r) => r.fulfill({ json: { is_admin: true, invited: [], removed: [],
    people: [person('alex', 'Alex', 'alex-agent'), person('sam', 'Sam', 'sam-agent'), person('kim', 'Kim', '')],
    agents: [{ name: 'alex-agent', display_name: 'Alex’s agent' }, { name: 'household', display_name: 'Household agent' }, { name: 'sam-agent', display_name: 'Sam’s agent' }] } }));

  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  ok(await page.locator('a.set-row[href="#/settings/households"]').count() === 0, `${n}: no Households row in Settings any more`);
  await page.goto(`${BASE}/#/settings/households`); await page.waitForSelector('.hh-card'); await page.waitForTimeout(600);
  ok(page.url().endsWith('#/people'), `${n}: an old link to it opens the Household page`);
  ok(/Household/.test(await page.locator(phone ? '.topbar' : '.people-page h1').first().textContent()), `${n}: the page is called Household`);
  const first = page.locator('.hh-card[data-household="household"]'), firstPeople = page.locator('.hh-people[data-household="household"]');
  ok(/Household agent · Running/.test(await first.locator('.hh-agent').textContent()), `${n}: the household's agent and whether it runs`);
  ok(await firstPeople.locator('.person-link').count() === 2 && (await firstPeople.locator('.person-link a').first().getAttribute('href')) === '#/people/alex', `${n}: its people listed, each opening their page`);
  ok(await firstPeople.locator('select, .st-pick, .switch').count() === 0, `${n}: nothing is changed about a person from the list`);
  const firstAgents = page.locator('.hh-agents[data-household="household"]');
  const links = await firstAgents.locator('.hh-agent-link a, a.hh-agent-link').evaluateAll((as) => as.map((x) => x.getAttribute('href')));
  ok(await firstAgents.locator('.hh-agent-link').count() === 3 && links.includes('#/agents/household/settings') && links.includes('#/agents/alex-agent/settings'),
    `${n}: the household's agents listed, its own and its people's, each opening its settings (${links})`);
  const pb = await firstPeople.boundingBox(), ab = await firstAgents.boundingBox(), cb = await first.boundingBox();
  ok(pb && ab && cb && pb.y < ab.y && (phone ? ab.y < cb.y : true), `${n}: agents after the people`);
  ok(/Not in a household/.test(await page.locator('.hh-outside').textContent()) && /Kim/.test(await page.locator('.hh-outside').textContent()), `${n}: who is in none`);
  ok(await page.locator('.people-list').isHidden(), `${n}: nobody is listed twice`);
  if (phone) ok(await page.locator('.topbar .topbar-back[href="#/settings"]').isVisible(), `${n}: a back arrow to Settings`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/households-${n}.png`, fullPage: phone });

  // A new household. With two the page is a list of them and the chosen one's detail: pick() shows a household
  // (on a phone the list is the page, so it goes back to the list first).
  const pick = async (id) => {
    if (await page.locator('.hh-back').isVisible().catch(() => false)) { await tap(page.locator('.hh-back')); await page.waitForTimeout(150); }
    await tap(page.locator(`.hh-pick[data-household="${id}"]`)); await page.waitForTimeout(250);
  };
  await addHousehold('The Rivers');
  const rivers = page.locator('.hh-card[data-household="rivers"]');
  ok(await rivers.count() === 1 && /No household agent yet/.test(await rivers.textContent()), `${n}: Add household makes an empty one with no agent yet`);
  const riversPeople = page.locator('.hh-people[data-household="rivers"]');
  ok(/No one yet/.test(await riversPeople.textContent()), `${n}: and says no one is in it`);
  ok((phone || /^Households/.test(await page.locator('.people-page h1').textContent())) && await page.locator('.hh-detail-h').textContent() === 'The Rivers' && await riversPeople.locator('.st-h').textContent() === 'People', `${n}: with two, the page is Households; the new one is shown, its groups plainly named`);
  ok(await page.locator('.hh-pick').count() === 2 && await page.locator('.hh-card').count() === 1 && await page.locator('.hh-people[data-household]').count() === 1, `${n}: a card per household in the list, one household's detail at a time`);
  { const t = await page.locator('.hh-pick[data-household="rivers"]').textContent(), f = await page.locator('.hh-pick[data-household="household"]').textContent();
    ok(/No one yet/.test(t) && /No household agent yet/.test(t) && /\d of \d add-ons on/.test(t) && /2 people/.test(f) && /Household agent · Running/.test(f), `${n}: each card says who is in it, its agent and its add-ons (${f} | ${t})`);
    ok(await page.locator('.hh-pick[data-household="rivers"] .attention').count() === 1 && await page.locator('.hh-pick[data-household="household"] .attention').count() === 0, `${n}: what a household still needs stands out on its card`); }
  if (phone) {
    ok(await page.locator('.hh-rail').isHidden() && await page.locator('.hh-back').isVisible(), `${n}: a household open, the list gives way to it, with a way back`);
    await tap(page.locator('.hh-back')); await page.waitForTimeout(200);
    ok(await page.locator('.hh-rail').isVisible() && await page.locator('.hh-detail').isHidden(), `${n}: back shows the list alone`);
    await page.screenshot({ path: `${OUT}/households-list-${n}.png`, fullPage: true });
    await pick('rivers');
  } else {
    const r = await page.locator('.hh-rail').boundingBox(), dt = await page.locator('.hh-detail').boundingBox();
    ok(r && dt && r.x + r.width <= dt.x && Math.abs(r.y - dt.y) < 8 && dt.width >= 2 * r.width, `${n}: the list on the left, the household beside it with most of the width (${Math.round(r.width)} and ${Math.round(dt.width)} px)`);
    ok(await page.locator('.hh-pick[data-household="rivers"]').getAttribute('aria-current') === 'true', `${n}: the shown household is marked in the list`);
  }
  await page.screenshot({ path: `${OUT}/households-two-${n}.png`, fullPage: phone });
  ok(await page.locator('.hh-new-row').isHidden() && await page.locator('.hh-rail-new').count() === 1, `${n}: New household is offered once, in the list`);
  await addHousehold('the rivers');
  ok(/already a household called/.test(await page.locator('.hh-msg').textContent())
    && /already a household called/.test(await page.locator('form.hh-new [role="status"]').textContent()), `${n}: the same name twice is refused, with why`);
  await tap(page.locator('form.hh-new button', { hasText: 'Cancel' })); await page.waitForTimeout(300);
  ok(await page.locator('.fs-discard').count() === 1, `${n}: Cancel with a name typed asks before it is lost`);
  await tap(page.locator('.fs-discard button', { hasText: 'Discard' })); await page.waitForTimeout(300);
  await pick('rivers');

  // People moved (on their own pages) are listed in their new household.
  await move('kim', 'The Rivers');
  await move('sam', 'The Rivers');
  ok(await page.locator('.hh-detail-h').textContent() === 'The Rivers', `${n}: the household shown stays the one shown when the page is opened again`);
  const twoThere = await riversPeople.locator('.person-link').count() === 2 && await page.locator('.hh-agents[data-household="rivers"] a[href="#/agents/household/settings"]').count() === 0;
  await pick('household');
  ok(twoThere && await firstPeople.locator('.person-link').count() === 1, `${n}: the page shows people in the household they are in`);
  ok(await page.locator('.hh-agents[data-household="household"] .hh-agent-link').count() <= 3 && twoThere,
    `${n}: another household's own agent is not listed under this one`);
  ok(await page.locator('.hh-outside').count() === 0, `${n}: no "Not in a household" when everyone is in one`);
  ok(await first.locator('.hh-setup').count() === 0, `${n}: the first household's agent is not set up from here`);
  await page.screenshot({ path: `${OUT}/households-moved-${n}.png`, fullPage: phone });

  // Phase 2: set up the new household's agent; the steps show while it works.
  await pick('rivers');
  const setupBtn = rivers.locator('.hh-setup');
  ok(/Set up this household’s agent/.test(await setupBtn.getAttribute('aria-label')), `${n}: a new household offers to set up its agent`);
  ok((await setupBtn.boundingBox()).height >= 36, `${n}: a 36 px target (a small button on its row)`);
  await tap(setupBtn); await page.waitForTimeout(900);
  ok(s.agentCalls === 1, `${n}: it asks for the agent once`);
  ok(await rivers.locator('.hh-step').count() === 3 && /Working…/.test(await rivers.locator('.hh-steps').textContent()), `${n}: the steps show while it is set up`);
  ok(await rivers.locator('.hh-setup').count() === 0 && !/No household agent yet/.test(await rivers.textContent()), `${n}: no second button while it works`);
  await page.screenshot({ path: `${OUT}/households-agent-${n}.png`, fullPage: phone });

  // Phase 4: add-ons. The first household has them all; another cannot have Home Assistant or the speaker yet.
  await pick('household');
  ok(await first.locator('.hh-addon input:checked').count() === 6 && await first.locator('.hh-addons .st-fold').count() === 0, `${n}: the first household has every add-on, none folded away`);
  await pick('rivers');
  ok(await rivers.locator('.hh-addons .st-list > .hh-addon').first().isVisible() && await rivers.locator('.hh-addon[data-addon="house"]').isHidden()
    && /Not available here yet \(2\)/.test(await rivers.locator('.hh-addons .st-fold').textContent()), `${n}: the add-ons another household cannot have yet are folded away, counted`);
  await tap(rivers.locator('.hh-addons .st-fold')); await page.waitForTimeout(200);
  ok(await rivers.locator('.hh-addon[data-addon="house"] input').isDisabled()
    && /Needs its own Home Assistant/.test(await rivers.locator('.hh-addon[data-addon="house"]').textContent()), `${n}: another household cannot switch Home Assistant on, and says why`);
  ok(/kept by Logos/.test(await rivers.locator('.hh-lists-mode').textContent()), `${n}: its lists are prepared (kept by Logos)`);
  const trackBox = await rivers.locator('.hh-addon[data-addon="lists"]').boundingBox();
  ok(trackBox && trackBox.height >= 44, `${n}: each add-on row is a 44 px target`);
  await tap(rivers.locator('.hh-addon[data-addon="lists"] .switch')); await page.waitForTimeout(500);
  ok(s.calls.some(([m, p, b]) => m === 'PATCH' && p.endsWith('/rivers') && b.addons && b.addons.lists === false), `${n}: a switch saves that add-on`);
  ok(await rivers.locator('.hh-lists-mode').count() === 0 && /Its agents restart/.test(await page.locator('.hh-msg').textContent()), `${n}: and says what happens`);
  await page.screenshot({ path: `${OUT}/households-addons-${n}.png`, fullPage: phone });
  Object.assign(s.households[1], { agent_state: 'none', setup: [] });   // as if it never happened, for the rest

  // Delete: only an empty household without an agent.
  const noDelete = await rivers.locator('button', { hasText: 'Delete' }).count() === 0;
  await pick('household');
  ok(await first.locator('button', { hasText: 'Delete' }).count() === 0 && noDelete, `${n}: no Delete on a household with people`);
  await move('kim', 'No household');
  await move('sam', 'Household');
  await pick('rivers');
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
  // 13 Dec, clean install: the first household on a Logos without Home Assistant says that, not "another household".
  Object.assign(s.households[0], { addons: { ...s.households[0].addons, house: false }, blocked: { house: 'Home Assistant is not set up on this Logos: docs/house.md.' } });
  await page.reload(); await page.waitForSelector('.hh-card', { timeout: 10000 }); await page.waitForTimeout(300);
  const noHa = await first.locator('.hh-addon[data-addon="house"]').textContent();
  ok(/not set up on this Logos/.test(noHa) && !/another household/.test(noHa), `${n}: the first household without Home Assistant says it is not set up`);
  delete s.households[0].blocked; s.households[0].addons.house = true;
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}

// Someone who does not manage Logos nor a household: the page is not theirs.
const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
await page.route('**/api/v2/me', (r) => r.fulfill({ json: { username: 'sam', display_name: 'Sam', role: 'user', admins: ['Alex'], prefs: {}, version: {} } }));
await page.goto(`${BASE}/#/people`); await page.waitForTimeout(1500);
ok(/Only your household’s admin sees this page/.test(await page.locator('.people-page').textContent()) && await page.locator('.hh-card').count() === 0, 'member: the page is not theirs');
await page.close();
await browser.close();
