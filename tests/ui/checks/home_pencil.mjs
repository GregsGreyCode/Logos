// Edit Home's place (Greg, 28 Nov: "the edit pen should maybe be in a better position"): a pencil and the word Edit at the
// right of Home's title band, as the other screens keep their actions there. While arranging, Done in the same place, with
// Tidy up and Reset layout beside it on a desktop. On a phone (Greg, 29 Nov: awkward at the top right) Edit Home is centred
// at the foot of Home, under the last widget; while arranging, Done at the top and the bar at the bottom is one big Done.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
for (const [w, hgt, mob, name] of [[390, 844, true, 'phone'], [412, 915, true, 'phone412'], [900, 1000, false, 'tablet'], [1440, 900, false, 'desk'], [1920, 1080, false, 'wide']]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob, deviceScaleFactor: 2 });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/me', async (route) => { const r = await route.fetch(); const d = await r.json(); d.prefs.tips_seen = ['home', 'agents', 'chat', 'notifications', 'routines']; await route.fulfill({ json: d }); });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/home`); await page.waitForTimeout(2200);
  const btn = page.locator('.home-edit-link');
  if (mob) {
    const foot = page.locator('.home-edit-foot');
    ok(await foot.count() === 1 && await foot.isVisible() && !(await btn.isVisible()) && await page.locator('.topbar .home-edit-link, .topbar .home-edit-foot').count() === 0,
      `${name}: one Edit, at the foot of Home (not at the top, not in the top bar)`);
    ok(/Edit Home/.test(await foot.innerText()) && await foot.locator('.icon').count() === 1, `${name}: a pencil and the words Edit Home`);
    const date = await page.locator('.home-head .home-date').boundingBox();
    ok(!date || date.width <= 2, `${name}: the date is not shown twice (it is in the top bar)`);
    const first = await page.$$eval('.home-widgets > .home-widget', (els) => Math.min(...els.filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect().top)));
    ok(first < 90, `${name}: the widgets start at the top, no empty row for Edit above them (${Math.round(first)})`);
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await page.waitForTimeout(300);
    const f = await foot.boundingBox(), ask = await page.locator('.home-ask').boundingBox();
    const last = await page.$$eval('.home-widgets > .home-widget', (els) => Math.max(...els.filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect().bottom)));
    ok(f && Math.abs(f.x + f.width / 2 - w / 2) <= 3 && f.y >= last - 1 && f.y + f.height <= ask.y + 1 && f.height >= 36,
      `${name}: centred under the last widget, above the Ask box, big enough to tap (${Math.round(f.x + f.width / 2)} of ${w})`);
    await page.screenshot({ path: `${process.argv[2]}/pencil-${name}.png` });
    await foot.click(); await page.waitForTimeout(500);
    ok(await page.locator('.home-widgets.editing').count() === 1 && !(await foot.isVisible()), `${name}: it starts arranging, and goes while you do`);
    await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(200);
    const d = await btn.boundingBox();
    ok((await btn.innerText()) === 'Done' && await btn.isVisible() && d.y < 150, `${name}: Done at the top while arranging`);
    const done = page.locator('.home-ask .ask-done');
    const bd = await done.boundingBox();
    ok(await done.isVisible() && bd.y + bd.height <= hgt && bd.y > hgt * 0.6 && bd.width > w - 60, `${name}: the bar at the bottom is one big Done (${Math.round(bd.y)} of ${hgt})`);
    ok(!(await page.locator('.home-ask textarea').isVisible()), `${name}: while arranging, the ask box is out of the way`);
    await page.screenshot({ path: `${process.argv[2]}/pencil-${name}-done.png` });
    await done.click(); await page.waitForTimeout(300);
    ok(await page.locator('.home-widgets.editing').count() === 0 && await page.locator('.home-ask textarea').isVisible() && await foot.isVisible() && !(await btn.isVisible()),
      `${name}: the bottom Done ends it; the ask box and Edit Home are back`);
    ok(errs.length === 0, `${name}: no page errors ${errs.join('|')}`);
    await page.close();
    continue;
  }
  ok(await btn.count() === 1 && await page.locator('.topbar .home-edit-link').count() === 0, `${name}: one Edit, not in the top bar`);
  ok(/Edit/.test(await btn.innerText()) && await btn.locator('.icon').count() === 1, `${name}: a pencil and the word Edit`);
  const b = await btn.boundingBox();
  const firstWidget = await page.$$eval('.home-widgets > .home-widget', (els) => Math.min(...els.filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect().top)));
  const right = await page.$$eval('.home-widgets > .home-widget', (els) => Math.max(...els.filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect().right)));
  // From 30 Nov your initial sits at the very top right of a desktop; Edit is just left of it.
  const acct = await page.locator('#acct-btn-desk').boundingBox();
  const end = acct ? acct.x : right;
  ok(b && b.y >= 0 && b.y + b.height <= firstWidget + 2 && b.x + b.width <= end && b.x + b.width >= end - 96, `${name}: at the top right of Home, above the widgets, just left of your initial (${Math.round(b.x + b.width)} / ${Math.round(end)})`);
  if (!mob) ok(b.y < 60, `${name}: in the title band`);
  else {
    const date = await page.locator('.home-head .home-date').boundingBox();
    ok(!date || date.width <= 2, `${name}: the date is not shown twice (it is in the top bar)`);
    ok(b.y < 150 && b.height >= 32, `${name}: in view without scrolling, big enough to tap (${Math.round(b.height)} px)`);
  }
  await page.screenshot({ path: `${process.argv[2]}/pencil-${name}.png` });
  await btn.click(); await page.waitForTimeout(500);
  ok((await btn.innerText()) === 'Done' && await page.locator('.home-widgets.editing').count() === 1, `${name}: it starts arranging and says Done`);
  const d = await btn.boundingBox();
  ok(Math.abs(d.x + d.width - (b.x + b.width)) <= 2 && Math.abs(d.y + d.height / 2 - (b.y + b.height / 2)) <= 2, `${name}: Done is in the same place as Edit`);
  const tidy = page.locator('.home-tidy'), reset = page.locator('.home-reset');
  if (w >= 1100) {
    const t = await tidy.boundingBox(), r = await reset.boundingBox();
    ok(await tidy.isVisible() && await reset.isVisible() && t.x < d.x && r.x < d.x && Math.abs(t.y + t.height / 2 - (d.y + d.height / 2)) < 6,
      `${name}: Tidy up and Reset layout beside Done, in the band`);
    ok(await page.locator('.home-tray .home-tidy').count() === 0, `${name}: and no longer in the Add tray`);
  } else ok(!(await tidy.isVisible()) && !(await reset.isVisible()), `${name}: no Tidy up or Reset layout without the desktop grid`);
  if (mob) {
    // The bar at the bottom of the screen is one big Done too, always in view (Greg, 23 Nov)
    const done = page.locator('.home-ask .ask-done');
    const bd = await done.boundingBox();
    ok(await done.isVisible() && bd.y + bd.height <= hgt && bd.y > hgt * 0.6 && bd.width > w - 60, `${name}: the bar at the bottom is one big Done (${Math.round(bd.y)} of ${hgt})`);
    ok(!(await page.locator('.home-ask textarea').isVisible()), `${name}: while arranging, the ask box is out of the way`);
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await page.waitForTimeout(300);
    ok(await done.isVisible() && (await done.boundingBox()).y + bd.height <= hgt, `${name}: and still in view at the bottom of the page`);
    await page.screenshot({ path: `${process.argv[2]}/pencil-${name}-done-bottom.png` });
    await done.click(); await page.waitForTimeout(300);
    ok(await page.locator('.home-widgets.editing').count() === 0 && await page.locator('.home-ask textarea').isVisible(), `${name}: the bottom Done ends it, and the ask box is back`);
    await page.evaluate(() => window.scrollTo(0, 0)); await btn.click(); await page.waitForTimeout(300);
  } else {
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await page.waitForTimeout(300);
    const s = await btn.boundingBox();
    ok(s && s.y >= 0 && s.y + s.height <= hgt, `${name}: Done stays in view as you scroll (${Math.round(s.y)})`);
    await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(200);
  }
  await page.screenshot({ path: `${process.argv[2]}/pencil-${name}-done.png` });
  await btn.click(); await page.waitForTimeout(300);
  ok(await page.locator('.home-widgets.editing').count() === 0 && /Edit/.test(await btn.innerText()), `${name}: Done ends it, and Edit is back`);
  ok(errs.length === 0, `${name}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
