// Desktop edges (2 Dec review at 1440x900): Advisor's Send and Decline one height and centred together; on Routines
// the action row and the warning under it end at one right edge; on People the headings start where "Add a person" does,
// and Sites has a heading of its own under People and Invited. Phone screenshots too, to look at. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const box = (page, sel) => page.locator(sel).first().evaluate((e) => { const r = e.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom, h: r.height, c: r.top + r.height / 2 }; });

for (const [w, hgt, mob, n] of [[1440, 900, false, 'desktop'], [412, 915, true, 'phone']]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));

  await page.goto(`${BASE}/#/advisor`); await page.waitForTimeout(2000);
  // (7 Dec: the first card is Ask Claude; these are an agent's question, waiting.)
  const send = await box(page, '.card:not(.adv-ask) > .advisor-actions .btn:not(.ghost)'), decline = await box(page, '.advisor-actions .btn.ghost');
  const pick = await box(page, '.card:not(.adv-ask) > .advisor-actions select');
  if (!mob) {
    ok(Math.abs(send.h - decline.h) <= 1 && Math.abs(send.c - decline.c) <= 1, `${n}: Send and Decline share a height and centre (${send.h}/${decline.h}, ${send.c}/${decline.c})`);
    ok(Math.abs(pick.h - send.h) <= 1 && Math.abs(pick.c - send.c) <= 1, `${n}: the model picker matches them (${pick.h}, ${pick.c})`);
    const budget = await page.locator('.budget-row', { hasText: 'Holiday' }).locator('.btn').evaluateAll((bs) => bs.map((b) => { const r = b.getBoundingClientRect(); return [r.height, r.top + r.height / 2]; }).filter(([hh]) => hh > 0));
    // (7 Dec: the budgets are a narrow column beside the questions: the raise buttons are one row, Reset and Decline the next.)
    ok(budget.length === 6 && budget.every(([hh]) => Math.abs(hh - budget[0][0]) <= 1) && budget.slice(0, 4).every(([, c]) => Math.abs(c - budget[0][1]) <= 1) && Math.abs(budget[4][1] - budget[5][1]) <= 1,
      `${n}: +$5, +$10, +$25 and Other… share a height and a row; Reset and Decline the next`);
  } else {
    ok(Math.abs(send.h - decline.h) <= 1, `${n}: Send and Decline share a height`);
  }
  await page.screenshot({ path: `${OUT}/edges-advisor-${n}.png` });

  await page.goto(`${BASE}/#/agents`); await page.waitForTimeout(2200);
  // (7 Dec: one page for every agent: the filter, the title band's New and the lists share their edges.)
  const filter = await box(page, '.rc-filter'), lists = await box(page, '.rc-lists'), first = await box(page, '.rc-card');
  ok(Math.abs(filter.l - lists.l) <= 2 && Math.abs(first.l - lists.l) <= 2, `${n}: Routines' filter and cards start on one edge (${Math.round(filter.l)}, ${Math.round(first.l)}, ${Math.round(lists.l)})`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: Routines: nothing spills sideways`);
  await page.screenshot({ path: `${OUT}/edges-routines-${n}.png` });

  await page.goto(`${BASE}/#/people`); await page.waitForTimeout(2000);
  const add = await box(page, '.people-add-btn');
  // Each heading with its rows' icons under it; the first column's (People, Sites) on Add a person's edge.
  const heads = await page.locator('.people-page .set-group').evaluateAll((gs) => gs.map((g) => {
    const t = g.querySelector('.set-group-title'), i = g.querySelector('.set-icon');
    return [t ? t.textContent : '', t ? t.getBoundingClientRect().left : NaN, i ? i.getBoundingClientRect().left : NaN];
  }));
  const firstCol = heads.filter(([, l]) => l < add.l + 100);
  ok(heads.length >= 3 && firstCol.length >= 2 && firstCol.every(([, l]) => Math.abs(l - add.l) <= 2), `${n}: headings start where Add a person does (${heads.map(([t, l]) => `${t} ${Math.round(l)}`).join(', ')}; ${Math.round(add.l)})`);
  ok(heads.every(([, l, i]) => Math.abs(l - i) <= 2), `${n}: each heading's rows' icons on the same edge (${heads.map(([t, , i]) => `${t} ${Math.round(i)}`).join(', ')})`);
  const sites = page.locator('section[aria-label="Sites"]');
  ok((await sites.locator('.set-group-title').textContent()) === 'Sites', `${n}: Sites has its own heading`);
  const s = await box(page, 'section[aria-label="Sites"]'), ppl = await box(page, '.people-groups');
  ok(s.t >= ppl.b, `${n}: Sites sits under People and Invited`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: nothing spills sideways`);
  await page.screenshot({ path: `${OUT}/edges-people-${n}.png`, fullPage: true });

  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
