// F43 (27 Nov): several mailboxes per person, Gmail and Outlook mixed. One card each (status, private
// senders, Disconnect) and "+ Add another mailbox", on a phone and on a desktop.
// Reply drafts, one switch a mailbox, in that mailbox's own sheet ("Let Quill save drafts in ..."), and for an Outlook mailbox
// connected read-only a Reconnect button in view, which starts Microsoft's sign-in for that mailbox.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const sizes = [['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }],
               ['desktop', { viewport: { width: 1280, height: 860 } }]];
for (const [label, opts] of sizes) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const press = (loc) => (opts.hasTouch ? loc.tap() : loc.click());
  const S = { agent: 'gary', agent_name: 'Quill', outlook_ready: true, is_admin: true, signin: null, mailboxes: [
    { id: 'aaaa0001', kind: 'outlook', address: 'gary@hotmail.example', exclude: ['mybank.example'], health: { synced: '2026-11-27T09:00:00Z', error: null },
      drafts: false, can_draft: false, drafts_state: 'off' }] };
  const sent = [];
  await page.route('**/api/v2/mail**', async (route) => {
    const r = route.request(), u = new URL(r.url()), body = r.postData() ? JSON.parse(r.postData()) : null;
    sent.push([r.method(), u.pathname + u.search, body]);
    if (r.method() === 'GET') return route.fulfill({ json: S });
    if (u.pathname.endsWith('/gmail')) {
      S.mailboxes.push({ id: 'cccc0002', kind: 'gmail', address: body.address, exclude: [], health: null, drafts: false, can_draft: true, drafts_state: 'off' });
      return route.fulfill({ json: { connected: true, inbox: 7, id: 'cccc0002' } });
    }
    if (u.pathname.endsWith('/exclude')) {
      const b = S.mailboxes.find((m) => m.id === body.box); b.exclude = [...b.exclude, body.sender];
      return route.fulfill({ json: { exclude: b.exclude, id: b.id } });
    }
    if (u.pathname.endsWith('/drafts')) {
      const b = S.mailboxes.find((m) => m.id === body.box); b.drafts = body.on;
      b.drafts_state = !body.on ? 'off' : b.can_draft ? 'on' : 'reconnect';
      return route.fulfill({ json: { id: b.id, drafts: b.drafts, can_draft: b.can_draft, drafts_state: b.drafts_state, needs_reconnect: body.on && !b.can_draft } });
    }
    if (u.pathname.endsWith('/outlook')) {
      S.signin = { state: 'waiting', code: 'ABCD1234', url: 'https://microsoft.example/devicelogin', expires: 9e9 };
      return route.fulfill({ json: S.signin });
    }
    if (r.method() === 'DELETE') { S.mailboxes = S.mailboxes.filter((m) => m.id !== u.searchParams.get('box')); return route.fulfill({ json: { disconnected: true } }); }
    return route.fulfill({ status: 404, json: {} });
  });
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/settings/email`); await page.waitForTimeout(1500);
  ok(await page.locator('.mail-card').count() === 1 && await page.getByRole('button', { name: 'Add another mailbox' }).count() === 1,
    `${label}: one line, and Add another mailbox`);
  await press(page.getByRole('button', { name: 'Add another mailbox' })); await page.waitForTimeout(300);
  ok(await page.getByText('Which email is the other mailbox?').count() === 1, `${label}: it asks which kind`);
  await press(page.getByRole('button', { name: 'Back' })); await page.waitForTimeout(400);
  ok(await page.locator('.mail-card').count() === 1, `${label}: Back returns to the mailboxes`);
  await press(page.getByRole('button', { name: 'Add another mailbox' })); await page.waitForTimeout(300);
  await press(page.getByRole('button', { name: 'Gmail' })); await page.waitForTimeout(300);
  await page.fill('#mail-addr', 'gary@gmail.example'); await page.fill('#mail-pw', 'abcd efgh ijkl mnop');
  await press(page.getByRole('button', { name: 'Connect' })); await page.waitForTimeout(700);
  const cards = page.locator('.mail-card');
  ok(await cards.count() === 2 && await cards.nth(0).getByText('gary@hotmail.example').count() === 1
     && await cards.nth(1).getByText('gary@gmail.example').count() === 1, `${label}: the second mailbox is added, not swapped in`);
  ok((await cards.nth(1).innerText()).includes('Gmail') && (await cards.nth(0).innerText()).includes('Outlook.com'),
    `${label}: Gmail and Outlook side by side`);
  // private senders belong to one mailbox: its details open in a sheet (3 Dec: one line a mailbox)
  await press(cards.nth(1).locator('.st-open')); await page.waitForTimeout(300);
  const sh = page.locator('.pick-panel');
  await sh.locator('input[aria-label^="A sender to keep private"]').fill('doctor.example');
  await press(sh.getByRole('button', { name: 'Add', exact: true })); await page.waitForTimeout(500);
  const ex = sent.find(([m, p]) => p.endsWith('/exclude'));
  ok(ex && ex[2].box === 'cccc0002' && ex[2].sender === 'doctor.example', `${label}: a private sender is kept for that mailbox only`);
  ok(await sh.locator('.mail-chip', { hasText: 'doctor.example' }).count() === 1 && /1 private/.test(await page.locator('.mail-card').nth(1).innerText()), `${label}: it shows in that mailbox's sheet and line, and the sheet stays open`);
  await press(sh.locator('.pick-close')); await page.waitForTimeout(300);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
  ok(wide, `${label}: no sideways scrolling`);
  // (a full-page shot resizes the window, and the desktop layout then draws the page again)
  await page.screenshot({ path: `${process.argv[2]}/mail-two-${label}.png`, fullPage: label === 'phone' });
  // Reply drafts: a switch each, and Reconnect in view for the Outlook mailbox connected read-only.
  const openBox = async (id) => { await press(page.locator(`.mail-card[data-box="${id}"] .st-open`)); await page.waitForSelector(`.mail-sheet #mail-drafts-${id}`, { state: 'attached' }); };
  const shut = async () => { if (await page.locator('.mail-sheet').count()) { await page.keyboard.press('Escape'); await page.waitForTimeout(300); } };
  ok(await page.locator('.mail-page .mail-drafts-group').count() === 0, `${label}: no Reply drafts group on the page`);
  await openBox('cccc0002');
  ok(await page.locator('.mail-sheet .mail-drafts').count() === 1, `${label}: Reply drafts is a switch in the mailbox's own sheet`);
  ok(await page.getByRole('switch', { name: 'Let Quill save drafts in gary@gmail.example' }).count() === 1
     && !(await page.locator('#mail-drafts-cccc0002').isChecked()), `${label}: "Let Quill save drafts" switch, off at first`);
  ok(await page.getByRole('button', { name: /Reconnect gary@gmail/ }).count() === 0, `${label}: no Reconnect for a mailbox that can save drafts`);
  await press(page.locator('label.switch:has(#mail-drafts-cccc0002)')); await page.waitForTimeout(500);
  const dp = sent.find(([m, p]) => m === 'PUT' && p.endsWith('/drafts'));
  ok(dp && dp[2].box === 'cccc0002' && dp[2].on === true && /drafts on/.test(await page.locator('.mail-card').nth(1).innerText()),
    `${label}: turning it on saves it for that mailbox`);
  await page.screenshot({ path: `${process.argv[2]}/mail-drafts-${label}.png`, fullPage: label === 'phone' });
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${label}: no sideways scrolling with Reply drafts`);
  await shut(); await openBox('aaaa0001');
  const rc = page.getByRole('button', { name: 'Reconnect gary@hotmail.example to allow drafts' });
  await rc.scrollIntoViewIfNeeded();
  ok(await rc.isVisible(), `${label}: Reconnect to allow drafts is a visible button, in the read-only Outlook mailbox's sheet`);
  // Turning it on for the read-only Outlook mailbox starts the reconnect: Microsoft's code for that mailbox.
  await press(page.locator('label.switch:has(#mail-drafts-aaaa0001)')); await page.waitForTimeout(700);
  const oc = sent.find(([m, p]) => m === 'POST' && p.endsWith('/outlook'));
  ok(oc && oc[2] && oc[2].box === 'aaaa0001' && await page.getByText('ABCD1234').count() === 1,
    `${label}: switching on a read-only mailbox starts its reconnect (the code shows)`);
  S.signin = null; await page.reload(); await page.waitForTimeout(1200);
  // disconnect only one of them
  await press(page.locator('.mail-card').nth(0).locator('.st-open')); await page.waitForTimeout(300);
  await press(page.getByRole('button', { name: 'Disconnect gary@hotmail.example' })); await page.waitForTimeout(300);
  ok(await page.locator('.ask-layer').getByText('Disconnect gary@hotmail.example?').count() === 1, `${label}: Disconnect names the mailbox`);
  await press(page.locator('.ask-layer').last().getByRole('button', { name: 'Disconnect', exact: true })); await page.waitForTimeout(600);
  ok(sent.some(([m, p]) => m === 'DELETE' && p.endsWith('?box=aaaa0001')) && await page.locator('.mail-card').count() === 1
     && await page.locator('.mail-card').getByText('gary@gmail.example').count() === 1, `${label}: only that mailbox goes`);
  ok(errs.length === 0, `${label}: no page errors ${errs.join('|')}`);
  await ctx.close();
}
await browser.close();
