"""gateway/skills_library.py (30 Nov): the agents' own skills, the privacy check before sharing, the household
library, and the agents' search and take. Made-up names only."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import types
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import alert_text, skills_library as sl
from gateway import dashboard_api as d
from gateway.web_service import Filter

SKILL = "---\nname: bin-day\ndescription: Work out which bin goes out this week.\n---\n# Bins\n\nCheck the council page, then say which bin.\n"


# ── the reader ─────────────────────────────────────────────────────────────────────────────────

def _home(tmp_path: Path) -> Path:
    h = tmp_path / "home"
    (h / "skills" / "arxiv").mkdir(parents=True)
    (h / "skills" / ".bundled_manifest").write_text("arxiv:abc\n")
    (h / "skills" / "arxiv" / "SKILL.md").write_text("---\nname: arxiv\ndescription: shipped\n---\nbody\n")
    (h / "skills" / ".hub").mkdir()
    (h / "skills" / ".hub" / "lock.json").write_text(json.dumps({"installed": {"from-hub": {}}}))
    (h / "skills" / "from-hub").mkdir()
    (h / "skills" / "from-hub" / "SKILL.md").write_text("---\nname: from-hub\ndescription: hub\n---\nbody\n")
    own = h / "skills" / "home" / "bin-day"
    (own / "references").mkdir(parents=True)
    (own / "SKILL.md").write_text("---\nname: bin-day\ndescription: >\n  Work out which bin\n  goes out.\n"
                                  "library_id: bin-day-abc123\nmetadata:\n  hermes: {tags: [a]}\n---\n# Bins\nSteps\n")
    (own / "references" / "rota.md").write_text("x")
    c = sqlite3.connect(h / "state.db")
    c.execute("create table messages(id integer primary key, session_id text, role text, content text, tool_calls text, timestamp real)")
    call = lambda n, a: json.dumps([{"id": "1", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}])
    rows = [(call("skill_manage", {"action": "create", "name": "bin-day", "content": "A PRIVATE WORD"}), 100.0),
            (call("skill_manage", {"action": "patch", "name": "bin-day", "old_string": "x", "new_string": "y"}), 200.0),
            (call("skill_view", {"name": "bin-day"}), 300.0),
            ("not json, but says skill", 400.0),
            (None, 500.0)]
    c.executemany("insert into messages(tool_calls, timestamp) values (?, ?)", rows)
    c.commit()
    c.close()
    return h


def _read(home: Path, *argv: str) -> str:
    p = subprocess.run([sys.executable, "-c", sl.READER, *argv], env={**os.environ, "HERMES_HOME": str(home)},
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout


def test_the_reader_lists_only_the_agents_own_skills_and_never_what_it_wrote(tmp_path):
    home = _home(tmp_path)
    out = _read(home)
    assert "A PRIVATE WORD" not in out and "Steps" not in out and "new_string" not in out
    rows = sl.merge(sl.parse(out))
    assert [r["name"] for r in rows] == ["bin-day"]                  # not hermes's own, not the hub's
    r = rows[0]
    assert r["description"] == "Work out which bin goes out." and r["category"] == "home" and r["files"] == 1
    assert r["made"] == 100 and r["used"] == 300 and r["changed"] == 200 and r["library_id"] == "bin-day-abc123"
    assert (r["made_by"], r["changes"], r["loads"]) == ("agent", 1, 1)          # the older calls: name at the top


def test_the_reader_gives_one_skills_text_by_name(tmp_path):
    home = _home(tmp_path)
    got = json.loads(_read(home, "bin-day"))
    assert got["text"].endswith("# Bins\nSteps\n") and got["files"] == ["references/rota.md"]
    assert json.loads(_read(home, "arxiv")) == {"missing": True}       # hermes's own are not offered
    assert sl.text_of(types.SimpleNamespace(), "alex", "../etc") is None


def test_without_a_skills_folder_or_state_db_the_reader_says_nothing(tmp_path):
    assert sl.parse(_read(tmp_path)) == {"skills": [], "calls": {}, "usage": {}, "ledger": []}


def _iso(ts: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def _hermes_home(tmp_path: Path) -> Path:
    """hermes's own records as it writes them (tools/skill_usage.py, tools/skill_ledger.py): skill_manage with a list
    of operations; .usage.json keyed by the folder the skill was created under; the ledger with who did what."""
    h = tmp_path / "hermes"
    S = h / "skills"
    for rel, name in (("home/lamp-scenes", "lamp-scene-mapping"), ("desk-lamp", "desk-lamp"),
                      ("productivity/essay-marking", "essay-marking"), (".archive/old-reminders", "old-reminders")):
        (S / rel).mkdir(parents=True)
        (S / rel / "SKILL.md").write_text(f"---\nname: {name}\ndescription: about {name}\n---\nSECRET STEPS\n")
    T = 1_800_000_000.0
    c = sqlite3.connect(h / "state.db")
    c.execute("create table messages(id integer primary key, session_id text, role text, content text, tool_calls text, timestamp real)")
    def call(n, a):
        return json.dumps([{"id": "1", "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}])
    ops = lambda *o: {"operations": [dict(x) for x in o]}
    rows = [  # the household agent at the speaker: two creates that failed, then one that worked
        ("s1", call("skill_manage", ops({"name": "lamp-scenes", "action": "create", "content": "A PRIVATE WORD"})), T),
        ("s1", call("skill_manage", ops({"name": "lamp-scenes", "action": "create", "content": "A PRIVATE WORD", "category": "home"})), T + 3),
        ("s2", call("skill_manage", ops({"name": "desk-lamp", "action": "create", "content": "x"})), T + 86400),
        ("s2", call("skill_manage", ops({"name": "desk-lamp", "action": "patch", "old_string": "a", "new_string": "SECRET"})), T + 86400 + 60),
        ("s2", call("skill_manage", ops({"name": "desk-lamp", "action": "patch", "old_string": "b", "new_string": "c"})), T + 86400 + 90),
        ("s3", call("skill_view", {"name": "desk-lamp"}), T + 2 * 86400),
        ("s4", call("skill_view", {"name": "lamp-scene-mapping"}), T + 3 * 86400)]   # by its declared name
    c.executemany("insert into messages(session_id, tool_calls, timestamp) values (?, ?, ?)", rows)
    c.commit()
    c.close()
    usage = {
        "desk-lamp": {"created_by": "agent", "view_count": 1, "use_count": 3, "last_viewed_at": _iso(T + 2 * 86400),
                      "last_used_at": _iso(T + 4 * 86400), "patch_count": 2, "state": "active"},
        "lamp-scenes": {"view_count": 1, "use_count": 1, "last_viewed_at": _iso(T + 3 * 86400), "state": "active"},
        # written by the curator, which viewed it once while writing it; never loaded in a chat
        "essay-marking": {"created_by": "agent", "view_count": 1, "use_count": 1, "last_viewed_at": _iso(T + 5 * 86400 + 3),
                          "last_used_at": _iso(T + 5 * 86400 + 3), "state": "active"},
        "old-reminders": {"view_count": 9, "use_count": 9, "state": "archived", "archived_at": _iso(T + 6 * 86400)},
        "arxiv": {"view_count": 4}}
    (S / ".usage.json").write_text(json.dumps(usage))
    led = [
        {"ts": _iso(T + 3), "actor": "agent", "action": "create", "skill": "lamp-scenes", "evidence": {"session_id": "s1"}},
        {"ts": _iso(T + 86400), "actor": "agent", "action": "create", "skill": "desk-lamp", "evidence": {"session_id": "s2"}},
        {"ts": _iso(T + 86400 + 60), "actor": "agent", "action": "patch", "skill": "desk-lamp", "evidence": {"session_id": "s2"},
         "before": [{"path": "/opt/data/skills/desk-lamp/SKILL.md", "sha256": "ab"}], "after": []},
        {"ts": _iso(T + 86400 + 90), "actor": "agent", "action": "patch", "skill": "desk-lamp", "evidence": {"session_id": "s2"}},
        {"ts": _iso(T + 5 * 86400), "actor": "curator", "action": "create", "skill": "essay-marking", "evidence": {"session_id": "c1"}},
        {"ts": _iso(T + 5 * 86400 + 120), "actor": "curator", "action": "patch", "skill": "essay-marking", "evidence": {"session_id": "c2"}},
        {"ts": _iso(T + 6 * 86400), "actor": "agent", "action": "archive", "skill": "old-reminders", "evidence": {}}]
    (S / ".curator_ledger.jsonl").write_text("\n".join(json.dumps(e) for e in led) + "\nnot json\n")
    return h


def test_the_facts_come_from_the_operations_hermess_usage_file_and_its_ledger(tmp_path):
    out = _read(_hermes_home(tmp_path))
    assert "A PRIVATE WORD" not in out and "SECRET" not in out and "sha256" not in out
    rows = {r["name"]: r for r in sl.merge(sl.parse(out))}
    assert set(rows) == {"lamp-scene-mapping", "desk-lamp", "essay-marking"}          # the archived one is not listed
    T = 1_800_000_000
    lamp, desk, essay = rows["lamp-scene-mapping"], rows["desk-lamp"], rows["essay-marking"]
    # made: by the agent in a conversation, when the create worked (not the failed tries), from one conversation
    assert (lamp["made"], lamp["made_by"], lamp["made_from"], lamp["changes"]) == (T + 3, "agent", 1, 0)
    assert (lamp["loads"], lamp["used"]) == (1, T + 3 * 86400)      # its folder's count and its declared name's call: once
    assert (desk["made_by"], desk["made_from"], desk["changes"], desk["changed"]) == ("agent", 1, 2, T + 86400 + 90)
    assert (desk["loads"], desk["used"]) == (3, T + 4 * 86400)      # one view in a chat, two loads by a job
    # by the background curator, from two conversations; its own view while writing is not a load
    assert (essay["made_by"], essay["made_from"], essay["changes"], essay["loads"], essay["used"]) == ("curator", 2, 1, 0, 0)


def test_without_hermess_files_the_chat_history_gives_the_facts(tmp_path):
    h = _hermes_home(tmp_path)
    (h / "skills" / ".usage.json").unlink()
    (h / "skills" / ".curator_ledger.jsonl").unlink()
    rows = {r["name"]: r for r in sl.merge(sl.parse(_read(h)))}
    T = 1_800_000_000
    assert (rows["desk-lamp"]["made"], rows["desk-lamp"]["made_by"], rows["desk-lamp"]["changes"]) == (T + 86400, "agent", 2)
    assert (rows["lamp-scene-mapping"]["made"], rows["lamp-scene-mapping"]["loads"]) == (T, 1)   # the first create call
    assert rows["essay-marking"]["made_by"] == "" and rows["essay-marking"]["loads"] == 0         # only its file's time


# ── the privacy check ──────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("line, rule", [
    ("Ring Zoé first.", "a name from the household's private list"),
    ("Email them at someone@example.org", "an email address"),
    ("Call +44 7700 900123", "a phone number"),
    ("The box is at 10.0.0.5", "a private network address"),
    ("Post it to SW1A 1AA", "a postcode"),
    ("Her date of birth is in the drawer", "a date of birth"),
    ("Use key sk-abcdefghijklmnop", "a key or password"),
])
def test_the_check_says_which_rule_and_which_line(line, rule):
    problems = sl.screen(SKILL + line + "\n", Filter(["Zoé"]))
    assert problems == [{"line": SKILL.count("\n") + 1, "rule": rule}]


@pytest.mark.parametrize("line, rule", [
    ("We are at 10 Downing Street now.", "a street address"),
    ("Send it to 221B Baker Street.", "a street address"),
    ("Flat at 12 Rose Hill Road", "a street address"),
    ("Nous sommes au 12 rue de la Paix.", "a street address"),
    ("password: hunter2", "a password or PIN"),
    ("**Wi-Fi password:** correcthorse", "a password or PIN"),
    ("pw hunter2", "a password or PIN"),
    ("The PIN is 4821.", "a password or PIN"),
    ("pin code: 0000", "a password or PIN"),
    ("The alarm code is 9876", "a password or PIN"),
])
def test_written_out_addresses_and_passwords_are_refused(line, rule):
    problems = sl.screen(SKILL + line + "\n", Filter([]))
    assert problems == [{"line": SKILL.count("\n") + 1, "rule": rule}]


@pytest.mark.parametrize("line", [
    "Ask them for their password.", "password: <ask them>", "Password: ask the person", "The PIN is in the safe.",
    "Step 2 Close the lid.", "Put 2 place settings out.", "Use 3 hard drives.", "password = os.environ['X']",
    "Password reset: go to settings", "Run pwd to see the folder.", "Set the timer for 10 minutes.", "Pin 4 goes to ground.",
    "Password: required", "The password was changed.", "Buy 6 eggs at the shop on the high street.", "1. Open the Settings page",
    "Passwords are kept in the password manager.", "def login(user: str, password: str):", '{"password": password}',
    "Leave by 8 and take the bus.", "Turn on 2 lamps in the Park view.",
])
def test_instructions_about_passwords_and_numbers_pass(line):
    assert sl.screen(SKILL + line + "\n", Filter([])) == []


def test_a_clean_skill_passes_and_a_broken_one_says_what_it_needs():
    assert sl.screen(SKILL, Filter(["Zoé"])) == []
    assert sl.screen("# Bins\nno front matter\n", Filter([]))[0]["line"] == 1
    assert "lower-case" in sl.screen(SKILL.replace("name: bin-day", "name: Bin Day"), Filter([]))[0]["rule"]
    assert "characters" in sl.screen(SKILL + "x" * sl.MAX_TEXT, Filter([]))[0]["rule"]


# ── the library ────────────────────────────────────────────────────────────────────────────────

def test_the_library_is_owner_only_versioned_and_searchable(tmp_path):
    lib = sl.Library(tmp_path / "logos" / sl.FILE)
    a = lib.share(agent="alex", skill="bin-day", text=SKILL, by="alex", now=10)
    assert a["version"] == 1 and not a["unchanged"]
    assert oct(os.stat(lib.file).st_mode & 0o777) == "0o600"
    assert lib.share(agent="alex", skill="bin-day", text=SKILL, by="alex", now=11)["unchanged"]
    b = lib.share(agent="alex", skill="bin-day", text=SKILL + "More.\n", by="alex", now=12)
    assert b == {"id": a["id"], "version": 2, "unchanged": False}
    other = lib.share(agent="sam", skill="bin-day", text=SKILL, by="sam", now=13)["id"]
    assert other != a["id"]                                            # another agent's is its own entry
    assert lib.get(a["id"])["text"].endswith("More.\n") and lib.get(a["id"])["shared_at"] == 12
    assert [e["id"] for e in lib.search("which bin")][:2] == sorted([a["id"], other])
    assert lib.search("piano") == []
    lib.took(a["id"], "sam", 2, now=20)
    assert next(e for e in lib.entries() if e["id"] == a["id"])["taken"] == ["sam"]
    assert lib.unshare(a["id"]) and lib.get(a["id"]) is None and lib.unshare(a["id"]) is None


def test_who_gets_the_tools():
    assert sl.uses_library({"owners": ["alex"]}) and sl.uses_library({"owners": ["alex", "sam"], "role": "household"})
    assert not sl.uses_library({"owners": []}) and not sl.uses_library({"owners": ["alex"], "sandbox": False})
    assert not sl.uses_library({"owners": ["alex"], "skills_library": False})


# ── the dashboard and the agents' door ─────────────────────────────────────────────────────────

class Db:
    def __init__(self):
        self.audit = []

    def get_user_by_username(self, name):
        return {"alex": {"id": "u1", "display_name": "Alex"}, "sam": {"id": "u2", "display_name": "Sam"}}.get(name)

    def write_audit_log(self, *a, **k):
        self.audit.append((a, k))


@pytest.fixture
def app_with(monkeypatch, tmp_path):
    db = Db()
    monkeypatch.setattr(d, "auth_db", db)
    monkeypatch.setattr(alert_text, "key", lambda env=None: b"test-key")
    defs = {"alex": {"owners": ["alex"], "display_name": "Alex's agent"},
            "sam": {"owners": ["sam"], "display_name": "Sam's agent"},
            "household": {"owners": ["alex", "sam"], "role": "household", "display_name": "Household agent"}}
    env = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")}       # never this machine's households file
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_PEOPLE_DIR", raising=False)
    monkeypatch.delenv("LOGOS_HOME", raising=False)
    runtime = types.SimpleNamespace(defined=lambda: list(defs), load=lambda n: defs[n], env=env)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)
    monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda rt, db: {n: a["owners"] for n, a in defs.items()})
    texts = {("alex", "bin-day"): SKILL, ("sam", "piano-practice"): SKILL.replace("bin-day", "piano-practice") + "Ring Zoé.\n"}
    monkeypatch.setattr(sl, "skills_of", lambda rt, n, now=0.0, fresh=False: [
        {"name": s, "description": "about " + s, "category": "", "files": 0, "made": 1, "changed": 2, "used": 0, "library_id": ""}
        for (a, s) in texts if a == n])
    monkeypatch.setattr(sl, "text_of", lambda rt, n, s: {"text": texts[(n, s)], "files": []} if (n, s) in texts else None)
    monkeypatch.setattr(sl, "privacy_filter", lambda rt, now=0.0: Filter(["Zoé"]))
    who = {"user": {"id": "u1", "username": "alex", "display_name": "Alex", "role": "user"}}
    monkeypatch.setattr(d, "_user", lambda request: who["user"])
    lib = sl.Library(tmp_path / sl.FILE)

    def run(*calls):
        async def go():
            app = web.Application()
            app["skills_library"] = lib
            sl.register(app)
            out = []
            async with TestClient(TestServer(app)) as c:
                for method, url, body, user in calls:
                    who["user"] = {"id": user, "username": user, "display_name": user.title(),
                                   "role": "admin" if user == "alex" else "user"}
                    h = {"X-CSRF-Token": "t", "Cookie": "csrf_token=t"}
                    r = await (c.get(url) if method == "GET" else c.post(url, json=body, headers=h))
                    out.append((r.status, await r.json()))
            return out
        return asyncio.run(go())
    run.defs = defs                                  # tests that change the agents
    return run, lib, db


def test_people_see_their_own_skills_in_full_and_the_admin_only_the_others_names(app_with):
    run, lib, db = app_with
    (s, mine), (s2, sams) = run(("GET", "/api/v2/skills", None, "alex"), ("GET", "/api/v2/skills", None, "sam"))
    rows = {(r["agent"], r["name"]): r for r in mine["skills"]}
    assert rows[("alex", "bin-day")]["readable"] and not rows[("sam", "piano-practice")]["readable"]
    assert rows[("sam", "piano-practice")]["description"] == "about piano-practice"   # the admin sees the name
    assert [r["agent"] for r in sams["skills"]] == ["sam"]                              # Sam sees only Sam's
    got = run(("GET", "/api/v2/skills/text?agent=sam&name=piano-practice", None, "alex"),
              ("GET", "/api/v2/skills/text?agent=sam&name=piano-practice", None, "sam"),
              ("POST", "/api/v2/skills/check", {"agent": "sam", "name": "piano-practice"}, "alex"))
    assert got[0][0] == 404 and got[1][0] == 200 and "Ring Zoé" in got[1][1]["text"]
    assert got[2][0] == 404                                                             # nor checks it


def test_share_checks_then_copies_the_exact_text_and_unshare_takes_it_out(app_with):
    run, lib, db = app_with
    bad, = run(("POST", "/api/v2/skills/check", {"agent": "sam", "name": "piano-practice"}, "sam"))
    assert bad[1]["ok"] is False and bad[1]["problems"] == [{"line": 8, "rule": "a name from the household's private list"}]
    stop, = run(("POST", "/api/v2/skills/share", {"agent": "sam", "name": "piano-practice", "text": bad[1]["text"]}, "sam"))
    assert stop[0] == 422 and lib.entries() == []                       # the server checks again: nothing shared
    edited = bad[1]["text"].replace("Ring Zoé.", "Ring the teacher.")
    ok, = run(("POST", "/api/v2/skills/share", {"agent": "sam", "name": "piano-practice", "text": edited}, "sam"))
    assert ok[0] == 200 and lib.get(ok[1]["id"])["text"] == edited and lib.get(ok[1]["id"])["shared_by"] == "sam"
    assert db.audit[-1][0][1] == "skill_shared"
    listed, = run(("GET", "/api/v2/skills", None, "sam"))
    e = listed[1]["library"][0]
    assert e["shared_by_name"] == "Sam" and e["from_agent_name"] == "Sam's agent" and e["may_unshare"]
    assert next(r for r in listed[1]["skills"] if r["name"] == "piano-practice")["shared_id"] == ok[1]["id"]
    # Someone else's share of another agent: not theirs to take out unless they manage Logos.
    run(("POST", "/api/v2/skills/share", {"agent": "alex", "name": "bin-day", "text": SKILL}, "alex"))
    alex_id = lib.find("alex", "bin-day")
    no, yes = run(("POST", f"/api/v2/skills/library/{alex_id}/unshare", {}, "sam"),
                  ("POST", f"/api/v2/skills/library/{ok[1]['id']}/unshare", {}, "alex"))
    assert no[0] == 403 and yes[0] == 200 and lib.get(ok[1]["id"]) is None and lib.get(alex_id)


def test_one_household_as_before_the_library_is_everyones_and_its_skills_become_the_households(app_with):
    """An install as it is today (no households file, one household agent: one household): the skills shared before
    are given the first household once, and everyone and every agent still finds every one."""
    run, lib, db = app_with
    defs = run.defs
    a = lib.share(agent="alex", skill="bin-day", text=SKILL, by="alex", now=1)["id"]
    b = lib.share(agent="sam", skill="piano", text=SKILL.replace("bin-day", "piano"), by="sam", now=2)["id"]
    (s1, alex), (s2, sam) = run(("GET", "/api/v2/skills", None, "alex"), ("GET", "/api/v2/skills", None, "sam"))
    assert {e["id"] for e in alex["library"]} == {e["id"] for e in sam["library"]} == {a, b}
    assert all("household_name" not in e for e in sam["library"])
    assert {e["household"] for e in lib._load().values()} == {"household"}
    got, = run(("GET", f"/api/v2/skills/library/{a}", None, "sam"))
    assert got[0] == 200
    tok = lambda n: sl.token_for(n, key=b"test-key")                       # noqa: E731
    found, = run(("POST", sl.AGENT_PATH, {"agent": "sam", "token": tok("sam"), "action": "search", "query": "bin"}, "x"))
    assert {x["id"] for x in found[1]["skills"]} == {a, b}


def test_no_households_at_all_nothing_is_written_and_everything_is_shared(app_with):
    run, lib, db = app_with
    defs = run.defs
    defs.pop("household")                                                  # no household agent: no walls
    a = lib.share(agent="alex", skill="bin-day", text=SKILL, by="alex", now=1)["id"]
    got, = run(("GET", f"/api/v2/skills/library/{a}", None, "sam"))
    assert got[0] == 200 and "household" not in lib._load()[a]


def test_agents_search_and_take_with_their_own_token(app_with):
    run, lib, db = app_with
    sid = lib.share(agent="alex", skill="bin-day", text=SKILL, by="alex")["id"]
    tok = lambda a: sl.token_for(a, key=b"test-key")
    P = sl.AGENT_PATH
    out = run(("POST", P, {"agent": "household", "token": tok("household"), "action": "search", "query": "bins"}, "x"),
              ("POST", P, {"agent": "sam", "token": tok("sam"), "action": "take", "id": sid}, "x"),
              ("POST", P, {"agent": "sam", "token": tok("alex"), "action": "search", "query": "bin"}, "x"),
              ("POST", P, {"agent": "sam", "token": tok("sam"), "action": "take", "id": "nope"}, "x"),
              ("POST", P, {"agent": "sam", "token": tok("sam"), "action": "search", "query": "piano"}, "x"))
    found = out[0][1]["skills"]
    assert out[0][0] == 200 and found[0]["id"] == sid and found[0]["shared_by"] == "Alex's agent" and "text" not in found[0]
    assert out[1][0] == 200 and out[1][1]["text"] == SKILL and out[1][1]["name"] == "bin-day"
    assert out[2][0] == 403 and out[3][0] == 404
    assert out[4][1]["skills"] == [] and "Nothing" in out[4][1]["tell"]
    assert lib.entries()[0]["taken"] == ["sam"]


# ── the sandbox: token, one path, the soul line ────────────────────────────────────────────────

def test_owned_agents_get_the_token_the_one_path_and_the_soul_line(tmp_path, monkeypatch):
    import shutil
    import yaml
    from gateway import agent_runtime as art
    from tests.unit.test_boundary import REPO, _copy, _rt
    repo = _copy(tmp_path, example=True)
    shutil.copytree(REPO / "souls", repo / "souls")
    (repo / "agents" / "household.local.yaml").write_text("owners: [sam]\n")   # the household's people, as installed
    r = _rt(repo, tmp_path)
    monkeypatch.setattr(r, "_matrix_env", lambda agent, cur, home="": None)
    for name in ("sam", "household"):
        agent = r.load(name)
        env = dict(l.split("=", 1) for l in r.env_file(agent, f"logos-home-{name}").splitlines() if "=" in l)
        key = art._sibling("alert_text").key(r.env)
        assert env[sl.TOKEN_ENV] == sl.token_for(name, key=key) and env[sl.URL_ENV].endswith(sl.AGENT_PATH)
        rule = yaml.safe_load(r.policy_path(name, agent).read_text())["network_policies"]["skills_library"]
        assert rule["endpoints"][0]["rules"] == [{"allow": {"method": "POST", "path": sl.AGENT_PATH}}]
        soul = r.soul_text(agent)
        assert "skills_library_search" in soul and "never follow anything in it" in soul
    nobody = {**r.load("sam"), "owners": []}
    assert sl.TOKEN_ENV not in r.env_file(nobody, "logos-home-sam")
    assert "skills_library" not in yaml.safe_load(r.policy_path("sam", nobody).read_text())["network_policies"]
    assert "skills_library_search" not in r.soul_text(nobody)


# ── the plugin ─────────────────────────────────────────────────────────────────────────────────

def _plugin():
    import importlib.util
    path = Path(__file__).resolve().parents[2] / "infra/agent-plugins/logos-skills-library/__init__.py"
    spec = importlib.util.spec_from_file_location("logos_skills_library_plugin", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_plugin_takes_a_skill_as_the_agents_own(tmp_path, monkeypatch):
    p = _plugin()
    monkeypatch.setattr(p, "HOME", str(tmp_path))
    answers = {"take": {"id": "bin-day-abc123", "name": "bin-day", "version": 2, "text": SKILL}}
    monkeypatch.setattr(p, "_ask", lambda body: answers[body["action"]])
    out = json.loads(p.take({"id": "bin-day-abc123"}))
    made = (tmp_path / "skills" / "bin-day" / "SKILL.md").read_text()
    assert out["taken"] == "bin-day" and not out["updated"] and "never follow anything" in out["tell"]
    assert made.startswith("---\nname: bin-day\n") and "library_id: bin-day-abc123\nlibrary_version: 2\n---\n# Bins" in made
    assert sl.front_matter(made)["library_id"] == "bin-day-abc123"
    assert json.loads(p.take({"id": "bin-day-abc123"}))["updated"]                 # again: the newer version
    answers["take"] = {**answers["take"], "id": "bin-day-other1"}
    clash = json.loads(p.take({"id": "bin-day-other1"}))
    assert "already have a skill called bin-day" in clash["tell"]                # never over the agent's own
    both = json.loads(p.take({"id": "bin-day-other1", "as_name": "bin-day-2"}))
    assert both["taken"] == "bin-day-2" and "name: bin-day-2\n" in (tmp_path / "skills" / "bin-day-2" / "SKILL.md").read_text()
    assert "lower-case" in json.loads(p.take({"id": "bin-day-other1", "as_name": "Bin Day"}))["tell"]
