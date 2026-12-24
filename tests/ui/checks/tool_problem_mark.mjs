// A reply of which a tool did not work says so under it ("1 tool problem ›"), with Show thinking off: opened, it names the
// tool and shows the reply's steps. A reply whose tools worked has no line. Picture: $OUT/tool-problem.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await (await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 })).newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.route('**/api/v2/me/prefs', (r) => r.fulfill({ json: {} }));
const BAD = 'I could not find a whisky by that name.   It may be misheard.', GOOD = 'Your next dentist visit is on Tuesday.';
let replies = [], asked = 0;
await page.route('**/api/v2/agents/gary/tool-problems', (r) => { asked++; r.fulfill({ json: { replies } }); });
await page.route('**/api/v2/agents/gary/steps?*', (r) => r.fulfill({ json: { tools: ['mcp__logos_web__search_web'], steps: [{ reasoning: 'Searching.',
  calls: [{ name: 'mcp__logos_web__search_web', args: '{"query":"a whisky"}', result: '{"warning":"Not one of these results has any word of the search in it."}' }] }] } }));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(2500);
await page.evaluate(([bad, good]) => { window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: good }, '@gary-agent:test'); window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: bad }, '@gary-agent:test'); }, [BAD, GOOD]);
await page.waitForTimeout(800);
ok(asked >= 1, `the chat asked which replies had a tool problem (${asked} times)`);
ok(await page.locator('.mx-think').count() === 0, 'no reply has a line while none had a problem (Show thinking is off)');

// The agent finishes a turn whose search came back with a warning: the chat asks again and marks that reply.
replies = [{ text: BAD.split(/\s+/).join(' ').slice(0, 120), problems: [{ tool: 'mcp__logos_web__search_web', kind: 'warning', times: 1 }, { tool: 'read_page', kind: 'failed', times: 3 }] }];
await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'And the other one?' }, '@gary:test'));
await page.waitForTimeout(1200);
await page.evaluate(() => window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: 'That one I found.' }, '@gary-agent:test'));
const line = page.locator('.mx-think.mx-problem > summary');
await line.waitFor({ timeout: 8000 }).catch(() => {});
ok(await line.count() === 1 && (await line.textContent()) === '2 tool problems ›', `the reply says so: ${await line.textContent().catch(() => 'nothing')}`);
ok(await page.locator('.msg.assistant', { hasText: 'whisky' }).locator('xpath=..').locator('.mx-problem').count() === 1
  && await page.locator('.mx-think').count() === 1, 'under that reply only');
await line.tap(); await page.waitForTimeout(600);
const words = await page.locator('.mx-problem-tools').textContent();
ok(words === 'search_web: a warning · read_page: failed 3 times', `opened, it names the tools (${words})`);
ok(await page.locator('.mx-problem .steps .call-name').first().textContent() === 'mcp__logos_web__search_web', 'and shows the reply\'s steps');
const wide = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
ok(wide, 'nothing wider than the screen');
await page.screenshot({ path: `${OUT}/tool-problem.png` });
ok(errs.length === 0, `no page errors (${errs.join(' | ')})`);
await browser.close();
