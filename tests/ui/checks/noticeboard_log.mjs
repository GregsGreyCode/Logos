// Agent conversations (Greg, 30 Nov; was "Between the agents"): from Notifications, a page with everything your agents sent or received,
// newest first: who to whom, the kind, how it ended (Replied too) and the answer. A long text is one line until clicked;
// chips show one agent's messages only.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const base = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Date.now() / 1000;
const long = 'Could you remind Alex to look at the idea of a shared shopping list that both of us can tick off from our phones, '
  + 'with the aisles grouped the way the big supermarket lays them out, and a way to say who is going to the shops this week?';
const msg = (id, ago, from, to, kind, text, status, answer = null, extra = {}) => ({ id, ts: now - ago, from, to,
  from_name: { greg: "Alex's agent", bere: "Sam's agent", household: 'Household agent' }[from],
  to_name: { greg: "Alex's agent", bere: "Sam's agent", household: 'Household agent' }[to],
  kind, text, urgent: false, status, answer, to_mine: to === 'greg' || to === 'household', from_mine: from === 'greg' || from === 'household', ...extra });
// Household request, 30 Nov: a request still waiting on another agent says when it will be seen and how many wait ahead.
const WAIT = "Sam's agent checks for messages every 10 minutes, so it should see this within about 10 minutes. 2 requests are waiting ahead of it.";
const log = [
  msg(47, 120, 'greg', 'bere', 'question', 'Lunch on Sunday?', 'open', null, { expires_at: now + 86000, wait: { state: 'ok', ahead: 2, text: WAIT } }),
  msg(46, 300, 'bere', 'greg', 'question', 'Is Saturday dinner still on?', 'open', null, { expires_at: now + 80000, wait: { state: 'ok', ahead: 0, text: 'not for you' } }),
  msg(45, 900, 'bere', 'greg', 'reminder', long, 'replied', 'That should be a feature request, not a reminder'),
  msg(44, 4000, 'greg', 'household', 'shared_change', 'Add the bin days to the household calendar', 'accepted', 'Done: every Monday from next week'),
  msg(43, 90000, 'household', 'bere', 'fyi', 'The boiler service is booked for Thursday morning', 'delivered'),
  msg(42, 200000, 'greg', 'bere', 'question', 'Do you want the window seat?', 'expired'),
];

for (const [w, hgt, mobile, tag] of [[412, 915, true, 'phone'], [1440, 900, false, 'desk']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1 });
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push((e.stack || e.message).split('\n').slice(0, 2).join(' < ')));
  let answered = false;
  await page.route(/\/api\/v2\/noticeboard(\?.*)?$/, (r) => r.fulfill({ json: { waiting: answered ? [] : [log[1]], log } }));
  await page.route('**/api/v2/noticeboard/*/answer', (r) => { answered = true; r.fulfill({ json: { ok: true, delegated: false,
    when_read: "Sam's agent checks for messages every 10 minutes, so it should see this within about 10 minutes." } }); });
  await page.goto(`${base}/#/noticeboard`); await page.waitForTimeout(2000);
  // Answering from the dashboard says when the asking agent will see it, for a moment.
  const req = page.locator('.card.req').first();
  await req.locator('input').fill('Yes, at seven');
  await req.getByRole('button', { name: 'Send answer' }).click(); await page.waitForTimeout(600);
  const said = await req.locator('.result').textContent();
  ok(said.startsWith('Sent. Sam') && said.includes('within about 10 minutes'), `${tag}: answering says when it will be seen (${said})`);
  const link = page.locator('.nb-log-link');
  if (mobile) {
    // A phone: a link to its own page, named Agent conversations; no column.
    ok(await link.isVisible() && (await link.textContent()).trim() === 'Agent conversations ›', `${tag}: Notifications links to Agent conversations`);
    ok(!(await page.locator('.nb-log-col').count()), `${tag}: no column beside the list`);
    await page.screenshot({ path: `${process.argv[2]}/nb-notifications-${tag}.png` });
    await link.click(); await page.waitForTimeout(1200);
  } else {
    // A desktop: the whole log in a column right of the notifications, both seen at once; the link is not needed.
    const col = page.locator('.nb-log-col');
    ok(await col.isVisible(), `${tag}: Agent conversations in a column beside the notifications`);
    ok(!(await link.isVisible()), `${tag}: no link to it then`);
    ok((await col.locator('.nb-col-title').textContent()) === 'Agent conversations', `${tag}: the column is headed Agent conversations`);
    const main = await page.locator('.nb-main').boundingBox(), side = await col.boundingBox();
    ok(side.x >= main.x + main.width + 16 && Math.abs(side.y - main.y) < 40 && side.y < hgt / 2, `${tag}: side by side, at the top (${Math.round(main.x)}+${Math.round(main.width)} | ${Math.round(side.x)}, y ${Math.round(main.y)}/${Math.round(side.y)})`);
    ok(await col.locator('.nb-log-row').count() === 6, `${tag}: every message in the column`);
    const colWaits = await col.locator('.nb-wait').allTextContents();
    ok(colWaits.length === 1 && colWaits[0] === WAIT, `${tag}: the column says when a request will be seen too`);
    ok(await col.evaluate((e) => getComputedStyle(e).overflowY === 'auto' && e.getBoundingClientRect().bottom <= innerHeight + 1), `${tag}: the column scrolls on its own`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${tag}: no sideways scroll with the column`);
    await page.screenshot({ path: `${process.argv[2]}/nb-notifications-${tag}.png` });
    // a narrower desktop (the slim menu): the link again, no column
    await page.setViewportSize({ width: 1000, height: hgt }); await page.waitForTimeout(400);
    ok(!(await col.count()) && await link.isVisible(), `${tag}: at 1000 px the link, not the column`);
    await page.setViewportSize({ width: w, height: hgt }); await page.waitForTimeout(600);
    ok(await page.locator('.nb-log-col').isVisible(), `${tag}: the column comes back when wide again`);
    // its own page still opens directly
    await page.goto(`${base}/#/noticeboard/log`); await page.waitForTimeout(1500);
    ok((await page.locator('.subpage-head h1').textContent()) === 'Agent conversations', `${tag}: its own page is called Agent conversations`);
  }
  ok(await page.evaluate(() => location.hash) === '#/noticeboard/log', `${tag}: the log has its own address`);
  const rows = page.locator('.nb-log-row');
  ok(await rows.count() === 6, `${tag}: every message (${await rows.count()})`);
  const first = await rows.first().locator('.nb-who').textContent();
  ok(first.includes("Sam's agent") && first.includes("Alex's agent"), `${tag}: newest first, from and to (${first})`);
  const waits = await page.locator('.nb-wait').allTextContents();
  ok(waits.length === 1 && waits[0] === WAIT, `${tag}: only the request waiting on another agent says when it will be seen (${waits})`);
  ok(!(await rows.nth(1).locator('.nb-wait').count()), `${tag}: not on the one waiting on you`);
  ok((await rows.first().locator('.dot').count()) === 2, `${tag}: both agents' dots`);
  const statuses = await page.locator('.nb-status').allTextContents();
  ok(JSON.stringify(statuses) === JSON.stringify(["Waiting on Sam's agent", 'Waiting on you', 'Replied', 'Accepted', 'Noted', 'Expired, no answer']), `${tag}: how each ended (${statuses})`);
  const kinds = await page.locator('.nb-log-row .req-kind').allTextContents();
  ok(JSON.stringify(kinds) === JSON.stringify(['Question', 'Question', 'Reminder', 'Shared change', 'FYI', 'Question']), `${tag}: the kinds (${kinds})`);
  ok((await rows.nth(2).locator('.nb-answer').textContent()).includes('feature request'), `${tag}: the answer is shown`);
  const labels = await page.locator('.nb-log h2.label').allTextContents();
  ok(labels[0] === 'Today' && labels.length >= 2, `${tag}: by day (${labels})`);
  // the long one folds to one line and opens on a click
  const longRow = rows.nth(2);
  const folded = await longRow.boundingBox();
  ok(folded.height < 140, `${tag}: a long text is folded (${Math.round(folded.height)} px)`);
  await page.screenshot({ path: `${process.argv[2]}/nb-log-${tag}.png`, fullPage: true });
  await longRow.locator('.card-text').click(); await page.waitForTimeout(200);
  const open = await longRow.boundingBox();
  ok(open.height > folded.height + 20 && await longRow.locator('.req-toggle').getAttribute('aria-expanded') === 'true', `${tag}: a click opens it (${Math.round(open.height)} px)`);
  await longRow.screenshot({ path: `${process.argv[2]}/nb-log-open-${tag}.png` });
  await longRow.locator('.req-toggle').click(); await page.waitForTimeout(200);
  ok(await longRow.locator('.req-toggle').getAttribute('aria-expanded') === 'false', `${tag}: and closes again`);
  // chips: one agent's messages
  const chips = await page.locator('.nb-filters .chip').allTextContents();
  ok(chips.length === 4 && chips[0].startsWith('All'), `${tag}: All and a chip for each agent (${chips})`);
  await page.locator('.nb-filters .chip', { hasText: 'Household agent' }).click(); await page.waitForTimeout(200);
  ok(await rows.count() === 2, `${tag}: Household agent's messages only (${await rows.count()})`);
  ok(await page.locator('.nb-filters .chip.on').count() === 1, `${tag}: its chip is on`);
  await page.screenshot({ path: `${process.argv[2]}/nb-log-filtered-${tag}.png` });
  await page.locator('.nb-filters .chip', { hasText: 'All' }).click(); await page.waitForTimeout(200);
  ok(await rows.count() === 6, `${tag}: All shows everything again`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${tag}: no sideways scroll`);
  if (mobile) {
    await page.locator('.topbar-back').click(); await page.waitForTimeout(800);
    ok(await page.evaluate(() => location.hash) === '#/noticeboard', 'phone: the back arrow goes to Notifications');
  }
  ok(errs.length === 0, `${tag}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
// A short list and an empty log: both start right under the title, no stretched gap above them.
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.goto(`${base}/#/noticeboard`); await page.waitForTimeout(2000);
  const band = await page.locator('.notifications > .page-band').boundingBox();
  const main = await page.locator('.nb-main').boundingBox(), col = await page.locator('.nb-log-col').boundingBox();
  ok(main.y - (band.y + band.height) < 50 && Math.abs(col.y - main.y) < 2, `desk, a short list: both right under the title (${Math.round(main.y)}, ${Math.round(col.y)})`);
  await page.close();
}
await browser.close();
