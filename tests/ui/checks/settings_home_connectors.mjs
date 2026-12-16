// Settings › Home connectors (7 Dec; gateway/home_connectors.py, gateway/ui/home-connectors.js): for whoever manages
// Logos. Whether Jellyseerr and the Docmost spaces are set up, the latest requests (the title, the agent, who it says
// asked), each agent's Docmost spaces with Take away (asked first, then gone at once), and what the page says when
// nothing is set up or a config is wrong. At a phone and a desktop size.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const deletes = [];
  page.on('request', (r) => { if (r.method() === 'DELETE') deletes.push(new URL(r.url()).pathname); });
  await page.goto(`${BASE}/api/v2/homelab/connectors?reset=1`);

  // The Household page: the household's card has its row, with what it says now. Settings has none.
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1500);
  ok(await page.locator('.set-index a[href*="connectors"]').count() === 0, `${n}: Settings has no Home connectors row`);
  await page.goto(`${BASE}/#/people`); await page.waitForSelector('.hh-card .hh-connectors'); await page.waitForTimeout(600);
  const link = page.locator('.hh-card[data-household="household"] .hh-connectors');
  ok(await link.count() === 1, `${n}: the household's card lists Home connectors`);
  ok(/Both set up/.test(await link.innerText()), `${n}: its row says "Both set up" (${(await link.innerText()).replace(/\n/g, ' | ')})`);
  await link.locator('a, button').first().click(); await page.waitForTimeout(1500);
  ok(page.url().endsWith('#/people/_connectors/household'), `${n}: it opens the household's own connectors page`);
  await page.goto(`${BASE}/#/settings/connectors`); await page.waitForTimeout(1800);
  ok(page.url().endsWith('#/people/_connectors/household'), `${n}: an old Settings link opens it too`);
  await page.waitForSelector('section.hc-jellyseerr');
  ok(await page.locator('.st-intro').count() === 0 && !/What the agents can use|They never get/.test(await page.locator('.hc-host').innerText()), `${n}: no lines over the page`);
  ok(await page.locator('section.hc-jellyseerr .hc-status button[aria-controls]').count() === 1, `${n}: how it is kept safe is behind the row's ⓘ`);
  const body = page.locator('.hc-host');
  const jelly = await page.locator('section.hc-jellyseerr').innerText();
  ok(/Set up\s+(?:i\s+)?Agents can search, and request films and series\./.test(jelly), `${n}: Jellyseerr is set up, in plain words`);
  ok(await page.locator('section.hc-jellyseerr .st-title', { hasText: /^Jellyseerr$/ }).count() === 0 && await page.locator('section.hc-docmost .st-title', { hasText: /^Docmost spaces$/ }).count() === 0, `${n}: a heading is not said again as its first row`);
  // set up on the page: the address shows, a key or a password never does; the fields are typed in one sheet
  const J = 'section.hc-jellyseerr';
  const save = async (fill) => { await page.locator(`${J} .hc-open`).click(); await page.waitForSelector('.hc-sheet'); await fill(); await page.locator('.hc-sheet .fs-save').click(); };
  ok(/Address\s+http:\/\/films\.example/.test(jelly) && /Change/.test(await page.locator(`${J} .hc-open`).innerText()), `${n}: the address is shown, with Change`);
  await page.locator(`${J} .hc-open`).click(); await page.waitForSelector('.hc-sheet');
  ok(await page.locator('.hc-sheet input.hc-url').inputValue() === 'http://films.example' && await page.locator('.hc-sheet input.hc-key').inputValue() === ''
    && await page.locator('.hc-sheet input.hc-key').getAttribute('placeholder') === 'Saved: paste to replace' && await page.locator('.hc-sheet input.hc-key').getAttribute('type') === 'password', `${n}: the sheet has the address; a saved key says only that it is saved`);
  await page.locator('.hc-sheet .fs-cancel').click(); await page.waitForTimeout(300);
  ok(/Connection test\s+Not tested/.test(jelly), `${n}: the connection is not tested until asked`);
  await page.locator(`${J} .hc-test button`).click();
  ok(await until(async () => /Connection test\s+Connected\./.test(await page.locator(J).innerText())), `${n}: Test says it connects`);
  await save(() => page.locator('.hc-sheet input.hc-url').fill('films.example'));
  ok(await until(async () => /http:\/\/ or https:\/\//.test(await page.locator('.hc-sheet .fs-msg').innerText())), `${n}: an address without http:// is refused, with why, in the sheet`);
  await page.locator('.hc-sheet input.hc-url').fill('http://down.example'); await page.locator('.hc-sheet .fs-save').click();
  ok(await until(async () => await page.locator('.hc-sheet').count() === 0 && /down\.example/.test(await page.locator(J).innerText()) && /Connection test\s+Not tested/.test(await page.locator(J).innerText())), `${n}: a changed address is saved, and is not tested yet`);
  await page.locator(`${J} .hc-test button`).click();
  ok(await until(async () => /It did not answer at that address\./.test(await page.locator(J).innerText())), `${n}: Test says when it does not answer`);
  await save(() => page.locator('.hc-sheet input.hc-url').fill('http://films.example')); await page.waitForTimeout(600);
  ok(/Requests need no approval\. At most 10 a day for each agent/.test(jelly), `${n}: no approval, and the limit, stay in view`);
  ok(/Film requests today\s+1 of 10/.test(await page.locator('section.hc-agent[data-agent="household"]').innerText()), `${n}: how many the agent made today, in its own group`);
  const recent = await page.locator('section.hc-recent').innerText();
  ok(/The Made-up Film \(2021\)/.test(recent) && /Household agent, for Bela \(as it says\)/.test(recent), `${n}: a request: its title, the agent, who it says asked`);
  ok(await page.locator('.hc-request').count() === 3, `${n}: the three requests are listed`);
  ok(/Béla's agent, for bela ·/.test(recent) && !/for bela \(as it says\)/.test(recent), `${n}: a person's own agent: its person, not a claim`);
  // Each agent that has the connectors: a person's own agents too
  ok(await page.locator('section.hc-agent').count() === 3, `${n}: a group for each agent that has them`);
  const bela = page.locator('section.hc-agent[data-agent="bela"]');
  ok(/Recipes/.test(await bela.innerText()) && /Approved by bela/.test(await bela.innerText()), `${n}: a person's agent's space, approved by its person`);
  const mine = page.locator('section.hc-agent[data-agent="gary"]');
  ok(/Access\s+(?:i\s+)?Searches, and reads spaces it already has/.test(await mine.innerText()) && /No spaces/.test(await mine.innerText()), `${n}: an agent lowered to looking says so, as its Access`);
  ok(await page.locator('section.hc-agent .hc-access').count() === 3 && await page.locator('section.hc-agent .hc-today').count() === 3, `${n}: each agent's access and requests today`);
  const dm = await page.locator('section.hc-docmost').innerText();
  ok(/On offer: House notes, Holiday plans, Recipes\./.test(dm) && /until you approve a space for one\. Read only\./.test(dm), `${n}: the Docmost spaces on offer, and that each needs approving`);
  const agent = page.locator('section.hc-agent[data-agent="household"]');
  ok(await agent.locator('.hc-space').count() === 2, `${n}: the agent's two spaces`);
  ok(/Asked for Recipes: answer in Notifications\./.test(await agent.innerText()), `${n}: a space it asked for is answered in Notifications`);
  ok(/Approved by gary/.test(await agent.locator('.hc-space[data-space="s-plans"]').innerText()), `${n}: who approved a space`);
  const all = await body.innerText();
  ok(!/192\./.test(all) && await page.locator('.hc-page input[type="password"]').evaluateAll((els) => els.every((e) => e.value === '')), `${n}: no key and no password on the page`);
  const box = await body.boundingBox();
  ok(box && box.width <= w, `${n}: it fits the screen (${box && Math.round(box.width)})`);
  await page.screenshot({ path: `${OUT}/settings-home-connectors-${n}.png`, fullPage: !mob });

  // Take away: asked first; Cancel changes nothing; then it is gone
  const take = agent.locator('.hc-space[data-space="s-plans"] button');
  ok(await take.getAttribute('aria-label') === 'Take Holiday plans away from Household agent', `${n}: the button says what it takes from whom`);
  await take.click(); await page.waitForTimeout(400);
  ok(/can no longer read the Docmost space Holiday plans, at once/.test(await page.locator('.ask-layer').innerText()), `${n}: Take away asks first`);
  await page.locator('.ask-layer button', { hasText: 'Cancel' }).click(); await page.waitForTimeout(400);
  ok(deletes.length === 0 && await agent.locator('.hc-space').count() === 2, `${n}: Cancel takes nothing away`);
  await take.click(); await page.waitForTimeout(400);
  await page.locator('.ask-layer button', { hasText: 'Take away' }).click(); await page.waitForTimeout(900);
  ok(deletes.length === 1 && deletes[0] === '/api/v2/homelab/spaces/household/s-plans', `${n}: it takes that space from that agent (${deletes})`);
  ok(await agent.locator('.hc-space').count() === 1 && /House notes/.test(await agent.innerText()), `${n}: the space is gone, the other stays`);
  ok(await bela.locator('.hc-space').count() === 1, `${n}: another agent's space is untouched`);
  ok(/Household agent can no longer read Holiday plans\./.test(await page.locator('.hc-msg').innerText()), `${n}: and the page says so`);
  await page.screenshot({ path: `${OUT}/settings-home-connectors-after-${n}.png`, fullPage: !mob });

  // An agent's access is set here (the same cell as Settings › Permissions); the household agent cannot be raised past looking
  const hcAsked = async () => (await fetch(`${BASE}/api/v2/homelab/connectors?asked=1`)).json();
  const pickAccess = async (who, value, label) => {
    const c = page.locator(`section.hc-agent[data-agent="${who}"] .hc-access [data-choice="hc-access-${who}"]`);
    if (mob) { await c.click(); await page.locator('.st-option', { hasText: label }).click(); } else await c.selectOption(value);
  };
  await pickAccess('bela', 'none', 'No access');
  ok(await until(async () => (await hcAsked()).some((x) => x[0] === 'access' && x[1].agent === 'bela' && x[1].level === 'none' && x[1].cell === 'network.connectors' && x[1].household === 'household')), `${n}: an agent's access is saved as its Permissions cell`);
  ok(await until(async () => /Access\s+(?:i\s+)?The connectors refuse it/.test(await page.locator('section.hc-agent[data-agent="bela"]').innerText())), `${n}: and the row says what it may do now`);
  if (!mob) ok(await page.locator('section.hc-agent[data-agent="household"] .hc-access option').count() === 2, `${n}: an agent whose definition only looks is not offered more`);
  // The daily limit, in the connector's sheet
  await page.locator('section.hc-jellyseerr .hc-open').click(); await page.waitForSelector('.hc-sheet');
  await page.locator('.hc-sheet input.hc-per_day').fill('4'); await page.locator('.hc-sheet .fs-save').click();
  ok(await until(async () => /At most 4 a day for each agent/.test(await page.locator('section.hc-jellyseerr').innerText()) && /of 4/.test(await page.locator('section.hc-agent[data-agent="gary"]').innerText())), `${n}: the requests a day are set on the page`);
  // Stop offering spaces asks first, and keeps the login
  await page.locator('section.hc-docmost .hc-remove button').click(); await page.waitForTimeout(300);
  ok(/can no longer see or read any Docmost space/.test(await page.locator('.ask-layer').innerText()), `${n}: Stop offering spaces asks first`);
  await page.locator('.ask-layer button', { hasText: 'Stop offering spaces' }).click();
  ok(await until(async () => await page.locator('section.hc-docmost .hc-status').getAttribute('data-set-up') === 'false' && await page.locator('section.hc-docmost .hc-remove').count() === 0), `${n}: then no space is on offer, and there is nothing more to stop`);
  ok(/Address\s+http:\/\/notes\.example/.test(await page.locator('section.hc-docmost').innerText()), `${n}: its login stays`);

  // Nothing set up, and a config that is wrong
  await page.goto(`${BASE}/api/v2/homelab/connectors?unset=1`);
  await page.goto(`${BASE}/#/people`); await page.waitForSelector('.hh-card .hh-connectors'); await page.waitForTimeout(600);
  ok(/Needs a look/.test(await page.locator('.hh-card .hh-connectors').first().innerText()), `${n}: a wrong config shows on the household's card`);
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  ok(await page.locator('.set-attention a[href="#/people/_connectors/household"]').count() === 1, `${n}: and among what needs a look in Settings`);
  await page.goto(`${BASE}/#/people/_connectors/household`); await page.waitForTimeout(1800);
  ok(/Not set up/.test(await page.locator('section.hc-jellyseerr').innerText()) && !/on the server|docs/.test(await page.locator('section.hc-jellyseerr').innerText()) && await page.locator('section.hc-jellyseerr .hc-test').count() === 0 && !/~\/\.config/.test(await page.locator('section.hc-jellyseerr').innerText()), `${n}: not set up says where it is set up, with no file path`);
  ok(/Not working\s+(?:i\s+)?The email and password are missing\./.test(await page.locator('section.hc-docmost').innerText()) && !/DOCMOST_/.test(await page.locator('section.hc-docmost').innerText()), `${n}: a wrong config says what is missing, without setting names`);
  ok(await page.locator('section.hc-agent').count() === 0 && await page.locator('section.hc-recent').count() === 0, `${n}: no agents and no requests are drawn then`);
  // set Jellyseerr up from nothing: the address, then the key
  ok(/Set up/.test(await page.locator(`${J} .hc-open`).innerText()) && /Address\s+None yet/.test(await page.locator(J).innerText()), `${n}: nothing saved: "Set up"`);
  await save(() => page.locator('.hc-sheet input.hc-url').fill('http://films.example'));
  await page.waitForSelector(`${J} .hc-test`);
  ok(/Missing: api key\./.test(await page.locator(J).innerText()), `${n}: the address saved, the key still missing`);
  await save(() => page.locator('.hc-sheet input.hc-key').fill('made-up-key-123'));
  ok(await until(async () => await page.locator(`${J} .hc-status`).getAttribute('data-set-up') === 'true'), `${n}: with the key it is set up, from the page`);
  ok(!/made-up-key-123/.test(await page.locator('body').innerHTML()), `${n}: the key is not shown again`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/settings-home-connectors-unset-${n}.png`, fullPage: !mob });
  // Add a connector: an MCP server, with no access for any agent to begin with
  await page.goto(`${BASE}/api/v2/homelab/connectors?reset=1`);
  await page.goto(`${BASE}/#/people/_connectors/household`); await page.waitForSelector('.hc-add-btn');
  ok(await page.locator('section.hc-more').count() === 0, `${n}: no added connector to begin with`);
  const posts = [];
  page.on('request', (r) => { if (/\/homelab\/more/.test(r.url()) && r.method() !== 'GET') posts.push([r.method(), new URL(r.url()).pathname, r.postData()]); });
  await page.locator('.hc-add-btn').click(); await page.waitForSelector('.hc-more-sheet');
  ok(await page.locator('.hc-more-sheet .fs-save').isDisabled(), `${n}: Add waits for a name and an address`);
  await page.locator('.hc-more-sheet input.hc-more-name').fill('Notes'); await page.locator('.hc-more-sheet input.hc-more-url').fill('notes.example');
  await page.locator('.hc-more-sheet .fs-save').click(); await page.waitForTimeout(500);
  ok(/must start with http/.test(await page.locator('.hc-more-sheet').innerText()), `${n}: a wrong address is refused in the sheet, with why`);
  await page.locator('.hc-more-sheet input.hc-more-url').fill('http://notes.example/mcp'); await page.locator('.hc-more-sheet input.hc-more-key').fill('made-up-key-456');
  await page.locator('.hc-more-sheet .fs-save').click();
  const M = 'section.hc-more[data-server="notes"]';
  await page.waitForSelector(M);
  ok(/Notes/.test(await page.locator(`${M} .st-h`).innerText()) && /http:\/\/notes\.example\/mcp/.test(await page.locator(M).innerText()), `${n}: the added connector has its own block, with its address`);
  ok(!/made-up-key-456/.test(await page.locator('body').innerHTML()), `${n}: its key is not shown again`);
  ok(/waits for your OK in Notifications/.test(await page.locator(`${M} .st-keep`).first().innerText()), `${n}: in view: a change waits for an OK`);
  const levels = await page.locator(`${M} .hc-more-access`).evaluateAll((els) => els.map((e) => e.querySelector('.st-short').textContent));
  ok(levels.length === 3 && levels.every((t) => t === 'Not named to it'), `${n}: every agent starts with no access (${levels.join(' | ')})`);
  { const c = page.locator(`${M} .hc-more-access[data-agent="bela"] [data-choice="hc-more-notes-bela"]`);
    if (mob) { await c.click(); await page.locator('.st-option', { hasText: 'Read-only tools' }).click(); } else await c.selectOption('read'); }
  ok(await until(async () => /Tools the server marks read only/.test(await page.locator(`${M} .hc-more-access[data-agent="bela"]`).innerText())), `${n}: one agent given the read-only tools`);
  ok(posts.some(([m, p2, d]) => m === 'PUT' && p2.endsWith('/more/notes') && JSON.parse(d).access.bela === 'read'), `${n}: saved for that agent and that connector only`);
  await page.locator(`${M} .hc-test button`).click();
  ok(await until(async () => /Connected\. 4 tools, 2 read only\./.test(await page.locator(`${M} .hc-test`).innerText())), `${n}: Test says how many tools it has`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll with it`);
  await page.screenshot({ path: `${OUT}/settings-home-connectors-more-${n}.png`, fullPage: !mob });
  await page.locator(`${M} .hc-more-remove button`).click(); await page.locator('.ask-layer button', { hasText: 'Remove' }).click();
  ok(await until(async () => await page.locator('section.hc-more').count() === 0), `${n}: Remove asks, then it is gone`);
  await page.goto(`${BASE}/api/v2/homelab/connectors?reset=1`);
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
