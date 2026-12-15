"""What's new after an update (gateway/whats_new.py): the words, the days, when it shows, and what is remembered."""
import asyncio
import datetime as dt
import json
import subprocess
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import whats_new as wn

LONDON, AUCKLAND, UTC = ZoneInfo("Europe/London"), ZoneInfo("Pacific/Auckland"), ZoneInfo("UTC")


def ts(y, m, d, hh=12, mm=0, tz=UTC):
    return dt.datetime(y, m, d, hh, mm, tzinfo=tz).timestamp()


# ── the words ────────────────────────────────────────────────────────────

def test_titles_in_plain_words():
    assert wn.clean("F52 Energy budget: load bars") == "Energy budget: load bars"
    assert wn.clean("C6: draft events from photos") == "Draft events from photos"
    assert wn.clean("Notifications: a suggestion opens the drafts (#/calendar/drafts)") == "Notifications: a suggestion opens the drafts"
    assert wn.clean("Read a web page (read_page)") == "Read a web page"
    assert wn.clean("Checks of the running Logos (F17, S7.3)") == "Checks of the running Logos"
    assert wn.clean("feat(h1): lights for the agent") == "Lights for the agent"
    assert wn.clean("Undo: Lights brightness") == "Taken back: Lights brightness"
    assert len(wn.clean("x" * 400)) == wn.MAX_LINE


@pytest.mark.parametrize("subject", ["Screen checks: drags start in view", "Tests: voice jobs poll", "docs: the README",
                                     "ci: cache node", "Test fixtures scrubbed of real-looking names", "Fixtures: made-up places",
                                     "test(calendar): month view"])
def test_noise_is_left_out(subject):
    assert wn.is_noise(subject)


def test_noise_by_files_only_when_every_file_is_tests_or_docs():
    assert wn.is_noise("Calendar: more words", ["docs/calendar.md", "tests/unit/test_calendar.py"])
    assert not wn.is_noise("Calendar: more words", ["docs/calendar.md", "gateway/ui/calendar.js"])
    assert not wn.is_noise("Calendar: one bar per event")


@pytest.mark.parametrize("title", ["Updates screen redesign: status line", "Homelab safety: the gate", "People: invite someone",
                                   "Models: a faster model", "Claude Advisor: weekly", "Settings › Updates row says N waiting",
                                   "Logos doctor: read-only checks", "Changelog backfill: named merges", "Scripts/logos-backlog: one change"])
def test_admin_only_items(title):
    assert wn.admin_only(title)


def test_everyday_items_are_for_everyone():
    for t in ("Calendar: anniversaries", "Household flows: Home can answer", "Energy budget: load bars", "Lists widget, full and wide"):
        assert not wn.admin_only(t), t
    assert wn.admin_only("Make the screen tidier", ["gateway/ui/updates.js", "tests/ui/checks/updates.mjs"])
    assert not wn.admin_only("Make the screen tidier", ["gateway/ui/updates.js", "gateway/ui/home.js"])


# ── the changelog's day posts ────────────────────────────────────────────

POST = """Logos
- Calendar: birthdays show the age
- The Updates screen shows what restarts
- Lights at once without the model (not live yet)
- Tests: faster

Homelab
- Jellyfin updated to 10.10.4"""


def test_post_lines_for_a_member_and_an_admin():
    assert wn.post_lines(POST, admin=False) == ["Calendar: birthdays show the age", "Lights at once without the model"]
    assert wn.post_lines(POST, admin=True) == ["Calendar: birthdays show the age", "The Updates screen shows what restarts",
                                               "Lights at once without the model", "Jellyfin updated to 10.10.4"]
    assert wn.post_lines("- **Calendar**: one bar", admin=False) == ["Calendar: one bar"]     # no part name: Logos


# ── the days ─────────────────────────────────────────────────────────────

def ch(title, when, admin=False):
    return {"sha": "", "ts": when, "title": title, "admin": admin}


def test_grouped_by_day_newest_first_with_labels():
    today = dt.date(2026, 12, 1)
    changes = [ch("Calendar: a", ts(2026, 12, 1, 9)), ch("Calendar: b", ts(2026, 12, 1, 10)), ch("Lists: c", ts(2026, 11, 30)),
               ch("Brain: d", ts(2026, 11, 27)), ch("People: e", ts(2026, 11, 27), admin=True)]
    groups = wn.group_days(changes, {}, UTC, False, today, ts(2026, 12, 1, 11))
    assert [g["label"] for g in groups] == ["Today", "Yesterday", "Friday 27 November"]
    assert groups[0]["items"] == ["Calendar: b; a"]            # one thing, one line
    assert groups[2]["items"] == ["Brain: d"]                  # People is for admins
    admin = wn.group_days(changes, {}, UTC, True, today, ts(2026, 12, 1, 11))
    assert admin[2]["items"] == ["Brain: d", "People: e"]


def test_the_days_post_is_preferred_for_whole_days_before_the_running_version():
    today = dt.date(2026, 12, 1)
    changes = [ch("Calendar: x", ts(2026, 11, 30, 9)), ch("Lists: y", ts(2026, 12, 1, 9))]
    posts = {dt.date(2026, 11, 30): "Logos\n- The calendar shows birthdays", dt.date(2026, 12, 1): "Logos\n- Not yet whole"}
    groups = wn.group_days(changes, posts, UTC, False, today, ts(2026, 12, 1, 10))
    assert groups[0]["items"] == ["Lists: y"]                         # today: the running version's day, the commits
    assert groups[1]["items"] == ["The calendar shows birthdays"]     # yesterday: the post
    # Part of yesterday was seen already: its commits, not the whole day's post.
    partial = wn.group_days(changes, posts, UTC, False, today, ts(2026, 12, 1, 10), seen_ts=ts(2026, 11, 30, 8))
    assert partial[1]["items"] == ["Calendar: x"]


def test_days_follow_the_time_zone():
    late = ts(2026, 11, 30, 23, 30)                                   # 30 Nov in London, 1 Dec in Auckland
    a = wn.group_days([ch("Lists: y", late)], {}, AUCKLAND, False, dt.date(2026, 12, 1), late)
    b = wn.group_days([ch("Lists: y", late)], {}, LONDON, False, dt.date(2026, 12, 1), late)
    assert a[0]["label"] == "Today" and b[0]["label"] == "Yesterday"


def test_cap_and_more():
    groups = [{"day": "d1", "label": "Today", "items": [f"a{i}" for i in range(8)]},
              {"day": "d2", "label": "Yesterday", "items": [f"b{i}" for i in range(8)]}]
    out, more = wn.cap(groups)
    assert sum(len(g["items"]) for g in out) == 12 and more == 4 and out[1]["items"] == ["b0", "b1", "b2", "b3"]
    assert wn.cap(groups[:1]) == (groups[:1], 0)


def test_their_day_starts_at_their_morning():
    tue = dt.datetime(2026, 12, 1, 4, 30, tzinfo=LONDON).timestamp()
    assert wn.their_day(tue, LONDON, {}) == dt.date(2026, 11, 30)                   # before 07:00: still yesterday
    assert wn.their_day(tue + 3600, LONDON, {}) == dt.date(2026, 11, 30)            # 05:30: no morning set is 07:00 (4 Dec)
    assert wn.their_day(tue + 3 * 3600, LONDON, {}) == dt.date(2026, 12, 1)         # 07:30
    assert wn.their_day(tue + 3600, LONDON, {"morning_time": "05:00"}) == dt.date(2026, 12, 1)
    assert wn.their_day(tue + 3600, LONDON, {"morning_time": "07:00"}) == dt.date(2026, 11, 30)
    assert wn.their_day(tue + 3 * 3600, LONDON, {"morning_time": "07:00"}) == dt.date(2026, 12, 1)
    sat = dt.datetime(2026, 12, 5, 8, 0, tzinfo=LONDON).timestamp()
    assert wn.their_day(sat, LONDON, {"morning_time": "07:00", "morning_time_weekend": "09:00"}) == dt.date(2026, 12, 4)
    assert wn.their_day(sat, LONDON, {"morning_time": "07:00"}) == dt.date(2026, 12, 5)   # no weekend morning: 07:00
    from gateway import notify_prefs
    assert wn.morning_of({}, dt.date(2026, 12, 1)) == tuple(map(int, notify_prefs.MORNING_DEFAULT.split(":")))
    # The same moment, another zone: Auckland is already well into its day.
    assert wn.their_day(tue, AUCKLAND, {}) == dt.date(2026, 12, 1)


# ── when it shows ────────────────────────────────────────────────────────

DAY = dt.date(2026, 12, 1)
SOME = [{"day": "2026-12-01", "label": "Today", "items": ["Lists: y"]}]


def test_first_visit_ever_is_silent_and_notes_the_version():
    show, keep = wn.decide({}, "b" * 40, DAY, [])
    assert not show and keep == {"commit": "b" * 40, "shown": "", "visited": "2026-12-01"}


def test_shows_once_on_the_first_visit_of_the_day_with_something_new():
    raw = {wn.STATE_KEY: {"commit": "a" * 40, "shown": "2026-11-30", "visited": "2026-11-30"}}
    assert wn.decide(raw, "b" * 40, DAY, SOME) == (True, None)
    shown = {wn.STATE_KEY: {"commit": "a" * 40, "shown": "2026-12-01", "visited": "2026-12-01"}}
    assert wn.decide(shown, "b" * 40, DAY, SOME) == (False, None)                    # never twice a day
    assert wn.decide(shown, "b" * 40, DAY + dt.timedelta(days=1), SOME)[0]          # the next day, again


def test_a_look_with_nothing_new_counts_as_the_days_visit():
    raw = {wn.STATE_KEY: {"commit": "a" * 40}}
    show, keep = wn.decide(raw, "a" * 40, DAY, [])
    assert not show and keep["visited"] == "2026-12-01"
    later = {wn.STATE_KEY: keep}                                                     # a deploy at noon, same day
    assert wn.decide(later, "b" * 40, DAY, SOME) == (False, None)


def test_switched_off_never_shows_and_an_unknown_version_starts_again_quietly():
    off = {wn.PREF: "off", wn.STATE_KEY: {"commit": "a" * 40}}
    show, keep = wn.decide(off, "b" * 40, DAY, SOME)
    assert not show and keep["visited"] == "2026-12-01" and keep["commit"] == "a" * 40
    show, keep = wn.decide({wn.STATE_KEY: {"commit": "c" * 40}}, "b" * 40, DAY, None)
    assert not show and keep["commit"] == "b" * 40


def test_valid_state():
    assert wn.valid_state({"commit": "a" * 40, "shown": "2026-12-01", "visited": ""})
    assert not wn.valid_state({"commit": "nope"}) and not wn.valid_state({"shown": "yesterday"}) and not wn.valid_state([])


# ── git ──────────────────────────────────────────────────────────────────

def git(repo, *args, when=None):
    env = {"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.org", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.org",
           "HOME": str(repo), "PATH": "/usr/bin:/bin"}
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = f"@{int(when)} +0000"
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True, env=env).stdout.strip()


def commit(repo, path, subject, when):
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(subject)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", subject, when=when)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "v2")
    return tmp_path


def test_changes_between_reads_merges_like_a_person(repo):
    seen = commit(repo, "a.txt", "Start", ts(2026, 11, 29))
    commit(repo, "gateway/ui/calendar.js", "Calendar: one bar per event", ts(2026, 11, 30, 9))
    commit(repo, "tests/unit/test_x.py", "Calendar: its checks", ts(2026, 11, 30, 9, 30))      # tests only
    git(repo, "checkout", "-q", "-b", "ov-energy")
    commit(repo, "gateway/energy.py", "F52 Energy budget: load bars", ts(2026, 11, 30, 10))
    commit(repo, "tests/ui/checks/e.mjs", "Screen checks: energy", ts(2026, 11, 30, 11))
    git(repo, "checkout", "-q", "v2")
    git(repo, "merge", "-q", "--no-ff", "ov-energy", "-m", "Merge ov-energy (1 Dec)", when=ts(2026, 12, 1, 8))
    git(repo, "checkout", "-q", "-b", "quick")
    commit(repo, "gateway/fast_home.py", "Quick: a", ts(2026, 12, 1, 8, 30))
    git(repo, "checkout", "-q", "v2")
    git(repo, "merge", "-q", "--no-ff", "quick", "-m", "Merge quick home commands: lights at once", when=ts(2026, 12, 1, 9))
    commit(repo, "gateway/ui/updates.js", "Make the screen tidier", ts(2026, 12, 1, 10))
    running = git(repo, "rev-parse", "HEAD")
    got = wn.changes_between(seen, running, repo)
    assert [(c["title"], c["admin"]) for c in got] == [
        ("Make the screen tidier", True), ("Quick home commands: lights at once", False),
        ("Energy budget: load bars", False), ("Calendar: one bar per event", False)]
    energy = next(c for c in got if c["title"].startswith("Energy"))
    assert energy["ts"] == ts(2026, 12, 1, 8)                  # when it reached v2, not when it was written
    assert wn.changes_between(running, running, repo) == []
    assert wn.known(repo, seen[:8]) == seen and wn.known(repo, "f" * 40) is None
    assert wn.base_before(running, ts(2026, 11, 30, 12), repo) == git(repo, "rev-parse", "HEAD~3")


# ── the endpoints ────────────────────────────────────────────────────────

class FakeDb:
    def __init__(self):
        self.ui = {}

    def get_user_by_id(self, uid):
        return {"username": uid, "role": "admin" if uid == "gary" else "user"}

    def get_user_settings(self, uid):
        return {"ui_prefs": json.dumps(self.ui.get(uid, {}))}

    def update_user_settings(self, uid, ui_prefs=None, **kw):
        self.ui[uid] = json.loads(ui_prefs)


@pytest.fixture
def server(monkeypatch):
    from gateway import dashboard_api
    db = FakeDb()
    monkeypatch.setattr(dashboard_api, "auth_db", db)
    world = {"running": "a" * 40, "groups": SOME}
    monkeypatch.setattr(wn, "running_commit", lambda repo=None: world["running"])
    monkeypatch.setattr(wn, "build", lambda app, rt, hh, seen, running, tz, admin, now: [] if seen == running else world["groups"])
    monkeypatch.setattr(wn, "known", lambda repo, c: c if c and len(c) == 40 else None)

    @web.middleware
    async def who(request, handler):
        request["current_user"] = {"sub": request.headers.get("X-Who", "bela")}
        return await handler(request)

    def make():
        app = web.Application(middlewares=[who])
        wn.register(app)
        dashboard_api_routes(app)
        return app
    return db, world, make


def dashboard_api_routes(app):
    from gateway import dashboard_api
    app.router.add_put("/api/v2/me/prefs", dashboard_api.handle_set_prefs)


def run(make, steps):
    async def go():
        async with TestClient(TestServer(make())) as client:
            client.session.cookie_jar.update_cookies({"csrf_token": "t"})
            out = []
            for method, path, body in steps:
                r = await client.request(method, path, json=body, headers={"X-CSRF-Token": "t"})
                out.append((r.status, await r.json()))
            return out
    return asyncio.run(go())


def test_endpoints_first_visit_then_an_update_then_got_it(server):
    db, world, make = server
    (s1, first), = run(make, [("GET", "/api/v2/whats-new?tz=Europe/London", None)])
    assert s1 == 200 and first["first"] and not first["show"] and db.ui["bela"][wn.STATE_KEY]["commit"] == "a" * 40
    world["running"] = "b" * 40                                    # an update
    db.ui["bela"][wn.STATE_KEY]["visited"] = "2000-01-01"          # yesterday's look
    (_, got), (_, shown), (_, again), (_, seen), (_, after) = run(make, [
        ("GET", "/api/v2/whats-new?tz=Europe/London", None),
        ("POST", "/api/v2/whats-new/shown", {}),
        ("GET", "/api/v2/whats-new?tz=Europe/London", None),
        ("POST", "/api/v2/whats-new/seen", {"commit": "b" * 40}),
        ("GET", "/api/v2/whats-new?tz=Europe/London", None)])
    assert got["show"] and got["groups"] == SOME and got["commit"] == "b" * 40 and got["more"] == 0
    assert shown["commit"] == "a" * 40 and shown["shown"] == got["day"]       # opened, not yet seen
    assert not again["show"]                                       # never twice a day
    assert seen["commit"] == "b" * 40 and not after["show"] and after["groups"] == []


def test_switch_and_seen_survive_other_settings(server):
    db, world, make = server
    db.ui["bela"] = {wn.STATE_KEY: {"commit": "a" * 40, "shown": "", "visited": ""}, "seen_until": 5}
    out = run(make, [("PUT", "/api/v2/me/prefs", {"whats_new": "off"}), ("PUT", "/api/v2/me/prefs", {"thinking": True})])
    assert [s for s, _ in out] == [200, 200]
    assert db.ui["bela"]["whats_new"] == "off" and db.ui["bela"][wn.STATE_KEY]["commit"] == "a" * 40
    world["running"] = "b" * 40
    (_, got), = run(make, [("GET", "/api/v2/whats-new", None)])
    assert not got["show"] and not got["enabled"]


def test_posts_need_the_csrf_token(server):
    _db, _world, make = server

    async def go():
        async with TestClient(TestServer(make())) as client:
            return (await client.post("/api/v2/whats-new/seen", json={})).status
    assert asyncio.run(go()) == 403


# ── a commit's own line, the hand-written notes, and "since" (4 Dec) ───────

def test_a_commits_own_whats_new_line():
    assert wn.own_line("Body.\n\nWhat's new: Lights show their colour\n\nCo-Authored-By: x") == ("Lights show their colour", False)
    assert wn.own_line("What’s new: Updates screen tidier [admin]") == ("Updates screen tidier", True)
    assert wn.own_line("What's new: -") == ("", False)
    assert wn.own_line("nothing to say") is None
    assert wn._item("s", 1, "feat(x): jargon_name refactor", ["gateway/x.py"], "What's new: A plain line")["title"] == "A plain line"
    assert wn._item("s", 1, "Calendar: a thing", ["gateway/x.py"], "What's new: none") is None


NOTES = """# What's new: hand-written notes

- not a day's line

## 2026-12-01

- Calendar: a plain line
- The Updates screen is tidier [admin]

## 2026-11-30
- Lists: another
"""


def test_notes_parse_by_day():
    got = wn.parse_notes(NOTES)
    assert got == {dt.date(2026, 12, 1): [("Calendar: a plain line", False), ("The Updates screen is tidier", True)],
                   dt.date(2026, 11, 30): [("Lists: another", False)]}


def test_notes_stand_for_a_whole_day_and_later_changes_still_show():
    notes = wn.parse_notes(NOTES)
    today = dt.date(2026, 12, 1)
    changes = [ch("feat(cal): jargon", ts(2026, 12, 1, 9)), ch("Brain: after the notes", ts(2026, 12, 1, 15)),
               ch("Lists: raw", ts(2026, 11, 30, 9)), ch("Brain: e", ts(2026, 11, 29))]
    groups = wn.group_days(changes, {}, UTC, False, today, ts(2026, 12, 1, 16), 0.0, notes, ts(2026, 12, 1, 12))
    assert [g["items"] for g in groups] == [["Calendar: a plain line", "Brain: after the notes"], ["Lists: another"], ["Brain: e"]]
    admin = wn.group_days(changes, {}, UTC, True, today, ts(2026, 12, 1, 16), 0.0, notes, ts(2026, 12, 1, 12))
    assert "The Updates screen is tidier" in admin[0]["items"]
    # a day partly seen already: its notes would repeat what was seen, so its own changes stand
    partial = wn.group_days(changes, {}, UTC, False, today, ts(2026, 12, 1, 16), ts(2026, 12, 1, 8), notes, ts(2026, 12, 1, 12))
    assert partial[0]["items"] == ["Brain: after the notes", "feat(cal): jargon"]


def test_the_shipped_notes_read_cleanly():
    import re
    notes = wn.parse_notes(wn.NOTES.read_text(encoding="utf-8"))
    assert notes, "gateway/whats_new_notes.md has no days"
    for lines in notes.values():
        for line, _admin in lines:
            assert not line.endswith("…") and not wn.is_noise(line) and not re.search(r"[0-9a-f]{7,}|\.py\b|\.js\b", line), line


def test_history_since_after_tapping_update(server, monkeypatch):
    _db, world, make = server
    yesterday = {"day": "2026-11-30", "label": "Yesterday", "items": ["Brain: x"]}
    monkeypatch.setattr(wn, "history_build", lambda *a, **k: SOME + [yesterday])
    monkeypatch.setattr(wn, "build", lambda app, rt, hh, seen, running, tz, admin, now:
                        None if len(seen) != 40 else [] if seen == running else world["groups"])
    world["running"] = "b" * 40
    (s1, got), (_, same), (_, unknown), (_, plain) = run(make, [
        ("GET", "/api/v2/whats-new/history?since=" + "a" * 40, None),
        ("GET", "/api/v2/whats-new/history?since=" + "b" * 40, None),
        ("GET", "/api/v2/whats-new/history?since=" + "c" * 7, None),
        ("GET", "/api/v2/whats-new/history", None)])
    days = [{"day": "2026-12-01", "count": 1}, {"day": "2026-11-30", "count": 1}]
    assert s1 == 200 and got["fresh"] == SOME and got["since_known"]
    assert got["groups"] == [] and got["calendar"] == days                 # the page opens on what is new; the calendar under it
    assert same["fresh"] == [] and same["since_known"]                     # nothing worth a line: the page says "Small fixes"
    assert unknown["fresh"] == [] and not unknown["since_known"]
    assert "fresh" not in plain and plain["groups"] == SOME and plain["calendar"] == days     # the newest day, open at first


def test_history_is_a_calendar_of_a_year_and_one_day_at_a_time(server, monkeypatch):
    _db, world, make = server
    changes = [ch("Calendar: one bar", ts(2026, 12, 3, 9)), ch("Calendar: two", ts(2026, 12, 3, 11)), ch("Lists: z", ts(2026, 12, 3, 12)),
               ch("Brain: tidy", ts(2026, 3, 9, 9)), ch("Updates: quicker", ts(2026, 3, 9, 10), admin=True)]
    for i, c in enumerate(changes):
        c["sha"] = f"{i:040x}"
    asked = {}

    def between(seen, running, repo=None, limit=wn.MAX_COMMITS):
        asked.update(limit=limit)
        return changes
    monkeypatch.setattr(wn, "base_before", lambda running, before: asked.update(before=before) or "e" * 40)
    monkeypatch.setattr(wn, "changes_between", between)
    monkeypatch.setattr(wn, "read_posts", lambda app, rt, hh, months: asked.update(months=list(months)) or {})
    monkeypatch.setattr(wn, "read_notes", lambda path=None: ({}, 0.0))
    monkeypatch.setattr(wn, "_commit_ts", lambda c: ts(2026, 12, 3, 13))
    monkeypatch.setattr(wn.time, "time", lambda: ts(2026, 12, 4, 10))      # a Friday
    world["running"] = "b" * 40
    (s1, got), (_, march), (_, empty) = run(make, [
        ("GET", "/api/v2/whats-new/history?tz=UTC", None),
        ("GET", "/api/v2/whats-new/history?tz=UTC&day=2026-03-09", None),
        ("GET", "/api/v2/whats-new/history?tz=UTC&day=2026-06-01", None)])
    assert s1 == 200 and got["weeks"] == 53 and got["today"] == "2026-12-04"
    assert got["first"] == "2025-12-01" and dt.date.fromisoformat(got["first"]).weekday() == 0       # 53 Mondays back, this week's counted
    assert asked["before"] == ts(2025, 12, 1, 0) and asked["limit"] == wn.HISTORY_COMMITS            # not cut short at the pop-up's 600
    assert asked["months"] == ["2026-03", "2026-12"]                       # the changelog: only months with changes
    # how busy each day was (a member: what only an admin sees is not counted), and the newest day's lines
    assert got["calendar"] == [{"day": "2026-12-03", "count": 3}, {"day": "2026-03-09", "count": 1}]
    assert [g["day"] for g in got["groups"]] == ["2026-12-03"] and got["groups"][0]["items"] == ["Lists: z", "Calendar: two; one bar"]
    assert [g["items"] for g in march["groups"]] == [["Brain: tidy"]] and march["calendar"] == got["calendar"]
    assert empty["groups"] == []                                           # a day without changes


# ── Details, for whoever manages Logos (4 Dec) ───────────────────────────

GH = "https://github.com/Example/Logos/commit/{sha}"


@pytest.fixture
def links(monkeypatch):
    monkeypatch.delenv("LOGOS_COMMIT_URL", raising=False)
    monkeypatch.setattr(wn, "_commit_url", {"origin": GH})


def cm(sha, title, subject, when, admin=False):
    return {"sha": sha * 40, "ts": when, "title": title, "admin": admin, "subject": subject}


def test_admin_gets_details_per_line_with_titles_hashes_and_links(links):
    today = dt.date(2026, 12, 1)
    changes = [cm("a", "Calendar: one bar per event", "F52 feat(cal): one bar per event (calendar.js)", ts(2026, 12, 1, 9)),
               cm("b", "Calendar: a Directions link", "cal: Directions link (#12)", ts(2026, 12, 1, 10)),
               cm("c", "Lists: tidier", "lists: tidier grid", ts(2026, 12, 1, 11)),
               cm("d", "Updates screen tidier", "updates.js: tidier", ts(2026, 12, 1, 12), admin=True)]
    g = wn.group_days(changes, {}, UTC, True, today, ts(2026, 12, 1, 13))[0]
    assert g["items"] == ["Updates screen tidier", "Lists: tidier", "Calendar: a Directions link; one bar per event"]
    assert len(g["details"]) == len(g["items"])
    assert g["details"][1] == {"covers": 1, "commits": [{"sha": "c" * 7, "title": "lists: tidier grid", "url": GH.replace("{sha}", "c" * 40)}]}
    joined = g["details"][2]["commits"]                         # a joined line: every commit behind it, as written
    assert [(c["sha"], c["title"]) for c in joined] == [("b" * 7, "cal: Directions link (#12)"),
                                                        ("a" * 7, "F52 feat(cal): one bar per event (calendar.js)")]
    assert joined[1]["url"] == "https://github.com/Example/Logos/commit/" + "a" * 40


def test_non_admins_never_get_details(links):
    changes = [cm("a", "Calendar: one bar", "feat(cal): one bar", ts(2026, 12, 1, 9)),
               cm("b", "Lists: x", "lists: x", ts(2026, 12, 1, 14))]
    groups = wn.group_days(changes, {}, UTC, False, dt.date(2026, 12, 1), ts(2026, 12, 1, 16), 0.0, wn.parse_notes(NOTES), ts(2026, 12, 1, 12))
    assert groups and all("details" not in g for g in groups) and "aaaaaaa" not in json.dumps(groups)


def test_notes_lines_map_to_the_days_commits_as_a_group(links):
    notes = wn.parse_notes(NOTES)
    today = dt.date(2026, 12, 1)
    changes = [cm("a", "feat(cal): jargon", "feat(cal): jargon", ts(2026, 12, 1, 9)),
               cm("b", "Lists: x", "lists: x", ts(2026, 12, 1, 10)),
               cm("c", "Brain: after the notes", "brain: after the notes", ts(2026, 12, 1, 15))]
    g = wn.group_days(changes, {}, UTC, True, today, ts(2026, 12, 1, 16), 0.0, notes, ts(2026, 12, 1, 12))[0]
    assert g["items"] == ["Calendar: a plain line", "The Updates screen is tidier", "Brain: after the notes"]
    # the notes' lines share one Details, under the last of them: the day's commits up to when the notes were written
    assert g["details"][0] is None
    assert g["details"][1]["covers"] == 2 and [c["sha"] for c in g["details"][1]["commits"]] == ["b" * 7, "a" * 7]
    # a change after the notes: its own line, its own Details
    assert g["details"][2] == {"covers": 1, "commits": [{"sha": "c" * 7, "title": "brain: after the notes", "url": GH.replace("{sha}", "c" * 40)}]}


def test_a_days_post_maps_to_the_days_commits_as_a_group(links):
    changes = [cm("a", "Calendar: x", "cal: x", ts(2026, 11, 30, 9)), cm("b", "Lists: y", "lists: y", ts(2026, 11, 30, 10))]
    posts = {dt.date(2026, 11, 30): "Logos\n- The calendar shows birthdays\n- Lists are tidier"}
    g = wn.group_days(changes, posts, UTC, True, dt.date(2026, 12, 1), ts(2026, 12, 1, 10))[0]
    assert g["items"] == ["The calendar shows birthdays", "Lists are tidier"]
    assert g["details"][0] is None and g["details"][1]["covers"] == 2 and len(g["details"][1]["commits"]) == 2


def test_details_follow_cap(links):
    changes = [cm(s, f"T{s}: x", f"t{s}", ts(2026, 12, 1, 9 + i)) for i, s in enumerate("abc")]
    groups = wn.group_days(changes, {}, UTC, True, dt.date(2026, 12, 1), ts(2026, 12, 1, 13))
    assert groups[0]["items"] == ["Tc: x", "Tb: x", "Ta: x"]
    out, more = wn.cap(groups, 2)
    assert more == 1 and [d["commits"][0]["sha"] for d in out[0]["details"]] == ["c" * 7, "b" * 7]


@pytest.mark.parametrize("origin,want", [
    ("https://github.com/Example/Logos.git", "https://github.com/Example/Logos/commit/{sha}"),
    ("https://user:secret@github.com/Example/Logos", "https://github.com/Example/Logos/commit/{sha}"),
    ("git@github.com:Example/Logos.git", "https://github.com/Example/Logos/commit/{sha}"),
    ("ssh://git@github.com/Example/Logos.git", "https://github.com/Example/Logos/commit/{sha}"),
    ("https://git.example.org/me/logos.git", ""),
    ("", ""),
])
def test_commit_links_come_from_the_repositorys_own_remote(monkeypatch, origin, want):
    monkeypatch.delenv("LOGOS_COMMIT_URL", raising=False)
    monkeypatch.setattr(wn, "_commit_url", {})
    monkeypatch.setattr(wn, "_origin_url", lambda repo=None: origin)
    assert wn.commit_url_template() == want
    monkeypatch.setenv("LOGOS_COMMIT_URL", "https://git.example.org/me/logos/-/commit/{sha}")
    assert wn.commit_url_template() == "https://git.example.org/me/logos/-/commit/{sha}"


def test_changes_keep_the_commit_title_as_written(repo):
    seen = commit(repo, "a.txt", "Start", ts(2026, 11, 29))
    commit(repo, "gateway/energy.py", "F52 Energy budget: load bars (energy.py)", ts(2026, 11, 30, 9))
    (repo / "gateway" / "x.py").write_text("x")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "feat(x): jargon_name refactor\n\nWhat's new: Lights show their colour", when=ts(2026, 11, 30, 10))
    got = wn.changes_between(seen, git(repo, "rev-parse", "HEAD"), repo)
    assert [(c["title"], c["subject"]) for c in got] == [("Lights show their colour", "feat(x): jargon_name refactor"),
                                                        ("Energy budget: load bars", "F52 Energy budget: load bars (energy.py)")]


def test_history_endpoint_gives_details_to_the_admin_only(server, monkeypatch, links):
    _db, world, make = server
    changes = [cm("a", "Calendar: one bar", "feat(cal): one bar", ts(2026, 12, 3, 9))]
    monkeypatch.setattr(wn, "base_before", lambda running, before: "e" * 40)
    monkeypatch.setattr(wn, "changes_between", lambda seen, running, repo=None, limit=0: changes)
    monkeypatch.setattr(wn, "read_posts", lambda *a: {})
    monkeypatch.setattr(wn, "read_notes", lambda path=None: ({}, 0.0))
    monkeypatch.setattr(wn, "_commit_ts", lambda c: ts(2026, 12, 3, 10))
    monkeypatch.setattr(wn.time, "time", lambda: ts(2026, 12, 4, 10))
    world["running"] = "b" * 40

    async def go(who):
        async with TestClient(TestServer(make())) as client:
            r = await client.get("/api/v2/whats-new/history?tz=UTC", headers={"X-Who": who})
            return await r.json()
    admin, member = asyncio.run(go("gary")), asyncio.run(go("bela"))
    assert admin["groups"][0]["details"][0]["commits"][0] == {"sha": "a" * 7, "title": "feat(cal): one bar", "url": GH.replace("{sha}", "a" * 40)}
    assert member["groups"][0]["items"] == ["Calendar: one bar"]
    assert "details" not in member["groups"][0] and "aaaaaaa" not in json.dumps(member)
