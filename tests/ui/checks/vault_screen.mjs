// Vault (F47 phase 3, 30 Nov; called Files until 4 Dec): an agent's vault from its view pill. Pictures or kinds, who sent
// each and when, Pin, Delete with Undo, the Deleted list with Restore, "Expires in N days" near the end of the 90 days,
// search with why each was found. 4 Dec: the overview by type (All types, Documents, Spreadsheets…, counts and sizes),
// a type's extension chips, search within a type, sort; old #/…/files links still open it. Desktop and phone.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2], base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// Waits for a condition rather than a fixed time (a busy machine is slower).
const until = async (fn, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise((r) => setTimeout(r, 100)); } return false; };
const reset = (page) => page.evaluate(() => { sessionStorage.clear(); return fetch('/api/v2/agents/household/files?reset=1'); });
const flat = (s) => s.replace(/\s+/g, ' ').trim();

const desk = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'en-US' });
await desk.goto(`${base}/#/brain/household`); await desk.waitForTimeout(1500);      // (an agent page with its pill; Routines is one page for all since 7 Dec)
await reset(desk);
await desk.locator('.agent-menu > summary').first().click();
const items = (await desk.locator('.agent-menu-list a').allInnerTexts()).map((t) => t.replace(/[↗\s]+$/, ''));
ok(items.join('|') === 'Chat|Brain|Vault|Routines|Activity|Settings', `desktop: the pill offers Vault beside Brain (${items.join(', ')})`);
await desk.locator('.agent-menu-list a', { hasText: 'Vault' }).click(); await desk.waitForTimeout(1500);
ok(desk.url().endsWith('#/agents/household/vault'), `desktop: it opens #/agents/household/vault (${desk.url().split('#')[1]})`);
ok((await desk.locator('.agent-menu > summary').first().innerText()).startsWith('Vault'), 'desktop: the pill names Vault');
ok(/Vault · Logos$/.test(await desk.title()), `desktop: the page title says Vault (${await desk.title()})`);
ok(!/\bFiles\b/.test(await desk.locator('.files-page').innerText()), 'desktop: the screen no longer calls itself Files');
const rows = desk.locator('.file-row');
ok(await rows.count() === 10, `desktop: ten kept files, the deleted one apart (${await rows.count()})`);
ok(flat(await desk.locator('.files-tabs').innerText()) === 'Kept (10) Pinned (1) Deleted (1)', `desktop: Kept, Pinned, Deleted with counts (${flat(await desk.locator('.files-tabs').innerText())})`);

// The overview by type
const types = desk.locator('.vault-types button');
const typeTexts = (await types.allInnerTexts()).map(flat);
ok(typeTexts.join(' | ') === 'All types 10 · 11.8 MB | Documents 4 · 319 KB | Spreadsheets 2 · 65 KB | Images 1 · 2.3 MB | Audio 1 · 1.1 MB | Archives 1 · 8.0 MB | Code and data 1 · 2 KB',
  `desktop: the overview: all, then each type there is with how many and their size (${typeTexts.join(' | ')})`);
ok(flat(await desk.locator('.vault-types button[aria-pressed="true"]').innerText()) === 'All types 10 · 11.8 MB', 'desktop: All types is picked first');
ok(await desk.locator('.vault-types').getAttribute('aria-label') === 'File types', 'desktop: the types are a labelled group');
const side = await desk.locator('.vault-types').boundingBox(), list = await desk.locator('.files-list').boundingBox();
ok(side && list && side.x + side.width <= list.x && Math.abs(side.y - list.y) < 120, `desktop: the types are a list at the side of the files (${JSON.stringify(side)} ${JSON.stringify(list)})`);
ok(flat(await desk.locator('.files-head').innerText()).replace(/[↑↓]/g, '').replace(/\s+/g, ' ').trim().toLowerCase() === 'name type size sent', 'desktop: the files are a table: name, type, size, sent');
await desk.screenshot({ path: `${out}/desk/vault.png`, fullPage: true });

await types.filter({ hasText: 'Documents' }).click();
ok(await until(async () => await rows.count() === 4), `desktop: Documents shows only the four documents (${await rows.count()})`);
ok(await desk.locator('.vault-types button', { hasText: 'Documents' }).getAttribute('aria-pressed') === 'true', 'desktop: Documents is pressed');
ok((await desk.locator('.file-row').evaluateAll((els) => els.map((e) => e.dataset.type))).every((t) => t === 'documents'), 'desktop: every row shown is a document');
const exts = (await desk.locator('.vault-exts button').allInnerTexts()).map(flat);
ok(exts.join(' | ') === 'All documents | PDF 2 | DOCX 1 | TXT 1', `desktop: a chip per extension, most first (${exts.join(' | ')})`);
await desk.locator('.vault-exts button', { hasText: 'PDF' }).click();
ok(await until(async () => await rows.count() === 2), 'desktop: PDF shows only the PDFs');
ok(await desk.locator('.vault-exts button', { hasText: 'PDF' }).getAttribute('aria-pressed') === 'true', 'desktop: the PDF chip is pressed');
ok(/^2 files · 271 KB$/.test(await desk.locator('.vault-summary').innerText()), `desktop: says how many and how big (${await desk.locator('.vault-summary').innerText()})`);
await desk.screenshot({ path: `${out}/desk/vault-documents-pdf.png`, fullPage: true });
await desk.locator('.vault-exts button', { hasText: 'All documents' }).click();
ok(await until(async () => await rows.count() === 4), 'desktop: All documents shows the four again');

// Sort
await desk.selectOption('.vault-sort', 'size');
ok((await desk.locator('.file-row').evaluateAll((els) => els.map((e) => e.dataset.id))).join() === 'a00000000002,a00000000003,a00000000004,a0000000000b', 'desktop: Largest first');
await desk.selectOption('.vault-sort', 'name');
ok((await desk.locator('.file-title').allInnerTexts()).join('|') === 'Boiler service receipt|Flat lease|Kettle warranty|School trip to the museum', 'desktop: by name');
await desk.locator('.files-head-date').click();
ok((await desk.locator('.file-row').evaluateAll((els) => els.map((e) => e.dataset.id))).join() === 'a0000000000b,a00000000002,a00000000003,a00000000004', 'desktop: the Sent head sorts newest first');
await desk.locator('.files-head-date').click();
ok((await desk.locator('.file-row').evaluateAll((els) => els.map((e) => e.dataset.id)))[0] === 'a00000000004', 'desktop: and again oldest first');
await desk.selectOption('.vault-sort', 'new');

// Search within a type, then across all
await desk.fill('.files-search', 'warranty');
ok(await until(async () => await rows.count() === 2), `desktop: search within Documents finds the two documents (${await rows.count()})`);
const kettle = desk.locator('.file-row[data-id="a0000000000b"] .file-why');
ok(/Name: Kettle warranty/.test(flat(await kettle.innerText())) && /Sent with: “kettle warranty”/.test(flat(await kettle.innerText())),
  `desktop: says why: its name and what it was sent with ("${flat(await kettle.innerText())}")`);
ok(await kettle.locator('mark.file-hit').count() === 2 && (await kettle.locator('mark').first().innerText()).toLowerCase() === 'warranty', 'desktop: the matched words are marked');
const boiler = flat(await desk.locator('.file-row[data-id="a00000000003"] .file-why').innerText());
ok(/In the note: …the boiler warranty expires 2027…/.test(boiler), `desktop: or where in the note ("${boiler}")`);
ok(/Searched by words and meaning\./.test(await desk.locator('.files-how').innerText()) && !/within about ten minutes/.test(await desk.locator('.files-how').innerText()),
  'desktop: says how it searched; the rest waits behind its ⓘ');
await desk.click('.files-how .st-info');
ok(/within about ten minutes/.test(await desk.locator('.files-how').innerText()) && await desk.locator('.files-how .st-info').getAttribute('aria-expanded') === 'true',
  'desktop: its ⓘ says that contents are searched through the note');
ok(await desk.locator('.vault-sort option[value="best"]').count() === 1 && await desk.locator('.vault-sort').inputValue() === 'best', 'desktop: a search is best first');
await desk.screenshot({ path: `${out}/desk/vault-search.png`, fullPage: true });
ok((await types.allInnerTexts()).map(flat).join(' | ') === 'All types 2 · 95 KB | Documents 2 · 95 KB', `desktop: while searching, the overview counts what was found (${(await types.allInnerTexts()).map(flat).join(' | ')})`);
await desk.fill('.files-search', 'budget');
ok(await until(async () => /No files match/.test(await desk.locator('.files-list-box').innerText())), 'desktop: a spreadsheet is not found within Documents');
ok(/Spreadsheets 1/.test(flat(await desk.locator('.vault-types').innerText())), 'desktop: but the overview shows where it is');
await types.filter({ hasText: 'All types' }).click();
await desk.fill('.files-search', 'whose turn for the bins');
ok(await until(async () => await rows.count() === 1 && await desk.locator('.file-row[data-id="a00000000001"]').count() === 1), 'desktop: across all types search finds by meaning');
ok(/Similar meaning: Flat 5 puts the bins out on Tuesday\./.test(flat(await desk.locator('.file-why').innerText())), `desktop: a meaning-only hit says so, with its note (${flat(await desk.locator('.file-why').innerText())})`);
await desk.fill('.files-search', 'meter');
ok(await until(async () => /Searched by words only: meaning search is off\./.test(await desk.locator('.files-how').innerText().catch(() => ''))), 'desktop: words only says meaning search is off');
await desk.fill('.files-search', 'zzzz');
ok(await until(async () => /No files match/.test(await desk.locator('.files-list-box').innerText())), 'desktop: nothing found says so');
await desk.fill('.files-search', '');
ok(await until(async () => await rows.count() === 10), 'desktop: clearing the search shows them all again');
ok(await desk.locator('.vault-sort').inputValue() === 'new', 'desktop: and newest first again');
// 7 Dec review: a slow search cleared before it answers does not come back under the empty box.
await desk.route('**/files/search?*', async (r) => { await new Promise((ok2) => setTimeout(ok2, 1200)); await r.continue().catch(() => {}); });
await desk.fill('.files-search', 'whose turn for the bins'); await desk.waitForTimeout(500);
await desk.fill('.files-search', ''); await desk.waitForTimeout(1600);
ok(await rows.count() === 10 && await desk.locator('.vault-sort').inputValue() === 'new', `desktop: a search cleared while it runs is dropped (${await rows.count()})`);
await desk.unroute('**/files/search?*');

// The rows as before
const photo = desk.locator('.file-row[data-id="a00000000001"]');
ok(await photo.locator('.file-pic img').count() === 1, 'desktop: a photo shows its picture');
ok(await desk.locator('.file-row[data-id="a00000000002"] .file-pic svg').count() === 1, 'desktop: a document shows its kind');
ok(/From Béla/.test(await photo.locator('.file-by').innerText()) && (await photo.locator('.file-col-size').innerText()) === '2.3 MB'
  && (await photo.locator('.file-col-type').innerText()) === 'Photo', 'desktop: who sent it, then its type and size in columns');
ok((await desk.locator('.file-row[data-id="a00000000003"] .file-flag.soon').innerText()) === 'Expires in 6 days', 'desktop: a file near its 90 days says when it expires');
ok(await desk.locator('.file-row[data-id="a00000000002"] .file-flag').count() === 0, 'desktop: a newer file says nothing about expiring');
ok((await desk.locator('.file-row[data-id="a00000000004"] .file-flag.pinned').innerText()) === 'Pinned', 'desktop: a pinned file says so');
ok(await photo.locator('a.file-open').getAttribute('href') === '/api/v2/agents/household/files/a00000000001/content', 'desktop: a row opens the original');
ok(await photo.locator('a.file-dl').getAttribute('href') === '/api/v2/agents/household/files/a00000000001/content?download=1', 'desktop: and downloads it');

// Pin
await desk.locator('.file-row[data-id="a00000000002"] .file-pin').click();
ok(await until(async () => await desk.locator('.file-row[data-id="a00000000002"] .file-pin').getAttribute('aria-pressed') === 'true'), 'desktop: Pin pins it');
ok(/Pinned \(2\)/.test(await desk.locator('.files-tabs').innerText()), 'desktop: and it counts as pinned');
ok(/kept until you unpin it/.test(await desk.locator('.files-note').innerText()), 'desktop: says what pinning means');
// Delete, then Undo
await desk.locator('.file-row[data-id="a00000000002"] .file-del').click();
ok(await until(async () => await desk.locator('.file-row[data-id="a00000000002"]').count() === 0), 'desktop: Delete takes it out of Kept');
ok(/Documents 3/.test(flat(await desk.locator('.vault-types').innerText())), 'desktop: and out of the overview\'s count');
ok(/moved to Deleted/.test(await desk.locator('.files-note').innerText()), 'desktop: and says where it went');
await desk.locator('.files-note button', { hasText: 'Undo' }).click();
ok(await until(async () => await desk.locator('.file-row[data-id="a00000000002"]').count() === 1), 'desktop: Undo brings it back');
// The graveyard: its own overview
await desk.locator('.files-tabs button', { hasText: 'Deleted' }).click(); await desk.waitForTimeout(300);
const dead = desk.locator('.file-row[data-id="a00000000005"]');
ok(await desk.locator('.file-row').count() === 1 && /Over 90 days old · removed for good in 21 days/.test(await dead.innerText()), `desktop: Deleted shows the graveyard and when it goes ("${(await dead.innerText()).replace(/\n/g, ' | ')}")`);
ok((await types.allInnerTexts()).map(flat).join(' | ') === 'All types 1 · 303 KB | Images 1 · 303 KB', 'desktop: the overview counts the list you are on');
await dead.locator('button', { hasText: 'Restore' }).click();
ok(await until(async () => await desk.locator('.file-row').count() === 0) && /Nothing deleted/.test(await desk.locator('.files-list-box').innerText()), 'desktop: Restore takes it out of Deleted');
await desk.locator('.files-tabs button', { hasText: 'Kept' }).click(); await desk.waitForTimeout(300);
ok(await desk.locator('.file-row[data-id="a00000000005"]').count() === 1, 'desktop: and it is kept again');

// Old links
await desk.goto(`${base}/#/agents/household/files`); await desk.waitForTimeout(1200);
ok(desk.url().endsWith('#/agents/household/vault') && await desk.locator('.vault-types').count() === 1, `desktop: an old Files link opens the Vault (${desk.url().split('#')[1]})`);
await desk.goto(`${base}/#/vault/household`); await desk.waitForTimeout(1200);
ok(desk.url().endsWith('#/agents/household/vault'), `desktop: #/vault/<agent> opens that agent's Vault (${desk.url().split('#')[1]})`);
await desk.goto(`${base}/#/vault`); await desk.waitForTimeout(1500);
ok(/#\/agents\/[\w-]+\/vault$/.test(desk.url()), `desktop: #/vault opens your agent's Vault (${desk.url().split('#')[1]})`);

// Phone
const phone = await browser.newPage({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
await phone.goto(`${base}/#/agents/household`); await phone.waitForTimeout(800);
await reset(phone);
await phone.goto(`${base}/#/agents/household/vault`); await phone.waitForTimeout(1800);
ok(await phone.locator('.agent-bar.one-bar').first().isVisible(), 'phone: the agent\'s own bar heads it');
ok(await phone.locator('.file-row').count() === 10, 'phone: the files are listed');
ok(await phone.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'phone: nothing wider than the screen');
const strip = await phone.locator('.vault-types').evaluate((el) => ({ dir: getComputedStyle(el).flexDirection, scrolls: el.scrollWidth > el.clientWidth, over: getComputedStyle(el).overflowX }));
ok(strip.dir === 'row' && strip.scrolls && strip.over === 'auto', `phone: the type chips are one row that scrolls sideways (${JSON.stringify(strip)})`);
const chipH = await phone.$$eval('.vault-types button', (els) => els.map((e) => Math.round(e.getBoundingClientRect().height)));
ok(chipH.every((x) => x >= 44), `phone: the type chips are 44 px tall (${chipH})`);
const typesBox = await phone.locator('.vault-types').boundingBox(), firstRow = await phone.locator('.file-row').first().boundingBox();
ok(typesBox.y + typesBox.height <= firstRow.y, 'phone: the chips are above the list');
ok(!(await phone.locator('.files-head').isVisible()) && !(await phone.locator('.file-col-size').first().isVisible()), 'phone: no table heads or columns');
ok(/Photo/.test(await phone.locator('.file-row[data-id="a00000000001"] .file-line').innerText()), 'phone: a row says its kind, sender and size on one line');
const sizes = await phone.$$eval('.file-row:first-child .file-tools > *', (els) => els.filter((e) => e.offsetParent).map((e) => { const r = e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; }));
ok(sizes.length === 2 && sizes.every(([w, hh]) => w >= 44 && hh >= 44), `phone: Pin and Delete are 44 px targets (${JSON.stringify(sizes)})`);
const tabs = await phone.$$eval('.files-tabs button', (els) => els.map((e) => Math.round(e.getBoundingClientRect().height)));
ok(tabs.every((x) => x >= 44), `phone: the tabs are 44 px tall (${tabs})`);
const title = await phone.locator('.file-row[data-id="a00000000001"] .file-title').boundingBox();
ok(title && title.width > 120, `phone: a file's name has room (${title && Math.round(title.width)} px)`);
await phone.screenshot({ path: `${out}/vault-phone.png`, fullPage: true });
await phone.locator('.vault-types button', { hasText: 'Documents' }).click();
ok(await until(async () => await phone.locator('.file-row').count() === 4), 'phone: a type picked shows only those');
ok(await phone.locator('.vault-exts button').count() === 4, 'phone: with its extension chips');
await phone.fill('.files-search', 'warranty');
ok(await until(async () => await phone.locator('.file-why').count() === 2), 'phone: search results say why they were found');
ok(await phone.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'phone: still nothing wider than the screen');
await phone.screenshot({ path: `${out}/vault-phone-search.png`, fullPage: true });
await browser.close();
