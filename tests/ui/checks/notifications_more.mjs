// Notifications' ⋯ (Greg, 30 Nov): Mark all read and Notification settings in a small menu, at the right end of the
// first day's heading on a desktop and at the right of the top bar on a phone; no Mark all read in the band any more.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mobile, tag] of [[1440, 900, false, 'desk'], [412, 915, true, 'phone']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const posts = [];
  page.on('request', (r) => { if (r.method() === 'POST') posts.push(r.url() + ' ' + (r.postData() || '')); });
  await page.goto(`${base}/#/noticeboard`); await page.waitForTimeout(2200);
  const btn = page.locator('.nb-more-btn');
  ok(await btn.count() === 1 && await btn.isVisible(), `${tag}: one ⋯`);
  const b = await btn.boundingBox();
  if (mobile) {
    ok(await page.locator('.topbar .nb-more-btn').count() === 1, `${tag}: in the top bar`);
    const bell = await page.locator('.topbar-bell').boundingBox();
    ok(b.x + b.width <= bell.x + 1 && Math.abs((b.y + b.height / 2) - (bell.y + bell.height / 2)) < 4, `${tag}: just left of the bell, on its line`);
    ok(((await page.locator('.notifications > .page-band').boundingBox())?.height ?? 0) <= 1, `${tag}: no band under the top bar (only its title, for screen readers)`);
  } else {
    // At the right end of the first day's heading row, "Today" (Greg, 2 Dec; left of it on 30 Nov indented the heading),
    // not in the title band.
    const first = page.locator('.feed-days section').first();
    const today = await first.locator('h2.label').boundingBox(), feed = await first.locator('.feed').boundingBox();
    ok(await page.locator('.notifications > .page-band .nb-more-btn').count() === 0, `${tag}: not in the title band`);
    ok(await first.locator('.feed-day-head .nb-more-btn').count() === 1 && b.x > today.x + today.width && Math.abs((b.x + b.width) - (feed.x + feed.width)) < 12
      && Math.abs((b.y + b.height / 2) - (today.y + today.height / 2)) < 6,
      `${tag}: at the right end of "${await first.locator('h2.label').textContent()}"'s row, on its line`);
  }
  ok(!(await page.locator('.notifications > .page-band > .feed-allread').count()), `${tag}: no Mark all read in the band`);
  ok(await btn.getAttribute('aria-expanded') === 'false' && !(await page.locator('.nb-more-list').isVisible()), `${tag}: closed at first`);
  await btn.click(); await page.waitForTimeout(200);
  const items = await page.locator('.nb-more-list [role=menuitem]').allTextContents();
  ok(JSON.stringify(items) === JSON.stringify(['Mark all read', 'Notification settings']), `${tag}: Mark all read and Notification settings (${items})`);
  const list = await page.locator('.nb-more-list').boundingBox();
  ok(list.x >= 0 && list.x + list.width <= w + 1 && list.y >= b.y + b.height, `${tag}: the menu opens under ⋯, on screen`);
  ok(await page.locator('.nb-more-list a').getAttribute('href') === '#/settings/notifications', `${tag}: Notification settings goes to its page`);
  await page.screenshot({ path: `${process.argv[2]}/${mobile ? '' : 'desk/'}nb-more-${tag}.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(150);
  ok(!(await page.locator('.nb-more-list').isVisible()), `${tag}: Escape closes it`);
  await btn.click(); await page.waitForTimeout(150);
  await page.mouse.click(w / 2, hgt - 120); await page.waitForTimeout(150);
  ok(!(await page.locator('.nb-more-list').isVisible()), `${tag}: a click elsewhere closes it`);
  await btn.click(); await page.waitForTimeout(150);
  const allRead = page.locator('.nb-more-list .feed-allread');
  ok(!(await allRead.isDisabled()), `${tag}: Mark all read can be used while something is new`);
  // clicked where it shows, as a person would (nothing drawn over it)
  const ab = await allRead.boundingBox();
  ok(await page.evaluate(([x, y]) => !!document.elementFromPoint(x, y)?.closest('.feed-allread'), [ab.x + ab.width / 2, ab.y + ab.height / 2]), `${tag}: nothing covers Mark all read`);
  await page.mouse.click(ab.x + ab.width / 2, ab.y + ab.height / 2); await page.waitForTimeout(600);
  ok(posts.some((p) => p.includes('"all":true')), `${tag}: Mark all read marks all read`);
  ok(!(await page.locator('.nb-more-list').isVisible()), `${tag}: and the menu closes`);
  // Notification settings opens its page (Greg, 30 Nov: on a desktop the column beside the list covered the menu).
  await btn.click(); await page.waitForTimeout(200);
  const link = page.locator('.nb-more-list a', { hasText: 'Notification settings' });
  const lb = await link.boundingBox();
  ok(await page.evaluate(([x, y]) => !!document.elementFromPoint(x, y)?.closest('.nb-more-list a'), [lb.x + lb.width / 2, lb.y + lb.height / 2]), `${tag}: nothing covers Notification settings`);
  await page.mouse.click(lb.x + lb.width / 2, lb.y + lb.height / 2); await page.waitForTimeout(1200);
  ok(await page.evaluate(() => location.hash) === '#/settings/notifications', `${tag}: a click on Notification settings opens it (${await page.evaluate(() => location.hash)})`);
  // Leaving Notifications takes ⋯ out of the top bar.
  await page.goto(`${base}/#/calendar`); await page.waitForTimeout(1200);
  ok(await page.locator('.nb-more-btn').count() === 0, `${tag}: gone on another screen`);
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
