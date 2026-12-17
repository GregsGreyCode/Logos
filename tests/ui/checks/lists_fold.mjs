// The Lists screen as one board (4 Dec): the lists only you see and the household's together, each its own card, in
// your one order; each card folds to its head and the screen opens as you left it (a list never opened is folded, one
// just made opens ready for its first item, one opened from Home is open for that visit); a round badge at the top
// left says whose it is (your initial, or a house for the household's); the pin keeps a list in your Home's Lists
// widget or takes it out, a list of your own too; the handle is outermost on the right; Home shows the pinned lists in
// the order of this screen. Made-up lists from serve.py. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const eventually = async (f) => { for (let i = 0; i < 50; i++) { if (await f()) return true; await new Promise((r) => setTimeout(r, 100)); } return false; };

// The options kept with the login, as the server keeps them: what a PUT saved is what the next /me gives.
async function open(viewport, mobile, start = {}) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const put = { ...start };
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    delete me.prefs.lists_open;
    Object.assign(me.prefs, { widgets: ['lists', 'weather'], widgets_v2: true, widget_sizes: { lists: 'full' }, widget_phone: [{ id: 'lists', size: 'full' }, { id: 'weather', size: 'full' }], ...put });
    await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/prefs', (r) => { if (r.request().method() === 'PUT') { Object.assign(put, r.request().postDataJSON()); return r.fulfill({ json: { prefs: put } }); } return r.continue(); });
  // Home's lists as the server gives them: the pinned ones, in the order of the Lists screen (gateway/dashboard_api.py).
  await page.route('**/api/v2/home/lists', async (r) => {
    const all = await (await page.request.get(`${BASE}/api/v2/lists`)).json();
    const key = (l) => `${l.kind}/${l.name}`, chosen = put.lists_home || {}, order = put.lists_order || [];
    const kept = all.lists.filter((l) => (typeof chosen[key(l)] === 'boolean' ? chosen[key(l)] : l.kind === 'shared'));
    const at = (l, i) => (order.indexOf(key(l)) >= 0 ? order.indexOf(key(l)) : 1000 + i);
    const lists = kept.map((l, i) => ({ l, i })).sort((a, b) => at(a.l, a.i) - at(b.l, b.i))
      .map(({ l }) => ({ name: l.name, kind: l.kind, id: l.id || '', items: l.items.filter((i) => !i.done).map((i) => ({ text: i.text, due: i.due || '' })) }));
    await r.fulfill({ json: { lists, offered: all.lists.length } });
  });
  return { page, errs, put, ctx };
}

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop';
  const size = phone ? { width: 390, height: 844 } : { width: 1440, height: 900 };
  const { page, errs, put, ctx } = await open(size, phone);
  await page.request.get(`${BASE}/api/v2/lists?reset=1`);
  const tap = (l) => (phone ? l.tap() : l.click());
  const card = (name) => page.locator(`.list-card[aria-label="${name}"]`);
  const names = () => page.$$eval('.list-card', (els) => els.map((e) => e.getAttribute('aria-label')));
  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1800);

  // One board, no sections
  ok(await page.locator('.lists-board').count() === 1 && await page.locator('.lists-board > .list-card').count() === 3, `${n}: one board with every list on it`);
  ok(await page.locator('.lists-sec h2').count() === 0 && !/^(Yours|Shared)$/m.test(await page.locator('.lists-body').innerText()), `${n}: no "Yours" and "Shared" headings`);
  ok(/Your initial: only you see it/.test(await page.locator('.lists-whose').textContent()), `${n}: a line says what the badges mean`);
  ok(await page.locator('.lists-new').isVisible(), `${n}: one New list`);

  // Folded at first
  ok(await page.locator('.list-card.folded').count() === 3 && await page.locator('.list-body:visible').count() === 0, `${n}: a list never opened is folded`);
  const heights = await page.$$eval('.list-card', (els) => els.map((e) => Math.round(e.getBoundingClientRect().height)));
  ok(heights.every((x) => x <= 84), `${n}: a folded card is only its head (${heights} px)`);
  const fold = card('Shopping list').locator('.list-toggle');
  ok(await fold.getAttribute('aria-expanded') === 'false' && (await fold.getAttribute('aria-controls')) === await card('Shopping list').locator('.list-body').getAttribute('id'),
    `${n}: the name is a button that says it is folded and what it opens`);
  ok((await card('Shopping list').locator('.list-count').textContent()).replace(/\s+/g, ' ').trim() === '2 to do', `${n}: folded, it still says how many are left`);
  ok(await card('Video games').locator('.list-move, .list-delete').evaluateAll((els) => els.every((e) => !e.offsetParent)), `${n}: Share and Delete are inside, not on a folded card`);

  // The head: badge left, handle outermost right, thumb-sized and apart
  const head = await card('Shopping list').locator('.list-head').evaluate((el) => {
    const r = (s) => { const b = el.querySelector(s).getBoundingClientRect(); return { l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width, h: b.height }; };
    const c = el.getBoundingClientRect();
    return { c: { l: c.left, r: c.right, h: c.height }, badge: r('.list-owner'), name: r('.list-toggle'), pin: r('.list-actions .list-home'), handle: r('.list-handle') };
  });
  ok(head.badge.l - head.c.l < 4 && head.badge.r <= head.name.l, `${n}: whose it is sits at the top left, before the name`);
  ok(head.c.r - head.handle.r < 10 && head.handle.l >= head.pin.r, `${n}: the handle is the outermost thing on the right, after the pin`);
  if (phone) {
    ok(head.handle.w >= 43.5 && head.handle.h >= 43.5, `${n}: the handle is thumb-sized (${Math.round(head.handle.w)}×${Math.round(head.handle.h)})`);
    ok(head.pin.w === 0, `${n}: no pin in the head on a phone: the name has the room`);
  }
  ok(head.c.h <= 52, `${n}: the head is one row (${Math.round(head.c.h)} px)`);
  await page.evaluate(() => document.documentElement.classList.add('handles-left')); await page.waitForTimeout(100);
  const left = await card('Shopping list').locator('.list-head').evaluate((el) => ({ h: el.querySelector('.list-handle').getBoundingClientRect().left, b: el.querySelector('.list-owner').getBoundingClientRect().left }));
  // Settings › Layout › Phone hand: Left (5 Dec): on a phone only (tests/ui/checks/phone_hand.mjs)
  ok(phone ? left.h < left.b : left.h > left.b, `${n}: one hook (html.handles-left) puts the handle on the left ${phone ? 'on a phone' : 'on a phone only'}`);
  await page.evaluate(() => document.documentElement.classList.remove('handles-left'));

  // Whose it is
  const badge = async (name) => card(name).locator('.list-owner').evaluate((e) => ({ label: e.getAttribute('aria-label'), text: e.textContent.trim(), house: !!e.querySelector('svg'), cls: e.className, r: getComputedStyle(e).borderRadius }));
  const mine = await badge('Video games'), ours = await badge('Shopping list');
  ok(mine.text === 'G' && !mine.house && mine.label === 'Yours: only you see it' && mine.r === '50%', `${n}: a list of your own has your initial in a circle (${JSON.stringify(mine)})`);
  ok(ours.house && ours.text === '' && ours.label === 'Household: everyone sees it', `${n}: the household's has a little house (${JSON.stringify(ours)})`);
  ok(await card('Shopping list').locator('.list-actions .list-home svg').count() === 1 && await card('Shopping list').locator('.list-actions .list-home').evaluate((e) => e.querySelector('svg').innerHTML) !== await card('Shopping list').locator('.list-owner').evaluate((e) => e.querySelector('svg').innerHTML),
    `${n}: the Home toggle is a pin, not the house`);
  // A long name: all of it on a phone, on two lines; one line with an ellipsis from 600 px up
  const long = await card('Video games').locator('.list-name').evaluate((e) => { const was = e.textContent; e.textContent = 'Topics to discuss at Food tasting'; const lh = parseFloat(getComputedStyle(e).lineHeight) || 20;
    const out = { lines: Math.round(e.getBoundingClientRect().height / lh), cut: e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1 }; e.textContent = was; return out; });
  ok(phone ? long.lines === 2 && !long.cut : long.lines === 1, `${n}: a long name ${phone ? 'shows whole on two lines' : 'keeps one line'} (${JSON.stringify(long)})`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}lists-fold-${n}-folded.png` });

  // Open one: it stays open next time; the others stay folded
  await tap(fold); await page.waitForTimeout(500);
  ok(await fold.getAttribute('aria-expanded') === 'true' && await card('Shopping list').locator('.list-items').first().isVisible(), `${n}: a tap on the name opens the list`);
  ok(JSON.stringify(put.lists_open) === '["shared/Shopping list"]', `${n}: and that is kept with your login (${JSON.stringify(put.lists_open)})`);
  ok(await card('Shopping list').locator('.list-add input').isVisible(), `${n}: open, it has its Add an item`);
  if (!phone) {
    const fits = await page.$$eval('.lists-board > .list-card', (els) => els.every((a) => els.every((b) => a === b || (() => { const x = a.getBoundingClientRect(), y = b.getBoundingClientRect(); return x.right <= y.left + 1 || y.right <= x.left + 1 || x.bottom <= y.top + 1 || y.bottom <= x.top + 1; })())));
    ok(fits, `${n}: the board repacks: no card over another`);
  }
  const footSays = card('Shopping list').locator(phone ? '.list-foot .list-home-foot' : '.list-foot .list-home-words');
  ok(await footSays.isVisible() && (await footSays.textContent()) === 'On Home', `${n}: open, the card says "On Home" in words at its foot`);
  if (phone) { const b = await footSays.boundingBox(); ok(b.height >= 43.5 && await card('Shopping list').locator('.list-foot .list-home-words').isHidden(), `${n}: on a phone those words are the pin, thumb-sized (${Math.round(b.height)} px)`); }
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}lists-fold-${n}-one-open.png` });
  await page.reload(); await page.waitForTimeout(1800);
  ok(await page.locator('.list-card:not(.folded)').count() === 1 && !(await card('Shopping list').evaluate((e) => e.classList.contains('folded'))), `${n}: the screen opens as it was left: that one open, the rest folded`);
  // The keyboard
  if (!phone) {
    await card('To do').locator('.list-toggle').focus(); await page.keyboard.press('Enter'); await page.waitForTimeout(400);
    ok(await card('To do').locator('.list-toggle').getAttribute('aria-expanded') === 'true' && await page.evaluate(() => document.activeElement.classList.contains('list-toggle')), `${n}: Enter on the name opens it and the focus stays there`);
    await page.keyboard.press('Enter'); await page.waitForTimeout(400);
    ok(await card('To do').evaluate((e) => e.classList.contains('folded')) && JSON.stringify(put.lists_open) === '["shared/Shopping list"]', `${n}: Enter again folds it, and that is kept`);
  }

  // One order, yours and the household's mixed: the handle's arrow keys (a desktop), or a drag (both)
  const before = await names();
  const handle = card(before[2]).locator('.list-handle');
  const hb = await handle.boundingBox(), first = await card(before[0]).boundingBox();
  await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2); await page.mouse.down();
  for (let i = 1; i <= 12; i += 1) await page.mouse.move(first.x + first.width / 4 + (hb.x + hb.width / 2 - first.x - first.width / 4) * (1 - i / 12), first.y + 6 + (hb.y - first.y) * (1 - i / 12));
  await page.mouse.up(); await page.waitForTimeout(600);
  const after = await names();
  ok(after[0] === before[2] && after.length === 3, `${n}: a folded card is dragged by its handle to the front, across yours and the household's (${before} → ${after})`);
  ok(JSON.stringify(put.lists_order) === JSON.stringify(await page.$$eval('.list-card', (els) => els.map((e) => e.dataset.key))), `${n}: the order is kept with your login`);
  await page.reload(); await page.waitForTimeout(1800);
  ok(JSON.stringify(await names()) === JSON.stringify(after), `${n}: and is the same next time`);

  // A new list, for either: it opens ready for its first item
  for (const [name, who] of [['Books to read', 'personal'], ['Garden jobs', 'shared']]) {
    await tap(page.locator('.lists-new')); await page.waitForTimeout(400);
    ok(/Just you: only you see it/.test(await page.locator('.lists-dialog').innerText()) && /The household: everyone sees it/.test(await page.locator('.lists-dialog').innerText()), `${n}: New list asks who it is for, in plain words`);
    await page.locator('#list-new-name').fill(name);
    await page.locator(`.lists-dialog input[value="${who}"]`).check();
    await page.locator('.lists-dialog button[type="submit"]').click();
    ok(await eventually(async () => await card(name).count() === 1 && !(await card(name).evaluate((e) => e.classList.contains('folded')))), `${n}: “${name}” appears open`);
    ok(await eventually(() => page.evaluate((nm) => { const a = document.activeElement; return !!a && a.matches('.list-add input') && a.closest('.list-card').getAttribute('aria-label') === nm; }, name)), `${n}: with the cursor in its Add an item`);
    ok((put.lists_open || []).includes(`${who}/${name}`), `${n}: and it stays open (kept)`);
    const b = await badge(name);
    ok(who === 'personal' ? b.text === 'G' : b.house, `${n}: its badge says whose it is (${JSON.stringify(b)})`);
    await page.keyboard.type('First thing'); await page.keyboard.press('Enter');
    ok(await eventually(async () => (await card(name).locator('.list-text > span:first-child').allTextContents()).includes('First thing')), `${n}: typing and Enter adds the first item`);
  }
  if (!phone) await page.screenshot({ path: `${OUT}/desk/lists-fold-${n}-new.png` });

  // The pin: on Home or not, a list of your own too
  // The pin that shows: in the head, or on a phone at the foot of the open card (so the card is opened first).
  const pin = (name) => card(name).locator(phone ? '.list-home-foot' : '.list-actions .list-home');
  if (phone) for (const name of ['Video games', 'To do']) if (await card(name).evaluate((e) => e.classList.contains('folded'))) { await card(name).locator('.list-toggle').tap(); await page.waitForTimeout(300); }
  ok(await pin('Shopping list').getAttribute('aria-pressed') === 'true' && await pin('Video games').getAttribute('aria-pressed') === 'false', `${n}: nobody chose: the household's lists are on Home, your own are not`);
  ok(await pin('Shopping list').getAttribute('aria-label') === 'Shopping list: On Home' && await pin('Video games').getAttribute('aria-label') === 'Video games: Not on Home', `${n}: each pin says "On Home" or "Not on Home"`);
  await tap(pin('Video games')); await page.waitForTimeout(500);
  await tap(pin('To do')); await page.waitForTimeout(500);
  ok(put.lists_home && put.lists_home['personal/Video games'] === true && put.lists_home['shared/To do'] === false, `${n}: the pin is kept with your login (${JSON.stringify(put.lists_home)})`);
  ok(await pin('Video games').getAttribute('aria-pressed') === 'true' && await pin('To do').getAttribute('aria-label') === 'To do: Not on Home', `${n}: and shows at once`);
  ok(/off your Home now/.test(await page.locator('.lists-msg').textContent()), `${n}: with a line saying so`);

  // Home: the pinned lists, in the order of the Lists screen
  const order = (await page.$$eval('.list-card', (els) => els.map((e) => [e.dataset.key, e.getAttribute('aria-label')])));
  const expect = order.filter(([k, nm]) => (k in put.lists_home ? put.lists_home[k] : k.startsWith('shared/')) && nm !== 'Books to read').map(([, nm]) => nm);
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(2500);
  const onHome = await page.$$eval('.home-lists-row .home-list-card', (els) => els.map((e) => e.getAttribute('aria-label')));
  ok(JSON.stringify(onHome) === JSON.stringify(expect), `${n}: Home has the pinned lists that have something on them, in the Lists screen's order (${onHome} / ${expect})`);
  ok(onHome.includes('Video games') && !onHome.includes('To do'), `${n}: your own pinned list is there; the one taken off is not`);
  if (phone) {
    ok(await page.locator('.home-lists-row').evaluate((e) => e.classList.contains('pager')), `${n}: one at a time, swiped`);
    const inView = await page.$$eval('.home-lists-row .home-list-card.full', (els) => els.filter((e) => { const r = e.getBoundingClientRect(); return r.left >= -1 && r.right <= innerWidth + 1; }).map((e) => e.getAttribute('aria-label')));
    ok(JSON.stringify(inView) === JSON.stringify([expect[0]]), `${n}: it opens on the first of your order (${inView})`);
    const dots = await page.$$eval('.home-lists-dots button', (els) => els.map((e) => e.getAttribute('aria-label')));
    ok(JSON.stringify(dots) === JSON.stringify(expect.map((x) => `Show ${x}`)), `${n}: the dots follow the same order`);
  }
  // Ticking a list of your own from Home goes the Lists screen's way (your own agent's key)
  let ticked = null;
  page.on('request', (r) => { if (r.method() === 'POST' && /\/api\/v2\/(home\/)?lists\/tick$/.test(r.url())) ticked = [new URL(r.url()).pathname, r.postDataJSON()]; });
  if (phone) await page.locator('.home-lists-dots button[aria-label="Show Video games"]').click();
  await page.waitForTimeout(700);
  await tap(page.locator('.home-list-card.full[aria-label="Video games"] .home-list-box.tick').first());
  ok(await eventually(() => !!ticked) && ticked[0] === '/api/v2/lists/tick' && ticked[1].kind === 'personal' && ticked[1].list === 'Video games', `${n}: ticking it off on Home asks as the Lists screen does (${JSON.stringify(ticked)})`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}lists-fold-${n}-home.png` });

  // From Home onto a list: open for this visit, nothing saved changes
  if (phone) {                                   // the cards opened above to reach their pins: folded again
    await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1500);
    for (const name of ['Video games', 'To do']) if (!(await card(name).evaluate((e) => e.classList.contains('folded')))) { await card(name).locator('.list-toggle').tap(); await page.waitForTimeout(300); }
  }
  const was = JSON.stringify(put.lists_open);
  await page.goto(`${BASE}/#/lists/To%20do`); await page.waitForTimeout(1800);
  ok(!(await card('To do').evaluate((e) => e.classList.contains('folded'))) && await card('To do').evaluate((e) => { const r = e.getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight - 60; }), `${n}: opened from Home, that list is open and in view`);
  ok(JSON.stringify(put.lists_open) === was && await card('Video games').evaluate((e) => e.classList.contains('folded')), `${n}: and nothing else changed or was saved`);

  // None pinned: Home says where to choose
  for (const k of Object.keys(put.lists_home)) put.lists_home[k] = false;
  for (const [k] of order) put.lists_home[k] = false;
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(400); await page.reload(); await page.waitForTimeout(2500);
  const choose = page.locator('.home-lists .home-lists-choose a');
  ok(await choose.isVisible() && (await choose.textContent()) === 'Choose lists for Home on the Lists screen' && (await choose.getAttribute('href')) === '#/lists', `${n}: with none pinned, Home says where to choose`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${n}: nothing sideways`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// Someone without lists of their own: the household's only, and the line says so
{
  const { page, errs, ctx } = await open({ width: 390, height: 844 }, true);
  await page.route('**/api/v2/lists', async (r) => { const d = await (await r.fetch()).json(); await r.fulfill({ json: { ...d, personal: false, lists: d.lists.filter((l) => l.kind !== 'personal') } }); });
  await page.request.get(`${BASE}/api/v2/lists?reset=1`);
  await page.goto(`${BASE}/#/lists`); await page.waitForTimeout(1800);
  ok(await page.locator('.list-owner.person').count() === 0 && await page.locator('.list-owner.household').count() === 2, 'no lists of your own: every badge is the house');
  ok((await page.locator('.lists-whose').textContent()) === 'Everyone in the household sees these.', 'and the line says everyone sees them');
  ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
