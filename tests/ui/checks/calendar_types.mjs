// Event types (Béré, 3 Dec): a gear in place of the Colours chip opens a pop-up with three parts: add a new event
// type (a name, a colour, who of the household has access: you ticked and fixed), edit one (its colour on your
// screen; a name and who has access for the ones you added), delete one of yours (its events moved to another type,
// or deleted with it: asked each time). Phone and desktop. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const posts = async (page) => page.evaluate(() => fetch('/api/v2/calendar/types?posts=1').then((r) => r.json()));
const chips = (page) => page.locator('.cal-legend .cal-chip:not(.cal-colours)').allTextContents().then((t) => t.map((x) => x.trim()));

for (const [n, vp, touch] of [['phone', { width: 390, height: 844 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const page = await browser.newPage({ viewport: vp, hasTouch: touch, isMobile: touch });
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/calendar`); await page.waitForTimeout(1200);
  await page.evaluate(() => fetch('/api/v2/calendar/types?reset=1'));
  const gear = page.locator('.cal-legend .cal-types');
  ok(await gear.isVisible() && await gear.locator('svg').count() === 1 && (await gear.textContent()).trim() === '', `${n}: a settings icon in place of Colours`);
  await gear.click(); await page.waitForTimeout(500);
  // First only the three choices; each opens its own part, with a way back.
  const part = async (k) => { if (await page.locator('.cal-types-back').count()) await page.locator('.cal-types-back').click(); await page.locator(`.cal-types-pick[data-part="${k}"]`).click(); await page.waitForTimeout(250); };
  const heads = (await page.locator('.cal-types-pick').allTextContents()).map((t) => t.replace('›', '').trim());
  ok(heads.join('|') === 'Add a new event type|Edit an event type|Delete an event type', `${n}: the three choices (${heads.join('|')})`);
  ok(await page.locator('.cal-types-panel input').count() === 0, `${n}: and nothing else until one is picked`);
  await page.screenshot({ path: `${OUT}/calendar-types-menu-${n}.png` });
  await part('delete');
  ok(/none yet/.test(await page.locator('.cal-types-panel').textContent()), `${n}: nothing of yours to delete yet`);
  await part('add');
  ok(await page.locator('.cal-types-panel h3').allTextContents().then((t) => t.join()) === 'Add a new event type' && await page.locator('.cal-colour-row').count() === 0, `${n}: Add shows only the add part`);
  const people = await page.locator('#cal-type-name').locator('xpath=ancestor::div[2]').locator('.cal-type-person').evaluateAll((ls) => ls.map((l) => [l.textContent.trim(), l.querySelector('input').checked, l.querySelector('input').disabled]));
  ok(JSON.stringify(people) === JSON.stringify([['Greg (you)', true, true], ['Béré', false, false]]), `${n}: add lists the household's people, you ticked (${JSON.stringify(people)})`);

  // Add: just mine by default.
  await page.locator('#cal-type-name').fill('Travel');
  await page.locator('#cal-type-colour').evaluate((i) => { i.value = '#00aa55'; });
  await page.locator('#cal-type-add').click(); await page.waitForTimeout(900);
  let sent = await posts(page);
  ok(JSON.stringify(sent[0]) === JSON.stringify(['save', { name: 'Travel', colour: '#00aa55', shared_with: [] }]), `${n}: added as just yours (${JSON.stringify(sent[0])})`);
  ok((await chips(page)).includes('Travel'), `${n}: its chip is on the calendar (${await chips(page)})`);
  ok(await page.locator('.cal-legend .cal-chip', { hasText: 'Travel' }).locator('.dot').evaluate((d) => getComputedStyle(d).backgroundColor) === 'rgb(0, 170, 85)', `${n}: in its colour`);
  await page.screenshot({ path: `${OUT}/calendar-types-${n}.png` });

  // Edit: rename and give Béré access.
  await part('edit');
  const own = page.locator('.cal-colour-list .cal-type-own');
  ok(await own.locator('input[type="color"]').inputValue() === '#00aa55', `${n}: its picker starts from its colour`);
  ok(await own.count() === 1 && await page.locator('.cal-colour-list .cal-type-edit').count() === 1, `${n}: only the one you added can be edited beyond its colour`);
  await own.locator('.cal-type-edit').click(); await page.waitForTimeout(200);
  await own.locator('input[type="text"]').fill('Trips');
  await own.locator('.cal-type-person', { hasText: 'Béré' }).locator('input').check();
  await own.locator('button', { hasText: 'Save' }).click(); await page.waitForTimeout(900);
  sent = await posts(page);
  ok(sent[1][0] === 'save' && sent[1][1].name === 'Trips' && JSON.stringify(sent[1][1].shared_with) === '["bere"]' && /^travel-/.test(sent[1][1].key), `${n}: renamed and shared (${JSON.stringify(sent[1])})`);
  ok((await chips(page)).includes('Trips') && !(await chips(page)).includes('Travel'), `${n}: the chip has its new name`);
  await page.screenshot({ path: `${OUT}/calendar-types-edit-${n}.png` });

  // Delete: asked what happens to its events; moved here.
  await part('delete');
  const del = page.locator('.cal-type-del');
  await del.click(); await page.waitForTimeout(500);
  const asks = await page.locator('.cal-types-panel .cal-type-form').last().textContent();
  ok(/Trips has 2 events/.test(asks) && await page.locator('.cal-type-move').isVisible() && await page.locator('.cal-type-gone').isVisible(), `${n}: delete asks: move them or delete them (${asks.slice(0, 60)})`);
  const targets = await page.locator('.cal-types-panel select option').allTextContents();
  ok(targets.join() === 'Yours,Household,Other', `${n}: move to another type you may change (${targets})`);
  await page.locator('.cal-types-panel select').selectOption('household');
  await page.screenshot({ path: `${OUT}/calendar-types-delete-${n}.png` });
  await page.locator('.cal-type-move').click(); await page.waitForTimeout(900);
  sent = await posts(page);
  const last = sent[sent.length - 1];
  ok(last[0] === 'delete' && last[1].events === 'move' && last[1].to === 'household', `${n}: moved to Household, then deleted (${JSON.stringify(last)})`);
  ok(!(await chips(page)).includes('Trips'), `${n}: its chip is gone`);

  // Delete with its events.
  await part('add');
  await page.locator('#cal-type-name').fill('Sport'); await page.locator('#cal-type-add').click(); await page.waitForTimeout(900);
  await part('delete');
  await page.locator('.cal-type-del').click(); await page.waitForTimeout(500);
  await page.locator('.cal-type-gone').click(); await page.waitForTimeout(900);
  sent = await posts(page);
  ok(sent[sent.length - 1][1].events === 'delete' && !(await chips(page)).includes('Sport'), `${n}: or deleted with its events`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
