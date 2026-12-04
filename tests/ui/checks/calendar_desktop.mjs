// The Calendar on a desktop (Greg, 28 Nov: "on desktop the placement of everything isn't very good"), at 1280×800,
// 1440×900 and 1920×1080. The bar is one row: ‹ period › as the heading (one line; it opens the date picker), Today
// once you have stepped away, the views and Add on the right; the calendars on the row under it (Greg, 3 Dec: the same
// at every width, calendar_consistent). Month: the grid fills the screen's height (six weeks in view)
// and its width (Greg, 2 Dec: a day opens in a card over it). List: the words in a readable column, the month to
// jump about in beside them with the key under it. Nothing scrolls sideways.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2];
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const pad = (n) => String(n).padStart(2, '0');
const now = new Date(), today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
const box = (page, sel) => page.locator(sel).first().boundingBox();

for (const [w, hgt] of [[1280, 800], [1440, 900], [1920, 1080]]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt } });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  for (const v of ['month', 'list']) {
    await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/calendar/${v}/${today}`); await page.waitForTimeout(1300);
    const bar = await page.evaluate(() => {
      const r = (s) => { const e = document.querySelector(s); return e && e.getBoundingClientRect(); };
      const t = r('.cal-title'), views = r('.cal-views'), add = r('.cal-add'), prev = r('.cal-step');
      const line = parseFloat(getComputedStyle(document.querySelector('.cal-title')).lineHeight);
      return { oneRow: [views, add, prev].every((b) => Math.abs((b.top + b.height / 2) - (t.top + t.height / 2)) < 6),
        oneLine: t.height < line * 1.5, right: Math.round(add.right), wide: document.documentElement.scrollWidth > innerWidth + 1,
        size: parseFloat(getComputedStyle(document.querySelector('.cal-title')).fontSize) };
    });
    const main = await box(page, '.main, main');
    ok(bar.oneRow && bar.oneLine && !bar.wide, `${w} ${v}: the bar is one row, the period on one line, nothing sideways`);
    ok(bar.size >= 22, `${w} ${v}: the period is the screen's heading (${bar.size} px)`);
    // "‹ period ›": the arrows either side of the heading, saying what they step by; Today apart, quiet when today is shown.
    const unit = v === 'list' ? '4 weeks' : v;
    const nav = await page.evaluate(() => {
      const [p, n] = document.querySelectorAll('.cal-nav .cal-step'), t = document.querySelector('.cal-title').getBoundingClientRect();
      const a = p.getBoundingClientRect(), b = n.getBoundingClientRect(), td = document.querySelector('.cal-today');
      return { p: p.getAttribute('aria-label'), n: n.getAttribute('aria-label'), pt: p.title, around: a.right <= t.left + 1 && b.left >= t.right - 1 && b.left - t.right < 16 && t.left - a.right < 16,
        todayApart: !document.querySelector('.cal-nav').contains(td), disabled: td.disabled && getComputedStyle(td).display === 'none' };
    });
    ok(nav.p === `Previous ${unit}` && nav.n === `Next ${unit}` && nav.pt === nav.p, `${w} ${v}: the arrows say "${nav.p}" / "${nav.n}"`);
    ok(nav.around, `${w} ${v}: the arrows sit either side of the period`);
    ok(nav.todayApart && nav.disabled, `${w} ${v}: Today is its own button, hidden while today is shown`);
    // The calendars at the top (Béré, 1 Dec), on the row under the title band at every width (Greg, 3 Dec), above the
    // calendar; the side bar names the screen, so "Calendar" is there for a screen reader only.
    const top = await page.evaluate(() => {
      const r = (s) => document.querySelector(s).getBoundingClientRect();
      const band = r('.cal-band'), h1 = r('.cal-band > h1'), k = r('.cal-legend'), body = r('.cal-body');
      return { h1: document.querySelector('.cal-band > h1').textContent === 'Calendar' && h1.width <= 1, under: k.top >= band.bottom - 1,
        above: k.bottom <= body.top + 1, bandOneLine: band.height < 80 };
    });
    ok(top.h1 && top.bandOneLine, `${w} ${v}: the month and the tools on one row ("Calendar" for a screen reader)`);
    ok(top.under && top.above, `${w} ${v}: the calendars on the row under it, above the calendar`);
    if (v === 'month') {
      const [g, b] = [await box(page, '.cal-month'), await box(page, '.cal-body')];
      ok(g.width >= b.width - 2 && await page.locator('.cal-side').count() === 0, `${w} month: the grid has the whole width, nothing beside it (${Math.round(g.width)} of ${Math.round(b.width)})`);
      // (on an 800 px tall screen a busy week may push the last week a little below)
      const room = hgt >= 900 ? 1 : 120;
      ok(g.y + g.height <= hgt + room, `${w} month: six weeks fit the screen (${Math.round(g.y + g.height)} ≤ ${hgt}${room > 1 ? ' + ' + room : ''})`);
      // A week's row is a sixth of the room whatever the month, so a month of five weeks (December 2026) is a row
      // shorter than one of six (November): compared with the weeks shown, not the date the check runs ("671 px").
      const weeks = (await page.locator('.cal-month .cal-day').count()) / 7;
      ok(g.height >= (hgt - 360) * weeks / 6, `${w} month: the grid uses the screen's height (${Math.round(g.height)} px for ${weeks} weeks)`);
      // (a bar over several days writes its title across the bar, on purpose)
      const cut = await page.$$eval('.cal-pill:not(.span)', (els) => els.filter((e) => e.scrollWidth > e.clientWidth + 1).length);
      ok(cut === 0, `${w} month: no event name runs out of its cell sideways (${cut})`);
    }
    if (v === 'list') {
      // (the list's column starts with its span, 2 weeks · 4 weeks · 3 months)
      const [c, a, m, col] = [await box(page, '.cal-agenda'), await box(page, '.cal-aside'), await box(page, '.cal-aside-month'), await box(page, '.cal-list-main')];
      ok(a && m && a.x > c.x + c.width && Math.abs(a.y - col.y) < 2, `${w} ${v}: the month beside the words, tops in line`);
      // (from 1500 px the days go two or three to a row: calendar_list_layout; each day still a readable width)
      const day = await box(page, '.cal-agenda > .cal-col');
      ok(day.width <= 761 && (w >= 1500 || c.width <= 761), `${w} ${v}: the words in a readable column (a day ${Math.round(day.width)} px)`);
      ok(await page.locator(`.cal-aside .cal-mini-day.picked[href$="${today}"]`).count() === 1, `${w} ${v}: the day shown is marked in it`);
    }
    void main;
    await page.screenshot({ path: `${OUT}/desk/calendar-${w}-${v}.png`, fullPage: true });
  }
  // A day in the month beside the list: the list from that day.
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/calendar/list/${today}`); await page.waitForTimeout(1000);
  await page.locator('.cal-aside .cal-mini-day:not(.other)').first().click(); await page.waitForTimeout(600);
  ok(/#\/calendar\/list\/\d{4}-\d\d-01$/.test(await page.evaluate(() => location.hash)) && await page.locator('.cal-agenda').isVisible(), `${w}: a day in the month beside the list goes to it`);

  // Month: a click on a day opens it in a card beside it, over the month, which stays (Greg, 2 Dec); Escape closes it,
  // the focus back on the day; its "+" adds an event on it; an event in it opens the event.
  await page.goto(`${BASE}#/calendar/month/${today}`); await page.waitForTimeout(1000);
  const target = await page.$$eval('.cal-month .cal-day:not(.other)', (els, t) => els.map((e) => e.dataset.day).find((d) => d !== t), today);
  const cell = page.locator(`.cal-day[data-day="${target}"]`);
  const title0 = await page.locator('.cal-title').textContent();
  await cell.locator('.cal-num').click(); await page.waitForTimeout(350);
  const head = await page.locator('.cal-daycard h2').innerText().catch(() => '');
  const [cardB, cellB] = [await box(page, '.cal-daycard'), await cell.boundingBox()];
  const beside = cardB && cellB && (cardB.x >= cellB.x + cellB.width - 1 || cardB.x + cardB.width <= cellB.x + 1)
    && cardB.x >= 7 && cardB.x + cardB.width <= w - 7 && cardB.y >= 7 && cardB.y + cardB.height <= hgt - 7;
  ok((await page.evaluate(() => location.hash)).startsWith('#/calendar/month/') && await page.locator('.cal-month').isVisible()
    && await page.locator(`.cal-day.picked[data-day="${target}"]`).count() === 1 && head.includes(String(Number(target.slice(8))))
    && (await page.locator('.cal-title').textContent()) === title0, `${w}: a click on ${target} opens its card, the month staying (${head})`);
  ok(beside && Math.abs(cardB.width - 380) < 2, `${w}: the card is 380 px, beside the day, on the screen (${JSON.stringify(cardB)} by ${JSON.stringify(cellB)})`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  ok(await page.locator('.cal-daycard').count() === 0 && await page.evaluate((t) => document.activeElement.dataset.day === t, target), `${w}: Escape closes it, the focus back on the day`);
  await page.evaluate(() => document.activeElement.blur());   // (a day with the focus shows its "+" on purpose)
  await page.mouse.move(2, 2); await page.waitForTimeout(200);
  ok(await cell.locator('.cal-day-add').evaluate((e) => getComputedStyle(e).opacity) === '0', `${w}: the "+" stays hidden until the pointer is over the day`);
  await cell.hover(); await page.waitForTimeout(200);
  const plus = cell.locator('.cal-day-add');
  const [pb, cb] = [await plus.boundingBox(), await cell.boundingBox()];
  ok(await plus.evaluate((e) => getComputedStyle(e).opacity) === '1' && pb.x + pb.width > cb.x + cb.width - 12 && pb.y < cb.y + 12, `${w}: hovering shows a "+" in the day's corner`);
  ok(/^Add an event on /.test(await plus.getAttribute('aria-label')), `${w}: the "+" is labelled ("${await plus.getAttribute('aria-label')}")`);
  await plus.click(); await page.waitForTimeout(250);
  ok(await page.locator('.cal-form').isVisible() && (await page.inputValue('#cal-f-date')) === target && !(await page.isChecked('#cal-f-allday'))
    && (await page.inputValue('#cal-f-from')) === '09:00', `${w}: "+" opens Add with ${target} filled in, not all day, from 09:00`);
  ok((await page.evaluate(() => location.hash)).startsWith('#/calendar/month') && await page.locator('.cal-month').isVisible(), `${w}: and stays on the month`);
  const opts = await page.$$eval('#cal-f-cal option', (os) => os.map((o) => o.textContent));
  ok(JSON.stringify(opts) === JSON.stringify(['Your calendar', 'Household', 'Other']), `${w}: only the calendars you can change (${opts})`);
  // A form sheet (3 Dec): Cancel and Add at its bottom right, Add greyed until it has a title; Escape closes, the focus
  // goes back to the "+"
  const [sb, cnb, panel] = [await box(page, '.cal-editor .fs-save'), await box(page, '.cal-editor .fs-cancel'), await box(page, '.cal-editor')];
  ok(sb && cnb && panel.x + panel.width - (sb.x + sb.width) < 30 && panel.y + panel.height - (sb.y + sb.height) < 30 && cnb.x + cnb.width <= sb.x
    && Math.abs(cnb.y - sb.y) < 4, `${w}: the form's Cancel and Add at its bottom right`);
  ok((await page.locator('.cal-editor .fs-save').innerText()) === 'Add' && await page.locator('.cal-editor .fs-save').isDisabled(), `${w}: Add greyed until it has a title`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(150);
  ok(await page.locator('.cal-panel').count() === 0 && await page.evaluate(() => document.activeElement.classList.contains('cal-day-add')), `${w}: Escape closes it, back on the "+"`);
  // Keyboard: Enter on a day opens it; Tab from a day reaches its "+", which shows.
  await cell.focus(); await page.keyboard.press('Tab');
  ok(await page.evaluate(() => document.activeElement.classList.contains('cal-day-add') && getComputedStyle(document.activeElement).opacity === '1'), `${w}: Tab from a day reaches its "+", and it shows`);
  await cell.focus(); await page.keyboard.press('Enter'); await page.waitForTimeout(300);
  ok(await page.locator(`.cal-day.picked[data-day="${target}"]`).count() === 1 && await page.locator('.cal-daycard').isVisible() && (await page.evaluate(() => location.hash)).startsWith('#/calendar/month/'),
    `${w}: Enter on a day opens it too`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(150);
  await page.goto(`${BASE}#/calendar/month/${today}`); await page.waitForTimeout(800);
  await page.locator(`.cal-day[data-day="${today}"] .cal-pill`, { hasText: 'Call Jo' }).click(); await page.waitForTimeout(250);
  ok(/Call Jo/.test(await page.locator('.cal-panel').innerText().catch(() => '')) && (await page.evaluate(() => location.hash)).startsWith('#/calendar/month'), `${w}: an event in a day opens that event, not the day`);
  ok((await page.locator('.cal-panel .cal-owner').innerText()) === 'Béré\'s calendar' && (await page.locator('.cal-panel .row button').allInnerTexts()).join() === 'Share', `${w}: Béré's event says whose, with nothing to change (only Share)`);
  if (w === 1440) await page.screenshot({ path: `${OUT}/desk/calendar-${w}-event.png` });
  await page.keyboard.press('Escape'); await page.waitForTimeout(100);
  if (w === 1440) { await cell.hover(); await page.waitForTimeout(200); await page.screenshot({ path: `${OUT}/desk/calendar-${w}-month-plus.png` }); }

  ok(errs.length === 0, `${w}: no page errors ${errs.join(' | ')}`);
  await page.close();
}

// A 320 px phone: "‹ period ›" in the top bar where "Calendar" was (Greg, 29 Nov), between the logo and the bell, on one
// line; the views first on the page under it, Today hidden while today is shown; Add round over the bottom right corner
// (an agent's request, 4 Dec), clear of the tab bar; nothing sideways.
{
  const ctx = await browser.newContext({ viewport: { width: 320, height: 700 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  for (const v of ['month', 'list']) {
    await page.goto(`${BASE}#/calendar/${v}/${today}`); await page.waitForTimeout(900);
    const r = await page.evaluate(() => {
      const g = (s) => document.querySelector(s).getBoundingClientRect();
      const [p, n] = [...document.querySelectorAll('.topbar .cal-nav .cal-step')].map((e) => e.getBoundingClientRect());
      const t = g('.topbar .cal-title'), ad = g('.cal-add'), vw = g('.cal-views'), top = g('.topbar'), logo = g('.topbar .logo-link'), bell = g('.topbar-bell');
      const line = parseFloat(getComputedStyle(document.querySelector('.cal-title')).lineHeight);
      const bar = document.querySelector('.tabbar').getBoundingClientRect();
      const name = document.getElementById('screen-name');
      return { row1: Math.abs(p.top - n.top) < 2 && p.right <= t.left + 1 && n.left >= t.right - 1 && p.left >= logo.right - 1 && n.right <= bell.left + 1
          && t.top >= top.top && t.bottom <= top.bottom, oneLine: t.height < line * 1.5,
        noName: !name.offsetParent, today: getComputedStyle(document.querySelector('.cal-today')).display === 'none',
        row2: vw.top >= top.bottom && vw.top - top.bottom < 24,
        add: ad.right <= innerWidth - 12 && ad.left > innerWidth / 2 && ad.bottom <= bar.top - 12 && ad.top > innerHeight / 2 && Math.round(ad.width) === 56 && Math.round(ad.height) === 56
          && getComputedStyle(document.querySelector('.cal-add')).position === 'fixed' && document.querySelector('.cal-add').getAttribute('aria-label') === 'Add an event',
        th: Math.round(t.height), lh: line, wide: document.documentElement.scrollWidth > innerWidth + 1, text: document.querySelector('.cal-title').textContent };
    });
    ok(r.row1 && r.oneLine && r.noName && r.today && r.row2 && r.add && !r.wide, `320 ${v}: "‹ ${r.text} ›" in the top bar in place of its name, the views first under it, Add round over the bottom right corner (${JSON.stringify(r)})`);
    await page.screenshot({ path: `${OUT}/calendar-320-${v}-bar.png` });
  }
  await ctx.close();
}
await browser.close();
