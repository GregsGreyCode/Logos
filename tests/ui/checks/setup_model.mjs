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
    if (what === 'here') return r.fulfill({ json: pc.here || { known: false } });      // the computer Logos is on (setup_model_here.mjs)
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
// The models on offer, in the order kept (the largest first, as the real list), and the first model of a newly linked
// PC as Logos says it (gateway/model_pc.py first_offer).
const CAT = [{ id: 'example/model-c', name: 'Model C', note: 'For a graphics card with 16 GB.', size: 37 * 2 ** 30, have: false },
  { id: 'example/model-m', name: 'Model M', note: 'For a graphics card with 16 GB.', size: 9 * 2 ** 30, have: false },
  { id: 'example/model-s', name: 'Model S', note: 'For a small PC.', size: 5 * 2 ** 30, have: false }];
const none = { linked: false, heard: false, running: false, models: [], downloads: [], catalogue: CAT, game: '', first: null };
const first = (state, id = null, wanted = false) => ({ state, id, wanted });

for (const [n, viewport] of [['phone', { width: 412, height: 915 }], ['desktop', { width: 1440, height: 900 }]]) {
  const pc = { v: { ...none }, answers: false };
  const { page, errs, sent, ctx } = await open(viewport, pc);
  await page.waitForSelector('.setup-next'); await page.locator('.setup-next').click();
  ok(await until(async () => /#\/setup\/model$/.test(page.url()) && /The AI computer/.test(await page.locator('.setup-title').innerText())), `${n}: with no model, the step after Welcome is The AI computer`);
  const g = page.locator('.setup-model');
  // 13 Dec (fresh install): clear for someone with no such PC yet: one line saying it can wait, the rest behind its
  // More, and the button says Later until a model answers.
  const lead = g.locator('.st-intro');
  ok(/runs the agents’ AI\. No PC yet\? This can wait\./.test(await lead.locator('.st-short').innerText()) && !(await lead.locator('.st-more').isVisible()), `${n}: one line on what it is for and that it can wait`);
  await lead.locator('.st-more-btn').click();
  ok(/Models › Model PC/.test(await lead.locator('.st-more').innerText()), `${n}: its More says where to do it later`);
  await lead.locator('.st-more-btn').click();
  ok((await page.locator('.setup-next').innerText()).trim() === 'Later', `${n}: and the button says Later while no model answers`);
  if (n === 'phone') await page.screenshot({ path: `${OUT}/setup-model-later-phone.png` });
  ok(/Not linked\./.test(await g.locator('.sm-pc').innerText()) && /Not yet\./.test(await g.locator('.sm-model').innerText()) && await g.locator('.sm-ask').isDisabled(), `${n}: nothing linked: the PC and the model say so, and Ask waits`);
  await g.locator('.sm-get').click();
  ok(await until(() => g.locator('.sm-line').isVisible()) && /setup\.ps1/.test(await g.locator('.sm-line').inputValue()) && await g.locator('.sm-copy').isVisible(), `${n}: Get the line shows the one line, with Copy`);
  ok(sent.some(([w, b]) => w === 'link' && b.os === 'windows') && await g.locator('.sm-system').isHidden(), `${n}: Windows unless Linux is chosen, and the choice goes once the line is made`);
  // 11 Dec: the first model waits for what the PC has. No model is named or asked for at linking; Logos is told to
  // fetch the one that fits once the PC has said.
  ok(/Also download the model that fits this PC best/.test(await g.innerText()) && !/Model C/.test(await g.innerText()), `${n}: the line comes with "also download the model that fits this PC best", naming none`);
  ok(sent.some(([w, b]) => w === 'link' && /^http/.test(b.url) && b.first === true) && !sent.some(([w]) => w === 'download'), `${n}: Logos is told so, and no download is asked for before the PC has said what it has`);
  pc.v = { ...none, linked: true, heard: true, seen_at: Date.now() / 1000, first: first('waiting', null, true) };
  ok(await until(async () => /Not yet\. Waiting for the PC to say what it has…/.test(await g.locator('.sm-model').innerText()), 9000) && await g.locator('.sm-first').isHidden() && !/Model [CMS]/.test(await g.innerText()),
    `${n}: the PC is linked and has not said what it has: the model waits, and none is offered`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll while it waits`);
  await page.screenshot({ path: `${OUT}/setup-model-waiting-${n}.png` });
  pc.v = { ...none, linked: true, heard: true, downloads: [{ id: 'example/model-c', name: 'Model C', got: 9 * 2 ** 30, size: 37 * 2 ** 30, state: 'downloading' }] };
  ok(/Linked\./.test(await g.locator('.sm-pc').innerText()) && await until(async () => /Downloading\. Model C: Downloading: 9\.0 of 37\.0 GB/.test(await g.locator('.sm-model').innerText()), 9000), `${n}: the PC appears by itself, and the download Logos asked for says how far it is (${(await g.locator('.sm-model').innerText()).replace(/\s+/g, ' ')})`);
  ok(await g.locator('.sm-ask').isDisabled(), `${n}: Ask still waits for the model`);
  pc.v = { ...none, linked: true, heard: true, running: true, models: [{ id: 'example/model-c' }] }; pc.answers = true;
  ok(await until(async () => /Ready\./.test(await g.locator('.sm-model').innerText()), 9000) && await g.locator('.sm-ask').isEnabled(), `${n}: the model is ready, and can be asked`);
  ok((await page.locator('.setup-next').innerText()).trim() === 'Next', `${n}: then the button says Next`);
  await g.locator('.sm-ask').click();
  ok(await until(async () => /Hello, everyone at home\./.test(await g.locator('.sm-answer').innerText())) && /3\.4 s · 41 tokens a second/.test(await g.locator('.sm-speed').innerText()), `${n}: one real question: its answer, and its speed`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.screenshot({ path: `${OUT}/setup-model-${n}.png` });
  ok(!errs.length, `${n}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
// Without "also download" (11 Dec): once the PC has said what it has, the model that fits it best is offered with its
// Download; a PC that does not say is offered the smallest; one nothing fits says so. Never the first of the list.
for (const [n, viewport] of [['phone', { width: 412, height: 915 }], ['desktop', { width: 1440, height: 900 }]]) {
  const pc = { v: { ...none }, answers: false };
  const { page, errs, sent, ctx } = await open(viewport, pc);
  await page.waitForSelector('.setup-next'); await page.locator('.setup-next').click();
  const g = page.locator('.setup-model'); await g.waitFor();
  await g.locator('#sm-also').uncheck();
  await g.locator('.sm-get').click();
  ok(await until(() => g.locator('.sm-line').isVisible()) && sent.some(([w, b]) => w === 'link' && b.first === false), `${n}: unticked, Logos is not told to fetch a model`);
  const live = { ...none, linked: true, heard: true, seen_at: Date.now() / 1000 };
  pc.v = { ...live, first: first('waiting') };
  ok(await until(async () => /Waiting for the PC to say what it has…/.test(await g.locator('.sm-model').innerText()), 9000) && await g.locator('.sm-first').isHidden(), `${n}: it waits for what the PC has`);
  pc.v = { ...live, first: first('ready', 'example/model-m') };
  ok(await until(async () => /Choose one\. Model M \(9\.0 GB\) fits this PC best\./.test(await g.locator('.sm-model').innerText()), 9000) && await g.getByRole('button', { name: 'Download Model M' }).isVisible()
    && !/Model C/.test(await g.innerText()), `${n}: then the model that fits this PC best is offered with its Download, not the largest (${(await g.locator('.sm-model').innerText()).replace(/\s+/g, ' ')})`);
  ok(/Others: Models › Model PC › Download a model\./.test(await g.locator('.sm-model').innerText()) && await g.locator('.sm-ask').isDisabled(), `${n}: with where the others are, and Ask still waiting`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll with the offer`);
  await page.screenshot({ path: `${OUT}/setup-model-offer-${n}.png` });
  pc.v = { ...live, first: first('fallback', 'example/model-s') };
  ok(await until(async () => /Choose one\. The PC has not said what it has\. Model S \(5\.0 GB\) is the smallest\./.test(await g.locator('.sm-model').innerText()), 9000) && await g.getByRole('button', { name: 'Download Model S' }).isVisible(),
    `${n}: a PC that does not say what it has: the smallest is offered, and said to be that`);
  await page.screenshot({ path: `${OUT}/setup-model-fallback-${n}.png` });
  pc.v = { ...live, first: first('none') };
  ok(await until(async () => /None yet\. No suggested model fits this PC\./.test(await g.locator('.sm-model').innerText()), 9000) && await g.locator('.sm-first').isHidden(), `${n}: a PC nothing suggested fits says so, and offers none`);
  pc.v = { ...live, first: first('ready', 'example/model-m') };
  await until(() => g.locator('.sm-first').isVisible(), 9000);
  const dl = { ...live, first: null, downloads: [{ id: 'example/model-m', name: 'Model M', got: 0, size: 9 * 2 ** 30, state: 'asked' }] };
  await g.locator('.sm-first').click(); pc.v = dl;
  ok(await until(async () => /Downloading\. Model M: Asked/.test(await g.locator('.sm-model').innerText()), 9000) && sent.some(([w, b]) => w === 'download' && b.id === 'example/model-m') && await g.locator('.sm-first').isHidden(),
    `${n}: Download asks the PC for that model, and the row follows it`);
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
