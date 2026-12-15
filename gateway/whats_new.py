"""What's new (1 Dec): after an update, each person hears what changed from Logos itself, not only from
the household agent's daily post.

On a person's first visit of the day (their morning: ``morning_time``, or ``morning_time_weekend`` on Saturday
and Sunday, when they set one; else notify_prefs.MORNING_DEFAULT, 07:00, in their time zone), if Logos was updated since the version they were
last shown, the dashboard opens a "What's new in Logos" sheet (gateway/ui/whats-new.js): the changes in plain
words, grouped by day, at most :data:`MAX_ITEMS` lines and "and N more". "Got it" marks the running version seen.
Never more than once a day; never on the very first visit (the version is noted silently, no history dump).

Kept with the person's login (``user_settings.ui_prefs``, so it follows them between devices):

- ``whats_new_seen``: ``{"commit": <the version last shown>, "shown": <day last shown>, "visited": <day of the
  last check>}``. A day is the person's own: it starts at their morning.
- ``whats_new``: ``"on"`` (default) or ``"off"``, Settings › Notifications › Show what's new after updates.

Where the lines come from, first found first: for a whole day, the hand-written notes (``gateway/whats_new_notes.md``,
docs/whats-new.md); for one change, its commit message's ``What's new: <plain line>`` (``What's new: -`` hides it);
otherwise the commits between the version seen and the one running (``git log``; a named merge
"Merge X: what it does" is one line, git's own merge wording and a branch name alone are left out and the
branch's commits stand instead). For a whole day already in the household brain's changelog
(``changelog/YYYY-MM.md``, the day's plain-words post, infra/agent-jobs/changelog_book.py) that post's lines are
used instead. Left out: tests, screen checks, docs, CI, test fixtures; and for anyone who does not manage Logos,
what only an admin sees (Updates, Homelab, People, Models, Claude Advisor and the like).

For an admin only (4 Dec), each day also carries ``details``: one per line (or None), the commits behind it as written,
with a link to each (:func:`details_of`); lines written for a whole day (notes, the post) share one, on their last
line, standing for that day's commits (docs/whats-new.md). Nobody else gets ``details`` at all.

``GET /api/v2/whats-new[?tz=Area/City]``      what is new for you, and whether to show it now
``POST /api/v2/whats-new/shown``              the sheet opened (no second one today)
``POST /api/v2/whats-new/seen {commit}``      Got it: the version shown is seen
``GET /api/v2/whats-new/history[?day=YYYY-MM-DD][&since=<commit>]``  Settings › What's new: ``calendar``, how much
                                              changed on each day of the last :data:`HISTORY_WEEKS` weeks (the page
                                              draws them as a calendar of squares, darker for a busier day), and
                                              ``groups``, one day's lines: ``day``'s, else the newest day's; with
                                              ``since`` (after tapping Update) also ``fresh``: what is new since it
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple
from zoneinfo import ZoneInfo

from aiohttp import web

from gateway.auth import rbac

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parent.parent
NOTES = Path(__file__).resolve().parent / "whats_new_notes.md"
STATE_KEY = "whats_new_seen"
PREF = "whats_new"
MAX_ITEMS = 12
HISTORY_WEEKS = 53                 # Settings › What's new: a year of weeks, Monday to Sunday, the last one this week
MAX_COMMITS = 600                  # after an update: far more than anyone is behind; a very old version is cut short, not slow
HISTORY_COMMITS = 8000             # the year's calendar: one git log, a fraction of a second, remembered per version
MAX_LINE = 160
POSTS_CACHE_S = 600
_SHA = re.compile(r"^[0-9a-f]{7,40}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ── the words ────────────────────────────────────────────────────────────

def _clean_title() -> Callable[[str], str]:
    from gateway.updates import clean_title
    return clean_title


#: git's own merge wording, a branch merged by name alone ("Merge ov-energy (1 Dec)"), a merge of the branch into itself
GIT_MERGE = re.compile(r"^Merge (branch|remote-tracking branch|tag|commit|origin/|[\w./-]+ into )|^Merge [\w./-]+( \([^)]*\))?$", re.I)
NAMED_MERGE = re.compile(r"^Merge (?!pull request)(?P<what>[^:]{1,80}):\s*(?P<detail>.+)$")
PULL_MERGE = re.compile(r"^Merge pull request #\d+ from \S+$")
STORY = re.compile(r"^(?:[A-Z]{1,3}\d+(?:\.\d+)*[a-z]?)(?:\s+|:\s*)(?=\S)")     # F52, S3.6, C6:, W2:
NOISE = re.compile(r"^(?:screen checks?|tests?|test fixtures?|fixtures?|docs?|readme|ci|lint|typos?|evals?|spec|backlog|wip|chore|style|build|test|refactor)\b\s*[:(]"
                   r"|^(?:docs|test|tests|ci|chore|style|build|refactor)(?:\([^)]*\))?!?:"
                   r"|\b(?:scrub(?:bed)?|fixtures?|flaky|screen checks?)\b", re.I)
#: What only whoever manages Logos sees: their screens (Updates, People, Models, Claude Advisor, Metrics,
#: Households), the homelab, how Logos is deployed and run.
ADMIN = re.compile(r"^(?:updates?\b|update card|homelab|people\b|models?\b|model server|advisor|claude advisor|metrics|deploy|rollback|going back|"
                   r"doctor|logos doctor|changelog|backlog|households\b|sandbox|llama-swap|logos-\w+|scripts?/)"
                   r"|\bhomelab\b|\badvisor\b|\bupdates screen\b|\blogos-(?:deploy|doctor|backlog|changelog)\b|\bllama-swap\b|\bprometheus\b"
                   r"|settings › (?:updates|people|models|advisor|metrics|households)", re.I)
NOISE_PATHS = re.compile(r"^(?:tests?/|docs/|evals/|\.github/|.*\.md$|CONTRIBUTING|LICENSE|SECURITY)")
ADMIN_PATHS = re.compile(r"^(?:scripts/|gateway/(?:updates|people(?:_api)?|models_catalogue|advisor_\w+|homelab_gate|rollback_guard|metrics|"
                         r"model_server\w*|local_models|households(?:_api)?)\.py$|gateway/ui/(?:updates|people|models|advisor|households)\.js$)")
_CODE_PAREN = re.compile(r"\s*\((?:#\d+|[^()]*(?:[_/]|\.py|\.js|#/|\b[A-Z]{1,3}\d+(?:\.\d+)?\b)[^()]*)\)")


def clean(subject: str) -> str:
    """A commit subject as one plain line: no story code, no "(read_page)" or "(#12)", the daily list's words."""
    t = _clean_title()(str(subject or "").strip())
    t = STORY.sub("", t)
    t = _CODE_PAREN.sub("", t).strip().rstrip(".;,")
    if t.startswith("Undo: "):
        t = "Taken back: " + t[len("Undo: "):]
    t = t[:1].upper() + t[1:]
    return t if len(t) <= MAX_LINE else t[:MAX_LINE - 1].rstrip() + "…"


def is_noise(subject: str, files: Iterable[str] = ()) -> bool:
    """Tests, screen checks, docs, CI, fixtures: nothing a person would notice."""
    files = [f for f in files if f]
    s = str(subject or "")
    return bool(NOISE.search(s)) or (bool(files) and all(NOISE_PATHS.match(f) for f in files))


def admin_only(text: str, files: Iterable[str] = ()) -> bool:
    files = [f for f in files if f]
    return bool(ADMIN.search(str(text or ""))) or (bool(files) and all(ADMIN_PATHS.match(f) or NOISE_PATHS.match(f) for f in files)
                                                   and any(ADMIN_PATHS.match(f) for f in files))


# ── git ──────────────────────────────────────────────────────────────────

def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, text=True, capture_output=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "git failed").strip()[:200])
    return r.stdout


def running_commit(repo: Path = REPO) -> str:
    try:
        return _git(repo, "rev-parse", "HEAD").strip()
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return ""


def known(repo: Path, commit: str) -> Optional[str]:
    """The full id of ``commit`` when this repository has it, else None."""
    if not _SHA.match(str(commit or "")):
        return None
    try:
        return _git(repo, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}").strip() or None
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None


_SEP, _END = "\x1f", "\x1e"


def _log(repo: Path, *args: str, limit: int = MAX_COMMITS) -> List[Dict[str, Any]]:
    """[{sha, parents, ts, subject, body, files}] for ``git log <args>``, the newest ``limit`` at most."""
    out = _git(repo, "log", f"--format={_END}%H{_SEP}%P{_SEP}%ct{_SEP}%s{_SEP}%b{_SEP}", "--name-only", f"--max-count={limit}", *args)
    rows = []
    for chunk in out.split(_END)[1:]:
        parts = chunk.split(_SEP)
        if len(parts) < 6:
            continue
        sha, parents, ts, subject, body, files = parts[:6]
        rows.append({"sha": sha, "parents": parents.split(), "ts": int(ts or 0), "subject": subject, "body": body.strip(),
                     "files": [f for f in files.strip().splitlines() if f.strip()]})
    return rows


#: A commit's own plain line for What's new, in its message: ``What's new: <line>`` (``-`` or ``none``: not shown),
#: ``[admin]`` at its end for what only whoever manages Logos sees.
TRAILER = re.compile(r"^\s*What(?:'|’)?s new:\s*(.*?)\s*$", re.I | re.M)
_ADMIN_MARK = re.compile(r"\s*\[admin\]\s*$", re.I)


def own_line(body: str) -> Optional[Tuple[str, bool]]:
    """(line, admin) from a commit message's ``What's new:`` line; ("", False) to hide the commit; None when it has none."""
    m = TRAILER.search(str(body or ""))
    if not m:
        return None
    line = m.group(1).strip()
    if line.lower() in ("", "-", "none", "nothing"):
        return "", False
    admin = bool(_ADMIN_MARK.search(line))
    line = _ADMIN_MARK.sub("", line).strip()
    return (line if len(line) <= MAX_LINE else line[:MAX_LINE - 1].rstrip() + "…"), admin


def _item(sha: str, ts: int, subject: str, files: List[str] = (), body: str = "", raw: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """One change as a person would read it, or None for noise. ``subject`` keeps the commit's own title as written
    (``raw`` when the plain words came from elsewhere, a pull request's body): the admin's Details."""
    own = own_line(body)
    raw = subject if raw is None else raw
    if own is not None:
        return {"sha": sha, "ts": ts, "title": own[0], "admin": own[1], "subject": raw} if own[0] else None
    title = clean(subject)
    if not title or is_noise(subject, files) or is_noise(title):
        return None
    return {"sha": sha, "ts": ts, "title": title, "admin": admin_only(subject, files) or admin_only(title), "subject": raw}


def changes_between(seen: str, running: str, repo: Path = REPO, limit: int = MAX_COMMITS) -> List[Dict[str, Any]]:
    """What ``running`` has that ``seen`` has not, as {sha, ts, title, admin}, newest first. Each change takes the time
    it reached the main line (a branch's commits, the time of its merge). Noise is left out here."""
    out: List[Optional[Dict[str, Any]]] = []
    for c in _log(repo, "--first-parent", f"{seen}..{running}", limit=limit):
        if len(c["parents"]) < 2:
            out.append(_item(c["sha"], c["ts"], c["subject"], c["files"], c["body"]))
            continue
        if PULL_MERGE.match(c["subject"]) and c["body"]:          # a pull request: its title, the body's first line
            out.append(_item(c["sha"], c["ts"], c["body"].splitlines()[0], raw=c["subject"]))
            continue
        named = NAMED_MERGE.match(c["subject"])
        if named and not GIT_MERGE.match(c["subject"]):
            out.append(_item(c["sha"], c["ts"], f"{named.group('what')}: {named.group('detail')}", body=c["body"], raw=c["subject"]))
            continue
        # A branch merged under its name alone (or git's words): its own commits, at the time of the merge.
        for b in _log(repo, "--no-merges", c["parents"][1], f"^{c['parents'][0]}", f"^{seen}"):
            out.append(_item(b["sha"], c["ts"], b["subject"], b["files"], b["body"]))
    return [c for c in out if c]


def base_before(running: str, before_ts: float, repo: Path = REPO) -> Optional[str]:
    """The main line's last commit before ``before_ts`` (the start of the history page), or None (all of it is newer)."""
    try:
        return _git(repo, "rev-list", "-1", "--first-parent", f"--before={int(before_ts)}", running).strip() or None
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None


# ── the changelog's day posts ────────────────────────────────────────────

_PART = re.compile(r"^\s*\**\s*(Logos|Homelab)\s*\**\s*:?\s*$", re.I)
_BULLET = re.compile(r"^\s*[-*•]\s+(.*\S)\s*$")
_NOT_LIVE = re.compile(r"\s*\((?:not live yet|live)\)\s*$", re.I)


def post_lines(text: str, admin: bool) -> List[str]:
    """A day's changelog post as lines: the Logos part (lines before any part name count as Logos); the Homelab
    part only for an admin. "(not live yet)" goes: a whole day before the running version's is live."""
    part, out = "logos", []
    for raw in str(text or "").splitlines():
        m = _PART.match(raw)
        if m:
            part = m.group(1).lower()
            continue
        b = _BULLET.match(raw)
        if not b or (part == "homelab" and not admin):
            continue
        line = _NOT_LIVE.sub("", b.group(1)).strip()
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        if not line or is_noise(line) or (not admin and admin_only(line)):
            continue
        out.append(line if len(line) <= MAX_LINE else line[:MAX_LINE - 1].rstrip() + "…")
    return out


# ── the hand-written notes ───────────────────────────────────────────────

_NOTE_DAY = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})\b")


def parse_notes(text: str) -> Dict[dt.date, List[Tuple[str, bool]]]:
    """``## YYYY-MM-DD`` then ``- a plain line`` (``[admin]`` at its end: only for whoever manages Logos) ->
    {day: [(line, admin)]}. Anything else (the file's own notes, blank lines) is left alone."""
    out: Dict[dt.date, List[Tuple[str, bool]]] = {}
    day: Optional[dt.date] = None
    for raw in str(text or "").splitlines():
        m = _NOTE_DAY.match(raw)
        if m:
            try:
                day = dt.date.fromisoformat(m.group(1))
            except ValueError:
                day = None
            if day:
                out.setdefault(day, [])
            continue
        if raw.startswith("#"):
            day = None
            continue
        b = _BULLET.match(raw)
        if day and b:
            line = b.group(1).strip()
            admin = bool(_ADMIN_MARK.search(line))
            line = _ADMIN_MARK.sub("", line).strip()
            if line:
                out[day].append((line if len(line) <= MAX_LINE else line[:MAX_LINE - 1].rstrip() + "…", admin))
    return {d: v for d, v in out.items() if v}


_notes_cache: Dict[str, Any] = {}


def read_notes(path: Path = NOTES) -> Tuple[Dict[dt.date, List[Tuple[str, bool]]], float]:
    """The notes, and when they were last written (the last commit that changed the file; its time on disk when it is
    not committed yet). A day's notes stand for that day's changes up to then; changes after it still show."""
    try:
        st = path.stat()
    except OSError:
        return {}, 0.0
    key = (str(path), st.st_mtime, st.st_size)
    if _notes_cache.get("key") != key:
        try:
            out = subprocess.run(["git", "log", "-1", "--format=%ct", "--", path.name], cwd=path.parent, text=True,
                                 capture_output=True, timeout=10).stdout.strip()
            written = float(out) if out else 0.0
            dirty = subprocess.run(["git", "status", "--porcelain", "--", path.name], cwd=path.parent, text=True,
                                   capture_output=True, timeout=10).stdout.strip()
            if not written or dirty:
                written = max(written, st.st_mtime)
        except (OSError, subprocess.SubprocessError, ValueError):
            written = st.st_mtime
        try:
            notes = parse_notes(path.read_text(encoding="utf-8"))
        except OSError:
            notes = {}
        _notes_cache.update(key=key, value=(notes, written))
    return _notes_cache["value"]


# ── days ─────────────────────────────────────────────────────────────────

def zone(name: Optional[str]) -> Optional[ZoneInfo]:
    try:
        return ZoneInfo(str(name)) if name else None
    except Exception:
        return None


def morning_of(prefs: Mapping[str, Any], day: dt.date) -> Tuple[int, int]:
    """When the person's day starts on ``day``: their morning (the weekend's on Saturday and Sunday) when they
    set one, else the one default Settings shows (notify_prefs.MORNING_DEFAULT, 07:00; it was 05:00 here until 4 Dec)."""
    from gateway.notify_prefs import morning_on
    hh, mm = morning_on(prefs, day).split(":")
    return int(hh), int(mm)


def their_day(now: float, tz: dt.tzinfo, prefs: Mapping[str, Any]) -> dt.date:
    """The person's day at ``now``: it begins at their morning, so 02:00 still belongs to yesterday."""
    local = dt.datetime.fromtimestamp(now, tz)
    hh, mm = morning_of(prefs, local.date())
    return local.date() if (local.hour, local.minute) >= (hh, mm) else local.date() - dt.timedelta(days=1)


def day_label(day: dt.date, today: dt.date) -> str:
    if day == today:
        return "Today"
    if day == today - dt.timedelta(days=1):
        return "Yesterday"
    return f"{day:%A} {day.day} {day:%B}" + (f" {day.year}" if day.year != today.year else "")


TOPIC_LINE = 120                   # several changes to one thing are joined while the line stays this short


def _same_topic(lines: List[str]) -> List[str]:
    """Several changes to one thing on one day ("Calendar: a", "Calendar: b") as one line: "Calendar: a; b", or, when
    that would be long, the newest with "and N more changes"."""
    return [line for line, _c in _same_topic_with([(line, []) for line in lines])]


def _same_topic_with(entries: List[Tuple[str, List[Dict[str, Any]]]]) -> List[Tuple[str, List[Dict[str, Any]]]]:
    """:func:`_same_topic`, keeping for each line the changes it stands for (all of them: a joined line, those counted
    in "and N more", a line said twice)."""
    out: List[List[Any]] = []                        # [line, changes left out, changes behind it]
    topics: Dict[str, int] = {}
    for line, changes in entries:
        topic, sep, rest = line.partition(": ")
        if sep and len(topic) <= 30 and topic in topics:
            i = topics[topic]
            joined = f"{out[i][0]}; {rest[:1].lower()}{rest[1:]}"
            if len(joined) <= TOPIC_LINE and not out[i][1]:
                out[i][0] = joined
            else:
                out[i][1] += 1
            out[i][2] += changes
            continue
        if sep and len(topic) <= 30:
            topics[topic] = len(out)
        same = next((o for o in out if o[0] == line), None)
        if same is not None:
            same[2] += changes
        else:
            out.append([line, 0, list(changes)])
    return [(line if not n else f"{line}, and {n} more change{'' if n == 1 else 's'}", cs) for line, n, cs in out]


# ── Details, for whoever manages Logos ───────────────────────────────────

_commit_url: Dict[str, str] = {}
_GITHUB = re.compile(r"^(?:https?://(?:[^@/]+@)?github\.com/|ssh://git@github\.com/|git@github\.com:)([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")


def _origin_url(repo: Path = REPO) -> str:
    try:
        return _git(repo, "remote", "get-url", "origin").strip()
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return ""


def commit_url_template(repo: Path = REPO) -> str:
    """Where a commit can be read, ``{sha}`` standing for its id: ``LOGOS_COMMIT_URL`` when set (any host), else this
    repository's own GitHub remote (``origin``, https or ssh; anything before an ``@`` in it is never kept), else ""
    (titles and ids without links)."""
    import os
    env = os.environ.get("LOGOS_COMMIT_URL", "").strip()
    if env and "{sha}" in env and env.startswith(("https://", "http://")):
        return env
    if "origin" not in _commit_url:
        m = _GITHUB.match(_origin_url(repo))
        _commit_url["origin"] = f"https://github.com/{m.group(1)}/{m.group(2)}/commit/{{sha}}" if m else ""
    return _commit_url["origin"]


def details_of(changes: Iterable[Dict[str, Any]]) -> List[Dict[str, str]]:
    """The commits behind a line, as they were written: [{sha (short), title, url}], newest first, each once."""
    tpl, out, had = commit_url_template(), [], set()
    for c in sorted(changes, key=lambda c: -c.get("ts", 0)):
        sha = str(c.get("sha") or "")
        if not _SHA.match(sha) or sha in had:
            continue
        had.add(sha)
        out.append({"sha": sha[:7], "title": str(c.get("subject") or c.get("title") or ""),
                    "url": tpl.replace("{sha}", sha) if tpl else ""})
    return out


def group_days(changes: List[Dict[str, Any]], posts: Mapping[dt.date, str], tz: dt.tzinfo, admin: bool, today: dt.date,
               running_ts: float, seen_ts: float = 0.0, notes: Optional[Mapping[dt.date, List[Tuple[str, bool]]]] = None,
               notes_ts: float = 0.0) -> List[Dict[str, Any]]:
    """[{day, label, items, count}] newest day first (``count``: how many changes the day had, for the calendar's
    shade: its commits this person may see, else its lines). When none of a day was seen already: its hand-written notes when there
    are some (and the day's changes made after the notes were written), else its changelog post's lines when the day is
    over before the running version's (so all of it is here); else the commits'."""
    notes = notes or {}
    by_day: Dict[dt.date, List[Dict[str, Any]]] = {}
    for c in sorted(changes, key=lambda c: -c["ts"]):
        day = dt.datetime.fromtimestamp(c["ts"], tz).date()
        got = by_day.setdefault(day, [])
        if not (c.get("admin") and not admin):
            got.append(c)
    running_day = dt.datetime.fromtimestamp(running_ts, tz).date() if running_ts else today
    seen_day = dt.datetime.fromtimestamp(seen_ts, tz).date() if seen_ts else None
    out = []
    for day in sorted(by_day, reverse=True):
        whole = seen_day is None or seen_day < day
        cs = by_day[day]
        own = [(c["title"], [c]) for c in cs if c["title"]]
        block: List[str] = []                 # lines written for the whole day (notes, the post): one Details for them all
        block_of: List[Dict[str, Any]] = []
        from_post = post_lines(posts[day], admin) if day in posts and day < running_day and whole else []
        if day in notes and whole:
            block = [n for n, adm in notes[day] if admin or not adm]
            block_of = [c for c in cs if c["ts"] <= notes_ts]
            entries = _same_topic_with([(t, x) for t, x in own if x[0]["ts"] > notes_ts])
        elif from_post:
            block, block_of, entries = from_post, cs, []
        else:
            entries = _same_topic_with(own)
        lines = block + [t for t, _x in entries]
        if not lines:
            continue
        g: Dict[str, Any] = {"day": day.isoformat(), "label": day_label(day, today), "items": lines,
                             "count": len({c["sha"] for c in cs if c.get("sha")}) or len(lines)}
        if admin:                             # never for anyone else: not in the answer at all
            det: List[Optional[Dict[str, Any]]] = [None] * len(block)
            if block and details_of(block_of):
                det[-1] = {"covers": len(block), "commits": details_of(block_of)}
            for _t, x in entries:
                d = details_of(x)
                det.append({"covers": 1, "commits": d} if d else None)
            g["details"] = det
        out.append(g)
    return out


def cap(groups: List[Dict[str, Any]], limit: int = MAX_ITEMS) -> Tuple[List[Dict[str, Any]], int]:
    """At most ``limit`` lines, newest first, and how many more there were."""
    out, left, more = [], limit, 0
    for g in groups:
        take = g["items"][:max(0, left)]
        more += len(g["items"]) - len(take)
        left -= len(take)
        if take:
            out.append({**g, "items": take, **({"details": g["details"][:len(take)]} if "details" in g else {})})
    return out, more


# ── the person's record ──────────────────────────────────────────────────

def state_of(raw: Mapping[str, Any]) -> Dict[str, str]:
    s = raw.get(STATE_KEY) if isinstance(raw.get(STATE_KEY), dict) else {}
    commit = s.get("commit") if isinstance(s.get("commit"), str) and _SHA.match(s.get("commit")) else ""
    day = lambda k: s.get(k) if isinstance(s.get(k), str) and _DAY.match(s.get(k)) else ""
    return {"commit": commit, "shown": day("shown"), "visited": day("visited")}


def valid_state(value: Any) -> bool:
    """For dashboard_api._pref_ok: kept by PUT /api/v2/me/prefs like any other option."""
    return (isinstance(value, dict) and set(value) <= {"commit", "shown", "visited"}
            and all(isinstance(v, str) and (v == "" or (_SHA.match(v) if k == "commit" else _DAY.match(v))) for k, v in value.items()))


def enabled(raw: Mapping[str, Any]) -> bool:
    return raw.get(PREF) != "off"


def decide(raw: Mapping[str, Any], running: str, day: dt.date, groups: Optional[List[Dict[str, Any]]]) -> Tuple[bool, Optional[Dict[str, str]]]:
    """(show now?, the record to keep, or None to leave it). ``groups`` None: the version seen is unknown here.

    - First visit ever (nothing seen): note the running version, show nothing.
    - Already shown today, or already looked today with nothing to show: nothing more today.
    - Otherwise: show when there is something new and it is switched on. Showing is marked by the page
      (``/shown``) when it opens, so a sheet that never got its turn (the page closed first) comes back."""
    st = state_of(raw)
    today = day.isoformat()
    if not st["commit"] or groups is None:
        return False, {**st, "commit": running, "visited": today}
    if st["shown"] == today or st["visited"] == today:
        return False, None
    if groups and enabled(raw):
        return True, None
    return False, {**st, "visited": today}


# ── the endpoints ────────────────────────────────────────────────────────

def _raw(user_id: str) -> Dict[str, Any]:
    from gateway import dashboard_api
    return dashboard_api._raw_ui(user_id)


def _keep(user_id: str, st: Mapping[str, str]) -> None:
    from gateway import dashboard_api
    raw = dashboard_api._raw_ui(user_id)
    raw[STATE_KEY] = {k: v for k, v in st.items() if k in ("commit", "shown", "visited")}
    dashboard_api.auth_db.update_user_settings(user_id, ui_prefs=json.dumps(raw, sort_keys=True))


async def _where(request: web.Request, username: str) -> Tuple[dt.tzinfo, Optional[str], Any]:
    """The person's time zone (the browser's ``tz``, else their own agent's, else UTC), the household agent (whose
    brain keeps the changelog) and the agent runtime."""
    from gateway import agent_chat, dashboard_api, home
    tz = zone(request.query.get("tz"))
    household, runtime = None, agent_chat.runtime_of(request.app.get("sandbox_backend"))
    try:
        agents = await dashboard_api._visible_agents(request, username)
    except Exception:
        agents = {}
    for name, info in sorted(agents.items()):
        if (info.get("definition") or {}).get("role") == "household":
            household = name
    if tz is None and agents:
        own = home.own_agent(agents, username)
        tz = zone(((agents.get(own) or {}).get("definition") or {}).get("timezone")) if own else None
    return tz or ZoneInfo("UTC"), household, runtime


def read_posts(app: Any, runtime: Any, agent: Optional[str], months: Iterable[str]) -> Dict[dt.date, str]:
    """Blocking: {day: post} from the household brain's changelog month files (``YYYY-MM``), remembered ten minutes.
    Nothing when there is no brain to read: the commits' own lines stand."""
    if runtime is None or not agent:
        return {}
    from gateway import brain_reader
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("changelog_book", REPO / "infra" / "agent-jobs" / "changelog_book.py")
        book = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(book)
    except Exception:                                    # pragma: no cover - the file is in the repo
        return {}
    cache = app.setdefault("whats_new_posts", {})
    out: Dict[dt.date, str] = {}
    for key in sorted(set(months)):
        hit = cache.get((agent, key))
        if hit and time.time() - hit[0] < POSTS_CACHE_S:
            out.update(hit[1])
            continue
        try:
            days = book.parse(brain_reader.read_page(runtime, agent, f"changelog/{key}.md").get("text") or "")
        except Exception:
            days = {}
        cache[(agent, key)] = (time.time(), days)
        out.update(days)
    return out


def _months(first: dt.date, last: dt.date) -> List[str]:
    out, d = [], first.replace(day=1)
    while d <= last:
        out.append(f"{d:%Y-%m}")
        d = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return out


def _commit_ts(commit: str) -> float:
    try:
        return float(_git(REPO, "log", "-1", "--format=%ct", commit).strip() or 0)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return 0.0


def _changes_cached(app: Any, seen: str, running: str) -> List[Dict[str, Any]]:
    cache = app.setdefault("whats_new_changes", {})
    key = (seen, running)
    if key not in cache:
        if len(cache) > 50:
            cache.clear()
        cache[key] = changes_between(seen, running)
    return cache[key]


def build(app: Any, runtime: Any, household: Optional[str], seen: str, running: str, tz: dt.tzinfo, admin: bool,
          now: float) -> Optional[List[Dict[str, Any]]]:
    """Blocking: the days of changes from ``seen`` to ``running`` (None when ``seen`` is unknown here)."""
    if seen == running:
        return []
    full = known(REPO, seen)
    if not full:
        return None
    if full == running:
        return []
    changes = _changes_cached(app, full, running)
    today = dt.datetime.fromtimestamp(now, tz).date()
    days = {dt.datetime.fromtimestamp(c["ts"], tz).date() for c in changes}
    posts = read_posts(app, runtime, household, _months(min(days), max(days))) if days else {}
    notes, notes_ts = read_notes()
    return group_days(changes, posts, tz, admin, today, _commit_ts(running), _commit_ts(full), notes, notes_ts)


async def handle_get(request: web.Request) -> web.Response:
    """GET /api/v2/whats-new — {show, groups, more, commit, enabled, first}."""
    from gateway.dashboard_api import _user
    user = _user(request)
    raw = await asyncio.to_thread(_raw, user["id"])
    running = await asyncio.to_thread(running_commit)
    tz, household, runtime = await _where(request, user["username"])
    now = time.time()
    day = their_day(now, tz, raw)
    st = state_of(raw)
    groups: Optional[List[Dict[str, Any]]] = []
    if st["commit"] and running:
        try:
            groups = await asyncio.to_thread(build, request.app, runtime, household, st["commit"], running, tz,
                                             rbac.is_admin(user, "whats_new_details"), now)
        except Exception:
            logger.warning("whats-new: could not list the changes", exc_info=True)
            groups = []
    show, keep = decide(raw, running, day, groups) if running else (False, None)
    if keep is not None:
        await asyncio.to_thread(_keep, user["id"], keep)
    shown, more = cap(groups or [])
    return web.json_response({"show": show, "groups": shown, "more": more, "commit": running, "day": day.isoformat(),
                              "enabled": enabled(raw), "first": not st["commit"]})


async def _mark(request: web.Request, seen: bool) -> web.Response:
    from gateway.dashboard_api import _user
    user = _user(request)
    body: Dict[str, Any] = {}
    if request.can_read_body:
        try:
            got = await request.json()
            body = got if isinstance(got, dict) else {}
        except ValueError:
            body = {}
    raw = await asyncio.to_thread(_raw, user["id"])
    tz, _household, _runtime = await _where(request, user["username"])
    day = their_day(time.time(), tz, raw).isoformat()
    st = {**state_of(raw), "shown": day, "visited": day}
    if seen or not st["commit"]:
        commit = str(body.get("commit") or "")
        st["commit"] = (await asyncio.to_thread(known, REPO, commit) if commit else None) or await asyncio.to_thread(running_commit) or st["commit"]
    await asyncio.to_thread(_keep, user["id"], st)
    return web.json_response({"ok": True, **st})


async def handle_shown(request: web.Request) -> web.Response:
    """POST /api/v2/whats-new/shown — the sheet opened: nothing more today."""
    return await _mark(request, seen=False)


async def handle_seen(request: web.Request) -> web.Response:
    """POST /api/v2/whats-new/seen {commit} — Got it: the version shown (else the running one) is seen."""
    return await _mark(request, seen=True)


def history_start(today: dt.date, weeks: int = HISTORY_WEEKS) -> dt.date:
    """The calendar's first day: the Monday ``weeks`` weeks back, this week counted."""
    return today - dt.timedelta(days=today.weekday() + 7 * (weeks - 1))


def history_build(app: Any, runtime: Any, household: Optional[str], running: str, tz: dt.tzinfo, admin: bool,
                  now: float, weeks: int = HISTORY_WEEKS) -> List[Dict[str, Any]]:
    """Blocking: the days with changes in the last ``weeks`` weeks, for Settings › What's new."""
    today = dt.datetime.fromtimestamp(now, tz).date()
    first = history_start(today, weeks)
    start = dt.datetime.combine(first, dt.time(0), tz).timestamp()
    base = base_before(running, start)
    cache = app.setdefault("whats_new_history", {})
    key = (base, running)
    if key not in cache:
        if len(cache) > 20:
            cache.clear()
        if base:
            cache[key] = changes_between(base, running, limit=HISTORY_COMMITS)
        else:
            cache[key] = [c for c in changes_between(_root(running), running, limit=HISTORY_COMMITS) if c["ts"] >= start]
    changes = cache[key]
    have = {dt.datetime.fromtimestamp(c["ts"], tz).date() for c in changes}
    # The brain's changelog, only for the months something changed in (and this one): not a read per empty month.
    posts = read_posts(app, runtime, household, sorted({f"{d:%Y-%m}" for d in have | {today}}))
    notes, notes_ts = read_notes()
    # Days with a post or notes but no commit left here (all of it noise, or only the homelab's): they still count.
    stand_ins = [{"sha": "", "ts": dt.datetime.combine(d, dt.time(0), tz).timestamp(), "title": "", "admin": False}
                 for d in set(posts) | set(notes) if first <= d <= today and d not in have]
    return group_days(changes + stand_ins, posts, tz, admin, today, _commit_ts(running), 0.0, notes, notes_ts)


def _root(running: str) -> str:
    try:
        return _git(REPO, "rev-list", "--max-parents=0", running).split()[0]
    except (RuntimeError, OSError, subprocess.SubprocessError, IndexError):
        return running


async def handle_history(request: web.Request) -> web.Response:
    """GET /api/v2/whats-new/history[?day=YYYY-MM-DD][&since=<commit>] — for everyone: ``calendar``, [{day, count}] for
    each day with changes in the last ``weeks`` weeks (``first`` to ``today``, in the person's time zone), and
    ``groups``, the lines of one day: ``day``'s when asked, else the newest day's. With ``since`` (the version this
    device ran before its person tapped Update): also ``fresh``, everything new since then (not capped), and
    ``since_known`` (false when that version is not in this Logos: an install from elsewhere, a version gone);
    ``groups`` is then empty until a day is asked for (``fresh`` is what the page opens on)."""
    from gateway.dashboard_api import _user
    user = _user(request)
    running = await asyncio.to_thread(running_commit)
    tz, household, runtime = await _where(request, user["username"])
    admin, now = rbac.is_admin(user, "whats_new_details"), time.time()
    try:
        groups = await asyncio.to_thread(history_build, request.app, runtime, household, running, tz, admin, now) if running else []
    except Exception:
        logger.warning("whats-new: could not read the history", exc_info=True)
        groups = []
    today = dt.datetime.fromtimestamp(now, tz).date()
    since, day = str(request.query.get("since") or ""), str(request.query.get("day") or "")
    if day:
        one = [g for g in groups if g["day"] == day]
    else:
        one = [] if since else groups[:1]
    out: Dict[str, Any] = {"calendar": [{"day": g["day"], "count": g.get("count") or len(g["items"])} for g in groups],
                           "groups": one, "weeks": HISTORY_WEEKS, "first": history_start(today).isoformat(),
                           "today": today.isoformat(), "commit": running}
    if since:
        fresh: Optional[List[Dict[str, Any]]] = None
        if running and _SHA.match(since):
            try:
                fresh = await asyncio.to_thread(build, request.app, runtime, household, since, running, tz, admin, now)
            except Exception:
                logger.warning("whats-new: could not list the changes since %s", since[:12], exc_info=True)
        out.update(fresh=fresh or [], since_known=fresh is not None)
    return web.json_response(out)


def register(app: web.Application) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/whats-new", handle_get)
    app.router.add_get("/api/v2/whats-new/history", handle_history)
    app.router.add_post("/api/v2/whats-new/shown", require_csrf(handle_shown))
    app.router.add_post("/api/v2/whats-new/seen", require_csrf(handle_seen))
