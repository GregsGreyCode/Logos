"""The Activity dashboard's history (gateway/activity_history.py): finished days kept per agent, 90 days, owner-only,
times, kinds, outcomes and counts only; and the AI computer's day numbers (off minutes, waiting for the model)."""
import asyncio
import json
import os
import stat
import time

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import activity_history as ah, run_timeline
from tests.unit.test_run_timeline import NOW, SECRET, home, read  # noqa: F401  (home: the fixture)

DAY = 86400


def clock(t):
    return lambda: t[0]


def run(start, outcome="done", kind="chat", **kw):
    return {"start": start, "end": start + 10, "kind": kind, "job": "", "sid": "web-u-a-1", "source": "api_server",
            "who": "", "outcome": outcome, "why": "", "tools": 2, "used": ["calendar"], **kw}


def test_only_finished_days_are_kept_and_empty_ones_too(tmp_path):
    t = [NOW]
    h = ah.History(tmp_path, clock(t))
    assert h.days_to_read("alex") == ah.READ_DAYS                       # nothing kept yet: the first read goes far back
    built = {"runs": [run(NOW - 60), run(NOW - DAY), run(NOW - 3 * DAY, "failed")], "checks": {ah.day_of(NOW - DAY): 12}}
    h.store("alex", built, {"job1": {"name": "consolidate"}}, read_days=5)
    d = h.load("alex")
    today = ah.day_of(NOW)
    assert today not in d["days"]                                       # today is read fresh every time
    assert d["through"] == ah.day_minus(today, 1)
    assert sorted(d["days"]) == [ah.day_minus(today, n) for n in (4, 3, 2, 1)]
    assert d["days"][ah.day_minus(today, 2)] == {"runs": [], "checks": 0}  # a quiet day is known to be quiet
    assert d["days"][ah.day_minus(today, 1)]["checks"] == 12
    assert d["jobs"] == {"job1": "consolidate"}
    assert h.days_to_read("alex") == 2                                  # up to date: today and yesterday
    t[0] += 5 * DAY
    assert h.days_to_read("alex") == 6                                  # after a gap: the days since


def test_a_kept_day_is_not_replaced_by_a_later_read(tmp_path):
    t = [NOW]
    h = ah.History(tmp_path, clock(t))
    h.store("alex", {"runs": [run(NOW - 3 * DAY)]}, {}, read_days=5)
    t[0] += DAY                                                         # hermes forgot that session since
    h.store("alex", {"runs": []}, {}, read_days=5)
    runs, _checks, _jobs = h.past("alex", ah.day_minus(ah.day_of(t[0]), 10))
    assert len(runs) == 1


def test_yesterday_is_read_again_until_it_is_over(tmp_path):
    t = [NOW]
    h = ah.History(tmp_path, clock(t))
    h.store("alex", {"runs": [run(NOW - DAY, "queued")]}, {}, read_days=2)
    h.store("alex", {"runs": [run(NOW - DAY, "done")]}, {}, read_days=2)
    runs, _c, _j = h.past("alex", ah.day_minus(ah.day_of(NOW), 3))
    assert [r["outcome"] for r in runs] == ["done"]


def test_ninety_days_are_kept(tmp_path):
    t = [NOW]
    h = ah.History(tmp_path, clock(t))
    h.store("alex", {"runs": [run(NOW - n * DAY) for n in range(1, 60)]}, {}, read_days=60)
    t[0] += 45 * DAY
    h.store("alex", {"runs": []}, {}, read_days=2)
    days = h.load("alex")["days"]
    assert len(days) <= ah.KEEP_DAYS
    assert min(days) == ah.day_minus(ah.day_of(t[0]), ah.KEEP_DAYS - 1)


def test_the_files_are_owner_only_and_hold_no_content(tmp_path, home):  # noqa: F811
    raw, _ = read(home)
    built = run_timeline.build(raw, NOW)
    for r in built["runs"]:
        r["note"] = SECRET                                              # a key the reader might add one day: not kept
    t = [NOW + DAY]                                                     # the day read is over
    h = ah.History(tmp_path, clock(t))
    h.store("household", built, raw["jobs"], read_days=3)
    h.note_model(True, {"served": 3, "queued": 1, "wait_avg_s": 2.0, "wait_max_s": 5.0})
    path = tmp_path / ah.FOLDER / "household.json"
    text = path.read_text()
    assert SECRET not in text and "note" not in text
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(path.parent / "model.json").st_mode) == 0o600
    kept = h.past("household", "2000-01-01")[0]
    assert kept and all(set(r) <= set(ah.RUN_KEYS) for r in kept)


def test_a_bad_agent_name_is_refused(tmp_path):
    h = ah.History(tmp_path)
    for bad in ("../x", "a/b", "model", ""):
        try:
            h.load(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_model_numbers_per_day(tmp_path):
    t = [NOW]
    h = ah.History(tmp_path, clock(t))
    h.note_model(False, {"served": 10, "queued": 2, "wait_avg_s": 1.0, "wait_max_s": 4.0})   # the first sample: a baseline
    t[0] += 300
    h.note_model(True, {"served": 14, "queued": 4, "wait_avg_s": 2.0, "wait_max_s": 9.0})
    t[0] += 300
    h.note_model(True, None)                                            # off, no guard answer
    t[0] += 300
    h.note_model(None, {"served": 2, "queued": 1, "wait_avg_s": 3.0, "wait_max_s": 3.0})    # the guard restarted
    row = h.model_days(ah.day_of(NOW))[ah.day_of(NOW)]
    assert row["off_min"] == 10.0
    assert row["served"] == 4 + 2 and row["waited"] == 2 + 1
    assert row["wait_s"] == (28 - 10) + 6
    assert row["wait_max"] == 9.0
    t[0] += 3 * 3600                                                    # a long silence counts at most two samples
    h.note_model(True, None)
    assert h.model_days(ah.day_of(NOW))[ah.day_of(NOW)]["off_min"] == 20.0


# ── the endpoint, with the history ──────────────────────────────────────────────

def test_endpoint_uses_kept_days_and_today_fresh(tmp_path, home, monkeypatch):  # noqa: F811
    from tests.unit import test_run_timeline as T
    from gateway import dashboard_api
    raw, _ = read(home)
    monkeypatch.setattr(dashboard_api, "auth_db", T.Db())
    monkeypatch.setattr(dashboard_api.agent_chat, "sync_definitions",
                        lambda rt, db: {n: dashboard_api.agent_chat.owners_of(d) for n, d in T.DEFS.items()})
    asked = []
    monkeypatch.setattr(run_timeline, "read", lambda rt, name, days: asked.append(days) or raw)
    monkeypatch.setattr(time, "time", lambda: NOW)
    h = ah.History(tmp_path, lambda: NOW)
    old = time.mktime(time.strptime(ah.day_minus(ah.day_of(NOW), 5), "%Y-%m-%d")) + 3600
    h.store("household", {"runs": [run(old, "failed", kind="job", job="job1",
                                        sid="", source="cron")]}, {"job1": {"name": "consolidate"}}, read_days=12)

    def go(uid, path):
        @web.middleware
        async def as_user(request, handler):
            request["current_user"] = {"sub": uid, "role": T.USERS[uid]["role"]}
            return await handler(request)

        async def flow():
            app = web.Application(middlewares=[as_user])
            app["sandbox_backend"] = T.Backend()
            app["activity_history"] = h
            dashboard_api.register(app)
            async with TestClient(TestServer(app)) as client:
                r = await client.get(path)
                return r.status, await r.json()
        return asyncio.run(flow())

    status, body = go("u-sam", "/api/v2/agents/household/timeline?days=7")
    assert status == 200 and body["days"] == 7 and asked == [2]         # one read: today and yesterday
    kept = [r for r in body["runs"] if r["start"] == int(old)]
    assert kept and kept[0]["outcome"] == "failed" and kept[0]["label"] == dashboard_api.job_words("consolidate")
    assert all(r["start"] >= body["since"] for r in body["runs"])
    assert SECRET not in json.dumps(body)
    status, body = go("u-sam", "/api/v2/agents/household/timeline?days=1")
    assert body["days"] == 1 and all(r["start"] >= body["since"] for r in body["runs"])
    assert all(len(b) == 6 for b in body["before"])                    # the day before, in short
    assert not any(r["start"] < body["since"] for r in body["runs"])
