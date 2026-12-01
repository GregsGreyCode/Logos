// A message you send stays in the chat (Greg, 1 Dec: a message to Mira went from the screen as it was sent and came back
// only after a refresh; the server had it and Mira answered). Here the library loses it from the room's timeline after
// the send: the chat still shows it, once, in its place, and tells the server (resynced=own-lost-…).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const told = []; page.on('request', (r) => { if (r.url().includes('resynced=own-lost')) told.push(new URL(r.url()).searchParams.get('resynced')); });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/greg`); await page.waitForTimeout(2500);
const mine = () => page.locator('.mx-turn.me .msg').allTextContents();

await page.fill('#chat-input', 'I will make my own this time'); await page.locator('form.composer .send-btn').click();
await page.waitForTimeout(500);
ok((await mine()).some((t) => t.includes('I will make my own this time')), 'the message shows once sent');

// The library drops it from the live timeline; the agent's answer comes in after it.
await page.evaluate(() => {
  window.__mx.dropLastMine('!dm:test');
  window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'Lovely, which recipe?' });
});
await page.waitForTimeout(600);
const after = await mine();
ok(after.filter((t) => t.includes('I will make my own this time')).length === 1, 'it is still there after the library lost it, once');
const order = await page.locator('.mx-turn .msg').allTextContents();
ok(order.findIndex((t) => t.includes('I will make my own')) < order.findIndex((t) => t.includes('which recipe')), 'in its place: before the answer to it');
ok(told.length === 1 && /^own-lost-not-in-room/.test(told[0]), `the server is told once why (${told.join(',')})`);

// Back in the timeline (the server's copy arrives): still once, and the server is not told again.
await page.evaluate(() => window.__mx.restoreMine('!dm:test')); await page.waitForTimeout(500);
ok((await mine()).filter((t) => t.includes('I will make my own this time')).length === 1, 'when the timeline has it again it shows once');
ok(told.length === 1, 'and the server is not told again');
await page.screenshot({ path: `${OUT}/chat-sent-stays.png` });
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
