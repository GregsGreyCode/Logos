// Settings › Backups (13 Dec; gateway/backups.py, gateway/ui/backups.js): the nightly backup at a glance for whoever
// manages Logos, in its four states (fine, late, failing, never run), the machine backups only when there are some,
// the restore line, and the ways in (the Settings list, Health's Backups row), at a phone and a wide desktop size. Back up
// now (running, then done or failed, then a ten-minute wait) and the Alerts row (the Backups widget's line).
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'wide']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const open = async (state) => {
    await page.goto(`${BASE}/api/v2/backups?set=${state}`);
    await page.goto(`${BASE}/#/settings`); await page.goto(`${BASE}/#/settings/backups`); await page.waitForTimeout(1500);
    await page.locator('.backups-state').waitFor({ timeout: 8000 }).catch(() => {});
  };

  // The Settings list: Backups under Logos, next to Health, with what it says now
  await page.goto(`${BASE}/api/v2/backups?set=ok`);
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1800);
  const link = page.locator('.set-row[href="#/settings/backups"]');
  ok(await link.count() === 1, `${n}: Settings lists Backups`);
  ok(/Fine/.test(await link.innerText()), `${n}: its row says "Fine" (${(await link.innerText()).replace(/\n/g, ' | ')})`);

  // Fine
  await open('ok');
  const glance = page.locator('section.backups-glance');
  let text = await glance.innerText();
  ok(await page.locator('.backups-state').getAttribute('data-state') === 'ok' && /Fine/.test(text), `${n}: fine, with its mark`);
  ok(/Last backup/.test(text) && /3 h ago/.test(text), `${n}: when the last backup was`);
  ok(/Next run/.test(text) && /at \d/.test(text) && !/today at \d+ [A-Z]/.test(text) && /Nights kept/.test(text) && /184 MB · replaced each night/.test(text), `${n}: next run, the size, and that it is replaced each night`);
  ok(!/At a glance/.test(text) && await page.locator('.backups-glance h2').count() === 0, `${n}: no heading over the state`);
  ok(!/Agents included/.test(text), `${n}: agents are listed once, in the Agents section`);
  ok(/\/mnt\/backup-share/.test(text) && await page.locator('.backups-folder').count() === 1 && await page.locator('.backups-where').count() === 1
    && !/^Folder$/m.test(text), `${n}: where it is kept and the folder, one row`);
  ok(await page.locator('.backups-folder input').count() === 0, `${n}: the folder is not typed into on the page itself`);
  ok(await page.locator('section.backups-machines').count() === 0, `${n}: no Machine backups without any`);
  const restore = page.locator('section.backups-restore');
  ok((await restore.innerText()).replace(/\s*›\s*/g, '').trim() === 'How to restore' && await restore.locator('h2').count() === 0, `${n}: restoring: one row, "How to restore"`);
  ok(await restore.locator('a[href*="docs/backups.md#restoring"][target="_blank"]').count() === 1, `${n}: … opening docs/backups.md`);
  ok(await page.evaluate(() => { const g = [...document.querySelectorAll('.backups-page > section')]; return g[g.length - 1].classList.contains('backups-restore'); }), `${n}: … the last thing on the page`);
  const run0 = page.locator('.backups-run');
  ok(await run0.evaluate((e) => !!e.closest('.backups-glance')) && /^Last backup/.test(await run0.innerText()) && /3 h ago/.test(await run0.innerText())
    && await page.getByText('Back up now').count() === 1 && await page.locator('.backups-last').count() === 1, `${n}: Back up now on the Last backup row, said once`);
  const box = await glance.boundingBox();
  ok(box && box.width <= w, `${n}: it fits the screen (${box && Math.round(box.width)})`);
  await page.keyboard.press('Escape');
  await page.screenshot({ path: `${OUT}/settings-backups-ok-${n}.png`, fullPage: false });

  // Where the folder is: the machine's own disk is a warning in view (the mark stays green); another disk, a share
  await open('same_disk');
  const where = page.locator('.backups-where');
  text = await glance.innerText();
  ok(await where.getAttribute('data-where') === 'same_disk' && await where.evaluate((e) => e.classList.contains('st-warn')) && await where.isVisible()
    && /a disk failure loses Logos and its backup together/.test(await where.innerText()), `${n}: same disk: the warning, in view`);
  ok(/Fine · only on this machine/.test(text) && await page.locator('.backups-state .health-mark[aria-label="Fine"]').count() === 1, `${n}: same disk: "Fine · only on this machine", the mark still fine`);
  const shortColor = await page.locator('.backups-state .st-short').evaluate((e) => getComputedStyle(e).color);
  const warnColor = await where.locator('.st-title').evaluate((e) => getComputedStyle(e).color);
  ok(shortColor === warnColor, `${n}: … in the warning colour (${shortColor})`);
  await where.locator('.st-info, button[aria-controls]').first().click(); await page.waitForTimeout(400);
  ok(await page.locator('a[href*="docs/backups.md#where-the-backup-goes"]').count() >= 1
    && /Change it to a folder on another disk/.test(await page.locator('body').innerText()), `${n}: ⓘ says how, and links docs/backups.md`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  ok((await where.boundingBox()).width <= w, `${n}: the warning fits the screen`);
  await page.screenshot({ path: `${OUT}/where-same_disk-${n}.png`, fullPage: false });
  await open('other_disk');
  ok(await where.getAttribute('data-where') === 'other_disk' && /On another disk in this machine/.test(await where.innerText())
    && !(await where.evaluate((e) => e.classList.contains('st-warn'))) && /^Fine$/m.test(await page.locator('.backups-state .st-short').innerText()), `${n}: another disk: a quiet line`);
  await page.screenshot({ path: `${OUT}/where-other_disk-${n}.png`, fullPage: false });
  await open('ok');
  ok(await where.getAttribute('data-where') === 'network' && /On a network share/.test(await where.innerText()) && !/a disk failure/.test(await glance.innerText()), `${n}: a network share: said, no warning`);
  await page.screenshot({ path: `${OUT}/where-network-${n}.png`, fullPage: false });

  // Late, failing, never run
  await open('late');
  text = await glance.innerText();
  ok(await page.locator('.backups-state').getAttribute('data-state') === 'late' && /Late: none for 30 h/.test(text), `${n}: late, and for how long`);
  ok(await page.locator('.backups-state .health-mark[aria-label="Late"]').count() === 1, `${n}: the late mark has a word for screen readers`);
  await page.screenshot({ path: `${OUT}/settings-backups-late-${n}.png`, fullPage: false });
  await open('failed');
  text = await glance.innerText();
  ok(/The last run failed/.test(text) && await page.locator('.backups-state .health-mark[aria-label="Failing"]').count() === 1, `${n}: failed`);
  await page.screenshot({ path: `${OUT}/settings-backups-failed-${n}.png`, fullPage: false });
  await open('never');
  text = await glance.innerText();
  ok(/No backup has finished yet/.test(text) && /None yet/.test(text) && !/Size/.test(text), `${n}: never run: no size, no agents`);
  await page.screenshot({ path: `${OUT}/settings-backups-never-${n}.png`, fullPage: false });

  // Machine backups, when Servers is set up
  await open('machines');
  const m = page.locator('section.backups-machines');
  await m.waitFor({ timeout: 8000 }).catch(() => {});        // a busy machine (checks run six at a time)
  ok(await m.count() === 1 && /Proxmox · pve2/.test(await m.innerText()) && /late/.test(await m.innerText()), `${n}: Machine backups, the late one said`);
  await m.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/settings-backups-machines-${n}.png`, fullPage: false });

  // Back up now: running, then done, then waits ten minutes
  const puts = [];
  page.on('request', (r) => { if (r.method() === 'PUT' && r.url().includes('/me/prefs')) puts.push(r.postData() || ''); });
  await open('ok');
  const btn = page.locator('.backups-run-btn'), runRow = page.locator('.backups-run');
  ok(await btn.isVisible() && await btn.isEnabled() && await runRow.getAttribute('data-state') === 'ready', `${n}: Back up now can be pressed`);
  await btn.click(); await page.waitForTimeout(600);
  ok(await btn.isDisabled() && /Running/.test(await runRow.innerText()) && /Backing up/.test(await page.locator('.backups-msg').innerText()),
    `${n}: while it runs: the button waits, "Backing up…"`);
  await page.screenshot({ path: `${OUT}/settings-backups-running-${n}.png`, fullPage: false });
  await page.waitForTimeout(6500);
  ok(/Done: backed up today at/.test(await page.locator('.backups-msg').innerText()), `${n}: then "Done", with when (${await page.locator('.backups-msg').innerText()})`);
  ok(await btn.isDisabled() && /again in 10 min/.test(await runRow.innerText()) && /ago/.test(await runRow.innerText()) && await runRow.getAttribute('data-state') === 'waiting',
    `${n}: and Back up now waits ten minutes`);
  await open('failnext');
  await page.locator('.backups-run-btn').click(); await page.waitForTimeout(7000);
  ok(/The backup failed/.test(await page.locator('.backups-msg').innerText()) && /The last run failed/.test(await glance.innerText()), `${n}: a run that fails says so`);
  await open('never');
  ok(await page.locator('.backups-run-btn').isVisible(), `${n}: never run: Back up now is offered`);

  // Set on the page (16 Dec): the time of night, how many nights are kept, the folder
  await open('ok');
  const setPuts = async () => (await page.evaluate(() => fetch('/api/v2/backups').then((r) => r.json()))).puts || [];
  const panel = page.locator('.pick-panel');
  const timeBtn = page.locator('.backups-next .backups-time-open');
  ok(/01:30/.test(await timeBtn.innerText()), `${n}: Next run shows the time of night (${(await timeBtn.innerText()).trim()})`);
  await timeBtn.click(); await page.waitForTimeout(400);
  ok(await panel.locator('input[type=time]').inputValue() === '01:30', `${n}: its sheet starts at the time now`);
  await panel.locator('input[type=time]').fill('03:15'); await panel.getByRole('button', { name: 'Save' }).click();
  ok(await until(async () => await panel.count() === 0 && /03:15/.test(await timeBtn.innerText())) && (await setPuts()).some((b) => b.time === '03:15')
    && /Saved/.test(await page.locator('.backups-msg').innerText()), `${n}: a new time is saved, and shown`);

  const keepRow = page.locator('.backups-keep');
  ok(/Nights kept/.test(await keepRow.innerText()) && /184 MB · replaced each night/.test(await keepRow.innerText()), `${n}: Nights kept: one, replaced each night`);
  if (mob) { await keepRow.locator('.st-pick').click(); await page.waitForTimeout(300); await page.getByRole('radio', { name: '7 nights' }).or(page.getByText('7 nights', { exact: true })).first().click(); }
  else await keepRow.locator('select').selectOption('7');
  ok(await until(async () => (await setPuts()).some((b) => b.keep === 7) && /184 MB a night · 1 of 7 so far/.test(await page.locator('.backups-keep').innerText())),
    `${n}: seven nights kept: saved, and how many there are so far (${(await page.locator('.backups-keep').innerText()).replace(/\n/g, ' | ')})`);
  if (mob) await page.keyboard.press('Escape');

  const change = page.locator('.backups-where .backups-folder-open');
  await change.click(); await page.waitForTimeout(400);
  const folderIn = panel.locator('#bk-folder');
  ok(await folderIn.inputValue() === '/mnt/backup-share', `${n}: Change opens the folder, as it is now`);
  await folderIn.fill('/mnt/missing'); await panel.getByRole('button', { name: 'Save' }).click();
  ok(await until(async () => /does not exist on the server/.test(await panel.locator('.bk-folder-msg').innerText())) && await panel.count() === 1, `${n}: a folder that is not there is refused, in words`);
  await folderIn.fill('/home/logos/backups'); await panel.getByRole('button', { name: 'Save' }).click();
  ok(await until(async () => /loses Logos and its backup together/.test(await panel.locator('.bk-folder-msg').innerText()))
    && await panel.getByRole('button', { name: 'Use it anyway' }).count() === 1 && !(await setPuts()).some((b) => b.sure), `${n}: Logos's own disk: a warning first, nothing saved`);
  await folderIn.fill('/mnt/nas/logos');
  ok(await panel.getByRole('button', { name: 'Save' }).count() === 1, `${n}: typing again takes the warning back`);
  await panel.getByRole('button', { name: 'Save' }).click();
  ok(await until(async () => await panel.count() === 0 && /\/mnt\/nas\/logos/.test(await page.locator('.backups-where').innerText()))
    && /Nothing is in that folder yet/.test(await page.locator('.backups-msg').innerText()), `${n}: another folder: saved, shown, and that nothing is there yet`);
  ok((await page.locator('.backups-page').boundingBox()).width <= w && await page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1), `${n}: it all fits the screen`);
  await page.screenshot({ path: `${OUT}/settings-backups-set-${n}.png`, fullPage: false });

  // Alerts: the Backups widget's own line
  await open('ok');
  const aRow = page.locator('.backups-alert-row');
  ok(await aRow.count() === 1, `${n}: an Alerts row`);
  if (await aRow.locator('select.st-select').count()) await aRow.locator('select.st-select').selectOption('alert');   // a pointer: a list
  else { await aRow.locator('.st-pick').click(); await page.waitForTimeout(400); await page.locator('.pick-panel .st-option:has(input[value="alert"])').click(); }
  await page.waitForTimeout(600);
  ok(puts.some((p) => /"widget:backups":"alert"/.test(p)), `${n}: choosing Alert saves the Backups widget's line`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(200);
  await aRow.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${OUT}/settings-backups-alerts-${n}.png`, fullPage: false });

  // Health's Backups row opens this page
  await page.goto(`${BASE}/api/v2/health?reset=1`);
  await page.goto(`${BASE}/#/settings/health`); await page.waitForTimeout(1500);
  const hb = page.locator('.health-row[data-id="backups"] a[href="#/settings/backups"]');
  ok(await hb.count() === 1, `${n}: Health's Backups row is a link to the page`);
  await hb.click(); await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/settings/backups') && await page.locator('section.backups-glance').count() === 1, `${n}: … and opens it`);

  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
