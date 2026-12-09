"""The agents tell Logos what they have parked (9 Dec): gateway/parked_work.py (the stored list and its path),
infra/agent-plugins/logos_parked.py (what an agent sends, and when), gateway/outage_rules.py (the rules, in one place)."""
import asyncio
import datetime as dt
import importlib.util
import json
import sys
import time
import types
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import alert_text, outage_rules, parked_work as pw, waiting_work as ww
from gateway import dashboard_api as d

ROOT = Path(__file__).resolve().parents[2]


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def lp():
    return _load(ROOT / "infra/agent-plugins/logos_parked.py", "logos_parked_under_test")


def _item(i=0, kind="message", **more):
    base = {"kind": kind, "key": f"{i:016x}", "since": time.time() - 60 - i, "until": time.time() + 3600}
    base["place" if kind == "message" else "name"] = "matrix" if kind == "message" else "weekly-digest"
    return {**base, **more}


# ── the store ────────────────────────────────────────────────────────────────

def test_a_report_replaces_the_agents_whole_set_in_one_go(tmp_path):
    s, now = pw.Store(tmp_path), time.time()
    assert s.accept("alex", 1, pw.clean([_item(1), _item(2), _item(3, "job")], now), now) == "kept"
    assert s.accept("house", 1, pw.clean([_item(9)], now), now) == "kept"
    assert sorted(r["key"] for r in s.rows(now) if r["agent"] == "alex") == [f"{i:016x}" for i in (1, 2, 3)]
    assert s.accept("alex", 2, pw.clean([_item(2)], now), now) == "kept"          # 1 and 3 are done: gone, with no "done" event
    assert [(r["agent"], r["key"]) for r in s.rows(now)] == [("house", f"{9:016x}"), ("alex", f"{2:016x}")]
    assert s.accept("alex", 3, [], now) == "kept" and [r["agent"] for r in s.rows(now)] == ["house"]
    assert set(s.reporters()) == {"alex", "house"}                              # an empty report still says: this agent reports


def test_an_older_report_arriving_late_is_dropped(tmp_path):
    s, now = pw.Store(tmp_path), time.time()
    s.accept("alex", 10, pw.clean([_item(1)], now), now)
    assert s.accept("alex", 10, [], now) == "old" and s.accept("alex", 9, [], now) == "old"
    assert len(s.rows(now)) == 1 and s.reporters()["alex"]["seq"] == 10


def test_reading_is_from_memory_until_a_report_changes_it(tmp_path):
    s, now = pw.Store(tmp_path), time.time()
    s.accept("alex", 1, pw.clean([_item(1)], now), now)
    for _ in range(500):                                   # the Models page asks every 2.5 s: twenty minutes of it
        s.rows(now); s.reporters()
    assert s.reads == 1
    s.accept("alex", 2, pw.clean([_item(1), _item(2)], now), now)
    assert len(s.rows(now)) == 2 and s.reads == 2
    again = pw.Store(tmp_path)                               # a restart: the list is still there
    assert len(again.rows(now)) == 2 and again.reporters()["alex"]["seq"] == 2


def test_two_hundred_items_are_one_transaction_and_a_hundred_agents_take_no_time(tmp_path):
    s, now = pw.Store(tmp_path), time.time()
    big = pw.clean([_item(i) for i in range(pw.MAX_ITEMS)], now)
    seen = []
    real = s._conn

    def counting():
        c = real()
        seen.append(c)
        return c
    s._conn = counting
    assert s.accept("alex", 1, big, now) == "kept" and len(seen) == 1            # one connection, one commit
    s._conn = real
    t0 = time.perf_counter()
    for n in range(100):
        s.accept(f"agent-{n}", 1, pw.clean([_item(n)], now), now)
    took = time.perf_counter() - t0
    assert took < 1.0 and len(s.reporters()) == 101, took
    assert len(s.rows(now)) == pw.MAX_ITEMS + 100


def test_rows_long_past_their_time_are_dropped_and_nothing_else(tmp_path):
    s, now = pw.Store(tmp_path), time.time()
    old = {"kind": "message", "key": "a" * 16, "label": "matrix", "since": now - 3 * 86400, "until": now - pw.PRUNE_AFTER - 10}
    late = {"kind": "message", "key": "b" * 16, "label": "matrix", "since": now - 50000, "until": now - 100}     # past 12 h: a note is owed, still shown
    s.accept("alex", 1, [old, late], now - 10)
    assert [r["key"] for r in s.rows(now)] == ["b" * 16]
    s.accept("gone", 1, [{"kind": "noticeboard", "key": "c" * 16, "label": "noticeboard-check", "since": now - 2 * 86400, "until": None}], now - pw.PRUNE_AFTER - 60)
    assert [r["agent"] for r in s.rows(now)] == ["alex"]                     # an agent silent for a day (removed): its rows are not shown


def test_only_the_known_fields_in_their_shapes_are_kept():
    now = time.time()
    assert pw.clean([_item(1), _item(2, "noticeboard", until=None)], now)[1]["until"] is None
    for bad in ([{**_item(1), "text": "hello"}], [{**_item(1), "session_id": "s"}], [{**_item(1), "kind": "other"}],
                [{**_item(1), "key": "!room:server"}], [{**_item(1), "key": "20251209_101500_abc"}], [{**_item(1), "place": "x" * 81}],
                [{**_item(1), "place": "!room:example.org\n"}], [{**_item(1), "since": "now"}], [{**_item(1), "since": now + 99999}],
                [_item(1), _item(1)], [_item(i) for i in range(pw.MAX_ITEMS + 1)], "items", [["a"]]):
        with pytest.raises(pw.Refused):
            pw.clean(bad, now)


def test_what_is_stored_has_no_session_and_no_text(tmp_path, lp):
    home = tmp_path / "home"
    (home / "cron").mkdir(parents=True)
    (home / "waitlist.json").write_text(json.dumps({"20251209_SECRETSESSION": {"platform": "matrix", "since": time.time() - 30, "text": "PRIVATE WORDS",
                                                                               "room": "!secretroom:example.org"}}))
    items = lp.snapshot(str(home), salt="salt")
    blob = json.dumps(items)
    assert "SECRETSESSION" not in blob and "PRIVATE" not in blob and "secretroom" not in blob
    s, now = pw.Store(tmp_path / "db"), time.time()
    s.accept("alex", 1, pw.clean(items, now), now)
    raw = b"".join(f.read_bytes() for f in (tmp_path / "db").iterdir())          # the database and its write-ahead log
    assert b"SECRETSESSION" not in raw and b"PRIVATE" not in raw and b"secretroom" not in raw and b"matrix" in raw


# ── the path ─────────────────────────────────────────────────────────────────

@pytest.fixture
def door(monkeypatch, tmp_path):
    monkeypatch.setattr(alert_text, "key", lambda env=None: b"test-key")
    defs = {"alex": {"owners": ["alex"]}, "house": {"owners": ["alex", "sam"], "role": "household"}}
    runtime = types.SimpleNamespace(defined=lambda: list(defs), load=lambda n: defs[n], env={"XDG_CONFIG_HOME": str(tmp_path)})
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)
    pw._recent.clear(); pw._defined.update(at=0.0, names=frozenset()); pw._stores.clear()

    def post(*bodies, raw=None):
        async def go():
            app = web.Application()
            pw.register(app)
            out = []
            async with TestClient(TestServer(app)) as c:
                for b in bodies:
                    r = await (c.post(pw.PATH, data=b) if isinstance(b, (bytes, str)) else c.post(pw.PATH, json=b))
                    out.append((r.status, await r.json()))
            return out
        return asyncio.run(go())
    return post, lambda: pw.store(runtime.env)


def _tok(a):
    return pw.token_for(a, key=b"test-key")


def test_any_agent_of_this_logos_reports_with_its_own_token_a_shared_one_too(door):
    post, store = door
    out = post({"agent": "alex", "token": _tok("alex"), "seq": 5, "items": [_item(1)]},
               {"agent": "house", "token": _tok("house"), "seq": 1, "items": [_item(2, "job"), _item(3, "noticeboard", until=None)]},
               {"agent": "alex", "token": _tok("house"), "seq": 6, "items": []},          # another agent's token
               {"agent": "ghost", "token": _tok("ghost"), "seq": 1, "items": []},         # no such agent here
               {"agent": "alex", "token": _tok("alex"), "seq": 4, "items": []},           # older than what is kept
               {"agent": "alex", "token": _tok("alex"), "seq": 7, "items": [{**_item(1), "text": "hi"}]},
               {"agent": "alex", "token": _tok("alex"), "seq": "7", "items": []},
               "not json")
    assert [s for s, _ in out] == [200, 200, 403, 403, 200, 400, 400, 400]
    assert out[0][1] == {"ok": True, "kept": 1, "old": False} and out[4][1]["old"] is True
    rows = store().rows(time.time())
    assert sorted((r["agent"], r["kind"]) for r in rows) == [("alex", "message"), ("house", "job"), ("house", "noticeboard")]


def test_too_large_and_too_often_are_refused_cheaply(door):
    post, store = door
    huge = json.dumps({"agent": "alex", "token": _tok("alex"), "seq": 1, "items": [], "pad": "x" * pw.MAX_BODY})
    assert post(huge)[0][0] == 413
    out = post(*[{"agent": "alex", "token": _tok("alex"), "seq": n + 1, "items": []} for n in range(pw.PER_MINUTE + 2)])
    assert [s for s, _ in out].count(200) == pw.PER_MINUTE and out[-1][0] == 429
    assert store().reporters()["alex"]["seq"] == pw.PER_MINUTE


def test_the_list_of_agents_is_not_read_for_every_report(monkeypatch, tmp_path):
    calls = []
    rt = types.SimpleNamespace(defined=lambda: calls.append(1) or ["alex"])
    pw._defined.update(at=0.0, names=frozenset())
    now = time.time()
    assert all(pw.is_defined(rt, "alex", now + n) for n in range(50)) and len(calls) == 1
    assert pw.is_defined(rt, "alex", now + pw.DEFINED_SECONDS + 1) and len(calls) == 2
    assert not pw.is_defined(rt, "new", now + pw.DEFINED_SECONDS + 5) and len(calls) == 3      # a name not known: one more look


# ── the agent's side ─────────────────────────────────────────────────────────

def _home(tmp_path, waiting=None, jobs=None, rerun="", conf=True, rules=None):
    home = tmp_path / "home"
    (home / "cron").mkdir(parents=True, exist_ok=True)
    (home / "waitlist.json").write_text(json.dumps(waiting or {}))
    (home / "cron" / "jobs.json").write_text(json.dumps({"jobs": jobs or []}))
    (home / ".rerun_after_outage").write_text(rerun)
    if conf:
        (home / ".env").write_text("LOGOS_PARKED_TOKEN=t0k\nLOGOS_PARKED_URL=http://logos/api/v2/agent-parked\nLOGOS_AGENT_NAME=alex\n")
    if rules is not None:
        (home / "outage_rules.json").write_text(json.dumps(rules))
    return str(home)


def _job(jid, name, at, detail="model_server_off", status="error", **more):
    return {"id": jid, "name": name, "last_status": status, "last_failure": {"at": at, "detail": detail}, **more}


def test_an_agents_snapshot_is_its_messages_its_queued_jobs_and_a_stopped_noticeboard_check(tmp_path, lp):
    noon = dt.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    at = (noon - dt.timedelta(minutes=30)).isoformat()
    home = _home(tmp_path, {"sess-1": {"platform": "matrix", "since": noon.timestamp() - 600}},
                 [_job("a1", "weekly-digest", at), _job("b2", "morning-briefing", at), _job("c3", "daily-question", at),
                  _job("d4", "noticeboard-check", at), _job("e5", "consolidate", at), _job("f6", "weekly-digest", at, detail="some other error"),
                  _job("g7", "script-only", at, no_agent=True), _job("h8", "fine-again", at, status="ok")], rerun=f"c3 {at}\n")
    got = lp.snapshot(home, noon.timestamp(), "salt")
    assert [(i["kind"], i.get("name") or i.get("place")) for i in got] == [("job", "weekly-digest"), ("message", "matrix"), ("noticeboard", "noticeboard-check")]
    job, msg, nb = got
    midnight = (noon.replace(hour=0) + dt.timedelta(days=1)).timestamp()
    assert job["until"] == midnight and msg["until"] == msg["since"] + 12 * 3600 and nb["until"] is None
    assert all(set(i) <= {"kind", "key", "place", "name", "since", "until"} and "sess-1" not in i["key"] for i in got)
    early = noon.replace(hour=8)                               # the nightly tidy: only before 09:00
    home2 = _home(tmp_path, jobs=[_job("e5", "consolidate", (early - dt.timedelta(hours=5)).isoformat())])
    assert [i["name"] for i in lp.snapshot(home2, early.timestamp(), "s")] == ["consolidate"]
    assert lp.snapshot(home2, early.replace(hour=9).timestamp(), "s") == []
    assert lp.snapshot(home2, (early + dt.timedelta(days=1)).timestamp(), "s") == []      # not on a later day


def test_the_snapshot_and_the_rerun_script_agree_on_which_jobs_wait(tmp_path, lp):
    ra = _load(ROOT / "infra/agent-jobs/rerun_after_outage.py", "rerun_under_test")
    noon = dt.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    at, yesterday = (noon - dt.timedelta(hours=1)).isoformat(), (noon - dt.timedelta(days=1)).isoformat()
    jobs = [_job("a1", "weekly-digest", at), _job("b2", "morning-briefing", at), _job("c3", "daily-question", at),
            _job("d4", "noticeboard-urgent", at), _job("e5", "consolidate", at), _job("f6", "weekly-digest", yesterday),
            _job("g7", "x", at, no_agent=True), _job("h8", "y", at, detail="boom"), _job("i9", "z", at, status="ok")]
    done = {f"c3 {at}"}
    home = _home(tmp_path, jobs=jobs, rerun="\n".join(done) + "\n")
    for when in (noon, noon.replace(hour=8), noon.replace(hour=23)):
        due = {jid for jid, _ in ra.due(jobs, when, done)}
        told = {j["id"] for j in jobs for i in lp.snapshot(home, when.timestamp(), "s")
                if i["kind"] == "job" and i["key"] == lp._key("s", "j", f"{j['id']} {j['last_failure']['at']}")}
        assert due == told and due


def test_nothing_is_sent_while_nothing_is_parked_and_nothing_changed(tmp_path, lp):
    sent = []
    post = lambda url, body: sent.append(body) or True
    home, now = _home(tmp_path), time.time()
    assert lp.report(home, now, post) == "sent" and sent[0]["items"] == [] and sent[0]["agent"] == "alex"     # the first ever: Logos learns it reports
    assert [lp.report(home, now + n * 300, post) for n in range(1, 200)] == ["same"] * 199 and len(sent) == 1   # sixteen hours of the five-minute job
    assert lp.report(_home(tmp_path / "x", conf=False), now, post) == "off" and len(sent) == 1                  # not set up here: silent


def test_a_change_is_one_report_and_a_heartbeat_only_while_something_waits(tmp_path, lp):
    sent = []
    post = lambda url, body: sent.append(body) or True
    home, now = _home(tmp_path), time.time()
    lp.report(home, now, post)
    Path(home, "waitlist.json").write_text(json.dumps({"s1": {"platform": "matrix", "since": now}}))
    assert lp.report(home, now + 1, post) == "sent" and len(sent[-1]["items"]) == 1 and sent[-1]["seq"] > sent[0]["seq"]
    assert lp.report(home, now + 2, post) == "same" and lp.report(home, now + lp.HEARTBEAT - 5, post) == "same"
    assert lp.report(home, now + 1 + lp.HEARTBEAT, post) == "sent" and len(sent) == 3                          # still there: every ten minutes
    Path(home, "waitlist.json").write_text("{}")
    assert lp.report(home, now + 700, post) == "sent" and sent[-1]["items"] == [] and len(sent) == 4            # answered: told once
    assert lp.report(home, now + 5000, post) == "same" and len(sent) == 4
    assert sent[1]["items"][0]["key"] == sent[2]["items"][0]["key"]                                              # the same item keeps its key


def test_a_report_that_fails_is_carried_by_the_next_and_never_raises(tmp_path, lp):
    home, now = _home(tmp_path, {"s1": {"platform": "matrix", "since": time.time()}}), time.time()

    def down(url, body):
        raise OSError("no route")
    assert lp.report(home, now, down) == "failed"
    sent = []
    assert lp.report(home, now + 1, lambda u, b: sent.append(b) or True) == "sent" and len(sent[0]["items"]) == 1
    assert lp.report(home, now + 2, lambda u, b: False) == "same"


def test_a_burst_of_changes_is_one_report_on_another_thread(lp):
    calls = []
    t0 = time.perf_counter()
    for _ in range(50):
        lp.poke("/nowhere", delay=0.05, report_fn=lambda home: calls.append(home))
    assert time.perf_counter() - t0 < 0.05 and calls == []          # poke returns at once
    time.sleep(0.2)
    assert calls == ["/nowhere"]
    lp.poke("/nowhere", delay=0.01, report_fn=lambda home: (_ for _ in ()).throw(RuntimeError("x")))   # a failing report harms nothing
    time.sleep(0.05)
    lp.poke("/again", delay=0.01, report_fn=lambda home: calls.append(home)); time.sleep(0.05)
    assert calls == ["/nowhere", "/again"]


def test_the_payload_is_small(tmp_path, lp):
    now = time.time()
    home = _home(tmp_path, {f"session-{n}": {"platform": "matrix", "since": now - n} for n in range(300)})
    items = lp.snapshot(home, now, "salt")
    body = json.dumps({"agent": "alex", "token": "t" * 64, "seq": int(now * 1000), "items": items})
    assert len(items) == lp.MAX_ITEMS == pw.MAX_ITEMS and len(body) < pw.MAX_BODY
    assert pw.clean(items, now)                                      # what the agent sends is what Logos accepts
    assert lp.HEARTBEAT == pw.HEARTBEAT


# ── the rules, in one place ──────────────────────────────────────────────────

def test_the_rules_are_logoss_and_both_agent_files_read_them(tmp_path, lp, monkeypatch):
    assert lp.DEFAULT_RULES == outage_rules.RULES == json.loads(outage_rules.text())
    assert lp.rules(str(tmp_path)) == outage_rules.RULES                                   # no file: as every agent had them
    ra = _load(ROOT / "infra/agent-jobs/rerun_after_outage.py", "rerun_defaults")
    assert ra.NOT_QUEUED == tuple(outage_rules.RULES["not_queued"]) and ra.UNTIL == {"consolidate": 9} and ra.DAYS == {}
    changed = {"message_max_age_s": 3600, "jobs": {"default": {"days": 0, "before_hour": 24}, "weekly-digest": {"days": 6, "before_hour": 24},
                                                   "consolidate": {"days": 0, "before_hour": 7}}, "not_queued": ["only-this"]}
    (tmp_path / "outage_rules.json").write_text(json.dumps(changed))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    ra2 = _load(ROOT / "infra/agent-jobs/rerun_after_outage.py", "rerun_with_file")
    ra2.HOME = str(tmp_path); ra2._rules()
    assert ra2.NOT_QUEUED == ("only-this",) and ra2.UNTIL == {"consolidate": 7} and ra2.DAYS == {"weekly-digest": 6}
    noon = dt.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    three_days = (noon - dt.timedelta(days=3)).isoformat()
    jobs = [_job("a1", "weekly-digest", three_days), _job("c3", "daily-question", three_days)]
    assert [j for j, _ in ra2.due(jobs, noon, set())] == ["a1"]                               # a per-job window in days is one line of the table
    home = _home(tmp_path / "h", {"s": {"platform": "matrix", "since": noon.timestamp()}}, jobs, rules=changed)
    got = lp.snapshot(home, noon.timestamp(), "s")
    assert [(i["kind"], i.get("name")) for i in got] == [("job", "weekly-digest"), ("message", None)]
    assert got[1]["until"] == got[1]["since"] + 3600
    wl = _load(ROOT / "infra/agent-plugins/logos-waitlist/__init__.py", "waitlist_with_file")
    assert wl.MAX_AGE == 3600 and wl.NOT_QUEUED == ("only-this",)


def test_an_agent_made_again_gets_the_helper_the_rules_the_token_and_the_one_path():
    from gateway import agent_runtime
    src = (ROOT / "gateway/agent_runtime.py").read_text()
    assert (ROOT / "infra/agent-plugins" / agent_runtime.PARKED_HELPER).is_file() and agent_runtime.PARKED_HELPER not in agent_runtime.LOGOS_PLUGINS
    assert 'self.put(home, f"plugins/{PARKED_HELPER}"' in src and "self.put(home, orules.FILE, orules.text())" in src
    import yaml
    for name in ("policy.yaml", "boundary.yaml"):
        rule = yaml.safe_load((ROOT / "infra/agent-image" / name).read_text())["network_policies"]["parked_work"]["endpoints"][0]
        assert rule["rules"] == [{"allow": {"method": "POST", "path": pw.PATH}}] and rule["protocol"] == "rest"
    from gateway.auth import middleware
    assert pw.PATH in (ROOT / "gateway/auth/middleware.py").read_text()
    assert pw.uses_parked({"name": "x"}) and pw.uses_parked({"owners": ["a", "b"], "role": "household"}) and not pw.uses_parked({"sandbox": False})


# ── the list the page is sent ────────────────────────────────────────────────

def test_the_page_gets_the_told_rows_in_words_and_an_agent_not_heard_from_is_said_so(tmp_path):
    ww.forget()
    s = pw.Store(tmp_path)
    noon = dt.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    now = noon.timestamp()
    midnight = (noon.replace(hour=0) + dt.timedelta(days=1)).timestamp()
    s.accept("alex", 1, [{"kind": "message", "key": "a" * 16, "label": "matrix", "since": now - 600, "until": now - 600 + 43200},
                         {"kind": "job", "key": "b" * 16, "label": "weekly-digest", "since": now - 1800, "until": midnight},
                         {"kind": "job", "key": "c" * 16, "label": "consolidate", "since": now - 9 * 3600, "until": noon.replace(hour=9).timestamp()},
                         {"kind": "noticeboard", "key": "d" * 16, "label": "noticeboard-check", "since": now - 1200, "until": None}], now)
    s.accept("house", 1, [{"kind": "message", "key": "e" * 16, "label": "matrix", "since": now - 50000, "until": now - 6800}], now - pw.QUIET_AFTER - 60)
    ww._names.update(alex="Alex's agent", house="Household")
    rows = ww.cached(s, now)
    assert [(r["agent"], r["kind"], r["what"]) for r in rows] == [
        ("Household", "message", "a message in Matrix"), ("Alex's agent", "message", "a message in Matrix"),
        ("Alex's agent", "job", "consolidate"), ("Alex's agent", "job", "weekly-digest"), ("Alex's agent", "noticeboard", "a noticeboard check")]
    by = {(r["agent"], r["what"]): r for r in rows}
    assert by[("Alex's agent", "weekly-digest")]["next"] == "when the AI computer is back, today"
    assert by[("Alex's agent", "consolidate")]["next"] == "when the AI computer is back, before 09:00"
    assert by[("Alex's agent", "a noticeboard check")]["next"] == ww.NEXT_NOTICEBOARD
    quiet = by[("Household", "a message in Matrix")]
    assert quiet["quiet"] and quiet["heard"] == now - pw.QUIET_AFTER - 60 and quiet["next"].startswith("a note instead of an answer")
    assert not by[("Alex's agent", "weekly-digest")]["quiet"]
    view = ww.view(rows, False)
    assert view["parked_kinds"] == {"message": 2, "job": 2, "noticeboard": 1} and view["parked"] == []
    ww.forget()


class _NoContainers:
    """A runtime whose helper container must not be started for an agent that reports."""
    def __init__(self, names, answers=None):
        self.names, self.answers, self.read = names, answers or {}, []
        self.runner = types.SimpleNamespace(run=self._run)

    def _run(self, args, **kw):
        volume = next(a for a in args if str(a).startswith("logos-home-")).split(":")[0]
        self.read.append(volume.replace("logos-home-", ""))
        return types.SimpleNamespace(returncode=0, stdout=self.answers.get(self.read[-1], ""), stderr="")

    def defined(self):
        return list(self.names)

    def load(self, name):
        return {"display_name": name.title()}


def test_only_an_agent_that_never_reported_is_read_the_old_way_and_rarely(tmp_path, monkeypatch):
    from gateway import agent_stats
    ww.forget()
    s, now = pw.Store(tmp_path), time.time()
    s.accept("alex", 1, [{"kind": "message", "key": "a" * 16, "label": "matrix", "since": now - 60, "until": now + 999}], now)
    read = []
    old = json.dumps({"waiting": [["matrix", now - 100]], "jobs": {}, "rerun": []})
    monkeypatch.setattr(agent_stats, "_run", lambda rt, volume, *a, **k: read.append(volume) or old)
    rt = _NoContainers(["alex", "old-one"])
    assert ww.stale(now)
    rows = ww.refresh(rt, now, s)
    assert read == ["logos-home-old-one"]                                    # never the agent that reports
    assert sorted((r["agent"], r["kind"]) for r in rows) == [("Alex", "message"), ("Old-One", "message")]
    reads = s.reads
    for n in range(1, 100):                                                  # the page's poll: nothing is read, nothing is started
        assert not ww.stale(now + n * 2.5) and len(ww.cached(s, now + n * 2.5)) == 2
    assert read == ["logos-home-old-one"] and s.reads == reads
    assert ww.stale(now + ww.FALLBACK_SECONDS)
    s.accept("old-one", 1, [], now + 10)                                     # made again: it reports (nothing parked)
    assert [r["agent"] for r in ww.cached(s, now + 11)] == ["Alex"]          # its old rows are gone at once
    ww.refresh(rt, now + ww.FALLBACK_SECONDS + 1, s)
    assert read == ["logos-home-old-one"]                                    # and it is never read the old way again
    ww.forget()
