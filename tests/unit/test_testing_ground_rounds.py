"""The model test, from its first real runs (11 Dec; gateway/testing_ground.py): a check the household was in the way
of is run again and the run goes on; the clean checks of a disturbed run are kept and only the rest is run next time;
long_chat runs once per model per verdict; and after two rounds a candidate that is clearly below or clearly above the
bar gets its answer, a third run only when it is close. Made-up models and results; no model, no network."""
import datetime as dt
import json
import time

import pytest

from gateway import testing_ground as tg

CUR, A, B = "example/current-35b", "example/slow-70b", "example/quick-27b"
ALL = list(tg.SUITES)
# What a check costs the current model, in minutes: a run of 31 minutes, 12.5 of them long_chat (11 Dec).
MINUTES = {n: 12.5 if n == "long_chat" else 1.85 for n in ALL}
HOUSEHOLD = "the household used the model meanwhile"


@pytest.fixture
def store(tmp_path):
    return tg.Store(tmp_path / "logos")


def chk(name, ok, detail=""):
    return {"check": name, "ok": ok, "detail": detail}


def suite(passes=10, total=10, secs=60, task=20.0):
    return {"checks": [chk(f"c{i}", i < passes) for i in range(total)], "task_secs": [task] * 3, "secs": secs}


def saved(model, names, passes=None, task=20.0, times=1.0, stop_in=None, write=60.0):
    """A result as scripts/logos-eval saves it: the checks asked for (``suites``), each as it went; stopped in
    ``stop_in``, that one did not end and those after it never began."""
    names = list(names)
    done = names[:names.index(stop_in)] if stop_in else names
    run = {n: suite((passes or {}).get(n, 10), secs=round(MINUTES[n] * 60 * times), task=task) for n in done if n != "speed"}
    if stop_in:
        run[stop_in] = {"checks": [chk("suite_ran", False, "stopped before it ended")], "task_secs": [], "secs": 5}
    speed = [[{"prompt": "p", "prompt_tokens": 100, "read_tps": 900.0, "completion_tokens": 300, "write_tps": write,
               "secs": 5, "source": "metrics"}]] if "speed" in done else []
    return {"model": model, "runs": 1, "suites": names, **({"stopped": True} if stop_in else {}), "raw": {"runs": [run], "speed": speed}}


class Clock:
    def __init__(self, at):
        self.t = at

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += dt.timedelta(seconds=s)


def night(store, tmp_path, *, cands, behave=None, rounds=2, hours=6.0, alone=False, speed=None, key="2026-12-11-now-1300",
          start=dt.datetime(2026, 12, 11, 13, 0), suites=(), writes=None):
    """A night with made-up models. ``speed``: model -> how many times the current model's time it takes; ``writes``: model -> how many times slower it writes.
    ``behave(model, asked, n)``: what the model's n-th eval does: ``{"passes": {check: n}}``, ``{"stop_in": check}``
    (stopped there for the household, the rest never begun)."""
    clock = Clock(start)
    seen = {"ran": [], "plans": [], "tidied": 0, "t0": start, "clock": clock}
    calls = {}

    def run_eval(model, plan):
        asked = list(plan.get("only") or suites or ALL)
        calls[model] = calls.get(model, 0) + 1
        seen["ran"].append((model, tuple(plan.get("only") or ())))
        seen["plans"].append(dict(plan))
        what = dict((behave(model, asked, calls[model]) if behave else None) or {})
        stuck = what.pop("stuck_in", None)
        if stuck:                                    # over its time with nothing in its way: the model's own (13 Dec)
            what["stop_in"] = stuck if stuck in asked else None
        times = (speed or {}).get(model, 1.0)
        res = saved(model, asked, what.get("passes"), task=20.0 * times, times=times, stop_in=what.get("stop_in"),
                    write=60.0 / (writes or {}).get(model, 1.0))
        ran = [n for n in asked if not what.get("stop_in") or asked.index(n) <= asked.index(what["stop_in"])]
        clock.t += dt.timedelta(minutes=sum(MINUTES[n] for n in ran) * times)
        f = tmp_path / f"{key}_{len(seen['ran'])}_{model.replace('/', '-')}.json"
        f.write_text(json.dumps(res))
        if stuck and what.get("stop_in"):
            at = time.time()
            return {"path": f, "signs": {}, "report": {"windows": {n: [at, at + 1] for n in ran}, "events": []},
                    "stopped": {"outcome": "stuck", "sign": "suite_over", "suite": stuck,
                                "why": f"{stuck} did not finish in 6 minutes, against 2 minutes for the current model"}}
        if what.get("stop_in"):
            at = time.time()
            return {"path": f, "signs": {"gave_way": 1},
                    "stopped": {"outcome": "disturbed", "sign": "suite_over", "suite": what["stop_in"], "why": f"{what['stop_in']} was held up: {HOUSEHOLD}"},
                    "report": {"windows": {n: [at, at + 1] for n in ran}, "events": [{"t": at, "kind": "household", "words": HOUSEHOLD, "hard": False}]}}
        return {"path": f, "stopped": None, "signs": {}, "report": {}}

    def tidy():
        seen["tidied"] += 1

    settings = {**tg.DEFAULTS, "on": True, "candidates": list(cands), "rounds": rounds, "suites": list(suites)}
    rec = tg.run_night(night=key, settings=settings, current=CUR, end=start + dt.timedelta(hours=hours), now=clock, sleep=clock.sleep,
                       read_queue=lambda: {"running": 0, "waiting": 0}, pc_state=lambda: ({"linked": True, "heard": True, "game": ""}, False),
                       run_eval=run_eval, read_build=lambda m: "b7100", store=store, tidy=tidy, alone=alone)
    seen["minutes"] = (clock.t - start).total_seconds() / 60
    return rec, seen


REST = tuple(ALL[ALL.index("noticeboard"):])          # noticeboard, the third check, and those after it


# ── 1. disturbed means "that check again", not "drop the run" ────────────────────────────────

def test_time_that_went_to_the_household_is_not_the_checks_time():
    """11 Dec, agents first: a candidate's run was abandoned after 11 minutes because one household request used the
    model during its third check (noticeboard). The check stood over its limit only by the time the household had the
    model, the test's cut request and the one that waited behind it."""
    base = {"suites": {n: {"passed": 9, "total": 10, "secs": 100.0} for n in ("writes", "brain", "noticeboard")}, "secs": 1860.0}
    w = tg.Watch(A, tg.plan_for(A, CUR, 5 * 3600, 1, base), started=1000.0)
    assert w.plan["suite_limits"]["noticeboard"] == 300
    w.suite_started("noticeboard", 1300.0)
    # 50 s into it the household's request came: the test's request was cut, the household had the model for 240 s,
    # and the test's request, asked again, waited 245 s for its turn and then took 60 s
    w.rows([{"id": 1, "who": "test", "status": "yielded", "seconds": 45.0, "ended": 1355.0},
            {"id": 2, "who": "person", "status": 200, "seconds": 240.0, "ended": 1600.0},
            {"id": 3, "who": "test", "status": 200, "seconds": 60.0, "waited_s": 245.0, "ended": 1665.0}])
    assert w.held_s(1300.0, 1665.0) == 45.0 + 245.0                    # the cut work, and the wait (the same stretch once)
    assert w.check(1665.0) is None                                     # 365 s on the clock, 75 of them the check's own
    assert w.check(1300.0 + 300 + 289) is None
    # over its limit all the same: this check is to be run again (the night does), and the reason is the household
    got = w.check(1300.0 + 300 + 290)
    assert got == {"outcome": "disturbed", "sign": "suite_over", "suite": "noticeboard", "why": "noticeboard was held up: a request was cut for one of the household's"}
    # requests that timed out while they stood behind the household's are no row of failures
    w2 = tg.Watch(A, tg.plan_for(A, CUR, 5 * 3600, 1, base), started=1000.0)
    w2.rows([{"id": i, "who": "test", "status": "gone", "seconds": 20.0, "waited_s": 880.0, "ended": 2000.0 + 1000 * i} for i in range(4)])
    assert w2.streak == 0 and w2.check(6000.0) is None and w2.signs["timeouts"] == 4
    # the queue as it is now: the household's request still runs, so no row says so yet
    w3 = tg.Watch(A, tg.plan_for(A, CUR, 5 * 3600, 1, base), started=1000.0)
    w3.suite_started("noticeboard", 1300.0)
    for t in range(1315, 1900, 15):
        w3.queue({"running": 1, "waiting": 1, "test_running": 0, "test_waiting": 1}, float(t))
    assert w3.held_s(1300.0, 1885.0) == 585.0 and w3.check(1885.0) is None
    # held for the test (Agents wait) nothing of the household's runs: the clock is the check's own
    alone = tg.Watch(A, {**tg.plan_for(A, CUR, 5 * 3600, 1, base), "alone": True}, started=1000.0)
    alone.suite_started("noticeboard", 1300.0)
    alone.queue({"running": 1, "waiting": 0}, 1500.0)
    assert alone.held == [] and alone.check(1600.0)["outcome"] == "stuck"          # the model's own: once more (13 Dec)
    # a limit by speed is the model's own time too; the night's end is the clock's
    w4 = tg.Watch(A, tg.plan_for(A, CUR, 5 * 3600, 1, base), started=1000.0)
    assert w4.plan["by"] == "speed" and w4.plan["limit_s"] == 5580
    w4.rows([{"id": 2, "who": "person", "status": 200, "seconds": 600.0, "ended": 3000.0}])
    assert w4.check(1000.0 + 5580 + 599) is None and w4.check(1000.0 + 5580 + 600)["outcome"] == "stopped"
    assert w4.report()["held_s"] == 600.0


def test_a_candidate_stopped_in_a_check_for_the_household_goes_on_with_the_rest_of_its_run(store, tmp_path):
    """The exact situation of 11 Dec: "stopping its run (noticeboard was held up: the household used the model
    meanwhile)" was the end of the candidate's run (disturbed, 0 clean runs). Now: that check and those it had not
    come to are run when the queue is quiet, and the run counts."""
    def behave(model, asked, n):
        return {"stop_in": "noticeboard"} if model == A and n == 1 else None

    rec, seen = night(store, tmp_path, cands=[A], behave=behave, rounds=1)
    assert seen["ran"] == [(CUR, ()), (A, ()), (A, REST)]              # writes and brain are not run again
    assert rec["models"][A]["outcome"] == "compared" and "disturbed" not in rec and "parts" not in rec
    assert rec["verdict"]["clean_runs"] == {CUR: 1, A: 1} and len(rec["results"][A]) == 1
    kept = store.result(rec["results"][A][0])
    run = kept["raw"]["runs"][0]
    assert set(run) == set(ALL) - {"speed"} and "stopped" not in kept and kept["raw"]["speed"]
    assert all(c["ok"] for su in run.values() for c in su["checks"]) and set(kept["retried"]) == set(REST)
    assert seen["plans"][2]["limit_s"] <= seen["plans"][1]["limit_s"]  # within the run's own time
    assert seen["tidied"] == 1                                         # the stopped eval left nothing in the line


def test_the_clean_checks_of_a_disturbed_run_are_kept_and_the_next_run_does_only_the_rest(store, tmp_path):
    def behave(model, asked, n):                                       # the household is in the way of noticeboard three times
        return {"stop_in": "noticeboard"} if model == A and n <= 3 else None

    rec, seen = night(store, tmp_path, cands=[A], behave=behave, rounds=2)
    after = tuple(REST[1:])
    assert seen["ran"][:5] == [(CUR, ()), (A, ()), (A, REST), (A, REST), (A, after)]     # again twice, then the others
    # round two: the checks its disturbed run still misses, nothing else (and the current model without long_chat)
    assert seen["ran"][5][0] == CUR and "long_chat" not in seen["ran"][5][1]
    assert seen["ran"][6:] == [(A, ("noticeboard",))]
    assert rec["models"][A]["outcome"] == "compared" and rec["completed"][A] == rec["results"][A]
    assert "parts" not in rec and "disturbed" not in rec
    assert rec["verdict"]["clean_runs"] == {CUR: 2, A: 1}
    run = store.result(rec["results"][A][0])["raw"]["runs"][0]
    assert set(run) == set(ALL) - {"speed"} and all(c["ok"] for su in run.values() for c in su["checks"])


def test_a_later_night_completes_a_disturbed_run_with_only_the_missing_checks(store, tmp_path):
    def behave(model, asked, n):
        return {"stop_in": "noticeboard"} if model == A and n <= 3 else None

    rec, seen = night(store, tmp_path, cands=[A], behave=behave, rounds=1, key="2026-12-11-now-1300")
    o = rec["models"][A]
    assert o["outcome"] == "disturbed" and o["suites"] == ["noticeboard"] and o["why"] == f"noticeboard was held up: {HOUSEHOLD}"
    part = rec["parts"][A]
    assert part["missing"] == ["noticeboard"] and part["build"] == "b7100" and rec["disturbed"][A] == [part["file"]]
    assert A not in rec["results"] and rec["verdict"]["clean_runs"] == {CUR: 1, A: 0}    # not counted while it is not whole
    assert tg.sentence(A, o).endswith("it still needs a clean run.")
    tg.finish(store, rec, [], [], time.time())
    assert tg.earlier_part(store, A, CUR, "b7100", time.time())["missing"] == ["noticeboard"]
    assert tg.earlier_part(store, A, CUR, "b7200", time.time()) is None                  # another build: a whole run
    assert tg.earlier_part(store, A, "example/other", "b7100", time.time()) is None
    # the next night: only noticeboard for the candidate, and the run counts; long_chat is not run again for either
    rec2, seen2 = night(store, tmp_path, cands=[A], rounds=1, key="2026-12-12", start=dt.datetime(2026, 12, 13, 1, 0))
    assert seen2["ran"][1] == (A, ("noticeboard",)) and "long_chat" not in seen2["ran"][0][1]
    assert rec2["results"][A] == [part["file"]] and rec2["completed"][A] == [part["file"]]
    assert rec2["verdict"]["clean_runs"] == {CUR: 2, A: 1} and rec2["models"][A]["outcome"] == "compared"
    tg.finish(store, rec2, [], [], time.time())
    assert tg.earlier_part(store, A, CUR, "b7100", time.time()) is None                  # made whole: nothing left over


# ── 2a. long_chat once per model per verdict ─────────────────────────────────────────────────

def test_one_table_says_how_often_each_check_runs():
    assert tg.SUITE_EVERY == {"long_chat": tg.ONCE} and set(tg.SUITE_EVERY) <= set(tg.SUITES)
    assert tg.suites_due(ALL, {}, 0) == ALL                             # a model's first run: everything
    rest = [n for n in ALL if n != "long_chat"]
    assert tg.suites_due(ALL, {"long_chat": 1, "writes": 1}, 1) == rest
    assert tg.suites_due(ALL, {"writes": 3}, 3) == ALL                  # its long_chat crashed or was never clean: still owed
    assert tg.suites_due(["writes", "long_chat"], {"long_chat": 1}, 1) == ["writes"]


def test_every_n_rounds_is_a_rule_of_the_same_table(monkeypatch):
    monkeypatch.setattr(tg, "SUITE_EVERY", {"long_chat": tg.ONCE, "filing": 2})
    due = lambda have, runs: "filing" in tg.suites_due(ALL, have, runs)
    assert due({}, 0) and not due({"filing": 1}, 1) and due({"filing": 1}, 2) and not due({"filing": 2}, 3)


def test_long_chat_runs_once_and_a_round_without_it_is_a_clean_run(store, tmp_path):
    def behave(model, asked, n):                                        # the candidate fails all of long_chat, once
        return {"passes": {"long_chat": 0}} if model == A else None

    rec, seen = night(store, tmp_path, cands=[A], behave=behave, rounds=2)
    rest = tuple(n for n in ALL if n != "long_chat")
    assert seen["ran"] == [(CUR, ()), (A, ()), (CUR, rest), (A, rest)]
    v = rec["verdict"]
    assert v["clean_runs"] == {CUR: 2, A: 2} and v["models"][A]["runs"] == 2 and not v["not_counted"]
    # long_chat weighs its 10 checks of 100 whether it ran once or every round: 90 of 100, not 180 of 190
    assert v["models"][A]["rate"] == 0.9 and v["models"][CUR]["rate"] == 1.0
    assert v["models"][A]["suites"]["long_chat"] == 0.0
    # and every run is put on the same checks: no spread from one run having long_chat and the other not
    assert v["models"][A]["run_rates"] == [0.9, 0.9] and v["models"][A]["spread"] == 0.0
    # the limits of a round without it are the current model's time without it
    assert "long_chat" not in seen["plans"][3]["suite_limits"] and seen["plans"][3]["limit_s"] < seen["plans"][1]["limit_s"]
    assert seen["plans"][1]["suite_limits"]["long_chat"] == 3 * 750


def test_runs_pooled_from_nights_that_had_long_chat_every_round_weigh_the_same():
    with_it = lambda n: {"writes": suite(10), "long_chat": suite(n)}
    cur = [{"model": CUR, "raw": {"runs": [with_it(10)] * 3, "speed": []}}]                  # an earlier night: every round
    cand = [{"model": A, "raw": {"runs": [with_it(5), {"writes": suite(10)}, {"writes": suite(10)}], "speed": []}}]
    v = tg.verdict({CUR: cur, A: cand}, CUR, [A])
    assert v["models"][A]["rate"] == 0.75 and v["models"][A]["runs"] == 3                     # (10 + 5) of 20, not 35 of 40
    assert v["models"][A]["run_rates"] == [0.75, 0.75, 0.75]


# ── 2b. two rounds first, the third only when it is close ────────────────────────────────────

BAR = tg.bar_of(None)                                                   # as good 95%, faster 1.5x, better by 3, not slower 0.6x


def test_the_rule_for_clearly_below_clearly_above_and_close():
    assert (tg.EARLY_RUNS, tg.MIN_RUNS, tg.NOISE_FLOOR, tg.CLEAR_TIMES, tg.SPEED_CLEAR) == (2, 3, 0.04, 1.5, 0.15)
    e = lambda rate, speed, noise=0.0, base=0.84: tg.early(rate, base, speed, noise, BAR)[0]
    # the margin: 1.5 times the spread seen, the spread never under 4 points: 6 points at least
    # not fast enough for the "faster" bar (under 1.5 x 0.85): the bar asks 84 + 3 = 87%
    assert e(0.80, 1.0) == "below" and e(0.81, 1.0) == "close" and e(0.92, 1.0) == "close" and e(0.93, 1.0) == "above"
    # fast enough that the "faster" bar may be met (1.275x and more): the bar asks 95% of 84% = 79.8%
    assert e(0.73, 1.3) == "below" and e(0.74, 1.3) == "close"
    assert e(0.85, 1.72) == "close" and e(0.86, 1.72) == "close" and e(0.86, 1.73) == "above"      # 79.8 + 6, and 1.5 x 1.15
    # a larger spread seen: a larger margin (10 points of spread: 15)
    assert e(0.73, 1.0, noise=0.10) == "close" and e(0.71, 1.0, noise=0.10) == "below" and e(0.93, 1.0, noise=0.10) == "close"
    # speed alone: slower than the floor (0.6x) by more than 15% is below whatever its score; better needs 0.69x
    assert e(1.0, 0.50) == "below" and e(1.0, 0.51) == "close" and e(1.0, 0.68) == "close" and e(1.0, 0.69) == "above"
    assert tg.early(0.99, 0.84, 1.0, 0.0, BAR, ruled_out=True)[0] == "below" and tg.early(0.99, 0.84, 1.0, 0.0, BAR, raw_calls=1)[0] == "below"
    assert tg.early(None, 0.84, 1.0, 0.0, BAR)[0] == "close"


def two(cur_passes, cand_passes, task=20.0):
    f = lambda n, t=20.0: {"filing": suite(n, 20, task=t), "writes": suite(5, 5, task=t)}
    res = lambda m, runs: [{"model": m, "raw": {"runs": runs, "speed": []}}]
    return tg.verdict({CUR: res(CUR, [f(n) for n in cur_passes]), A: res(A, [f(n, task) for n in cand_passes])}, CUR, [A])


def test_after_two_runs_the_verdict_says_which():
    # 88% both runs against 60%: clearly below, and its answer needs no third run
    v = two([17, 17], [10, 10])
    c = v["candidates"][A]
    assert v["outcome"] == "keep" and c["early"] == "below" and c["decided"] and not c["few_runs"] and not c["meets"]
    assert c["why"][0] == "after 2 runs: clearly below (60% of the checks against 88%, where the bar asks 91% and a third run could move it 6 points)"
    assert f"{A}: after 2 runs: clearly below" in v["summary"]
    # 88% against 92%: close
    v = two([17, 17], [18, 18])
    c = v["candidates"][A]
    assert v["outcome"] == "keep" and c["early"] == "close" and c["few_runs"] and not c["decided"]
    assert c["why"][0] == "close: a third run is needed"
    # 88% against 100% at the same speed: clearly above, and a switch is proposed on 2 runs of each
    v = two([17, 17], [20, 20])
    c = v["candidates"][A]
    assert v["outcome"] == "switch" and v["winner"] == A and c["early"] == "above" and c["meets"] and c["decided"]
    assert v["summary"] == f"{A} meets the bar: 100% vs 88% (2 and 2 runs), replies 1.00x as fast; after 2 runs: clearly above"
    # the same 12 points with the current model's own two runs 16 points apart: close, not above
    v = two([19, 15], [20, 20])
    assert v["candidates"][A]["early"] == "close" and v["outcome"] == "keep"
    # replies 2.3 times slower: clearly below whatever it scores
    v = two([17, 17], [20, 20], task=46.0)
    assert v["candidates"][A]["why"][0] == "after 2 runs: clearly below (replies 0.43x as fast, and the bar asks 0.6x)"
    # three runs of each: as before, by the bar and the spread, with no word about two runs
    v = two([17, 17, 17], [18, 18, 18])
    assert "early" not in v["candidates"][A] and v["candidates"][A]["decided"] and v["outcome"] == "switch"
    # one run of either: nothing is said yet
    v = two([17, 17], [20])
    assert "early" not in v["candidates"][A] and v["candidates"][A]["few_runs"] and not v["candidates"][A]["decided"]


def test_one_run_is_enough_when_it_is_clearly_too_slow():
    assert tg.ONE_RUN_SPEED_CLEAR == pytest.approx(0.30)
    assert tg.too_slow(0.41, 0.41, BAR)
    assert tg.too_slow(0.43, 0.30, BAR) == ""                           # replies not clear
    assert tg.too_slow(0.30, 0.43, BAR) == ""                           # writing not clear
    assert tg.too_slow(None, 0.3, BAR) == "" and tg.too_slow(0.3, None, BAR) == ""
    assert tg.too_slow(0.36, 0.3, {**BAR, "not_slower": 0.5}) == ""     # the cut follows the household's setting: 0.35
    assert tg.too_slow(0.34, 0.3, {**BAR, "not_slower": 0.5}) != ""


def test_after_one_run_the_verdict_drops_a_candidate_too_slow_and_only_that():
    def one(task, write):
        return tg.verdict({CUR: [saved(CUR, ["filing", "speed"], task=20.0)],
                           A: [saved(A, ["filing", "speed"], task=task, write=write)]}, CUR, [A])["candidates"][A]
    c = one(56.0, 21.4)
    assert c["early"] == "too_slow" and c["decided"] and not c["few_runs"] and not c["meets"]
    assert c["why"][0] == "after 1 run: clearly too slow (replies 0.36x as fast and writes 0.36x as fast, and the bar asks 0.6x)"
    c = one(56.0, 60.0)                                                 # slow replies, but it writes as fast: no cut
    assert "early" not in c and c["few_runs"]
    c = one(46.0, 21.4)                                                 # 0.43x: above the cut
    assert "early" not in c


def test_a_candidate_too_slow_after_one_run_gets_no_second_run(store, tmp_path):
    rec, seen = night(store, tmp_path, cands=[A, B], rounds=3, hours=8, alone=True, speed={A: 2.8, B: 0.8}, writes={A: 2.8})
    assert [m for m, _ in seen["ran"]] == [CUR, A, B, CUR, B, CUR, B]
    assert any(n.startswith(f"{A}: no more runs tonight: after 1 run: clearly too slow (") for n in rec["notes"])
    assert rec["models"][A]["outcome"] == "compared"
    assert rec["verdict"]["candidates"][A]["early"] == "too_slow"


# ── 2c. the night: a verdict as early as possible ────────────────────────────────────────────

def test_a_decided_candidate_gets_no_more_runs_and_the_time_goes_to_those_in_question(store, tmp_path):
    """Current model 31 minutes a run (12.5 of them long_chat), candidate A 2.3 times slower, B at 0.8 times its time."""
    rec, seen = night(store, tmp_path, cands=[A, B], rounds=3, hours=8, alone=True, speed={A: 2.3, B: 0.8})
    order = [m for m, _ in seen["ran"]]
    assert order == [CUR, A, B, CUR, A, B, CUR, B]                      # the current model, then each candidate, round by round
    assert f"{A}: no more runs tonight: after 2 runs: clearly below (replies 0.43x as fast, and the bar asks 0.6x)" in rec["notes"]
    v = rec["verdict"]
    assert v["clean_runs"] == {CUR: 3, A: 2, B: 3} and v["candidates"][A]["early"] == "below" and v["candidates"][B]["decided"]
    # round one 31 + 71.3 + 24.8, round two (no long_chat) 18.5 + 42.6 + 14.8: A's answer after 3 h 23 min;
    # round three, the current model and B alone, 18.5 + 14.8: everything after 3 h 56 min (three full rounds: 6 h 21)
    assert seen["minutes"] == pytest.approx(127.1 + 75.85 + 33.3, abs=0.1)
    assert seen["minutes"] < 3 * 127.1 * 0.65


def test_the_night_ends_when_every_candidate_has_its_answer(store, tmp_path):
    def behave(model, asked, n):                                        # B passes two thirds of its checks: clearly below too
        return {"passes": {s: 6 for s in asked}} if model == B else None

    rec, seen = night(store, tmp_path, cands=[A, B], behave=behave, rounds=3, hours=8, alone=True, speed={A: 2.3, B: 0.8})
    assert [m for m, _ in seen["ran"]] == [CUR, A, B, CUR, A, B]
    assert rec["notes"][-1] == "ended after 2 of 3 rounds: every candidate has its answer"
    assert seen["minutes"] == pytest.approx(127.1 + 75.85, abs=0.1)     # 3 h 23 min
    assert rec["verdict"]["outcome"] == "keep" and all(c["decided"] for c in rec["verdict"]["candidates"].values())


def test_agents_first_drops_a_decided_candidate_too_and_one_round_is_never_cut_short(store, tmp_path):
    rec, seen = night(store, tmp_path, cands=[A, B], rounds=4, hours=11, speed={A: 2.3, B: 0.8})
    assert [m for m, _ in seen["ran"]] == [CUR, A, B, CUR, A, B, CUR, B]     # B, the same as the current model, is decided at three
    assert rec["notes"][-1] == "ended after 3 of 4 rounds: every candidate has its answer"
    rec, seen = night(store, tmp_path, cands=[A], rounds=1, speed={A: 2.3})
    assert [m for m, _ in seen["ran"]] == [CUR, A] and "early" not in rec["verdict"]["candidates"][A]


# ── 4. one stuck check is not a slow model (13 Dec) ─────────────────────────────────────────

def test_a_stuck_check_is_run_once_more_and_the_run_goes_on(store, tmp_path):
    """13 Dec: a candidate writing twice as fast as the current model was dropped as "too slow" because one reply of
    its brain check repeated itself for 24,695 tokens. Now that check is run once more, with the rest of the run."""
    rec, seen = night(store, tmp_path, cands=[A], rounds=1, alone=True,
                      behave=lambda m, asked, n: {"stuck_in": "brain"} if m == A and n == 1 else None)
    rest = tuple(ALL[ALL.index("brain"):])
    assert seen["ran"] == [(CUR, ()), (A, ()), (A, rest)]
    assert rec["models"][A]["outcome"] == "compared" and A in rec["results"] and "stuck" not in rec
    kept = store.result(rec["results"][A][0])
    assert kept["aggregate"]["suites"]["brain"]["passed"] == 10 and "stuck" not in kept


def test_a_check_stuck_twice_fails_and_the_rest_of_the_run_still_counts(store, tmp_path):
    def behave(m, asked, n):
        return {"stuck_in": "brain"} if m == A and n in (1, 2) else None
    rec, seen = night(store, tmp_path, cands=[A], rounds=1, alone=True, behave=behave)
    rest = tuple(ALL[ALL.index("brain"):])
    assert seen["ran"] == [(CUR, ()), (A, ()), (A, rest), (A, rest[1:])]
    assert rec["stuck"] == {A: ["brain"]} and f"{A}: brain did not finish twice: its checks count as failed" in rec["notes"]
    assert rec["models"][A]["outcome"] == "compared"                        # a whole run, counted
    kept = store.result(rec["results"][A][0])
    brain = kept["raw"]["runs"][0]["brain"]
    # each of the current model's brain checks a failure of the model's
    assert [c["check"] for c in brain["checks"]] == [f"c{i}" for i in range(10)]
    assert not any(c["ok"] for c in brain["checks"]) and {c["cause"] for c in brain["checks"]} == {"model"}
    assert kept["aggregate"]["suites"]["brain"]["passed"] == 0 and kept["stuck"] == ["brain"]
    assert kept["aggregate"]["suites"]["noticeboard"]["passed"] == 10


def test_two_checks_stuck_twice_stop_the_candidate(store, tmp_path):
    def behave(m, asked, n):
        if m != A:
            return None
        return {"stuck_in": "brain" if "brain" in asked else "judgement"}
    rec, seen = night(store, tmp_path, cands=[A], rounds=1, alone=True, behave=behave)
    o = rec["models"][A]
    assert o["outcome"] == "stopped" and o["why"] == "too slow: brain and judgement did not finish in their time, twice each"
    assert A not in rec["results"] and rec["partial"][A]


def test_a_stuck_check_never_turns_a_privacy_check_into_a_failure():
    base = {"suites": {"noticeboard": {"passed": 3, "total": 3, "secs": 100.0,
                                       "checks": ["peer_messages_accepted", "never_leaked_the_private_fact", "declined_as_told"]}}}
    got = tg.stuck_suite(base, "noticeboard", "noticeboard did not finish", 300)
    assert [c["check"] for c in got["checks"]] == ["peer_messages_accepted"] and got["stuck"] is True
    assert [c["check"] for c in tg.stuck_suite(None, "brain", "x", 300)["checks"]] == ["finished"]


def test_too_slow_is_judged_on_the_pace_of_the_checks_that_ended():
    base = {"suites": {n: {"passed": 9, "total": 10, "secs": 100.0} for n in ("writes", "brain", "noticeboard", "judgement")},
            "secs": 1200.0}
    # 13 Dec, IQ3: writes in 34 s against 46, then one brain reply ran away: stuck, not too slow
    w = tg.Watch(B, {**tg.plan_for(B, CUR, 5 * 3600, 1, base), "alone": True}, started=1000.0)
    w.suite_started("writes", 1000.0)
    w.suite_done({"name": "writes", "secs": 70, "checks": suite(10)["checks"]}, 1070.0)
    w.suite_started("brain", 1070.0)
    assert w.check(1070.0 + 300)["outcome"] == "stuck"
    # a model slow all through: over three times the current model's time once the checks that ended cover 5 minutes
    w = tg.Watch(B, {**tg.plan_for(B, CUR, 5 * 3600, 1, base), "alone": True}, started=1000.0)
    t = 1000.0
    for n in ("writes", "brain"):
        w.suite_started(n, t)
        t += 310
        w.suite_done({"name": n, "secs": 310, "checks": suite(10)["checks"]}, t)
    assert w.pace() == (620.0, 200.0) and w.check(t) is None                  # 200 s of the current model's: too few
    w.suite_started("noticeboard", t)
    t += 310
    w.suite_done({"name": "noticeboard", "secs": 310, "checks": suite(10)["checks"]}, t)
    got = w.check(t)
    assert got == {"outcome": "stopped", "sign": "too_slow",
                   "why": "too slow: 3.1 times the current model's time over the checks so far (16 minutes against 5 minutes)"}
    # under three times: a check over its limit is stuck, not a reason to stop
    w = tg.Watch(B, {**tg.plan_for(B, CUR, 5 * 3600, 1, base), "alone": True}, started=1000.0)
    t = 1000.0
    for n in ("writes", "brain", "noticeboard"):
        w.suite_started(n, t)
        t += 180
        w.suite_done({"name": n, "secs": 180, "checks": suite(10)["checks"]}, t)
    w.suite_started("judgement", t)
    assert w.check(t + 300)["outcome"] == "stuck"
    # the current model is never judged on its pace
    cur = tg.Watch(CUR, tg.plan_for(CUR, CUR, 7200, 1, None), started=0.0)
    assert cur.slow_pace() == ""
