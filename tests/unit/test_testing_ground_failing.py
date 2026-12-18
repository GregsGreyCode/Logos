"""The model testing ground, telling that a model is failing (11 Dec; gateway/testing_ground.py and
scripts/logos-testing-ground): the screening, the time limits, the signs a run is stopped on, each model's outcome and
the words for it, and ending cleanly on every way out. Made-up models and results; no model, no network, no systemd."""
import datetime as dt
import json
import os
import signal
import sys
import threading
import time
from importlib.machinery import SourceFileLoader
import importlib.util
from pathlib import Path

import pytest

from gateway import testing_ground as tg

REPO = Path(__file__).resolve().parents[2]
CUR, SMALL, BIG, OTHER = "example/current-35b", "example/tiny-3b", "example/big-70b", "example/other-27b"


@pytest.fixture
def store(tmp_path):
    return tg.Store(tmp_path / "logos")


def chk(name, ok, detail=""):
    return {"check": name, "ok": ok, "detail": detail}


def suite(passes, total=10, secs=60):
    return {"checks": [chk(f"c{i}", i < passes) for i in range(total)], "task_secs": [20.0] * 3, "secs": secs}


def result(model, runs):
    return {"model": model, "runs": len(runs), "raw": {"runs": runs, "speed": [[{"prompt": "p", "prompt_tokens": 100,
            "read_tps": 900.0, "completion_tokens": 300, "write_tps": 60.0, "secs": 5, "source": "metrics"}]] * len(runs)}}


FINE = {"load_s": 40.0, "read_tps": 900.0, "write_tps": 24.0, "prompt_tokens": 16100, "tool_called": True, "tool_known": True,
        "raw_tool_call": False, "tool_s": 30.0}


# ── the screening ────────────────────────────────────────────────────────────────────────────

def measure(short=None, speed=None, reply="Saved.", rows=None, busy=None, agent_error=None):
    calls = []

    def direct(kind, limit):
        calls.append((kind, limit))
        got = short if kind == "short" else speed
        if isinstance(got, Exception):
            raise got
        return got if got is not None else {"answered": True, "read_tps": 900.0, "write_tps": 24.0, "prompt_tokens": 16100}

    def agent(prompt, limit):
        calls.append(("agent", limit))
        if agent_error:
            raise agent_error
        return reply

    default = [{"who": "test", "calls": True, "tool": "memory", "tool_ok": True, "prompt_tokens": 33000, "first_s": 30.0, "status": 200},
               {"who": "test", "status": 200}, {"who": "person", "calls": True, "status": 200}]
    got = tg.screen_measure(direct, agent, lambda since: default if rows is None else rows, clock=lambda: 1000.0, busy=busy)
    return got, calls


def test_the_screening_measures_in_three_steps_the_cheapest_first():
    got, calls = measure()
    assert calls == [("short", tg.SCREEN_LOAD_S), ("speed", tg.SCREEN_SPEED_S), ("agent", tg.SCREEN_TOOL_S)]
    assert got["read_tps"] == 900.0 and got["write_tps"] == 24.0 and got["prompt_tokens"] == 16100
    # the request of the agents' real size: a tool called, its name, the prompt's size and how fast it was read
    assert got["tool_called"] is True and got["tool_known"] is True and got["tool"] == "memory" and got["requests"] == 2
    assert got["agent_prompt_tokens"] == 33000 and got["agent_read_tps"] == 1100.0 and got["raw_tool_call"] is False
    assert "failed" not in got and tg.screen_outcome(got, FINE) == ""


def test_a_step_that_fails_ends_the_screening_there():
    got, calls = measure(short=TimeoutError("over 240 s"))
    assert got["failed"] == "load" and calls == [("short", tg.SCREEN_LOAD_S)]
    assert tg.screen_outcome(got, FINE) == "did not load"
    got, calls = measure(short={"answered": False})
    assert got["failed"] == "answer" and len(calls) == 1 and tg.screen_outcome(got, FINE) == "did not answer a short question"
    got, calls = measure(speed=TimeoutError("over 120 s"))
    assert got["failed"] == "speed" and [c[0] for c in calls] == ["short", "speed"]     # the test agent is never started
    assert tg.screen_outcome(got, FINE) == "too slow: a 16,000-token prompt took over 2 minutes"
    got, _ = measure(agent_error=TimeoutError())
    assert got["failed"] == "tool_time"
    assert tg.screen_outcome(got, FINE) == "too slow: no answer to a request of the agents' size in 3 minutes"


def test_the_reasons_a_candidate_is_skipped_in_plain_words():
    slow_writer = {**FINE, "write_tps": 3.2}
    assert tg.screen_outcome(slow_writer, FINE) == "too slow: writes 3.2 tokens a second against 24"
    assert tg.screen_outcome({**FINE, "read_tps": 120.0}, FINE) == "too slow: reads 120 tokens a second against 900"
    assert tg.screen_outcome({**FINE, "write_tps": 7.3}, FINE) == ""                 # 0.3 times and over passes
    assert tg.screen_outcome({**FINE, "write_tps": 7.1}, FINE).startswith("too slow")
    assert tg.screen_outcome({**FINE, "tool_called": False}, FINE) == "made no tool call"
    assert tg.screen_outcome({**FINE, "raw_tool_call": True, "tool_called": False}, FINE) == "answered with raw tool-call text"
    assert tg.screen_outcome({**FINE, "tool_known": False}, FINE) == "called a tool that does not exist"
    got, _ = measure(reply="<tool_call>{\"name\": \"memory\"}</tool_call>", rows=[])
    assert got["raw_tool_call"] and got["tool_called"] is False


def test_what_the_current_model_did_not_do_itself_is_not_held_against_a_candidate():
    # no tool call seen for the current model either (the guard not telling, say): the step is at fault
    base = {**FINE, "tool_called": False}
    assert tg.screen_outcome({**FINE, "tool_called": False}, base) == ""
    assert tg.screen_outcome({"failed": "tool_time"}, base) == ""
    # no figures for the current model: nothing to be slower than; the fixed limits still hold
    assert tg.screen_outcome({**FINE, "write_tps": 1.0}, {}) == ""
    assert tg.screen_outcome({"failed": "speed"}, {}) != "" and tg.screen_outcome({"failed": "load"}, None) == "did not load"
    # the test agent itself did not start: not the model's doing
    got, _ = measure(agent_error=RuntimeError("could not start the bench agent"))
    assert "error" in got and "failed" not in got and tg.screen_outcome(got, FINE) == ""
    # the guard cannot say what the requests did: the tool call is not judged
    got = tg.screen_measure(lambda k, l: {"answered": True}, lambda p, l: "Saved.", lambda since: None, clock=lambda: 5.0)
    assert "tool_called" not in got and tg.screen_outcome(got, FINE) == ""


def test_a_step_that_ran_out_of_time_while_the_household_used_the_model_is_marked():
    got, _ = measure(speed=TimeoutError(), busy=lambda since: True)
    assert got["failed"] == "speed" and got["busy"] is True
    got, _ = measure(speed=TimeoutError(), busy=lambda since: False)
    assert "busy" not in got
    got, _ = measure(busy=lambda since: True)                  # nothing failed: nothing to excuse
    assert "busy" not in got


# ── the time limits ──────────────────────────────────────────────────────────────────────────

BASE = {"suites": {"writes": {"passed": 9, "total": 10, "secs": 600}, "brain": {"passed": 10, "total": 10, "secs": 60},
                   "filing": {"passed": 8, "total": 10, "secs": 1200}}, "secs": 3000.0}


def test_a_candidate_may_take_three_times_the_current_models_time_and_its_share_of_the_night():
    assert tg.limit_times(None) == 3.0
    assert tg.limit_times({"not_slower": 0.2}) == 7.5          # a household that lets a candidate be slower
    # four hours left, two candidates to go: half each, but never over three times the current model's 50 minutes
    p = tg.plan_for(BIG, CUR, 4 * 3600, 2, BASE)
    assert p["candidate"] and p["limit_s"] == 7200 and p["by"] == "share"
    p = tg.plan_for(BIG, CUR, 6 * 3600, 1, BASE)
    assert p["limit_s"] == 9000 and p["by"] == "speed"
    # each check: three times the current model's, never under five minutes
    assert p["suite_limits"] == {"writes": 1800, "brain": 300, "filing": 3600}
    # a quick current model: the floor of fifteen minutes
    assert tg.plan_for(BIG, CUR, 6 * 3600, 1, {"suites": {}, "secs": 120.0})["limit_s"] == 900
    # no run of the current model to go by: the share alone
    p = tg.plan_for(BIG, CUR, 3 * 3600, 3, None)
    assert p["limit_s"] == 3600 and p["by"] == "share" and p["suite_limits"] == {}


def test_the_current_models_run_leaves_half_the_night_to_the_candidates():
    p = tg.plan_for(CUR, CUR, 5 * 3600, 3, None)
    assert not p["candidate"] and p["limit_s"] == 9000 and p["suite_limits"] == {}
    # a later round: what its last run took and a quarter, when half of what is left is less
    assert tg.plan_for(CUR, CUR, 4000, 1, BASE)["limit_s"] == 3750
    assert tg.plan_for(CUR, CUR, 3200, 1, BASE)["limit_s"] == 3200           # never past the end
    assert tg.plan_for(CUR, CUR, 6 * 3600, 0, None)["limit_s"] == tg.RUN_TIMEOUT_S


def test_the_yardstick_is_the_current_models_own_run():
    r = result(CUR, [{"writes": suite(9, secs=600), "noticeboard": {"checks": [chk("suite_ran", False, "KeyError")], "secs": 5}}])
    assert tg.base_of(r, 3000) == {"suites": {"writes": {"passed": 9, "total": 10, "secs": 600.0,
                                                         "checks": [f"c{i}" for i in range(10)]}}, "secs": 3000.0}
    assert tg.base_of({}, 10) is None


# ── the signs watched while a run goes ───────────────────────────────────────────────────────

def watch(**plan):
    return tg.Watch(BIG, {**tg.plan_for(BIG, CUR, 6 * 3600, 1, BASE), **plan}, started=1000.0)


def row(i, status=200, **kw):
    return {"id": i, "who": "test", "ended": 1000.0 + i, "status": status, "seconds": 20.0, **kw}


def test_a_run_over_its_limit_is_too_slow_or_out_of_time():
    w = watch()
    assert w.check(1000.0 + 8999) is None
    assert w.check(1000.0 + 9000) == {"outcome": "stopped", "sign": "too_slow", "why": "too slow: over 3 times the current model's time"}
    w = tg.Watch(BIG, tg.plan_for(BIG, CUR, 3600, 1, BASE), started=0.0)         # the night's end comes first
    assert w.check(3600.0) == {"outcome": "out_of_time", "sign": "time", "why": ""}
    cur = tg.Watch(CUR, tg.plan_for(CUR, CUR, 7200, 1, None), started=0.0)
    assert cur.check(3599.0) is None and cur.check(3600.0)["outcome"] == "out_of_time"


def test_a_check_over_its_limit_is_stuck_and_tried_once_more():
    w = watch()
    w.suite_started("writes", 1000.0)
    assert w.check(1000.0 + 1799) is None
    got = w.check(1000.0 + 1800)
    # 13 Dec: one check over its time is not a slow model; the night runs that check once more (run_night)
    assert got == {"outcome": "stuck", "sign": "suite_over", "suite": "writes",
                   "why": "writes did not finish in 30 minutes, against 10 minutes for the current model"}
    w.suite_done({"name": "writes", "secs": 1800, "checks": suite(9)["checks"]}, 2800.0)
    assert w.suite == "" and w.check(2900.0) is None
    w.suite_started("mail", 2900.0)                            # a check the current model has no time for: the run's limit only
    assert w.check(2900.0 + 5000) is None


def test_three_requests_in_a_row_timed_out_or_dropped():
    w = watch()
    w.rows([row(1, "dropped"), row(2, "gone"), row(3, 200), row(4, "gone"), row(5, 200, seconds=880.0)])
    assert w.check(1100.0) is None and w.signs["dropped"] == 1 and w.signs["timeouts"] == 3 and w.streak == 2
    # cut for a household request, or stopped by hand: not the model's doing, and not a break in the row either
    w.rows([row(6, "yielded"), row(7, "stopped"), row(5, 200, seconds=880.0)])
    assert w.streak == 2 and w.signs["gave_way"] == 1
    w.rows([row(8, "gone")])                                   # while the cut one's time ran: the household's doing, no sign
    assert w.streak == 2 and w.check(1100.0) is None
    w.rows([row(60, "gone")])
    # each of the three too slow while the model served only the test: the model's failure
    assert w.check(1100.0) == {"outcome": "stopped", "sign": "requests_failing", "why": "3 requests in a row timed out"}
    # the household's requests, and those from before this run, are not this run's
    w2 = watch()
    w2.rows([{**row(1, "dropped"), "who": "person"}, {**row(2, "dropped"), "ended": 900.0}] * 3)
    assert w2.streak == 0 and w2.check(1100.0) is None
    assert w.live()["signs"] == {"timeouts": 5, "dropped": 1, "gave_way": 1}
    # connections that broke: the run stops, but as disturbed. A request that timed out behind the household's is
    # no part of the row at all (11 Dec: the time it waited is not the model's)
    w3 = watch()
    w3.rows([row(1, "dropped"), row(2, 502), row(3, "gone", waited_s=400.0)])
    assert w3.check(1100.0) is None and w3.streak == 2 and w3.signs["timeouts"] == 1
    w3.rows([row(4, 503)])
    got = w3.check(1100.0)
    assert got["outcome"] == "disturbed" and got["why"] == "3 requests in a row were dropped or timed out behind others"


def test_raw_tool_call_text_and_replies_that_never_end():
    w = watch()
    bad = [chk("a", False, "<tool_call>{\"name\": \"memory\""), chk("b", False, "[TOOL_CALLS] write_file"), chk("c", True, "<tool_call>")]
    w.suite_done({"name": "writes", "secs": 60, "checks": bad + suite(8)["checks"]}, 1100.0)
    assert w.signs["raw_tool_calls"] == 2 and w.check(1100.0) is None
    w.suite_done({"name": "brain", "secs": 60, "checks": [chk("d", False, "<|tool_call|>x"), chk("e", False, "timed out after 300 s")] + suite(10)["checks"]}, 1200.0)
    assert w.check(1200.0) == {"outcome": "stopped", "sign": "raw_tool_calls", "why": "answered with raw tool-call text 3 times"}
    assert w.signs["timeouts"] == 1
    w = watch()                                        # no tools offered (group_chat): the model's own wrong answer
    w.suite_done({"name": "group_chat", "secs": 60, "checks": [chk("f", False, "<tool_call>\n<function=execute_code>")] * 3
                  + suite(8)["checks"]}, 1100.0)
    assert w.signs["raw_tool_calls"] == 0 and w.check(1100.0) is None
    w = watch()
    w.rows([row(1, cut=True, completion_tokens=4096), row(2, cut=True, completion_tokens=400), row(3, cut=True, completion_tokens=8000)])
    assert w.check(1100.0) is None                             # the speed check's short answers are cut by design
    w.rows([row(4, cut=True, completion_tokens=4096)])
    assert w.check(1100.0) == {"outcome": "stopped", "sign": "never_ends", "why": "3 replies ran to the token limit without ending"}


def test_first_checks_so_far_below_that_the_bar_cannot_be_reached():
    w = watch()
    w.suite_done({"name": "writes", "secs": 60, "checks": suite(7)["checks"]}, 1100.0)
    # 7 of 10, then everything else passed: 27 of 30 = 90%, and the bar asks 95% of the current model's 90%: still open
    assert w.check(1100.0) is None
    w.suite_done({"name": "brain", "secs": 60, "checks": suite(2)["checks"]}, 1200.0)
    got = w.check(1200.0)
    # 9 of 20, then filing all passed: 19 of 30 = 63%, ten points and more under 95% of 90%
    assert got["sign"] == "below_bar"
    assert got["why"] == "too far below the bar: 9 of 20 checks passed so far; at best 63% against the current model's 90%"
    # a check that crashed is not counted against it, and without a yardstick nothing is hopeless
    w = watch()
    w.suite_done({"name": "writes", "secs": 5, "checks": [chk("suite_ran", False, "KeyError")]}, 1100.0)
    assert w.check(1100.0) is None and w.done == {}
    w = tg.Watch(BIG, tg.plan_for(BIG, CUR, 3600, 1, None), started=1000.0)
    w.suite_done({"name": "writes", "secs": 60, "checks": suite(0)["checks"]}, 1100.0)
    assert w.check(1100.0) is None


def test_the_current_model_is_only_ever_stopped_by_its_time():
    w = tg.Watch(CUR, tg.plan_for(CUR, CUR, 7200, 1, None), started=1000.0)
    w.rows([row(i, "dropped") for i in range(1, 9)])
    w.suite_done({"name": "writes", "secs": 60, "checks": [chk(f"x{i}", False, "<tool_call>") for i in range(5)]}, 1100.0)
    assert w.check(1100.0) is None


# ── the night: order, outcomes and words ─────────────────────────────────────────────────────

class Clock:
    def __init__(self, at):
        self.t = at

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += dt.timedelta(seconds=s)


def night(store, tmp_path, *, cands, screens=None, runs=None, minutes=30, rounds=1, end=None, queue=None):
    """A night with made-up models. ``screens``: model -> the screening's figures (or a list, one per try).
    ``runs``: model -> what its run does: "stop:<why>" (stopped, a partial result kept), "none", Stopped, or left out
    (a whole run)."""
    clock = Clock(dt.datetime(2026, 12, 12, 1, 0))
    seen = {"ran": [], "screened": [], "tidied": 0, "plans": {}, "live": []}

    def run_eval(model, plan):
        seen["ran"].append(model)
        seen["plans"].setdefault(model, []).append(plan)
        what = (runs or {}).get(model)
        if isinstance(what, list):
            what = what.pop(0) if what else None
        if isinstance(what, Exception):
            clock.t += dt.timedelta(minutes=5)
            raise what
        f = tmp_path / f"2026-12-12_{len(seen['ran'])}_{model.replace('/', '-')}.json"
        if isinstance(what, str) and what.startswith("stop:"):
            clock.t += dt.timedelta(minutes=6)
            f.write_text(json.dumps({**result(model, [{"writes": suite(2)}]), "stopped": True}))
            outcome, _, why = what[5:].partition("|")
            return {"path": f, "stopped": {"outcome": outcome or "stopped", "sign": "x", "why": why}, "signs": {"timeouts": 4}}
        clock.t += dt.timedelta(minutes=minutes)
        if what == "none":
            return {"path": None, "stopped": None}
        f.write_text(json.dumps(result(model, [{"writes": suite(9, secs=600), "brain": suite(10, secs=60)}])))
        return {"path": f, "stopped": None, "signs": {}}

    def screen(model):
        seen["screened"].append(model)
        clock.t += dt.timedelta(minutes=2)
        got = (screens or {}).get(model, FINE)
        return got.pop(0) if isinstance(got, list) else got

    def tidy():
        seen["tidied"] += 1

    settings = {**tg.DEFAULTS, "on": True, "candidates": cands, "rounds": rounds}
    rec = tg.run_night(night="2026-12-11", settings=settings, current=CUR, end=end or dt.datetime(2026, 12, 12, 6), now=clock,
                       sleep=clock.sleep, read_queue=queue or (lambda: {"running": 0, "waiting": 0}),
                       pc_state=lambda: ({"linked": True, "heard": True, "game": ""}, False), run_eval=run_eval,
                       read_build=lambda m: "b7100", store=store, screen=screen, tidy=tidy, live=seen["live"].append)
    return rec, seen


def test_the_candidates_run_in_the_order_set_and_a_failing_one_does_not_cost_the_night(store, tmp_path):
    slow = {**FINE, "write_tps": 3.0}
    rec, seen = night(store, tmp_path, cands=[SMALL, BIG, OTHER], screens={SMALL: slow})
    assert seen["screened"] == [CUR, SMALL, BIG, OTHER]              # the order the owner set, the current model first
    assert seen["ran"] == [CUR, BIG, OTHER]                          # the tiny one never got a run: two minutes, not the night
    assert rec["models"][SMALL] == {"outcome": "skipped", "why": "too slow: writes 3 tokens a second against 24", "after_s": 120}
    assert {m: o["outcome"] for m, o in rec["models"].items()} == {CUR: "compared", SMALL: "skipped", BIG: "compared", OTHER: "compared"}
    assert rec["screen"][SMALL]["write_tps"] == 3.0 and rec["screen"][CUR]["write_tps"] == 24.0     # the numbers are kept
    assert seen["tidied"] == 1 and SMALL not in rec["results"]
    assert rec["outcome"] == "ran" and rec["verdict"]["outcome"] == "keep"
    assert rec["verdict"]["summary"].endswith(f"{SMALL} was skipped at screening: too slow: writes 3 tokens a second against 24.")
    assert tg.night_notice(store) is None
    # the candidates' limits came from the current model's own run: three times its half hour, and each check's
    plan = seen["plans"][BIG][0]
    assert plan["limit_s"] == 5400 and plan["by"] == "speed" and plan["suite_limits"] == {"writes": 1800, "brain": 300}
    assert [s["phase"] for s in seen["live"][:3]] == ["waiting", "screening", "running"] and seen["live"][2]["model"] == CUR


def test_a_candidate_stopped_early_is_out_for_the_night_and_its_part_run_is_not_counted(store, tmp_path):
    rec, seen = night(store, tmp_path, cands=[SMALL, BIG], rounds=2, minutes=20,
                      runs={SMALL: "stop:stopped|3 requests in a row timed out or were dropped"})
    assert seen["ran"] == [CUR, SMALL, BIG, CUR, BIG]                # not tried again in the second round
    assert seen["screened"] == [CUR, SMALL, BIG]                     # screened once each
    o = rec["models"][SMALL]
    assert o["outcome"] == "stopped" and o["after_s"] == 360 and o["signs"] == {"timeouts": 4}
    assert SMALL not in rec["results"] and len(rec["partial"][SMALL]) == 1 and store.result(rec["partial"][SMALL][0])["stopped"] is True
    assert f"{SMALL} was dropped after 6 minutes: 3 requests in a row timed out or were dropped." in rec["verdict"]["summary"]
    assert SMALL not in rec["verdict"]["models"] and seen["tidied"] == 1
    # a later night does not pool the part run
    assert tg.earlier_results(store, CUR, [SMALL], ["b7100"], time.time()) == {}


def test_a_night_with_no_comparison_says_what_happened_to_each_model(store, tmp_path):
    rec, seen = night(store, tmp_path, cands=[SMALL, BIG, OTHER], end=dt.datetime(2026, 12, 12, 1, 55),
                      screens={SMALL: {"failed": "load", "detail": "URLError"}},
                      runs={BIG: "stop:out_of_time|"})
    # 01:02 the current model (30 min), the tiny one skipped, the big one runs out of its time, the last has too little left
    assert seen["ran"] == [CUR, BIG]
    assert {m: o["outcome"] for m, o in rec["models"].items()} == {CUR: "ran", SMALL: "skipped", BIG: "out_of_time", OTHER: "not_reached"}
    assert rec["verdict"]["outcome"] == "incomplete"
    assert rec["verdict"]["summary"] == (f"No comparison tonight. {CUR} ran, with nothing to compare it with. "
                                         f"{SMALL} was skipped at screening: did not load. {BIG} ran out of time after 6 minutes. "
                                         f"{OTHER}: not reached. Still to get: {CUR} 1 of 3 clean runs, {BIG} 0 of 3 clean runs, {OTHER} 0 of 3 clean runs.")
    assert rec["verdict"]["clean_runs"] == {CUR: 1, SMALL: 0, BIG: 0, OTHER: 0}
    assert "Not enough results" not in rec["verdict"]["summary"]
    tg.finish(store, rec, [], [], time.time())
    n = tg.night_notice(store)                                       # one short item for whoever manages the models
    assert n["kind"] == "model_test" and n["type"] == "update" and n["title"] == "The model test compared nothing"
    assert f"{SMALL} was skipped at screening: did not load." in n["text"] and len(n["text"]) <= 240
    assert tg.night_notice(store, now=time.time() + 8 * 86400) is None        # for a week
    from gateway import notify_prefs
    assert notify_prefs.FEED_KIND["model_test"] == "requests"


def test_no_notice_for_a_night_nothing_failed_in_and_the_proposal_carries_the_outcomes(store, tmp_path):
    rec, _ = night(store, tmp_path, cands=[BIG], end=dt.datetime(2026, 12, 12, 1, 40))     # out of time only: no model failed
    tg.finish(store, rec, [], [], time.time())
    assert tg.night_notice(store) is None
    v = {"outcome": "switch", "winner": BIG, "current": CUR, "summary": f"{BIG} meets the bar: 95% vs 91%. {SMALL} was skipped at screening: did not load."}
    seen = {"current": CUR, "candidates": [BIG, SMALL], "models": {SMALL: {"outcome": tg.SKIPPED, "why": "did not load"}}}
    p = tg.make_proposal("2026-12-11", v, [], [], 1.0, seen)
    store.save_proposal(p)
    assert f"{tg.model_name(SMALL)} was skipped at screening: did not load" in tg.notification(store)["lines"]


def test_every_candidate_failing_leaves_a_skipped_night_that_says_why(store, tmp_path):
    rec, seen = night(store, tmp_path, cands=[SMALL], screens={SMALL: {**FINE, "tool_called": False}}, runs={CUR: "none"})
    said = f"{CUR} was disturbed (its run ended without a result): it still needs a clean run. {SMALL} was skipped at screening: made no tool call."
    assert rec["outcome"] == "skipped" and rec["reason"] == said
    tg.finish(store, rec, [], [], time.time())
    assert tg.night_notice(store)["text"] == said


def test_a_screening_the_household_disturbed_is_done_again_and_never_held_against_the_model(store, tmp_path):
    disturbed = {"failed": "speed", "busy": True}
    rec, seen = night(store, tmp_path, cands=[BIG], screens={BIG: [dict(disturbed), FINE]})
    assert seen["screened"] == [CUR, BIG, BIG] and rec["models"][BIG]["outcome"] == "compared"
    rec, seen = night(store, tmp_path, cands=[BIG], screens={BIG: [dict(disturbed), dict(disturbed)]})
    assert seen["ran"] == [CUR, BIG] and "failed" not in rec["screen"][BIG]
    assert any("disturbed by the household's requests twice" in n for n in rec["notes"])


def test_the_current_model_failing_its_own_screening_is_noted_and_candidates_are_not_judged_by_it(store, tmp_path):
    rec, seen = night(store, tmp_path, cands=[BIG], screens={CUR: {**FINE, "tool_called": False}, BIG: {**FINE, "tool_called": False}})
    assert seen["ran"] == [CUR, BIG] and any("the current model did not pass the screening itself (made no tool call)" in n for n in rec["notes"])


def test_a_night_told_to_stop_keeps_its_record(store, tmp_path):
    rec, seen = night(store, tmp_path, cands=[SMALL, BIG], runs={SMALL: tg.Stopped("the test was stopped")})
    assert seen["ran"] == [CUR, SMALL]
    assert rec["notes"][-1] == "stopped: the test was stopped" and rec["outcome"] == "ran"
    assert {m: o["outcome"] for m, o in rec["models"].items()} == {CUR: "ran", SMALL: "not_reached", BIG: "not_reached"}
    assert rec["verdict"]["summary"].startswith("No comparison tonight.")


def test_the_tests_own_requests_do_not_keep_it_waiting_for_quiet():
    looks = tg.QuietLooks(1)
    assert looks.look({"running": 1, "waiting": 2, "test_running": 1, "test_waiting": 2})
    assert not looks.look({"running": 1, "waiting": 1, "test_running": 0, "test_waiting": 1})
    assert not looks.look({"running": 0, "waiting": 1})


def test_the_words_for_each_outcome():
    assert tg.sentence("m", {"outcome": "compared"}) == ""
    assert tg.sentence("m", {"outcome": "stopped", "why": "too slow: over 3 times the current model's time", "after_s": 5400}) == \
        "m was dropped after 1 hour 30 minutes: too slow: over 3 times the current model's time."
    assert tg.sentence("m", {"outcome": "out_of_time"}) == "m ran out of time."
    assert tg.sentence("m", {"outcome": "not_reached"}) == "m: not reached."


# ── the card: what the night is at ───────────────────────────────────────────────────────────

def test_the_card_says_which_model_which_check_how_long_and_the_signs_so_far(store, monkeypatch):
    now = time.time()
    store.save_live({"night": "2026-12-11", "pid": 1, "model": BIG, "phase": "running", "run": 3, "runs": 8, "since": now - 1500,
                     "suite": "filing", "suite_since": now - 720, "signs": {"timeouts": 2, "dropped": 0}})
    monkeypatch.setattr(tg, "unit_active", lambda: True)
    v = tg.view(store, {}, CUR)
    assert v["running"] is True
    assert v["live"]["model"] == BIG and v["live"]["suite"] == "filing" and v["live"]["signs"] == {"timeouts": 2}
    assert 715 <= v["live"]["seconds"] <= 725 and 1495 <= v["live"]["run_seconds"] <= 1505 and (v["live"]["run"], v["live"]["runs"]) == (3, 8)
    monkeypatch.setattr(tg, "unit_active", lambda: False)
    assert tg.view(store, {}, CUR)["live"] is None
    store.save_live(None)
    assert store.live() == {} and tg.live_view({}, now) is None


# ── ending cleanly ───────────────────────────────────────────────────────────────────────────

def test_what_a_dead_night_left_is_cleared_by_the_dashboard(store):
    assert not tg.leftover(True, {"pid": 1}, True, False)             # a night is running: its own business
    assert not tg.leftover(False, {"pid": 1}, True, True)             # someone runs the evals by hand: theirs
    assert tg.leftover(False, {"pid": 1}, None, False) and tg.leftover(False, {}, True, False)
    assert not tg.leftover(False, {}, False, False) and not tg.leftover(False, {}, None, False)
    ran, looked = [], []
    bench = lambda: looked.append(1) or True
    kw = dict(runner=lambda argv: ran.append(argv) or 0, active=lambda: False, evals=lambda: False)
    assert tg.tidy_tick(store, bench, n=3, **kw) is False and looked == []      # the bench agent is looked for every tenth look
    assert tg.tidy_tick(store, bench, n=10, **kw) is True and ran[-1][-2:] == [str(tg.SCRIPT), "tidy"]
    store.save_live({"night": "2026-12-11", "pid": 99999999, "model": BIG})
    looked.clear()
    assert tg.tidy_tick(store, bench, n=3, **kw) is True and looked == []        # its status is still there: at once
    assert tg.tidy_tick(store, bench, n=3, **{**kw, "active": lambda: True}) is False
    assert tg.tidy_tick(store, bench, n=3, **{**kw, "evals": lambda: True}) is False
    assert tg.tidy_tick(store, lambda: False, n=10, **{**kw, "runner": lambda argv: 1 / 0}) is False


def test_the_unit_is_given_time_to_tidy_up_when_stopped():
    argv = tg.start_argv("2026-12-11")
    assert "--property=TimeoutStopSec=300" in argv and "--property=KillMode=mixed" in argv


def _script(name):
    loader = SourceFileLoader(f"logos_script_{name.replace('-', '_')}_failing", str(REPO / "scripts" / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class FakeRuntime:
    """The runtime as the night's script uses it: a guard that answers, agents by name, no Docker."""
    posted, phases_now = [], {}

    def __init__(self, repo=None):
        self.runner = self

    def http(self, url, *, data=None, headers=None, timeout=10, method=None):
        if data is not None:
            FakeRuntime.posted.append((url, json.loads(data)))
            return json.dumps({"ok": True, "stopped": 1, "dropped": 2}).encode()
        return json.dumps({"model_server_off": False, "queue": {"running": 0, "waiting": 0}, "recent": []}).encode()

    def defined(self):
        return ["alex", "bench", "bench-peer"]

    def load(self, name):
        return {"name": name, "role": "test" if name.startswith("bench") else None,
                "model": {"default": CUR, "base_url": "http://192.0.2.1:9/v1"}}

    def phases(self):
        return dict(FakeRuntime.phases_now)


def test_tidying_drops_the_tests_requests_and_takes_the_bench_agent_down():
    script = _script("logos-testing-ground")
    FakeRuntime.posted, FakeRuntime.phases_now = [], {"alex": "Ready", "bench": "Ready"}
    said, downed = [], []
    script.tidy(FakeRuntime(), "http://127.0.0.1:1", say=said.append, down=lambda n: downed.append(n) or 0)
    assert downed == ["bench"]                                         # the test agent that is up; never a household agent
    assert FakeRuntime.posted == [("http://127.0.0.1:1/guard/drop", {"who": "test"})] * 2     # before, and after it is down
    assert "bench: taken down" in said and any("1 running, 2 waiting" in s for s in said)
    FakeRuntime.posted, FakeRuntime.phases_now = [], {"alex": "Ready"}
    script.tidy(FakeRuntime(), "http://127.0.0.1:1", say=said.append, down=lambda n: downed.append(n) or 0)
    assert downed == ["bench"] and len(FakeRuntime.posted) == 1        # nothing up: the queue is still cleared
    # a guard that does not answer and an agent that will not go down never stop the night's end
    rt = FakeRuntime()
    rt.http = lambda *a, **k: 1 / 0
    FakeRuntime.phases_now = {"bench": "Ready"}
    script.tidy(rt, "http://127.0.0.1:1", say=said.append, down=lambda n: 1 / 0)
    assert any("could not be taken down" in s for s in said) and any("did not take the drop" in s for s in said)


FAKE_EVAL = '''import json, signal, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent.parent
if "--screen" in sys.argv:
    print('screen: ' + json.dumps({"load_s": 1.0, "read_tps": 900.0, "write_tps": 24.0, "tool_called": True, "tool_known": True}), flush=True)
    sys.exit(0)
(here / "argv.txt").write_text(" ".join(sys.argv[1:]))
def stop(*_):
    (here / "results").mkdir(exist_ok=True)
    (here / "results" / "part.json").write_text(json.dumps({"model": "m", "stopped": True, "raw": {"runs": [{}]}}))
    print("saved: results/part.json", flush=True)
    sys.exit(3)
signal.signal(signal.SIGTERM, stop)
print("running writes ...", flush=True)
print('suite: ' + json.dumps({"name": "writes", "secs": 3, "checks": [{"check": "a", "ok": True, "detail": ""}]}), flush=True)
print("running brain ...", flush=True)
time.sleep(60)
'''


def _fake_repo(tmp_path, script, monkeypatch):
    (tmp_path / "scripts").mkdir(exist_ok=True)
    (tmp_path / "scripts" / "logos-eval").write_text(FAKE_EVAL)
    (tmp_path / "scripts" / "logos-agent").write_text(
        "import sys\nfrom pathlib import Path\nwith open(Path(__file__).resolve().parent.parent / 'agent.txt', 'a') as f:\n    f.write(' '.join(sys.argv[1:]) + '\\n')\n")
    monkeypatch.setattr(script, "REPO", tmp_path)
    monkeypatch.setattr(script, "services", lambda: {})
    monkeypatch.setattr(script, "POLL_S", 0.2)
    monkeypatch.setattr(script, "ROWS_EVERY_S", 0.2)
    monkeypatch.setattr(script, "STOP_GRACE_S", 5)


def test_a_run_is_stopped_on_a_sign_from_the_guard_and_keeps_what_it_finished(tmp_path, monkeypatch):
    script = _script("logos-testing-ground")
    _fake_repo(tmp_path, script, monkeypatch)
    t0 = time.time()
    rows = [{"id": i, "who": "test", "ended": t0 + 5 + i, "status": "dropped", "seconds": 30.0} for i in range(3)]
    lives, watches = [], []
    # the requests fail while the brain check runs: the guard's rows say so once the run is there (13 Dec: given
    # from the first look, a busy machine stopped the run before its output had been read, and "writes" was missing)

    class Kept(tg.Watch):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            watches.append(self)
    monkeypatch.setattr(tg, "Watch", Kept)
    monkeypatch.setattr(script, "guard_rows", lambda guard: rows if watches and watches[-1].suite == "brain" else [])
    plan = tg.plan_for(BIG, CUR, 3600, 1, BASE)
    got = script.run_eval(BIG, plan, ["writes", "brain"], "http://127.0.0.1:1/test/v1", "http://127.0.0.1:1/guard/health", lives.append)
    assert time.time() - t0 < 20
    assert got["stopped"]["sign"] == "requests_failing" and got["stopped"]["outcome"] == "disturbed" and got["signs"] == {"dropped": 3}
    assert [e["kind"] for e in got["report"]["events"]] == ["dropped"] and "writes" in got["report"]["windows"]
    assert got["path"] == tmp_path / "results" / "part.json"          # the eval saved what it had finished
    assert (tmp_path / "argv.txt").read_text() == f"--only writes,brain --model {BIG} --via http://127.0.0.1:1/test/v1"
    assert lives and lives[-1]["suite"] == "brain" and lives[-1]["signs"] == {"dropped": 3}
    script.run_eval(BIG, plan, ["writes"], "http://127.0.0.1:1/test/v1", None, via_agent="http://127.0.0.1:1/test/agent/v1")
    assert (tmp_path / "argv.txt").read_text() == (f"--only writes --model {BIG} --via http://127.0.0.1:1/test/v1 "
                                                   "--via-agent http://127.0.0.1:1/test/agent/v1")


def test_the_screening_is_read_from_the_evals_own_line(tmp_path, monkeypatch):
    script = _script("logos-testing-ground")
    _fake_repo(tmp_path, script, monkeypatch)
    got = script.screen(BIG, "http://127.0.0.1:1/test/v1", "http://127.0.0.1:1/guard/health")
    assert got["write_tps"] == 24.0 and got["tool_called"] is True
    (tmp_path / "scripts" / "logos-eval").write_text("print('nothing useful')\n")
    assert "error" in script.screen(BIG)


def test_sigterm_ends_the_night_with_its_record_the_bench_agent_down_and_the_queue_cleared(tmp_path, monkeypatch):
    """`systemctl --user stop logos-testing-ground` (and the limit of whoever started it) is a SIGTERM to the night:
    11 Dec, that left the bench agent up and its requests in the guard's queue for a quarter of an hour."""
    script = _script("logos-testing-ground")
    _fake_repo(tmp_path, script, monkeypatch)
    from gateway import agent_runtime, model_gateway, model_pc
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(agent_runtime, "AgentRuntime", FakeRuntime)
    monkeypatch.setattr(model_gateway, "ModelGateway", lambda rt: type("G", (), {"bind_address": lambda self: "127.0.0.1"})())
    monkeypatch.setattr(model_pc, "view", lambda *a: {"linked": False})
    monkeypatch.setattr(model_pc, "load", lambda *a: {})
    monkeypatch.setattr(tg, "wait_quiet", lambda *a, **k: True)
    monkeypatch.setattr(script, "guard_rows", lambda guard: [])
    monkeypatch.setattr(script, "put_back", lambda *a, **k: (_ for _ in ()).throw(AssertionError("not after a stop")))
    FakeRuntime.posted, FakeRuntime.phases_now = [], {"bench": "Ready"}
    store = tg.Store()
    store.save_settings({**tg.DEFAULTS, "candidates": [SMALL, BIG]})
    monkeypatch.setattr(sys, "argv", ["logos-testing-ground", "run", "--now", "--hours", "2", "--first", BIG])
    before = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    seen_live = []

    def kill_when_running():
        for _ in range(200):
            live = store.live()
            if live.get("phase") == "running" and live.get("suite") == "brain":
                seen_live.append(live)
                break
            time.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)
    threading.Thread(target=kill_when_running, daemon=True).start()
    t0 = time.time()
    try:
        assert script.main() == 0
    finally:
        for s, h in before.items():
            signal.signal(s, h)
    assert time.time() - t0 < 40
    assert seen_live and seen_live[0]["model"] == CUR and seen_live[0]["pid"] == os.getpid()
    rec = store.history()[-1]                                          # the record is kept
    assert rec["candidates"] == [BIG, SMALL]                           # --first: that candidate at the head, for this night
    assert rec["notes"][-1] == "stopped: the test was stopped"
    assert {m: o["outcome"] for m, o in rec["models"].items()} == {CUR: "not_reached", BIG: "not_reached", SMALL: "not_reached"}
    assert store.live() == {}                                          # nothing says "testing now" any more
    assert (tmp_path / "agent.txt").read_text().splitlines()[-1] == "down bench"
    drops = [p for p in FakeRuntime.posted if p[0].endswith("/guard/drop")]
    assert len(drops) >= 2 and drops[-1][1] == {"who": "test"}         # the last thing: the queue cleared after the agent is down
    assert (tmp_path / "results" / "part.json").exists()               # the eval was told too, and saved


def test_a_crash_tidies_up_too(tmp_path, monkeypatch):
    script = _script("logos-testing-ground")
    _fake_repo(tmp_path, script, monkeypatch)
    from gateway import agent_runtime, model_gateway, model_pc
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(agent_runtime, "AgentRuntime", FakeRuntime)
    monkeypatch.setattr(model_gateway, "ModelGateway", lambda rt: type("G", (), {"bind_address": lambda self: "127.0.0.1"})())
    monkeypatch.setattr(model_pc, "view", lambda *a: {"linked": False})
    monkeypatch.setattr(tg, "run_night", lambda **kw: 1 / 0)
    FakeRuntime.posted, FakeRuntime.phases_now = [], {"bench": "Ready"}
    tg.Store().save_settings({**tg.DEFAULTS, "candidates": [BIG]})
    tg.Store().save_live({"night": "x", "model": BIG})
    monkeypatch.setattr(sys, "argv", ["logos-testing-ground", "run", "--now"])
    before = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        with pytest.raises(ZeroDivisionError):
            script.main()
    finally:
        for s, h in before.items():
            signal.signal(s, h)
    assert (tmp_path / "agent.txt").read_text().count("down bench") == 2          # at the start (leftovers) and at the end
    assert tg.Store().live() == {} and len(FakeRuntime.posted) == 4


def test_tidy_by_hand_is_refused_while_a_night_runs(tmp_path, monkeypatch):
    script = _script("logos-testing-ground")
    _fake_repo(tmp_path, script, monkeypatch)
    from gateway import agent_runtime, model_gateway
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(agent_runtime, "AgentRuntime", FakeRuntime)
    monkeypatch.setattr(model_gateway, "ModelGateway", lambda rt: type("G", (), {"bind_address": lambda self: "127.0.0.1"})())
    FakeRuntime.posted, FakeRuntime.phases_now = [], {"bench": "Ready"}
    monkeypatch.setattr(tg, "unit_active", lambda: True)
    monkeypatch.setattr(sys, "argv", ["logos-testing-ground", "tidy"])
    assert script.main() == 1 and FakeRuntime.posted == []
    monkeypatch.setattr(tg, "unit_active", lambda: False)
    tg.Store().save_live({"night": "x", "model": BIG})
    assert script.main() == 0 and len(FakeRuntime.posted) == 2 and tg.Store().live() == {}


# ── scripts/logos-eval: what the night needs of it ───────────────────────────────────────────

def _eval_cli():
    loader = SourceFileLoader("logos_eval_cli_failing", str(REPO / "scripts" / "logos-eval"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class EvalRt:
    def load(self, name, *a, **k):
        return {"name": name, "model": {"default": BIG, "base_url": "http://192.0.2.1:9/v1"}}


def test_the_eval_says_how_each_suite_went_and_keeps_what_it_finished_when_stopped(monkeypatch, capsys):
    cli = _eval_cli()
    monkeypatch.setattr(cli, "fresh_bench", lambda rt: None)
    monkeypatch.setattr(cli, "upload", lambda *a: None)

    def suite_script(folder, **kw):
        if folder == "brain_checks":
            raise cli.Stop()                                   # SIGTERM while this suite runs
        return {"checks": [chk("memory", True), chk("file_edit", False, "<tool_call>")], "task_secs": [4.0]}
    monkeypatch.setattr(cli, "suite_script", suite_script)
    results = {}
    with pytest.raises(cli.Stop):
        cli.one_run(EvalRt(), ["writes", "brain", "judgement"], False, results)
    assert list(results) == ["writes", "brain"] and len(results["writes"]["checks"]) == 2
    assert tg.crashed(results["brain"]) and results["brain"]["checks"][0]["detail"] == "stopped before it ended"
    lines = [l for l in capsys.readouterr().out.splitlines() if l.startswith("suite: ")]
    assert len(lines) == 1
    row = json.loads(lines[0][7:])
    assert row["name"] == "writes" and [c["ok"] for c in row["checks"]] == [True, False]
    w = tg.Watch(BIG, {"candidate": True, "limit_s": 3600}, 0.0)   # and the night's watch reads that line as it is
    w.suite_done(row, 10.0)
    assert w.signs["raw_tool_calls"] == 1 and w.done == {"writes": {"passed": 1, "total": 2}}


def test_the_suites_that_call_the_model_directly_go_where_the_night_says(monkeypatch):
    cli = _eval_cli()
    assert cli.direct_base(EvalRt()) == "http://192.0.2.1:9/v1"
    monkeypatch.setattr(cli, "VIA", "http://127.0.0.1:1/test/v1")
    assert cli.direct_base(EvalRt()) == "http://127.0.0.1:1/test/v1"
    assert EvalRt().load("bench")["model"]["base_url"] == "http://192.0.2.1:9/v1"       # the bench agent's own address is not touched
    assert cli.direct_mark() == "plain" and cli.direct_base(EvalRt(), as_agent=True) == "http://127.0.0.1:1/test/v1"
    # 16 Dec: mail and group chat through the guard's door with the model profile's fixes; speed stays on the plain one
    monkeypatch.setattr(cli, "VIA_AGENT", "http://127.0.0.1:1/test/agent/v1")
    assert cli.direct_base(EvalRt(), as_agent=True) == "http://127.0.0.1:1/test/agent/v1"
    assert cli.direct_base(EvalRt()) == "http://127.0.0.1:1/test/v1" and cli.direct_mark() == "agent"
    monkeypatch.setattr(cli, "VIA", None)
    monkeypatch.setattr(cli, "VIA_AGENT", None)
    assert cli.direct_mark() is None


def test_the_evals_screening_prints_its_figures(monkeypatch, capsys):
    cli = _eval_cli()
    asked = []

    class Speed:
        @staticmethod
        def prompt_text(name, nonce):
            return f"[{nonce}] {name}"

        @staticmethod
        def ask(base, model, text, max_tokens, timeout=900):
            asked.append((base, model, max_tokens, text == tg.SCREEN_SHORT))
            return {"usage": {"prompt_tokens": 16100, "completion_tokens": 200},
                    "timings": {"prompt_per_second": 950.0, "predicted_per_second": 26.0}, "secs": 9.0}

        @staticmethod
        def pick(seen, metrics):
            return {"prompt_tokens": 16100, "completion_tokens": 200, "read_tps": 950.0, "write_tps": 26.0, "source": "timings"}

    monkeypatch.setattr(cli, "load", lambda name, folder="gateway": Speed)
    monkeypatch.setattr(cli, "VIA", "http://127.0.0.1:1/test/v1")
    monkeypatch.setattr(cli, "fresh_bench", lambda rt: None)
    monkeypatch.setattr(cli, "upload", lambda *a: None)
    monkeypatch.setattr(cli, "sandbox", lambda script, timeout=1800, stdin=None: "Saved: the spare key is in the blue tin.")
    old = signal.getsignal(signal.SIGALRM)
    try:
        assert cli.screen(EvalRt(), BIG, None) == 0
    finally:
        signal.signal(signal.SIGALRM, old)
    got = json.loads(next(l for l in capsys.readouterr().out.splitlines() if l.startswith("screen: "))[8:])
    assert asked == [("http://127.0.0.1:1/test/v1", BIG, 200, True), ("http://127.0.0.1:1/test/v1", BIG, 200, False)]
    assert got["read_tps"] == 950.0 and got["write_tps"] == 26.0 and got["raw_tool_call"] is False and "failed" not in got
    assert "tool_called" not in got                            # no guard to ask: the tool call is not judged


# ── whose failure: the model's, or the surroundings' ─────────────────────────────────────────

def ev(kind, words, hard=True, t=1050.0):
    return {"t": t, "kind": kind, "words": words, "hard": hard}


def test_every_failed_check_gets_its_cause():
    cause = tg.cause_of
    assert cause(chk("a", True), [ev("restart", "the model gateway restarted")]) == ("", "")
    # with nothing going on around it, a failure is the model's
    assert cause(chk("a", False, "said Tuesday"), []) == ("model", "wrong answer")
    assert cause(chk("a", False, "<tool_call>{\"name\""), []) == ("model", "raw tool-call text")
    assert cause(chk("a", False, "timed out after 300 s"), []) == ("model", "too slow, with the model serving only the test")
    # the surroundings: a restart, a request cut or dropped, the AI computer taken: whatever the check's own words
    for e in (ev("restart", "the model gateway restarted"), ev("gave_way", "a request was cut for one of the household's"),
              ev("dropped", "the model server dropped a request"), ev("pc", "the AI computer was busy")):
        assert cause(chk("a", False, "said Tuesday"), [e]) == ("surroundings", e["words"])
        assert cause(chk("a", False, "<tool_call>"), [e])[0] == "surroundings"
    # only slower (it waited behind others, the household had the model): a timeout is excused, a wrong answer is not
    waited = ev("queue", "a request waited 4 minutes in the queue behind others", hard=False)
    assert cause(chk("a", False, "timed out after 300 s"), [waited]) == ("surroundings", waited["words"])
    assert cause(chk("a", False, "said Tuesday"), [waited]) == ("model", "wrong answer")
    # a connection error is never the model's answer; HTTP 200 with bad content is
    for detail in ("URLError: <urlopen error [Errno 111] Connection refused>", "RemoteDisconnected: closed", "HTTP Error 502: Bad Gateway",
                   "ConnectionResetError: [Errno 104]", "I can't answer right now: the AI computer is off."):
        assert cause(chk("a", False, detail), []) == ("surroundings", "the model server could not be reached"), detail
    # the eval's own error, and a run that was stopped
    assert cause(chk("suite_ran", False, "KeyError: 'id'"), []) == ("surroundings", "the eval's own error")
    assert cause(chk("suite_ran", False, "stopped before it ended"), []) == ("surroundings", "its run was stopped")


def test_a_saved_run_says_whose_each_failure_was_and_which_checks_were_not_clean():
    r = result(BIG, [{"writes": suite(8), "brain": suite(7), "filing": {"checks": [chk("suite_ran", False, "KeyError")], "secs": 5}}])
    report = {"windows": {"writes": [1000.0, 1100.0], "brain": [1100.0, 1200.0], "filing": [1200.0, 1205.0]},
              "events": [ev("restart", "the mail service restarted", t=1150.0)]}
    bad = tg.settle(r, report)
    assert bad == {"brain": "the mail service restarted", "filing": "the eval's own error"}
    run = r["raw"]["runs"][0]
    assert {c["cause"] for c in run["writes"]["checks"] if not c["ok"]} == {"model"}
    assert {c["cause_why"] for c in run["brain"]["checks"] if not c["ok"]} == {"the mail service restarted"}
    assert all("cause" not in c for c in run["writes"]["checks"] if c["ok"]) and r["events"] == report["events"]
    # the speed figures: taken while anything else went on, they are no figures
    fast = result(BIG, [{"writes": suite(10)}])
    assert tg.settle(fast, {"windows": {"speed": [1000.0, 1100.0]}, "events": [ev("household", "the household used the model meanwhile", hard=False)]}) == \
        {"speed": "the household used the model meanwhile"}
    assert tg.settle(result(BIG, [{"writes": suite(10)}]), None) == {}


def test_what_went_on_around_a_check_keeps_it_out_of_the_signs():
    w = watch()
    w.suite_started("writes", 1000.0)
    w.event(1040.0, "restart", "the model gateway restarted")
    w.event(1045.0, "restart", "the model gateway restarted")          # the same thing seen twice is one event
    w.suite_done({"name": "writes", "secs": 100, "checks": [chk(f"x{i}", False, "<tool_call>") for i in range(10)]}, 1100.0)
    w.suite_started("brain", 1200.0)
    w.suite_done({"name": "brain", "secs": 60, "checks": suite(9)["checks"]}, 1260.0)
    assert len(w.events) == 1 and not w.steady("writes") and w.steady("brain")
    assert w.done == {"brain": {"passed": 9, "total": 10}}             # the disturbed check is no part of the score so far
    assert w.signs["raw_tool_calls"] == 0 and w.check(1300.0) is None  # ten raw tool calls, none held against the model
    # the same answers with nothing going on would have stopped it twice over
    w2 = watch()
    w2.suite_done({"name": "writes", "secs": 100, "checks": [chk(f"x{i}", False, "<tool_call>") for i in range(10)]}, 1100.0)
    assert w2.check(1300.0)["sign"] == "raw_tool_calls"
    # a run or a check over its limit while it was being held up is disturbed, not too slow
    w3 = watch()
    w3.suite_started("writes", 1000.0)
    w3.rows([{**row(5, 200), "who": "person"}])                        # 20 s of the household's, 5 of them in this check
    assert w3.check(1000.0 + 1800) is None                             # which are not the check's time
    assert w3.check(1000.0 + 1805) == {"outcome": "disturbed", "sign": "suite_over", "suite": "writes",
                                       "why": "writes was held up: the household used the model meanwhile"}
    w3.rows([row(6, "yielded")])
    assert w3.check(1000.0 + 9000)["outcome"] == "disturbed"


def spec(passes, report=None, minutes=30):
    """A run of the night's helper: both suites with ``passes`` of 10 in writes, and what went on around it."""
    return {"passes": passes, "report": report or {}, "minutes": minutes}


RESTART = {"windows": {"writes": [1000.0, 1100.0], "brain": [1100.0, 1200.0]}, "events": [ev("restart", "the model gateway restarted", t=1050.0)]}


def night2(store, tmp_path, runs, cands=(BIG,), end=None):
    """As ``night``, with each run spelled out: ``runs[model]`` is a list of ``spec`` (one per run_eval call)."""
    clock = Clock(dt.datetime(2026, 12, 12, 1, 0))
    seen = {"ran": [], "plans": []}

    def run_eval(model, plan):
        what = runs[model].pop(0)
        seen["ran"].append((model, tuple(plan.get("only") or ())))
        seen["plans"].append(plan)
        clock.t += dt.timedelta(minutes=what["minutes"])
        if what.get("stopped"):
            return {"path": None, "stopped": what["stopped"], "report": what["report"]}
        suites = {"writes": suite(what["passes"], secs=600), "brain": suite(10, secs=60)}
        f = tmp_path / f"2026-12-12_{len(seen['ran'])}_{model.replace('/', '-')}.json"
        f.write_text(json.dumps(result(model, [{n: s for n, s in suites.items() if not plan.get("only") or n in plan["only"]}])))
        return {"path": f, "stopped": None, "signs": {}, "report": what["report"]}

    settings = {**tg.DEFAULTS, "on": True, "candidates": list(cands), "rounds": 1}
    rec = tg.run_night(night="2026-12-11", settings=settings, current=CUR, end=end or dt.datetime(2026, 12, 12, 6), now=clock,
                       sleep=clock.sleep, read_queue=lambda: {"running": 0, "waiting": 0},
                       pc_state=lambda: ({"linked": True, "heard": True, "game": ""}, False), run_eval=run_eval,
                       read_build=lambda m: "b7100", store=store)
    return rec, seen


def test_checks_that_failed_from_the_surroundings_are_run_again_once_and_then_count(store, tmp_path):
    # the candidate's writes: 2 of 10 while the model gateway restarted under it; run again in peace: 9 of 10
    rec, seen = night2(store, tmp_path, {CUR: [spec(9)], BIG: [spec(2, RESTART), spec(9)]})
    assert seen["ran"] == [(CUR, ()), (BIG, ()), (BIG, ("writes",))]            # only the check that was not clean
    assert rec["models"][BIG]["outcome"] == "compared" and "disturbed" not in rec
    kept = store.result(rec["results"][BIG][0])
    assert kept["retried"] == ["writes"] and kept["aggregate"]["suites"]["writes"]["passed"] == 9
    assert rec["verdict"]["models"][BIG]["rate"] == rec["verdict"]["models"][CUR]["rate"] == 0.95     # never the 2 of 10
    assert f"during {BIG}'s run: the model gateway restarted" in rec["notes"]   # a restart seen is said
    # the first try's failures were marked as the surroundings' before they were replaced; the second try's are the model's
    assert {c.get("cause") for c in kept["raw"]["runs"][0]["writes"]["checks"] if not c["ok"]} == {"model"}


def test_a_run_still_not_clean_is_disturbed_and_never_a_low_score(store, tmp_path):
    rec, seen = night2(store, tmp_path, {CUR: [spec(9)], BIG: [spec(2, RESTART), spec(3, RESTART), spec(3, RESTART)], OTHER: [spec(9)]}, cands=(BIG, OTHER))
    assert seen["ran"] == [(CUR, ()), (BIG, ()), (BIG, ("writes",)), (BIG, ("writes",)), (OTHER, ())]     # again twice, no more
    assert rec["parts"][BIG]["missing"] == ["writes"]                             # its clean check (brain) is kept for its next run
    o = rec["models"][BIG]
    assert o["outcome"] == "disturbed" and o["why"] == "the model gateway restarted" and o["suites"] == ["writes"]
    assert BIG not in rec["results"] and len(rec["disturbed"][BIG]) == 1          # kept to look at, not counted
    v = rec["verdict"]
    assert BIG not in v["models"] and BIG not in v["candidates"] and v["clean_runs"] == {CUR: 1, BIG: 0, OTHER: 1}
    assert v["outcome"] == "keep"                                                # drawn from the clean runs alone
    assert f"{BIG} was disturbed (the model gateway restarted): it still needs a clean run." in v["summary"]
    assert f"Still to get: {BIG} 0 of 3 clean runs." in v["summary"]
    assert f"{OTHER}: 1 of 3 clean runs ({CUR}: 1 of 3): 3 of each are needed before a switch" in v["summary"]
    # a later night does not pool the disturbed run, and no "a model failed" notice is sent for it
    tg.finish(store, rec, [], [], time.time())
    assert tg.earlier_results(store, CUR, [BIG], ["b7100"], time.time()) == {} and tg.night_notice(store) is None
    # the candidate's time limits never came from a disturbed run either
    assert tg.sentence(BIG, o).endswith("it still needs a clean run.")


def test_a_test_agent_that_did_not_start_is_tried_once_more_and_is_not_the_models_failure(store, tmp_path):
    no_bench = {"minutes": 2, "report": {}, "stopped": {"outcome": "disturbed", "sign": "no_bench", "why": "the test agent did not start"}}
    rec, seen = night2(store, tmp_path, {CUR: [spec(9)], BIG: [dict(no_bench), spec(9)]})
    assert [m for m, _ in seen["ran"]] == [CUR, BIG, BIG] and rec["models"][BIG]["outcome"] == "compared"
    rec, seen = night2(store, tmp_path, {CUR: [spec(9)], BIG: [dict(no_bench), dict(no_bench)]})
    assert rec["models"][BIG] == {"outcome": "disturbed", "why": "the test agent did not start", "after_s": 360}
    assert rec["verdict"]["outcome"] == "incomplete" and "it still needs a clean run" in rec["verdict"]["summary"]


def test_the_current_models_disturbed_run_is_no_yardstick(store, tmp_path):
    rec, seen = night2(store, tmp_path, {CUR: [spec(2, RESTART), spec(2, RESTART), spec(2, RESTART)], BIG: [spec(9)]})
    assert rec["models"][CUR]["outcome"] == "disturbed" and CUR not in rec["results"]
    assert seen["plans"][-1]["suite_limits"] == {} and seen["plans"][-1]["by"] == "share"
    assert rec["verdict"]["outcome"] == "incomplete"                             # no verdict from a disturbed run


def test_a_restart_and_a_test_agent_that_did_not_start_are_seen_by_the_night(tmp_path, monkeypatch):
    script = _script("logos-testing-ground")
    _fake_repo(tmp_path, script, monkeypatch)
    assert script.restarts({"the model gateway": "t1", "the dashboard": "5"}, {"the model gateway": "t2", "the dashboard": "5", "the mail service": "t9"}) == ["the model gateway"]
    assert script.restarts({}, {"the model gateway": "t2"}) == [] and script.restarts({"the model gateway": "t1"}, {}) == []
    looks = iter([{"the model gateway": "t1"}] + [{"the model gateway": "t2"}] * 50)
    monkeypatch.setattr(script, "guard_rows", lambda guard: [])
    (tmp_path / "scripts" / "logos-eval").write_text(
        "import time\nprint('running writes ...', flush=True)\ntime.sleep(1.2)\nprint('could not start the bench agent (see above)', flush=True)\n")
    got = script.run_eval(BIG, tg.plan_for(BIG, CUR, 3600, 1, None), None, None, "http://127.0.0.1:1/guard/health", look=lambda: next(looks),
                          pc_state=lambda: ({"linked": True, "heard": True, "game": "SomeGame.exe"}, False))
    assert got["path"] is None and got["stopped"] == {"outcome": "disturbed", "sign": "no_bench", "why": "the test agent did not start"}
    kinds = {(e["kind"], e["words"]) for e in got["report"]["events"]}
    assert ("restart", "the model gateway restarted") in kinds and ("pc", "the AI computer was busy") in kinds


def test_a_deploy_is_refused_while_the_model_test_runs(tmp_path, monkeypatch, capsys):
    loader = SourceFileLoader("logos_deploy_failing", str(REPO / "scripts" / "logos-deploy"))
    spec_ = importlib.util.spec_from_loader(loader.name, loader)
    deploy = importlib.util.module_from_spec(spec_)
    loader.exec_module(deploy)
    assert deploy.model_test_running(active=True, live={}) is True
    assert deploy.model_test_running(active=False, live={}) is False
    assert deploy.model_test_running(active=False, live={"pid": os.getpid()}) is True      # a night started by hand
    assert deploy.model_test_running(active=False, live={"pid": 99999999}) is False        # its status left by a dead one
    info = {"commits": [{"sha": "abc1234", "subject": "x"}], "before": "a" * 40, "after": "b" * 40, "changed": 1, "steps": ["restart the dashboard"], "running": []}
    monkeypatch.setattr(deploy, "runtime", lambda: None)
    monkeypatch.setattr(deploy, "prepare", lambda rt, to: info)
    monkeypatch.setattr(deploy, "write_status", lambda **kw: None)
    monkeypatch.setattr(deploy, "remember", lambda **kw: None)
    done = []
    monkeypatch.setattr(deploy, "deploy", lambda info, progress=None: done.append(1) or True)
    monkeypatch.setattr(deploy, "model_test_running", lambda *a, **k: True)
    with pytest.raises(SystemExit) as e:
        deploy.main(["--yes"])
    assert "The model test is running" in str(e.value) and "--during-test" in str(e.value) and done == []
    assert deploy.main(["--dry-run"]) == 0 and "The model test is running" in capsys.readouterr().out and done == []
    assert deploy.main(["--yes", "--during-test"]) == 0 and done == [1]                  # told to, it deploys
    monkeypatch.setattr(deploy, "model_test_running", lambda *a, **k: False)
    assert deploy.main(["--yes"]) == 0 and done == [1, 1]
