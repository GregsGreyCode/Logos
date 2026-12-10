// The copies kept of an agent as it was (10 Dec; gateway/ui/agent-import.js copiesRow): Settings › Your account, under
// the Import row, only while there is a copy. Its sheet lists each copy (when it was made, its size, when it goes);
// Put back asks once, saying the agent stops and that what it has now is copied first, then shows how far the job is
// and how it ended; Delete is pressed twice. The server is stood in for here.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const fits = (page) => page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1);
const NOW = Math.floor(Date.now() / 1000);
const A = 'a'.repeat(16), B = 'b'.repeat(16), C = 'c'.repeat(16);
const COPIES = () => [
  { id: B, made: NOW - 2 * 3600, delete_after: NOW + 30 * 86400 - 2 * 3600, bytes: 1260000000, why: 'put back' },
  { id: A, made: NOW - 3 * 86400, delete_after: NOW + 27 * 86400, bytes: 734000000, why: 'import' }];

// The server, played here. `off`: bringing in is switched off (503). `fail`: the put back ends badly.
async function standIn(page, { copies = COPIES(), off = false, fail = false, refuse = false } = {}) {
  const got = { restores: [], deletes: [], csrf: [] };
  let job = null, looks = 0;
  await page.route(/\/api\/v2\/people\/gary\/imports(\/.*)?(\?.*)?$/, async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const json = (status, body) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
    if (off) return json(req.method() === 'GET' ? 503 : 404, { error: 'unavailable' });
    if (req.method() === 'GET') {
      if (job && job.state === 'running' && ++looks > 1) {
        if (fail) job = { kind: 'import_put_back', state: 'failed', error: 'The copy could not be put back. The agent is as it was.', code: 'rolled_back' };
        else {
          job = { kind: 'import_put_back', state: 'done', label: 'Done', result: { ok: true, put_back: got.restores[0], notes: [],
            copy: { id: C, made: NOW, delete_after: NOW + 30 * 86400, bytes: 1300000000 } } };
          copies.unshift({ id: C, made: NOW, delete_after: NOW + 30 * 86400, bytes: 1300000000, why: 'put back' });
        }
      }
      return json(200, { username: 'gary', can: !(job && job.state === 'running'), why_not: null, keep_days: 30, max_bytes: 1e11, upload: null, job, copies });
    }
    got.csrf.push('x-csrf-token' in req.headers());
    const m = path.match(/\/imports\/copies\/([^/]+)(\/restore)?$/);
    if (!m) return json(404, { error: 'not_found' });
    if (m[2] && req.method() === 'POST') {
      got.restores.push(m[1]);
      if (refuse) return json(409, { error: 'busy', message: 'Something is already being done for them; wait for it to finish.' });
      job = { kind: 'import_put_back', state: 'running', label: 'Keeping a copy of the agent as it is' }; looks = 0;
      return json(202, { ok: true, job });
    }
    if (!m[2] && req.method() === 'DELETE') {
      got.deletes.push(m[1]);
      const i = copies.findIndex((c) => c.id === m[1]);
      if (i < 0) return json(404, { error: 'not_found' });
      copies.splice(i, 1);
      return json(200, { ok: true });
    }
    return json(404, { error: 'not_found' });
  });
  return got;
}
const open = async (page, opts) => {
  page.on('pageerror', (e) => errs.push(e.message));
  const got = await standIn(page, opts);
  await page.goto(`${BASE}/#/settings/account`); await page.waitForTimeout(2500);
  return got;
};

// No copies, and bringing in switched off: no row.
let page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
await open(page, { copies: [] });
ok(await page.locator('.acc-copies').count() === 1 && !await page.locator('.acc-copies').isVisible() && await page.locator('.acc-import').isVisible(),
  'no copies kept: no row (the Import row is there)');
await page.close();
page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
await open(page, { off: true });
ok(!await page.locator('.acc-copies').isVisible() && !await page.locator('.acc-import').isVisible(), 'bringing in switched off: neither row');
await page.close();

// Desktop: two copies.
page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
let got = await open(page);
const row = page.locator('.acc-copies');
ok(await row.isVisible() && /Kept copies/.test(await row.locator('.st-title').textContent()), 'Settings › Your account: a row for the copies kept');
ok(await page.evaluate(() => {
  const a = document.querySelector('.acc-import'), b = document.querySelector('.acc-copies');
  return !!a && !!b && a.nextElementSibling === b;
}), 'it sits right under Import');
ok((await row.locator('.st-pick-value').textContent()).trim() === '2', 'and says how many there are');
await page.screenshot({ path: `${OUT}/desk/agent-copies-row.png` });
await row.locator('.acc-copies-pick').click(); await page.waitForTimeout(700);
let dlg = page.getByRole('dialog', { name: 'Kept copies of your agent' });
ok(await dlg.isVisible() && await dlg.locator('.ai-kept').count() === 2, 'its sheet lists each copy');
const first = dlg.locator('.ai-kept').nth(0), second = dlg.locator('.ai-kept').nth(1);
const year = String(new Date((NOW - 3 * 86400) * 1000).getFullYear());
ok(/1\.3 GB/.test(await first.locator('strong').textContent()) && /734 MB/.test(await second.locator('strong').textContent())
  && (await second.locator('strong').textContent()).includes(year) && /\d{1,2}[:.]\d{2}/.test(await second.locator('strong').textContent()),
  'with when it was made (the day and the time) and its size');
ok(/Deleted on /.test(await first.locator('.when').textContent()) && /Before an import\. Deleted on /.test(await second.locator('.when').textContent())
  && /Before a copy was put back/.test(await first.locator('.when').textContent()), 'when it will be deleted, and what it was made before');
ok(await first.getByRole('button', { name: 'Put back' }).count() === 1 && await first.getByRole('button', { name: 'Delete' }).count() === 1, 'each has Put back and Delete');
ok(await dlg.locator('p').count() <= 1 && await dlg.locator('.ai-kept .when').evaluateAll((els) => els.every((e) => e.textContent.length <= 70)), 'no paragraphs of explanation');
ok(await fits(page), 'nothing wider than the screen');
await page.screenshot({ path: `${OUT}/desk/agent-copies-list.png` });

// Put back: asked once, and it can be answered no.
await second.getByRole('button', { name: 'Put back' }).click(); await page.waitForTimeout(500);
let sure = page.getByRole('dialog', { name: 'Put this copy back?' });
ok(await sure.isVisible() && /The agent stops while this runs/.test(await sure.textContent()) && /What it has now is copied first and kept for 30 days/.test(await sure.textContent()),
  'Put back asks once: the agent stops while it runs, and what it has now is copied first');
await page.screenshot({ path: `${OUT}/desk/agent-copies-sure.png` });
await sure.getByRole('button', { name: 'Cancel' }).click(); await page.waitForTimeout(400);
ok(got.restores.length === 0 && await dlg.locator('.ai-kept').count() === 2, 'Cancel: nothing is sent, the list is still there');
await second.getByRole('button', { name: 'Put back' }).click(); await page.waitForTimeout(500);
sure = page.getByRole('dialog', { name: 'Put this copy back?' });
await sure.getByRole('button', { name: 'Put back' }).click(); await page.waitForTimeout(700);
ok(got.restores.length === 1 && got.restores[0] === A && got.csrf.every(Boolean), 'Put back: that copy is asked for, once, with the CSRF token');
ok(await dlg.locator('.ai-running').isVisible() && /Putting the agent back/.test(await dlg.locator('.ai-running h3').textContent())
  && /Keeping a copy of the agent as it is/.test(await dlg.locator('.ai-running').textContent()) && await dlg.locator('.ai-kept').count() === 0,
  'while it runs: how far it is, and no copy can be pressed');
await page.screenshot({ path: `${OUT}/desk/agent-copies-running.png` });
await page.waitForTimeout(5000);
ok(await dlg.locator('.ai-done').isVisible() && /The agent is as it was on /.test(await dlg.locator('.ai-done').textContent())
  && /What it had just before is kept until /.test(await dlg.locator('.ai-copy').textContent()), 'when it is done: said so, and that what it had just before is kept');
ok(await dlg.locator('.ai-kept').count() === 3, 'and the list has the copy made just before');
await page.screenshot({ path: `${OUT}/desk/agent-copies-done.png` });

// Delete: pressed twice.
const last = dlg.locator('.ai-kept').nth(2);
await last.locator('.ai-forget').click(); await page.waitForTimeout(300);
ok(got.deletes.length === 0 && /Press again to delete/.test(await last.locator('.ai-forget').textContent()), 'Delete asks to be pressed again');
await last.locator('.ai-forget').click(); await page.waitForTimeout(700);
ok(got.deletes.length === 1 && got.deletes[0] === A && await dlg.locator('.ai-kept').count() === 2 && /Deleted\./.test(await dlg.locator('.ai-note').textContent()),
  'pressed again: that copy is deleted and gone from the list');
await dlg.getByRole('button', { name: 'Close' }).click(); await page.waitForTimeout(900);
ok((await row.locator('.st-pick-value').textContent()).trim() === '2' && await row.isVisible(), 'the sheet closes, and the row counts again');
await page.close();

// A put back that fails, and one the server refuses.
page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
got = await open(page, { fail: true });
await page.locator('.acc-copies-pick').click(); await page.waitForTimeout(700);
dlg = page.getByRole('dialog', { name: 'Kept copies of your agent' });
await dlg.locator('.ai-kept').nth(0).getByRole('button', { name: 'Put back' }).click(); await page.waitForTimeout(500);
await page.getByRole('dialog', { name: 'Put this copy back?' }).getByRole('button', { name: 'Put back' }).click();
await page.waitForTimeout(5500);
ok(await dlg.locator('.ai-failed').isVisible() && /The agent is as it was/.test(await dlg.locator('.ai-failed').textContent()) && await dlg.locator('.ai-kept').count() === 2,
  'a put back that fails says why, and the copies are still listed');
await page.screenshot({ path: `${OUT}/desk/agent-copies-failed.png` });
await page.close();
page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
got = await open(page, { refuse: true });
await page.locator('.acc-copies-pick').click(); await page.waitForTimeout(700);
dlg = page.getByRole('dialog', { name: 'Kept copies of your agent' });
await dlg.locator('.ai-kept').nth(0).getByRole('button', { name: 'Put back' }).click(); await page.waitForTimeout(500);
await page.getByRole('dialog', { name: 'Put this copy back?' }).getByRole('button', { name: 'Put back' }).click(); await page.waitForTimeout(700);
ok(/wait for it to finish/.test(await dlg.locator('.ai-note').textContent()) && await dlg.locator('.ai-kept').count() === 2 && await dlg.locator('.ai-running').count() === 0,
  'a put back the server refuses: its words, and nothing starts');
await page.close();

// A phone; the last copy deleted hides the row.
page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
got = await open(page, { copies: COPIES().slice(1) });
await page.locator('.acc-copies-pick').tap(); await page.waitForTimeout(700);
dlg = page.getByRole('dialog', { name: 'Kept copies of your agent' });
ok(await dlg.locator('.ai-kept').count() === 1 && await fits(page), 'phone: the copy, and nothing wider than the screen');
await page.screenshot({ path: `${OUT}/agent-copies-phone.png` });
await dlg.locator('.ai-kept .ai-back').tap(); await page.waitForTimeout(500);
sure = page.getByRole('dialog', { name: 'Put this copy back?' });
ok(await sure.isVisible() && await fits(page), 'phone: the question fits');
await page.screenshot({ path: `${OUT}/agent-copies-sure-phone.png` });
await sure.getByRole('button', { name: 'Cancel' }).tap(); await page.waitForTimeout(900);
await dlg.locator('.ai-forget').tap(); await page.waitForTimeout(300);
await dlg.locator('.ai-forget').tap(); await page.waitForTimeout(700);
ok(got.deletes.length === 1 && got.restores.length === 0 && /No copies are kept/.test(await dlg.textContent()), 'phone: the only copy deleted: the sheet says none is kept');
await dlg.getByRole('button', { name: 'Close' }).tap(); await page.waitForTimeout(900);
ok(!await page.locator('.acc-copies').isVisible(), 'and the row is gone');
await page.close();
ok(errs.length === 0, `no page errors${errs.length ? ': ' + errs.join(' | ') : ''}`);
await browser.close();
