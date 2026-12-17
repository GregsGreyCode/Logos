// Settings › Permissions, stage 2 (4 Dec): whoever manages Logos lowers a calendar cell. An editable cell is marked
// ("can change", a pencil); it opens a form sheet (util.js formSheet) with the levels it may take, none above its
// definition's, Save in view (on a phone across the top of the sheet), "Discard changes?" when closed unsaved; saved, a
// toast with Undo, and Undo puts it back. Lowering a calendar's read lowers its change too (one Undo for both). Anyone
// else sees it read only. A link to a cell opens its area. With more than one household, a picker shows each one's
// agents (serve.py answers ?household=rivers; the list of households is given a second one here); with one, no picker.
import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const OUT = process.argv[2] || 'out';
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const reset = () => fetch(`${BASE}/api/v2/permissions`, { method: 'PUT', body: JSON.stringify({ reset: true }) });

async function open(phone, { route = null } = {}) {
  const ctx = await browser.newContext(phone ? { viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true } : { viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  if (route) {
    await page.route('**/api/v2/permissions*', async (r) => {
      if (r.request().method() !== 'GET') return r.continue();
      const res = await r.fetch();
      r.fulfill({ response: res, json: route(await res.json()) });
    });
  }
  return { ctx, page, errs };
}
const tap = (page, loc) => loc.click();
// A level in force in another area than the one on screen: asked of the server.
const NAMES = { none: 'No access', read: 'Read', suggest: 'Suggest', tell: 'Act and tell', act: 'Act' };
const lv = async (page, agent, ability) => NAMES[await page.evaluate(async ([a, b]) => {
  const d = await (await fetch('/api/v2/permissions')).json();
  return d.areas.flatMap((x) => x.abilities).find((x) => x.id === b).cells[a].level;
}, [agent, ability])];
async function goto(page, hash = '#/settings/permissions') {
  await page.goto(`${BASE}/${hash}`);
  await page.waitForSelector('.perm-table', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(400);
}
// An area is its own page (#/settings/permissions/<area>): go there, if not there already.
async function openArea(page, id) {
  if (await page.locator(`.perm-area-table[data-area="${id}"]`).count()) return;
  await page.evaluate((a) => { location.hash = `#/settings/permissions/${a}`; }, id);
  await page.waitForSelector(`.perm-area-table[data-area="${id}"]`, { timeout: 10000 });
  await page.waitForTimeout(300);
}

// ── desktop ─────────────────────────────────────────────────────────────────────────────────────────────────────────
await reset();
{
  const { ctx, page, errs } = await open(false);
  await goto(page);
  ok(/You can lower some cells; a lock marks the fixed ones/.test(await page.locator('.st-intro').innerText()), 'desktop: the top note says what can be changed');
  // The overview: no lock on an area that can change (Calendar, Switches & devices); a lock on the fixed ones (13 Dec).
  ok(await page.locator('tr[data-area="calendar"] .perm-lock').count() === 0 && await page.locator('tr[data-area="devices"] .perm-lock').count() === 0
    && ['lights', 'lists', 'speaker'].every((a) => true) && await page.locator('tr[data-area="lights"] .perm-lock, tr[data-area="lists"] .perm-lock, tr[data-area="speaker"] .perm-lock').count() === 0 && await page.locator('tr[data-area] .perm-lock').count() >= 1, 'desktop: no lock on an area that can change (Calendar, Switches & devices); a lock on the fixed ones');
  await openArea(page, 'calendar');
  const cell = (a, ab) => page.locator(`.perm-cell[data-agent="${a}"][data-ability="${ab}"]`);
  ok(await cell('gary', 'calendar.own_write').evaluate((e) => e.classList.contains('perm-can')) && await cell('gary', 'calendar.own_write').locator('.perm-can-mark').count() === 0,
    'desktop: an editable cell is marked by its dashed edge, no pencil');
  ok(/can be changed/.test(await cell('gary', 'calendar.own_write').getAttribute('aria-label')), 'desktop: and says so to a screen reader');
  ok(!(await cell('gary', 'calendar.people_write').evaluate((e) => e.classList.contains('perm-can'))), 'desktop: the fixed ones are not');
  await cell('gary', 'calendar.people_write').click();
  await page.waitForTimeout(250);
  ok(/Not changeable here: .*noticeboard/s.test(await page.locator('.pick-panel .perm-details').innerText()), 'desktop: a calendar cell not editable here says why');
  ok(await page.locator('.pick-panel .perm-tech-btn').getAttribute('aria-expanded') === 'false', 'desktop: with its technical details closed');
  await page.keyboard.press('Escape');
  await page.waitForTimeout(250);
  await cell('gary', 'calendar.own_write').click();
  await page.waitForTimeout(300);
  ok(await page.locator('.pick-panel .perm-change, .st-panel').count() === 0, 'desktop: a cell that can change opens the levels at once, no Change… step and no side panel');
  const sheet = page.locator('.perm-edit-sheet');
  const save = sheet.locator('.fs-save');
  ok(await sheet.isVisible() && await save.isVisible() && await save.isDisabled(), 'desktop: a form sheet, Save in view and greyed');
  const levels = await sheet.locator('.st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  ok(levels.join() === 'none,suggest,tell', `desktop: only the levels it may take, none above the default (${levels})`);
  await sheet.locator('.st-option[data-level="suggest"]').click();
  await page.waitForTimeout(100);
  ok(!(await save.isDisabled()), 'desktop: Save comes on once a level is picked');
  await page.screenshot({ path: `${OUT}/permissions-edit-desktop.png` });
  await sheet.locator('.fs-cancel').click();
  await page.waitForTimeout(300);
  const discard = page.locator('.fs-discard');
  ok(await discard.isVisible(), 'desktop: Cancel with a change asks "Discard changes?"');
  await discard.locator('.ask-no').click();
  await page.waitForTimeout(250);
  ok(await sheet.isVisible() && await sheet.locator('input[value="suggest"]').isChecked(), 'desktop: Keep editing keeps the choice');
  await save.click();
  await page.waitForTimeout(600);
  const toast = page.locator('.perm-toast');
  ok(await sheet.count() === 0 && await toast.isVisible() && /now Suggest/.test(await toast.innerText()) && await toast.locator('.perm-undo').count() === 1,
    `desktop: saved, a toast with Undo (${(await toast.innerText().catch(() => '')).replace(/\s+/g, ' ')})`);
  ok((await cell('gary', 'calendar.own_write').innerText()).startsWith('Suggest') && await cell('gary', 'calendar.own_write').evaluate((e) => e.classList.contains('perm-changed')),
    'desktop: the cell shows the new level, marked changed');
  {
    // Recent changes: one row under the overview table, opening the list in a dialog.
    const other = await ctx.newPage();
    await other.goto(`${BASE}/#/settings/permissions`);
    await other.waitForSelector('.perm-changes-row', { timeout: 8000 }).catch(() => {});
    const row = other.locator('.perm-changes-row');
    ok(await row.count() === 1 && /1 change/.test(await row.innerText()) && await other.locator('.perm-overview').count() === 1, 'desktop: Recent changes is one row under the table, with its count');
    await row.locator('.st-open').click();
    await other.waitForTimeout(300);
    ok(/Gary's agent, Own calendar: change: Act and tell → Suggest/.test(await other.locator('.pick-panel .perm-change-list').innerText().catch(() => '')), 'desktop: the row opens the list of changes');
    await other.close();
  }
  await page.screenshot({ path: `${OUT}/permissions-edit-desktop-saved.png` });
  const undoPut = page.waitForRequest((r) => r.method() === 'PUT' && r.url().includes('/api/v2/permissions'));
  await toast.locator('.perm-undo').click();
  const undoBody = JSON.parse((await undoPut).postData());
  await page.waitForTimeout(600);
  ok((await cell('gary', 'calendar.own_write').innerText()).startsWith('Act and tell') && /Put back/.test(await toast.innerText()), 'desktop: Undo puts it back');
  ok(undoBody.undo === true, 'desktop: and is sent as an Undo (the agent\'s people are told "put back")');
  // A calendar not read is not changed either: one change, one Undo.
  await cell('gary', 'calendar.household_read').click();
  await page.waitForTimeout(250);
  await page.locator('.perm-edit-sheet .st-option[data-level="none"]').click();
  await page.locator('.perm-edit-sheet .fs-save').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'calendar.household_write').innerText()).startsWith('No access') && /1 more/.test(await toast.innerText()),
    'desktop: lowering Household: read to No access lowers Household: change too, and says so');
  await toast.locator('.perm-undo').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'calendar.household_write').innerText()).startsWith('Act and tell') && (await cell('gary', 'calendar.household_read').innerText()).startsWith('Read'),
    'desktop: one Undo puts both back');
  // Lights & scenes (4 Dec): Lights takes No access, Read or Act and tell; lights that may not be switched take the
  // scenes and the quick commands with them, and one Undo puts all three back.
  await openArea(page, 'devices');
  ok(await cell('gary', 'devices.switches').evaluate((e) => e.classList.contains('perm-can'))
    && !(await cell('gary', 'devices.never').evaluate((e) => e.classList.contains('perm-can'))), 'desktop: Switches and plugs are marked (4 Dec); the never-list stays fixed');
  await openArea(page, 'lights');
  ok(await cell('gary', 'lights.lights').evaluate((e) => e.classList.contains('perm-can')), 'desktop: Lights is marked');
  await cell('gary', 'lights.lights').click();
  await page.waitForTimeout(250);
  const lightLevels = await page.locator('.perm-edit-sheet .st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  ok(JSON.stringify(lightLevels) === JSON.stringify(['none', 'read', 'tell']), `desktop: Lights may be No access, Read or Act and tell (${lightLevels})`);
  ok(/house service/.test(await page.locator('.perm-edit-sheet .perm-applies').textContent()), 'desktop: it says the house service restarts, not the agents');
  ok(/cannot switch any/.test(await page.locator('.perm-edit-sheet .st-option[data-level="read"]').innerText()), 'desktop: Read is said in plain words');
  await page.locator('.perm-edit-sheet .st-option[data-level="read"]').click();
  await page.screenshot({ path: `${OUT}/desk/permissions-edit-lights.png` });
  await page.locator('.perm-edit-sheet .fs-save').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'lights.lights').innerText()).startsWith('Read') && (await cell('gary', 'lights.scenes').innerText()).startsWith('No access')
    && (await cell('gary', 'lights.quick').innerText()).startsWith('No access') && /2 more/.test(await toast.innerText()),
    'desktop: Lights at Read takes Scenes and Quick commands to No access too, and says so');
  ok((await cell('household', 'lights.lights').innerText()).startsWith('Act and tell'), 'desktop: no other agent is touched');
  await page.screenshot({ path: `${OUT}/desk/permissions-edit-lights-saved.png` });
  await toast.locator('.perm-undo').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'lights.lights').innerText()).startsWith('Act and tell') && (await cell('gary', 'lights.scenes').innerText()).startsWith('Act and tell')
    && (await cell('gary', 'lights.quick').innerText()).startsWith('Act and tell'), 'desktop: one Undo puts all three back');
  // Lists (4 Dec): each kind of list on its own, No access, Read or Act and tell; nothing else goes with it.
  await openArea(page, 'lists');
  ok(await cell('gary', 'lists.household').evaluate((e) => e.classList.contains('perm-can'))
    && await cell('gary', 'lists.personal').evaluate((e) => e.classList.contains('perm-can'))
    && await cell('household', 'lists.household').evaluate((e) => e.classList.contains('perm-can'))
    && !(await cell('household', 'lists.personal').evaluate((e) => e.classList.contains('perm-can')))
    && !(await cell('bela', 'lists.household').evaluate((e) => e.classList.contains('perm-can'))),
    'desktop: both Lists cells are marked where the agent has the lists; the household agent has no personal ones to lower');
  await cell('gary', 'lists.household').click();
  await page.waitForTimeout(250);
  const listLevels = await page.locator('.perm-edit-sheet .st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  ok(JSON.stringify(listLevels) === JSON.stringify(['none', 'read', 'tell']), `desktop: Household lists may be No access, Read or Act and tell (${listLevels})`);
  ok(/house service/.test(await page.locator('.perm-edit-sheet .perm-applies').textContent()) && /Lists screen/.test(await page.locator('.perm-edit-sheet .perm-applies').textContent()),
    'desktop: it says the house service restarts and the Lists screen stays the person’s');
  ok(/it changes nothing/.test(await page.locator('.perm-edit-sheet .st-option[data-level="read"]').innerText())
    && /Lists screen/.test(await page.locator('.perm-edit-sheet .st-option[data-level="none"]').innerText()), 'desktop: the levels are said in plain words');
  await page.locator('.perm-edit-sheet .st-option[data-level="read"]').click();
  await page.screenshot({ path: `${OUT}/desk/permissions-edit-lists.png` });
  await page.locator('.perm-edit-sheet .fs-save').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'lists.household').innerText()).startsWith('Read') && (await cell('gary', 'lists.personal').innerText()).startsWith('Act and tell')
    && (await cell('household', 'lists.household').innerText()).startsWith('Act and tell') && !/more/.test(await toast.innerText()),
    'desktop: Household lists at Read leaves its personal lists, and every other agent, alone');
  await page.screenshot({ path: `${OUT}/desk/permissions-edit-lists-saved.png` });
  await toast.locator('.perm-undo').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'lists.household').innerText()).startsWith('Act and tell'), 'desktop: Undo puts it back');
  // Speaker (4 Dec): answering, speaking up and private things aloud, each on or off; "Speaks to guests" stays as it is.
  await openArea(page, 'speaker');
  ok(await cell('gary', 'speaker.answers').evaluate((e) => e.classList.contains('perm-can'))
    && await cell('gary', 'speaker.say').evaluate((e) => e.classList.contains('perm-can'))
    && await cell('household', 'speaker.private').evaluate((e) => e.classList.contains('perm-can'))
    && !(await cell('household', 'speaker.guests').evaluate((e) => e.classList.contains('perm-can')))
    && !(await cell('gary', 'speaker.guests').evaluate((e) => e.classList.contains('perm-can')))
    && !(await cell('bela', 'speaker.answers').evaluate((e) => e.classList.contains('perm-can'))),
    'desktop: the three Speaker cells are marked for agents on the speaker; Speaks to guests is not, nor an agent that is not there');
  await cell('gary', 'speaker.answers').click();
  await page.waitForTimeout(250);
  const spLevels = await page.locator('.perm-edit-sheet .st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  ok(JSON.stringify(spLevels) === JSON.stringify(['none', 'tell']), `desktop: Answers at the speaker is on or off (${spLevels})`);
  ok(/nothing restarts/.test(await page.locator('.perm-edit-sheet .perm-applies').textContent()) && /wake words/.test(await page.locator('.perm-edit-sheet .perm-applies').textContent()),
    'desktop: it says its names leave the wake words and nothing restarts');
  ok(/no longer wakes the speaker/.test(await page.locator('.perm-edit-sheet .st-option[data-level="none"]').innerText())
    && /Timers/.test(await page.locator('.perm-edit-sheet .st-option[data-level="none"]').innerText()), 'desktop: off is said in plain words, timers still working');
  await page.locator('.perm-edit-sheet .st-option[data-level="none"]').click();
  await page.screenshot({ path: `${OUT}/desk/permissions-edit-speaker.png` });
  await page.locator('.perm-edit-sheet .fs-save').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'speaker.answers').innerText()).startsWith('No access') && (await cell('gary', 'speaker.say').innerText()).startsWith('Act and tell')
    && (await cell('gary', 'speaker.guests').innerText()).startsWith('No access')
    && (await cell('household', 'speaker.answers').innerText()).startsWith('Act and tell') && !/more/.test(await toast.innerText()),
    'desktop: answering off leaves its speaking up, and every other agent, alone');
  await page.screenshot({ path: `${OUT}/desk/permissions-edit-speaker-saved.png` });
  await toast.locator('.perm-undo').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'speaker.answers').innerText()).startsWith('Act and tell'), 'desktop: Undo puts answering back');
  // Speaks to guests, the household agent's: not changeable, and its details say why.
  await cell('household', 'speaker.guests').click();
  await page.waitForTimeout(250);
  await page.locator('.pick-panel .perm-tech-btn').click();
  ok(await page.locator('.perm-edit-sheet').count() === 0 && /voice print/.test(await page.locator('.pick-panel').innerText()),
    'desktop: Speaks to guests cannot be changed, and says why');
  await page.keyboard.press('Escape');
  await page.waitForTimeout(200);
  // Email, the rest (4 Dec): reading on or off (its drafts and its calendar events from email go with it, one Undo), and the
  // Calendar's "Calendar events from email" on its own, held by the mail service with no restart of the agent.
  await openArea(page, 'calendar');
  ok(await cell('gary', 'calendar.from_email').evaluate((e) => e.classList.contains('perm-can')), 'desktop: Calendar events from email is marked for the agent with email');
  await openArea(page, 'email');
  ok(await cell('gary', 'email.read').evaluate((e) => e.classList.contains('perm-can'))
    && !(await cell('household', 'email.read').evaluate((e) => e.classList.contains('perm-can')))
    && !(await cell('bela', 'email.read').evaluate((e) => e.classList.contains('perm-can')))
    && !(await cell('gary', 'email.send').evaluate((e) => e.classList.contains('perm-can'))),
    'desktop: Read and Calendar events from email are marked for the agent with email; not the household agent, one without email, or Send');
  await cell('gary', 'email.read').click();
  await page.waitForTimeout(250);
  const mailLevels = await page.locator('.perm-edit-sheet .st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  ok(JSON.stringify(mailLevels) === JSON.stringify(['none', 'read']), `desktop: reading email is on or off (${mailLevels})`);
  ok(/mail service/.test(await page.locator('.perm-edit-sheet .perm-applies').textContent()), 'desktop: it says the mail service applies it');
  ok(/Settings › Email are untouched/.test(await page.locator('.perm-edit-sheet .st-option[data-level="none"]').innerText()), 'desktop: off says the person keeps their own mail');
  await page.locator('.perm-edit-sheet .st-option[data-level="none"]').click();
  await page.screenshot({ path: `${OUT}/desk/permissions-edit-email.png` });
  await page.locator('.perm-edit-sheet .fs-save').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'email.read').innerText()).startsWith('No access') && (await cell('gary', 'email.draft').innerText()).startsWith('No access')
    && await lv(page, 'gary', 'calendar.from_email') === 'No access' && await lv(page, 'gary', 'calendar.own_write') === 'Act and tell',
    'desktop: reading off takes its drafts and its calendar events from email with it, and leaves its calendar');
  ok(/2 more|and 2/.test(await toast.innerText()), `desktop: the toast says two more went with it (${(await toast.innerText()).replace(/\n/g, ' ')})`);
  await page.screenshot({ path: `${OUT}/desk/permissions-edit-email-saved.png` });
  await toast.locator('.perm-undo').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'email.read').innerText()).startsWith('Read') && (await cell('gary', 'email.draft').innerText()).startsWith('Suggest')
    && await lv(page, 'gary', 'calendar.from_email') === 'Suggest', 'desktop: one Undo puts all three back');
  await openArea(page, 'calendar');
  await cell('gary', 'calendar.from_email').click();
  await page.waitForTimeout(250);
  const fromLevels = await page.locator('.perm-edit-sheet .st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  ok(JSON.stringify(fromLevels) === JSON.stringify(['none', 'suggest']), `desktop: Calendar events from email is on or off (${fromLevels})`);
  ok(/restarts that service only[^]*the agent keeps running/.test(await page.locator('.perm-edit-sheet .perm-applies').textContent()), 'desktop: it says only the mail service restarts and the agent keeps running');
  await page.locator('.perm-edit-sheet .st-option[data-level="none"]').click();
  await page.locator('.perm-edit-sheet .fs-save').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'calendar.from_email').innerText()).startsWith('No access') && await lv(page, 'gary', 'email.read') === 'Read'
    && await lv(page, 'gary', 'email.draft') === 'Suggest' && !/more/.test(await toast.innerText()),
    'desktop: the calendar events from email off leaves reading and drafts alone');
  await cell('gary', 'calendar.from_email').click();
  await page.waitForTimeout(250);
  await page.locator('.pick-panel .perm-tech-btn').click();
  ok(/job is stopped, the mail service gives it no email/.test(await page.locator('.pick-panel').innerText()), 'desktop: its technical details say the job is stopped and it is given no email');
  await page.keyboard.press('Escape');
  await page.waitForTimeout(200);
  await toast.locator('.perm-undo').click();
  await page.waitForTimeout(600);
  ok((await cell('gary', 'calendar.from_email').innerText()).startsWith('Suggest'), 'desktop: Undo puts the calendar events from email back');
  // The rest (4 Dec), one cell at a time: open its sheet, see its levels and what applies it, turn it off, Undo.
  const lower = async (area, ability, agent, levels, applies, offWords, { to = 'none', back, also = [] } = {}) => {
    await openArea(page, area);
    ok(await cell(agent, ability).evaluate((e) => e.classList.contains('perm-can')), `desktop: ${ability} is marked for ${agent}`);
    await cell(agent, ability).click();
    await page.waitForTimeout(250);
    const got = await page.locator('.perm-edit-sheet .st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
    ok(JSON.stringify(got) === JSON.stringify(levels), `desktop: ${ability} offers ${levels} (${got})`);
    ok(applies.test(await page.locator('.perm-edit-sheet .perm-applies').textContent()), `desktop: ${ability} says what applies it`);
    ok(offWords.test(await page.locator(`.perm-edit-sheet .st-option[data-level="${to}"]`).innerText()), `desktop: ${ability} says what "${to}" means`);
    await page.locator(`.perm-edit-sheet .st-option[data-level="${to}"]`).click();
    await page.screenshot({ path: `${OUT}/desk/permissions-edit-${ability.replace('.', '-')}.png` });
    await page.locator('.perm-edit-sheet .fs-save').click();
    await page.waitForTimeout(600);
    const label = { none: 'No access', read: 'Read', suggest: 'Suggest', tell: 'Act and tell', act: 'Act' };
    ok((await cell(agent, ability).innerText()).startsWith(label[to]), `desktop: ${ability} is lowered for ${agent}`);
    for (const [other, lv] of also) ok((await cell(agent, other).innerText()).startsWith(label[lv]), `desktop: ${other} goes with it (${lv})`);
    await cell(agent, ability).click();
    await page.waitForTimeout(250);
    await page.locator('.pick-panel .perm-tech-btn, .perm-edit-sheet .perm-tech-btn').first().click();
    ok(/Settings › Permissions|turned off here|lowered here/i.test(await page.locator('.pick-panel, .perm-edit-sheet').first().innerText()), `desktop: ${ability} lowered says where it was set`);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(200);
    await page.locator('.perm-toast .perm-undo').click();
    await page.waitForTimeout(600);
    ok((await cell(agent, ability).innerText()).startsWith(label[back]), `desktop: Undo puts ${ability} back`);
  };
  const fixed = async (area, ability, agent, why) => {
    await openArea(page, area);
    ok(!(await cell(agent, ability).evaluate((e) => e.classList.contains('perm-can'))), `desktop: ${ability} is not marked for ${agent}`);
    await cell(agent, ability).click();
    await page.waitForTimeout(250);
    ok(await page.locator('.perm-edit-sheet').count() === 0 && await page.locator('.pick-panel .perm-lock, .pick-panel .perm-d-fixed').count() > 0, `desktop: ${ability} opens no form for ${agent}`);
    await page.locator('.pick-panel .perm-tech-btn').click();
    await page.locator('.pick-panel .perm-where-btn').click();
    ok(why.test(await page.locator('.pick-panel .perm-details').innerText()), `desktop: ${ability} cannot be changed for ${agent}, and says why`);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(200);
  };
  // Websites: search and pages on or off (the web reader); the sites its people chose and asking them stay theirs.
  await lower('web', 'web.search', 'gary', ['none', 'read'], /web reader/, /cannot search the web or read web pages/, { back: 'read' });
  await fixed('web', 'web.search', 'household', /./);
  await fixed('web', 'web.always', 'gary', /Not changeable here: .*Settings › Sites/s);
  await fixed('web', 'web.ask', 'gary', /Not changeable here[^]*sandbox/);
  // Timers: the agent's own timer tool on or off, asked at each call; the household agent's too.
  await lower('timers', 'timers.timers', 'gary', ['none', 'tell'], /each time the agent uses its timer tool; nothing restarts/, /People still set them/, { back: 'tell' });
  await lower('timers', 'timers.timers', 'household', ['none', 'tell'], /nothing restarts/, /Timers card/, { back: 'tell' });
  // Agent-to-agent: each kind of message it sends, on or off (the noticeboard). Questions off takes the calendar ask too.
  await lower('agents', 'agents.messages', 'gary', ['none', 'tell'], /noticeboard/, /still reads and answers/, { back: 'tell' });
  await lower('agents', 'agents.requests', 'bela', ['none', 'suggest'], /noticeboard/, /still answers/, { back: 'suggest' });
  await lower('agents', 'agents.shared_change', 'gary', ['none', 'suggest'], /noticeboard/, /person still can/, { back: 'suggest' });
  await fixed('agents', 'agents.shared_change', 'household', /./);
  await fixed('calendar', 'calendar.people_write', 'gary', /Not changeable here: .*Questions and reminders/s);
  // Skills: the household's library on or off (asked at each call); its own skills and sharing stay as they are.
  await lower('skills', 'skills.library', 'gary', ['none', 'tell'], /each time the agent searches the library or takes a skill; nothing restarts/, /own skills.*untouched/, { back: 'tell' });
  await fixed('skills', 'skills.own', 'gary', /Not changeable here: .*inside its sandbox/s);
  await fixed('skills', 'skills.share', 'gary', /Only a person shares a skill/);
  // Home network: the household agent's homelab menu (to Read: no requests for a change) and its alerts; never the network itself.
  await lower('network', 'network.homelab', 'household', ['none', 'read', 'suggest'], /homelab gate checks it at each call; nothing restarts/, /cannot ask for a change/, { to: 'read', back: 'suggest' });
  await lower('network', 'network.alerts', 'household', ['none', 'read'], /nothing restarts, so no alert from the homelab is missed/, /admins still get every alert/, { back: 'read' });
  await fixed('network', 'network.homelab', 'gary', /Only the household agent/);
  // Jellyseerr and Docmost (7 Dec): a person's own agent has them too, and each agent is lowered on its own. Read: looking only.
  await lower('network', 'network.connectors', 'gary', ['none', 'read', 'tell'], /homelab gate checks it at each call; nothing restarts/, /cannot request a film or ask for a space/, { to: 'read', back: 'tell' });
  await lower('network', 'network.connectors', 'household', ['none', 'read', 'tell'], /spaces it already has stay until taken away/, /cannot use Jellyseerr or see and read Docmost spaces/, { back: 'tell' });
  await fixed('network', 'network.network', 'household', /Not changeable here: .*proven before it starts/s);
  // Model: asking Claude on or off (the advisor, no restart); the local model is its brain, a paid one never.
  await lower('model', 'model.advisor', 'gary', ['none', 'suggest'], /advisor reads at each call; nothing restarts/, /Advisor screen is untouched/, { back: 'suggest' });
  await fixed('model', 'model.local', 'gary', /Not changeable here: .*brain/s);
  await fixed('model', 'model.paid', 'gary', /Not changeable here: .*brain stays local/s);
  await fixed('model', 'model.advisor', 'household', /never asks the advisor/);
  ok(errs.length === 0, `desktop: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}

// A link to a cell opens its area's page, with the cell in focus.
{
  const { ctx, page, errs } = await open(false);
  await goto(page, '#/settings/permissions?cell=calendar.other_write&agent=household');
  await page.waitForSelector('.perm-area-table', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(400);
  ok(/#\/settings\/permissions\/calendar/.test(await page.evaluate(() => location.hash)) && await page.locator('.perm-area-table[data-area="calendar"]').count() === 1
    && await page.evaluate(() => document.activeElement && document.activeElement.dataset.ability) === 'calendar.other_write',
  'desktop: a link to a cell opens its area page and puts the focus on it');
  ok(await page.evaluate(() => document.activeElement.dataset.agent) === 'household', 'desktop: on the agent the link names');
  ok(errs.length === 0, `link: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}
// A Settings search result (a phone's row) opens its area's page and shows the row.
{
  const { ctx, page, errs } = await open(true);
  await page.goto(`${BASE}/#/settings`);
  await page.waitForTimeout(500);
  await page.evaluate(() => sessionStorage.setItem('logos.settings.find', JSON.stringify({ href: '#/settings/permissions', title: 'Other: change', under: '', heading: 'Calendar' })));
  await goto(page);
  await page.waitForSelector('.perm-area-table', { timeout: 8000 }).catch(() => {});
  await page.waitForTimeout(600);
  ok(await page.locator('.perm-area-table[data-area="calendar"]').count() === 1, 'phone: a search result opens its area page');
  ok(await page.locator('tr.perm-found[data-ability="calendar.other_write"]').count() === 1, 'phone: and its row is highlighted');
  ok(errs.length === 0, `search: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}

// ── phone ───────────────────────────────────────────────────────────────────────────────────────────────────────────
{
  const { ctx, page, errs } = await open(true);
  await goto(page);
  await openArea(page, 'calendar');
  const row = page.locator('.perm-cell[data-agent="gary"][data-ability="calendar.own_write"]');
  ok(await row.evaluate((e) => e.classList.contains('perm-can')), 'phone: the editable row is marked');
  await row.tap();
  await page.waitForTimeout(400);
  const sheet = page.locator('.perm-edit-sheet');
  const save = sheet.locator('.fs-save');
  const sb = await save.boundingBox();
  ok(await sheet.isVisible() && sb && sb.y >= 0 && sb.y + sb.height <= 915 && await save.isDisabled(), `phone: the sheet's Save is in view without scrolling (y ${sb && Math.round(sb.y)})`);
  ok(await sheet.locator('.perm-tech').count() === 1 && await sheet.locator('.perm-tech-btn').getAttribute('aria-expanded') === 'false', 'phone: the technical details are in the same sheet, closed');
  await sheet.locator('.st-option[data-level="suggest"]').tap();
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${OUT}/permissions-edit-phone.png` });
  await page.keyboard.press('Escape');
  await page.waitForTimeout(300);
  ok(await page.locator('.fs-discard').isVisible(), 'phone: closing unsaved asks "Discard changes?"');
  await page.locator('.fs-discard .ask-no').tap();
  await page.waitForTimeout(250);
  await save.tap();
  await page.waitForTimeout(600);
  const toast = page.locator('.perm-toast');
  const tb = await toast.boundingBox();
  ok(await toast.isVisible() && tb && tb.y + tb.height <= 915 - 50, 'phone: the toast is above the tab bar');
  ok((await page.locator('.perm-cell[data-agent="gary"][data-ability="calendar.own_write"]').innerText()).includes('Suggest'), 'phone: the row shows the new level');
  await page.screenshot({ path: `${OUT}/permissions-edit-phone-saved.png` });
  await toast.locator('.perm-undo').tap();
  await page.waitForTimeout(600);
  ok((await page.locator('.perm-cell[data-agent="gary"][data-ability="calendar.own_write"]').innerText()).includes('Act and tell'), 'phone: Undo puts it back');
  // Lights & scenes on a phone: quick commands off, and back.
  await openArea(page, 'lights');
  const quick = page.locator('.perm-cell[data-agent="gary"][data-ability="lights.quick"]');
  ok(await quick.evaluate((e) => e.classList.contains('perm-can')), 'phone: Quick commands is marked as changeable');
  await quick.tap();
  await page.waitForTimeout(400);
  const qLevels = await sheet.locator('.st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  const qb = await sheet.locator('.fs-save').boundingBox();
  ok(JSON.stringify(qLevels) === JSON.stringify(['none', 'tell']) && qb && qb.y >= 0 && qb.y + qb.height <= 915, `phone: Quick commands is on or off, Save in view (${qLevels})`);
  ok(/nothing restarts/.test(await sheet.locator('.perm-applies').textContent()), 'phone: it says nothing restarts');
  await sheet.locator('.st-option[data-level="none"]').tap();
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${OUT}/permissions-edit-lights-phone.png` });
  await sheet.locator('.fs-save').tap();
  await page.waitForTimeout(600);
  ok((await page.locator('.perm-cell[data-agent="gary"][data-ability="lights.quick"]').innerText()).includes('No access')
    && (await page.locator('.perm-cell[data-agent="gary"][data-ability="lights.lights"]').innerText()).includes('Act and tell'), 'phone: Quick commands off leaves the lights');
  await page.locator('.perm-toast .perm-undo').tap();
  await page.waitForTimeout(600);
  ok((await page.locator('.perm-cell[data-agent="gary"][data-ability="lights.quick"]').innerText()).includes('Act and tell'), 'phone: Undo puts Quick commands back');
  // Lists on a phone: the person's own lists off for the agent, and back.
  await openArea(page, 'lists');
  const own = page.locator('.perm-cell[data-agent="gary"][data-ability="lists.personal"]');
  await own.scrollIntoViewIfNeeded();
  ok(await own.evaluate((e) => e.classList.contains('perm-can')), 'phone: Personal lists is marked as changeable');
  await own.tap();
  await page.waitForTimeout(400);
  const oLevels = await sheet.locator('.st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  const ob = await sheet.locator('.fs-save').boundingBox();
  ok(JSON.stringify(oLevels) === JSON.stringify(['none', 'read', 'tell']) && ob && ob.y >= 0 && ob.y + ob.height <= 915, `phone: Personal lists has three levels, Save in view (${oLevels})`);
  ok(await sheet.evaluate((e) => e.scrollWidth <= e.clientWidth + 1), 'phone: nothing sideways in the sheet');
  await sheet.locator('.st-option[data-level="none"]').tap();
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${OUT}/permissions-edit-lists-phone.png` });
  await sheet.locator('.fs-save').tap();
  await page.waitForTimeout(600);
  ok((await page.locator('.perm-cell[data-agent="gary"][data-ability="lists.personal"]').innerText()).includes('No access')
    && (await page.locator('.perm-cell[data-agent="gary"][data-ability="lists.household"]').innerText()).includes('Act and tell'), 'phone: Personal lists off leaves the household lists');
  await page.locator('.perm-toast .perm-undo').tap();
  await page.waitForTimeout(600);
  ok((await page.locator('.perm-cell[data-agent="gary"][data-ability="lists.personal"]').innerText()).includes('Act and tell'), 'phone: Undo puts Personal lists back');
  // The speaker on a phone: speaking up off for the agent, and back.
  await openArea(page, 'speaker');
  const speakUp = page.locator('.perm-cell[data-agent="gary"][data-ability="speaker.say"]');
  await speakUp.scrollIntoViewIfNeeded();
  ok(await speakUp.evaluate((e) => e.classList.contains('perm-can')), 'phone: Speaks up unasked is marked as changeable');
  await speakUp.tap();
  await page.waitForTimeout(400);
  const spkLevels = await sheet.locator('.st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  const spk = await sheet.locator('.fs-save').boundingBox();
  ok(JSON.stringify(spkLevels) === JSON.stringify(['none', 'tell']) && spk && spk.y >= 0 && spk.y + spk.height <= 915, `phone: Speaks up unasked is on or off, Save in view (${spkLevels})`);
  ok(await sheet.evaluate((e) => e.scrollWidth <= e.clientWidth + 1), 'phone: nothing sideways in the speaker sheet');
  await sheet.locator('.st-option[data-level="none"]').tap();
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${OUT}/permissions-edit-speaker-phone.png` });
  await sheet.locator('.fs-save').tap();
  await page.waitForTimeout(600);
  ok((await page.locator('.perm-cell[data-agent="gary"][data-ability="speaker.say"]').innerText()).includes('No access')
    && (await page.locator('.perm-cell[data-agent="gary"][data-ability="speaker.answers"]').innerText()).includes('Act and tell'), 'phone: speaking up off leaves the answering');
  await page.locator('.perm-toast .perm-undo').tap();
  await page.waitForTimeout(600);
  ok((await page.locator('.perm-cell[data-agent="gary"][data-ability="speaker.say"]').innerText()).includes('Act and tell'), 'phone: Undo puts speaking up back');
  // Email on a phone: reading off takes the drafts with it, and back.
  await openArea(page, 'email');
  const mailRead = page.locator('.perm-cell[data-agent="gary"][data-ability="email.read"]');
  await mailRead.scrollIntoViewIfNeeded();
  ok(await mailRead.evaluate((e) => e.classList.contains('perm-can')), 'phone: Email, Read is marked as changeable');
  await mailRead.tap();
  await page.waitForTimeout(400);
  const mlLevels = await sheet.locator('.st-option').evaluateAll((els) => els.map((e) => e.dataset.level));
  const ml = await sheet.locator('.fs-save').boundingBox();
  ok(JSON.stringify(mlLevels) === JSON.stringify(['none', 'read']) && ml && ml.y >= 0 && ml.y + ml.height <= 915, `phone: reading email is on or off, Save in view (${mlLevels})`);
  ok(await sheet.evaluate((e) => e.scrollWidth <= e.clientWidth + 1), 'phone: nothing sideways in the email sheet');
  await sheet.locator('.st-option[data-level="none"]').tap();
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${OUT}/permissions-edit-email-phone.png` });
  await sheet.locator('.fs-save').tap();
  await page.waitForTimeout(600);
  ok((await page.locator('.perm-cell[data-agent="gary"][data-ability="email.read"]').innerText()).includes('No access')
    && (await page.locator('.perm-cell[data-agent="gary"][data-ability="email.draft"]').innerText()).includes('No access')
    && await lv(page, 'gary', 'calendar.from_email') === 'No access', 'phone: reading off takes drafts and calendar events from email with it');
  await page.locator('.perm-toast .perm-undo').tap();
  await page.waitForTimeout(600);
  ok((await page.locator('.perm-cell[data-agent="gary"][data-ability="email.read"]').innerText()).includes('Read')
    && await lv(page, 'gary', 'calendar.from_email') === 'Suggest', 'phone: Undo puts them back');
  ok(errs.length === 0, `phone: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}

// ── someone who does not manage Logos: read only ────────────────────────────────────────────────────────────────────
for (const phone of [false, true]) {
  const n = phone ? 'phone' : 'desktop';
  const { ctx, page, errs } = await open(phone, { route: (d) => ({ ...d, admin: false, editable: false, changes: [] }) });
  await goto(page);
  await openArea(page, 'calendar');
  ok(await page.locator('.perm-can, .perm-changes-row').count() === 0, `non-admin ${n}: no edit marks`);
  ok(/Read only/.test(await page.locator('.st-intro').innerText()), `non-admin ${n}: the top note says read only`);
  await (phone ? page.locator('.perm-cell[data-agent="gary"][data-ability="calendar.own_write"]').tap() : page.locator('.perm-cell[data-agent="gary"][data-ability="calendar.own_write"]').click());
  await page.waitForTimeout(400);
  ok(await page.locator('.perm-edit-sheet, .perm-details input').count() === 0, `non-admin ${n}: its details have no way to change it`);
  ok(errs.length === 0, `non-admin ${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}

// ── households ──────────────────────────────────────────────────────────────────────────────────────────────────────
{
  const { ctx, page, errs } = await open(false);
  await goto(page);
  ok(await page.locator('.perm-household').count() === 0, 'one household: no picker');
  await ctx.close();
}
const TWO = (d) => ({ ...d, households: [{ id: 'household', name: 'Household' }, { id: 'rivers', name: 'The Rivers' }] });
{
  const { ctx, page, errs } = await open(false, { route: TWO });
  await goto(page);
  const pick = page.locator('.perm-household select');
  ok(await pick.isVisible(), 'desktop, two households: a picker at the top');
  const cols = () => page.$$eval('.perm-overview thead th.perm-agent', (els) => els.map((e) => e.textContent.trim()).join('|'));
  ok(await cols() === "Gary's agent|Household agent|Béla's agent", 'desktop: the first household\'s agents');
  await page.screenshot({ path: `${OUT}/permissions-households-desktop.png` });
  await pick.selectOption('rivers');
  await page.waitForTimeout(700);
  ok(await cols() === "Sam's agent", `desktop: switching shows that household's agents (${await cols()})`);
  ok(/household=rivers/.test(await page.evaluate(() => location.hash)), 'desktop: the link keeps the household');
  await page.reload();
  await page.waitForSelector('.perm-table', { timeout: 10000 }).catch(() => {});
  await page.waitForTimeout(500);
  ok(await cols() === "Sam's agent" && await page.locator('.perm-household select').inputValue() === 'rivers', 'desktop: and a reload stays on it');
  ok(errs.length === 0, `households desktop: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}
{
  const { ctx, page, errs } = await open(true, { route: TWO });
  await goto(page);
  const pick = page.locator('.perm-household .st-pick');
  ok(await pick.isVisible(), 'phone, two households: a picker at the top');
  const tabs = () => page.$$eval('thead .perm-agent', (els) => els.map((e) => e.textContent.trim()).join('|'));
  ok((await tabs()).split('|').length === 3, `phone: the first household's agents as tabs (${await tabs()})`);
  await page.screenshot({ path: `${OUT}/permissions-households-phone.png` });
  await pick.tap();
  await page.waitForTimeout(300);
  await page.locator('.st-option', { hasText: 'The Rivers' }).tap();
  await page.waitForTimeout(800);
  ok(await tabs() === "Sam's agent", `phone: switching shows that household's agents (${await tabs()})`);
  ok(errs.length === 0, `households phone: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}
// The picker is a real choice only (gateway/permissions.py households_for): a household with no agent is not offered, so one
// household with agents plus an empty one shows no picker, and a link naming the empty one shows the one that has agents.
const setHouseholds = (ids) => fetch(`${BASE}/__perm_households`, { method: 'POST', body: JSON.stringify({ households: ids }) });
for (const phone of [false, true]) {
  const n = phone ? 'phone' : 'desktop';
  await setHouseholds(['household', 'empty']);
  const { ctx, page, errs } = await open(phone);
  await goto(page);
  ok(await page.locator('.perm-household').count() === 0, `${n}, one household with agents and one empty: no picker`);
  const cols = () => page.$$eval('.perm-overview thead th.perm-agent', (els) => els.map((e) => e.textContent.trim()).join('|'));
  ok(await cols() === "Gary's agent|Household agent|Béla's agent", `${n}: the one with agents is shown`);
  if (phone) await page.screenshot({ path: `${OUT.replace(/\/$/, '')}/permissions-one-household-phone.png` });
  await goto(page, '#/settings/permissions?household=empty');
  ok(await page.locator('.perm-household').count() === 0 && await cols() === "Gary's agent|Household agent|Béla's agent" && await page.locator('.perm-table').count() === 1,
    `${n}: a link naming the empty household shows the default, no error page`);
  ok(!/household=empty/.test(await page.locator('.perm-area-link').first().getAttribute('href')), `${n}: and its links do not carry the empty household`);
  ok(errs.length === 0, `${n} empty household: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
  await setHouseholds(['household', 'rivers']);
  const two = await open(phone);
  await goto(two.page);
  ok(await two.page.locator('.perm-household').count() === 1, `${n}, two households with agents: the picker is there`);
  await two.ctx.close();
}
await setHouseholds([]);
// ── a household admin (docs/roles.md): Sam manages The Rivers, and Logos is managed by someone else ─────────────────
// The server gives Sam his household only (gateway/permissions.py households_for) with admin true for it; the page shows
// no picker, his household's agents with the cells he may lower, and Settings has none of the Logos-only rows.
const HH_CAPS = ['permissions_edit', 'speaker_button', 'voice_tuning', 'skills_unshare_any', 'agents_all', 'sites_all', 'advisor_budgets', 'homelab_approve'];
const SAM_ME = { username: 'sam', display_name: 'Sam', role: 'user', admins: ['Gary'], admin_capabilities: [], logos_admin: false,
  household_admin: [{ id: 'rivers', name: 'The Rivers' }], household_capabilities: { rivers: HH_CAPS }, prefs: {}, version: {} };
for (const phone of [false, true]) {
  const n = phone ? 'phone' : 'desktop';
  const { ctx, page, errs } = await open(phone);
  await page.route('**/api/v2/me', (r) => r.fulfill({ json: SAM_ME }));
  const asked = [];
  await page.route('**/api/v2/permissions*', async (r) => {
    if (r.request().method() !== 'GET') return r.continue();
    asked.push(r.request().url());
    const res = await r.fetch({ url: `${BASE}/api/v2/permissions?household=rivers` });
    r.fulfill({ json: { ...(await res.json()), households: [{ id: 'rivers', name: 'The Rivers' }] } });
  });
  await goto(page);
  ok(await page.locator('.perm-household').count() === 0, `household admin ${n}: one household of his own: no picker`);
  const cols = await page.$$eval('thead th.perm-agent', (els) => els.map((e) => e.textContent.trim()).join('|'));
  ok(cols === "Sam's agent", `household admin ${n}: only his household's agents (${cols})`);
  await openArea(page, 'calendar');
  ok(await page.locator('.perm-area-table .perm-can').count() > 0, `household admin ${n}: the cells he may lower are marked`);
  ok(/You can lower some cells/.test(await page.locator('.st-intro').innerText()), `household admin ${n}: the top note says he can change them`);
  await page.screenshot({ path: `${OUT}/permissions-household-admin-${n}.png` });
  await page.goto(`${BASE}/#/settings`); await page.waitForTimeout(1200);
  ok(await page.locator('a.set-row[href="#/settings/households"]').count() === 0 && await page.locator('a.set-row[href="#/settings/updates"]').count() === 0,
    `household admin ${n}: no Households or Updates row (whoever manages Logos only)`);
  const card = (await page.locator('.set-profile .when').textContent()).trim();
  ok(card === 'Household admin', `household admin ${n}: his card in Settings says household admin, as the account panel does (${card})`);
  ok(errs.length === 0, `household admin ${n}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
  await ctx.close();
}
await reset();
await browser.close();
