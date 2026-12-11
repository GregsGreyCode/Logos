// The set-up's "The AI computer" step (11 Dec, gateway/ui/setup-model.js): for whoever manages Logos on a first run,
// while no model answers. The line for the PC, the PC appearing, the model arriving, then one real question with its
// answer and speed. Not there once a model answers.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const until = async (f, ms = 9000) => { const t = Date.now(); while (Date.now() - t < ms) { if (await f()) return true; await new Promise((r) => setTimeout(r, 150)); } return false; };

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
    sent.push([what, r.request().postDataJSON()]);
    if (what === 'link') return r.fulfill({ json: { ...pc.v, line: (r.request().postDataJSON() || {}).os === 'linux'
      ? 'curl -fsSL http://logos.example/api/v2/model-pc/linux-setup.sh | bash -s -- --token token-shown-once'
      : 'irm http://logos.example/api/v2/model-pc/setup.ps1 | iex   # token-shown-once' } });
    if (what === 'try') return r.fulfill(pc.answers ? { json: { ok: true, model: 'example/model-c', answer: 'Hello, everyone at home.', seconds: 3.4, tokens_per_s: 41.3 } }
      : { status: 503, json: { ok: false, message: 'The model did not answer.' } });
    return r.fulfill({ json: pc.v });
  });
  await page.goto(`${BASE}/#/home`);
  return { page, errs, sent, ctx };
}
const CAT = [{ id: 'example/model-c', name: 'Model C', note: 'For a graphics card with 16 GB.', size: 37 * 2 ** 30, have: false }];
const none = { linked: false, heard: false, running: false, models: [], downloads: [], catalogue: CAT, game: '' };

for (const [n, viewport] of [['phone', { width: 412, height: 915 }], ['desktop', { width: 1440, height: 900 }]]) {
  const pc = { v: { ...none }, answers: false };
  const { page, errs, sent, ctx } = await open(viewport, pc);
  await page.waitForSelector('.setup-next'); await page.locator('.setup-next').click();
  ok(await until(() => /#\/setup\/model$/.test(page.url())) && /The AI computer/.test(await page.locator('.setup-title').innerText()), `${n}: with no model, the step after Welcome is The AI computer`);
  const g = page.locator('.setup-model');
  ok(/Not linked\./.test(await g.locator('.sm-pc').innerText()) && /Not yet\./.test(await g.locator('.sm-model').innerText()) && await g.locator('.sm-ask').isDisabled(), `${n}: nothing linked: the PC and the model say so, and Ask waits`);
  await g.locator('.sm-get').click();
  ok(await until(() => g.locator('.sm-line').isVisible()) && /setup\.ps1/.test(await g.locator('.sm-line').inputValue()) && await g.locator('.sm-copy').isVisible(), `${n}: Get the line shows the one line, with Copy`);
  ok(sent.some(([w, b]) => w === 'link' && b.os === 'windows') && await g.locator('.sm-system').isHidden(), `${n}: Windows unless Linux is chosen, and the choice goes once the line is made`);
  ok(sent.some(([w, b]) => w === 'link' && /^http/.test(b.url)) && sent.some(([w, b]) => w === 'download' && b.id === 'example/model-c'), `${n}: and asks for the first model to be downloaded too`);
  pc.v = { ...none, linked: true, heard: true, downloads: [{ id: 'example/model-c', name: 'Model C', got: 9 * 2 ** 30, size: 37 * 2 ** 30, state: 'downloading' }] };
  ok(await until(async () => /Linked\./.test(await g.locator('.sm-pc').innerText()), 9000) && /Downloading\. Model C: Downloading: 9\.0 of 37\.0 GB/.test(await g.locator('.sm-model').innerText()), `${n}: the PC appears by itself, and the download says how far it is (${(await g.locator('.sm-model').innerText()).replace(/\s+/g, ' ')})`);
  ok(await g.locator('.sm-ask').isDisabled(), `${n}: Ask still waits for the model`);
  pc.v = { ...none, linked: true, heard: true, running: true, models: [{ id: 'example/model-c' }] }; pc.answers = true;
  ok(await until(async () => /Ready\./.test(await g.locator('.sm-model').innerText()), 9000) && await g.locator('.sm-ask').isEnabled(), `${n}: the model is ready, and can be asked`);
  await g.locator('.sm-ask').click();
  ok(await until(async () => /Hello, everyone at home\./.test(await g.locator('.sm-answer').innerText())) && /3\.4 s · 41 tokens a second/.test(await g.locator('.sm-speed').innerText()), `${n}: one real question: its answer, and its speed`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/setup-model-${n}.png` });
  ok(!errs.length, `${n}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
// Windows or Linux (11 Dec): the choice comes before the line; with Linux the words are about a terminal and the
// line asked for is the Linux one.
for (const [n, viewport] of [['phone', { width: 412, height: 915 }], ['desktop', { width: 1440, height: 900 }]]) {
  const pc = { v: { ...none }, answers: false };
  const { page, errs, sent, ctx } = await open(viewport, pc);
  await page.waitForSelector('.setup-next'); await page.locator('.setup-next').click();
  const g = page.locator('.setup-model'); await g.waitFor();
  const system = g.locator('[data-choice="sm-os"]');
  ok(/System/.test(await g.locator('.sm-system').innerText()) && /PowerShell on the PC, opened as administrator/.test(await g.locator('.sm-link').innerText())
    && await g.locator('.sm-system').evaluate((a, b) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING), await g.locator('.sm-link').elementHandle()),
    `${n}: the system is asked before the line, Windows first`);
  if (await system.evaluate((e) => e.tagName === 'SELECT')) await system.selectOption('linux');
  else { await system.click(); await page.locator('.st-options label', { hasText: 'Linux' }).click(); await page.waitForTimeout(300); }
  ok(/Paste it into a terminal on that computer, as its usual user\./.test(await g.locator('.sm-link').innerText()) && /paste it into a terminal on that computer/.test(await g.locator('.sm-pc').innerText())
    && !/PowerShell/.test(await g.innerText()), `${n}: with Linux, the words are about a terminal and PowerShell is not named`);
  await g.locator('.sm-get').click();
  ok(await until(() => g.locator('.sm-line').isVisible()) && /linux-setup\.sh/.test(await g.locator('.sm-line').inputValue()) && sent.some(([w, b]) => w === 'link' && b.os === 'linux'), `${n}: Get the line asks for the Linux one and shows it`);
  ok(/terminal on the Linux computer/.test(await g.locator('.sm-line').getAttribute('aria-label')) && await g.locator('.sm-system').isHidden(), `${n}: the box is named for a terminal, and the choice is gone`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/setup-model-linux-${n}.png` });
  ok(!errs.length, `${n}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
// A model already answers: the step is not there.
{
  const pc = { v: { ...none, linked: true, heard: true, running: true, models: [{ id: 'example/model-c' }] } };
  const { page, ctx } = await open({ width: 1440, height: 900 }, pc);
  await page.waitForSelector('.setup-next'); await page.locator('.setup-next').click();
  ok(await until(() => /#\/setup\/(?!welcome)/.test(page.url())) && !/#\/setup\/model$/.test(page.url()), `a model answers already: no such step (${page.url().split('/').pop()})`);
  await ctx.close();
}
await browser.close();
