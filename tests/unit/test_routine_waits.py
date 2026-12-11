"""A routine's agent step that meets a model that is not free (11 Dec): parked, then done once afterwards
(gateway/routine_waits.py). Reuses the routine steps' test house and the speaker's fake agent."""
from __future__ import annotations

import asyncio
import json
import stat
import time
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import fast_home_api, routine_waits as rw
from gateway import routines as ro
from gateway import routines_api as api
from gateway import tts
from tests.unit.test_fast_home import HOUSEHOLD, FakeLinks, speaker_home  # noqa: F401  (a fixture)
from tests.unit.test_routine_steps import CINEMA, _home, _make, _plain
from tests.unit.test_routines import _speak

ASK = {"kind": "ask_agent", "text": "tell me what is on tonight"}


class Model:
    """What the model is doing now: ``(True | False | None, why)``, changed by the test."""

    def __init__(self, ok=False, why="testing"):
        self.ok, self.why = ok, why

    def __call__(self):
        return self.ok, self.why


class Client:
    """A fake agent: what each run does is listed in ``plan`` (``done``, ``failed``, ``tool-failed``)."""

    def __init__(self, plan=("done",)):
        self.started, self.plan = [], list(plan)

    async def start_run(self, text, **kw):
        self.started.append((text, kw))
        return "run-1"

    async def stream_events(self, run_id):
        what = self.plan.pop(0) if self.plan else "done"
        if what.startswith("tool"):
            yield SimpleNamespace(type="tool_started", tool="set_lights", preview="", text="", terminal=False)
        if what.endswith("failed"):
            yield SimpleNamespace(type="run_failed", text="", terminal=True)
        else:
            yield SimpleNamespace(type="run_completed", text="Tonight: a film at nine.", terminal=True)


def _links(client):
    links = FakeLinks()
    links._client = client
    return links


def _setup(tmp_path, monkeypatch, model=None, plan=("done",)):
    monkeypatch.setenv("LOGOS_HOME", str(tmp_path / "logos-home"))
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    model = model or Model()
    app["routine_free"] = model
    client = Client(plan)
    app["agent_links"] = _links(client)
    return app, f, model, client, house


def _waits(app):
    return rw.store_of(app).all()


def test_at_the_speaker_the_step_is_parked_and_logos_does_the_rest(speaker_home, tmp_path, monkeypatch):  # noqa: F811
    app, f, model, client, house = _setup(tmp_path, monkeypatch)
    a = _make(app, [CINEMA, ASK])
    (one,) = _speak({"fast_home": f, "timers": app["timers"], "routine_free": model}, _links(client), "Movie time.")
    assert client.started == []
    spoken = tts.unmark(one["speech"])[0]
    assert spoken.startswith("Done: Cinema in the lounge.") and "does the last step when the model test is done" in spoken
    assert ("activate_scene", {"scene": "scene.lounge_cinema", "quick": True}) in house.calls
    (run,) = api.store(app, "household").runs(a["id"])
    assert [s["outcome"] for s in run["steps"]] == ["done", "parked"]
    assert run["steps"][1]["reason"] == "the model was being tested"
    (row,) = _waits(app)
    assert row["ask"] == "tell me what is on tonight" and row["where"] == "speaker" and row["why"] == "testing"


def test_in_the_chat_the_message_does_not_reach_the_agent(tmp_path, monkeypatch):
    app, f, model, client, house = _setup(tmp_path, monkeypatch, Model(False, "busy"))
    _make(app, [CINEMA, ASK])
    monkeypatch.setattr(fast_home_api, "valid", lambda agent, tok, env=None: tok == "good")

    async def run():
        a = web.Application()
        a["fast_home"], a["timers"], a["routine_free"] = f, app["timers"], model
        a["routine_waits"] = rw.store_of(app)
        fast_home_api.register(a)
        async with TestClient(TestServer(a)) as c:
            r = await c.post(fast_home_api.PATH, json={"agent": "household", "op": "try", "text": "movie time",
                                                       "chat_id": "!film:example.org"}, headers={"Authorization": "Bearer good"})
            return await r.json()
    out = asyncio.run(run())
    assert out["handled"] is True and not out.get("handover")
    assert "does the last step when the model is free" in out["reply"]
    assert out["note"] == api.NOTE_PARKED.format(name="Movie time")
    (row,) = _waits(app)
    assert row["where"] == "chat" and row["chat"] == "!film:example.org" and row["why"] == "busy"


def test_when_the_model_is_free_it_is_done_once(tmp_path, monkeypatch):
    app, f, model, client, house = _setup(tmp_path, monkeypatch)
    a = _make(app, [CINEMA, ASK])
    asyncio.run(api.start(app, "household", HOUSEHOLD, a, "movie time", chat="!film:example.org"))
    assert len(_waits(app)) == 1
    assert asyncio.run(rw.look(app)) == 0 and client.started == []          # still not free
    model.ok = True
    assert asyncio.run(rw.look(app)) == 1
    ((asked, kw),) = client.started
    assert asked == "tell me what is on tonight" and kw["session_id"].startswith("routine-household-")
    assert "started the routine" in kw["instructions"] and "while the model was not free" in kw["instructions"]
    assert any(p.startswith("Routine “Movie time”, its last step, done at ") for p in _plain(f))
    (run,) = api.store(app, "household").runs(a["id"])
    assert run["steps"][1]["outcome"] == "done" and "when the model was free" in run["steps"][1]["reason"]
    assert _waits(app) == []
    assert asyncio.run(rw.look(app)) == 0 and len(client.started) == 1


def test_refused_again_it_stays_and_is_not_counted(tmp_path, monkeypatch):
    app, f, model, client, house = _setup(tmp_path, monkeypatch, plan=("failed", "done"))
    a = _make(app, [CINEMA, ASK])
    asyncio.run(api.start(app, "household", HOUSEHOLD, a, "movie time"))
    model.ok = True
    answers = iter([(True, ""), (False, "busy")])         # free at the first look, refused by the time it ends
    app["routine_free"] = lambda: next(answers, (False, "busy"))
    before = len(_plain(f))
    assert asyncio.run(rw.look(app)) == 0
    (row,) = _waits(app)
    assert row["state"] == "waiting" and row["tries"] == 0 and len(_plain(f)) == before
    app["routine_free"] = model
    assert asyncio.run(rw.look(app)) == 1 and len(client.started) == 2 and _waits(app) == []


def test_a_tool_was_called_then_it_failed_is_not_done_again(tmp_path, monkeypatch):
    app, f, model, client, house = _setup(tmp_path, monkeypatch, Model(True), plan=("tool-failed", "done"))
    a = _make(app, [ASK])
    model.ok = False
    asyncio.run(api.start(app, "household", HOUSEHOLD, a, "movie time"))
    model.ok = True
    asyncio.run(rw.look(app))
    asyncio.run(rw.look(app))
    assert len(client.started) == 1 and _waits(app) == []
    (run,) = api.store(app, "household").runs(a["id"])
    assert run["steps"][0]["outcome"] == "failed" and "stopped part way" in run["steps"][0]["reason"]
    assert any("stopped part way" in p for p in _plain(f))


def test_a_step_found_being_done_at_start_is_not_run_again(tmp_path, monkeypatch):
    app, f, model, client, house = _setup(tmp_path, monkeypatch)
    a = _make(app, [ASK])
    asyncio.run(api.start(app, "household", HOUSEHOLD, a, "movie time"))
    (row,) = _waits(app)
    rw.store_of(app).set(row["id"], state="handing")
    again = web.Application()
    again["fast_home"], again["agent_links"], again["timers"] = f, app["agent_links"], app["timers"]
    model.ok = True

    async def go():
        await rw._start(again)
        again["routine_waits_task"].cancel()
        await rw.look(again)
    asyncio.run(go())
    assert client.started == [] and rw.Store(tmp_path / "logos-home").rows == []
    (run,) = api.store(app, "household").runs(a["id"])
    assert run["steps"][0]["outcome"] == "failed" and run["steps"][0]["reason"].startswith("Logos restarted while")
    assert any("Logos restarted" in p for p in _plain(f))


def test_older_than_twelve_hours_is_dropped_with_a_line(tmp_path, monkeypatch):
    app, f, model, client, house = _setup(tmp_path, monkeypatch, Model(True))
    a = _make(app, [ASK])
    model.ok = False
    asyncio.run(api.start(app, "household", HOUSEHOLD, a, "movie time"))
    (row,) = _waits(app)
    rw.store_of(app).set(row["id"], at=time.time() - rw.KEEP_S - 60)
    model.ok = True
    asyncio.run(rw.look(app))
    assert client.started == [] and _waits(app) == []
    (run,) = api.store(app, "household").runs(a["id"])
    assert "12 hours" in run["steps"][0]["reason"] and any("12 hours" in p for p in _plain(f))


def test_the_same_routine_twice_waits_once(tmp_path, monkeypatch):
    app, f, model, client, house = _setup(tmp_path, monkeypatch)
    a = _make(app, [ASK])
    asyncio.run(api.start(app, "household", HOUSEHOLD, a, "movie time"))
    asyncio.run(api.start(app, "household", HOUSEHOLD, a, "movie time"))
    assert len(_waits(app)) == 1
    first, second = api.store(app, "household").runs(a["id"])[::-1]
    assert first["steps"][0]["outcome"] == "parked"
    assert second["steps"][0]["outcome"] == "skipped" and "already waits" in second["steps"][0]["reason"]


def test_a_routine_turned_off_or_deleted_meanwhile_is_not_run(tmp_path, monkeypatch):
    app, f, model, client, house = _setup(tmp_path, monkeypatch)
    a = _make(app, [ASK])
    asyncio.run(api.start(app, "household", HOUSEHOLD, a, "movie time"))
    api.store(app, "household").delete(a["id"])
    model.ok = True
    asyncio.run(rw.look(app))
    assert client.started == [] and _waits(app) == []
    b = _make(app, [ASK], phrases=("film time",), name="Film time")
    model.ok = False
    asyncio.run(api.start(app, "household", HOUSEHOLD, b, "film time"))
    api.store(app, "household").change(b["id"], {"enabled": False})
    model.ok = True
    asyncio.run(rw.look(app))
    assert client.started == [] and _waits(app) == []
    (run,) = api.store(app, "household").runs(b["id"])
    assert run["steps"][0]["outcome"] == "skipped"


def test_when_nothing_can_be_asked_it_is_handed_over_as_ever(tmp_path, monkeypatch):
    monkeypatch.setenv("LOGOS_HOME", str(tmp_path / "logos-home"))
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    a = _make(app, [CINEMA, ASK])
    got = asyncio.run(api.start(app, "household", HOUSEHOLD, a, "movie time"))
    assert got.ask_agent == "tell me what is on tonight" and "started the routine" in got.handover
    assert _waits(app) == []
    (run,) = api.store(app, "household").runs(a["id"])
    assert run["steps"][1]["outcome"] == "handed"


def test_the_file_is_private_no_words_are_logged_and_parked_is_an_outcome(tmp_path, monkeypatch, caplog):
    caplog.set_level("DEBUG")
    app, f, model, client, house = _setup(tmp_path, monkeypatch)
    a = _make(app, [ASK])
    asyncio.run(api.start(app, "household", HOUSEHOLD, a, "movie time"))
    model.ok = True
    asyncio.run(rw.look(app))
    path = tmp_path / "logos-home" / rw.FILE
    assert path.exists() and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "tell me what is on tonight" not in caplog.text and "Tonight" not in caplog.text
    assert "parked" in ro.OUTCOMES
    assert json.loads(path.read_text()) == []


def test_free_reads_the_model_ready_check_and_the_guards_busy(tmp_path, monkeypatch):
    from gateway import model_ready
    app = {"agent_links": _links(Client())}
    answers = {"r": {"on": False, "reason": "model_off_game"}, "busy": None}

    async def check(app, runtime, definition, backup=False):
        return answers["r"]
    monkeypatch.setattr(model_ready, "check", check)
    monkeypatch.setattr(model_ready, "busy", lambda app: answers["busy"])
    run = lambda: asyncio.run(rw.free(app, "household", HOUSEHOLD))  # noqa: E731
    assert run() == (False, "game")
    answers["r"] = {"on": False, "reason": "model_testing"}
    assert run() == (False, "testing")
    answers["r"] = {"on": True, "reason": ""}
    assert run() == (True, "")
    answers["busy"] = {"reason": "line"}
    assert run() == (False, "busy")
    answers["r"] = {"on": None, "reason": ""}
    assert run() == (None, "")
    assert asyncio.run(rw.free({}, "household", HOUSEHOLD)) == (None, "")
