"""D2 enforced at the speaker (3 Dec): a turn that used a private tool while the phone is away is not spoken."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from gateway import presence, tts
from gateway import speaker_privacy as sp
from gateway import voice_converse as vc
from gateway import voice_timing as vt
from tests.unit.test_voice_converse import FakeClient, FakeLinks, ev
from tests.unit.test_voice_speed import _app, _post, _speak

PERSONAL = {"name": "finn", "owners": ["alex"], "calendar": {"person": "alex"}}
HOUSEHOLD = {"name": "household", "role": "household"}


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    monkeypatch.delenv(vc.STREAM_ENV, raising=False)
    vc._chains.clear()
    yield
    vc._chains.clear()


def tool(name, preview=""):
    return SimpleNamespace(type="tool_started", text="", tool=name, preview=preview, terminal=False)


# ── which tools are private ─────────────────────────────────────────────────────────────────────────────────────

def test_mail_is_private_for_every_agent():
    for name in ("mcp_mail_mail_read", "mcp_mail_mail_new", "mcp_mail_mail_search"):
        assert sp.private_tool(name, PERSONAL) and sp.private_tool(name, HOUSEHOLD)


def test_a_persons_calendar_is_private_the_shared_ones_are_not():
    for name in ("list_events", "add_event", "update_event", "cancel_event", "find_free_time", "untagged_events",
                 "energy_load", "list_drafts", "accept_draft", "propose_event"):
        assert sp.private_tool(f"mcp_calendar_{name}", PERSONAL), name
        assert not sp.private_tool(f"mcp_calendar_{name}", HOUSEHOLD), name   # shared calendars and busy times only
    for name in ("list_calendars", "add_birthday", "remove_birthday", "add_anniversary", "change_anniversary"):
        assert not sp.private_tool(f"mcp_calendar_{name}", PERSONAL), name


def test_a_persons_agents_memory_of_them_is_private():
    assert sp.private_tool("session_search", PERSONAL) and sp.private_tool("vault_search", PERSONAL)
    assert sp.private_tool("read_file", PERSONAL, "/opt/data/brain/people/alex.md")
    assert sp.private_tool("search_files", PERSONAL, "brain/notes")
    assert not sp.private_tool("read_file", PERSONAL, "/opt/data/skills/cooking/SKILL.md")
    for name in ("session_search", "vault_search"):
        assert not sp.private_tool(name, HOUSEHOLD)
    assert not sp.private_tool("read_file", HOUSEHOLD, "/opt/data/brain/house.md")


def test_household_things_are_not_private():
    for name in ("mcp_house_lights", "mcp_weather_get_forecast", "set_timer", "list_timers", "mcp_noticeboard_post",
                 "web_search", "memory", "say_on_speaker", "", None):
        assert not sp.private_tool(name, PERSONAL), name


def test_the_watch_holds_only_when_private_details_may_not_be_said():
    w = sp.Watch(PERSONAL, private_ok=False)
    assert not w.see("mcp_house_lights") and not w.held
    assert w.see("mcp_mail_mail_read") and w.held and w.see("web_search")    # stays held
    w = sp.Watch(PERSONAL, private_ok=True)
    assert not w.see("mcp_mail_mail_read") and not w.held


def test_the_held_line():
    assert sp.held_line("en", True, PERSONAL) == "That's private, so I've put it in your chat."
    assert sp.held_line("en", False, PERSONAL) == "That's private: it's in the chat."
    assert sp.held_line("en", True, HOUSEHOLD) == "That's private: it's in the chat."     # everyone's room
    assert sp.held_line("fr", True, PERSONAL).startswith("C'est privé")
    assert sp.held_line("de", False, None) == "That's private: it's in the chat."


# ── collecting a turn ───────────────────────────────────────────────────────────────────────────────────────────

def test_collect_tells_the_watch_each_tool():
    w = sp.Watch(PERSONAL, private_ok=False)
    c = FakeClient([tool("mcp_mail_mail_new"), ev("token", "Two emails."), ev("run_completed", "Two emails.")])
    assert asyncio.run(vc.collect(c, "any mail?", session_id="s", watch=w)) == ("ok", "Two emails.")
    assert w.held


# ── at the speaker ──────────────────────────────────────────────────────────────────────────────────────────────

ANSWER = "You have an email from the bank about your loan."


def _away(monkeypatch, home=False):
    async def at_home(username, env=None, clock=None):
        return home
    monkeypatch.setattr(presence, "at_home", at_home)


def test_a_private_answer_is_not_spoken_while_the_phone_is_away(monkeypatch, caplog):
    _away(monkeypatch)
    caplog.set_level("INFO")
    t = vt.Timings(None)
    links = FakeLinks(FakeClient([tool("mcp_mail_mail_new"), ev("token", ANSWER), ev("run_completed", ANSWER)]))
    status, _, out = _post(_app(links, PERSONAL, timings=t), {"text": "any new email?", "device_id": "pe1"})
    assert status == 200 and tts.unmark(out["speech"])[0] == "That's private: it's in the chat."
    assert out["continue"] is False and t.rows[-1]["outcome"] == "private_held"
    assert presence.RULE in links._client.started[-1][1]["instructions"]          # the instruction stays too
    assert "private_held" in caplog.text and "bank" not in caplog.text            # the outcome, never the words


def test_a_private_answer_is_spoken_when_the_phone_is_home(monkeypatch):
    _away(monkeypatch, home=True)
    links = FakeLinks(FakeClient([tool("mcp_mail_mail_new"), ev("token", ANSWER), ev("run_completed", ANSWER)]))
    _, _, out = _post(_app(links, PERSONAL), {"text": "any new email?", "device_id": "pe1"})
    assert tts.unmark(out["speech"])[0] == ANSWER


def test_a_shared_tool_is_spoken_as_usual(monkeypatch):
    _away(monkeypatch)
    links = FakeLinks(FakeClient([tool("mcp_house_lights"), ev("run_completed", "The kitchen lights are on.")]))
    _, _, out = _post(_app(links, PERSONAL), {"text": "are the kitchen lights on?", "device_id": "pe1"})
    assert tts.unmark(out["speech"])[0] == "The kitchen lights are on."


def test_streamed_after_a_private_tool_nothing_more_is_said_but_the_line(monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    _away(monkeypatch)
    links = FakeLinks(FakeClient([ev("token", "Let me look. "), tool("mcp_calendar_list_events"),
                                  ev("token", "The dentist at ten. "), ev("token", "Then lunch with Robin."),
                                  ev("run_completed", "Let me look. The dentist at ten. Then lunch with Robin.")]))
    _, _, text = _post(_app(links, PERSONAL), {"text": "what's on tomorrow?", "device_id": "pe1", "stream": True},
                       raw=True)
    lines = [json.loads(x) for x in text.splitlines()]
    said = [tts.unmark(x["speech"])[0] for x in lines]
    assert said == ["Let me look.", "That's private: it's in the chat.", "That's private: it's in the chat."]
    assert [x["type"] for x in lines] == ["speech", "speech", "end"]
    assert "dentist" not in text


def test_streaming_speak_as_it_comes_stops_at_a_private_tool():
    w = sp.Watch(PERSONAL, private_ok=False)
    (outcome, full, early, _), said = _speak(
        [("tool", ("mcp_mail_mail_read", ""), 0), ("delta", "The bank wrote. ", 0), ("delta", "About the loan.", 0),
         ("done", "The bank wrote. About the loan.", 0)], filler_after=5, watch=w)
    assert outcome == "ok" and w.held and said == [] and early == ""
    w = sp.Watch(PERSONAL, private_ok=True)
    (_, _, early, _), said = _speak(
        [("tool", ("mcp_mail_mail_read", ""), 0), ("delta", "The bank wrote. ", 0), ("done", "The bank wrote.", 0)],
        filler_after=5, watch=w)
    assert said == [("The bank wrote.", False)] and not w.held


# ── the chat post alerts for a held answer (3 Dec): Logos tells the agent's logos-speaker-chat plugin ───────────────

def test_turns_tell_whether_a_speaker_sessions_latest_turn_was_held():
    now = [1000.0]
    turns = sp.Turns(clock=lambda: now[0])
    w = sp.Watch(PERSONAL, private_ok=False)
    turns.start("finn", "voice-finn-pe1-20261203", w)
    assert turns.held("finn", "voice-finn-pe1-20261203") is False
    w.see("mcp_mail_mail_read")
    assert turns.held("finn", "voice-finn-pe1-20261203") is True                 # seen live, as the tool ran
    assert turns.held("mira", "voice-finn-pe1-20261203") is False                # only that agent's own
    assert turns.held("finn", "voice-finn-pe2-20261203") is False
    turns.start("finn", "voice-finn-pe1-20261203", sp.Watch(PERSONAL, private_ok=False))
    assert turns.held("finn", "voice-finn-pe1-20261203") is False                # the next turn starts afresh
    turns.start("finn", "voice-finn-pe2-20261203", sp.Watch(PERSONAL, private_ok=True))
    now[0] += sp.Turns.KEEP_S + 1
    assert turns.held("finn", "voice-finn-pe1-20261203") is False                # forgotten after a while
    turns.start("finn", "x", w)
    assert set(turns._turns) == {("finn", "x")}


def _turn_of(links):
    return links.asked[-1], links._client.started[-1][1]["session_id"]


def test_voice_converse_marks_a_held_turn_for_the_chat_post(monkeypatch):
    sp.TURNS.clear()
    _away(monkeypatch)
    links = FakeLinks(FakeClient([tool("mcp_mail_mail_new"), ev("token", ANSWER), ev("run_completed", ANSWER)]))
    _post(_app(links, PERSONAL), {"text": "any new email?", "device_id": "pe1"})
    agent, session = _turn_of(links)
    assert session.startswith("voice-") and sp.TURNS.held(agent, session) is True

    links = FakeLinks(FakeClient([tool("mcp_house_lights"), ev("run_completed", "The kitchen lights are on.")]))
    _post(_app(links, PERSONAL), {"text": "are the kitchen lights on?", "device_id": "pe1"})
    agent, session = _turn_of(links)
    assert sp.TURNS.held(agent, session) is False                               # said aloud: the post stays quiet

    _away(monkeypatch, home=True)
    links = FakeLinks(FakeClient([tool("mcp_mail_mail_new"), ev("run_completed", ANSWER)]))
    _post(_app(links, PERSONAL), {"text": "any new email?", "device_id": "pe1"})
    assert sp.TURNS.held(*_turn_of(links)) is False                             # phone home: said aloud
    sp.TURNS.clear()


def test_streamed_a_held_turn_is_marked_too(monkeypatch):
    sp.TURNS.clear()
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    _away(monkeypatch)
    links = FakeLinks(FakeClient([tool("mcp_calendar_list_events"), ev("token", "The dentist at ten."),
                                  ev("run_completed", "The dentist at ten.")]))
    _post(_app(links, PERSONAL), {"text": "what's on tomorrow?", "device_id": "pe1", "stream": True}, raw=True)
    assert sp.TURNS.held(*_turn_of(links)) is True
    sp.TURNS.clear()


def test_the_plugin_asks_on_the_fast_home_door(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import fast_home_api as api
    sp.TURNS.clear()
    monkeypatch.setattr(api, "valid", lambda agent, tok, env=None: tok == "good")
    held = sp.Watch(PERSONAL, private_ok=False)
    held.see("mcp_mail_mail_read")
    sp.TURNS.start("finn", "voice-finn-pe1-20261203", held)
    sp.TURNS.start("finn", "voice-finn-pe2-20261203", sp.Watch(PERSONAL, private_ok=False))

    async def run():
        app = web.Application()
        app["fast_home"] = object()
        api.register(app)
        out = []
        async with TestClient(TestServer(app)) as c:
            for body, token in (({"session_id": "voice-finn-pe1-20261203"}, "good"),
                                ({"session_id": "voice-finn-pe2-20261203"}, "good"),
                                ({}, "good"),
                                ({"session_id": "voice-finn-pe1-20261203"}, "bad")):
                r = await c.post(api.PATH, json={"agent": "finn", "op": "speaker_held", **body},
                                 headers={"Authorization": f"Bearer {token}"})
                out.append((r.status, await r.json()))
        return out
    try:
        assert asyncio.run(run()) == [(200, {"held": True}), (200, {"held": False}), (200, {"held": False}),
                                      (403, {"error": "forbidden"})]
    finally:
        sp.TURNS.clear()
