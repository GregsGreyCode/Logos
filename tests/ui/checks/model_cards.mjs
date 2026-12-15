// Models › Model PC, choosing a model (11 Dec, gateway/ui/model-pc.js, gateway/model_fit.py). The owner: "A search is
// not good enough", "the text under the model name is so rough to read. It would be better as top trumps cards", "how
// would others with different setups choose correct models". So: the PC says what it has, in one line; a model on the
// PC and one on offer are the same card, the same facts in the same order with "—" where one is not known; the
// download sheet opens on what Logos suggests for this PC, what fits best first and what is too large last and marked;
// then ways to look without a name, and the search last.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = (set = {}) => fetch(`${BASE}/__model_pc`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reset: true, set }) });
const asked = async () => (await fetch(`${BASE}/__model_pc`)).json();
const SEC = 'section[aria-label="Model PC"]';
const ORDER = ['Fit', 'Size', 'Window', 'Sees photos', 'Speed here', 'Tests here', 'Downloads'];
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const open = async () => { await page.goto('about:blank'); await page.goto(`${BASE}/#/models/manage`); await page.waitForSelector(SEC); await page.waitForTimeout(400); };
  // A card as { name, labels: [...], facts: { label: value } }, whitespace folded.
  const read = (card) => card.evaluate((el) => {
    const t = (x) => (x ? x.textContent.replace(/\s+/g, ' ').trim() : '');
    const cells = [...el.querySelectorAll('.pc-fact')];
    return { name: t(el.querySelector('.pc-card-name')), labels: cells.map((c) => t(c.querySelector('dt'))),
      facts: Object.fromEntries(cells.map((c) => [t(c.querySelector('dt')), t(c.querySelector('dd'))])), off: el.classList.contains('pc-card-off') };
  });
  const readAll = async (loc) => { const out = []; for (const c of await loc.all()) out.push(await read(c)); return out; };
  const noSideways = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
  const perRow = (loc) => loc.evaluateAll((els) => { const tops = els.map((e) => Math.round(e.getBoundingClientRect().top)); return tops.filter((t) => t === tops[0]).length; });

  // ── The PC says what it has, and its models are cards ─────────────────────────────────────────────
  await reset(); await open();
  const chips = async () => (await page.locator(`${SEC} .pc-hw .m-tag`).allInnerTexts()).join(' · ').trim();   // (13 Dec: one chip each)
  const hw = await chips();
  ok(hw === 'Example Graphics 16 · 16 GB graphics memory · 64 GB memory · 412 GB free · 24 threads', `${n}: one line says what the PC has (${hw})`);
  const mine = page.locator(`${SEC} .pc-cards[aria-label="Models on the PC"] > .pc-card`);
  let cards = await readAll(mine);
  ok(cards.length === 2 && cards.every((c) => same(c.labels, ORDER)), `${n}: each model on the PC is a card with the same facts in the same order (${cards[0] && cards[0].labels.join(', ')})`);
  const a = cards[0].facts;
  // 11 Dec: its settings keep experts in memory (a mixture of experts), so over the card is how it runs well: said so, in the good tone.
  ok(a.Fit === 'Fits the card, with experts in memory' && await mine.first().locator('.pc-fit.pc-fit-good').count() === 1 && await mine.first().locator('.pc-fit-mid').count() === 0
    && await mine.first().getAttribute('data-fit') === 'split', `${n}: a mixture of experts over the card fits with its experts in memory, marked as good (${a.Fit})`);
  ok(cards[0].name === 'Model A' && a.Size === '23.3 GB' && a.Window === '135k tokens' && a['Sees photos'] === 'Yes',
    `${n}: size, fit, window and photos as figures (${JSON.stringify(a)})`);
  ok(a['Speed here'] === '65 tokens/s' && a['Tests here'] === '91%', `${n}: what this household measured of it: speed and test score`);
  ok(a.Downloads === '—', `${n}: a fact that does not apply keeps its place, as a dash`);
  ok(cards[1].facts['Speed here'] === '98 tokens/s' && /Thinking low/.test(await mine.nth(1).locator('.pc-card-sub').textContent()), `${n}: a second model from the same file says what sets it apart, under its name`);
  // 13 Dec: a table on a desktop, a card each on a phone: both hold the same facts (the cards are hidden, not gone)
  const face = mob ? await mine.first().innerText() : await page.locator(`${SEC} .pc-row`).first().innerText();
  ok(!/KV cache|Layers on the GPU|Model-A-Q4_K_M\.gguf|C:\\models/.test(face), `${n}: the llama settings and the file name are off the card's face`);
  if (mob) await mine.first().locator('details.pc-card-more > summary').click(); else await page.locator(`${SEC} .pc-row .pc-chev`).first().click();
  const more = (await (mob ? mine.first().locator('.pc-detail') : page.locator(`${SEC} .pc-row-detail .pc-detail`).first()).innerText()).replace(/\s+/g, ' ');
  ok(/Model file Model-A-Q4_K_M\.gguf/.test(more) && /KV cache Q8_0/.test(more) && /Experts kept on the CPU \(layers\) 25/.test(more) && /Thinking the model's own/.test(more) && !/C:\\models/.test(more),
    `${n}: Details opens them, the file by its name only`);
  ok(await noSideways(), `${n}: no sideways scroll with the cards`);
  if (mob) ok(await perRow(mine) === 1, `${n}: one card a row on a phone`);
  // 15 Dec (density): a model on the PC keeps its facts in a line or two, not a grid
  const lines = !mob ? 0 : await mine.first().locator('.pc-fact:not(.pc-fact-fit)').evaluateAll((els) => new Set(els.map((e) => Math.round(e.getBoundingClientRect().top))).size);
  ok(!mob || (lines >= 1 && lines <= 3), `${n}: the facts run on in ${lines} lines`);
  await page.locator(SEC).screenshot({ path: `${OUT}/model-cards-pc-${n}.png` });

  // What is not known keeps its place: the PC listed no files, and nobody tested the model.
  await reset({ files: [], models: [{ id: 'example/model-new', model: 'C:\\models\\example\\Model-New-Q4_K_M.gguf', mmproj: '', window: 65536, parallel: 1, gpu_layers: 99, n_cpu_moe: null, kv_cache: 'q8_0', thinking: 'default' }] });
  await open();
  cards = await readAll(mine);
  const f = cards[0].facts;
  ok(same(cards[0].labels, ORDER) && f.Size === '—' && f.Fit === 'Not known yet' && f['Sees photos'] === 'No' && f['Speed here'] === 'Not measured' && f['Tests here'] === 'Not tested' && f.Window === '66k tokens',
    `${n}: a model with nothing known has the same cells: a dash, "Not known yet", "Not measured", "Not tested" (${JSON.stringify(f)})`);
  // A PC whose watcher has not said what it has: no line, nothing made up.
  await reset({ hardware: null }); await open();
  ok(await page.locator(`${SEC} .pc-hw`).count() === 0 && (await readAll(mine))[0].facts.Fit === 'Not known yet', `${n}: until the PC has said what it has there is no line, and Fit says "Not known yet"`);
  await reset({ hardware: { gpus: [], memory: 16 * 2 ** 30, disk_free: 80 * 2 ** 30, threads: 8 } }); await open();
  ok(/^No graphics card · 16 GB memory · 80 GB free · 8 threads$/.test((await chips())), `${n}: a PC without a graphics card says so`);
  await reset({ hardware: { gpus: [{ name: 'Example Arc', memory: null, free: null }], memory: 32 * 2 ** 30, disk_free: null, threads: 12 } }); await open();
  ok(/^Example Arc · graphics memory not known · 32 GB memory · 12 threads$/.test((await chips())), `${n}: a card whose memory could not be read says "not known"`);

  // ── Download a model: suggested for this PC first ─────────────────────────────────────────────────
  await reset(); await open();
  await page.getByRole('button', { name: 'Download a model' }).click();
  const sheet = page.locator('.pc-sheet.pc-pick'); await sheet.waitFor();
  const ways = await sheet.locator('.pc-ways [role=tab]').allInnerTexts();
  ok(same(ways, ['Suggested', 'Everyday', 'Sees photos', 'Small and fast', 'Largest that fits', 'Popular now', 'Search']), `${n}: the ways to choose, search last (${ways.join(' · ')})`);
  ok(await sheet.locator('.pc-ways [aria-selected=true]').innerText() === 'Suggested' && await sheet.locator('input[type=search]').count() === 0, `${n}: the sheet opens on what is suggested, not on a search box`);
  ok(/Example Graphics 16 · 16 GB graphics memory/.test(await sheet.locator('.pc-hw').innerText()), `${n}: the sheet says which PC the suggestions are for`);
  const offer = sheet.locator('.pc-pick-out .pc-cards > .pc-card');
  await page.waitForTimeout(400);                                   // the downloads counts arrive
  cards = await readAll(offer);
  ok(same(cards.map((c) => c.name), ['Model C', 'Model M', 'Model S', 'Model XL']), `${n}: what fits the graphics card, whole or with its experts in memory, first (the largest first), then too large (${cards.map((c) => c.name).join(', ')})`);
  ok(same(cards.map((c) => c.facts.Fit), ['Fits the card, with experts in memory', 'Fits the graphics card', 'Fits the graphics card', 'Too large']), `${n}: each says how it fits this PC`);
  ok(await offer.nth(0).locator('.pc-fit-good').count() === 1 && await offer.nth(1).locator('.pc-fit-good').count() === 1 && !cards[0].off, `${n}: a mixture of experts with its experts in memory is marked as good, like one whole on the card`);
  ok(cards[3].off && !cards[0].off && await offer.nth(3).locator('.pc-fit-bad').count() === 1, `${n}: the one that is too large is marked and set back`);
  ok(cards.every((c) => same(c.labels, ORDER)), `${n}: the cards on offer have the same facts in the same order as the ones on the PC`);
  ok(cards[1].facts.Size === '9.0 GB' && cards[1].facts.Window === '66k tokens' && cards[1].facts['Sees photos'] === 'Yes' && cards[3].facts['Sees photos'] === 'No', `${n}: size, window and photos of one on offer`);
  ok(cards[1].facts.Downloads === '2.1M' && cards[0].facts.Downloads === '52k' && cards[2].facts.Downloads === '—', `${n}: how often each is downloaded, a dash where huggingface.co did not say (${cards.map((c) => c.facts.Downloads).join(', ')})`);
  ok(cards[0].facts['Speed here'] === 'Not measured' && cards[0].facts['Tests here'] === 'Not tested', `${n}: one this household never ran says so`);
  ok(await noSideways() && await sheet.evaluate((el) => el.scrollWidth <= el.clientWidth + 1), `${n}: no sideways scroll in the sheet`);
  ok(mob ? await perRow(offer) === 1 : await perRow(offer) >= 2, `${n}: ${mob ? 'one card a row' : 'a grid of cards'} in the sheet (${await perRow(offer)} in the first row)`);
  await sheet.screenshot({ path: `${OUT}/model-cards-sheet-${n}.png` });

  // By what it is for; the largest that fits; popular now.
  const way = async (name) => { await sheet.locator('.pc-ways [role=tab]', { hasText: name }).click(); await page.waitForTimeout(350); };
  const names = async () => (await readAll(offer)).map((c) => c.name);
  await way('Everyday');
  ok(same(await names(), ['Model C', 'Model M', 'Model XL']) && /More on huggingface\.co/.test(await sheet.innerText()) && /Tiny-4B-GGUF/.test(await sheet.locator('.pc-pick-more').innerText()),
    `${n}: Everyday: Logos's own for that, in the same order, then huggingface.co's most downloaded`);
  await way('Sees photos');
  ok(same(await names(), ['Model C', 'Model M', 'Model S']) && !/Small-1B/.test(await sheet.locator('.pc-pick-more').innerText()), `${n}: Sees photos: only those that do`);
  await way('Small and fast');
  ok(same(await names(), ['Model M', 'Model S']) && /Small-1B-GGUF/.test(await sheet.locator('.pc-pick-more').innerText()), `${n}: Small and fast`);
  await sheet.screenshot({ path: `${OUT}/model-cards-small-${n}.png` });
  await way('Largest that fits');
  ok(same(await names(), ['Model C', 'Model M', 'Model S']) && await sheet.locator('.pc-pick-more').count() === 0, `${n}: Largest that fits: what fits the card whole or with its experts in memory, the largest first (${(await names()).join(', ')})`);
  await way('Popular now');
  ok(await offer.count() === 0 && /Rising-12B-GGUF\s*example · 88k downloads/.test(await sheet.locator('.pc-pick-more').innerText()), `${n}: Popular now: huggingface.co's own list`);

  // One of its projects: the two or three files for this PC first, the rest folded.
  await sheet.locator('.pc-find-open', { hasText: 'Tiny-4B-GGUF' }).click(); await page.waitForTimeout(350);
  const rec = sheet.locator('.pc-cards[aria-label="Recommended for this PC"] > .pc-card');
  cards = await readAll(rec);
  ok(/Recommended for this PC/.test(await sheet.innerText()) && same(cards.map((c) => c.name), ['Q8_0', 'Q6_K', 'Q4_K_M']), `${n}: a project with many files shows the sensible ones for this PC first (${cards.map((c) => c.name).join(', ')})`);
  ok(cards.every((c) => same(c.labels, ORDER) && c.facts.Fit === 'Fits the graphics card' && c.facts.Downloads === '1.2M' && c.facts['Sees photos'] === 'Yes'), `${n}: as the same cards, with fit, photos and the project's downloads`);
  const rest = sheet.locator('details.pc-find-rest');
  ok(/All the other files \(3\)/.test(await rest.locator('summary').innerText()) && !(await rest.evaluate((d) => d.open)), `${n}: the rest is folded (${await rest.locator('summary').innerText()})`);
  await sheet.screenshot({ path: `${OUT}/model-cards-repo-${n}.png` });
  await rest.locator('summary').click();
  cards = await readAll(rest.locator('.pc-card'));
  const big = cards.find((c) => c.name === 'BF16'), parts = cards.find((c) => c.facts.Fit === 'In several files: cannot be fetched yet');
  ok(big && big.facts.Fit === 'Too large' && big.off, `${n}: a file too large for this PC is marked there too`);
  ok(parts && await rest.locator('.pc-card', { hasText: '00001-of-00002' }).getByRole('button').count() === 0, `${n}: a model in several files has no Download`);
  await rec.nth(2).getByRole('button', { name: 'Download Tiny-4B-Q4_K_M.gguf' }).click(); await page.waitForTimeout(350);
  ok(same((await asked()).at(-1), ['find', 'example/Tiny-4B-GGUF', 'Tiny-4B-Q4_K_M.gguf']), `${n}: Download asks for that project's file`);
  await sheet.locator('.pc-find-back').click(); await page.waitForTimeout(350);
  ok(/Rising-12B-GGUF/.test(await sheet.innerText()) && await sheet.locator('.pc-ways [aria-selected=true]').innerText() === 'Popular now', `${n}: Back returns to the list it came from`);

  // The search is still there, last.
  await way('Search');
  const box = sheet.locator('input[type=search]');
  await box.fill('nothing'); await box.press('Enter'); await page.waitForTimeout(350);
  ok(await sheet.isVisible() && /Nothing found\./.test(await sheet.innerText()), `${n}: Enter searches without closing the sheet, and nothing found says so`);
  await box.fill('tiny'); await sheet.locator('.pc-find-go').click(); await page.waitForTimeout(350);
  ok(/Tiny-4B-GGUF\s*example · 1\.2M downloads · sees photos/.test(await sheet.innerText()), `${n}: the search finds projects by name`);
  ok(await noSideways(), `${n}: no sideways scroll with the search`);

  // A suggested one is asked of the PC from its card.
  await way('Suggested');
  await offer.nth(1).getByRole('button', { name: 'Download Model M' }).click(); await page.waitForTimeout(400);
  ok(same((await asked()).at(-1), ['download', 'example/model-m']) && await offer.nth(1).getByRole('button', { name: 'Download Model M' }).innerText() === 'Asked', `${n}: Download on a card asks the PC for it`);
  await sheet.getByRole('button', { name: 'Done' }).click(); await sheet.waitFor({ state: 'detached' }); await page.waitForTimeout(300);
  ok(/Model M/.test(await page.locator(`${SEC} .pc-downloads`).innerText()), `${n}: and the card shows it downloading`);

  // Until the PC has said what it has: the order Logos keeps, and the comparison with what it runs now.
  await reset({ hardware: null }); await open();
  await page.getByRole('button', { name: 'Download a model' }).click(); await sheet.waitFor(); await page.waitForTimeout(300);
  cards = await readAll(offer);
  ok(same(cards.map((c) => c.name), ['Model C', 'Model S', 'Model M', 'Model XL']) && await sheet.locator('.pc-hw').count() === 0, `${n}: a PC that has not said what it has: the shelf in its own order`);
  ok(cards[1].facts.Fit === 'No larger than a model this PC runs now' && /the largest model this PC runs now: it may not fit/.test(cards[3].facts.Fit), `${n}: and each compared with the models it runs now, as before (${cards[3].facts.Fit})`);
  await way('Largest that fits');
  ok(/Not known yet: the PC has not said what it has\./.test(await sheet.locator('.pc-pick-out').innerText()), `${n}: Largest that fits says it is not known yet`);
  await sheet.getByRole('button', { name: 'Done' }).click(); await sheet.waitFor({ state: 'detached' });

  // A PC without a graphics card: what its memory can hold, and the rest too large.
  await reset({ hardware: { gpus: [], memory: 16 * 2 ** 30, disk_free: 3 * 2 ** 30, threads: 8 } }); await open();
  await page.getByRole('button', { name: 'Download a model' }).click(); await sheet.waitFor(); await page.waitForTimeout(300);
  cards = await readAll(offer);
  ok(cards[0].name === 'Model S' && /^Fits on the processor: slow/.test(cards[0].facts.Fit) && cards.slice(-2).every((c) => c.facts.Fit.startsWith('Too large')), `${n}: without a graphics card: what the memory holds first (${cards.map((c) => `${c.name}: ${c.facts.Fit}`).join('; ')})`);
  ok(/no room on the PC's disk/.test(cards[0].facts.Fit), `${n}: and a disk too full for the download says so`);
  await sheet.screenshot({ path: `${OUT}/model-cards-no-card-${n}.png` });
  await sheet.getByRole('button', { name: 'Done' }).click(); await sheet.waitFor({ state: 'detached' });

  ok(!errs.length, `${n}: no page errors ${errs.join('; ')}`);
  await ctx.close();
}
await reset();
await browser.close();
