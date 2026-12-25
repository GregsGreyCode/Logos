// A reply that came from the web has "Sources (n) ›" under it, closed: opened, one link a row (the pages the agent read
// first), each opening in a new tab. A reply from no page has no line; an address that is not http(s) is never a link.
// Picture: $OUT/reply-sources.png.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await (await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 })).newPage();
const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.route('**/api/v2/me/prefs', (r) => r.fulfill({ json: {} }));
const WEB = 'The cheapest kettle is 20 pounds, at the shop.', PLAIN = 'Your next dentist visit is on Tuesday.';
const replies = [{ text: WEB, problems: [], sources: [
  { url: 'https://shop.example.org/kettles/a-very-long-address-that-goes-on-and-on-and-on-and-on-and-on-and-on-and-on', title: 'Shop kettles: every kettle we sell, with prices, sizes and colours, in one long list', kind: 'read' },
  { url: 'https://www.example.org/guide', title: '', kind: 'found' },
  { url: 'javascript:alert(1)', title: 'Bad', kind: 'found' }] }];
await page.route('**/api/v2/agents/gary/reply-notes', (r) => r.fulfill({ json: { replies } }));
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat/gary`); await page.waitForTimeout(2500);
await page.evaluate(([a, b]) => { window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: b }, '@gary-agent:test'); window.__mx.addEvent('!dm:test', { msgtype: 'm.text', body: a }, '@gary-agent:test'); }, [WEB, PLAIN]);
const line = page.locator('.mx-sources > summary');
await line.waitFor({ timeout: 8000 }).catch(() => {});
ok(await line.count() === 1 && (await line.textContent()) === 'Sources (2) ›', `the web reply has its line: ${await line.textContent().catch(() => 'nothing')}`);
ok(await page.locator('.msg.assistant', { hasText: 'kettle' }).locator('xpath=..').locator('.mx-sources').count() === 1, 'under that reply');
ok(await page.locator('.mx-sources').evaluate((d) => !d.open), 'closed until asked');
ok(await page.locator('.mx-think:not(.mx-sources)').count() === 0, 'and no other line (Show thinking is off, no tool problem)');
await line.tap(); await page.waitForTimeout(400);
const links = await page.locator('.mx-sources a').evaluateAll((as) => as.map((a) => [a.getAttribute('href'), a.target, a.rel, a.textContent]));
ok(links.length === 2 && links[0][0].startsWith('https://shop.example.org/') && links[1][0] === 'https://www.example.org/guide', `two links, the page read first (${links.map((l) => l[0].slice(0, 30))})`);
ok(links.every((l) => l[1] === '_blank' && /noopener/.test(l[2])), 'each opens in a new tab');
ok(links[1][3] === 'example.org', `a page with no title is named by its site (${links[1][3]})`);
const sites = await page.locator('.mx-source-site').allTextContents();
ok(sites.length === 1 && sites[0] === 'shop.example.org · read', `a titled link says its site, and that it was read; the site is not said twice (${sites.join(' | ')})`);
ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'a long title does not make the screen wider');
await page.screenshot({ path: `${OUT}/reply-sources.png` });
ok(errs.length === 0, `no page errors (${errs.join(' | ')})`);
await browser.close();
