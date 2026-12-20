"""F42: the activity counter, the Prometheus /metrics endpoint and the Agents-today numbers."""
import asyncio
import json
import stat
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import activity, alert_text, metrics


# ── the counter ──────────────────────────────────────────────────────────────────────────────

def test_counts_messages_per_agent_and_day_and_survives_a_restart(tmp_path):
    now = [1_795_400_000.0]                                    # 23 Nov 2026
    a = activity.Activity(tmp_path, clock=lambda: now[0])
    a.record("gary", "$1")
    a.record("gary", "$2")
    a.record("gary", "$2")                                     # the same note again: counted once
    a.record("household", "$3")
    now[0] += 86400
    a.record("gary", "$4")
    assert a.today("gary") == {"messages": 1, "last": int(now[0])} and a.total("gary") == 3
    now[0] -= 86400
    assert a.today("gary")["messages"] == 2 and a.today("household")["messages"] == 1
    b = activity.Activity(tmp_path, clock=lambda: now[0])      # a new start reads what was kept
    assert b.today("gary")["messages"] == 2 and b.total("gary") == 3 and b.last_ever("gary") == int(now[0]) + 86400
    assert stat.S_IMODE((tmp_path / "activity.json").stat().st_mode) == 0o600


def test_only_numbers_are_kept(tmp_path):
    a = activity.Activity(tmp_path)
    a.record("gary", "$secret-looking-event-id")
    saved = (tmp_path / "activity.json").read_text()
    assert "secret-looking" not in saved and set(json.loads(saved)) == {"days", "totals", "stops"}   # stops: times only (S6.6)


def test_old_days_are_dropped(tmp_path):
    now = [1_795_400_000.0]
    a = activity.Activity(tmp_path, clock=lambda: now[0])
    for _ in range(70):
        a.record("gary")
        now[0] += 86400
    assert len(a.data["days"]) == activity.KEEP_DAYS and a.total("gary") == 70


def test_a_note_from_an_agent_is_counted_never_its_text(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app = web.Application()
    alert_text.register(app)
    app["activity"] = activity.Activity(tmp_path)

    async def run():
        async with TestClient(TestServer(app)) as c:
            r = await c.post(alert_text.PATH, json={"agent": "gary", "token": alert_text.token_for("gary"),
                                                    "event_id": "$e1", "text": "The dentist is at 10:30"})
            bad = await c.post(alert_text.PATH, json={"agent": "gary", "token": "wrong", "event_id": "$e2", "text": "x"})
            return r.status, bad.status
    assert asyncio.run(run()) == (200, 403)
    assert app["activity"].today("gary")["messages"] == 1                # the refused note is not counted
    assert "dentist" not in (tmp_path / "activity.json").read_text()


# ── each person's own chats (5 Dec) ──────────────────────────────────────────────────────────

def test_a_shared_agent_counts_per_person_only_in_their_chats(tmp_path):
    now = [1_795_400_000.0]
    a = activity.Activity(tmp_path, clock=lambda: now[0])
    assert a.record("household", "$1")
    a.seen_by("household", ["alex"])                         # Alex's own chat with it
    now[0] += 60
    assert a.record("household", "$2")
    a.seen_by("household", ["alex", "sam"])                  # the household group
    assert not a.record("household", "$2")                   # a repeat is not counted again
    assert a.today("household")["messages"] == 2              # household-wide stays (Prometheus, Activity page)
    assert a.today_for("household", "alex") == {"messages": 2, "last": int(now[0])}
    assert a.today_for("household", "sam") == {"messages": 1, "last": int(now[0])}
    assert a.today_for("household", "robin") == {"messages": 0, "last": 0}
    now[0] += 86400
    assert a.today_for("household", "sam")["messages"] == 0 and a.last_ever_for("household", "sam") == int(now[0]) - 86400
    b = activity.Activity(tmp_path, clock=lambda: now[0])     # kept over a restart
    assert b.last_ever_for("household", "alex") == int(now[0]) - 86400


def test_agent_rows_for_a_person_use_their_own_counts(tmp_path):
    a = activity.Activity(tmp_path)
    a.record("household", "$1")
    a.seen_by("household", ["alex"])
    app = {"activity": a, "sandbox_backend": None}
    names = {"household": {"definition": {"display_name": "Home"}}}
    alex = asyncio.run(metrics.agent_rows(app, names, person="alex"))[0]
    sam = asyncio.run(metrics.agent_rows(app, names, person="sam"))[0]
    everyone = asyncio.run(metrics.agent_rows(app, names))[0]
    assert (alex["messages"], sam["messages"], everyone["messages"]) == (1, 0, 1)
    assert sam["last"] == 0 and not sam["today"] and alex["today"]


class FakeMatrix:
    def __init__(self):
        self.asked = 0
        self.rooms = {"!alex-chat:example.org": {"@alex:example.org": "join", "@household-agent:example.org": "join"},
                      "!group:example.org": {"@alex:example.org": "join", "@sam:example.org": "join",
                                             "@robin:example.org": "invite", "@household-agent:example.org": "join"}}

    def members(self, agent, room):
        self.asked += 1
        return self.rooms.get(room)


def note_app(tmp_path, monkeypatch, matrix):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app = web.Application()
    alert_text.register(app)
    app["alert_room_people"] = alert_text.RoomPeople(lambda: matrix)
    app["activity"] = activity.Activity(tmp_path)
    return app


def test_a_note_counts_for_the_people_in_its_room(tmp_path, monkeypatch):
    m = FakeMatrix()
    app = note_app(tmp_path, monkeypatch, m)
    monkeypatch.setattr(alert_text, "user_by_name", lambda who: {"Sam": "sam"}.get(who))
    tok = alert_text.token_for("household")

    async def run():
        async with TestClient(TestServer(app)) as c:
            async def post(eid, **extra):
                r = await c.post(alert_text.PATH, json={"agent": "household", "token": tok, "event_id": eid, "text": "hi", **extra})
                assert r.status == 200
                for t in list(app["alert_count_tasks"]):
                    await t
            await post("$1", room="!alex-chat:example.org")
            await post("$2", room="!group:example.org")
            await post("$3", room="!group:example.org")
            await post("$4", room="!not-in-it:example.org")             # a room the agent is not in: no one
            await post("$5")                                           # an older plugin: household-wide only
            await post("$6", room="!group:example.org", speaker={"who": "Sam", "late": False})   # recognised: Sam only
            await post("$7", room="!group:example.org", speaker={"who": "", "late": False})      # not recognised: no one
    asyncio.run(run())
    a = app["activity"]
    assert a.today("household")["messages"] == 7
    assert a.today_for("household", "alex")["messages"] == 3
    assert a.today_for("household", "sam")["messages"] == 3
    assert a.today_for("household", "robin")["messages"] == 0             # only invited: not theirs yet
    assert a.today_for("household", "household-agent")["messages"] == 0
    assert m.asked == 3                                                    # each room's members asked once, then kept
    assert "example.org" not in (tmp_path / "activity.json").read_text()  # no room ids kept


# ── the endpoint ─────────────────────────────────────────────────────────────────────────────

ROWS = [{"agent": "gary", "name": "Gary's agent", "ready": True, "messages": 5, "last": 1_795_400_000, "total": 120, "today": True},
        {"agent": "bela", "name": "Béla's agent", "ready": False, "messages": 0, "last": 0, "total": 3, "today": False}]


def test_the_exposition_has_numbers_only():
    text = metrics.render(ROWS, True, {"services": True, "backups": False}, {"commit": "abc1234"})
    assert 'logos_agent_up{agent="gary"} 1' in text and 'logos_agent_up{agent="bela"} 0' in text
    assert 'logos_agent_messages_today{agent="gary"} 5' in text
    assert 'logos_agent_messages_total{agent="gary"} 120' in text
    assert 'logos_agent_last_message_timestamp_seconds{agent="bela"} 0' in text
    assert "logos_model_up 1" in text and 'logos_widget_needs{widget="services"} 1' in text
    assert "# TYPE logos_agent_messages_total counter" in text and 'logos_info{version="abc1234"} 1' in text
    assert "Béla" not in text and "Gary's" not in text                       # display names are not exported
    assert "logos_model_up" not in metrics.render(ROWS, None, {}, {})        # no local model: no metric


@pytest.fixture
def app(tmp_path, monkeypatch):
    role = {"role": "admin"}
    from gateway import dashboard_api
    monkeypatch.setattr(dashboard_api, "_user", lambda request: {"id": "1", "username": "x", "role": role["role"]})
    monkeypatch.setattr("gateway.auth.middleware.require_csrf", lambda f: f)

    async def rows(app, names=None, person=None):
        return ROWS

    async def model(app, names=None):
        return True
    monkeypatch.setattr(metrics, "agent_rows", rows)
    monkeypatch.setattr(metrics, "model_up", model)
    a = web.Application()
    metrics.register(a, tmp_path / "metrics.json")
    a["role"] = role
    return a


def scenario(app, *rounds):
    """Each round is a list of steps; all of them run on one event loop (an app belongs to one)."""
    async def run():
        out = []
        async with TestClient(TestServer(app)) as c:
            for steps in rounds:
                got = []
                for role, method, path, body, headers in steps:
                    app["role"]["role"] = role
                    r = await c.request(method, path, json=body, headers=headers or {})
                    got.append((r.status, await r.json() if r.content_type == "application/json" else await r.text()))
                out.append(got)
        return out
    return asyncio.run(run())


def test_off_by_default_then_on_with_a_token_shown_once(app, tmp_path):
    async def run():
        async with TestClient(TestServer(app)) as c:
            app["role"]["role"] = "admin"
            off = (await c.get("/metrics")).status, (await (await c.get("/api/v2/metrics")).json())["enabled"]
            on = await (await c.put("/api/v2/metrics", json={"enabled": True})).json()
            token = on["token"]
            saved = (tmp_path / "metrics.json").read_text()
            app["role"]["role"] = "user"
            good = await c.get("/metrics", headers={"Authorization": f"Bearer {token}"})
            wrong = await c.get("/metrics", headers={"Authorization": "Bearer wrong"})
            none = await c.get("/metrics")
            app["role"]["role"] = "admin"
            status = await (await c.get("/api/v2/metrics")).json()
            return off, on, saved, good.status, await good.text(), wrong.status, none.status, status
    off, on, saved, good, text, wrong, none, status = asyncio.run(run())
    assert off == (404, False) and on["enabled"] and len(on["token"]) >= 40
    assert on["token"] not in saved and stat.S_IMODE((tmp_path / "metrics.json").stat().st_mode) == 0o600
    assert good == 200 and 'logos_agent_messages_today{agent="gary"} 5' in text
    assert (wrong, none) == (404, 404)                                         # wrong or no token: not there
    assert status["enabled"] is True and "token" not in status


def test_turning_it_off_forgets_the_token_and_on_again_is_a_new_one(app):
    async def run():
        async with TestClient(TestServer(app)) as c:
            t1 = (await (await c.put("/api/v2/metrics", json={"enabled": True})).json())["token"]
            off = await (await c.put("/api/v2/metrics", json={"enabled": False})).json()
            gone = (await c.get("/metrics", headers={"Authorization": f"Bearer {t1}"})).status
            t2 = (await (await c.put("/api/v2/metrics", json={"enabled": True})).json())["token"]
            old = (await c.get("/metrics", headers={"Authorization": f"Bearer {t1}"})).status
            new = (await c.get("/metrics", headers={"Authorization": f"Bearer {t2}"})).status
            return off["enabled"], gone, t1 != t2, old, new
    assert asyncio.run(run()) == (False, 404, True, 404, 200)


def test_rotating_gives_a_new_token_and_the_old_stops_working(app):
    async def run():
        async with TestClient(TestServer(app)) as c:
            t1 = (await (await c.put("/api/v2/metrics", json={"enabled": True})).json())["token"]
            t2 = (await (await c.put("/api/v2/metrics", json={"enabled": True, "rotate": True})).json())["token"]
            return [(await c.get("/metrics", headers={"Authorization": f"Bearer {t}"})).status for t in (t1, t2)]
    assert asyncio.run(run()) == [404, 200]


def test_only_whoever_manages_logos_switches_it(app):
    async def run():
        async with TestClient(TestServer(app)) as c:
            app["role"]["role"] = "user"
            return [(await c.get("/api/v2/metrics")).status, (await c.put("/api/v2/metrics", json={"enabled": True})).status,
                    (await c.get("/metrics")).status]
    assert asyncio.run(run()) == [403, 403, 404]


# ── the Agents-today widget ──────────────────────────────────────────────────────────────────

def test_the_agents_widget_is_per_person_and_needs_no_setup(monkeypatch, tmp_path):
    from gateway import dashboard_api, widgets as w

    async def visible(request, username):
        return {"gary": {"definition": {}}} if username == "gary" else {"household": {"definition": {}}}

    asked = []

    async def rows(app, names=None, person=None):
        asked.append(person)
        return [r for r in ROWS if r["agent"] in (names or {})] or [dict(ROWS[0], agent="household", name="Household agent")]

    async def model(app, names=None):
        return False
    monkeypatch.setattr(dashboard_api, "_visible_agents", visible)
    monkeypatch.setattr(metrics, "agent_rows", rows)
    monkeypatch.setattr(metrics, "model_up", model)
    who = {"username": "gary", "role": "user", "id": "1"}
    monkeypatch.setattr(w, "_who", lambda request: who)
    a = web.Application()
    w.register(a, tmp_path / "widgets.json")

    async def run():
        async with TestClient(TestServer(a)) as c:
            listing = (await (await c.get("/api/v2/widgets")).json())["widgets"]
            mine = await (await c.get("/api/v2/widgets/agents")).json()
            who["username"] = "bela"
            hers = await (await c.get("/api/v2/widgets/agents")).json()
            return listing, mine, hers
    listing, mine, hers = asyncio.run(run())
    entry = next(k for k in listing if k["id"] == "agents")
    assert entry["set_up"] and entry["who"] == "home"
    assert [i["agent"] for i in mine["items"]] == ["gary"] and [i["agent"] for i in hers["items"]] == ["household"]
    assert mine["state"] == "ok" and mine["summary"] == "AI computer off" and mine["model_up"] is False
    assert asked == ["gary", "bela"]                                         # each counted in their own chats only


def test_vault_numbers_are_counts_only_and_agents_without_a_vault_are_left_out():
    text = metrics.render(ROWS, None, {}, {}, {ROWS[0]["agent"]: {"files": 4, "bytes": 2048, "oldest": 100, "newest": 200, "state_new": 1, "state_done": 3},
                                               "other": None})
    assert f'logos_vault_files{{agent="{ROWS[0]["agent"]}"}} 4' in text and f'logos_vault_bytes{{agent="{ROWS[0]["agent"]}"}} 2048' in text
    assert f'logos_vault_files_by_state{{agent="{ROWS[0]["agent"]}",state="new"}} 1' in text and 'state="failed"} 0' in text
    assert 'agent="other"' not in text and "logos_vault" not in metrics.render(ROWS, None, {}, {})


def test_the_vault_helper_output_is_read_and_cached(monkeypatch):
    from gateway import vault_stats
    assert vault_stats.parse("files 3\nbytes 900\noldest 5\nnewest 9\nstate_new 1\nstate_done 2\n") == {"files": 3, "bytes": 900, "oldest": 5, "newest": 9, "state_new": 1, "state_done": 2}
    assert vault_stats.parse("") is None and vault_stats.parse("garbage") is None
    calls = []

    class R:
        def run(self, argv):
            calls.append(argv[1])
            return types.SimpleNamespace(returncode=0, stdout="files 2\nbytes 10\n")
    rt = types.SimpleNamespace(runner=R())
    vault_stats._cache.clear()
    assert vault_stats.read(rt, "gary", now=1000)["files"] == 2 and vault_stats.read(rt, "gary", now=1100)["files"] == 2
    assert calls == ["volume", "run"]                                  # the second read came from the cache
    seen = []
    vault_stats._cache.clear()

    class R2:
        def run(self, argv):
            seen.append(argv)
            return types.SimpleNamespace(returncode=0, stdout="files 0\n")
    vault_stats.read(types.SimpleNamespace(runner=R2()), "x", now=1)
    run = seen[1]
    assert run[run.index("--entrypoint") + 1] == "sh" and "--network" in run and run[run.index("-v") + 1].endswith(":ro")   # alpine/git's entrypoint is git: sh must be asked for
    assert vault_stats.read(rt, "gary", now=1400) is not None and calls.count("run") == 2


def test_the_model_queue_and_disk_numbers():
    text = metrics.render(ROWS, True, {}, {}, {ROWS[0]["agent"]: {"files": 0, "home_kb": 2048}},
                          {"off": False, "off_since": None, "queue": {"running": 1, "waiting": 2, "slots": 2, "tokens_running": 9000, "window": 96512,
                                                                         "served": 40, "queued": 7, "wait_avg_s": 3.2, "wait_max_s": 61.5}})
    for line in ("logos_model_server_off 0", "logos_model_requests_waiting 2", "logos_model_requests_running 1", "logos_model_slots 2",
                 "logos_model_context_window_tokens 96512", "logos_model_requests_served_total 40", "logos_model_wait_seconds_max 61.5",
                 "logos_model_server_off_since_timestamp_seconds 0", f'logos_agent_home_bytes{{agent="{ROWS[0]["agent"]}"}} 2097152'):
        assert line in text, line
    assert "# TYPE logos_model_requests_served_total counter" in text
    off = metrics.render(ROWS, False, {}, {}, None, {"off": True, "off_since": 1795470000, "queue": None})
    assert "logos_model_server_off 1" in off and "logos_model_server_off_since_timestamp_seconds 1795470000" in off and "logos_model_requests_waiting" not in off
    assert "logos_model_server_off" not in metrics.render(ROWS, None, {}, {})              # no guard: nothing invented


def test_jobs_script_reads_hermes_history_and_the_numbers_render(tmp_path):
    import json as _j, sqlite3, subprocess, sys as _s, time as _t
    from datetime import datetime, timezone
    from gateway import agent_stats, model_guard
    (tmp_path / "cron").mkdir()
    (tmp_path / "cron" / "jobs.json").write_text(_j.dumps({"jobs": [{"id": "a1", "name": "brain-commit"}, {"id": "b2", "name": "morning-briefing"}]}))
    db = sqlite3.connect(tmp_path / "cron" / "executions.db")
    db.execute("create table executions (id text, job_id text, status text, finished_at text, claimed_at text, error text)")
    iso = lambda ago: datetime.fromtimestamp(_t.time() - ago, timezone.utc).isoformat()
    for i, (job, status, ago) in enumerate([("a1", "completed", 7200), ("a1", "completed", 600), ("b2", "completed", 3000), ("b2", "failed", 100),
                                            ("b2", "running", 50), ("zz", "completed", 10), ("a1", "completed", 3 * 86400)]):
        db.execute("insert into executions values (?,?,?,?,?,?)", (str(i), job, status, iso(ago), iso(ago), "boom" if status == "failed" else None))
    for i, ago in enumerate((400, 300)):                                             # refused: the AI computer was off (20 Dec)
        db.execute("insert into executions values (?,?,?,?,?,?)", (f"o{i}", "a1", "failed", iso(ago), iso(ago), "RuntimeError: HTTP 503: " + model_guard.OFF_MESSAGE))
    db.commit(); db.close()
    out = subprocess.run([_s.executable, "-c", agent_stats._JOBS.replace("/opt/data", str(tmp_path))], capture_output=True, text=True, check=True).stdout
    got = agent_stats.parse_jobs(out)
    assert set(got) == {"brain-commit", "morning-briefing"}                          # a job that is no longer listed is left out
    assert got["brain-commit"]["runs24"] == 2 and got["brain-commit"]["failed"] == 0 and got["brain-commit"]["fail24"] == 0
    assert got["brain-commit"]["off24"] == 2 and got["morning-briefing"]["off24"] == 0
    assert got["morning-briefing"]["failed"] == 1 and got["morning-briefing"]["fail24"] == 1 and got["morning-briefing"]["runs24"] == 2   # "running" is not counted
    assert 0 < got["morning-briefing"]["ok"] < got["morning-briefing"]["last"]
    text = metrics.render(ROWS, None, {}, {}, None, None, {"jobs": {ROWS[0]["agent"]: got}})
    a = ROWS[0]["agent"]
    assert f'logos_job_last_run_failed{{agent="{a}",job="morning-briefing"}} 1' in text and f'logos_job_runs_24h{{agent="{a}",job="brain-commit"}} 2' in text
    assert f'logos_job_failures_24h{{agent="{a}",job="brain-commit"}} 0' in text
    assert f'logos_job_model_off_24h{{agent="{a}",job="brain-commit"}} 2' in text


def test_a_routine_someone_asked_for_is_never_named_in_the_metrics(tmp_path):
    """4 Dec: as on the Activity timeline, only Logos's own jobs are named; a person's routine gets a steady code."""
    a = ROWS[0]["agent"]
    one = {"last": 5, "ok": 5, "failed": 0, "runs24": 1, "fail24": 0}
    jobs = {"jobs": {a: {"dentist-reminder-for-sam": one, "morning-briefing": one}}}
    key = metrics.label_key(tmp_path / "m.json")
    assert key == metrics.label_key(tmp_path / "m.json")                    # made once, kept
    text = metrics.render(ROWS, None, {}, {}, None, None, jobs, key)
    assert "dentist" not in text and "for-sam" not in text
    assert f'logos_job_runs_24h{{agent="{a}",job="morning-briefing"}} 1' in text
    code = metrics.job_label(a, "dentist-reminder-for-sam", key)
    assert code.startswith("routine-") and len(code) == 16 and f'job="{code}"' in text
    assert text == metrics.render(ROWS, None, {}, {}, None, None, jobs, key)  # the same code every time
    assert metrics.job_label("other", "dentist-reminder-for-sam", key) != code
    assert "dentist" not in metrics.render(ROWS, None, {}, {}, None, None, jobs)   # no key: still not named


def test_brain_sync_and_noticeboard_numbers_and_the_helpers_are_read_only():
    from gateway import agent_stats
    assert agent_stats.parse_brain("pages 5\nkb 780\nlast_commit 1795460408\nconflicts 0\n") == {"pages": 5, "kb": 780, "last_commit": 1795460408, "conflicts": 0}
    assert agent_stats.parse_brain("") is None and agent_stats.parse_jobs("nonsense") is None and agent_stats.parse_jobs("[1]") is None
    a = ROWS[0]["agent"]
    text = metrics.render(ROWS, None, {}, {}, None, None, {"brain": {a: {"pages": 5, "kb": 780, "last_commit": 100, "conflicts": 2}, "x": None},
                                                            "requests": {a: 3}})
    for line in (f'logos_brain_pages{{agent="{a}"}} 5', f'logos_brain_bytes{{agent="{a}"}} 798720', f'logos_brain_sync_conflicts{{agent="{a}"}} 2',
                 f'logos_brain_last_commit_timestamp_seconds{{agent="{a}"}} 100',
                 f'logos_noticeboard_open_requests{{agent="{a}"}} 3'):
        assert line in text, line
    assert "logos_sync" not in text and "logos_job_" not in metrics.render(ROWS, None, {}, {})
    seen = []

    class R:
        def run(self, argv):
            seen.append(argv)
            return types.SimpleNamespace(returncode=0, stdout="pages 1\n")
    agent_stats._cache.clear()
    agent_stats.brain(types.SimpleNamespace(runner=R()), "q", now=1)
    run = seen[1]
    assert run[run.index("--entrypoint") + 1] == "sh" and "--network" in run and run[run.index("-v") + 1].endswith(":ro")


def test_routines_on_and_off_are_counted_by_kind_never_named(tmp_path, monkeypatch):
    """7 Dec: how many routines an agent has, on and off, for the Activity page and /metrics (gateway/agent_figures.py)."""
    import json as _j, subprocess, sys as _s
    from gateway import agent_figures, agent_stats, dashboard_api, routines_api
    (tmp_path / "cron").mkdir()
    (tmp_path / "cron" / "jobs.json").write_text(_j.dumps({"jobs": [
        {"id": "a1", "name": "brain-commit", "enabled": True},                       # Logos's own housekeeping: not a routine
        {"id": "b2", "name": "weekly-digest", "enabled": True},                      # built in: counted from the definition
        {"id": "c3", "name": "dentist-reminder", "enabled": True, "state": "scheduled"},
        {"id": "d4", "name": "daily-question", "enabled": False, "state": "paused"},
        {"id": "e5", "name": "one-off", "enabled": False, "state": "completed"}]}))  # done: not counted
    out = subprocess.run([_s.executable, "-c", agent_stats._SCHEDULE.replace("/opt/data", str(tmp_path))], capture_output=True, text=True, check=True).stdout
    monkeypatch.setattr(agent_stats, "schedule", lambda runtime, agent: _j.loads(out))
    monkeypatch.setattr(dashboard_api, "routines_view", lambda runtime, agent: {"briefing": {"enabled": True}, "digest": {"enabled": False}})

    class Store:
        def all(self):
            return [{"name": "Tea time", "enabled": True}, {"name": "Goodnight", "enabled": True}]
    monkeypatch.setattr(routines_api, "store", lambda app, agent: Store())
    got = agent_figures.routines({}, object(), "gary")
    assert got == {"built_in": {"on": 1, "off": 1}, "timed": {"on": 1, "off": 1}, "spoken": {"on": 2, "off": 0}}
    a = ROWS[0]["agent"]
    text = metrics.render(ROWS, None, {}, {}, None, None, {"routines": {a: got}})
    for line in (f'logos_routines{{agent="{a}",kind="timed",state="on"}} 1', f'logos_routines{{agent="{a}",kind="spoken",state="on"}} 2',
                 f'logos_routines{{agent="{a}",kind="built_in",state="off"}} 1'):
        assert line in text, line
    assert "dentist" not in text and "Tea time" not in text
    monkeypatch.setattr(agent_stats, "schedule", lambda runtime, agent: None)          # could not be read: left out
    assert "timed" not in agent_figures.routines({}, object(), "gary")


def test_the_activity_glance_has_disk_vault_brain_and_routines(monkeypatch):
    from gateway import agent_figures, agent_stats, vault_stats
    monkeypatch.setattr(vault_stats, "read", lambda runtime, agent: {"files": 12, "bytes": 3_000_000, "home_kb": 2048})
    monkeypatch.setattr(agent_stats, "brain", lambda runtime, agent: {"pages": 40, "kb": 100})
    monkeypatch.setattr(agent_figures, "routines", lambda app, runtime, agent: {"spoken": {"on": 1, "off": 0}})
    monkeypatch.setattr(agent_figures, "restarts", lambda runtime, agent: {"all": 0, "crashes": 0})
    assert agent_figures.figures({}, object(), "gary") == {"restarts": {"all": 0, "crashes": 0}, "home_bytes": 2097152, "vault_files": 12, "vault_bytes": 3_000_000,
                                                            "brain_pages": 40, "brain_bytes": 102400, "routines": {"spoken": {"on": 1, "off": 0}}}
    monkeypatch.setattr(vault_stats, "read", lambda runtime, agent: None)
    monkeypatch.setattr(agent_stats, "brain", lambda runtime, agent: None)
    assert agent_figures.figures({}, object(), "gary") == {"restarts": {"all": 0, "crashes": 0}, "routines": {"spoken": {"on": 1, "off": 0}}}
