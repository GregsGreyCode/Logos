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


def test_with_nothing_to_compare_a_fix_is_not_called_fine():
    """A fix that acts on every request, with no before and after, has nothing to be set against: not "fine"."""
    alone = mi.judge_use({"id": "s", "does": "sampling", "on": True}, counts(200, err=1), counts(200, err=1))
    assert alone["verdict"] == "watch" and "nothing to compare" in alone["line"]
    assert mi.VERDICT_WORDS["keep"] not in alone["line"]


def test_the_loop_watch_is_judged_by_what_follows_a_cut_not_by_its_cuts():
    """The guard records the loop watch as acting only when it cuts, and a cut is logged as an error: compared with
    the other requests it would always look worse. It is judged by what follows its cuts instead."""
    loop = {"id": "guard-loop-watch", "does": "loop_watch", "on": True}
    good = mi.judge_use(loop, counts(40, err=40, cut=40, cut_ok=30, cut_again=4), counts(1000, err=50, cut=40))
    assert good["verdict"] == "keep", good
    bad = mi.judge_use(loop, counts(40, err=40, cut=40, cut_ok=5, cut_again=20), counts(1000, err=50, cut=40))
    assert bad["verdict"] == "doubtful" and "another" in bad["line"]
    # before and after: its own cuts, and requests whose caller went away, are not errors it caused
    since = mi.judge_use(loop, counts(40, err=40, cut=40, cut_ok=30, cut_again=4), counts(1000, err=50, cut=40),
                         counts(500, err=5), counts(500, err=45, cut=30, drop=10))
    assert since["verdict"] == "keep", since


def test_a_loop_watch_counted_from_the_guards_log_is_not_doubtful_in_use(on, tmp_path):
    """From the guard's own lines: 40 loop cuts, each followed by a good reply, among many good requests."""
    stats = ms.Stats(tmp_path / "stats.json")
    t0 = time.time() - 6 * 3600
    lines = []
    for i in range(40):
        lines.append(line(t0 + i * 300, fixes=["guard-loop-watch"], status="loop_cut", cut=True, agent=f"a{i}"))
        lines.append(line(t0 + i * 300 + 20, agent=f"a{i}"))
        lines.append(line(t0 + i * 300 + 60, agent=f"b{i}", status="dropped"))
    stats.feed(lines)
    judged = mi.usage_view(mp.load(), stats.fix_usage(7))
    lw = judged["qwen3.6"]["guard-loop-watch"]
    assert lw["uses"] == 40 and lw["verdict"] == "keep", lw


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
    doubt = {"verdict": "doubtful"}
    with pytest.raises(ValueError, match="doubtful"):
        mi.reprove("qwen3.6", "guard-presence-penalty", "gary", profiles, CUR, [], tmp_path / "mi", use={"verdict": "keep"})
    off = [{**pr, "fixes": [{**f, "on": False} for f in pr["fixes"]]} for pr in profiles]
    with pytest.raises(ValueError, match="off"):
        mi.reprove("qwen3.6", "guard-presence-penalty", "gary", off, CUR, [], tmp_path / "mi", use=doubt)
    p = mi.reprove("qwen3.6", "guard-presence-penalty", "gary", profiles, CUR, [], tmp_path / "mi", use=doubt)
    rows = mi.load_proposals(tmp_path / "mi")
    assert p["state"] == "approved" and mi.due(rows)[0]["id"] == p["id"]
    assert json.dumps(mi.in_force(profiles, rows)) == before
    assert mi.version(p, True)["on"] is True and mi.version(p, False)["on"] is False
    with pytest.raises(ValueError):
        mi.reprove("qwen3.6", "guard-presence-penalty", "gary", profiles, CUR, [], tmp_path / "mi", use=doubt)
    with pytest.raises(KeyError):
        mi.reprove("qwen3.6", "nope", "gary", profiles, CUR, [], tmp_path / "mi", use=doubt)


def test_proving_again_runs_on_a_model_the_fix_is_for():
    """A fix scoped to some models is proven again on one of those, and its version for the test keeps that scope."""
    other = "qwen/qwen3.6-27b-dense"
    profiles = mp.load()
    q = next(p for p in profiles if p["id"] == "qwen3.6")
    f = next(x for x in q["fixes"] if x.get("does"))
    scoped = [{**pr, "fixes": [{**x, "models": [other]} if x is f else x for x in pr["fixes"]]} if pr is q else pr for pr in profiles]
    from gateway import model_profiles
    if (model_profiles.profile_for(other, profiles) or {}).get("id") != "qwen3.6":
        pytest.skip("the made-up second model is not of the qwen3.6 profile")
    assert mi.reprove_model(f | {"models": [other]}, "qwen3.6", scoped, CUR, [other]) == other
    assert mi.reprove_model(f | {"models": [other]}, "qwen3.6", scoped, CUR, []) == ""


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
    use = {"v": {}}

    class Stats:                                      # real use as the dashboard counts it (made-up figures)
        def fix_usage(self, days=7, now=None, by_day=False):
            return {} if by_day else use["v"]

        def fixes_acted(self, days=7, now=None):
            return {}
    app = web.Application(middlewares=[as_user])
    app["model_fixes_path"] = tmp_path / "model-fixes.json"
    app["model_guard_profiles_dir"] = tmp_path / "guard"
    app["testing_ground_store"] = tg.Store(tmp_path / "logos")
    app["model_improvement_path"] = tmp_path / "mi.json"
    app["model_improvement_dir"] = tmp_path / "mi"
    app["model_stats"] = Stats()
    mp.register(app)
    mi.register(app)
    url = "/api/v2/models/profiles/qwen3.6/fixes/guard-loop-watch/reprove"

    def lw_of(v):
        q = next(p for p in v["profiles"] if p["id"] == "qwen3.6")
        return next(f for f in q["fixes"] if f["id"] == "guard-loop-watch")

    async def flow():
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            assert (await c.post(url, json={}, headers=h)).status == 409
            v = await (await c.get("/api/v2/models/profiles")).json()
            assert not any("use" in f or "proof" in f for p in v["profiles"] for f in p["fixes"])          # off: nothing shows
            await c.put("/api/v2/models/improvement", json={"on": True}, headers=h)
            assert lw_of(await (await c.get("/api/v2/models/profiles")).json())["can_reprove"] is False      # not doubtful
            assert (await c.post(url, json={}, headers=h)).status == 400
            use["v"] = {CUR: {"_all": counts(400, err=40, cut=40), "guard-loop-watch": counts(40, err=40, cut=40, cut_again=20, cut_ok=4)}}
            lw = lw_of(await (await c.get("/api/v2/models/profiles")).json())
            assert lw["use"]["verdict"] == "doubtful" and lw["can_reprove"] is True
            r = await c.post(url, json={}, headers=h)
            assert r.status == 200
            lw = lw_of(await r.json())
            assert lw["proof"]["verdict"] == "due" and lw["on"] is True and lw["can_reprove"] is False
            assert (await c.post(url, json={}, headers=h)).status == 400                                     # once
            # after a first pair (not settled yet) the button stays away, as the server would refuse it
            mi.update_proposals(lambda rows: rows[0].setdefault("proof", {}).update(
                pairs=[{"with": {"rate": 0.9}, "without": {"rate": 0.8}}], last={"verdict": "more", "why": "not enough yet"}), tmp_path / "mi")
            lw = lw_of(await (await c.get("/api/v2/models/profiles")).json())
            assert lw["proof"]["verdict"] == "more" and lw["can_reprove"] is False
            assert (await c.post(url, json={}, headers=h)).status == 400
            # switched off: no Prove again, and the server says why
            mi.update_proposals(lambda rows: rows.clear(), tmp_path / "mi")
            r = await c.put("/api/v2/models/profiles/qwen3.6/fixes/guard-loop-watch", json={"on": False}, headers=h)
            assert r.status == 200 and lw_of(await r.json())["can_reprove"] is False
            r = await c.post(url, json={}, headers=h)
            assert r.status == 400 and "off" in (await r.json())["error"]
            assert (await c.post("/api/v2/models/profiles/qwen3.6/fixes/nope/reprove", json={}, headers=h)).status == 404
    asyncio.run(flow())
