// The set-up's "The AI computer" step says what the computer Logos itself is on would manage, before any PC is linked
// (22 Dec, gateway/ui/setup-model.js, GET /api/v2/models/pc/here): what it has, the model that fits it and how, and
// "Use this computer", which makes the Linux line to paste here. Nothing when Logos could not read its computer, and
// gone once a PC is linked. The same line is in Models' "Set up the model PC" sheet.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const until = async (f, ms = 9000) => { const t = Date.now(); while (Date.now() - t < ms) { if (await f()) return true; await new Promise((r) => setTimeout(r, 150)); } return false; };
const G = 2 ** 30;
const none = { linked: false, heard: false, running: false, models: [], downloads: [], catalogue: [], game: '', first: null };
const CARD = { known: true, hardware: { gpus: [{ name: 'Example RTX', memory: 12 * G, free: null }], memory: 32 * G, disk_free: 400 * G, threads: 16 },
  first: { state: 'ready', id: 'example/model-c' }, model: { id: 'example/model-c', name: 'Model C', size: 21 * G, fit: { code: 'split', well: true, words: 'Fits the card, with experts in memory' } } };
const SMALL = { known: true, hardware: { gpus: [], memory: 8 * G, disk_free: 40 * G, threads: 4 }, first: { state: 'none', id: null }, model: null };

async function open(viewport, pc) {
  const ctx = await browser.newContext({ viewport, isMobile: viewport.width < 600, hasTouch: viewport.width < 600 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const prefs = { onboarded: 'todo' }, sent = [];
  await ctx.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json(); me.prefs = { ...prefs }; await r.fulfill({ json: me }); });
  await ctx.route('**/api/v2/me/prefs', (r) => { if (r.request().method() !== 'PUT') return r.continue(); Object.assign(prefs, r.request().postDataJSON()); return r.fulfill({ json: prefs }); });
  await ctx.route('**/api/v2/models/pc', (r) => r.fulfill({ json: pc.v }));
  await ctx.route('**/api/v2/models/pc/*', (r) => {
    const what = r.request().url().split('/').pop();
    if (what === 'here') return r.fulfill({ json: pc.here });
    sent.push([what, r.request().postDataJSON()]);
    if (what === 'link') return r.fulfill({ json: { ...pc.v, line: 'curl -fsSL http://logos.example/api/v2/model-pc/linux-setup.sh | bash -s -- --token token-shown-once' } });
    return r.fulfill({ json: pc.v });
  });
  await page.goto(`${BASE}/#/home`);
  await page.waitForSelector('.setup-next'); await page.locator('.setup-next').click();
  await until(async () => /#\/setup\/model$/.test(page.url()));
  return { page, errs, sent, ctx, g: page.locator('.setup-model') };
}

for (const [n, viewport] of [['phone', { width: 412, height: 915 }], ['desktop', { width: 1440, height: 900 }]]) {
  // A computer with a graphics card: what it has, the model, how it fits, and Use this computer.
  const pc = { v: { ...none }, here: CARD };
  const { page, errs, sent, ctx, g } = await open(viewport, pc);
  const row = g.locator('.sm-here');
  ok(await until(() => row.isVisible()), `${n}: the step has a row for the computer Logos is on`);
  const words = await row.innerText();
  ok(/Example RTX · 12 GB graphics memory · 32 GB memory\. Model C \(21\.0 GB\): fits the card, with experts in memory\./.test(words), `${n}: it says what the computer has, the model that fits and how (${words.replace(/\s+/g, ' ').slice(0, 130)})`);
  ok(!/free|threads/.test(words), `${n}: without the disk and the threads`);
  ok(await row.evaluate((el) => el.dataset.fit) === 'split' && await row.locator('.sm-here-use').isVisible(), `${n}: with Use this computer`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/setup-model-here-${n}.png` });
  await row.locator('.sm-here-use').click();
  ok(await until(() => g.locator('.sm-line').isVisible()) && /linux-setup\.sh/.test(await g.locator('.sm-line').inputValue()), `${n}: Use this computer makes the line`);
  ok(sent.some(([w, b]) => w === 'link' && b.os === 'linux' && /^http/.test(b.url)), `${n}: the Linux one`);
  ok(/terminal on this computer/.test(await g.locator('.sm-link').innerText()) && await row.locator('.sm-here-use').isHidden() && await g.locator('.sm-system').isHidden(),
    `${n}: to paste into a terminal on this computer; the button and the system choice go`);
  // Linked: what the computer's own watcher reports is what counts, and the row goes.
  pc.v = { ...none, linked: true, heard: true, seen_at: Date.now() / 1000, first: { state: 'waiting', id: null, wanted: true } };
  ok(await until(() => row.isHidden(), 9000), `${n}: once a computer is linked the row goes`);
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();

  // A computer no model fits: said, with no button; the PC's own rows are as ever.
  const b = await open(viewport, { v: { ...none }, here: SMALL });
  ok(await until(() => b.g.locator('.sm-here').isVisible()) && /No graphics card · 8 GB memory\. No suggested model fits it\./.test(await b.g.locator('.sm-here').innerText()),
    `${n}: a computer no model fits says so`);
  ok(await b.g.locator('.sm-here-use').isHidden() && await b.g.locator('.sm-get').isVisible() && await b.g.locator('.sm-system').isVisible(), `${n}: with no button, and the line for another PC as ever`);
  await b.ctx.close();

  // The line made the usual way (for another PC): Use this computer goes with it.
  const d = await open(viewport, { v: { ...none }, here: CARD });
  await until(() => d.g.locator('.sm-here-use').isVisible());
  await d.g.locator('.sm-get').click();
  ok(await until(() => d.g.locator('.sm-line').isVisible()) && await d.g.locator('.sm-here-use').isHidden() && d.sent.filter(([w]) => w === 'link').length === 1,
    `${n}: once the line is made for another PC, Use this computer is gone (one link asked)`);
  await d.ctx.close();

  // Not read: no row at all.
  const c = await open(viewport, { v: { ...none }, here: { known: false } });
  await c.page.waitForSelector('.setup-model .sm-get');
  await new Promise((r) => setTimeout(r, 600));
  ok(await c.g.locator('.sm-here').isHidden(), `${n}: when Logos could not read its computer there is no row`);
  await c.ctx.close();
}
await browser.close();
