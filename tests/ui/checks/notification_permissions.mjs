// A change to what your agent may do, made by whoever manages Logos (4 Dec: "It should say something about
// permissions"): one notification for the save, in the Notifications screen, with what changed and a way to the
// Permissions page at that cell; and its kind in Settings › Notifications, Alert or Quiet, never Off. Phone and desktop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const ITEM = { id: 'permissions:1:0', kind: 'permissions', type: 'update', ts: Date.now() / 1000 - 60,
  title: "Robin changed what Gary's agent may do",
  text: 'Email › Read, from Read to No access. Email › Save drafts in the mailbox, from Suggest to No access. Calendar › Calendar events from email, from Suggest to No access. You can see it in Settings › Permissions.',
  link: '#/settings/permissions?cell=email.read&agent=gary' };

for (const [w, hgt, mobile, tag] of [[1440, 900, false, 'desk'], [412, 915, true, 'phone']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route(/\/api\/v2\/notifications(\?.*)?$/, async (route) => {
    const r = await route.fetch(); const d = await r.json();
    await route.fulfill({ response: r, json: { ...d, items: [ITEM, ...(d.items || [])] } });
  });
  await page.goto(`${base}/#/noticeboard`); await page.waitForTimeout(2200);
  const row = page.locator('.feed-item.kind-permissions');
  ok(await row.count() === 1 && await row.isVisible(), `${tag}: one notification for the save`);
  ok((await row.locator('.feed-title').textContent()) === ITEM.title, `${tag}: it says who changed what of which agent ("${await row.locator('.feed-title').textContent()}")`);
  await row.click(); await page.waitForTimeout(250);
  const text = await row.locator('.feed-text').innerText();
  ok(text.includes('Email › Read, from Read to No access.') && text.includes('Settings › Permissions'), `${tag}: opened, what changed from what to what, and where to see it`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${tag}: nothing sideways`);
  const go = row.locator('a.feed-go');
  ok(await go.isVisible() && (await go.getAttribute('href')) === ITEM.link, `${tag}: Open leads to Permissions at that cell`);
  await page.screenshot({ path: `${process.argv[2]}/${mobile ? '' : 'desk/'}notification-permissions-${tag}.png` });
  await go.click(); await page.waitForTimeout(2200);
  ok(await page.evaluate(() => location.hash.startsWith('#/settings/permissions')) && await page.locator('.perm-cell, .perm-value').count() > 0, `${tag}: the Permissions page opens`);
  ok(await page.locator('[data-ability="email.read"]').first().isVisible(), `${tag}: with Email open, at Read`);
  // Its kind in Settings › Notifications: Alert by default, Quiet allowed, no Off, and why.
  await page.goto(`${base}/#/settings/notifications`); await page.waitForTimeout(2000);
  ok(/your agents/.test(await page.locator('.notify-always-row').innerText()), `${tag}: it is in the one "Always on" line`);
  await page.locator('.st-fold', { hasText: 'More kinds' }).click(); await page.waitForTimeout(200);
  const kind = page.locator('.notify-kind[data-kind="permissions"]');
  ok(await kind.count() === 1 && (await kind.locator('.st-title').textContent()) === 'Changes to your agents', `${tag}: listed with the other kinds`);
  ok((await kind.innerText()).includes('Cannot be turned off') && await kind.locator('.st-keep').isVisible(), `${tag}: cannot be turned off, and says why`);
  if (mobile) {
    ok(await kind.locator('.st-pick').getAttribute('data-value') === 'alert', `${tag}: Alert by default`);
    await kind.locator('.st-pick').tap(); await page.waitForTimeout(300);
    const opts = await page.locator('.pick-panel .st-option strong').allTextContents();
    ok(JSON.stringify(opts) === '["Alert","Quiet"]', `${tag}: Alert or Quiet (${opts})`);
  } else {
    const opts = await kind.locator('select option').allTextContents();
    ok(JSON.stringify(opts) === '["Alert","Quiet"]' && await kind.locator('select').inputValue() === 'alert', `${tag}: Alert by default, Alert or Quiet (${opts})`);
  }
  ok(!errs.length, `${tag}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
