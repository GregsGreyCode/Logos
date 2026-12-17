// The Settings search's index (gateway/ui/settings-index.js) has every row of every Settings page (3 Dec: the
// search went one level deep, "That's not right"). The pages are found from the Settings list itself (each agent's own
// page too), drawn at a desktop and a phone with made-up answers, and every row read off them: its title, short line,
// kept lines, ⓘ explanation, section heading, and the row it is under. The check fails when a page has a row the index
// lacks, or the index has a row no page draws. To write the index again after changing a page:
//     WRITE=1 tests/ui/run.sh settings_index
// A row is a setting when its title is written in the code (gateway/ui/*.js or gateway/*.py, as text or a template):
// lines of data (a mailbox's address, a sender, a skill, a time) are not, so they never reach the index. A row only
// some answers draw can be added by hand with "x": 1; it is kept when the index is written again.
import { createRequire } from 'module';
import fs from 'fs';
import path from 'path';
import { fileURLToPath, pathToFileURL } from 'url';
const require = createRequire(import.meta.url);
const { chromium } = require('playwright-core');
const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) process.exitCode = 1; };
const BASE = `http://127.0.0.1:${process.env.PORT || 8779}`;
const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const INDEX = path.join(REPO, 'gateway/ui/settings-index.js');
const browser = await chromium.launch({ executablePath: process.env.CHROME });
const now = Math.floor(Date.now() / 1000);

// ── what the code says: every piece of plain text in it (not comments, nor Python's docstrings) ─────────────────────
const exact = new Set();
const flat = (s) => s.replace(/\\n/g, ' ').replace(/\\(['"`\\])/g, '$1').replace(/\s+/g, ' ').trim();
function texts(src, into, templates = true) {
  const re = /'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`/g;
  for (let m; (m = re.exec(src));) {
    const raw = m[1] ?? m[2] ?? m[3];
    if (m[3] !== undefined && (!templates || raw.includes('${'))) continue;          // a template is made of data
    if (flat(raw)) into.add(flat(raw));
  }
}
const source = (f) => fs.readFileSync(f, 'utf8');
for (const f of fs.readdirSync(path.join(REPO, 'gateway/ui'))) {
  if (f.endsWith('.js') && f !== 'settings-index.js') texts(source(path.join(REPO, 'gateway/ui', f)).replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|\s)\/\/.*$/gm, '$1'), exact);
}
for (const f of fs.readdirSync(path.join(REPO, 'gateway'))) {
  if (f.endsWith('.py')) texts(source(path.join(REPO, 'gateway', f)).replace(/("""|\'\'\')[\s\S]*?\1/g, '').replace(/#.*$/gm, ''), exact, false);
}
// What the made-up answers say (names, addresses, devices): never a setting, even when the code has the same words.
const DATA = new Set();
for (const f of ['tests/ui/serve.py', 'tests/ui/fake-mx.js']) texts(source(path.join(REPO, f)), DATA, false);
const written = (t) => !!t && exact.has(t) && !DATA.has(t);
// A section's heading: the code's own words, not an agent's or a person's name (a group per agent).
const NAMES = new Set();
for (const u of ['/api/v2/agents', '/api/v2/me']) {
  const d = await fetch(`${BASE}${u}`).then((r) => r.json()).catch(() => ({}));
  for (const a of [...(d.agents || []), ...(d.others || []), d]) for (const k of ['display_name', 'name', 'username']) if (a && a[k]) NAMES.add(String(a[k]));
}
const heading = (g) => !!g && exact.has(g) && !NAMES.has(g);
const dropped = new Set();

// ── made-up answers, so every page draws its rows (as tests/ui/checks/settings_consistency.mjs) ──────────────────────
const MAIL = { agent: 'gary', outlook_ready: true, is_admin: true, signin: null, mailboxes: [
  { id: 'aaaa0001', kind: 'outlook', address: 'someone@mail.example', exclude: ['mybank.example'], health: { synced: new Date(Date.now() - 3600e3).toISOString(), error: null } }],
calendar: { agent: 'gary', person: 'gary', value: false, default: false, locked: null, pending: false, apply: { state: 'idle' } } };
const SUMMARY = { samples: 60, learned: 55, speaker: 55, threshold: 0.56, speaker_threshold: 0.52, own: [0.81, 0.93], others: 120, others_top: 0.43,
  tested_others: 0, state: 'learning', progress: { labelled: 23, days: 2, window: 20, hits: 19, rate: 0.95, held: 2, ready: false, missing: ['27 more commands at the speaker'] } };
const SKILLS = { admin: true, agents: [{ name: 'gary', display_name: "Gary's agent", yours: true }],
  skills: [{ agent: 'gary', name: 'bin-day', description: 'Which bin goes out this week.', made: now - 9 * 86400, changed: now - 3 * 86400, used: now - 600, files: 0, readable: true, shared_id: '', library_id: '' }],
  unreadable: [], library: [] };
const QUICK = { household: 'household', enabled: true, house: true, window_s: 120,
  recent: [{ id: 'a1', at: now - 20, phrase: 'turn off the kitchen lights', does: 'kitchen lights off', who: 'sam', agent: 'household', undone: false, can_undo: true }],
  phrases: [{ key: 'dark lounge', phrase: 'make it dark in the lounge', source: 'learned', does: 'lounge lights off', uses: 3, at: now - 3600 }] };
for (const v of [MAIL, SUMMARY, SKILLS, QUICK]) JSON.stringify(v, (k, x) => { if (typeof x === 'string') DATA.add(x); return x; });
async function open(mob) {
  const ctx = await browser.newContext({ viewport: mob ? { width: 412, height: 915 } : { width: 1440, height: 900 }, isMobile: mob, hasTouch: mob });
  const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  const json = (pat, body) => page.route(pat, (r) => (r.request().method() === 'GET' ? r.fulfill({ json: body }) : r.fulfill({ json: { ok: true } })));
  await json('**/api/v2/voiceprint', { on: true, enrolled: true, summary: SUMMARY, seconds: 25, need: 6, admin: true, rules: { samples: 50, days: 3, window: 50, rate: 0.99, off: 0.95 }, prompt: 'Read this aloud.' });
  await json('**/api/v2/voiceprint/people', { people: [{ display_name: 'Sam', state: 'learning', labelled: 4, window: 0, hits: 0 }] });
  await json('**/api/v2/voice-learn', { on: true, available: true, admin: true, clips: [], doing: { week: '2026-W49', turns: 42, misheard: 3, rate: 0.071, wake_misses: 2, kept: 1 }, proposals: [], rules: { days: 90 } });
  await json('**/api/v2/skills?brief=1', { library: 0 });
  await json('**/api/v2/skills', SKILLS);
  await json('**/api/v2/mail', MAIL);
  await json('**/api/v2/quick-commands', QUICK);
  await json('**/api/v2/metrics', { enabled: false });
  return { ctx, page, errs };
}
async function settle(page) {
  await page.waitForLoadState('networkidle', { timeout: 8000 }).catch(() => {});
  await page.waitForFunction(() => !document.querySelector('.settings-body .loading, .agent-settings .loading, .page > .loading'), null, { timeout: 15000 }).catch(() => {});
  await page.waitForTimeout(600);
}

// The pages: the Settings list's own (not People, Models, Advisor, nor About me, a page of the agent's brain; not one
// skill's page, which is that skill's text).
const listed = await (async () => {
  const { ctx, page } = await open(true);
  await page.goto(`${BASE}/#/settings`);
  await page.waitForSelector('.set-index a.set-skills', { timeout: 8000 }).catch(() => {});
  // Each agent's own page opens from the Household page (and from the agent), not from the Settings list. So do Sites
  // and Permissions for whoever manages Logos (the viewer here); a member has them in Settings, and all find them by search.
  const hrefs = [...new Set([...await page.$$eval('.set-index a[href]:not(.set-elsewhere):not(.set-about-me)', (as) => as.map((a) => a.getAttribute('href'))),
    '#/settings/sites', '#/settings/permissions', '#/agents/household/settings', '#/agents/gary/settings'])];
  await ctx.close();
  return hrefs.filter((x) => /^#\/settings\/\w+$/.test(x) || /^#\/agents\/[\w-]+\/settings$/.test(x));
})();
ok(listed.length >= 18 && listed.some((x) => x.startsWith('#/agents/')), `the Settings list leads to every page, each agent's too (${listed.length})`);

// Every row of the page, as it is drawn.
function read() {
  const scope = document.querySelector('.agent-settings') || document.querySelector('.settings-body');
  if (!scope) return null;
  const vis = (e) => !!e && e.getClientRects().length > 0 && !e.closest('[hidden]');
  const txt = (e) => {
    if (!e) return '';
    const c = e.cloneNode(true);
    for (const x of c.querySelectorAll('button, .st-info, .tag, .sr-only, .visually-hidden')) x.remove();
    return c.textContent.replace(/\s+/g, ' ').trim();
  };
  const titleOf = (r) => { const m = r.querySelector(':scope > .st-main'); return txt(m && m.querySelector('.st-title')); };
  const out = [];
  for (const r of scope.querySelectorAll('.st-row')) {
    if (r.closest('.ask-layer, .st-panel, .st-content') || !vis(r)) continue;
    const main = r.querySelector(':scope > .st-main');
    if (!main) continue;
    let under = '';
    if (r.classList.contains('st-sub')) { let x = r.previousElementSibling; while (x && x.classList.contains('st-sub')) x = x.previousElementSibling; under = x ? titleOf(x) : ''; }
    const grp = r.closest('.st-group');
    const head = grp && grp.querySelector(':scope > h2.st-h');
    const more = r.querySelector(':scope > .st-more');
    out.push({ intro: r.classList.contains('st-intro'), t: titleOf(r), u: under, g: txt(head), s: txt(main.querySelector('.st-short')),
      k: [...main.querySelectorAll('.st-keep')].map(txt).join(' '), m: more ? [...more.children].map(txt).filter(Boolean).join(' ') : '' });
  }
  // A line that stays in view over the page itself (privacy, safety), in no row: the page is found by its words too.
  const loose = [...scope.querySelectorAll('.st-keep')].filter((e) => !e.closest('.st-row, .ask-layer, .st-panel, .st-content') && vis(e)).map(txt).filter(Boolean).join(' ');
  if (loose) { const had = out.find((r) => r.intro); if (had) had.k = [had.k, loose].filter(Boolean).join(' '); else out.push({ intro: true, t: '', u: '', g: '', s: '', k: loose, m: '' }); }
  const name = document.querySelector('.agents-title');
  return { rows: out, agent: name ? name.textContent.replace(/: settings$/, '') : '' };
}

const found = new Map();                 // key -> row
const keyOf = (r) => `${r.p}|${r.u || ''}|${r.i ? '' : r.t}`;
for (const [size, mob] of [['desktop', false], ['phone', true]]) {
  for (const href of listed) {
    const { ctx, page, errs } = await open(mob);
    await page.goto(`${BASE}/${href}`);
    await settle(page);
    await page.evaluate(() => document.querySelectorAll('button.st-fold[aria-expanded="false"]').forEach((b) => b.click()));      // rows behind a "More …" fold are in the index too
    await page.waitForTimeout(150);
    const got = await page.evaluate(read);
    const p = href.startsWith('#/agents/') ? 'agent' : href.split('/')[2];
    if (!got) { ok(false, `${size} ${href}: drawn`); await ctx.close(); continue; }
    const fill = (s) => (got.agent && p === 'agent' ? s.split(got.agent).join('{agent}') : s);
    for (const r of got.rows) {
      if (!r.intro && !written(r.t)) { if (exact.has(r.t)) dropped.add(r.t); continue; }     // a line of data, not a setting
      // The short line and the heading only when they are the code's own words (not "2 kept", "Gary's agent · 13 allowed").
      const row = { p, t: r.intro ? '' : fill(r.t), u: fill(r.u), g: heading(r.g) ? r.g : '', s: written(r.s) || r.intro ? fill(r.s) : '', k: fill(r.k), m: fill(r.m), i: r.intro ? 1 : 0 };
      const key = keyOf(row);
      const had = found.get(key);
      if (had) { had.sizes.add(size); for (const f of ['g', 's', 'k', 'm']) if (!had.row[f] && row[f]) had.row[f] = row[f]; } else found.set(key, { row, sizes: new Set([size]) });
    }
    ok(errs.length === 0, `${size} ${href}: no page errors${errs.length ? `: ${errs[0]}` : ''}`);
    await ctx.close();
  }
}
await browser.close();

const fresh = [...found.values()].map(({ row, sizes }) => {
  const out = { p: row.p };
  for (const f of ['t', 'u', 'g', 's', 'k', 'm']) if (row[f]) out[f] = row[f];
  if (row.i) out.i = 1;
  if (sizes.size === 1) out.v = sizes.has('desktop') ? 'd' : 'p';
  return out;
});
const { ROWS } = await import(`${pathToFileURL(INDEX).href}?${Date.now()}`);
const have = new Map(ROWS.map((r) => [keyOf(r), r]));
if (process.env.WRITE) {
  const keep = ROWS.filter((r) => r.x && !found.has(keyOf(r)));
  // A row's capability (c) is set by hand: kept, right after the title as written there.
  const all = [...fresh, ...keep].map((r) => {
    const c = have.get(keyOf(r))?.c;
    if (!c || r.c) return r;
    const { p, t, ...rest } = r;
    return t === undefined ? { p, c, ...rest } : { p, t, c, ...rest };
  });
  fs.writeFileSync(INDEX, `${[
    '// Every row of every Settings page, for the Settings search (settings-search.js). Written from the pages themselves by',
    '// tests/ui/checks/settings_index.mjs (WRITE=1 tests/ui/run.sh settings_index), which fails when a page has a row that',
    '// is not here. p: the page (a Settings page\'s id, or "agent": each agent\'s own page, its name as {agent}), t: the row\'s',
    '// title, u: the row it is under, g: its section\'s heading, s: its short line, k: lines that stay, m: its ⓘ words,',
    '// i: the page\'s own introduction, v: drawn at a desktop (d) or a phone (p) only, x: added by hand (kept when written),',
    '// c: shown only to whoever has that admin capability (set by hand, kept when written).',
    'export const ROWS = [',
    ...all.map((r) => `  ${JSON.stringify(r)},`),
    '];',
  ].join('\n')}\n`);
  console.log(`PASS wrote ${all.length} rows to gateway/ui/settings-index.js`);
} else {
  const missing = fresh.filter((r) => !have.has(keyOf(r))).map(keyOf);
  const stale = ROWS.filter((r) => !r.x && !found.has(keyOf(r))).map(keyOf);
  ok(missing.length === 0, `every row of every page is in the search's index${missing.length ? `; missing (WRITE=1 tests/ui/run.sh settings_index): ${missing.slice(0, 8).join(' ; ')}${missing.length > 8 ? ` (+${missing.length - 8})` : ''}` : ''}`);
  ok(stale.length === 0, `and the index has no row a page no longer draws${stale.length ? `: ${stale.slice(0, 8).join(' ; ')}` : ''}`);
  if (dropped.size) console.log(`(rows left out as made-up data: ${[...dropped].join(' | ')})`);
  ok(fresh.length >= 90, `rows found on the pages: ${fresh.length}`);
}
