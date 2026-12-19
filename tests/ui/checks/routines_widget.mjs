// Home's Routines widget (17 Dec): a button for each routine the person chose, in their order; a press runs it now
// (POST …/routines/spoken/<id>/press), busy then done or failed in words, once however often it is tapped. Choosing: the
// widget's own "Choose routines" (and Edit › Set up…), kept as the `routines_home` pref. A routine deleted or renamed:
// the button goes or follows. No routines at all: it points to the Routines page. Phone and desktop, Full and Compact.
// Everything the page asks is answered here (page.route), the stand-in server is only the page's shell.
import { createRequire } from 'module';
import { editCopies } from '../device-store.mjs';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
import { routeAll } from '../widget-fixtures.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ROUTINES = () => [
  { key: 'gary/a1', name: 'Movie time', agent: "Gary's agent", kind: 'say' },
  { key: 'household/a2', name: 'Good night', agent: 'Household agent', kind: 'say' },
  { key: 'gary/a3', name: 'Tea time', agent: "Gary's agent", kind: 'say' }];
const fits = (page) => page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1);

for (const [w, hgt, mob, n, size] of [[412, 915, true, 'phone', 'full'], [1440, 900, false, 'desktop', 'full'], [412, 915, true, 'phone-compact', 'compact']]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const st = await routeAll(page, { widgets: ['routines'], prefs: { routines_home: [], widget_phone: [{ id: 'routines', size }], widget_sizes: { routines: size } } });
  const fake = { avail: [], presses: [], reply: { status: 200, json: { reply: 'Done.', run: 'r1', asked: false, problems: 0 } }, delay: 0 };
  await page.route(/\/api\/v2\/widgets\/routines$/, (r) => r.fulfill({ json: { state: 'ok', summary: '', at: Date.now() / 1000, routines: fake.avail } }));
  await page.route(/\/routines\/spoken\/\w+\/press$/, async (r) => {
    fake.presses.push(new URL(r.request().url()).pathname);
    if (fake.delay) await new Promise((res) => setTimeout(res, fake.delay));
    await r.fulfill(fake.reply);
  });
  const open = async () => {
    await editCopies(page, '/api/v2/widgets/routines', () => null);
    await page.goto('about:blank'); await page.goto(`${base}/#/home`); await until(async () => await page.locator('.w-routines-in').count() === 1);
  };
  await page.goto(`${base}/#/settings`); await page.waitForTimeout(500);
  const wdg = page.locator('.w-routines-in');
  const names = async () => (await wdg.locator('.w-routine-name').allTextContents());
  const shot = (what) => page.screenshot({ path: `${OUT}/routines-widget-${n}-${what}.png` });
  const compact = size === 'compact';

  // No routines at all: it says so and points to the Routines page.
  fake.avail = []; await open();
  ok(/No routines yet/.test(await wdg.textContent()) && await wdg.getByRole('link', { name: 'Open Routines' }).getAttribute('href') === '#/agents', `${n}: no routines at all: said, with a link to the Routines page`);
  ok(await wdg.getByRole('button').count() === 0, `${n}: no buttons when there are no routines`);
  await shot('no-routines');

  // Routines, none chosen: the one way to choose.
  fake.avail = ROUTINES(); await open();
  ok(await wdg.getByRole('button').count() === 1 && await wdg.getByRole('button', { name: 'Choose routines' }).isVisible(), `${n}: none chosen: one button, Choose routines`);
  await shot('empty');
  await wdg.getByRole('button', { name: 'Choose routines' }).click();
  for (const name of ['Movie time', 'Good night', 'Tea time']) ok(await wdg.getByRole('checkbox', { name }).count() === 1, `${n}: ${name} can be chosen`);
  await shot('choosing');
  await wdg.getByRole('checkbox', { name: 'Tea time' }).check();
  await wdg.getByRole('checkbox', { name: 'Movie time' }).check();
  ok(await until(async () => JSON.stringify(st.prefs.routines_home) === JSON.stringify(['gary/a3', 'gary/a1'])), `${n}: the choice is kept in the order made (${JSON.stringify(st.prefs.routines_home)})`);
  await wdg.getByRole('button', { name: 'Move Movie time up' }).click();
  ok(await until(async () => JSON.stringify(st.prefs.routines_home) === JSON.stringify(['gary/a1', 'gary/a3'])), `${n}: ↑ changes the order`);
  await wdg.getByRole('checkbox', { name: 'Good night' }).check();
  ok(await wdg.getByRole('checkbox', { name: 'Movie time' }).isChecked(), `${n}: choosing another keeps the rest`);
  await wdg.getByRole('button', { name: 'Done' }).click();
  ok((await names()).join() === 'Movie time,Tea time,Good night', `${n}: Done: a button for each, in order (${(await names()).join()})`);
  ok(await fits(page), `${n}: nothing wider than the screen`);
  await shot('three-buttons');
  const rest = await wdg.getByRole('button', { name: 'Movie time' }).boundingBox();
  ok(rest.height >= 44, `${n}: a button at rest is at least 44 px high (${Math.round(rest.height)})`);
  ok(await wdg.locator('.w-routine-btn').first().evaluate((b) => b.querySelector('.w-routine-state').textContent === ''), `${n}: at rest a button is its name alone`);

  // Home › Edit › Set up… opens the same choosing.
  await page.getByRole('button', { name: /^Edit( Home)?$/ }).first().click();
  if (mob) await page.getByRole('button', { name: 'Routines: its controls' }).focus();     // picked, the keyboard's way
  await page.getByRole('button', { name: 'Set up…' }).click();
  ok(await until(async () => await wdg.getByRole('checkbox').count() === 3 && await wdg.getByRole('checkbox', { name: 'Movie time' }).isChecked()), `${n}: Edit › Set up… opens the choosing`);
  await wdg.getByRole('checkbox', { name: 'Good night' }).uncheck();
  ok(await until(async () => JSON.stringify(st.prefs.routines_home) === JSON.stringify(['gary/a1', 'gary/a3'])), `${n}: unticking from Edit › Set up… is kept`);
  await wdg.getByRole('checkbox', { name: 'Good night' }).check();
  await wdg.getByRole('button', { name: 'Done' }).click();
  ok((await names()).join() === 'Movie time,Tea time,Good night', `${n}: Done in Edit: the buttons again (${(await names()).join()})`);
  await open();

  // A press: busy while it runs, once for a double tap, then done in words.
  fake.delay = 800; fake.presses.length = 0;
  const movie = wdg.getByRole('button', { name: 'Movie time' });
  if (mob) { await movie.tap(); await movie.tap({ timeout: 300 }).catch(() => {}); } else await movie.dblclick();
  ok(await until(async () => /Running/.test(await movie.textContent()) && await movie.isDisabled()), `${n}: busy: it says Running… and cannot be pressed again`);
  const busyBox = await movie.boundingBox();
  ok(Math.abs(busyBox.width - rest.width) < 1 && Math.abs(busyBox.height - rest.height) < 1, `${n}: busy: the button keeps its size`);
  ok(/^Movie time/.test(await movie.getAttribute('aria-label')), `${n}: while busy its accessible name still has the routine's name (${await movie.getAttribute('aria-label')})`);
  await shot('one-busy');
  ok(await until(async () => /Done/.test(await movie.textContent())), `${n}: then Done`);
  ok(fake.presses.length === 1 && fake.presses[0] === '/api/v2/agents/gary/routines/spoken/a1/press', `${n}: a double tap runs it once (${fake.presses.join(' ')})`);
  // 19 Dec: a press that ran tells the page (the Timers widget looks again at once); one that failed does not.
  await page.evaluate(() => { window.__ran = 0; window.addEventListener('logos:routine-ran', () => { window.__ran += 1; }); });
  await until(async () => !/Running/.test(await movie.textContent()));
  await movie.click(); await until(async () => await page.evaluate(() => window.__ran) === 1, 3000);
  ok(await page.evaluate(() => window.__ran) === 1, `${n}: a routine that ran says so to the page, once`);
  fake.presses.length = 1;
  ok(await until(async () => !/Done/.test(await movie.textContent()), 5000), `${n}: Done goes after a moment`);
  ok(await movie.isEnabled(), `${n}: and it can be pressed again`);

  // The keyboard: Enter presses it and the focus stays on it.
  fake.delay = 0; fake.presses.length = 0;
  await page.getByRole('button', { name: 'Tea time' }).focus(); await page.keyboard.press('Enter');
  ok(await until(async () => fake.presses.length === 1 && /spoken\/a3\/press/.test(fake.presses[0])), `${n}: Enter on a button runs it`);
  ok(await until(async () => await page.evaluate(() => document.activeElement && document.activeElement.dataset.key) === 'gary/a3'), `${n}: the focus stays on the button`);

  // Failed: the server's words, and Failed on the button.
  await page.waitForTimeout(2800);
  fake.reply = { status: 200, json: { reply: '', run: '', asked: false, problems: 0, steps: 0, again: true } };
  await page.getByRole('button', { name: 'Good night' }).click();
  ok(await until(async () => /Started elsewhere/.test(await page.getByRole('button', { name: 'Good night' }).textContent())
    && !/Done/.test(await page.getByRole('button', { name: 'Good night' }).textContent())), `${n}: a press another device just made is "Started elsewhere", not Done`);
  await page.waitForTimeout(2800);
  fake.reply = { status: 409, json: { error: 'refused', message: 'That routine is off. Turn it on in Routines.' } };
  await page.getByRole('button', { name: 'Good night' }).click();
  ok(await until(async () => /Failed/.test(await page.getByRole('button', { name: 'Good night' }).textContent())
    && /Good night: That routine is off/.test(await wdg.locator('.w-routines-said').textContent())), `${n}: refused: Failed, and what happened is said`);
  ok(await wdg.locator('.w-routines-said.notice').getAttribute('role') === 'alert', `${n}: the failure is in the app's notice style, as an alert`);
  await shot('one-failed');
  // The server cannot be reached.
  fake.reply = { status: 500, json: {} };
  await page.getByRole('button', { name: 'Tea time' }).click();
  ok(await until(async () => /Tea time: Logos could not run it/.test(await wdg.locator('.w-routines-said').textContent())), `${n}: a server error is said in words`);
  // It ran, but a step was not done.
  fake.reply = { status: 200, json: { reply: 'One step could not be done', run: 'r2', asked: false, problems: 1, steps: 2 } };
  await page.getByRole('button', { name: 'Movie time' }).click();
  ok(await until(async () => /Movie time: partly done. One step was not done/.test(await wdg.locator('.w-routines-said').textContent())
    && /Partly done/.test(await page.getByRole('button', { name: 'Movie time' }).textContent())), `${n}: a step not done is Partly done, said in words`);
  await page.waitForTimeout(5200);
  fake.reply = { status: 200, json: { reply: 'Done.', run: 'r3', asked: true, problems: 0, steps: 2 } };
  await page.getByRole('button', { name: 'Tea time' }).click();
  ok(await until(async () => /Asked/.test(await page.getByRole('button', { name: 'Tea time' }).textContent())), `${n}: a last step handed to the agent says Asked, not Done`);
  await page.waitForTimeout(2800);
  fake.reply = { status: 200, json: { reply: 'Done.', run: 'r1', asked: false, problems: 0 } };
  await page.waitForTimeout(5200);
  await page.getByRole('button', { name: 'Tea time' }).click();
  ok(await until(async () => await wdg.locator('.w-routines-said').isHidden()), `${n}: the next good press clears the failure line`);

  // Turned off: kept, greyed out, a press does nothing; the choosing still lists it.
  await page.waitForTimeout(5200);
  fake.avail = ROUTINES().map((r) => (r.key === 'gary/a3' ? { ...r, on: false } : r)); await open();
  const tea = wdg.getByRole('button', { name: 'Tea time' });
  ok(await tea.count() === 1 && /Off/.test(await tea.textContent()) && await tea.getAttribute('aria-disabled') === 'true', `${n}: a routine turned off keeps a greyed-out button that says Off`);
  ok(/Tea time/.test(await tea.locator('.w-routine-name').textContent()) && await tea.locator('.w-routine-name').evaluate((e) => getComputedStyle(e).opacity) === '1'
    && await tea.getByText('Off', { exact: true }).isVisible(), `${n}: the off button still shows its name, with Off beside it`);
  ok(await tea.getAttribute('aria-label') === 'Tea time, off', `${n}: its accessible name is "Tea time, off"`);
  fake.avail = ROUTINES().map((r) => (r.key === 'gary/a3' ? { ...r, on: false, name: 'A very long routine name for a small button' } : r)); await open();
  await page.addStyleTag({ content: '.w-routine-grid { width: 160px !important; }' });
  const long = wdg.locator('.w-routine-btn.is-off');
  ok(await long.locator('.w-routine-name').evaluate((e) => e.scrollWidth > e.clientWidth) && await long.getByText('Off', { exact: true }).isVisible()
    && (await long.locator('.w-routine-offtag').boundingBox()).x + 1 >= (await long.boundingBox()).x, `${n}: at 160 px a long name is cut with an ellipsis and Off stays visible`);
  fake.avail = ROUTINES().map((r) => (r.key === 'gary/a3' ? { ...r, on: false } : r)); await open();
  fake.presses.length = 0; await tea.click({ force: true }); await page.waitForTimeout(400);
  ok(fake.presses.length === 0, `${n}: pressing a greyed-out button does nothing`);
  await shot('one-off');
  await page.getByRole('button', { name: /^Edit( Home)?$/ }).first().click();
  if (mob) await page.getByRole('button', { name: 'Routines: its controls' }).focus();
  await page.getByRole('button', { name: 'Set up…' }).click();
  ok(await until(async () => await wdg.getByRole('checkbox', { name: 'Tea time (off)' }).isChecked()), `${n}: the choosing lists it, still ticked, marked off`);
  await open();

  // Renamed: the new name. Deleted: no button, no error. All deleted: points to the Routines page.
  await page.waitForTimeout(5200);
  fake.avail = ROUTINES().map((r) => (r.key === 'gary/a1' ? { ...r, name: 'Cinema night' } : r)); await open();
  ok((await names()).join() === 'Cinema night,Tea time,Good night', `${n}: a renamed routine shows its new name (${(await names()).join()})`);
  fake.avail = ROUTINES().filter((r) => r.key !== 'gary/a3'); await open();
  ok((await names()).join() === 'Movie time,Good night' && await wdg.getByRole('button', { name: 'Tea time' }).count() === 0, `${n}: a deleted routine's button is gone (${(await names()).join()})`);
  fake.avail = ROUTINES().filter((r) => r.key === 'household/a2'); st.prefs.routines_home = ['gary/a1', 'gary/a3']; await open();
  ok(await wdg.getByRole('button', { name: 'Choose routines' }).count() === 1 && await wdg.locator('.w-routine-btn').count() === 0, `${n}: every chosen one deleted: back to Choose routines`);
  fake.avail = []; await open();
  ok(/No routines yet/.test(await wdg.textContent()), `${n}: none left at all: points to the Routines page`);
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await page.close();
}
await browser.close();
