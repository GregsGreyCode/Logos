// Skills › In your home (30 Nov; a screen of its own since 5 Dec): what each agent taught itself, and the household's
// shared library. A Skills row in Settings' Agents group with how many are shared opens the screen; with no store set up
// it opens on In your home: the library, then each agent's own skills (another person's agent: names only, nothing to
// open), a card each, named in words ("Plant care": 3 Dec); a skill opens on its own page with its id, who made it and
// when (phone: back to In your home, its name in the top bar); Share runs the
// check, a blocked one says which rule on which line and opens an editor, a passed one shows the exact text before the
// last Share; a shared skill can be unshared after a question. Made-up skills. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Math.floor(Date.now() / 1000);
const PLANT = '---\nname: plant-care\ndescription: Water the plants on the right days.\n---\n# Plants\n\nText 07700 900123 when the fern looks dry.\nCheck the soil first.\n';
const LIST = {
  admin: true,
  agents: [{ name: 'gary', display_name: "Gary's agent", yours: true, shared_agent: false },
    { name: 'household', display_name: 'Household agent', yours: true, shared_agent: true },
    { name: 'bela', display_name: "Béla's agent", yours: false, shared_agent: false }],
  skills: [
    { agent: 'gary', name: 'bin-day', description: 'Work out which bin goes out this week.', made: now - 9 * 86400, made_by: 'agent', made_from: 1, changed: now - 3 * 86400, changes: 2, used: now - 600, loads: 4, files: 0, readable: true, shared_id: 'bin-day-a1b2c3', library_id: '' },
    { agent: 'gary', name: 'plant-care', description: 'Water the plants on the right days.', made: now - 2 * 86400, made_by: 'curator', made_from: 2, changed: 0, changes: 0, used: 0, loads: 0, files: 1, readable: true, shared_id: '', library_id: '' },
    { agent: 'bela', name: 'piano-practice', description: 'Plan a week of piano practice.', made: now - 5 * 86400, made_by: 'agent', made_from: 1, changed: now - 86400, changes: 1, used: now - 7200, loads: 1, files: 0, readable: false, shared_id: '', library_id: '' }],
  unreadable: [],
  library: [
    { id: 'bin-day-a1b2c3', name: 'bin-day', description: 'Work out which bin goes out this week.', from_agent: 'gary', skill: 'bin-day', shared_by: 'gary', shared_by_name: 'Gary', from_agent_name: "Gary's agent", shared_at: now - 3 * 86400, first_shared: now - 3 * 86400, version: 2, taken: ['bela'], may_unshare: true },
    { id: 'meal-plan-d4e5f6', name: 'meal-plan', description: 'Plan the week’s dinners from what is in the fridge.', from_agent: 'bela', skill: 'meal-plan', shared_by: 'bela', shared_by_name: 'Béla', from_agent_name: "Béla's agent", shared_at: now - 86400, first_shared: now - 86400, version: 1, taken: [], may_unshare: true, household_name: 'The Rivers' }],
};

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const sent = { check: [], share: [], unshare: 0 };
  await page.route('**/api/v2/skills?brief=1', (r) => r.fulfill({ json: { library: 2 } }));
  await page.route('**/api/v2/skills', (r) => r.fulfill({ json: LIST }));
  await page.route('**/api/v2/skills/store?brief=1', (r) => r.fulfill({ json: { set: false, may_add: true } }));
  await page.route('**/api/v2/skills/text?*', (r) => r.fulfill({ json: { agent: 'gary', name: 'plant-care', text: PLANT, files: ['references/ferns.md'] } }));
  await page.route('**/api/v2/skills/check', (r) => {
    const b = JSON.parse(r.request().postData()); sent.check.push(b);
    const text = b.text ?? PLANT;
    const problems = /07700/.test(text) ? [{ line: 7, rule: 'a phone number' }] : [];
    return r.fulfill({ json: { ok: !problems.length, problems, text } });
  });
  await page.route('**/api/v2/skills/share', (r) => { sent.share.push(JSON.parse(r.request().postData())); return r.fulfill({ json: { ok: true, id: 'plant-care-0a0b0c', version: 1, unchanged: false } }); });
  await page.route('**/api/v2/skills/library/meal-plan-d4e5f6', (r) => r.fulfill({ json: { id: 'meal-plan-d4e5f6', name: 'meal-plan', description: 'Plan the week’s dinners.', text: '---\nname: meal-plan\ndescription: Plan dinners.\n---\nLook in the fridge.\n', version: 1, shared_by: 'bela', shared_at: now - 86400, from_agent: 'bela', skill: 'meal-plan' } }));
  await page.route('**/api/v2/skills/library/meal-plan-d4e5f6/unshare', (r) => { sent.unshare += 1; return r.fulfill({ json: { ok: true } }); });

  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const row = page.locator('a.set-row[href="#/skills"]');
  ok(await row.count() === 1 && /Skills/.test(await row.textContent()), `${n}: a Skills row in Settings`);
  ok(/2 shared/.test(await row.locator('.set-value').textContent()), `${n}: it says how many are shared`);
  await tap(row); await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/skills'), `${n}: the row opens the Skills screen`);
  ok((await page.locator('.skills-tab-home').getAttribute('aria-selected')) === 'true', `${n}: no store set up: it opens on In your home`);
  ok(await page.locator('.skills-library .skill-card').count() === 2, `${n}: the household's library first, a card per shared skill`);
  ok(/Bin day/.test(await page.locator('.skill-card[data-shared="bin-day-a1b2c3"] .store-card-name').textContent())
    && /Shared by Gary/.test(await page.locator('.skill-card[data-shared="bin-day-a1b2c3"]').textContent()), `${n}: a shared skill named in words, and who shared it`);
  ok(/Shared by Béla · The Rivers/.test(await page.locator('.skill-card[data-shared="meal-plan-d4e5f6"]').textContent()), `${n}: with several households on show, whose household each is`);
  const gary = page.locator('.skills-agent[data-agent="gary"]');
  ok(await gary.locator('a.skill-card').count() === 2 && /Shared/.test(await gary.locator('[data-skill="gary~bin-day"]').textContent()), `${n}: your agent's skills, the shared one marked`);
  ok(/not loaded yet/.test(await gary.locator('[data-skill="gary~plant-care"]').textContent())
    && (await gary.locator('[data-skill="gary~plant-care"] .store-card-name').textContent()) === 'Plant care', `${n}: one line: its name in words, and facts`);
  ok(/loaded 4×, last (\d|yesterday)/i.test(await gary.locator('[data-skill="gary~bin-day"]').textContent()), `${n}: how many times it was loaded, and when last`);
  ok(!/not needed|unused|stale|not used/i.test(await page.locator('.skills-home').textContent()), `${n}: facts, no judgements`);
  const bela = page.locator('.skills-agent[data-agent="bela"]');
  ok(/names only/.test(await bela.locator('h2').textContent()) && await bela.locator('a').count() === 0 && await bela.locator('.skill-card.locked').count() === 1,
    `${n}: another person's agent: the name and line only, nothing to open`);
  ok(/No skills of its own yet/.test(await page.locator('.skills-agent[data-agent="household"]').textContent()), `${n}: an agent with none says so`);
  if (phone) ok(!(await page.locator('.topbar .topbar-back').count()), `${n}: a screen of its own: no back arrow`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/skills-${n}.png`, fullPage: phone });

  // One skill: its text and Share.
  await tap(gary.locator('[data-skill="gary~plant-care"]')); await page.waitForTimeout(1000);
  ok(page.url().endsWith('#/skills/gary~plant-care') || page.url().endsWith('#/skills/gary%7Eplant-care'), `${n}: a skill opens on its own page`);
  ok(/Water the plants/.test(await page.locator('.skill-one').textContent()) && /# Plants/.test(await page.locator('.skill-text').textContent()), `${n}: its text`);
  ok(/by the background curator, .+, from 2 conversations/.test(await page.locator('.skill-one .skill-made').textContent())
    && /not yet/.test(await page.locator('.skill-one .skill-loaded').textContent())
    && /not since it was made/.test(await page.locator('.skill-one .skill-changed').textContent()),
    `${n}: the skill's page: Made (by whom, when, from how many conversations), Loaded, Changed`);
  ok(/1 file \(references\/ferns\.md\): only the text above is shared/.test(await page.locator('.skill-one').textContent()), `${n}: its extra files are named, and not shared`);
  ok(/plant-care/.test(await page.locator('.skill-one .skill-id').textContent()), `${n}: its page keeps its id`);
  if (phone) ok(await page.locator('.topbar .topbar-back[href="#/skills/home"]').isVisible() && /Plant care/.test(await page.locator('#screen-name').textContent()), `${n}: back goes to In your home; the top bar names the skill`);
  else ok(await page.locator('.skills-back[href="#/skills/home"]').isVisible(), `${n}: a link back to In your home`);
  if (phone) {
    const b = await page.locator('.skill-share').boundingBox();
    ok(b && b.height >= 36, `${n}: Share is a 36 px target (a small button on its row)`);
  }
  await tap(page.locator('.skill-share')); await page.waitForTimeout(500);
  ok(sent.check.length === 1 && sent.check[0].text === undefined, `${n}: Share checks the skill as the agent has it`);
  ok(/Not shared: it has something private in it/.test(await page.locator('.skill-blocked').textContent()) && /Line 7: a phone number/.test(await page.locator('.skill-problems').textContent()),
    `${n}: blocked: which rule, on which line`);
  const editor = page.locator('textarea.skill-edit');
  ok(await editor.isVisible() && (await editor.inputValue()) === PLANT, `${n}: an editor with the text to fix`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: no sideways scroll while editing`);
  await page.screenshot({ path: `${OUT}/skills-blocked-${n}.png`, fullPage: phone });
  const fixed = PLANT.replace('Text 07700 900123', 'Tell your person');
  await editor.fill(fixed);
  await tap(page.locator('button', { hasText: 'Check again' })); await page.waitForTimeout(500);
  ok(sent.check.at(-1).text === fixed, `${n}: Check again sends the edit`);
  ok(/This exact text goes into the household’s library/.test(await page.locator('.skill-passed').textContent())
    && (await page.locator('.skill-final').textContent()) === fixed, `${n}: passed: the exact text before the last yes`);
  await page.screenshot({ path: `${OUT}/skills-confirm-${n}.png`, fullPage: phone });
  await tap(page.locator('.skill-confirm')); await page.waitForTimeout(500);
  ok(sent.share.length === 1 && sent.share[0].text === fixed && sent.share[0].agent === 'gary' && sent.share[0].name === 'plant-care', `${n}: Share sends exactly that text`);
  ok(/Shared\. Every agent here can find it now/.test(await page.locator('.skill-one [role="status"]').textContent())
    && /Share again/.test(await page.locator('.skill-share').textContent()), `${n}: it says so, and the button becomes Share again`);
  // Cancel leaves without sharing.
  await tap(page.locator('.skill-share')); await page.waitForTimeout(400);
  await tap(page.locator('.skill-flow button', { hasText: 'Cancel' })); await page.waitForTimeout(200);
  ok(sent.share.length === 1 && await page.locator('.skill-text').first().isVisible(), `${n}: Cancel shares nothing`);

  // A shared skill: its text, Unshare after a question.
  await page.goto(`${BASE}/#/skills/shared~meal-plan-d4e5f6`); await page.waitForTimeout(1200);
  ok(/Look in the fridge/.test(await page.locator('.skill-text').textContent()) && /Béla from Béla's agent/.test(await page.locator('.skill-one .skill-by').textContent()) && /version 1/.test(await page.locator('.skill-one').textContent()), `${n}: a shared skill opens with who shared it`);
  await tap(page.locator('.skill-unshare')); await page.waitForTimeout(400);
  ok(/Agents that already took a copy keep theirs/.test(await page.locator('.ask-panel').textContent()), `${n}: Unshare asks first, and says copies stay`);
  await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(800);
  ok(sent.unshare === 1 && page.url().endsWith('#/skills/home'), `${n}: then takes it out and goes back to In your home`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}
await browser.close();
