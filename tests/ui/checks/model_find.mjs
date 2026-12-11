// Models › Model PC › Download a model › Find another (11 Dec, gateway/model_browse.py): search huggingface.co, open a
// project, see each file's compression level and size against what the PC runs now, and ask the PC for one.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const sent = [];
  await page.route('**/api/v2/models/pc/find**', async (route) => {
    const req = route.request(), url = new URL(req.url());
    if (req.method() === 'POST') { sent.push(req.postDataJSON()); return route.fulfill({ json: { asked: 'hf/tiny-4b-q4_k_m' } }); }
    if (url.searchParams.get('repo')) return route.fulfill({ json: { repo: 'example/Tiny-4B-GGUF', here: [20 * 2 ** 30],
      models: [{ file: 'Tiny-4B-Q4_K_M.gguf', size: 2.5 * 2 ** 30, quant: 'Q4_K_M', in_parts: false },
        { file: 'Tiny-4B-BF16.gguf', size: 60 * 2 ** 30, quant: 'BF16', in_parts: false },
        { file: 'Tiny-4B-Q8_0-00001-of-00002.gguf', size: 4 * 2 ** 30, quant: 'Q8_0', in_parts: true }],
      pictures: [{ file: 'mmproj-Tiny-4B-BF16.gguf', size: 2 ** 30 }] } });
    if (url.searchParams.get('q') === 'nothing') return route.fulfill({ json: { results: [] } });
    return route.fulfill({ json: { results: [{ repo: 'example/Tiny-4B-GGUF', downloads: 1234567, likes: 10, sees_photos: true },
      { repo: 'other/Small-1B-GGUF', downloads: 4200, likes: 1, sees_photos: false }] } });
  });
  await page.goto(`${BASE}/#/models`);
  await page.getByRole('button', { name: 'Download a model' }).first().click();
  const find = page.locator('.pc-find'); await find.waitFor();
  ok(/Find another/.test(await find.innerText()), `${n}: the download sheet can search for another`);
  await find.locator('input[type=search]').fill('nothing'); await find.locator('.pc-find-go').click(); await page.waitForTimeout(300);
  ok(/Nothing found\./.test(await find.innerText()), `${n}: nothing found says so`);
  await find.locator('input[type=search]').fill('tiny'); await find.locator('input[type=search]').press('Enter'); await page.waitForTimeout(300);
  let t = await find.innerText();
  ok(/Tiny-4B-GGUF/.test(t) && /example · 1\.2M downloads · sees photos/.test(t) && /other · 4k downloads/.test(t), `${n}: projects with who made them and how often they are downloaded`);
  await find.locator('.pc-find-open').first().click(); await page.waitForTimeout(300);
  t = await find.innerText();
  ok(/example\/Tiny-4B-GGUF/.test(t) && /Sees photos: its picture part is fetched with it\./.test(t), `${n}: the project, and that it sees photos`);
  ok(/Q4_K_M\s+2\.5 GB · Tiny-4B-Q4_K_M\.gguf · No larger than a model this PC runs now/.test(t), `${n}: a file with its level, size and that it fits`);
  ok(/BF16\s+60\.0 GB · Tiny-4B-BF16\.gguf · 3\.0x the largest model this PC runs now: it may not fit, or run slowly/.test(t), `${n}: a file far larger than what runs here is flagged`);
  ok(/In several files: cannot be fetched yet/.test(t) && await find.locator('.pc-find-get').count() === 2, `${n}: a model in several files has no Download`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.locator('.pc-sheet').screenshot({ path: `${OUT}/model-find-${n}.png` }).catch(() => page.screenshot({ path: `${OUT}/model-find-${n}.png` }));
  await find.locator('.pc-find-get').first().click(); await page.waitForTimeout(400);
  ok(sent.length === 1 && sent[0].repo === 'example/Tiny-4B-GGUF' && sent[0].file === 'Tiny-4B-Q4_K_M.gguf', `${n}: Download asks for that project's file (${JSON.stringify(sent)})`);
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
