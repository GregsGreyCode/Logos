// Timers (Greg, 2 Dec; gateway/timers_api.py): the Home widget lists the household's timers with a big countdown that
// runs in the browser, pause, +1 min, cancel; a ringing one flashes with Stop; quick ones to start (1, 3, 5, 10, 15 min)
// and Custom; "No timers" when there are none. A ringing timer is in Notifications with Stop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const KINDS = { widgets: [{ id: 'timers', name: 'Timers', who: 'home', refresh: 15, set_up: true, can_set_up: true, fields: [],
  about: 'Your household’s timers.' }] };

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const page = await browser.newPage({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const now = () => Date.now() / 1000;
  let timers = [
    { id: 'p1', label: 'pasta', kind: 'timer', duration: 480, end: now() + 300, left: 300, state: 'running', who: 'greg', where: 'speaker' },
    { id: 'e1', label: 'eggs', kind: 'timer', duration: 360, end: now() - 5, left: 0, state: 'ringing', who: '', where: 'speaker', rang_at: now() - 5 },
    { id: 'b1', label: '', kind: 'timer', duration: 600, end: now() + 400, left: 400, state: 'paused', who: 'greg', where: '' },
  ];
  const posts = [];
  const listing = () => ({ state: timers.some((t) => t.state === 'ringing') ? 'needs' : 'ok', timers, now: now(), at: now(),
    summary: timers.some((t) => t.state === 'ringing') ? '1 ringing' : timers.length ? `${timers.length} running` : '' });
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    me.prefs.widgets = ['timers']; me.prefs.widgets_v2 = true; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/widgets', (r) => r.fulfill({ json: KINDS }));
  await page.route('**/api/v2/widgets/timers', (r) => r.fulfill({ json: listing() }));
  await page.route(/\/api\/v2\/timers(\/.*)?$/, (r) => {
    const req = r.request(), path = new URL(req.url()).pathname;
    if (req.method() === 'POST') {
      const body = req.postDataJSON() || {};
      posts.push([path, body]);
      const m = path.match(/\/api\/v2\/timers\/(\w+)\/(\w+)$/);
      if (m) {
        const t = timers.find((x) => x.id === m[1]);
        if (m[2] === 'stop' || m[2] === 'cancel') timers = timers.filter((x) => x.id !== m[1]);
        else if (m[2] === 'add' && t) { t.end += body.seconds; t.left += body.seconds; t.duration += body.seconds; }
        else if (m[2] === 'pause' && t) { t.state = 'paused'; t.left = t.end - now(); }
        else if (m[2] === 'resume' && t) { t.state = 'running'; t.end = now() + t.left; }
      } else {
        const secs = body.seconds || 420;
        timers.push({ id: `n${timers.length}`, label: body.label || '', kind: 'timer', duration: secs, end: now() + secs, left: secs, state: 'running', who: 'greg', where: '' });
      }
    }
    return r.fulfill({ json: listing() });
  });
  await page.goto(`${base}/#/home`); await page.waitForTimeout(2500);

  const wdg = page.locator('section.w-timers');
  ok(await wdg.count() === 1, `${n}: the Timers widget is on Home`);
  const rows = wdg.locator('.w-timer');
  ok(await rows.count() === 3, `${n}: three timers (${await rows.count()})`);
  const pasta = rows.filter({ hasText: 'pasta' });
  const first = await pasta.locator('.w-timer-clock').textContent();
  await page.waitForTimeout(2100);
  const later = await pasta.locator('.w-timer-clock').textContent();
  ok(/^\d+:\d\d$/.test(first) && first !== later, `${n}: the countdown runs in the browser (${first} -> ${later})`);
  const big = await pasta.locator('.w-timer-clock').evaluate((e) => parseFloat(getComputedStyle(e).fontSize));
  ok(big >= 24, `${n}: the countdown is big (${big}px)`);
  const eggs = rows.filter({ hasText: 'eggs' });
  ok(await eggs.evaluate((e) => e.classList.contains('ringing')) && await eggs.getByRole('button', { name: /^Stop/ }).count() === 1,
    `${n}: the ringing one flashes, with Stop`);
  ok(await wdg.evaluate((e) => e.closest('section').classList.contains('needs')), `${n}: a ringing timer makes the widget need you`);
  ok(/Paused/.test(await rows.filter({ hasText: '10 min' }).textContent()) && await rows.filter({ hasText: '10 min' }).getByRole('button', { name: /^Resume/ }).count() === 1,
    `${n}: an unnamed paused one says so, with Resume`);
  await page.screenshot({ path: `${OUT}/timers-widget-${n}.png`, fullPage: !mob });

  await eggs.getByRole('button', { name: /^Stop/ }).click(); await page.waitForTimeout(400);
  ok(posts.some(([p]) => p === '/api/v2/timers/e1/stop') && await rows.count() === 2, `${n}: Stop stops it`);
  await pasta.getByRole('button', { name: /^\+1 min/ }).click(); await page.waitForTimeout(400);
  ok(posts.some(([p, b]) => p === '/api/v2/timers/p1/add' && b.seconds === 60), `${n}: +1 min adds a minute`);
  await pasta.getByRole('button', { name: /^Pause/ }).click(); await page.waitForTimeout(400);
  ok(posts.some(([p]) => p === '/api/v2/timers/p1/pause') && /Paused/.test(await pasta.textContent()), `${n}: Pause pauses it`);
  await wdg.getByRole('button', { name: 'Start a 5-minute timer' }).click(); await page.waitForTimeout(400);
  ok(posts.some(([p, b]) => p === '/api/v2/timers' && b.seconds === 300) && await rows.count() === 3, `${n}: a quick 5 min starts one`);
  await wdg.getByRole('button', { name: 'Custom' }).click(); await page.waitForTimeout(200);
  await wdg.locator('.w-timer-len').fill('7');
  await wdg.locator('.w-timer-label').fill('Rice');
  await wdg.getByRole('button', { name: 'Start', exact: true }).click(); await page.waitForTimeout(400);
  ok(posts.some(([p, b]) => p === '/api/v2/timers' && b.seconds === 420 && b.label === 'Rice'), `${n}: Custom: 7 (minutes) and a name`);
  const fits = await page.$$eval('section.home-widget-kind', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth + 0.5));
  ok(fits, `${n}: the widget fits the screen`);

  // None left: "No timers" and the quick ones.
  await rows.filter({ hasText: 'Rice' }).getByRole('button', { name: /^✕/ }).click(); await page.waitForTimeout(400);
  ok(posts.some(([p]) => /\/api\/v2\/timers\/n\d+\/cancel$/.test(p)) && await rows.filter({ hasText: 'Rice' }).count() === 0, `${n}: ✕ cancels one`);
  timers = [];
  await page.reload(); await page.waitForTimeout(2200);
  ok(/No timers/.test(await wdg.textContent()) && await wdg.locator('.w-timer-add').count() === 6, `${n}: none: "No timers" and the quick buttons`);
  await page.screenshot({ path: `${OUT}/timers-widget-none-${n}.png`, fullPage: !mob });
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}

// Notifications: a ringing timer waits there, with Stop.
{
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  let ringing = true; const posts = [];
  const item = { id: 'timer:e1', kind: 'timer', type: 'needs', ts: Date.now() / 1000 - 30, timer: 'e1', title: 'Eggs timer is ringing',
    text: 'Set at the house speaker for 6 minutes.', link: '#/home' };
  await page.route('**/api/v2/notifications', (r) => r.fulfill({ json: { items: ringing ? [item] : [], seen_until: 0, read_ids: [] } }));
  await page.route('**/api/v2/timers/*/*', (r) => { posts.push(new URL(r.request().url()).pathname); ringing = false;
    r.fulfill({ json: { timers: [], now: Date.now() / 1000 } }); });
  await page.goto(`${base}/#/noticeboard`); await page.waitForTimeout(2500);
  const card = page.locator('.notifications .timer-ask');
  ok(await card.count() === 1 && /Eggs timer is ringing/.test(await card.textContent()), 'notifications: the ringing timer is under Needs you');
  await page.screenshot({ path: `${OUT}/timers-notification-phone.png` });
  await card.getByRole('button', { name: 'Stop' }).click(); await page.waitForTimeout(2200);
  ok(posts.includes('/api/v2/timers/e1/stop') && await page.locator('.notifications .timer-ask').count() === 0, 'notifications: Stop stops it and it goes');
  ok(errs.length === 0, `notifications: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
