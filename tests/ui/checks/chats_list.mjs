import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
await page.addInitScript(() => { try { localStorage.setItem('fake.groups', '10'); } catch (e) {} });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/chat`); await page.waitForTimeout(2500);
const rows = () => page.locator('.void-groups a.void-group');
// 11 Dec: eight to a page with the shared pager (pager.js), centred under the list; it was "Show 4 more".
const pager = page.locator('.void-groups .pager');
ok(await rows().count() === 8 && await page.locator('.void-more').count() === 0 && /^1–8 of 12$/.test((await pager.locator('.pager-status').innerText()).trim()),
  `12 chats: the first 8, then "${await pager.locator('.pager-status').innerText().catch(() => '')}"`);
{ const off = await pager.evaluate((p) => { const a = p.getBoundingClientRect(), b = p.parentElement.getBoundingClientRect(), s = p.querySelector('.pager-status').getBoundingClientRect();
    return Math.abs((s.left + s.right) / 2 - (b.left + b.right) / 2); });
  ok(off <= 2, `the pager is centred under the chats (${off.toFixed(1)} px off)`); }
await pager.scrollIntoViewIfNeeded(); await page.waitForTimeout(200);
await page.screenshot({ path: process.argv[2] + '/chatlist-pager-phone.png' });
await pager.getByRole('button', { name: 'Next page' }).tap(); await page.waitForTimeout(400);
ok(await rows().count() === 4 && /^9–12 of 12$/.test((await pager.locator('.pager-status').innerText()).trim()) && await pager.getByRole('button', { name: 'Next page' }).isDisabled(),
  'Next page: the last 4, "9–12 of 12", no further');
// (unread chats come first now, so the agents' chats are on the second page)
ok(await page.locator('.void-group.with-pic .agent-mark').count() >= 1 && await page.locator('.void-avatar.group').count() >= 1, 'each chat has its picture (agent mark or group icon)');
await page.locator('.void-filters .chip', { hasText: 'Agents' }).tap(); await page.waitForTimeout(300);
ok(await rows().count() === 1 && (await rows().first().innerText()).includes("Gary's agent"), 'Agents: only agent chats');
await page.locator('.void-filters .chip', { hasText: 'Groups' }).tap(); await page.waitForTimeout(300);
ok(await rows().count() === 8, 'Groups: groups (first 8)');
await page.locator('.void-filters .chip', { hasText: 'All' }).tap(); await page.waitForTimeout(300);
await page.fill('.void-search', 'trip'); await page.waitForTimeout(400);
ok(await rows().count() === 4 && await page.evaluate(() => document.activeElement?.classList.contains('void-search')), `search finds the 4 trips and keeps typing in the box (${await rows().count()})`);
await page.screenshot({ path: process.argv[2] + '/chatlist-phone.png', fullPage: true });
await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(800);
await page.evaluate(() => { location.hash = '#/chat'; }); await page.waitForTimeout(1500);
ok(await rows().count() === 8, 'a fresh visit starts from All again');
ok(errs.length === 0, `no page errors ${errs.join('|')}`);
await browser.close();
