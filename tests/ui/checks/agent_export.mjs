// Export an agent (7 Dec; gateway/ui/agent-export.js): from a person's page in People (whoever manages Logos) and
// from Settings › Your account (yourself): the files made, a passphrase typed twice, how far it is, download, delete.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const errs = [];
const fits = (page) => page.evaluate(() => document.scrollingElement.scrollWidth <= innerWidth + 1);
const asked = async (page) => page.evaluate(() => fetch('/__exports').then((r) => r.json()));

// A phone, as whoever manages Logos: Ann's page in People.
let page = await browser.newPage({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/#/people/ann`); await page.waitForTimeout(2500);
const sec = page.locator('section[aria-label="Export their agent"]');
ok(await sec.count() === 1 && /Nothing changes here/.test(await sec.textContent()), 'a person’s page: Export their agent, and that nothing changes here');
ok(await page.evaluate(() => {
  const a = document.querySelector('section[aria-label="Export their agent"]'), b = document.querySelector('section[aria-label="Remove"]');
  return !!a && !!b && !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
}), 'it sits above Remove, not in it');
await sec.getByRole('button', { name: 'Export agent…' }).tap(); await page.waitForTimeout(700);
const dlg = page.getByRole('dialog', { name: 'Export Ann’s agent' });
ok(await dlg.isVisible(), 'the button opens a sheet named for them');
ok(/locked with a passphrase you choose now.*kept nowhere.*cannot be opened/s.test(await dlg.locator('.ax-warn').textContent()), 'a plain warning: the passphrase is kept nowhere');
ok(/mailbox connection/.test(await dlg.locator('.ax-form').textContent()), 'says what goes into the file');
const file = dlg.locator('.ax-file');
ok(await file.count() === 1 && /734 MB/.test(await file.textContent()) && /Made by Gary/.test(await file.textContent()) && /Deleted from this Logos on/.test(await file.textContent()),
  'a file already made: its day, size, who made it and when it goes');
ok(/\/api\/v2\/people\/ann\/exports\/aaaaaaaaaaaaaaaa\/download$/.test(await file.getByRole('link', { name: 'Download' }).getAttribute('href')), 'Download is a link to the file itself');
ok(await fits(page), 'phone: nothing wider than the screen');
await page.screenshot({ path: `${OUT}/agent-export-phone.png` });

// The passphrase, twice: too short, then not the same, then right.
await dlg.locator('#ax-pass').fill('short'); await dlg.locator('#ax-pass2').fill('short');
await dlg.getByRole('button', { name: 'Make the file' }).tap(); await page.waitForTimeout(200);
ok(/at least 10 characters/.test(await dlg.locator('.ax-msg').textContent()) && (await asked(page)).posted.length === 0, 'a short passphrase is refused before anything is sent');
await dlg.locator('#ax-pass').fill('a long passphrase'); await dlg.locator('#ax-pass2').fill('a long passphrasf');
await dlg.getByRole('button', { name: 'Make the file' }).tap(); await page.waitForTimeout(200);
ok(/not the same/.test(await dlg.locator('.ax-msg').textContent()) && (await asked(page)).posted.length === 0, 'two different passphrases are refused');
ok(await dlg.locator('#ax-pass').getAttribute('type') === 'password', 'the passphrase is not shown as it is typed');
await dlg.locator('#ax-pass2').fill('a long passphrase');
await dlg.getByRole('button', { name: 'Make the file' }).tap(); await page.waitForTimeout(600);
const posted = (await asked(page)).posted;
ok(posted.length === 1 && posted[0].who === 'ann' && posted[0].passphrase === 'a long passphrase', 'then it is sent once, for that person');
ok(await dlg.locator('.ax-running').isVisible() && await dlg.locator('.ax-form').count() === 0, 'while it is made: how far it is, and no form');
await page.screenshot({ path: `${OUT}/agent-export-running.png` });
await page.waitForTimeout(5000);
ok(await dlg.locator('.ax-done').isVisible() && await dlg.locator('.ax-file').count() === 2, 'when it is ready it says so, and the new file is first in the list');
ok(/52 MB/.test(await dlg.locator('.ax-file').first().textContent()), 'with its size');
ok(await dlg.locator('#ax-pass').inputValue() === '', 'the passphrase is not kept in the form');

// Download, then delete (asked twice).
const [download] = await Promise.all([page.waitForEvent('download', { timeout: 5000 }).catch(() => null),
  dlg.locator('.ax-file').first().getByRole('link', { name: 'Download' }).click()]);
ok(!!download && /\.logos-agent$/.test(download.suggestedFilename()), 'Download saves a .logos-agent file');
const del = dlg.locator('.ax-file').first().getByRole('button', { name: 'Delete' });
await del.tap(); await page.waitForTimeout(200);
ok((await asked(page)).deleted.length === 0 && /Press again/.test(await del.textContent()), 'Delete asks once more');
await del.tap(); await page.waitForTimeout(700);
ok((await asked(page)).deleted[0] === 'bbbbbbbbbbbbbbbb' && await dlg.locator('.ax-file').count() === 1, 'then the file is gone from the list');
await dlg.getByRole('button', { name: 'Close' }).tap(); await page.waitForTimeout(300);
ok(await page.getByRole('dialog', { name: 'Export Ann’s agent' }).count() === 0, 'the sheet closes');

// Someone invited, with no agent yet: no export on their page.
await page.goto(`${BASE}/#/people/cleo`); await page.waitForTimeout(1500);
ok(await page.locator('section[aria-label="Export their agent"]').count() === 0, 'someone without an agent has no Export on their page');
await page.close();

// Desktop, yourself: Settings › Your account › Your agent.
page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
page.on('pageerror', (e) => errs.push(e.message));
await page.goto(`${BASE}/#/settings/account`); await page.waitForTimeout(2500);
const row = page.locator('.acc-export');
ok(await row.isVisible() && /Take it with you/.test(await row.textContent()), 'Settings › Your account: a row for your own agent');
await row.locator('.acc-export-pick').click(); await page.waitForTimeout(700);
const mine = page.getByRole('dialog', { name: 'Export your agent' });
ok(await mine.isVisible() && /Everything your agent knows/.test(await mine.textContent()), 'it opens the same sheet, in your own words');
ok(await mine.locator('.ax-file').count() === 0 && await mine.locator('#ax-pass').isVisible(), 'nothing made yet: the passphrase form alone');
await page.screenshot({ path: `${OUT}/desk/agent-export-self.png` });
await page.close();
ok(errs.length === 0, `no page errors${errs.length ? ': ' + errs.join(' | ') : ''}`);
await browser.close();
