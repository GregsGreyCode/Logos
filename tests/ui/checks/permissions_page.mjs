// Settings › Permissions: what each agent may read and do. One table is the whole page (serve.py draws it with the real
// derivation, gateway/permissions.py). The overview: a row for each area, a column for each agent, one level chip in each
// cell; an area's name opens its own page (#/settings/permissions/<area>) with a row for each rule and a button in each
// cell; a cell opens a dialog (a sheet on a phone) with the technical details behind a closed fold. No side panel, no
// filter; a rule that is only told to the AI carries a mark, with one line under the table; Recent changes is one row.
// Phone (412): the same table, its first column staying put and the agents scrolling sideways if they do not fit.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const LEVELS = ['No access', 'Read', 'Suggest', 'Act and tell', 'Act'];
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const sideways = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const wait = async (page, sel) => { await page.waitForSelector(sel, { timeout: 10000 }).catch(() => {}); await page.waitForTimeout(400); };
// The page as tall as its content, for a full-page capture (a full-page capture draws the fixed layout wrongly).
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

  // ── the overview: one table ──
  if (phone) {
    // Whoever manages Logos opens it from the household's own rows (Household page), not from Settings.
    await page.goto(`${BASE}/#/settings`);
    await page.waitForSelector('.set-index a.set-skills', { timeout: 10000 }).catch(() => {});
    ok(await page.locator('.set-index .set-permissions').count() === 0 && await page.locator('.set-index .set-sites').count() === 0, 'phone: no Permissions or Sites row in Settings for someone who has them on the Household page');
    await page.goto(`${BASE}/#/people`);
    await page.waitForSelector('.hh-agents .hh-permissions', { timeout: 10000 }).catch(() => {});
    await page.waitForFunction(() => /agents/.test((document.querySelector('.hh-agents .hh-permissions .st-value') || {}).textContent || ''), null, { timeout: 5000 }).catch(() => {});
    ok(/3 agents/.test(await page.locator('.hh-agents .hh-permissions .st-value').innerText().catch(() => '')), 'phone: the household\'s Permissions row says how many agents');
    ok(/13 allowed, 1 denied|14 allowed, 1 denied/.test(await page.locator('.hh-agents .hh-sites .st-value').innerText().catch(() => '')), 'phone: and its Sites row sums the sites up');
    await page.locator('.hh-agents .hh-permissions a').tap();
  } else {
    await page.goto(`${BASE}/#/settings/permissions`);
  }
  await wait(page, '.perm-overview');
  ok(await page.locator('table.perm-overview').count() === 1 && await page.locator('.perm-table').count() === 1, `${n}: one table is the whole page`);
  const cols = await page.$$eval('.perm-overview thead th[scope="col"].perm-agent', (els) => els.map((e) => e.textContent.trim()));
  ok(cols.join('|') === "Gary's agent|Household agent|Béla's agent", `${n}: a column for each agent, yours first (${cols.join(', ')})`);
  ok(await page.locator('.perm-overview tbody th[scope="row"]').count() >= 12 && await page.locator('.perm-overview thead .perm-agent .dot').count() === 3, `${n}: a row header for each area, each agent with its colour dot`);
  const heads = await page.$$eval('.perm-overview tbody th[scope="row"] .perm-area-name', (els) => els.map((e) => e.textContent));
  ok(['Email', 'Calendar', 'Lights & scenes', 'Lists', 'Brain', 'Timers', 'Speaker', 'Websites', 'Skills', 'Agent-to-agent', 'Home network', 'Model & compute'].every((a) => heads.includes(a)), `${n}: the areas (${heads.join(', ')})`);
  const rows = await page.locator('.perm-overview tbody tr').count();
  const chips = await page.locator('.perm-overview tbody td .perm-chip').count();
  ok(rows >= 12 && chips === rows * 3 && await page.locator('.perm-overview tbody td').count() === chips, `${n}: one chip in each cell (${chips} for ${rows} areas x 3)`);
  const names = await page.$$eval('.perm-overview .perm-chip .perm-level-name', (els) => [...new Set(els.map((e) => e.textContent))]);
  ok(names.length >= 4 && names.every((x) => LEVELS.includes(x)), `${n}: each chip names a level of the scale (${names.join(', ')})`);
  ok(await page.locator('.perm-overview .perm-chip').evaluateAll((els) => new Set(els.map((e) => e.className.split(' ').find((c) => /^perm-(none|read|suggest|tell|act)$/.test(c)))).size >= 4), `${n}: colour-coded by level`);
  const cal = (agent) => page.locator(`tr[data-area="calendar"] .perm-chip[data-agent="${agent}"]`);
  ok((await cal('gary').innerText()).startsWith('Act and tell') && await cal('gary').getAttribute('data-low') === 'none' && await cal('gary').locator('.perm-mixed-mark').count() === 1 && /some rules lower, down to No access/.test(await cal('gary').getAttribute('title')) && /some rules lower, down to No access/.test(await cal('gary').textContent()) && (await cal('gary').locator('.perm-chip-top').innerText()).replace(/…/, '').trim() === 'Act and tell' && await cal('gary').locator('.perm-from').count() === 0, `${n}: an area whose rules differ shows its highest level and how low it goes`);
  ok(await page.locator('tr[data-area="lights"] .perm-chip[data-agent="gary"]').getAttribute('data-low') === 'tell' && await page.locator('tr[data-area="lights"] .perm-chip[data-agent="gary"] .perm-mixed-mark').count() === 0, `${n}: one level throughout shows no range`);
  ok(await page.locator('.perm-overview .perm-str, .perm-overview [data-told]').count() === 0 && !/told to the AI/.test(await cal('gary').getAttribute('title')), `${n}: the overview carries no told mark`);
  // no filter, no side panel, no per-area fold, no recent-changes list floating mid-page
  ok(await page.locator('.perm-filters, [data-filter], .perm-fold, .perm-seg, .perm-key').count() === 0, `${n}: no filter, no area folds, no agent switch`);
  ok(await page.locator('.st-panel').count() === 0 && await page.locator('.st-panel-on').count() === 0, `${n}: no side panel`);
  ok(await page.locator('.perm-legend').count() === 1 && /Some rules in the area are lower/.test(await page.locator('.perm-legend').innerText()) && !/instruction to the AI/.test(await page.locator('.perm-legend').innerText()), `${n}: one legend line under the overview, for the mixed mark only`);
  const rowsH = await page.$$eval('.perm-overview tbody tr', (els) => els.map((e) => Math.round(e.getBoundingClientRect().height)));
  ok(phone || Math.max(...rowsH) - Math.min(...rowsH) <= 2, `${n}: the overview rows are one line high and even (${[...new Set(rowsH)]})`);
  const pad = await page.evaluate(() => { const th = document.querySelector('.perm-overview tbody th'); const tr = th.parentElement; const last = tr.lastElementChild; return [parseFloat(getComputedStyle(th).paddingLeft), parseFloat(getComputedStyle(last).paddingRight)]; });
  ok(pad[0] >= 12 && pad[1] >= 12, `${n}: the table edge has room on the left and right (${pad})`);
  ok(await page.locator('.perm-changes-row').count() === 0, `${n}: no Recent changes row while there is nothing to show`);
  // the page's own scroll: no sideways
  const side = await sideways(page);
  ok(side <= 0, `${n}: the page itself does not scroll sideways (${side})`);
  if (phone) {
    const sc = await page.locator('.perm-scroll').evaluate((e) => ({ sc: e.scrollWidth, cl: e.clientWidth, ov: getComputedStyle(e).overflowX }));
    ok(sc.ov === 'auto' || sc.ov === 'scroll', `phone: the table scrolls inside its own box (${sc.sc} in ${sc.cl})`);
    ok(sc.sc <= sc.cl + 2, `phone: three agents fit without scrolling (${sc.sc} in ${sc.cl})`);
    ok(await page.locator('.perm-overview tbody th.perm-rule').first().evaluate((e) => getComputedStyle(e).position) === 'sticky', 'phone: the area column is sticky');
    ok((await page.locator('#screen-name').textContent()) === 'Permissions', 'phone: the top bar names the page');
    ok(await page.locator('.perm-overview').evaluate((t) => getComputedStyle(t).display) === 'table', 'phone: still a table, not a stack of cards');
  }
  // Wider than the page: the table has the width, the areas are not columns of their own.
  if (w === 1920) ok(await page.locator('.perm-overview').evaluate((t) => t.getBoundingClientRect().width) > 700, `${n}: the table uses the width of the page`);
  // the scale and the marks, behind the intro's ⓘ
  await page.locator('.st-intro .st-info').first().click();
  const levelsText = await page.locator('.st-intro > .st-more').textContent();
  ok(/No access: /.test(levelsText) && /Act and tell: /.test(levelsText) && /\bAct: /.test(levelsText), `${n}: the ⓘ has what each level means`);
  await page.locator('.st-intro .st-info').first().click();
  await full(page, `${OUT}/permissions-${n}.png`);

  // ── an area's own page ──
  await tap(page.locator('tr[data-area="email"] .perm-area-link'));
  await wait(page, '.perm-area-table');
  ok(/#\/settings\/permissions\/email/.test(await page.evaluate(() => location.hash)) && await page.locator('.perm-area-table[data-area="email"]').count() === 1, `${n}: an area's name opens its own page`);
  const at = await page.$$eval('.perm-area-table thead th[scope="col"].perm-agent', (els) => els.map((e) => e.textContent.trim()));
  ok(at.join('|') === cols.join('|'), `${n}: the same columns`);
  const ab = await page.$$eval('.perm-area-table tbody th[scope="row"]', (els) => els.map((e) => e.textContent.trim()));
  ok(ab.length >= 3 && ab.includes('Read') && ab.includes('Send'), `${n}: a row for each rule of the area (${ab.join(', ')})`);
  const cellN = await page.locator('.perm-area-table .perm-cell').count();
  ok(cellN === ab.length * 3 && await page.locator('.perm-area-table td button.perm-cell').count() === cellN, `${n}: each cell is one button (${cellN})`);
  ok(/Email/.test(await page.locator(phone ? '#screen-name' : '.set-crumb-page').innerText()), `${n}: it names the area (${await page.locator(phone ? '#screen-name' : '.set-crumb-page').innerText()})`);
  const cell = (agent, ability) => page.locator(`.perm-cell[data-agent="${agent}"][data-ability="${ability}"]`);
  ok((await cell('gary', 'email.read').innerText()).startsWith('Read') && (await cell('household', 'email.read').innerText()).startsWith('No access'), `${n}: mail read by the person's own agent, not by the household's`);
  const draft = cell('gary', 'email.draft');
  ok(await draft.evaluate((e) => !/in chat only/.test(e.textContent)) && /in chat only/.test(await draft.getAttribute('aria-label')), `${n}: a chip is the level and nothing else; the note is in its label ("in chat only")`);
  const note = draft.locator('xpath=ancestor::td').locator('.perm-note');
  if (phone) {
    ok(!(await note.isVisible()) && await draft.locator('.perm-more').isVisible(), `${n}: on a phone the note is not in the table; the chip has a quiet marker`);
  } else {
    const bb = await draft.boundingBox(), nb = await note.boundingBox();
    ok(await note.isVisible() && /in chat only/.test(await note.innerText()) && nb.y >= bb.y + bb.height - 1 && Math.abs(nb.x - bb.x) <= 2, `${n}: on a desktop the note is small text under the chip`);
  }
  await tap(draft); await page.waitForTimeout(400);
  ok(/in chat only/.test(await page.locator('.pick-panel .perm-dlg-note').innerText()), `${n}: the dialog shows the note under the agent line`);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  ok((await cell('gary', 'email.send').innerText()).startsWith('Suggest'), `${n}: Send is Suggest (the agent prepares, its person presses Send)`);
  ok(await cell('gary', 'email.delete').locator('.perm-lock').count() === 1, `${n}: a fixed rule shows a lock`);
  const label = await cell('gary', 'email.draft').getAttribute('aria-label');
  ok(/Gary's agent/.test(label) && /Save drafts in the mailbox/.test(label) && /Suggest/.test(label), `${n}: every cell's label names agent, rule and level (${label})`);
  ok(await page.locator('.perm-legend').count() === 1 && /instruction to the AI/.test(await page.locator('.perm-legend').innerText()), `${n}: the told legend is under this table`);
  ok((await sideways(page)) <= 0, `${n}: the page itself does not scroll sideways`);
  if (!phone && w === 1440) {
    // the table and the intro are not squeezed into a column
    ok(await page.locator('.perm-area-table').evaluate((t) => t.getBoundingClientRect().width) > 600, `${n}: the table is not split into columns`);
  }
  await full(page, `${OUT}/permissions-area-${n}.png`);
  // back: the breadcrumb's link on a desktop, the back arrow on a phone
  if (phone) {
    ok((await page.locator('.topbar-back').getAttribute('href')) === '#/settings/permissions', 'phone: the back arrow goes to Permissions');
    await page.locator('.topbar-back').tap();
  } else {
    ok(await page.locator('.set-crumb-page a.perm-crumb-back').innerText() === 'Permissions' && (await page.locator('.set-crumb-root').innerText()) === 'Settings', `${n}: Settings › Permissions › Email, Permissions a link`);
    await page.locator('.set-crumb-page a.perm-crumb-back').click();
  }
  await wait(page, '.perm-overview');
  ok(await page.locator('.perm-overview').count() === 1 && /#\/settings\/permissions$/.test(await page.evaluate(() => location.hash)), `${n}: back to the overview`);

  // ── the dialog ──
  await page.goto(`${BASE}/#/settings/permissions/web`);
  await wait(page, '.perm-area-table');
  await tap(cell('household', 'web.search'));
  await page.waitForTimeout(400);
  const dlg = page.locator('.pick-panel');
  ok(await dlg.count() === 1 && await page.locator('.st-panel').count() === 0, `${n}: a cell opens a dialog (a sheet on a phone), no side panel`);
  ok((await dlg.locator('h2').innerText()).trim() === 'Search and read the web' && /Household agent/.test(await dlg.locator('.perm-dlg-agent').innerText()) && await dlg.locator('.perm-dlg-agent .perm-dot, .perm-dlg-agent > span').count() >= 1, `${n}: the title is the rule; the agent is a small line under it`);
  const open1 = (await dlg.innerText()).replace(/\s+/g, ' ');
  ok(/Fixed rule/.test(open1) && /household agent never/i.test(open1) && /Not changeable here/.test(open1), `${n}: a fixed cell shows a lock and the reason`);
  ok(await dlg.locator('.perm-d-locked .icon').count() === 1, `${n}: with the lock itself`);
  ok(!/Enforced by|Set by|Holds as|Checked|\.py|\.yaml|`/.test(open1), `${n}: nothing technical is visible until the fold is opened`);
  const fold = dlg.locator('.perm-tech-btn');
  ok(await fold.getAttribute('aria-expanded') === 'false' && /Technical details/.test(await fold.innerText()) && await dlg.locator('.perm-tech > .st-fold-body').isHidden(), `${n}: Technical details is a closed fold`);
  await tap(fold);
  const tech = (await dlg.innerText()).replace(/\s+/g, ' ');
  ok(await fold.getAttribute('aria-expanded') === 'true' && /Holds as Locked/.test(tech) && /Locked/.test(tech) && !/Enforced by|Set by|\.py|\.yaml/.test(tech), `${n}: opened: how strongly it holds, one line a part, no files or services yet`);
  const where = dlg.locator('.perm-where-btn');
  ok(await where.getAttribute('aria-expanded') === 'false', `${n}: Where it is enforced is a second closed fold`);
  await tap(where);
  const tech2 = (await dlg.innerText()).replace(/\s+/g, ' ');
  ok(/Enforced by .*web reader/.test(tech2) && /Set by/.test(tech2), `${n}: opened: what enforces it and where it is set`);
  await full(page, `${OUT}/permissions-dialog-tech-${n}.png`);
  await page.keyboard.press('Escape');
  await page.waitForTimeout(300);
  ok(await page.locator('.pick-panel').count() === 0 && await page.evaluate(() => document.activeElement && document.activeElement.dataset.ability) === 'web.search', `${n}: Escape closes it and the cell keeps the focus`);
  // an editable cell: levels first, the fold closed under them
  await page.goto(`${BASE}/#/settings/permissions/calendar`);
  await wait(page, '.perm-area-table');
  await tap(cell('gary', 'calendar.household_write'));
  await page.waitForTimeout(400);
  ok(await page.locator('.perm-edit-sheet .st-option').count() >= 2 && await page.locator('.perm-edit-sheet .perm-tech-btn').getAttribute('aria-expanded') === 'false', `${n}: a changeable cell opens its levels, the fold closed`);
  await page.screenshot({ path: `${OUT}/permissions-dialog-${n}.png` });
  await tap(page.locator('.perm-edit-sheet .perm-tech-btn'));
  const parts = await page.$$eval('.perm-edit-sheet .perm-part', (els) => els.map((e) => e.querySelector('.perm-str').dataset.strength));
  ok(parts.includes('checked') && parts.includes('told'), `${n}: each part with its own strength behind the fold (${parts})`);
  ok(/their OK/.test(await page.locator('.perm-edit-sheet').innerText()), `${n}: another person's event needs their OK`);
  await page.screenshot({ path: `${OUT}/permissions-dialog-open-${n}.png` });
  await page.keyboard.press('Escape');
  await page.waitForTimeout(300);
  // the told mark on a rule, in the cell's words too
  const lbl = await cell('gary', 'calendar.own_write').getAttribute('aria-label');
  ok(/only told to the AI/.test(lbl) && await cell('gary', 'calendar.own_write').locator('.perm-str-told').count() === 1, `${n}: a rule only told to the AI carries the mark, in its label too (${lbl})`);
  ok(/Told: Only an instruction/.test(await cell('gary', 'calendar.own_write').locator('.perm-str').getAttribute('title')), `${n}: with a tooltip`);
  ok(await page.locator('.perm-area-table .perm-cell .perm-str-checked, .perm-area-table .perm-cell .perm-str-setting').count() === 0, `${n}: only Told is marked on the table, not Checked or Setting`);

  // ── the keyboard ──
  await page.goto(`${BASE}/#/settings/permissions/lights`);
  await wait(page, '.perm-area-table');
  const first = cell('gary', 'lights.lights');
  await first.focus();
  ok(await page.evaluate(() => document.activeElement.matches('button.perm-cell')), `${n}: a cell takes the focus`);
  const ring = await first.evaluate((e) => { e.focus(); const s = getComputedStyle(e); return s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0; });
  ok(ring || phone, `${n}: and shows it`);
  await page.keyboard.press('Tab');
  ok(await page.evaluate(() => document.activeElement.matches('button.perm-cell')) && await page.evaluate(() => document.activeElement.dataset.agent) === 'household', `${n}: Tab moves to the next cell`);
  await page.keyboard.press('Shift+Tab');
  await page.keyboard.press('Enter');
  await page.waitForTimeout(400);
  ok(await page.locator('.perm-edit-sheet').isVisible(), `${n}: Enter on a cell opens its dialog`);
  await page.keyboard.press('Escape');
  await page.waitForTimeout(300);
  ok(await page.evaluate(() => document.activeElement.dataset.ability) === 'lights.lights', `${n}: and closing it returns to the cell`);
  ok(errs.length === 0, `${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}

// Light and dark: the overview in both themes, the chips' words readable against their colour (contrast of at least 4.5).
for (const theme of ['dark', 'light']) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: theme });
  await ctx.addInitScript((t) => { try { localStorage.setItem('logos-mode', t); } catch (e) { /* none */ } }, theme);
  const page = await ctx.newPage();
  await page.goto(`${BASE}/#/settings/permissions`);
  await wait(page, '.perm-overview');
  ok(await page.evaluate(() => document.documentElement.dataset.theme) === theme, `${theme}: the theme is on`);
  const worst = await page.evaluate(() => {
    const lum = (c) => { const [r, g, b] = c.map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
    const rgba = (s) => { const m = s.match(/rgba?\(([^)]+)\)/); if (m) { const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number); return { c: p.slice(0, 3), a: p.length > 3 ? p[3] : 1 }; } return null; };
    const under = (e) => { let bg = [0, 0, 0], layers = []; for (let n = e; n; n = n.parentElement) { const c = rgba(getComputedStyle(n).backgroundColor); if (c && c.a > 0) { layers.push(c); if (c.a >= 1) break; } } layers.reverse(); let cur = null; for (const l of layers) cur = cur ? cur.map((v, i) => Math.round(v * (1 - l.a) + l.c[i] * l.a)) : l.c; return cur || bg; };
    let min = 99, who = '';
    for (const e of document.querySelectorAll('.perm-overview .perm-level-name, .perm-overview .perm-from, .perm-overview th')) {
      const fg = rgba(getComputedStyle(e).color).c, bg = under(e), a = lum(fg), b = lum(bg);
      const r = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      if (r < min) { min = r; who = e.textContent.trim().slice(0, 20); }
    }
    return { min: Math.round(min * 100) / 100, who };
  });
  ok(worst.min >= 4.5, `${theme}: the words on the table keep their contrast (lowest ${worst.min}: ${worst.who})`);
  await full(page, `${OUT}/permissions-overview-${theme}.png`);
  await ctx.close();
}
await browser.close();
