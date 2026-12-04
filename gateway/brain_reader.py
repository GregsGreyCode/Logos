"""The dashboard's access to an agent's brain (its markdown vault).

The vault lives in the Docker volume ``logos-brain-<agent>``. Reading goes through one long-lived
helper container per brain, ``logos-brainfs-<agent>`` (no network, the volume read-only), used with
``docker exec``: starting a container costs ~0.9 s, an exec ~0.15 s (Brain phase 1, 4 Dec). The helper
stops by itself after half an hour unused and is started again on the next call. The two writes,
:func:`write_page` and :func:`create_page`, still use a short-lived container with the volume
writable: writes are rare and a read-only reader can never change a page.

The page listing is batched (one ``stat`` and one ``grep`` for all pages, not one per page: 3,000 pages
in a fraction of a second instead of seconds) and kept for a few seconds per brain; "what changed this
week" (git) is a separate call (:func:`list_changes`) that only Home, Notifications and the desktop's
empty page ask for.

Every function blocks (it runs ``docker``); call it with ``asyncio.to_thread``.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
import threading
import time
import urllib.parse
from typing import Any, Dict, Iterable, List, Optional, Tuple

HELPER = "alpine/git:latest"            # has sh, find and git; already used to seed brains
MAX_PAGE_BYTES = 400_000
READER_PREFIX = "logos-brainfs-"
READER_IDLE_SECONDS = 1800              # a reader nobody used for this long stops (and is removed: --rm)
INDEX_SECONDS = 10                      # the page listing is kept this long per brain (dropped on a write from here)
CHANGES_SECONDS = 60                    # this week's changes (git) are kept this long
MAX_BACKLINKS = 50
_SAFE_PATH = re.compile(r"^[^/\x00][^\x00]*\.md$")
# Syncthing keeps both versions when a page changed in two places before they synced: the other
# one as "<name>.sync-conflict-<date>-<time>-<device>.md" next to it.
_CONFLICT = re.compile(r"\.sync-conflict-\d{8}-\d{6}-[A-Z0-9]+(?=\.md$)")

# Hidden files and folders (.git, .trash, .stversions, .obsidian, at any depth) are never listed.
_FIND = "find . -mindepth 1 -name '.*' -prune -o"
_INDEX = rf'''
cd /v 2>/dev/null || exit 0
{_FIND} -type d -print | sed 's/^/F\t/'
{_FIND} -type f -name '*.md' -exec stat -c 'M	%n	%Y	%s' {{}} +
{_FIND} -type f -name '*.md' -exec grep -m1 -H '^# ' {{}} + 2>/dev/null
exit 0
'''
_CHANGES = r'''
cd /v 2>/dev/null || exit 0
g() { git -c safe.directory='*' "$@"; }
log=$(g log --since='7 days ago' --name-only --pretty=format:'C%x09%ct' 2>/dev/null | grep -v '^$')
printf '%s\n' "$log"
# What changed in the last day, for the newest pages of the list: lines added and removed, and the first new
# lines (Home shows them as a short "what was added", not the file's path).
base=$(g rev-list -1 --before='24 hours ago' HEAD 2>/dev/null)
[ -n "$base" ] || base=4b825dc642cb6eb9a060e54bf8d69288fbee4904      # no history that old: compare with an empty brain
printf '%s\n' "$log" | grep '\.md$' | awk '!seen[$0]++' | head -20 | while IFS= read -r f; do
  g diff --numstat "$base" HEAD -- "$f" 2>/dev/null | head -1 | while IFS="$(printf '\t')" read -r a r _; do
    printf 'D\t%s\t%s\t%s\n' "$f" "$a" "$r"
  done
  g diff -U0 "$base" HEAD -- "$f" 2>/dev/null | grep '^+[^+]' | head -12 | cut -c2-200 | tr '\t' ' ' \
    | while read -r l; do printf 'A\t%s\t%s\n' "$f" "$l"; done
done
exit 0
'''
_SEARCH = rf'''
cd /v 2>/dev/null || exit 0
{_FIND} -type f -name '*.md' -exec grep -ilF -- "$Q" {{}} + 2>/dev/null | head -40 | while read -r f; do
  printf '%s\t%s\n' "${{f#./}}" "$(grep -m1 -iF -- "$Q" "$f" | cut -c1-160)"
done
exit 0
'''
# Lines that mention a page by its file name or its title (whose links are then resolved here).
_MENTIONS = rf'''
cd /v 2>/dev/null || exit 0
{_FIND} -type f -name '*.md' -exec grep -HiF -e "$A" -e "$B" {{}} + 2>/dev/null | head -3000 | cut -c1-800
exit 0
'''
# Kept alive while used: each call touches /tmp/used; the helper ends READER_IDLE_SECONDS after the last.
_KEEPALIVE = ('touch /tmp/used; while [ $(( $(date +%s) - $(stat -c %Y /tmp/used) )) -lt "$IDLE" ]; '
              'do sleep 20; done')


class BrainError(Exception):
    """The brain could not be read. ``str()`` is safe to show."""


class PageMissing(BrainError):
    """No page at that path."""


def volume(agent: str) -> str:
    return f"logos-brain-{agent}"


def reader(agent: str) -> str:
    return f"{READER_PREFIX}{agent}"


def safe_path(path: str) -> str:
    """A vault-relative markdown path, or raise. No absolute paths, no ``..``, no hidden folders."""
    path = (path or "").strip()
    parts = path.split("/")
    if (not _SAFE_PATH.match(path) or len(path) > 300
            or any(p in ("", ".", "..") or p.startswith(".") for p in parts)):
        raise BrainError("That is not a page in this brain.")
    return path


def safe_folder(path: str) -> str:
    """A vault-relative folder, written with a trailing ``/`` (``projects/House/``); ``""`` is the brain itself."""
    path = (path or "").strip().strip("/")
    if not path:
        return ""
    parts = path.split("/")
    if (len(path) > 300 or "\x00" in path
            or any(p in ("", ".", "..") or p.startswith(".") for p in parts)):
        raise BrainError("That is not a folder in this brain.")
    return path + "/"


def _text(out: Any) -> str:
    return out if isinstance(out, str) else (out or b"").decode(errors="replace")


# ── the long-lived reader ───────────────────────────────────────────────────

_starting = threading.Lock()


def _gone(p: Any) -> bool:
    """``docker exec`` failed because the reader is not there (not because the script failed)."""
    err = _text(getattr(p, "stderr", "")) + _text(getattr(p, "stdout", ""))
    return p.returncode != 0 and ("No such container" in err or "is not running" in err or "is restarting" in err)


def start_reader(runtime: Any, agent: str) -> bool:
    """Start the agent's reader if it is not running. False when the brain has no volume (never created by
    this: ``docker run -v`` would make an empty one)."""
    run = runtime.runner.run
    with _starting:
        if run(["docker", "volume", "inspect", volume(agent)]).returncode != 0:
            return False
        name = reader(agent)
        up = run(["docker", "ps", "-q", "--filter", f"name=^{name}$"])
        if up.returncode == 0 and _text(up.stdout).strip():
            return True
        run(["docker", "rm", "-f", name])                   # a stopped one left behind
        p = run(["docker", "run", "-d", "--rm", "--name", name, "--network", "none",
                 "--label", "logos.brainfs=1", "--memory", "256m", "--pids-limit", "64",
                 "--security-opt", "no-new-privileges", "-e", f"IDLE={READER_IDLE_SECONDS}",
                 "-v", f"{volume(agent)}:/v:ro", "--entrypoint", "sh", HELPER, "-c", _KEEPALIVE])
        return p.returncode == 0


def stop_reader(runner: Any, agent: str) -> None:
    """Remove the reader (before the brain's volume is deleted: a running reader holds it)."""
    runner.run(["docker", "rm", "-f", reader(agent)])


def _once(runtime: Any, agent: str, script: str, env: Dict[str, str]) -> Any:
    """The old way: a new container for this one call (when the reader cannot be started)."""
    vol = volume(agent)
    if runtime.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
        raise BrainError("This agent has no brain yet.")
    cmd = ["docker", "run", "--rm", "--network", "none", "-v", f"{vol}:/v:ro"]
    for k, v in env.items():
        cmd += ["-e", f"{k}={v}"]
    return runtime.runner.run(cmd + ["--entrypoint", "sh", HELPER, "-c", script])


def _exec(runtime: Any, agent: str, script: str, env: Optional[Dict[str, str]] = None) -> Any:
    """Run ``script`` in the agent's reader (started if need be). Values travel as environment
    variables, never spliced into the shell text."""
    env = env or {}
    cmd = ["docker", "exec"]
    for k, v in env.items():
        cmd += ["-e", f"{k}={v}"]
    cmd += [reader(agent), "sh", "-c", "touch /tmp/used 2>/dev/null; " + script]
    p = runtime.runner.run(cmd)
    if not _gone(p):
        return p
    if not start_reader(runtime, agent):
        if runtime.runner.run(["docker", "volume", "inspect", volume(agent)]).returncode != 0:
            raise BrainError("This agent has no brain yet.")
        return _once(runtime, agent, script, env)
    p = runtime.runner.run(cmd)
    return _once(runtime, agent, script, env) if _gone(p) else p


def _run(runtime: Any, agent: str, script: str, env: Optional[Dict[str, str]] = None) -> str:
    p = _exec(runtime, agent, script, env)
    if p.returncode != 0:
        raise BrainError("The brain could not be read.")
    return _text(p.stdout)


# ── a small cache per brain, dropped on every write made through Logos ─────────

_cache: Dict[Tuple[str, str], Tuple[float, Any]] = {}
_cache_lock = threading.Lock()


def _cached(kind: str, agent: str, ttl: float, fetch):
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get((kind, agent))
        if hit and now - hit[0] < ttl:
            return hit[1]
    value = fetch()
    with _cache_lock:
        _cache[(kind, agent)] = (now, value)
    return value


def forget(agent: str) -> None:
    """A page was written through Logos: the next listing reads the brain again."""
    with _cache_lock:
        for key in [k for k in _cache if k[1] == agent]:
            _cache.pop(key, None)


# ── the listing ─────────────────────────────────────────────────────────────

def title_of(path: str, heading: str = "") -> str:
    return heading.strip() or path.rsplit("/", 1)[-1][:-3]


def folder_of(path: str) -> str:
    """The page's full folder (``projects/House/Kitchen refit``), ``""`` at the top."""
    return path.rsplit("/", 1)[0] if "/" in path else ""


_MD = [(re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?"), ""),          # bullets, numbers, to-do boxes
       (re.compile(r"\[\[([^\]|]+)\|([^\]]+)\]\]"), r"\2"), (re.compile(r"\[\[([^\]]+)\]\]"), r"\1"),
       (re.compile(r"\[([^\]]+)\]\([^)]+\)"), r"\1"), (re.compile(r"[*_`]{1,3}"), ""), (re.compile(r"\s+"), " ")]
_FRONT = re.compile(r"^(?:---+|[A-Za-z_-]+:\s.*|[A-Za-z_-]+:)$")


def plain(line: str) -> str:
    """One line of markdown as plain words: no bullets, links, emphasis or front-matter keys."""
    line = line.strip()
    if not line or _FRONT.match(line):
        return ""
    for pat, to in _MD:
        line = pat.sub(to, line)
    return line.strip()


def summary_of(added: List[str]) -> str:
    """What was added to a page, in a line: its first two lines of text, else a new heading."""
    text = [plain(l) for l in added if not l.lstrip().startswith("#")]
    text = [t for t in text if len(t) > 2]
    if not text:
        heads = [plain(l.lstrip("# ")) for l in added if l.lstrip().startswith("#")]
        return f"New section: {heads[0]}" if heads and heads[0] else ""
    s = text[0] if len(text[0]) >= 60 or len(text) == 1 else f"{text[0]} · {text[1]}"
    return s if len(s) <= 140 else s[:139].rsplit(" ", 1)[0] + "…"


def _hidden(path: str) -> bool:
    return any(p.startswith(".") or p in ("", "..") for p in path.split("/"))


def parse_index(out: str) -> Dict[str, Any]:
    """The index script's output as ``{"pages", "folders", "conflicts", "version"}``. Each page has its full
    folder path, so nested folders can be shown as they are."""
    meta: Dict[str, Tuple[int, int]] = {}
    heads: Dict[str, str] = {}
    folders = set()
    for line in out.splitlines():
        if line.startswith("F\t./"):
            f = line[4:]
            if f and not _hidden(f):
                folders.add(f)
        elif line.startswith("M\t./"):
            _, path, mtime, size = (line.split("\t", 3) + ["", ""])[:4]
            meta[path[2:]] = (int(mtime) if mtime.isdigit() else 0, int(size) if size.strip().isdigit() else 0)
        elif line.startswith("./"):
            # "./<path>:# <title>"; a path may itself hold ":# ", so the first split that names a page wins
            rest, at = line[2:], 0
            while True:
                at = rest.find(":# ", at)
                if at < 0:
                    break
                if rest[:at] in meta:
                    heads.setdefault(rest[:at], rest[at + 3:].strip()[:120])
                    break
                at += 1
    pages, conflicts = [], []
    for path, (mtime, size) in meta.items():
        if _hidden(path) or "\t" in path:
            continue
        if _CONFLICT.search(path):
            conflicts.append({"path": path, "of": _CONFLICT.sub("", path), "modified": mtime})
            continue
        pages.append({"path": path, "folder": folder_of(path), "title": title_of(path, heads.get(path, "")),
                      "modified": mtime, "size": size})
    pages.sort(key=lambda p: p["path"].lower())
    known = {p["path"]: p["title"] for p in pages}
    for c in conflicts:
        c["title"] = known.get(c["of"], title_of(c["of"]))
    for p in pages:                                  # folders that only hold pages deeper down are folders too
        f = p["folder"]
        while f:
            folders.add(f)
            f = folder_of(f)
    out_folders = sorted(folders, key=str.lower)
    digest = hashlib.sha1(json.dumps([pages, out_folders, conflicts], sort_keys=True).encode()).hexdigest()[:20]
    return {"pages": pages, "folders": out_folders, "conflicts": conflicts, "version": digest}


def list_index(runtime: Any, agent: str) -> Dict[str, Any]:
    """Every page (path, full folder, title, modified, size), every folder and the conflict copies,
    with a ``version`` that changes when any of them does (the listing's ETag)."""
    return _cached("index", agent, INDEX_SECONDS, lambda: parse_index(_run(runtime, agent, _INDEX)))


def parse_changes(out: str, titles: Dict[str, str]) -> List[Dict[str, Any]]:
    """The git script's output as this week's changes, newest first, each with a plain-words summary."""
    changes, seen = [], set()
    stamp, sizes, added = 0, {}, {}
    for line in out.splitlines():
        if line.startswith("D\t"):
            _, path, a, r = (line.split("\t", 3) + ["", ""])[:4]
            sizes[path] = (int(a) if a.isdigit() else 0, int(r) if r.isdigit() else 0)
        elif line.startswith("A\t"):
            _, path, text = (line.split("\t", 2) + [""])[:3]
            added.setdefault(path, []).append(text)
        elif line.startswith("C\t"):
            stamp = int(line.split("\t", 1)[1] or 0)
        elif line.endswith(".md") and line not in seen:      # a file named by the commit above
            seen.add(line)
            changes.append({"path": line, "when": stamp})
    return [{**c, "title": titles[c["path"]], "summary": summary_of(added.get(c["path"], [])),
             "added": sizes.get(c["path"], (0, 0))[0], "removed": sizes.get(c["path"], (0, 0))[1]}
            for c in changes if c["path"] in titles][:12]


def list_changes(runtime: Any, agent: str) -> Dict[str, Any]:
    """This week's changes (from git) and the conflict copies: for Home, Notifications and the desktop."""
    def fetch():
        idx = list_index(runtime, agent)
        titles = {p["path"]: p["title"] for p in idx["pages"]}
        return {"changes": parse_changes(_run(runtime, agent, _CHANGES), titles), "conflicts": idx["conflicts"]}
    return _cached("changes", agent, CHANGES_SECONDS, fetch)


# ── reading, searching ───────────────────────────────────────────────────────

_READ = r'''stat -c %Y "/v/$P" 2>/dev/null || exit 4; [ -L "/v/$P" ] && exit 4; head -c "$N" -- "/v/$P"'''


def version_of(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def read_page(runtime: Any, agent: str, path: str) -> Dict[str, Any]:
    path = safe_path(path)
    p = _exec(runtime, agent, _READ, {"P": path, "N": str(MAX_PAGE_BYTES)})
    if p.returncode == 4:
        raise PageMissing("There is no page there (it may have been moved or deleted).")
    if p.returncode != 0:
        raise BrainError("The brain could not be read.")
    stamp, _, text = _text(p.stdout).partition("\n")
    first = next((l[2:] for l in text.splitlines() if l.startswith("# ")), "")
    return {"path": path, "folder": folder_of(path), "title": title_of(path, first), "text": text,
            "modified": int(stamp) if stamp.strip().isdigit() else 0, "version": version_of(text)}


def search(runtime: Any, agent: str, query: str) -> List[Dict[str, str]]:
    """Pages whose words hold ``query`` (case ignored), the first 40, each with the first line that does."""
    query = " ".join((query or "").split())[:80]
    if len(query) < 2:
        return []
    out = _run(runtime, agent, _SEARCH, {"Q": query})
    try:
        titles = {p["path"]: p["title"] for p in list_index(runtime, agent)["pages"]}
    except BrainError:
        titles = {}
    hits = []
    for line in out.splitlines():
        path, _, snippet = line.partition("\t")
        if path.endswith(".md") and not _hidden(path):
            hits.append({"path": path, "folder": folder_of(path), "title": titles.get(path) or title_of(path),
                         "snippet": snippet.strip()})
    return hits


# ── links between pages ──────────────────────────────────────────────────────
# The same rules as the page view (gateway/ui/brain-links.js): [[Page]], [[Page|label]], [[folder/Page]],
# [[Page#Section]] and [text](relative/path.md). A target is found by its exact path (relative to the
# page, else from the top), then by file name in the same folder, then anywhere by file name or
# title (the shortest path wins).

_WIKI = re.compile(r"!?\[\[([^\[\]|#]+)(?:#[^\[\]|]*)?(?:\|[^\[\]]*)?\]\]")
# (a target may hold spaces when it ends in .md, as agents write them: [Quotes](Kitchen refit/Quotes.md))
_MDLINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)<>\n]+?\.md(?:#[^)\s]*)?|[^)\s<>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def links_in(line: str) -> List[Tuple[str, str]]:
    """The page links in a line of markdown: ``[("wiki", "Page"), ("md", "x/Page.md")]``."""
    out = [("wiki", m.group(1).strip()) for m in _WIKI.finditer(line)]
    for m in _MDLINK.finditer(line):
        t = m.group(1)
        if _SCHEME.match(t) or t.startswith("#"):
            continue
        out.append(("md", urllib.parse.unquote(t.split("#", 1)[0])))
    return [(k, t) for k, t in out if t]


class Resolver:
    """Finds the page a link points at, given every page of the brain."""

    def __init__(self, pages: Iterable[Dict[str, Any]]):
        self.paths = {}
        self.by_stem: Dict[str, List[str]] = {}
        self.by_title: Dict[str, List[str]] = {}
        for p in pages:
            path = p["path"]
            self.paths[path.lower()] = path
            self.by_stem.setdefault(path.rsplit("/", 1)[-1][:-3].lower(), []).append(path)
            self.by_title.setdefault(str(p.get("title") or "").lower(), []).append(path)
        for d in (self.by_stem, self.by_title):
            for k in d:
                d[k].sort(key=lambda x: (x.count("/"), len(x), x))

    def resolve(self, kind: str, target: str, src: str) -> Optional[str]:
        t = target.strip().replace("\\", "/")
        if not t:
            return None
        here = folder_of(src)
        with_md = t if t.lower().endswith(".md") else t + ".md"
        tries = []
        if kind == "md" or "/" in t:
            rel = posixpath.normpath(posixpath.join(here, with_md)) if not t.startswith("/") else with_md.lstrip("/")
            tries += [rel, with_md.lstrip("/")]
        else:
            tries += [f"{here}/{with_md}" if here else with_md]
        for c in tries:
            if not c.startswith("..") and c.lower() in self.paths:
                return self.paths[c.lower()]
        stem = with_md.rsplit("/", 1)[-1][:-3].lower()
        same = [p for p in self.by_stem.get(stem, []) if folder_of(p) == here]
        if same:
            return same[0]
        if self.by_stem.get(stem):
            return self.by_stem[stem][0]
        if kind == "wiki" and self.by_title.get(t.lower()):
            return self.by_title[t.lower()][0]
        return None


def _context(line: str) -> str:
    s = line.strip()
    for pat, to in _MD:
        s = pat.sub(to, s)
    s = s.strip()
    return s if len(s) <= 160 else s[:159].rsplit(" ", 1)[0] + "…"


def backlinks(runtime: Any, agent: str, path: str) -> Dict[str, Any]:
    """The pages that link to ``path``, each with the line that does (at most :data:`MAX_BACKLINKS`)."""
    path = safe_path(path)
    pages = list_index(runtime, agent)["pages"]
    titles = {p["path"]: p["title"] for p in pages}
    stem = path.rsplit("/", 1)[-1][:-3]
    out = _run(runtime, agent, _MENTIONS, {"A": stem, "B": titles.get(path) or stem})
    res = Resolver(pages)
    found: Dict[str, str] = {}
    for line in out.splitlines():
        if not line.startswith("./"):
            continue
        rest, at, src = line[2:], 0, None
        while True:                                   # "./<path>:<line>": the first split that names a page
            at = rest.find(":", at)
            if at < 0:
                break
            if rest[:at] in titles:
                src = rest[:at]
                break
            at += 1
        if not src or src == path or src in found:
            continue
        text = rest[at + 1:]
        if any(res.resolve(k, t, src) == path for k, t in links_in(text)):
            found[src] = _context(text)
            if len(found) >= MAX_BACKLINKS:
                break
    links = sorted(({"path": p, "folder": folder_of(p), "title": titles[p], "context": c} for p, c in found.items()),
                   key=lambda b: b["title"].lower())
    return {"path": path, "links": links, "more": len(found) >= MAX_BACKLINKS}


# ── writing (a short-lived container with the volume writable) ───────────────

# Refuse if the page changed since it was opened (exit 3), then replace it in one step so a
# reader or the sync never sees half a file. Owned by the sandbox user, like every other page.
_WRITE = r'''
f="/v/$P"
[ -f "$f" ] && [ ! -L "$f" ] || exit 4
[ "$(stat -c %Y "$f")" = "$EXPECT" ] || exit 3
t="$(dirname "$f")/.logos-edit.$$"
cat > "$t" && chown 10000:10000 "$t" && chmod 0644 "$t" && mv -f "$t" "$f" && stat -c %Y "$f"
'''


class PageChanged(BrainError):
    """The page was changed (by the agent, or on another device) after it was opened."""


def write_page(runtime: Any, agent: str, path: str, text: str, expected_modified: int) -> Dict[str, Any]:
    """Replace an existing page with ``text``. Raises :class:`PageChanged` if it is no longer
    the version the person was editing."""
    path = safe_path(path)
    if len(text.encode()) > MAX_PAGE_BYTES:
        raise BrainError("That page is too long to save here.")
    if not text.endswith("\n"):
        text += "\n"
    vol = volume(agent)
    if runtime.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
        raise BrainError("This agent has no brain yet.")
    p = runtime.runner.run(["docker", "run", "--rm", "-i", "--network", "none", "-v", f"{vol}:/v",
                            "-e", f"P={path}", "-e", f"EXPECT={int(expected_modified)}",
                            "--entrypoint", "sh", HELPER, "-c", _WRITE], input=text)
    forget(agent)
    if p.returncode == 3:
        raise PageChanged("This page was changed while you were editing it. Reload it and try again.")
    if p.returncode != 0:
        raise BrainError("The page could not be saved.")
    out = _text(p.stdout)
    stamp = out.strip().splitlines()[-1] if out.strip() else ""
    return {"path": path, "modified": int(stamp) if stamp.isdigit() else 0, "version": version_of(text)}


NEW_PAGE_FOLDERS = ("projects", "people", "topics")
_CREATE = r'''
f="/v/$P"
[ -e "$f" ] && exit 5
d="$(dirname "$f")"
mkdir -p "$d" && chown 10000:10000 "$d"
cat > "$f" && chown 10000:10000 "$f" && chmod 0644 "$f" && stat -c %Y "$f"
'''


def new_page_path(folder: str, title: str) -> str:
    """Where a new page with this title goes: ``<folder>/<Title>.md``."""
    title = " ".join((title or "").split())
    name = re.sub(r'[\\/:*?"<>|#^\[\]\x00-\x1f]', "", title).strip(" .")[:80]
    if folder not in NEW_PAGE_FOLDERS or not name:
        raise BrainError("A new page needs a title, and goes under projects, people or topics.")
    return safe_path(f"{folder}/{name}.md")


def create_page(runtime: Any, agent: str, folder: str, title: str) -> Dict[str, Any]:
    """Create a page holding just its title. Refuses if a page of that name exists."""
    path = new_page_path(folder, title)
    vol = volume(agent)
    if runtime.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
        raise BrainError("This agent has no brain yet.")
    p = runtime.runner.run(["docker", "run", "--rm", "-i", "--network", "none", "-v", f"{vol}:/v",
                            "-e", f"P={path}", "--entrypoint", "sh", HELPER, "-c", _CREATE],
                           input=f"# {' '.join(title.split())}\n\n")
    forget(agent)
    if p.returncode == 5:
        raise BrainError("A page with that name already exists.")
    if p.returncode != 0:
        raise BrainError("The page could not be created.")
    out = _text(p.stdout)
    stamp = out.strip().splitlines()[-1] if out.strip() else ""
    return {"path": path, "modified": int(stamp) if stamp.isdigit() else 0}
