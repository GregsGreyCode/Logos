// Settings › Who can see what (4 Dec: a table): what others can see about you, from your own setup (/api/v2/me/visibility,
// as serve.py answers it with the real table, gateway/visibility_facts.py COLUMNS × ROWS).
// Phone (412) and desktop (1440): in the You group of the list, under Quick commands and above Tips; a desktop draws the
// grid (your things × who), a phone the "Who" picker over a list; the columns named from your own data (Béla, her
// agent, the household agent, Béla as your household's admin, You managing Logos); your own facts under a row (your
// calendars and with whom, your mailbox, your voice print, the Advisor); an answer (or a row's title, or Enter on it)
// opens its full sentence, aria-expanded; What leaves this machine and the honest server note always in view; linked
// from Your account and from Permissions; no sideways scrolling, no errors. The cells a setting decides (worked out by
// gateway/visibility_live.py from serve.py's made-up configuration) carry a small "from your current settings" mark,
// said in words, and their opened sentence links to where that setting is changed; no "—" is left.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const mob of [true, false]) {
  const size = mob ? 'phone' : 'desktop';
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const tap = (loc) => (mob ? loc.tap() : loc.click());
  // In the list, in the You group, under Quick commands and above Tips.
  await page.goto(`${BASE}/#/settings${mob ? '' : '/privacy'}`);
  await page.waitForSelector('.set-index', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(400);
  const you = await page.$$eval('.set-index .set-group', (gs) => {
    const g = gs.find((x) => (x.querySelector('.set-group-title') || {}).textContent === 'You');
    return g ? [...g.querySelectorAll('a.set-row')].map((r) => r.getAttribute('href')) : [];
  });
  const at = you.indexOf('#/settings/privacy');
  // Sign-in (passkeys and the app lock, 5 Dec) is always there now, after it.
  ok(at > 0 && you[at - 1] === '#/settings/notifications' && (at === you.length - 1 || (at === you.length - 2 && you[at + 1] === '#/settings/signin')), `${size}: "Who can see what" in the You group, under Notifications, last but for Sign-in (${at})`);
  if (mob) {
    await page.locator('a.set-row[href="#/settings/privacy"]').evaluate((e) => e.scrollIntoView({ block: 'center' }));
    await page.waitForTimeout(200);
    await page.screenshot({ path: `${OUT}/who-list-phone.png` });
  }
  await page.goto(`${BASE}/#/settings/privacy`);
  await page.waitForSelector('.wsw-who', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(300);
  const grid = page.locator('.wsw-grid'), picks = page.locator('.wsw-picks');
  ok(mob ? (!(await grid.isVisible()) && await picks.isVisible()) : (await grid.isVisible() && !(await picks.isVisible())),
    `${size}: ${mob ? 'the Who picker, not the grid' : 'the grid, not the picker'}`);
  const text = (sel) => page.locator(sel).first().innerText().catch(() => '');
  if (!mob) {
    await page.screenshot({ path: `${OUT}/who-list-desktop.png` });
    const heads = await page.$$eval('.wsw-grid thead th[data-col]', (ths) => ths.map((t) => [t.dataset.col, t.querySelector('.wsw-col-who').textContent]));
    ok(JSON.stringify(heads) === JSON.stringify([['household', 'Béla'], ['agents', "Béla's agent"], ['home', 'Your household’s agent'], ['hh_admin', 'Béla'], ['logos', 'You']]),
      `${size}: the columns by name (${heads.map((x) => x[1]).join(' | ')})`);
    ok(await page.locator('.wsw-grid thead th[data-col="home"] .wsw-col-title').textContent() === 'Household agent', `${size}: the household agent's column is titled by its name`);
    const cell = (r, c) => text(`.wsw-grid tr[data-row="${r}"] td[data-col="${c}"] .wsw-short`);
    ok(await cell('calendar', 'household') === 'see and change' && await cell('calendar', 'home') === 'busy times only' && await cell('calendar', 'agents') === 'read in full',
      `${size}: your own calendar: your household see and change it, Home busy times only, their agents read it in full`);
    ok(await cell('email', 'hh_admin') === 'mailbox count only' && await cell('chats', 'logos') === '✗' && await cell('chats', 'agents') === '✗',
      `${size}: short answers: a few words or ✗`);
    ok(await page.locator('.wsw-grid .wsw-unknown').count() === 0, `${size}: no "—" left`);
    // The settings mark: on the cells a setting decides, not on the others; said in words.
    const marked = (r, c) => page.locator(`.wsw-grid tr[data-row="${r}"] td[data-col="${c}"] .wsw-live`).count();
    ok(await marked('calendar', 'agents') === 1 && await marked('private_cals', 'household') === 1 && await marked('chats', 'household') === 1
      && await marked('chats', 'logos') === 0 && await marked('recordings', 'home') === 0, `${size}: the settings mark on config cells only`);
    ok(/from your current settings/.test(await page.locator('.wsw-grid tr[data-row="calendar"] td[data-col="agents"] .wsw-cell').getAttribute('aria-label'))
      && /from your current settings/.test(await text('.wsw-grid tr[data-row="calendar"] td[data-col="agents"] .visually-hidden')), `${size}: the mark said in words`);
    const ag = page.locator('.wsw-grid tr[data-row="calendar"] td[data-col="agents"] .wsw-cell');
    await ag.click();
    const agDet = page.locator('.wsw-grid tr[data-row="calendar"] + tr .wsw-detail');
    ok(/Worked out from your current settings/.test(await agDet.innerText()) && await agDet.locator('a[href="#/settings/permissions?agent=bela&cell=calendar.people_read"]').count() === 1,
      `${size}: an opened config cell says so and links to where it is set`);
    await page.screenshot({ path: `${OUT}/who-live-open-desktop.png` });
    await ag.click();
    const pc = page.locator('.wsw-grid tr[data-row="private_cals"] td[data-col="household"] .wsw-cell');
    ok(await text('.wsw-grid tr[data-row="private_cals"] td[data-col="household"] .wsw-short') === '1 of 2 shared', `${size}: Calendars you add: 1 of 2 shared, from the calendars file`);
    await pc.click();
    ok(/Football: Béla/.test(await text('.wsw-grid tr[data-row="private_cals"] + tr .wsw-detail')) && await page.locator('.wsw-grid tr[data-row="private_cals"] + tr .wsw-detail a[href="#/calendar"]').count() === 1,
      `${size}: and says with whom, linking to the Calendar`);
    await pc.click();
    const rows = await page.locator('.wsw-grid tr.wsw-r').count();
    ok(rows >= 15 && await page.locator('.wsw-grid td .wsw-cell').count() === rows * 5, `${size}: ${rows} rows, five answers each`);
    ok(/Football: Béla · Gym: only you/.test(await text('.wsw-grid tr[data-row="private_cals"] th')) && /1 mailbox connected/.test(await text('.wsw-grid tr[data-row="email"] th'))
      && /Learning/.test(await text('.wsw-grid tr[data-row="voice_print"] th')) && /On for you/.test(await text('.wsw-grid tr[data-row="advisor"] th')),
    `${size}: your own facts under the rows (your calendars and with whom, your mailbox, voice print, Advisor)`);
    // A cell opens its sentence; again closes it; Enter on a focused cell opens it too; a row's title opens all five.
    const c = page.locator('.wsw-grid tr[data-row="calendar"] td[data-col="home"] .wsw-cell');
    await c.click();
    const det = page.locator('.wsw-grid tr[data-row="calendar"] + tr .wsw-detail');
    ok(await c.getAttribute('aria-expanded') === 'true' && await det.isVisible() && /only when you are busy/.test(await det.innerText()), `${size}: a cell opens its full sentence (aria-expanded)`);
    await page.screenshot({ path: `${OUT}/who-grid-open-desktop.png` });
    await c.click();
    ok(await c.getAttribute('aria-expanded') === 'false' && !(await det.isVisible()), `${size}: and closes it again`);
    const k = page.locator('.wsw-grid tr[data-row="email"] td[data-col="logos"] .wsw-cell');
    await k.focus(); await page.keyboard.press('Enter');
    ok(await k.getAttribute('aria-expanded') === 'true' && /never their addresses/.test(await text('.wsw-grid tr[data-row="email"] + tr .wsw-detail')), `${size}: from the keyboard too`);
    await page.locator('.wsw-grid tr[data-row="voice_print"] .wsw-rowbtn').click();
    ok(await page.locator('.wsw-grid tr[data-row="voice_print"] + tr .wsw-sentence').count() === 5, `${size}: a row's title opens all five`);
    await page.locator('.wsw-grid tr[data-row="voice_print"] .wsw-rowbtn').click();
    ok(await page.locator('.wsw-grid tr[data-row="voice_print"] + tr .wsw-detail').isHidden(), `${size}: and closes them`);
    await page.locator('.wsw-grid tr[data-row="email"] td[data-col="logos"] .wsw-cell').click();
    ok(await page.locator('.wsw-grid .wsw-detail-row:not([hidden])').count() === 0, `${size}: the email sentence closed again`);
    await page.screenshot({ path: `${OUT}/who-grid-desktop.png` });
    await page.screenshot({ path: `${OUT}/who-live-grid-desktop.png`, fullPage: true });
    await page.locator('.wsw-grid tr[data-row="calendar"] .wsw-rowbtn').click();
    ok(await page.locator('.wsw-grid tr[data-row="calendar"] + tr .wsw-detail').isVisible(), `${size}: a row opened`);
    await page.screenshot({ path: `${OUT}/who-grid-row-open-desktop.png` });
  } else {
    const pick = (name) => tap(page.locator('.wsw-pick', { hasText: new RegExp(`^${name}$`) }));
    const tabs = await page.$$eval('.wsw-pick', (bs) => bs.map((b) => b.textContent));
    ok(JSON.stringify(tabs) === JSON.stringify(['Household', 'Agents', 'Household agent', 'Admin', 'Logos']), `${size}: Who: ${tabs.join(' · ')}`);
    ok(await page.locator('.wsw-pick[aria-selected="true"]').textContent() === 'Household' && /Béla/.test(await text('.wsw-pick-who')), `${size}: Household first, by name`);
    const what = (r) => text(`.wsw-list .wsw-item[data-row="${r}"] .wsw-item-what .wsw-short`);
    ok(await what('calendar') === 'see and change' && await what('email') === '✗', `${size}: your things and what they see`);
    ok(await page.locator('.wsw-list .wsw-unknown').count() === 0, `${size}: no "—" left`);
    await pick('Agents');
    ok(await what('calendar') === 'read in full' && await page.locator('.wsw-list .wsw-item[data-row="calendar"] .wsw-live').count() === 1
      && await page.locator('.wsw-list .wsw-item[data-row="recordings"] .wsw-live').count() === 0, `${size}: Agents picked: the settings mark on config answers only`);
    await page.screenshot({ path: `${OUT}/who-live-phone-agents.png` });
    const agItem = page.locator('.wsw-list .wsw-item[data-row="calendar"]');
    await tap(agItem);
    const agBox = '.wsw-list .wsw-li:has(.wsw-item[data-row="calendar"]) .wsw-detail';
    ok(/Worked out from your current settings/.test(await text(agBox)) && await page.locator(`${agBox} a[href^="#/settings/permissions"]`).count() === 1,
      `${size}: an opened config answer links to where it is set`);
    await page.screenshot({ path: `${OUT}/who-live-phone-agents-open.png` });
    await tap(agItem);
    await pick('Household');
    ok(/Football: Béla · Gym: only you/.test(await text('.wsw-list .wsw-item[data-row="private_cals"]')), `${size}: your own calendars and with whom`);
    await page.screenshot({ path: `${OUT}/who-phone-household.png` });
    await pick('Household agent');
    ok(await what('calendar') === 'busy times only' && /Your household’s agent/.test(await text('.wsw-pick-who')), `${size}: the household agent picked, by its name: busy times only`);
    const item = page.locator('.wsw-list .wsw-item[data-row="calendar"]');
    await tap(item);
    ok(await item.getAttribute('aria-expanded') === 'true' && /only when you are busy/.test(await text('.wsw-list .wsw-li:has(.wsw-item[data-row="calendar"]) .wsw-detail')),
      `${size}: tapping one opens its sentence`);
    await page.screenshot({ path: `${OUT}/who-phone-home-open.png` });
    await pick('Admin');
    ok(await what('email') === 'mailbox count only' && /Béla/.test(await text('.wsw-pick-who')), `${size}: Admin picked: your household's admin, by name`);
    await page.screenshot({ path: `${OUT}/who-phone-admin.png` });
    await pick('Logos');
    ok(/You/.test(await text('.wsw-pick-who')) && await what('signin') === 'sign-in email', `${size}: Logos picked: you manage Logos`);
    await page.locator('.wsw-pick[aria-selected="true"]').focus(); await page.keyboard.press('ArrowLeft');
    ok(await page.locator('.wsw-pick[aria-selected="true"]').textContent() === 'Admin', `${size}: the arrow keys move along the picker`);
  }
  ok(!(await page.locator('.wsw-leaves').count()) && !/What leaves this machine/.test(await text('.settings-body')), `${size}: no "What leaves this machine" (4 Dec: the table only)`);
  ok(!(await page.locator('.wsw-machine').count()) && !/The Logos machine itself|Small things/.test(await text('.settings-body')), `${size}: no advice about the machine itself (4 Dec: the page says who sees what, nothing more)`);
  ok(!/Element/.test(await text('.settings-body')), `${size}: no Element X wording`);
  if (mob) await page.screenshot({ path: `${OUT}/who-phone-full.png`, fullPage: true });
  if (mob) { await page.goto(`${BASE}/#/settings/privacy`); await page.waitForSelector('.wsw-who'); await page.waitForTimeout(300); await page.screenshot({ path: `${OUT}/who-live-phone-grid.png` }); }
  ok((await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)) <= 0, `${size}: no sideways scrolling`);
  // Linked from Your account and from Permissions.
  await page.goto(`${BASE}/#/settings/account`);
  await page.waitForSelector('.wsw-link', { timeout: 5000 }).catch(() => {});
  ok(await page.locator('.wsw-link a[href="#/settings/privacy"], a.wsw-link[href="#/settings/privacy"]').count() === 1, `${size}: linked from Your account`);
  await page.goto(`${BASE}/#/settings/permissions`);
  await page.waitForSelector('.st-intro .st-more-btn', { timeout: 10000 }).catch(() => {});
  await page.locator('.st-intro .st-more-btn').first().click().catch(() => {});
  ok(await page.locator('.st-intro a[href="#/settings/privacy"]').count() === 1, `${size}: linked from Permissions (its More ›)`);
  ok(errs.length === 0, `${size}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}

// Another look: the grid in Terminal HUD and the picker in Paper & ink, light.
for (const [look, theme, mob] of [['hud', 'dark', false], ['paper', 'light', true]]) {
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  await page.goto(`${BASE}/#/settings/privacy`);
  await page.waitForSelector('.wsw-who', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(500);
  await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.mode = t; d.dataset.theme = t; }, [look, theme]);
  const on = await page.evaluate(() => [document.documentElement.dataset.look, document.documentElement.dataset.theme]);
  if (mob) { await page.locator('.wsw-pick', { hasText: /^Agents$/ }).tap(); await page.locator('.wsw-item[data-row="calendar"]').tap(); }
  else await page.locator('.wsw-grid tr[data-row="lists"] td[data-col="home"] .wsw-cell').click();
  if (!mob) await page.locator('.wsw-grid tr[data-row="calendar"]').scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/who-${look}-${mob ? 'phone' : 'desktop'}.png` });
  ok(await page.locator(mob ? '.wsw-list' : '.wsw-grid').isVisible(), `${look} (${on.join(' ')}): the ${mob ? 'list' : 'grid'} drawn`);
  await ctx.close();
}
await browser.close();
