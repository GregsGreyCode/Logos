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
    // Ask is a widget now (2 Dec), the last one by default: Edit Home is under it
    const f = await foot.boundingBox(), ask = await page.locator('.home-widget[data-widget="ask"]').boundingBox();
    const last = await page.$$eval('.home-widgets > .home-widget', (els) => Math.max(...els.filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect().bottom)));
    ok(f && Math.abs(f.x + f.width / 2 - w / 2) <= 3 && f.y >= last - 1 && f.y >= ask.y + ask.height - 1 && f.height >= 36,
      `${name}: centred under the last widget (Ask), big enough to tap (${Math.round(f.x + f.width / 2)} of ${w})`);
    await page.screenshot({ path: `${process.argv[2]}/pencil-${name}.png` });
    await foot.click(); await page.waitForTimeout(500);
    ok(await page.locator('.home-widgets.editing').count() === 1 && !(await foot.isVisible()), `${name}: it starts arranging, and goes while you do`);
    // Done only at the top (Greg, 2 Dec: "the done button to the top"), in reach without scrolling back up: Edit Home was
    // pressed at the foot of Home, and Done is still in view
    const d0 = await btn.boundingBox();
    ok((await btn.innerText()) === 'Done' && await btn.isVisible() && d0.y >= 50 && d0.y + d0.height <= 200, `${name}: Done at the top, in view from the foot of Home (${Math.round(d0.y)})`);
    ok(await page.locator('.home-done-bar, .ask-done').count() === 0, `${name}: no Done bar at the bottom any more`);
    ok(await page.$eval('form.home-ask', (f) => f.inert), `${name}: while arranging, the Ask widget is only a preview (nothing to type in)`);
    await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(200);
    const d = await btn.boundingBox();
    ok(d.y < 150, `${name}: Done at the top while arranging`);
    // The Add row at the top, under the header, above the widgets (Greg, 2 Dec)
    const tray = await page.locator('.home-tray').boundingBox();
    const firstW = await page.$$eval('.home-widgets > .home-widget', (els) => Math.min(...els.filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect().top)));
    ok(await page.locator('.home-tray').isVisible() && tray.y > d.y && tray.y + tray.height <= firstW + 1 && tray.y < hgt / 3, `${name}: the Add row at the top, above the widgets (${Math.round(tray.y)})`);
    await page.screenshot({ path: `${process.argv[2]}/pencil-${name}-done.png` });
    // Done from further down: Home packs up and goes back to its top
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await page.waitForTimeout(300);
    await btn.click(); await page.waitForTimeout(1200);
    ok(await page.locator('.home-widgets.editing').count() === 0 && await page.locator('.home-ask textarea').isVisible() && await foot.isVisible() && !(await btn.isVisible()),
      `${name}: Done ends it; the ask box and Edit Home are back`);
    ok(await page.evaluate(() => window.scrollY) === 0, `${name}: and Home is back at its top (${await page.evaluate(() => window.scrollY)})`);
    const gaps = await page.$$eval('.home-widgets > .home-widget', (els) => { const v = els.filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect()).sort((a, b) => a.top - b.top);
      return Math.max(0, ...v.slice(1).map((r, i) => r.top - v[i].bottom)); });
    ok(gaps <= 30 && !(await page.locator('.home-tray').isVisible()), `${name}: packed up, nothing left where the edit things were (largest gap ${Math.round(gaps)})`);
    ok(!(await page.$eval('form.home-ask', (f) => f.inert)), `${name}: the Ask box can be typed in again`);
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
  {
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await page.waitForTimeout(300);
    const s = await btn.boundingBox();
    ok(s && s.y >= 0 && s.y + s.height <= hgt, `${name}: Done stays in view as you scroll (${Math.round(s.y)})`);
    await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(200);
  }
  // The Add row at the top, under the title band, above the widgets (Greg, 2 Dec); no Done bar at the bottom
  const tray = await page.locator('.home-tray').boundingBox();
  ok(await page.locator('.home-tray').isVisible() && tray.y >= d.y + d.height - 1 && tray.y + tray.height <= firstWidget + 70, `${name}: the Add row at the top, above the widgets (${Math.round(tray.y)})`);
  ok(await page.locator('.home-done-bar, .ask-done').count() === 0, `${name}: Done only at the top`);
  await page.screenshot({ path: `${process.argv[2]}/pencil-${name}-done.png` });
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight)); await page.waitForTimeout(300);
  await btn.click(); await page.waitForTimeout(1200);
  ok(await page.evaluate(() => window.scrollY) === 0, `${name}: Done goes back to the top of Home (${await page.evaluate(() => window.scrollY)})`);
  ok(await page.locator('.home-widgets.editing').count() === 0 && /Edit/.test(await btn.innerText()), `${name}: Done ends it, and Edit is back`);
  ok(errs.length === 0, `${name}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
