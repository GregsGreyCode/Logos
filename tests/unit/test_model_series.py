"""The Models dashboard's time series (gateway/model_series.py): buckets, the stat strip, and who may see what."""
import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import model_series as ms
from gateway import model_stats

NOW = 1_800_000_000 + 1234


def row(t, w="person", a="gary", **kw):
    return {"t": t, "w": w, "a": a, **kw}


def data(**kw):
    base = {"rows": [], "off": {}, "seen": {}, "loads": [], "gpu": [], "gpu_h": [], "gpu_m": [], "spans": [], "tok": [], "tok_h": []}
    base.update(kw)
    return base


def day_end(rng, now=NOW):
    step = ms.RANGES[rng][1]
    return (int(now // step) + 1) * step


def test_the_shape_and_the_step_of_each_range():
    for rng, (span, step, col) in ms.RANGES.items():
        out = ms.build(data(), rng, NOW)
        assert (out["step"], len(out["t"]), out["end"] - out["start"]) == (step, span // step, span)
        assert out["t"][0] == out["start"] and out["t"][-1] == out["end"] - step and out["end"] > NOW >= out["end"] - step
        assert out["req_cols"]["step"] == col and len(out["req_cols"]["t"]) >= span // col
    assert [len(ms.build(data(), r, NOW)["t"]) for r in ("1h", "24h", "7d", "30d")] == [60, 288, 168, 180]


def test_an_empty_stats_file_is_a_valid_empty_response():
    out = ms.build(data(), "24h", NOW)
    s = out["series"]
    assert sum(sum(v) for v in s["req"].values()) == 0 and sum(s["failed"]) == 0
    for k in ("first_p50", "first_p95", "wait_p95", "tps_p50", "busy_pct", "prompt_new", "gpu_used", "gpu_total", "gpu_temp"):
        assert s[k] == [None] * 288
    assert s["ctx"] == {} and out["bands"] == [] and out["events"] == [] and out["heat"] == [] and out["who"] == []
    assert out["tools"] == {"known": False, "top": []} and out["fails"] == {"total": 0, "reasons": [], "off": 0}
    r = out["stats"]["range"]
    assert (r["requests"], r["failed"], r["available"], r["first_p50"], r["gpu_used"]) == (0, 0, None, None, None)
    assert set(out["stats"]["prev"].values()) == {None}                        # nothing before: no "before" to compare with
    assert out["stats"]["now"] == {"state": None, "gpu_used": None, "gpu_total": None}
    assert len(out["stats"]["spark"]["requests"]) == 24
    assert ms.build({}, "1h", NOW)["range"] == "1h"                            # no saved data at all


def test_bucket_edges_and_nulls():
    out = ms.build(data(), "1h", NOW)
    start, end = out["start"], out["end"]
    rows = [row(start, f=1.0), row(start + 59.9, f=3.0), row(start + 60, f=7.0), row(start - 0.1, f=99.0), row(end, f=88.0)]
    out = ms.build(data(rows=rows), "1h", NOW)
    assert out["series"]["req"]["person"][:3] == [2, 1, 0]                     # [start, start+60) is the first point; start-0.1 and end are out
    assert out["series"]["first_p50"][:3] == [3.0, 7.0, None]      # nearest rank of 1 and 3
    assert out["series"]["first_p50"][-1] is None


def test_p50_and_p95_per_bucket_and_what_counts_as_the_first_word():
    out = ms.build(data(), "24h", NOW)
    t0 = out["start"] + 300 * 10
    rows = [row(t0 + i, f=float(i + 1), q=0.0, s=10, c=100) for i in range(20)]
    rows += [row(t0 + 30, "scheduled", f=500.0, q=0.0, s=10, c=100),           # nobody waits for a job
             row(t0 + 31, st="dropped", f=400.0),                             # nor a failed one
             row(t0 + 32, f=10.0, q=10.0)]                                    # the wait counts with the first word: 20
    out = ms.build(data(rows=rows), "24h", NOW)
    i = 10
    f = [float(k + 1) for k in range(20)] + [20.0]
    assert out["series"]["first_p50"][i] == ms.pct(f, 50) and out["series"]["first_p95"][i] == ms.pct(f, 95)
    assert out["series"]["wait_p95"][i] == 10.0 or out["series"]["wait_p95"][i] == 0.0
    assert out["series"]["req"]["scheduled"][i] == 1 and out["series"]["failed"][i] == 1


def test_write_speed_uses_replies_of_32_tokens_and_the_time_after_the_first_word():
    rows = [row(NOW - 100, f=2.0, s=12.0, c=100), row(NOW - 90, f=2.0, s=7.0, c=100), row(NOW - 80, f=1.0, s=3.0, c=31),
            row(NOW - 70, f=2.0, s=2.0, c=500)]                                 # too short; no time after the first word
    out = ms.build(data(rows=rows), "1h", NOW)
    assert out["stats"]["range"]["tps_p50"] == 20.0                           # 100/10 and 100/5: nearest-rank median
    assert sorted(x for x in out["series"]["tps_p50"] if x) == [10.0, 20.0]


def test_busy_percent_spreads_a_request_over_the_points_it_ran_in_and_is_capped():
    t = ms.build(data(), "1h", NOW)["start"] + 120
    out = ms.build(data(rows=[row(t, s=90.0)]), "1h", NOW)
    assert out["series"]["busy_pct"][:3] == [50.0, 100.0, None]                # ran from 30 s to 120 s of the hour's first two minutes
    out = ms.build(data(rows=[row(t, s=90.0), row(t, s=300.0, w="scheduled")]), "1h", NOW)
    assert out["series"]["busy_pct"][:2] == [100.0, 100.0]                     # two at once: capped


def test_req_cols_are_counted_in_coarser_columns():
    out = ms.build(data(), "24h", NOW)
    h = out["start"] - out["start"] % 3600 + 3600
    rows = [row(h + 10), row(h + 20, "speaker"), row(h + 3599, st="error"), row(h + 3600, "sub"), row(h + 3601, "scheduled", x=1)]
    c = ms.build(data(rows=rows), "24h", NOW)["req_cols"]
    i = c["t"].index(h)
    assert c["step"] == 3600 and c["t"][i + 1] == h + 3600
    assert (c["person"][i], c["speaker"][i], c["failed"][i]) == (2, 1, 1)
    assert (c["sub"][i + 1], c["scheduled"][i + 1], c["failed"][i + 1]) == (1, 1, 1)
    assert len(c["person"]) == len(c["t"]) == len(c["failed"])
    five = ms.build(data(rows=rows), "1h", NOW)["req_cols"]
    assert five["step"] == 300 and sum(five["person"]) + sum(five["speaker"]) + sum(five["sub"]) + sum(five["scheduled"]) <= 5
    assert ms.build(data(), "30d", NOW)["req_cols"]["step"] == 86400


def test_availability_from_the_spans_and_the_range_before():
    out = ms.build(data(), "24h", NOW)
    s, e = out["start"], out["end"]
    spans = [[s + 1000, s + 5000, "ready"], [s + 5000, s + 6000, "off"], [s + 6000, s + 7000, "game"], [s + 7000, s + 8000, "loading"],
             [s - 86400 + 100, s - 86400 + 1100, "ready"], [s - 86400 + 1100, s - 86400 + 1200, "off"]]
    out = ms.build(data(spans=spans), "24h", NOW)
    assert out["stats"]["range"]["available"] == 71.4                          # 2000 of 7000 s lost
    assert round(out["stats"]["prev"]["available"], 1) == 90.9                 # 100 of 1100
    assert [b[2] for b in out["bands"]] == ["off", "game", "loading"] and out["bands"][0][:2] == [s + 5000, s + 6000]
    assert out["stats"]["prev"]["requests"] == 0                               # data was kept for it: a real zero
    # old data with only the hourly sums
    h = __import__("datetime").datetime.fromtimestamp(s + 3600 * 3).strftime("%Y-%m-%dT%H")
    out = ms.build(data(seen={h: 3600.0}, off={h: {"off": 360.0}}), "24h", NOW)
    assert out["stats"]["range"]["available"] == 90.0


def test_the_state_now_comes_from_the_last_span_and_goes_stale():
    assert ms.build(data(spans=[[NOW - 100, NOW - 10, "game"]]), "1h", NOW)["stats"]["now"]["state"] == "game"
    assert ms.build(data(spans=[[NOW - 9000, NOW - 8000, "ready"]]), "1h", NOW)["stats"]["now"]["state"] is None


def test_previous_range_and_the_cache_and_failures():
    out = ms.build(data(), "7d", NOW)
    s = out["start"]
    rows = [row(s + 100, f=1.0), row(s + 200, st="model_off"), row(s + 300, x=1), row(s + 400, st="stopped"),
            row(s - 100, f=4.0), row(s - 200, st="error")]
    tok = [[s + 3600, 100, 300, 50], [s - 3600, 300, 100, 5]]
    out = ms.build(data(rows=rows, tok_h=tok), "7d", NOW)
    r, p = out["stats"]["range"], out["stats"]["prev"]
    # stopped is not a failure; refused while the model was off is neither a request nor a failure (Availability has it)
    assert (r["requests"], r["failed"], r["first_p50"], r["cache_pct"]) == (3, 1, 1.0, 75.0)
    assert (p["requests"], p["failed"], p["first_p50"], p["cache_pct"]) == (2, 1, 4.0, 25.0)
    assert out["fails"]["total"] == 1 and {x["reason"] for x in out["fails"]["reasons"]} == {"cut"} and out["fails"]["off"] == 1
    assert out["fails"]["reasons"][0]["label"]
    assert sum(out["series"]["req"]["person"]) == 3 and sum(out["req_cols"]["failed"]) == 1
    sp = out["stats"]["spark"]
    assert all(len(v) == 24 for v in sp.values()) and sum(x or 0 for x in sp["requests"]) == 3 and sp["failed"][0] == 1
    assert out["series"]["prompt_new"][1] == 100 and out["series"]["prompt_cached"][1] == 300 and out["series"]["completion"][1] == 50


def test_the_gpu_comes_from_the_source_of_each_range():
    o30 = ms.build(data(), "30d", NOW)
    s30 = o30["start"]
    s24 = ms.build(data(), "24h", NOW)["start"]
    gpu = [[s30 + 29 * 86400 + 100, 14.0, 16.0, 60, 200, 50, 2], [s30 + 29 * 86400 + 400, 10.0, 16.0, 70, 100, 30, 2]]
    gpu_h = [[s30 + 3600, 12.0, 15.0, 66, 150, 40, 12], [s30 + 20 * 86400, 8.0, 15.0, 55, 100, 20, 12]]
    gpu_m = [[NOW - 600, 5.0, 16.0, 44, 20, 5, 1]]
    d = data(gpu=gpu, gpu_h=gpu_h, gpu_m=gpu_m)
    s = ms.build(d, "30d", NOW)["series"]
    assert s["gpu_used"][0] == 12.0 and s["gpu_temp"][0] == 66 and s["gpu_w"][0] == 150 and s["gpu_util"][0] == 40
    assert s["gpu_total"][0] == 16.0                                             # the hourly rows have no total: the known one
    assert s["gpu_used"][174] == 12.0 and s["gpu_temp"][174] == 70 and s["gpu_w"][174] == 150     # the 5-minute points folded in
    assert s["gpu_used"][120] == 8.0 and s["gpu_used"][1] is None
    o24 = ms.build(d, "24h", NOW)["series"]
    assert [x for x in o24["gpu_used"] if x is not None] == [14.0, 10.0]        # 24 h: the 5-minute rows, not the hourly ones
    o1 = ms.build(d, "1h", NOW)
    assert [x for x in o1["series"]["gpu_used"] if x is not None] == [5.0]      # gpu_m only
    assert o1["stats"]["now"]["gpu_used"] == 5.0 and o1["stats"]["now"]["gpu_total"] == 16.0
    assert o1["stats"]["range"]["gpu_used"] == 5.0
    # 7 days: the five-minute rows averaged to the hour
    near = data(gpu=[[s24 + 100, 10.0, 16.0, 60, 100, 40, 1], [s24 + 400, 14.0, 16.0, 64, 200, 60, 1]])
    o7 = ms.build(near, "7d", NOW)["series"]
    assert [x for x in o7["gpu_used"] if x is not None] == [12.0] and [x for x in o7["gpu_temp"] if x] == [64] and [x for x in o7["gpu_w"] if x] == [150]


def test_30_day_gpu_uses_the_hourly_rows_and_the_five_minute_ones_together():
    start = ms.build(data(), "30d", NOW)["start"]
    t = start + 40 * 14400                                                       # one 4 h point
    out = ms.build(data(gpu=[[t + 10, 14.0, 16.0, 60, 200, 50, 1]], gpu_h=[[t + 3600, 10.0, 12.0, 70, 100, 30, 1]]), "30d", NOW)
    assert out["series"]["gpu_used"][40] == 12.0 and out["series"]["gpu_temp"][40] == 70


def test_the_window_fill_per_agent_and_only_visible_ones():
    out = ms.build(data(), "1h", NOW)
    t = out["start"] + 130
    rows = [row(t, p=50000), row(t + 1, p=90000), row(t + 2, "sub", p=118000), row(t + 3, a="secretagent", p=118000),
            row(t + 120, p=20000), row(t + 4, a="a2", p=1000)]
    win = {"gary": 100000, "secretagent": 100000, "a2": 0}
    for only, names in ((None, {"gary", "secretagent"}), ({"gary"}, {"gary"})):
        out = ms.build(data(rows=rows), "1h", NOW, only=only, windows=win, admin=only is None)
        assert set(out["series"]["ctx"]) == names
        assert out["series"]["ctx"]["gary"][2] == 90.0 and out["series"]["ctx"]["gary"][4] == 20.0               # a sub-agent's prompt is its own
    # no window known: no series
    assert ms.build(data(rows=rows), "1h", NOW)["series"]["ctx"] == {}
    # five visible agents: the fourth is named, the rest one line, the largest of them
    many = [row(t + i, a=f"agent{i}", p=1000 * (i + 1)) for i in range(6)] + [row(t + 50, a="agent5", p=6000)]
    out = ms.build(data(rows=many), "1h", NOW, windows={f"agent{i}": 10000 for i in range(6)})
    c = out["series"]["ctx"]
    assert len(c) == 5 and ms.OTHER in c and max(v for v in c[ms.OTHER] if v) == 50.0


SECRETS = ("secretagent", "Deploy", "tonight", "currency")


def test_a_person_who_is_not_an_admin_never_sees_other_agents_cost_deploys_or_test_nights():
    out = ms.build(data(), "24h", NOW)
    t = out["start"] + 10000
    rows = [row(t, a="gary", s=10.0, p=1000, tb=["terminal"]), row(t + 1, a="secretagent", s=30.0, p=2000), row(t + 2, a="secretagent", s=5.0),
            row(t + 3, a="gary", s=2.0)]
    deploys = [{"state": "done", "finished": "2026-12-01T00:00:00Z", "after": "abcdef1234"}]
    stamp = ms._iso("2026-12-01T00:00:00Z")
    far = ms.build(data(), "24h", stamp + 3000)
    tests = [{"started_at": far["start"] + 100, "ended": "", "outcome": "ran", "verdict": {"summary": "tonight"}}]
    cost = (lambda dates: {"requests": len(dates)}, "GBP", lambda ts: "2026-12-01")
    d = data(rows=[dict(r, t=r["t"] - out["start"] + far["start"] + 10000) for r in rows], loads=[{"t": far["start"] + 50, "m": "model-a", "s": 40}])
    adm = ms.build(d, "24h", stamp + 3000, admin=True, only=None, windows={"gary": 100000, "secretagent": 100000},
                   cost=cost, deploys=deploys, tests=tests)
    assert {e["k"] for e in adm["events"]} == {"load", "deploy", "test"} and "cost" in adm
    assert any(b[2] == "test" for b in adm["bands"]) and {w["agent"] for w in adm["who"]} == {"gary", "secretagent"}
    usr = ms.build(d, "24h", stamp + 3000, admin=False, only={"gary"}, windows={"gary": 100000, "secretagent": 100000},
                   cost=cost, deploys=deploys, tests=tests)
    text = json.dumps(usr)
    assert "secretagent" not in text and "cost" not in usr and "abcdef1" not in text
    assert {e["k"] for e in usr["events"]} == {"load"} and not any(b[2] == "test" for b in usr["bands"])
    assert usr["who"] == [{"agent": "gary", "requests": 2, "busy_s": 12.0}, {"agent": "Other agents", "other": True, "requests": 2, "busy_s": 35.0}]
    assert usr["stats"]["range"]["requests"] == 4                              # the totals count everyone
    assert usr["tools"]["top"] == [{"tool": "terminal", "used": 1, "failed": 0}]
    assert [s for s in usr["series"]["ctx"]] == ["gary"]


def test_heat_for_a_week_and_a_month_only_and_tools_and_failure_words():
    out = ms.build(data(), "7d", NOW)
    t = out["start"] + 3 * 86400
    rows = [row(t, q=2.0), row(t + 10, q=4.0), row(t + 20, st="error", q=9.0), row(t + 30, tb=["web", "web"], tf=["web"]), row(t + 40, st="model_busy")]
    d = data(rows=rows)
    heat = ms.build(d, "7d", NOW)["heat"]
    assert len(heat) == 1 and heat[0][2] == 3 and heat[0][3] == 2.0 and len(heat[0][0]) == 10
    assert ms.build(d, "24h", NOW)["heat"] == [] and ms.build(d, "30d", NOW)["heat"] != []
    o = ms.build(d, "7d", NOW)
    assert o["tools"] == {"known": True, "top": [{"tool": "web", "used": 2, "failed": 1}]}
    assert {x["reason"]: x["label"] for x in o["fails"]["reasons"]}["model_busy"] == "the model was busy or being tested"


def test_loads_are_events_and_the_test_night_is_a_band():
    out = ms.build(data(), "24h", NOW)
    s = out["start"]
    d = data(loads=[{"t": s + 100, "m": "model-a", "s": 45}, {"t": s - 5, "m": "model-b", "s": 0}])
    ev = ms.build(d, "24h", NOW)["events"]
    assert ev == [{"t": s + 100, "k": "load", "label": "model-a loaded in 45 s"}]
    tests = [{"started_at": s + 1000, "ended": "", "outcome": "ran"}, {"started_at": s + 5000, "outcome": "skipped"}]
    o = ms.build(d, "24h", NOW, tests=tests)
    assert [b for b in o["bands"] if b[2] == "test"] == [[s + 1000, s + 1060, "test"]]
    assert [e["k"] for e in o["events"]] == ["load", "test"]


def test_the_endpoint_answers_for_each_person_and_keeps_an_answer_for_a_while(tmp_path, monkeypatch):
    from gateway import dashboard_api
    import time
    stats = model_stats.Stats(tmp_path / "s.json")
    stats.data["rows"] = [row(time.time() - 100, a="gary", s=3.0), row(time.time() - 90, a="secretagent", s=3.0)]
    seen = {"calls": 0}

    async def visible(request, username):
        seen["calls"] += 1
        return {"gary": {}}
    monkeypatch.setattr(dashboard_api, "_visible_agents", visible)

    @web.middleware
    async def as_user(request, handler):
        request["current_user"] = {"username": request.headers.get("X-U", "gary"), "role": request.headers.get("X-Role", "user")}
        return await handler(request)

    async def go():
        app = web.Application(middlewares=[as_user])
        app["model_stats"] = stats
        ms.register(app)
        async with TestClient(TestServer(app)) as c:
            user = await (await c.get("/api/v2/models/series?range=1h")).json()
            admin = await (await c.get("/api/v2/models/series?range=1h", headers={"X-Role": "admin"})).json()
            bad = await c.get("/api/v2/models/series?range=2h")
            again = await c.get("/api/v2/models/series?range=1h")
            return user, admin, bad.status, await again.json()
    user, admin, bad, again = asyncio.run(go())
    assert bad == 400 and "secretagent" not in json.dumps(user) and "secretagent" in json.dumps(admin)
    assert again == user and user["stats"]["range"]["requests"] == 2


def test_a_rate_is_zero_when_the_model_was_there_and_idle_and_null_only_while_it_was_away():
    start = ms.build(data(), "1h", NOW)["start"]
    spans = [[start, start + 1800, "ready"], [start + 1800, start + 2400, "off"], [start + 2400, start + 3600, "ready"]]
    out = ms.build(data(spans=spans, tok=[[start + 60, 100, 300, 50, 0][:4]]), "1h", NOW)
    s = out["series"]
    assert s["busy_pct"][0] == 0.0 and s["prompt_new"][0] == 0 and s["completion"][5] == 0        # idle, but there
    assert s["prompt_new"][1] == 100                                                                  # a counted one stays
    assert s["busy_pct"][35] is None and s["prompt_cached"][35] is None                              # off: no data
    assert s["busy_pct"][50] == 0.0


def _hour(t):
    return __import__("datetime").datetime.fromtimestamp(t).strftime("%Y-%m-%dT%H")


def _hour_start(t):
    return __import__("datetime").datetime.fromtimestamp(t).replace(minute=0, second=0, microsecond=0).timestamp()


def test_availability_counts_the_hourly_sums_before_the_spans_began():
    # The spans only started a few hours ago; the days before are in the hourly sums. A week must count both,
    # not just the few hours of spans (that read "Ready 100% of the last 7 days" after 3 nights off).
    out = ms.build(data(), "7d", NOW)
    s = out["start"]
    cut = _hour_start(NOW - 4 * 3600)
    seen, off = {}, {}
    for i in range(48):                                       # two days of hourly sums, 6 h of them off
        t = s + 3600 * (i + 2)
        seen[_hour(t)] = 3600.0
        if 20 <= i < 26:
            off[_hour(t)] = {"off": 3600.0}
    spans = [[cut + 60, NOW, "ready"]]
    out = ms.build(data(spans=spans, seen=seen, off=off), "7d", NOW)
    r = out["stats"]["range"]
    watched = 48 * 3600 + (NOW - cut - 60)
    assert r["watched"] == round(watched)
    assert r["available"] == round(100 * (1 - 6 * 3600 / watched), 1)
    # those six hours are one "off" band, the spans add none (all ready)
    assert out["bands"] == [[s + 3600 * 22, s + 3600 * 28, "off"]]


def test_the_hourly_sums_never_double_count_the_hours_the_spans_cover():
    out = ms.build(data(), "24h", NOW)
    cut = _hour_start(NOW - 3 * 3600)
    h = _hour(cut + 10)                                        # the hourly sum of the hour the spans begin in
    spans = [[cut + 600, NOW, "ready"]]
    out = ms.build(data(spans=spans, seen={h: 3600.0}, off={h: {"off": 3600.0}}), "24h", NOW)
    assert out["stats"]["range"]["available"] == 100.0        # that hour is the spans' to tell, not the sums'
    assert out["bands"] == []


def test_watched_is_none_with_nothing_on_record_and_a_half_off_hour_is_no_band():
    out = ms.build(data(), "7d", NOW)
    assert out["stats"]["range"]["watched"] is None
    s = out["start"]
    h = _hour(s + 7200)
    out = ms.build(data(seen={h: 3600.0}, off={h: {"off": 1700.0}}), "7d", NOW)
    assert out["bands"] == [] and out["stats"]["range"]["watched"] == 3600


def unnamed(t, **kw):
    return {"t": t, "w": "person", **kw}


def test_tests_and_benchmarks_stay_out_of_the_household_figures():
    s = ms.build(data(), "24h", NOW)["start"]
    rows = [row(s + 100, a="Finn", q=1, f=1, s=10, c=100),
            row(s + 200, w="test", a="Benchmark agent", q=0, f=0.2, s=5, c=400),     # kept apart since the split
            row(s + 300, a="Benchmark agent", q=0, f=0.2, s=5, c=400),               # older: a test agent stored as "person"
            unnamed(s + 400, q=0, f=0.1, s=5, c=400),                                # older: no name, during a test run
            unnamed(s + 9000, q=2, f=2, s=20, c=100)]                                 # no name, no test running: the household's
    d = data(rows=rows, split={"tests": s + 1000})
    out = ms.build(d, "24h", NOW, test_agents={"bench", "Benchmark agent"}, runs=[(s + 350, s + 450)])
    r = out["stats"]["range"]
    assert r["requests"] == 2 and r["first_p50"] == ms._med([2.0, 4.0])      # Finn's 2 s and the unnamed 4 s only
    assert sum(out["series"]["req"]["test"]) == 3 and sum(out["series"]["req"]["person"]) == 2
    assert out["who"][-1] == {"agent": ms.TESTS, "test": True, "requests": 3, "busy_s": 15.0}
    busy_s = sum(v or 0 for v in out["series"]["busy_pct"]) * out["step"] / 100
    assert abs(busy_s - 45.0) < 1                                         # 10 + 20 the household's, 15 the tests': the model was busy
    # a later row with no name during a run stays the household's: the guard already said whose it was
    late = data(rows=[unnamed(s + 1500, q=0, f=1, s=1)], split={"tests": s + 1000})
    assert ms.build(late, "24h", NOW, runs=[(s + 1400, s + 1600)])["stats"]["range"]["requests"] == 1


def test_a_person_who_is_not_an_admin_sees_no_tests_and_the_test_column_is_zero():
    s = ms.build(data(), "24h", NOW)["start"]
    d = data(rows=[row(s + 100, a="Finn", s=10), row(s + 200, w="test", a="Benchmark agent", s=5)])
    out = ms.build(d, "24h", NOW, only={"Finn"}, admin=False)
    assert [w["agent"] for w in out["who"]] == ["Finn"] and sum(out["series"]["req"]["test"]) == 0
    assert sum(out["req_cols"]["test"]) == 0


def test_the_window_fill_matches_an_agent_by_the_name_the_rows_carry():
    s = ms.build(data(), "24h", NOW)["start"]
    d = data(rows=[row(s + 100, a="Finn", p=50000, s=10)])
    out = ms.build(d, "24h", NOW, windows={"greg": 100000, "Finn": 100000})
    assert out["series"]["ctx"]["Finn"][0] == 50.0
