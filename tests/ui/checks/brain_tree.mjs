// The Brain, phase 1 of the phone/desktop redesign (4 Dec), against serve.py's made-up nested brain (brain_fixture.py).
// Phone: opens folded on the tree; a folder's name steps in (breadcrumb, Back steps out), its arrow peeks in place (two
// levels at most); big folders group themselves (daily notes by month, others Newest 10 and Show all, A to Z); a page
// renders its links ([[x]] and relative .md, a missing one dashed), "Linked from N pages", folds a long page's sections
// with an outline to jump; Pinned and Recent; no Obsidian link anywhere. Desktop: the tree on the left, the page on the
// right, the arrow keys move through the tree.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2];
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const hash = (p) => p.evaluate(() => decodeURIComponent(location.hash));
const crumbText = (p, scope = '') => p.locator(`${scope} .bt-crumbs li:visible`).allInnerTexts().then((t) => t.map((x) => x.replace(/›/g, '').trim()).join(' › '));
const noObsidian = async (p, where) => {
  const n = await p.evaluate(() => [...document.querySelectorAll('a[href]')].filter((a) => /^obsidian:/i.test(a.getAttribute('href'))).length
    + (document.body.innerText.match(/Obsidian/g) || []).length);
  ok(n === 0, `${where}: no Obsidian link or wording (${n})`);
};

// ── phone ──────────────────────────────────────────────────────────────────
const phone = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
phone.on('pageerror', (e) => errs.push(e.message));
await phone.goto(`${BASE}/__brain_reset`);
await phone.goto(`${BASE}/#/brain/gary`); await phone.waitForTimeout(1800);
ok(await phone.locator('.brain-nav').isVisible() && await phone.locator('.brain .doc').isHidden(), 'phone: the Brain opens on the tree, not on a page');
ok(await phone.locator('.bt-search-input').isVisible(), 'phone: search on top of the tree');
const rows = await phone.locator('.bt-list .bt-row').count();
const pageRows = await phone.locator('.bt-list > .bt-row.k-page').count();
ok(rows < 100 && rows >= 5 && pageRows <= 3, `phone: folded at the start (${rows} rows, ${pageRows} loose pages)`);
ok((await phone.locator('.bt-list > .k-folder .bt-name').allInnerTexts()).slice(0, 5).join('|') === 'Projects|People|Topics|Daily notes|Inbox', 'phone: the top folders in their order');
await noObsidian(phone, 'phone tree');
// the agent menu's Brain is the Brain in Logos
await phone.locator('.agent-menu > summary').click(); await phone.waitForTimeout(300);
const brainItem = await phone.locator('.agent-menu-list a', { hasText: 'Brain' }).getAttribute('href');
ok(brainItem === '#/brain/gary', `phone: the agent menu's Brain opens the Brain in Logos (${brainItem})`);
await phone.keyboard.press('Escape'); await phone.locator('.agent-menu > summary').click().catch(() => {}); await phone.waitForTimeout(200);
// peek: the arrow unfolds in place, one level only
const projects = phone.locator('.bt-list > .k-folder', { has: phone.locator('.bt-name', { hasText: /^Projects$/ }) });
await projects.locator('> .bt-chev').click(); await phone.waitForTimeout(300);
ok(await hash(phone) === '#/brain/gary' && await projects.locator('> .bt-chev').getAttribute('aria-expanded') === 'true', 'phone: the arrow peeks inside without leaving');
ok(await projects.locator('.bt-sub .k-folder .bt-name', { hasText: 'House' }).isVisible() && await projects.locator('.bt-sub .bt-name', { hasText: 'Garden shed' }).isVisible(), 'phone: a peek shows the folder\'s folders and pages');
ok(await projects.locator('.bt-sub .bt-chev').count() === 0, 'phone: a peeked folder\'s folders do not unfold further (two levels at most)');
const indent = await projects.locator('.bt-sub > .bt-row').first().evaluate((el) => parseFloat(getComputedStyle(el).paddingLeft));
ok(indent === 22, `phone: one level in is 22 px (${indent})`);
await projects.locator('> .bt-chev').click(); await phone.waitForTimeout(200);
// step in: the name re-roots the tree, with the breadcrumb
await phone.locator('.bt-list > .k-folder .bt-go', { hasText: 'Projects' }).click(); await phone.waitForTimeout(900);
ok(await hash(phone) === '#/brain/gary/projects/' && (await phone.locator('.bt-folder h1').innerText()) === 'Projects', `phone: a folder's name steps into it (${await hash(phone)})`);
ok(await crumbText(phone, '.bt-folder') === 'Brain › Projects', `phone: breadcrumb ${await crumbText(phone, '.bt-folder')}`);
await phone.locator('.bt-list > .k-folder .bt-go', { hasText: 'House' }).click(); await phone.waitForTimeout(900);
ok(await crumbText(phone, '.bt-folder') === 'Brain › Projects › House', `phone: deeper (${await crumbText(phone, '.bt-folder')})`);
ok(await phone.locator('.bt-folder [aria-current="location"]').innerText() === 'House', 'phone: the breadcrumb marks where you are');
await phone.locator('.bt-list > .k-folder .bt-go', { hasText: 'Kitchen refit' }).click(); await phone.waitForTimeout(900);
await phone.screenshot({ path: `${OUT}/brain-tree-phone-folder.png` });
await phone.goBack(); await phone.waitForTimeout(900);
ok(await hash(phone) === '#/brain/gary/projects/House/', `phone: Back steps out a folder (${await hash(phone)})`);
await phone.locator('.bt-folder .bt-crumbs a', { hasText: 'Brain' }).click(); await phone.waitForTimeout(900);
ok(await hash(phone) === '#/brain/gary' && await phone.locator('.bt-tree-head').isVisible(), 'phone: the breadcrumb goes back to the top');
await phone.locator('.bt-list > .k-folder .bt-go', { hasText: 'Projects' }).click(); await phone.waitForTimeout(700);
await phone.locator('.bt-up').click(); await phone.waitForTimeout(700);
ok(await hash(phone) === '#/brain/gary', 'phone: the arrow beside the breadcrumb goes up');

// a page
await phone.goto(`${BASE}/#/brain/gary/projects/House/Kitchen%20refit/Quotes.md`); await phone.waitForTimeout(1600);
ok(await phone.locator('.brain .doc').isVisible() && await phone.locator('.brain-nav').isHidden(), 'phone: a page replaces the tree');
ok(await crumbText(phone, '.doc') === 'Brain › Projects › House › Kitchen refit', `phone: the page's breadcrumb (${await crumbText(phone, '.doc')})`);
const tl = phone.locator('.doc-body a.wikilink', { hasText: 'Timeline' });
ok(decodeURIComponent(await tl.getAttribute('href')) === '#/brain/gary/projects/House/Kitchen refit/Timeline.md', 'phone: a relative .md link goes to its page');
ok(decodeURIComponent(await phone.locator('.doc-body a.wikilink', { hasText: 'Worktops' }).getAttribute('href')).endsWith('Kitchen refit/Worktops.md'), 'phone: a [[wikilink]] goes to its page');
ok(decodeURIComponent(await phone.locator('.doc-body a.wikilink', { hasText: 'Tom (neighbour)' }).getAttribute('href')) === '#/brain/gary/people/Tom (neighbour).md', 'phone: a [[wikilink]] to another folder');
const missing = phone.locator('.doc-body .wikilink.missing', { hasText: 'Extractor fans' });
ok(await missing.count() === 1 && await missing.evaluate((el) => el.tagName === 'SPAN' && getComputedStyle(el).textDecorationStyle === 'dashed' && el.textContent.includes('(no page yet)')), 'phone: a link to a missing page is dashed and says so');
const ext = phone.locator('.doc-body a.md-ext');
ok(await ext.getAttribute('target') === '_blank' && (await ext.getAttribute('rel')).includes('noopener'), 'phone: a web link opens in a new tab');
ok(await phone.locator('.doc-body em', { hasText: 'ask' }).count() === 1 && await phone.locator('.doc-body em', { hasText: 'online' }).count() === 1, 'phone: *italic* and _italic_ render');
ok(await phone.locator('.doc-body li > ul > li', { hasText: 'two reviews' }).count() === 1, 'phone: a nested list is nested');
ok(await phone.locator('.doc-body blockquote').count() === 1, 'phone: a quote renders');
await phone.waitForTimeout(400);
ok(/Linked from 4 pages/.test(await phone.locator('.bt-backlinks').innerText()), `phone: "Linked from 4 pages" (${(await phone.locator('.bt-backlinks').innerText().catch(() => '')).split('\n')[0]})`);
ok(await phone.locator('.bt-backlinks .bl-link', { hasText: 'Notes of' }).count() === 1, 'phone: a daily note that links here is listed');
await noObsidian(phone, 'phone page');
ok(await phone.locator('.doc-tools .bt-edit').isVisible(), 'phone: Edit on the page (phase 2)');
// pin it, then it is on top of the brain
await phone.locator('.doc-tools .bt-pin').click(); await phone.waitForTimeout(400);
ok(await phone.locator('.doc-tools .bt-pin').getAttribute('aria-pressed') === 'true', 'phone: a page can be pinned');
await phone.screenshot({ path: `${OUT}/brain-tree-phone-page.png` });
// the breadcrumb leads back to the folder with the page highlighted
await phone.locator('.doc .bt-crumbs a', { hasText: 'Kitchen refit' }).click(); await phone.waitForTimeout(900);
ok(await phone.locator('.bt-row.current .bt-name').innerText() === 'Quotes', 'phone: back in its folder, the page is highlighted');
await phone.goto(`${BASE}/#/brain/gary`); await phone.waitForTimeout(1500);
ok(await phone.locator('.bt-pinned .bt-name', { hasText: 'Quotes' }).isVisible(), 'phone: Pinned at the top of the brain');
ok(await phone.locator('.bt-recent').count() === 0 || !(await phone.locator('.bt-recent .bt-name', { hasText: /^Quotes$/ }).count()), 'phone: a pinned page is not repeated in Recent');
// a long page opens mostly folded; the outline jumps
await phone.goto(`${BASE}/#/brain/gary/topics/Long%20page.md`); await phone.waitForTimeout(1500);
const exp = await phone.locator('.fold-head').evaluateAll((b) => b.map((x) => x.getAttribute('aria-expanded')));
ok(exp.join(',') === 'true,false,false', `phone: a long page opens with its first section only (${exp})`);
ok(await phone.locator('.fold-head').nth(1).locator('.bt-count').innerText() === '40', 'phone: a folded section says how much it holds');
await phone.locator('.bt-outline').click(); await phone.waitForTimeout(500);
ok(await phone.locator('.outline-item').count() === 3, 'phone: the outline lists the headings');
await phone.locator('.outline-item', { hasText: 'Third part' }).click(); await phone.waitForTimeout(800);
ok(await phone.locator('.fold-head').nth(2).getAttribute('aria-expanded') === 'true', 'phone: the outline opens the section it jumps to');
await phone.locator('.fold-all').click(); await phone.waitForTimeout(300);
ok((await phone.locator('.fold-head[aria-expanded="true"]').count()) === 3, 'phone: Open all sections');
// big folders group themselves
await phone.goto(`${BASE}/#/brain/gary/daily/`); await phone.waitForTimeout(1200);
const months = await phone.locator('.bt-group-head').evaluateAll((b) => b.map((x) => x.getAttribute('aria-expanded')));
ok(months.length >= 3 && months[0] === 'true' && months.slice(1).every((m) => m === 'false'), `phone: daily notes by month, the newest open (${months})`);
ok(await phone.locator('.bt-row.k-page').count() <= 31, 'phone: only the open month is drawn');
await phone.goto(`${BASE}/#/brain/gary/topics/Recipes/`); await phone.waitForTimeout(1200);
ok(await phone.locator('.bt-row.k-page').count() === 10 && await phone.locator('.bt-caption', { hasText: 'Newest 10' }).isVisible(), 'phone: a big folder shows its newest 10');
await phone.locator('.bt-more-link', { hasText: 'Show all 36' }).click(); await phone.waitForTimeout(400);
const letters = await phone.locator('.bt-group-name').allInnerTexts();
ok(letters[0] === 'A' && letters.includes('E') && letters.length >= 10, `phone: Show all groups it A to Z (${letters.slice(0, 6).join(',')}…)`);
await phone.locator('.bt-group-head', { hasText: /^\s*B/ }).first().click(); await phone.waitForTimeout(300);
ok(await phone.locator('.bt-group.open .bt-name', { hasText: 'Banana bread' }).isVisible(), 'phone: a letter opens');
// search: names at once, then words
await phone.goto(`${BASE}/#/brain/gary`); await phone.waitForTimeout(1200);
await phone.locator('.bt-search-input').fill('worktop'); await phone.waitForTimeout(900);
ok(await phone.locator('.bt-results .bt-hit', { hasText: 'Worktops' }).first().isVisible() && await phone.locator('.bt-browse').isHidden(), 'phone: search finds a page by its name');
await phone.locator('.bt-search .search-clear').click(); await phone.waitForTimeout(300);
ok(await phone.locator('.bt-browse').isVisible() && await phone.locator('.bt-results').isHidden(), 'phone: ✕ brings the tree back');
const sw = await phone.evaluate(() => document.documentElement.scrollWidth);
ok(sw <= 412, `phone: nothing wider than the screen (${sw})`);

// ── desktop ────────────────────────────────────────────────────────────────
const desk = await browser.newPage({ viewport: { width: 1440, height: 900 } });
desk.on('pageerror', (e) => errs.push(e.message));
await desk.goto(`${BASE}/#/brain/gary/projects/House/Kitchen%20refit/Quotes.md`); await desk.waitForTimeout(1800);
const nb = await desk.locator('.brain-nav').boundingBox(), db = await desk.locator('.brain .doc').boundingBox();
ok(nb && db && nb.x + nb.width <= db.x + 1, 'desktop: the tree on the left, the page on the right');
ok(await desk.locator(".brain-nav .bt-list:not(.bt-shelf-list) .bt-row.current .bt-name").innerText() === 'Quotes', 'desktop: the tree is in the page\'s folder, the page highlighted');
ok(await desk.locator('.doc-tools .btn', { hasText: 'Edit' }).isVisible(), 'desktop: Edit as before');
await noObsidian(desk, 'desktop page');
// (13 Dec: the brain's address with tabs open shows the tab that was in front; with none open, this week's changes)
await desk.goto(`${BASE}/#/brain/gary`); await desk.waitForTimeout(1500);
ok(await desk.locator('.bt-page:not([hidden])').count() === 1 && await desk.locator('.bt-tab.on').count() === 1, 'desktop: the brain\'s address brings back the tab that was in front');
await desk.locator('.bt-tab.on .bt-tab-x').click(); await desk.waitForTimeout(600);
await desk.goto(`${BASE}/#/brain/gary`); await desk.waitForTimeout(1500);
ok(/Changed this week/i.test(await desk.locator('.doc').innerText()), 'desktop: with no page, the right side has this week\'s changes');
// keys
await desk.locator('.bt-list > .k-folder .bt-go').first().focus();
await desk.keyboard.press('ArrowDown');
ok(await desk.evaluate(() => document.activeElement.closest('li')?.querySelector('.bt-name')?.textContent) === 'People', 'desktop: Down moves to the next row');
await desk.keyboard.press('ArrowRight'); await desk.waitForTimeout(300);
ok(await desk.locator('.bt-list > .k-folder', { has: desk.locator('.bt-name', { hasText: /^People$/ }) }).locator('> .bt-chev').getAttribute('aria-expanded') === 'true', 'desktop: Right peeks into a folder');
await desk.keyboard.press('ArrowLeft'); await desk.waitForTimeout(300);
ok(await desk.locator('.bt-list > .k-folder', { has: desk.locator('.bt-name', { hasText: /^People$/ }) }).locator('> .bt-chev').getAttribute('aria-expanded') === 'false', 'desktop: Left folds it again');
await desk.keyboard.press('Enter'); await desk.waitForTimeout(900);
ok(await hash(desk) === '#/brain/gary/people/', `desktop: Enter steps in (${await hash(desk)})`);
await desk.screenshot({ path: `${OUT}/desk/brain-tree.png` });
ok(errs.length === 0, `no page errors ${errs.slice(0, 2).join('; ')}`);
await browser.close();
