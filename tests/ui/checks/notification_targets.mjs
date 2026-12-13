// Where a tapped notification lands (13 Dec: the model-switch notification opened Models at its top, not at the
// proposal). #/models/manage?at=<panel> brings that panel into view and flashes it, even if its row was folded; with
// no ?at= the tab starts at its top; an unknown id does nothing; a speaker-claim alert's old "#/notifications" was no screen.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const panelAt = (page, id) => page.evaluate((id) => {
  const el = document.querySelector(`.md-manage [data-panel="${id}"]`);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  return { top: Math.round(r.top), bottom: Math.round(r.bottom), vh: innerHeight, shown: el.getClientRects().length > 0, flash: el.classList.contains('at-flash') };
}, id);
// How far the page is scrolled: the document, or the pane that scrolls on a wide screen.
const scrollTop = (page) => page.evaluate(() => {
  let top = (document.scrollingElement || document.documentElement).scrollTop;
  for (let p = document.getElementById('view'); p && p !== document.body; p = p.parentElement) top = Math.max(top, p.scrollTop);
  return top;
});

for (const [w, hgt, mob, n] of [[390, 844, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const open = async (hash) => { await page.goto('about:blank'); await page.goto(`${BASE}/${hash}`); await page.waitForSelector('.md-manage .md-panel'); await page.waitForTimeout(1500); };

  await open('#/models/manage');
  { const t = await scrollTop(page); ok(t < 40, `${n}: #/models/manage alone stays at the top (scrolled ${t})`); }

  for (const [at, what] of [['ground', 'the model-switch proposal and the night that compared nothing'], ['pc', 'the Model PC alert']]) {
    await open(`#/models/manage?at=${at}`);
    const v = await panelAt(page, at);
    ok(v && v.shown && v.top > -8 && v.top < 200, `${n}: ?at=${at} (${what}) is scrolled to, near the top of the screen (top ${v && v.top})`);
    ok(v && v.flash, `${n}: ?at=${at} is flashed`);
    await page.waitForTimeout(2600);
    ok(!(await panelAt(page, at)).flash, `${n}: the flash ends by itself`);
  }
  await open('#/models/manage?at=ground');
  ok(await page.locator('.md-manage [data-panel="ground"] h3').first().isVisible(), `${n}: the Testing ground panel is what is on screen`);

  // A folded row is opened for the link.
  await open('#/models/manage');
  await page.locator('.md-group[data-group="manage-pause"] .md-fold').click(); await page.waitForTimeout(300);
  ok(!(await panelAt(page, 'ground')).shown, `${n}: set up: the Pausing and testing row is folded`);
  await page.evaluate(() => { location.hash = '#/home'; }); await page.waitForTimeout(500);
  await page.evaluate(() => { location.hash = '#/models/manage?at=ground'; }); await page.waitForSelector('.md-manage .md-panel'); await page.waitForTimeout(1500);
  const f = await panelAt(page, 'ground');
  ok(f && f.shown && f.top > -8 && f.top < 200, `${n}: a folded row is opened and the panel shown when a notification points at it`);

  await open('#/models/manage?at=nonsense');
  { const t = await scrollTop(page); ok(t < 40 && await page.locator('.md-manage').isVisible(), `${n}: an unknown ?at= leaves the page as it is (scrolled ${t})`); }

  for (const [hash, what] of [['#/noticeboard', 'Notifications (speaker claim, timers, requests)'], ['#/settings/voice', 'Settings › Your voice'],
    ['#/settings/health', 'Settings › Health'], ['#/agents/household/settings', "the agent's Settings (Start)"]]) {
    await page.goto('about:blank'); await page.goto(`${BASE}/${hash}`); await page.waitForSelector('.page'); await page.waitForTimeout(800);
    const t = await page.locator('#view').innerText();
    ok(!/coming soon|not built yet/i.test(t) && t.trim().length > 20, `${n}: ${hash} (${what}) opens a real screen`);
  }
  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
