"""What handled each request, and what happened to it (6 Dec): gateway/request_record.py, gateway/model_ready.py.

Every test that makes a record puts words in what was heard and what was answered, and checks that none of them
is kept: a record holds fixed words and numbers only."""
import asyncio
import importlib.util
import json
import stat
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api, fast_home_api as api, model_pc, model_ready, request_record as rr, run_timeline, tts
from gateway import voice_converse as vc
from tests.unit import test_fast_home as tfh
from tests.unit import test_voice_converse as tvc

REPO = Path(__file__).resolve().parents[2]
SECRET = "moonlit-harbour"                 # in what is heard and answered below: never in a record
LOCAL = {"provider": "lmstudio", "base_url": "http://192.0.2.10:1234/v1", "default": "test-model"}


@pytest.fixture(autouse=True)
def _fresh_follow_ups():
    vc._chains.clear()
    yield
    vc._chains.clear()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    monkeypatch.setenv("LOGOS_SPEAKER_KEEP", "off")     # the line and its record alone; the question after it (9 Dec) is tests/unit/test_voice_converse.py's
    return tmp_path


def tool(type_, name="mcp_house_set_lights"):
    return SimpleNamespace(type=type_, tool=name, preview=SECRET, text="", terminal=False)


class Links(tvc.FakeLinks):
    """An agent with a chat; ``model``: its model block (LOCAL: it thinks with the AI computer's model)."""

    def __init__(self, client, model=None, down=False):
        super().__init__(client)
        self.down = down
        self.runtime.load = lambda name: {"name": name, "display_name": "Home", "model": dict(model or {}),
                                          "matrix": {"enabled": True, "home_room": "!home:example.org"}}

    async def health(self, name):
        if self.down:
            raise RuntimeError("not running")


def say(home, links, text, fast=None):
    """One request at the speaker; returns (what the speaker says, the app, the records kept)."""
    seen = {}

    async def run():
        a = web.Application()
        a["agent_links"] = links
        if fast is not None:
            a["fast_home"] = fast
        vc.register(a)
        rr.register(a, home / rr.FILE)
        seen["app"] = a
        async with TestClient(TestServer(a)) as c:
            r = await c.post(vc.PATH, json={"text": text, "device_id": "pe1"}, headers={"Authorization": f"Bearer {vc.token()}"})
            out = await r.json()
            await asyncio.sleep(0.3)
            return out
    out = asyncio.run(run())
    said = tts.unmark(out["speech"])[0] if out["speech"] else ""
    kept = seen["app"][rr.KEY].rows
    on_disk = (home / rr.FILE).read_text() if (home / rr.FILE).exists() else ""
    for word in (SECRET, "kitchen", "harbour", "pe1-long"):
        assert word not in on_disk and word not in json.dumps(kept)
    return said, seen["app"], kept


def stages(rec):
    return [(s["stage"], s["outcome"]) for s in rec["path"]]


@pytest.fixture
def read_in_time(monkeypatch):
    """The watcher's file is read within the request's budget. On the PC model_ready gives that read 0.1 s and
    says "off" when it is late (as it should); a busy test machine took longer (13 Dec, CI: "the AI computer is off"
    where a game was named), so the tests that are about the game give it time."""
    monkeypatch.setattr(model_ready, "BUDGET_S", 10.0)


def pc(home, **said):
    """The AI computer's watcher, linked and heard from just now."""
    path = model_pc.config_path()
    model_pc.new_token(path)
    model_pc.sync({"running": False, "game": "", **said}, path)


# ── the record itself ────────────────────────────────────────────────────────────────────────

def test_only_the_fixed_words_and_numbers_get_in():
    dirty = {"id": SECRET, "at": 1.0, "where": SECRET, "agent": f"Gary {SECRET}", "device": f"pe1 {SECRET} and more of it",
             "handled_by": SECRET, "outcome": SECRET, "reason": SECRET, "seconds": SECRET, "heard": SECRET, "answer": SECRET,
             "path": [{"stage": "logos", "outcome": SECRET, "handler": SECRET, "tried": [SECRET, "timer"], "scene": SECRET,
                       "reason": SECRET, "seconds": 0.31234},
                      {"stage": SECRET, "outcome": "done"}, SECRET,
                      {"stage": "agent", "outcome": "answered", "model": SECRET, "tools": 3, "used": [SECRET], "filler": 1}]}
    out = rr.clean(dirty)
    assert "moonlit" not in json.dumps(out) and "harbour" not in json.dumps(out) and "Gary" not in json.dumps(out)
    assert out["where"] == "speaker" and out["agent"] == "" and out["handled_by"] == "nobody"
    assert out["path"] == [{"stage": "logos", "outcome": "handed", "seconds": 0.31, "tried": ["timer"]},
                           {"stage": "agent", "outcome": "answered", "filler": True, "tools": 3}]
    assert set(out) == {"id", "at", "where", "agent", "handled_by", "outcome", "path"}        # the rest was not fit to keep
    assert rr.clean({"device": "0123456789abcdef0123"})["device"] == "0123456789ab"            # a speaker's id, cut short


def test_why_listening_stopped_is_kept_as_numbers_and_fixed_words():
    """6 Dec: a TV kept the speaker listening; the record says how long, why it stopped and what was dropped."""
    row = {"at": 1.0, "speech": 2.1, "embedding": [0.1], "snr": 20, "listened": 14.9, "stopped": "limit",
           "trimmed": 11.6, "why": "quieter"}                                # Logos's speech to text row (GET /heard)
    rec = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.3, speech_s=row["speech"],
                                     listening=row, tried=["quick_command"], handler="quick_command", end="logos"))
    assert rec["path"][0] == {"stage": "heard", "outcome": "ok", "seconds": 2.1, "listened": 14.9, "stopped": "limit",
                              "trimmed": 11.6, "why": "quieter"}             # and nothing else of the row
    assert rr.steps(rec, "Home")[0] == ("Heard: 2.1 s of speech. Listened 14.9 s, stopped at the limit; "
                                        "dropped the last 11.6 s (quieter than the request)")
    heard = lambda **kw: rr.steps(rr.clean({"path": [{"stage": "heard", "seconds": 2.1, **kw}]}), "Home")[0]
    assert heard(listened=3.4, stopped="pause", trimmed=0) == "Heard: 2.1 s of speech. Listened 3.4 s, stopped at a pause"
    assert heard(listened=9.2, stopped="pause", trimmed=5.0, why="other_voice") == (
        "Heard: 2.1 s of speech. Listened 9.2 s, stopped at a pause; dropped the last 5 s (a different voice from the request)")
    assert heard() == "Heard: 2.1 s of speech"                               # Home Assistant's own speech to text
    assert heard(listened=2.6, stopped="complete", trimmed=0.3) == (        # 7 Dec: Logos ended the listening itself
        "Heard: 2.1 s of speech. Listened 2.6 s, stopped by Logos: the request was whole; dropped the last 0.3 s")
    dirty = rr.clean({"path": [{"stage": "heard", "listened": SECRET, "stopped": SECRET, "trimmed": SECRET, "why": SECRET},
                               {"stage": "heard", "listened": 3.0, "trimmed": 0, "why": "quieter"},
                               {"stage": "wake", "outcome": "name", "listened": 3.0, "stopped": "limit"}]})
    assert dirty["path"] == [{"stage": "heard", "outcome": "ok"},
                             {"stage": "heard", "outcome": "ok", "listened": 3.0, "trimmed": 0.0},   # no why without a cut
                             {"stage": "wake", "outcome": "name"}]            # and only the heard stage has them
    none = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.3, end="logos", handler="timer"))
    assert none["path"][0] == {"stage": "heard", "outcome": "ok"}
    # 8 Dec, gap-free start: the seconds of the command won back from the wake's audio (never words)
    filled = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.3, speech_s=1.2,
                                        listening={"listened": 2.0, "stopped": "pause", "trimmed": 0, "filled": 0.43,
                                                   "fill": "name"}, end="logos", handler="quick_command"))
    assert filled["path"][0] == {"stage": "heard", "outcome": "ok", "seconds": 1.2, "listened": 2.0, "stopped": "pause",
                                 "trimmed": 0.0, "filled": 0.43}
    assert rr.steps(filled, "Home")[0] == "Heard: 1.2 s of speech. Listened 2 s, stopped at a pause; +0.43 s from the wake"
    assert heard(listened=2.0, stopped="pause", filled=0.0) == "Heard: 2.1 s of speech. Listened 2 s, stopped at a pause"
    assert rr.clean({"path": [{"stage": "heard", "filled": SECRET}]})["path"] == [{"stage": "heard", "outcome": "ok"}]


def test_kept_a_fortnight_owner_only_and_bounded(tmp_path):
    now = [1_800_000_000.0]
    path = tmp_path / rr.FILE
    store = rr.Records(path, clock=lambda: now[0])
    store.add({"where": "speaker", "agent": "household", "handled_by": "logos", "outcome": "done"})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    now[0] += 15 * 86400
    kept = store.add({"where": "chat", "agent": "gary", "handled_by": "agent", "outcome": "handed"})
    assert store.rows == [kept] and kept["id"].startswith("r")            # the old one is gone after 14 days
    assert rr.Records(path, clock=lambda: now[0]).rows == [kept]          # and a restart keeps what is left
    assert rr.KEEP_S == 14 * 86400 and rr.MAX_ROWS <= 5000
    assert [r["agent"] for r in store.of("gary")] == ["gary"] and store.of("bela") == []


def test_a_record_not_kept_is_never_the_requests_problem():
    assert rr.keep({}, {"where": "speaker"}) is None                       # no store: nothing kept, nothing raised
    broken = SimpleNamespace(add=lambda row: 1 / 0)
    assert rr.keep({rr.KEY: broken}, {"where": "speaker"}) is None


# ── each way a spoken request can go ────────────────────────────────────────────────────────

def test_logos_did_it_itself(home, tmp_path):
    f, _ = tfh.fast(tmp_path)
    said, _, (rec,) = say(home, tfh.FakeLinks(down=True), "hall off", fast=f)      # the agent need not even be running
    assert said == "Done: hall light off."
    assert (rec["where"], rec["agent"], rec["device"], rec["handled_by"], rec["outcome"]) == ("speaker", "household", "pe1", "logos", "done")
    assert stages(rec) == [("heard", "ok"), ("wake", "other"), ("logos", "done"), ("answer", "said")]
    logos = rec["path"][2]
    assert logos["handler"] == "quick_command" and logos["tried"] == ["timer", "basic", "routine", "list", "quick_command", "scene"]
    assert "reason" not in rec and rec["seconds"] < 5
    assert rr.detail(rec, "Home") == "Done by Logos (quick command)"
    post, = asyncio.run(f.wait_posts("household", wait=0.01))
    assert post["by"] == "logos"                                           # the chat marks the exchange


def test_the_agent_answered(home):
    client = tvc.FakeClient([tool("tool_started"), tool("tool_completed"),
                             tvc.ev("run_completed", f"The {SECRET} boat leaves at ten.")])
    said, _, (rec,) = say(home, Links(client), f"when does the {SECRET} boat leave from the kitchen")
    assert SECRET in said and len(client.started) == 1
    assert (rec["handled_by"], rec["outcome"]) == ("agent", "answered") and "reason" not in rec
    assert stages(rec) == [("heard", "ok"), ("wake", "other"), ("logos", "no_match"), ("agent", "answered"), ("answer", "said")]
    assert rec["path"][3]["tools"] == 1 and rec["path"][3]["model"] == "unknown"      # not the local model: nothing to say of it
    assert rr.detail(rec, "Home") == "Answered by Home"


def test_the_model_is_off_because_a_game_is_running(home, monkeypatch, tmp_path, read_in_time):
    """The real case of 6 Dec: a scene the quick commands did not know, the agent's model stopped for a game."""
    pc(home, running=False, game="a-game.exe")
    client = tvc.FakeClient([])
    f = tvc._fast(home)
    said, app, (rec,) = say(home, Links(client, model=LOCAL), f"set the kitchen lights to {SECRET}", fast=f)
    assert said == "I couldn't do that myself, and the AI computer is busy with a game, so Home can't work it out right now."
    assert client.started == []                                            # never handed to the agent
    assert (rec["handled_by"], rec["outcome"], rec["reason"]) == ("nobody", "not_answered", "model_off_game")
    assert stages(rec) == [("heard", "ok"), ("wake", "other"), ("logos", "no_match"), ("agent", "not_handed"), ("answer", "said")]
    assert rec["path"][2]["reason"] == "sounded_like_one" and rec["path"][3] == {
        "stage": "agent", "outcome": "not_handed", "reason": "model_off_game", "model": "off"}
    assert rr.detail(rec, "Home") == "Not answered: the AI computer was busy with a game"
    assert "a-game" not in json.dumps(rec)                                 # nor which game
    post, = asyncio.run(f.wait_posts("household", wait=0.01))              # as before: noted in its chat, not answered later
    assert post["answer"].endswith("Not done: the AI computer is busy with a game.") and "by" not in post


def test_the_model_is_off_and_logos_does_not_know_why(home, monkeypatch):
    tvc._model_off(monkeypatch)                                            # found off the old way: its server does not answer
    client = tvc.FakeClient([])
    f = tvc._fast(home)
    said, _, (rec,) = say(home, Links(client), f"what is on at the {SECRET} tomorrow", fast=f)
    assert said == "I couldn't do that myself, and the AI computer is off, so Home can't work it out right now."
    assert client.started == [] and (rec["handled_by"], rec["outcome"], rec["reason"]) == ("nobody", "not_answered", "model_off")
    assert rec["path"][2]["outcome"] == "no_match" and rec["path"][2]["tried"] == [
        "timer", "basic", "routine", "list", "quick_command", "scene"]
    post, = asyncio.run(f.wait_posts("household", wait=0.01))
    assert post["answer"].endswith("Not done: the AI computer is off.")


def test_the_guard_says_off_and_it_is_said_at_once(home, monkeypatch):
    from gateway import agent_chat, metrics

    async def guard(runtime):
        return {"off": True, "off_since": 1.0, "queue": None}

    async def never(*a, **k):
        raise AssertionError("the model is known to be off: nothing waits for a load")
        yield                                                              # pragma: no cover
    monkeypatch.setattr(metrics, "guard_health", guard)
    monkeypatch.setattr(agent_chat, "wake_model", never)
    said, _, (rec,) = say(home, Links(tvc.FakeClient([]), model=LOCAL), "what is on tomorrow")
    assert said == vc.model_off_line("en", "model_off", "Home") and rec["reason"] == "model_off"


def test_the_model_off_line_in_french(home, read_in_time):
    pc(home, running=False, game="a-game.exe")
    said, _, (rec,) = say(home, Links(tvc.FakeClient([]), model=LOCAL), "Mets la lumière de la cuisine en mode soirée")
    assert said == ("Je n'ai pas pu le faire moi-même, et l'ordinateur de l'IA est occupé par un jeu : Home ne peut pas "
                    "s'en occuper pour l'instant.")
    assert rec["reason"] == "model_off_game"


def test_the_model_off_lines_are_short_and_in_both_languages():
    from gateway import speech_lang
    for reason, lines in vc.MODEL_OFF_LINES.items():
        assert reason in rr.REASONS and set(lines) == {"en", "fr"}
        for lang in lines:
            line = vc.model_off_line(lang, reason, "Home")
            # (the model test's line names no agent: every agent waits)
            assert ("Home" in line or reason == "model_testing") and len(line) < 140 and speech_lang.detect(line) == lang
    assert "game" in vc.model_off_line("en", "model_off_game", "Home") and "jeu" in vc.model_off_line("fr", "model_off_game", "Home")
    assert vc.model_off_line("de", "nonsense", "") == vc.MODEL_OFF_LINES["model_off"]["en"].format(name="the agent")
    assert vc.spoken(vc.model_off_line("en", "model_off", "Home")) == vc.model_off_line("en", "model_off", "Home")


def test_the_model_on_changes_nothing(home, monkeypatch):
    from gateway import agent_chat, metrics

    async def guard(runtime):
        return {"off": False, "off_since": None, "queue": None}

    async def loaded(model, http, backup=False):
        return
        yield                                                              # pragma: no cover
    monkeypatch.setattr(metrics, "guard_health", guard)
    monkeypatch.setattr(agent_chat, "wake_model", loaded)
    pc(home, running=False, game="a-game.exe")                             # stale: the guard reaches the model server
    client = tvc.FakeClient([tvc.ev("run_completed", "Nothing tomorrow.")])
    said, _, (rec,) = say(home, Links(client, model=LOCAL), "what is on tomorrow")
    assert said == "Nothing tomorrow." and len(client.started) == 1
    assert rec["outcome"] == "answered" and rec["path"][3]["model"] == "on"


def test_the_agent_is_down(home):
    f = tvc._fast(home)
    said, _, (rec,) = say(home, Links(None, down=True), f"what is on at the {SECRET} tomorrow", fast=f)
    assert said == vc.DOWN
    assert (rec["handled_by"], rec["outcome"], rec["reason"]) == ("nobody", "not_answered", "agent_down")
    assert stages(rec)[-2:] == [("agent", "not_reached"), ("answer", "said")]
    assert rr.detail(rec, "Home") == "Not answered: Home could not be reached"


def test_not_meant_for_it(home):
    client = tvc.FakeClient([tvc.ev("run_completed", vc.NOT_FOR_ME)])
    said, _, (rec,) = say(home, Links(client), f"and then she went to the {SECRET}")
    assert said == ""
    assert (rec["handled_by"], rec["outcome"]) == ("agent", "not_for_me")
    assert stages(rec)[-2:] == [("agent", "not_for_me"), ("answer", "nothing")]
    assert rr.detail(rec, "Home") == "Not answered: it was not meant for Home"


def test_refused_and_heard_without_the_wake_word():
    off = rr.clean(rr.speaker_record(agent="gary", device="pe1", at=1.0, seconds=0.1, tried=["timer", "basic"],
                                     end="refused", reason="permission_off"))
    assert (off["handled_by"], off["outcome"], off["reason"]) == ("nobody", "refused", "permission_off")
    assert rr.detail(off, "Gary's agent") == "Not answered: answering at the speaker is turned off for Gary's agent in Permissions"
    stray = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.0, end="no_wake_word", said=False))
    assert (stray["outcome"], stray["reason"]) == ("not_for_me", "no_wake_word")
    assert stages(stray) == [("heard", "ok"), ("wake", "none"), ("answer", "nothing")]
    slow = rr.clean(rr.speaker_record(agent="household", device="pe1", at=1.0, seconds=45.0, tried=["timer"], end="slow",
                                      handed=True, model="on", filler=True, tools=2))
    assert (slow["outcome"], slow["reason"]) == ("in_chat", "took_too_long") and stages(slow)[-1] == ("answer", "chat")
    assert rr.steps(slow, "Home")[-2] == ("Handed to Home; the AI computer was on; “One moment.” said first; 2 tools used; "
                                         "it took too long to say aloud")


def test_which_fixed_handler_took_it():
    assert [rr.handler_of(i) for i in ("basic_time", "timer_set", "routine", "list_add", "scene", "scene_which", "off", "undo",
                                       "vacuum-status", "")] == ["basic", "timer", "routine", "list", "scene", "scene",
                                                                 "quick_command", "quick_command", "quick_command", "quick_command"]


# ── is the model on? ─────────────────────────────────────────────────────────────────────────

def test_what_the_guard_and_the_watcher_say_together():
    game = {"linked": True, "heard": True, "running": False, "game": "x"}
    stopped = {"linked": True, "heard": True, "running": False, "game": ""}
    quiet = {"linked": True, "heard": False, "running": False, "game": "x"}       # not heard from lately: says nothing
    assert model_ready.decide(False, game) == {"on": True, "reason": ""}          # the guard reaches it: on
    assert model_ready.decide(True, game) == {"on": False, "reason": "model_off_game"}
    assert model_ready.decide(True, None) == {"on": False, "reason": "model_off"}
    assert model_ready.decide(True, quiet) == {"on": False, "reason": "model_off"}
    assert model_ready.decide(None, game) == {"on": False, "reason": "model_off_game"}
    assert model_ready.decide(None, stopped) == {"on": False, "reason": "model_off"}
    assert model_ready.decide(None, quiet) == {"on": None, "reason": ""}          # not known is never "off"
    assert model_ready.decide(None, {"linked": True, "heard": True, "running": True, "game": "x"}) == {"on": None, "reason": ""}
    assert model_ready.decide(None, None) == {"on": None, "reason": ""}


def test_the_check_never_waits_long_and_keeps_a_late_answer(home, monkeypatch):
    from gateway import metrics
    asked = []

    async def slow(runtime):
        asked.append(1)
        await asyncio.sleep(0.4)                                            # the guard tries the connection itself
        return {"off": True, "off_since": 1.0, "queue": None}
    monkeypatch.setattr(metrics, "guard_health", slow)
    definition = {"model": LOCAL}

    async def run():
        app = {}
        t0 = time.monotonic()
        first = await model_ready.check(app, object(), definition)
        took = time.monotonic() - t0
        again = await model_ready.check(app, object(), definition)          # the same check is still running: not asked twice
        await asyncio.sleep(0.5)
        t1 = time.monotonic()
        later = await model_ready.check(app, object(), definition)          # its answer was kept for this one
        return first, took, again, later, time.monotonic() - t1
    first, took, again, later, quick = asyncio.run(run())
    assert first == {"on": None, "reason": ""} and again == first and took < 0.3
    assert later == {"on": False, "reason": "model_off"} and quick < 0.05 and asked == [1]


def test_a_check_that_fails_blocks_nothing_and_other_models_are_not_checked(home, monkeypatch):
    from gateway import metrics

    async def broken(runtime):
        raise RuntimeError("no guard")
    monkeypatch.setattr(metrics, "guard_health", broken)
    monkeypatch.setattr(model_pc, "view", lambda path=None: 1 / 0)
    assert asyncio.run(model_ready.check({}, object(), {"model": LOCAL})) == {"on": None, "reason": ""}
    monkeypatch.setattr(metrics, "guard_health", lambda runtime: 1 / 0)
    assert asyncio.run(model_ready.check({}, object(), {"model": {"provider": "other", "default": "m"}})) == {"on": None, "reason": ""}
    assert asyncio.run(model_ready.check({}, object(), {"model": LOCAL}, backup=True)) == {"on": None, "reason": ""}
    assert model_ready.why_off({}) == "model_off"


# ── Activity: the rows, and who sees them ────────────────────────────────────────────────────

T = 1_800_000_000.0


def records():
    quick = rr.speaker_record(agent="household", device="pe1", at=T, seconds=0.31, tried=["timer", "basic", "routine", "list", "quick_command"],
                              handler="quick_command", end="logos")
    answered = rr.speaker_record(agent="household", device="pe1", at=T + 100, seconds=7.2, tried=["timer"], end="ok", handed=True,
                                 model="on", tools=2)
    game = rr.speaker_record(agent="household", device="pe1", at=T + 200, seconds=0.4, tried=["timer", "quick_command"],
                             sounded=True, end="off", reason="model_off_game")
    stray = rr.speaker_record(agent="household", device="pe1", at=T + 300, seconds=0.0, end="no_wake_word", said=False)
    chat_done = rr.chat_record(agent="household", at=T + 400, seconds=0.2, tried=["timer", "routine", "list"], handler="list")
    chat_handed = rr.chat_record(agent="household", at=T + 500, seconds=0.1, tried=["timer"])
    return [rr.clean(r) for r in (quick, answered, game, stray, chat_done, chat_handed)]


def runs():
    """What the timeline already had: the agent's own speaker run for the request it answered, and a chat reply."""
    return [{"start": T + 103, "end": T + 109, "kind": "voice", "job": "", "sid": "voice-household-pe1-20270115", "source": "api_server",
             "who": "", "outcome": "done", "why": "", "tools": 2, "used": ["home"]},
            {"start": T + 501, "end": T + 520, "kind": "chat", "job": "", "sid": "mx-1", "source": "matrix", "who": "bela",
             "outcome": "done", "why": "", "tools": 0, "used": []}]


def seen(*, may_use, admin, own_agent=False, user="u-gary", username="gary"):
    merged = rr.with_runs(runs(), records(), "Home")
    return run_timeline.view({"runs": merged, "checks": {}}, agent="household", jobs={}, may_use=may_use, admin=admin,
                             visible=lambda s: dashboard_api.visible_conversation(s, user, own_agent, username),
                             chat_id=lambda sid: None, job_label=lambda n: n, managed=lambda n: False, own_agent=own_agent)["runs"]


def test_the_runs_and_the_records_are_one_list_with_nothing_twice():
    merged = rr.with_runs(runs(), records(), "Home")
    assert len(merged) == 6                               # 2 runs + quick, game, stray, the chat message Logos answered
    voice = [r for r in merged if r["kind"] == "voice"]
    assert [r["request"]["detail"] for r in voice] == [
        "Not answered: it was heard without the wake word", "Not answered: the AI computer was busy with a game",
        "Answered by Home", "Done by Logos (quick command)"]
    answered = voice[2]
    assert answered["sid"] and answered["source"] == "api_server" and answered["used"] == ["home"]   # still the agent's own run
    assert [r["outcome"] for r in voice] == ["skipped", "failed", "done", "done"]
    assert voice[1]["why"] == "model_off_game" and voice[3]["end"] - voice[3]["start"] == pytest.approx(0.31)
    chats = [r for r in merged if r["kind"] == "chat"]
    assert [bool(r.get("request")) for r in chats] == [False, True]       # the handed-over message is its chat reply's row
    assert all(r["outcome"] in run_timeline.OUTCOMES for r in merged)


def test_a_speaker_run_far_from_any_record_is_left_alone():
    far = [{**runs()[0], "start": T + 100 + rr.MATCH_AFTER_S + 60}]
    merged = rr.with_runs(far, records()[1:2], "Home")
    assert len(merged) == 2 and "request" not in next(r for r in merged if r["sid"])


def test_the_household_admin_sees_every_row_as_fixed_words_only():
    rows = seen(may_use=False, admin=True, user="u-admin", username="admin")
    assert len(rows) == 6 and all(r["open"] is None and r["used"] is None for r in rows)
    quick = next(r for r in rows if r.get("detail") == "Done by Logos (quick command)")
    assert (quick["label"], quick["seconds"], quick["outcome"], quick["handled"]) == ("House speaker", 0.3, "done", "logos")
    assert quick["steps"] == ["Heard by the speaker", "Woken by its name",
                              "Logos did it: quick command", "Answer: said aloud"]
    game = next(r for r in rows if r["why"] == "model_off_game")
    assert game["steps"][2] == ("Logos tried: timer, quick command. None matched: it sounded like a quick command")
    assert game["steps"][3] == "Not handed to Home: the AI computer was busy with a game"
    assert next(r for r in rows if r["label"] == "Chat message")["detail"] == "Done by Logos (list)"
    extra = {k for r in rows for k in r} - {"start", "seconds", "kind", "label", "outcome", "why", "tools", "open", "used"}
    assert extra == {"handled", "detail", "steps"}


def test_a_person_on_a_shared_agent_sees_the_speaker_rows_and_no_chat_message_that_may_not_be_theirs():
    rows = seen(may_use=True, admin=False)
    assert sorted(r["kind"] for r in rows) == ["voice"] * 4               # Béla's chat reply and the chat message: not shown
    assert all(r["used"] is None for r in rows if r["kind"] == "voice")


def test_on_an_agent_that_is_yours_alone_the_chat_message_logos_answered_is_yours():
    rows = seen(may_use=True, admin=False, own_agent=True)
    mine = next(r for r in rows if r["label"] == "Chat message")
    assert mine["open"] == "#/chat/household" and mine["detail"] == "Done by Logos (list)" and mine["seconds"] == 0.2


def test_someone_the_agent_does_not_belong_to_sees_nothing():
    assert seen(may_use=False, admin=False, user="u-bela", username="bela") == []


# ── the chat door: a message's record, and the agent's own reading of them ────────────────────

def door(f, home, monkeypatch, *bodies, records=None):
    monkeypatch.setattr(api, "valid", lambda agent, tok, env=None: tok == "good")
    seen_app = {}

    async def run():
        app = web.Application()
        app["fast_home"] = f
        api.register(app)
        if records is not None:
            app[rr.KEY] = records
        else:
            rr.register(app, home / rr.FILE)
        seen_app["app"] = app
        out = []
        async with TestClient(TestServer(app)) as c:
            for b in bodies:
                r = await c.post(api.PATH, json=b, headers={"Authorization": "Bearer good"})
                out.append((r.status, await r.json()))
        return out
    return asyncio.run(run()), seen_app["app"][rr.KEY]


def test_a_chat_message_leaves_a_record_and_logos_marks_what_it_answered(home, tmp_path, monkeypatch):
    f, _ = tfh.fast(tmp_path)
    got, store = door(f, home, monkeypatch,
                      {"agent": "household", "op": "try", "text": "hall off", "chat_id": "!r", "user_id": "@gary:example.org"},
                      {"agent": "household", "op": "try", "text": f"what is on at the {SECRET}?", "chat_id": "!r"})
    (_, done), (_, other) = got
    assert done["handled"] and done["by"] == "logos" and "by" not in other and not other["handled"]
    first, second = store.rows
    assert (first["where"], first["handled_by"], first["outcome"]) == ("chat", "logos", "done") and "device" not in first
    assert first["path"] == [{"stage": "logos", "outcome": "done", "handler": "quick_command",
                              "tried": ["timer", "basic", "routine", "list", "quick_command", "scene"]},
                             {"stage": "answer", "outcome": "chat"}]
    assert (second["handled_by"], second["outcome"]) == ("agent", "handed")
    assert [s["stage"] for s in second["path"]] == ["logos", "agent"]
    text = (home / rr.FILE).read_text()
    assert SECRET not in text and "hall" not in text and "gary" not in text and "!r" not in text


def test_a_chat_message_handed_over_while_the_model_is_off_waits(home, tmp_path, monkeypatch, read_in_time):
    pc(home, running=False, game="a-game.exe")
    f, _ = tfh.fast(tmp_path, definitions={"household": {**tfh.HOUSEHOLD, "model": LOCAL}})
    _, store = door(f, home, monkeypatch, {"agent": "household", "op": "try", "text": "what is for dinner?", "chat_id": "!r"})
    rec, = store.rows
    assert (rec["handled_by"], rec["outcome"], rec["reason"]) == ("agent", "waiting", "model_off_game")
    assert rr.detail(rec, "Home") == "Waiting for Home: the AI computer was busy with a game"
    assert rr.with_runs([], [rec], "Home") == []                # its row is the chat's own (queued) reply, not a second one


def test_the_agent_reads_its_own_last_requests_in_fixed_words(home, tmp_path, monkeypatch):
    now = time.time()
    store = rr.Records(None)
    for i, r in enumerate(records()):
        store.add({**r, "at": now - 600 + i * 60, "id": ""})
    store.add({**records()[0], "agent": "gary", "at": now - 5})             # another agent's: never shown to this one
    f, _ = tfh.fast(tmp_path, definitions={"household": {**tfh.HOUSEHOLD, "display_name": "Home"}})
    ((status, out),), _ = door(f, home, monkeypatch, {"agent": "household", "op": "requests"}, records=store)
    assert status == 200 and out["done"] and "never what was said" in out["tell"]
    assert len(out["requests"]) == 6 and out["requests"][0]["where"] == "the chat"
    game = next(r for r in out["requests"] if "game" in r["what_happened"])
    assert game == {"when": time.strftime("%H:%M", time.localtime(now - 480)), "ago": "8 minutes ago", "where": "the house speaker",
                    "handled_by": "nobody", "what_happened": "Not answered: the AI computer was busy with a game",
                    "steps": ["Heard by the speaker", "Woken by its name",
                              "Logos tried: timer, quick command. None matched: it sounded like a quick command",
                              "Not handed to Home: the AI computer was busy with a game", "Answer: said aloud"]}
    assert [r["handled_by"] for r in out["requests"]].count("Logos, without the AI") == 2
    empty = rr.for_agent(rr.Records(None), "household", "Home")
    assert empty["requests"] == [] and "no record" in empty["tell"]
    ((status, _),), _ = door(f, home, monkeypatch, {"agent": "household", "op": "requests"}, records=store)
    monkeypatch.setattr(api, "valid", lambda agent, tok, env=None: False)   # and only with the agent's own token

    async def refused():
        app = web.Application()
        app["fast_home"] = f
        api.register(app)
        async with TestClient(TestServer(app)) as c:
            return (await c.post(api.PATH, json={"agent": "household", "op": "requests"})).status
    assert asyncio.run(refused()) == 403


# ── the agent's side: its tool, and the mark on what Logos answered ──────────────────────────

def test_the_plugins_tool_and_what_it_says_when_logos_does_not_answer(monkeypatch, tmp_path):
    p = tfh._plugin(monkeypatch, tmp_path)
    sent = []
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: sent.append(body) or {"done": True, "requests": []})
    assert json.loads(p.recent_requests({"anything": SECRET})) == {"done": True, "requests": []}
    assert sent == [{"op": "requests"}]                                      # nothing of the question goes out
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: {})
    assert "do not guess" in json.loads(p.recent_requests({}))["tell"]
    # Its one argument is a period from a fixed list (7 Dec, gateway/failure_digest.py): still no way to send words.
    assert list(p.RECENT_REQUESTS["parameters"]["properties"]) == ["period"] and "no words" in p.RECENT_REQUESTS["description"]
    assert p.RECENT_REQUESTS["parameters"]["properties"]["period"]["enum"] == ["yesterday", "today", "week"]
    from gateway import model_guard
    assert "recent_requests" in model_guard.SPEAKER_TOOLS                    # asked at the speaker too
    soul = (REPO / "souls/_shared/routines.md").read_text()
    assert "recent_requests" in soul and "never from a guess" in " ".join(soul.split()) and "never the words" in soul


def test_a_chat_reply_logos_gave_is_marked_as_it_is_sent(monkeypatch, tmp_path):
    p = tfh._plugin(monkeypatch, tmp_path)
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: (
        {"handled": True, "reply": "Done: hall light off.", "note": "", "by": "logos"} if body["text"] == "hall off"
        else {"handled": False}))
    sent = []

    class MatrixAdapter:
        async def _send_room_message(self, chat_id, msg_content, *args, **kwargs):
            sent.append((chat_id, dict(msg_content)))
            return "$event"

    p.patch(MatrixAdapter)
    p.patch(MatrixAdapter)                                                   # once only

    async def run():
        adapter = MatrixAdapter()
        out = await p.admitted(text="hall off", source={"chat_id": "!r:example.org"})
        assert out == {"action": "handled", "reply": "Done: hall light off."}
        await adapter._send_room_message("!other:example.org", {"msgtype": "m.text", "body": "Done: hall light off."})
        await adapter._send_room_message("!r:example.org", {"msgtype": "m.text", "body": "The agent's own words."})
        ev = await adapter._send_room_message("!r:example.org", {"msgtype": "m.text", "body": "> <@gary:example.org> hall off\n\nDone: hall light off."})
        await adapter._send_room_message("!r:example.org", {"msgtype": "m.text", "body": "Done: hall light off."})
        return ev
    assert asyncio.run(run()) == "$event"
    marks = [c.get(p.BY_KEY) for _, c in sent]
    assert marks == [None, None, "logos", None]                              # that chat, that reply, once
    assert p.mark("!r:example.org", None) is False and p.mark(None, {"msgtype": "m.image"}) is False


def test_a_speaker_exchange_logos_did_carries_the_mark(tmp_path):
    spec = importlib.util.spec_from_file_location("speaker_chat_for_record_test",
                                                  REPO / "infra/agent-plugins/logos-speaker-chat/__init__.py")
    chat = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(chat)
    by_logos = chat.content_for("hall off", "Done: hall light off.", False, None, "", False, "logos")
    assert by_logos[chat.KEY] == {"heard": "hall off", "late": False, "by": "logos", "outcome": "done"}
    assert "by" not in chat.content_for("what's on?", "Nothing.", False)[chat.KEY]
    assert "by" not in chat.content_for("what's on?", "Nothing.", False, by="someone")[chat.KEY]
