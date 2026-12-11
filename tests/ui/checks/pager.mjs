// The shared pager (gateway/ui/pager.js, pager.css; 11 Dec: "Center the pagination", and one pager for every list in
// pages): two arrows and "11–20 of 47" between them, centred in whatever holds it, on a phone and a desktop, in all
// five looks; the ends are off; nothing when all fits on one page; the arrows are reached and pressed with the
// keyboard and keep the focus when the list is drawn again; turning a page keeps the top of the list in view.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];

// A list of `total` rows in pages of ten, drawn as the screens draw theirs: rows and the pager, again on each page.
const mount = (page, total, opts = {}) => page.evaluate(async ([n, o]) => {
  const app = [...document.querySelectorAll('script[type="module"]')].map((s) => s.src).find((s) => /\/app\.js/.test(s));
  const { pager, pageOf, clampPage, pageWords } = await import(new URL('./pager.js', app).href);
  const rows = Array.from({ length: n }, (_, i) => `Row ${i + 1}`);
  const view = document.getElementById('view');
  const box = document.createElement('div');
  box.id = 'pager-test'; box.className = o.card ? 'card' : '';
  if (o.narrow) box.style.cssText = 'width: 300px; margin-left: 40px;';
  const spacer = (px) => { const s = document.createElement('div'); s.style.height = `${px}px`; return s; };
  const wrap = document.createElement('div'); wrap.style.cssText = 'display: block; width: 100%;';           // (the view lays its children out its own way)
  wrap.append(...(o.above ? [spacer(o.above)] : []), box, ...(o.above ? [spacer(1200)] : []));
  view.replaceChildren(wrap);
  let at = o.page || 0;
  window.pagerDraws = 0;
  const draw = () => {
    at = clampPage(at, rows.length, 10);
    window.pagerDraws += 1;
    box.replaceChildren(...pageOf(rows, at, 10).map((t) => { const r = document.createElement('p'); r.className = 't-row'; r.style.cssText = 'margin: 0; height: 48px;'; r.textContent = t; return r; }),
      pager({ total: rows.length, size: 10, page: at, label: 'Test rows', onPage: (to) => { at = to; draw(); } }));
  };
  draw();
  return [pageWords(47, 1, 10), pageWords(5, 0, 10), pageWords(1234, 123, 10), clampPage(9, 47, 10), clampPage(-3, 47, 10), pageOf(rows, 99, 10).length];
}, [total, opts]);
const centre = (page) => page.evaluate(() => {
  const p = document.querySelector('#pager-test .pager'), box = document.getElementById('pager-test').getBoundingClientRect();
  const kids = [...p.children].map((c) => c.getBoundingClientRect());
  const mid = (kids[0].left + kids[kids.length - 1].right) / 2, status = p.querySelector('.pager-status').getBoundingClientRect();
  return { all: Math.abs(mid - (box.left + box.right) / 2), status: Math.abs((status.left + status.right) / 2 - (box.left + box.right) / 2) };
});

for (const [tag, viewport, mobile] of [['phone', { width: 412, height: 915 }, true], ['desktop', { width: 1440, height: 900 }, false]]) {
  const page = await browser.newPage({ viewport, isMobile: mobile, hasTouch: mobile });
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${BASE}/#/settings/sites`); await page.waitForSelector('.site-row');
  const words = await mount(page, 47);
  if (tag === 'phone') {
    ok(words[0] === '11–20 of 47' && words[1] === '1–5 of 5' && words[2] === '1,231–1,234 of 1,234', `the words: ${words.slice(0, 3).join(' | ')}`);
    ok(words[3] === 4 && words[4] === 0 && words[5] === 7, 'a page past the end is the last one, one before the start the first');
  }
  const pg = page.locator('#pager-test .pager'), prev = pg.getByRole('button', { name: 'Previous page' }), next = pg.getByRole('button', { name: 'Next page' });
  const status = async () => (await pg.locator('.pager-status').innerText()).trim();
  let c = await centre(page);
  ok(c.all <= 2 && c.status <= 2, `${tag}: centred in its container at ${viewport.width} px (${c.all.toFixed(1)} px off; the words ${c.status.toFixed(1)})`);
  ok(await status() === '1–10 of 47' && await pg.locator('[role="status"]').count() === 1 && await pg.getAttribute('aria-label') === 'Test rows', `${tag}: "1–10 of 47", a status, named for the list`);
  ok(await prev.isDisabled() && await next.isEnabled(), `${tag}: on the first page Previous is off`);
  const sizes = await pg.locator('.pager-btn').evaluateAll((bs) => bs.map((b) => { const r = b.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; }));
  ok(sizes.length === 2 && sizes.every(([w, hh]) => w >= 40 && hh >= 40), `${tag}: the arrows are at least 40 by 40 (${sizes.map((s) => s.join('×')).join(', ')})`);
  ok(await pg.evaluate((p) => p.textContent.replace(/[‹›\s]/g, '')) === '1–10of47', `${tag}: nothing but the two arrows and the words`);
  await page.screenshot({ path: `${OUT}/${mobile ? '' : 'desk/'}pager-${tag}.png` });

  // The keyboard: Tab reaches the arrow that is on, Enter turns the page, and the arrow keeps the focus though it is drawn again.
  await page.evaluate(() => { const r = document.querySelector('#pager-test .t-row'); r.tabIndex = 0; r.focus(); });
  await page.keyboard.press('Tab');
  ok(await page.evaluate(() => document.activeElement.getAttribute('aria-label')) === 'Next page', `${tag}: Tab goes to Next page (Previous is off)`);
  await page.keyboard.press('Enter');
  ok(await status() === '11–20 of 47' && await page.evaluate(() => document.activeElement.getAttribute('aria-label')) === 'Next page' && await prev.isEnabled(),
    `${tag}: Enter turns the page ("${await status()}") and Next page keeps the focus`);
  await page.keyboard.press('Shift+Tab');
  ok(await page.evaluate(() => document.activeElement.getAttribute('aria-label')) === 'Previous page', `${tag}: Shift+Tab goes to Previous page`);
  await page.keyboard.press('Space');
  ok(await status() === '1–10 of 47' && await page.evaluate(() => document.activeElement.getAttribute('aria-label')) === 'Next page',
    `${tag}: Space turns back; at the first page the focus goes to the arrow still on`);

  // The last page: Next is off, the words say what is left.
  for (let i = 0; i < 4; i += 1) await next.click();
  ok(await status() === '41–47 of 47' && await next.isDisabled() && await prev.isEnabled() && await page.locator('#pager-test .t-row').count() === 7, `${tag}: the last page: "41–47 of 47", seven rows, Next off`);
  c = await centre(page);
  ok(c.all <= 2, `${tag}: still centred on the last page (${c.all.toFixed(1)} px off)`);

  // All fits on one page: no pager. And none at all for an empty list.
  await mount(page, 10);
  ok(await page.locator('#pager-test .pager').isHidden() && await page.locator('#pager-test .t-row').count() === 10, `${tag}: ten rows fit one page: no pager`);
  await mount(page, 11);
  ok(await page.locator('#pager-test .pager').isVisible() && await status() === '1–10 of 11', `${tag}: eleven rows: "1–10 of 11"`);
  await mount(page, 0);
  ok(await page.locator('#pager-test .pager').isHidden(), `${tag}: an empty list: no pager`);

  // In a narrow box set to one side, it is centred in the box, not in the page.
  await mount(page, 47, { narrow: true });
  c = await centre(page);
  ok(c.all <= 2, `${tag}: centred in a narrow box set to one side (${c.all.toFixed(1)} px off)`);

  // The place: far down a long page, the last page is shorter. The arrow pressed stays where it was on the screen,
  // and the top of the list is in view afterwards, on the way there and back.
  await mount(page, 47, { above: 900, page: 3 });
  await page.locator('#pager-test .pager').scrollIntoViewIfNeeded(); await page.waitForTimeout(150);
  const yBefore = await next.evaluate((b) => b.getBoundingClientRect().top);
  await next.click(); await page.waitForTimeout(150);
  const after = await page.evaluate(() => ({ y: document.querySelector('#pager-test .pager-btn').getBoundingClientRect().top, top: document.getElementById('pager-test').getBoundingClientRect().top, h: window.innerHeight }));
  ok(Math.abs(after.y - yBefore) <= 2, `${tag}: on a shorter page the arrows stay where they were on the screen (${Math.round(yBefore)} → ${Math.round(after.y)} px)`);
  ok(after.top >= 0 && after.top < after.h, `${tag}: and the top of the list is in view (${Math.round(after.top)} px)`);
  await prev.click(); await page.waitForTimeout(150);
  const back = await page.evaluate(() => ({ top: document.getElementById('pager-test').getBoundingClientRect().top, h: window.innerHeight }));
  ok(back.top >= 0 && back.top < back.h, `${tag}: back on a full page the top of the list is in view too (${Math.round(back.top)} px)`);

  // Every look: centred, the arrows big enough, the words readable against the page.
  for (const [look, theme] of [['glass', 'dark'], ['glass', 'light'], ['hud', 'dark'], ['warm', 'light'], ['paper', 'light'], ['pop', 'light']]) {
    await page.evaluate(([l, t]) => { const d = document.documentElement; d.dataset.look = l; d.dataset.theme = t; d.dataset.mode = t; }, [look, theme]);
    await mount(page, 47, { card: true, page: 1 });
    await page.waitForTimeout(100);
    c = await centre(page);
    const s2 = await page.locator('#pager-test .pager-btn').evaluateAll((bs) => bs.map((b) => { const r = b.getBoundingClientRect(); return Math.min(r.width, r.height); }));
    const seen = await page.locator('#pager-test .pager-status').evaluate((e) => { const cs = getComputedStyle(e); return cs.color !== 'rgba(0, 0, 0, 0)' && Number(cs.opacity) > 0.5 && parseFloat(cs.fontSize) >= 12; });
    ok(c.all <= 2 && s2.every((x) => x >= 40) && seen, `${tag} ${look} ${theme}: centred (${c.all.toFixed(1)} px), arrows ${Math.round(Math.min(...s2))} px, the words show`);
    if (tag === 'phone') await page.locator('#pager-test').screenshot({ path: `${OUT}/pager-${look}-${theme}.png` });
  }
  await page.close();
}

// Pages that break where the rows say (dayPages, whole days): the same pager, "size" a list of each page's first row.
{ const page = await browser.newPage();
  await page.goto(`${BASE}/#/settings/sites`); await page.waitForSelector('.site-row');
  const r = await page.evaluate(async () => {
    const app = [...document.querySelectorAll('script[type="module"]')].map((s) => s.src).find((s) => /\/app\.js/.test(s));
    const { dayPages, pageOf, pageCount, clampPage, pageWords } = await import(new URL('./pager.js', app).href);
    const rows = (counts) => counts.flatMap((n, d) => Array.from({ length: n }, (_, i) => ({ d, i })));
    const day = (x) => x.d;
    const r12 = rows([4, 7, 1]), r17 = rows([2, 13, 2]);
    const b = dayPages(r12, day, 10), big = dayPages(r17, day, 10);
    return { b, big, one: dayPages([], day, 10), none: dayPages(rows([1, 1, 1]), () => null, 2), fit: dayPages(rows([3, 3, 4]), day, 10),
      p2: pageOf(r12, 1, b).length, count: pageCount(12, b), clamp: clampPage(9, 12, b), w0: pageWords(12, 0, b), w1: pageWords(12, 1, b),
      bigWords: [0, 1, 2].map((p) => pageWords(17, p, big)), numeric: [pageWords(47, 1, 10), pageCount(47, 10)] };
  });
  ok(JSON.stringify(r.b) === '[0,4]' && JSON.stringify(r.big) === '[0,2,15]', `dayPages: a day that would be cut starts the next page; a day over a page is one page (${r.b} | ${r.big})`);
  ok(JSON.stringify(r.one) === '[0]' && JSON.stringify(r.fit) === '[0]' && JSON.stringify(r.none) === '[0,2]', `dayPages: nothing is one page; all that fits is one; rows without a day pack to the size (${r.one} | ${r.fit} | ${r.none})`);
  ok(r.p2 === 8 && r.count === 2 && r.clamp === 1 && r.w0 === '1–4 of 12' && r.w1 === '5–12 of 12', `a list of page starts: pages, rows and words (${r.w0} | ${r.w1})`);
  ok(r.bigWords.join(' | ') === '1–2 of 17 | 3–15 of 17 | 16–17 of 17' && r.numeric[0] === '11–20 of 47' && r.numeric[1] === 5, `the words of a page of thirteen; a plain size works as before (${r.bigWords.join(' | ')})`);
  await page.close(); }
ok(errs.length === 0, `no page errors ${errs.join(' | ')}`);
await browser.close();
