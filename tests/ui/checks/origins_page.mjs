// Settings › Permissions › How turns start (#/settings/permissions/origins; gateway/ui/origins.js, docs/turn-origin.md): a
// row under the Permissions table opens a read-only page of counts, per agent and by how its turns started (last 7 days,
// last 24 hours), with why some starts were not known and which of Logos's own jobs ran. serve.py answers with the real
// counting (gateway/turn_origin.py) over made-up turns. Desktop (1440, 1920) and phone (412): the same real tables.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const sideways = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const wait = async (page, sel) => { await page.waitForSelector(sel, { timeout: 10000 }).catch(() => {}); await page.waitForTimeout(400); };
async function full(page, file) {
  const vp = page.viewportSize();
  const tall = await page.evaluate(() => Math.max(...[...document.querySelectorAll('.settings-body, .settings-layout, body')].map((e) => e.scrollHeight)));
  await page.setViewportSize({ width: vp.width, height: Math.min(8000, Math.max(vp.height, tall + 120)) });
  await page.waitForTimeout(400);
  await page.screenshot({ path: file });
  await page.setViewportSize(vp);
}

for (const [w, h, phone] of [[1440, 900, false], [1920, 1080, false], [412, 915, true]]) {
  const n = phone ? 'phone' : String(w);
  const ctx = await browser.newContext(phone ? { viewport: { width: w, height: h }, isMobile: true, hasTouch: true } : { viewport: { width: w, height: h } });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const tap = (loc) => (phone ? loc.tap() : loc.click());

  // ── the row under the Permissions table ──
  await page.goto(`${BASE}/#/settings/permissions`);
  await wait(page, '.perm-overview');
  const row = page.locator('.perm-origins-row');
  ok(await row.count() === 1 && /How turns start/.test(await row.innerText()), `${n}: one open row under the table, "How turns start"`);
  ok(await row.locator('a.st-open').getAttribute('href') === '#/settings/permissions/origins', `${n}: it is a link to its own page`);
  ok(await page.locator('.perm-origins-row .st-main > :not(.st-text):not(.st-caret)').count() === 0, `${n}: the row is a plain open row, no custom control`);
  await tap(row.locator('a.st-open'));
  await wait(page, '.origins-table');

  // ── the page ──
  ok(/#\/settings\/permissions\/origins$/.test(await page.evaluate(() => location.hash)), `${n}: its own address`);
  ok(await page.locator('.perm-overview').count() === 0 && await page.locator('.origins-table').count() >= 3, `${n}: tables of counts, not the permissions grid`);
  const name = await page.locator(phone ? '#screen-name' : '.set-crumb-page').innerText();
  ok(/How turns start/.test(name), `${n}: it names itself (${name.replace(/\s+/g, ' ')})`);
  ok(phone ? (await page.locator('.topbar-back').getAttribute('href')) === '#/settings/permissions'
    : await page.locator('.set-crumb-page a.perm-crumb-back').innerText() === 'Permissions', `${n}: a way back to Permissions`);
  const heads = await page.$$eval('.origins-group > h2', (els) => els.map((e) => e.textContent));
  ok(heads.join('|') === 'Last 7 days|Last 24 hours|Starts that were not known|How a message was matched|Timed jobs', `${n}: the groups (${heads.join(', ')})`);
  const cols = await page.$$eval('.origins-group:first-child thead th.perm-agent', (els) => els.map((e) => e.textContent.trim()));
  ok(cols.join('|') === "Gary's agent|Household agent|Béla's agent", `${n}: a column for each agent (${cols.join(', ')})`);
  const rowsOf = (g) => page.$$eval(`.origins-group:nth-child(${g}) tbody tr`, (els) => els.map((e) => [e.dataset.key, ...[...e.querySelectorAll('td')].map((c) => c.textContent)]));
  const week = await rowsOf(1);
  ok(week.map((r) => r[0]).join(',') === 'person,speaker,accepted,routine,job,agent,unknown', `${n}: a row for each kind of start`);
  const cell = (rows, key) => rows.find((r) => r[0] === key).slice(1).join(',');
  ok(cell(week, 'person') === '4,4,1' && cell(week, 'speaker') === '2,5,–' && cell(week, 'job') === '3,4,–' && cell(week, 'unknown') === '2,2,–' && cell(week, 'agent') === '–,–,1', `${n}: the week's counts, a dash for none (${JSON.stringify(week)})`);
  const day = await rowsOf(2);
  ok(cell(day, 'person') === '2,3,–' && cell(day, 'speaker') === '2,4,–' && cell(day, 'job') === '1,2,–', `${n}: the last 24 hours' counts (${JSON.stringify(day)})`);
  const why = await rowsOf(3);
  ok(why.length === 3 && cell(why, 'replayed') === '1,–,–' && cell(why, 'no_event') === '–,2,–', `${n}: why starts were unknown, only the reasons that happened (${JSON.stringify(why)})`);
  const labels = await page.$$eval('.origins-group:nth-child(3) tbody th', (els) => els.map((e) => e.textContent));
  ok(labels.includes('Message already used by another turn') && !labels.some((l) => /_/.test(l)), `${n}: in words, not the log's keywords`);
  const how = await rowsOf(4);
  ok(how.map((r) => r[0]).join(',') === 'words,again,reaction,recent' && cell(how, 'words') === '2,2,–' && cell(how, 'again') === '1,1,–' && cell(how, 'reaction') === '–,–,1' && cell(how, 'recent') === '1,1,–', `${n}: how a message was matched, only for the person turns of the week (${JSON.stringify(how)})`);
  const howLabels = await page.$$eval('.origins-group:nth-child(4) tbody th', (els) => els.map((e) => e.textContent));
  ok(howLabels.join('|') === 'Same words|Sent again|A reaction|Only a recent message', `${n}: in words (${howLabels.join(', ')})`);
  const jobs = await rowsOf(5);
  ok(jobs.map((r) => r[0]).sort().join(',') === 'changed,consolidate,morning-briefing,other', `${n}: Logos's own jobs by name, any other as "Other jobs", and those whose instructions changed (${jobs.map((r) => r[0])})`);
  const jobLabels = await page.$$eval('.origins-group:nth-child(5) tbody th', (els) => els.map((e) => e.textContent));
  ok(jobLabels.includes('Morning briefing (weekdays)') && jobLabels.includes('Tidy the brain (nightly)') && jobLabels.includes('Other jobs') && jobLabels.includes('Instructions changed') && !jobLabels.some((l) => /[a-z]-[a-z]/.test(l) && !/\(/.test(l)), `${n}: the jobs in words (${jobLabels.join(', ')})`);
  ok(cell(jobs, 'consolidate') === '2,–,–' && cell(jobs, 'morning-briefing') === '–,3,–' && cell(jobs, 'other') === '1,1,–' && cell(jobs, 'changed') === '–,1,–', `${n}: the jobs' counts, and one job with changed instructions (${JSON.stringify(jobs)})`);
  ok(!/my-own-job/.test(await page.locator('main, body').first().innerText()), `${n}: no free-text job name on the page`);
  // read-only: nothing to press in the page itself, no explanatory paragraphs
  ok(await page.locator('.origins-who button, .origins-who input, .origins-who select').count() === 0, `${n}: nothing to press: it is only counts`);
  ok(await page.locator('.origins-who p').count() === 0, `${n}: no explanatory paragraph`);
  ok(await page.locator('.origins-table').evaluateAll((ts) => ts.every((t) => t.tagName === 'TABLE' && t.querySelectorAll('th[scope="col"]').length === 4 && t.querySelectorAll('tbody th[scope="row"]').length >= 1)), `${n}: real tables with row and column headers`);
  ok((await sideways(page)) <= 0, `${n}: the page itself does not scroll sideways (${await sideways(page)})`);
  if (phone) {
    const sc = await page.locator('.origins-group .perm-scroll').first().evaluate((e) => ({ sc: e.scrollWidth, cl: e.clientWidth, ov: getComputedStyle(e).overflowX }));
    ok(sc.ov === 'auto' || sc.ov === 'scroll', `phone: a table scrolls inside its own box (${sc.sc} in ${sc.cl})`);
    ok(await page.locator('.origins-table tbody th.perm-rule').first().evaluate((e) => getComputedStyle(e).position) === 'sticky', 'phone: the kind column stays put');
  }
  // the page keeps its place when it is looked at again: no redraw of its own
  await page.evaluate(() => { const s = document.querySelector('.origins-group:nth-child(3)'); s.scrollIntoView(); });
  const before = await page.evaluate(() => document.querySelector('.origins-group:nth-child(3)').getBoundingClientRect().top);
  await page.waitForTimeout(1500);
  const after = await page.evaluate(() => document.querySelector('.origins-group:nth-child(3)').getBoundingClientRect().top);
  ok(Math.abs(after - before) <= 1, `${n}: the page keeps its scroll place (${before} -> ${after})`);
  await full(page, `${OUT}/origins-${n}.png`);

  // ── back ──
  if (phone) await page.locator('.topbar-back').tap(); else await page.locator('.set-crumb-page a.perm-crumb-back').click();
  await wait(page, '.perm-overview');
  ok(await page.locator('.perm-overview').count() === 1 && /#\/settings\/permissions$/.test(await page.evaluate(() => location.hash)), `${n}: back to Permissions`);
  ok(errs.length === 0, `${n}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
