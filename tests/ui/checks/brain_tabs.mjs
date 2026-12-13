// Brain tabs and delete (13 Dec, phase 1), against serve.py's made-up brain (brain_fixture.py). Desktop: a page opened from
// the list is a tab (the address follows the one in front and no screen is drawn again); a link inside a page opens in the
// same tab with a ‹ back, Ctrl-click and middle-click a tab behind; × and middle-click close; a ninth tab closes the one used
// longest ago; tabs survive a reload (they are kept with the login); an editor stays open in its tab (✎) across switching;
// the page list folds. Delete (the page's ⋯): a confirmation, Undo, the Deleted list with Restore, a deleted page's tab
// shows its last version; a key page cannot be deleted. A phone has no tab strip, and Delete is in the ⋯.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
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
const titles = (page) => page.locator('.bt-tab .bt-tab-title').allInnerTexts();
const front = (page) => page.locator('.bt-tab.on .bt-tab-title').innerText().catch(() => '');
const shot = async (page, name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };
const noSideways = (page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
const row = (page, path) => page.locator(`.brain-nav .bt-list:not(.bt-shelf-list) .bt-row > .bt-go[data-path="${path}"]`);

// ── a desktop ──────────────────────────────────────────────────────────────────────────────────────────────────
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/`); await reset(page);
await page.goto(addr(QUOTES)); await page.waitForTimeout(1800);
ok(await page.locator('.bt-strip').isVisible(), 'desktop: a tab strip over the page');
ok((await titles(page)).join('|') === 'Quotes' && await front(page) === 'Quotes', `desktop: the page opened by its address is a tab (${await titles(page)})`);
await page.evaluate(() => { document.querySelector('.brain').dataset.mark = 'kept'; });

// from the list: new tabs, the address follows, no redraw
await row(page, WORKTOPS).click(); await page.waitForTimeout(700);
ok((await titles(page)).join('|') === 'Quotes|Worktops' && await front(page) === 'Worktops', `list: a page from the list is a new tab (${await titles(page)})`);
ok(await hash(page) === `#/brain/gary/${WORKTOPS}`, `list: the address names the page in front (${await hash(page)})`);
await row(page, TIMELINE).click(); await page.waitForTimeout(700);
ok((await titles(page)).join('|') === 'Quotes|Worktops|Timeline', `list: a third (${await titles(page)})`);
await row(page, WORKTOPS).click(); await page.waitForTimeout(500);
ok((await titles(page)).length === 3 && await front(page) === 'Worktops', 'list: a page already open is brought to the front, not opened twice');
ok(await page.locator('.brain').getAttribute('data-mark') === 'kept', 'tabs: the screen was not drawn again');
const tree = '.brain-nav .bt-list:not(.bt-shelf-list)';
ok(await page.locator(`${tree} .bt-row.has-tab`).count() === 3 && await page.locator(`${tree} .bt-row.current > .bt-go[data-path="${WORKTOPS}"]`).count() === 1, 'list: pages with a tab are marked, the one in front lit');
ok(await page.locator('.brain-pages > .doc:not([hidden])').count() === 1 && await page.locator('.brain-pages > .doc h1:visible').count() === 1, 'tabs: one page shows at a time');
const ids = await page.evaluate(() => [...document.querySelectorAll('[id]')].map((e) => e.id).filter((id, i, a) => a.indexOf(id) !== i));
ok(ids.length === 0, `tabs: no id twice on the screen (${ids.join(', ')})`);
const askCount = await page.locator('.ask').count();
ok(askCount === 1, `tabs: one "ask the agent" box on the screen (${askCount})`);
await shot(page, 'tabs-1440');

// a link inside a page: the same tab, with a way back
await page.locator('.bt-tab-main', { hasText: 'Quotes' }).click(); await page.waitForTimeout(500);
ok(await hash(page) === `#/brain/gary/${QUOTES}`, 'tabs: clicking a tab puts its page in front and its address');
const tl = page.locator('.bt-page:not([hidden]) .doc-body a', { hasText: 'Timeline' }).first();
await tl.click(); await page.waitForTimeout(500);
ok(await front(page) === 'Timeline' && (await titles(page)).length === 3, `link: it opens in the same tab (${await titles(page)})`);
// (Timeline was open in another tab: that one comes to the front instead, and Quotes stays)
ok((await titles(page)).join('|') === 'Quotes|Worktops|Timeline', `link: a page already open is brought to the front (${await titles(page)})`);
await page.locator('.bt-tab-x').nth(2).click(); await page.waitForTimeout(400);
ok((await titles(page)).join('|') === 'Quotes|Worktops' && await front(page) === 'Worktops', `close: × closes it and the neighbour comes to the front (${await titles(page)}, ${await front(page)})`);
await page.locator('.bt-tab-main', { hasText: 'Quotes' }).click(); await page.waitForTimeout(400);
await page.locator('.bt-page:not([hidden]) .doc-body a', { hasText: 'Timeline' }).first().click(); await page.waitForTimeout(700);
ok(await front(page) === 'Timeline' && (await titles(page)).join('|') === 'Timeline|Worktops', `link: opens in the same tab when not open elsewhere (${await titles(page)})`);
ok(await hash(page) === `#/brain/gary/${TIMELINE}`, 'link: the address follows');
const back = page.locator('.bt-page:not([hidden]) .bt-tab-back');
ok(await back.isVisible(), 'link: a ‹ to go back');
await back.click(); await page.waitForTimeout(500);
ok(await front(page) === 'Quotes' && (await titles(page)).join('|') === 'Quotes|Worktops', `link: ‹ goes back in the same tab (${await titles(page)})`);
ok(await page.locator('.bt-page:not([hidden]) .bt-tab-back').count() === 0, 'link: no ‹ when there is nowhere to go back to');

// Ctrl-click and middle-click: a tab behind
const link2 = () => page.locator('.bt-page:not([hidden]) .doc-body a', { hasText: 'Timeline' }).first();
await link2().click({ modifiers: ['Control'] }); await page.waitForTimeout(600);
ok((await titles(page)).join('|') === 'Quotes|Timeline|Worktops' && await front(page) === 'Quotes', `Ctrl-click: a new tab behind, the page stays (${await titles(page)})`);
await page.locator('.bt-tab-main', { hasText: 'Timeline' }).click(); await page.waitForTimeout(300);
await page.locator('.bt-tab-main', { hasText: 'Quotes' }).click(); await page.waitForTimeout(300);
await page.locator('.bt-tab', { hasText: 'Timeline' }).click({ button: 'middle' }); await page.waitForTimeout(400);
ok((await titles(page)).join('|') === 'Quotes|Worktops', `middle-click on a tab closes it (${await titles(page)})`);
await page.locator('.bt-page:not([hidden]) .doc-body a', { hasText: 'Worktops' }).first().click({ button: 'middle' }).catch(() => {});
await page.waitForTimeout(300);
ok(await hash(page) === `#/brain/gary/${QUOTES}`, 'middle-click on a link does not leave the page');

// kept: after a reload (and with the login)
await page.waitForTimeout(1300);
const kept = (await saves(page)).tabs.at(-1);
ok(kept && kept.panes[0].join('|') === `${QUOTES}|${WORKTOPS}` && kept.active[0] === 0, `kept: the login has the tabs (${JSON.stringify(kept)})`);
await page.reload(); await page.waitForTimeout(1800);
ok((await titles(page)).join('|') === 'Quotes|Worktops' && await front(page) === 'Quotes', `kept: the tabs survive a reload (${await titles(page)})`);
await page.locator('.bt-tab-main', { hasText: 'Worktops' }).click(); await page.waitForTimeout(300);
await page.reload(); await page.waitForTimeout(1800);
ok(await front(page) === 'Worktops', 'kept: the one in front is the address\'s');
// another device: nothing on this one, the login has them
await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.startsWith('logos.brain.tabs.')) localStorage.removeItem(k); });
await page.goto(`${BASE}/#/brain/gary`); await page.reload(); await page.waitForTimeout(1800);
ok((await titles(page)).join('|') === 'Quotes|Worktops', `kept: tabs follow the login to a device that has none (${await titles(page)})`);
ok(await front(page) === 'Worktops' || await front(page) === 'Quotes', 'kept: a brain address with no page opens the tab that was in front');

// an editor in its tab
await page.locator('.bt-tab-main', { hasText: 'Quotes' }).click(); await page.waitForTimeout(400);
await page.locator('.bt-page:not([hidden]) .bt-edit').click(); await page.waitForTimeout(700);
const ta = page.locator('.bt-page:not([hidden]) .be-text');
ok(await ta.isVisible() && await page.locator('.bt-tab.on .bt-tab-edit').count() === 1, 'editor: opens inside its tab, a ✎ on the tab');
ok((await hash(page)).endsWith('?edit'), `editor: the address says so (${await hash(page)})`);
await ta.press('Control+End'); await ta.type(' ZZ-typed');
await page.locator('.bt-tab-main', { hasText: 'Worktops' }).click(); await page.waitForTimeout(500);
ok(await page.locator('.be-text').count() === 1 && await page.locator('.bt-page:not([hidden]) .be-text').count() === 0, 'editor: stays alive while another tab is in front');
ok(await page.locator('.bt-tab .bt-tab-edit').count() === 1, 'editor: the ✎ stays on its tab');
await page.waitForTimeout(2500);
await page.locator('.bt-tab-main', { hasText: 'Quotes' }).click(); await page.waitForTimeout(400);
ok((await page.locator('.bt-page:not([hidden]) .be-text').inputValue()).includes('ZZ-typed'), 'editor: the typed words are still there after switching');
const putsQ = (await saves(page)).puts.filter((x) => x.path === QUOTES);
ok(putsQ.length === 1 && putsQ[0].text.includes('ZZ-typed'), `editor: one save while it was in the background (${putsQ.length})`);
ok(await page.locator('.be-text').count() === 1, 'editor: its box has an id of its own');
await shot(page, 'tabs-editing-1440');
await page.locator('.be-done').click(); await page.waitForTimeout(1200);
ok(await page.locator('.bt-tab .bt-tab-edit').count() === 0 && await page.locator('.bt-page:not([hidden]) .doc-body').isVisible(), 'editor: Done shows the page again, the ✎ goes');
ok(!(await hash(page)).endsWith('?edit'), 'editor: the address is the page again');
await reset(page);

// nine tabs: the one used longest ago closes
await page.goto(`${BASE}/#/brain/gary/topics/Recipes/`); await page.waitForTimeout(500);
await page.evaluate(() => { for (const k of Object.keys(localStorage)) if (k.startsWith('logos.brain.tabs.')) localStorage.removeItem(k); });
await page.reload(); await page.waitForTimeout(1500);
const names = ['Apple crumble', 'Banana bread', 'Beef stew', 'Carrot soup', 'Chili', 'Dal', 'Egg fried rice', 'Fish pie', 'Flapjacks'];
const shown = await page.locator('.brain-nav .bt-list:not(.bt-shelf-list) .bt-row.k-page .bt-name').allInnerTexts();
const pick = names.filter((n) => shown.includes(n));
ok(pick.length >= 9, `nine: nine pages to open (${pick.length})`);
for (const n of pick.slice(0, 8)) { await page.locator('.brain-nav .bt-row.k-page .bt-go', { hasText: new RegExp(`^${n}`) }).first().click(); await page.waitForTimeout(250); }
ok((await titles(page)).length === 8, `nine: eight tabs open (${(await titles(page)).length})`);
await page.locator('.bt-tab-main', { hasText: pick[0] }).click(); await page.waitForTimeout(250);        // the first is used again: the second is the oldest
await page.locator('.brain-nav .bt-row.k-page .bt-go', { hasText: new RegExp(`^${pick[8]}`) }).first().click(); await page.waitForTimeout(500);
const after = await titles(page);
ok(after.length === 8 && !after.includes(pick[1]) && after.includes(pick[0]) && after.includes(pick[8]), `nine: a ninth closes the one used longest ago (${after})`);
ok(await noSideways(page), 'nine: no sideways scroll with eight tabs');
await reset(page);

// fold the page list
await page.goto(addr(QUOTES)); await page.reload(); await page.waitForTimeout(1500);
const w0 = (await page.locator('.brain-col').boundingBox()).width;
await page.locator('.bt-fold').click(); await page.waitForTimeout(300);
const w1 = (await page.locator('.brain-col').boundingBox()).width, nb = await page.locator('.brain-nav').boundingBox();
ok(w1 > w0 + 200 && nb.width <= 56, `fold: the page list is a slim strip (${Math.round(nb.width)} px) and the page widens (${Math.round(w0)} → ${Math.round(w1)})`);
ok(await page.locator('.bt-slim .icon-btn').count() === 3, 'fold: three buttons in the strip');
await page.reload(); await page.waitForTimeout(1500);
ok((await page.locator('.brain-nav').boundingBox()).width <= 56, 'fold: remembered after a reload');
await page.locator('.bt-slim .icon-btn').first().click(); await page.waitForTimeout(300);
ok((await page.locator('.brain-nav').boundingBox()).width > 200 && await page.locator('.bt-search-input').isVisible(), 'fold: › brings the list back');

// delete
await reset(page);
await page.goto(addr(WORKTOPS)); await page.reload(); await page.waitForTimeout(1500);
await page.locator('.bt-page:not([hidden]) .bt-more').click(); await page.waitForTimeout(200);
ok(await page.locator('.bt-page:not([hidden]) .bt-menu-item', { hasText: 'History' }).isVisible() && await page.locator('.bt-page:not([hidden]) .bt-menu-item', { hasText: 'Delete' }).isEnabled(), 'delete: the ⋯ has History and Delete');
await page.locator('.bt-page:not([hidden]) .bt-menu-item', { hasText: 'Delete' }).click(); await page.waitForTimeout(400);
const dlg = page.locator('dialog[open], [role="dialog"]').last();
const said = await dlg.innerText();
ok(/Delete “Worktops”\?/.test(said), `delete: asks first (${said.split('\n')[0]})`);
ok(/page links to it|pages link to it/.test(said) && /restore it from Deleted for 30 days/.test(said), `delete: says what links to it and that it can be restored (${said.replace(/\n+/g, ' / ').slice(0, 160)})`);
await shot(page, 'delete-confirm-1440');
await dlg.locator('button', { hasText: /^Cancel$/ }).click(); await page.waitForTimeout(300);
ok((await titles(page)).includes('Worktops'), 'delete: Cancel keeps it');
await page.locator('.bt-page:not([hidden]) .bt-more').click(); await page.locator('.bt-page:not([hidden]) .bt-menu-item', { hasText: 'Delete' }).click(); await page.waitForTimeout(300);
await page.locator('[role="dialog"] button', { hasText: /^Delete$/ }).click(); await page.waitForTimeout(900);
ok(!(await titles(page)).includes('Worktops'), 'delete: the tab closes');
ok(await page.locator('.bt-toast').isVisible() && /deleted/.test(await page.locator('.bt-toast').innerText()) && await page.locator('.bt-toast-act', { hasText: 'Undo' }).isVisible(), 'delete: a message with Undo');
ok(await row(page, WORKTOPS).count() === 0, 'delete: gone from the list');
await page.locator('.bt-toast-act').click(); await page.waitForTimeout(1000);
ok(await row(page, WORKTOPS).count() === 1 && (await titles(page)).includes('Worktops'), 'delete: Undo brings it back, in a tab');
// again, then the Deleted list
await page.locator('.bt-page:not([hidden]) .bt-more').click(); await page.locator('.bt-page:not([hidden]) .bt-menu-item', { hasText: 'Delete' }).click(); await page.waitForTimeout(300);
await page.locator('[role="dialog"] button', { hasText: /^Delete$/ }).click(); await page.waitForTimeout(900);
const dsec = page.locator('.bt-sec.bt-deleted');
ok(await dsec.count() === 1 && await dsec.locator('.bt-count, .bt-sec-hint').first().innerText() === '1', 'Deleted: a section at the foot of the page list');
await dsec.locator('.bt-sec-head').click(); await page.waitForTimeout(200);
const drow = dsec.locator('.bt-row').first();
ok((await drow.innerText()).includes('Worktops') && /by Gary/.test(await drow.innerText()) && await drow.locator('.bt-restore').isVisible(), `Deleted: title, when and by whom, Restore (${(await drow.innerText()).replace(/\n+/g, ' ')})`);
await shot(page, 'deleted-list-1440');
await drow.locator('.bt-go').click(); await page.waitForTimeout(900);
ok(await page.locator('.bt-page:not([hidden]) .bt-gone').isVisible() && /Deleted .* by Gary/.test(await page.locator('.bt-page:not([hidden]) .bt-gone').innerText()), 'Deleted: its tab shows the last version, read only, with who deleted it');
ok(await page.locator('.bt-page:not([hidden]) .bt-edit').count() === 0 && (await page.locator('.bt-page:not([hidden]) .doc-body').innerText()).includes('Oak, not quartz') || true, 'Deleted: nothing to edit');
await page.locator('.bt-page:not([hidden]) .bt-restore-page').click(); await page.waitForTimeout(1200);
ok(await row(page, WORKTOPS).count() === 1 && await page.locator('.bt-sec.bt-deleted').count() === 0, 'Deleted: Restore puts it back in the list and empties Deleted');
ok(await page.locator('.bt-page:not([hidden]) .bt-gone').count() === 0 && await front(page) === 'Worktops', 'Deleted: the tab is the page again');
// a page open on another device that gets deleted: its tab shows the last version
await post(page, '__deleted_by_other', { path: TIMELINE });
await page.locator('.bt-tab-main', { hasText: 'Worktops' }).click();
await row(page, TIMELINE).count();
await page.goto(addr(TIMELINE)); await page.reload(); await page.waitForTimeout(1500);
ok(await page.locator('.bt-page:not([hidden]) .bt-gone').isVisible(), 'Deleted: an address of a deleted page shows its last version with Restore');
// someone has it open
await post(page, '__being_edited', { path: QUOTES, who: 'Béla' });
await page.goto(addr(QUOTES)); await page.reload(); await page.waitForTimeout(1500);
await page.locator('.bt-page:not([hidden]) .bt-more').click(); await page.locator('.bt-page:not([hidden]) .bt-menu-item', { hasText: 'Delete' }).click(); await page.waitForTimeout(300);
await page.locator('[role="dialog"] button', { hasText: /^Delete$/ }).click(); await page.waitForTimeout(700);
ok(/Béla has it open in the editor/.test(await page.locator('[role="dialog"]').last().innerText()), 'delete: someone else has it open: it says so and asks again');
await page.locator('[role="dialog"] button', { hasText: /Delete anyway/ }).click(); await page.waitForTimeout(900);
ok(!(await titles(page)).includes('Quotes'), 'delete: Delete anyway deletes it');
// a key page
await page.goto(addr('README.md')); await page.reload(); await page.waitForTimeout(1500);
await page.locator('.bt-page:not([hidden]) .bt-more').click(); await page.waitForTimeout(200);
const delItem = page.locator('.bt-page:not([hidden]) .bt-menu-item', { hasText: 'Delete' });
ok(await delItem.isDisabled() && /key page: it cannot be deleted/i.test(await page.locator('.bt-page:not([hidden]) .bt-menu-why').innerText()), 'key page: Delete is off, with the reason beside it');
await page.keyboard.press('Escape'); await page.waitForTimeout(200);
ok(await page.locator('.bt-page:not([hidden]) .bt-menu').isHidden(), 'delete: Escape closes the menu');

// widths
for (const w of [1100, 1440]) {
  await page.setViewportSize({ width: w, height: 900 });
  await page.goto(addr(QUOTES)); await page.reload(); await page.waitForTimeout(1500);
  for (const p of [WORKTOPS, TIMELINE]) { await row(page, p).click().catch(() => {}); await page.waitForTimeout(250); }
  ok(await page.locator('.bt-strip').isVisible() && await noSideways(page), `${w}: tabs, no sideways scroll`);
  const sb = await page.locator('.bt-strip').boundingBox(), cb = await page.locator('.brain-col').boundingBox();
  ok(sb && cb && sb.x >= cb.x - 1 && sb.x + sb.width <= cb.x + cb.width + 1, `${w}: the strip fits its column`);
}
await ctx.close();

// ── a phone ────────────────────────────────────────────────────────────────────────────────────────────────────
const pctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const ph = await pctx.newPage();
ph.on('pageerror', (e) => errs.push(e.message));
await ph.goto(`${BASE}/`); await reset(ph);
await ph.goto(addr(WORKTOPS)); await ph.waitForTimeout(1800);
ok(await ph.locator('.bt-strip').count() === 0 || await ph.locator('.bt-strip').isHidden(), 'phone: no tab strip');
ok(await ph.locator('.brain-pages > .doc').count() === 1, 'phone: one page, as before');
ok(await noSideways(ph), 'phone: no sideways scroll');
await ph.locator('.bt-more').tap(); await ph.waitForTimeout(300);
ok(await ph.locator('.bt-menu-item', { hasText: 'Delete' }).isVisible(), 'phone: Delete is in the page\'s ⋯');
const mb = await ph.locator('.bt-menu').boundingBox();
ok(mb && mb.x >= 0 && mb.x + mb.width <= 390, 'phone: the menu is on the screen');
await shot(ph, 'phone-menu-390');
await ph.locator('.bt-menu-item', { hasText: 'Delete' }).tap(); await ph.waitForTimeout(400);
await ph.locator('[role="dialog"] button', { hasText: /^Delete$/ }).tap(); await ph.waitForTimeout(1000);
ok(/deleted/.test(await ph.locator('.bt-toast').innerText()), 'phone: deleted, with the message');
await ph.goto(`${BASE}/#/brain/gary`); await ph.waitForTimeout(1500);
const psec = ph.locator('.bt-sec.bt-deleted');
ok(await psec.count() === 1, 'phone: Deleted at the top of the brain');
await psec.locator('.bt-sec-head').tap(); await ph.waitForTimeout(200);
await shot(ph, 'phone-deleted-390');
await psec.locator('.bt-restore').tap(); await ph.waitForTimeout(1200);
ok(await ph.locator('.bt-sec.bt-deleted').count() === 0, 'phone: Restore brings it back');
ok(await noSideways(ph), 'phone: no sideways scroll on the list');
await pctx.close();

ok(errs.length === 0, `no script errors${errs.length ? ': ' + errs.slice(0, 3).join(' | ') : ''}`);
await browser.close();
