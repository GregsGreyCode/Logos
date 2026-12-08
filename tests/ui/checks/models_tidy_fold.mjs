// The Models page's board (8 Dec: "tidy up makes panels that should be a couple of lines at most take up the whole
// screen"): Tidy up gives each block the width that suits it, so short ones sit side by side; a block folds to one line
// with what it says now, and is hidden and put back; both are kept with the login. On a phone Edit is a pencil in the
// top bar, beside the title; on a desktop it is in the title's strip, as on Home.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const URL = `${BASE}/#/models`;
// The prefs as the server keeps them: what was put is there after a reload.
async function withPrefs(page, start = {}) {
  const state = { prefs: { ...start } };
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json(); me.prefs = { ...me.prefs, ...state.prefs }; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/me/prefs', async (r) => {
    if (r.request().method() !== 'PUT') return r.continue();
    Object.assign(state.prefs, r.request().postDataJSON()); await r.fulfill({ json: state.prefs });
  });
  return state;
}
const boxes = (page) => page.$$eval('.arr-board > .home-widget:not(.off)', (els) => Object.fromEntries(els.map((e) => { const r = e.getBoundingClientRect(); return [e.dataset.widget, { x: Math.round(r.left), y: Math.round(r.top + scrollY), w: Math.round(r.width), h: Math.round(r.height) }]; })));
const browser = await chromium.launch({ executablePath: process.env.CHROME });

{ // a wide desktop
  const ctx = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const state = await withPrefs(page);
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(500);
  await page.goto(URL); await page.waitForTimeout(3000);
  const edit = page.locator('.m-head .m-band .home-edit-link');
  const head = await page.locator('.m-head .m-band').boundingBox();
  ok(await edit.isVisible() && head.y < 70 && /Edit/.test(await edit.innerText()), 'desktop: Edit is in the title\'s strip, at its right, as on Home');
  await edit.click(); await page.waitForTimeout(500);
  // While arranging, the title's strip with Done stays at the top as the page scrolls, as on Home.
  await page.mouse.wheel(0, 900); await page.waitForTimeout(400);
  const done = await page.locator('.m-band .home-edit-link').boundingBox();
  ok(await page.evaluate(() => scrollY) > 300 && done && done.y >= 0 && done.y < 80, `desktop: Done stays at the top while arranging (${done && Math.round(done.y)})`);
  await page.screenshot({ path: `${OUT}/models-editing-scrolled-desktop.png` });
  await page.mouse.wheel(0, -2000); await page.waitForTimeout(300);
  await page.locator('.home-tidy').click(); await page.waitForTimeout(1500);
  let b = await boxes(page);
  const server = Object.keys(b).find((k) => k.startsWith('server-'));
  ok(b.queue.y === b[server].y && b.queue.x > b[server].x, 'Tidy up: the model and the queue side by side');
  ok(b.speed.w < b.queue.w * 0.6 && b.who.w < b.queue.w * 0.6 && b.speed.y === b.who.y, 'and the two short blocks a quarter of the board each, beside one another');
  const board = (await page.locator('.arr-board').boundingBox()).width;
  ok(Object.values(b).every((x) => x.w < board - 200), 'no block takes the whole width of a wide screen');
  const kept = state.prefs.models_grid || {};
  ok(Object.values(kept).every((c) => c.h === 0) && kept.speed.w === 3 && kept.who.w === 3, 'kept: every block as tall as what it shows');
  // fold
  await page.getByRole('button', { name: 'Fold to one line: Model PC' }).click({ force: true }); await page.waitForTimeout(500);
  b = await boxes(page);
  const row = page.locator('[data-widget="pc"] .arr-fold-row');
  ok(b.pc.h < 70 && /Model PC/.test(await row.innerText()) && /Running with these settings.*2 models/.test(await row.innerText()), `folded: one line, saying what it says now (${b.pc.h}px)`);
  ok((state.prefs.models_folded || []).join() === 'pc', 'kept with the login');
  // width buttons
  const w0 = b.who.w;
  await page.getByRole('button', { name: 'Wider: Who answers' }).click({ force: true }); await page.waitForTimeout(500);
  ok((await boxes(page)).who.w > w0 * 1.5 && state.prefs.models_grid.who.w === 6, 'Wider: a step wider, kept');
  // hide and put back
  await page.getByRole('button', { name: 'Take off this page: Testing ground' }).click({ force: true }); await page.waitForTimeout(500);
  ok(!(await boxes(page)).ground && !(state.prefs.models_shown || ['ground']).includes('ground'), 'taken off the page, kept');
  ok(/Add/i.test(await page.locator('.arr-hidden').innerText()) && await page.getByRole('button', { name: 'Add Testing ground' }).isVisible(), 'and offered in the tray while arranging, as on Home');
  await page.locator('.m-band .home-edit-link').click(); await page.waitForTimeout(400);
  ok(!await page.locator('.arr-hidden').isVisible(), 'after Done the tray is away');
  await page.screenshot({ path: `${OUT}/models-tidy-desktop.png`, fullPage: true });
  await row.click(); await page.waitForTimeout(500);
  ok((await boxes(page)).pc.h > 200 && (state.prefs.models_folded || []).length === 0, 'the folded line opens the block again');
  await page.reload(); await page.waitForTimeout(3000);
  ok(!(await boxes(page)).ground, 'after a reload it is still hidden');
  await page.locator('.m-band .home-edit-link').click(); await page.waitForTimeout(300);
  await page.getByRole('button', { name: 'Add Testing ground' }).click(); await page.waitForTimeout(600);
  ok(!!(await boxes(page)).ground && state.prefs.models_shown.includes('ground'), 'put back from the tray');
  // the whole block picks up, not only its handle
  await page.locator('.arr-board > [data-widget="who"]').scrollIntoViewIfNeeded(); await page.waitForTimeout(300);
  const who = await page.locator('.arr-board > [data-widget="who"]').boundingBox(), x0 = who.x + who.width / 2, y0 = who.y + who.height - 20;
  const before = { ...state.prefs.models_grid.who };
  await page.mouse.move(x0, y0); await page.mouse.down(); await page.mouse.move(x0 - 300, y0 + 10, { steps: 6 }); await page.mouse.move(x0 - 600, y0 + 20, { steps: 6 }); await page.mouse.up(); await page.waitForTimeout(600);
  ok(state.prefs.models_grid.who.x < before.x, `a block is dragged from anywhere on it (column ${before.x} to ${state.prefs.models_grid.who.x})`);
  await page.locator('.arr-fold-all').click(); await page.waitForTimeout(600);
  b = await boxes(page);
  ok(Object.values(b).every((x) => x.h < 70) && /Unfold all/.test(await page.locator('.arr-fold-all').innerText()), 'Fold all: every block one line');
  await page.locator('.arr-fold-all').click(); await page.waitForTimeout(600);
  // the queue card: three of Lately, the rule behind the i
  const q = page.locator('.mdq-section');
  ok(!/One reply at a time: the house speaker first/.test(await q.innerText()), 'the queue\'s rule is behind its i');
  // Loaded with: one line until opened
  const lw = page.locator('details.m-loaded').first();
  ok(!(await lw.evaluate((e) => e.open)) && /token window/.test(await lw.locator('summary').innerText()), 'Loaded with is one line until opened');
  ok(errs.length === 0, `no script errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}

{ // a first visit: only the words at the top, and the blocks to choose
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const state = await withPrefs(page, { models_shown: [] });
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(500);
  await page.goto(URL); await page.waitForTimeout(3000);
  ok(Object.keys(await boxes(page)).length === 0 && await page.locator('.m-band section').isVisible(), 'a first visit: only the status words at the top');
  ok(/Nothing is on this page yet/.test(await page.locator('.arr-hidden').innerText()), 'and one line saying how to add blocks');
  await page.locator('.arr-choose').click(); await page.waitForTimeout(400);
  ok(await page.getByRole('button', { name: 'Add The model now' }).isVisible() && await page.getByRole('button', { name: 'Add Model PC' }).isVisible(), 'Choose blocks: every block is listed in the tray');
  await page.getByRole('button', { name: 'Add The model now' }).click(); await page.waitForTimeout(700);
  const b = await boxes(page);
  ok(Object.keys(b).join() === 'queue' && state.prefs.models_shown.join() === 'queue', 'one added: on the page, kept');
  await page.locator('.arr-hidden .arr-add-all').click(); await page.waitForTimeout(1500);
  ok(Object.keys(await boxes(page)).length >= 7, 'Add all puts the rest on');
  await page.screenshot({ path: `${OUT}/models-first-visit.png`, fullPage: true });
  await ctx.close();
}

{ // a phone
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const state = await withPrefs(page);
  await page.goto(`${BASE}/#/home`); await page.waitForTimeout(500);
  await page.goto(URL); await page.waitForTimeout(3000);
  const edit = page.locator('.m-band .home-edit-link');
  const box = await edit.boundingBox(), bar = await page.locator('.topbar').boundingBox(), bell = await page.locator('.topbar-bell').boundingBox();
  ok(box.y >= bar.y && box.y + box.height <= bar.y + bar.height + 1 && box.width <= 44 && box.x + box.width <= bell.x + 2, `phone: Edit is a pencil in the top bar, beside the title (${Math.round(box.x)}, ${Math.round(box.y)})`);
  ok(await edit.getAttribute('aria-label') === 'Edit Models', 'named for a screen reader');
  const first = await page.locator('.arr-board > .home-widget').first().boundingBox(), status = await page.locator('.m-band section').boundingBox();
  ok(first.y - (status.y + status.height) < 40, `and no row of its own under the status (${Math.round(first.y - status.y - status.height)}px)`);
  await page.screenshot({ path: `${OUT}/models-tidy-phone.png` });
  await edit.tap(); await page.waitForTimeout(500);
  ok(/Done/.test(await page.locator('.m-band .home-edit-link').innerText()), 'arranging: Done, in the page');
  await page.getByRole('button', { name: 'Fold to one line: The model now' }).tap(); await page.waitForTimeout(500);
  ok((state.prefs.models_folded || []).join() === 'queue' && (await page.locator('[data-widget="queue"]').boundingBox()).height < 130, 'a block folds on a phone too');
  await page.locator('.m-band .home-edit-link').tap(); await page.waitForTimeout(400);
  ok((await page.locator('[data-widget="queue"]').boundingBox()).height < 80, 'one line after Done');
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing spills sideways');
  ok(errs.length === 0, `no script errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}
await browser.close();
