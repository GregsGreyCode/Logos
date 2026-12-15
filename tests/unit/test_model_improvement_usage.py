"""Model improvement, stage 2 (15 Dec, gateway/model_improvement.py, gateway/model_stats.py): how the fixes in use do in
real use, from the guard's log, in counts only; a judgement per fix (keep, watch, doubtful) that is never acted on by
itself; a fix proven again on a test night only when the owner asks. With the feature off nothing is counted or shown.
Made-up data only."""
import json
import time

import pytest

from gateway import model_improvement as mi
from gateway import model_profiles as mp
from gateway import model_stats as ms

CUR = "qwen/qwen3.6-35b-a3b"
SECRET = "PRIVATE-HOUSEHOLD-CANARY"


def line(at, **kw):
    rec = {"event": "chat", "m": CUR, "status": 200, "seconds": 4.0, "who": "person", "agent": "gary-" + SECRET, **kw}
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(at)) + f".{int(at * 1000) % 1000:03d}000000Z " + json.dumps(rec)


@pytest.fixture
def on(tmp_path, monkeypatch):
    monkeypatch.setenv("LOGOS_MODEL_IMPROVEMENT", str(tmp_path / "s.json"))
    monkeypatch.setenv("LOGOS_MODEL_IMPROVEMENT_DIR", str(tmp_path / "mi"))
    mi.save_settings({"on": True, "backend": "claude-code"})
    return tmp_path


def feed(stats, t0):
    """A healed call that then ran, one that came back failed, a loop cut followed by a good reply, a person writing
    again soon after an answer: arguments and replies in the lines where the guard might one day put them."""
    lines = [
        line(t0, fixes=["guard-heal-tool-calls"], healed=1, calls=1, args=SECRET, reply=SECRET),
        line(t0 + 5, tools_back=["memory_" + SECRET], calls=0, reply=SECRET),                      # the healed call ran
        line(t0 + 30, who="person", reply=SECRET),                                                  # asked again within 2 min
        line(t0 + 400, fixes=["guard-heal-tool-calls"], healed=1, calls=1),
        line(t0 + 405, tools_back=["x"], tools_failed=["x"], calls=1),                             # this one failed
        line(t0 + 900, fixes=["guard-loop-watch"], status="loop_cut", cut=True),
        line(t0 + 960),                                                                             # a good reply after it
    ]
    stats.feed(lines)


def test_real_use_is_counted_per_fix_in_counts_only(on, tmp_path):
    stats = ms.Stats(tmp_path / "stats.json")
    t0 = time.time() - 3600
    feed(stats, t0)
    use = stats.fix_usage(7)[CUR]
    heal, loop, everyone = use["guard-heal-tool-calls"], use["guard-loop-watch"], use["_all"]
    assert heal["n"] == 2 and heal["heal_ok"] == 1 and heal["heal_bad"] == 1
    assert loop["n"] == 1 and loop["cut"] == 1 and loop["cut_ok"] == 1 and loop["err"] == 1
    assert everyone["n"] == 7 and everyone["again"] == 1
    assert SECRET not in json.dumps(stats.data.get("fix_use"))


def test_nothing_is_counted_with_the_feature_off(tmp_path, monkeypatch):
    monkeypatch.setenv("LOGOS_MODEL_IMPROVEMENT", str(tmp_path / "none.json"))
    stats = ms.Stats(tmp_path / "stats.json")
    feed(stats, time.time() - 3600)
    assert stats.fix_usage(7) == {} and stats.fixes_acted(7)[CUR]["guard-heal-tool-calls"] == 2


def test_the_test_requests_are_not_real_use(on, tmp_path):
    stats = ms.Stats(tmp_path / "stats.json")
    stats.feed([line(time.time() - 60, who="test", fixes=["guard-heal-tool-calls"], healed=1)])
    assert stats.fix_usage(7) == {}


def test_the_reviewer_sees_counts_and_verdicts_only(on, tmp_path):
    stats = ms.Stats(tmp_path / "stats.json")
    feed(stats, time.time() - 3600)
    profiles = mp.load()
    judged = mi.usage_view(profiles, stats.fix_usage(7))
    got = mi.usage_bundle(stats.fix_usage(7), profiles, judged)
    assert got and SECRET not in json.dumps(got)
    for fixes in got.values():
        for row in fixes.values():
            assert set(row) <= set(mi.USE_KEYS) | {"verdict"}
            assert all(isinstance(v, (int, float)) for k, v in row.items() if k != "verdict")


def counts(n, err=0, answers=0, again=0, **kw):
    return {"n": n, "err": err, "answers": answers, "again": again, **kw}


def test_judgements():
    heal = {"id": "h", "does": "heal_tool_calls", "on": True}
    assert mi.judge_use(heal, counts(5), counts(100))["verdict"] == "watch"
    assert mi.judge_use(heal, counts(40, heal_ok=30, heal_bad=5), counts(400, err=8))["verdict"] == "keep"
    bad = mi.judge_use(heal, counts(40, heal_ok=4, heal_bad=20), counts(400))
    assert bad["verdict"] == "doubtful" and "healed calls" in bad["line"] and "prove it again" in bad["suggest"]
    worse = mi.judge_use({"id": "s", "does": "sampling", "on": True}, counts(100, err=20), counts(400, err=26))
    assert worse["verdict"] == "doubtful" and "more errors" in worse["line"]
    again = mi.judge_use({"id": "s", "does": "sampling", "on": True}, counts(100, answers=60, again=20), counts(400, answers=260, again=20))
    assert again["verdict"] == "doubtful" and "asked again" in again["line"]
    loop = mi.judge_use({"id": "l", "does": "loop_watch", "on": True}, counts(40, cut_again=6, cut_ok=2), counts(400))
    assert loop["verdict"] == "doubtful"
    since = mi.judge_use({"id": "s", "does": "sampling", "on": True}, counts(40), counts(40), counts(100, err=2), counts(100, err=12))
    assert since["verdict"] == "doubtful" and "since it was switched on" in since["line"]


def test_the_periodic_summary_is_weekly_or_when_a_fix_is_newly_judged(on, tmp_path):
    stats = ms.Stats(tmp_path / "stats.json")
    t0 = time.time() - 3600
    stats.feed([line(t0 + i, fixes=["guard-presence-penalty"]) for i in range(40)])
    first = mi.usage_tick(stats, tmp_path / "mi")
    assert first and "qwen3.6" in first["judged"]
    assert mi.usage_tick(stats, tmp_path / "mi") is None                   # nothing new, not a week yet
    assert mi.usage_tick(stats, tmp_path / "mi", now=time.time() + 8 * 86400) is not None
    assert "usage summary" in (tmp_path / "mi" / "review.log").read_text()


def test_proving_again_changes_nothing_in_force(on, tmp_path):
    profiles = mp.load()
    before = json.dumps(mi.in_force(profiles, []))
    p = mi.reprove("qwen3.6", "guard-presence-penalty", "gary", profiles, CUR, [], tmp_path / "mi")
    rows = mi.load_proposals(tmp_path / "mi")
    assert p["state"] == "approved" and mi.due(rows)[0]["id"] == p["id"]
    assert json.dumps(mi.in_force(profiles, rows)) == before
    assert mi.version(p, True)["on"] is True and mi.version(p, False)["on"] is False
    with pytest.raises(ValueError):
        mi.reprove("qwen3.6", "guard-presence-penalty", "gary", profiles, CUR, [], tmp_path / "mi")
    with pytest.raises(KeyError):
        mi.reprove("qwen3.6", "nope", "gary", profiles, CUR, [], tmp_path / "mi")


def test_prove_again_is_for_whoever_manages_the_models_and_only_while_on(tmp_path, monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api, testing_ground as tg

    class Db:
        def get_user_by_id(self, uid):
            return {"username": uid}
    monkeypatch.setattr(dashboard_api, "auth_db", Db())
    monkeypatch.setattr(tg, "_definitions", lambda app: {"gary": {"model": {"default": CUR}}})

    @web.middleware
    async def as_user(request, handler):
        request["current_user"] = {"sub": "gary", "role": "admin"}
        return await handler(request)
    app = web.Application(middlewares=[as_user])
    app["model_fixes_path"] = tmp_path / "model-fixes.json"
    app["model_guard_profiles_dir"] = tmp_path / "guard"
    app["testing_ground_store"] = tg.Store(tmp_path / "logos")
    app["model_improvement_path"] = tmp_path / "mi.json"
    app["model_improvement_dir"] = tmp_path / "mi"
    mp.register(app)
    mi.register(app)
    url = "/api/v2/models/profiles/qwen3.6/fixes/guard-loop-watch/reprove"

    async def flow():
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            assert (await c.post(url, json={}, headers=h)).status == 409
            v = await (await c.get("/api/v2/models/profiles")).json()
            assert not any("use" in f or "proof" in f for p in v["profiles"] for f in p["fixes"])          # off: nothing shows
            await c.put("/api/v2/models/improvement", json={"on": True}, headers=h)
            r = await c.post(url, json={}, headers=h)
            assert r.status == 200
            q = next(p for p in (await r.json())["profiles"] if p["id"] == "qwen3.6")
            lw = next(f for f in q["fixes"] if f["id"] == "guard-loop-watch")
            assert lw["proof"]["verdict"] == "due" and lw["on"] is True
            assert (await c.post(url, json={}, headers=h)).status == 400                                     # once
            assert (await c.post("/api/v2/models/profiles/qwen3.6/fixes/nope/reprove", json={}, headers=h)).status == 404
    asyncio.run(flow())
