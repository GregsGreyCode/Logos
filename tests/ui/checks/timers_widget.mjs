// Timers (2 Dec; gateway/timers_api.py): the Home widget lists the household's timers with a big countdown that
// runs in the browser, pause, +1 min, cancel; a ringing one flashes with Stop; quick ones to start (1, 3, 5, 10, 15 min)
// and Custom; "No timers" when there are none. A ringing timer is in Notifications with Stop.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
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
    { id: 'p1', label: 'pasta', kind: 'timer', duration: 480, end: now() + 300, left: 300, state: 'running', who: 'gary', where: 'speaker' },
    { id: 'e1', label: 'eggs', kind: 'timer', duration: 360, end: now() - 5, left: 0, state: 'ringing', who: '', where: 'speaker', rang_at: now() - 5 },
    { id: 'b1', label: '', kind: 'timer', duration: 600, end: now() + 400, left: 400, state: 'paused', who: 'gary', where: '' },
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
        timers.push({ id: `n${timers.length}`, label: body.label || '', kind: 'timer', duration: secs, end: now() + secs, left: secs, state: 'running', who: 'gary', where: '' });
      }
    }
    return r.fulfill({ json: listing() });
  });
  await page.goto(`${base}/#/home`);
  const wdg = page.locator('section.w-timers');
  const rows = wdg.locator('.w-timer');
  await until(async () => await rows.count() === 3);
  ok(await wdg.count() === 1, `${n}: the Timers widget is on Home`);
  ok(await rows.count() === 3, `${n}: three timers (${await rows.count()})`);
  const pasta = rows.filter({ hasText: 'pasta' });
  const first = await pasta.locator('.w-timer-clock').textContent();
  const later = await until(async () => { const t = await pasta.locator('.w-timer-clock').textContent(); return t !== first && t; }, 5000);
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

  await eggs.getByRole('button', { name: /^Stop/ }).click();
  ok(await until(async () => posts.some(([p]) => p === '/api/v2/timers/e1/stop') && await rows.count() === 2), `${n}: Stop stops it`);
  await pasta.getByRole('button', { name: /^\+1 min/ }).click();
  ok(await until(() => posts.some(([p, b]) => p === '/api/v2/timers/p1/add' && b.seconds === 60)), `${n}: +1 min adds a minute`);
  await pasta.getByRole('button', { name: /^Pause/ }).click();
  ok(await until(async () => posts.some(([p]) => p === '/api/v2/timers/p1/pause') && /Paused/.test(await pasta.textContent())), `${n}: Pause pauses it`);
  await wdg.getByRole('button', { name: 'Start a 5-minute timer' }).click();
  ok(await until(async () => posts.some(([p, b]) => p === '/api/v2/timers' && b.seconds === 300) && await rows.count() === 3), `${n}: a quick 5 min starts one`);
  await wdg.getByRole('button', { name: 'Custom' }).click();
  await wdg.locator('.w-timer-len').fill('7');
  // 7 Dec review: a tap on another timer drew the widget again and lost the form and what was typed.
  await pasta.getByRole('button', { name: /^\+1 min/ }).click();
  await until(() => posts.filter(([p]) => p === '/api/v2/timers/p1/add').length === 2);
  await page.waitForTimeout(300);
  ok(await wdg.locator('.w-timer-len').inputValue() === '7', `${n}: Custom keeps what was typed through a redraw`);
  await wdg.locator('.w-timer-label').fill('Rice');
  await wdg.getByRole('button', { name: 'Start', exact: true }).click();
  ok(await until(async () => posts.some(([p, b]) => p === '/api/v2/timers' && b.seconds === 420 && b.label === 'Rice') && await rows.filter({ hasText: 'Rice' }).count() === 1), `${n}: Custom: 7 (minutes) and a name`);
  const fits = await page.$$eval('section.home-widget-kind', (els) => els.every((e) => e.getBoundingClientRect().right <= innerWidth + 0.5));
  ok(fits, `${n}: the widget fits the screen`);

  // None left: "No timers" and the quick ones.
  await rows.filter({ hasText: 'Rice' }).getByRole('button', { name: /^✕/ }).click();
  ok(await until(async () => posts.some(([p]) => /\/api\/v2\/timers\/n\d+\/cancel$/.test(p)) && await rows.filter({ hasText: 'Rice' }).count() === 0), `${n}: ✕ cancels one`);
  timers = [];
  await page.reload();
  ok(await until(async () => /No timers/.test(await wdg.textContent()) && await wdg.locator('.w-timer-add').count() === 6), `${n}: none: "No timers" and the quick buttons`);
  await page.screenshot({ path: `${OUT}/timers-widget-none-${n}.png`, fullPage: !mob });
  // 19 Dec: a routine that ran may have set a timer: the widget looks at once, not at its next look.
  {
    const before = await rows.count();
    await page.waitForTimeout(1200);                       // just after a look of its own, so the next is seconds away
    timers.push({ id: 'tea1', label: 'tea', kind: 'timer', duration: 180, end: now() + 180, left: 180, state: 'running', who: 'gary', where: '' });
    const t0 = Date.now();
    await page.evaluate(() => window.dispatchEvent(new Event('logos:routine-ran')));
    const came = await until(async () => await wdg.locator('.w-timer[data-id="tea1"]').count() === 1, 1500);
    ok(came && Date.now() - t0 < 1600 && await rows.count() === before + 1, `${n}: a timer set by a routine shows at once (${Date.now() - t0} ms)`);
  }
  ok(errs.length === 0, `${n}: no page errors ${errs.join('|')}`);
  await page.close();
}

// A slow server (4 Dec, found as a flaky check): the widget's own look at the timers set off before ✕ and answered after it
// with the old list, which put the cancelled timer back for a few seconds; and a second tap while the first was on its way
// was dropped. Now the old answer is not drawn and taps are sent one after another.
{
  const page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const now = () => Date.now() / 1000;
  let timers = [{ id: 'p1', label: 'pasta', kind: 'timer', duration: 480, end: now() + 300, left: 300, state: 'running', who: 'gary', where: '' },
    { id: 'r1', label: 'rice', kind: 'timer', duration: 600, end: now() + 500, left: 500, state: 'running', who: 'gary', where: '' }];
  const listing = () => ({ state: 'ok', timers: JSON.parse(JSON.stringify(timers)), now: now(), at: now(), summary: `${timers.length} running` });
  const posts = []; let looking = 0, looked = 0;
  await page.route('**/api/v2/me', async (r) => { const res = await r.fetch(); const me = await res.json();
    me.prefs.widgets = ['timers']; me.prefs.widgets_v2 = true; await r.fulfill({ json: me }); });
  await page.route('**/api/v2/widgets', (r) => r.fulfill({ json: KINDS }));
  await page.route('**/api/v2/widgets/timers', (r) => r.fulfill({ json: listing() }));
  await page.route(/\/api\/v2\/timers(\/.*)?$/, async (r) => {
    const req = r.request(), path = new URL(req.url()).pathname;
    if (req.method() === 'GET') {                  // the look: the list as it is now, answered late
      const old = listing(); looking += 1;
      await new Promise((res) => setTimeout(res, 2500));
      looking -= 1; looked += 1;
      return r.fulfill({ json: old }).catch(() => {});
    }
    await new Promise((res) => setTimeout(res, 300));   // a slow POST too: the second tap comes while the first is on its way
    posts.push(path);
    const m = path.match(/\/api\/v2\/timers\/(\w+)\/(\w+)$/);
    if (m && m[2] === 'cancel') timers = timers.filter((x) => x.id !== m[1]);
    if (m && m[2] === 'add') { const t = timers.find((x) => x.id === m[1]); t.end += 60; t.left += 60; t.duration += 60; }
    return r.fulfill({ json: listing() });
  });
  await page.goto(`${base}/#/home`);
  const rows = page.locator('section.w-timers .w-timer');
  await until(async () => await rows.count() === 2);
  ok(await until(() => looking > 0, 12000), 'slow server: the widget looks again on its own');
  const before = looked;
  await rows.filter({ hasText: 'Rice' }).getByRole('button', { name: /^✕/ }).click();
  ok(await until(async () => posts.includes('/api/v2/timers/r1/cancel') && await rows.filter({ hasText: 'Rice' }).count() === 0), 'slow server: ✕ cancels it');
  await until(() => looked > before, 6000); await page.waitForTimeout(300);   // the old answer has come back (and was not drawn)
  ok(await rows.filter({ hasText: 'Rice' }).count() === 0, 'slow server: a look from before ✕ does not put it back');
  const pasta = rows.filter({ hasText: 'Pasta' });
  await pasta.getByRole('button', { name: /^\+1 min/ }).click(); await pasta.getByRole('button', { name: /^\+1 min/ }).click();
  ok(await until(() => posts.filter((p) => p === '/api/v2/timers/p1/add').length === 2), `slow server: two quick taps on +1 min add two minutes (${posts.filter((p) => p === '/api/v2/timers/p1/add').length})`);
  await page.unrouteAll({ behavior: 'ignoreErrors' });     // a slow look may still be on its way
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
  await page.goto(`${base}/#/noticeboard`);
  const card = page.locator('.notifications .timer-ask');
  await until(async () => await card.count() === 1);
  ok(await card.count() === 1 && /Eggs timer is ringing/.test(await card.textContent()), 'notifications: the ringing timer is under Needs you');
  await page.screenshot({ path: `${OUT}/timers-notification-phone.png` });
  await card.getByRole('button', { name: 'Stop' }).click();
  ok(await until(async () => posts.includes('/api/v2/timers/e1/stop') && await page.locator('.notifications .timer-ask').count() === 0), 'notifications: Stop stops it and it goes');
  ok(errs.length === 0, `notifications: no page errors ${errs.join('|')}`);
  await page.close();
}
await browser.close();
