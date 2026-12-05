// Your account at the top right on a desktop (30 Nov): your initial opens a small menu with Settings and Sign out;
// the side menu no longer ends with your name and Sign out. A phone keeps its initial in the bottom bar.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt] of [[1440, 900], [1024, 768]]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt } });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${base}/#/home`); await page.waitForTimeout(2000);
  const btn = page.locator('#acct-btn-desk');
  const b = await btn.boundingBox();
  ok(b && b.x + b.width > w - 70 && b.y < 30, `${w}: your initial at the top right (${b && Math.round(b.x)},${b && Math.round(b.y)})`);
  ok((await btn.getAttribute('aria-label')).startsWith('Your account ('), `${w}: it says whose account`);
  ok(!(await page.locator('.nav .logout-btn, .nav .who').count()), `${w}: no name or Sign out at the foot of the side menu`);
  ok(!(await page.locator('#acct-btn').isVisible()), `${w}: no bottom-bar initial`);
  await btn.click(); await page.waitForTimeout(300);
  const sheet = page.locator('#acct-sheet');
  ok(await sheet.isVisible() && (await btn.getAttribute('aria-expanded')) === 'true', `${w}: a click opens the account menu`);
  const sb = await sheet.boundingBox();
  ok(sb.x + sb.width <= w && sb.x > w / 2 && sb.y > b.y + b.height - 4 && sb.y < 120 && sb.width < 340, `${w}: a small menu under it (${Math.round(sb.x)},${Math.round(sb.y)} ${Math.round(sb.width)}px)`);
  const rows = (await sheet.locator('.sheet-row').evaluateAll((rs) => rs.filter((r) => getComputedStyle(r).display !== 'none').map((r) => r.textContent.trim())));
  ok(rows.includes('Settings') && rows[rows.length - 1] === 'Sign out', `${w}: Settings and Sign out in it (${rows})`);
  if (w === 1440) await page.screenshot({ path: `${process.argv[2]}/desk/account-menu.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  ok(!(await sheet.isVisible()), `${w}: Escape closes it`);
  await btn.click(); await page.waitForTimeout(200);
  await page.mouse.click(w / 2, hgt / 2); await page.waitForTimeout(200);
  ok(!(await sheet.isVisible()), `${w}: a click elsewhere closes it`);
  // It does not sit over what each screen has at the end of its title band.
  for (const hash of ['#/home', '#/chat', '#/chat/gary', '#/noticeboard', '#/noticeboard/log', '#/calendar', '#/lists', '#/brain', '#/agents',
    '#/settings', '#/settings/appearance', '#/people', '#/models', '#/advisor', '#/updates']) {
    await page.goto(`${base}/${hash}`); await page.waitForTimeout(1500);
    const hit = await page.evaluate(() => {
      const r = document.getElementById('acct-btn-desk').getBoundingClientRect();
      const under = [...document.querySelectorAll('#view a, #view button, #view input, #view select, #view summary, #view [role=button]')].filter((e) => {
        const q = e.getBoundingClientRect();
        return q.width && q.height && q.left < r.right && q.right > r.left && q.top < r.bottom && q.bottom > r.top;
      });
      const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return { under: under.map((e) => e.className || e.tagName).join(', '), seen: !!top && !!top.closest('#acct-btn-desk') };
    });
    ok(!hit.under, `${w} ${hash}: nothing under the initial ${hit.under}`);
    ok(hit.seen, `${w} ${hash}: the initial is on top`);
    if (w === 1440) await page.screenshot({ path: `${process.argv[2]}/desk/account-${hash.replace(/[#/]+/g, '-').replace(/^-|-$/g, '')}.png` });
  }
  // Sign out works from it as before (the same button and handler).
  let out = false;
  await page.route('**/auth/logout', (r) => { out = true; r.fulfill({ json: { ok: true } }); });
  await page.goto(`${base}/#/home`); await page.waitForTimeout(1500);
  await btn.click(); await page.waitForTimeout(200);
  await page.locator('#acct-sheet .logout-btn').click(); await page.waitForTimeout(400);
  await page.locator('.ask-layer button[type=submit], dialog[open] button[type=submit]').first().click(); await page.waitForTimeout(800);   // "Sign out of Logos?" (4 Dec)
  ok(out, `${w}: Sign out signs out`);
  ok(errs.length === 0, `${w}: no page errors ${errs.join(' | ')}`);
  await page.close();
}

// A phone: unchanged, the initial in the bottom bar opens the panel from the bottom.
const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
const page = await ctx.newPage();
await page.goto(`${base}/#/home`); await page.waitForTimeout(2000);
ok(!(await page.locator('#acct-btn-desk').isVisible()), 'phone: no initial at the top right');
ok(await page.locator('.tabbar #acct-btn').isVisible(), 'phone: the initial in the bottom bar');
await page.locator('#acct-btn').tap(); await page.waitForTimeout(500);
const sb = await page.locator('#acct-sheet').boundingBox();
ok(sb && sb.x === 0 && Math.round(sb.y + sb.height) === 915 && sb.width === 412, `phone: the panel from the bottom, full width (${sb && [sb.x, sb.y, sb.width, sb.height].map(Math.round)})`);
await page.screenshot({ path: `${process.argv[2]}/account-phone.png` });
await ctx.close();
await browser.close();
