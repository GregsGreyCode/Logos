"""Fill the changelog from GitHub history, so it does not start empty (run once, on the host).

    scripts/logos-changelog backfill                 the whole history of both repositories
    scripts/logos-changelog backfill --days 60       only the last 60 days
    scripts/logos-changelog backfill --dry-run       print the days, write nothing

It walks each repository's tracked branch (Logos: ``v2``, following its first-parent history back
to the first commit, so the time before ``v2`` split from ``main`` is in it too; the homelab:
``main``), with the read-only GitHub token in ``~/.config/logos/github-changes-token``. A merged
pull request is one line (its title); a named merge ("Merge W2: ...") is one line too; git's own merge
wording ("Merge branch 'x'") is left out.
Lines are cleaned up as the plain daily list (``clean_title``); app updates (Renovate) of one day
become one line. Live marks only where this machine can tell (a Logos change it does not run yet
says "not live yet"). Days are cut in the household agent's time zone.

Each day is written, newest first, to the household agent's brain (``changelog/YYYY-MM.md``) and to
the Docmost "Changelog" page (the last ~120 days; older months on child pages "Changelog YYYY-MM"),
with the reader's login in ``~/.config/logos/docmost``. A day already in the brain (a real daily
post) is left as it is, unless ``--replace``. Re-running is safe: a day replaces its own section.

GitHub pages are kept in ``~/.cache/logos/changelog-backfill/<today>/`` while it runs, so a run that
stopped (rate limit, network) starts again where it was, cheaply. It waits out GitHub's rate limit.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

REPO = Path(__file__).resolve().parents[1]
JOBS = REPO / "infra" / "agent-jobs"
API = "https://api.github.com"
MAX_PAGES = 300                         # 30,000 commits: far more than either repository has
PR_REF = re.compile(r"\(#(\d+)\)$|^Merge pull request #(\d+)")


def _load(name: str, path: Path):
    import importlib.util
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sys.path.insert(0, str(JOBS))           # changelog_book imports changes_facts (clean_title)
book = _load("changelog_book", JOBS / "changelog_book.py")


# ── GitHub, politely ─────────────────────────────────────────────────────

class GitHub:
    """GET with a page cache for the run, waiting out the rate limit. ``opener(url, token)`` returns
    (status, headers, body bytes) or raises urllib.error.HTTPError."""

    def __init__(self, token: str, cache: Optional[Path], opener: Optional[Callable] = None,
                 sleep: Callable[[float], None] = time.sleep, say: Callable[[str], None] = print,
                 pause: float = 0.5):
        self.token, self.cache, self.sleep, self.say, self.pause = token, cache, sleep, say, pause
        self.opener = opener or self._open
        self.asked = 0

    def _open(self, url: str, token: str) -> bytes:
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "User-Agent": "logos-changelog",
                                                   "Accept": "application/vnd.github+json",
                                                   "X-GitHub-Api-Version": "2022-11-28"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read()

    def wait_for(self, e: urllib.error.HTTPError, attempt: int) -> float:
        h = e.headers or {}
        if h.get("Retry-After"):
            return min(3600.0, float(h["Retry-After"]) + 1)
        if h.get("X-RateLimit-Remaining") == "0" and h.get("X-RateLimit-Reset"):
            return min(3600.0, max(1.0, float(h["X-RateLimit-Reset"]) - time.time() + 5))
        return min(900.0, 60.0 * (attempt + 1))

    def get(self, url: str) -> Any:
        key = hashlib.sha256(url.encode()).hexdigest()[:24]
        if self.cache is not None and (self.cache / f"{key}.json").exists():
            return json.loads((self.cache / f"{key}.json").read_text())
        for attempt in range(8):
            try:
                if self.asked:
                    self.sleep(self.pause)
                self.asked += 1
                body = self.opener(url, self.token)
                break
            except urllib.error.HTTPError as e:
                if e.code in (403, 429) or e.code >= 500:
                    wait = self.wait_for(e, attempt) if e.code in (403, 429) else 10.0 * (attempt + 1)
                    self.say(f"  GitHub said {e.code}; waiting {int(wait)} s")
                    self.sleep(wait)
                    continue
                raise
        else:
            raise RuntimeError(f"GitHub kept refusing: {url}")
        data = json.loads(body or b"null")
        if self.cache is not None:
            self.cache.mkdir(parents=True, exist_ok=True)
            (self.cache / f"{key}.json").write_text(json.dumps(data))
        return data

    def pages(self, path: str, label: str, stop: Callable[[Dict[str, Any]], bool] = lambda item: False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            sep = "&" if "?" in path else "?"
            items = self.get(f"{API}{path}{sep}per_page=100&page={page}") or []
            out += items
            self.say(f"  {label}: page {page}, {len(out)} so far")
            if len(items) < 100 or stop(items[-1]):
                break
        return out


# ── one repository's history ─────────────────────────────────────────────

def first_parent(commits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The branch's own line: from its newest commit, always the first parent (a merged branch's own
    commits are left out; the merge stands for them)."""
    by_sha = {c.get("sha"): c for c in commits}
    out, sha, seen = [], commits[0].get("sha") if commits else None, set()
    while sha in by_sha and sha not in seen:
        seen.add(sha)
        c = by_sha[sha]
        out.append(c)
        parents = c.get("parents") or []
        sha = parents[0].get("sha") if parents else None
    return out


def changes_of(commits: List[Dict[str, Any]], pulls: List[Dict[str, Any]],
               missing: Optional[set] = None) -> Dict[str, List[Dict[str, Any]]]:
    """{"prs", "commits"} like ``/changes`` gives them, for the whole of the branch's history."""
    merged = {str(p.get("number")): p for p in pulls if p.get("merged_at")}
    prs, direct = [], []
    for c in first_parent(commits):
        msg = str((c.get("commit") or {}).get("message") or "")
        title = msg.split("\n", 1)[0].strip()
        sha = str(c.get("sha") or "")
        live = None if missing is None else sha not in missing
        m = PR_REF.search(title)
        number = m and (m.group(1) or m.group(2))
        if number and number in merged:
            p = merged[number]
            prs.append({"number": p.get("number"), "title": str(p.get("title") or "")[:200], "merged_at": p["merged_at"],
                        "author": ((p.get("user") or {}).get("login") or "")[:40], "live": live})
            continue
        if title.startswith("Merge ") and len(c.get("parents") or []) > 1:
            # A named merge ("Merge W2: read a web page") stands for a whole branch of work (since 23 Nov most work
            # lands this way, not as a PR): kept as one line. Git's own wording ("Merge branch 'x' into v2",
            # "Merge remote-tracking branch ...") says nothing and is left out.
            named = re.match(r"^Merge (?!branch\b|remote-tracking\b|pull request\b|tag\b|commit\b)(.+)$", title)
            if not named:
                continue
            title = named.group(1).strip()
            title = title[:1].upper() + title[1:]
        direct.append({"title": title[:200], "date": ((c.get("commit") or {}).get("committer") or {}).get("date"),
                       "author": ((c.get("author") or {}).get("login")
                                  or ((c.get("commit") or {}).get("author") or {}).get("name") or "")[:40],
                       "live": live})
    return {"prs": prs, "commits": direct}


def not_live(gh: GitHub, repo: str, branch: str, git_dir: Path) -> Optional[set]:
    """The commits of the branch this machine does not run yet, or None when it cannot tell."""
    ws = _load("logos_web_service", Path(__file__).with_name("web_service.py"))
    head = ws.read_head(str(git_dir)) if git_dir.is_dir() else None
    if not head:
        return None
    try:
        cmp = gh.get(f"{API}/repos/{repo}/compare/{head}...{urllib.parse.quote(branch)}")
    except Exception:
        return None
    missing = {c.get("sha") for c in cmp.get("commits") or []}
    return None if int(cmp.get("ahead_by") or 0) > len(missing) else missing


def history(gh: GitHub, name: str, cfg: Dict[str, Any], since: Optional[datetime.date], git_dir: Path) -> Dict[str, Any]:
    repo, branch = cfg["repo"], cfg.get("branch", "main")
    cut = f"{since.isoformat()}T00:00:00Z" if since else ""
    gh.say(f"{name}: reading {branch}")
    path = f"/repos/{repo}/commits?sha={urllib.parse.quote(branch)}" + (f"&since={cut}" if cut else "")
    commits = gh.pages(path, f"{name} commits")
    pulls = gh.pages(f"/repos/{repo}/pulls?state=closed&sort=updated&direction=desc", f"{name} pull requests",
                     stop=lambda p: bool(cut) and str(p.get("updated_at") or "") < cut)
    missing = not_live(gh, repo, branch, git_dir) if cfg.get("live_git") else None
    return {"repo": name, **changes_of(commits, pulls, missing)}


def days_from(parts: List[Dict[str, Any]], tz: Any, since: Optional[datetime.date],
              today: datetime.date) -> Dict[datetime.date, str]:
    """{date: plain text} of every day that has something, from ``since`` (None: all) to today."""
    out = {}
    for day, ps in book.split_days(parts, tz).items():
        if (since and day < since) or day > today:
            continue
        text = book.day_text(ps)
        if text:
            out[day] = text
    return out


# ── writing ──────────────────────────────────────────────────────────────

def brain_months(rt: Any, vol: str, keys: List[str]) -> Dict[str, str]:
    return {k: rt.get(vol, f"changelog/{k}.md") for k in keys}


def write_brain(rt: Any, vol: str, days: Dict[datetime.date, str], say: Callable[[str], None] = print) -> List[str]:
    """Each month file through a helper container, owned by the sandbox user like the agent's own."""
    ar = _load("logos_agent_runtime", Path(__file__).with_name("agent_runtime.py"))
    written = []
    for key, part in sorted(book.by_month(days).items(), reverse=True):
        rel = f"changelog/{key}.md"
        new = book.brain_month(rt.get(vol, rel), part)
        if new is not None:
            rt.put(vol, rel, new)
            written.append(rel)
            say(f"  brain: {rel} ({len(part)} days)")
    if days and not rt.get(vol, book.POINTER):
        rt.put(vol, book.POINTER, book.POINTER_TEXT)
        written.append(book.POINTER)
    if written:                         # `put` makes the folder as root: give it to the agent
        rt.run(["docker", "run", "--rm", "-v", f"{vol}:/v", ar.HELPER, "chown", ar.SANDBOX_UID, "/v/changelog"],
               check=False)
    return written


def write_docmost(pages: Any, days: Dict[datetime.date, str], today: datetime.date,
                  say: Callable[[str], None] = print) -> List[str]:
    """Oldest month first, one month at a time, so a stopped run has kept what it wrote."""
    written = []
    for key, part in sorted(book.by_month(days).items()):
        done = pages.put(part, today)
        written += done
        say(f"  Docmost: {key} ({len(part)} days): {', '.join(done) or 'already there'}")
    return written


# ── the command ──────────────────────────────────────────────────────────

def household_agent(rt: Any) -> Optional[str]:
    wh = _load("logos_web_host", Path(__file__).with_name("web_host.py"))
    for name in rt.defined():
        try:
            agent = rt.load(name)
        except Exception:
            continue
        if agent.get("role") == "household" or wh.uses_changes(agent):
            return name
    return None


def zone(name: str) -> Any:
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        return None


def main(argv: Optional[List[str]] = None, rt: Any = None, gh: Optional[GitHub] = None, pages: Any = None,
         today: Optional[datetime.date] = None, say: Callable[[str], None] = print) -> int:
    ap = argparse.ArgumentParser(prog="logos-changelog", description="Fill the changelog from GitHub history.")
    ap.add_argument("command", choices=["backfill"])
    ap.add_argument("--since", default="all", help="'all' (default) or a date, YYYY-MM-DD")
    ap.add_argument("--days", type=int, help="only the last N days")
    ap.add_argument("--agent", help="the household agent (found by itself)")
    ap.add_argument("--only", choices=["brain", "docmost"], help="write only one of the two")
    ap.add_argument("--replace", action="store_true", help="also replace days already in the brain")
    ap.add_argument("--dry-run", action="store_true", help="print the days; write nothing")
    ap.add_argument("--fresh", action="store_true", help="ask GitHub again, not the pages kept from a stopped run")
    args = ap.parse_args(argv)

    today = today or datetime.date.today()
    since: Optional[datetime.date] = None
    if args.days:
        since = today - datetime.timedelta(days=args.days - 1)
    elif args.since != "all":
        since = datetime.date.fromisoformat(args.since)

    ar = _load("logos_agent_runtime", Path(__file__).with_name("agent_runtime.py"))
    wh = _load("logos_web_host", Path(__file__).with_name("web_host.py"))
    rt = rt or ar.AgentRuntime()
    name = args.agent or household_agent(rt)
    if not name:
        say("no household agent (an agent with changes: {enabled: true}); give --agent")
        return 2
    tz_name = (rt.load(name).get("timezone") or "Europe/London")
    tz = zone(tz_name)
    say(f"changelog backfill for {name}'s brain, {'all history' if since is None else 'since ' + since.isoformat()}, "
        f"days in {tz_name}")

    if gh is None:
        token_file = wh.config_dir(rt.env) / wh.GITHUB_TOKEN_FILE
        if not token_file.exists():
            say(f"no {token_file}: the GitHub token is needed (see docs/daily-changes.md)")
            return 2
        cache = Path(rt.env.get("XDG_CACHE_HOME") or Path(rt.env.get("HOME") or os.path.expanduser("~")) / ".cache") \
            / "logos" / "changelog-backfill" / today.isoformat()
        if args.fresh and cache.exists():
            shutil.rmtree(cache)
        gh = GitHub(token_file.read_text().strip(), cache, say=say)

    parts = []
    for repo_name, cfg in wh.REPOS.items():
        parts.append(history(gh, repo_name, cfg, since, Path(rt.repo) / ".git"))
    days = days_from(parts, tz, since, today)
    say(f"{len(days)} days with changes"
        + (f", {min(days).isoformat()} to {max(days).isoformat()}" if days else ""))

    vol = ar.volumes(name)[1]
    if not args.replace:
        have = set()
        for text in brain_months(rt, vol, sorted({book.month_key(d) for d in days})).values():
            have |= set(book.parse(text))
        kept = {d for d in days if d in have}
        if kept:
            say(f"{len(kept)} days are in the brain already (real daily posts): left as they are")
        days = {d: t for d, t in days.items() if d not in have}

    if args.dry_run:
        for day in sorted(days, reverse=True):
            say(f"\n{book.day_heading(day)}\n\n{days[day]}")
        return 0
    if args.only != "docmost":
        say("writing the brain")
        write_brain(rt, vol, days, say)
    if args.only != "brain":
        if pages is None:
            ws = _load("logos_web_service", Path(__file__).with_name("web_service.py"))
            login = wh.WebHost(rt).docmost()
            if not (login.get("DOCMOST_URL") and login.get("DOCMOST_EMAIL") and login.get("DOCMOST_PASSWORD")):
                say("no Docmost login in ~/.config/logos/docmost: Docmost left out")
                return 0
            beside = login.get("DOCMOST_BACKLOG_PAGE") or login.get("DOCMOST_REQUESTS_PAGE") or ""
            pages = book.DocmostBook(ws.Docmost(login["DOCMOST_URL"], "", login["DOCMOST_EMAIL"], login["DOCMOST_PASSWORD"]),
                                     page=login.get("DOCMOST_CHANGELOG_PAGE") or "", beside=beside, log=say)
        say("writing Docmost")
        write_docmost(pages, days, today, say)
    say("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
