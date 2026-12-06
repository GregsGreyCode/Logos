// Edit on a phone is a true preview too (2 Dec: "make the phone's Edit a true preview too"), as on a desktop: every widget
// exactly as after Done (its own heading, full colour, the same size and place); a widget without a heading of its own has a
// small name tag on its outline. Its controls are not always there: a tap on a widget picks it (solid outline) and its controls
// float over its top edge in a pill; a tap on another moves it, a tap on nothing or Done clears it. Up/Down, Compact/Full and ✕
// work from the pill; a long press still picks a widget up and drags it; the pill always fits the screen.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const TIPS = ['home', 'home.phone', 'home.2', 'agents', 'chat', 'notifications', 'routines'];
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [W, H] of [[412, 915], [360, 780]]) {
  const store = {};
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  await ctx.route('**/api/v2/me/prefs', async (r) => { Object.assign(store, JSON.parse(r.request().postData() || '{}')); await r.fulfill({ json: { ok: true } }); });
  await ctx.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const d = await res.json(); d.prefs = { ...d.prefs, tips_seen: TIPS, ...JSON.parse(JSON.stringify(store)) }; await r.fulfill({ json: d }); });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}#/home`); await page.waitForTimeout(2500);
  const P = `${W}px:`;
  const wid = (id) => page.locator(`.home-widgets > .home-widget[data-widget="${id}"]`);
  const ids = () => page.$$eval('.home-widgets > .home-widget:not(.off)', (els) => els.filter((e) => getComputedStyle(e).display !== 'none').map((e) => e.dataset.widget));
  // Every widget's box, from the board's top left (the band with Done and the Add row above it are Edit's own)
  const boxes = () => page.evaluate(() => {
    const board = document.querySelector('.home-widgets').getBoundingClientRect();
    return Object.fromEntries([...document.querySelectorAll('.home-widgets > .home-widget:not(.off)')].filter((e) => getComputedStyle(e).display !== 'none')
      .map((e) => { const r = e.getBoundingClientRect(); return [e.dataset.widget, { x: r.left - board.left, y: r.top - board.top, w: r.width, h: r.height }]; }));
  });
  // The pills to be seen: [{id, l, r, t, b}]
  const pills = () => page.$$eval('.home-widgets > .home-widget > .widget-pill', (els) => els.filter((e) => getComputedStyle(e).visibility === 'visible')
    .map((e) => { const r = e.getBoundingClientRect(); return { id: e.parentElement.dataset.widget, l: r.left, r: r.right, t: r.top, b: r.bottom, rows: Math.round(r.height / 30) }; }));
  // A tap on a widget's own content (not a control): at the middle of its lower half
  const tapOn = async (id) => {
    await wid(id).evaluate((e) => e.scrollIntoView({ block: 'center' })); await page.waitForTimeout(150);
    const b = await wid(id).boundingBox();
    await page.touchscreen.tap(b.x + b.width / 2, b.y + b.height * 0.75); await page.waitForTimeout(250);
  };
  const done0 = await boxes(), order0 = await ids();

  await page.locator('.home-edit-foot').tap(); await page.waitForTimeout(700);
  const edit0 = await boxes();
  const off = order0.filter((id) => !edit0[id] || ['x', 'y', 'w', 'h'].some((k) => Math.abs(edit0[id][k] - done0[id][k]) > 1));
  ok(order0.length >= 5 && off.length === 0, `${P} Edit and Done: every widget in the same place at the same size (${order0.length} widgets${off.length ? `; moved: ${off.join(' ')}` : ''})`);
  ok(await page.$$eval('.home-widgets > .home-widget > :not(.widget-pill):not(.widget-tag)', (els) => els.every((e) => getComputedStyle(e).opacity === '1')), `${P} full colour, nothing dimmed`);
  ok(await wid('lists').locator(':scope > h2.label').isVisible() && await wid('coming').locator(':scope > h2.label').isVisible(), `${P} each widget's own heading shows (Lists, Coming up)`);
  const tagShown = (id) => wid(id).locator(':scope > .widget-tag').evaluate((t) => { const r = t.getBoundingClientRect(); return getComputedStyle(t).clipPath === 'none' && r.width > 20 && t.textContent.length > 0; });
  ok(await tagShown('weather') && await tagShown('next') && !(await tagShown('lists')), `${P} a widget without a heading (Weather, Next) has its name tag on its outline; Lists is named by its heading`);
  ok((await pills()).length === 0, `${P} no controls until a widget is tapped`);
  await page.screenshot({ path: `${OUT}/phone-edit-preview-${W}.png` });

  // A tap picks it: solid outline, its pill with its controls
  await tapOn('lights');
  let p = await pills();
  ok(p.length === 1 && p[0].id === 'lights' && await wid('lights').evaluate((e) => e.classList.contains('picked') && getComputedStyle(e).outlineStyle === 'solid'), `${P} a tap on Lights picks it (solid outline) and shows its pill`);
  ok(await wid('lights').locator('.widget-pill .widget-step').count() === 2 && await wid('lights').locator('.widget-pill .widget-size button').count() === 2 && await wid('lights').locator('.widget-pill .widget-remove').count() === 1,
    `${P} the pill has ↑ ↓, Compact/Full and ✕`);
  ok(await wid('lights').locator(':scope > .widget-tag').getAttribute('aria-expanded') === 'true' && await wid('lights').locator(':scope > .widget-tag').getAttribute('aria-controls') === await wid('lights').locator('.widget-pill').getAttribute('id'),
    `${P} its tag says its controls are shown (aria-expanded, aria-controls)`);
  const pick = await boxes();
  ok(order0.every((id) => Math.abs(pick[id].y - edit0[id].y) <= 1 && Math.abs(pick[id].h - edit0[id].h) <= 1), `${P} showing the pill moves nothing`);
  await page.screenshot({ path: `${OUT}/phone-edit-picked-${W}.png` });

  // Every widget's pill fits the screen and stays clear of the widget above
  for (const id of order0) {
    await tapOn(id);
    const q = (await pills())[0];
    const i = (await ids()).indexOf(id), above = i > 0 ? await wid((await ids())[i - 1]).boundingBox() : null;
    ok(q && q.id === id && q.l >= 0 && q.r <= W && (!above || q.t >= above.y + above.height - 1), `${P} ${id}: its pill is on the screen (${Math.round(q?.l)}–${Math.round(q?.r)}, ${q?.rows} row${q?.rows > 1 ? 's' : ''}) and clear of the widget above`);
    if (id === 'weather' && W === 360) await page.screenshot({ path: `${OUT}/phone-edit-weather-${W}.png` });
  }

  // A tap on another moves it; a tap on nothing clears it
  await tapOn('next');
  p = await pills();
  ok(p.length === 1 && p[0].id === 'next' && await page.locator('.home-widget.picked').count() === 1, `${P} a tap on another widget moves the pill there`);
  await page.locator('.home-tray > .label').tap(); await page.waitForTimeout(200);
  ok((await pills()).length === 0 && await page.locator('.home-widget.picked').count() === 0, `${P} a tap on nothing clears it`);

  // ↑ and ↓ from the pill
  await tapOn('lights');
  let i0 = (await ids()).indexOf('lights');
  await wid('lights').locator('.widget-pill .widget-step[aria-label$=" up"]').tap(); await page.waitForTimeout(300);
  ok((await ids()).indexOf('lights') === i0 - 1 && store.widget_phone && store.widget_phone.findIndex((x) => x.id === 'lights') === i0 - 1, `${P} ↑ in the pill moves it up one (kept)`);
  ok((await pills()).map((x) => x.id).join() === 'lights', `${P} and its pill stays with it`);
  await wid('lights').locator('.widget-pill .widget-step[aria-label$=" down"]').tap(); await page.waitForTimeout(300);
  ok((await ids()).indexOf('lights') === i0, `${P} ↓ moves it back down`);

  // Compact/Full from the pill
  await tapOn('coming');
  const compact = await wid('coming').evaluate((e) => e.classList.contains('size-compact'));
  await wid('coming').locator('.widget-pill .widget-size button', { hasText: compact ? 'Full' : 'Compact' }).tap(); await page.waitForTimeout(400);
  ok(await wid('coming').evaluate((e) => e.classList.contains('size-compact')) !== compact && store.widget_phone.find((x) => x.id === 'coming').size === (compact ? 'full' : 'compact'), `${P} Compact/Full in the pill switches its size (kept)`);

  // ✕ from the pill
  await tapOn('messages');
  await wid('messages').locator('.widget-pill .widget-remove').tap(); await page.waitForTimeout(400);
  ok(!(await ids()).includes('messages') && !store.widget_phone.some((x) => x.id === 'messages') && (await pills()).length === 0, `${P} ✕ in the pill takes it off Home, and no pill is left`);

  // A long press still picks a widget up and drags it, with no pill while it is held
  const cdp = await ctx.newCDPSession(page);
  const touch = (type, x, y) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y }] });
  const before = await ids(), first = before[0], second = before[1];
  await wid(first).evaluate((e) => e.scrollIntoView({ block: 'start' })); await page.evaluate(() => window.scrollBy(0, -120)); await page.waitForTimeout(200);
  const fb = await wid(first).boundingBox(), sb = await wid(second).boundingBox();
  const x = fb.x + fb.width / 2, y = fb.y + fb.height * 0.6;
  await touch('touchStart', x, y); await page.waitForTimeout(600);
  ok(await wid(first).evaluate((e) => e.classList.contains('lifted')) && (await pills()).length === 0, `${P} a long press lifts ${first}, no pill while it is held`);
  for (let k = 1; k <= 10; k++) { await touch('touchMove', x, y + ((sb.y + sb.height * 0.7 - y) * k) / 10); await page.waitForTimeout(30); }
  await touch('touchEnd'); await page.waitForTimeout(500);
  const after = await ids();
  ok(after.indexOf(first) > after.indexOf(second), `${P} and drags it below ${second} (${after.slice(0, 3).join(' ')})`);

  // The keyboard: the focus coming into a widget picks it, and shows its pill
  await wid('lists').locator(':scope > .widget-tag').focus(); await page.waitForTimeout(150);
  p = await pills();
  ok(p.length === 1 && p[0].id === 'lists' && await wid('lists').locator(':scope > .widget-tag').getAttribute('aria-expanded') === 'true', `${P} keyboard: the focus on a widget's tag shows its pill`);
  await page.keyboard.press('Tab');
  ok(await page.evaluate(() => !!document.activeElement?.closest('.widget-pill')), `${P} and Tab goes into its controls`);

  // Done clears it, and Home is as it was in Edit
  const lastEdit = await boxes();
  await page.locator('.home-edit-link.done').tap(); await page.waitForTimeout(600);
  const done1 = await boxes();
  ok(await page.locator('.home-widget.picked, .widget-pill, .widget-tag').count() === 0, `${P} Done: no pill, no tags`);
  const moved = Object.keys(done1).filter((id) => !lastEdit[id] || Math.abs(lastEdit[id].h - done1[id].h) > 1 || Math.abs(lastEdit[id].y - done1[id].y) > 1);
  ok(moved.length === 0, `${P} and every widget is where it was in Edit${moved.length ? ` (moved: ${moved.join(' ')})` : ''}`);
  ok(errs.length === 0, `${P} no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
