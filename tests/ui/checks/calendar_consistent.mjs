// One Calendar at every width (3 Dec: "Calendar is inconsistent looking on fold and mobile"): from a 412 px phone
// through a Fold's inner screen (920) to 1920, Month and List have the same parts in the same order, only scaled:
// the header row (‹ month ›, Month · List, "+ Add"; on a phone ‹ month › is in the top bar), the calendars as one row
// that scrolls sideways, what is said and the drafts, then the month or the list. On a phone Add is the round button
// over the bottom right corner (an agent's request, 4 Dec), which must not cover the month; wider, it is in the row. An
// event's time never on a line of its own; "+N more" for what does not fit, never covered; nothing sideways. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2];
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const pad = (n) => String(n).padStart(2, '0');
const now = new Date(), today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
const DRAFTS = { drafts: [{ id: 'd1', calendar: 'personal', title: 'Dentist check-up', start: `${today} 10:30`, end: '', all_day: false,
  status: 'open', source: 'an email' }], added_on_their_own: [], trusted_senders: [], counting: {}, trust_after: 3 };

for (const [w, hgt] of [[412, 915], [600, 900], [720, 900], [920, 1100], [1100, 900], [1440, 900], [1920, 1080]]) {
  const touch = w <= 920;
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: touch, hasTouch: touch });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.route('**/api/v2/calendar/drafts', (r) => r.fulfill({ json: DRAFTS }));
  for (const v of ['month', 'list']) {
    const tag = `${w} ${v}`;
    await page.goto(`${BASE}#/calendar/${v}/${today}`);
    await page.waitForSelector(v === 'month' ? '.cal-month .cal-pill[data-i]' : '.cal-agenda .cal-col', { timeout: 10000 }).catch(() => {});
    await page.waitForSelector('.cal-drafts:not([hidden]) .cal-draft', { timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(400);
    // (what is said after a change: the same line wherever it is, shown here with words of its own)
    await page.evaluate(() => { document.querySelector('.cal-note').textContent = '“Yoga” is cancelled.'; });
    const r = await page.evaluate((view) => {
      const q = (s) => document.querySelector(s);
      const vis = (e) => !!e && (!!e.offsetParent || getComputedStyle(e).position === 'fixed') && getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().height > 0;   // (a fixed element has no offsetParent)
      const box = (e) => e.getBoundingClientRect();
      const phone = innerWidth < 600;
      const head = phone ? q('.cal-bar') : q('.cal-band');
      const nav = q('.cal-nav'), views = q('.cal-views'), add = q('.cal-add'), key = q('.cal-keyrow'), legend = q('.cal-legend');
      const note = q('.cal-note'), drafts = q('.cal-drafts'), body = view === 'month' ? q('.cal-month') : q('.cal-agenda');
      const H = box(head), K = box(key), N = box(note), D = box(drafts), B = box(body);
      const mid = (b) => b.top + b.height / 2;
      const chips = [...legend.querySelectorAll('.cal-chip')];
      const cs = getComputedStyle(legend);
      // everything fixed on the page itself (the top bar, rail and tab bar are not in it)
      const fixed = [...document.querySelectorAll('.page.calendar *')].filter((e) => vis(e) && getComputedStyle(e).position === 'fixed').map((e) => e.className);
      const out = {
        head: vis(head) && head.contains(views) && head.contains(add) && (phone ? !!nav.closest('.topbar') : head.contains(nav)),
        headRow: phone ? box(views).top >= H.top - 1 && box(views).bottom <= H.bottom + 1
          : Math.abs(mid(box(views)) - mid(box(add))) < 4 && (innerWidth < 720 || Math.abs(mid(box(nav)) - mid(box(add))) < 6),
        arrows: (() => { const [p, n] = nav.querySelectorAll('.cal-step'), t = box(nav.querySelector('.cal-title'));
          return box(p).right <= t.left + 1 && t.left - box(p).right < 10 && box(n).left >= t.right - 1 && box(n).left - t.right < 10; })(),
        addWords: vis(add) && /^\s*Add\s*$/.test(add.textContent) && !!add.querySelector('.icon') && add.getAttribute('aria-label') === 'Add an event',
        // a phone's round Add: 56 px, over the bottom right corner, clear of the tab bar
        addRound: (() => { const a = box(add), bar = document.querySelector('.tabbar'), bt = bar ? box(bar).top : innerHeight;
          return getComputedStyle(add).position === 'fixed' && Math.round(a.width) === 56 && Math.round(a.height) === 56 && parseFloat(getComputedStyle(add).fontSize) === 0
            && innerWidth - a.right >= 68 && innerWidth - a.right <= 76 && bt - a.bottom >= 8 && bt - a.bottom <= 16; })(),   // 6 Dec: one button in from the corner, a little lower
        noCalendarTitle: [...document.querySelectorAll('.page.calendar h1')].every((h) => box(h).width <= 1),
        order: H.bottom <= K.top + 1 && K.bottom <= N.top + 1 && N.bottom <= D.top + 1 && D.bottom <= B.top + 1,
        draftsShown: vis(drafts) && /To add\?/.test(drafts.textContent) && vis(note),
        chipsOneRow: chips.length >= 3 && chips.every((c) => Math.abs(box(c).top - box(chips[0]).top) < 1)
          && cs.flexWrap === 'nowrap' && /auto|scroll/.test(cs.overflowX)
          // Event types (the gear) after the row, outside it, on the same line and wholly on the screen (5 Dec)
          && (() => { const g = key.querySelector(':scope > .cal-types'); if (!g) return false; const b = box(g), L = box(legend);
            return b.left >= L.right - 1 && b.right <= innerWidth && Math.abs(mid(b) - mid(L)) < 4; })(),
        fade: legend.scrollWidth > legend.clientWidth + 1 ? legend.classList.contains('more-right') : true,
        fixed,
        wide: document.documentElement.scrollWidth > innerWidth + 1,
        stripWords: document.querySelectorAll('.en-strip-words').length,
      };
      if (view === 'month') {
        const cellW = box(q('.cal-day')).width;
        const pills = [...body.querySelectorAll('.cal-pill[data-i]:not(.span)')];
        const timed = pills.filter((p) => p.querySelector('.cal-ev-time'));
        const shown = timed.filter((p) => vis(p.querySelector('.cal-ev-time')) && getComputedStyle(p.querySelector('.cal-ev-time')).display !== 'none');
        // the time's line is the title's first line: the title's first letter starts on it
        const own = shown.filter((p) => {
          const t = p.querySelector('.cal-pill-title').firstChild, rg = document.createRange();
          rg.setStart(t, 0); rg.setEnd(t, 1);
          return Math.abs(rg.getBoundingClientRect().top - p.querySelector('.cal-ev-time').getBoundingClientRect().top) > 2;
        }).map((p) => p.textContent);
        const lines = pills.map((p) => Math.round(box(p).height / parseFloat(getComputedStyle(p).lineHeight)));
        const more = [...body.querySelectorAll('.cal-more')];
        const cover = (e) => { const b = box(e), x = b.left + Math.min(b.width / 2, 10), y = b.top + b.height / 2;
          if (y < 0 || y > innerHeight) return false; const at = document.elementFromPoint(x, y); return !at || !e.closest('.cal-day').contains(at); };
        // every day in view answers at its middle: the day, or a bar over several days crossing it (nothing over the grid)
        const over = [...body.querySelectorAll('.cal-day')].filter((d) => { const b = box(d), y = b.top + b.height / 2;
          if (y < 0 || y > innerHeight - 2) return false; const at = document.elementFromPoint(b.left + b.width / 2, y);
          return !at || !(d.contains(at) || (body.contains(at) && at.closest('.cal-pill.span'))); }).map((d) => d.dataset.day);
        Object.assign(out, { cellW: Math.round(cellW), timed: timed.length, shown: shown.length, own, lines: Math.max(...lines),
          more: more.map((m) => m.textContent), moreCovered: more.filter(cover).length, over, counts: /\b\d+\/\d+\b/.test(body.innerText) });
      } else {
        const sp = q('.cal-span');
        Object.assign(out, { span: vis(sp) && box(sp).top >= D.bottom - 1 && box(sp).bottom <= B.top + 1 });
      }
      return out;
    }, v);
    ok(r.head && r.headRow, `${tag}: the header row has ${w < 600 ? 'Month · List (‹ month › in the top bar)' : '‹ month ›, Month · List and Add'} on one line`);
    ok(r.arrows, `${tag}: ‹ and › hug the month's name`);
    if (w < 600) ok(r.addWords && r.addRound, `${tag}: Add is a round button over the bottom right, one button in from the corner, above the tab bar`);
    else ok(r.addWords, `${tag}: "+ Add" is a visible button in the header row`);
    ok(r.noCalendarTitle, `${tag}: no separate "Calendar" title on the page (the top bar or the side bar names it)`);
    ok(r.order && r.draftsShown, `${tag}: header row, then the calendars, then what is said and the drafts, then the ${v}`);
    ok(r.chipsOneRow, `${tag}: the calendars are one row that scrolls sideways, Event types after it in view`);
    ok(r.fade, `${tag}: a cut-off row of calendars fades at its edge`);
    ok(w < 600 ? r.fixed.length === 1 && /cal-add/.test(r.fixed[0]) : r.fixed.length === 0, `${tag}: ${w < 600 ? 'only Add floats over the page' : 'no floating button on the page'} (${r.fixed.join(', ')})`);
    ok(!r.wide, `${tag}: nothing goes sideways`);
    ok(r.stripWords === 0, `${tag}: no "1/3" on the energy bars`);
    if (v === 'month') {
      ok(r.timed > 0 && r.own.length === 0, `${tag}: an event's time is never on a line of its own (${r.own.join(' | ')})`);
      ok(r.cellW >= 105 ? r.shown === r.timed : r.shown === 0, `${tag}: a ${r.cellW} px day shows ${r.cellW >= 105 ? 'the time before the title' : 'the title only'} (${r.shown} of ${r.timed} times)`);
      ok(r.lines <= 2, `${tag}: an event takes at most two lines (${r.lines})`);
      ok(r.more.length > 0 && r.more.every((t) => /^\+\d+ more$/.test(t)) && !r.counts, `${tag}: what does not fit says "+N more" (${r.more.join(', ')})`);
      ok(r.moreCovered === 0 && r.over.length === 0, `${tag}: nothing covers the month or its "+N more" (${r.over.join(', ')})`);
    } else {
      ok(r.span, `${tag}: the list's span is first over its days`);
    }
    if ([412, 920, 1440].includes(w)) await page.screenshot({ path: `${OUT}/calendar-consistent-${w}-${v}.png` });
  }
  ok(errs.length === 0, `${w}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
