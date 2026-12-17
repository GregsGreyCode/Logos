// A day's card over the month (2 Dec: no Week, Day or Open day; "everything from the month"). Desktop: a click
// on a day opens a 380 px card beside it, growing out of it, the month blurred behind; ‹ › step the day without
// closing (across a month's end too); Escape closes it, the focus back on the day; Tab stays inside. The arrow keys
// go from day to day in the month (into the next month too), Enter opens the day. Reduced motion: a fade only.
// Phone: the sheet from the bottom, the month blurred behind, a sideways swipe steps the day. Old Week and Day
// addresses land on the month. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
import { withPrefs } from '../prefs.mjs';
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const OUT = process.argv[2] || '.';
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const pad = (n) => String(n).padStart(2, '0');
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const plus = (k, n) => { const d = new Date(`${k}T12:00:00`); d.setDate(d.getDate() + n); return iso(d); };
const now = new Date(), today = iso(now);
const lastOfMonth = iso(new Date(now.getFullYear(), now.getMonth() + 1, 0));
const head = (page) => page.locator('.cal-day-popup h2').innerText().catch(() => '');
const focused = (page) => page.evaluate(() => document.activeElement && document.activeElement.dataset.day);
// The card's grow-in: whether its animation moves (scale) or only fades.
const grows = (page) => page.evaluate(() => document.getAnimations().filter((a) => a.effect && a.effect.target && a.effect.target.classList.contains('cal-daycard'))
  .map((a) => a.effect.getKeyframes().some((k) => k.transform && k.transform !== 'none')));

// ── Desktop ──
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/calendar/month/${today}`); await page.waitForTimeout(1300);
  const cell = page.locator(`.cal-day[data-day="${today}"]`);
  await cell.locator('.cal-num').click();
  const anim = await grows(page);
  await page.waitForTimeout(350);
  const card = page.locator('.cal-daycard');
  ok(await card.isVisible() && /^Today/.test(await head(page)), `desktop: a click on today opens its card (${await head(page)})`);
  ok(anim.length === 1 && anim[0] === true, `desktop: it grows out of the day (${JSON.stringify(anim)})`);
  const blur = await page.evaluate(() => getComputedStyle(document.querySelector('.cal-blur > .ask-scrim')).backdropFilter);
  ok(/blur/.test(blur), `desktop: the month behind is blurred (${blur})`);
  const t = await card.innerText();
  ok(/Call Jo/.test(t) && /Rubbish bins/.test(t) && await card.locator('.cal-card-add').isVisible(), 'desktop: the card has the day\'s events and Add');
  ok(await card.locator('.cal-card-free').isHidden(), 'desktop: no Keep free while the energy budget is off');
  await page.screenshot({ path: `${OUT}/desk/calendar-day-card.png` });
  // Tab stays inside it.
  for (let i = 0; i < 12; i++) await page.keyboard.press('Tab');
  ok(await page.evaluate(() => !!document.activeElement.closest('.cal-daycard')), 'desktop: Tab stays inside the card');
  // ‹ › step the day, the card staying open; the month behind follows.
  const title0 = await page.locator('.cal-title').textContent();
  await card.locator('.cal-card-step[data-step="1"]').click(); await page.waitForTimeout(250);
  const tomorrow = plus(today, 1);
  ok(await card.isVisible() && (await head(page)).includes(String(Number(tomorrow.slice(8)))) && await page.locator(`.cal-day.picked[data-day="${tomorrow}"]`).count() === 1,
    `desktop: › goes to the next day, the card open (${await head(page)})`);
  await card.locator('.cal-card-step[data-step="-1"]').click(); await page.waitForTimeout(250);
  ok(/^Today/.test(await head(page)), 'desktop: ‹ comes back');
  await page.keyboard.press('Escape'); await page.waitForTimeout(250);
  ok(await page.locator('.cal-day-popup').count() === 0 && await focused(page) === today, 'desktop: Escape closes it, the focus back on the day');
  // Across a month's end: the month behind moves on, the card stays.
  await page.locator(`.cal-day[data-day="${lastOfMonth}"] .cal-num`).click(); await page.waitForTimeout(350);
  await card.locator('.cal-card-step[data-step="1"]').click(); await page.waitForTimeout(400);
  const first = plus(lastOfMonth, 1);
  ok(await card.isVisible() && (await head(page)).includes('1') && (await page.locator('.cal-title').textContent()) !== title0
    && (await page.evaluate(() => location.hash)) === `#/calendar/month/${first}`, `desktop: › past the month's end goes to the next month (${await page.locator('.cal-title').textContent()})`);
  ok(await card.locator('.cal-popup-list .loading').count() === 0, 'desktop: the next month\'s day is drawn, not waiting');
  // A click outside closes it; the focus goes to the day it showed last.
  await page.mouse.click(1430, 890); await page.waitForTimeout(250);
  ok(await page.locator('.cal-day-popup').count() === 0 && await focused(page) === first, `desktop: a click outside closes it, the focus on ${first} (${await focused(page)})`);
  // The arrow keys move from day to day; down off the grid goes to the next month; Enter opens the day.
  await page.goto(`${BASE}/#/calendar/month/${today}`); await page.waitForTimeout(800);
  await cell.focus();
  await page.keyboard.press('ArrowRight'); ok(await focused(page) === plus(today, 1), 'keyboard: → is the next day');
  await page.keyboard.press('ArrowLeft'); ok(await focused(page) === today, 'keyboard: ← the day before');
  await page.keyboard.press('ArrowDown'); ok(await focused(page) === plus(today, 7), 'keyboard: ↓ a week on');
  await page.keyboard.press('ArrowUp'); ok(await focused(page) === today, 'keyboard: ↑ a week back');
  const t1 = await page.locator('.cal-title').textContent();
  for (let i = 0; i < 7; i++) { await page.keyboard.press('ArrowDown'); await page.waitForTimeout(120); }
  ok(await focused(page) === plus(today, 49) && (await page.locator('.cal-title').textContent()) !== t1, `keyboard: ↓ off the grid goes on to the next month, the focus on ${plus(today, 49)} (${await focused(page)})`);
  await page.keyboard.press('Enter'); await page.waitForTimeout(350);
  ok(await page.locator('.cal-daycard').isVisible() && (await head(page)).includes(String(Number(plus(today, 49).slice(8)))), 'keyboard: Enter opens the day');
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  ok(await focused(page) === plus(today, 49), 'keyboard: and Escape puts the focus back on it');
  // Old addresses: Week is the month; Day is the month with that day's card.
  await page.goto(`${BASE}/#/calendar/week/${today}`); await page.waitForTimeout(800);
  ok((await page.evaluate(() => location.hash)) === `#/calendar/month/${today}` && await page.locator('.cal-month').isVisible() && await page.locator('.cal-day-popup').count() === 0, 'an old Week address lands on the month');
  await page.goto(`${BASE}/#/calendar/day/${tomorrow}`); await page.waitForTimeout(900);
  ok((await page.evaluate(() => location.hash)) === `#/calendar/month/${tomorrow}` && await page.locator('.cal-daycard').isVisible(), 'an old Day address lands on the month, that day open');
  ok(!errs.length, `desktop: no page errors (${errs.join('; ')})`);
  await ctx.close();
}

// ── Animations off: a fade only ──
{
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
  await withPrefs(ctx, { animations: 'off' });
  const page = await ctx.newPage();
  await page.goto(`${BASE}/#/calendar/month/${today}`); await page.waitForTimeout(1200);
  await page.locator(`.cal-day[data-day="${today}"] .cal-num`).click();
  const anim = await grows(page);
  ok(anim.length === 1 && anim[0] === false, `Animations off: the card fades in, without growing (${JSON.stringify(anim)})`);
  await ctx.close();
}

// ── Phone: the sheet, blurred behind; a swipe steps the day ──
{
  const ctx = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/calendar/month/${today}`); await page.waitForTimeout(1300);
  await page.locator(`.cal-day[data-day="${today}"] .cal-num`).tap(); await page.waitForTimeout(450);
  const sheet = page.locator('.cal-day-popup');
  const sb = await sheet.boundingBox();
  ok(await sheet.isVisible() && sb && sb.y + sb.height >= 914 && Math.abs(sb.width - 412) < 2 && await page.locator('.cal-daycard').count() === 0, `phone: a tapped day opens as the sheet from the bottom (${JSON.stringify(sb)})`);
  const blur = await page.evaluate(() => getComputedStyle(document.querySelector('.cal-blur > .ask-scrim')).backdropFilter);
  ok(/blur/.test(blur), `phone: the month behind is blurred (${blur})`);
  ok(await sheet.locator('.cal-card-step').count() === 2, 'phone: ‹ and › on it too');
  const swipe = (dx) => page.evaluate((dx) => {
    const el = document.querySelector('.cal-day-popup .cal-popup-list') || document.querySelector('.cal-day-popup');
    const r = el.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + 20;
    const t = (cx) => new Touch({ identifier: 1, target: el, clientX: cx, clientY: y });
    el.dispatchEvent(new TouchEvent('touchstart', { touches: [t(x)], changedTouches: [t(x)], bubbles: true }));
    el.dispatchEvent(new TouchEvent('touchend', { touches: [], changedTouches: [t(x + dx)], bubbles: true }));
  }, dx);
  await swipe(-140); await page.waitForTimeout(300);
  ok(await sheet.isVisible() && (await head(page)).includes(String(Number(plus(today, 1).slice(8)))), `phone: a swipe left goes to the next day (${await head(page)})`);
  await page.screenshot({ path: `${OUT}/calendar-day-card-phone.png` });
  await swipe(140); await page.waitForTimeout(300);
  ok(/^Today/.test(await head(page)), 'phone: a swipe right comes back');
  await sheet.locator('.cal-card-step[data-step="1"]').tap(); await page.waitForTimeout(250);
  ok((await head(page)).includes(String(Number(plus(today, 1).slice(8)))), 'phone: › steps the day too');
  await sheet.locator('.cal-card-step[data-step="-1"]').tap(); await page.waitForTimeout(250);   // (a busy day's sheet is nearly the screen)
  const top = (await sheet.boundingBox()).y;
  await page.mouse.click(206, Math.max(4, top - 40)); await page.waitForTimeout(300);
  ok(await page.locator('.cal-day-popup').count() === 0, 'phone: a tap outside closes it');
  ok(!errs.length, `phone: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
