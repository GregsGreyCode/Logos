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
# Syncthing (retired 6 Dec) kept both versions when a page changed in two places before they synced: the other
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
g() { git -c safe.directory='*' -c core.quotePath=false "$@"; }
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
    """A script's output, line ends as ``\n`` (as ``text=True`` gave). 7 Dec review: the brain's scripts run with
    ``text=False``: ``cut -c`` and ``head -c`` count bytes and may cut an "é" in two, which strict decoding refused
    (a 500)."""
    if isinstance(out, str):
        return out
    return (out or b"").decode(errors="replace").replace("\r\n", "\n").replace("\r", "\n")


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
    return runtime.runner.run(cmd + ["--entrypoint", "sh", HELPER, "-c", script], text=False)


def _exec(runtime: Any, agent: str, script: str, env: Optional[Dict[str, str]] = None) -> Any:
    """Run ``script`` in the agent's reader (started if need be). Values travel as environment
    variables, never spliced into the shell text."""
    env = env or {}
    cmd = ["docker", "exec"]
    for k, v in env.items():
        cmd += ["-e", f"{k}={v}"]
    cmd += [reader(agent), "sh", "-c", "touch /tmp/used 2>/dev/null; " + script]
    p = runtime.runner.run(cmd, text=False)
    if not _gone(p):
        return p
    if not start_reader(runtime, agent):
        if runtime.runner.run(["docker", "volume", "inspect", volume(agent)]).returncode != 0:
            raise BrainError("This agent has no brain yet.")
        return _once(runtime, agent, script, env)
    p = runtime.runner.run(cmd, text=False)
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

# The page, after one line: its time, and who last changed it in the brain's history with when (empty without git).
_READ = r"""s=$(stat -c %Y "/v/$P" 2>/dev/null) || exit 4; [ -L "/v/$P" ] && exit 4
l=$(cd /v && [ -d .git ] && git -c safe.directory='*' log -1 --format='%an%x09%at' -- "$P" 2>/dev/null)
printf '%s\t%s\n' "$s" "$l"; head -c "$N" -- "/v/$P"
"""
# One earlier version of a page, from the brain's history.
_READ_REV = r"""cd /v 2>/dev/null && [ -d .git ] || exit 4
git -c safe.directory='*' show "$REV:$P" 2>/dev/null | head -c "$N"; [ "$(git -c safe.directory='*' cat-file -t "$REV:$P" 2>/dev/null)" = blob ] || exit 4
"""
_HISTORY = r"""cd /v 2>/dev/null && [ -d .git ] || exit 0
git -c safe.directory='*' -c core.quotePath=false log --follow -n 50 --format='C%x09%H%x09%at%x09%an' --numstat -- "$P" 2>/dev/null
exit 0
"""
_REV = re.compile(r"^[0-9a-f]{7,40}$")
MAX_HISTORY = 50

# Pages the agent's own rules and jobs name: they may be changed, never emptied (and, from phase 3, never renamed,
# moved or deleted). Their top folders likewise stay where they are.
KEY_PAGES = ("README.md", "about-me.md", "sharing.md", "lists.md")
KEY_FOLDERS = ("people", "projects", "topics", "inbox", "daily", "files")
AGENT_FOLDERS = ("inbox", "daily")          # the agent's working pages: editable, but it writes there too


def is_key_page(path: str) -> bool:
    return path in KEY_PAGES


def is_key_folder(path: str) -> bool:
    return path.strip("/") in KEY_FOLDERS


def agent_managed(path: str) -> bool:
    return path.split("/", 1)[0] in AGENT_FOLDERS


def version_of(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _last_by(line: str, mtime: int) -> Optional[str]:
    """Who last changed the page: the history's author when the file has not changed since (else unknown)."""
    _, _, who = line.partition("\t")
    who, _, at = who.rpartition("\t")
    if not who or not at.strip().isdigit() or int(at) < mtime - 5:
        return None
    return who.strip()[:80] or None


def read_page(runtime: Any, agent: str, path: str, rev: str = "") -> Dict[str, Any]:
    """A page's text, title, folder, ``modified``, ``version`` (sha256 of the text), ``last_by`` (who last changed
    it, from the history: a person's name or ``agent``), and whether it is a key page or one the agent manages.
    With ``rev``: that earlier version instead (``rev`` set, no ``modified``)."""
    path = safe_path(path)
    if rev:
        if not _REV.match(rev):
            raise PageMissing("There is no such version of this page.")
        p = _exec(runtime, agent, _READ_REV, {"P": path, "REV": rev, "N": str(MAX_PAGE_BYTES)})
        if p.returncode != 0:
            raise PageMissing("There is no such version of this page.")
        text = _text(p.stdout)
        first = next((l[2:] for l in text.splitlines() if l.startswith("# ")), "")
        return {"path": path, "folder": folder_of(path), "title": title_of(path, first), "text": text, "rev": rev,
                "version": version_of(text)}
    p = _exec(runtime, agent, _READ, {"P": path, "N": str(MAX_PAGE_BYTES)})
    if p.returncode == 4:
        raise PageMissing("There is no page there (it may have been moved or deleted).")
    if p.returncode != 0:
        raise BrainError("The brain could not be read.")
    head, _, text = _text(p.stdout).partition("\n")
    stamp = head.split("\t", 1)[0].strip()
    mtime = int(stamp) if stamp.isdigit() else 0
    first = next((l[2:] for l in text.splitlines() if l.startswith("# ")), "")
    return {"path": path, "folder": folder_of(path), "title": title_of(path, first), "text": text,
            "modified": mtime, "version": version_of(text), "last_by": _last_by(head, mtime),
            "key": is_key_page(path), "agent_managed": agent_managed(path)}


def parse_history(out: str) -> List[Dict[str, Any]]:
    """``git log --follow --numstat`` as ``[{rev, when, who, added, removed, path}]``, newest first."""
    items: List[Dict[str, Any]] = []
    for line in out.splitlines():
        if line.startswith("C\t"):
            _, rev, at, who = (line.split("\t", 3) + ["", "", ""])[:4]
            items.append({"rev": rev, "when": int(at) if at.isdigit() else 0, "who": who.strip()[:80],
                          "added": 0, "removed": 0, "path": ""})
        elif items and line.count("\t") >= 2:
            a, r, name = line.split("\t", 2)
            if "=>" in name:                       # a rename: "old => new" or "dir/{old => new}.md"
                m = re.match(r"^(.*)\{(.*) => (.*)\}(.*)$", name)
                name = (m.group(1) + m.group(3) + m.group(4)) if m else name.split(" => ", 1)[-1]
                name = name.replace("//", "/")
            items[-1]["added"] += int(a) if a.isdigit() else 0
            items[-1]["removed"] += int(r) if r.isdigit() else 0
            items[-1]["path"] = items[-1]["path"] or name
    return items[:MAX_HISTORY]


def history(runtime: Any, agent: str, path: str) -> Dict[str, Any]:
    """Who changed the page and when (the last 50 changes in the brain's history)."""
    path = safe_path(path)
    return {"path": path, "changes": parse_history(_run(runtime, agent, _HISTORY, {"P": path}))}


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
#
# A save names the version the person started from (``EXPECT_SHA``, the sha256 of the page they opened). If the
# page is still that version it is replaced in one step (a reader or the sync never sees half a file); if not, the
# script prints the page as it is now (exit 3) and the gateway merges (brain_merge.merge3) and tries again with
# that version. Older screens still send the time they opened it (``EXPECT``): then a changed page is refused.
# Owned by the sandbox user, like every other page.

# While someone has a page open in Logos's editor, a small note in .logos-editing/ says so (the agent's rules tell
# it to leave such a page alone and use the inbox); notes older than a few minutes are cleared on the way.
_MARK = r"""
if [ -n "$MARK" ] && [ -n "$MARK_NAME" ]; then
  m=/v/.logos-editing
  if [ ! -d "$m" ]; then mkdir -p "$m" && printf '*\n' > "$m/.gitignore" && chown 10000:10000 "$m" "$m/.gitignore"; fi
  find "$m" -type f -name '*.txt' -mmin +5 -exec rm -f {} + 2>/dev/null
  if [ "$MARK" = open ]; then
    printf '%s\n' "$MARK_TEXT" > "${m:?}/${MARK_NAME:?}" && chown 10000:10000 "${m:?}/${MARK_NAME:?}"
  else rm -f -- "${m:?}/${MARK_NAME:?}"; fi
fi
"""
# A person's save goes into the brain's history with them as its author, one change per page; their next saves of
# the same page within a few minutes join it (autosave saves often). Skipped quietly when git is busy: the agent's
# hourly brain-commit takes it then, under its own name.
_COMMIT = r"""
if [ -n "$WHO" ] && [ -d /v/.git ]; then
  cd /v || exit 0
  g() { git -c safe.directory='*' -c core.quotePath=false -c user.name="$WHO" -c user.email="$WHO_MAIL" -c commit.gpgsign=false "$@"; }
  i=0; while [ -e .git/index.lock ] && [ $i -lt 15 ]; do sleep 0.2; i=$((i+1)); done
  if [ ! -e .git/index.lock ]; then
    amend=
    if [ "$(g log -1 --format=%an 2>/dev/null)" = "$WHO" ] \
       && [ "$(g diff-tree --root --no-commit-id --name-only -r HEAD 2>/dev/null)" = "$P" ] \
       && [ $(( $(date +%s) - $(g log -1 --format=%at 2>/dev/null || echo 0) )) -lt "$JOIN" ]; then amend=--amend; fi
    g add -- "$P" >/dev/null 2>&1 && g commit -q $amend -m "$MSG" -- "$P" >/dev/null 2>&1 && echo COMMITTED
    find .git ! -user 10000 -exec chown 10000:10000 {} + 2>/dev/null
  fi
fi
"""
_WRITE = r"""
f="/v/$P"
[ -f "$f" ] && [ ! -L "$f" ] || exit 4
if [ -n "$EXPECT_SHA" ]; then
  now=$(sha256sum < "$f" | cut -d' ' -f1)
  if [ "$now" != "$EXPECT_SHA" ]; then
    printf '%s\t%s\n' "$now" "$(stat -c %s "$f")"; head -c "$N" -- "$f"; exit 3
  fi
elif [ -n "$EXPECT" ]; then
  [ "$(stat -c %Y "$f")" = "$EXPECT" ] || exit 3
fi
t="$(dirname "$f")/.logos-edit.$$"
cat > "$t" && chown 10000:10000 "$t" && chmod 0644 "$t" && mv -f "$t" "$f" || exit 1
stat -c %Y "$f"
""" + _MARK + _COMMIT + "exit 0\n"
COMMIT_JOIN_SECONDS = 600
MAX_MERGE_TRIES = 3


class PageChanged(BrainError):
    """The page was changed (by the agent, or on another device) after it was opened."""


class PageConflict(BrainError):
    """The page changed underneath and both sides changed the same lines: ``parts`` says how (brain_merge)."""

    def __init__(self, parts: List[Dict[str, Any]], theirs: str, version: str):
        super().__init__("This page was changed while you were editing it, on the same lines.")
        self.parts, self.theirs, self.version = parts, theirs, version


class KeyPage(BrainError):
    """A key page may be changed, but not emptied."""


def mark_name(path: str) -> str:
    return hashlib.sha1(path.encode()).hexdigest()[:16] + ".txt"


def mark_text(path: str, who: str) -> str:
    return f"{path}  (open in Logos by {who or 'someone'}: leave it alone, use the inbox)"


def check_key_page(path: str, text: str) -> None:
    """A key page (about-me, README, ...) keeps some words: emptying it is refused."""
    if not is_key_page(path):
        return
    words = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if not words:
        raise KeyPage("This is a key page the agent relies on, so it cannot be emptied. Change what it says instead.")


def _who_env(who: str, who_mail: str, path: str) -> List[str]:
    who = " ".join((who or "").split())[:80]
    if not who:
        return []
    return ["-e", f"WHO={who}", "-e", f"WHO_MAIL={who_mail or 'person@logos.local'}",
            "-e", f"MSG=Edited in Logos by {who}: {path}", "-e", f"JOIN={COMMIT_JOIN_SECONDS}"]


def _write_once(runtime: Any, agent: str, path: str, text: str, env: List[str]) -> Any:
    vol = volume(agent)
    if runtime.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
        raise BrainError("This agent has no brain yet.")
    return runtime.runner.run(["docker", "run", "--rm", "-i", "--network", "none", "-v", f"{vol}:/v",
                               "-e", f"P={path}", "-e", f"N={MAX_PAGE_BYTES}", *env,
                               "--entrypoint", "sh", HELPER, "-c", _WRITE], input=text.encode(), text=False)


def _saved(path: str, text: str, out: str, merged: bool = False) -> Dict[str, Any]:
    lines = out.strip().splitlines()
    stamp = lines[0].strip() if lines else ""
    got = {"path": path, "modified": int(stamp) if stamp.isdigit() else 0, "version": version_of(text)}
    if merged:
        got.update(merged=True, text=text)
    got["committed"] = "COMMITTED" in lines
    return got


def write_page(runtime: Any, agent: str, path: str, text: str, expected_modified: int) -> Dict[str, Any]:
    """The old save (screens from before phase 2): replace an existing page with ``text``. Raises
    :class:`PageChanged` if it is no longer the version (by its time) the person was editing."""
    path = safe_path(path)
    if len(text.encode()) > MAX_PAGE_BYTES:
        raise BrainError("That page is too long to save here.")
    if not text.endswith("\n"):
        text += "\n"
    check_key_page(path, text)
    p = _write_once(runtime, agent, path, text, ["-e", f"EXPECT={int(expected_modified)}"])
    forget(agent)
    if p.returncode == 3:
        raise PageChanged("This page was changed while you were editing it. Reload it and try again.")
    if p.returncode == 4:
        raise PageMissing("There is no page there (it may have been moved or deleted).")
    if p.returncode != 0:
        raise BrainError("The page could not be saved.")
    out = _saved(path, text, _text(p.stdout))
    out.pop("committed", None)
    return out


def save_page(runtime: Any, agent: str, path: str, text: str, *, base_text: Optional[str] = None,
              base_version: Optional[str] = None, who: str = "", who_mail: str = "", editing: bool = True) -> Dict[str, Any]:
    """Save a person's edit of an existing page, started from ``base_text`` (the page as they opened it; its
    sha256 is ``base_version``). If the page changed since, the two are merged: a clean merge is saved (the answer
    then has ``merged`` and the merged ``text``); a clash raises :class:`PageConflict` and nothing is written.
    ``who`` (the person's name) becomes the change's author in the brain's history. ``editing``: the page is still
    open in their editor (the "someone is editing" note is renewed)."""
    from gateway import brain_merge
    path = safe_path(path)
    mine = brain_merge.norm(text)
    if len(mine.encode()) > MAX_PAGE_BYTES:
        raise BrainError("That page is too long to save here.")
    check_key_page(path, mine)
    if base_text is None and not base_version:
        raise BrainError("Open the page again before saving.")
    expect = base_version or version_of(base_text or "")
    env = _who_env(who, who_mail, path)
    if editing and who:
        env += ["-e", "MARK=open", "-e", f"MARK_NAME={mark_name(path)}", "-e", f"MARK_TEXT={mark_text(path, who)}"]
    merged = False
    for _ in range(MAX_MERGE_TRIES):
        p = _write_once(runtime, agent, path, mine, ["-e", f"EXPECT_SHA={expect}", *env])
        forget(agent)
        if p.returncode == 0:
            return _saved(path, mine, _text(p.stdout), merged)
        if p.returncode == 4:
            raise PageMissing("There is no page there (it may have been moved or deleted).")
        if p.returncode != 3:
            raise BrainError("The page could not be saved.")
        head, _, now = _text(p.stdout).partition("\n")
        sha, _, size = head.partition("\t")
        if size.strip().isdigit() and int(size) > MAX_PAGE_BYTES:
            raise BrainError("That page is too long to save here.")
        if base_text is None:
            raise PageChanged("This page was changed while you were editing it. Reload it and try again.")
        # 7 Dec review: the version handed out is the sha256 of the text handed out (a CRLF page's file differs)
        if brain_merge.norm(now) == mine:                 # it already says what they wrote
            return {"path": path, "modified": 0, "version": version_of(mine), "committed": False}
        m = brain_merge.merge3(base_text, now, mine)
        if not m["clean"]:
            raise PageConflict(m["parts"], now, version_of(now))
        mine, expect, merged = m["text"], sha.strip(), True
        check_key_page(path, mine)
    raise BrainError("This page keeps changing: try again in a moment.")


def mark_editing(runtime: Any, agent: str, path: str, who: str, open_: bool) -> None:
    """Say (or stop saying) in the brain that ``who`` has ``path`` open in the editor."""
    path = safe_path(path)
    vol = volume(agent)
    if runtime.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
        raise BrainError("This agent has no brain yet.")
    p = runtime.runner.run(["docker", "run", "--rm", "--network", "none", "-v", f"{vol}:/v",
                            "-e", f"MARK={'open' if open_ else 'done'}", "-e", f"MARK_NAME={mark_name(path)}",
                            "-e", f"MARK_TEXT={mark_text(path, who)}", "--entrypoint", "sh", HELPER, "-c",
                            _MARK + "exit 0\n"])
    if p.returncode != 0:
        raise BrainError("The brain could not be written.")


_CREATE = r"""
f="/v/$P"
[ -e "$f" ] && exit 5
d="$(dirname "$f")"
mkdir -p "$d" && chown 10000:10000 "$d"
cat > "$f" && chown 10000:10000 "$f" && chmod 0644 "$f" && stat -c %Y "$f" || exit 1
""" + _COMMIT + "exit 0\n"


def new_page_path(folder: str, title: str) -> str:
    """Where a new page with this title goes: ``<folder>/<Title>.md`` (any folder of the brain, or its top)."""
    title = " ".join((title or "").split())
    name = re.sub(r'[\\/:*?"<>|#^\[\]\x00-\x1f]', "", title).strip(" .")[:80]
    if not name:
        raise BrainError("A new page needs a title.")
    try:
        where = safe_folder(folder)
    except BrainError:
        raise BrainError("That is not a folder in this brain.")
    return safe_path(f"{where}{name}.md")


def create_page(runtime: Any, agent: str, folder: str, title: str, who: str = "", who_mail: str = "") -> Dict[str, Any]:
    """Create a page holding just its title. Refuses if a page of that name exists."""
    path = new_page_path(folder, title)
    vol = volume(agent)
    if runtime.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
        raise BrainError("This agent has no brain yet.")
    p = runtime.runner.run(["docker", "run", "--rm", "-i", "--network", "none", "-v", f"{vol}:/v",
                            "-e", f"P={path}", *_who_env(who, who_mail, path), "--entrypoint", "sh", HELPER, "-c", _CREATE],
                           input=f"# {' '.join(title.split())}\n\n")
    forget(agent)
    if p.returncode == 5:
        raise BrainError("A page with that name already exists.")
    if p.returncode != 0:
        raise BrainError("The page could not be created.")
    out = _text(p.stdout)
    stamp = out.strip().splitlines()[0] if out.strip() else ""
    return {"path": path, "modified": int(stamp) if stamp.isdigit() else 0}


# ── delete, the Deleted list, restore (Brain tabs, phase 1, 13 Dec) ───────────
#
# The brain's own git history is the bin: a delete commits the page as it is (it may hold changes of the agent's
# not yet committed), then removes it in a commit under the person's name; the Deleted list is the history's deletions
# of the last DELETED_DAYS days; a restore writes the page back from the commit before the delete. Nothing new for
# the agent to read, nothing to purge: after the days are over a page is only in the history, as the Vault's are.

DELETED_DAYS = 30
MAX_DELETED = 100
EDITING_FRESH = 180                      # seconds: another person's "editing" note newer than this blocks a delete
VAULT_FOLDER = "files"                   # notes about vault files: the vault digest writes them again


class VaultNote(BrainError):
    """A note about a Vault file: delete the file in the Vault instead."""


class NoHistory(BrainError):
    """A brain without git history cannot restore anything, so nothing is deleted from it."""


class Busy(BrainError):
    """The brain's git was busy for too long: nothing was changed."""


class PageExists(BrainError):
    """A page is at that path again."""


class BeingEdited(BrainError):
    """Another person has the page open in the editor."""

    def __init__(self, who: str):
        super().__init__(f"{who} has this page open in the editor.")
        self.who = who


def is_vault_note(path: str) -> bool:
    return path.split("/", 1)[0] == VAULT_FOLDER and "/" in path


_GITS = r"""
cd /v 2>/dev/null || exit 4
g() { git -c safe.directory='*' -c core.quotePath=false -c user.name="$WHO" -c user.email="$WHO_MAIL" -c commit.gpgsign=false "$@"; }
a() { git -c safe.directory='*' -c core.quotePath=false -c user.name=agent -c user.email=agent@logos.local -c commit.gpgsign=false "$@"; }
"""
_LOCK = r"""
i=0; while [ -e .git/index.lock ] && [ $i -lt 15 ]; do sleep 0.2; i=$((i+1)); done
[ ! -e .git/index.lock ] || exit 7
"""
_DELETE = _GITS + r"""
f="/v/$P"
[ -f "$f" ] && [ ! -L "$f" ] || exit 4
[ -d .git ] || exit 6
""" + _LOCK + r"""
m=".logos-editing/$MARK_NAME"
if [ "$FORCE" != 1 ] && [ -f "$m" ] && [ $(( $(date +%s) - $(stat -c %Y "$m") )) -lt "$FRESH" ]; then
  who=$(sed -n 's/.*open in Logos by \(.*\): leave it alone.*/\1/p' "$m" | head -1)
  if [ -n "$who" ] && [ "$who" != "$WHO" ]; then printf '%s\n' "$who"; exit 8; fi
fi
a add -- "$P" >/dev/null 2>&1
a commit -q -m "Brain update before a delete" -- "$P" >/dev/null 2>&1
last=$(g rev-parse HEAD 2>/dev/null) || exit 1
g rm -q -- "$P" >/dev/null 2>&1 || exit 1
g commit -q -m "$MSG" -- "$P" >/dev/null 2>&1 || { g reset -q HEAD -- "$P" >/dev/null 2>&1; exit 1; }
rm -f -- ".logos-editing/$MARK_NAME"
d=$(dirname "$P")
while [ "$d" != "." ] && [ "$d" != "/" ]; do
  case " $KEEP " in *" $d "*) break;; esac
  rmdir -- "/v/$d" 2>/dev/null || break
  d=$(dirname "$d")
done
top="${P%%/*}"                      # git rm took the empty folders: a key folder stays
case "$P" in */*) case " $KEEP " in *" $top "*) [ -d "/v/$top" ] || { mkdir "/v/$top" && chown 10000:10000 "/v/$top"; };; esac;; esac
find .git ! -user 10000 -exec chown 10000:10000 {} + 2>/dev/null
printf '%s\n%s\n' "$(g rev-parse HEAD)" "$last"
exit 0
"""
_RESTORE = _GITS + r"""
[ -d .git ] || exit 6
git -c safe.directory='*' -c core.quotePath=false diff-tree --no-commit-id --name-status -r "$REV" 2>/dev/null | grep -qxF "$(printf 'D\t%s' "$P")" || exit 4
if [ -e "/v/$P" ] || [ -L "/v/$P" ]; then exit 5; fi
""" + _LOCK + r"""
mkdir -p "$(dirname "/v/$P")" || exit 1
git -c safe.directory='*' show "$REV^:$P" > "/v/$P" 2>/dev/null || { rm -f "/v/$P"; exit 1; }
d="$P"
while [ "$(dirname "$d")" != "." ]; do d=$(dirname "$d"); chown 10000:10000 "/v/$d"; done
chown 10000:10000 "/v/$P" && chmod 0644 "/v/$P"
stat -c %Y "/v/$P"
""" + _COMMIT + "exit 0\n"
_DELETED = r"""cd /v 2>/dev/null && [ -d .git ] || exit 0
git -c safe.directory='*' -c core.quotePath=false log --since="$DAYS days ago" --diff-filter=D --name-only --no-merges \
  --format='C%x09%H%x09%P%x09%at%x09%an' -- '*.md' 2>/dev/null
exit 0
"""
# The first heading of each page as it was before it went: lines of "<parent> <path>" in, "<parent>\t<heading>" out.
_HEADINGS = r"""cd /v 2>/dev/null && [ -d .git ] || exit 0
printf '%s\n' "$LIST" | while IFS="$(printf '\t')" read -r rev path; do
  [ -n "$rev" ] || continue
  printf '%s\t%s\n' "$rev" "$(git -c safe.directory='*' -c core.quotePath=false show "$rev:$path" 2>/dev/null | grep -m1 '^# ' | cut -c3-120)"
done
exit 0
"""


def _write_run(runtime: Any, agent: str, script: str, env: List[str], what: str) -> Any:
    vol = volume(agent)
    if runtime.runner.run(["docker", "volume", "inspect", vol]).returncode != 0:
        raise BrainError("This agent has no brain yet.")
    return runtime.runner.run(["docker", "run", "--rm", "--network", "none", "-v", f"{vol}:/v", *env,
                               "--entrypoint", "sh", HELPER, "-c", script], text=False)


def delete_page(runtime: Any, agent: str, path: str, who: str, who_mail: str = "", force: bool = False) -> Dict[str, Any]:
    """Delete a page: kept in the brain's history, restorable from the Deleted list. Raises :class:`KeyPage`,
    :class:`VaultNote`, :class:`PageMissing`, :class:`NoHistory`, :class:`Busy` and :class:`BeingEdited` (another
    person's editor is open on it, unless ``force``). Returns ``{path, title, rev, last_rev}``: the commit that
    deleted it and the one before, the last version."""
    path = safe_path(path)
    if is_key_page(path):
        raise KeyPage("This is a key page the agent relies on: it cannot be deleted.")
    if is_vault_note(path):
        raise VaultNote("This note belongs to a file in the Vault: delete the file there.")
    who = " ".join((who or "").split())[:80] or "someone"
    page = read_page(runtime, agent, path)                            # (PageMissing when it is not there)
    env = ["-e", f"P={path}", "-e", f"WHO={who}", "-e", f"WHO_MAIL={who_mail or 'person@logos.local'}",
           "-e", f"MSG=Deleted in Logos by {who}: {path}", "-e", f"MARK_NAME={mark_name(path)}",
           "-e", f"FORCE={'1' if force else '0'}", "-e", f"FRESH={EDITING_FRESH}", "-e", f"KEEP={' '.join(KEY_FOLDERS)}"]
    p = _write_run(runtime, agent, _DELETE, env, "delete")
    forget(agent)
    if p.returncode == 4:
        raise PageMissing("There is no page there (it may have been moved or deleted).")
    if p.returncode == 6:
        raise NoHistory("This brain keeps no history, so a page cannot be deleted from it.")
    if p.returncode == 7:
        raise Busy("The brain is busy just now: try again in a moment.")
    if p.returncode == 8:
        raise BeingEdited((_text(p.stdout).strip() or "Someone")[:80])
    revs = [l.strip() for l in _text(p.stdout).splitlines() if l.strip()]
    if p.returncode != 0 or len(revs) < 2 or not all(_REV.match(r) for r in revs[:2]):
        raise BrainError("The page could not be deleted.")
    return {"path": path, "title": page["title"], "rev": revs[0], "last_rev": revs[1]}


def parse_deleted(out: str, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """``git log --diff-filter=D --name-only`` as ``[{path, rev, last_rev, when, who}]``, newest first, a path once
    (its latest deletion)."""
    items: List[Dict[str, Any]] = []
    seen = set()
    cur: Optional[Dict[str, Any]] = None
    for line in out.splitlines():
        if line.startswith("C\t"):
            _, rev, parents, at, who = (line.split("\t", 4) + ["", "", "", ""])[:5]
            first = parents.split(" ")[0] if parents else ""
            cur = {"rev": rev, "last_rev": first, "when": int(at) if at.isdigit() else 0, "who": who.strip()[:80]} \
                if _REV.match(rev) and _REV.match(first) else None
        elif cur and line.strip():
            try:
                path = safe_path(line.strip())
            except BrainError:
                continue
            if path in seen:
                continue
            seen.add(path)
            items.append({"path": path, "folder": folder_of(path), **cur})
    return items[:MAX_DELETED]


def deleted_pages(runtime: Any, agent: str) -> Dict[str, Any]:
    """The pages deleted in the last :data:`DELETED_DAYS` days (by a person here, or by the agent) that are not
    back, newest first, each with the title it had."""
    found = parse_deleted(_run(runtime, agent, _DELETED, {"DAYS": str(DELETED_DAYS)}))
    have = {p["path"] for p in list_index(runtime, agent)["pages"]}
    found = [d for d in found if d["path"] not in have]
    heads: Dict[str, str] = {}
    if found:
        listing = "\n".join(f"{d['last_rev']}\t{d['path']}" for d in found)
        for line in _run(runtime, agent, _HEADINGS, {"LIST": listing}).splitlines():
            rev, _, head = line.partition("\t")
            heads[rev] = head.strip()
    for d in found:
        d["title"] = title_of(d["path"], heads.get(d["last_rev"], ""))
    return {"pages": found}


def restore_page(runtime: Any, agent: str, path: str, rev: str, who: str, who_mail: str = "") -> Dict[str, Any]:
    """Bring back a deleted page as it was just before the commit ``rev`` (which must be a deletion of ``path``).
    Raises :class:`PageMissing` when ``rev`` is not one, :class:`PageExists` when a page is at that path again."""
    path = safe_path(path)
    if not _REV.match(rev or ""):
        raise PageMissing("That page was not deleted.")
    who = " ".join((who or "").split())[:80] or "someone"
    env = ["-e", f"P={path}", "-e", f"REV={rev}", "-e", f"WHO={who}", "-e", f"WHO_MAIL={who_mail or 'person@logos.local'}",
           "-e", f"MSG=Restored in Logos by {who}: {path}", "-e", "JOIN=0"]
    p = _write_run(runtime, agent, _RESTORE, env, "restore")
    forget(agent)
    if p.returncode == 4:
        raise PageMissing("That page was not deleted.")
    if p.returncode == 5:
        raise PageExists("A page is at that name again.")
    if p.returncode == 6:
        raise NoHistory("This brain keeps no history, so nothing can be restored.")
    if p.returncode == 7:
        raise Busy("The brain is busy just now: try again in a moment.")
    if p.returncode != 0:
        raise BrainError("The page could not be restored.")
    lines = [l.strip() for l in _text(p.stdout).splitlines() if l.strip()]
    return {"path": path, "modified": int(lines[0]) if lines and lines[0].isdigit() else 0}
