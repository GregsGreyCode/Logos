// F47 phase 3, Files (30 Nov): an agent's vault from its view pill. Pictures or kinds, who sent each and when, Pin, Delete with
// Undo, the Deleted list with Restore, "Expires in N days" near the end of the 90 days, search. Desktop and phone.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2], base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
// Waits for a condition rather than a fixed time (a busy machine is slower).
const until = async (fn, ms = 4000) => { const end = Date.now() + ms; while (Date.now() < end) { try { if (await fn()) return true; } catch (e) { /* not yet */ } await new Promise((r) => setTimeout(r, 100)); } return false; };
const reset = (page) => page.evaluate(() => fetch('/api/v2/agents/household/files?reset=1'));

const desk = await browser.newPage({ viewport: { width: 1440, height: 900 }, locale: 'en-US' });
await desk.goto(`${base}/#/agents/household`); await desk.waitForTimeout(1500);
await reset(desk);
await desk.locator('.agent-menu > summary').first().click();
const items = (await desk.locator('.agent-menu-list a').allInnerTexts()).map((t) => t.replace(/[↗\s]+$/, ''));
ok(items.join('|') === 'Chat|Brain|Files|Routines|Activity|Settings', `desktop: the pill offers Files beside Brain (${items.join(', ')})`);
await desk.locator('.agent-menu-list a', { hasText: 'Files' }).click(); await desk.waitForTimeout(1500);
ok(desk.url().endsWith('#/agents/household/files'), `desktop: it opens #/agents/household/files (${desk.url().split('#')[1]})`);
ok((await desk.locator('.agent-menu > summary').first().innerText()).startsWith('Files'), 'desktop: the pill names Files');
const rows = desk.locator('.file-row');
ok(await rows.count() === 4, `desktop: four kept files, the deleted one apart (${await rows.count()})`);
ok((await desk.locator('.files-tabs').innerText()).replace(/\s+/g, ' ') === 'Kept (4) Pinned (1) Deleted (1)', `desktop: Kept, Pinned, Deleted with counts (${(await desk.locator('.files-tabs').innerText()).replace(/\s+/g, ' ')})`);
const photo = desk.locator('.file-row[data-id="a00000000001"]');
ok(await photo.locator('.file-pic img').count() === 1, 'desktop: a photo shows its picture');
ok(await desk.locator('.file-row[data-id="a00000000002"] .file-pic svg').count() === 1, 'desktop: a document shows its kind');
const line = await photo.locator('.file-line').innerText();
ok(/From Béré/.test(line) && /2\.3 MB/.test(line) && /Photo/.test(line), `desktop: who sent it, when, its size ("${line}")`);
ok((await desk.locator('.file-row[data-id="a00000000003"] .file-flag.soon').innerText()) === 'Expires in 6 days', 'desktop: a file near its 90 days says when it expires');
ok(await desk.locator('.file-row[data-id="a00000000002"] .file-flag').count() === 0, 'desktop: a newer file says nothing about expiring');
ok((await desk.locator('.file-row[data-id="a00000000004"] .file-flag.pinned').innerText()) === 'Pinned', 'desktop: a pinned file says so');
ok(await photo.locator('a.file-open').getAttribute('href') === '/api/v2/agents/household/files/a00000000001/content', 'desktop: a row opens the original');
ok(await photo.locator('a.file-dl').getAttribute('href') === '/api/v2/agents/household/files/a00000000001/content?download=1', 'desktop: and downloads it');
await desk.screenshot({ path: `${out}/desk/files.png`, fullPage: true });

// Pin
const pinBtn = desk.locator('.file-row[data-id="a00000000002"] .file-pin');
await pinBtn.click();
ok(await until(async () => await desk.locator('.file-row[data-id="a00000000002"] .file-pin').getAttribute('aria-pressed') === 'true'), 'desktop: Pin pins it');
ok(/Pinned \(2\)/.test(await desk.locator('.files-tabs').innerText()), 'desktop: and it counts as pinned');
ok(/kept until you unpin it/.test(await desk.locator('.files-note').innerText()), 'desktop: says what pinning means');
// Delete, then Undo
await desk.locator('.file-row[data-id="a00000000002"] .file-del').click();
ok(await until(async () => await desk.locator('.file-row[data-id="a00000000002"]').count() === 0), 'desktop: Delete takes it out of Kept');
ok(/moved to Deleted/.test(await desk.locator('.files-note').innerText()), 'desktop: and says where it went');
await desk.locator('.files-note button', { hasText: 'Undo' }).click();
ok(await until(async () => await desk.locator('.file-row[data-id="a00000000002"]').count() === 1), 'desktop: Undo brings it back');
// The graveyard
await desk.locator('.files-tabs button', { hasText: 'Deleted' }).click(); await desk.waitForTimeout(300);
const dead = desk.locator('.file-row[data-id="a00000000005"]');
ok(await desk.locator('.file-row').count() === 1 && /Over 90 days old · removed for good in 21 days/.test(await dead.innerText()), `desktop: Deleted shows the graveyard and when it goes ("${(await dead.innerText()).replace(/\n/g, ' | ')}")`);
await desk.screenshot({ path: `${out}/desk/files-deleted.png`, fullPage: true });
await dead.locator('button', { hasText: 'Restore' }).click();
ok(await until(async () => await desk.locator('.file-row').count() === 0) && /Nothing deleted/.test(await desk.locator('.files-list-box').innerText()), 'desktop: Restore takes it out of Deleted');
await desk.locator('.files-tabs button', { hasText: 'Kept' }).click(); await desk.waitForTimeout(300);
ok(await desk.locator('.file-row[data-id="a00000000005"]').count() === 1, 'desktop: and it is kept again');
// Search
await desk.fill('.files-search', 'whose turn for the bins');
ok(await until(async () => await desk.locator('.file-row').count() === 1) && /bins out on Tuesday/.test(await desk.locator('.file-snippet').innerText()), 'desktop: search finds by meaning, with where it matched');
ok(/Searched by words and meaning/.test(await desk.locator('.files-how').innerText()), 'desktop: says how it searched');
await desk.fill('.files-search', 'zzzz');
ok(await until(async () => /No files match/.test(await desk.locator('.files-list-box').innerText())), 'desktop: nothing found says so');
await desk.fill('.files-search', '');
ok(await until(async () => await desk.locator('.file-row').count() === 5), 'desktop: clearing the search shows them all again');

// Phone
const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'en-US' });
await phone.goto(`${base}/#/agents/household`); await phone.waitForTimeout(800);
await reset(phone);
await phone.goto(`${base}/#/agents/household/files`); await phone.waitForTimeout(1800);
ok(await phone.locator('.agent-bar.one-bar').first().isVisible(), 'phone: the agent\'s own bar heads it');
ok(await phone.locator('.file-row').count() === 4, 'phone: the files are listed');
const wide = await phone.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
ok(wide, 'phone: nothing wider than the screen');
const sizes = await phone.$$eval('.file-row:first-child .file-tools > *', (els) => els.filter((e) => e.offsetParent).map((e) => { const r = e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; }));
ok(sizes.length === 2 && sizes.every(([w, hh]) => w >= 44 && hh >= 44), `phone: Pin and Delete are 44 px targets (${JSON.stringify(sizes)})`);
const tabs = await phone.$$eval('.files-tabs button', (els) => els.map((e) => Math.round(e.getBoundingClientRect().height)));
ok(tabs.every((x) => x >= 44), `phone: the tabs are 44 px tall (${tabs})`);
const title = await phone.locator('.file-row[data-id="a00000000001"] .file-title').boundingBox();
ok(title && title.width > 120, `phone: a file's name has room (${title && Math.round(title.width)} px)`);
await phone.screenshot({ path: `${out}/files-phone.png`, fullPage: true });
await browser.close();
