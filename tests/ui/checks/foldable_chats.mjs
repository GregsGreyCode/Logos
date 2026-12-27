// The chats list on an unfolded phone (27 Dec: "the threads are not accessible with a swipe from the right or a button"): a button
// in the header, in the main conversation as in a thread, and a swipe left; a tap beside or a swipe right puts it away. On a phone the swipe too.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const base = `http://127.0.0.1:${process.env.PORT || 8779}/`;
async function swipe(page, x1, x2, y) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: x1, y }] });
  for (let i = 1; i <= 8; i++) await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: x1 + ((x2 - x1) * i) / 8, y }] });
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  await page.waitForTimeout(800);
}
const shown = (page) => page.evaluate(() => { const s = document.querySelector('#chat-side'); const r = s && s.getBoundingClientRect(); return !!r && r.width > 100 && r.left < innerWidth - 50 && getComputedStyle(s).display !== 'none' && getComputedStyle(s).visibility !== 'hidden' && r.top < innerHeight - 50; });
await Promise.all([[840, 904, 'fold'], [904, 840, 'fold turned'], [412, 915, 'phone'], [1440, 900, 'desktop']].map(async ([w, hgt, name]) => {
  const page = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: w < 1100, hasTouch: true });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${base}#/chat/gary`);
  await page.waitForSelector(w >= 1100 ? '#rooms-rail .conv-link' : '#chat-side .conv-link', { state: 'attached', timeout: 60000 });      // the chat is in, its list drawn
  await page.waitForTimeout(2000);
  for (let i = 0; i < 40 && w < 1100 && await shown(page); i++) await page.waitForTimeout(200);      // it shows for a moment first, longer on a busy machine
  const btn = page.locator('.chat-head .side-reopen');
  if (w >= 1100) { ok(!(await btn.isVisible()), `${name}: no button of its own (the column is there)`); await page.close(); return; }
  ok(!(await shown(page)), `${name}: (set-up) the list is away`);
  if (w >= 600) {
    const b = await btn.boundingBox();
    ok(await btn.isVisible() && b.width >= 44 && b.height >= 44, `${name}: a button for the chats in the header`);
    await btn.click(); await page.waitForTimeout(700);
    ok(await shown(page) && await page.locator('#chat-side .conv-link').count() > 0, `${name}: it opens the list, with the conversations`);
    await page.screenshot({ path: `${process.argv[2]}/fold-chats-${w}.png` });
    await page.mouse.click(150, hgt / 2); await page.waitForTimeout(800);
    ok(!(await shown(page)), `${name}: a tap beside it puts it away`);
  } else ok(!(await btn.isVisible()), `${name}: no such button (the row of chats has ☰)`);
  await swipe(page, w - 60, w - 260, hgt / 2);
  ok(await shown(page), `${name}: a swipe left brings the list in`);
  const s = await page.locator('#chat-side').boundingBox();
  await swipe(page, s.x + 60, s.x + 220, s.y + s.height - 30);
  ok(!(await shown(page)), `${name}: a swipe right on it puts it away`);
  ok(/#\/chat\/gary$/.test(page.url()), `${name}: still in the same chat`);
  if (w >= 600) {
    await page.evaluate(() => { location.hash = '#/chat/gary/thread/new'; }); await page.waitForTimeout(3500);
    ok(await btn.isVisible() && !(await shown(page)), `${name}: in another conversation the button is there, and the list does not open by itself`);
  }
  ok(errs.length === 0, `${name}: no page errors ${errs.join('|')}`);
  await page.close();
}));
await browser.close();
