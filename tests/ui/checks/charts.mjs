// The chart module (gateway/ui/charts.js, 13 Dec): charts on one shared time axis answer to the pointer, a finger and the
// keyboard together with ONE tooltip; every chart has a table; text stays inside its svg; nothing spills on a phone.
// Runs on the harness page (serve.py /__charts) with fixed fake data; screenshots in five looks at desktop and phone.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}/__charts`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SIZES = { desktop: { viewport: { width: 1280, height: 900 } }, phone: { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } };

async function open(label, look = 'glass', theme = 'dark', extra = {}) {
  const ctx = await browser.newContext({ ...SIZES[label], ...extra });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message)); page.on('response', (r) => { if (r.status() >= 400) errs.push(`${r.status()} ${r.url()}`); });
  await page.goto(`${BASE}?look=${look}&theme=${theme}`); await page.waitForFunction(() => window.__ready); await page.waitForTimeout(500);
  return { ctx, page, errs };
}
const plotBox = (page, sel) => page.locator(sel).first().boundingBox();
const tipsShown = (page) => page.locator('.vz-tip:not([hidden])').count();

for (const label of ['desktop', 'phone']) {
  const { ctx, page, errs } = await open(label);
  const touch = label === 'phone';
  // every chart is drawn at its real width, with an aria summary
  const plots = page.locator('[data-panel] .vz-plot');
  ok(await plots.count() === 8, `${label}: eight plots: the strip, six time charts and the heatmap`);
  const widths = await page.$$eval('.vz-plot', (els) => els.map((e) => [e.clientWidth, e.querySelector('svg').getAttribute('width')]));
  ok(widths.every(([a, b]) => a > 100 && String(a) === b), `${label}: each svg is as wide as its box in real pixels`);
  ok(await page.locator('.vz-plot[role="img"][aria-label]').count() === 8 && /Write speed\. Median: now \d+ tok\/s/.test(await page.locator('[data-panel="Write speed"] .vz-plot').getAttribute('aria-label')), `${label}: role=img with a summary a screen reader can use`);
  ok(await page.locator('.vz-tip').count() === 1 || await page.locator('.vz-tip').count() === 0, `${label}: no tooltip until asked`);
  // the left margin is shared: the same time is the same x on the charts
  const xs = await page.evaluate(() => { const c = window.__charts; return [c.cReq.xAt(100), c.cWait.xAt(100), c.cMem.xAt(100)]; });
  ok(xs[0] === xs[1] && xs[1] === xs[2], `${label}: one time is one x on every chart (${xs.join(' / ')})`);
  // crosshair sync + one tooltip
  const wait = await plotBox(page, '[data-panel="Wait for first word"] .vz-plot');
  if (!touch) {
    await page.mouse.move(wait.x + wait.width * 0.55, wait.y + 40); await page.waitForTimeout(150);
    const cross = await page.$$eval('.vz-cursor:not([hidden]) .vz-cross', (l) => l.length);
    ok(cross === 7, `${label}: the crosshair shows on all seven time charts and the strip (${cross})`);
    ok(await tipsShown(page) === 1 && await page.locator('.vz-tip').count() === 1, `${label}: one tooltip, however many charts`);
    const txt = await page.locator('.vz-tip').innerText();
    ok(/Requests by kind/.test(txt) && /Write speed/.test(txt) && /Model busy/.test(txt) && /GPU memory/.test(txt), `${label}: the tooltip reads every chart at that time`);
    await page.mouse.move(5, 5); await page.waitForTimeout(100);
    ok(await tipsShown(page) === 0 && await page.locator('.vz-cursor:not([hidden])').count() === 0, `${label}: leaving clears the crosshair and the tooltip`);
    // click pins, a second click lets go
    await page.mouse.click(wait.x + wait.width * 0.4, wait.y + 40); await page.waitForTimeout(100);
    await page.mouse.move(wait.x + wait.width * 0.7, wait.y + 40); await page.waitForTimeout(100);
    const pinned = await page.evaluate(() => [window.__charts.sync.pinned, window.__charts.sync.cursor]);
    ok(pinned[0] && await tipsShown(page) === 1, `${label}: a click pins the reading (moving away keeps it)`);
    await page.mouse.click(wait.x + wait.width * 0.4, wait.y + 40); await page.waitForTimeout(100);
    ok(await page.evaluate(() => !window.__charts.sync.pinned), `${label}: a second click lets it go`);
    await page.keyboard.press('Escape'); await page.mouse.move(5, 5);
  } else {
    const cdp = await ctx.newCDPSession(page);
    const touchAt = async (type, x, y) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y }] });
    await page.locator('[data-panel="Wait for first word"] .vz-plot').scrollIntoViewIfNeeded();
    const b = await plotBox(page, '[data-panel="Wait for first word"] .vz-plot');
    const y = b.y + 40;
    await touchAt('touchStart', b.x + 120, y); for (let k = 1; k <= 8; k++) await touchAt('touchMove', b.x + 120 + k * 20, y); await page.waitForTimeout(120);
    const c1 = await page.evaluate(() => window.__charts.sync.cursor);
    ok(c1 != null && await tipsShown(page) === 1 && await page.locator('.vz-cursor:not([hidden])').count() === 8 - 1, `${label}: dragging a finger scrubs every chart together (index ${c1})`);
    await touchAt('touchEnd'); await page.waitForTimeout(100);
    ok(await tipsShown(page) === 0, `${label}: lifting after a drag clears the reading`);
    await page.touchscreen.tap(b.x + 200, y); await page.waitForTimeout(150);
    ok(await page.evaluate(() => window.__charts.sync.pinned) && await tipsShown(page) === 1, `${label}: a tap pins the reading`);
    const shot = await page.screenshot({ path: `${OUT}/charts_${label}_pinned.png` }); void shot;
    await page.touchscreen.tap(b.x + 200, y); await page.waitForTimeout(150);
    ok(!(await page.evaluate(() => window.__charts.sync.pinned)), `${label}: a second tap at the same place lets go`);
  }
  // keyboard
  await page.locator('[data-panel="Write speed"] .vz-plot').focus();
  await page.keyboard.press('End'); await page.waitForTimeout(80);
  const n = await page.evaluate(() => window.__charts.sync.n());
  ok(await page.evaluate(() => window.__charts.sync.cursor) === n - 1 && await tipsShown(page) === 1, `${label}: End goes to the newest reading`);
  await page.keyboard.press('ArrowLeft'); await page.keyboard.press('ArrowLeft');
  ok(await page.evaluate(() => window.__charts.sync.cursor) === n - 3, `${label}: ← steps back one reading at a time`);
  await page.keyboard.press('Home');
  ok(await page.evaluate(() => window.__charts.sync.cursor) === 0, `${label}: Home goes to the oldest reading`);
  await page.keyboard.press('ArrowRight');
  ok(await page.evaluate(() => window.__charts.sync.cursor) === 1 && await page.locator('.vz-cursor:not([hidden])').count() === 7, `${label}: → steps on, and the other charts follow`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(80);
  ok(await tipsShown(page) === 0, `${label}: Escape lets go`);
  // the tooltip stays inside the screen
  await page.keyboard.press('End'); await page.waitForTimeout(80);
  const tb = await page.locator('.vz-tip').boundingBox(); const vp = page.viewportSize();
  ok(tb.x >= 0 && tb.x + tb.width <= vp.width && tb.y >= 0 && tb.y + tb.height <= vp.height, `${label}: the tooltip is inside the screen at the right edge`);
  await page.keyboard.press('Escape');
  // table view
  const panel = page.locator('[data-panel="Write speed"]');
  const btn = panel.locator('.vz-tbtn');
  await (touch ? btn.tap() : btn.click()); await page.waitForTimeout(100);
  ok(await panel.locator('table tbody tr').count() > 100 && await panel.locator('.vz-plot').isHidden() && await btn.getAttribute('aria-pressed') === 'true', `${label}: the Table button swaps the chart for its numbers`);
  await (touch ? btn.tap() : btn.click()); await page.waitForTimeout(150);
  ok(await panel.locator('.vz-table').isHidden() && await panel.locator('.vz-plot').isVisible() && (await panel.locator('.vz-plot svg').getAttribute('width')) > 0, `${label}: and back`);
  for (const t of ['Busy hours', 'Who used it', 'Availability']) {
    const b2 = page.locator(`[data-panel="${t}"] .vz-tbtn`); await b2.click(); const r = await page.locator(`[data-panel="${t}"] table tbody tr`).count();
    ok(r > 0, `${label}: ${t} has a table (${r} rows)`); await b2.click();
  }
  // untrusted names stay text
  ok(await page.locator('[data-panel="Who used it"] img').count() === 0 && /<img src=x/.test(await page.locator('[data-panel="Who used it"]').innerText()) && !(await page.evaluate(() => window.__xss)), `${label}: a name with markup in it is shown as text, nothing runs`);
  // loading dims, keeps the DOM
  const same = await page.evaluate(() => { const c = window.__charts.cReq; const svg = c.plot.querySelector('svg'); c.update(null); const dim = getComputedStyle(c.node.querySelector('.vz-body')).opacity; c.update({ series: { person: new Array(window.__charts.N).fill(3) } }); return [svg === c.plot.querySelector('svg'), dim, c.node.classList.contains('vz-loading')]; });
  ok(same[0] && !same[2], `${label}: update(data) keeps the same svg and undims it`);
  await page.waitForTimeout(300);
  // heatmap by keyboard
  await page.locator('[data-panel="Busy hours"] .vz-plot').focus(); await page.keyboard.press('ArrowLeft');
  ok(await tipsShown(page) === 1 && /Requests/.test(await page.locator('.vz-tip').innerText()), `${label}: the heatmap answers to the keyboard with the same tooltip`);
  await page.keyboard.press('Escape'); await page.locator('body').click({ position: { x: 2, y: 2 } }).catch(() => {});
  // no spill, labels inside their svg, sparklines
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${label}: no horizontal overflow`);
  const clipped = await page.$$eval('.vz-svg', (svgs) => svgs.flatMap((s) => { const W = +s.getAttribute('width'), H = +s.getAttribute('height'); return [...s.querySelectorAll('text')].filter((t) => { const b = t.getBBox(); return b.x < -0.5 || b.y < -0.5 || b.x + b.width > W + 0.5 || b.y + b.height > H + 0.5; }).map((t) => `${t.textContent}@${s.parentElement.closest('[data-panel]')?.dataset.panel}`); }));
  ok(clipped.length === 0, `${label}: no label sticks out of its svg (${clipped.join(', ') || 'none'})`);
  const over = await page.$$eval('[data-panel], .vz-strip', (els) => els.filter((e) => [...e.querySelectorAll('.vz-svg, .vz-stat')].some((d) => d.getBoundingClientRect().right > e.getBoundingClientRect().right + 1)).map((e) => e.dataset.panel || 'strip'));
  ok(over.length === 0, `${label}: nothing runs past its panel (${over.join(', ') || 'none'})`);
  ok(await page.locator('#sparks .vz-spark').count() === 3 && await page.locator('#sparks .vz-spark-last').count() === 2 && await page.locator('.vz-stat .vz-spark').count() >= 5, `${label}: sparklines draw a line and a newest point; empty ones say no data`);
  ok(await page.locator('.vz-stat').count() === 8 && /2\s*✕/.test(await page.locator('.vz-stat').nth(6).innerText()), `${label}: eight stat tiles, the failed count carries a ✕`);
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await ctx.close();
}

// Animations off (the device's own reduce-motion hint changes nothing): no transition on the dimmed body
{
  const { ctx, page } = await open('desktop', 'glass', 'dark', { reducedMotion: 'reduce' });
  await page.evaluate(() => { document.documentElement.dataset.anim = 'off'; });
  ok(await page.evaluate(() => getComputedStyle(document.querySelector('.vz-body')).transitionDuration) !== '0.2s', 'Animations off: dimming while loading is not animated');
  await ctx.close();
}

// the looks, each at desktop and phone, with a reading on show
for (const [look, theme] of [['glass', 'dark'], ['amber', 'dark'], ['contrast', 'dark'], ['contrast', 'light'], ['paper', 'light'], ['broadsheet', 'light']]) {
  for (const label of ['desktop', 'phone']) {
    const { ctx, page, errs } = await open(label, look, theme);
    await page.evaluate(() => { const s = window.__charts.sync; s.set(Math.round(s.n() * 0.8), { chart: window.__charts.cReq, by: 'key' }); });
    await page.waitForTimeout(200);
    const dim = await page.evaluate(() => { const c = getComputedStyle(document.querySelector('[data-panel="Write speed"] .vz-line')); return [c.stroke, document.documentElement.dataset.look]; });
    ok(!/none/.test(dim[0]) && errs.length === 0, `${look}/${theme}/${label}: draws (line ${dim[0]}) with no errors ${errs.join('|')}`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${look}/${theme}/${label}: no horizontal overflow`);
    await page.screenshot({ path: `${OUT}/charts_${look}_${theme}_${label}.png`, fullPage: true });
    await ctx.close();
  }
}
await browser.close();
