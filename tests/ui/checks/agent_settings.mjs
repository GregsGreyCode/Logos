// Agent settings (E6): #/agents/<name>/settings on a phone and a desktop. Personality with a preview of
// what changes and its history, the model, the chat settings.
// Since 3 Dec (one shape for every Settings page): groups of rows; the personality and the names are typed in a form
// sheet, earlier versions in a sheet, the model and window are dropdowns (a desktop) or a value that opens a sheet (a
// phone). Every change is saved the moment it is made, the row saying "Saved."; one that waits for the agent's restart
// brings a banner at the top ("Saved. Applies when … restarts · Restart now", in view on a phone as the page scrolls),
// a new name (used at once) none. Restart now asks, restarts with its progress, and the banner goes once it is back.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const SHOTS = process.env.SHOTS || process.argv[2];

for (const [label, opts] of [['phone', { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }],
  ['desktop', { viewport: { width: 1440, height: 900 } }]]) {
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage(); const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const reqs = []; page.on('request', (r) => { if (r.method() !== 'GET' && r.url().includes('/api/')) reqs.push(`${r.method()} ${new URL(r.url()).pathname} ${r.postData() || ''}`); });
  const puts = () => reqs.filter((r) => r.startsWith('PUT /api/v2/agents/gary/settings'));
  const banner = page.locator('.apply-banner');
  const savedOn = (row) => page.locator(`${row} .st-saved`).innerText().catch(() => '');
  // Reached from the agent's views (the pill at the top right), not from a button among its routines (7 Dec).
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/agents`); await page.waitForTimeout(1500);
  ok(await page.locator('.rc-page a[href$="/settings"]').count() === 0, `${label}: no Settings button among the routines`);
  await page.goto(`http://127.0.0.1:${process.env.PORT || 8779}/#/brain/gary`); await page.waitForTimeout(1500);
  await page.locator('.agent-menu > summary, summary.agent-tab').first().click(); await page.waitForTimeout(300);
  const link = page.locator('a.agent-tab[href="#/agents/gary/settings"]').first();
  ok(await link.isVisible(), `${label}: the agent's views lead to its settings`);
  await link.click(); await page.waitForTimeout(1500);
  ok(page.url().endsWith('#/agents/gary/settings'), `${label}: it opens #/agents/gary/settings`);
  const heads = await page.$$eval('.agent-settings .st-group > .st-h', (els) => els.map((e) => e.textContent));
  ok(heads.join('|') === 'Personality|Model|Day and night|Changes|Voice|Behaviour|Chat look', `${label}: its sections (Day and night for whoever manages Logos), no Apply section (${heads})`);
  ok(await page.locator('.agent-look .colour-row .st-title', { hasText: /^Colour$/ }).count() === 1, `${label}: the agent's colour is set here, in Chat look`);
  // Changes (4 Dec): who changed what, and when; the latest in view, the rest in a sheet.
  ok(/Stopped · .* · by Robin/.test(await page.locator('.agent-changes .st-short').innerText()), `${label}: the latest change, by whom`);
  await page.locator('.agent-changes .st-open').click(); await page.waitForTimeout(400);
  const changeRows = await page.locator('.agent-change').allInnerTexts();
  ok(changeRows.length === 2 && /Instructions, Model/.test(changeRows[1]) && /by Gary/.test(changeRows[1]), `${label}: the Changes sheet lists them (${changeRows.length})`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(400);
  ok(await page.locator('.apply-go, .apply-save').count() === 0 && await page.locator('.agent-settings button', { hasText: /^Save( and restart)?$/ }).count() === 0,
    `${label}: no Save or "Save and restart" at the bottom`);
  ok(!(await banner.isVisible()), `${label}: nothing waiting, no banner`);
  const width = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  ok(width <= 0, `${label}: nothing wider than the screen (${width})`);
  if (label === 'phone') {
    ok(await page.locator('.agent-bar .agent-menu > summary').innerText().then((t) => t.startsWith('Settings')), 'phone: the agent bar says Settings');
    await page.locator('.agent-bar .agent-menu > summary').tap();
    const items = (await page.locator('.agent-bar .agent-menu-list a').allInnerTexts()).map((t) => t.replace(/[↗\s]+$/, ''));
    ok(items.join('|') === 'Chat|Brain|Vault|Routines|Activity|Settings', `phone: the menu has Settings (${items})`);
    await page.locator('.agent-bar .agent-menu > summary').tap();
  }

  // A name: typed in its form sheet, kept with its Save (Enter), used at once: "Saved.", and no banner.
  ok(/Gary's agent/.test(await page.locator('.chat-name-open').innerText()), `${label}: its name, as the row's value`);
  await page.locator('.chat-name-open').click(); await page.waitForTimeout(300);
  const nameSheet = page.locator('.form-sheet.chat-name-sheet');
  ok(await nameSheet.locator('#chat-name').inputValue() === "Gary's agent", `${label}: its name opens in a form sheet`);
  ok(await nameSheet.locator('.fs-save').isDisabled(), `${label}: its Save greyed until the name changes`);
  await nameSheet.locator('#chat-name').fill("Gary's helper");
  ok(!(await nameSheet.locator('.fs-save').isDisabled()), `${label}: and on once it has`);
  await nameSheet.locator('#chat-name').press('Enter'); await page.waitForTimeout(500);
  ok(puts().some((r) => r.includes('"display_name":"Gary\'s helper"')) && await nameSheet.count() === 0, `${label}: Enter saves it and closes the sheet`);
  ok(/Gary's helper/.test(await page.locator('.chat-name-open').innerText()) && (await savedOn('.chat-name-row')) === 'Saved.', `${label}: the row shows it, "Saved."`);
  ok(!(await banner.isVisible()), `${label}: a new name is used at once: no banner`);
  // Typed and closed without saving: asked first.
  await page.locator('.chat-name-open').click(); await page.waitForTimeout(300);
  await nameSheet.locator('#chat-name').fill('Something else');
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(await page.locator('.fs-discard').isVisible() && /Discard changes\?/.test(await page.locator('.fs-discard').innerText()), `${label}: closing with a change asks "Discard changes?"`);
  await page.locator('.fs-discard .ask-no').click(); await page.waitForTimeout(250);
  ok(await nameSheet.isVisible() && await nameSheet.locator('#chat-name').inputValue() === 'Something else', `${label}: Keep editing keeps what was typed`);
  await nameSheet.locator('.fs-cancel').click(); await page.waitForTimeout(250);
  await page.locator('.fs-discard button[type=submit]').click(); await page.waitForTimeout(300);
  ok(await nameSheet.count() === 0 && !puts().some((r) => r.includes('Something else')), `${label}: Discard closes it, nothing saved`);

  // Sub-agents (9 Dec): a switch in the Model group, off, for whoever manages Logos (the server sends it to no one else).
  const sub = page.locator('.agent-behaviour .st-row.agent-subagents-row');
  ok(await sub.count() === 1 && !(await page.locator('#agent-subagents').isChecked()), `${label}: Sub-agents is a row under Behaviour, off`);
  await page.locator('label.switch:has(#agent-subagents)').click(); await page.waitForTimeout(500);
  ok(puts().at(-1).includes('"subagents":true') && await page.locator('#agent-subagents').isChecked(), `${label}: turning it on saves it`);
  await page.locator('label.switch:has(#agent-subagents)').click(); await page.waitForTimeout(500);
  ok(puts().at(-1).includes('"subagents":false'), `${label}: and off again`);

  // Ask after reading the web (10 Dec): a switch in the Chat group, on, for an agent that reads the web.
  const webOk = page.locator('.agent-behaviour .st-row.agent-web-confirm-row');
  ok(await webOk.count() === 1 && await page.locator('#agent-web-confirm').isChecked(), `${label}: Ask after reading the web is a row under Chat, on`);
  ok((await webOk.locator('.st-short').innerText()).length <= 70, `${label}: with one short line under it`);
  await page.locator('label.switch:has(#agent-web-confirm)').click(); await page.waitForTimeout(500);
  ok(puts().at(-1).includes('"web_confirm":false') && !(await page.locator('#agent-web-confirm').isChecked()), `${label}: turning it off saves it`);
  await page.locator('label.switch:has(#agent-web-confirm)').click(); await page.waitForTimeout(500);
  ok(puts().at(-1).includes('"web_confirm":true'), `${label}: and on again`);

  // A switch: saved at once; it waits for the restart, so the banner comes.
  const before = puts().length;
  await page.locator('label.switch:has(#chat-echo)').click(); await page.waitForTimeout(500);
  ok(puts().length === before + 1 && puts().at(-1).includes('"voice_echo":true'), `${label}: a switch is saved the moment it is turned`);
  ok(/Saved/.test(await savedOn('.agent-voice .st-row:has(#chat-echo)')), `${label}: its row says Saved`);
  ok(await banner.isVisible() && /Saved\. Applies when Gary's (agent|helper) restarts/.test(await banner.innerText()) && await banner.locator('.apply-restart', { hasText: 'Restart now' }).isVisible(),
    `${label}: the banner: "Saved. Applies when … restarts · Restart now" (${await banner.innerText().catch(() => '')})`);
  // 4 Dec: a card at the bottom right, over the page (a phone: across the bottom, above the tab bar), so nothing moves.
  const card = await banner.boundingBox(), vp = page.viewportSize(), first = await page.locator('.agent-settings .st-layout').boundingBox();
  const fixed = await banner.evaluate((e) => getComputedStyle(e).position);
  ok(fixed === 'fixed' && card && card.y + card.height > vp.height - (vp.width < 600 ? 110 : 40) && card.y + card.height <= vp.height && card.x + card.width <= vp.width && card.x + card.width > vp.width - 40,
    `${label}: the banner is a card at the bottom right (${JSON.stringify(card)})`);
  ok(first && first.y < 200, `${label}: and the page did not move down for it (${first && Math.round(first.y)})`);
  const btnBox = await banner.locator('.apply-restart').boundingBox(), mainBox = await banner.locator('.apply-banner-main').boundingBox();
  ok(btnBox && mainBox && Math.abs((btnBox.y + btnBox.height / 2) - (mainBox.y + mainBox.height / 2)) <= 1.5, `${label}: Restart now is centred beside its words`);
  await page.screenshot({ path: `${process.argv[2]}/${vp.width < 600 ? '' : 'desk/'}agent-settings-restart-card.png` });

  // Personality: Edit opens it in a form sheet; Save keeps it.
  ok((await page.locator('.soul-row .st-short').innerText()) === 'The default', `${label}: it says it is the default`);
  ok(await page.locator('#soul-text').count() === 0, `${label}: the long text is folded away until Edit`);
  await page.locator('.soul-row .soul-edit').click(); await page.waitForTimeout(250);
  const soul = page.locator('.form-sheet.soul-sheet #soul-text');
  ok(await soul.isVisible() && (await soul.inputValue()).startsWith('# General'), `${label}: Edit opens the agent's own soul in a form sheet`);
  ok(await page.locator('.soul-sheet .fs-save').isDisabled(), `${label}: Save greyed until it changes`);
  await soul.fill((await soul.inputValue()) + '\nAnswer in French when spoken to in French.\n');
  ok((await page.locator('.soul-count').innerText()).includes('of 8,000 characters'), `${label}: a character count`);
  await page.locator('.soul-sheet button', { hasText: 'Preview changes' }).click(); await page.waitForTimeout(200);
  const added = await page.locator('.soul-preview .diff-line.add').allInnerTexts();
  ok(added.some((t) => t.includes('Answer in French')) && await page.locator('.soul-preview .diff-line.del').count() === 0, `${label}: the preview shows the added line, nothing removed`);
  await page.locator('.soul-sheet .fs-save').click(); await page.waitForTimeout(500);
  ok(puts().some((r) => r.includes('Answer in French')) && await page.locator('.soul-sheet').count() === 0, `${label}: Save keeps it and closes the sheet`);
  ok((await page.locator('.soul-row .st-short').innerText()) === 'Your own version' && /Saved/.test(await savedOn('.soul-row')), `${label}: the row says it is your own now, Saved`);
  // History: compare an earlier version.
  ok(await page.locator('.soul-history').count() === 0, `${label}: no Earlier versions row on the page`);
  await page.locator('.soul-edit').click(); await page.waitForSelector('.soul-sheet .soul-versions-btn');
  ok(/Earlier versions · 2/.test(await page.locator('.soul-versions-btn').innerText()), `${label}: Earlier versions is in the editor, with how many`);
  await page.locator('.soul-versions-btn').click(); await page.waitForTimeout(300);
  ok((await page.locator('.ask-panel .soul-version').count()) === 2, `${label}: two earlier versions, in a sheet`);
  await page.locator('.ask-panel .soul-version').first().locator('button', { hasText: 'Compare' }).click(); await page.waitForTimeout(300);
  ok((await page.locator('.ask-panel .soul-old .diff').count()) === 1, `${label}: an earlier version compares with the one in use`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(250);
  ok(await page.locator('.soul-sheet').count() === 1, `${label}: closing the versions leaves the editor open`);
  await page.locator('.soul-sheet .fs-cancel').click(); await page.waitForTimeout(250);
  ok(await page.locator('.soul-sheet').count() === 0, `${label}: Cancel closes the editor, nothing changed`);

  // Model and window: a dropdown on a desktop; on a phone the value, opening a sheet of the choices. A pick is saved.
  const optionsOf = async (id) => {
    if (label === 'desktop') return page.locator(`#${id} option`).allInnerTexts();
    await page.locator(`#${id}-pick`).tap(); await page.waitForTimeout(300);
    const got = await page.locator('.ask-panel .st-option').allInnerTexts();
    await page.keyboard.press('Escape'); await page.waitForTimeout(250);
    return got;
  };
  const models = await optionsOf('model-pick');
  ok(models.length === 2 && models[0].includes('(default)'), `${label}: the models on offer (${models})`);
  ok((await optionsOf('model-window')).some((t) => t.startsWith('65,536 tokens')), `${label}: the context window's sizes`);
  if (label === 'desktop') await page.selectOption('#model-window', '32768');
  else { await page.locator('#model-window-pick').tap(); await page.waitForTimeout(300); await page.locator('.ask-panel .st-option', { hasText: '32,768' }).tap(); }
  await page.waitForTimeout(500);
  ok(puts().at(-1).includes('"context_length":32768') && /Saved/.test(await savedOn('.window-row')), `${label}: a window picked is saved at once, its row says so`);
  ok(await page.locator('.agent-voice .speaker-lang .voice-change').first().isVisible() && await page.locator('a[href="#/settings/speaker"]').count() === 0, `${label}: its speaker voice is changed here, not linked to`);

  // On a phone the banner stays in view as the page scrolls.
  if (label === 'phone') {
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight)); await page.waitForTimeout(300);
    const b = await banner.boundingBox();
    ok(b && b.y >= 0 && b.y + b.height <= 915 && await banner.locator('.apply-restart').isVisible(), `phone: scrolled to the bottom, the banner and Restart now are still in view (${b && Math.round(b.y)})`);
  }
  await page.screenshot({ path: `${SHOTS}/agent_settings_banner_${label}.png` });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${process.argv[2]}/agent_settings_${label}.png`, fullPage: true });

  // Restart now: asks, starts the restart, shows its progress, then that it is back; then the banner goes.
  await banner.locator('.apply-restart').click();
  ok(await until(async () => await page.locator('.ask-panel').isVisible() && (await page.locator('.ask-panel').innerText()).includes('about a minute')), `${label}: Restart now asks first, saying how long`);
  await page.locator('.ask-panel button[type=submit]').click();
  ok(await until(() => reqs.some((r) => r.startsWith('POST /api/v2/agents/gary/settings/apply'))), `${label}: then restarts the agent`);
  ok(await until(async () => (await banner.innerText()).includes('Recreating') && await banner.locator('.apply-bar').isVisible()), `${label}: the banner shows the progress (${await banner.innerText()})`);
  ok(await page.locator('.soul-row .soul-edit').isDisabled() && await page.locator('#chat-echo').isDisabled(), `${label}: nothing can be changed meanwhile`);
  // back after its next look (4 Dec: a fixed 2.6 s was too short on a busy machine)
  ok(await until(async () => (await banner.innerText()).includes('is back') && !(await banner.locator('.apply-restart').isVisible()), 15000), `${label}: and when it is back (${await banner.innerText()})`);
  ok(await banner.locator('details summary', { hasText: 'What it did' }).isVisible(), `${label}: with what it did`);
  ok(!(await page.locator('.soul-row .soul-edit').isDisabled()), `${label}: the page works again`);
  await page.screenshot({ path: `${process.argv[2]}/agent_settings_${label}_done.png` });
  ok(await until(async () => !(await banner.isVisible()), 15000), `${label}: then the banner goes`);
  // A restart asked for in Settings › Permissions that waits for the agent to be idle (7 Dec: this page showed
  // nothing of it): the banner says so, and Cancel stops the wait through the Permissions route.
  const queued = { state: 'queued', message: "Waiting for Gary's agent to be idle…", seconds: 12, lines: [], permissions: true, household: 'household' };
  let waits = true;
  await page.route('**/api/v2/agents/gary/settings', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const r = await route.fetch(); const d = await r.json();
    await route.fulfill({ response: r, json: { ...d, pending: false, apply: waits ? queued : { state: 'idle' } } });
  });
  await page.route('**/api/v2/agents/gary/settings/apply', (route) => route.fulfill({ json: waits ? queued : { state: 'idle' } }));
  await page.route('**/api/v2/permissions/restart/cancel', (route) => { waits = false; return route.fulfill({ json: { state: 'idle', cancelled: true } }); });
  await page.reload(); await page.waitForSelector('.agent-settings .apply-banner', { state: 'attached', timeout: 10000 });
  ok(await until(async () => await banner.isVisible() && /Waiting for Gary's agent to be idle to restart, asked from Settings › Permissions/.test(await banner.innerText())),
    `${label}: a restart that waits for idle, asked in Permissions, is said here (${await banner.innerText().catch(() => '')})`);
  ok(await banner.locator('.apply-stop-wait').isVisible() && !(await banner.locator('.apply-restart').isVisible()) && !(await page.locator('.soul-row .soul-edit').isDisabled()),
    `${label}: with Cancel, and the settings can still be changed`);
  await page.screenshot({ path: `${process.argv[2]}/agent_settings_${label}_queued.png` });
  await banner.locator('.apply-stop-wait').click();
  ok(await until(() => reqs.some((r) => r.startsWith('POST /api/v2/permissions/restart/cancel') && r.includes('"agent":"gary"') && r.includes('"household":"household"')))
    && await until(async () => !(await banner.isVisible())), `${label}: Cancel stops the wait, and the banner goes`);
  ok(errs.length === 0, `${label}: no page errors ${errs.join(' | ')}`);
  await ctx.close();
}
await browser.close();
