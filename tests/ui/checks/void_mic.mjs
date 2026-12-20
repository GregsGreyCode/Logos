// The Agents screen: a tap on one of your agents' marks records for it (tap to start, tap the send arrow to send); there is no
// microphone button on the mark. A press let go on the same mark counts as a tap however long it was held, and fires once;
// two quick taps open its chat instead; a slide grabs the circle and throws it, and neither records nor opens the chat; nothing on the page shifts while a mark is held.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] });
for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob, permissions: ['microphone'] });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  let posts = 0, gets = 0;
  await page.route('**/api/v2/agents', async (r) => { const res = await r.fetch(); const d = await res.json(); for (const a of d.agents || []) a.voice = true; await r.fulfill({ json: d }); });
  await page.route('**/api/v2/agents/*/voice?job=1', (r) => { posts += 1; return r.fulfill({ status: 202, json: { job: 'jobv' } }); });
  await page.route('**/api/v2/agents/*/voice/jobv', (r) => { gets += 1; return r.fulfill({ json: gets < 2 ? { state: 'working' } : { state: 'done', text: 'Is the dentist still on Thursday?' } }); });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat`); await page.waitForTimeout(2800);
  const marks = page.locator('.void-field .agent-mark[data-href]');
  ok(await marks.count() >= 1 && await page.locator('.void-field .agent-mark .mark-mic').count() === 0, `${n}: no microphone button on the agents' marks`);
  const first = marks.first(), name = await first.getAttribute('data-agent');
  const box = await first.boundingBox();
  if (!mob) { const hb = await page.locator('.void-band > h1').boundingBox(), pb = await page.locator('.void-band').boundingBox(); const wide = page.viewportSize().width >= 1100, off = wide ? (hb.x + hb.width / 2) - (pb.x + pb.width / 2) : hb.x - pb.x - 40; ok(Math.abs(off) <= 3, `${n}: "Agents" is ${wide ? 'in the middle of' : 'on the left of'} its band, like every screen's title (${Math.round(off)}px off)`); await page.screenshot({ path: `${OUT}/agents-top-desktop.png` }); }

  // pressed, slid and let go: the circle is thrown (never a tap); the page stays where it is
  const cx = box.x + box.width / 2, cy = box.y + box.height / 2;
  const layoutOf = () => page.evaluate(() => ({ y: window.scrollY, marks: [...document.querySelectorAll('.void-field .agent-mark')].map((e) => { const r = e.getBoundingClientRect(); return [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)].join(); }),
    list: [...document.querySelectorAll('.void-groups .void-group, #rooms-rail .void-group')].map((e) => Math.round(e.getBoundingClientRect().y)).join() }));
  await page.mouse.move(cx, cy); await page.mouse.down(); await page.waitForTimeout(150);
  const before = await layoutOf();                         // taken once the press holds the circles still
  await page.waitForTimeout(650);
  ok(await page.locator('.void-rec-dock .rec-bar:not([hidden])').count() === 0 && !(await first.evaluate((e) => e.classList.contains('recording'))), `${n}: nothing records while a mark is held`);
  ok(JSON.stringify(await layoutOf()) === JSON.stringify(before) && !(await page.evaluate(() => document.documentElement.classList.contains('holding-mark'))), `${n}: nothing shifts, on the page or in the list, while a finger rests on a mark`);
  await page.mouse.move(cx + 40, cy + 30, { steps: 6 }); await page.mouse.up(); await page.waitForTimeout(900);
  ok(await page.locator('.void-rec-dock .rec-bar:not([hidden])').count() === 0 && page.url().endsWith('#/chat'), `${n}: a press that slides (a throw) does not record or open the chat`);
  { const now = await layoutOf(), at = (l) => l.marks.map((m) => m.split(',').map(Number)); const far = Math.max(...at(now).map((m, i) => Math.hypot(m[0] - at(before)[i][0], m[1] - at(before)[i][1])));
    ok(now.list === before.list && now.y === before.y && far > 24, `${n}: the circle went with the slide (${far.toFixed(0)} px) and the page and list did not move`); }

  // a tap on the mark
  const b2 = await first.locator('.mark-glyph').boundingBox();
  if (mob) await page.touchscreen.tap(b2.x + b2.width / 2, b2.y + b2.height / 2); else await page.mouse.click(b2.x + b2.width / 2, b2.y + b2.height / 2);
  await page.waitForTimeout(1600);
  ok(page.url().endsWith('#/chat'), `${n}: a tap on the mark does not open the chat`);
  ok(await page.locator('.void-rec-dock .rec-bar').isVisible() && await first.evaluate((e) => e.classList.contains('recording')), `${n}: it records: the strip over the screen, the mark marked`);
  await page.screenshot({ path: `${OUT}/void-recording-${n}.png` });
  await page.waitForTimeout(1200);
  ok(/^0:0[2-9]$/.test(await page.locator('.void-rec-dock .rec-time').textContent()), `${n}: it keeps recording with no finger held (${await page.locator('.void-rec-dock .rec-time').textContent()})`);
  await page.locator('.void-rec-dock .rec-done').click(); await page.waitForTimeout(4200);
  ok(posts === 1, `${n}: the send arrow sends it to be turned into words`);
  ok(page.url().endsWith(`#/chat/${name}`), `${n}: and opens that agent's chat (${page.url().split('#')[1]})`);
  const sent = await page.evaluate(() => window.__mx.sent.map(([, c]) => c).filter((c) => c['org.logos.voice']));
  ok(sent.length === 1 && sent[0].body === 'Is the dentist still on Thursday?' && sent[0]['org.logos.voice'].seconds >= 2, `${n}: where it is sent as a voice message`);
  ok(await page.locator('.mx-turn.me .mx-voice-bar').count() >= 1, `${n}: which shows as a voice bubble with its words`);
  // back on Agents: a long press let go where it was records too, once; Enter opens the chat
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat`); await page.waitForTimeout(2500);
  const again = page.locator('.void-field .agent-mark[data-href]').first(), b3 = await again.locator('.mark-glyph').boundingBox();
  await page.mouse.move(b3.x + b3.width / 2, b3.y + b3.height / 2); await page.mouse.down(); await page.waitForTimeout(1500); await page.mouse.up(); await page.waitForTimeout(1200);
  ok(await page.locator('.void-rec-dock .rec-bar').isVisible() && page.url().endsWith('#/chat'), `${n}: held for a second and a half and let go where it was, it records`);
  ok(await page.locator('.void-rec-dock .rec-bar').count() === 1 && await again.evaluate((e) => e.classList.contains('recording')), `${n}: once (one strip, the mark ringed)`);
  await page.locator('.void-rec-dock .rec-discard').click(); await page.waitForTimeout(600);
  ok(await page.locator('.void-rec-dock .rec-bar:not([hidden])').count() === 0, `${n}: and the bin throws it away`);
  // two quick taps open the chat, and nothing is recorded or sent
  { const at = [b3.x + b3.width / 2, b3.y + b3.height / 2];
    if (mob) { await page.touchscreen.tap(...at); await page.waitForTimeout(140); await page.touchscreen.tap(...at); } else await page.mouse.dblclick(...at);
    await page.waitForTimeout(1500);
    ok(page.url().endsWith(`#/chat/${name}`), `${n}: two quick taps on a mark open its chat (${page.url().split('#')[1]})`);
    ok(posts === 1 && await page.locator('.rec-bar:not([hidden])').count() === 0, `${n}: with nothing recording and nothing sent`);
    await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat`); await page.waitForTimeout(2500);
    // two taps too far apart are two taps: the first records, the second leaves it recording
    const m = page.locator('.void-field .agent-mark[data-href]').first(), b4 = await m.locator('.mark-glyph').boundingBox(), p4 = [b4.x + b4.width / 2, b4.y + b4.height / 2];
    await page.mouse.click(...p4); await page.waitForTimeout(700); await page.mouse.click(...p4); await page.waitForTimeout(900);
    ok(page.url().endsWith('#/chat') && await page.locator('.void-rec-dock .rec-bar').isVisible(), `${n}: two slow taps do not: the first still records`);
    await page.locator('.void-rec-dock .rec-discard').click(); await page.waitForTimeout(600); }
  await page.locator('.void-field .agent-mark[data-href]').first().focus(); await page.keyboard.press('Enter'); await page.waitForTimeout(800);
  ok(page.url().endsWith(`#/chat/${name}`), `${n}: Enter on a mark opens its chat`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
