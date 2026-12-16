// Brain, two panes side by side (13 Dec, phase 2), against serve.py's made-up brain (brain_fixture.py). From 1100 px wide:
// ⋯ › Open beside and dragging a tab make a second pane (each with its own strip), a tab moves between panes, each pane reads
// or edits on its own, the focused pane's page is the address, closing a pane's last tab collapses to one pane; the page list
// folds by itself when a pane would be narrow; under 1100 px the two strips join and come apart again; a narrow pane edits
// with Write | Preview; both panes survive a reload; a phone has no panes.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const SHOTS = process.env.SHOTS || '';
const enc = (p) => p.split('/').map(encodeURIComponent).join('/');
const QUOTES = 'projects/House/Kitchen refit/Quotes.md';
const WORKTOPS = 'projects/House/Kitchen refit/Worktops.md';
const TIMELINE = 'projects/House/Kitchen refit/Timeline.md';
const addr = (p) => `${BASE}/#/brain/gary/${enc(p)}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const post = (page, path, body) => page.evaluate(async ([p, b]) => (await fetch(`/api/v2/agents/gary/brain/${p}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) })).json(), [path, body]);
const saves = (page) => post(page, '__saves', {});
const reset = (page) => page.evaluate(() => fetch('/__brain_reset'));
const hash = (page) => page.evaluate(() => decodeURIComponent(location.hash));
const shot = async (page, name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };
const noSideways = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
const pane = (page, n) => page.locator(`.brain-pane[data-pane="${n}"]`);
const titlesIn = (page, n) => pane(page, n).locator('.bt-tab .bt-tab-title').allInnerTexts();
const frontIn = (page, n) => pane(page, n).locator('.bt-tab.on .bt-tab-title').innerText().catch(() => '');
const panes = (page) => page.locator('.brain-pane').count();
const row = (page, path) => page.locator(`.brain-nav .bt-list:not(.bt-shelf-list) .bt-row > .bt-go[data-path="${path}"]`);
const beside = async (page, title) => {                  // ⋯ › Open beside on the tab with this title
  await page.locator('.bt-tab-main', { hasText: title }).click(); await page.waitForTimeout(350);
  await page.locator('.bt-page:not([hidden]) .bt-more').first().click(); await page.waitForTimeout(150);
};

// 1288 wide with the menu as a rail leaves the page what 1440 did beside the full menu: the widths below are for that room.
const ctx = await browser.newContext({ viewport: { width: 1288, height: 900 } });
const page = await ctx.newPage();
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/`); await reset(page);
await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.startsWith('logos.brain.')) localStorage.removeItem(k); });
await page.goto(addr(QUOTES)); await page.reload(); await page.waitForTimeout(1500);
ok(await panes(page) === 1, 'one pane to begin with');
await row(page, WORKTOPS).click(); await page.waitForTimeout(500);
await row(page, TIMELINE).click(); await page.waitForTimeout(500);

// ── ⋯ › Open beside ─────────────────────────────────────────────────────────────────────────────────────────
await page.locator('.bt-tab-main', { hasText: 'Worktops' }).click(); await page.waitForTimeout(350);
await page.locator('.bt-page:not([hidden]) .bt-more').click(); await page.waitForTimeout(150);
const item = page.locator('.bt-page:not([hidden]) .bt-menu-item', { hasText: 'Open beside' });
ok(await item.isVisible() && await item.isEnabled(), 'menu: ⋯ has Open beside');
await item.click(); await page.waitForTimeout(900);
ok(await panes(page) === 2, 'beside: a second pane');
ok((await titlesIn(page, 0)).join('|') === 'Quotes|Timeline' && (await titlesIn(page, 1)).join('|') === 'Worktops', `beside: the tab moved to the right pane (${await titlesIn(page, 0)} / ${await titlesIn(page, 1)})`);
ok(await page.locator('.bt-strip').count() === 2, 'beside: each pane has its own strip');
const b0 = await pane(page, 0).boundingBox(), b1 = await pane(page, 1).boundingBox();
ok(b1.x >= b0.x + b0.width - 2 && Math.abs(b0.width - b1.width) < 4 && b0.width >= 400, `beside: side by side, equal (${Math.round(b0.width)} + ${Math.round(b1.width)})`);
ok(await pane(page, 1).evaluate((e) => e.classList.contains('focus')) && await hash(page) === `#/brain/gary/${WORKTOPS}`, `focus: the right pane has it, the address is its page (${await hash(page)})`);
ok(await page.locator('.brain-nav').evaluate((e) => e.getBoundingClientRect().width) <= 56, 'beside: the page list folded by itself (each pane would be under 460 px)');
await shot(page, 'beside-1440-reading');
ok(await page.locator('.ask').count() === 1 && await pane(page, 1).locator('.ask').count() === 1, 'focus: one ask box, in the focused pane');
ok(await page.locator('.brain-pane .doc:not([hidden])').count() === 2, 'beside: each pane shows a page');
const ids = await page.evaluate(() => [...document.querySelectorAll('[id]')].map((e) => e.id).filter((id, i, a) => a.indexOf(id) !== i));
ok(ids.length === 0, `beside: no id twice (${ids.join(', ')})`);

// focus follows the pane clicked
await pane(page, 0).locator('.bt-page:not([hidden]) .doc-body').click({ position: { x: 20, y: 20 } }); await page.waitForTimeout(300);
ok(await pane(page, 0).evaluate((e) => e.classList.contains('focus')) && (await hash(page)).endsWith(`/${await frontIn(page, 0)}.md`), `focus: a click in the left pane moves it and the address (${await hash(page)})`);
ok(await pane(page, 0).locator('.ask').count() === 1 && await pane(page, 1).locator('.ask').count() === 0, 'focus: the ask box went with it');
// a link in the left pane opens in the left pane
await pane(page, 0).locator('.bt-page:not([hidden]) .doc-body a.wikilink').first().click().catch(() => {}); await page.waitForTimeout(500);
ok((await titlesIn(page, 1)).join('|') === 'Worktops', 'focus: a link in the left pane leaves the right pane alone');

// ── edit in the right pane while the left one reads ─────────────────────────────────────────────────────────
await pane(page, 1).locator('.bt-page:not([hidden]) .bt-edit').click(); await page.waitForTimeout(800);
const ta = pane(page, 1).locator('.be-text');
ok(await ta.isVisible(), 'edit: the right pane edits');
ok(await pane(page, 1).locator('.be-switch').isVisible() && await pane(page, 1).locator('.be-switch .be-tab').count() === 2, 'edit: a narrow pane has Write | Preview');
ok(await pane(page, 1).locator('.preview').isHidden(), 'edit: the preview is not beside the text in a narrow pane');
await pane(page, 1).locator('.be-switch .be-tab', { hasText: 'Preview' }).click(); await page.waitForTimeout(200);
ok(await pane(page, 1).locator('.preview').isVisible() && await ta.isHidden(), 'edit: Preview shows how it will look');
await pane(page, 1).locator('.be-switch .be-tab', { hasText: 'Write' }).click(); await page.waitForTimeout(200);
await ta.press('Control+End'); await ta.type(' RIGHT-typed');
ok((await hash(page)).endsWith('?edit') && await pane(page, 1).locator('.bt-tab.on .bt-tab-edit').count() === 1, `edit: ✎ on its tab, the address says so (${await hash(page)})`);
await shot(page, 'beside-1440-editing');
// the left pane keeps reading and navigating
await pane(page, 0).locator('.bt-tab-main', { hasText: 'Timeline' }).click(); await page.waitForTimeout(500);
ok(await frontIn(page, 0) === 'Timeline' && await ta.isVisible(), 'edit: the left pane switches tabs while the right one stays in the editor');
ok(!(await hash(page)).endsWith('?edit') && (await hash(page)).includes('Timeline'), `edit: the address follows the left pane (${await hash(page)})`);
await page.waitForTimeout(2500);
const puts = (await saves(page)).puts.filter((x) => x.path === WORKTOPS);
ok(puts.length >= 1 && puts.at(-1).text.includes('RIGHT-typed'), `edit: the right pane autosaves on its own (${puts.length})`);
// one editor per page
await page.locator('.bt-tab-main', { hasText: 'Worktops' }).click(); await page.waitForTimeout(300);
ok(await page.locator('.be-text').count() === 1, 'edit: one editor for the page');
await page.locator('.bt-slim .icon-btn').first().click(); await page.waitForTimeout(300);
await row(page, WORKTOPS).click(); await page.waitForTimeout(400);
await page.locator('.bt-fold').click(); await page.waitForTimeout(300);
ok(await page.locator('.be-text').count() === 1 && (await titlesIn(page, 0)).concat(await titlesIn(page, 1)).filter((t) => t === 'Worktops').length === 1, 'edit: the same page is not opened again, so not edited twice');
// the left pane can edit its own page too
await pane(page, 0).locator('.bt-tab-main', { hasText: 'Quotes' }).click(); await page.waitForTimeout(400);
await pane(page, 0).locator('.bt-page:not([hidden]) .bt-edit').click(); await page.waitForTimeout(700);
ok(await page.locator('.be-text').count() === 2, 'edit: both panes edit at once, each its own page');
await pane(page, 0).locator('.be-done').click(); await page.waitForTimeout(1000);
await pane(page, 1).locator('.be-done').click(); await page.waitForTimeout(1200);
ok(await page.locator('.be-text').count() === 0, 'edit: Done in each');

// ── keep both panes over a reload ──────────────────────────────────────────────────────────────────────────
await page.waitForTimeout(1300);
const kept = (await saves(page)).tabs.at(-1);
ok(kept && kept.panes.length === 2 && kept.panes[1].join('|') === WORKTOPS, `kept: the login has both panes (${JSON.stringify(kept)})`);
await page.reload(); await page.waitForTimeout(1800);
ok(await panes(page) === 2 && (await titlesIn(page, 1)).join('|') === 'Worktops' && (await titlesIn(page, 0)).length === 2, `kept: a reload keeps both panes (${await titlesIn(page, 0)} / ${await titlesIn(page, 1)})`);
ok(await pane(page, 0).locator('.doc:not([hidden]) h1').count() === 1 && await pane(page, 1).locator('.doc:not([hidden]) h1').count() === 1, 'kept: both fronts are drawn');
await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.startsWith('logos.brain.tabs.')) localStorage.removeItem(k); });
await page.goto(`${BASE}/#/brain/gary`); await page.reload(); await page.waitForTimeout(1800);
ok(await panes(page) === 2, 'kept: the panes follow the login to a device that has none');

// ── › brings the page list back; the panes shrink ───────────────────────────────────────────────────────────
await page.locator('.bt-slim .icon-btn').first().click(); await page.waitForTimeout(400);
ok((await page.locator('.brain-nav').boundingBox()).width > 200 && await page.locator('.bt-search-input').isVisible(), 'fold: › brings the list back beside two panes');
await page.locator('.bt-fold').click(); await page.waitForTimeout(300);
ok((await page.locator('.brain-nav').boundingBox()).width <= 56, 'fold: ‹ folds it again');

// ── drag a tab: back to the left pane, and out to the right half ─────────────────────────────────────────────
await pane(page, 1).locator('.bt-tab-main', { hasText: 'Worktops' }).click(); await page.waitForTimeout(300);
await pane(page, 1).locator('.bt-tab', { hasText: 'Worktops' }).dragTo(pane(page, 0).locator('.bt-strip'), { targetPosition: { x: 330, y: 20 } }); await page.waitForTimeout(700);
ok(await panes(page) === 1 && (await titlesIn(page, 0)).includes('Worktops'), `drag: a tab dragged to the other strip moves there and the empty pane goes (${await titlesIn(page, 0)})`);
ok(await page.locator('.bt-drop').isHidden(), 'drag: the drop area goes after the drop');
// to the right half of a single pane
const area = await page.locator('.brain-panes').boundingBox();
const tab = page.locator('.bt-tab', { hasText: 'Timeline' });
const tb = await tab.boundingBox();
await page.mouse.move(tb.x + 40, tb.y + 12); await page.mouse.down();
await page.mouse.move(tb.x + 60, tb.y + 40, { steps: 4 });
await page.mouse.move(area.x + area.width * 0.75, area.y + 300, { steps: 8 });
await page.waitForTimeout(300);
const dz = page.locator('.bt-drop');
ok(await dz.isVisible() && /Open beside/.test(await dz.innerText()), 'drag: a drop area shows while dragging');
const db = await dz.boundingBox();
ok(db.x >= area.x + area.width / 2 - 4, `drag: it covers the right half (${Math.round(db.x)} ≥ ${Math.round(area.x + area.width / 2)})`);
await shot(page, 'beside-1440-dragging');
await page.mouse.up(); await page.waitForTimeout(900);
ok(await panes(page) === 2 && (await titlesIn(page, 1)).join('|') === 'Timeline', `drag: dropping on the right half makes the second pane (${await titlesIn(page, 0)} / ${await titlesIn(page, 1)})`);
// dropping the right half's only tab back on the left strip collapses
await pane(page, 1).locator('.bt-tab', { hasText: 'Timeline' }).dragTo(pane(page, 0).locator('.bt-strip'), { targetPosition: { x: 400, y: 20 } }); await page.waitForTimeout(700);
ok(await panes(page) === 1, 'drag: back to one pane');

// ── closing a pane's last tab collapses ────────────────────────────────────────────────────────────────────
await beside(page, 'Timeline');
await page.locator('.bt-page:not([hidden]) .bt-menu-item', { hasText: 'Open beside' }).click(); await page.waitForTimeout(800);
ok(await panes(page) === 2, 'close: two panes again');
await pane(page, 1).locator('.bt-tab-x').click(); await page.waitForTimeout(600);
ok(await panes(page) === 1 && await page.locator('.bt-strip').count() === 1, 'close: the last tab of the right pane collapses to one pane');
ok(await page.locator('.brain-nav').boundingBox().then((b) => b.width > 200), 'close: and the page list is back');
// a lone tab cannot go beside
await page.locator('.bt-tab-x').first().click(); await page.waitForTimeout(300);
await page.locator('.bt-tab-x').first().click(); await page.waitForTimeout(500);
await row(page, QUOTES).click(); await page.waitForTimeout(500);
await page.locator('.bt-page:not([hidden]) .bt-more').click(); await page.waitForTimeout(150);
ok(await page.locator('.bt-page:not([hidden]) .bt-beside').isDisabled(), 'beside: a lone tab cannot go beside (the item is off, with its reason)');
await page.keyboard.press('Escape');

// ── the keyboard ────────────────────────────────────────────────────────────────────────────────────────────
await row(page, WORKTOPS).click(); await page.waitForTimeout(400);
await page.keyboard.press('Control+Backslash'); await page.waitForTimeout(700);
ok(await panes(page) === 2 && (await titlesIn(page, 1)).join('|') === 'Worktops', 'keyboard: Ctrl+\\ puts the front tab beside');
await page.keyboard.press('Control+Backslash'); await page.waitForTimeout(700);
ok(await panes(page) === 1, 'keyboard: Ctrl+\\ again brings it back');
await page.keyboard.press('Control+Backslash'); await page.waitForTimeout(700);

// ── 1100 and 1000 px, then 1440 again; no sideways scroll ────────────────────────────────────────────────────
await page.setViewportSize({ width: 1100, height: 900 }); await page.waitForTimeout(600);
ok(await panes(page) === 2 && await noSideways(page), 'width 1100: two panes, no sideways scroll');
const p0 = await pane(page, 0).boundingBox(), p1 = await pane(page, 1).boundingBox();
ok(p0.width >= 400 && p1.width >= 400 && (await page.locator('.brain-nav').boundingBox()).width <= 56, `width 1100: panes ${Math.round(p0.width)} and ${Math.round(p1.width)} px, the page list folded`);
await shot(page, 'beside-1100-folded');
await page.setViewportSize({ width: 1000, height: 900 }); await page.waitForTimeout(600);
ok(await panes(page) === 1 && await page.locator('.bt-strip').count() === 1 && await noSideways(page), 'width 1000: one strip, no sideways scroll');
const merged = await page.locator('.bt-tab .bt-tab-title').allInnerTexts();
ok(merged.join('|') === 'Quotes|Worktops' || (merged.length >= 2 && merged.at(-1) === 'Worktops'), `width 1000: the tabs are kept, left then right (${merged})`);
ok(await page.locator('.brain-pages > .doc:not([hidden])').count() === 1, 'width 1000: one page shows');
await page.locator('.bt-page:not([hidden]) .bt-more').click(); await page.waitForTimeout(150);
ok(await page.locator('.bt-page:not([hidden]) .bt-beside').isHidden(), 'width 1000: no Open beside');
await page.keyboard.press('Escape');
await shot(page, 'beside-1000-merged');
await page.setViewportSize({ width: 1288, height: 900 }); await page.waitForTimeout(700);
ok(await panes(page) === 2 && (await titlesIn(page, 1)).join('|') === 'Worktops' && await noSideways(page), `width 1440: the two panes come back (${await titlesIn(page, 0)} / ${await titlesIn(page, 1)})`);
await page.locator('.bt-slim .icon-btn').first().click().catch(() => {}); await page.waitForTimeout(300);
ok(await noSideways(page), 'width 1440: no sideways scroll with the list open');

// a single pane at 1440 with the list open: the preview still beside the text
await pane(page, 1).locator('.bt-tab-x').click(); await page.waitForTimeout(500);
await page.locator('.bt-page:not([hidden]) .bt-edit').click(); await page.waitForTimeout(800);
ok(await page.locator('.be-switch').isHidden() && await page.locator('.be-desk .preview').isVisible(), 'single pane, wide: the preview beside the text, no Write | Preview');
await page.locator('.be-done').click(); await page.waitForTimeout(800);
await ctx.close();

// ── a phone: no panes ───────────────────────────────────────────────────────────────────────────────────────
const pctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const ph = await pctx.newPage();
ph.on('pageerror', (e) => errs.push(e.message));
await ph.goto(`${BASE}/`); await reset(ph);
await ph.goto(addr(WORKTOPS)); await ph.waitForTimeout(1800);
ok(await ph.locator('.brain-pane').count() === 1 && await ph.locator('.bt-strip').isHidden(), 'phone: no panes, no strip');
await ph.locator('.bt-more').tap(); await ph.waitForTimeout(300);
ok(await ph.locator('.bt-beside').count() === 0, 'phone: no Open beside');
ok(await noSideways(ph), 'phone: no sideways scroll');
await pctx.close();

ok(errs.length === 0, `no script errors${errs.length ? ': ' + errs.slice(0, 3).join(' | ') : ''}`);
await browser.close();
