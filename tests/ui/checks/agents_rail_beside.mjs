// The chat beside (13 Dec, chunk F): from 1800 px a second chat sits beside the first. The chats column drives the first
// one and keeps ?beside=; the beside pane has no ‹ (its ✕ closes it), the first chat has no ‹ or ▾ (the column is there).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const out = process.argv[2] || '.';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await (await browser.newContext({ viewport: { width: 1920, height: 1080 } })).newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}#/chat/gary?beside=household/group/%21group%3Atest`); await page.waitForTimeout(3000);
ok(await page.locator('.chat-pane.beside').isVisible() && await page.locator('#rooms-rail').isVisible(), 'the beside pane and the column are on screen');
ok(await page.locator('.chat-pane.beside .agent-back').count() === 0, 'the beside pane has no ‹');
ok(await page.locator('.chat-pane.beside .pane-close:visible').count() === 1, 'the beside pane has its ✕');
ok(await page.locator('.chat-pane.beside .switch-caret:visible').count() === 1, 'the beside pane keeps its ▾ (the way to change what is beside)');
ok(await page.locator('.chat-pane.first .agent-back:visible, .chat-pane.first .switch-caret:visible').count() === 0, 'the first chat has no ‹ and no ▾ (the column is there)');
await page.screenshot({ path: `${out}/wide/rail-beside-1920.png` });
await page.locator('#rooms-rail a.void-group[data-kind="agent"]', { hasText: "Gary's agent" }).click(); await page.waitForTimeout(1500);
ok(/#\/chat\/[\w-]+\?beside=household\/group\//.test(page.url()), `a row click keeps ?beside= (${page.url().split('#')[1]})`);
ok(await page.locator('.chat-pane.beside').isVisible(), 'the beside pane is still there');
await page.locator('.chat-pane.beside .pane-close').click(); await page.waitForTimeout(1200);
ok(!/beside=/.test(page.url()) && await page.locator('.chat-pane.beside').count() === 0, '✕ closes it');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
