"""Is what the speaker heard so far a whole request Logos does itself? (gateway/voice_complete.py, 7 Dec)

Asked by the Logos integration in Home Assistant while the person may still be speaking, so the two things that
matter most are tested hardest: it says yes only to a whole fixed command, and asking changes nothing at all."""
import asyncio
import copy
import json
import time
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import timers_api, voice_complete as vcomp, voice_converse as vc, wake_host
from tests.unit.test_fast_home import HOUSEHOLD, FakeLinks, fast

ON = "TTS_BIND=192.0.2.20\nSTT_PORT=10300\nSTT_END=1\n"
OFF = "TTS_BIND=192.0.2.20\nSTT_PORT=10300\n"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    wake_host.forget()
    yield tmp_path
    wake_host.forget()


def speaker_file(home, text):
    folder = home / "config" / "logos"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "speaker").write_text(text)


def app_for(home, f=None, timers=None, definition=None):
    """What makes the app (one per ``ask``); what it holds stays the same between them."""
    links = FakeLinks()
    if definition is not None:
        links.runtime.load = lambda name: definition

    def make():
        a = web.Application()
        a["agent_links"] = links
        if f is not None:
            a["fast_home"] = f
        if timers is not None:
            a["timers"] = timers
        vcomp.register(a)
        return a
    make.links = links
    return make


def ask(app, *texts, token=None, raw=False):
    async def run():
        out = []
        async with TestClient(TestServer(app())) as c:
            for t in texts:
                r = await c.post(vcomp.PATH, json={"text": t},
                                 headers={"Authorization": f"Bearer {vc.token() if token is None else token}"})
                out.append((r.status, await r.json()) if raw else (await r.json()).get("complete"))
        return out
    return asyncio.run(run())


def timers(home):
    return timers_api.Timers({"HOME": str(home)}, path=home / "timers.json")


def test_a_whole_fixed_command_is_complete_in_english_and_french(home):
    speaker_file(home, ON)
    f, _ = fast(home)
    app = app_for(home, f, timers(home))
    whole = ["Turn off the kitchen lights.", "turn on the kitchen lights", "Éteins le hall.",
             "Set a timer for ten minutes.", "Mets un minuteur de 10 minutes.", "Cancel the timer.",
             "What time is it?", "Quelle heure est-il ?", "Set the volume to 50.", "Stop.", "Never mind."]
    assert ask(app, *whole) == [True] * len(whole)


def test_an_unfinished_request_and_anything_for_the_agent_is_not(home):
    speaker_file(home, ON)
    f, _ = fast(home)
    app = app_for(home, f, timers(home))
    unfinished = ["Turn off the", "Turn off the kitchen lights and", "Turn on the kitchen lights,",
                  "Set a timer", "Set a timer for", "Set a timer for 1 hour and", "Mets un minuteur de 10 minutes et",
                  "Set the volume to", "What time is it in", "Wake me at"]
    assert ask(app, *unfinished) == [False] * len(unfinished)
    for_the_agent = ["What's on the calendar tomorrow?", "Tell me a joke.", "Lock the front door.",
                     "Add milk to the shopping list.", "Undo.", "Yes.", "[nothing heard]", "x" * 400]
    assert ask(app, *for_the_agent) == [False] * len(for_the_agent)


def test_words_that_end_as_if_more_is_coming():
    assert all(vcomp.more_coming(t) for t in ("lights and", "a timer for", "the kitchen,", "un minuteur pour",
                                               "turn off the", "ten minutes and…", "la cuisine et"))
    assert not any(vcomp.more_coming(t) for t in ("turn the kitchen lights on", "turn it up.", "ten minutes",
                                                   "éteins la cuisine", "what time is it?", ""))


def test_asking_changes_nothing(home):
    """The same question many times: no light switched, no question taken, nothing posted, saved or used up."""
    speaker_file(home, ON)
    f, svc = fast(home)
    t = timers(home)
    t.handle("set a timer for 10 minutes", context="speaker:pe1", household="h", agent="household")
    app = app_for(home, f, t)
    ha = svc.ha.http
    before_states = copy.deepcopy(ha.states)
    f.offers[("household", "x")] = object()                       # a "Want me to remember …?" waiting for its answer
    f.scene_asks["speaker:pe1"] = object()                        # and a "Which room?"
    vc.token()                                                    # made at the first request, like everything's
    calls: list = []
    real = f.call
    f.call = lambda agent, tool, args: calls.append(tool) or real(agent, tool, args)

    def files():
        return {str(p.relative_to(home)): p.read_bytes() for p in sorted(Path(home).rglob("*")) if p.is_file()}
    before_files, before_timers = files(), [(x.id, x.state) for x in t.store.find("h", "", "")]
    said = ["Turn off the kitchen lights.", "Turn off the kitchen lights.", "Cancel the timer.", "Stop.",
            "Set a timer for 5 minutes.", "Set the volume to 20.", "Yes.", "Undo.", "Kitchen."]
    assert ask(app, *said) == [True, True, True, True, True, True, False, False, False]
    assert ha.calls == [] and ha.states == before_states            # no light was switched
    assert set(calls) == {"fast_index"}                             # the house was only read
    assert files() == before_files                                  # nothing saved, learnt or counted on disk
    assert [(x.id, x.state) for x in t.store.find("h", "", "")] == before_timers
    assert len(f.offers) == 1 and len(f.scene_asks) == 1 and f.posts == {} and f.counts == {} and f.recent == {}
    assert t.pending == {}


def test_asking_does_not_use_up_the_wake_word(home, monkeypatch):
    speaker_file(home, ON)
    folder = wake_host.state_dir()
    folder.mkdir(parents=True)
    (folder / wake_host.HEARD_FILE).write_text(json.dumps({"heard": [
        {"agent": "juno", "phrase": "Hey Juno", "at": time.time() - 2, "id": "hey_juno"}]}))
    loaded = []
    app = app_for(home, timers=timers(home))
    app.links.runtime.load = lambda name: loaded.append(name) or {"name": name, "speaker_name": "Juno"}
    assert ask(app, "Hey Juno, what time is it?", "Hey Juno, what time is it?") == [True, True]
    assert loaded == ["juno", "juno"]                               # asked about the agent whose name was heard
    assert wake_host.agent_for("conv-1") == "juno"                  # and voice/converse still gets the detection
    assert wake_host.peek_agent() is None                           # used now, by the request itself
    # No fresh wake word where the speaker wakes to names: a follow-up, which only voice/converse can place.
    assert ask(app, "What time is it?") == [False]


def test_the_route_needs_the_speakers_token_and_says_only_yes_or_no(home):
    speaker_file(home, ON)
    app = app_for(home, timers=timers(home))
    assert ask(app, "What time is it?", token="nope", raw=True) == [(401, {"error": "unauthorised"})]
    assert ask(app, "What time is it?", token="", raw=True)[0][0] == 401
    assert ask(app, "What time is it?", "", raw=True) == [(200, {"complete": True}), (400, {"error": "text is required"})]


def test_switched_off_it_always_says_no(home):
    app = app_for(home, timers=timers(home))
    assert ask(app, "What time is it?") == [False]                  # no speaker file at all
    speaker_file(home, OFF)
    assert ask(app, "What time is it?", "Stop.") == [False, False]  # Logos speech to text on, ending the turn not
    speaker_file(home, ON)
    assert ask(app, "What time is it?") == [True]


def test_a_fault_or_a_slow_house_is_a_no(home, monkeypatch):
    speaker_file(home, ON)
    f, _ = fast(home)

    def broken(agent, tool, args):
        raise RuntimeError("no house")
    f.call = broken
    app = app_for(home, f, timers(home))
    assert ask(app, "Turn off the kitchen lights.", "What time is it?") == [False, True]
    monkeypatch.setattr(vcomp, "HOUSE_WAIT_S", 0.05)
    f.call = lambda agent, tool, args: time.sleep(0.3) or {}
    assert ask(app, "Turn off the kitchen lights.") == [False]
    assert ask(app_for(home), "Turn off the kitchen lights.") == [False]      # no quick commands here at all


def test_turned_off_at_the_speaker_only_logos_own_basics_are_whole(home, monkeypatch):
    speaker_file(home, ON)
    f, _ = fast(home)
    from gateway import permission_table
    monkeypatch.setattr(permission_table, "speaker_off", lambda env, agent, what: True)
    app = app_for(home, f, timers(home))
    assert ask(app, "Turn off the kitchen lights.", "What time is it?") == [False, True]


def test_a_personal_agent_without_the_house_has_no_light_commands(home):
    speaker_file(home, ON)
    f, _ = fast(home, definitions={"household": {**HOUSEHOLD, "house": {"enabled": False}}})
    app = app_for(home, f, timers(home), definition={**HOUSEHOLD, "house": {"enabled": False}})
    assert ask(app, "Turn off the kitchen lights.") == [False]


def test_the_speaker_reaches_the_route_without_a_dashboard_sign_in():
    """The route checks the speaker's own token, so the sign-in layer must let it through to do that (7 Dec: it
    was not on the list, every question was refused before the token was looked at, and no turn could end early)."""
    from gateway import voice_complete
    from gateway.auth.middleware import _PUBLIC_PATHS
    assert voice_complete.PATH in _PUBLIC_PATHS
