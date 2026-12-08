import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push((e.stack || e.message).split('\n').slice(0, 2).join(' < ')));
const posts = []; page.on('request', (r) => { if (r.method() === 'POST' && r.url().includes('/notifications')) posts.push(`${new URL(r.url()).pathname} ${r.postData()}`); });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/noticeboard`); await page.waitForTimeout(2500);
const fresh = () => page.locator('.notifications .feed-item.fresh').count();
const n0 = await fresh();
ok(n0 >= 3, `starts with new items (${n0})`);
ok(!posts.some((p) => p.includes('/seen')), 'opening the tab no longer marks everything seen');
// UI review (28 Nov): no "Needs you" chip under the Needs you heading; titles may wrap to two lines; the bell's number matches
// the filled dots (what needs you and unread messages) and says what it counts; a new update has a ring instead.
const needsRows = page.locator('section[aria-label="Needs you"] .feed-item');
ok(await needsRows.count() >= 1 && await needsRows.locator('.feed-type.type-needs').count() === 0, 'no "Needs you" chip on rows under Needs you');
const wraps = await page.locator('.notifications .feed-title').evaluateAll((els) => els.map((el) => {
  const cs = getComputedStyle(el); return { ws: cs.whiteSpace, lines: Math.round(el.getBoundingClientRect().height / parseFloat(cs.lineHeight || 20)) }; }));
ok(wraps.every((w) => w.ws === 'normal') && wraps.every((w) => w.lines <= 2), `titles wrap, two lines at most (${JSON.stringify(wraps.map((w) => w.lines))})`);
const bell = page.locator('.tab-badge');
const filled = await page.locator('.notifications .feed-item.fresh').evaluateAll((els) => els.filter((el) => getComputedStyle(el.querySelector('.feed-dot')).backgroundColor !== 'rgba(0, 0, 0, 0)').length);
const waitingCards = await page.locator('section[aria-label="Needs you"] .cards > .card').count();
const notFresh = await needsRows.evaluateAll((els) => els.filter((el) => !el.classList.contains('fresh')).length);
ok(Number(await bell.innerText()) === filled + waitingCards + notFresh, `the bell (${await bell.innerText()}) matches the filled dots (${filled}) plus requests (${waitingCards + notFresh})`);
ok(/need|unread/.test(await bell.getAttribute('aria-label') || '') && (await bell.getAttribute('title')) === (await bell.getAttribute('aria-label')), `the bell says what it counts ("${await bell.getAttribute('aria-label')}")`);
await page.setViewportSize({ width: 390, height: 844 }); await page.waitForTimeout(300);
await page.screenshot({ path: process.argv[2] + '/nr-390.png' });
const brain = page.locator('.notifications .feed-item', { hasText: 'pages changed' }).first();
await brain.tap(); await page.waitForTimeout(400);
ok(await brain.getAttribute('aria-expanded') === 'true' && await brain.locator('.feed-go').isVisible(), 'a tap opens it, with an Open button');
ok(!(await brain.getAttribute('class')).includes('fresh') && await fresh() === n0 - 1, 'and it is no longer new');
ok(posts.some((p) => p.includes('/read') && p.includes('"ids":["brain:')), `read sent (${posts.at(-1)})`);
const msg = page.locator('.notifications .feed-item.kind-chat').first();
await msg.tap(); await page.waitForTimeout(500);
ok((await page.evaluate(() => window.__mx.receipts || [])).length === 1, 'a message tapped is marked read in Matrix too');
ok(await msg.locator('.feed-text').evaluate((el) => getComputedStyle(el).whiteSpace) === 'normal', 'its whole text shows');
await page.screenshot({ path: process.argv[2] + '/nr-open.png' });
await msg.tap(); await page.waitForTimeout(200);
ok(await msg.getAttribute('aria-expanded') === 'false', 'a second tap closes it');
await page.locator('.nb-more-btn').tap(); await page.waitForTimeout(200);       // under ⋯ (30 Nov)
await page.locator('.feed-allread').tap(); await page.waitForTimeout(500);
ok(posts.some((p) => p.includes('"all":true')), 'Mark all read');
// 8 Dec: Mark all read did not clear unread chat messages (they stayed new) nor the bell's number.
await page.waitForTimeout(1200);
const freshMsgs = await page.locator('.notifications .feed-item.kind-chat.fresh').count();
ok(freshMsgs === 0, `after Mark all read no message is still new (${freshMsgs})`);
const bellAfter = await page.locator('.tab-badge').count() ? Number(await page.locator('.tab-badge').innerText() || 0) : 0;
const needsLeft = await needsRows.count() + await page.locator('section[aria-label="Needs you"] .cards > .card').count();
ok(bellAfter <= needsLeft, `the bell (${bellAfter}) counts only what still needs you (${needsLeft})`);
ok((await page.evaluate(() => window.__mx.receipts || [])).length >= 2, 'the messages are marked read in Matrix too');
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await browser.close();
