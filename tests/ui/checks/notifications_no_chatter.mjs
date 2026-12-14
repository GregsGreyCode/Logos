// Notifications shows what is for the person and what changed in their household, never agents talking among
// themselves (14 Dec). Of the noticeboard: a request waiting on you stays under Needs you; a shared change that was made
// (accepted, so done) is one row as the change itself, with who asked under it, opening where the change is (else its
// entry in Agent conversations); questions, reminders, news, replies, declines and expired requests are not there.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
const NAME = { gary: "Alex's agent", bela: "Sam's agent", household: 'Household agent' };
const msg = (id, ago, from, to, kind, text, status, answer = null, extra = {}) => ({ id, ts: now - ago, from, to, from_name: NAME[from], to_name: NAME[to],
  kind, text, urgent: false, status, answer, to_mine: to === 'gary' || to === 'household', from_mine: from === 'gary' || from === 'household', from_own: from === 'gary', ...extra });
const log = [
  msg(58, 60, 'bela', 'gary', 'question', 'Is Saturday dinner still on?', 'open', null, { expires_at: now + 80000 }),
  msg(57, 200, 'gary', 'household', 'shared_change', 'Add the bin days to the household calendar', 'accepted', 'Done: every Monday from next week', { answered_at: now - 100 }),
  msg(56, 500, 'bela', 'household', 'shared_change', 'Sam proposes: put oat milk on the shopping list.', 'accepted', 'Added'),
  msg(55, 800, 'gary', 'household', 'shared_change', 'Note that the boiler was serviced', 'accepted', 'Written down'),
  msg(54, 900, 'bela', 'household', 'shared_change', 'Move the dentist to Friday on the household calendar', 'declined', 'No dentist on the calendar'),
  msg(53, 1000, 'bela', 'gary', 'reminder', 'Remind Alex to call the plumber', 'accepted', 'Reminder set for 9:00'),
  msg(52, 1100, 'bela', 'gary', 'question', 'Lunch on Sunday?', 'replied', 'Ask again tomorrow'),
  msg(51, 1200, 'household', 'bela', 'fyi', 'The boiler service is booked for Thursday morning', 'delivered'),
  msg(50, 1300, 'gary', 'bela', 'question', 'Do you want the window seat?', 'expired'),
  msg(49, 20 * 86400, 'gary', 'household', 'shared_change', 'Add the school holidays to the household calendar', 'accepted', 'Done', { answered_at: now - 20 * 86400 }),
];
const out = process.argv[2];

for (const [w, hgt, mobile, tag] of [[412, 915, true, 'phone'], [1440, 900, false, 'wide']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push((e.stack || e.message).split('\n').slice(0, 2).join(' < ')));
  await page.route(/\/api\/v2\/noticeboard(\?.*)?$/, (r) => r.fulfill({ json: { waiting: [log[0]], log } }));
  await page.goto(`${base}/#/noticeboard`); await page.waitForTimeout(2000);
  const all = page.locator('.notifications');
  const text = await all.innerText();
  // Needs you: unchanged, the request waiting on you with its answers.
  const req = page.locator('.card.req');
  ok(await req.count() === 1 && (await req.textContent()).includes('Saturday dinner'), `${tag}: the request waiting on you is under Needs you`);
  // No agent chatter: no "from → to" rows, no outcome words, none of the texts.
  for (const words of ['→', 'Lunch on Sunday', 'window seat', 'boiler service is booked', 'call the plumber', 'dentist', 'Expired, no answer', 'Noted', 'Declined', 'Replied'])
    ok(!text.includes(words), `${tag}: no agent chatter in Notifications ("${words}")`);
  ok(!(await page.locator('.feed-item.kind-agents').count()), `${tag}: no agent-to-agent rows`);
  // Shared changes that were made, as the changes.
  const rows = page.locator('.feed-item.kind-shared');
  const titles = await rows.locator('.feed-title').allTextContents();
  ok(JSON.stringify(titles) === JSON.stringify(['Household calendar: bin days added', 'Shared list: oat milk added', 'Household: Note that the boiler was serviced']),
    `${tag}: each change made, as the change, newest first (${JSON.stringify(titles)})`);
  const second = await rows.first().locator('.feed-text').textContent();
  ok(second === "Asked by Alex's agent · Done: every Monday from next week", `${tag}: who asked under it, and what was done (${second})`);
  ok(!(await rows.first().locator('.feed-type').count()), `${tag}: an update, no chip`);
  ok(!(await page.locator('section[aria-label="Needs you"] .feed-item.kind-shared').count()), `${tag}: not under Needs you`);
  // It opens where the change is.
  await rows.first().click(); await page.waitForTimeout(300);
  const go = rows.first().locator('.feed-go');
  ok((await go.textContent()) === 'Open the calendar' && (await go.getAttribute('href')) === '#/calendar', `${tag}: opens the calendar`);
  ok((await rows.nth(1).locator('.feed-go').getAttribute('href')) === '#/lists', `${tag}: a list change opens the lists`);
  ok((await rows.nth(2).locator('.feed-go').getAttribute('href')) === '#/noticeboard/log?m=55', `${tag}: a change whose place is unknown opens its log entry`);
  // An update, not counted on the bell (which counts what needs you and unread messages only).
  ok((await rows.evaluateAll((els) => els.every((e) => e.classList.contains('type-update')))), `${tag}: updates, not counted on the bell`);
  await rows.first().click(); await page.waitForTimeout(200);
  await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(200);
  await page.screenshot({ path: `${out}/notif-${tag}.png` });
  // That log entry: open and in view on its page.
  await page.goto(`${base}/#/noticeboard/log?m=55`); await page.waitForTimeout(1800);
  const entry = page.locator('.nb-log-row[data-id="55"]');
  ok((await entry.getAttribute('class')).includes('open'), `${tag}: the log opens at that request, unfolded`);
  ok(await entry.evaluate((e) => { const r = e.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }), `${tag}: in view`);
  // Settings › Notifications › Agent conversations: the switches are there; Shared changes says it covers Notifications too.
  await page.goto(`${base}/#/settings/notifications`); await page.waitForTimeout(1500);
  const sc = page.locator('section[aria-label="Agent conversations"] [data-kind="shared_change"]');
  ok((await sc.innerText()).includes('An agent asks to change something shared.'), `${tag}: Shared changes' short line`);
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
