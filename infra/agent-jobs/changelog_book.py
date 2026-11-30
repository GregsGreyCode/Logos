"""The changelog kept for good: each day's "What changed today" post, newest first.

Two copies of the same day sections:

- **the household brain**: one file per month, ``changelog/YYYY-MM.md`` (newest day first), and a
  pointer page ``topics/changelog.md`` so the brain index lists it. Written in the sandbox by
  ``changes_check.py`` and by the backfill on the host.
- **Docmost**: the page "Changelog" (newest ~120 days) and, for older days, one child page per
  month, "Changelog YYYY-MM". Written only by the web reader (``POST /changelog``) and the backfill,
  which hold the Docmost login; never from a sandbox.

Each day is a ``## Monday 30 November 2026`` section. Writing a day again replaces its section, so
re-running never adds a second copy. Weekly roll-ups are never added: they repeat the days.

Standard library only; used in the sandbox, in the web reader's container and on the host.
"""
import datetime
import re

TITLE = "Changelog"
INTRO = ("What changed in Logos (the agents) and the homelab (the home servers), one section a day, "
         "newest first. Kept by the household agent from its daily post.")
KEEP_DAYS = 120                       # on the main Docmost page; older days go to the month pages
POINTER = "topics/changelog.md"
POINTER_TEXT = ("# Changelog\n\nWhere to look for what changed in Logos and the homelab, and when: one file a "
                "month in `changelog/` (`changelog/YYYY-MM.md`), newest day first, one section a day.\n\n"
                "- Search those files for a word (\"vault search\") to find the day it changed.\n"
                "- The last 14 days are also in the `recent_changes` tool, with live marks.\n")
MAX_TEXT = 6000                       # characters kept of one day's post

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
HEADING = re.compile(r"^##\s+(?:[A-Za-z]+\s+)?(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\s*$")
POST_HEADING = re.compile(r"^\s*\*\*\s*What changed (?:today|this week)\s*\*\*\s*$", re.I)
SILENT = re.compile(r"^\s*\[?\s*SILENT\s*\]?\s*$", re.I)


# ── one day ──────────────────────────────────────────────────────────────

def day_heading(day):
    return f"## {DAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]} {day.year}"


def parse_heading(line):
    m = HEADING.match(line.strip())
    if not m or m.group(2).capitalize() not in MONTHS:
        return None
    try:
        return datetime.date(int(m.group(3)), MONTHS.index(m.group(2).capitalize()) + 1, int(m.group(1)))
    except ValueError:
        return None


def clean_post(text):
    """The post as kept: no bold "What changed today" line (the section heading says the day), no
    headings of its own (they would split the day), at most MAX_TEXT characters. "" for a silent run."""
    text = str(text or "").replace("\r\n", "\n").strip()
    if not text or SILENT.match(text):
        return ""
    lines = text.splitlines()
    if lines and POST_HEADING.match(lines[0]):
        lines = lines[1:]
    text = "\n".join(l.rstrip() for l in lines).strip()
    text = re.sub(r"(?m)^(#+)", r"\\\1", text)
    return text[:MAX_TEXT].rstrip()


# ── a page of days ───────────────────────────────────────────────────────

def parse(markdown):
    """{date: body} of the day sections in a page; everything else (the title, the intro, the list of
    older months) is written again by :func:`render`."""
    days, current, body = {}, None, []
    for line in str(markdown or "").replace("\r\n", "\n").splitlines():
        if line.startswith("#"):
            day = parse_heading(line)
            if day is not None or re.match(r"^#{1,2}\s", line):
                if current is not None:
                    days[current] = "\n".join(body).strip()
                current, body = day, []
                continue
        if current is not None:
            body.append(line)
    if current is not None:
        days[current] = "\n".join(body).strip()
    return {d: b for d, b in days.items() if b}


def render(sections, title=TITLE, intro=INTRO, trailer=""):
    out = [f"# {title}", "", intro]
    for day in sorted(sections, reverse=True):
        out += ["", day_heading(day), "", sections[day]]
    if trailer:
        out += ["", trailer]
    return "\n".join(out).rstrip() + "\n"


def body_only(markdown):
    """A page as Docmost keeps it, without the ``# Title`` line (Docmost shows the title itself)."""
    lines = markdown.splitlines()
    return "\n".join(lines[2:] if lines and lines[0].startswith("# ") else lines).strip() + "\n"


def upsert(sections, day, text):
    """The sections with ``day`` set to ``text`` (replacing it, never a second copy)."""
    out = dict(sections)
    out[day] = text
    return out


# ── the brain ────────────────────────────────────────────────────────────

def month_key(day):
    return f"{day.year:04d}-{day.month:02d}"


def month_name(key):
    year, month = key.split("-")
    return f"{MONTHS[int(month) - 1]} {year}"


def brain_path(day):
    return f"changelog/{month_key(day)}.md"


def brain_month(existing, days):
    """A month file with ``days`` ({date: post text}) put in, or None when nothing changed."""
    sections = parse(existing)
    for day, text in days.items():
        sections = upsert(sections, day, text)
    key = month_key(next(iter(days)))
    new = render(sections, f"Changelog {month_name(key)}",
                 f"What changed in Logos and the homelab in {month_name(key)}, newest day first. "
                 "Written by the household agent; see topics/changelog.md.")
    return None if new == existing else new


def by_month(days):
    out = {}
    for day, text in days.items():
        out.setdefault(month_key(day), {})[day] = text
    return out


def write_brain(brain, days):
    """Put ``days`` ({date: text}) into the month files under ``brain`` (a folder). Returns the files
    changed. Adds the pointer page when it is missing."""
    import os
    changed = []
    for key, part in sorted(by_month(days).items()):
        path = os.path.join(brain, "changelog", f"{key}.md")
        try:
            existing = open(path, encoding="utf-8").read()
        except OSError:
            existing = ""
        new = brain_month(existing, part)
        if new is not None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
            changed.append(f"changelog/{key}.md")
    pointer = os.path.join(brain, POINTER)
    if days and not os.path.exists(pointer):
        os.makedirs(os.path.dirname(pointer), exist_ok=True)
        with open(pointer, "w", encoding="utf-8") as f:
            f.write(POINTER_TEXT)
        changed.append(POINTER)
    return changed


# ── Docmost ──────────────────────────────────────────────────────────────

class DocmostBook:
    """The "Changelog" page and its month pages in Docmost. ``dm`` has ``call(path, body)`` (the web
    reader's :class:`Docmost`). ``page``: the page id when it is known (``DOCMOST_CHANGELOG_PAGE``, or
    remembered); else it is found by title next to ``beside`` (the backlog page), or made there."""

    def __init__(self, dm, page="", beside="", keep_days=KEEP_DAYS, remember=None, log=print):
        self.dm, self.page, self.beside, self.keep_days = dm, page, beside, keep_days
        self.remember, self.log = remember, log
        self.space = ""
        self._months = None

    def _data(self, path, body):
        r = self.dm.call(path, body) or {}
        return r.get("data", r) if isinstance(r, dict) else {}

    def info(self, page, markdown=False):
        body = {"pageId": page}
        if markdown:
            body["format"] = "markdown"
        return self._data("/api/pages/info", body) or {}

    def children(self, parent):
        out, cursor = [], None
        for _ in range(20):
            body = {"spaceId": self.space, "limit": 100}
            if parent:
                body["pageId"] = parent
            if cursor:
                body["cursor"] = cursor
            data = self._data("/api/pages/sidebar-pages", body)
            out += data.get("items") or []
            cursor = (data.get("meta") or {}).get("nextCursor")
            if not cursor:
                break
        return out

    def create(self, parent, title):
        body = {"spaceId": self.space, "title": title}
        if parent:
            body["parentPageId"] = parent
        page = self._data("/api/pages/create", body)
        if not page.get("id"):
            raise RuntimeError("Docmost did not make the page")
        self.log(f"changelog: made the Docmost page {title!r}")
        return page["id"]

    def write(self, page, markdown):
        self.dm.call("/api/pages/update", {"pageId": page, "content": body_only(markdown),
                                           "format": "markdown", "operation": "replace"})

    def main_page(self):
        if self.page:
            if not self.space:
                self.space = self.info(self.page).get("spaceId") or ""
            return self.page
        if not self.beside:
            raise RuntimeError("no DOCMOST_CHANGELOG_PAGE and no backlog page to put it beside")
        near = self.info(self.beside)
        self.space = near.get("spaceId") or ""
        parent = near.get("parentPageId") or ""
        for c in self.children(parent):
            if (c.get("title") or "").strip() == TITLE and c.get("id"):
                self.page = c["id"]
                break
        else:
            self.page = self.create(parent, TITLE)
        if self.remember:
            self.remember(self.page)
        return self.page

    def months(self):
        """{"YYYY-MM": page id} of the month pages under the main page."""
        if self._months is None:
            self._months = {}
            for c in self.children(self.main_page()):
                m = re.fullmatch(rf"{TITLE} (\d{{4}}-\d{{2}})", (c.get("title") or "").strip())
                if m and c.get("id"):
                    self._months[m.group(1)] = c["id"]
        return self._months

    def trailer(self):
        keys = sorted(self.months(), reverse=True)
        if not keys:
            return ""
        return "## Older months\n\n" + "\n".join(f"- {TITLE} {k} ({month_name(k)}), under this page" for k in keys)

    def put(self, days, today=None):
        """Put ``days`` ({date: text}) in: the last ``keep_days`` on the main page, older ones on their
        month page. Moves days that have grown old off the main page. Returns the pages written."""
        today = today or datetime.date.today()
        cut = today - datetime.timedelta(days=self.keep_days)
        main = self.main_page()
        before = self.info(main, markdown=True).get("content") or ""
        sections = parse(before)
        for day, text in days.items():
            sections = upsert(sections, day, text)
        keep = {d: t for d, t in sections.items() if d > cut}
        old = by_month({d: t for d, t in sections.items() if d <= cut})
        written = []
        for key, part in sorted(old.items()):
            pid = self.months().get(key)
            existing = (self.info(pid, markdown=True).get("content") or "") if pid else ""
            merged = parse(existing)
            for day, text in part.items():
                merged = upsert(merged, day, text)
            if pid and merged == parse(existing):
                continue
            if not pid:
                pid = self.months()[key] = self.create(main, f"{TITLE} {key}")
            self.write(pid, render(merged, f"{TITLE} {key}",
                                   f"What changed in Logos and the homelab in {month_name(key)}, newest day first."))
            written.append(f"{TITLE} {key}")
        trailer = self.trailer()
        listed = all(f"{TITLE} {k} (" in before for k in self.months())
        if keep != parse(before) or not listed or not before.strip():
            self.write(main, render(keep, TITLE, INTRO, trailer))
            written.append(TITLE)
        return written


# ── the plain list of one day, from /changes facts ───────────────────────

def is_renovate(item):
    return "renovate" in str(item.get("author") or "").lower()


def day_text(parts, live_marks=True):
    """One day as the plain list: each part ("Logos", "Homelab") with one line per change, app updates
    gathered into one line. ``parts``: [{"repo", "prs", "commits"}] as ``/changes`` gives them."""
    import changes_facts as cf
    out = []
    for d in parts:
        lines, apps = [], []
        for item in list(d.get("prs") or []) + list(d.get("commits") or []):
            title = cf.clean_title(item.get("title"))
            m = re.fullmatch(r"(.+) updated to (\S+)", title)
            if is_renovate(item) and m:
                apps.append(f"{m.group(1)} {m.group(2)}")
                continue
            lines.append(f"- {title}" + (" (not live yet)" if live_marks and item.get("live") is False else ""))
        if apps:
            lines.append("- App updates: " + ", ".join(dict.fromkeys(apps)))
        if lines:
            out += ([""] if out else []) + [cf.LABEL.get(d.get("repo"), d.get("repo") or "")] + lines
    return "\n".join(out)


def when(item):
    return item.get("merged_at") or item.get("date") or ""


def local_day(stamp, tz=None):
    """The day of an ISO time in ``tz`` (a tzinfo; None: this machine's own zone)."""
    t = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    return t.astimezone(tz).date()


def split_days(parts, tz=None):
    """{date: [part, ...]}: the ``/changes`` answers cut into days, each part keeping only its items
    of that day (and only parts with something that day)."""
    out = {}
    for d in parts:
        per = {}
        for key in ("prs", "commits"):
            for item in d.get(key) or []:
                if not when(item):
                    continue
                day = local_day(when(item), tz)
                per.setdefault(day, {"repo": d.get("repo"), "prs": [], "commits": []})[key].append(item)
        for day, part in per.items():
            out.setdefault(day, []).append(part)
    order = {"logos": 0, "homelab": 1}
    return {day: sorted(ps, key=lambda p: order.get(p.get("repo"), 9)) for day, ps in out.items()}


# ── hermes' record of a run ──────────────────────────────────────────────

RESPONSE = re.compile(r"\*\*Response Characters:\*\* (\d+)\n## Response\n\n")


def response_of(doc):
    """The model's answer in a hermes run file (``cron/output/<job>/<time>.md``), or ""."""
    m = None
    for m in RESPONSE.finditer(doc or ""):
        pass
    if m is None:
        return ""
    text = doc[m.end():m.end() + int(m.group(1))]
    return "" if text.strip() == "(No response generated)" else text
