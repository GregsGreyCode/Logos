// Ask is a widget (2 Dec: "the ask the agent bar should just be a widget"). It is moved, made wider or narrower and
// taken off or put back like the others, on a desktop and on a phone; one size only (no Compact/Full). Someone whose list
// was chosen before then gets it once, at the end of the list (the desktop's and a phone's own), full width at the bottom
// on a desktop; taken off, it stays off. Asking still opens the agent's chat. While arranging (2 Dec), Done and the Add
// row are at the top; Done packs Home up and goes back to its top.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const URL_HOME = `http://127.0.0.1:${process.env.PORT || 8779}/#/home`;
const TIPS = ['home', 'home.phone', 'home.2', 'agents', 'chat', 'notifications', 'routines'];
const OLD = ['weather', 'next', 'messages', 'coming', 'lights', 'lists'];       // a list chosen before Ask was a widget
const browser = await chromium.launch({ executablePath: process.env.CHROME });

// A login whose prefs are kept between page loads, as the server keeps them.
async function open(vp, mobile, prefs, extra = {}) {
  const state = { prefs: { tips_seen: TIPS, ...prefs }, puts: [] };
  const ctx = await browser.newContext({ viewport: vp, isMobile: mobile, hasTouch: mobile, ...extra });
  await ctx.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json(); me.prefs = { ...state.prefs }; await r.fulfill({ json: me }); });
  await ctx.route('**/api/v2/me/prefs', async (r) => {
    if (r.request().method() !== 'PUT') return r.continue();
    const b = r.request().postDataJSON(); state.puts.push(b); Object.assign(state.prefs, b); await r.fulfill({ json: state.prefs });
  });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(URL_HOME); await page.waitForTimeout(2200);
  return { ctx, page, state, errs };
}
const shownOrder = (page) => page.$$eval('.home-widgets > .home-widget:not(.off)', (els) => els.filter((e) => e.offsetParent).map((e) => e.dataset.widget));
const ASK = '.home-widget[data-widget="ask"]';

// ── Desktop ──
{
  const { ctx, page, state, errs } = await open({ width: 1440, height: 900 }, false, { widgets: OLD, widgets_v2: true });
  ok(JSON.stringify(state.prefs.widgets) === JSON.stringify([...OLD, 'ask']) && state.prefs.widgets_ask === true,
    `desktop: an older list gets Ask once, at its end (${state.prefs.widgets})`);
  ok(await page.locator(`.home-widgets.free > ${ASK}:not(.off)`).count() === 1 && await page.locator(`${ASK} form.home-ask textarea#home-ask`).count() === 1,
    'desktop: Ask is a widget on the grid, with its box');
  ok(await page.locator('.home > form.home-ask').count() === 0, 'desktop: no fixed Ask bar outside the widgets');
  const col = await page.$eval(ASK, (e) => e.style.gridColumn);
  const below = await page.$$eval('.home-widgets > .home-widget:not(.off)', (els) => {
    const ask = els.find((e) => e.dataset.widget === 'ask').getBoundingClientRect();
    return els.filter((e) => e.dataset.widget !== 'ask' && e.offsetParent).every((e) => e.getBoundingClientRect().bottom <= ask.top + 1);
  });
  ok(col === '1 / span 12' && below, `desktop: added, it is the whole width at the bottom, below everything (${col})`);
  await page.screenshot({ path: `${OUT}/ask-widget-desktop.png`, fullPage: true });

  // Edit: one size only, a preview; Done and the Add row at the top
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(500);
  ok(await page.locator(`${ASK} .widget-bar`).count() === 1 && await page.locator(`${ASK} .widget-size`).count() === 0
    && await page.locator('.home-widget[data-widget="weather"] .widget-size').count() === 1, 'desktop: in Edit it has its bar, without Compact/Full');
  ok(await page.$eval(`${ASK} form.home-ask`, (f) => f.inert) && await page.locator('#home-ask').isVisible(), 'desktop: in Edit its box shows, as a preview');
  const boardB = await page.locator('.home-widgets').boundingBox(), trayB = await page.locator('.home-tray').boundingBox();
  ok(await page.locator('.home-edit-link').innerText() === 'Done' && (await page.locator('.home-edit-link').boundingBox()).y < 60
    && await page.locator('.home-done-bar').count() === 0, 'desktop: Done at the top only');
  ok(trayB && trayB.y + trayB.height <= boardB.y + 1, 'desktop: the Add row above the widgets');

  // Dragged to the top (by its handle, to Weather's top-left corner)
  const hnd = page.locator(`${ASK} .widget-handle`);
  await hnd.scrollIntoViewIfNeeded();
  const hb = await hnd.boundingBox();
  await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2); await page.mouse.down();
  const wb = await page.locator('.home-widget[data-widget="weather"]').boundingBox();
  await page.mouse.move(wb.x + 6 + (hb.x + hb.width / 2 - (await page.locator(ASK).boundingBox()).x), wb.y + 6, { steps: 12 });
  await page.mouse.up(); await page.waitForTimeout(400);
  await page.evaluate(() => window.scrollTo(0, 0));
  ok(state.prefs.widget_grid && state.prefs.widget_grid.ask && state.prefs.widget_grid.ask.y === 0, `desktop: dragged to the top, kept (${JSON.stringify(state.prefs.widget_grid && state.prefs.widget_grid.ask)})`);
  ok(state.prefs.widget_grid.ask.h === 0, 'desktop: as tall as its content');
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(300);
  ok(!(await page.$eval('form.home-ask', (f) => f.inert)), 'desktop: Done: the box can be typed in again');
  await page.reload(); await page.waitForTimeout(2200);
  const top = await page.$$eval('.home-widgets > .home-widget:not(.off)', (els) => {
    const visible = els.filter((e) => e.offsetParent);
    const askTop = visible.find((e) => e.dataset.widget === 'ask').getBoundingClientRect().top;
    return visible.every((e) => e.getBoundingClientRect().top >= askTop - 1);
  });
  ok(top && (await page.$eval(ASK, (e) => e.style.gridRow)).startsWith('1 /'), 'desktop: after a reload it is still at the top');
  ok(!(state.prefs.widgets.filter((w) => w === 'ask').length > 1), 'desktop: Ask is in the list once');

  // Taken off, and it stays off after a reload (not added again)
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(400);
  await page.locator(`${ASK} .widget-remove`).click(); await page.waitForTimeout(400);
  ok(!(await shownOrder(page)).includes('ask') && !state.prefs.widgets.includes('ask') && await page.locator('.home-add', { hasText: 'Ask' }).count() === 1,
    'desktop: ✕ takes Ask off Home, and Add offers it');
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(300);
  await page.reload(); await page.waitForTimeout(2200);
  ok(!(await shownOrder(page)).includes('ask') && !state.prefs.widgets.includes('ask') && await page.locator('#home-ask').isVisible() === false,
    'desktop: taken off, it is not added again on the next visit');
  ok(errs.length === 0, `desktop: no page errors without Ask on Home ${errs.join(' | ')}`);

  // Put back: at the bottom, the whole width
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(400);
  await page.locator('.home-add', { hasText: 'Ask' }).click(); await page.waitForTimeout(500);
  const back = await page.$$eval('.home-widgets > .home-widget:not(.off)', (els) => {
    const ask = els.find((e) => e.dataset.widget === 'ask').getBoundingClientRect();
    return els.filter((e) => e.dataset.widget !== 'ask' && e.offsetParent).every((e) => e.getBoundingClientRect().bottom <= ask.top + 1);
  });
  ok(state.prefs.widgets.at(-1) === 'ask' && back && (await page.$eval(ASK, (e) => e.style.gridColumn)) === '1 / span 12', 'desktop: Add puts it back, the whole width at the bottom');
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(300);

  // Asking still opens the agent's chat
  await page.fill('#home-ask', 'What is on tomorrow?');
  await page.locator('#home-ask').press('Enter'); await page.waitForTimeout(800);
  ok(/^#\/chat\/gary/.test(await page.evaluate(() => location.hash)), `desktop: Enter asks, in the agent's chat (${await page.evaluate(() => location.hash)})`);
  ok(errs.length === 0, `desktop: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// ── Phone ──
{
  const own = [{ id: 'weather', size: 'full' }, { id: 'next', size: 'full' }, { id: 'lists', size: 'compact' }];
  const { ctx, page, state, errs } = await open({ width: 412, height: 915 }, true, { widgets: OLD, widgets_v2: true, phone_layout: 'own', widget_phone: own });
  ok(JSON.stringify(state.prefs.widget_phone.map((i) => i.id)) === JSON.stringify(['weather', 'next', 'lists', 'ask']) && state.prefs.widgets.at(-1) === 'ask',
    `phone: its own list gets Ask once, at its end, and so does the desktop's (${state.prefs.widget_phone.map((i) => i.id)})`);
  ok((await shownOrder(page)).at(-1) === 'ask', `phone: Ask is in the list, last (${await shownOrder(page)})`);
  const sticky = await page.$eval(ASK, (s) => [s, s.querySelector('form')].some((e) => getComputedStyle(e).position === 'sticky' || getComputedStyle(e).position === 'fixed'));
  const askB = await page.locator(ASK).boundingBox(), nextB = await page.locator('.home-widget[data-widget="lists"]').boundingBox();
  ok(!sticky && askB.y >= nextB.y + nextB.height - 1, 'phone: it is not pinned above the tabs: it sits after the widget before it');
  await page.screenshot({ path: `${OUT}/ask-widget-phone.png`, fullPage: true });
  await page.locator('.home-edit-foot').click(); await page.waitForTimeout(500);
  ok(await page.locator(`${ASK} .widget-size`).count() === 0 && await page.locator(`${ASK} .widget-step`).count() === 2, 'phone: in Edit, Up and Down, no Compact/Full');
  const done = page.locator('.home-edit-link');
  const db = await done.boundingBox();
  ok(await done.isVisible() && (await done.innerText()) === 'Done' && db.y >= 0 && db.y < 200, `phone: Done in view at the top, from the foot of Home (${Math.round(db.y)})`);
  await page.locator(`${ASK} > .widget-tag`).focus();          // a phone: its controls show once it is picked (2 Dec)
  await page.locator(`${ASK} .widget-step[aria-label="Move Ask up"]`).click(); await page.waitForTimeout(300);
  await page.locator(`${ASK} .widget-step[aria-label="Move Ask up"]`).click(); await page.waitForTimeout(300);
  ok(JSON.stringify(state.prefs.widget_phone.map((i) => i.id)) === JSON.stringify(['weather', 'ask', 'next', 'lists']) && (await shownOrder(page))[1] === 'ask',
    `phone: moved up twice, kept in the phone's own list (${state.prefs.widget_phone.map((i) => i.id)})`);
  await page.locator(`${ASK} .widget-remove`).click(); await page.waitForTimeout(300);
  await done.click(); await page.waitForTimeout(1200);
  ok(await page.evaluate(() => window.scrollY) === 0, 'phone: Done goes back to the top of Home');
  await page.reload(); await page.waitForTimeout(2200);
  ok(!(await shownOrder(page)).includes('ask') && !state.prefs.widget_phone.some((i) => i.id === 'ask'), 'phone: taken off, it is not added again');
  ok(errs.length === 0, `phone: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// A new person: Ask is in the default list, last; nothing to add. (Animations off: Done goes to the top at once.)
{
  const { ctx, page, state, errs } = await open({ width: 1440, height: 600 }, false, { animations: 'off' }, { reducedMotion: 'reduce' });
  ok((await shownOrder(page)).at(-1) === 'ask' && !state.puts.some((p) => p.widgets), `new person: Ask is on Home by default, last, without changing their list (${await shownOrder(page)})`);
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(400);
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await page.waitForTimeout(200);
  const was = await page.evaluate(() => window.scrollY);
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(60);
  ok(was > 0 && await page.evaluate(() => window.scrollY) === 0, `Animations off: Done goes back to the top at once (from ${was})`);
  ok(errs.length === 0, `new person: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
