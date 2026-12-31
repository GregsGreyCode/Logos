// Settings › Speaker › Tests, listening tests (13 Dec): wake word test mode switched on for 30 minutes from the page,
// with what it heard (newest first: time, how long, how loud, the words, which name and spotter), refreshed while on;
// the container not answering is said in view; no wake words here is said too. The kept recordings, one row each,
// open a sheet with Play and Delete. And the Models page (Manage) has a Speaker card into the page.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const scene = (mode) => fetch(`${BASE}/__speaker_listen`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mode }) });

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'wide';
  await fetch(`${BASE}/__speaker_tests`, { method: 'POST' });
  const page = await browser.newPage(phone ? { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  page.on('pageerror', (e) => errs.push(e.message));
  const posts = [];
  page.on('request', (r) => { if (r.url().endsWith('/api/v2/speaker/tests/test-mode') && r.method() === 'POST') posts.push(r.postData() || ''); });
  const area = page.locator('.speaker-tests-listening');
  const mode = area.locator('.st-listen-mode');
  const open = async () => {
    await page.goto('about:blank'); await page.goto(`${BASE}/#/settings/speaker/tests`); await page.waitForTimeout(1800);
    await area.scrollIntoViewIfNeeded(); await page.waitForTimeout(200);
  };
  const shot = async (name) => { await area.scrollIntoViewIfNeeded(); await page.waitForTimeout(150); await (phone ? page.screenshot({ path: `${OUT}/${name}-${n}.png` }) : area.screenshot({ path: `${OUT}/${name}-${n}.png` })); };

  // off: test mode first (16 Dec), over the results and the switches
  await scene('off'); await open();
  const heads = await page.locator('.speaker-tests-page .st-group > h2').allTextContents();
  ok(heads[0] === 'Listening tests' && heads[1] === 'Results', `${n}: Listening tests first, then the results and switches (${heads})`);
  ok(await mode.locator('.st-short').textContent() === 'Off' && await mode.locator('.st-info').count() === 1, `${n}: test mode off, with an ⓘ`);
  ok(await mode.locator('button.st-listen-switch').textContent() === 'Start', `${n}: a Start button`);
  const order = await area.evaluate((el) => [...el.querySelectorAll('.st-row')].map((r) => r.classList.contains('st-listen-mode') ? 'mode' : r.classList.contains('speaker-test-clips') ? 'kept' : r.classList.contains('st-kept') ? 'clip' : 'other'));
  ok(order.join(',') === 'mode,kept,clip,clip,clip', `${n}: test mode, then the kept recordings, one row each (${order})`);
  ok(await area.locator('.st-listen-heard').count() === 0, `${n}: off, nothing heard is listed`);
  await shot('listening-off');

  // on: it says how long is left and that names wake nothing; what it heard, newest first
  await tap(mode.locator('button.st-listen-switch')); await page.waitForTimeout(700);
  ok(posts.length === 1 && JSON.parse(posts[0]).on === true, `${n}: Start switches it on (${posts})`);
  ok(/^On · (30|29) min left · names wake nothing$/.test(await mode.locator('.st-short').textContent()), `${n}: on, time left (${await mode.locator('.st-short').textContent()})`);
  ok(await mode.locator('button.st-listen-switch').textContent() === 'Stop', `${n}: then a Stop button`);
  const heard = area.locator('.st-listen-heard');
  ok(await heard.count() === 3, `${n}: three stretches of sound`);
  ok(await heard.nth(0).locator('.st-title').textContent() === '“hey juno what time is it”', `${n}: newest first, the words in quotes`);
  const s0 = await heard.nth(0).locator('.st-short').textContent();
  ok(/^\d\d:\d\d:\d\d(\s?[AP]M)? · 1\.4 s · -12 dB, room -48 · Would wake: Hey Juno$/.test(s0), `${n}: when, how long, how loud, which name (${s0})`);
  ok(/Second spotter only: Juno$/.test(await heard.nth(1).locator('.st-short').textContent()), `${n}: only the second spotter, said so`);
  ok(await heard.nth(2).locator('.st-title').textContent() === 'No words' && /No name$/.test(await heard.nth(2).locator('.st-short').textContent()), `${n}: no words, no name`);
  const fits = await page.evaluate(() => [...document.querySelectorAll('.speaker-tests-listening .st-row')].every((r) => r.getBoundingClientRect().right <= innerWidth + 0.5));
  ok(fits, `${n}: every row fits the screen`);
  await shot('listening-on');
  // refreshed while on, keeping the place
  const asked = [];
  page.on('request', (r) => { if (r.url().endsWith('/api/v2/speaker/tests/test-mode') && r.method() === 'GET') asked.push(1); });
  const y = await page.evaluate(() => scrollY);
  await page.waitForTimeout(5600);
  ok(asked.length >= 1, `${n}: it asks again while on (${asked.length})`);
  ok(Math.abs(await page.evaluate(() => scrollY) - y) < 2, `${n}: and the page stays put`);
  await tap(mode.locator('button.st-listen-switch')); await page.waitForTimeout(700);
  ok(posts.length === 2 && JSON.parse(posts[1]).on === false && await mode.locator('.st-short').textContent() === 'Off', `${n}: Stop switches it off`);
  ok(await area.locator('.st-listen-heard').count() === 0, `${n}: and what it heard is gone`);

  // on, nothing heard yet
  await scene('empty'); await open();
  ok(await area.locator('.st-listen-empty').textContent() === 'Nothing heard yet', `${n}: on with nothing heard says so`);
  // on, the container not answering: in view
  await scene('down'); await open();
  const problem = area.locator('.st-listen-problem');
  ok(await problem.count() === 1 && await problem.isVisible() && /did not answer/.test(await problem.textContent()), `${n}: the container not answering is said in view`);
  await shot('listening-unreachable');
  // no wake words here
  await scene('unset'); await open();
  ok(/not set up/.test(await mode.locator('.st-short').textContent()) && await mode.locator('button').count() === 0, `${n}: no wake words: said, no button`);

  // a kept recording: its sheet, Play and Delete
  await scene('off'); await open();
  const clip = area.locator('.st-kept').first();
  ok(/^“juno turn the” · Spotter · 2\.0 s$/.test(await clip.locator('.st-short').textContent()), `${n}: a recording says what was heard, how, how long (${await clip.locator('.st-short').textContent()})`);
  ok(/Unclear speech/.test(await area.locator('.st-kept').nth(2).locator('.st-short').textContent()), `${n}: speech-to-text's say unclear speech`);
  ok(/Second check said no: Juno/.test(await area.locator('.st-kept').nth(1).locator('.st-short').textContent()), `${n}: a name turned down says which`);
  await tap(clip.locator('.st-open')); await page.waitForTimeout(500);
  const sh = page.locator('.pick-panel');
  ok(await sh.locator('.st-kept-play').isVisible() && await sh.locator('.st-kept-delete button').isVisible(), `${n}: the sheet has Play and Delete`);
  ok(/\/api\/v2\/speaker\/tests\/clips\/w-101500-120\/audio$/.test(await sh.locator('audio').getAttribute('src')), `${n}: Play plays it from the page's own address`);
  await page.waitForTimeout(150);
  await (phone ? page.screenshot({ path: `${OUT}/listening-clip-${n}.png` }) : sh.screenshot({ path: `${OUT}/listening-clip-${n}.png` }));
  await tap(sh.locator('.st-kept-play')); await page.waitForTimeout(400);
  ok(['■ Stop', '▶ Play'].includes(await sh.locator('.st-kept-play').textContent()), `${n}: Play is pressed without an error`);
  await tap(sh.locator('.st-kept-delete button')); await page.waitForTimeout(600);
  ok(await page.locator('.pick-panel').count() === 0 && await area.locator('.st-kept').count() === 2, `${n}: Delete deletes only that one`);
  ok(/^On until|^2 kept$/.test(await page.locator('[data-test="unclear_capture"] .st-short').textContent()), `${n}: the count follows (${await page.locator('[data-test="unclear_capture"] .st-short').textContent()})`);

  // 31 Dec: recorded commands: the newest 20 listed with their day, and one deleted counts on their own switch
  await scene('commands'); await open();
  const cmds = area.locator('.st-kept[data-id^="r-"]');
  ok(await cmds.count() === 20 && await area.locator('.speaker-test-clips .st-short').textContent() === '24 · newest 20 commands shown', `${n}: the newest commands listed, all counted (${await area.locator('.speaker-test-clips .st-short').textContent()})`);
  ok(/“turn off the lounge lights” · Command · 6\.2 s/.test(await cmds.first().locator('.st-short').textContent()) && /\d.*, .*\d\d:\d\d/.test(await cmds.first().textContent()), `${n}: one says its day, the words and how long (${await cmds.first().textContent()})`);
  await shot('listening-commands');
  await tap(cmds.first().locator('.st-open')); await page.waitForTimeout(500);
  await tap(page.locator('.pick-panel .st-kept-delete button')); await page.waitForTimeout(600);
  ok(/22 kept$/.test(await page.locator('[data-test="record_commands"] .st-short').textContent()) && /1 kept$/.test(await page.locator('[data-test="unclear_capture"] .st-short').textContent()), `${n}: each switch counts its own`);

  // the Models page, Manage: a Speaker card into the page, with one line
  await fetch(`${BASE}/__speaker_tests`, { method: 'POST' }); await scene('on');
  await page.goto('about:blank'); await page.goto(`${BASE}/#/models/manage`); await page.waitForTimeout(2500);
  const card = page.locator('.m-speaker');
  ok(await card.count() === 1, `${n}: Models › Manage has a Speaker card`);
  await card.scrollIntoViewIfNeeded();
  ok(/^Test mode on, (30|29) min left$/.test(await card.locator('.st-short').textContent()), `${n}: one line: test mode on, time left (${await card.locator('.st-short').textContent()})`);
  ok(await card.locator('p:not(.label), .st-more').count() === 0, `${n}: no paragraph`);
  await page.waitForTimeout(150);
  await (phone ? page.screenshot({ path: `${OUT}/models-speaker-${n}.png` }) : card.screenshot({ path: `${OUT}/models-speaker-${n}.png` }));
  await tap(card.locator('a.st-open')); await page.waitForTimeout(1200);
  ok(/#\/settings\/speaker\/tests$/.test(page.url()), `${n}: it opens Speaker › Tests`);
  await scene('off');
  await page.goto('about:blank'); await page.goto(`${BASE}/#/models/manage`); await page.waitForTimeout(2500);
  ok(/^\d+ of \d+ switches on$/.test(await page.locator('.m-speaker .st-short').textContent()), `${n}: off, it says how many switches are on`);
  await page.close();
}
ok(!errs.length, `no page errors (${errs})`);
await scene('off');
await fetch(`${BASE}/__speaker_tests`, { method: 'POST' });
await browser.close();
