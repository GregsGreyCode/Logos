// Settings › Backups › Agents (13 Dec, stage 3; gateway/backups.py agents_overview, gateway/ui/backups.js): a row per
// person's agent with what of it last night's backup has, their exports and the copies kept of it; a row opens a small
// sheet whose rows open the screens that exist (the export sheet, the person's page for Restore, the kept copies for
// Put back). States: nothing but the backup, kept copies, exports; at a phone and a wide desktop size.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'wide']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const section = page.locator('section.backups-agents-list');
  const open = async (state) => {
    await page.goto(`${BASE}/api/v2/backups?set=ok`);
    await page.goto(`${BASE}/api/v2/backups/agents?set=${state}`);
    await page.goto(`${BASE}/#/settings`); await page.goto(`${BASE}/#/settings/backups`); await page.waitForTimeout(1500);
    await section.waitFor({ timeout: 8000 }).catch(() => {});
  };
  const shot = async (name) => {
    await section.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${OUT}/agents-${name}-${n}.png`, fullPage: false });
  };
  const row = (u) => page.locator(`.bk-agent[data-user="${u}"]`);
  const closeSheet = async () => { await page.keyboard.press('Escape'); await page.waitForTimeout(300); };

  // Nothing but the backup: a row per person, what is in it; the household's agent as a plain row
  await open('none');
  ok(await section.count() === 1, `${n}: an Agents section`);
  ok(await page.locator('.bk-agent').count() === 4, `${n}: a row per agent (${await page.locator('.bk-agent').count()})`);
  ok(await row('bela').locator('.st-short').count() === 0 && !/In the backup/.test(await section.innerText()), `${n}: Béla's agent: in the backup, so nothing said`);
  ok((await row('gary').locator('.st-title').innerText()).trim() === 'Quill' && (await row('gary').locator('.st-short').innerText()).trim() === 'Gary',
    `${n}: an agent with a name of its own goes by it, with whose it is`);
  await row('gary').locator('.st-open').click(); await page.waitForTimeout(400);
  ok(/^Quill$/.test((await page.locator('.pick-panel h2').innerText()).trim()), `${n}: … and its sheet too`);
  await closeSheet();
  ok(await page.locator('.bk-agent-shared[data-agent="household"]').count() === 1
    && await page.locator('.bk-agent-shared .st-open').count() === 0 && /^Household agent$/.test((await page.locator('.bk-agent-shared').innerText()).trim()), `${n}: the household's agent: named as elsewhere, a row that opens nothing`);
  const box = await section.boundingBox();
  ok(box && box.width <= w, `${n}: it fits the screen (${box && Math.round(box.width)})`);
  await row('ann').locator('.st-open').click(); await page.waitForTimeout(500);
  const sh = page.locator('.pick-panel .bk-agent-sheet');
  ok(await sh.count() === 1 && /Ann’s agent/.test(await page.locator('.pick-panel h2').innerText()), `${n}: a row opens the person's sheet`);
  ok(/Brain, memories and conversations/.test(await sh.locator('.bk-agent-parts').innerText()), `${n}: what of it the backup has`);
  ok(/None now/.test(await sh.locator('.bk-agent-exports').innerText()) && await sh.locator('.bk-agent-kept').count() === 0, `${n}: no exports, no kept copies`);
  await page.screenshot({ path: `${OUT}/agents-none-sheet-${n}.png`, fullPage: false });
  await closeSheet();
  await shot('none');

  // Exports: Ann's file, and the row opens the export sheet that exists
  await open('exports');
  ok(/^1 export$/.test(await row('ann').locator('.st-short').innerText()), `${n}: Ann: "1 export" (${(await row('ann').locator('.st-short').innerText())})`);
  await shot('exports');
  await row('ann').locator('.st-open').click(); await page.waitForTimeout(500);
  ok(/Newest made yesterday/.test(await page.locator('.bk-agent-exports').innerText()), `${n}: how old the newest is, when the first goes`);
  await page.locator('.bk-agent-exports .st-info, .bk-agent-exports button[aria-controls]').first().click().catch(() => {});
  await page.waitForTimeout(300);
  ok(/holds mail sign-ins/.test(await page.locator('body').innerText()), `${n}: ⓘ: why exports are not in the backup`);
  await page.screenshot({ path: `${OUT}/agents-exports-sheet-${n}.png`, fullPage: false });
  await page.locator('.bk-exports-open').click(); await page.waitForTimeout(1200);
  ok(await page.locator('.pick-panel .ax-body').count() === 1 && await page.locator('.ax-file').count() === 1, `${n}: Exports opens the export sheet, with the file`);
  ok(await page.locator('.bk-agent-sheet').count() === 0, `${n}: … in place of the small sheet`);
  await closeSheet();

  // Kept copies: Dan removed (in the backup, Restore on his page); Béla's from before an import (not yet; Put back)
  await open('copies');
  ok(/^Removed · kept until/.test(await row('dan').locator('.st-short').innerText()), `${n}: Dan: removed, kept until when`);
  ok(/1 kept copy/.test(await row('bela').innerText()), `${n}: Béla: 1 kept copy`);
  await shot('copies');
  await row('dan').locator('.st-open').click(); await page.waitForTimeout(500);
  let kept = page.locator('.bk-agent-kept');
  ok(await kept.count() === 1 && /Removed/.test(await kept.innerText()) && /in the backup/.test(await kept.innerText())
    && await kept.getAttribute('data-in-backup') === 'true', `${n}: Dan's copy: why, until when, in the backup`);
  ok(/Not in it/.test(await page.locator('.bk-agent-parts').innerText()), `${n}: his agent itself is not in the backup any more`);
  await page.screenshot({ path: `${OUT}/agents-removed-sheet-${n}.png`, fullPage: false });
  await page.locator('.bk-kept-open').click(); await page.waitForTimeout(1200);
  ok(/#\/people\/dan$/.test(page.url()), `${n}: Restore opens his page (${page.url()})`);
  await open('copies');
  await row('bela').locator('.st-open').click(); await page.waitForTimeout(500);
  kept = page.locator('.bk-agent-kept');
  ok(/Before an import/.test(await kept.innerText()) && /not in the backup yet/.test(await kept.innerText()), `${n}: Béla's copy: before an import, not in the backup yet`);
  await page.screenshot({ path: `${OUT}/agents-copies-sheet-${n}.png`, fullPage: false });
  await page.locator('.bk-kept-open').click(); await page.waitForTimeout(1200);
  ok(await page.locator('.pick-panel .ai-copies .ai-kept').count() === 1 && /Kept copies of Béla’s agent/.test(await page.locator('.pick-panel h2').innerText()),
    `${n}: Put back opens the sheet of kept copies`);
  await closeSheet();

  // Everything at once
  await open('all');
  ok(await page.locator('.bk-agent').count() === 5, `${n}: all: five rows`);
  await shot('all');

  ok(errs.length === 0, `${n}: no page errors (${errs.join('; ')})`);
  await ctx.close();
}
await browser.close();
