// Events over several days in the month (an agent's request, 30 Nov: "multi-day event lines breaking at day
// boundaries"): one bar per event per week row, across the right days, in the same lane through them, rounded only
// where it really starts and ends; all-day and timed ("Ends on") alike, on a desktop and a phone. And Directions
// (an agent's request, 30 Nov): an event with a place has a link to Google Maps' directions; one without has none.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2];
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const pad = (n) => String(n).padStart(2, '0');
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const now = new Date();
const D = (n) => iso(new Date(now.getFullYear(), now.getMonth(), now.getDate() + n));
const range = (a, b) => { const out = []; for (let n = a; n <= b; n++) out.push(D(n)); return out; };
// As tests/ui/serve.py has them: the days each covers.
const BARS = { 'Jo staying': range(-2, 4), 'Weekend away': range(5, 6), 'Work trip': range(8, 10) };
const months = [...new Set([D(-2), D(4), D(5), D(8), D(10)].map((k) => k.slice(0, 8) + '01'))];

for (const [name, viewport, mobile] of [['desktop', { width: 1440, height: 900 }, false], ['phone', { width: 390, height: 844 }, true], ['small phone', { width: 340, height: 720 }, true]]) {
  const ctx = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  for (const m of months) {
    await page.goto(`${BASE}#/calendar/month/${m}`); await page.waitForTimeout(1200);
    for (const [title, days] of Object.entries(BARS)) {
      const r = await page.evaluate(({ title, days }) => {
        const cells = [...document.querySelectorAll('.cal-month .cal-day')];
        const rows = [];
        cells.forEach((c, i) => { if (days.includes(c.dataset.day)) { const w = Math.floor(i / 7); (rows[w] ||= []).push(c); } });
        const bars = [...document.querySelectorAll('.cal-month .cal-pill.span')].filter((e) => e.title === title);
        const out = { rows: rows.filter(Boolean).length, bars: bars.length, bad: [] };
        for (const row of rows.filter(Boolean)) {
          const inRow = bars.filter((b) => row.includes(b.closest('.cal-day')));
          if (inRow.length !== 1) { out.bad.push(`${row[0].dataset.day}: ${inRow.length} bars in the row`); continue; }
          const b = inRow[0], br = b.getBoundingClientRect(), cs = getComputedStyle(b);
          if (b.closest('.cal-day') !== row[0]) out.bad.push(`${row[0].dataset.day}: drawn in ${b.closest('.cal-day').dataset.day}`);
          if (Number(b.dataset.days) !== row.length) out.bad.push(`${row[0].dataset.day}: ${b.dataset.days} days, not ${row.length}`);
          const first = row[0].getBoundingClientRect(), last = row[row.length - 1].getBoundingClientRect();
          if (br.left < first.left - 0.5 || br.left > first.left + 8) out.bad.push(`${row[0].dataset.day}: starts at ${br.left}, day at ${first.left}`);
          if (br.right > last.right + 1.5 || br.right < last.right - 8) out.bad.push(`${row[0].dataset.day}: ends at ${br.right}, day ends ${last.right}`);
          if (b.innerText.trim() !== title) out.bad.push(`${row[0].dataset.day}: says "${b.innerText.trim()}"`);
          if (cs.whiteSpace !== 'nowrap' || br.height > 20) out.bad.push(`${row[0].dataset.day}: more than one line`);
          // the same lane in every day of the row: the days after keep a gap at the bar's place, at the bar's height
          const lane = [...b.parentElement.children].indexOf(b);
          for (const c of row.slice(1)) {
            const g = c.querySelector('.cal-chips') && c.querySelector('.cal-chips').children[lane];
            if (!g || !g.classList.contains('gap')) { out.bad.push(`${c.dataset.day}: no gap in lane ${lane}`); continue; }
            if (Math.abs(g.getBoundingClientRect().top - br.top) > 1) out.bad.push(`${c.dataset.day}: lane ${lane} at ${g.getBoundingClientRect().top}, bar at ${br.top}`);
          }
          const starts = row[0].dataset.day === days[0], ends = row[row.length - 1].dataset.day === days[days.length - 1];
          if (b.classList.contains('starts') !== starts || (parseFloat(cs.borderTopLeftRadius) > 0) !== starts) out.bad.push(`${row[0].dataset.day}: start rounding`);
          if (b.classList.contains('ends') !== ends || (parseFloat(cs.borderTopRightRadius) > 0) !== ends) out.bad.push(`${row[0].dataset.day}: end rounding`);
        }
        return out;
      }, { title, days });
      if (!r.rows) continue;
      ok(r.bars === r.rows && !r.bad.length, `${name} ${m.slice(0, 7)}: "${title}" is one bar per week row (${r.bars} of ${r.rows})${r.bad.length ? ': ' + r.bad.slice(0, 3).join('; ') : ''}`);
    }
    // Every day's own events stay inside their day; none overlaps a bar.
    const clash = await page.evaluate(() => {
      const bars = [...document.querySelectorAll('.cal-month .cal-pill.span')].map((b) => b.getBoundingClientRect());
      const pills = [...document.querySelectorAll('.cal-month .cal-pill[data-i]:not(.span)')];
      return pills.filter((p) => { const r = p.getBoundingClientRect();
        return bars.some((b) => r.left < b.right - 1 && r.right > b.left + 1 && r.top < b.bottom - 1 && r.bottom > b.top + 1); }).map((p) => p.title);
    });
    ok(!clash.length, `${name} ${m.slice(0, 7)}: no day's event under a bar (${clash.join(', ')})`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${name} ${m.slice(0, 7)}: nothing sideways`);
  }
  await page.goto(`${BASE}#/calendar/month/${D(0)}`); await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/${mobile ? '' : 'desk/'}calendar-bars-${name.replace(' ', '-')}.png` });

  // A bar is the event: a click on a desktop opens it; on a phone a tap on it is a tap on the day under it.
  const seg = await page.evaluate(() => {
    const b = [...document.querySelectorAll('.cal-month .cal-pill.span')].find((e) => Number(e.dataset.days) >= 2);
    if (!b) return null;
    const cells = [...document.querySelectorAll('.cal-month .cal-day')], i = cells.indexOf(b.closest('.cal-day'));
    const next = cells[i + 1].getBoundingClientRect(), r = b.getBoundingClientRect();
    return { title: b.title, x: next.left + next.width / 2, y: r.top + r.height / 2, day: cells[i + 1].dataset.day };
  });
  if (seg) {
    if (mobile) {
      await page.touchscreen.tap(seg.x, seg.y); await page.waitForTimeout(400);
      const head = await page.locator('.cal-day-popup h2').innerText().catch(() => '');
      ok(head.includes(String(Number(seg.day.slice(8)))), `${name}: a tap on "${seg.title}" over ${seg.day} opens that day (${head})`);
    } else {
      await page.mouse.click(seg.x, seg.y); await page.waitForTimeout(400);
      const head = await page.locator('.cal-panel:not(.cal-day-popup) h2').innerText().catch(() => '');
      ok(head === seg.title, `${name}: a click on the bar over the next day opens "${seg.title}" (${head})`);
    }
    await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  }

  // Directions: only with a place; Google Maps' directions to the words of it, in a new tab.
  const openEvent = async (dayKey, text) => {
    await page.goto(`${BASE}#/calendar/day/${dayKey}`); await page.waitForTimeout(900);
    const ev = page.locator('.cal-day-popup .cal-event', { hasText: text }).first();     // the day's card
    if (mobile) await ev.tap(); else await ev.click();
    await page.waitForTimeout(400);
  };
  // A timed event still to come: Maps set to arrive by its start (its clock time written as UTC seconds). All day: the plain link.
  const MAPS = 'https://www.google.com/maps/dir/?api=1&destination=';
  const arrive = (dest, dayKey, hh, mm) => { const [y, m, d] = dayKey.split('-').map(Number);
    return `https://www.google.com/maps/dir//${encodeURIComponent(dest)}/data=!4m5!4m4!2m3!6e1!7e2!8j${Date.UTC(y, m - 1, d, hh, mm) / 1000}`; };
  for (const [dayKey, text, dest, at] of [[D(1), 'Dentist', '12 High Street', [10, 30]], [D(8), 'Work trip', '1 Example Street, Exampleton', [18, 0]], [D(5), 'Weekend away', 'Sampleville', null], [D(1), 'Standup', null]]) {
    await openEvent(dayKey, text);
    const a = page.locator('.cal-panel a.cal-directions');
    if (!dest) { ok(await page.locator('.cal-panel:not(.cal-day-popup)').count() === 1 && await a.count() === 0, `${name}: no Directions for "${text}", which has no place`); }
    else {
      const got = await a.evaluate((el) => ({ href: el.getAttribute('href'), target: el.target, rel: el.rel, text: el.innerText.trim(), h: el.getBoundingClientRect().height })).catch(() => null);
      const want = at ? arrive(dest, dayKey, ...at) : MAPS + encodeURIComponent(dest);
      ok(!!got && got.href === want && got.target === '_blank' && got.rel.includes('noopener') && got.text === 'Directions',
        `${name}: "${text}" has Directions to "${dest}"${at ? `, arriving by ${at.join(':').replace(/:0$/, ':00')}` : ' (all day: no time)'}, in a new tab (${got && got.href})`);
      if (mobile) ok(got && got.h >= 43.5, `${name}: Directions is a 44 px target (${got && got.h})`);
      // 10 Dec: Directions and Share are an icon alone on a phone, the icon before the word on a desktop.
      if (text === 'Dentist') {
        const acts = await page.locator('.cal-panel .cal-act').evaluateAll((els) => els.map((el) => { const w = el.querySelector('.cal-act-word').getBoundingClientRect(), i = el.querySelector('svg.icon').getBoundingClientRect(), b = el.getBoundingClientRect();
          return { word: el.textContent.trim(), wordW: w.width, icon: i.width, iconLeft: i.left < w.left || w.width <= 1, w: b.width, h: b.height }; }));
        ok(acts.length === 2 && acts[0].word === 'Directions' && acts[1].word === 'Share' && acts.every((a) => a.icon >= 16), `${name}: Directions and Share each carry an icon, and keep their name`);
        ok(mobile ? acts.every((a) => a.wordW <= 1 && a.w >= 43.5 && a.h >= 43.5) : acts.every((a) => a.wordW > 20 && a.iconLeft), mobile ? `${name}: on a phone they are the icon alone, 44 px targets` : `${name}: on a desktop the icon comes before the word`);
      }
      if (text === 'Dentist') await page.screenshot({ path: `${OUT}/${mobile ? '' : 'desk/'}calendar-directions-${name.replace(' ', '-')}.png` });
    }
    await page.keyboard.press('Escape'); await page.waitForTimeout(250);
  }
  ok(!errs.length, `${name}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
