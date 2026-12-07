import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/brain/gary/projects/House/Kitchen%20refit/Quotes.md`); await page.waitForTimeout(2200);
const foot = await page.locator('.doc-foot').innerText();
ok(!/Changed \./.test(foot), `brain footer reads well: "${foot}"`);
const heads = await page.$$eval('.tree-head', (els) => els.map((e) => { const l = e.querySelector('.label').getBoundingClientRect(), b = e.querySelector('.tree-add')?.getBoundingClientRect(); return b ? Math.abs((l.top + l.height / 2) - (b.top + b.height / 2)) : 0; }));
ok(heads.every((d) => d <= 3), `each + level with its heading (${heads.map(Math.round)})`);
await page.screenshot({ path: process.argv[2] + '/desk/b2-brain.png' });
await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/agents`); await page.waitForTimeout(2000);
// (7 Dec: one page for every agent; whose routines is a row of chips, in line with the list under it.)
const chips = await page.locator('.rc-filter').boundingBox(), list = await page.locator('.rc-lists').boundingBox();
ok(chips && list && Math.abs(chips.x - list.x) <= 2 && chips.height <= 56, `routines: the agent filter is one row of small chips, in line with the list (${chips && Math.round(chips.height)} px tall)`);
await page.screenshot({ path: process.argv[2] + '/desk/b2-routines.png' });
await browser.close();
