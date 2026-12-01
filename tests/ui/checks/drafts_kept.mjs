// Never lose what is being typed (Greg, 1 Dec: "the page refreshes itself on the phone and the message I was typing
// is lost"). The chat's box keeps its words per conversation across a reload, forgets them once sent; a reply to a
// request is put back with its card open; and a reload the page wants by itself waits while something is typed or a
// box has the cursor, then happens (and is logged with its reason) once that is over.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const page = await ctx.newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
const asked = []; page.on('request', (r) => { if (r.url().includes('reloaded=')) asked.push(r.url().split('reloaded=')[1]); });

// 1. The chat's box, across a reload.
await page.goto(`${base}/#/chat/greg`); await page.waitForTimeout(2500);
const words = 'Half a message about the dentist,\nand a second line';
await page.fill('#chat-input', words); await page.waitForTimeout(600);
await page.reload(); await page.waitForTimeout(2500);
ok(await page.inputValue('#chat-input') === words, 'after a reload the words are back in the chat\'s box');
ok(await page.locator('.send-btn').getAttribute('data-mode') === 'send', 'and Send is ready for them');
const boxH = await page.locator('#chat-input').evaluate((el) => el.getBoundingClientRect().height);
ok(boxH > 40, `the box is tall enough for both lines (${Math.round(boxH)} px)`);
const atEnd = await page.locator('.log').evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight < 80);
ok(atEnd, 'the chat still shows its latest messages');
await page.screenshot({ path: `${process.argv[2]}/draft-restored.png` });
// another conversation has its own box
await page.goto(`${base}/#/chat/greg/thread/new`); await page.waitForTimeout(1500);
ok(await page.inputValue('#chat-input') === '', 'a different conversation starts with its own empty box');
await page.goto(`${base}/#/chat/greg`); await page.waitForTimeout(1500);
ok(await page.inputValue('#chat-input') === words, 'and going back to the first one, its words are there');
// sent: forgotten
await page.locator('.send-btn').click(); await page.waitForTimeout(600);
await page.reload(); await page.waitForTimeout(2500);
ok(await page.inputValue('#chat-input') === '', 'once sent, a reload leaves the box empty');

// 2. A reload the page wants by itself waits for the typing to end.
await page.evaluate(() => { window.__unloads = 0; window.addEventListener('beforeunload', () => { window.__unloads += 1; }); });
await page.locator('#chat-input').focus();
const now = await page.evaluate(async () => (await import('/ui/util.js')).reloadWhenSafe('chat-stall'));
await page.waitForTimeout(400);
ok(now === false && await page.evaluate(() => window.__unloads) === 0, 'with the cursor in the box (keyboard up), no reload');
await page.locator('#chat-input').pressSequentially('wait for me');
await page.locator('#chat-input').blur(); await page.waitForTimeout(700);
ok(await page.evaluate(() => window.__unloads) === 0, 'words left in the box: still no reload');
const reloaded = page.waitForEvent('load', { timeout: 15000 }).then(() => true).catch(() => false);
await page.fill('#chat-input', ''); await page.locator('#chat-input').blur();
ok(await reloaded, 'cleared and the cursor gone: the reload happens');
await page.waitForTimeout(1500);
ok(asked.includes('chat-stall'), `and the server is told why (reloaded=${asked.join(',')})`);

// 3. A reply to a request, typed on Home: put back with its card open after a reload, gone once sent.
const t = Date.now() / 1000;
const req = { id: 77, ts: t - 600, from: 'bere', to: 'greg', from_name: "Béré's agent", to_name: "Greg's agent", kind: 'reminder',
  text: 'Remind Greg about the bins on Friday', urgent: false, status: 'open', to_mine: true, from_mine: false, expires_at: t + 80000 };
let answered = false;
await page.route(/\/api\/v2\/noticeboard(\?.*)?$/, (r) => r.fulfill({ json: { waiting: answered ? [] : [req], log: [req] } }));
await page.route('**/api/v2/noticeboard/*/answer', (r) => { answered = true; r.fulfill({ json: { ok: true, delegated: false } }); });
await page.goto(`${base}/#/home`); await page.waitForTimeout(2500);
const card = page.locator('.home-waiting .req');
await card.locator('.req-toggle').click(); await page.waitForTimeout(200);
await card.getByRole('button', { name: 'Reply' }).click();
await card.locator('textarea').fill('Make this a feature request instead'); await page.waitForTimeout(600);
await page.reload(); await page.waitForTimeout(2500);
ok(await card.locator('textarea').isVisible() && await card.locator('textarea').inputValue() === 'Make this a feature request instead',
  'after a reload the reply is back, its card open');
await card.getByRole('button', { name: 'Send reply' }).click(); await page.waitForTimeout(800);
ok(await page.evaluate(() => !Object.keys(localStorage).some((k) => k.startsWith('logos-draft:nb:77'))), 'sent: its kept copy is gone');
// Home's ask box too
await page.fill('#home-ask', 'What is on tomorrow'); await page.waitForTimeout(600);
await page.reload(); await page.waitForTimeout(2500);
ok(await page.inputValue('#home-ask') === 'What is on tomorrow', 'Home\'s ask box keeps its words across a reload');

ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
