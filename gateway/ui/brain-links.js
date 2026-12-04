// Links between brain pages (Brain phase 1, 4 Dec): the same rules as the server's backlinks
// (gateway/brain_reader.py, Resolver). [[Page]], [[Page|label]], [[folder/Page]], [[Page#Section]] and
// [text](relative/path.md) find their page by its exact path (relative to the page, else from the top), then
// by file name in the same folder, then anywhere by file name or title, the shortest path winning.

export const folderOf = (path) => (path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '');
const stemOf = (path) => path.slice(path.lastIndexOf('/') + 1).replace(/\.md$/i, '');
const depth = (p) => p.split('/').length;
const shortest = (a, b) => depth(a) - depth(b) || a.length - b.length || (a < b ? -1 : 1);

// a/b/../c -> a/c; null when it climbs out of the brain
function normalise(path) {
  const out = [];
  for (const part of path.split('/')) {
    if (!part || part === '.') continue;
    if (part === '..') { if (!out.length) return null; out.pop(); } else out.push(part);
  }
  return out.join('/');
}

export function resolver(pages) {
  const paths = new Map(), byStem = new Map(), byTitle = new Map();
  const add = (m, k, v) => { if (!m.has(k)) m.set(k, []); m.get(k).push(v); };
  for (const p of pages) {
    paths.set(p.path.toLowerCase(), p.path);
    add(byStem, stemOf(p.path).toLowerCase(), p.path);
    add(byTitle, String(p.title || '').toLowerCase(), p.path);
  }
  for (const m of [byStem, byTitle]) for (const v of m.values()) v.sort(shortest);
  return (kind, target, src) => {
    let t = String(target || '').trim().replace(/\\/g, '/').split('#')[0];
    if (!t) return null;
    const here = folderOf(src);
    const withMd = /\.md$/i.test(t) ? t : `${t}.md`;
    const tries = [];
    if (kind === 'md' || t.includes('/')) {
      tries.push(t.startsWith('/') ? withMd.replace(/^\/+/, '') : normalise(here ? `${here}/${withMd}` : withMd), withMd.replace(/^\/+/, ''));
    } else tries.push(here ? `${here}/${withMd}` : withMd);
    for (const c of tries) if (c && paths.has(c.toLowerCase())) return paths.get(c.toLowerCase());
    const stem = stemOf(withMd).toLowerCase();
    const named = byStem.get(stem) || [];
    const same = named.find((p) => folderOf(p) === here);
    if (same) return same;
    if (named.length) return named[0];
    if (kind === 'wiki' && byTitle.has(t.toLowerCase())) return byTitle.get(t.toLowerCase())[0];
    return null;
  };
}

// A page's text cut into its intro and its sections, at the top heading level the page uses below its title
// (## usually; # when the page uses those for its parts). Headings inside ``` code are not headings.
export function sections(text) {
  const lines = text.split('\n');
  let fence = false;
  const heads = [];
  lines.forEach((l, i) => {
    if (/^\s*```/.test(l)) fence = !fence;
    else if (!fence) { const m = l.match(/^(#{1,6})\s+(.*)$/); if (m) heads.push({ i, level: m[1].length, title: m[2].trim() }); }
  });
  if (!heads.length) return { intro: text, parts: [] };
  const top = Math.min(...heads.map((x) => x.level));
  const cuts = heads.filter((x) => x.level === top);
  return {
    intro: lines.slice(0, cuts[0].i).join('\n'),
    parts: cuts.map((c, n) => ({ title: c.title, level: top,
      body: lines.slice(c.i + 1, n + 1 < cuts.length ? cuts[n + 1].i : lines.length).join('\n') })),
    heads,
  };
}

// How many things a folded section holds: its list items, else its lines of text.
export function itemsIn(body) {
  const lines = body.split('\n').filter((l) => l.trim() && !/^\s*```/.test(l));
  const items = lines.filter((l) => /^\s*([-*+]|\d+[.)])\s+/.test(l)).length;
  return items || lines.length;
}
