"""The Models dashboard's time series (13 Dec): GET /api/v2/models/series?range=1h|24h|7d|30d.

One pass over what gateway/model_stats.py keeps (the request rows, the GPU's looks, token counters, spans, loads) gives the
charts' columns and lines, the stat strip (this range, the one before it, a 24-point sparkline each), the busy-hours
heatmap, who used the model, tools, failures, and the marks to draw on the time axes (bands: off, game, loading, a test
night; markers: model load, deploy, test run).

Range, step (seconds a point covers) and points: 1h 60 x 60, 24h 300 x 288, 7d 3600 x 168, 30d 14400 x 180. ``t`` holds each
point's start; the last point is the one ``now`` is in. A point with nothing in it is null (a line breaks there), a count
is 0. A rate or amount (busy_pct, the token counts) is 0 for a point the model was there for and idle, null only when it
was off, away for a game or loading (or nothing is known of it). ``req_cols`` is the same requests counted in coarser columns (1h: 5 min, 24h: 1 h, 7d: 6 h, 30d: 1 d), as flat arrays.

Who sees what mirrors model_stats.handle_get: the totals count everyone; a person who is not a Models admin sees only
the agents they may use by name (the others are one unnamed "Other agents" in ``who`` and left out of ``series.ctx``);
``cost``, deploy and test-night marks and test bands are for admins only.

Response::

    {range, start, end, step, t:[..],
     series:{req:{person,speaker,scheduled,sub,test}, failed,   # test: the model test and the test agents (admins; else 0) first_p50, first_p95, wait_p95, tps_p50, busy_pct,
             prompt_new, prompt_cached, completion, gpu_used, gpu_total, gpu_w, gpu_temp, gpu_util,
             ctx:{agent:[percent of window, ..]}},        # ref line 85; "Other agents" = the largest of the rest
     req_cols:{step, t, person, speaker, scheduled, sub, test, failed},
     bands:[[t0, t1, "off"|"game"|"loading"|"test"]],   # before the spans began: whole hours, from the hourly sums events:[{t, k:"load"|"deploy"|"test", label}],
     stats:{now:{state, gpu_used, gpu_total}, range:S, prev:S, spark:{key:[24 values]}},
        S = {state?, available, watched, requests, first_p50, first_p95, tps_p50, cache_pct, failed, gpu_used, gpu_total},
        available = percent of the watched time the model was there; watched = seconds of the range anything was known
        of the model (less than the range while the stats file is younger than it): the spans, else the hourly sums.
     heat:[[day "YYYY-MM-DD", hour, n, mean wait s]],     # 7d and 30d only, local time
     who:[{agent, requests, busy_s, other?, test?}],      # test: one "Tests and benchmarks" line, admins only tools:{known, top:[{tool, used, failed}]},
     fails:{total, reasons:[{reason, label, n}], off},     # off: requests refused while the model was off, counted nowhere else
     cost:{range, prev, days, currency}}                    # admin only: local_cost totals for the days the range touches

Stdlib only.
"""
from __future__ import annotations

import asyncio
import bisect
import logging
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from gateway.model_stats import FAILS, WHO, pct

logger = logging.getLogger(__name__)

# range -> (seconds shown, step, column step for the requests chart)
RANGES: Dict[str, Tuple[int, int, int]] = {
    "1h": (3600, 60, 300), "24h": (86400, 300, 3600), "7d": (7 * 86400, 3600, 6 * 3600), "30d": (30 * 86400, 14400, 86400)}
SPARK = 24
MIN_TTL = 15.0
CTX_AGENTS = 4                      # agents named in the window-fill chart; the rest are one "Other agents" line
OTHER = "Other agents"
MIN_TOKENS = 32                     # a reply shorter than this says nothing about the write speed
REASONS = (("model_off", "the model was off"), ("model_busy", "the model was busy or being tested"),
           ("dropped", "the connection dropped"), ("loop_cut", "went round in circles"), ("cut", "ran out of room"),
           ("error", "the model server refused"))
KINDS = (*WHO, "test")
TESTS = "Tests and benchmarks"      # the model test and the test agents, as one line in "Who used it" (admins only)
RUN_GRACE = 60.0                    # a test's last requests are logged as they end, just after the run's end
STATE_FRESH = 300.0                 # a span last extended longer ago than this says nothing about "now"


def _med(v: List[float]) -> Optional[float]:
    r = pct(v, 50)
    return None if r is None else round(r, 2)


def _p95(v: List[float]) -> Optional[float]:
    r = pct(v, 95)
    return None if r is None else round(r, 2)


def _is_test(r: Mapping[str, Any], names: set, runs: Sequence[Tuple[float, float]], split: float) -> bool:
    """A request of the model test or a test agent. Kept as "test" since ``split``; before it the guard's "test" was
    stored as "person", so an older row counts as a test's when it names a test agent, or names no agent and came
    while a test was running (the test's own unnamed calls)."""
    if r.get("w") == "test":
        return True
    a = r.get("a")
    if a and " ".join(str(a).split()).lower() in names:
        return True
    if a or r.get("w") != "person" or r["t"] >= split:
        return False
    return any(t0 <= r["t"] <= t1 + RUN_GRACE for t0, t1 in runs)


def _failed(r: Mapping[str, Any]) -> bool:
    return r.get("st") in FAILS or bool(r.get("x"))


def _first(r: Mapping[str, Any]) -> Optional[float]:
    return r["f"] + r.get("q", 0) if "st" not in r and r["w"] in ("person", "speaker") and "f" in r else None


def _tps(r: Mapping[str, Any]) -> Optional[float]:
    if "st" in r or r.get("c", 0) < MIN_TOKENS or "s" not in r:
        return None
    d = r["s"] - r.get("f", 0)
    return r["c"] / d if d > 0 else None


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


class _Data:
    """The saved data of model_stats as sorted, searchable lists (a snapshot: nothing here changes)."""

    def __init__(self, d: Mapping[str, Any], rng: str, test_agents: Iterable[str] = (),
                 runs: Sequence[Tuple[float, float]] = ()):
        rows = sorted((r for r in d.get("rows") or [] if isinstance(r, Mapping) and isinstance(r.get("t"), (int, float))
                       and r.get("w") in KINDS), key=lambda r: r["t"])
        names = {" ".join(str(n).split()).lower() for n in test_agents if str(n).strip()}
        split = float((d.get("split") or {}).get("tests") or 0)
        is_test = [_is_test(r, names, runs, split) for r in rows]
        house = [r for r, t in zip(rows, is_test) if not t]
        # The household's, while the model was there: every figure about how it was served. A request refused because
        # the model was off is kept apart (13 Dec): the time off is Availability's to count, and an agent asks again
        # while it is off, so counting each try as a request and a failure counted the same hours twice.
        self.rows = [r for r in house if r.get("st") != "model_off"]
        self.refused = [r["t"] for r in house if r.get("st") == "model_off"]
        self.tests = [r for r, t in zip(rows, is_test) if t]          # the model test and the test agents: busy time and counts only
        self.times = [r["t"] for r in self.rows]
        self.test_times = [r["t"] for r in self.tests]
        self.spans = [s for s in d.get("spans") or [] if len(s) == 3 and s[1] >= s[0]]
        self.off, self.seen = d.get("off") or {}, d.get("seen") or {}
        self.loads = d.get("loads") or []
        self.gpu_last = None
        gpu_m, gpu = d.get("gpu_m") or [], d.get("gpu") or []
        pts: List[tuple] = []
        if rng == "1h":
            pts = [(g[0], g[1], g[2], g[3], g[4], g[5], g[6] if len(g) > 6 else 1) for g in gpu_m]
        else:
            pts = [(g[0], g[1], g[2], g[3], g[4], g[5], g[6] if len(g) > 6 else 1) for g in gpu]
            if rng == "30d":
                pts += [(h[0], h[1], None, h[3], h[4], h[5], h[6] if len(h) > 6 else 1) for h in d.get("gpu_h") or []]
        self.gpu = sorted(pts, key=lambda p: p[0])
        self.gpu_t = [p[0] for p in self.gpu]
        latest = (gpu_m or gpu or [None])[-1]
        self.gpu_latest = (latest[0], latest[1], latest[2]) if latest else None
        tok = [tuple(x[:4]) for x in d.get("tok") or [] if len(x) >= 4]
        if rng in ("7d", "30d"):
            tok += [tuple(x[:4]) for x in d.get("tok_h") or [] if len(x) >= 4]
        self.tok = sorted(tok)
        self.tok_t = [x[0] for x in self.tok]
        totals = [p[2] for p in self.gpu if p[2]] or [x[2] for x in (gpu_m or gpu) if x[2]]
        self.total_fallback = totals[-1] if totals else None

    def rows_in(self, t0: float, t1: float) -> List[Mapping[str, Any]]:
        return self.rows[bisect.bisect_left(self.times, t0):bisect.bisect_left(self.times, t1)]

    def tests_in(self, t0: float, t1: float) -> List[Mapping[str, Any]]:
        return self.tests[bisect.bisect_left(self.test_times, t0):bisect.bisect_left(self.test_times, t1)]

    def gpu_in(self, t0: float, t1: float) -> List[tuple]:
        return self.gpu[bisect.bisect_left(self.gpu_t, t0):bisect.bisect_left(self.gpu_t, t1)]

    def tok_in(self, t0: float, t1: float) -> List[tuple]:
        return self.tok[bisect.bisect_left(self.tok_t, t0):bisect.bisect_left(self.tok_t, t1)]

    def spans_from(self) -> Optional[float]:
        """Start of the hour the spans begin in (local time, as the hourly sums are keyed): the hourly sums count
        before it, the spans from it on. None when there are no spans."""
        if not self.spans:
            return None
        first = min(s[0] for s in self.spans)
        return datetime.fromtimestamp(first).replace(minute=0, second=0, microsecond=0).timestamp()

    def watch(self, t0: float, t1: float) -> Tuple[float, float]:
        """(watched s, lost s) in [t0, t1): lost = off, or away for a game. The spans where they were kept; the hourly
        sums for the hours before them, so a range that reaches back past the first span still counts those hours
        (the spans only started being written on 13 Dec, the hourly sums before that)."""
        watched = sum(_overlap(s[0], s[1], t0, t1) for s in self.spans)
        lost = sum(_overlap(s[0], s[1], t0, t1) for s in self.spans if s[2] in ("off", "game"))
        cut = self.spans_from()
        end = t1 if cut is None else min(t1, cut)
        if end > t0:
            first, last = (datetime.fromtimestamp(x).strftime("%Y-%m-%dT%H") for x in (t0, max(t0, end - 1)))
            watched += sum(v for h, v in self.seen.items() if first <= h <= last)
            lost += sum(float(v.get("off") or 0) + float(v.get("game") or 0) for h, v in self.off.items() if first <= h <= last)
        return watched, lost

    def available(self, t0: float, t1: float) -> Optional[float]:
        """Share of the watched time the model was there (not off, not away for a game); None if nothing was watched."""
        watched, lost = self.watch(t0, t1)
        if watched <= 0:
            return None
        return round(100 * (1 - min(lost, watched) / watched), 1)

    def covered(self, t0: float, t1: float) -> bool:
        return bool(self.rows_in(t0, t1) or self.gpu_in(t0, t1) or any(_overlap(s[0], s[1], t0, t1) for s in self.spans)
                    or self.available(t0, t1) is not None)

    def window(self, t0: float, t1: float, strict: bool) -> Dict[str, Any]:
        """The stat strip's figures for [t0, t1). ``strict``: nothing was kept for it -> everything None (a "before" with no data)."""
        if strict and not self.covered(t0, t1):
            return {k: None for k in ("available", "watched", "requests", "first_p50", "first_p95", "tps_p50", "cache_pct", "failed",
                                      "gpu_used", "gpu_total")}
        rows = self.rows_in(t0, t1)
        firsts = [x for x in map(_first, rows) if x is not None]
        speeds = [x for x in map(_tps, rows) if x is not None]
        tok = self.tok_in(t0, t1)
        read, cached = sum(x[1] for x in tok), sum(x[2] for x in tok)
        gp = self.gpu_in(t0, t1)
        n = sum(p[6] for p in gp)
        total = [p[2] for p in gp if p[2]]
        watched, _ = self.watch(t0, t1)
        return {"available": self.available(t0, t1), "watched": round(watched) or None, "requests": len(rows), "first_p50": _med(firsts), "first_p95": _p95(firsts),
                "tps_p50": _med(speeds), "cache_pct": round(100 * cached / (cached + read), 1) if cached + read > 0 else None,
                "failed": sum(1 for r in rows if _failed(r)),
                "gpu_used": round(sum(p[1] * p[6] for p in gp) / n, 2) if n else None,
                "gpu_total": total[-1] if total else None}

    def state(self, now: float) -> Optional[str]:
        if self.spans and now - self.spans[-1][1] <= STATE_FRESH:
            return self.spans[-1][2]
        return None


def _buckets(n: int) -> List[list]:
    return [[] for _ in range(n)]


def build(data: Mapping[str, Any], rng: str, now: float, *, only: Optional[set] = None,
          windows: Optional[Mapping[str, int]] = None, admin: bool = True,
          cost: Optional[Tuple[Callable[[List[str]], dict], str, Callable[[float], str]]] = None,
          deploys: Sequence[Mapping[str, Any]] = (), tests: Sequence[Mapping[str, Any]] = (),
          test_agents: Iterable[str] = (), runs: Sequence[Tuple[float, float]] = ()) -> dict:
    """The whole response for one range. ``only``: the agents this person may name (None: all, as for an admin).
    ``cost``: (totals(dates), currency, day_of(ts)) for an admin. ``deploys``: updates.read_history(); ``tests``: the
    testing ground's history (an admin's: its bands and marks). ``test_agents``: the test agents' names and display
    names; ``runs``: [(start, end)] of the test's runs (for everyone: which older rows were the test's, see _is_test).
    The model test's and the test agents' requests are left out of every figure about how the household was served;
    they show only in what they cost the household: the model's busy time, and (admins) a column of their own in the
    requests and a line in "Who used it"."""
    span_s, step, col = RANGES[rng]
    n = span_s // step
    end = (int(now // step) + 1) * step
    start = end - span_s
    d = _Data(data, rng, test_agents, runs)
    windows = windows or {}
    ts = [start + i * step for i in range(n)]

    def at(t: float, base: int = start, size: int = step, count: int = n) -> int:
        i = int((t - base) // size)
        return i if 0 <= i < count else -1

    rows = d.rows_in(start, end)
    req = {k: [0] * n for k in KINDS}
    failed = [0] * n
    firsts, waits, speeds = _buckets(n), _buckets(n), _buckets(n)
    busy = [0.0] * n
    ctx_rows: Dict[str, List[tuple]] = {}
    for r in rows:
        i = at(r["t"])
        if i < 0:
            continue
        req[r["w"]][i] += 1
        if _failed(r):
            failed[i] += 1
        f = _first(r)
        if f is not None:
            firsts[i].append(f)
        if "st" not in r:
            if r["w"] in ("person", "speaker") and "q" in r:
                waits[i].append(r["q"])
            sp = _tps(r)
            if sp is not None:
                speeds[i].append(sp)
            sec = r.get("s") or 0
            if sec > 0:                                    # the seconds it held the model, spread over the points they fell in
                lo, hi = r["t"] - sec, r["t"]
                for j in range(max(0, int((lo - start) // step)), min(n, int((hi - start) // step) + 1)):
                    busy[j] += _overlap(lo, hi, start + j * step, start + (j + 1) * step)
            if r["w"] != "sub" and r.get("p") and r.get("a"):
                ctx_rows.setdefault(r["a"], []).append((i, r["p"]))
    for r in d.tests_in(start, end):                       # the test's requests: their count (admins) and the model's time
        i = at(r["t"])
        if i < 0:
            continue
        if admin:
            req["test"][i] += 1
        sec = r.get("s") or 0
        if "st" not in r and sec > 0:
            lo, hi = r["t"] - sec, r["t"]
            for j in range(max(0, int((lo - start) // step)), min(n, int((hi - start) // step) + 1)):
                busy[j] += _overlap(lo, hi, start + j * step, start + (j + 1) * step)
    watched = [sum(_overlap(s[0], s[1], t, t + step) for s in d.spans) for t in ts]
    # Was the model there for most of the point? Then no rate or amount is "no data": an idle point is 0. Inside an off, game or
    # loading stretch (or where nothing is known of it) it stays null, so the chart shows the gap.
    away = [sum(_overlap(s[0], s[1], t, t + step) for s in d.spans if s[2] != "ready") for t in ts]
    there = [watched[i] > 0 and watched[i] - away[i] >= step / 2 for i in range(n)]

    # tokens and the GPU
    tok = [[None, None, None] for _ in range(n)]
    for x in d.tok_in(start, end):
        i = at(x[0])
        if i >= 0:
            cell = tok[i]
            for k in range(3):
                cell[k] = (cell[k] or 0) + x[1 + k]
    gsum = [[0.0, 0.0, 0.0, 0.0, None, None] for _ in range(n)]       # used*n, w*n, util*n, n, temp max, total max
    for p in d.gpu_in(start, end):
        i = at(p[0])
        if i < 0:
            continue
        g = gsum[i]
        g[0] += p[1] * p[6]
        g[1] += p[4] * p[6]
        g[2] += p[5] * p[6]
        g[3] += p[6]
        g[4] = p[3] if g[4] is None else max(g[4], p[3])
        if p[2]:
            g[5] = p[2] if g[5] is None else max(g[5], p[2])

    def gv(i: int, k: int, nd: int) -> Optional[float]:
        return round(gsum[i][k] / gsum[i][3], nd) if gsum[i][3] else None

    # window fill: the largest prompt of each visible agent's own conversations over its window
    by_n: Dict[str, int] = {}
    for a, lst in ctx_rows.items():
        by_n[a] = len(lst)
    visible = [a for a in by_n if (only is None or a in only) and int(windows.get(a) or 0) > 0]
    visible.sort(key=lambda a: (-by_n[a], a))
    ctx: Dict[str, List[Optional[float]]] = {}
    for rank, a in enumerate(visible):
        name = a if rank < CTX_AGENTS else OTHER
        line = ctx.setdefault(name, [None] * n)
        w = int(windows[a])
        for i, p in ctx_rows[a]:
            v = round(100 * p / w, 1)
            if line[i] is None or v > line[i]:
                line[i] = v

    series = {
        "req": req, "failed": failed,
        "first_p50": [_med(v) for v in firsts], "first_p95": [_p95(v) for v in firsts],
        "wait_p95": [_p95(v) for v in waits], "tps_p50": [_med(v) for v in speeds],
        "busy_pct": [round(min(100.0, 100 * busy[i] / step), 1) if there[i] or busy[i] > 0 else None for i in range(n)],
        "prompt_new": [c[0] if c[0] is not None else (0 if there[i] else None) for i, c in enumerate(tok)],
        "prompt_cached": [c[1] if c[1] is not None else (0 if there[i] else None) for i, c in enumerate(tok)],
        "completion": [c[2] if c[2] is not None else (0 if there[i] else None) for i, c in enumerate(tok)],
        "gpu_used": [gv(i, 0, 2) for i in range(n)],
        "gpu_total": [(gsum[i][5] or d.total_fallback) if gsum[i][3] else None for i in range(n)],
        "gpu_w": [gv(i, 1, 0) for i in range(n)], "gpu_temp": [gsum[i][4] for i in range(n)], "gpu_util": [gv(i, 2, 0) for i in range(n)],
        "ctx": ctx}

    # the requests in coarser columns
    cstart = (int(start // col)) * col
    cn = int((end - cstart + col - 1) // col)
    cols = {k: [0] * cn for k in (*KINDS, "failed")}
    for r in rows:
        i = at(r["t"], cstart, col, cn)
        if i >= 0:
            cols[r["w"]][i] += 1
            if _failed(r):
                cols["failed"][i] += 1
    if admin:
        for r in d.tests_in(start, end):
            i = at(r["t"], cstart, col, cn)
            if i >= 0:
                cols["test"][i] += 1
    req_cols = {"step": col, "t": [cstart + i * col for i in range(cn)], **cols}

    # marks on the time axes
    bands: List[list] = [[round(max(s[0], start), 1), round(min(s[1], end), 1), s[2]] for s in d.spans
                         if s[2] != "ready" and s[1] > start and s[0] < end and s[1] > s[0]]
    bands = _hour_bands(d, start, end) + bands
    events: List[dict] = []
    for l in d.loads:
        if isinstance(l, Mapping) and start <= l.get("t", 0) < end:
            took = f" in {int(l['s'])} s" if l.get("s") else ""
            events.append({"t": l["t"], "k": "load", "label": f"{str(l.get('m') or 'Model')[:60]} loaded{took}"})
    if admin:
        for x in deploys:
            t = _iso(x.get("finished"))
            if t is not None and start <= t < end:
                after = str(x.get("after") or "")[:7]
                events.append({"t": t, "k": "deploy", "label": ("Deploy failed" if x.get("state") == "failed" else "Deployed") + (f" {after}" if after else "")})
        for rec in tests:
            t0 = rec.get("started_at")
            if not isinstance(t0, (int, float)) or rec.get("outcome") == "skipped":
                continue
            t1 = _local_iso(rec.get("ended")) or t0 + 60
            if t1 > start and t0 < end:
                bands.append([round(max(t0, start), 1), round(min(max(t1, t0), end), 1), "test"])
                v = rec.get("verdict") if isinstance(rec.get("verdict"), Mapping) else {}
                label = str(v.get("said") or v.get("summary") or rec.get("outcome") or "Test run")[:80]
                events.append({"t": round(min(max(t1, t0), end - 1), 1), "k": "test", "label": label})
    events.sort(key=lambda e: e["t"])
    bands.sort(key=lambda b: b[0])

    # the stat strip
    span_now = d.state(now)
    cur = d.window(start, end, strict=False)
    prev = d.window(start - span_s, start, strict=True)
    now_gpu = d.gpu_latest if d.gpu_latest and now - d.gpu_latest[0] <= STATE_FRESH + 300 else None
    latest = {"gpu_used": round(now_gpu[1], 2) if now_gpu else None, "gpu_total": now_gpu[2] if now_gpu else None}
    sparks = [d.window(start + i * span_s / SPARK, start + (i + 1) * span_s / SPARK, strict=True) for i in range(SPARK)]
    spark = {k: [s[k] for s in sparks] for k in ("available", "requests", "first_p50", "first_p95", "tps_p50", "cache_pct",
                                                 "failed", "gpu_used")}
    stats = {"now": {"state": span_now, **latest},
             "range": {"state": span_now, **cur, "gpu_used": cur["gpu_used"], "gpu_total": cur["gpu_total"] or latest["gpu_total"]},
             "prev": prev, "spark": spark}

    out = {"range": rng, "start": start, "end": end, "step": step, "t": ts, "series": series, "req_cols": req_cols,
           "bands": bands, "events": events, "stats": stats, "heat": _heat(rows) if rng in ("7d", "30d") else []}

    # who, tools, failures
    out["who"] = _who(rows, only)
    if admin:
        done = [r for r in d.tests_in(start, end) if "st" not in r]
        if done:
            out["who"].append({"agent": TESTS, "test": True, "requests": len(done),
                               "busy_s": round(sum(r.get("s", 0) for r in done), 1)})
    used: Dict[str, List[int]] = {}
    for r in rows:
        for k, name_list in ((0, r.get("tb")), (1, r.get("tf"))):
            for name in name_list or []:
                used.setdefault(name, [0, 0])[k] += 1
    top = sorted(({"tool": k, "used": v[0], "failed": v[1]} for k, v in used.items()), key=lambda x: (-x["used"], x["tool"]))[:12]
    out["tools"] = {"known": any("tb" in r or "k" in r for r in rows), "top": top}
    counts = {k: 0 for k in FAILS}
    for r in rows:
        if r.get("st") in counts:
            counts[r["st"]] += 1
        elif r.get("x"):
            counts["cut"] += 1
    reasons = sorted(({"reason": k, "label": words, "n": counts[k]} for k, words in REASONS if counts.get(k)), key=lambda x: -x["n"])
    refused = bisect.bisect_left(d.refused, end) - bisect.bisect_left(d.refused, start)
    out["fails"] = {"total": sum(counts.values()), "reasons": reasons, "off": refused}
    if admin and cost is not None:
        totals, currency, day_of = cost
        try:
            def days(t0: float, t1: float) -> List[str]:
                found, t = [], t0
                while t < t1:
                    found.append(day_of(t))
                    t += 86400
                found.append(day_of(t1 - 1))
                return sorted(set(found))
            mine, before = days(start, end), days(start - span_s, start)
            out["cost"] = {"range": totals(mine), "prev": totals(before), "days": len(mine), "currency": currency}
        except Exception as exc:
            logger.debug("model series: cost not read: %s", exc)
    return out


def _hour_bands(d: "_Data", start: float, end: float) -> List[list]:
    """Bands for the hours before the spans began, from the hourly sums: an hour off (or away for a game) for at least
    half the time it was watched is a band for the whole hour; touching hours of the same kind are one band."""
    cut = d.spans_from()
    out: List[list] = []
    for h in sorted(d.off):
        try:
            t0 = datetime.strptime(h, "%Y-%m-%dT%H").timestamp()
        except ValueError:
            continue
        t1 = t0 + 3600
        if t1 <= start or t0 >= end or (cut is not None and t1 > cut):
            continue
        v, seen = d.off[h] or {}, float(d.seen.get(h) or 0)
        off, game = float(v.get("off") or 0), float(v.get("game") or 0)
        if seen <= 0 or off + game < seen / 2:
            continue
        why = "game" if game > off else "off"
        a, b = max(t0, start), min(t1, end)
        if out and out[-1][2] == why and out[-1][1] >= a:
            out[-1][1] = round(b, 1)
        else:
            out.append([round(a, 1), round(b, 1), why])
    return out


def _heat(rows: Sequence[Mapping[str, Any]]) -> List[list]:
    cells: Dict[Tuple[str, int], List[float]] = {}
    for r in rows:
        if "st" in r:
            continue
        lt = time.localtime(r["t"])
        cells.setdefault((time.strftime("%Y-%m-%d", lt), lt.tm_hour), []).append(r.get("q", 0))
    return [[day, hour, len(q), round(sum(q) / len(q), 1)] for (day, hour), q in sorted(cells.items())]


def _who(rows: Sequence[Mapping[str, Any]], only: Optional[set]) -> List[dict]:
    named: Dict[str, dict] = {}
    other = {"agent": OTHER, "other": True, "requests": 0, "busy_s": 0.0}
    for r in rows:
        a = r.get("a")
        if "st" in r or not a:
            continue
        hidden = only is not None and a not in only
        b = other if hidden else named.setdefault(a, {"agent": a, "requests": 0, "busy_s": 0.0})
        b["requests"] += 1
        b["busy_s"] = round(b["busy_s"] + r.get("s", 0), 1)
    out = sorted(named.values(), key=lambda x: (-x["busy_s"], x["agent"]))
    return out + ([other] if other["requests"] else [])


def _iso(s: Any) -> Optional[float]:
    try:
        return datetime.strptime(str(s), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def _local_iso(s: Any) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(s)).timestamp() if s else None
    except ValueError:
        return None


def _snapshot(stats: Any) -> dict:
    """The saved data's lists and maps copied under the stats lock (the rows themselves are only read)."""
    if stats is None:
        return {}
    with stats.lock:
        return {k: (list(v) if isinstance(v, list) else dict(v)) for k, v in stats.data.items() if isinstance(v, (list, dict))}


# ── HTTP ──

async def handle_get(request: Any) -> Any:
    """GET /api/v2/models/series?range=24h — for any signed-in person; see the module's notes on who sees what."""
    from aiohttp import web
    from gateway import agent_chat, dashboard_api
    from gateway.auth import rbac
    rng = request.query.get("range", "24h")
    if rng not in RANGES:
        return web.json_response({"error": "bad range"}, status=400)
    user = dashboard_api._user(request)
    admin = rbac.is_admin(user, "models")
    only = None if admin else set(await dashboard_api._visible_agents(request, user["username"]))
    key = (rng, "admin" if admin else tuple(sorted(only)))
    cache = request.app.setdefault("model_series_cache", {})
    ttl = min(60.0, max(MIN_TTL, RANGES[rng][1] / 2))     # "now" (state, GPU) is never more than a minute old
    hit = cache.get(key)
    mono = time.monotonic()
    if hit and mono - hit[0] < ttl:
        return web.json_response(hit[1])
    app = request.app
    stats = app.get("model_stats")
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))

    def work() -> dict:
        # The rows name an agent by the name people know it by (its display name: "Finn"), the definitions by its own
        # ("greg"): the windows, who may see which agent, and the test agents are matched by both.
        windows: Dict[str, int] = {}
        known: Dict[str, str] = {}
        test_agents: set = set()
        if runtime is not None:
            for name, definition in dashboard_api._local_definitions(runtime).items():
                try:
                    shown = str(runtime.load(name).get("display_name") or name)
                except Exception:
                    shown = name
                known[name] = shown
                if definition.get("role") == "test":
                    test_agents |= {name, shown}
                try:
                    windows[name] = windows[shown] = int(runtime.context_for(name, definition, ask=False) or 0)
                except Exception:
                    continue
        see = None if only is None else only | {known[n] for n in only if n in known}
        data = _snapshot(stats)
        try:
            from gateway import testing_ground
            history = testing_ground._store(app).history()
        except Exception:
            history = []
        runs = []                       # every run, a "skipped" one too: its checks may still have asked (11 Dec 11:31)
        for rec in history:
            t0 = rec.get("started_at")
            if isinstance(t0, (int, float)):
                runs.append((float(t0), max(float(t0), _local_iso(rec.get("ended")) or t0 + 60)))
        cost, deploys, tests = None, (), ()
        if admin:
            ledger = app.get("local_cost")
            if ledger is not None:
                from gateway import local_cost
                cost = (ledger.totals, str((ledger.settings or {}).get("currency") or ""), local_cost.day_of)
            try:
                from gateway import updates
                deploys = updates.read_history(200)
            except Exception:
                deploys = ()
            tests = history
        return build(data, rng, time.time(), only=see, windows=windows, admin=admin, cost=cost, deploys=deploys, tests=tests,
                     test_agents=test_agents, runs=runs)

    result = await asyncio.to_thread(work)
    if len(cache) > 64:
        cache.clear()
    cache[key] = (mono, result)
    return web.json_response(result)


def register(app: Any) -> None:
    app.router.add_get("/api/v2/models/series", handle_get)
