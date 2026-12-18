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

PERSONAL = {"name": "juno", "owners": ["alex"], "calendar": {"person": "alex"}}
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
        assert not sp.private_tool(f"mcp_calendar_{name}", HOUSEHOLD), name   # as called; list_events by its result (below)
    for name in ("list_calendars", "add_birthday", "remove_birthday", "add_anniversary", "change_anniversary"):
        assert not sp.private_tool(f"mcp_calendar_{name}", PERSONAL), name


def test_a_persons_agents_memory_of_them_is_private():
    assert sp.private_tool("session_search", PERSONAL) and sp.private_tool("vault_search", PERSONAL)
    assert sp.private_tool("read_file", PERSONAL, "/opt/data/brain/people/alex.md")
    assert sp.private_tool("search_files", PERSONAL, "brain/notes")
    assert not sp.private_tool("read_file", PERSONAL, "/opt/data/skills/cooking/SKILL.md")
    assert sp.private_tool("session_search", HOUSEHOLD)        # what it read of a person's calendar may be in it
    assert not sp.private_tool("vault_search", HOUSEHOLD)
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
    turns.start("juno", "voice-juno-pe1-20261203", w)
    assert turns.held("juno", "voice-juno-pe1-20261203") is False
    w.see("mcp_mail_mail_read")
    assert turns.held("juno", "voice-juno-pe1-20261203") is True                 # seen live, as the tool ran
    assert turns.held("luna", "voice-juno-pe1-20261203") is False                # only that agent's own
    assert turns.held("juno", "voice-juno-pe2-20261203") is False
    turns.start("juno", "voice-juno-pe1-20261203", sp.Watch(PERSONAL, private_ok=False))
    assert turns.held("juno", "voice-juno-pe1-20261203") is False                # the next turn starts afresh
    turns.start("juno", "voice-juno-pe2-20261203", sp.Watch(PERSONAL, private_ok=True))
    now[0] += sp.Turns.KEEP_S + 1
    assert turns.held("juno", "voice-juno-pe1-20261203") is False                # forgotten after a while
    turns.start("juno", "x", w)
    assert set(turns._turns) == {("juno", "x")}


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
    sp.TURNS.start("juno", "voice-juno-pe1-20261203", held)
    sp.TURNS.start("juno", "voice-juno-pe2-20261203", sp.Watch(PERSONAL, private_ok=False))

    async def run():
        app = web.Application()
        app["fast_home"] = object()
        api.register(app)
        out = []
        async with TestClient(TestServer(app)) as c:
            for body, token in (({"session_id": "voice-juno-pe1-20261203"}, "good"),
                                ({"session_id": "voice-juno-pe2-20261203"}, "good"),
                                ({}, "good"),
                                ({"session_id": "voice-juno-pe1-20261203"}, "bad")):
                r = await c.post(api.PATH, json={"agent": "juno", "op": "speaker_held", **body},
                                 headers={"Authorization": f"Bearer {token}"})
                out.append((r.status, await r.json()))
        return out
    try:
        assert asyncio.run(run()) == [(200, {"held": True, "room": ""}), (200, {"held": False, "room": ""}),
                                      (200, {"held": False, "room": ""}),
                                      (403, {"error": "forbidden"})]
    finally:
        sp.TURNS.clear()


# ── private calendars' names (4 Dec): list_calendars naming an event type is held ───────────────────────────────────

SHARED_ONLY = {"private_calendars": 0, "calendars": [
    {"name": "personal", "shows": "Your own calendar", "access": "read and change"},
    {"name": "household", "shows": "Household", "access": "read and change"}], "timezone": "Europe/London"}
WITH_TYPE = {"private_calendars": 1, "calendars": SHARED_ONLY["calendars"] + [
    {"name": "clinic-1a2b", "shows": "Clinic", "access": "read and change", "extra": True, "private": True,
     "colour": "#0ea5e9", "mine": True}], "timezone": "Europe/London"}
LIST = "mcp_calendar_list_calendars"


def preview_of(payload):
    """As hermes puts an MCP tool's result on the run stream: ``{"result": "<text>"}``, its first 500 characters."""
    text = json.dumps({"result": json.dumps(payload, ensure_ascii=False)}, ensure_ascii=False)
    return text if len(text) <= 500 else text[:497] + "..."


def done(name, payload):
    return SimpleNamespace(type="tool_completed", text="", tool=name, preview=preview_of(payload), terminal=False)


def test_a_list_naming_a_private_calendar_is_private():
    assert sp.private_result(LIST, preview_of(WITH_TYPE))
    assert not sp.private_result(LIST, preview_of(SHARED_ONLY))
    assert sp.private_result(LIST, "")                                        # cannot tell: held
    assert sp.private_result(LIST, preview_of({"calendars": []}))             # no count: held
    many = {"private_calendars": 2, "calendars": [{"name": f"c{i}", "shows": "x" * 40} for i in range(30)]}
    assert sp.private_result(LIST, preview_of(many))                          # the count leads: seen though cut
    many["private_calendars"] = 0
    assert not sp.private_result(LIST, preview_of(many))
    assert not sp.private_result("mcp_calendar_list_events", preview_of(WITH_TYPE))   # only list_calendars' result
    assert not sp.private_result("mcp_house_lights", '{"private_calendars": 3}')


def test_the_calendar_service_counts_its_private_calendars_first():
    from tests.unit import test_calendar_service as tcs
    svc = tcs.cs.Service(tcs.FakeDAV(), tcs.agents(), log=lambda m: None, clock=lambda: tcs.NOW)
    out = svc.calendars("gary")
    assert next(iter(out)) == "private_calendars" and out["private_calendars"] == 0
    assert not sp.private_result(LIST, preview_of(out))
    svc.agents["gary"].setdefault("read", {})["clinic"] = {"path": "/gary/clinic/", "label": "Clinic", "extra": True,
                                            "colour": "#0ea5e9", "owner": "gary"}
    out = svc.calendars("gary")
    assert out["private_calendars"] == 1 and [c for c in out["calendars"] if c.get("private")][0]["name"] == "clinic"
    assert sp.private_result(LIST, preview_of(out))


def test_the_watch_holds_on_a_private_list_only_while_private_details_may_not_be_said():
    for definition in (PERSONAL, HOUSEHOLD):
        w = sp.Watch(definition, private_ok=False)
        assert not w.see(LIST) and not w.result(LIST, preview_of(SHARED_ONLY)) and not w.held
        assert w.result(LIST, preview_of(WITH_TYPE)) and w.held
    w = sp.Watch(PERSONAL, private_ok=True)
    assert not w.result(LIST, preview_of(WITH_TYPE)) and not w.held


def test_collect_tells_the_watch_each_result():
    w = sp.Watch(PERSONAL, private_ok=False)
    c = FakeClient([tool(LIST), done(LIST, WITH_TYPE), ev("run_completed", "You have Clinic and Household.")])
    asyncio.run(vc.collect(c, "which calendars?", session_id="s", watch=w))
    assert w.held


def test_a_list_naming_a_private_calendar_is_held_while_the_phone_is_away(monkeypatch):
    sp.TURNS.clear()
    _away(monkeypatch)
    said = "You have your own calendar, Household and Clinic."
    links = FakeLinks(FakeClient([tool(LIST), done(LIST, WITH_TYPE), ev("token", said), ev("run_completed", said)]))
    status, _, out = _post(_app(links, PERSONAL), {"text": "which calendars do I have?", "device_id": "pe1"})
    assert status == 200 and tts.unmark(out["speech"])[0] == "That's private: it's in the chat."
    assert sp.TURNS.held(*_turn_of(links)) is True                              # the chat post alerts: it has it
    sp.TURNS.clear()


def test_a_list_of_shared_calendars_only_is_spoken(monkeypatch):
    _away(monkeypatch)
    said = "Your own calendar and Household."
    links = FakeLinks(FakeClient([tool(LIST), done(LIST, SHARED_ONLY), ev("token", said), ev("run_completed", said)]))
    _, _, out = _post(_app(links, PERSONAL), {"text": "which calendars do I have?", "device_id": "pe1"})
    assert tts.unmark(out["speech"])[0] == said


def test_a_list_naming_a_private_calendar_is_spoken_when_the_phone_is_home(monkeypatch):
    _away(monkeypatch, home=True)
    said = "You have your own calendar, Household and Clinic."
    links = FakeLinks(FakeClient([tool(LIST), done(LIST, WITH_TYPE), ev("token", said), ev("run_completed", said)]))
    _, _, out = _post(_app(links, PERSONAL), {"text": "which calendars do I have?", "device_id": "pe1"})
    assert tts.unmark(out["speech"])[0] == said


def test_streamed_a_list_naming_a_private_calendar_says_only_the_line(monkeypatch):
    sp.TURNS.clear()
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    _away(monkeypatch)
    links = FakeLinks(FakeClient([ev("token", "Let me look. "), tool(LIST), done(LIST, WITH_TYPE),
                                  ev("token", "You have Clinic. "), ev("token", "And Household."),
                                  ev("run_completed", "Let me look. You have Clinic. And Household.")]))
    _, _, text = _post(_app(links, PERSONAL), {"text": "which calendars?", "device_id": "pe1", "stream": True},
                       raw=True)
    said = [tts.unmark(json.loads(x)["speech"])[0] for x in text.splitlines()]
    assert said == ["Let me look.", "That's private: it's in the chat.", "That's private: it's in the chat."]
    assert "Clinic" not in text and sp.TURNS.held(*_turn_of(links)) is True
    sp.TURNS.clear()

    links = FakeLinks(FakeClient([tool(LIST), done(LIST, SHARED_ONLY), ev("token", "Your own calendar and Household. "),
                                  ev("run_completed", "Your own calendar and Household.")]))
    _, _, text = _post(_app(links, PERSONAL), {"text": "which calendars?", "device_id": "pe1", "stream": True},
                       raw=True)
    said = [tts.unmark(json.loads(x)["speech"])[0] for x in text.splitlines()]
    assert "Your own calendar and Household." in said and not any("private" in s for s in said)
    assert sp.TURNS.held(*_turn_of(links)) is False
    sp.TURNS.clear()


def test_a_private_tool_is_private_under_either_form_of_its_name():
    """9 Dec: hermes also writes ``mcp__<server>__<tool>``; mail and a person's calendar are private under both."""
    assert sp.private_tool("mcp__mail__mail_read", PERSONAL) and sp.private_tool("mcp__mail__mail_read", HOUSEHOLD)
    assert sp.private_tool("mcp__calendar__list_events", PERSONAL)
    assert not sp.private_tool("mcp__calendar__list_events", HOUSEHOLD) and not sp.private_tool("mcp__calendar__find_free_time", HOUSEHOLD)
    assert not sp.private_tool("mcp__logos_web__weather", PERSONAL)
    assert sp.private_result("mcp__calendar__list_calendars", "no count here")


# ── the household agent's list_events: private by its result, not as called ──────────────────────────────────────────

EVENTS = "mcp_calendar_list_events"


def _events_preview(n, **more):
    return preview_of({"people_events": n, "from": "2026-11-21 00:00", "until": "2026-11-22 00:00", "events": [], **more})


def test_the_household_agents_list_events_is_private_only_when_it_returned_a_persons_events():
    assert not sp.private_result(EVENTS, _events_preview(0), HOUSEHOLD)           # a day with no personal event, or people: "busy"
    assert sp.private_result(EVENTS, _events_preview(2), HOUSEHOLD)
    assert sp.private_result(EVENTS, preview_of({"events": []}), HOUSEHOLD)       # no count: held
    assert sp.private_result(EVENTS, "", HOUSEHOLD)                               # cannot tell: held
    assert not sp.private_result(EVENTS, _events_preview(0), PERSONAL)            # a person's agent: the tool itself is private
    assert not sp.private_result(EVENTS, _events_preview(5), PERSONAL)


def test_the_four_everyday_speaker_cases_for_the_household_agent():
    from tests.unit import test_calendar_service as tcs
    cs = tcs.cs
    cfg = {"agents": {"household": {"token": "t", "timezone": "Europe/London", "household_agent": True,
                                    "full": {"household": {"path": "/household/calendar/", "label": "Household"}},
                                    "read": {"gary": {"path": "/gary/personal/", "label": "Gary"}}, "busy": {}}}}
    svc = cs.Service(tcs.FakeDAV(), cfg["agents"], log=lambda m: None, clock=lambda: tcs.NOW)
    svc.dav.cals["/gary/personal/"] = {}
    watch = lambda ok: sp.Watch(HOUSEHOLD, private_ok=ok)

    def asked(day, ok, **kw):
        w = watch(ok)
        w.see(EVENTS)
        out = svc.list_events("household", day, **kw)
        w.result(EVENTS, preview_of(out))
        return w

    svc.add_event("household", "household", "Bins", "2026-11-21 08:00")
    for ok in (True, False):                                                      # nobody's personal event that day: spoken as ever
        assert not asked("2026-11-21", ok).held
    svc.dav.put("/gary/personal/t.ics", cs.build_event("t@l", "Trip to Lisbon", tcs.dt.datetime(2026, 11, 21, 10, tzinfo=tcs.LONDON),
                                                       tcs.dt.datetime(2026, 11, 21, 12, tzinfo=tcs.LONDON), False, "", "", tcs.NOW))
    w = asked("2026-11-21", True)                                                 # one, a recognised voice with the phone home: spoken
    assert not w.held and w.personal
    assert asked("2026-11-21", False).held                                        # unrecognised voice, or the phone away: held
    assert not asked("2026-11-21", False, people="busy").held                     # read as busy times: spoken as ever
    assert not asked("2026-11-22", False).held


# ── a call judged by its result is held from its start until a clean result completes it ─────────────────────────────

def test_a_judged_call_is_held_until_a_completed_result_clears_it():
    for definition, name, clean, dirty in ((HOUSEHOLD, EVENTS, _events_preview(0), _events_preview(2)),
                                           (HOUSEHOLD, LIST, preview_of(SHARED_ONLY), preview_of(WITH_TYPE)),
                                           (PERSONAL, LIST, preview_of(SHARED_ONLY), preview_of(WITH_TYPE))):
        w = sp.Watch(definition, private_ok=False)
        w.see(name)
        assert w.held                                           # armed at tool.started
        w.result(name, clean)
        assert not w.held                                       # "what's on today?": a read that returned busy times only
        w = sp.Watch(definition, private_ok=False)
        w.see(name)
        w.result(name, dirty)
        assert w.held
        w = sp.Watch(definition, private_ok=False)
        w.see(name)                                             # tool_failed (or never completed): no result arrives
        assert w.held
        w = sp.Watch(definition, private_ok=True)
        w.see(name)
        assert not w.held                                       # private things may be said


def test_two_calls_need_two_clean_results_and_other_tools_are_not_judged():
    w = sp.Watch(HOUSEHOLD, private_ok=False)
    w.see(EVENTS)
    w.see(EVENTS)
    w.result(EVENTS, _events_preview(0))
    assert w.held
    w.result(EVENTS, _events_preview(0))
    assert not w.held
    w.see("mcp_calendar_find_free_time")
    w.see("mcp_calendar_list_events", "")
    w.result(EVENTS, _events_preview(0))
    assert not sp.Watch(PERSONAL, private_ok=False).held
    p = sp.Watch(PERSONAL, private_ok=False)
    p.see(EVENTS)                                               # a person's agent: the tool itself is private
    assert p.held
