// Bring in an agent file (10 Dec; gateway/ui/agent-import.js): Settings › Your account, beside Export. The file and
// its passphrase (a wrong one says so and the file is not sent twice), what is in it with a switch for each part
// (the mailbox sign-in off until chosen, a part that cannot come in greyed with why), one more question when the
// agent has things of its own (naming the copy that is kept), then how it ended. The server is stood in for here.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const fits = (page) => page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1);
const PASS = 'the right passphrase';
const NOW = Math.floor(Date.now() / 1000);
const FILE = { name: 'ann-agent-2026-12-07.logos-agent', mimeType: 'application/octet-stream', buffer: Buffer.from('LOGOSAGX\x01not a real export') };
const PARTS = [
  { name: 'definition', what: 'Its name and the choices made for it', bytes: 300, how: 'add', does: 'Its name only', can: true },
  { name: 'brain', what: 'Its brain, with its history', bytes: 4200000, how: 'replace', does: 'Replaces its brain; the old one stays in its history', can: true },
  { name: 'memories', what: 'Its memories and scheduled jobs', bytes: 52000, how: 'replace', does: 'Replaces its memories; adds its own scheduled jobs', can: true },
  { name: 'conversations', what: 'Its conversations', bytes: 9100000, how: 'replace', does: 'Only into an agent with no conversations yet', can: false,
    why_not: 'This agent has conversations of its own; two records of conversations cannot be joined.' },
  { name: 'vault', what: 'The photos and documents sent to it', bytes: 734000000, how: 'add', does: 'Adds the files that are not here', can: true },
  { name: 'mail', what: 'Their mailbox connection (a sign-in to their mail)', bytes: 2048, how: 'add', does: 'Adds the mailboxes that are not here', can: true, credential: true }];

// The server, played here: what it was sent is kept in `got`.
async function standIn(page, { fresh }) {
  const got = { uploads: [], opens: [], applies: [] };
  let job = null, looks = 0;
  await page.route(/\/api\/v2\/people\/gary\/imports(\/.*)?$/, async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    const json = (status, body) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
    if (req.method() === 'GET') {
      if (job && job.state === 'running' && ++looks > 1) {
        job = { kind: 'import', state: 'done', label: 'Done', result: { ok: true, notes: [], copy: { id: 'c'.repeat(16), delete_after: NOW + 30 * 86400 },
          parts: [{ name: 'brain', what: 'Its brain, with its history', result: 'Replaced; the brain it had is kept in its history as before-import-20261210-101500' },
            { name: 'vault', what: 'The photos and documents sent to it', result: '212 added, 3 here already' }] } };
      }
      return json(200, { username: 'gary', can: !(job && job.state === 'running'), why_not: null, fresh, has: { conversations: fresh ? 0 : 12, brain_commits: fresh ? 0 : 40 },
        keep_days: 30, max_bytes: 1e11, upload: got.uploads.length ? { id: 'a'.repeat(16), bytes: 28 } : null, job,
        copies: job && job.state === 'done' ? [{ id: 'c'.repeat(16), made: NOW, delete_after: NOW + 30 * 86400, bytes: 52000000, why: 'import' }] : [] });
    }
    if (path.endsWith('/imports')) { got.uploads.push({ bytes: (req.postDataBuffer() || Buffer.alloc(0)).length, type: req.headers()['content-type'] }); return json(201, { ok: true, upload: { id: 'a'.repeat(16), bytes: 28, sent: NOW } }); }
    const body = req.postDataJSON();
    if (path.endsWith('/open')) {
      got.opens.push(body);
      if (body.passphrase !== PASS) return json(400, { error: 'wrong_passphrase', message: 'That passphrase does not open this file.' });
      return json(200, { id: 'a'.repeat(16), bytes: 747000000, fresh, needs_replace: !fresh, keep_days: 30, has: {},
        from: { username: 'ann', display_name: 'Ann', agent_display_name: 'Juno', created: NOW - 3 * 86400, logos: '2.0.0' },
        parts: PARTS.map((p) => (p.name === 'conversations' && fresh ? { ...p, can: true, why_not: undefined } : p)) });
    }
    if (path.endsWith('/apply')) {
      got.applies.push(body);
      if (!fresh && body.replace !== true) return json(409, { error: 'needs_replace', message: 'This agent already has conversations or notes of its own.' });
      job = { kind: 'import', state: 'running', label: 'Keeping a copy of the agent as it is' }; looks = 0;
      return json(202, { ok: true, job });
    }
    return json(404, { error: 'not_found' });
  });
  return got;
}

// Desktop: an agent that has things of its own.
let page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
page.on('pageerror', (e) => errs.push(e.message));
let got = await standIn(page, { fresh: false });
await page.goto(`${BASE}/#/settings/account`); await page.waitForTimeout(2500);
const row = page.locator('.acc-import');
ok(await row.isVisible() && /Agent from another Logos/.test(await row.textContent()), 'Settings › Your account: a row to bring in an agent file');
ok(!await page.locator('.acc-copies').isVisible(), 'no copy is kept yet: no row for the copies');
ok(await page.evaluate(() => {
  const a = document.querySelector('.acc-export'), b = document.querySelector('.acc-import');
  return !!a && !!b && a.nextElementSibling === b;
}), 'it sits right under Export');
await row.locator('.acc-import-pick').click(); await page.waitForTimeout(700);
let dlg = page.getByRole('dialog', { name: 'Bring in an agent file' });
ok(await dlg.isVisible() && await dlg.locator('#ai-file').count() === 1 && await dlg.locator('#ai-pass').getAttribute('type') === 'password', 'its sheet: a file and a passphrase, not shown as typed');
ok(await dlg.locator('p').count() <= 2, 'no paragraphs of explanation');
await dlg.getByRole('button', { name: 'Open' }).click(); await page.waitForTimeout(200);
ok(/Choose the file/.test(await dlg.locator('.ai-msg').textContent()) && got.uploads.length === 0, 'Open without a file asks for one');
await dlg.locator('#ai-file').setInputFiles(FILE);
await dlg.getByRole('button', { name: 'Open' }).click(); await page.waitForTimeout(200);
ok(/Type its passphrase/.test(await dlg.locator('.ai-msg').textContent()) && got.uploads.length === 0, 'and without a passphrase nothing is sent');

// A wrong passphrase, then the right one: the file goes once.
await dlg.locator('#ai-pass').fill('not the passphrase');
await dlg.getByRole('button', { name: 'Open' }).click(); await page.waitForTimeout(700);
ok(/does not open this file/.test(await dlg.locator('.ai-msg').textContent()) && await dlg.locator('.ai-parts').count() === 0, 'a wrong passphrase says so, and nothing is listed');
ok(got.uploads.length === 1 && got.uploads[0].bytes === FILE.buffer.length && got.uploads[0].type === 'application/octet-stream', 'the file was sent as it is, once');
await dlg.locator('#ai-pass').fill(PASS);
await dlg.getByRole('button', { name: 'Open' }).click(); await page.waitForTimeout(700);
ok(got.uploads.length === 1 && got.opens.length === 2, 'the right passphrase opens the file already sent: it is not sent again');

// What is in it.
const part = (name) => dlg.locator(`.ai-part-${name}`);
ok(await dlg.locator('.ai-part').count() === PARTS.length && /Juno, Ann’s/.test(await dlg.locator('.ai-parts h3').textContent()), 'the parts of the file, and whose agent it is');
ok(/747 MB/.test(await dlg.locator('.ai-from').textContent()), 'with when it was made and its size');
ok(await part('brain').locator('input[role="switch"]').isChecked() && /Replaces its brain/.test(await part('brain').textContent()), 'a part is on, and says what it does here');
ok(!await part('mail').locator('input[role="switch"]').isChecked() && /a sign-in to their mail/.test(await part('mail').locator('.st-title').textContent()), 'the mailbox sign-in is off until chosen, and says what it is');
ok(await part('conversations').locator('input[role="switch"]').isDisabled() && !await part('conversations').locator('input[role="switch"]').isChecked()
  && /conversations of its own/.test(await part('conversations').locator('.st-keep').textContent()), 'a part that cannot come in is off and greyed, with why beside it');
await page.screenshot({ path: `${OUT}/desk/agent-import-parts.png` });

// Nothing chosen; then the extra question, which can be answered no.
for (const name of ['definition', 'brain', 'memories', 'vault']) await part(name).locator('label.switch').click();
await dlg.getByRole('button', { name: 'Import' }).click(); await page.waitForTimeout(200);
ok(/Choose at least one part/.test(await dlg.locator('.ai-msg').textContent()) && got.applies.length === 0, 'Import with every switch off asks for a part');
for (const name of ['brain', 'vault']) await part(name).locator('label.switch').click();
await dlg.getByRole('button', { name: 'Import' }).click(); await page.waitForTimeout(500);
let sure = page.getByRole('dialog', { name: 'Replace what this agent has?' });
ok(await sure.isVisible() && /A copy of it as it is now is kept for 30 days/.test(await sure.textContent()), 'an agent with things of its own: asked once more, naming the copy that is kept');
await page.screenshot({ path: `${OUT}/desk/agent-import-sure.png` });
await sure.getByRole('button', { name: 'Cancel' }).click(); await page.waitForTimeout(400);
ok(got.applies.length === 0 && await dlg.locator('.ai-part').count() === PARTS.length, 'Cancel: nothing is sent, the parts are still there');
await dlg.getByRole('button', { name: 'Import' }).click(); await page.waitForTimeout(500);
sure = page.getByRole('dialog', { name: 'Replace what this agent has?' });
await sure.getByRole('button', { name: 'Replace' }).click(); await page.waitForTimeout(700);
ok(got.applies.length === 1 && got.applies[0].replace === true && got.applies[0].passphrase === PASS
  && JSON.stringify(got.applies[0].parts) === JSON.stringify(['brain', 'vault']), 'Replace: the chosen parts are sent once, with the word that it may replace');
ok(await dlg.locator('.ai-running').isVisible() && /Keeping a copy of the agent as it is/.test(await dlg.locator('.ai-running').textContent()), 'while it is brought in: how far it is');
await page.waitForTimeout(5000);
ok(await dlg.locator('.ai-done').isVisible() && await dlg.locator('.ai-results li').count() === 2 && /212 added, 3 here already/.test(await dlg.locator('.ai-results').textContent()),
  'when it is done: what was done, part by part');
ok(/A copy of the agent as it was is kept until/.test(await dlg.locator('.ai-copy').textContent()), 'and that a copy of the agent as it was is kept, until when');
await page.screenshot({ path: `${OUT}/desk/agent-import-done.png` });
await dlg.getByRole('button', { name: 'Close' }).click(); await page.waitForTimeout(300);
ok(await page.getByRole('dialog', { name: 'Bring in an agent file' }).count() === 0, 'the sheet closes');
ok(await page.locator('.acc-copies').isVisible() && (await page.locator('.acc-copies .st-pick-value').textContent()).trim() === '1', 'and the copy that was kept has its row now (agent_copies.mjs)');
await page.close();

// A phone, and a new agent: no extra question.
page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
page.on('pageerror', (e) => errs.push(e.message));
got = await standIn(page, { fresh: true });
await page.goto(`${BASE}/#/settings/account`); await page.waitForTimeout(2500);
await page.locator('.acc-import-pick').tap(); await page.waitForTimeout(700);
dlg = page.getByRole('dialog', { name: 'Bring in an agent file' });
await dlg.locator('#ai-file').setInputFiles(FILE);
await dlg.locator('#ai-pass').fill(PASS);
await dlg.getByRole('button', { name: 'Open' }).tap(); await page.waitForTimeout(900);
ok(await dlg.locator('.ai-part').count() === PARTS.length && await dlg.locator('.ai-part-conversations input[role="switch"]').isChecked(), 'phone: the parts, the conversations too for a new agent');
ok(await fits(page), 'phone: nothing wider than the screen');
await page.screenshot({ path: `${OUT}/agent-import-phone.png` });
await dlg.getByRole('button', { name: 'Import' }).tap(); await page.waitForTimeout(700);
ok(await page.getByRole('dialog', { name: 'Replace what this agent has?' }).count() === 0 && got.applies.length === 1 && got.applies[0].replace === false
  && !got.applies[0].parts.includes('mail') && got.applies[0].parts.includes('conversations'), 'a new agent is not asked twice, and the mailbox sign-in is not sent unasked');
await page.waitForTimeout(5000);
ok(await dlg.locator('.ai-done').isVisible(), 'phone: done');
await page.close();
ok(errs.length === 0, `no page errors${errs.length ? ': ' + errs.join(' | ') : ''}`);
await browser.close();
