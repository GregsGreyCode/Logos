"""A model test on its own (11 Dec, "Test now, on its own"): the guard's hold on the model (gateway/model_guard.py
``Hold``), the test that sets and releases it (scripts/logos-testing-ground run --now --alone), what the household is
told meanwhile (the house speaker, the chat), and the record of such a run. Made-up servers only."""
import asyncio
import datetime as dt
import http.client
import importlib.util
import json
import os
import signal
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from gateway import model_guard, model_ready, testing_ground as tg
from gateway.model_guard import PERSON, SCHEDULED, SPEAKER, TEST, Gate, Hold
from tests.unit.test_model_guard_test_kind import BENCH, Upstream, ask, call, named, serve, until

REPO = Path(__file__).resolve().parents[2]
CUR, BIG, SMALL = "example/model-a", "example/model-b", "example/model-c"
QUIET = lambda *a, **k: None                                          # noqa: E731


class Clocks:
    """A wall clock and a steady clock that move together, by hand."""

    def __init__(self, at=1_800_000_000.0):
        self.at = at

    def wall(self):
        return self.at

    def clock(self):
        return self.at - 1_700_000_000.0

    def hold(self, **kw):
        return Hold(wall=self.wall, clock=self.clock, log=QUIET, **kw)


# ── the hold itself ──────────────────────────────────────────────────────────────────────────

def test_a_hold_ends_by_itself_at_its_time():
    c = Clocks()
    h = c.hold()
    got = h.set(c.at + 7200, "test", "14:00")
    assert got == {"until": c.at + 7200, "since": c.at, "by": "test", "says": "14:00", "left_s": 7200}
    for _ in range(119):                              # said again every minute, as the test does
        c.at += 60
        assert h.set(1_800_000_000.0 + 7200, "test", "14:00") and h.left() > 0
    c.at += 61
    assert h.view() is None and h.left() == 0         # hard: whatever the test says or does


def test_a_hold_is_never_longer_than_twelve_hours_however_often_it_is_set_again():
    c = Clocks()
    h = c.hold()
    start = c.at
    assert h.set(c.at + 20 * 3600)["until"] == start + 12 * 3600
    assert h.view()["says"] == ""                     # the clock time it was given is not when it ends: not said
    for _ in range(12 * 60 - 1):                      # a test that keeps asking for 20 hours more
        c.at += 60
        got = h.set(c.at + 20 * 3600)
        assert got and got["until"] == start + 12 * 3600 and got["since"] == start
    c.at += 61
    assert h.view() is None
    assert h.set(c.at - 5) is None and h.set("soon") is None and h.view() is None     # not a time still to come


def test_a_hold_nobody_says_again_for_two_minutes_is_released():
    """The watchdog: a test that crashed, or was killed outright, can never leave the household without its agents."""
    c = Clocks()
    told = []
    h = c.hold(changed=lambda: told.append(c.at))
    h.set(c.at + 8 * 3600)
    c.at += 119
    assert h.left() > 0 and h.view()["until"]
    c.at += 2                                         # 121 s and not a word from the test
    assert h.left() == 0 and h.view() is None
    assert len(told) == 2                             # those waiting were woken when it began, and when it was let go
    # said again in time, it holds on
    h.set(c.at + 3600)
    for _ in range(10):
        c.at += 60
        h.set(c.at + 3000)
        assert h.left() > 0
    assert model_guard.HOLD_WATCHDOG == 120.0 and model_guard.HOLD_MAX == 12 * 3600


def test_a_hold_is_kept_over_a_restart_of_the_guard_and_still_needs_saying_again(tmp_path):
    c = Clocks()
    h = c.hold(folder=str(tmp_path))
    h.set(c.at + 3600, "test", "14:00")
    c.at += 100                                       # the guard restarts (a deploy)
    again = c.hold(folder=str(tmp_path))
    assert again.view() == {"until": 1_800_000_000.0 + 3600, "since": 1_800_000_000.0, "by": "test", "says": "14:00", "left_s": 3500}
    c.at += 119
    assert again.left() > 0                           # the test has two minutes from the restart to say so again
    c.at += 2
    assert again.view() is None and not (tmp_path / model_guard.HOLD_FILE).exists()
    # released, or past its time: nothing comes back
    h2 = c.hold(folder=str(tmp_path))
    h2.set(c.at + 60)
    assert (tmp_path / model_guard.HOLD_FILE).exists()
    assert h2.release() is True and h2.release() is False and c.hold(folder=str(tmp_path)).view() is None
    h2.set(c.at + 60)
    c.at += 61
    assert c.hold(folder=str(tmp_path)).view() is None
    (tmp_path / model_guard.HOLD_FILE).write_text(json.dumps({"until": c.at + 99 * 3600, "since": c.at, "by": "x"}))
    assert c.hold(folder=str(tmp_path)).view() is None       # a file that asks for more than 12 hours is not believed


# ── the line while the model is held ─────────────────────────────────────────────────────────

def test_the_households_requests_wait_and_go_in_the_right_order_when_the_hold_ends():
    held = [True]
    gate = Gate(1, lambda: 0, held=lambda: 60.0 if held[0] else 0.0, age_bump=0.2, test_yield=0.1, on_yield=lambda t: 1 / 0)
    order, threads = [], []

    def go(prio, name):
        try:
            t = gate.enter(10, prio)[0]
        except model_guard.Held:
            order.append(f"{name}: told")
            return
        order.append(name)
        time.sleep(0.05)
        gate.leave(t)
    for prio, name in [(SCHEDULED, "a job"), (PERSON, "message 1"), (TEST, "test 1"), (SPEAKER, "speaker"), (PERSON, "message 2"), (TEST, "test 2")]:
        threads.append(threading.Thread(target=go, args=(prio, name), daemon=True))
        threads[-1].start()
        time.sleep(0.08)
    time.sleep(0.5)                                   # well past the age bump and the test's yield
    # the test's requests ran, uncut (on_yield would have raised); the speaker was told at once; the rest wait
    assert order == ["test 1", "speaker: told", "test 2"]
    view = gate.view()
    assert view["held"] is True and [w["who"] for w in view["line"]] == ["person", "person", "scheduled"]
    held[0] = False
    gate.poke()
    for t in threads:
        t.join(3)
    # people's messages first, oldest first, then scheduled work: the job did not move up for the time it was held
    assert order[3:] == ["message 1", "message 2", "a job"]


def test_time_held_does_not_count_as_waiting():
    now, left = [0.0], [0.0]
    gate = Gate(1, lambda: 0, clock=lambda: now[0], age_bump=300, max_wait=300, held=lambda: left[0])
    job = (SCHEDULED, 1, 10, 0.0, "", "")
    now[0], left[0] = 100.0, 7200.0
    assert gate._held() > 0                           # the hold begins at 100 s
    now[0] = 7300.0
    assert gate._free(0.0, now[0]) == 100.0 and gate._rank(job, now[0], True) == (SCHEDULED, 1)
    assert gate._rank((TEST, 2, 10, 7000.0, "", ""), now[0], True) < gate._rank((PERSON, 0, 10, 0.0, "", ""), now[0], True)
    left[0] = 0.0
    assert gate._held() == 0                          # it ends at 7300 s
    now[0] = 7450.0
    assert gate._rank(job, now[0]) == (SCHEDULED, 1)  # 250 s of real waiting: not moved up yet
    now[0] = 7501.0
    assert gate._rank(job, now[0]) == (PERSON, 1)     # 301 s: as any job that waited five minutes


def test_a_household_request_whose_caller_gave_up_during_a_hold_leaves_the_line():
    held = [True]
    gate = Gate(1, lambda: 0, held=lambda: 60.0 if held[0] else 0.0)
    alive, out = [True], []

    def go():
        try:
            gate.enter(10, PERSON, alive_held=lambda: alive[0])
            out.append("ran")
        except model_guard.Gone:
            out.append("gone")
    t = threading.Thread(target=go, daemon=True)
    t.start()
    time.sleep(0.2)
    assert out == [] and gate.view()["waiting"] == 1
    alive[0] = False
    gate.poke()
    t.join(8)
    assert out == ["gone"] and gate.view()["waiting"] == 0


# ── the guard itself, over HTTP ──────────────────────────────────────────────────────────────

@pytest.fixture
def guard(tmp_path):
    Upstream.seen, Upstream.hold, Upstream.silent = [], None, None
    up = serve(Upstream)
    made = {}

    def start(**kw):
        handler = model_guard.make_handler(f"http://127.0.0.1:{up.server_address[1]}", connect_timeout=1, log=QUIET,
                                           test_agents=[BENCH], test_yield=0.3, state_dir=str(tmp_path), **kw)
        made["g"] = serve(handler)
        return made["g"].server_address[1]
    yield start
    for ev in (Upstream.hold, Upstream.silent):
        if ev is not None:
            ev.set()
    Upstream.hold = Upstream.silent = None
    if made.get("g"):
        made["g"].shutdown()
    up.shutdown()


SPOKEN = {"model": "example/model-a", "stream": True, "messages": [
    {"role": "system", "content": f"In Logos you are called **Home**. Your answer is {model_guard.WARM_MARK}."},
    {"role": "user", "content": "what is on tomorrow"}]}


def test_test_requests_are_not_cut_during_a_hold_and_the_household_runs_after_release(guard):
    port = guard()
    status, got = call(port, "POST", "/guard/hold", {"until": time.time() + 600, "by": "test", "says": "14:00"})
    assert status == 200 and got["ok"] and got["hold"]["says"] == "14:00" and 590 < got["hold"]["left_s"] <= 600
    assert call(port)[1]["hold"]["by"] == "test"                     # shown in /guard/health
    Upstream.hold = threading.Event()
    running = ask(port, named(BENCH, "a check"))                       # the test has the model
    assert until(lambda: call(port)[1]["queue"]["test_running"] == 1)
    waiting = ask(port, named("Alex's agent", "are you there"))        # a household message meanwhile
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 1)
    time.sleep(1.0)                                                    # three times the yield: nothing is cut
    health = call(port)[1]
    assert health["queue"]["test_running"] == 1 and health["queue"]["held"] is True
    assert [(w["who"], w["agent"]) for w in health["queue"]["line"]] == [("person", "Alex's agent")]
    Upstream.hold.set()
    r = running.getresponse()
    assert r.status == 200 and b"three" in r.read()                    # the test's reply came whole
    more = ask(port, named(BENCH, "the next check"))                   # and its next goes straight in, past the one waiting
    assert b"three" in more.getresponse().read()
    assert call(port)[1]["queue"]["waiting"] == 1                      # the household's is neither run nor dropped
    assert [s["messages"][1]["content"] for _, s in Upstream.seen] == ["a check", "the next check"]
    status, got = call(port, "DELETE", "/guard/hold")
    assert status == 200 and got == {"ok": True, "released": True, "hold": None}
    assert b"three" in waiting.getresponse().read()                    # released: answered
    # the guard writes a request's row in "recent" once the reply is sent, so the reply can be read before it is
    # there (13 Dec, CI): wait for the third row
    health = until(lambda: len(call(port)[1]["recent"]) >= 3 and call(port)[1]) or call(port)[1]
    assert health["hold"] is None and health["queue"]["held"] is False
    assert [r["who"] for r in health["recent"]] == ["test", "test", "person"]


def test_the_house_speaker_is_answered_at_once_while_the_model_is_held(guard):
    port = guard()
    call(port, "POST", "/guard/hold", {"until": time.time() + 600, "by": "test", "says": "14:00"})
    t0 = time.time()
    r = ask(port, SPOKEN).getresponse()
    body = r.read().decode()
    assert time.time() - t0 < 1.0 and r.status == 200
    assert "The model is being tested until 14:00." in body and body.rstrip().endswith("data: [DONE]")
    r = ask(port, {**SPOKEN, "stream": False}).getresponse()
    assert json.loads(r.read())["choices"][0]["message"]["content"] == "The model is being tested until 14:00."
    assert Upstream.seen == [] and call(port)[1]["queue"]["waiting"] == 0      # nothing reached the model; nothing waits
    assert model_guard.hold_said({"says": ""}) == "The model is being tested. Ask again later."
    call(port, "POST", "/guard/hold", {"release": True})
    assert b"three" in ask(port, SPOKEN).getresponse().read()                  # the hold over: answered as ever


def test_the_guard_lets_go_by_itself_when_the_test_is_gone(guard):
    """The safety that matters: the test's process died without a word. Nothing releases the hold; the guard does."""
    port = guard(hold_watchdog=0.6)
    assert call(port, "POST", "/guard/hold", {"until": time.time() + 3600})[0] == 200
    waiting = ask(port, named("Alex's agent", "hello"))
    assert until(lambda: call(port)[1]["queue"]["waiting"] == 1)
    assert call(port)[1]["hold"] is not None
    t0 = time.time()
    assert b"three" in waiting.getresponse().read()                    # answered with nobody releasing anything
    assert 0.2 < time.time() - t0 < 5 and call(port)[1]["hold"] is None


def test_the_cap_and_what_is_refused_over_http(guard):
    port = guard()
    status, got = call(port, "POST", "/guard/hold", {"until": time.time() + 100 * 3600, "says": "14:00"})
    assert status == 200 and got["hold"]["left_s"] <= 12 * 3600 and got["hold"]["says"] == ""
    assert call(port, "POST", "/guard/hold", {"until": time.time() - 1})[0] == 400
    assert call(port, "POST", "/guard/hold", {"until": "later"})[0] == 400
    assert call(port)[1]["hold"] is not None                           # a bad request does not end the hold that is on
    assert call(port, "DELETE", "/guard/hold")[1]["released"] is True
    assert call(port, "DELETE", "/guard/hold")[1]["released"] is False
    assert Upstream.seen == []                                         # none of it went on to the model server


# ── what the household is told ───────────────────────────────────────────────────────────────

def test_logos_knows_the_model_is_held_and_until_when():
    soon = time.time() + 3600
    assert model_ready.decide(False, None, {"until": soon}) == {"on": False, "reason": "model_testing", "until": soon}
    assert model_ready.decide(None, None, soon)["reason"] == "model_testing"
    assert model_ready.decide(True, None, {"until": soon})["reason"] == "model_off"       # really off: that is the reason
    assert model_ready.decide(False, None, {"until": time.time() - 5}) == {"on": True, "reason": ""}
    assert model_ready.decide(False, None, None) == {"on": True, "reason": ""}
    assert model_ready.held_until({"by": "test"}) is None and model_ready.held_until("x") is None


def test_the_speaker_says_the_model_is_being_tested_and_until_when(tmp_path, monkeypatch):
    from gateway import agent_chat, metrics, voice_converse as vc
    from tests.unit import test_request_record as trr
    from tests.unit import test_voice_converse as tvc
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    monkeypatch.setenv("LOGOS_SPEAKER_KEEP", "off")
    vc._chains.clear()
    end = time.time() + 2 * 3600
    at = time.strftime("%H:%M", time.localtime(end))

    async def guard(runtime):
        return {"off": False, "off_since": None, "queue": None, "hold": {"until": end, "by": "test"}}

    async def never(*a, **k):
        raise AssertionError("the model is held: nothing is handed to the agent")
        yield                                                          # pragma: no cover
    monkeypatch.setattr(metrics, "guard_health", guard)
    monkeypatch.setattr(agent_chat, "wake_model", never)
    client = tvc.FakeClient([])
    said, _, (rec,) = trr.say(tmp_path, trr.Links(client, model=trr.LOCAL), "what is on tomorrow")
    assert said == f"The model is being tested until {at}."
    assert client.started == [] and (rec["handled_by"], rec["outcome"], rec["reason"]) == ("nobody", "not_answered", "model_testing")
    from gateway import request_record as rr
    assert rr.detail(rec, "Home") == "Not answered: the model was being tested"
    # short, plain, in both languages; and the line for the chat
    assert vc.model_off_line("fr", "model_testing", "Home", end) == f"Le modèle est en test jusqu'à {at}."
    assert vc.model_off_line("en", "model_testing", "Home") == "The model is being tested right now."
    assert vc.not_done_text("testing", "Home") == "Not done: the model was being tested."


def test_the_chat_is_told_the_hold_through_the_guards_own_health(monkeypatch):
    from gateway import dashboard_api, model_gateway
    end = time.time() + 900
    health = {"model_server_off": False, "live": [], "queue": {"line": []}, "hold": {"until": end, "by": "test"}}
    rt = type("Rt", (), {})()
    rt.runner = type("R", (), {"http": staticmethod(lambda url, timeout=3: json.dumps(health).encode())})()
    monkeypatch.setattr(model_gateway, "ModelGateway", lambda r: type("G", (), {"bind_address": lambda self: "127.0.0.1"})())
    assert dashboard_api.model_progress(rt)["hold_until"] == end
    health["hold"] = None
    assert dashboard_api.model_progress(rt)["hold_until"] is None


# ── the record ───────────────────────────────────────────────────────────────────────────────

def test_every_hand_run_has_its_own_name_and_each_is_kept(tmp_path):
    store = tg.Store(tmp_path)
    a = tg.hand_night(dt.datetime(2026, 12, 11, 9, 5))
    b = tg.hand_night(dt.datetime(2026, 12, 11, 14, 0), [a])
    assert (a, b) == ("2026-12-11-now-0905", "2026-12-11-now-1400")
    assert tg.hand_night(dt.datetime(2026, 12, 11, 14, 0), [a, b]) == "2026-12-11-now-1400-2"
    assert tg.hand_night(dt.datetime(2026, 12, 11, 14, 0), [a, b, b + "-2"]) == "2026-12-11-now-1400-3"
    for night in (a, b):
        tg.add_night(store, {"id": "same", "night": night, "started_at": time.time(), "outcome": "skipped"}, time.time())
    assert [r["night"] for r in store.history()] == [a, b]           # the second did not replace the first


def _result(model, passes=9):
    checks = [{"check": f"c{i}", "ok": i < passes, "detail": ""} for i in range(10)]
    return {"model": model, "aggregate": {}, "speed": {}, "raw": {"runs": [{"writes": {"checks": checks, "secs": 600}}], "speed": [[]]}}


def alone_night(tmp_path, *, hours, rounds=3, minutes=30, cands=(BIG,), alone=True):
    store = tg.Store(tmp_path / "config")
    t = [dt.datetime(2026, 12, 11, 9, 0)]
    end = t[0] + dt.timedelta(hours=hours)
    seen = {"ran": [], "plans": [], "live": []}

    def run_eval(model, plan):
        seen["ran"].append(model)
        seen["plans"].append(plan)
        t[0] += dt.timedelta(minutes=minutes)
        f = tmp_path / f"r{len(seen['ran'])}_{model.replace('/', '-')}.json"
        f.write_text(json.dumps(_result(model)))
        return {"path": f, "stopped": None, "signs": {}}

    def screen(model):
        t[0] += dt.timedelta(minutes=2)
        return {"load_s": 1.0, "read_tps": 900.0, "write_tps": 24.0, "tool_called": True, "tool_known": True, "busy": True}

    def no_queue():
        raise AssertionError("a test on its own does not wait for the queue to be quiet")
    rec = tg.run_night(night="2026-12-11-now-0900", settings={**tg.DEFAULTS, "candidates": list(cands), "rounds": rounds}, current=CUR,
                       end=end, now=lambda: t[0], sleep=lambda s: None,
                       read_queue=no_queue if alone else (lambda: {"running": 0, "waiting": 0}),
                       pc_state=lambda: ({"linked": True, "heard": True, "game": ""}, False), run_eval=run_eval,
                       read_build=lambda m: "b7100", store=store, screen=screen, live=seen["live"].append, alone=alone)
    return rec, seen


def test_an_alone_run_does_as_many_rounds_as_fit_the_window(tmp_path):
    # 2 models, half an hour a run, 2 minutes of screening each the first time: a round is an hour
    rec, seen = alone_night(tmp_path, hours=3.5)
    assert seen["ran"] == [CUR, BIG] * 3 and rec["alone"] is True and rec["outcome"] == "ran"
    assert all(p.get("alone") for p in seen["plans"]) and not any(s.get("phase") == "waiting" for s in seen["live"])
    assert "screen" in rec and not any("disturbed" in n for n in rec["notes"])       # "the household used the model" is not believed
    # two and a half hours: two rounds fit, the third does not, and it ends there (the agents get the model back)
    rec, seen = alone_night(tmp_path, hours=2.5)
    assert seen["ran"] == [CUR, BIG] * 2
    assert rec["notes"] == ["ended after 2 of 3 rounds: 26 minutes left and a round needs about 1 hour"]
    assert rec["verdict"]["clean_runs"] == {CUR: 2, BIG: 2}
    # 40 minutes: the current model runs; the next run cannot fit, so it stops between the two
    rec, seen = alone_night(tmp_path, hours=40 / 60)
    assert seen["ran"] == [CUR]
    assert rec["notes"][-1].startswith(f"ended before the end of the window: 8 minutes left and {BIG}'s run needs about 10 minutes")
    # up to the rounds asked, never more, however long the window
    rec, seen = alone_night(tmp_path, hours=11, rounds=3)
    assert seen["ran"] == [CUR, BIG] * 3 and rec["notes"] == []
    # a night that gives way is unchanged: not marked, and it does wait
    rec, seen = alone_night(tmp_path, hours=3.5, rounds=1, alone=False)
    assert "alone" not in rec and not any(p.get("alone") for p in seen["plans"])


def test_held_for_the_test_a_request_that_waited_is_not_the_surroundings_doing():
    t0 = 1000.0
    rows = [{"id": 1, "who": "person", "ended": t0 + 5, "status": 200, "seconds": 20.0},          # a reply already going when the hold began
            {"id": 2, "who": "test", "ended": t0 + 60, "status": 200, "seconds": 20.0, "waited_s": 45.0},   # behind the test's own
            {"id": 3, "who": "test", "ended": t0 + 2000, "status": "gone", "seconds": 900.0, "waited_s": 45.0}]
    alone = tg.Watch(BIG, {"candidate": True, "limit_s": 9000, "alone": True}, t0)
    alone.rows(rows)
    assert alone.events == [] and alone.streak_slow == 1               # too slow, with the model serving only the test
    usual = tg.Watch(BIG, {"candidate": True, "limit_s": 9000}, t0)
    usual.rows(rows)
    assert [e["kind"] for e in usual.events] == ["household", "queue", "queue"] and usual.streak_slow == 0


# ── scripts/logos-testing-ground run --now --alone ───────────────────────────────────────────

def _script():
    loader = SourceFileLoader("logos_script_testing_ground_hold", str(REPO / "scripts" / "logos-testing-ground"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class HoldRuntime:
    """The runtime as the script uses it, with a guard that keeps a hold: every call to it is noted in order."""
    calls, hold, takes_hold = [], None, True

    def __init__(self, repo=None):
        self.runner = self

    def http(self, url, *, data=None, headers=None, timeout=10, method=None):
        cls = HoldRuntime
        body = json.loads(data) if data is not None else None
        if url.endswith("/guard/hold"):
            if body.get("release"):
                cls.calls.append("release")
                was, cls.hold = cls.hold, None
                return json.dumps({"ok": True, "released": was is not None, "hold": None}).encode()
            cls.calls.append("hold")
            if not cls.takes_hold:
                raise OSError("404")
            cls.hold = {"until": body["until"], "by": body["by"], "says": body["says"]}
            return json.dumps({"ok": True, "hold": cls.hold}).encode()
        if data is not None:
            cls.calls.append(url.rsplit("/", 1)[-1])
            return json.dumps({"ok": True, "stopped": 0, "dropped": 0}).encode()
        return json.dumps({"model_server_off": False, "queue": {"running": 0, "waiting": 0}, "recent": [], "hold": cls.hold}).encode()

    def defined(self):
        return ["alex", "bench"]

    def load(self, name):
        return {"name": name, "role": "test" if name == "bench" else None, "model": {"default": CUR, "base_url": "http://192.0.2.1:9/v1"}}

    def phases(self):
        return {}


@pytest.fixture
def alone(tmp_path, monkeypatch):
    script = _script()
    from gateway import agent_runtime, model_gateway, model_pc
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(script, "REPO", tmp_path)
    monkeypatch.setattr(script, "HOLD_EVERY_S", 0.1)
    monkeypatch.setattr(agent_runtime, "AgentRuntime", HoldRuntime)
    monkeypatch.setattr(model_gateway, "ModelGateway", lambda rt: type("G", (), {"bind_address": lambda self: "127.0.0.1"})())
    monkeypatch.setattr(model_pc, "view", lambda *a: {"linked": False})
    monkeypatch.setattr(model_pc, "load", lambda *a: {})
    monkeypatch.setattr(script, "put_back", lambda *a, **k: HoldRuntime.calls.append("put_back"))
    HoldRuntime.calls, HoldRuntime.hold, HoldRuntime.takes_hold = [], None, True
    tg.Store().save_settings({**tg.DEFAULTS, "candidates": [BIG]})
    monkeypatch.setattr(sys, "argv", ["logos-testing-ground", "run", "--now", "--hours", "2", "--alone"])
    before = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    yield script, monkeypatch
    for s, h in before.items():
        signal.signal(s, h)


def test_an_alone_run_holds_the_model_says_so_every_minute_and_releases_it_at_its_end(alone):
    script, monkeypatch = alone
    seen = {}

    def run_night(**kw):
        seen.update(alone=kw["alone"], rounds=kw["settings"]["rounds"], night=kw["night"], held=dict(HoldRuntime.hold or {}),
                    live=tg.Store().live(), window=(kw["end"] - dt.datetime.now()).total_seconds())
        time.sleep(0.45)                              # long enough for the hold to be said again a few times
        return {"id": "r1", "night": kw["night"], "started_at": time.time(), "outcome": "skipped", "reason": "made up", "notes": [],
                "results": {}, "builds": [], "alone": True}
    monkeypatch.setattr(tg, "run_night", run_night)
    assert script.main() == 0
    assert seen["alone"] is True and seen["rounds"] == 3              # the rounds a verdict needs, unless told otherwise
    assert seen["held"]["by"] == "test" and abs(seen["held"]["until"] - (time.time() + 7200)) < 30      # held before any run
    assert seen["held"]["says"] == time.strftime("%H:%M", time.localtime(seen["held"]["until"]))
    assert seen["live"]["alone"] is True and seen["live"]["until"] == seen["held"]["until"]           # the card: "Agents wait until"
    assert seen["night"].startswith(dt.date.today().isoformat() + "-now-") and len(seen["night"]) == len("2026-12-11-now-0900")
    calls = HoldRuntime.calls
    assert calls.count("hold") >= 3                                   # set, and said again while it ran
    assert calls.index("hold") > calls.index("drop")                  # after what an earlier night left was cleared
    assert "release" in calls and calls[calls.index("release"):].count("hold") == 0     # released; never set again after
    assert HoldRuntime.hold is None and calls[-1] == "put_back"
    rec = tg.Store().history()[-1]
    assert rec["alone"] is True and rec["night"] == seen["night"] and tg.Store().live() == {}
    # --rounds: asked for, within what the settings allow
    monkeypatch.setattr(sys, "argv", ["logos-testing-ground", "run", "--now", "--hours", "2", "--alone", "--rounds", "2"])
    assert script.main() == 0 and seen["rounds"] == 2


def test_sigterm_releases_the_hold(alone):
    """`systemctl --user stop logos-testing-ground`, and the card's Stop: the agents get the model back at once."""
    script, monkeypatch = alone
    started = threading.Event()

    def run_night(**kw):
        started.set()
        for _ in range(400):
            time.sleep(0.05)
        raise AssertionError("it was not stopped")
    monkeypatch.setattr(tg, "run_night", run_night)

    def kill():
        started.wait(10)
        assert HoldRuntime.hold is not None
        os.kill(os.getpid(), signal.SIGTERM)
    threading.Thread(target=kill, daemon=True).start()
    t0 = time.time()
    assert script.main() == 0 and time.time() - t0 < 15
    assert HoldRuntime.hold is None and "release" in HoldRuntime.calls and "put_back" not in HoldRuntime.calls
    assert HoldRuntime.calls[HoldRuntime.calls.index("release"):].count("hold") == 0
    assert tg.Store().live() == {}


def test_a_crash_releases_the_hold(alone):
    script, monkeypatch = alone

    def run_night(**kw):
        assert HoldRuntime.hold is not None
        return 1 / 0
    monkeypatch.setattr(tg, "run_night", run_night)
    with pytest.raises(ZeroDivisionError):
        script.main()
    assert HoldRuntime.hold is None and "release" in HoldRuntime.calls and tg.Store().live() == {}


def test_it_does_not_run_alone_when_the_guard_does_not_take_the_hold(alone, capsys):
    script, monkeypatch = alone
    HoldRuntime.takes_hold = False
    monkeypatch.setattr(tg, "run_night", lambda **kw: 1 / 0)
    assert script.main() == 1 and "did not take the hold" in capsys.readouterr().out
    assert tg.Store().history() == [] and tg.Store().live() == {}


def test_tidying_by_hand_releases_a_hold_a_dead_test_left(alone):
    script, monkeypatch = alone
    HoldRuntime.hold = {"until": time.time() + 3600, "by": "test", "says": "14:00"}
    monkeypatch.setattr(tg, "unit_active", lambda: False)
    monkeypatch.setattr(sys, "argv", ["logos-testing-ground", "tidy"])
    assert script.main() == 0 and HoldRuntime.hold is None and HoldRuntime.calls[-1] == "release"
    HoldRuntime.calls = []
    assert script.main() == 0 and "release" not in HoldRuntime.calls       # none on: nothing asked of the guard
    # between two runs of a test on its own, tidying leaves the hold alone
    HoldRuntime.hold = {"until": time.time() + 3600, "by": "test", "says": "14:00"}
    script.tidy(HoldRuntime(), "http://127.0.0.1:1", say=QUIET, down=lambda n: 0)
    assert HoldRuntime.hold is not None


# ── starting and stopping it from the card ───────────────────────────────────────────────────

def test_test_now_starts_the_same_unit_with_the_right_arguments(tmp_path):
    night = tg.start_argv("2026-12-11")
    argv = tg.start_argv(hours=4, alone=True)
    assert argv[:argv.index(str(tg.SCRIPT))] == night[:night.index(str(tg.SCRIPT))]       # the same unit, the same properties
    assert f"--unit={tg.UNIT}" in argv and "--property=TimeoutStopSec=300" in argv
    assert argv[argv.index(str(tg.SCRIPT)) + 1:] == ["run", "--now", "--hours", "4", "--alone"]
    assert tg.start_argv(hours=2.5)[-4:] == ["run", "--now", "--hours", "2.5"]
    assert night[-3:] == ["run", "--night", "2026-12-11"]
    store, ran = tg.Store(tmp_path), []
    assert tg.start_now(store, 4, True, runner=lambda a: ran.append(a) or 0, active=lambda: False) == "Pick a candidate to test first."
    store.save_settings({**tg.DEFAULTS, "candidates": [BIG]})
    assert tg.start_now(store, 4, True, runner=lambda a: ran.append(a) or 0, active=lambda: True) == "A test is running already."
    assert ran == []
    assert tg.start_now(store, 4, True, runner=lambda a: ran.append(a) or 0, active=lambda: False) is None
    assert ran == [tg.start_argv(hours=4, alone=True)]
    assert tg.start_now(store, 4, False, runner=lambda a: 1, active=lambda: False) == "Could not start the test."
    stops = []
    assert tg.stop(runner=lambda a: stops.append(a) or 0) is None
    assert stops == [["systemctl", "--user", "stop", "--no-block", tg.UNIT]]           # the clean stop: SIGTERM, then it tidies


def test_for_how_long():
    now = dt.datetime(2026, 12, 11, 10, 30)
    assert tg.now_hours({"hours": 2}, now) == 2 and tg.now_hours({"hours": "8"}, now) == 8
    assert tg.now_hours({"until": "14:00"}, now) == 3.5
    # (09:30 is tomorrow's, 23 hours away: more than a hold may last)
    for bad in ({"until": "09:30"}, {"hours": 13}, {"hours": 0.1}, {"until": "soon"}, {}, None, {"hours": "x"}):
        with pytest.raises(ValueError):
            tg.now_hours(bad, now)
    assert tg.now_hours({"until": "22:30"}, now) == 12


def test_the_card_is_told_the_agents_wait_and_until_when(tmp_path, monkeypatch):
    store = tg.Store(tmp_path)
    end = time.time() + 3600
    store.save_live({"night": "2026-12-11-now-0900", "alone": True, "until": end, "model": CUR, "phase": "running", "since": time.time()})
    monkeypatch.setattr(tg, "unit_active", lambda: True)
    v = tg.view(store, {}, CUR)
    assert v["running"] and v["alone_until"] == end and v["live"]["model"] == CUR
    monkeypatch.setattr(tg, "unit_active", lambda: False)
    assert tg.view(store, {}, CUR)["alone_until"] is None              # nothing runs: nothing is held


def test_the_api_starts_and_stops_and_only_for_whoever_manages_logos(tmp_path):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway.auth import rbac
    assert {"POST /api/v2/models/testing-ground/now", "POST /api/v2/models/testing-ground/stop"} <= set(rbac.ADMIN["models"].routes)
    src = (REPO / "gateway" / "testing_ground.py").read_text()
    for fn in ("handle_now", "handle_stop"):
        assert f'@rbac.require_admin("models")\nasync def {fn}(' in src
    started, stopped = [], []
    store = tg.Store(tmp_path)
    store.save_settings({**tg.DEFAULTS, "candidates": [BIG]})

    async def run():
        app = web.Application()
        app["testing_ground_store"], app["testing_ground_no_loop"] = store, True
        app["testing_ground_start_now"] = lambda s, hours, alone: started.append((hours, alone)) or ("A test is running already." if len(started) > 1 else None)
        app["testing_ground_stop"] = lambda: stopped.append(1) and None
        app.router.add_post("/now", tg.handle_now.__wrapped__)
        app.router.add_post("/stop", tg.handle_stop.__wrapped__)
        async with TestClient(TestServer(app)) as c:
            r = await c.post("/now", json={"hours": 4, "alone": True})
            assert r.status == 200 and "settings" in await r.json()
            r = await c.post("/now", json={"hours": 2})
            assert r.status == 409 and (await r.json())["error"] == "A test is running already."
            r = await c.post("/now", json={"hours": 40, "alone": True})
            assert r.status == 400
            r = await c.post("/stop")
            assert r.status == 200
    if not hasattr(tg.handle_now, "__wrapped__"):
        pytest.skip("the admin check does not keep the handler it wraps")
    asyncio.run(run())
    assert started == [(4.0, True), (2.0, False)] and stopped == [1]
