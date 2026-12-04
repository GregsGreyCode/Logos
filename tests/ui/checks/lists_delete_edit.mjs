// The Lists screen (4 Dec): every list can be deleted, the household's too (Home Assistant's or the ones Logos keeps),
// asked first and with Undo after; Edit changes an item's words, due date and notes and the list it is on; the words
// about who sees a household list name the others in the household, for any number, and never say Home Assistant
// above lists Logos keeps. Phone and desktop. Made-up lists from serve.py. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const eventually = async (f) => { for (let i = 0; i < 50; i++) { if (await f()) return true; await new Promise((r) => setTimeout(r, 100)); } return false; };

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const size = phone ? { width: 390, height: 844 } : { width: 1440, height: 900 };
  const ctx = await browser.newContext({ viewport: size, isMobile: phone, hasTouch: phone });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const tap = (l) => (phone ? l.tap() : l.click());
  // The screen as the server gives it, with the others in the household by name; ``mode.prepared``: kept by Logos.
  const mode = { others: ['Sam', 'Kim'], prepared: false };
  await page.route('**/api/v2/lists', async (r) => {
    if (r.request().method() !== 'GET') return r.continue();
    const got = await (await r.fetch()).json();
    const out = mode.prepared
      ? { ...got, personal: false, prepared: true, note: 'Kept by Logos until your household has Home Assistant.', lists: got.lists.filter((l) => l.kind === 'shared') }
      : got;
    await r.fulfill({ json: { ...out, others: mode.others } });
  });
  // Every list open, as someone who opened each has them.
  await page.route('**/api/v2/me', async (r) => { const me = await (await r.fetch()).json();
    me.prefs.lists_open = ['personal/Video games', 'shared/Shopping list', 'shared/To do', 'shared/Books'];
    await r.fulfill({ json: me }); });
  await page.request.get(`${BASE}/api/v2/lists?reset=1`);
  const card = (name) => page.locator(`.list-card[aria-label="${name}"]`);
  const texts = async (name) => card(name).locator('.list-items').first().locator('.list-text > span:first-child').allTextContents();
  const whose = (name) => card(name).locator('.list-owner').getAttribute('aria-label');
  const asked = () => page.locator('.ask-panel');
  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1600);

  // Words for any number of people, by name
  ok(await whose('Shopping list') === 'Household: you, Sam and Kim see it', `${n}: a household list says who sees it, by name (${await whose('Shopping list')})`);
  ok(await whose('Video games') === 'Yours: only you see it', `${n}: your own says only you`);
  ok(!/you both|both of you|either of you/i.test(await page.locator('.lists-page').innerText()), `${n}: nothing says "you both"`);

  // Every list has Delete, the household's too
  ok(await page.locator('.list-card').count() === 3 && await page.locator('.list-card .list-delete').count() === 3, `${n}: every list has a Delete`);
  const bin = card('To do').locator('.list-delete');
  const bb = await bin.boundingBox();
  ok(bb && bb.width >= (phone ? 44 : 36) && bb.height >= (phone ? 44 : 36), `${n}: Delete is big enough to tap (${bb && Math.round(bb.width)} px)`);

  // Delete a household list (Home Assistant's): asked first, in red, saying who loses it and where it goes from
  await tap(bin); await page.waitForTimeout(400);
  const say = await asked().innerText();
  ok(/Delete “To do”\?/.test(say) && /you, Sam and Kim/.test(say) && /Home Assistant app/.test(say) && /one item/.test(say), `${n}: deleting a household list asks first, naming who and where (${say.replace(/\s+/g, ' ').slice(0, 160)})`);
  ok(await page.locator('.ask-panel button.danger[type="submit"]').count() === 1, `${n}: in red`);
  await page.locator('.ask-panel button.quiet').click(); await page.waitForTimeout(400);
  ok(await card('To do').count() === 1, `${n}: Cancel keeps it`);
  await tap(bin); await page.waitForTimeout(300);
  await page.locator('.ask-panel button[type="submit"]').click();
  ok(await eventually(async () => await card('To do').count() === 0), `${n}: Delete deletes it`);
  const undo = page.locator('.lists-msg .lists-undo');
  ok(await eventually(async () => await undo.isVisible()) && /“To do” deleted/.test(await page.locator('.lists-msg').textContent()), `${n}: it says so, with Undo`);
  await page.screenshot({ path: `${OUT}/lists-deleted-${n}.png` });
  await tap(undo);
  ok(await eventually(async () => await card('To do').count() === 1 && JSON.stringify(await texts('To do')) === '["Fix the shelf"]'), `${n}: Undo puts it back, with its item`);
  ok(await whose('To do') === 'Household: you, Sam and Kim see it' && /“To do” is back/.test(await page.locator('.lists-msg').textContent()), `${n}: the household's again, and it says so`);

  // Edit an item: its words, due date and notes, in one sheet that fits
  await card('Shopping list').locator('.list-text', { hasText: 'Lemons' }).click(); await page.waitForTimeout(400);
  const sheet = page.locator('.form-sheet.list-edit-sheet');
  ok(await sheet.locator('#list-edit-text').inputValue() === 'Lemons' && await sheet.locator('#list-edit-due').inputValue() === '2026-12-01'
    && await sheet.locator('#list-edit-notes').count() === 1 && await sheet.locator('#list-edit-list').inputValue() === 'shared/Shopping list',
  `${n}: the sheet has the words, the due date, notes and the list`);
  ok(await sheet.locator('label[for="list-edit-due"]').count() === 1 && await sheet.locator('label[for="list-edit-notes"]').count() === 1 && await sheet.locator('label[for="list-edit-list"]').count() === 1, `${n}: each field has its label`);
  const fits = await sheet.evaluate((el) => [...el.querySelectorAll('input, textarea, select')].every((f) => { const b = f.getBoundingClientRect(); return b.left >= 0 && b.right <= innerWidth + 1; }));
  ok(fits, `${n}: every field fits the screen`);
  await page.screenshot({ path: `${OUT}/lists-edit-${n}.png` });
  await sheet.locator('#list-edit-due').fill('2026-12-20');
  await sheet.locator('#list-edit-notes').fill('unwaxed');
  await sheet.locator('.fs-save').click();
  ok(await eventually(async () => /Due 2026-12-20 · unwaxed/.test(await card('Shopping list').textContent())), `${n}: the new due date and notes are saved and shown`);
  const changes = (await (await page.request.get(`${BASE}/api/v2/lists`)).json()).changes || [];
  ok(JSON.stringify(changes[changes.length - 1]) === JSON.stringify({ list: 'Shopping list', item: 'Lemons', due: '2026-12-20', details: 'unwaxed' }), `${n}: only what changed is sent (${JSON.stringify(changes[changes.length - 1])})`);
  // Clearing the due date
  await card('Shopping list').locator('.list-text', { hasText: 'Lemons' }).click(); await page.waitForTimeout(400);
  await sheet.locator('#list-edit-due').fill('');
  await sheet.locator('.fs-save').click();
  ok(await eventually(async () => !/Due 2026-12-20/.test(await card('Shopping list').textContent()) && /unwaxed/.test(await card('Shopping list').textContent())), `${n}: a due date can be cleared, the notes stay`);
  // Onto another list: added there with its notes, taken off this one
  await card('Shopping list').locator('.list-text', { hasText: 'Lemons' }).click(); await page.waitForTimeout(400);
  await sheet.locator('#list-edit-list').selectOption('shared/To do');
  await sheet.locator('.fs-save').click();
  ok(await eventually(async () => (await texts('To do')).includes('Lemons') && !(await texts('Shopping list')).includes('Lemons')), `${n}: an item moves to another list`);
  ok(/unwaxed/.test(await card('To do').textContent()) && /“Lemons” is on To do now/.test(await page.locator('.lists-msg').textContent()), `${n}: its notes go with it, and it says where it went`);

  // A household without Home Assistant: the lists Logos keeps
  mode.prepared = true; mode.others = ['Sam'];
  await page.reload(); await page.waitForTimeout(1600);
  const line = await page.locator('.lists-whose').textContent();
  ok(line === 'You and Sam see these.' && !/Home Assistant/.test(line), `${n}: the line over Logos-kept lists does not say Home Assistant (${line})`);
  ok(await page.locator('.list-card').count() === 2 && await page.locator('.list-card .list-delete').count() === 2, `${n}: Logos-kept lists have Delete too`);
  await tap(card('Shopping list').locator('.list-delete')); await page.waitForTimeout(400);
  const said = await asked().innerText();
  ok(/you and Sam/.test(said) && !/Home Assistant/.test(said), `${n}: asked first, without Home Assistant (${said.replace(/\s+/g, ' ').slice(0, 140)})`);
  await page.locator('.ask-panel button[type="submit"]').click();
  ok(await eventually(async () => await card('Shopping list').count() === 0), `${n}: a Logos-kept list is deleted`);
  await tap(page.locator('.lists-msg .lists-undo'));
  ok(await eventually(async () => await card('Shopping list').count() === 1 && /Ticked \(1\)/.test(await card('Shopping list').textContent())), `${n}: Undo puts it back, ticked items ticked`);
  // Many people: "everyone in the household"
  mode.prepared = false; mode.others = ['A', 'B', 'C', 'D', 'E'];
  await page.reload(); await page.waitForTimeout(1600);
  ok(await whose('Shopping list') === 'Household: everyone sees it', `${n}: with many people, "everyone"`);

  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
