"""Private requests at the speaker go to the person's own chat with Home (4 Dec; gateway/speaker_private.py,
gateway/speaker_privacy.py personal_tool / Watch.personal, the logos-speaker-chat plugin's ``room``)."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from gateway import presence, speaker_private as spv
from gateway import speaker_privacy as sp
from gateway import voice_converse as vc
from gateway import voice_id
from tests.unit.test_speaker_privacy import tool
from tests.unit.test_voice_converse import FakeClient, FakeLinks, ev
from tests.unit.test_voice_speed import _app, _post

HOME = {"name": "household", "role": "household", "owners": ["alex", "sam"],
        "matrix": {"enabled": True, "home_room": "!shared:example.org"}}
PERSONAL = {"name": "pip", "owners": ["alex"], "calendar": {"person": "alex"}}
ME, ALEX, SAM = "@household-agent:example.org", "@alex:example.org", "@sam:example.org"


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    monkeypatch.delenv(vc.STREAM_ENV, raising=False)
    vc._chains.clear()
    sp.TURNS.clear()
    yield
    vc._chains.clear()
    sp.TURNS.clear()


# ── which turns are personal ────────────────────────────────────────────────────────────────────────────────────

def test_personal_tools_for_home():
    for t in ("mcp_calendar_energy_load", "mcp_calendar_protect_rest", "mcp_calendar_list_drafts", "cronjob", "cronjob_manage",
              "mcp_mail_mail_new"):
        assert sp.personal_tool(t, HOME), t
    for t in ("mcp_calendar_list_events", "mcp_calendar_add_event", "mcp_calendar_add_birthday", "mcp_house_lights",
              "mcp_house_todo_add", "vault_search", "read_file", "set_timer", "web_search"):
        assert not sp.personal_tool(t, HOME), t          # the household's own things: its calendar, lists, memory
    assert sp.personal_tool("session_search", HOME)      # what it remembers of a past turn may hold a person's events
    assert sp.personal_tool("mcp_calendar_list_events", PERSONAL) and not sp.personal_tool("cronjob", PERSONAL) \
        and not sp.personal_tool("cronjob_manage", PERSONAL)


def test_the_watch_knows_a_personal_turn_whatever_may_be_said():
    w = sp.Watch(HOME, private_ok=True)
    w.see("mcp_house_lights")
    assert not w.personal
    w.see("mcp_calendar_energy_load")
    assert w.personal and not w.held                     # personal, said aloud all the same (not private enough)
    w2 = sp.Watch(HOME, private_ok=True)
    w2.result("mcp_calendar_list_calendars", '{"result": "{\\"private_calendars\\": 1}"}')
    assert w2.personal and not w2.held                   # a private calendar named: theirs
    w3 = sp.Watch(HOME, private_ok=False)
    w3.see("mcp_mail_mail_new")
    assert w3.held and w3.personal


# ── the person's own chat with Home ─────────────────────────────────────────────────────────────────────────────

class FakeMatrix:
    def __init__(self, rooms=None):
        self.rooms = rooms or {}                          # room -> {user: membership}
        self.made = []

    def login(self, agent):
        return ME, "tok"

    def person(self, username):
        return f"@{username}:example.org"

    def members(self, agent, room):
        got = self.rooms.get(room)
        return dict(got) if got is not None and got.get(ME) == "join" else None

    def joined_rooms(self, agent):
        return [r for r, m in self.rooms.items() if m.get(ME) == "join"]

    def make(self, agent, person):
        room = f"!made{len(self.made)}:example.org"
        self.made.append(person)
        self.rooms[room] = {ME: "join", person: "invite"}
        return room


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def rooms_with(tmp_path, m, clock=None):
    return spv.Rooms(tmp_path / spv.FILE, lambda: m, clock or Clock())


def test_a_room_they_started_with_home_alone_is_found(tmp_path):
    m = FakeMatrix({"!shared:example.org": {ME: "join", ALEX: "join", SAM: "join"},
                    "!dm:example.org": {ME: "join", ALEX: "join"},
                    "!other:example.org": {ME: "join", SAM: "join"}})
    r = rooms_with(tmp_path, m)
    assert r.ensure("household", "alex", "!shared:example.org") == ("!dm:example.org", spv.JOINED)
    assert not m.made and r.ready("household", "alex") == "!dm:example.org"
    assert (tmp_path / spv.FILE).stat().st_mode & 0o777 == 0o600


def test_else_home_makes_it_and_they_are_invited(tmp_path):
    m = FakeMatrix({"!shared:example.org": {ME: "join", ALEX: "join", SAM: "join"}})
    clock = Clock()
    r = rooms_with(tmp_path, m, clock)
    room, state = r.ensure("household", "alex", "!shared:example.org")
    assert state == spv.INVITED and m.made == [ALEX]
    assert r.ready("household", "alex") == ""            # not joined yet: the shared room
    assert r.ensure("household", "alex") == (room, spv.INVITED) and len(m.made) == 1     # never a second one
    m.rooms[room][ALEX] = "join"
    assert r.ready("household", "alex") == room          # joined: theirs from now on
    m.rooms[room][SAM] = "invite"                        # someone else let in: not theirs alone any more
    clock.t += spv.FRESH_S + 1
    assert r.ready("household", "alex") == "" and r.get("household", "alex") == {}


def test_a_room_they_left_is_forgotten(tmp_path):
    m = FakeMatrix()
    r = rooms_with(tmp_path, m)
    room, _ = r.ensure("household", "alex")
    m.rooms[room][ALEX] = "leave"
    assert r.check("household", "alex") == spv.NONE and r.get("household", "alex") == {}


def test_the_switch_is_on_unless_switched_off():
    assert spv.wanted({}) and spv.wanted({"speaker_private": "on"}) and not spv.wanted({"speaker_private": "off"})
    from gateway import dashboard_api
    assert dashboard_api._pref_ok("speaker_private", "off") and not dashboard_api._pref_ok("speaker_private", True)


# ── where the plugin posts ──────────────────────────────────────────────────────────────────────────────────────

def _watch(definition=HOME, who="alex", tools=("mcp_calendar_energy_load",), session="voice-household-pe1-20261204"):
    w = sp.Watch(definition, private_ok=True)
    w.who = who
    for t in tools:
        w.see(t)
    sp.TURNS.start(definition["name"], session, w)
    return session


def _route(app, agent, session):
    async def run():
        got = await spv.route(app, agent, session)
        await asyncio.sleep(0.05)                       # what was left for later
        return got
    return asyncio.run(run())


@pytest.fixture
def app(tmp_path, monkeypatch):
    m = FakeMatrix({"!dm:example.org": {ME: "join", ALEX: "join"}})
    a = {"speaker_rooms": rooms_with(tmp_path, m)}
    a["speaker_rooms"].ensure("household", "alex")
    monkeypatch.setattr(spv, "wanted_by", lambda username: True)
    a["matrix"] = m
    return a


def test_a_personal_request_of_a_recognised_voice_goes_to_their_own_chat(app):
    assert _route(app, "household", _watch()) == "!dm:example.org"


def test_a_household_agents_answer_with_a_persons_events_goes_to_their_own_chat_when_held_or_not(app):
    for ok in (True, False):                              # the phone home, or away: either way theirs alone, never the shared room
        w = sp.Watch(HOME, private_ok=ok)
        w.who = "alex"
        w.see("mcp_calendar_list_events")
        w.result("mcp_calendar_list_events", '{"result": "{\\"people_events\\": 2, \\"events\\": []}"}')
        sp.TURNS.start("household", "voice-household-pe1-ev", w)
        assert w.held == (not ok) and w.personal
        assert _route(app, "household", "voice-household-pe1-ev") == "!dm:example.org"
    w = sp.Watch(HOME, private_ok=False)                  # an unrecognised voice: nothing of it spoken, the shared room
    w.result("mcp_calendar_list_events", '{"result": "{\\"people_events\\": 1}"}')
    sp.TURNS.start("household", "voice-household-pe1-un", w)
    assert w.held and _route(app, "household", "voice-household-pe1-un") == ""


def test_household_wide_or_unrecognised_or_switched_off_stays_in_the_shared_room(app, monkeypatch):
    assert _route(app, "household", _watch(tools=("mcp_house_lights", "mcp_calendar_list_events"))) == ""
    assert _route(app, "household", _watch(who="")) == ""                       # a voice not recognised for certain
    assert _route(app, "pip", _watch(definition=PERSONAL, tools=("mcp_mail_mail_new",))) == ""   # its room is theirs
    assert _route(app, "household", "voice-household-unknown") == ""
    monkeypatch.setattr(spv, "wanted_by", lambda username: False)
    assert _route(app, "household", _watch()) == ""                             # their switch is off


def test_not_joined_yet_the_shared_room_and_the_chat_is_made_for_next_time(app):
    assert _route(app, "household", _watch(who="sam")) == ""
    assert app["matrix"].made == [SAM]                   # made in the background, Sam invited
    room = app["speaker_rooms"].get("household", "sam")["room"]
    app["matrix"].rooms[room][SAM] = "join"
    assert _route(app, "household", _watch(who="sam")) == room


def test_the_fast_home_door_says_where(app, monkeypatch, tmp_path):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import fast_home_api as api
    monkeypatch.setattr(api, "valid", lambda agent, tok, env=None: tok == "good")
    session = _watch()

    async def run():
        a = web.Application()
        a["fast_home"] = object()
        a["speaker_rooms"] = app["speaker_rooms"]
        api.register(a)
        async with TestClient(TestServer(a)) as c:
            r = await c.post(api.PATH, json={"agent": "household", "op": "speaker_held", "session_id": session},
                             headers={"Authorization": "Bearer good"})
            return await r.json()
    assert asyncio.run(run()) == {"held": False, "room": "!dm:example.org"}


# ── at the speaker ──────────────────────────────────────────────────────────────────────────────────────────────

def _recognised(monkeypatch, username="alex"):
    async def identify(app, text):
        return voice_id.Who(voice_id.vp.ME, username=username, name=username.title())
    monkeypatch.setattr(vc.voice_id, "identify", identify)

    async def at_home(username, env=None, clock=None):
        return False
    monkeypatch.setattr(presence, "at_home", at_home)


def test_voice_converse_notes_whose_request_it_was(monkeypatch):
    _recognised(monkeypatch)
    links = FakeLinks(FakeClient([tool("mcp_calendar_energy_load"), ev("run_completed", "A busy week.")]))
    _post(_app(links, HOME), {"text": "how busy am I this week?", "device_id": "pe1"})
    session = links._client.started[-1][1]["session_id"]
    w = sp.TURNS.get("household", session)
    assert w.who == "alex" and w.personal and not w.held


def test_the_held_line_says_your_chat_when_it_goes_there(monkeypatch, tmp_path):
    from gateway import tts
    _recognised(monkeypatch)
    links = FakeLinks(FakeClient([tool("mcp_mail_mail_new"), ev("run_completed", "The bank wrote.")]))
    _, _, out = _post(_app(links, HOME), {"text": "any new email?", "device_id": "pe1"})
    assert tts.unmark(out["speech"])[0] == "That's private: it's in the chat."     # no own chat yet: the shared one
    monkeypatch.setattr(vc, "_own_chat", lambda app, agent, username: True)
    links = FakeLinks(FakeClient([tool("mcp_mail_mail_new"), ev("run_completed", "The bank wrote.")]))
    _, _, out = _post(_app(links, HOME), {"text": "any new email?", "device_id": "pe1"})
    assert tts.unmark(out["speech"])[0] == "That's private, so I've put it in your chat."
    assert sp.held_line("en", True, HOME) == sp.HELD["en"]["chat"]
    assert sp.held_line("en", True, HOME, own_chat=True) == sp.HELD["en"]["yours"]
    assert sp.held_line("en", False, HOME, own_chat=True) == sp.HELD["en"]["chat"]
