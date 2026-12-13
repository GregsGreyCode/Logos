// Models › Model PC › Download a model › Search (11 Dec, gateway/model_browse.py): search huggingface.co, open a
// project, see each file as a card (its compression level, size, and how it fits this PC) and ask the PC for one.
// Since the sheet opens on what Logos suggests (checks/model_cards.mjs), the search is its last way in; it still works
// as before, and still for a PC whose watcher has not said what it has (the comparison with the models it runs).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = (set = {}) => fetch(`${BASE}/__model_pc`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reset: true, set }) });
const asked = async () => (await fetch(`${BASE}/__model_pc`)).json();

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const fit = (card) => card.locator('.pc-fact-fit dd').innerText();
  for (const known of [true, false]) {
    const tag = `${n}${known ? '' : ', hardware not known'}`;
    await reset(known ? {} : { hardware: null });
    await page.goto('about:blank'); await page.goto(`${BASE}/#/models/manage`);
    await page.getByRole('button', { name: 'Download a model' }).first().click();
    const sheet = page.locator('.pc-sheet.pc-pick'); await sheet.waitFor();
    await sheet.locator('.pc-ways [role=tab]', { hasText: 'Search' }).click();
    const find = sheet.locator('.pc-find'); await find.waitFor();
    ok(await find.locator('input[type=search]').getAttribute('placeholder') === 'Search huggingface.co', `${tag}: the download sheet can search for another`);
    await find.locator('input[type=search]').fill('nothing'); await find.locator('.pc-find-go').click(); await page.waitForTimeout(300);
    ok(/Nothing found\./.test(await find.innerText()), `${tag}: nothing found says so`);
    await find.locator('input[type=search]').fill('tiny'); await find.locator('input[type=search]').press('Enter'); await page.waitForTimeout(300);
    let t = await find.innerText();
    ok(/Tiny-4B-GGUF/.test(t) && /example · 1\.2M downloads · sees photos/.test(t) && /other · 4k downloads/.test(t), `${tag}: projects with who made them and how often they are downloaded`);
    await find.locator('.pc-find-open').first().click(); await page.waitForTimeout(300);
    const out = sheet.locator('.pc-pick-out');
    ok(/example\/Tiny-4B-GGUF/.test(await out.innerText()), `${tag}: the project`);
    const q4 = out.locator('.pc-card', { hasText: 'Tiny-4B-Q4_K_M.gguf' }).first();
    t = (await q4.innerText()).replace(/\s+/g, ' ');
    ok(/^Q4_K_M Tiny-4B-Q4_K_M\.gguf/.test(t) && /Size 3\.5 GB/.test(t) && /Sees photos Yes/.test(t), `${tag}: a file with its level, and its size with the picture part (${t.slice(0, 60)})`);
    ok(await fit(q4) === (known ? 'Fits the graphics card' : 'No larger than a model this PC runs now'), `${tag}: and how it fits (${await fit(q4)})`);
    if (await out.locator('details.pc-find-rest').count()) await out.locator('details.pc-find-rest > summary').click();
    const big = out.locator('.pc-card', { hasText: 'Tiny-4B-BF16.gguf' });
    ok(known ? await fit(big) === 'Too large' : /^4\.3x the largest model this PC runs now: it may not fit$/.test(await fit(big)), `${tag}: a file far larger than this PC holds is flagged (${await fit(big)})`);
    ok(/In several files: cannot be fetched yet/.test(await out.innerText()) && await out.locator('.pc-get').count() === 5, `${tag}: a model in several files has no Download`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${tag}: no sideways scroll`);
    await sheet.screenshot({ path: `${OUT}/model-find-${n}${known ? '' : '-unknown'}.png` }).catch(() => page.screenshot({ path: `${OUT}/model-find-${n}.png` }));
    await q4.locator('.pc-get').click(); await page.waitForTimeout(400);
    const last = (await asked()).at(-1);
    ok(JSON.stringify(last) === JSON.stringify(['find', 'example/Tiny-4B-GGUF', 'Tiny-4B-Q4_K_M.gguf']), `${tag}: Download asks for that project's file (${JSON.stringify(last)})`);
    await out.locator('.pc-find-back').click(); await page.waitForTimeout(300);
    ok(/Tiny-4B-GGUF/.test(await find.innerText()) && await find.locator('input[type=search]').inputValue() === 'tiny', `${tag}: Back returns to the results`);
    await sheet.getByRole('button', { name: 'Done' }).click(); await sheet.waitFor({ state: 'detached' });
  }
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await reset();
await browser.close();
