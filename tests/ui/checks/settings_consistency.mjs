// Every Settings page looks and behaves the same (3 Dec: "not unified in style, too many variations of pills and
// dropdowns ... huge amounts of text that could be hidden until needed"). The pages are found from the Settings list
// itself (and the sub-pages each page links to), so a page added later is checked too. At a desktop (1440x900) and a
// phone (412x915), on each page:
//   - no pill groups or segmented controls (only the look's picture cards, the colour swatches and the grid of your
//     own messages in each style, which are pictures: .st-picker);
//   - every control is one of three kinds: a switch, the value with › (a dropdown on a desktop, a sheet on a phone),
//     or a small button on the right; text editors live in forms (.st-form), list rows open their details (.st-open);
//     a list that grows has the one pager under it (pager.js: two arrows and "1–10 of 14");
//   - each row: a title, at most one short line (under ~90 characters), the control; only the lines that must stay
//     (privacy, safety, cost, can't be undone: .st-keep) may be longer;
//   - no long loose text: the page's explanation is one line with "More ›" (closed at first);
//   - every row sits in a list with dividers, with the same padding, section headings the same, the controls' right
//     edges in one column, dropdowns one width;
//   - no sideways scrolling, no errors.
// SHOTS=<folder> also saves a full-page picture of each page (the before/after pictures of a change).
import { createRequire } from 'module';
import fs from 'fs';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const SHOTS = process.env.SHOTS || '';
const ONLY = process.env.ONLY ? process.env.ONLY.split(",") : null;      // ONLY=calendar,skills: those pages alone (while working on them)
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Math.floor(Date.now() / 1000);

// Made-up answers, so every page is drawn with something in it.
const SUMMARY = { samples: 60, learned: 55, speaker: 55, threshold: 0.56, speaker_threshold: 0.52, own: [0.81, 0.93], others: 120, others_top: 0.43,
  tested_others: 0, state: 'learning', progress: { labelled: 23, days: 2, window: 20, hits: 19, rate: 0.95, held: 2, ready: false, missing: ['27 more commands at the speaker'] } };
const SKILLS = { admin: true,
  agents: [{ name: 'gary', display_name: "Gary's agent", yours: true }, { name: 'household', display_name: 'Household agent', yours: true },
    { name: 'bela', display_name: "Béla's agent", yours: false }],
  skills: [
    { agent: 'gary', name: 'bin-day', description: 'Work out which bin goes out this week, from the council calendar and the last collection.', made: now - 9 * 86400, changed: now - 3 * 86400, used: now - 600, files: 0, readable: true, shared_id: 'bin-day-a1b2c3', library_id: '' },
    { agent: 'gary', name: 'birthday-management', description: 'Remember birthdays and remind a week ahead.', made: now - 2 * 86400, changed: now - 2 * 86400, used: 0, files: 1, readable: true, shared_id: '', library_id: '' },
    { agent: 'bela', name: 'piano-practice', description: 'Plan a week of piano practice.', made: now - 5 * 86400, changed: now - 86400, used: now - 7200, files: 0, readable: false, shared_id: '', library_id: '' }],
  unreadable: [],
  library: [{ id: 'bin-day-a1b2c3', name: 'bin-day', description: 'Work out which bin goes out this week.', from_agent: 'gary', skill: 'bin-day', shared_by: 'gary', shared_by_name: 'Gary',
    from_agent_name: "Gary's agent", shared_at: now - 3 * 86400, first_shared: now - 3 * 86400, version: 2, taken: ['bela'], may_unshare: true }] };
const SKILL_TEXT = '---\nname: bin-day\ndescription: Work out which bin goes out.\n---\n# Bins\n\nGreen one week, black the next.\n';
const MAIL = { agent: 'gary', outlook_ready: true, is_admin: true, signin: null, mailboxes: [
  { id: 'aaaa0001', kind: 'outlook', address: 'someone@mail.example', exclude: ['mybank.example'], health: { synced: new Date(Date.now() - 3600e3).toISOString(), error: null } }] };
const HISTORY = [{ day: '2026-12-01', label: 'Monday 1 December', items: ['Settings rows are one line each, with the rest on demand.', 'Quick commands for the lights.'] }];

async function open(mob) {
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const json = (pat, body) => page.route(pat, (r) => (r.request().method() === 'GET' ? r.fulfill({ json: typeof body === 'function' ? body(r) : body }) : r.fulfill({ json: { ok: true } })));
  await json('**/api/v2/voiceprint', { on: true, enrolled: true, summary: SUMMARY, seconds: 25, need: 6, admin: true, rules: { samples: 50, days: 3, window: 50, rate: 0.99, off: 0.95 }, prompt: 'Read this aloud.' });
  await json('**/api/v2/voiceprint/people', { people: [{ display_name: 'Sam', state: 'learning', labelled: 4, window: 0, hits: 0 }] });
  await json('**/api/v2/voice-learn', { on: true, available: true, admin: true,
    clips: [{ id: 'a1b2c3d4e5f60718', at: now - 300, heard: 'turn of the kitchen lights', said: null, agent: 'household', wake: 'name', outcome: 'ok', signals: ['repeated'], seconds: 1.8, misheard: true }],
    doing: { week: '2026-W49', turns: 42, misheard: 3, rate: 0.071, wake_misses: 2, kept: 1 }, proposals: [{ key: 'k1', word: 'Zoé', heard_as: 'zoey', count: 2 }], rules: { days: 90 } });
  await json('**/api/v2/voice-learn/wake', { phrases: [{ id: 'hey_quill', phrase: 'Hey Quill', agent: 'gary', base: 0.1, threshold: 0.08, boost: 1, lowest: 0.07, highest: 0.25,
    wakes: 31, misses: 4, false: 0, maybes: 6, why: 'missed', recent: [] }] });
  await json('**/api/v2/skills?brief=1', { library: 1 });
  await json('**/api/v2/skills', SKILLS);
  await json('**/api/v2/skills/text?*', { agent: 'gary', name: 'bin-day', text: SKILL_TEXT, files: [] });
  await json('**/api/v2/skills/library/*', { id: 'bin-day-a1b2c3', name: 'bin-day', description: 'Work out which bin goes out this week.', text: SKILL_TEXT, version: 2, shared_by: 'gary', shared_at: now - 86400, from_agent: 'gary', skill: 'bin-day' });
  await json('**/api/v2/mail', MAIL);
  await json('**/api/v2/metrics', { enabled: false });
  await json('**/api/v2/whats-new/history?*', { calendar: [{ day: '2026-12-01', count: 2 }], groups: HISTORY, weeks: 53, first: '2025-12-01', today: '2026-12-01' });
  return { ctx, page, errs };
}

// Wait for a page's answers: no loading placeholders left, the network quiet, then the last drawing done: the page
// unchanged for half a second (4 Dec: a fixed 700 ms was too short on a busy machine, and a half-drawn page failed).
async function settle(page) {
  await page.waitForLoadState('networkidle', { timeout: 8000 }).catch(() => {});
  await page.waitForFunction(() => !document.querySelector('.settings-body .loading, .agent-settings .loading, .page > .loading, .set-index .loading, .upd-spin'), null, { timeout: 15000 }).catch(() => {});
  await page.evaluate(() => new Promise((done) => {
    let last = performance.now();
    const seen = new MutationObserver(() => { last = performance.now(); });
    seen.observe(document.body, { subtree: true, childList: true, attributes: true, characterData: true });
    const end = performance.now() + 10000;
    const look = () => { const t = performance.now(); if (t - last >= 500 || t >= end) { seen.disconnect(); done(); } else setTimeout(look, 100); };
    setTimeout(look, 100);
  }));
}

// The pages: the Settings list's own rows (not the screens that have their own place, People, Models, Advisor, nor
// About me, a page of the agent's brain), then the sub-pages each page links to (a few of each).
const listed = await (async () => {
  const { ctx, page } = await open(true);
  await page.goto(`${BASE}/#/settings`);
  await page.waitForSelector('.set-index a.set-skills', { timeout: 8000 }).catch(() => {});
  // Each agent's own page opens from the Household page (and from the agent), not from the Settings list.
  const hrefs = [...await page.$$eval('.set-index a[href]:not(.set-elsewhere):not(.set-about-me)', (as) => [...new Set(as.map((a) => a.getAttribute('href')))]),
    '#/agents/household/settings', '#/agents/gary/settings'];
  await ctx.close();
  // Settings' own pages: not a screen of its own a row opens (Skills, since 5 Dec: skills_screen.mjs and the skills checks).
  return hrefs.filter((x) => x.startsWith('#/settings') || x.startsWith('#/agents/'));
})();
ok(listed.length >= 18 && listed.includes('#/settings/calendar') && listed.some((h) => /^#\/agents\/.+\/settings$/.test(h)),
  `the Settings list leads to every page, the energy budget's and each agent's own too (${listed.length})`);

// What one page is made of, measured in the browser.
function audit() {
  const scope = document.querySelector('.agent-settings') || document.querySelector('.settings-body');
  if (!scope) return { missing: true };
  const vis = (e) => !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden' && !e.closest('[hidden]');
  const say = (e) => `${e.tagName.toLowerCase()}${e.className && typeof e.className === 'string' ? `.${e.className.trim().split(/\s+/).join('.')}` : ''} "${(e.textContent || e.value || e.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 40)}"`;
  const PICTURES = '.st-picker';                        // the look's cards, the colour swatches, the menus drawn small (Home), your own messages in each style (a desktop's grid, 11 Dec): pictures to choose from
  const ASIDE = '.ask-layer, .st-content, .st-panel';              // a sheet or dialog; content that is not a setting (what changed, a log, a skill's text)
  const problems = [];
  // 1. No pill groups or segmented controls. A page in parts (setting.js tabs(): Your voice, 3 Dec) is not a choice:
  // its row of tabs shows one part at a time.
  for (const e of scope.querySelectorAll('.seg, .segmented, .chips, .en-tags, .en-choice, [role="radiogroup"], [role="tablist"]')) {
    if (vis(e) && !e.closest(PICTURES) && !e.closest(ASIDE) && !e.matches('.st-tabs')) problems.push(`pills: ${say(e)}`);
  }
  // 2. Three kinds of control.
  const kind = (c) => {
    if (c.closest('.st-form, .empty-state, ' + PICTURES + ', ' + ASIDE)) return 'form';
    if (c.matches('.st-info, .st-more-btn, .st-open, .st-open *, .st-back, .st-search input, .st-tabs > .st-tab') || c.closest('.agent-bar')) return 'row';      // the row's own, a search, the way back
    if (c.matches('.pager > .pager-btn, button.st-fold')) return 'row';              // the two arrows under a list that grows (pager.js, 11 Dec): the list's own, not a setting
    const ctl = c.closest('.st-control');
    if (!ctl) return null;
    if (c.closest('label.switch')) return 'switch';
    if (c.matches('.st-select, .st-pick, .st-pick *')) return 'choice';
    if (c.matches('.st-btn')) return 'button';
    return null;
  };
  const controls = [...scope.querySelectorAll('button, select, input, textarea, a.btn, [role="switch"]')].filter((c) => vis(c) || c.closest('label.switch'));
  for (const c of controls) if (!vis(c.closest('label.switch') || c) ? false : !kind(c)) problems.push(`control: ${say(c)}`);
  // 3. Rows: one short line, under ~90 characters; nothing long loose on the page.
  const rows = [...scope.querySelectorAll('.st-row')].filter(vis);
  for (const r of rows) {
    const main = r.querySelector(':scope > .st-main');
    const shorts = main ? [...main.querySelectorAll('.st-short')].filter(vis) : [];
    const title = (main && main.querySelector('.st-title') || {}).textContent || '';
    if (shorts.length > 1) problems.push(`row "${title}": ${shorts.length} short lines`);
    for (const s of shorts) {
      const t = s.textContent.trim();
      if (t.length > 90 || t.split(/\s+/).length > 15) problems.push(`row "${title}": a long short line (${t.length}): "${t.slice(0, 50)}…"`);
    }
    const more = r.querySelector(':scope > .st-more');
    if (more && vis(more) && !r.classList.contains('st-current')) problems.push(`row "${title}": its explanation is open before it is asked for`);
    if (!r.classList.contains('st-intro') && !r.classList.contains('st-sub') && !(r.parentElement && r.parentElement.classList.contains('st-list'))) problems.push(`row "${title}": not in a list`);
  }
  const loose = [...scope.querySelectorAll('p, .when, li, blockquote, pre')].filter((e) => vis(e)
    && !e.closest('.st-main, .st-keep, .st-more, .st-form, .empty-state, ' + ASIDE + ', ' + PICTURES)
    && e.textContent.trim().length > 90 && ![...e.children].some((k) => k.matches('p, li')));
  for (const e of loose) problems.push(`long text: ${say(e)} (${e.textContent.trim().length})`);
  // The page's explanation: one line, the rest behind More.
  for (const i of [...scope.querySelectorAll('.st-intro')].filter(vis)) {
    const s = i.querySelector('.st-short');
    if (s && s.textContent.trim().length > 90) problems.push(`intro longer than a line: "${s.textContent.trim().slice(0, 50)}…"`);
    if (i.querySelector('.st-more') && vis(i.querySelector(':scope > .st-more'))) problems.push('intro: its More is open at first');
  }
  // 4. The same measures: rows in lists, section headings, the controls' right edges, dropdowns.
  const cs = (e, ks) => ks.map((k) => getComputedStyle(e)[k]).join(' ');
  const rowStyle = [...new Set(rows.filter((r) => r.parentElement && r.parentElement.classList.contains('st-list') && !r.classList.contains('st-sub'))
    .map((r) => cs(r, ['paddingTop', 'paddingBottom', 'minHeight'])))];
  const heads = [...new Set([...scope.querySelectorAll('.st-h')].filter(vis).map((e) => cs(e, ['fontSize', 'fontWeight', 'textTransform', 'marginTop', 'marginBottom', 'letterSpacing'])))];
  const lists = [...new Set([...scope.querySelectorAll('.st-list')].filter(vis).map((e) => cs(e, ['borderTopWidth', 'borderRadius', 'paddingLeft', 'paddingRight'])))];
  const edges = [...new Set([...scope.querySelectorAll('.st-list > .st-row:not(.st-sub) > .st-main > .st-control')].filter(vis)
    .filter((c) => c.getBoundingClientRect().top - c.closest('.st-main').getBoundingClientRect().top < 30)        // beside its title, not wrapped under it
    .map((c) => Math.round(c.getBoundingClientRect().right - c.closest('.st-list').getBoundingClientRect().right)))];
  // The agent's Model block grows its dropdowns to show a long model name whole (11 Dec, wide_space.mjs), so it is left out.
  const selects = [...new Set([...scope.querySelectorAll('.st-select:not(.agent-model .st-select)')].filter(vis).map((e) => Math.round(e.getBoundingClientRect().width)))];
  // The space between one group and the next, in one column (a desktop's two columns aside).
  const groups = [...scope.querySelectorAll('.st-group')].filter((g) => vis(g) && !g.closest('.ask-layer') && !g.parentElement.closest('.st-group'));
  const gaps = [];
  for (let i = 1; i < groups.length; i++) {
    const a = groups[i - 1].getBoundingClientRect(), b = groups[i].getBoundingClientRect();
    // groups one after the other (content between them, as on a skill's page, aside), in a box or the next box
    const next = (g) => g.nextElementSibling || (g.parentElement && g.parentElement.nextElementSibling && g.parentElement.nextElementSibling.firstElementChild);
    const near = next(groups[i - 1]) === groups[i] || (groups[i - 1].nextElementSibling === null && groups[i].parentElement.previousElementSibling === groups[i - 1].parentElement);
    if (near && Math.abs(a.left - b.left) < 2 && b.top >= a.bottom && !groups[i - 1].contains(groups[i])) gaps.push(Math.round((b.top - a.bottom) / 2) * 2);
  }
  const wide = document.documentElement.scrollWidth - document.documentElement.clientWidth;
  return { problems, rowStyle, heads, lists, edges, selects, gaps: [...new Set(gaps)], wide, rows: rows.length };
}

const all = {};                                          // per size: the measures seen on every page
for (const [size, mob] of [['desktop', false], ['phone', true]]) {
  const queue = [...listed];
  const seen = new Set();
  all[size] = { rowStyle: new Set(), heads: new Set(), lists: new Set(), selects: new Set(), gaps: new Set() };
  while (queue.length) {
    const href = queue.shift();
    if (seen.has(href) || (ONLY && !ONLY.some((o) => href.includes(o)))) continue;
    seen.add(href);
    const { ctx, page, errs } = await open(mob);
    await page.goto(`${BASE}/${href}`);
    await settle(page);
    const name = `${size} ${href.replace(/^#\//, '')}`;
    const a = await page.evaluate(audit);
    if (SHOTS) {
      // The whole page: the window made as tall as the page (a full-page capture redrew some pages half-loaded), then
      // the answers waited for again.
      const tall = await page.evaluate(() => Math.max(document.documentElement.scrollHeight, document.body.scrollHeight));
      await page.setViewportSize({ width: mob ? 412 : 1440, height: Math.min(8000, Math.max(mob ? 915 : 900, tall)) });
      await settle(page);
      await page.screenshot({ path: `${SHOTS}/${href.replace(/^#\//, '').replace(/[^\w-]+/g, '_')}-${size}.png` });
    }
    // Its sub-pages (a skill's own page…): a few of each.
    const subs = await page.$$eval(`.settings-body a[href^="${href}/"]`, (as) => [...new Set(as.map((x) => x.getAttribute('href')))]).catch(() => []);
    for (const s of subs.slice(0, 2)) if (!seen.has(s)) queue.push(s);
    if (a.missing) { ok(false, `${name}: drawn`); await ctx.close(); continue; }
    ok(a.problems.length === 0, `${name}: rows of one shape, three kinds of control, no pills, no long text${a.problems.length ? `: ${a.problems.slice(0, 6).join('; ')}${a.problems.length > 6 ? ` (+${a.problems.length - 6})` : ''}` : ''}`);
    ok(a.rowStyle.length <= 1 && a.heads.length <= 1 && a.lists.length <= 1, `${name}: one row padding, one heading style, one list style (${JSON.stringify([a.rowStyle, a.heads, a.lists])})`);
    ok(a.gaps.length <= 1, `${name}: the same space between its groups (${JSON.stringify(a.gaps)})`);
    ok(a.edges.length <= 1, `${name}: the controls line up on the right (${JSON.stringify(a.edges)})`);
    ok(a.wide <= 0, `${name}: no sideways scrolling (${a.wide})`);
    ok(errs.length === 0, `${name}: no errors${errs.length ? `: ${errs[0]}` : ''}`);
    for (const k of ['rowStyle', 'heads', 'lists', 'selects', 'gaps']) for (const v of a[k]) all[size][k].add(String(v));
    await ctx.close();
  }
  const show = (k) => JSON.stringify([...all[size][k]]);
  ok(all[size].rowStyle.size === 1 || (ONLY && all[size].rowStyle.size === 0), `${size}: every page's rows have the same padding and height (${show('rowStyle')})`);
  ok(all[size].heads.size === 1 || (ONLY && all[size].heads.size === 0), `${size}: every page's section headings look the same (${show('heads')})`);
  ok(all[size].lists.size === 1 || (ONLY && all[size].lists.size === 0), `${size}: every page's lists look the same (${show('lists')})`);
  ok(all[size].gaps.size <= 1, `${size}: every page has the same space between its groups (${show('gaps')})`);
  ok(all[size].selects.size <= 1, `${size}: every dropdown is the same width (${show('selects')})`);
  console.log(`${size}: ${seen.size} pages`);
}

// A wide desktop (3 Dec: "when the width gets wider, move the blocks of settings out to the right to take space,
// on every settings page"): at 1920x1080 and 2560x1440 each page's blocks (setting.js blocks(): its groups, and what
// is made a block) flow into columns. On a page of three blocks or more: at least two columns; no block wider than a
// column (~560 px), no control farther than that from its row's words; the same space between the blocks of a column;
// no sideways scrolling; the side panel beside them, never over them.
function wideAudit() {
  const scope = document.querySelector('.agent-settings .settings-cards') || document.querySelector('.settings-body');
  const box = scope && scope.querySelector('.st-blocks');
  if (!box) return { missing: true };
  const vis = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const r = (e) => e.getBoundingClientRect();
  const blocks = [...box.children].filter((e) => e.matches('.st-group, .st-block') && vis(e) && r(e).height > 0);
  const lefts = [...new Set(blocks.map((b) => Math.round(r(b).left)))];
  const widest = Math.max(0, ...blocks.map((b) => Math.round(r(b).width)));
  let far = 0, farRow = '';
  for (const c of box.querySelectorAll('.st-row > .st-main > .st-control')) {
    if (!vis(c)) continue;
    const text = c.parentElement.querySelector(':scope > .st-text');
    if (!text) continue;
    const d = Math.round(r(c).right - r(text).left);
    if (d > far) { far = d; farRow = (text.textContent || '').trim().slice(0, 30); }
  }
  const gaps = new Set();
  for (let i = 1; i < blocks.length; i++) {
    const a = r(blocks[i - 1]), b = r(blocks[i]);
    if (Math.abs(a.left - b.left) < 2 && b.top >= a.bottom) gaps.add(Math.round((b.top - a.bottom) / 2) * 2);
  }
  const panel = document.querySelector('.st-panel');
  const pr = panel && vis(panel) ? r(panel) : null;
  const right = Math.max(r(box).right, ...blocks.map((b) => r(b).right));
  return { blocks: blocks.length, lefts, widest, far, farRow, gaps: [...gaps], wide: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    panel: pr ? { left: Math.round(pr.left), width: Math.round(pr.width) } : null, right: Math.round(right) };
}
for (const [W, H] of [[1920, 1080], [2560, 1440]]) {
  const queue = [...listed];
  const seen = new Set();
  let flowed = 0;
  while (queue.length) {
    const href = queue.shift();
    if (seen.has(href) || (ONLY && !ONLY.some((o) => href.includes(o)))) continue;
    seen.add(href);
    const { ctx, page, errs } = await open(false);
    await page.setViewportSize({ width: W, height: H });
    await page.goto(`${BASE}/${href}`);
    // every page here has its blocks (checked below): wait for them, a busy machine draws late (4 Dec)
    await page.waitForSelector('.agent-settings .settings-cards .st-blocks, .settings-body .st-blocks', { state: 'attached', timeout: 15000 }).catch(() => {});
    await settle(page);
    const name = `${W} ${href.replace(/^#\//, '')}`;
    const a = await page.evaluate(wideAudit);
    const subs = await page.$$eval(`.settings-body a[href^="${href}/"]`, (as) => [...new Set(as.map((x) => x.getAttribute('href')))]).catch(() => []);
    for (const s of subs.slice(0, 1)) if (!seen.has(s)) queue.push(s);
    if (a.missing) { ok(false, `${name}: its blocks in one container (.st-blocks)`); await ctx.close(); continue; }
    if (a.blocks >= 3) { ok(a.lefts.length >= 2, `${name}: ${a.blocks} blocks in ${a.lefts.length} columns (${JSON.stringify(a.lefts)})`); flowed += 1; }
    ok(a.widest <= 560, `${name}: no block wider than a column (${a.widest} px)`);
    ok(a.far <= 560, `${name}: every control near its words (${a.far} px${a.farRow ? `, "${a.farRow}"` : ''})`);
    ok(a.gaps.length <= 1, `${name}: the same space between its blocks (${JSON.stringify(a.gaps)})`);
    ok(a.wide <= 0, `${name}: no sideways scrolling (${a.wide})`);
    // Who can see what (4 Dec): no side panel; its table takes the width and opens each answer in place.
    // 13 Dec: the panel shows only after an ⓘ press, so there is no idle panel and no empty third column.
    if (href !== '#/settings/privacy') ok(!a.panel, `${name}: no idle side panel (${JSON.stringify(a.panel)})`);
    ok(errs.length === 0, `${name}: no errors${errs.length ? `: ${errs[0]}` : ''}`);
    await ctx.close();
  }
  ok(flowed >= 8 || !!ONLY, `${W}: pages of three blocks or more flow into columns (${flowed} of ${seen.size})`);
}
await browser.close();
