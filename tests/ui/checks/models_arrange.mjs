// The Models page's blocks are arranged like Home's widgets (8 Dec; gateway/ui/board.js, the grid taken out of home.js):
// on a desktop Edit shows a handle and a resize corner on every block, a drag moves one and the others make room, the
// place is kept with the login (models_grid) and survives a reload and the minute's repaint, Reset layout puts it back;
// no block may be made so narrow that its content is cut off. On a phone: Up and Down, and the order is kept.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const URL = `http://127.0.0.1:${process.env.PORT || 8779}/#/models`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// The prefs as the server keeps them: what was put is there after a reload.
async function withPrefs(page, start = {}) {
  const state = { prefs: { ...start }, puts: [] };
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json(); me.prefs = { ...me.prefs, ...state.prefs }; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/prefs', async (r) => {
    if (r.request().method() !== 'PUT') return r.continue();
    const b = r.request().postDataJSON(); state.puts.push(b); Object.assign(state.prefs, b); await r.fulfill({ json: state.prefs });
  });
  return state;
}
const places = (page) => page.$$eval('.arr-board > .home-widget:not(.off)', (els) => Object.fromEntries(els.map((e) => { const r = e.getBoundingClientRect(); return [e.dataset.widget, { x: Math.round(r.left), y: Math.round(r.top + scrollY), w: Math.round(r.width) }]; })));
const order = (page) => page.$$eval('.arr-board > .home-widget:not(.off)', (els) => els.map((e) => e.dataset.widget));
const fits = (page) => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
const SERVER = 'server-192-0-2-10-8080';

// ── A desktop: the free grid ──
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const state = await withPrefs(page);
  await page.clock.install();
  await page.goto(URL); await page.waitForTimeout(3000);
  const ids = await order(page);
  ok(ids.join() === [SERVER, 'queue', 'speed', 'who', 'pc', 'pause', 'ground', 'cost'].join(), `desktop: every section is a block, in the page's order (${ids.join(', ')})`);
  let p = await places(page);
  ok(p.speed.y === p.who.y && p.who.x > p.speed.x && Math.abs(p.speed.w - p.who.w) < 4, 'with nothing arranged, Replies this week and Who answers start side by side');
  ok([SERVER, 'queue', 'cost'].every((i) => p[i].w > 1.3 * p.speed.w) && p.pc.y >= p.speed.y, 'and each of the others at the width that suits it: the model, the queue and the costs wider');
  ok(await page.locator('.arr-board.free').count() === 1 && await page.locator('.widget-handle, .widget-grip').count() === 0, 'not arranging: the grid, with no handles or corners');
  ok(/Edit/.test(await page.locator('.arr-tools .home-edit-link').textContent()) && !await page.locator('.arr-tools .home-tidy').isVisible(), 'Edit at the top right; Tidy up and Reset layout not yet');
  ok(state.puts.length === 0, 'looking saves nothing');
  await page.screenshot({ path: `${OUT}/models-arrange-desktop.png`, fullPage: true });

  await page.locator('.arr-tools .home-edit-link').click(); await page.waitForTimeout(700);
  ok(/Done/.test(await page.locator('.arr-tools .home-edit-link').textContent()) && await page.locator('.arr-tools .home-tidy').isVisible() && await page.locator('.arr-tools .home-reset').isVisible(), 'Edit: Done, with Tidy up and Reset layout beside it');
  ok(await page.locator('.arr-board .widget-handle').count() === ids.length && await page.locator('.grip-layer .widget-grip').count() === ids.length, 'a handle and a resize corner on every block');
  ok(await page.getByRole('button', { name: 'Move The model now' }).count() === 1 && await page.getByRole('button', { name: 'Resize Replies this week' }).count() === 1, 'named for what they move and resize');
  await page.screenshot({ path: `${OUT}/models-arrange-desktop-edit.png`, fullPage: true });

  // Drag "Who answers" to the top left: it lands there and the others make room.
  const who = page.locator('.home-widget[data-widget="who"]');
  await who.scrollIntoViewIfNeeded(); await who.hover();
  const hb = await who.locator('.widget-handle').boundingBox(), bb = await page.locator('.arr-board').boundingBox();
  await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2); await page.mouse.down();
  await page.mouse.move(bb.x + 40, hb.y - 200, { steps: 8 });
  ok(await page.locator('.home-widget.dragging[data-widget="who"]').count() === 1 && await page.locator('.guide-layer .grid-ghost').count() === 1, 'dragging: the block is lifted, with a ghost where it will land');
  for (let i = 0; i < 30; i++) { await page.mouse.wheel(0, -400); await page.mouse.move(bb.x + 40, 130 + (i % 2), { steps: 2 }); if (await page.evaluate(() => scrollY === 0 && !document.querySelector('.page')?.closest('main')?.scrollTop)) break; }
  const top = await page.locator('.arr-board').boundingBox();
  await page.mouse.move(top.x + 30, top.y + 4, { steps: 6 }); await page.waitForTimeout(200);
  await page.mouse.up(); await page.waitForTimeout(700);
  p = await places(page);
  ok(p.who.y < p[SERVER].y && p.who.x === Math.round(top.x), `the block is at the top left (who at ${p.who.y}, the local model at ${p[SERVER].y})`);
  ok(p[SERVER].y >= p.who.y && p.queue.y > p[SERVER].y, 'and the others made room, still in their order');
  const kept = state.prefs.models_grid || {};
  ok(kept.who && kept.who.x === 0 && kept.who.y === 0 && kept.who.w === 6 && Object.keys(kept).length === ids.length, `its place is kept with the login (models_grid.who ${JSON.stringify(kept.who)})`);
  ok(Number.isInteger(state.prefs.models_grid_width) && state.prefs.models_grid_width > 900 && (state.prefs.models_order || [])[0] === 'who', 'with the width it was arranged at, and the order for a phone');
  ok(await fits(page), 'desktop, arranging: no sideways scroll');

  // Resize by the corner: narrower, never under its minimum.
  const grip = page.locator('.grip-layer .widget-grip[data-widget="queue"]');
  await grip.scrollIntoViewIfNeeded();
  const gb = await grip.boundingBox();
  await page.mouse.move(gb.x + 12, gb.y + 12); await page.mouse.down(); await page.mouse.move(bb.x + 60, gb.y + 12, { steps: 8 }); await page.mouse.up(); await page.waitForTimeout(600);
  const q = state.prefs.models_grid.queue;
  ok(q.w < 12 && q.w >= 5, `a corner makes a block narrower, not under its minimum (The model now: ${q.w} of 12 columns)`);
  const cut = await page.$$eval('.arr-board > .home-widget', (els) => els.filter((e) => [...e.querySelectorAll('.card, .mdp, .table-box, dl, .cards')].some((c) => !c.closest('.table-box') || c.classList.contains('table-box') ? c.getBoundingClientRect().right > e.getBoundingClientRect().right + 2 : false)).map((e) => e.dataset.widget));
  ok(cut.length === 0, `nothing spills out of its block ${cut.join(', ')}`);
  await page.screenshot({ path: `${OUT}/models-arrange-desktop-moved.png`, fullPage: true });

  // The minute's repaint: the page is drawn again and every block is where it was, still arranging.
  const before = await places(page);
  const card = await page.locator('section[aria-label="The model now"]').evaluateHandle((el) => el);
  await page.clock.fastForward(61000); await page.waitForTimeout(2500);
  ok(JSON.stringify(await places(page)) === JSON.stringify(before), 'after the minute\'s repaint every block is where it was');
  ok(await page.locator('.arr-board.editing .widget-handle').count() === ids.length, 'still arranging, each with its handle');
  ok(await page.evaluate((el) => el.isConnected, card), 'and the queue card is the same one (it refreshes itself)');
  await page.locator('.arr-tools .home-edit-link').click(); await page.waitForTimeout(500);
  ok(await page.locator('.widget-handle, .widget-grip').count() === 0, 'Done: the handles and corners go');

  // A reload: as arranged.
  const done = await places(page);
  await page.reload(); await page.waitForTimeout(3000);
  p = await places(page);
  ok(ids.every((i) => p[i] && Math.abs(p[i].x - done[i].x) < 2 && Math.abs(p[i].w - done[i].w) < 2) && p.who.y < p[SERVER].y, 'after a reload the page is as arranged');

  // Reset layout: as it started.
  await page.locator('.arr-tools .home-edit-link').click(); await page.waitForTimeout(500);
  await page.locator('.arr-tools .home-reset').click(); await page.waitForTimeout(900);
  p = await places(page);
  ok(JSON.stringify(state.prefs.models_grid) === '{}' && p[SERVER].y < p.who.y && p.speed.y === p.who.y && p.queue.w > 1.3 * p.speed.w, 'Reset layout puts everything back');
  // The keyboard: arrows on the handle move a block.
  await page.getByRole('button', { name: 'Move Who answers' }).focus(); await page.keyboard.press('ArrowLeft'); await page.waitForTimeout(400);
  ok(state.prefs.models_grid.who && state.prefs.models_grid.who.x === 5, `an arrow on the handle moves it a column (${JSON.stringify(state.prefs.models_grid.who)})`);
  ok(errs.length === 0, `desktop: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// ── Every block at its narrowest: nothing cut off ──
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const narrow = Object.fromEntries([SERVER, 'queue', 'speed', 'who', 'pc', 'ground', 'cost'].map((id, i) => [id, { x: 0, y: i * 10, w: 1, h: 0 }]));
  await withPrefs(page, { models_grid: narrow, models_grid_width: 1150 });
  await page.goto(URL); await page.waitForTimeout(3500);
  const got = await page.$$eval('.arr-board > .home-widget:not(.off)', (els) => els.map((e) => {
    const r = e.getBoundingClientRect();
    const spills = [...e.querySelectorAll('*')].filter((c) => !c.closest('.table-box, .st-more, [hidden], pre, .upd-log') && c.getClientRects().length && c.getBoundingClientRect().right > r.right + 2 && getComputedStyle(c).position !== 'absolute').length;
    return { id: e.dataset.widget, w: Math.round(r.width), spills };
  }));
  for (const g of got) ok(g.spills === 0, `at its narrowest (${g.w} px) nothing of "${g.id}" is cut off (${g.spills} spilling)`);
  ok(got.every((g) => g.w >= 290), `a place narrower than a block's minimum is widened to it (${got.map((g) => `${g.id} ${g.w}`).join(', ')})`);
  await page.screenshot({ path: `${OUT}/models-arrange-narrowest.png`, fullPage: true });
  ok(errs.length === 0, `narrowest: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// ── A phone: the ordered list ──
{
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const state = await withPrefs(page);
  await page.goto(URL); await page.waitForTimeout(3000);
  const ids = await order(page);
  ok(await page.locator('.arr-board.free').count() === 0 && ids[0] === SERVER && ids[1] === 'queue', 'phone: a list, in the page\'s order');
  ok(await fits(page), 'phone: nothing wider than the screen');
  await page.locator('.arr-tools .home-edit-link').tap(); await page.waitForTimeout(500);
  ok(await page.locator('.arr-board .widget-step').count() === ids.length * 2 && await page.locator('.widget-handle, .widget-grip:visible, .home-tidy:visible').count() === 0, 'Edit: Up and Down on every block; no handle, corner or Tidy up');
  ok(/The model now/.test(await page.locator('.home-widget[data-widget="queue"] > .widget-bar .widget-name').textContent()), 'each with its name');
  await page.screenshot({ path: `${OUT}/models-arrange-phone-edit.png` });
  await page.getByRole('button', { name: 'Move The model now up' }).tap(); await page.waitForTimeout(400);
  ok((await order(page))[0] === 'queue' && (state.prefs.models_order || [])[0] === 'queue' && state.prefs.models_order[1] === SERVER, 'Up moves it one place, and the order is kept');
  ok(await page.evaluate(() => document.activeElement?.getAttribute('aria-label')) === 'Move The model now up', 'the button keeps the focus, to press again');
  await page.getByRole('button', { name: 'Move The model now down' }).tap(); await page.getByRole('button', { name: 'Move The model now down' }).tap(); await page.waitForTimeout(400);
  ok((await order(page))[2] === 'queue' && state.prefs.models_order[2] === 'queue', 'Down twice: third');
  ok(!state.prefs.models_grid, 'a phone\'s order leaves the desktop\'s places alone');
  await page.locator('.arr-tools .home-edit-link').tap(); await page.waitForTimeout(400);
  ok(await page.locator('.widget-step').count() === 0 && await fits(page), 'Done: the buttons go; nothing wider than the screen');
  await page.reload(); await page.waitForTimeout(3000);
  ok((await order(page))[2] === 'queue', 'after a reload the order is as it was put');
  await page.screenshot({ path: `${OUT}/models-arrange-phone.png`, fullPage: true });
  ok(errs.length === 0, `phone: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
