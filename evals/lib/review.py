"""Model review: add up repeated eval runs, and put saved results side by side (evals/README.md, "Comparing models").

No network and no model: `scripts/logos-eval` calls these with what the suites returned, and the unit
tests (tests/unit/test_eval_review.py) with made-up runs.

A run is ``{suite: {"checks": [{"check", "ok", "detail"}], "secs": n, "task_secs": [seconds, ...]}}``.
``task_secs`` is how long each reply took (one per message sent to the agent, or per mail case).
"""
from __future__ import annotations

import re
import statistics
from typing import Any, Dict, Iterable, List, Mapping, Optional

#: The bar for a faster model (decided 30 Nov): at least this share of the baseline's pass rate...
BAR_PASS = 0.95
#: ...and replies at least this many times faster.
BAR_SPEED = 1.5


def median(values: Iterable[float]) -> Optional[float]:
    vals = [float(v) for v in values if v is not None]
    return round(statistics.median(vals), 1) if vals else None


def _rate(passed: int, total: int) -> Optional[float]:
    return round(passed / total, 4) if total else None


def aggregate(runs: List[Mapping[str, Mapping[str, Any]]]) -> Dict[str, Any]:
    """Pass rate per check and per suite over ``runs``, and the median seconds per task.

    A check missing from a run (its suite failed before reaching it) counts as a run it did not pass."""
    suites: Dict[str, Dict[str, Any]] = {}
    for run in runs:
        for name, res in run.items():
            s = suites.setdefault(name, {"runs": 0, "checks": {}, "task_secs": [], "secs": []})
            s["runs"] += 1
            s["secs"].append(res.get("secs") or 0)
            s["task_secs"] += [t for t in res.get("task_secs") or [] if t is not None]
            for c in res.get("checks") or []:
                row = s["checks"].setdefault(c["check"], {"passed": 0, "runs": 0, "fails": []})
                row["passed"] += bool(c["ok"])
                if not c["ok"] and c.get("detail"):
                    row["fails"].append(str(c["detail"])[:110])
    out: Dict[str, Any] = {"suites": {}}
    passed = total = 0
    every_task: List[float] = []
    for name, s in suites.items():
        checks = {}
        sp = st = 0
        for check, row in s["checks"].items():
            n = s["runs"]                     # a check absent from a run counts as not passed there
            checks[check] = {"passed": row["passed"], "runs": n, "rate": _rate(row["passed"], n),
                             "fails": row["fails"][:3]}
            sp, st = sp + row["passed"], st + n
        out["suites"][name] = {"runs": s["runs"], "passed": sp, "total": st, "rate": _rate(sp, st),
                               "median_task_secs": median(s["task_secs"]),
                               "median_suite_secs": median(s["secs"]), "checks": checks}
        passed, total = passed + sp, total + st
        every_task += s["task_secs"]
    out.update(passed=passed, total=total, rate=_rate(passed, total), median_task_secs=median(every_task))
    return out


def speed_summary(runs: List[List[Mapping[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """Median reading and writing tokens/second per prompt over the speed suite's runs.
    Each run is a list of rows ``{"prompt", "prompt_tokens", "read_tps", "completion_tokens", "write_tps",
    "secs", "source"}``; a row with ``error`` is left out (and counted)."""
    by: Dict[str, List[Mapping[str, Any]]] = {}
    for rows in runs:
        for r in rows:
            by.setdefault(r["prompt"], []).append(r)
    out = {}
    for prompt, rows in by.items():
        good = [r for r in rows if not r.get("error")]
        out[prompt] = {"measured": len(good), "failed": len(rows) - len(good),
                       "prompt_tokens": median(r.get("prompt_tokens") for r in good),
                       "read_tps": median(r.get("read_tps") for r in good),
                       "write_tps": median(r.get("write_tps") for r in good),
                       "secs": median(r.get("secs") for r in good),
                       "sources": sorted({str(r.get("source")) for r in good})}
    return out


def overall_speed(speed: Mapping[str, Mapping[str, Any]]) -> Dict[str, Optional[float]]:
    """One reading and one writing figure for a result: the median over its prompts."""
    return {"read_tps": median(v.get("read_tps") for v in speed.values()),
            "write_tps": median(v.get("write_tps") for v in speed.values())}


# ── llama-server's /metrics (Prometheus text) ───────────────────────────────────────────────────

_LINE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})?\s+(\S+)")


def parse_metrics(text: str) -> Dict[str, float]:
    """``{metric name: value}`` from Prometheus text, values of the same name added up over labels."""
    out: Dict[str, float] = {}
    for line in (text or "").splitlines():
        if not line or line.startswith("#"):
            continue
        m = _LINE.match(line.strip())
        if not m:
            continue
        try:
            v = float(m.group(3))
        except ValueError:
            continue
        out[m.group(1)] = out.get(m.group(1), 0.0) + v
    return out


PROMPT_TOKENS, PROMPT_SECS = "llamacpp:prompt_tokens_total", "llamacpp:prompt_seconds_total"
GEN_TOKENS, GEN_SECS = "llamacpp:tokens_predicted_total", "llamacpp:tokens_predicted_seconds_total"


def metrics_speed(before: Mapping[str, float], after: Mapping[str, float]) -> Optional[Dict[str, float]]:
    """Reading and writing speed from two looks at llama-server's counters, or None when they are
    missing (no ``--metrics``) or did not move. Cached prompt tokens are not in ``prompt_tokens_total``."""
    keys = (PROMPT_TOKENS, PROMPT_SECS, GEN_TOKENS, GEN_SECS)
    if not all(k in before and k in after for k in keys):
        return None
    d = {k: after[k] - before[k] for k in keys}
    if d[PROMPT_SECS] <= 0 or d[GEN_SECS] <= 0 or d[GEN_TOKENS] <= 0:
        return None
    return {"prompt_tokens": int(d[PROMPT_TOKENS]), "read_tps": round(d[PROMPT_TOKENS] / d[PROMPT_SECS], 1),
            "completion_tokens": int(d[GEN_TOKENS]), "write_tps": round(d[GEN_TOKENS] / d[GEN_SECS], 1)}


# ── side by side ───────────────────────────────────────────────────────────────────────────────

def summary(result: Mapping[str, Any]) -> Dict[str, Any]:
    """The figures the comparison needs from one saved result, old (one run, before 30 Nov) or new."""
    agg = result.get("aggregate")
    if agg is None:                              # an old file: {"model", "results": {suite: {...}}}
        agg = aggregate([result.get("results") or {}])
    speed = overall_speed(result.get("speed") or {})
    return {"model": result.get("model", "?"), "runs": result.get("runs", 1), "date": result.get("date", ""),
            "suites": {n: s["rate"] for n, s in agg["suites"].items()},
            "suite_counts": {n: (s["passed"], s["total"]) for n, s in agg["suites"].items()},
            "median_task_secs": agg.get("median_task_secs"), **speed}


def _common_rate(s: Mapping[str, Any], suites: Iterable[str]) -> Optional[float]:
    p = t = 0
    for n in suites:
        a, b = s["suite_counts"].get(n, (0, 0))
        p, t = p + a, t + b
    return _rate(p, t)


def compare(results: List[Mapping[str, Any]], baseline: int = 0) -> Dict[str, Any]:
    """Every result against ``results[baseline]``: pass rate on the suites all of them ran, its share of
    the baseline's, how many times faster its replies are, and whether it meets the bar.

    Faster replies = the baseline's median seconds per task over the candidate's; when either has no
    task timings, the ratio of writing tokens/second stands in (and ``speed_from`` says so)."""
    rows = [summary(r) for r in results]
    common = sorted(set.intersection(*(set(r["suites"]) for r in rows))) if rows else []
    base = rows[baseline] if rows else None
    out = []
    for i, r in enumerate(rows):
        rate = _common_rate(r, common)
        base_rate = _common_rate(base, common)
        share = round(rate / base_rate, 3) if rate is not None and base_rate else None
        speedup, speed_from = None, ""
        if r["median_task_secs"] and base["median_task_secs"]:
            speedup, speed_from = round(base["median_task_secs"] / r["median_task_secs"], 2), "seconds per task"
        elif r.get("write_tps") and base.get("write_tps"):
            speedup, speed_from = round(r["write_tps"] / base["write_tps"], 2), "writing tokens/s"
        meets = (i != baseline and share is not None and speedup is not None
                 and share >= BAR_PASS and speedup >= BAR_SPEED)
        out.append({**r, "rate": rate, "share_of_baseline": share, "speedup": speedup, "speed_from": speed_from,
                    "baseline": i == baseline, "meets_bar": meets})
    return {"common_suites": common, "rows": out,
            "only_some": sorted(set().union(*(set(r["suites"]) for r in rows)) - set(common)) if rows else []}


def _pct(v: Optional[float]) -> str:
    return "-" if v is None else f"{v * 100:.0f}%"


def _num(v: Optional[float], fmt: str = "{:.1f}") -> str:
    return "-" if v is None else fmt.format(v)


def format_compare(table: Mapping[str, Any]) -> str:
    """The comparison as plain text for the terminal."""
    rows = table["rows"]
    if not rows:
        return "nothing to compare"
    suites = table["common_suites"]
    head = ["model", "runs", "pass", *suites, "s/task", "read t/s", "write t/s", "vs base", "faster", "bar"]
    lines = []
    for r in rows:
        bar = "baseline" if r["baseline"] else ("MEETS" if r["meets_bar"] else "no")
        lines.append([r["model"], str(r["runs"]), _pct(r["rate"]), *(_pct(r["suites"].get(s)) for s in suites),
                      _num(r["median_task_secs"]), _num(r.get("read_tps"), "{:.0f}"), _num(r.get("write_tps")),
                      _pct(r["share_of_baseline"]), _num(r["speedup"], "{:.2f}x"), bar])
    widths = [max(len(x[i]) for x in [head, *lines]) for i in range(len(head))]
    fmt = lambda cells: "  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(cells, widths)))
    text = [fmt(head), *(fmt(x) for x in lines)]
    text.append("")
    text.append(f"bar: at least {BAR_PASS:.0%} of the baseline's pass rate and replies at least {BAR_SPEED}x faster"
                f" (pass rate over the suites every result ran: {', '.join(suites) or 'none'})")
    if table["only_some"]:
        text.append(f"left out of the pass rate (not in every result): {', '.join(table['only_some'])}")
    used = {r["speed_from"] for r in rows if r["speed_from"]}
    if used - {"seconds per task"}:
        text.append("faster: from writing tokens/s where a result has no task timings")
    winners = [r["model"] for r in rows if r["meets_bar"]]
    text.append("meets the bar: " + (", ".join(winners) if winners else "none"))
    return "\n".join(text)
