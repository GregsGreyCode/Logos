// Brain phase 2 (5 Dec): editing a page on a phone and a desktop. The phone's editor takes the whole screen (Close, the
// title with "Saved", Write | Preview) with its toolbar on top of the keyboard; typing saves by itself a moment after the
// last key (one save, not one per key); a change the agent made meanwhile on other lines is merged in; one on the same
// lines brings up a sheet (Keep both / Keep mine / Keep theirs); offline the words stay on the device and come back after a
// reload; a key page cannot be emptied; Enter continues a list; to-dos tick on the page; New page goes in the folder
// you are in; the history says who changed the page.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const QUOTES = 'projects/House/Kitchen refit/Quotes.md';
const PAGE = `#/brain/gary/${QUOTES.split('/').map(encodeURIComponent).join('/')}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const post = (page, path, body) => page.evaluate(async ([p, b]) => (await fetch(`/api/v2/agents/gary/brain/${p}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) })).json(), [path, body]);
const saves = async (page) => (await post(page, '__saves', {})).puts.filter((x) => x.path === QUOTES);
const pageText = (page, path = QUOTES) => page.evaluate(async (p) => (await (await fetch(`/api/v2/agents/gary/brain/page?path=${encodeURIComponent(p)}`)).json()).text, path);
const reset = (page) => page.evaluate(() => fetch('/__brain_reset'));

// ── a phone ────────────────────────────────────────────────────────────────────────────────────────────────────
const W = 412, H = 915;
const ctx = await browser.newContext({ viewport: { width: W, height: H }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
// A keyboard: the browser shrinks the visual viewport; this one can be made to (window.__kb(px)).
await ctx.addInitScript(() => {
  const real = window.visualViewport;
  const fake = new EventTarget();
  let kb = 0;
  Object.defineProperty(fake, 'height', { get: () => window.innerHeight - kb });
  Object.defineProperty(fake, 'width', { get: () => window.innerWidth });
  Object.defineProperty(fake, 'offsetTop', { get: () => 0 });
  Object.defineProperty(fake, 'offsetLeft', { get: () => 0 });
  Object.defineProperty(fake, 'scale', { get: () => 1 });
  Object.defineProperty(window, 'visualViewport', { get: () => fake });
  window.__kb = (px) => { kb = px; fake.dispatchEvent(new Event('resize')); };
  void real;
});
const page = await ctx.newPage();
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/`); await reset(page);
await page.goto(`${BASE}/${PAGE}`); await page.waitForTimeout(2200);
const edit = page.locator('.doc-tools .bt-edit');
ok(await edit.isVisible(), 'phone: Edit on the page');
const eb = await edit.boundingBox();
ok(eb && eb.width >= 44 && eb.height >= 44, `phone: Edit is a big enough target (${eb && Math.round(eb.width)}×${eb && Math.round(eb.height)})`);
await edit.tap(); await page.waitForTimeout(800);
const be = page.locator('.be-phone');
const box = await be.boundingBox();
ok(box && box.x === 0 && box.y <= 1 && Math.abs(box.width - W) <= 1 && Math.abs(box.height - H) <= 2, `phone editor: the whole screen (${box && [box.x, box.y, box.width, box.height].map(Math.round)})`);
ok(await page.locator('.tabbar').evaluate((t) => { const r = t.getBoundingClientRect(); const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return !t.contains(top); }), 'phone editor: covers the tab bar');
ok(await page.locator('.be-head .be-close').isVisible() && (await page.locator('.be-title strong').innerText()) === 'Quotes', 'phone editor: Close and the title on top');
ok((await page.locator('.be-state').innerText()).includes('Saved'), 'phone editor: says "Saved" when nothing is waiting');
ok(await page.locator('.be-tab', { hasText: 'Write' }).getAttribute('aria-pressed') === 'true', 'phone editor: Write | Preview, on Write');
const ta = page.locator('.be-text');
ok(await ta.evaluate((el) => !/mono/i.test(getComputedStyle(el).fontFamily) && parseFloat(getComputedStyle(el).fontSize) >= 16), 'phone editor: the body font, 16px (no zoom on focus)');
const tools = ['Undo', 'Redo', 'Heading', 'Bold', 'Bullet list', 'To-do item', 'Link a page'];
const shown = await Promise.all(tools.map((t) => page.locator(`.be-tools [aria-label="${t}"]`).isVisible()));
ok(shown.every(Boolean), `phone toolbar: ${tools.filter((_, i) => !shown[i]).join(', ') || 'all'} there`);
const tb0 = await page.locator('.be-tools').boundingBox();
ok(tb0 && Math.abs(tb0.y + tb0.height - H) <= 2, `phone toolbar: at the bottom with no keyboard (${tb0 && Math.round(tb0.y + tb0.height)})`);
await page.evaluate(() => window.__kb(340)); await page.waitForTimeout(250);
const tb1 = await page.locator('.be-tools').boundingBox();
ok(tb1 && Math.abs(tb1.y + tb1.height - (H - 340)) <= 2, `phone toolbar: sits on top of the keyboard (${tb1 && Math.round(tb1.y + tb1.height)} vs ${H - 340})`);
const tbw = await page.locator('.be-tools').evaluate((el) => el.scrollWidth <= el.clientWidth + 1);
ok(tbw, 'phone toolbar: fits the width');
// Below the toolbar (where the keyboard is, or would be if it is shorter or closes) the page behind must not show
// through or take a tap: every point there hits the editor, and the editor paints its own ground there.
const below = await page.evaluate(([w, h, top]) => {
  const be = document.querySelector('.be-phone'); const bad = [];
  for (let y = top + 4; y < h; y += 24) for (const x of [4, w / 2, w - 4]) {
    const el = document.elementFromPoint(x, y);
    if (!el || !be.contains(el)) bad.push(`${Math.round(x)},${Math.round(y)}: ${el ? el.className || el.tagName : 'nothing'}`);
  }
  return bad;
}, [W, H, H - 340]);
ok(below.length === 0, `phone editor: nothing of the page behind below the toolbar (${below.slice(0, 3).join('; ') || 'none'})`);
const ground = await page.evaluate(() => getComputedStyle(document.querySelector('.be-phone'), '::before').backgroundColor);
const shot = await page.screenshot({ clip: { x: 0, y: H - 300, width: W, height: 280 } });
const px = await page.evaluate(async (b64) => {
  const img = new Image(); img.src = `data:image/png;base64,${b64}`; await img.decode();
  const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
  const g = c.getContext('2d'); g.drawImage(img, 0, 0);
  const d = g.getImageData(0, 0, c.width, c.height).data; const seen = new Set();
  for (let i = 0; i < d.length; i += 4 * 97) seen.add(`${d[i]},${d[i + 1]},${d[i + 2]}`);
  return [...seen];
}, shot.toString('base64'));
ok(px.length === 1 && ground.replace(/\s/g, '') === `rgb(${px[0]})`, `phone editor: one plain colour below the toolbar, the editor's ground (${px.slice(0, 4).join(' | ')} vs ${ground})`);
await page.screenshot({ path: `${OUT}/brain-edit-phone-keyboard.png` });
await page.evaluate(() => window.__kb(0)); await page.waitForTimeout(250);
await page.screenshot({ path: `${OUT}/brain-edit-phone.png` });

// Typing: one save a moment after the last key, not one per key
const before = (await saves(page)).length;
await ta.click();
await page.keyboard.press('Control+End');
await page.keyboard.type('\n- Ask about a later start', { delay: 30 });
ok((await page.locator('.be-state').innerText()).includes('Not saved yet'), 'typing: "Not saved yet" while typing');
await page.waitForTimeout(3000);
const s1 = await saves(page);
ok(s1.length - before === 1, `autosave: one save after typing stops (${s1.length - before})`);
ok((await page.locator('.be-state').innerText()).includes('Saved'), 'autosave: "Saved" afterwards');
await page.waitForTimeout(2500);
ok((await saves(page)).length === s1.length, 'autosave: nothing more is sent while nothing changes');
ok((await pageText(page)).includes('- Ask about a later start\n'), 'autosave: the page has the new line');
// Enter in a list continues it; Enter on the empty item ends it
await page.keyboard.press('Enter');
await page.keyboard.type('Second');
let v = await ta.inputValue();
ok(v.endsWith('- Ask about a later start\n- Second'), `Enter continues the list (${JSON.stringify(v.slice(-30))})`);
await page.keyboard.press('Enter'); await page.keyboard.press('Enter');
v = await ta.inputValue();
ok(v.endsWith('- Second\n'), `Enter on an empty item ends the list (${JSON.stringify(v.slice(-12))})`);
// Bold through the toolbar, then Undo takes it back (the browser's own undo)
await page.keyboard.type('word');
await page.keyboard.down('Shift'); for (let i = 0; i < 4; i++) await page.keyboard.press('ArrowLeft'); await page.keyboard.up('Shift');
await page.locator('.be-tools [aria-label="Bold"]').tap();
ok((await ta.inputValue()).endsWith('**word**'), 'toolbar: Bold wraps the selection');
await page.locator('.be-tools [aria-label="Undo"]').tap();
ok((await ta.inputValue()).endsWith('\nword'), `toolbar: Undo takes it back (${JSON.stringify((await ta.inputValue()).slice(-8))})`);
await page.waitForTimeout(2600);

// The agent adds a line meanwhile, elsewhere on the page: merged in, and the editor shows it
await post(page, '__agent_edit', { path: QUOTES, text: (await pageText(page)).replace('# Quotes\n', '# Quotes\n\nUpdated by the agent.\n') });
await ta.click(); await page.keyboard.press('Control+End'); await page.keyboard.type(' more');
await page.waitForTimeout(3000);
v = await ta.inputValue();
ok(v.includes('Updated by the agent.') && /word more\n?$/.test(v), 'merge: the agent\'s line comes into the editor, the typing stays');
ok((await page.locator('.be-note').innerText()).includes('Merged'), 'merge: a note says so');
ok((await pageText(page)).includes('Updated by the agent.') && (await pageText(page)).includes('word more'), 'merge: the page has both');

// The agent changes the same line: a sheet with both, Keep both keeps both
const now = await pageText(page);
await post(page, '__agent_edit', { path: QUOTES, text: now.replace('word more', 'the agent\'s words') });
const v2 = await ta.inputValue();
await ta.fill(v2.replace('word more', 'my words'));
await page.waitForTimeout(3000);
const sheet = page.locator('.be-clash');
ok(await sheet.isVisible(), 'clash: the sheet comes up');
ok((await page.locator('.be-state').innerText()).includes('Not saved yet') && await page.locator('.be-title').evaluate((t) => t.scrollWidth <= t.clientWidth + 1), `clash: the editor says it is not saved meanwhile (${await page.locator('.be-state').innerText()})`);
ok(/^Decisions, (the )?\d+(st|nd|rd|th) line$/.test(await sheet.locator('.be-clash-where').innerText()), `clash: where, in words (${await sheet.locator('.be-clash-where').innerText()})`);
ok(await sheet.locator('.be-clash-mine pre').innerText() === 'my words' && await sheet.locator('.be-clash-theirs pre').innerText() === 'the agent\'s words', 'clash: yours and theirs shown');
const kb = await sheet.locator('.be-keep-both').boundingBox(), km = await sheet.locator('.be-keep-mine').boundingBox(), kt = await sheet.locator('.be-keep-theirs').boundingBox();
ok(kb.height >= 44 && km.height >= 44 && kt.x + kt.width <= W && Math.abs((km.width + kt.width) - kb.width) < 20, 'clash: Keep both, then Keep mine and Keep theirs sharing the width, big enough');
await page.screenshot({ path: `${OUT}/brain-edit-phone-clash.png` });
await sheet.locator('.be-keep-both').tap(); await page.waitForTimeout(1500);
const t3 = await pageText(page);
ok(t3.includes('my words\nthe agent\'s words\n') && (await ta.inputValue()).includes('my words\nthe agent\'s words'), 'clash: Keep both saved both lines, yours first');
ok(!(await sheet.isVisible()), 'clash: the sheet is gone');

// Preview
await page.locator('.be-tab', { hasText: 'Preview' }).tap(); await page.waitForTimeout(300);
ok(await page.locator('.be-preview').isVisible() && await page.locator('.be-preview a.wikilink').count() > 0 && await page.locator('.be-tools').isHidden(), 'Preview: the page as it will look, links working, no toolbar');
await page.screenshot({ path: `${OUT}/brain-edit-phone-preview.png` });
await page.locator('.be-tab', { hasText: 'Write' }).tap();
// [[ ]]: pick a page, its link goes in
await ta.click(); await page.keyboard.press('Control+End'); await page.keyboard.type('\nSee ');
await page.locator('.be-tools [aria-label="Link a page"]').tap(); await page.waitForTimeout(400);
await page.locator('.be-pick-q').fill('worktop f'); await page.waitForTimeout(200);
await page.locator('.be-pick-row').first().tap(); await page.waitForTimeout(200);
ok((await ta.inputValue()).endsWith('See [[Worktop firms]]'), `[[ ]]: the picked page goes in (${JSON.stringify((await ta.inputValue()).slice(-24))})`);

// Close: saved, back on the page with the new words; the "editing" note was said and taken back
await page.locator('.be-close').tap(); await page.waitForTimeout(1500);
ok(await be.count() === 0 && await page.locator('.doc-body').isVisible(), 'Close: back on the page');
ok((await page.locator('.doc-body').innerText()).includes('Worktop firms'), 'Close: what was typed is on the page');
const ed = (await post(page, '__saves', {})).editing.filter((x) => x.path === QUOTES);
ok(ed.length >= 2 && ed[0].open === true && ed[ed.length - 1].open === false, 'the agent is told the page is open, then that it is closed');
ok((await page.locator('.doc-meta').innerText()).includes('by Gary'), `the page says who changed it (${await page.locator('.doc-meta').innerText()})`);

// A to-do ticks on the page itself
const todo = page.locator('.doc-body li.todo', { hasText: 'Ask Builder C' }).locator('> .box');
await page.locator('.fold-head', { hasText: 'Summary' }).evaluate((b) => { if (b.getAttribute('aria-expanded') !== 'true') b.click(); });
ok(await todo.getAttribute('role') === 'checkbox' && await todo.getAttribute('aria-checked') === 'false', 'to-do: a real checkbox');
await todo.tap(); await page.waitForTimeout(900);
ok(await todo.getAttribute('aria-checked') === 'true' && (await pageText(page)).includes('- [x] Ask Builder C'), 'to-do: ticked on the page, saved');

// Offline: the words stay on the phone, come back after a reload, and save when the connection is back
await page.locator('.doc-tools .bt-edit').tap(); await page.waitForTimeout(600);
await page.route('**/api/v2/agents/gary/brain/page', (r) => (r.request().method() === 'PUT' ? r.abort() : r.continue()));
await ta.click(); await page.keyboard.press('Control+End'); await page.keyboard.type('\nWritten offline');
await page.waitForTimeout(3000);
ok(/offline/i.test(await page.locator('.be-state').innerText()), `offline: "Not saved yet: offline" (${await page.locator('.be-state').innerText()})`);
await page.reload(); await page.waitForTimeout(2500);
ok(await page.locator('.bt-draft').isVisible(), 'offline: after a reload the page offers the unsaved words back');
await page.unroute('**/api/v2/agents/gary/brain/page');
await page.locator('.bt-draft .btn', { hasText: 'Keep editing' }).tap(); await page.waitForTimeout(3200);
ok((await page.locator('.be-text').inputValue()).endsWith('Written offline'), 'offline: Keep editing brings them back');
ok((await pageText(page)).includes('Written offline'), 'offline: saved once back online');
await page.locator('.be-close').tap(); await page.waitForTimeout(1200);
ok(await page.locator('.bt-draft').count() === 0, 'offline: nothing left waiting once saved');

// A key page can be changed, not emptied
await page.goto(`${BASE}/#/brain/gary/about-me.md`); await page.waitForTimeout(1800);
await page.locator('.doc-tools .bt-edit').tap(); await page.waitForTimeout(600);
ok((await page.locator('.be-about').innerText()).includes('key page'), 'key page: the editor says so');
await page.locator('.be-text').fill('');
await page.waitForTimeout(2800);
ok((await page.locator('.be-state').innerText()).includes('Not saved') && (await page.locator('.be-note').innerText()).includes('cannot be emptied'), 'key page: emptying it is refused');
ok((await pageText(page, 'about-me.md')).includes('A made-up page'), 'key page: still there');
await page.locator('.be-text').fill('# About me\n\nShort answers.\n'); await page.waitForTimeout(2800);
ok((await pageText(page, 'about-me.md')).includes('Short answers.'), 'key page: changing it is fine');
await page.locator('.be-close').tap(); await page.waitForTimeout(900);

// New page, from a folder on the phone: goes in that folder and opens the editor
await page.goto(`${BASE}/#/brain/gary/projects/House/Garden/`); await page.waitForTimeout(1800);
await page.locator('.brain-new').tap(); await page.waitForTimeout(300);
ok(await page.locator('#np-folder').inputValue() === 'projects/House/Garden', 'New page: in the folder you are in');
await page.locator('#np-title').fill('Pond'); await page.locator('.new-page .btn', { hasText: 'Create' }).tap(); await page.waitForTimeout(2000);
ok(await page.locator('.be-phone').isVisible() && (await page.locator('.be-title strong').innerText()) === 'Pond', 'New page: the editor opens on it');
await page.screenshot({ path: `${OUT}/brain-edit-phone-new.png` });
await page.locator('.be-close').tap(); await page.waitForTimeout(800);
ok(page.url().endsWith('Garden/Pond.md'), `New page: its address (${page.url().split('#')[1]})`);

// ── a desktop ─────────────────────────────────────────────────────────────────────────────────────────────────
const desk = await browser.newPage({ viewport: { width: 1440, height: 900 } });
desk.on('pageerror', (e) => errs.push(e.message));
await desk.goto(`${BASE}/`); await reset(desk);
await desk.goto(`${BASE}/${PAGE}`); await desk.waitForTimeout(2200);
await desk.locator('.doc-tools .bt-edit').click(); await desk.waitForTimeout(700);
ok(await desk.locator('.be-desk .edit-split .preview').isVisible() && await desk.locator('.be-desk .be-text').isVisible(), 'desktop: the text and the preview side by side');
ok(await desk.locator('.brain-nav').isVisible(), 'desktop: the tree stays on the left');
const dta = desk.locator('.be-text');
await dta.click(); await desk.keyboard.press('Control+End'); await desk.keyboard.type('\n- From the desktop');
await desk.waitForTimeout(3000);
ok((await desk.locator('.be-state').innerText()).includes('Saved') && (await pageText(desk)).includes('- From the desktop'), 'desktop: saves as you type too');
await post(desk, '__agent_edit', { path: QUOTES, text: (await pageText(desk)).replace('- From the desktop', '- From the agent') });
await dta.fill((await dta.inputValue()).replace('- From the desktop', '- From me'));
await desk.waitForTimeout(3000);
ok(await desk.locator('.be-clash').isVisible(), 'desktop: the same clash sheet');
await desk.screenshot({ path: `${OUT}/brain-edit-desk-clash.png` });
await desk.locator('.be-keep-mine').click(); await desk.waitForTimeout(1500);
const td = await pageText(desk);
ok(td.includes('- From me') && !td.includes('- From the agent'), 'desktop: Keep mine keeps yours');
await desk.screenshot({ path: `${OUT}/brain-edit-desk.png` });
await desk.locator('.be-tools .tool', { hasText: 'History' }).click(); await desk.waitForTimeout(700);
const rows = await desk.locator('.be-hist-row').allInnerTexts();
ok(rows.length >= 2 && rows[0].includes('Gary') && rows[rows.length - 1].includes("Gary's agent"), `history: who changed it (${rows.map((r) => r.split('\n')[0]).join(', ')})`);
await desk.screenshot({ path: `${OUT}/brain-edit-desk-history.png` });
await desk.locator('.be-hist-row').last().click(); await desk.waitForTimeout(600);
await desk.locator('.be-restore').click(); await desk.waitForTimeout(3000);
ok(!(await pageText(desk)).includes('- From me'), 'history: bringing an earlier version back saves it');
await desk.keyboard.press('Escape');
await desk.locator('.be-done').click(); await desk.waitForTimeout(900);
ok(await desk.locator('.doc-tools .bt-edit').isVisible(), 'desktop: Done goes back to the page');

ok(errs.length === 0, `no page errors ${errs.slice(0, 2).join('; ')}`);
await browser.close();
