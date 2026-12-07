"""S6.6 activity timeline: the run-event reader (gateway/run_timeline.py) and who sees which runs.

30 Nov: times, kind and outcome only. These tests put words in every message, tool call and error that must
never come out, and check that none of them does."""
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api, run_timeline
from gateway.activity import Activity

# The reader runs in a process of its own: in this test process's zone, as the times it is given are written in it
# (4 Dec: without TZ it read them as UTC, and the test failed on a machine set to another zone).
TZ_ENV = {"TZ": os.environ["TZ"]} if "TZ" in os.environ else {}
SECRET = "PRIVATE-WORDS-7f3a"          # in every message, prompt, tool argument and error: never in any output
NOW = time.mktime((2026, 11, 30, 15, 0, 0, 0, 0, -1))
H = 3600


def _state_db(home):
    c = sqlite3.connect(home / "state.db")
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript("""
      CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT NOT NULL, user_id TEXT, model TEXT, system_prompt TEXT,
        started_at REAL NOT NULL, ended_at REAL, end_reason TEXT, message_count INTEGER, tool_call_count INTEGER, title TEXT);
      CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT,
        tool_call_id TEXT, tool_calls TEXT, tool_name TEXT, timestamp REAL NOT NULL, finish_reason TEXT, reasoning TEXT);""")
    sessions = [("web-u-alex-chat1", "api_server", None), ("mx-1", "matrix", "@sam:example.org"),
                ("cron_job1_20261130_100000", "cron", None), ("voice-household-kitchen-20261130", "api_server", None),
                ("old", "matrix", "@alex:example.org")]
    for sid, source, uid in sessions:
        c.execute("insert into sessions (id, source, user_id, started_at, system_prompt, title) values (?, ?, ?, ?, ?, ?)",
                  (sid, source, uid, NOW - 10 * H if sid != "old" else NOW - 30 * 86400, SECRET, SECRET))
    call = json.dumps([{"id": "c1", "type": "function", "function": {"name": "secret_tool", "arguments": json.dumps({"q": SECRET})}},
                       {"id": "c2", "type": "function", "function": {"name": "mcp_calendar_list_events", "arguments": json.dumps({"q": SECRET})}},
                       {"id": "c3", "type": "function", "function": {"name": "web_search", "arguments": "{}"}},
                       {"id": "c4", "type": "function", "function": {"name": "mcp_calendar_add_event", "arguments": "{}"}}])
    rows = [
        # a web chat: asked, two tools, answered
        ("web-u-alex-chat1", "user", SECRET, None, NOW - 5 * H, None),
        ("web-u-alex-chat1", "assistant", "", call, NOW - 5 * H + 2, "tool_calls"),
        ("web-u-alex-chat1", "tool", SECRET, None, NOW - 5 * H + 3, None),
        ("web-u-alex-chat1", "tool", SECRET, None, NOW - 5 * H + 4, None),
        ("web-u-alex-chat1", "assistant", f"Done: {SECRET}", None, NOW - 5 * H + 20, "stop"),
        ("web-u-alex-chat1", "user", SECRET, None, NOW - 4 * H, None),          # asked again; no answer came
        # Matrix: the AI computer was off
        ("mx-1", "user", SECRET, None, NOW - 2 * H, None),
        ("mx-1", "assistant", "Error: model_server_off", None, NOW - 2 * H + 1, "error"),
        # a scheduled job's session
        ("cron_job1_20261130_100000", "user", SECRET, None, NOW - 5 * H, None),
        ("cron_job1_20261130_100000", "assistant", SECRET, None, NOW - 5 * H + 30, "stop"),
        # the house speaker: still answering
        ("voice-household-kitchen-20261130", "user", SECRET, None, NOW - 60, None),
        # long before the window
        ("old", "user", SECRET, None, NOW - 30 * 86400, None),
    ]
    c.executemany("insert into messages (session_id, role, content, tool_calls, timestamp, finish_reason, reasoning) "
                  "values (?, ?, ?, ?, ?, ?, ?)", [r + (SECRET,) for r in rows])
    c.commit()
    return c                                  # left open: what is written stays in the write-ahead log


def _cron(home):
    (home / "cron").mkdir()
    e = sqlite3.connect(home / "cron" / "executions.db")
    e.execute("CREATE TABLE executions (id TEXT PRIMARY KEY, job_id TEXT NOT NULL, status TEXT NOT NULL, claimed_at TEXT NOT NULL, "
              "started_at TEXT, finished_at TEXT, error TEXT)")
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))
    e.executemany("insert into executions values (?, ?, ?, ?, ?, ?, ?)", [
        ("x1", "job1", "completed", iso(NOW - 5 * H), iso(NOW - 5 * H), iso(NOW - 5 * H + 31), None),
        ("x2", "watch", "completed", iso(NOW - H), iso(NOW - H), iso(NOW - H + 1), None),
        ("x3", "watch", "completed", iso(NOW - H + 300), iso(NOW - H + 300), iso(NOW - H + 301), None),
        ("x4", "digest", "failed", iso(NOW - 3 * H), iso(NOW - 3 * H), iso(NOW - 3 * H + 2), f"model_server_off {SECRET}"),
        ("x5", "watch", "failed", iso(NOW - 4 * H), iso(NOW - 4 * H), iso(NOW - 4 * H + 1), SECRET),
        ("x6", "nb", "cancelled", iso(NOW - 6 * H), iso(NOW - 6 * H), iso(NOW - 6 * H + 9), None),
        ("x7", "job1", "missed", iso(NOW - 26 * H), None, None, None),
    ])
    e.commit()
    at = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(NOW - 3 * H)) + "+00:00"       # UTC, as its offset says
    (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": [
        {"id": "job1", "name": "consolidate", "prompt": SECRET, "last_status": "ok"},
        {"id": "watch", "name": "model-watch", "no_agent": True, "script": SECRET},
        {"id": "digest", "name": "remind-me-about-the-dentist", "prompt": SECRET, "last_status": "error",
         "last_failure": {"at": at, "detail": f"model_server_off {SECRET}"}},
        {"id": "nb", "name": "noticeboard-check", "prompt": SECRET}]}))


@pytest.fixture
def home(tmp_path):
    db = _state_db(tmp_path)
    _cron(tmp_path)
    (tmp_path / "waitlist.json").write_text(json.dumps({"mx-1": {"platform": "matrix", "since": NOW - 2 * H}}))
    yield tmp_path
    db.close()


def read(home):
    words = json.dumps([run_timeline.TOOL_WORDS, run_timeline.TOOL_PREFIXES, run_timeline.OTHER_TOOL])
    out = subprocess.run([sys.executable, "-c", run_timeline.READER, str(NOW - 86400 * 2), words], capture_output=True, text=True,
                         env={**TZ_ENV, "HERMES_HOME": str(home)}, check=True).stdout
    return run_timeline.parse(out), out


def test_the_reader_lets_no_content_out(home):
    raw, out = read(home)
    assert SECRET not in out and "secret_tool" not in out and "dentist" in out    # job names stay for the server to judge
    assert "mcp_calendar" not in out and "list_events" not in out and "web_search" not in out   # tools in words only
    assert "old" not in raw["sessions"]                                            # outside the window
    assert raw["sessions"]["mx-1"] == {"source": "matrix", "who": "sam", "started": NOW - 10 * H}
    assert "example.org" not in out                                                # the Matrix server is not needed either
    assert raw["messages"]["web-u-alex-chat1"][1] == ["assistant", NOW - 5 * H + 2, 0, 4, "tool_calls", 0,
                                                       ["secret tool", "calendar", "web search", "calendar"]]
    assert raw["messages"]["mx-1"][1][5] == 1                                      # "the AI computer was off", as a yes
    assert {e[0] for e in raw["executions"]} == {"job1", "watch", "digest", "nb"}
    assert raw["jobs"]["watch"]["no_agent"] and raw["jobs"]["digest"]["failed_off"]
    assert raw["waiting"] == ["mx-1"]
    for msgs in raw["messages"].values():
        for m in msgs:
            words = set(run_timeline.TOOL_WORDS.values()) | set(run_timeline.TOOL_PREFIXES.values()) | {run_timeline.OTHER_TOOL, "secret tool"}
            assert len(m) == 7 and all(isinstance(v, (int, float)) or v in ("user", "assistant", "tool", *run_timeline.FINISH_WORDS, "")
                                       for v in m[:6])
            assert set(m[6]) <= words


def test_the_reader_reads_what_is_still_in_the_write_ahead_log(home):
    assert (home / "state.db-wal").exists()
    raw, _ = read(home)
    assert len(raw["messages"]["web-u-alex-chat1"]) == 6


def test_the_reader_copes_with_an_empty_home(tmp_path):
    out = subprocess.run([sys.executable, "-c", run_timeline.READER, "0"], capture_output=True, text=True,
                         env={**TZ_ENV, "HERMES_HOME": str(tmp_path)}, check=True).stdout
    assert run_timeline.parse(out) == {"sessions": {}, "messages": {}, "executions": [], "jobs": {}, "waiting": [], "rerun": []}
    assert run_timeline.parse("not json") is None


def test_kinds():
    k = run_timeline.session_kind
    assert k("web-u-alex-chat1", "api_server") == "chat"
    assert k("web-u-alex-noticeboard-12", "api_server") == "noticeboard"
    assert k("mx-1", "matrix") == "chat" and k("tg", "telegram") == "chat"
    assert k("cron_ab12_20261130_100000", "cron") == "job"
    assert k("voice-household-kitchen-20261130", "api_server") == "voice"
    assert k("voice-probe-household-20261130-030000", "api_server") == "voice_check"
    assert k("something-else", "api_server") == "other"
    assert run_timeline.cron_job_of("cron_ab12_20261130_100000") == "ab12"
    assert run_timeline.cron_job_of("mx-1") == ""


def test_turns_split_a_conversation_into_runs():
    m = lambda role, t, text=1, calls=0, off=0: [role, t, text, calls, "", off]
    runs = run_timeline.turns([
        m("user", 0), m("user", 2),                          # a photo and its words: one run
        m("assistant", 5, 0, 1), m("tool", 6), m("assistant", 9),
        m("user", 100), m("assistant", 101, 1, 0, 1),        # the AI computer was off
        m("user", 200),                                       # never answered
        m("user", 400), m("assistant", 401, 0, 1), m("tool", 402)], now=1000)
    assert [(r["start"], r["end"], r["tools"], r["outcome"], r["why"]) for r in runs] == [
        (0, 9, 1, "done", ""), (100, 101, 0, "failed", "ai_off"), (200, 200, 0, "failed", "no_reply"), (400, 402, 1, "working", "")]
    assert run_timeline.turns([m("user", 0)], now=10 + run_timeline.WORKING_SECONDS)[0]["outcome"] == "failed"


def built(home, stops=()):
    raw, _ = read(home)
    return raw, run_timeline.build(raw, NOW, stops=list(stops))


def test_a_job_logos_stopped_says_why_in_one_word_and_nothing_else(home):
    """7 Dec: a check that went round in circles, or ran out of steps, is stopped by logos-job-limits and recorded as
    failed with a fixed reason; the reader turns that into one word, never the error."""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("logos_job_limits_rt", Path(__file__).resolve().parents[2]
                                                  / "infra" / "agent-plugins" / "logos-job-limits" / "__init__.py")
    jl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(jl)
    e = sqlite3.connect(home / "cron" / "executions.db")
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))
    e.executemany("insert into executions values (?, ?, ?, ?, ?, ?, ?)", [
        ("x8", "nb", "failed", iso(NOW - 2 * H), iso(NOW - 2 * H), iso(NOW - 2 * H + 90), f"{jl.EVIDENCE['loop']} {SECRET}"),
        ("x9", "job1", "failed", iso(NOW - 7 * H), iso(NOW - 7 * H), iso(NOW - 7 * H + 900), jl.EVIDENCE["cap"]),
        ("x10", "job1", "failed", iso(NOW - 8 * H), iso(NOW - 8 * H), iso(NOW - 8 * H + 9), SECRET)])
    e.commit()
    raw, out = read(home)
    assert SECRET not in out
    assert sorted(x[5] for x in raw["executions"] if x[1] == "failed") == ["", "", "", "cap", "loop"]
    b = run_timeline.build(raw, NOW)
    why = {(r["kind"], r["start"]): r["why"] for r in b["runs"] if r["outcome"] == "failed"}
    assert why[("noticeboard", NOW - 2 * H)] == "loop" and why[("job", NOW - 7 * H)] == "cap" and why[("job", NOW - 8 * H)] == ""
    assert run_timeline.build({**raw, "executions": [x[:5] for x in raw["executions"]]}, NOW)["runs"]   # an older reader's rows


def test_build_outcomes(home):
    raw, b = built(home, stops=[NOW - 4 * H + 30])
    by = {(r["kind"], r.get("job") or r["sid"], r["start"]): r for r in b["runs"]}
    chat = by[("chat", "web-u-alex-chat1", NOW - 5 * H)]
    assert (chat["outcome"], chat["tools"], chat["end"] - chat["start"]) == ("done", 4, 20)
    assert by[("chat", "web-u-alex-chat1", NOW - 4 * H)]["outcome"] == "stopped"          # someone pressed Stop
    by = {(r["kind"], r.get("job") or r["sid"]): r for r in b["runs"]}
    assert by[("chat", "mx-1")]["outcome"] == "queued"                    # waits for the AI computer (waitlist)
    assert by[("voice", "voice-household-kitchen-20261130")]["outcome"] == "working"
    job, missed = sorted((r for r in b["runs"] if r.get("job") == "job1"), key=lambda r: -r["start"])
    assert missed["outcome"] == "missed"                                  # the computer was off at that time
    assert (job["outcome"], job["tools"], job["sid"]) == ("done", 0, "cron_job1_20261130_100000")   # matched to its session
    assert by[("job", "digest")]["outcome"] == "queued" and by[("job", "digest")]["why"] == "ai_off"
    assert by[("noticeboard", "nb")]["outcome"] == "stopped"
    assert [r["outcome"] for r in b["runs"] if r.get("job") == "watch"] == ["failed"]   # quick checks are counted, not listed
    assert sum(b["checks"].values()) == 2
    assert [r["start"] for r in b["runs"]] == sorted((r["start"] for r in b["runs"]), reverse=True)


def test_without_a_stop_an_unanswered_chat_failed(home):
    raw, b = built(home)
    assert next(r for r in b["runs"] if r["sid"] == "web-u-alex-chat1")["outcome"] == "failed"


def test_a_job_that_already_ran_again_is_not_queued(home):
    raw, _ = read(home)
    raw["rerun"] = [f"digest {raw['jobs']['digest']['failed_at']}"]
    b = run_timeline.build(raw, NOW)
    assert next(r for r in b["runs"] if r.get("job") == "digest")["outcome"] == "failed"


def see(home, *, may_use, admin, sole_owner=False, user="u-alex", username="alex", stops=(), own_agent=False):
    raw, b = built(home, stops)
    prefix = dashboard_api.conversation_prefix(user)
    return run_timeline.view(b, agent="household", jobs=raw["jobs"], may_use=may_use, admin=admin,
                             visible=lambda s: dashboard_api.visible_conversation(s, user, sole_owner, username),
                             chat_id=lambda sid: sid[len(prefix):] if sid.startswith(prefix) else None,
                             job_label=dashboard_api.job_words, managed=lambda n: n in dashboard_api.MANAGED, own_agent=own_agent)


ALLOWED = {"start", "seconds", "kind", "label", "outcome", "why", "tools", "open", "used"}


def test_a_person_on_a_shared_agent_sees_their_own_chats_and_its_jobs(home):
    v = see(home, may_use=True, admin=False)
    labels = [(r["label"], r["outcome"], r["open"]) for r in v["runs"]]
    assert ("Chat reply", "done", "#/chat/household/chat1") in labels       # their own web chat, which opens
    assert not any(r["kind"] == "chat" and r["outcome"] == "queued" for r in v["runs"])   # Sam's Matrix chat: not theirs
    assert ("Tidy the brain (nightly)", "done", None) in labels
    assert ("Remind me about the dentist", "queued", None) in labels        # a routine on their own agent keeps its name
    assert ("House speaker", "working", None) in labels
    assert ("Check messages from the other agents", "stopped", None) in labels
    for r in v["runs"]:
        assert set(r) == ALLOWED and r["outcome"] in run_timeline.OUTCOMES


def test_tool_names_only_on_your_own_runs(home):
    shared = see(home, may_use=True, admin=False)                       # the household agent: names on your own chats only
    chat = max((r for r in shared["runs"] if r["open"] == "#/chat/household/chat1"), key=lambda r: r["tools"])
    assert (chat["tools"], chat["used"]) == (4, ["secret tool", "calendar", "web search"])   # deduped, in order of first use
    assert all(r["used"] is None for r in shared["runs"] if r["kind"] != "chat")
    mine = see(home, may_use=True, admin=False, sole_owner=True, own_agent=True)       # an agent that is yours alone: every run
    assert all(isinstance(r["used"], list) for r in mine["runs"])
    admin = see(home, may_use=False, admin=True, user="u-admin", username="admin")     # someone else's agent: counts only
    assert all(r["used"] is None for r in admin["runs"]) and max(r["tools"] for r in admin["runs"]) == 4
    assert "calendar" not in json.dumps(admin) and SECRET not in json.dumps(mine)


def test_sam_sees_their_matrix_chat_and_can_open_it(home):
    v = see(home, may_use=True, admin=False, user="u-sam", username="sam")
    chats = [(r["outcome"], r["why"], r["open"]) for r in v["runs"] if r["kind"] == "chat"]
    assert chats == [("queued", "ai_off", "#/chat/household")]


def test_the_admin_sees_every_run_but_no_content_and_opens_nothing(home):
    v = see(home, may_use=False, admin=True, user="u-admin", username="admin")
    assert {r["kind"] for r in v["runs"]} == {"chat", "job", "noticeboard", "voice"}
    assert len([r for r in v["runs"] if r["kind"] == "chat"]) == 3
    assert all(r["open"] is None for r in v["runs"])
    labels = [r["label"] for r in v["runs"]]
    assert "A routine someone asked for" in labels and not any("dentist" in l for l in labels)
    assert "Tidy the brain (nightly)" in labels                              # Logos's own jobs keep their names
    assert SECRET not in json.dumps(v)


def test_someone_with_no_claim_sees_nothing(home):
    assert see(home, may_use=False, admin=False)["runs"] == []


def test_stops_are_kept_for_a_week(tmp_path):
    clock = [NOW]
    a = Activity(tmp_path, clock=lambda: clock[0])
    a.stopped("alex")
    clock[0] += 8 * 86400
    a.stopped("alex")
    assert a.stops("alex") == [int(clock[0])]
    assert Activity(tmp_path).stops("alex") == [int(clock[0])]              # kept on disk
    assert a.stops("sam") == []


# ── the endpoint ──────────────────────────────────────────────────────────────

DEFS = {"alex": {"display_name": "Alex's agent", "owners": ["alex"]},
        "household": {"display_name": "Household agent", "owners": ["alex", "sam"]}}
USERS = {"u-alex": {"username": "alex", "role": "admin"}, "u-sam": {"username": "sam", "role": "user"}}


class Runtime:
    def defined(self):
        return sorted(DEFS)

    def load(self, name):
        return DEFS[name]


class Backend:
    runtime = Runtime()

    def list(self):
        return []


class Db:
    def get_user_by_id(self, uid):
        return USERS.get(uid)


@pytest.fixture
def api(home, monkeypatch):
    raw, _ = read(home)
    monkeypatch.setattr(dashboard_api, "auth_db", Db())
    monkeypatch.setattr(dashboard_api.agent_chat, "sync_definitions",
                        lambda rt, db: {n: dashboard_api.agent_chat.owners_of(d) for n, d in DEFS.items()})
    asked = []
    monkeypatch.setattr(run_timeline, "read", lambda rt, name, days: asked.append((name, days)) or raw)
    # The runs are built as of the fixture's day, not today's clock (they fell out of the window on 3 Dec)
    build = run_timeline.build
    monkeypatch.setattr(run_timeline, "build", lambda raw_, now, **kw: build(raw_, NOW + 3600, **kw))
    clock = SimpleNamespace(**{k: getattr(time, k) for k in dir(time) if not k.startswith("_")})
    clock.time = lambda: NOW + 3600
    monkeypatch.setattr(dashboard_api, "time", clock)

    def go(uid, path):
        @web.middleware
        async def as_user(request, handler):
            request["current_user"] = {"sub": uid, "role": USERS[uid]["role"]}
            return await handler(request)

        async def flow():
            app = web.Application(middlewares=[as_user])
            app["sandbox_backend"] = Backend()
            if getattr(go, "records", None) is not None:      # what handled each request (gateway/request_record.py)
                app["request_records"] = go.records
            dashboard_api.register(app)
            async with TestClient(TestServer(app)) as client:
                r = await client.get(path)
                return r.status, await r.json()
        return asyncio.run(flow())
    go.asked = asked
    return go


def test_endpoint_for_a_person_and_for_the_admin(api):
    status, body = api("u-sam", "/api/v2/agents/household/timeline?days=2")
    assert status == 200 and body["days"] == 2 and not body["admin_view"]
    assert [a["name"] for a in body["agents"]] == ["household"]
    assert api.asked[-1] == ("household", 2)
    assert api("u-sam", "/api/v2/agents/alex/timeline")[0] == 404          # not theirs, not the admin
    status, body = api("u-alex", "/api/v2/agents/alex/timeline?days=99")
    assert status == 200 and body["days"] == run_timeline.MAX_DAYS
    assert [(a["name"], a["yours"]) for a in body["agents"]] == [("alex", True), ("household", True)]
    assert SECRET not in json.dumps(body)


def test_endpoint_puts_the_request_records_beside_the_runs(api):
    """6 Dec: a spoken request Logos did itself is a row of its own; one the agent took is still its one row."""
    from gateway import request_record as rr
    b = run_timeline.build(api_raw(api), NOW + 3600)
    spoken = next(r for r in b["runs"] if r["kind"] == "voice")
    store = rr.Records(None, clock=lambda: NOW + 3600)
    store.add(rr.speaker_record(agent="household", device="kitchen", at=spoken["start"] - 2, seconds=5.0, tried=["timer"],
                                end="ok", handed=True, model="on"))
    store.add(rr.speaker_record(agent="household", device="kitchen", at=NOW - 1800, seconds=0.3, tried=["timer", "quick_command"],
                                handler="quick_command", end="logos"))
    store.add(rr.speaker_record(agent="alex", device="kitchen", at=NOW - 900, seconds=0.3, tried=["timer"], handler="timer",
                                end="logos"))                                   # another agent's: not in this timeline
    api.records = store
    status, body = api("u-sam", "/api/v2/agents/household/timeline?days=2")
    voice = [r for r in body["runs"] if r["kind"] == "voice"]
    assert status == 200 and sorted(r.get("detail") for r in voice) == ["Answered by Household agent", "Done by Logos (quick command)"]
    quick = next(r for r in voice if r["handled"] == "logos")
    assert quick["seconds"] == 0.3 and quick["steps"][-1] == "Answer: said aloud" and quick["label"] == "House speaker"
    assert SECRET not in json.dumps(body)


def api_raw(api):
    api("u-sam", "/api/v2/agents/household/timeline?days=2")
    return run_timeline.read(None, "household", 2)


def test_endpoint_admin_view_of_an_agent_that_is_not_theirs(api, monkeypatch):
    monkeypatch.setitem(DEFS, "sam", {"display_name": "Sam's agent", "owners": ["sam"]})
    status, body = api("u-alex", "/api/v2/agents/sam/timeline")
    assert status == 200 and body["admin_view"]
    assert all(r["open"] is None for r in body["runs"])
    assert "A routine someone asked for" in [r["label"] for r in body["runs"]]



def test_a_tool_logos_does_not_know_is_spelled_out_from_its_name():
    import json, subprocess, sys, tempfile, os
    code = run_timeline.READER.split("def at(s):")[0]           # the helpers only: word() and spell()
    ns = {}
    exec(compile(code.replace("SINCE = float(sys.argv[1])", "SINCE = 0").replace(
        "WORDS, PREFIXES, OTHER = json.loads(sys.argv[2]) if len(sys.argv) > 2 else ({}, {}, \"a tool\")",
        "WORDS, PREFIXES, OTHER = %r, %r, %r" % (run_timeline.TOOL_WORDS, run_timeline.TOOL_PREFIXES, run_timeline.OTHER_TOOL)), "r", "exec"), ns)
    w = ns["word"]
    assert w("todo_write") == "todo write" and w("mcp_weather_get_forecast") == "weather: get forecast"
    assert w("mcp_calendar_list_events") == "calendar" and w("web_search") == "web search"
    assert w("") == run_timeline.OTHER_TOOL and w("<script>") == "script"
