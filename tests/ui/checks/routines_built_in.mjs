// Routines › Ready-made (7 Dec, gateway/ui/built-in.js; Built in until then): what the agent does by itself and the
// household's own wordings of it, on the Routines page between "When you say" and "At a time"; the household's quick
// commands are rows of When you say. At a phone (390) and a desktop (1440): the section and its rows (where, examples,
// "N wordings"); the search finding a wording; a kind opened, a wording added with a blank chip (checked as it is
// typed), one that already means something refused, one removed; a quick command's row opening its own page, which
// goes back to Routines › When you say; Settings' row linking there (7 Dec: no Quick commands page any more); the old deep
// link to Built in. The server is serve.py's (the real gateway/understood.py checks, against its made-up house).
// Screenshots: $OUT/routines-built-in-*.png. Honours $PORT.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
import { until } from '../until.mjs';
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });

for (const phone of [true, false]) {
  const n = phone ? 'phone' : 'desktop', width = phone ? 390 : 1440;
  await fetch(`${BASE}/__understood`, { method: 'POST' });
  const page = await browser.newPage(phone ? { viewport: { width, height: 844 }, isMobile: true, hasTouch: true } : { viewport: { width, height: 900 } });
  const tap = (l) => (phone ? l.tap() : l.click());
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  const kind = (id) => page.locator(`.rc-card[data-key="built:${id}"]`);

  const showAll = async () => { for (let i = 0; i < 4 && await page.locator('.rc-showall').count(); i++) { await page.locator('.rc-showall').first().click(); await page.waitForTimeout(150); } };
  await page.goto(`${BASE}/#/agents?tab=ready-made`); await page.waitForSelector('.rc-built .rc-card', { timeout: 10000 }); await page.waitForTimeout(300);
  ok(await page.locator('.rc-say, .rc-time').count() === 0 && await page.locator('.rc-tab[data-tab=ready-made][aria-selected=true], .rc-tab[data-tab=ready-made].on, .rc-tab[data-tab=ready-made][aria-pressed=true]').count() === 1, `${n}: Ready-made is its own tab`);
  ok(await page.locator('.rc-built .rc-sub, .rc-built h3').count() === 0, `${n}: no sub-headings`);
  ok(await page.locator('.rc-built .rc-card.rc-bi').count() === 7 && await page.locator('.rc-built .rc-card').count() === 7, `${n}: a row for each kind, and only those`);
  const timers = kind('timers');
  ok(/Timers and alarms/.test(await timers.textContent()) && /Speaker and chat/.test(await timers.textContent())
    && /“set a timer for 10 minutes”/.test(await timers.textContent()), `${n}: a card says where and gives an example`);
  ok(/Speaker/.test(await kind('basics').textContent()) && /\b1 wording\b/.test(await kind('basics').textContent()),
    `${n}: the speaker's basics say Speaker, and how many wordings the household has`);
  ok(!/quick command/i.test(await page.locator('.rc-page').innerText()) && !/Built in/.test(await page.locator('.rc-page').innerText()), `${n}: no “quick command”, no “Built in” on the page`);
  await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-say .rc-quick', { timeout: 10000 }); await showAll(); await page.waitForTimeout(200);
  ok(await page.locator('.rc-say .rc-quick').count() >= 3 && await page.locator('.rc-say .rc-quick a.rc-open').count() >= 3,
    `${n}: the household's phrases are rows of When I say`);
  await page.goto(`${BASE}/#/agents?tab=ready-made`); await page.waitForSelector('.rc-built .rc-card'); await page.waitForTimeout(300);
  ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${n}: no sideways scroll`);
  await page.locator('.rc-group.rc-built').screenshot({ path: `${OUT}/routines-built-in-${n}.png` });

  // The search: a household wording finds its kind.
  await page.fill('.rc-search', 'hour'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-built .rc-card').count() === 1 && await kind('basics').count() === 1, `${n}: the search finds a wording (“what's the hour”)`);
  await page.fill('.rc-search', ''); await page.waitForTimeout(300);
  await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-say .rc-quick'); await page.fill('.rc-search', 'movie time'); await page.waitForTimeout(300);
  ok(await page.locator('.rc-say .rc-quick').count() === 1, `${n}: a household phrase is found by any of its phrases`);
  await page.fill('.rc-search', ''); await page.waitForTimeout(300);
  await page.goto(`${BASE}/#/agents?tab=ready-made`); await page.waitForSelector('.rc-built .rc-card'); await page.waitForTimeout(300);

  // A kind opened: examples, the sentences, the household's wordings, Add a way to say it.
  await tap(timers.locator('.rc-open')); await page.waitForSelector('.bi-sheet', { timeout: 5000 });
  ok(await page.locator('.bi-examples li').count() === 3 && await page.locator('.bi-sentences li').count() >= 8, `${n}: the sheet has the examples and the sentences`);
  ok(/None yet/.test(await page.locator('.bi-sheet').textContent()), `${n}: no wordings of it yet`);
  ok(await page.locator('.bi-sentences .bi-blank', { hasText: '{time}' }).count() >= 1, `${n}: a sentence's blanks are marked`);
  await tap(page.locator('.bi-add')); await page.waitForSelector('#bi-say', { timeout: 5000 });
  ok(await page.locator('.bi-chip').count() === 1 && await page.locator('.bi-chip').textContent() === '{time}', `${n}: the blank it needs is a chip`);
  ok(await page.locator('.bi-add-sheet .fs-save').isDisabled(), `${n}: Save waits for words`);
  await page.locator('#bi-say').fill('countdown');
  await tap(page.locator('.bi-chip[data-blank="time"]'));
  ok(await page.locator('#bi-say').inputValue() === 'countdown {time}', `${n}: the chip puts the blank in (${await page.locator('#bi-say').inputValue()})`);
  ok(await until(async () => /will mean “set a timer for 10 minutes”/.test(await page.locator('.bi-check').textContent())), `${n}: checked as it is typed`);
  await page.screenshot({ path: `${OUT}/routines-built-in-add-${n}.png` });
  await tap(page.locator('.bi-add-sheet .fs-save'));
  ok(await until(async () => await page.locator('.bi-add-sheet').count() === 0 && await page.locator('.bi-wording', { hasText: 'countdown' }).count() === 1),
    `${n}: saved, it is one of the wordings of Timers`);
  ok(/means set a timer for \{time\}/.test(await page.locator('.bi-wording', { hasText: 'countdown' }).textContent()), `${n}: with what it means`);

  // One that already means something is refused, and Save stays off.
  await tap(page.locator('.bi-add')); await page.waitForSelector('#bi-say', { timeout: 5000 });
  await page.locator('#bi-say').fill('set a timer for {time}');
  ok(await until(async () => /already a timer command/.test(await page.locator('.bi-check').textContent())), `${n}: a wording that is already a timer command is refused`);
  ok(await page.locator('.bi-add-sheet .fs-save').isDisabled(), `${n}: and cannot be saved`);
  await page.locator('#bi-say').fill('countdown {time} please');
  ok(await until(async () => /already one of your wordings/.test(await page.locator('.bi-check').textContent())), `${n}: nor one that another wording takes`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  if (await page.locator('.fs-discard').count()) { await tap(page.locator('.fs-discard button', { hasText: 'Discard' })); await page.waitForTimeout(300); }
  ok(await page.locator('.bi-add-sheet').count() === 0 && await page.locator('.bi-sheet').count() === 1, `${n}: closing it leaves the kind open`);

  // Removed.
  await tap(page.locator('.bi-wording', { hasText: 'countdown' }).locator('.bi-remove'));
  ok(await until(async () => await page.locator('.bi-wording').count() === 0 && /Removed/.test(await page.locator('.bi-status').textContent())),
    `${n}: Remove takes it away`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok(!/wording/.test(await timers.textContent()), `${n}: and the row no longer counts it`);

  // A quick command's row opens its own page, which goes back to Routines › When you say.
  await page.goto(`${BASE}/#/agents`); await page.waitForSelector('.rc-say .rc-quick', { timeout: 10000 }); await showAll();
  const quick = page.locator('.rc-say .rc-quick').first();
  const href = await quick.locator('a.rc-open').getAttribute('href');
  ok(/^#\/settings\/quick\/c[0-9a-f]+$/.test(href || ''), `${n}: a quick command opens its own page (${href})`);
  await tap(quick.locator('a.rc-open')); await page.waitForSelector('.qc-phrases', { timeout: 8000 });
  const back = phone ? page.locator('.topbar .topbar-back') : page.locator('.qc-back');
  ok(await back.getAttribute('href') === '#/agents?section=said', `${n}: its page goes back to Routines › When you say`);
  await tap(back); await page.waitForSelector('.rc-say .rc-quick', { timeout: 8000 }); await page.waitForTimeout(400); await showAll();
  ok(await page.locator('.rc-say .rc-fold').getAttribute('aria-expanded') === 'true', `${n}: and lands on When I say, open`);

  // 13 Dec (density): a quick command's row is its name and one sentence; how often it was used is not on the row.
  const diskRow = await page.locator('.rc-say .rc-quick', { hasText: 'The disk lights on' }).textContent();
  ok(!/Used 4×/.test(diskRow) && /“the disk lights on” \(\+4 more\): Office lights on/.test(diskRow), `${n}: a quick command is its name and one sentence, no use count`);
  // The old deep link to Built in lands on Ready-made, open, even when it was folded.
  await page.evaluate(() => localStorage.setItem('logos.routines.folded', JSON.stringify(['rc-built'])));
  await page.goto('about:blank'); await page.goto(`${BASE}/#/agents?section=built-in`); await page.waitForSelector('.rc-built .rc-card', { timeout: 8000 }); await page.waitForTimeout(400);
  const top = await page.locator('.rc-group.rc-built').evaluate((e) => e.getBoundingClientRect().top);
  ok(top >= 0 && top < 400, `${n}: #/agents?section=built-in lands on Ready-made (${Math.round(top)})`);
  ok(await page.locator('.rc-tab[data-tab=ready-made]').count() === 1 && await page.locator('.rc-say').count() === 0, `${n}: and on its tab`);
  await page.evaluate(() => localStorage.removeItem('logos.routines.folded'));
  ok(await page.locator('.rc-household-pick').count() === 0, `${n}: one household: no household picker`);

  // Someone who manages two households picks whose; every call names it, and the choice is kept (7 Dec).
  await fetch(`${BASE}/__understood/many`, { method: 'POST' });
  await page.reload(); await page.waitForSelector('.rc-household-pick', { timeout: 8000 });
  ok(await page.inputValue('.rc-household-pick') === 'household' && /\b1 wording\b/.test(await page.locator('.rc-built .rc-card', { hasText: 'Time, date and volume' }).textContent())
    && await page.locator('.rc-built .rc-group-body > .rc-household').count() === 1 && await page.locator('.rc-built .rc-household + .rc-cards').count() === 1,
    `${n}: two households: a picker at the top of Ready-made, on their own, with its wordings`);
  await page.selectOption('.rc-household-pick', 'rivers'); await page.waitForTimeout(600);
  ok(await page.inputValue('.rc-household-pick') === 'rivers' && !/wording/.test(await page.locator('.rc-built .rc-card', { hasText: 'Time, date and volume' }).textContent())
    , `${n}: the other household: its own wordings (none)`);
  await tap(page.locator('.rc-built .rc-card', { hasText: 'Timers and alarms' }).locator('.rc-open')); await page.waitForSelector('.bi-sheet');
  await tap(page.locator('.bi-add')); await page.waitForSelector('#bi-say', { timeout: 5000 });
  await page.fill('#bi-say', 'brew clock {time}'); await page.waitForTimeout(700);
  await tap(page.locator('.bi-add-sheet .fs-save')); await page.waitForTimeout(600);
  const asked = await (await fetch(`${BASE}/__understood/asked`)).json();
  ok(asked.length && asked.slice(-2).every((x) => x === 'rivers'), `${n}: the check and the save name that household (${JSON.stringify(asked.slice(-2))})`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  await page.reload(); await page.waitForSelector('.rc-household-pick', { timeout: 8000 });
  ok(await page.inputValue('.rc-household-pick') === 'rivers', `${n}: the choice is kept on this device`);
  await page.evaluate(() => localStorage.removeItem('logos.routines.household'));
  await fetch(`${BASE}/__understood`, { method: 'POST' });

  // Settings: Quick commands is no longer a page (7 Dec); one row, "Commands and wordings · In Routines", comes here.
  await page.goto(`${BASE}/#/settings`); await page.waitForSelector('.set-index', { timeout: 8000 }); await page.waitForTimeout(800);
  const to = page.locator('a.set-row[href="#/agents?section=said"]');
  ok(await to.count() === 0, `${n}: Settings has no row that only leads to Routines (11 Dec)`);
  await page.goto(`${BASE}/#/settings/quick`); await page.waitForTimeout(1200);
  ok(page.url().endsWith('#/agents?section=said') && await page.locator('#qc-on, .qc-command').count() === 0, `${n}: #/settings/quick lands in Routines, with no switch`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await page.close();
}
await browser.close();
