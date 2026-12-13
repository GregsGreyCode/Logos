// Models › Live when the model server does not answer (7 Dec, redone 13 Dec): State says why (Game), an alert row gives the reason in plain
// words (the AI computer's watcher named a game), never the error's name; the model's panel is still there, tagged Off.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { mkdirSync } from 'fs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
mkdirSync(`${OUT}/models`, { recursive: true });
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const URL = `${BASE}/#/models/live`;
const post = (p, b) => fetch(`${BASE}${p}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }).then((r) => r.json());
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const noScroll = (page) => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1);
const tiles = (page) => page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.ml .vz-stat')].map((t) => [t.querySelector('.vz-l').textContent, t.innerText.replace(/\s+/g, ' ').slice(t.querySelector('.vz-l').textContent.length).trim()])));
const facts = (page) => page.evaluate(() => Object.fromEntries([...document.querySelectorAll('.ml .m-fact')].map((f) => [f.querySelector('.l').textContent, f.innerText.replace(/\s+/g, ' ').slice(f.querySelector('.l').textContent.length).trim()])));
const open = async (opts, setup, url = URL) => {
  const ctx = await browser.newContext(opts); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  if (setup) await setup(page);
  await page.goto(url); await page.waitForSelector('.ml .m-fact, .ml .ml-alert', { timeout: 8000 }); await page.waitForTimeout(1500);
  return { ctx, page, errs };
};

// ---- the model off: State Off, an alert with the reason in plain words, the panel still there ----
{
  const TEXT = 'The AI computer is running a game (somegame), so its model server is stopped. The agents answer again when the game is closed.';
  for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
    const { ctx, page, errs } = await open({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob }, (p) => p.route('**/api/v2/models/local', async (r) => {
      const res = await r.fetch(); const d = await res.json(); const s = d.servers[0];
      d.servers = [{ server: s.server, want: s.want, up: false, hardware: s.hardware, off: 'game', title: 'Busy with a game', error: TEXT, error_kind: 'URLError', advice: [] }];
      await r.fulfill({ json: d });
    }));
    const al = page.locator('.ml-alert');
    ok(await al.count() === 1 && /Busy with a game/.test(await al.textContent()) && (await al.textContent()).includes(TEXT), `${n} off: an alert row with the title and the reason`);
    ok(!(await page.locator('.ml').textContent()).includes('URLError'), `${n} off: the error's name is not shown`);
    ok(/^Game/.test((await tiles(page))['State'] || ''), `${n} off: State says Game (${(await tiles(page))['State']})`);
    ok(await page.locator('.ml-loaded-box h3').textContent().then((x) => /Busy with a game/.test(x)) && await page.locator('.m-tag.bad').count() === 1, `${n} off: the panel is there, tagged Off`);
    ok(await noScroll(page), `${n} off: no sideways scroll`);
    await page.screenshot({ path: `${OUT}/models/live-off-${n}.png`, fullPage: true });
    ok(!errs.length, `${n} off: no page errors ${errs.join('; ')}`);
    await ctx.close();
  }
}

await browser.close();
