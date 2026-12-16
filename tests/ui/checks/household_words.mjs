// Settings › Household words (28 Nov): names speech-to-text gets wrong. A row in Settings with how many;
// its page lists the words, one line each (3 Dec), each opening a sheet with its form and Remove (people's and agents'
// names joined by themselves, no Remove on those); add a word, edit what speech-to-text writes, remove one; an empty
// list says so. Made-up names. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const START = [
  { word: 'Zoé', heard_as: ['Zoey', 'Joey'], note: 'Sam’s sister' },
  { word: 'Sam', heard_as: [], source: 'person' },
  { word: 'Quill', heard_as: [], source: 'agent' }];
const SOURCES = { Sam: 'person', Quill: 'agent' };

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const page = await browser.newPage(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  let words = START.map((w) => ({ ...w })), puts = [];
  await page.route('**/api/v2/household-words', (r) => {
    if (r.request().method() === 'PUT') {
      const body = JSON.parse(r.request().postData());
      puts.push(body);
      const got = body.words.map((w) => ({ ...w, ...(SOURCES[w.word] ? { source: SOURCES[w.word] } : {}) }));
      words = [...got, ...Object.entries(SOURCES).filter(([k]) => !got.some((w) => w.word === k)).map(([k, v]) => ({ word: k, heard_as: [], source: v }))];
    }
    return r.fulfill({ json: { max: 100, words, names: { count: names.names.length, left_out: names.left_out.length } } });
  });
  // Names known automatically: the people and agents, and names from the calendars; one can be left out and used again.
  let names = { names: [{ name: 'Sam', from: 'person' }, { name: 'Quill', from: 'agent' }, { name: 'Carnac', from: 'place' }, { name: 'Zélie', from: 'birthday' }], left_out: [] };
  const namePosts = [];
  await page.route('**/api/v2/household-words/names', (r) => {
    if (r.request().method() === 'POST') {
      const b = JSON.parse(r.request().postData());
      namePosts.push(b);
      const all = [...names.names, ...names.left_out];
      const it = all.find((x) => x.name === b.name);
      names = { names: names.names.filter((x) => x.name !== b.name), left_out: names.left_out.filter((x) => x.name !== b.name) };
      (b.leave_out ? names.left_out : names.names).push(it);
    }
    return r.fulfill({ json: names });
  });

  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const row = page.locator('a.set-row[href="#/settings/words"]');
  ok(await row.count() === 1 && /Household words/.test(await row.textContent()), `${n}: a Household words row in Settings`);
  ok(/^1 word$/.test((await row.locator('.set-value').textContent()).trim()), `${n}: it says how many words speech-to-text gets wrong (a name with nothing wrong is not one)`);
  await tap(row); await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/settings/words'), `${n}: the row opens its page`);
  const rows = page.locator('.hw-row');
  ok(await rows.count() === 1 && !/Nothing it gets wrong/.test(await page.locator('.settings-detail, .page').first().innerText()) && await page.locator('.st-h', { hasText: /^(Words|People|Agents)$/ }).count() === 0,
    `${n}: one list, only what speech-to-text gets wrong`);
  const zoe = page.locator('.hw-row[data-word="Zoé"]');
  ok(/Written as Zoey, Joey/.test(await zoe.textContent()) && /Sam’s sister/.test(await zoe.textContent()), `${n}: what speech-to-text writes, and the note`);
  await tap(zoe.locator('.st-open')); await page.waitForTimeout(250);
  ok(await page.locator('.pick-panel button', { hasText: 'Remove' }).count() === 1, `${n}: a word added by hand can be removed`);
  await tap(page.locator('.form-sheet .fs-cancel')); await page.waitForTimeout(250);
  if (phone) ok(await page.locator('.topbar .topbar-back[href="#/settings"]').isVisible(), `${n}: a back arrow to Settings`);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
  ok(wide, `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/household-words-${n}.png`, fullPage: phone });

  // Known automatically: how many, the list, leave one out, use it again.
  const autoRow = page.locator('.hw-auto');
  ok(/^Names known automatically\s*4\s*›?$/.test((await autoRow.innerText()).trim()) && await page.locator('.st-h', { hasText: 'Known automatically' }).count() === 0,
    `${n}: one row for the names known automatically, how many as its value (${(await autoRow.innerText()).trim()})`);
  const addBox = await page.locator('.hw-add').boundingBox(), listBox = await rows.last().boundingBox(), autoBox = await autoRow.boundingBox();
  ok(addBox.y > listBox.y && autoBox.y > addBox.y, `${n}: Add a word is under the list, the known names under it`);
  await tap(autoRow.locator('.st-open')); await page.waitForTimeout(400);
  const namesSheet = page.locator('.pick-panel', { hasText: 'Names known automatically' });
  ok(await namesSheet.isVisible() && await namesSheet.locator('.hw-name').count() === 4 && /A person here/.test(await namesSheet.locator('.hw-name[data-name="Sam"]').textContent()), `${n}: the row opens the list of them`);
  ok(/A birthday/.test(await namesSheet.locator('.hw-name[data-name="Zélie"]').textContent()), `${n}: each says where it comes from`);
  await page.screenshot({ path: `${OUT}/household-words-names-${n}.png` });
  ok(!/null/.test(await namesSheet.locator('.hw-names').innerText()), `${n}: with none left out, nothing is written where "Left out" would be`);
  await tap(namesSheet.locator('.hw-name[data-name="Carnac"] button', { hasText: 'Leave out' })); await page.waitForTimeout(400);
  ok(JSON.stringify(namePosts.at(-1)) === '{"name":"Carnac","leave_out":true}', `${n}: Leave out sends it`);
  ok(await namesSheet.locator('.hw-left-list .hw-name[data-name="Carnac"]').count() === 1 && /left out/.test(await namesSheet.locator('.hw-names-msg').textContent()),
    `${n}: it moves under Left out, and says so`);
  ok(/3 · 1 left out/.test(await autoRow.textContent()) && await namesSheet.locator('.hw-left-list .hw-name-fix').count() === 0, `${n}: the row counts it, and a name left out is not put right`);
  await page.screenshot({ path: `${OUT}/household-words-names-left-${n}.png` });
  await tap(namesSheet.locator('.hw-name[data-name="Carnac"] button', { hasText: 'Use again' })); await page.waitForTimeout(400);
  ok(namePosts.at(-1).leave_out === false && await namesSheet.locator('.hw-left-list').count() === 0, `${n}: Use again puts it back`);
  await tap(namesSheet.locator('.pick-close')); await page.waitForTimeout(300);

  // Add a word.
  await tap(page.locator('.hw-add')); await page.waitForTimeout(200);
  const add = page.locator('form[aria-label="Add a word"]');
  ok(await add.isVisible() && await page.locator('form.pick-panel.form-sheet[aria-label="Add a word"]').count() === 1, `${n}: Add a word opens a form in a sheet`);
  ok(await add.locator('.fs-save').isDisabled(), `${n}: Save is greyed until something is typed`);
  await add.locator('input').nth(0).fill('Anaïs');
  await add.locator('input').nth(1).fill('Annie Ice,  Anise ,');
  await page.screenshot({ path: `${OUT}/household-words-add-${n}.png`, fullPage: phone });
  await tap(add.locator('button[type="submit"]')); await page.waitForTimeout(500);
  const sent = puts.at(-1);
  ok(sent && sent.words[0].word === 'Anaïs' && JSON.stringify(sent.words[0].heard_as) === '["Annie Ice","Anise"]', `${n}: it saves the whole list, the new word first`);
  ok(await page.locator('.hw-row').count() === 2 && /Speech-to-text uses it within a minute/.test(await page.locator('[role="status"].when').last().textContent()), `${n}: the new word is listed, and when it is used`);

  // A person's name: what speech-to-text writes for it, from the names known automatically.
  await tap(autoRow.locator('.st-open')); await page.waitForTimeout(400);
  const fixBtn = namesSheet.locator('.hw-name[data-name="Sam"] .hw-name-fix'), outBtn = namesSheet.locator('.hw-name[data-name="Sam"] .hw-name-btn');
  const [fb, ob, sb] = [await fixBtn.boundingBox(), await outBtn.boundingBox(), await namesSheet.boundingBox()];
  ok((await fixBtn.innerText()).trim() === 'Add what it writes' && fb.x + fb.width <= ob.x + 1 && ob.x + ob.width <= sb.x + sb.width + 1 && fb.height < 60,
    `${n}: each name has "Add what it writes" beside Leave out, inside the dialog`);
  await page.screenshot({ path: `${OUT}/household-words-names-fix-${n}.png` });
  await tap(fixBtn); await page.waitForTimeout(350);
  ok(await namesSheet.count() === 0, `${n}: it closes the list and opens the name`);
  const edit = page.locator('form[aria-label="Edit Sam"]');
  ok(await edit.locator('input').nth(0).getAttribute('readonly') !== null, `${n}: a person's name itself is not changed here`);
  await edit.locator('input').nth(1).fill('Psalm');
  await tap(edit.locator('button[type="submit"]')); await page.waitForTimeout(500);
  ok(puts.at(-1).words.some((w) => w.word === 'Sam' && w.heard_as[0] === 'Psalm'), `${n}: Edit saves what it writes`);
  ok(/Written as Psalm/.test(await page.locator('.hw-row[data-word="Sam"]').textContent()) && /A person here/.test(await page.locator('.hw-row[data-word="Sam"]').textContent()), `${n}: and the name joins the list, saying where it comes from`);
  // A name from a calendar becomes a word of its own
  await tap(autoRow.locator('.st-open')); await page.waitForTimeout(400);
  await tap(namesSheet.locator('.hw-name[data-name="Zélie"] .hw-name-fix')); await page.waitForTimeout(350);
  const zf = page.locator('form[aria-label="Add a word"]');
  ok(await zf.locator('input').nth(0).inputValue() === 'Zélie', `${n}: a calendar's name opens as a new word, the name filled in`);
  await tap(zf.locator('.fs-cancel')); await page.waitForTimeout(250);
  if (await page.locator('.fs-discard').count()) { await tap(page.locator('.fs-discard button', { hasText: 'Discard' })); await page.waitForTimeout(250); }

  // A word already there is not added twice.
  await tap(page.locator('.hw-add')); await page.waitForTimeout(200);
  await page.locator('form[aria-label="Add a word"] input').nth(0).fill('zoé');
  const before = puts.length;
  await tap(page.locator('form[aria-label="Add a word"] button[type="submit"]')); await page.waitForTimeout(300);
  ok(puts.length === before && /on the list already/.test(await page.locator('[role="status"].when').last().textContent()), `${n}: a word on the list already is not added twice`);
  await tap(page.locator('form[aria-label="Add a word"] button', { hasText: 'Cancel' })); await page.waitForTimeout(250);
  ok(await page.locator('.fs-discard').count() === 1, `${n}: Cancel with a word typed asks first`);
  await tap(page.locator('.fs-discard button', { hasText: 'Discard' })); await page.waitForTimeout(250);

  // Remove.
  await tap(zoe.locator('.st-open')); await page.waitForTimeout(250);
  await tap(page.locator('.pick-panel button', { hasText: 'Remove' })); await page.waitForTimeout(500);
  ok(!puts.at(-1).words.some((w) => w.word === 'Zoé') && await page.locator('.hw-row[data-word="Zoé"]').count() === 0, `${n}: Remove takes it off the list`);

  // Empty: it says so.
  words = []; await page.unroute('**/api/v2/household-words');
  await page.route('**/api/v2/household-words', (r) => r.fulfill({ json: { max: 100, words: [] } }));
  await page.goto(`${BASE}/#/settings/words`); await page.reload(); await page.waitForTimeout(1200);
  ok(/No household words yet/.test(await page.locator('.hw-list').textContent()), `${n}: an empty list says so`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}

// Several households (4 Dec): each its own list. Whoever may open more than one chooses the household; the list, its
// saves and its names follow the choice. A member of one household sees only its name.
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const LISTS = { household: [{ word: 'Zoé', heard_as: ['Zoey'] }], rivers: [{ word: 'Ysolde', heard_as: ['Isolde'] }] };
  const HH = [{ id: 'household', name: 'Household' }, { id: 'rivers', name: 'The Rivers' }];
  const asked = [];
  let failing = '';
  await page.route(/\/api\/v2\/household-words(\?.*)?$/, (r) => {
    const hid = new URL(r.request().url()).searchParams.get('household') || 'household';
    asked.push(`${r.request().method()} ${hid}`);
    if (hid === failing) return r.fulfill({ status: 500, json: {} });
    return r.fulfill({ json: { max: 100, words: LISTS[hid], household: hid, household_name: HH.find((x) => x.id === hid).name, households: HH, several: true, names: { count: 0, left_out: 0 } } });
  });
  await page.goto(`${BASE}/#/settings/words`); await page.waitForTimeout(1500);
  const pick = page.locator('.hw-household select');
  ok(await pick.count() === 1 && await pick.inputValue() === 'household', 'several households: a choice of whose words, your own first');
  ok(await page.locator('.hw-row[data-word="Zoé"]').count() === 1, 'several households: your household’s words');
  await pick.selectOption('rivers'); await page.waitForTimeout(800);
  ok(asked.includes('GET rivers') && await page.locator('.hw-row[data-word="Ysolde"]').count() === 1 && await page.locator('.hw-row[data-word="Zoé"]').count() === 0,
    'several households: choosing another shows its words instead');
  // 7 Dec review: a household whose words could not be loaded shows none and cannot be saved to (another's list would replace its).
  failing = 'household';
  await pick.selectOption('household'); await page.waitForTimeout(800);
  ok(await page.locator('.hw-row').count() === 0 && await page.locator('.hw-add').isDisabled() && !asked.some((x) => x.startsWith('PUT')),
    'several households: a list that did not load shows no words, and Add waits');
  failing = '';
  await page.unroute(/\/api\/v2\/household-words(\?.*)?$/);
  await page.route(/\/api\/v2\/household-words(\?.*)?$/, (r) => r.fulfill({ json: { max: 100, words: LISTS.rivers, household: 'rivers', household_name: 'The Rivers', households: [], several: true } }));
  await page.reload(); await page.waitForTimeout(1500);
  ok(await page.locator('.hw-household select').count() === 0 && /The Rivers: only this household’s people/.test(await page.locator('.hw-household').textContent()), 'several households: a member sees whose words, no choice');
  ok(errs.length === 0, `several households: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}
// A long list gets a search box; a word Logos learned from a correction says so, and removing it tells the learning.
{
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const many = ['Zoé', 'Anaïs', 'Maëlle', 'Siobhan', 'Niamh', 'Aoife', 'Ysolde', 'Xanthe', 'Caoimhe', 'Thibault', 'Solène', 'Eilidh'].map((w) => ({ word: w, heard_as: [`${w.toLowerCase()}x`], note: '' }));
  let words = many.slice(), gone = [];
  await page.route(/\/api\/v2\/household-words(\?.*)?$/, (r) => r.fulfill({ json: { max: 100, words, names: { count: 12, left_out: 0 } } }));
  await page.route('**/api/v2/household-words/names', (r) => r.fulfill({ json: { names: many.map((w) => ({ name: `${w.word}son`, from: 'birthday' })), left_out: [] } }));
  await page.route('**/api/v2/voice-learn', (r) => r.fulfill({ json: { on: true, clips: [], proposals: [{ key: 'k-sio', word: 'Siobhan', heard_as: 'shivawn' }], rules: { days: 90 } } }));
  await page.route('**/api/v2/voice-learn/words/*', (r) => { gone.push(r.request().url().split('/').pop()); words = words.filter((w) => w.word !== 'Siobhan'); return r.fulfill({ json: { ok: true } }); });
  await page.goto(`${BASE}/#/settings/words`); await page.waitForSelector('.hw-row'); await page.waitForTimeout(500);
  const find = page.locator('.hw-list .hw-search-input');
  ok(await find.count() === 1 && await page.locator('.hw-row').count() === 12, 'twelve words: a search box over the list');
  await find.fill('ao'); await page.waitForTimeout(200);
  const left = await page.locator('.hw-row:visible').evaluateAll((els) => els.map((e) => e.dataset.word));
  ok(JSON.stringify(left) === '["Aoife","Caoimhe"]', `it keeps the rows that match (${left})`);
  await find.fill('qqq'); await page.waitForTimeout(200);
  ok(await page.locator('.hw-row:visible').count() === 0 && await page.locator('.hw-search-none').isVisible(), 'and says when nothing matches');
  await find.fill(''); await page.waitForTimeout(200);
  await page.screenshot({ path: `${OUT}/household-words-search-phone.png` });
  const sio = page.locator('.hw-row[data-word="Siobhan"]');
  ok(/learned/.test(await sio.textContent()) && !/learned/.test(await page.locator('.hw-row[data-word="Zoé"]').textContent()), 'a word learned from a correction says "learned"');
  await sio.locator('.st-open').tap(); await page.waitForTimeout(300);
  await page.locator('.pick-panel button', { hasText: 'Remove' }).tap(); await page.waitForTimeout(700);
  ok(JSON.stringify(gone) === '["k-sio"]' && await page.locator('.hw-row[data-word="Siobhan"]').count() === 0, `removing it tells the learning, so it is not proposed again (${gone})`);
  await page.locator('.hw-auto .st-open').tap(); await page.waitForTimeout(500);
  const nf = page.locator('.hw-names .hw-search-input');
  await nf.fill('zoé'); await page.waitForTimeout(200);
  ok(await page.locator('.hw-names .hw-name:visible').count() === 1, 'the names known automatically have the same search');
  await page.close();
}
await browser.close();
