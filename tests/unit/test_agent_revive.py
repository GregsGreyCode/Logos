"""A crashed agent is started again by itself, once (19 Dec; gateway/agent_revive.py)."""
import asyncio
import json
import time
import types

import pytest

from gateway import agent_outages as ao
from gateway import agent_revive as rv
from gateway import agent_settings_api as A
from gateway import dashboard_api as d


class Runtime:
    def __init__(self, env, **phases):
        self.env, self._phases, self.stopped, self.extra = env, phases, set(), {}

    def phases(self):
        return {"NAME": "PHASE", **self._phases} if self._phases else {}

    def defined(self):
        return ["gary", "sam"]

    def load(self, name):
        return {"display_name": name, **self.extra.get(name, {})}

    def is_stopped(self, name):
        return name in self.stopped


@pytest.fixture
def world(tmp_path, monkeypatch):
    env = {"LOGOS_HOME": str(tmp_path)}
    r, ups, rc = Runtime(env, gary="Error", sam="Ready"), [], {"code": 0}

    async def run_up(runtime, name, job, extra=(), reason="settings"):
        ups.append((name, reason))
        ao.begin(env, name, reason)
        ao.finish(env, name, rc["code"] == 0)
        if rc["code"] == 0:
            r._phases[name] = "Ready"
        return rc["code"]
    monkeypatch.setattr(A, "run_up", run_up)
    monkeypatch.setattr(rv, "uptime", lambda: 1e6)
    monkeypatch.setattr("gateway.auth.db.write_audit_log", lambda *a, **k: None)
    return r, ups, rc


def looks(r, n, app=None):
    app = app if app is not None else {}

    async def go():
        before = set()
        for _ in range(n):
            before = await rv.look(app, r, before)
    asyncio.run(go())
    return app


def test_a_crashed_agent_is_started_at_the_second_look_and_once(world):
    r, ups, _ = world
    looks(r, 1)
    assert ups == []
    app = looks(r, 4)
    assert ups == [("gary", "crash")] and app["agent_power_jobs"]["gary"]["state"] == "done"
    assert ao.history(r.env)[-1]["reason"] == "crash"


def test_one_that_does_not_come_back_is_not_tried_again(world):
    r, ups, rc = world
    rc["code"] = 1
    looks(r, 6)
    assert ups == [("gary", "crash")]
    data = json.loads(ao.path(r.env).read_text())           # nor hours and a day later, until it has run again
    data["tried"]["gary"]["ts"] -= 2 * 86400
    data["failed"] = {}
    ao.path(r.env).write_text(json.dumps(data))
    looks(r, 3)
    assert len(ups) == 1


def test_crashing_again_within_the_hour_is_left_for_a_person_and_later_is_a_new_crash(world):
    r, ups, _ = world
    looks(r, 3)
    r._phases["gary"] = "Error"
    looks(r, 3)
    assert len(ups) == 1
    data = json.loads(ao.path(r.env).read_text())
    data["tried"]["gary"]["ts"] -= ao.RETRY_AFTER_S + 1
    ao.path(r.env).write_text(json.dumps(data))
    looks(r, 3)
    assert len(ups) == 2


@pytest.mark.parametrize("case", ["stopped", "missing", "stopped phase", "test", "no sandbox", "failed restart", "deploy",
                                  "another restart", "a job", "boot", "openshell down"])
def test_left_alone(world, monkeypatch, case):
    r, ups, _ = world
    app = {}
    if case == "stopped":
        r.stopped.add("gary")
    elif case == "missing":
        del r._phases["gary"]
    elif case == "stopped phase":
        r._phases["gary"] = "Stopped"
    elif case == "test":
        r.extra["gary"] = {"role": "test"}
    elif case == "no sandbox":
        r.extra["gary"] = {"sandbox": False}
    elif case == "failed restart":
        ao.begin(r.env, "gary", "settings")
        ao.finish(r.env, "gary", False)
    elif case == "deploy":
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        (ao.path(r.env).parent / "deploy-status.json").write_text(json.dumps({"state": "running", "started": at}))
    elif case == "another restart":
        ao.begin(r.env, "sam", "settings")
    elif case == "a job":
        app["agent_settings_jobs"] = {"sam": {"state": "waiting"}}
    elif case == "boot":
        monkeypatch.setattr(rv, "uptime", lambda: 60.0)
    elif case == "openshell down":
        r._phases = {}
    looks(r, 4, app)
    assert ups == []


def test_two_crashed_agents_are_started_one_after_the_other(world):
    r, ups, _ = world
    r._phases["sam"] = "Error"
    looks(r, 5)
    assert ups == [("gary", "crash"), ("sam", "crash")]


T0 = 1_800_000_000.0


def feed(app, env, state, now):
    who = {"gary": {"definition": {"display_name": "Gary's agent", "timezone": "UTC"}}}
    st = types.SimpleNamespace(running=state == "running", state=state)
    return d._agent_down_items(app, types.SimpleNamespace(env=env), who, {"gary": st}, set(), now, now - 86400)


def test_notifications_say_restarting_and_a_problem_only_when_it_failed(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    (i,) = feed(app, env, "error", T0)
    assert (i["type"], i["title"]) == ("update", "Gary's agent is restarting after a crash")
    ao.tried(env, "gary", T0 + 30)
    ao.begin(env, "gary", "crash", T0 + 30)
    (i,) = feed(app, env, "error", T0 + 60)
    assert (i["type"], i["title"]) == ("update", "Gary's agent is restarting after a crash")
    ao.finish(env, "gary", False, T0 + 100)
    (i,) = feed(app, env, "error", T0 + 110)
    assert i["type"] == "problem" and "could not start it again" in i["text"]


def test_a_restart_that_worked_leaves_one_history_line(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    feed(app, env, "error", T0)
    ao.begin(env, "gary", "crash", T0 + 30)
    ao.finish(env, "gary", True, T0 + 100)
    (i,) = feed(app, env, "running", T0 + 120)
    assert i["kind"] == "agent_outage" and i["title"].endswith("(crash)") and i["text"] == "Logos started it again."


def test_a_crash_nobody_restarts_becomes_a_problem(tmp_path):
    env, app = {"LOGOS_HOME": str(tmp_path)}, {}
    feed(app, env, "error", T0)
    (i,) = feed(app, env, "error", T0 + ao.REVIVE_S + 1)
    assert i["type"] == "problem"
