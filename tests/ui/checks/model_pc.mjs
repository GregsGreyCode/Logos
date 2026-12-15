// Models › Model PC (7 Dec): the PC's models and settings kept in Logos (gateway/ui/model-pc.js). The card says
// whether the PC is there and has applied the list; a model is changed, copied, added and removed in a form whose
// file pickers offer the PC's own .gguf files; the restart is asked for; linking shows the line once; a game, a
// quiet PC, a left-out model and an unlinked PC each say so. Games by process name are added and removed, with
// Running now offering what the PC saw; a download paused for a game says which. 7 Dec (later): every button one
// height, next to the part it acts on; the games the PC counted by folder are listed.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = (set = {}) => fetch(`${BASE}/__model_pc`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reset: true, set }) });
const asked = async () => (await fetch(`${BASE}/__model_pc`)).json();
const SEC = 'section[aria-label="Model PC"]';
const PAUSE = 'section[aria-label="Pause the model"]';       // its own block of the board since 8 Dec

for (const [w, hgt, mob, n] of [[412, 915, true, 'phone'], [1440, 900, false, 'desktop']]) {
  const ctx = await browser.newContext({ viewport: { width: w, height: hgt }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const open = async () => { await page.goto('about:blank'); await page.goto(`${BASE}/#/models/manage`); await page.waitForSelector(SEC); await page.waitForTimeout(400); };
  const text = () => page.locator(SEC).innerText();

  await reset(); await open();
  let t = await text();
  ok(/Running with these settings \(heard \d+ s ago\)/.test(t), `${n}: the PC is there and has applied the list (${t.split('\n')[2]})`);
  // 11 Dec: a model is a card of facts (checks/model_cards.mjs); its llama settings are behind Details.
  // 13 Dec: a table on a desktop (a card each on a phone): the same facts, down the columns
  ok(mob ? /Window\s*135k tokens/.test(t) && /Sees photos\s*Yes/.test(t) && !/KV cache/.test(t)
    : /Window/.test(t) && /Sees photos/.test(t) && /135k\s*tokens/.test(t) && !/KV cache/.test(t), `${n}: a model's facts as labelled figures, its llama settings off the card's face`);
  if (mob) await page.locator(`${SEC} .pc-card`).nth(1).locator('details > summary').click();
  else await page.locator(`${SEC} .pc-row`).nth(1).locator('.pc-chev').click();
  t = await text();
  ok(/Thinking low/.test(t) && /Model-A-Q4_K_M\.gguf/.test(t) && /KV cache\s*Q8_0/.test(t), `${n}: the second model, and under Details its settings and the file by its name only`);
  ok(!/C:\\models/.test(t), `${n}: no folder paths on the card`);
  ok(!/Logos sends settings, never a command/.test(t), `${n}: the card's explanation is folded away`);
  await page.locator(`${SEC} .pc-state .st-info`).click();
  ok(/Logos sends settings, never a command/.test(await text()), `${n}: the ⓘ opens what Logos can do on the PC`);
  await page.locator(`${SEC} .pc-state .st-info`).click();
  await page.goto('about:blank'); await page.goto(`${BASE}/#/models/live`); await page.waitForSelector('.ml-loaded-box'); await page.waitForTimeout(400);   // (the model's card is on Live)
  const local = await page.locator('.ml-loaded-box').first().innerText().catch(() => '');
  await open();
  ok(/Model PC\s+Change on Manage/.test(local) && !/Changes to config\.yaml need llama-swap restarted/.test(local), `${n}: the local model card points here, not at config.yaml`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll`);
  await page.locator(SEC).screenshot({ path: `${OUT}/model-pc-${n}.png` });
  // 7 Dec (the owner: buttons "at different height", away from what they act on): each next to its part, one height.
  const boxes = await page.locator(`${SEC} .btn`).evaluateAll((bs) => bs.filter((b) => b.offsetParent).map((b) => {
    const r = b.getBoundingClientRect(); return { t: b.textContent.trim(), h: Math.round(r.height), top: Math.round(r.top) };
  }));
  // On a phone the PC's two rare buttons (Restart, Set up again) are smaller (7 Dec): one height between them, and all
  // the others one height; side by side, not full width.
  const pcOwn = mob ? ['Restart the model server', 'Set up again'] : [];
  const rest = boxes.filter((b) => !pcOwn.includes(b.t)), own = boxes.filter((b) => pcOwn.includes(b.t));
  ok(rest.length >= (mob ? 5 : 7) && new Set(rest.map((b) => b.h)).size === 1, `${n}: every other button on the card is one height (${[...new Set(rest.map((b) => b.h))].join(', ')} px)`);
  if (mob) {
    // 13 Dec: no longer smaller (44 px targets everywhere on a phone); they stay side by side, in the strip's header
    ok(own.length === 2 && own[0].h === own[1].h && own[0].h >= 44 && own[0].top === own[1].top,
      `${n}: on a phone Restart and Set up again are one 44 px height and side by side (${own.map((b) => `${b.h}px@${b.top}`).join(', ')})`);
  }
  const inRow = async (sel, names) => {
    const tops = []; for (const nm of names) tops.push(await page.locator(`${SEC} ${sel}`).getByRole('button', { name: nm, exact: true }).evaluate((b) => Math.round(b.getBoundingClientRect().top)).catch(() => null));
    return tops.every((x) => x !== null) && (mob || new Set(tops).size === 1);
  };
  ok(await inRow('.pc-models-head', ['Add a model', 'Download a model']), `${n}: Add a model and Download a model are in the models' header${mob ? '' : ', side by side'}`);
  ok(await inRow('.pc-state', ['Restart the model server', 'Set up again']), `${n}: Restart and Set up again are with the PC's state`);
  ok(await page.locator(`${SEC} .pc-state .btn.ghost`).count() === 2 && await page.locator(`${SEC} .pc-models-head .btn:not(.ghost)`).count() === 1, `${n}: the PC's buttons are quiet, Add a model the one primary`);

  // Change one: the thinking level; the name cannot be changed; saving sends the whole list.
  await page.getByRole('button', { name: 'Change example/model-a-low' }).click();
  const sheet = page.locator('.pc-sheet');
  await sheet.waitFor();
  ok(await sheet.locator('[name="id"]').getAttribute('readonly') !== null, `${n}: an existing model keeps its name`);
  ok((await sheet.locator('[name="model"] option').allTextContents()).some((o) => /Model-B-Q4_K_M\.gguf \(17\.0 GB\)/.test(o)), `${n}: the PC's model files are offered, with their size`);
  ok(!(await sheet.locator('[name="model"] option').allTextContents()).some((o) => /mmproj/i.test(o)), `${n}: the photo files are not offered as models`);
  ok(/Saving restarts the model server/.test(await sheet.innerText()), `${n}: the form says saving restarts the model server`);
  await sheet.screenshot({ path: `${OUT}/model-pc-form-${n}.png` });
  await sheet.locator('[name="thinking"]').selectOption('off');
  await sheet.getByRole('button', { name: 'Save' }).click();
  await sheet.waitFor({ state: 'detached' }); await page.waitForTimeout(500);
  t = await text();
  ok(/Thinking off/.test(t) && /Applying the settings/.test(t), `${n}: the change shows, and the PC is applying it`);
  ok(JSON.stringify((await asked()).at(-1)) === JSON.stringify(['put', ['example/model-a', 'example/model-a-low']]), `${n}: the whole list was sent`);

  // A copy needs a new name; a taken one is refused in the form.
  await page.getByRole('button', { name: 'More about Model A', exact: true }).click();      // 15 Dec: Copy and Remove are in the row's ⋯ menu
  await page.locator('.pc-more-list:not([hidden])').getByRole('menuitem', { name: 'Copy example/model-a', exact: true }).click();
  await sheet.waitFor();
  ok(await sheet.locator('[name="id"]').inputValue() === 'example/model-a-copy', `${n}: a copy starts with a new name`);
  await sheet.locator('[name="id"]').fill('example/model-a');
  await sheet.getByRole('button', { name: 'Save' }).click(); await page.waitForTimeout(300);
  ok(/Another model already has that name/.test(await sheet.innerText()), `${n}: a name already used is refused`);
  await sheet.locator('[name="id"]').fill('example/model-a-wide');
  await sheet.locator('[name="window"]').fill('262144');
  await sheet.getByRole('button', { name: 'Save' }).click();
  await sheet.waitFor({ state: 'detached' }); await page.waitForTimeout(500);
  ok(/Model A Wide/.test(await text()) && (mob ? /Window\s*262k tokens/ : /262k\s*tokens/).test(await text()), `${n}: the copy is on the list`);

  // Remove asks first.
  await page.getByRole('button', { name: 'More about Model A Wide', exact: true }).click();
  await page.locator('.pc-more-list:not([hidden])').getByRole('menuitem', { name: 'Remove example/model-a-wide' }).click();
  ok(/Its files stay on the PC/.test(await page.locator('.ask-panel').last().innerText()), `${n}: removing says the files stay`);
  await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(500);
  ok(!/Model A Wide/.test(await text()), `${n}: removed`);

  // Restart asks first, then says the PC does it.
  await page.getByRole('button', { name: 'Restart the model server' }).click();
  await page.locator('.ask-panel button[type=submit]').click(); await page.waitForTimeout(400);
  ok(/Asked: the PC restarts it within about 10 seconds/.test(await text()), `${n}: the restart is asked for`);
  ok(JSON.stringify((await asked()).at(-1)) === JSON.stringify(['restart']), `${n}: the restart reached the server`);

  // Download a model: asked of the PC, shown with how far it is, and stopped.
  await page.getByRole('button', { name: 'Download a model' }).click();
  await sheet.waitFor();
  ok(/Model C/.test(await sheet.innerText()) && /Size\s*37\.0 GB/.test(await sheet.locator('.pc-card', { hasText: 'Model C' }).innerText()), `${n}: the models that can be downloaded, with their size`);
  await sheet.locator('.pc-keep .st-info').click();
  ok(/huggingface\.co/.test(await sheet.innerText()), `${n}: the ⓘ says where the files come from`);
  await sheet.getByRole('button', { name: 'Download Model C' }).click(); await page.waitForTimeout(400);
  await sheet.getByRole('button', { name: 'Done' }).click();
  await sheet.waitFor({ state: 'detached' }); await page.waitForTimeout(400);
  ok(/Downloading: 12\.0 of 37\.0 GB \(32%\)/.test(await text()), `${n}: how far the download is`);
  ok(JSON.stringify((await asked()).at(-1)) === JSON.stringify(['download', 'example/model-c']), `${n}: the download was asked for`);
  await page.locator(SEC).screenshot({ path: `${OUT}/model-pc-download-${n}.png` });
  await page.getByRole('button', { name: 'Stop downloading Model C' }).click(); await page.waitForTimeout(400);
  ok(!/Downloading:/.test(await text()), `${n}: stopped`);
  await reset({ downloads: [{ id: 'example/model-c', name: 'Model C', got: 0, size: 37 * 2 ** 30, state: 'no room' }] }); await open();
  ok(/Not downloading: the PC's disk has no room for it/.test(await text()), `${n}: no room on the PC says so`);

  // A download waits while a game runs, and says for which.
  await reset({ downloads: [{ id: 'example/model-c', name: 'Model C', got: 12 * 2 ** 30, size: 37 * 2 ** 30, state: 'paused', game: 'ExampleShooter' }] }); await open();
  ok(/Paused while ExampleShooter runs: 12\.0 of 37\.0 GB/.test(await text()), `${n}: a paused download says which game it waits for`);
  await page.locator(`${SEC} .pc-downloads`).screenshot({ path: `${OUT}/model-pc-paused-${n}.png` });

  // Games by process name: listed, added (".exe" taken off), refused when wrong or already there, removed.
  await reset(); await open();
  const games = page.locator(`.pc-games`);
  ok(/ExampleCraft/.test(await games.locator('ul[aria-label="Pauses for"]').innerText()), `${n}: the games list shows`);
  const gameInput = games.locator('input[name="game"]');
  await gameInput.fill('Example Racer.exe'); await games.getByRole('button', { name: 'Add', exact: true }).click(); await page.waitForTimeout(400);
  ok(JSON.stringify((await asked()).at(-1)) === JSON.stringify(['add-game', 'games', 'Example Racer']), `${n}: added without .exe`);
  ok(/Example Racer/.test(await page.locator(`${PAUSE} ul[aria-label="Pauses for"]`).innerText()), `${n}: the new game is on the list`);
  const before = (await asked()).length;
  await page.locator(`input[name="game"]`).fill('bad/name'); await page.locator(`.pc-games`).getByRole('button', { name: 'Add', exact: true }).click(); await page.waitForTimeout(200);
  ok(/letters, digits, spaces, \. - _ only, at most 60/.test(await page.locator(`${PAUSE} .pc-game-msg`).innerText()), `${n}: a name with other characters is refused in place`);
  await page.locator(`input[name="game"]`).fill('examplecraft.EXE'); await page.locator(`.pc-games`).getByRole('button', { name: 'Add', exact: true }).click(); await page.waitForTimeout(200);
  ok(/ExampleCraft is on the list already|examplecraft is on the list already/.test(await page.locator(`${PAUSE} .pc-game-msg`).innerText()), `${n}: a name already there (any case) is refused`);
  ok((await asked()).length === before, `${n}: nothing refused reached the server`);
  await page.locator(`.pc-games`).screenshot({ path: `${OUT}/model-pc-games-refused-${n}.png` });
  // Never a game.
  await page.locator(`input[name="game"]`).fill('ExampleLauncher'); await page.locator(`${PAUSE} select[name="list"]`).selectOption('not_games');
  await page.locator(`.pc-games`).getByRole('button', { name: 'Add', exact: true }).click(); await page.waitForTimeout(400);
  ok(/ExampleLauncher/.test(await page.locator(`${PAUSE} ul[aria-label="Never pauses for"]`).innerText()), `${n}: a name that is never a game`);
  // Running now (7 Dec, later): a plain list under its own header, Look now in that header; each program says what it
  // is to the PC (a game by name, by its folder, never one) or offers Add.
  const run = page.locator(`${PAUSE} .pc-running`);
  ok(await run.locator('.pc-head').getByRole('button', { name: 'Look now' }).count() === 1, `${n}: Look now is in the Running now header`);
  ok(/ExampleShooter/.test(await run.innerText()) && /seen 2 min ago/.test(await run.locator('.pc-head').innerText()), `${n}: Running now lists what the PC saw, and when`);
  const mark = async (name) => (await run.locator('.pc-chip', { hasText: name }).innerText()).replace(/\s+/g, ' ');
  ok(/Pauses · games folder/.test(await mark('ExampleShooter')), `${n}: a game found by folder says so (${await mark('ExampleShooter')})`);
  ok(/Pauses$/.test((await mark('ExampleCraft')).trim()) && await run.getByRole('button', { name: 'Pause for ExampleCraft' }).count() === 0, `${n}: one on the games list says so, without Add`);
  // The page stays where it was (8 Dec, the owner: adding a program and taking it off "moved me twice"): the page is
  // drawn anew after a change, and what was in view stays in the same place on screen.
  const runHead = page.locator(`${PAUSE} .pc-running h4`);
  const placeAt = async (loc) => { await loc.evaluate((el) => window.scrollBy(0, el.getBoundingClientRect().top - 120)); await page.waitForTimeout(100); };
  const topOf = (loc) => loc.evaluate((el) => Math.round(el.getBoundingClientRect().top));
  await placeAt(runHead); const runWas = await topOf(runHead);
  await run.getByRole('button', { name: 'Pause for ExampleBrowser' }).click(); await page.waitForTimeout(400);
  ok(Math.abs(await topOf(runHead) - runWas) <= 2, `${n}: adding from Running now keeps the page where it was (${runWas} → ${await topOf(runHead)})`);
  ok(JSON.stringify((await asked()).at(-1)) === JSON.stringify(['add-game', 'games', 'ExampleBrowser']), `${n}: Add beside a running program adds it`);
  await page.locator(`${PAUSE} .pc-running`).getByRole('button', { name: 'Look now' }).click(); await page.waitForTimeout(300);
  ok(JSON.stringify((await asked()).at(-1)) === JSON.stringify(['look']), `${n}: Look now asks the PC`);
  await page.locator(`${PAUSE} .pc-running .pc-chip`, { hasText: 'ExamplePainter' }).waitFor({ timeout: 8000 }).catch(() => {});
  ok(/ExamplePainter/.test(await page.locator(`${PAUSE} .pc-running`).innerText()) && /seen just now/.test(await page.locator(`${PAUSE} .pc-running`).innerText()), `${n}: and the list is drawn again once the PC has answered`);
  // Counted as games: the names typed here, and those the PC counted by folder, with when it last saw them.
  const seenRows = page.locator(`${PAUSE} ul[aria-label="Pauses for"]`);
  t = (await seenRows.innerText()).replace(/\s+/g, ' ');
  ok(/ExampleQuest-Win64-Shipping found by the PC in a games folder · seen 2 h ago/.test(t) && /ExampleShooter found by the PC in a games folder · seen 2 min ago/.test(t), `${n}: games the PC counted by folder are listed, with when (${t.slice(0, 80)})`);
  ok((t.match(/ExampleCraft/g) || []).length === 1 && /ExampleCraft added here (running )?Remove/.test(t), `${n}: a name added here is listed once, says so, with Remove`);
  ok(await seenRows.locator('li', { hasText: 'ExampleShooter' }).getByRole('button').count() === 0, `${n}: a game the PC found by itself is only said, with nothing to press`);
  await page.locator(`input[name="game"]`).fill('ExampleQuest-Win64-Shipping'); await page.locator(`${PAUSE} select[name="list"]`).selectOption('not_games');
  await page.locator(`.pc-games`).getByRole('button', { name: 'Add', exact: true }).click(); await page.waitForTimeout(400);
  ok(JSON.stringify((await asked()).at(-1)) === JSON.stringify(['add-game', 'not_games', 'ExampleQuest-Win64-Shipping'])
    && /ExampleQuest-Win64-Shipping/.test(await page.locator(`${PAUSE} ul[aria-label="Never pauses for"]`).innerText())
    && !/ExampleQuest/.test(await page.locator(`${PAUSE} ul[aria-label="Pauses for"]`).innerText()), `${n}: one found by folder that is not a game is typed into Never pauses for, and moves there`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll with the games`);
  await page.locator(`.pc-games`).screenshot({ path: `${OUT}/model-pc-games-${n}.png` });
  const listHead = page.locator(`.pc-games h4`, { hasText: 'Pauses for' }).first();
  await placeAt(listHead); const listWas = await topOf(listHead);
  await page.locator(`${PAUSE} ul[aria-label="Pauses for"]`).getByRole('button', { name: 'Remove Example Racer' }).click(); await page.waitForTimeout(400);
  ok(Math.abs(await topOf(listHead) - listWas) <= 2, `${n}: removing one keeps the page where it was (${listWas} → ${await topOf(listHead)})`);
  ok(!/Example Racer/.test(await page.locator(`${PAUSE} ul[aria-label="Pauses for"]`).innerText()) && JSON.stringify((await asked()).at(-1)) === JSON.stringify(['remove-game', 'games', 'Example Racer']), `${n}: a game is removed`);

  // What the PC is doing, in the status.
  await reset({ game: 'ExampleGame' }); await open();
  ok(/ExampleGame is running on the PC, so the model is off/.test(await text()), `${n}: a game says so, by name`);
  await reset({ heard: false, seen_at: Date.now() / 1000 - 3600 }); await open();
  ok(/Not heard from since/.test(await text()), `${n}: a quiet PC says so`);
  await reset({ error: 'example/model-b: the model file is not on this PC' }); await open();
  ok(/The PC left out: example\/model-b: the model file is not on this PC/.test(await text()), `${n}: a model the PC left out`);

  // The PC's watcher is not the version Logos serves: nothing when it is, "updating itself" for one that can,
  // and "old: run the setup line again" for one that cannot or could not (with what the PC said).
  await reset(); await open();
  ok(!/The PC's watcher is/.test(await text()), `${n}: a current watcher says nothing`);
  await reset({ watcher: '4', watcher_served: '5', watcher_state: 'updating' }); await open();
  t = await text();
  ok(/The PC's watcher is updating itself \(version 4 to 5\)/.test(t) && !/watcher is old/.test(t), `${n}: a watcher that updates itself says so`);
  await reset({ watcher: '3', watcher_served: '4', watcher_state: 'old' }); await open();
  t = await text();
  ok(/The PC's watcher is old: run the setup command again/.test(t) && /It is version 3; Logos serves version 4\./.test(t) && !/updating itself/.test(t), `${n}: an old watcher says to run the setup command again`);
  ok(await page.locator(`${SEC} .notice.pc-watcher`).count() === 1 && await page.getByRole('button', { name: 'Set up again' }).isVisible(), `${n}: as a notice, with Set up again there for a new command`);
  // A linked PC: getting a new command asks first, because the PC stops answering until it is run (7 Dec: it went quiet
  // with no warning). Cancel keeps the link: nothing is asked of the server.
  {
    const before = (await asked()).length;
    await page.getByRole('button', { name: 'Set up again' }).click(); await sheet.waitFor();
    ok(/Set up the model PC again/.test(await sheet.innerText()), `${n}: the sheet says it sets the PC up again`);
    await sheet.getByRole('button', { name: 'Get setup command' }).click();
    const q = page.locator('.ask-panel', { hasText: 'Get a new setup command?' }); await q.waitFor();
    ok(/Get a new setup command\?/.test(await q.innerText()) && /stops answering until the new command is run/.test(await q.innerText()), `${n}: it asks first, saying the PC stops answering`);
    await q.getByRole('button', { name: 'Cancel' }).click(); await page.waitForTimeout(300);
    ok((await asked()).length === before && await sheet.locator('.pc-line').isHidden(), `${n}: Cancel asks nothing of the server and shows no command`);
    await sheet.getByRole('button', { name: /Cancel|Done/ }).first().click(); await page.waitForTimeout(300);
  }
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll with the notice`);
  await page.locator(SEC).screenshot({ path: `${OUT}/model-pc-old-watcher-${n}.png` });
  await reset({ watcher: '4', watcher_served: '5', watcher_state: 'old', watcher_error: 'the watcher could not update itself to version 5: the file fetched does not have the sha256 Logos named' }); await open();
  ok(/watcher is old: run the setup command again.*The PC said: the watcher could not update itself to version 5/.test(await text()), `${n}: an update that failed says why`);

  // Not linked: one line and the way in; linking shows the line once.
  await reset({ linked: false, models: [], seen_at: null, heard: false, files: [] }); await open();
  t = await text();
  await page.locator(`${SEC} .pc-state .st-info`).click();
  ok(/Not linked/.test(t) && /Until the PC is linked it uses its own config\.yaml/.test(await text()), `${n}: an unlinked PC's ⓘ says what it uses until then`);
  ok(await page.getByRole('button', { name: 'Add a model' }).count() === 0, `${n}: nothing to add before linking`);
  await page.getByRole('button', { name: 'Set up the PC' }).click();
  await sheet.waitFor();
  // 11 Dec: no model is named before the PC has said what it has (it named the first of the list, the largest).
  ok(/Also download the model that fits this PC best/.test(await sheet.innerText()) && !/Model C|GB\)/.test(await sheet.innerText()) && await sheet.locator('#pc-also').isChecked(), `${n}: linking offers to download the model that fits the PC, and names none yet`);
  await sheet.getByRole('button', { name: 'Get setup command' }).click(); await page.waitForTimeout(400);
  ok(await page.locator('.ask-panel', { hasText: 'Get a new setup command?' }).count() === 0, `${n}: a first set-up asks nothing first`);
  ok((await asked()).some((x) => x[0] === 'link' && x[2] === true) && !(await asked()).some((x) => x[0] === 'download'), `${n}: Logos is told to fetch it once the PC has said what it has: no download is asked for now`);
  const line = await sheet.locator('.pc-line').inputValue();
  ok(/^& \(\[scriptblock\]::Create\(\(irm 'http:\/\/127\.0\.0\.1:\d+\/api\/v2\/model-pc\/setup\.ps1'\)\)\) -Url 'http:\/\/127\.0\.0\.1:\d+' -Token 'made-up-token-for-the-check'$/.test(line), `${n}: the line to paste sets the PC up and links it (${line.slice(0, 50)}…)`);
  ok(/Paste the command in PowerShell on the PC, run as administrator\./.test(await sheet.innerText()), `${n}: the sheet says to run PowerShell as administrator, in view`);
  await sheet.locator('.st-info').click();
  ok(/installs what runs the model/.test(await sheet.innerText()) && /right-click Start/.test(await sheet.innerText()), `${n}: the ⓘ says what the line does and how to open PowerShell as administrator`);
  ok(await sheet.getByRole('button', { name: 'Get setup command' }).count() === 0 && await sheet.getByRole('button', { name: 'Done' }).count() === 1
    && await sheet.getByRole('button', { name: 'Copy', exact: true }).isVisible(), `${n}: once made, the button is gone: Copy and Done instead`);
  ok(/not shown again/.test(await sheet.innerText()), `${n}: it says the command is shown once`);
  await sheet.screenshot({ path: `${OUT}/model-pc-link-${n}.png` });

  // Windows or Linux (11 Dec): the choice is there before the command is asked for, Windows first; with Linux the
  // line in view and its ⓘ are about a terminal, and the command made is the one for a terminal.
  ok(await sheet.locator('[data-choice="pc-os"]').isDisabled(), `${n}: once the command is made, the system it is for cannot be changed`);
  await sheet.getByRole('button', { name: 'Done' }).click(); await sheet.waitFor({ state: 'detached' });
  await reset({ linked: false, models: [], seen_at: null, heard: false, files: [] }); await open();
  await page.getByRole('button', { name: 'Set up the PC' }).click(); await sheet.waitFor();
  const system = sheet.locator('[data-choice="pc-os"]');
  const isSelect = await system.evaluate((e) => e.tagName === 'SELECT');
  ok((isSelect ? await system.inputValue() : await system.getAttribute('data-value')) === 'windows' && /System/.test(await sheet.locator('.pc-system').innerText()), `${n}: the sheet asks which system, Windows first`);
  if (isSelect) await system.selectOption('linux');
  else { await system.click(); await page.locator('.st-options label', { hasText: 'Linux' }).click(); await page.waitForTimeout(300); }
  t = await sheet.innerText();
  ok(/Paste the command in a terminal on that computer, as its usual user\./.test(t) && !/PowerShell|administrator/.test(t), `${n}: with Linux the line in view is about a terminal, not PowerShell`);
  await sheet.locator('.pc-keep .st-info').click();
  t = await sheet.innerText();
  ok(/Ubuntu, Debian, Fedora or Arch/.test(t) && /Not as root/.test(t) && /asks for the password once/.test(t) && !/right-click Start/.test(t), `${n}: its ⓘ says which systems, not as root, and when a password is asked`);
  ok(await sheet.locator('.st-more:not([hidden])').count() === 1, `${n}: one ⓘ text shows, the one for the system chosen`);
  await sheet.screenshot({ path: `${OUT}/model-pc-link-linux-choice-${n}.png` });
  await sheet.getByRole('button', { name: 'Get setup command' }).click(); await page.waitForTimeout(400);
  const linuxLine = await sheet.locator('.pc-line').inputValue();
  ok(/^curl -fsSL 'http:\/\/127\.0\.0\.1:\d+\/api\/v2\/model-pc\/linux-setup\.sh' \| bash -s -- --url 'http:\/\/127\.0\.0\.1:\d+' --token 'made-up-token-for-the-check'$/.test(linuxLine), `${n}: the Linux command fetches the Linux set-up and runs it in a terminal (${linuxLine.slice(0, 40)}…)`);
  ok((await asked()).some((x) => x[0] === 'link' && x[1] === 'linux'), `${n}: Logos was told the computer runs Linux`);
  ok(/terminal on the Linux computer/.test(await sheet.locator('.pc-line').getAttribute('aria-label')), `${n}: the command's box is named for a terminal`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll with the Linux command`);
  await sheet.screenshot({ path: `${OUT}/model-pc-link-linux-${n}.png` });
  await sheet.getByRole('button', { name: 'Done' }).click(); await sheet.waitFor({ state: 'detached' });
  // A newly linked PC (11 Dec): no model is offered until the PC has said what it has; then the one that fits it best,
  // with the page reading again by itself; a PC that does not say is offered the smallest, never the first of the list.
  {
    const first = page.locator(`${SEC} .pc-first`);
    await reset({ models: [], files: [], hardware: null, waited: 5 }); await open();
    ok(/^Waiting for the PC to say what it has…$/.test((await first.innerText()).trim()) && await first.getByRole('button').count() === 0 && !/No models here yet|Model [CSM]/.test(await text()),
      `${n}: a newly linked PC that has not said what it has: the card waits, and offers no model`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll while it waits`);
    await page.locator(SEC).screenshot({ path: `${OUT}/model-pc-first-waiting-${n}.png` });
    // The PC said what it has (a 16 GB card, 64 GB of memory): no reload. 11 Dec: a mixture of experts that runs with
    // its experts in memory is the best fit there, before the smaller model the card holds whole.
    await reset({ models: [], files: [] });
    ok(await page.waitForFunction((sel) => /Model C \(37\.0 GB\) fits this PC best\./.test((document.querySelector(sel) || {}).innerText || ''), `${SEC} .pc-first`, { timeout: 12000 }).then(() => true, () => false),
      `${n}: once the PC has said, the card offers the model that fits it best, by itself`);
    ok(await first.getByRole('button', { name: 'Download Model C' }).isVisible() && !/Model XL|Model M|Model S/.test(await first.innerText()), `${n}: with its Download, and not the one too large for it nor a smaller one`);
    await page.locator(SEC).screenshot({ path: `${OUT}/model-pc-first-offer-${n}.png` });
    await first.getByRole('button', { name: 'Download Model C' }).click(); await page.waitForTimeout(600);
    ok((await asked()).some((x) => x[0] === 'download' && x[1] === 'example/model-c') && /Model C/.test(await page.locator(`${SEC} .pc-downloads`).innerText()) && await first.count() === 0,
      `${n}: Download asks the PC for it, and the offer gives way to the download`);
    await reset({ models: [], files: [], hardware: null, waited: 200 }); await open();
    ok(/^The PC has not said what it has\. Model S \(5\.0 GB\) is the smallest\./.test((await first.innerText()).trim()) && await first.getByRole('button', { name: 'Download Model S' }).isVisible(),
      `${n}: a PC that does not say what it has is offered the smallest model, never the largest`);
    await page.locator(SEC).screenshot({ path: `${OUT}/model-pc-first-fallback-${n}.png` });
    await reset({ models: [], files: [], hardware: { gpus: [{ name: 'Example Graphics', memory: null }], memory: 64 * 2 ** 30 }, waited: 1 }); await open();
    ok(/The PC has not said what it has\. Model S/.test(await first.innerText()), `${n}: a card whose memory is not known: the smallest too, without the wait`);
    await reset({ models: [], files: [], hardware: { gpus: [], memory: 8 * 2 ** 30 }, waited: 1 }); await open();
    ok(/^No suggested model fits this PC\.$/.test((await first.innerText()).trim()) && await first.getByRole('button').count() === 0 && await page.getByRole('button', { name: 'Download a model' }).isVisible(),
      `${n}: a PC nothing suggested fits says so, with Download a model for the rest`);
  }
  // A Linux PC has no games folders: what it counts by itself is said to be started by Steam; setting it up again
  // starts from Linux.
  await reset({ os: 'linux' }); await open();
  t = (await page.locator(`${PAUSE}`).innerText()).replace(/\s+/g, ' ');
  ok(/ExampleShooter found by the PC, started by Steam · seen 2 min ago/.test(t) && /Pauses · Steam/.test(t) && !/games folder/.test(t), `${n}: on a Linux PC a game it found is one Steam started, not one in a games folder`);
  await page.getByRole('button', { name: 'Set up again' }).click(); await sheet.waitFor();
  ok(/terminal/.test(await sheet.locator('.pc-keep').innerText()), `${n}: setting a Linux PC up again starts from Linux`);
  await sheet.getByRole('button', { name: /Cancel|Done/ }).first().click(); await page.waitForTimeout(300);
  // 12 Dec (watcher 9): the switch for the notices the PC shows when the model stops for a game and comes back.
  await reset(); await open();
  const sw = page.locator(`${PAUSE} #pc-notice`);
  ok(await sw.count() === 1 && await sw.isChecked() && await page.locator(`${PAUSE} .pc-notice`).innerText().then((x) => /Notice on the PC/.test(x)), `${n}: the notice switch is in the Pause the model block, and on`);
  ok(await page.locator('.pc-notice-error').count() === 0, `${n}: no notice error line while the PC has none`);
  await page.locator(`${PAUSE} .pc-notice .switch`).click(); await page.waitForTimeout(400);
  ok(JSON.stringify((await asked()).at(-1)) === JSON.stringify(['notify', false]) && !(await page.locator(`${PAUSE} #pc-notice`).isChecked()), `${n}: turning it off is asked of Logos and the page redraws it off`);
  const box = await page.locator(`${PAUSE} .pc-notice`).boundingBox();
  ok(box && box.height >= 44, `${n}: the switch row is a full touch target (${box && Math.round(box.height)} px)`);
  await reset({ notice_error: 'notify-send is not installed' }); await open();
  ok(/The PC could not show its last notice: notify-send is not installed\./.test(await page.locator(`${PAUSE}`).innerText()), `${n}: a notice the PC could not show is said on the page`);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${n}: no sideways scroll with the notice row`);
  await page.locator(PAUSE).screenshot({ path: `${OUT}/model-pc-notice-${n}.png` });
  await reset();
  ok(!errs.length, `${n}: no page errors ${errs.join('; ')}`);
  await ctx.close();
}
await reset();
await browser.close();
