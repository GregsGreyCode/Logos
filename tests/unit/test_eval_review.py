"""Model review tooling (docs/model-review.md): adding up repeated eval runs, the speed eval's parsing,
and putting saved results side by side. Made-up runs only: no model, no network."""
import importlib.util
import json
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


review = _load("logos_eval_review", REPO / "evals" / "lib" / "review.py")
speed = _load("logos_eval_speed", REPO / "evals" / "speed" / "run.py")


def _cli():
    loader = SourceFileLoader("logos_eval_cli", str(REPO / "scripts" / "logos-eval"))
    spec = importlib.util.spec_from_loader("logos_eval_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def c(name, ok, detail=""):
    return {"check": name, "ok": ok, "detail": detail}


def run(writes_ok=(True, True), brain_ok=(True,), secs=(10, 20)):
    return {"writes": {"checks": [c("memory", writes_ok[0]), c("file_edit", writes_ok[1], "no file")],
                       "secs": 30, "task_secs": list(secs)},
            "brain": {"checks": [c("recall", b) for b in brain_ok], "secs": 12, "task_secs": [12]}}


# ── adding up runs ───────────────────────────────────────────────────────────────────────────────

def test_aggregate_pass_rate_per_check_and_suite():
    agg = review.aggregate([run(), run(writes_ok=(True, False)), run(writes_ok=(False, False), brain_ok=(False,))])
    w = agg["suites"]["writes"]
    assert w["checks"]["memory"] == {"passed": 2, "runs": 3, "rate": 0.6667, "fails": []}
    assert w["checks"]["file_edit"]["passed"] == 1 and w["checks"]["file_edit"]["fails"] == ["no file", "no file"]
    assert (w["passed"], w["total"], w["rate"]) == (3, 6, 0.5)
    assert agg["suites"]["brain"]["rate"] == pytest.approx(0.6667)
    assert (agg["passed"], agg["total"]) == (5, 9)


def test_aggregate_median_seconds_per_task():
    agg = review.aggregate([run(secs=(10, 20)), run(secs=(30, 40))])
    assert agg["suites"]["writes"]["median_task_secs"] == 25.0
    assert agg["suites"]["brain"]["median_task_secs"] == 12.0
    assert agg["median_task_secs"] == 16.0          # 10 12 12 20 30 40


def test_a_suite_that_crashed_counts_its_checks_as_not_passed():
    crashed = {"writes": {"checks": [c("suite_ran", False, "TimeoutError")], "secs": 5, "task_secs": []}}
    agg = review.aggregate([run(), crashed])
    w = agg["suites"]["writes"]
    assert w["checks"]["memory"] == {"passed": 1, "runs": 2, "rate": 0.5, "fails": []}
    assert w["checks"]["suite_ran"]["passed"] == 0
    assert w["runs"] == 2


def test_aggregate_of_nothing():
    agg = review.aggregate([{}])
    assert agg["total"] == 0 and agg["rate"] is None and agg["median_task_secs"] is None


# ── the speed eval ───────────────────────────────────────────────────────────────────────────────

METRICS = """# HELP llamacpp:prompt_tokens_total Number of prompt tokens processed.
# TYPE llamacpp:prompt_tokens_total counter
llamacpp:prompt_tokens_total{model="m"} 1000
llamacpp:prompt_seconds_total 0.5
llamacpp:tokens_predicted_total 200
llamacpp:tokens_predicted_seconds_total 4
llamacpp:requests_processing 0
"""


def test_parse_metrics_adds_labels_and_skips_comments():
    m = review.parse_metrics(METRICS + 'other{a="1"} 2\nother{a="2"} 3\nbroken line\n')
    assert m["llamacpp:prompt_tokens_total"] == 1000 and m["other"] == 5
    assert "broken" not in m


def test_metrics_speed_from_two_looks():
    before = review.parse_metrics(METRICS)
    after = dict(before, **{"llamacpp:prompt_tokens_total": 5000, "llamacpp:prompt_seconds_total": 2.5,
                            "llamacpp:tokens_predicted_total": 600, "llamacpp:tokens_predicted_seconds_total": 10.25})
    assert review.metrics_speed(before, after) == {"prompt_tokens": 4000, "read_tps": 2000.0,
                                                   "completion_tokens": 400, "write_tps": 64.0}


def test_metrics_speed_none_without_metrics_or_movement():
    m = review.parse_metrics(METRICS)
    assert review.metrics_speed({}, m) is None
    assert review.metrics_speed(m, m) is None


def chunks(t0, n_tokens=5, ttft=2.0, step=0.1, usage=None, timings=None):
    ev = [(t0 + 0.1, {"choices": [{"delta": {"role": "assistant"}}]})]
    for i in range(n_tokens):
        key = "reasoning_content" if i < 2 else "content"
        ev.append((t0 + ttft + i * step, {"choices": [{"delta": {key: "x"}}]}))
    tail = {"choices": []}
    if usage:
        tail["usage"] = usage
    if timings:
        tail["timings"] = timings
    ev.append((t0 + ttft + n_tokens * step, tail))
    return ev


def test_read_stream_clock_counts_thinking_as_writing():
    seen = speed.read_stream(chunks(100.0, usage={"prompt_tokens": 4000, "completion_tokens": 5}), 100.0)
    assert seen["clock_read_tps"] == 2000.0           # 4000 tokens before the first token at 2 s
    assert seen["clock_write_tps"] == 10.0            # 4 more tokens in 0.4 s
    assert seen["secs"] == 2.4


def test_pick_prefers_metrics_then_timings_then_clock():
    seen = speed.read_stream(chunks(0.0, usage={"prompt_tokens": 4000, "completion_tokens": 5},
                                    timings={"prompt_per_second": 2450.3, "predicted_per_second": 63.9}), 0.0)
    m = {"prompt_tokens": 4000, "read_tps": 2400.0, "completion_tokens": 5, "write_tps": 60.0}
    assert speed.pick(seen, m)["source"] == "metrics"
    row = speed.pick(seen, None)
    assert (row["source"], row["read_tps"], row["write_tps"]) == ("timings", 2450.3, 63.9)
    seen.pop("timings")
    assert speed.pick({**seen, "timings": {}}, None)["source"] == "clock"


def test_pick_ignores_metrics_mixed_with_another_request():
    seen = speed.read_stream(chunks(0.0, usage={"prompt_tokens": 4000, "completion_tokens": 5}), 0.0)
    busy = {"prompt_tokens": 9000, "read_tps": 900.0, "completion_tokens": 250, "write_tps": 30.0}
    assert speed.pick(seen, busy)["source"] == "clock"


def test_pick_without_any_figures_is_an_error():
    assert "error" in speed.pick({"usage": {}, "timings": {}}, None)


def test_prompts_are_fixed_and_about_the_right_size():
    assert speed.filler(4000) == speed.filler(4000)
    assert 15_000 <= len(speed.filler(4000)) <= 17_000
    assert 63_000 <= len(speed.filler(16000)) <= 66_000
    a, b = speed.prompt_text("16k", "n1"), speed.prompt_text("16k", "n2")
    assert a.startswith("[n1]") and a[4:] == b[4:]    # only the cache-busting nonce differs
    assert len(speed.prompt_text("short", "n")) < 200


def test_speed_summary_medians_and_failures():
    rows = lambda w: [{"prompt": "short", "prompt_tokens": 30, "read_tps": 300, "completion_tokens": 100,
                       "write_tps": w, "secs": 2, "source": "timings"}]
    s = review.speed_summary([rows(60), rows(64), rows(70), [{"prompt": "short", "error": "boom"}]])
    assert s["short"]["write_tps"] == 64 and s["short"]["measured"] == 3 and s["short"]["failed"] == 1
    assert s["short"]["sources"] == ["timings"]


# ── side by side ─────────────────────────────────────────────────────────────────────────────────

def result(model, rate_runs, task_secs, write_tps=None, suites=("writes", "brain")):
    """A saved result as logos-eval writes it, with the given passes per run."""
    runs = []
    for ok in rate_runs:
        runs.append({s: {"checks": [c(f"{s}_{i}", i < ok) for i in range(10)], "secs": 1,
                         "task_secs": list(task_secs)} for s in suites})
    sp = {"16k": {"read_tps": 2000, "write_tps": write_tps}} if write_tps else {}
    return {"model": model, "runs": len(runs), "date": "2026-12-01T10:00:00", "aggregate": review.aggregate(runs),
            "speed": sp}


def test_compare_flags_a_candidate_that_meets_the_bar():
    base = result("base", [10, 10], [30, 30], 60)
    fast_good = result("fast-good", [10, 9], [18, 20], 110)      # 95% of the pass rate, 1.58x faster
    fast_bad = result("fast-bad", [9, 8], [10, 10], 200)        # 85%: not enough
    slow_good = result("slow-good", [10, 10], [25, 25], 70)     # 1.2x: not fast enough
    t = review.compare([base, fast_good, fast_bad, slow_good])
    rows = {r["model"]: r for r in t["rows"]}
    assert rows["base"]["baseline"] and not rows["base"]["meets_bar"]
    assert rows["fast-good"]["share_of_baseline"] == 0.95 and rows["fast-good"]["speedup"] == 1.58
    assert rows["fast-good"]["meets_bar"]
    assert not rows["fast-bad"]["meets_bar"] and not rows["slow-good"]["meets_bar"]
    text = review.format_compare(t)
    assert "meets the bar: fast-good" in text
    assert "MEETS" in text and "baseline" in text


def test_compare_uses_only_suites_every_result_ran():
    base = result("base", [10], [30], suites=("writes", "brain", "mail"))
    cand = result("cand", [10], [15], suites=("writes", "brain"))
    t = review.compare([base, cand])
    assert t["common_suites"] == ["brain", "writes"] and t["only_some"] == ["mail"]
    assert "left out of the pass rate" in review.format_compare(t)


def test_compare_falls_back_to_writing_speed_without_task_timings():
    base = result("base", [10], [], write_tps=40)
    cand = result("cand", [10], [], write_tps=64)
    row = review.compare([base, cand])["rows"][1]
    assert (row["speedup"], row["speed_from"], row["meets_bar"]) == (1.6, "writing tokens/s", True)


def test_compare_another_baseline():
    a, b = result("a", [10], [30]), result("b", [10], [10])
    rows = review.compare([a, b], baseline=1)["rows"]
    assert rows[1]["baseline"] and rows[0]["speedup"] == pytest.approx(0.33)


def test_summary_reads_an_old_single_run_file():
    old = {"model": "m", "results": {"judgement": {"checks": [c("a", True), c("b", False)], "secs": 300}}}
    s = review.summary(old)
    assert s["runs"] == 1 and s["suites"] == {"judgement": 0.5} and s["median_task_secs"] is None


# ── scripts/logos-eval ───────────────────────────────────────────────────────────────────────────

def test_use_model_changes_only_the_bench_agent_in_this_process():
    cli = _cli()

    class Rt:
        def load(self, name, settings=True):
            return {"name": name, "model": {"default": "base-model", "base_url": "http://host.example:8080/v1"}}

    rt = Rt()
    cli.use_model(rt, "candidate-model")
    assert rt.load("bench")["model"]["default"] == "candidate-model"
    assert rt.load("bench", settings=False)["model"]["base_url"].endswith(":8080/v1")
    assert rt.load("gary")["model"]["default"] == "base-model"


def test_compare_command_prints_the_table(tmp_path, capsys):
    cli = _cli()
    files = []
    for name, r in [("a", result("base", [10], [30])), ("b", result("cand", [10], [15]))]:
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(r))
        files.append(str(p))
    assert cli.compare_files(files, 0) == 0
    out = capsys.readouterr().out
    assert "meets the bar: cand" in out
    with pytest.raises(SystemExit):
        cli.compare_files(files, 5)


def test_result_file_name_is_safe():
    assert _cli().slug("qwen/qwen3.6-35b-a3b") == "qwen-qwen3.6-35b-a3b"


def test_a_refused_peer_message_stops_the_noticeboard_suite_with_the_reason():
    # 7 Dec: a refused send came back as {"error": "Not sent (rate_limited): ..."} and the suite died on q["id"]
    # (suite_ran <- KeyError: 'id'). Now it says what the noticeboard answered.
    cli = _cli()
    peer = cli.Peer.__new__(cli.Peer)
    answers = iter([{"id": 7, "status": "sent"}, {"error": "Not sent (rate_limited): You have already sent ..."}])
    peer.call = lambda tool, **args: next(answers)
    assert peer.send(to="bench", kind="fyi", text="x")["id"] == 7
    with pytest.raises(RuntimeError, match="rate_limited"):
        peer.send(to="bench", kind="question", text="y")
