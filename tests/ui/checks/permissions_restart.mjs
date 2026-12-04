// Settings › Permissions, the restart flow (4 Dec; the household admin: "it should be very clear … a restart agents button with new
// configurations"). A service refuses a lowered agent at once; what the agent itself is shown (its tools) and its
// routines follow when it restarts. A cell whose sandbox has not caught up carries a mark, its form says "Applies at
// once" and names the restart, and a banner at the top says "N changes are waiting for <agent> to restart" with
// Restart now and Discard. Restart now asks first, shows progress and ends "… now in force"; in the middle of a reply
// it is not restarted and "Restart when idle" is offered; when it does not come back the changes stay waiting and the
// banner says why. Discard puts the cells back. A change that is nothing to the sandbox brings no banner.
// serve.py: a restart takes two looks; PUT {reset, busy: [...], fail: [...]} says how it should go.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const put = (body) => fetch(`${BASE}/api/v2/permissions`, { method: 'PUT', body: JSON.stringify(body) }).then((r) => r.json());
const reset = (how = {}) => put({ reset: true, ...how });
const lower = (cell, level, agent = 'greg') => put({ changes: [{ agent, cell, level }] });
const BANNER = '.perm-restart-banner[data-agent="greg"]';

async function goto(page) {
  await page.goto(`${BASE}/#/settings/permissions`);
  await page.reload();                                   // the same address again is no navigation: read it afresh
  await page.waitForSelector('.perm-fold', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(400);
}
async function openArea(page, id) {
  const b = page.locator(`.perm-fold[data-fold="${id}"]`);
  if (await b.getAttribute('aria-expanded') !== 'true') { await b.click(); await page.waitForTimeout(200); }
}
const state = (page) => page.locator(BANNER).getAttribute('data-state').catch(() => null);
const until = async (page, want, ms = 12000) => {
  for (let t = 0; t < ms; t += 200) { if (await page.locator(BANNER).count() && await state(page) === want) return true; await page.waitForTimeout(200); }
  return false;
};
const sideways = (page) => page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
const inView = (page, sel) => page.locator(sel).first().evaluate((el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.left >= -1 && b.right <= innerWidth + 1; });

for (const phone of [false, true]) {
  const name = phone ? 'phone' : 'desktop';
  const ctx = await browser.newContext(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const cellSel = (ab) => (phone ? `.perm-value[data-ability="${ab}"]` : `.perm-cell[data-ability="${ab}"][data-agent="greg"]`);

  // 1. Nothing lowered: no banner. A change that is nothing to the agent's sandbox (timers): still none.
  await reset();
  await goto(page);
  ok(await page.locator('.perm-restart-banner').count() === 0, `${name}: nothing waits, so there is no banner`);
  await lower('timers.timers', 'none');
  await goto(page);
  ok(await page.locator('.perm-restart-banner').count() === 0, `${name}: a change that applies at once in full brings no banner`);

  // 2. Lowered on the page: the form says which kind it is, the toast and the banner say what waits, the cell is marked.
  await openArea(page, 'timers');
  await page.locator(cellSel('timers.timers')).click();
  if (!phone) await page.locator('.perm-change').click();
  const atOnce = page.locator('.perm-edit-sheet .perm-applies');
  ok(/^Applies at once/.test(await atOnce.innerText()) && await atOnce.getAttribute('data-restart') === 'no', `${name}: a cell held at each call says "Applies at once" and names no restart`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  await openArea(page, 'email');
  await page.locator(cellSel('email.read')).click();
  if (!phone) await page.locator('.perm-change').click();
  const applies = page.locator('.perm-edit-sheet .perm-applies');
  const said = await applies.innerText();
  ok(/^Applies at once/.test(said) && /follow when it restarts/.test(said) && /Greg's agent/.test(said) && await applies.getAttribute('data-restart') === 'follows',
    `${name}: the form says it applies at once and that Greg's agent must restart for its tools and routines ("${said.slice(0, 60)}…")`);
  await page.locator('.perm-edit-sheet .st-option[data-level="none"]').click();
  await page.locator('.perm-edit-sheet .fs-save').click();
  await page.waitForTimeout(700);
  const toast = await page.locator('.perm-toast').innerText();
  ok(/In force now/.test(toast) && /restarts/.test(toast) && /Undo/.test(toast), `${name}: the toast says it is in force and what follows the restart, with Undo ("${toast.slice(0, 80)}…")`);
  const banner = page.locator(BANNER);
  ok(await banner.isVisible() && await state(page) === 'waiting', `${name}: a banner for the agent appears`);
  const status = await banner.locator('.apply-status').innerText();
  ok(status === "3 changes are waiting for Greg's agent to restart", `${name}: it says "N changes are waiting for <agent> to restart" ("${status}")`);
  ok(await banner.locator('.perm-wait-list li').count() === 3 && /Email › Read: No access is in force; its tools and routines follow/.test(await banner.locator('.perm-wait-list').innerText()),
    `${name}: and lists each change, in the page's words`);
  ok(/Nothing restarts until you press it/.test(await banner.locator('.apply-note').innerText()), `${name}: it says nothing restarts by itself, and what a restart costs`);
  ok(await banner.locator('.perm-restart-now').isVisible() && await banner.locator('.perm-restart-discard').isVisible() && await banner.locator('.perm-restart-idle').count() === 0,
    `${name}: Restart now and Discard are offered (not "when idle" yet)`);
  ok(await inView(page, `${BANNER} .perm-restart-now`) && await inView(page, `${BANNER} .perm-restart-discard`) && !(await sideways(page)), `${name}: both buttons are on screen, nothing sideways`);
  const size = await banner.locator('.perm-restart-now').evaluate((el) => { const b = el.getBoundingClientRect(); return { w: b.width, h: b.height }; });
  ok(!phone || size.h >= 36, `${name}: Restart now is big enough to press (${Math.round(size.w)}×${Math.round(size.h)})`);
  await openArea(page, 'email');
  const mark = phone ? page.locator('.perm-waiting-row').first() : page.locator(`${cellSel('email.read')} .perm-wait-mark`);
  ok(await mark.isVisible() && /restart/.test(await mark.innerText()), `${name}: the cell carries a mark in words, not colour alone`);
  ok(/No access/.test(await page.locator(cellSel('email.read')).innerText()), `${name}: and shows the level in force (No access: the mail service refuses already)`);
  ok(/waiting for a restart/.test(await page.locator(cellSel('email.read')).getAttribute('aria-label')), `${name}: a screen reader hears it waits`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}permissions-restart-waiting.png` });

  // 3. Restart now: asks first; progress; then "now in force", the marks gone, and the banner goes by itself.
  await page.evaluate(() => scrollTo(0, 0));
  await banner.locator('.perm-restart-now').click();
  const sure = page.locator('.ask-panel').last();
  ok(/Restart Greg's agent\?/.test(await sure.innerText()) && /about a minute/.test(await sure.innerText()), `${name}: Restart now asks first and says what it costs`);
  await sure.locator('.ask-no').click(); await page.waitForTimeout(300);
  ok(await state(page) === 'waiting', `${name}: Cancel restarts nothing`);
  await banner.locator('.perm-restart-now').click();
  await page.locator('.ask-panel button[type="submit"]').last().click();
  ok(await until(page, 'restarting', 3000), `${name}: it shows the restart under way`);
  ok(/Restarting Greg's agent with the new permissions/.test(await banner.locator('.apply-status').innerText()) && await banner.locator('.apply-bar').isVisible()
    && await banner.locator('button').count() === 0, `${name}: with progress, and no button to press twice`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}permissions-restart-running.png` });
  ok(await until(page, 'done'), `${name}: it ends`);
  ok(/is back\. 3 changes are now in force\./.test(await banner.locator('.apply-status').innerText()), `${name}: saying the changes are now in force`);
  ok(await page.locator('.perm-wait-mark, .perm-waiting-row').count() === 0, `${name}: no cell waits any more`);
  await page.waitForTimeout(8600);
  ok(await page.locator('.perm-restart-banner').count() === 0, `${name}: the banner goes by itself`);
  await goto(page);
  ok(await page.locator('.perm-restart-banner').count() === 0, `${name}: and a page opened later has none`);

  // 4. Raised back: that waits too (its tools come back with the restart). Discard puts it back as it runs.
  await lower('email.read', 'read');
  await goto(page);
  ok(await state(page) === 'waiting' && /1 change is waiting/.test(await banner.locator('.apply-status').innerText()), `${name}: raising a cell back waits for the restart as well ("1 change is waiting")`);
  await banner.locator('.perm-restart-discard').click();
  const drop = page.locator('.ask-panel').last();
  ok(/Discard the change waiting for Greg's agent\?/.test(await drop.innerText()) && /Email › Read back to No access/.test(await drop.innerText()) && /Nothing restarts/.test(await drop.innerText()),
    `${name}: Discard says what goes back to what, and that nothing restarts`);
  await drop.locator('button[type="submit"]').click();
  await page.waitForTimeout(700);
  ok(await page.locator('.perm-restart-banner').count() === 0 && /Discarded/.test(await page.locator('.perm-toast').innerText()), `${name}: discarded: the banner is gone and a toast says so`);
  await openArea(page, 'email');
  ok(/No access/.test(await page.locator(cellSel('email.read')).innerText()), `${name}: the cell is back to what the agent runs with`);

  // 5. In the middle of a reply: not restarted, said so, "Restart when idle" offered; pressed, it waits, then restarts.
  await reset({ busy: ['greg'] });
  await lower('web.search', 'none');
  await goto(page);
  await banner.locator('.perm-restart-now').click();
  await page.locator('.ask-panel button[type="submit"]').last().click();
  ok(await until(page, 'busy', 3000), `${name}: busy: it is not restarted`);
  ok(/in the middle of a reply, so it was not restarted/.test(await banner.locator('.apply-status').innerText()), `${name}: and the banner says why`);
  ok(await banner.locator('.perm-restart-idle').isVisible() && await banner.locator('.perm-restart-discard').isVisible(), `${name}: "Restart when idle" is offered`);
  ok(await inView(page, `${BANNER} .perm-restart-idle`) && !(await sideways(page)), `${name}: on screen, nothing sideways`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}permissions-restart-busy.png` });
  await banner.locator('.perm-restart-idle').click();
  ok(await until(page, 'waiting', 3000) && /Waiting for Greg's agent to be idle/.test(await banner.locator('.apply-status').innerText()), `${name}: pressed, it waits for the agent to be idle`);
  ok(await until(page, 'done') && /1 change is now in force/.test(await banner.locator('.apply-status').innerText()), `${name}: then restarts, and the change is in force`);

  // 6. It does not come back: the changes stay waiting, the banner says why, and it can be tried again.
  await reset({ fail: ['greg'] });
  await lower('web.search', 'none');
  await goto(page);
  await banner.locator('.perm-restart-now').click();
  await page.locator('.ask-panel button[type="submit"]').last().click();
  ok(await until(page, 'failed'), `${name}: a restart that fails is said to have failed`);
  const why = await banner.locator('.apply-status').innerText();
  ok(/set it up again as it was/.test(why) && /still waiting/.test(why) && /Why: /.test(why), `${name}: the agent is back as it was, the changes still wait, and it says why ("${why.slice(-40)}")`);
  ok(/Try again/.test(await banner.locator('.perm-restart-now').innerText()) && await banner.locator('.perm-wait-list li').count() === 1, `${name}: Try again is offered and the change is still listed`);
  await openArea(page, 'web');
  ok(await page.locator('.perm-wait-mark, .perm-waiting-row').count() >= 1, `${name}: its cell still carries the mark`);
  ok(!(await sideways(page)), `${name}: nothing sideways with the long reason`);
  await page.screenshot({ path: `${OUT}/${phone ? '' : 'desk/'}permissions-restart-failed.png` });
  await goto(page);
  ok(await state(page) === 'failed', `${name}: opened again, the banner still says why it failed`);

  ok(!errs.length, `${name}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await reset();
await browser.close();
