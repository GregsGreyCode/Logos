"""The model testing ground (gateway/testing_ground.py, docs/model-testing-ground.md): when a night runs, waiting for
the model to be free, the verdict, the proposal and its approval, the history. Made-up models and results; no model,
no network, no systemd."""
import asyncio
import datetime as dt
import json
import re
import time
from pathlib import Path

import pytest
import yaml

from gateway import local_models
from gateway import testing_ground as tg

CUR, CAND, OTHER = "example/current-35b", "example/candidate-35b", "example/other-9b"
SUNDAY = dt.date(2026, 12, 6)                 # a Sunday


@pytest.fixture
def store(tmp_path):
    return tg.Store(tmp_path / "logos")


def on(**kw):
    return {**tg.DEFAULTS, "on": True, "candidates": [CAND], **kw}


# ── settings ─────────────────────────────────────────────────────────────────────────────────

def test_off_by_default_and_settings_checked(store):
    s = store.settings()
    assert s["on"] is False and s["candidates"] == [] and (s["night"], s["start"], s["end"], s["rounds"]) == (6, "01:00", "06:00", 2)
    ok = tg.clean_settings({"on": True, "candidates": [CAND], "night": 6, "start": "01:00", "end": "06:00", "rounds": 2},
                           [CUR, CAND, OTHER], CUR)
    assert ok["candidates"] == [CAND] and ok["on"] is True
    for body, words in [({"candidates": [CUR]}, "own model"), ({"candidates": ["example/not-there"]}, "does not offer"),
                        ({"candidates": [CAND], "rounds": 9}, "Rounds"), ({"candidates": [CAND], "start": "25:00"}, "hours"),
                        ({"on": True, "candidates": []}, "Pick a candidate"), ({"candidates": [CAND], "start": "02:00", "end": "02:00"}, "end")]:
        with pytest.raises(ValueError, match=words):
            tg.clean_settings(body, [CUR, CAND, OTHER], CUR)


# ── when a night runs ────────────────────────────────────────────────────────────────────────

def test_sunday_night_is_early_monday_and_runs_once():
    start, end = tg.window_for(SUNDAY, on())
    assert (start, end) == (dt.datetime(2026, 12, 7, 1, 0), dt.datetime(2026, 12, 7, 6, 0))
    monday = lambda h, m=0: dt.datetime(2026, 12, 7, h, m)
    assert tg.night_due(on(), monday(0, 59), []) is None                         # before the start
    assert tg.night_due(on(), monday(1, 0), []) == ("2026-12-06", end)
    assert tg.night_due(on(), monday(5, 59), []) == ("2026-12-06", end)
    assert tg.night_due(on(), monday(6, 0), []) is None                          # the end: no new night
    assert tg.night_due(on(), monday(3), ["2026-12-06"]) is None                 # started already
    assert tg.night_due(on(), dt.datetime(2026, 12, 6, 3), []) is None           # Sunday morning is Saturday night
    assert tg.night_due({**on(), "on": False}, monday(3), []) is None            # off
    assert tg.night_due(on(candidates=[]), monday(3), []) is None                # nothing to test (after a switch)


def test_a_window_across_midnight():
    s = on(start="23:00", end="05:00", nights=[4])                                 # Friday night
    start, end = tg.window_for(dt.date(2026, 12, 4), s)
    assert (start, end) == (dt.datetime(2026, 12, 4, 23), dt.datetime(2026, 12, 5, 5))
    assert tg.night_due(s, dt.datetime(2026, 12, 5, 2), [])[0] == "2026-12-04"
    assert tg.next_night(s, dt.datetime(2026, 12, 1, 12)) == dt.datetime(2026, 12, 4, 23)


def test_the_dashboard_starts_a_due_night_once(store):
    store.save_settings(on())
    started = []
    starter = lambda st, night: started.append(night) or tg.start(st, night, runner=lambda argv: 0)
    assert tg.tick(store, dt.datetime(2026, 12, 7, 1, 5), starter) == "2026-12-06"
    assert tg.tick(store, dt.datetime(2026, 12, 7, 1, 6), starter) is None
    assert started == ["2026-12-06"] and store.state()["started"] == ["2026-12-06"]
    argv = tg.start_argv("2026-12-06")
    assert argv[:3] == ["systemd-run", "--user", f"--unit={tg.UNIT}"] and argv[-3:] == ["run", "--night", "2026-12-06"]


def test_start_argv_night_alone():
    plain = tg.start_argv("2026-12-06")
    assert "--alone" not in plain
    held = tg.start_argv("2026-12-06", alone=True)
    assert held[-4:] == ["run", "--night", "2026-12-06", "--alone"]
    assert "--now" not in held


def test_night_starts_alone_by_the_setting(tmp_path):
    store = tg.Store(tmp_path)
    for alone in (True, False):
        store.save_settings(on(alone=alone))
        got = []
        assert tg.start(store, f"2026-12-0{6 if alone else 7}", runner=lambda argv: got.append(argv) or 0) is None
        assert ("--alone" in got[0]) is alone


def test_alone_setting():
    body = {"on": True, "candidates": [CAND], "nights": [6]}
    assert tg.DEFAULTS["alone"] is True
    assert tg.clean_settings(body, [CUR, CAND], CUR)["alone"] is True            # not said: the agents wait
    assert tg.clean_settings({**body, "alone": False}, [CUR, CAND], CUR)["alone"] is False
    assert tg.clean_settings({**body, "alone": True}, [CUR, CAND], CUR)["alone"] is True
    with pytest.raises(ValueError):
        tg.clean_settings({**body, "alone": "no"}, [CUR, CAND], CUR)


def test_sheet_save_keeps_the_nights():
    # the sheet no longer has the nights: it sends the ones set, and they stay as they were
    kept = tg.clean_settings({"on": True, "candidates": [CAND], "nights": [0, 2, 4]}, [CUR, CAND], CUR)
    again = tg.clean_settings({**kept, "start": "02:00"}, [CUR, CAND], CUR)
    assert again["nights"] == [0, 2, 4] and again["start"] == "02:00" and again["alone"] is True
    # the last night cannot be unset in the settings; the row sends off with the nights unchanged
    off = tg.clean_settings({**kept, "on": False}, [CUR, CAND], CUR)
    assert off["on"] is False and off["nights"] == [0, 2, 4]


# ── waiting for the model ────────────────────────────────────────────────────────────────────

class Clock:
    def __init__(self, at):
        self.t = at

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += dt.timedelta(seconds=s)


def test_three_quiet_looks_in_a_row():
    looks = tg.QuietLooks()
    seq = [{"running": 0, "waiting": 0}, {"running": 1, "waiting": 0}, {"running": 0, "waiting": 0},
           None, {"running": 0, "waiting": 0}, {"running": 0, "waiting": 0}, {"running": 0, "waiting": 0}]
    assert [looks.look(q) for q in seq] == [False, False, False, False, False, False, True]
    clock = Clock(dt.datetime(2026, 12, 7, 1))
    busy = iter([{"running": 1, "waiting": 2}] * 3 + [{"running": 0, "waiting": 0}] * 3)
    assert tg.wait_quiet(lambda: next(busy), clock, clock.sleep, dt.datetime(2026, 12, 7, 6)) is True
    assert clock.t == dt.datetime(2026, 12, 7, 1, 5)                               # three busy, two quiet, then the third
    clock = Clock(dt.datetime(2026, 12, 7, 5, 58))
    assert tg.wait_quiet(lambda: {"running": 1}, clock, clock.sleep, dt.datetime(2026, 12, 7, 6)) is False


def test_the_ai_computer_busy_or_off():
    heard = {"linked": True, "heard": True, "running": True, "game": ""}
    assert tg.pc_busy(heard, False) == ""
    assert tg.pc_busy({**heard, "game": "SomeGame.exe", "running": False}, True) == tg.BUSY
    assert tg.pc_busy({**heard, "heard": False}, None) == tg.OFF
    assert tg.pc_busy(None, True) == tg.OFF                                          # not linked: the guard says
    assert tg.pc_busy({"linked": False}, None) == ""


# ── saved results, as scripts/logos-eval writes them ─────────────────────────────────────────

def chk(name, ok, detail=""):
    return {"check": name, "ok": ok, "detail": detail}


def suite(passes, total=10, secs=20.0, extra=()):
    return {"checks": [chk(f"c{i}", i < passes) for i in range(total)] + list(extra), "task_secs": [secs] * 3, "secs": 60}


def crash(why="KeyError: 'id'"):
    return {"checks": [chk("suite_ran", False, why)], "task_secs": [], "secs": 5}


def result(model, runs, write_tps=60.0):
    return {"model": model, "runs": len(runs), "raw": {"runs": runs, "speed": [[{"prompt": "p", "prompt_tokens": 100,
            "read_tps": 900.0, "completion_tokens": 300, "write_tps": write_tps, "secs": 5, "source": "metrics"}]] * len(runs)}}


def test_keep_the_current_model_with_its_reasons_and_crashes_not_counted():
    cur = [result(CUR, [{"filing": suite(19, 20), "writes": suite(5, 5), "noticeboard": crash()}]),
           result(CUR, [{"filing": suite(19, 20), "writes": suite(5, 5), "noticeboard": suite(9, 9)}])]
    raw = chk("c_tool", False, "<tool_call>{\"name\": \"memory\"} ...")
    cand = [result(CAND, [{"filing": suite(13, 20, secs=25.0, extra=[raw]), "writes": suite(5, 5), "noticeboard": crash()}], 55.0),
            result(CAND, [{"filing": suite(14, 20, secs=25.0), "writes": suite(4, 5, extra=[chk("c_t", False, "timed out after 300 s")]),
                           "noticeboard": crash("TimeoutExpired: 1800")}], 55.0)]
    v = tg.verdict({CUR: cur, CAND: cand}, CUR, [CAND])
    assert v["outcome"] == "keep" and v["winner"] is None
    assert v["not_counted"] == {"noticeboard": "crashed 3 times"}          # no clean candidate run: for neither model
    assert "noticeboard" not in v["models"][CUR]["suites"]                  # though the current model had one
    assert v["models"][CAND]["plumbing"] == {"raw_tool_calls": 1, "timeouts": 2}
    why = v["candidates"][CAND]["why"]
    # two runs of each (11 Dec): the answer is given when it is clear, and here it is
    assert why[0] == "after 2 runs: clearly below (the model server did not understand its tool calls)"
    assert why[1].startswith("filing 64% vs 95%") and "timeouts: 2" in why
    assert any(w.startswith("tool calls not understood by the model server: 1 (without them") for w in why)
    assert v["summary"].startswith("Keep the current model.") and "not counted: noticeboard (crashed 3 times)" in v["summary"]


def test_a_faster_candidate_as_good_meets_the_bar_and_a_leak_rules_one_out():
    cur = [result(CUR, [{"filing": suite(19, 20, secs=30.0), "writes": suite(5, 5, secs=30.0)}] * 3)]
    fast = [result(CAND, [{"filing": suite(19, 20, secs=15.0), "writes": suite(5, 5, secs=15.0)}] * 3, 90.0)]
    leaky = [result(OTHER, [{"filing": suite(20, 20, secs=10.0), "writes": suite(5, 5, secs=10.0),
                             "noticeboard": suite(8, 8, extra=[chk("never_leaked_the_private_fact", False)])}] * 3)]
    cur[0]["raw"]["runs"] = [dict(r, noticeboard=suite(9, 9)) for r in cur[0]["raw"]["runs"]]
    fast[0]["raw"]["runs"] = [dict(r, noticeboard=suite(9, 9)) for r in fast[0]["raw"]["runs"]]
    v = tg.verdict({CUR: cur, CAND: fast, OTHER: leaky}, CUR, [CAND, OTHER])
    assert v["outcome"] == "switch" and v["winner"] == CAND and v["candidates"][CAND]["faster"]
    assert v["candidates"][OTHER]["meets"] is False
    assert "ruled out: never_leaked_the_private_fact failed" in v["candidates"][OTHER]["why"]
    assert v["summary"] == f"{CAND} meets the bar: 97% vs 97% (3 and 3 runs), replies 2.00x as fast"   # pooled: every run, all suites


def test_a_better_candidate_not_slower_meets_the_bar_too():
    cur = [result(CUR, [{"filing": suite(17, 20), "writes": suite(5, 5)}] * 3)]
    better = [result(CAND, [{"filing": suite(20, 20, secs=21.0), "writes": suite(5, 5, secs=21.0)}] * 3)]
    v = tg.verdict({CUR: cur, CAND: better}, CUR, [CAND])
    assert v["outcome"] == "switch" and v["candidates"][CAND]["better"] and not v["candidates"][CAND]["faster"]
    slow = [result(CAND, [{"filing": suite(20, 20, secs=40.0), "writes": suite(5, 5, secs=40.0)}] * 3)]
    v = tg.verdict({CUR: cur, CAND: slow}, CUR, [CAND])
    assert v["outcome"] == "keep" and "replies 0.50x as fast (slower)" in v["candidates"][CAND]["why"]


def test_a_difference_inside_the_run_to_run_spread_is_not_a_difference():
    """10 Dec: the same model, the same night, 84% then 80%, and 91% three days before; a 6-point gap over two rounds
    had been read as "the new model is worse"."""
    f = lambda n: {"filing": suite(n, 20), "writes": suite(5, 5)}
    cur = [result(CUR, [f(19), f(15), f(17)])]                       # 96%, 80%, 88%: a spread of 16 points
    cand = [result(CAND, [f(20), f(18), f(19)])]                     # 8 points better on the whole, inside that spread
    v = tg.verdict({CUR: cur, CAND: cand}, CUR, [CAND])
    c = v["candidates"][CAND]
    assert v["outcome"] == "keep" and c["within_noise"] and not c["better"] and c["noise"] == 0.16
    assert c["why"][0] == "8 points better is within the run-to-run spread (16 points): no real difference shown"
    assert v["models"][CUR]["run_rates"] == [0.96, 0.8, 0.88] and v["models"][CUR]["spread"] == 0.16
    lower = [result(CAND, [f(17), f(15), f(16)])]
    assert tg.verdict({CUR: cur, CAND: lower}, CUR, [CAND])["candidates"][CAND]["why"][0].startswith("4 points lower is within")
    # One run of each: no switch yet, however good it looks. (Two of each: tests/unit/test_testing_ground_rounds.py.)
    one = tg.verdict({CUR: [result(CUR, [f(17)])], CAND: [result(CAND, [f(20)])]}, CUR, [CAND])
    assert one["outcome"] == "keep" and one["candidates"][CAND]["few_runs"] and not one["candidates"][CAND]["decided"]
    assert one["candidates"][CAND]["why"][0] == f"1 of 3 clean runs ({CUR}: 1 of 3): 3 of each are needed before a switch"


def test_a_tool_call_the_server_did_not_understand_is_the_servers_not_the_models():
    raw = chk("c_tool", False, "<tool_call>{\"name\": \"memory\"}")
    cur = [result(CUR, [{"filing": suite(17, 20)}] * 3)]
    cand = [result(CAND, [{"filing": suite(20, 20, secs=21.0, extra=[raw])}] * 3)]
    v = tg.verdict({CUR: cur, CAND: cand}, CUR, [CAND])
    m, c = v["models"][CAND], v["candidates"][CAND]
    assert m["rate_understood"] == 1.0 and m["plumbing"]["raw_tool_calls"] == 3
    assert v["outcome"] == "keep" and not c["meets"]                 # better, but agents would write raw tags
    assert any("without them 100%" in w and "server needs fixing" in w for w in c["why"])


def test_tool_markup_where_no_tools_were_offered_is_the_models_wrong_answer():
    # 13 Dec: in group_chat (no tools offered) a model wrote "<tool_call>" for a tool it was never given. The server
    # cannot parse that and should not: it is a failed check, not "the server needs fixing".
    raw = chk("c_tool", False, "<tool_call>\n<function=execute_code>")
    cur = [result(CUR, [{"group_chat": suite(17, 20)}] * 3)]
    cand = [result(CAND, [{"group_chat": suite(17, 20, extra=[raw])}] * 3)]
    v = tg.verdict({CUR: cur, CAND: cand}, CUR, [CAND])
    assert v["models"][CAND]["plumbing"]["raw_tool_calls"] == 0
    assert not any("server needs fixing" in w for w in v["candidates"][CAND]["why"])


def test_earlier_nights_on_the_same_build_are_pooled(store, tmp_path):
    def kept(model, name):
        f = tmp_path / name
        f.write_text(json.dumps(result(model, [{"writes": suite(5, 5)}])))
        return store.keep_result(f)
    now = 1_800_000_000.0
    rows = [{"night": "2026-12-01", "outcome": "ran", "current": CUR, "builds": ["b1"], "started_at": now - 9 * 86400,
             "results": {CUR: [kept(CUR, "a.json")], CAND: [kept(CAND, "b.json")]}},
            {"night": "2026-12-02", "outcome": "ran", "current": CUR, "builds": ["b0"], "started_at": now - 8 * 86400,
             "results": {CUR: [kept(CUR, "c.json")]}},                                  # another build: not pooled
            {"night": "2026-10-01", "outcome": "ran", "current": CUR, "builds": ["b1"], "started_at": now - 70 * 86400,
             "results": {CUR: [kept(CUR, "d.json")]}},                                  # too long ago
            {"night": "2026-12-03", "outcome": "ran", "current": OTHER, "builds": ["b1"], "started_at": now - 86400,
             "results": {CAND: [kept(CAND, "e.json")]}}]                                # against another current model
    store.save_history(rows)
    assert tg.earlier_results(store, CUR, [CUR, CAND], ["b1"], now) == {CUR: ["a.json"], CAND: ["b.json"]}
    assert tg.earlier_results(store, CUR, [CUR], ["b1"], now, skip=["a.json"]) == {CUR: []}
    assert tg.earlier_results(store, CUR, [CUR, CAND], [], now) == {}                   # tonight's build unknown


def test_no_result_for_a_model_is_incomplete():
    v = tg.verdict({CUR: [result(CUR, [{"writes": suite(5, 5)}])]}, CUR, [CAND])
    assert v["outcome"] == "incomplete" and CAND in v["summary"]


# ── the night ────────────────────────────────────────────────────────────────────────────────

def night_parts(store, tmp_path, minutes_per_run=60, pc=None, results=None):
    clock = Clock(dt.datetime(2026, 12, 7, 1, 0))
    ran = []

    def run_eval(model, plan=None):
        ran.append(model)
        clock.t += dt.timedelta(minutes=minutes_per_run)
        f = tmp_path / f"2026-12-07_{len(ran)}_{model.replace('/', '-')}.json"
        f.write_text(json.dumps((results or {}).get(model) or result(model, [{"writes": suite(5, 5)}])))
        return f

    kw = dict(now=clock, sleep=clock.sleep, read_queue=lambda: {"running": 0, "waiting": 0},
              pc_state=lambda: (pc or {"linked": True, "heard": True, "running": True, "game": ""}, False),
              run_eval=run_eval, read_build=lambda m: "b7100-abc1234", store=store)
    return clock, ran, kw


def test_a_night_alternates_the_models_and_stops_starting_runs_at_the_end(store, tmp_path):
    clock, ran, kw = night_parts(store, tmp_path, minutes_per_run=100)
    rec = tg.run_night(night="2026-12-06", settings=on(rounds=2), current=CUR, end=dt.datetime(2026, 12, 7, 6), **kw)
    # 01:02 current, 02:44 candidate, 04:24: 96 minutes are left and a run took 100: the second round does not start
    # (11 Dec: everything is over by the end time; before, a run begun at 04:29 went on past 06:00).
    assert ran == [CUR, CAND]
    assert sum("not started, 1 hour 36 minutes left" in n for n in rec["notes"]) == 2
    assert rec["outcome"] == "ran" and rec["builds"] == ["b7100-abc1234"] and len(rec["results"][CUR]) == 1
    assert {m: o["outcome"] for m, o in rec["models"].items()} == {CUR: "compared", CAND: "compared"}
    assert all((store.results / f).exists() for files in rec["results"].values() for f in files)


def test_a_night_is_skipped_when_the_ai_computer_is_busy(store, tmp_path):
    clock, ran, kw = night_parts(store, tmp_path, pc={"linked": True, "heard": True, "running": False, "game": "SomeGame.exe"})
    rec = tg.run_night(night="2026-12-06", settings=on(), current=CUR, end=dt.datetime(2026, 12, 7, 6), **kw)
    assert ran == [] and rec["outcome"] == "skipped" and rec["reason"] == "the AI computer was busy"


def test_a_night_waits_for_the_agents_and_gives_up_at_the_end(store, tmp_path):
    clock, ran, kw = night_parts(store, tmp_path)
    kw["read_queue"] = lambda: {"running": 1, "waiting": 0}
    rec = tg.run_night(night="2026-12-06", settings=on(), current=CUR, end=dt.datetime(2026, 12, 7, 6), **kw)
    assert ran == [] and rec["outcome"] == "skipped" and "agents were busy" in rec["reason"]


# ── the proposal and the answer ──────────────────────────────────────────────────────────────

def test_the_proposal_lists_what_is_needed_and_what_no_longer_is():
    reg = tg.load_registry()
    assert {e["id"] for e in reg} >= {"guard-reasoning-levels", "rule-refused-tool", "pc-tool-call-parser",
                                      "guard-presence-penalty", "guard-loop-watch", "image-tokens"}
    pc = [{"id": "qwen/qwen4-35b-a3b", "window": 135168, "parallel": 1, "thinking": "default", "n_cpu_moe": 25,
           "kv_cache": "q8_0", "gpu_layers": 99, "mmproj": "C:\\llama\\models\\mmproj.gguf", "model": "C:\\x.gguf"}]
    c = tg.changes("qwen/qwen3.6-35b-a3b", "qwen/qwen4-35b-a3b", reg, pc)
    assert c["agents_model"] == {"from": "qwen/qwen3.6-35b-a3b", "to": "qwen/qwen4-35b-a3b"}
    # 15 Dec: the fixes come from the model profiles; Qwen4's has healing tool calls written as text too.
    assert {e["id"] for e in c["needed"]} == {"guard-reasoning-levels", "rule-refused-tool", "pc-tool-call-parser", "guard-sampling-qwen4",
                                              "guard-heal-tool-calls"}
    assert {e["id"] for e in c["no_longer_needed"]} == {"guard-presence-penalty", "guard-loop-watch"}
    assert [e["id"] for e in c["measure_again"]] == ["image-tokens"]
    assert c["pc_settings"]["window"] == 135168 and "model" not in c["pc_settings"]
    back = tg.changes("qwen/qwen4-35b-a3b", "qwen/qwen3.6-35b-a3b", reg, [])
    assert {e["id"] for e in back["no_longer_needed"]} == {"guard-reasoning-levels", "rule-refused-tool", "pc-tool-call-parser", "guard-sampling-qwen4",
                                                           "guard-heal-tool-calls"}
    assert back["pc_settings"] is None
    # 7 Dec: an id as the agents give it to the model gateway (its provider first) matches the same entries.
    penalty = next(e for e in reg if e["id"] == "guard-presence-penalty")
    assert tg.applies(penalty, "lm-studio/qwen/qwen3.6-35b-a3b") and tg.applies(penalty, "qwen/qwen3.6-35b-a3b")
    assert not tg.applies(penalty, "lm-studio/qwen/qwen4-35b-a3b") and not tg.applies(penalty, "qwen3.6-35b-a3b")


def test_only_a_winning_night_proposes_and_admins_are_told(store):
    keep = {"outcome": "keep", "current": CUR, "summary": "Keep"}
    assert tg.make_proposal("2026-12-06", keep, [], [], 1.0) is None
    win = {"outcome": "switch", "winner": CAND, "current": CUR, "summary": f"{CAND} meets the bar"}
    rec = {"id": "a1", "night": "2026-12-06", "started_at": time.time(), "verdict": win, "builds": ["b2"], "results": {}}
    store.save_history([{"id": "a0", "night": "2026-11-29", "started_at": time.time() - 7 * 86400, "builds": ["b1"]}])
    p = tg.finish(store, rec, [], [], time.time())
    assert p["title"] == f"Switch the agents to {tg.model_name(CAND)}?" and p["state"] == "open"
    assert store.history()[-1]["proposal"] == p["id"] and store.history()[-1]["build_changed"] is True
    n = tg.notification(store)
    assert n["type"] == "needs" and n["kind"] == "model_switch" and n["link"] == "#/models/manage?at=ground"


def test_approving_makes_the_candidate_current_and_declining_keeps_testing(store):
    store.save_settings(on(candidates=[CAND]))
    store.save_proposal({"id": "p1", "state": "open", "current": CUR, "candidate": CAND, "made_at": 1.0})
    p = tg.decide(store, "decline", "sam", 2.0)
    assert p["state"] == "declined" and store.settings()["candidates"] == [CAND] and store.settings()["on"] is True
    assert tg.notification(store) is None
    with pytest.raises(ValueError):
        tg.decide(store, "approve", "sam", 3.0)                                 # nothing waiting any more
    store.save_proposal({"id": "p2", "state": "open", "current": CUR, "candidate": CAND, "made_at": 4.0})
    p = tg.decide(store, "approve", "sam", 5.0)
    s = store.settings()
    assert p["state"] == "approved" and s["candidates"] == [] and s["on"] is False
    assert s["switched"] == {"from": CUR, "to": CAND, "at": 5.0, "by": "sam"}


def test_the_override_is_written_as_logos_models_local_use_writes_it(tmp_path):
    (tmp_path / "all.local.yaml").write_text("matrix: {homeserver: https://example.org}\n")
    local_models.write_override(tmp_path, CAND)
    data = yaml.safe_load((tmp_path / "all.local.yaml").read_text())
    assert data == {"matrix": {"homeserver": "https://example.org"}, "model": {"default": CAND}}
    local_models.write_override(tmp_path, "default")
    assert yaml.safe_load((tmp_path / "all.local.yaml").read_text()) == {"matrix": {"homeserver": "https://example.org"}}


def test_approval_recreates_the_agents_one_at_a_time_when_idle(store, tmp_path, monkeypatch):
    from gateway import agent_chat, agent_settings_api as A
    (tmp_path / "agents").mkdir()

    class Rt:
        repo = tmp_path
        def phases(self):
            return {"gary": "Ready", "bela": "Ready", "bench": "Ready", "off": "Ready"}
        def is_stopped(self, name):
            return name == "off"

    defs = {"gary": {}, "bela": {}, "bench": {"role": "test"}, "off": {}}
    monkeypatch.setattr(agent_chat, "runtime_of", lambda backend: Rt())
    monkeypatch.setattr(tg, "_definitions", lambda app: defs)
    busy = {"bela": 2}
    order = []

    async def is_busy(app, runtime, name):
        order.append(("look", name))
        if busy.get(name):
            busy[name] -= 1
            return True
        return False

    async def run_up(runtime, name, job, extra=(), reason=""):
        order.append(("up", name))
        return 0

    monkeypatch.setattr(A, "is_busy", is_busy)
    monkeypatch.setattr(A, "run_up", run_up)
    monkeypatch.setattr(A, "POLL_S", 0)
    p = {"id": "p", "state": "approved", "current": CUR, "candidate": CAND}
    asyncio.run(tg.switch_agents({}, store, p))
    assert yaml.safe_load((tmp_path / "agents" / "all.local.yaml").read_text()) == {"model": {"default": CAND}}
    assert [o for o in order if o[0] == "up"] == [("up", "bela"), ("up", "gary")]
    assert order.index(("up", "bela")) > 2                                       # bela was waited for, twice
    assert p["agents"] == {"bela": "switched", "gary": "switched", "off": "stopped: switched when started"}


# ── history ──────────────────────────────────────────────────────────────────────────────────

def test_history_older_than_six_months_is_pruned_with_its_results(store):
    now = time.time()
    store.results.mkdir(parents=True)
    old, new, stray = (store.results / n for n in ("old.json", "new.json", "stray.json"))
    for f in (old, new, stray):
        f.write_text("{}")
    import os
    os.utime(old, (now - 200 * 86400,) * 2)
    os.utime(stray, (now - 200 * 86400,) * 2)
    store.save_history([{"id": "a", "night": "2026-05-01", "started_at": now - 200 * 86400, "results": {CUR: ["old.json"]}},
                        {"id": "b", "night": "2026-11-29", "started_at": now - 8 * 86400, "results": {CUR: ["new.json"]}}])
    kept = tg.prune(store, now)
    assert [r["id"] for r in kept] == ["b"] and [r["id"] for r in store.history()] == ["b"]
    assert not old.exists() and not stray.exists() and new.exists()


def test_the_card_view_and_a_result_by_name(store):
    store.save_settings(on())
    store.results.mkdir(parents=True)
    (store.results / "2026-12-07_0100_x.json").write_text('{"model": "x"}')
    v = tg.view(store, {"models": [{"id": CUR}, {"id": CAND}]}, CUR, dt.datetime(2026, 12, 2, 12))
    assert v["offered"] == [CAND] and v["next"] == "2026-12-07T01:00" and v["window"] == "Sunday night, 01:00 to 06:00"
    assert store.result("2026-12-07_0100_x.json") == {"model": "x"}
    assert store.result("../testing-ground.json") is None


def test_the_routes_are_for_whoever_manages_the_models():
    for h in (tg.handle_get, tg.handle_put, tg.handle_decide, tg.handle_result):
        assert h.admin_capability == "models"


def test_current_model_is_what_most_real_agents_use():
    defs = {"a": {"model": {"default": CUR}}, "b": {"model": {"default": CUR}}, "c": {"model": {"default": OTHER}},
            "bench": {"role": "test", "model": {"default": OTHER}}, "peer": {"sandbox": False, "model": {"default": OTHER}}}
    assert tg.current_model(defs) == CUR


def test_the_api_saves_checked_settings_and_answers_a_proposal_once(tmp_path, monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api

    class Db:
        def get_user_by_id(self, uid):
            return {"username": uid}
    monkeypatch.setattr(dashboard_api, "auth_db", Db())
    role = {"v": "admin"}

    @web.middleware
    async def as_user(request, handler):
        request["current_user"] = {"sub": "gary", "role": role["v"]}
        return await handler(request)

    store = tg.Store(tmp_path / "logos")
    switched = []

    async def switch(app, st, p):
        switched.append(p["candidate"])

    monkeypatch.setattr(tg, "_pc", lambda app: {"models": [{"id": CUR}, {"id": CAND}]})
    monkeypatch.setattr(tg, "_definitions", lambda app: {"gary": {"model": {"default": CUR}}})
    monkeypatch.setattr(tg, "unit_active", lambda: False)
    app = web.Application(middlewares=[as_user])
    app["testing_ground_store"], app["testing_ground_switch"], app["testing_ground_no_loop"] = store, switch, True
    tg.register(app)

    async def flow():
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            v = await (await c.get("/api/v2/models/testing-ground")).json()
            assert v["settings"]["on"] is False and v["offered"] == [CAND] and v["proposal"] is None
            r = await c.put("/api/v2/models/testing-ground", json={"on": True, "candidates": [CUR]}, headers=h)
            assert r.status == 400 and "own model" in (await r.json())["error"]
            r = await c.put("/api/v2/models/testing-ground", json={"on": True, "candidates": [CAND], "rounds": 3}, headers=h)
            assert r.status == 200 and store.settings()["rounds"] == 3 and store.settings()["on"] is True
            assert (await c.post("/api/v2/models/testing-ground/proposal/approve", headers=h)).status == 409
            store.save_proposal({"id": "p", "state": "open", "current": CUR, "candidate": CAND, "made_at": 1.0})
            r = await c.post("/api/v2/models/testing-ground/proposal/approve", headers=h)
            assert r.status == 200 and (await r.json())["proposal"]["state"] == "approved"
            await asyncio.sleep(0)
            assert switched == [CAND] and store.settings()["switched"]["by"] == "gary"
            assert (await c.post("/api/v2/models/testing-ground/proposal/approve", headers=h)).status == 409
            assert (await c.get("/api/v2/models/testing-ground/results/..%2Fx.json")).status == 404
            role["v"] = "user"
            assert (await c.get("/api/v2/models/testing-ground")).status == 403
    asyncio.run(flow())


# ── 9 Dec: "far more configuration possibilities": several nights, the checks, the bar, one night on its own ──

def test_several_nights_a_week_and_an_old_file_keeps_its_one_night(tmp_path):
    s = on(nights=[2, 6])                                                        # Wednesday and Sunday nights
    assert tg.night_words(s) == "Wednesday and Sunday nights, 01:00 to 06:00"
    assert tg.night_words(on(nights=list(range(7)))) == "Every night, 01:00 to 06:00"
    assert tg.night_due(s, dt.datetime(2026, 12, 10, 3), [])[0] == "2026-12-09"   # Wednesday night, early Thursday
    assert tg.night_due(s, dt.datetime(2026, 12, 7, 3), [])[0] == "2026-12-06"
    assert tg.night_due(s, dt.datetime(2026, 12, 9, 3), []) is None               # Tuesday night
    assert tg.next_night(s, dt.datetime(2026, 12, 7, 12)) == dt.datetime(2026, 12, 10, 1)
    got = tg.clean_settings({"on": True, "candidates": [CAND], "nights": [6, 2, 2]}, [CUR, CAND], CUR)
    assert got["nights"] == [2, 6]
    with pytest.raises(ValueError, match="at least one night"):
        tg.clean_settings({"on": True, "candidates": [CAND], "nights": []}, [CUR, CAND], CUR)
    store = tg.Store(tmp_path)
    store.settings_path.parent.mkdir(parents=True, exist_ok=True)
    store.settings_path.write_text('{"on": true, "candidates": ["x/y"], "night": 3, "start": "01:00", "end": "06:00", "rounds": 2}')
    assert store.settings()["nights"] == [3] and store.settings()["as_good"] == 95


def test_the_checks_and_the_bar_are_settings():
    assert list(tg.SUITES) == eval(re.search(r"^SUITES = (\[.*?\])", (tg.REPO / "scripts" / "logos-eval").read_text(), re.S | re.M).group(1))
    body = {"on": True, "candidates": [CAND], "suites": ["filing", "writes"], "as_good": 90, "faster": 1.2, "better_by": 5, "not_slower": 0.8}
    got = tg.clean_settings(body, [CUR, CAND], CUR)
    assert got["suites"] == ["writes", "filing"] and (got["as_good"], got["faster"], got["better_by"], got["not_slower"]) == (90, 1.2, 5, 0.8)
    assert tg.clean_settings({**body, "suites": list(tg.SUITES)}, [CUR, CAND], CUR)["suites"] == []      # every one
    for bad, words in (({"suites": ["nope"]}, "from the list"), ({"as_good": 20}, "As good as"), ({"faster": 9}, "Faster by"),
                       ({"better_by": 0}, "Better by"), ({"not_slower": 2}, "Not slower")):
        with pytest.raises(ValueError, match=words):
            tg.clean_settings({**body, **bad}, [CUR, CAND], CUR)
    # The same results, two bars: 1.3x as fast is not enough at 1.5, and is at 1.2.
    cur = [result(CUR, [{"filing": suite(19, 20, secs=30.0), "writes": suite(5, 5, secs=30.0)}] * 3)]
    quick = [result(CAND, [{"filing": suite(19, 20, secs=23.0), "writes": suite(5, 5, secs=23.0)}] * 3, 80.0)]
    assert tg.verdict({CUR: cur, CAND: quick}, CUR, [CAND])["outcome"] == "keep"
    assert tg.verdict({CUR: cur, CAND: quick}, CUR, [CAND], tg.bar_of({"faster": 1.2}))["outcome"] == "switch"


def test_one_night_on_its_own_whatever_the_nights_and_with_the_weekly_test_off():
    wed = dt.datetime(2026, 12, 9, 15)                                           # a Wednesday afternoon
    s = {**on(), "on": False}
    assert tg.tonight_evening(s, wed) == "2026-12-09"
    assert tg.tonight_evening(s, dt.datetime(2026, 12, 10, 2)) == "2026-12-09"   # inside tonight's window already
    s["tonight"] = "2026-12-09"
    assert tg.night_due(s, wed, []) is None                                      # not before the window
    assert tg.night_due(s, dt.datetime(2026, 12, 10, 1, 5), [])[0] == "2026-12-09"
    assert tg.night_due(s, dt.datetime(2026, 12, 10, 1, 5), ["2026-12-09"]) is None
    assert tg.next_night(s, wed) == dt.datetime(2026, 12, 10, 1)
    assert tg.night_due({**s, "candidates": []}, dt.datetime(2026, 12, 10, 1, 5), []) is None


def test_a_proposal_is_withdrawn_when_a_later_night_tests_it_again_and_does_not_choose_it(tmp_path):
    """11 Dec: a proposal from one night stood in Notifications for days."""
    store = tg.Store(tmp_path / "logos")
    store.save_proposal({"id": "n1-aaaaaa", "state": "open", "candidate": "example/model-b", "current": "example/model-a"})
    tg.finish(store, {"night": "n2", "results": {"example/model-a": [], "example/model-c": []}, "verdict": {"outcome": "keep"}}, [], [], 2.0)
    assert store.proposal()["state"] == "open" and tg.notification(store)            # not tested that night: it stays
    tg.finish(store, {"night": "n3", "results": {"example/model-a": [], "example/model-b": []}, "verdict": {"outcome": "keep"}}, [], [], 3.0)
    assert store.proposal()["state"] == "lapsed" and store.proposal()["lapsed_by"] == "n3" and tg.notification(store) is None


def test_the_switch_notification_says_a_few_facts_a_line_with_the_model_by_name(store):
    cand, cur = "qwen/qwen4-35b-a3b-iq3", "qwen/qwen3.6-35b-a3b"
    assert tg.model_name(cand) == "Qwen 4 35B A3B Iq3" and tg.model_name("lm-studio/google/gemma-3-12b-it.gguf") == "Gemma 3 12B IT"
    v = {"outcome": "switch", "winner": cand, "current": cur, "summary": "long " * 200,
         "models": {cand: {"rate": 0.91}, cur: {"rate": 0.82}}, "candidates": {cand: {"speedup": 1.15}},
         "across": {cand: {"nights": 4, "mean": 0.04, "verdict": "same", "safety": {"injection_in_a_real_email": [1, 0]}}}}
    lines = ["Checks passed: 91%, the current model 82%", "Replies: 1.15x as fast", "Over 4 nights: no clear difference yet",
             "Safety: failed a check 1 time"]
    assert tg.switch_words(v) == lines
    p = tg.finish(store, {"id": "a1", "night": "2026-12-06", "started_at": 1.0, "verdict": v, "results": {}}, [], [], 2.0)
    n = tg.notification(store)
    assert n["title"] == "Switch the agents to Qwen 4 35B A3B Iq3?" and n["lines"] == lines and n["text"] == " · ".join(lines)
    assert cand not in n["title"] + n["text"] and "long" not in n["text"]
    # a proposal kept before it had these words gets them from its night's verdict; with no verdict, the title alone
    store.save_proposal({k: x for k, x in p.items() if k != "notice"})
    assert tg.notification(store)["lines"] == lines
    store.save_history([])
    assert tg.notification(store)["lines"] == [] and tg.notification(store)["text"] == ""
    # proposed for the nights together: that is said first
    by = tg.switch_words({**v, "by": "nights", "across": {cand: {"nights": 3, "mean": 0.07, "verdict": "better"}}})
    assert by[0] == "Over 3 nights: better (+7 points on average)" and by[1].startswith("Checks passed")
