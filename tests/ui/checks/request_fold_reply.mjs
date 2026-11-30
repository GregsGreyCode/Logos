// Greg, 30 Nov: a request waiting on you is one line on Home until clicked, and a reminder or shared change can be
// answered in your own words (Reply) as well as accepted or declined. And the desktop grid tidies itself for a new width.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
const long = 'Could you remind Greg to look at the idea of a shared shopping list that both of us can tick off from our phones, '
  + 'with the aisles grouped the way the big supermarket lays them out, and a way to say who is going to the shops this week?';
const req = { id: 41, ts: now - 600, from: 'bere', to: 'greg', from_name: "Béré's agent", to_name: "Greg's agent", kind: 'reminder',
  text: long, urgent: false, status: 'open', to_mine: true, from_mine: false, expires_at: now + 80000 };

for (const [w, hgt, mobile, tag] of [[412, 915, true, 'phone'], [1440, 900, false, 'desk']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push((e.stack || e.message).split('\n').slice(0, 2).join(' < ')));
  const posts = [];
  let answered = false;
  await page.route(/\/api\/v2\/noticeboard(\?.*)?$/, (r) => r.fulfill({ json: { waiting: answered ? [] : [req], log: [req] } }));
  await page.route('**/api/v2/noticeboard/*/answer', (r) => { posts.push(r.request().postDataJSON()); answered = true; r.fulfill({ json: { ok: true, delegated: false } }); });
  await page.goto(`${base}/#/home`); await page.waitForTimeout(2500);
  const card = page.locator('.home-waiting .req');
  ok(await card.count() === 1, `${tag}: the request is on Home`);
  const folded = await card.boundingBox();
  ok(folded && folded.height < 120, `${tag}: folded to a short card (${Math.round(folded?.height)} px)`);
  ok(!(await card.getByRole('button', { name: 'Reply' }).isVisible()), `${tag}: its answers wait until it is opened`);
  ok(await card.locator('.req-toggle').getAttribute('aria-expanded') === 'false', `${tag}: says it is folded`);
  await card.screenshot({ path: `${process.argv[2]}/request-folded-${tag}.png` });
  await card.locator('.req-toggle').click(); await page.waitForTimeout(200);
  const open = await card.boundingBox();
  ok(open.height > folded.height + 30, `${tag}: a click opens it (${Math.round(open.height)} px)`);
  const labels = await card.locator('.req-body > .row button').allTextContents();
  ok(JSON.stringify(labels) === JSON.stringify(['Accept and set reminder', 'Reply', 'Decline']), `${tag}: Accept, Reply, Decline (${labels.join(', ')})`);
  await card.getByRole('button', { name: 'Reply' }).click();
  const box = card.locator('textarea');
  ok(await box.isVisible(), `${tag}: Reply shows a box for your words`);
  await card.getByRole('button', { name: 'Send reply' }).click(); await page.waitForTimeout(150);
  ok(posts.length === 0 && (await card.locator('.result').textContent()).includes('Type the reply'), `${tag}: an empty reply is not sent`);
  await box.fill('That should be a feature request, not a reminder');
  await card.screenshot({ path: `${process.argv[2]}/request-reply-${tag}.png` });
  await card.getByRole('button', { name: 'Send reply' }).click(); await page.waitForTimeout(800);
  ok(posts[0]?.decision === 'replied' && posts[0]?.text === 'That should be a feature request, not a reminder', `${tag}: sends the reply (${JSON.stringify(posts[0])})`);
  ok(await page.locator('.home-waiting .req').count() === 0, `${tag}: then it is gone from Home`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${tag}: no sideways scroll`);
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}

// The desktop grid, arranged on a wide window, is tidied for a narrower one (nothing overlaps or hangs off the board),
// and is as arranged again when the window is back to its width.
{
  const ctx = await browser.newContext({ viewport: { width: 1900, height: 1000 } });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`${base}/#/home`); await page.waitForTimeout(2500);
  const places = () => page.$$eval('.home-widgets.free > .home-widget', (els) => els.filter((e) => e.offsetParent)
    .map((e) => { const r = e.getBoundingClientRect(); return { id: e.dataset.widget, x: r.x, y: r.y, w: r.width, h: r.height, col: e.style.gridColumn }; }));
  const overlaps = (ps) => ps.some((a, i) => ps.some((b, j) => j > i && a.x < b.x + b.w - 1 && b.x < a.x + a.w - 1 && a.y < b.y + b.h - 1 && b.y < a.y + a.h - 1));
  // Arranged here (Tidy up saves it, with this width)
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(300);
  await page.locator('.home-tidy').click(); await page.waitForTimeout(500);
  await page.locator('.home-edit-link').click(); await page.waitForTimeout(500);
  const wide = await places();
  ok(wide.length >= 3 && !overlaps(wide), `wide: ${wide.length} widgets, none overlapping`);
  await page.setViewportSize({ width: 1150, height: 1000 }); await page.waitForTimeout(900);
  const narrow = await places();
  const board = await page.locator('.home-widgets').boundingBox();
  ok(!overlaps(narrow), 'narrower: none overlapping');
  ok(narrow.every((p) => p.x + p.w <= board.x + board.width + 1), 'narrower: none hangs off the board');
  ok(JSON.stringify(narrow.map((p) => p.col)) !== JSON.stringify(wide.map((p) => p.col)), 'narrower: re-tidied for the new width');
  await page.screenshot({ path: `${process.argv[2]}/grid-refit-narrow.png` });
  await page.setViewportSize({ width: 1900, height: 1000 }); await page.waitForTimeout(900);
  const back = await places();
  ok(JSON.stringify(back.map((p) => p.col)) === JSON.stringify(wide.map((p) => p.col)), 'back at the width: as it was');
  ok(errs.length === 0, `grid: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
