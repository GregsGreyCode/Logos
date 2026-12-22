"""At the speaker: a turn about the house goes out with a short prompt and the speaker's tools only (5 Dec).

Which turns are short (voice_converse.short_mode), what the short prompt says (short_head), what the model guard
sends the model for one (model_guard.short_for_speaker), and the hand-over: a short turn that answers NEED_MORE is
asked again at once with the whole prompt and every tool."""
import json
from datetime import datetime

import pytest

from gateway import claim_guard as cg
from gateway import model_guard as mg
from gateway import presence, tts
from gateway import voice_converse as vc
from gateway import voice_timing as vt
from tests.unit.test_speaker_retry import Runs, tool
from tests.unit.test_voice_converse import FakeLinks, ev
from tests.unit.test_voice_speed import _app, _post

HOME = {"name": "household", "role": "household", "display_name": "Household agent", "speaker_name": "Home",
        "house": {"enabled": True, "domains": ["light", "scene", "todo", "switch", "vacuum"]},
        "calendar": {"enabled": True}}


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    # The fakes here answer a command with no tool call: with firm_second_try on (7 Dec) that is asked once more.
    from gateway import speaker_tests
    speaker_tests.save("firm_second_try", False)
    for name in ("LOGOS_VOICE_AGENT", vc.STREAM_ENV, vc.SHORT_ENV, cg.ENV, cg.RETRY_ENV):
        monkeypatch.delenv(name, raising=False)

    async def at_home(username, env=None, clock=None):
        return True
    monkeypatch.setattr(presence, "at_home", at_home)
    vc._chains.clear()
    yield
    vc._chains.clear()


# ── which turns are short ────────────────────────────────────────────────────────────────────────────────────────

SHORT = ["turn the kitchen lights off", "dim the lounge to 30 percent", "make it cosy in here", "is the hall light on?",
         "hoover the hallway", "over the kitchen", "send the hoover home", "turn the heater plug off",
         "add milk and eggs to the shopping list", "what's on the shopping list?", "take bread off the list",
         "what's on today?", "what's on the calendar tomorrow?", "am I free on Saturday afternoon?",
         "what's the weather tomorrow?", "set a timer for ten minutes", "allume la lumière du salon",
         "éteins tout", "ajoute du lait à la liste de courses", "what time is it?", "tell me a joke"]
FULL = ["read me my email", "any new mail?", "did Alex send me a message?", "tell Alex dinner is ready",
        "remind me to call the plumber at five", "add the dentist to my calendar on Tuesday at 3",
        "move my meeting to Friday", "cancel the appointment tomorrow", "make a note that the boiler was serviced",
        "what's in my brain about the car?", "search the web for train times", "look up the news",
        "how's my energy this week?", "when is Alex's birthday?", "ask Juno to book a table",
        "rappelle-moi d'appeler le plombier", "lis mes courriels", "mets le dentiste dans mon calendrier mardi",
        "remember that the spare key is in the shed"]


@pytest.mark.parametrize("words", SHORT)
def test_house_lists_timers_weather_and_reading_the_calendar_are_short(words):
    assert vc.short_mode(words, thinking=False, env={}) is True


@pytest.mark.parametrize("words", FULL)
def test_words_that_plainly_need_more_keep_the_whole_prompt(words):
    assert vc.short_mode(words, thinking=False, env={}) is False


def test_a_turn_that_thinks_or_the_switch_off_keeps_the_whole_prompt():
    assert vc.short_mode("turn the kitchen lights off", thinking=True, env={}) is False
    for off in ("off", "0", "false", "no", "OFF"):
        assert vc.short_mode("turn the kitchen lights off", thinking=False, env={vc.SHORT_ENV: off}) is False
    assert vc.short_mode("turn the kitchen lights off", thinking=False, env={vc.SHORT_ENV: "on"}) is True


# ── the short prompt ─────────────────────────────────────────────────────────────────────────────────────────────

def test_the_short_prompt_starts_with_the_mark_and_says_what_it_can_do():
    head = vc.short_head(HOME, "household", now=datetime(2026, 12, 5, 19, 30))
    assert head.startswith(vc.SHORT_MARK)
    assert "the lights, scenes, switches and plugs, the robot vacuum, the shared lists, timers, routines, what happened to the last requests, music from Spotify and " \
           "reading the calendar" in head
    assert "You are Home" in head and "Saturday 5 December 2026, 19:30" in head
    assert f"reply with exactly {vc.NEED_MORE} and nothing else" in head
    assert len(head) < 2000                                     # short: a few hundred tokens, not 24,000


def test_the_short_prompt_names_only_what_this_agent_has():
    head = vc.short_head({"name": "juno", "role": "person", "web": {"enabled": True}}, "juno",
                         now=datetime(2026, 12, 5, 9, 0))
    assert ": timers, routines, what happened to the last requests, music from Spotify and the weather." in head and "lights" not in head.split(".")[0] and "You are juno" in head
    head = vc.short_head({"name": "household", "role": "household", "web": {"enabled": True}}, "household")
    assert "weather" not in head.split(".")[0]                  # a household agent that does not reach the reader
    head = vc.short_head({"name": "household", "role": "household", "changes": {"enabled": True}}, "household")
    assert "the weather" in head.split(".")[0]                  # 9 Dec: with the reader (for the changes) it has the weather
    lights = vc.short_head({"house": {"enabled": True}}, "x").split(".")[0]
    assert lights.endswith(": the lights, scenes, timers, routines, what happened to the last requests and music from Spotify")   # the house's default domains


def test_the_guard_and_the_speaker_agree_on_the_mark():
    assert mg.SHORT_MARK == vc.SHORT_MARK
    assert mg.WARM_MARK in vc.INSTRUCTIONS                       # a short turn is still a speaker turn for the queue


# ── what the guard sends the model ───────────────────────────────────────────────────────────────────────────────

def _tool(name):
    return {"type": "function", "function": {"name": name, "description": "x", "parameters": {"type": "object"}}}


TOOLS = ["mcp_house_set_lights", "mcp_house_list_lights", "mcp_house_activate_scene", "mcp_house_set_switches",
         "mcp_house_clean_rooms", "mcp_house_add_items", "set_timer", "list_timers", "cancel_timer",
         "undo_quick_command", "mcp_calendar_list_events", "mcp_calendar_add_event", "mcp_mail_mail_new",
         "mcp_logos_web_weather", "mcp_logos_web_search_web", "session_search", "cronjob", "send_message",
         "skill_view", "say_on_speaker", "mcp_noticeboard_post"]
DOUBLE = ["mcp__house__set_lights", "mcp__calendar__list_events", "mcp__logos_web__weather", "mcp__mail__mail_new",
          "mcp__logos_web__search_web", "set_timer"]           # 9 Dec: the names hermes really sends the model
KEPT = ["mcp_house_set_lights", "mcp_house_list_lights", "mcp_house_activate_scene", "mcp_house_set_switches",
        "mcp_house_clean_rooms", "mcp_house_add_items", "set_timer", "list_timers", "cancel_timer",
        "undo_quick_command", "mcp_calendar_list_events", "mcp_logos_web_weather"]
SOUL = "You are the Household agent. " + "Long soul, memory and skills. " * 200


def _request(system, tools=TOOLS, user="turn the kitchen lights off"):
    return json.dumps({"model": "m", "stream": True, "tool_choice": "auto", "tools": [_tool(t) for t in tools],
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": "earlier"}, {"role": "assistant", "content": "ok"},
                                    {"role": "user", "content": user}]}).encode()


def test_a_short_turn_gets_its_own_prompt_and_the_speakers_tools_only():
    ours = f"{vc.short_head(HOME, 'household')} {vc.INSTRUCTIONS} {vc.SHORT_RULE}"
    body = _request(f"{SOUL}\n\n{ours}")
    out = json.loads(mg.short_for_speaker("/v1/chat/completions", body))
    assert out["messages"][0] == {"role": "system", "content": ours}           # the agent's own prompt is gone
    assert out["messages"][1:] == json.loads(body)["messages"][1:]             # the conversation is untouched
    assert [t["function"]["name"] for t in out["tools"]] == KEPT
    assert out["stream"] is True and out["model"] == "m" and out["tool_choice"] == "auto"
    assert len(mg.short_for_speaker("/v1/chat/completions", body)) < len(body) / 2


def test_anything_else_passes_untouched():
    full = _request(f"{SOUL}\n\n{vc.INSTRUCTIONS} {vc.SHORT_RULE}")            # a speaker turn that is not short
    assert mg.short_for_speaker("/v1/chat/completions", full) is full
    chat = _request(SOUL, user=f"what does '{vc.SHORT_MARK}' mean?")           # the words in a message, not the prompt
    assert mg.short_for_speaker("/v1/chat/completions", chat) is chat
    short = _request(f"{SOUL}\n\n{vc.SHORT_MARK}: the lights.")
    assert mg.short_for_speaker("/v1/models", short) is short                  # not a chat request
    assert mg.short_for_speaker("/v1/chat/completions", b"not json " + vc.SHORT_MARK.encode()) == \
        b"not json " + vc.SHORT_MARK.encode()


def test_with_none_of_the_speakers_tools_it_asks_with_no_tools():
    body = _request(f"{SOUL}\n\n{vc.SHORT_MARK}: timers.", tools=["session_search", "cronjob"])
    out = json.loads(mg.short_for_speaker("/v1/chat/completions", body))
    assert "tools" not in out and "tool_choice" not in out


def test_the_speakers_tools():
    assert mg.speaker_tool(_tool("mcp_house_tick_items")) and mg.speaker_tool({"name": "set_timer"})
    assert not mg.speaker_tool(_tool("mcp_calendar_add_event")) and not mg.speaker_tool(_tool("mcp_mail_mail_read"))
    assert not mg.speaker_tool(None) and not mg.speaker_tool("set_timer")


# ── the turn at the speaker ─────────────────────────────────────────────────────────────────────────────────────

def ask(runs, text, body=None, timings=None, raw=False, definition=HOME):
    client = Runs(*runs)
    links = FakeLinks(client)
    links._client = client
    status, _, out = _post(_app(links, definition, timings=timings), {"text": text, "device_id": "pe1", **(body or {})},
                           raw=raw)
    assert status == 200
    return client, out


def said(out):
    return tts.unmark(out["speech"])[0]


def test_a_house_turn_goes_out_short_and_a_mail_turn_does_not():
    t = vt.Timings(None)
    client, out = ask([[ev("run_completed", "Kitchen lights off.")]], "turn the kitchen lights off please", timings=t)
    kw = client.started[0][1]
    assert kw["instructions"].startswith(vc.SHORT_MARK) and vc.INSTRUCTIONS[:60] in kw["instructions"]
    assert said(out) == "Kitchen lights off." and t.rows[-1].get("short") is True
    vc._chains.clear()
    client, _ = ask([[ev("run_completed", "Two new emails.")]], "any new mail?", timings=t)
    assert vc.SHORT_MARK not in client.started[0][1]["instructions"] and "short" not in t.rows[-1]


def test_switched_off_every_turn_keeps_the_whole_prompt(monkeypatch):
    monkeypatch.setenv(vc.SHORT_ENV, "off")
    client, _ = ask([[ev("run_completed", "Kitchen lights off.")]], "turn the kitchen lights off please")
    assert vc.SHORT_MARK not in client.started[0][1]["instructions"]


def test_a_short_turn_that_needs_more_is_asked_again_with_every_tool(caplog):
    caplog.set_level("INFO")
    t = vt.Timings(None)
    client, out = ask([[ev("token", vc.NEED_MORE), ev("run_completed", vc.NEED_MORE)],
                       [ev("run_completed", "The kitchen light is on, and the bins go out tonight.")]],
                      "is the kitchen light on and what goes out tonight", timings=t)
    (t1, k1), (t2, k2) = client.started
    assert t1 == t2 and k1["session_id"] == k2["session_id"]                  # the same request, the same conversation
    assert k1["instructions"].startswith(vc.SHORT_MARK) and vc.SHORT_MARK not in k2["instructions"]
    assert k2["instructions"] == k1["instructions"][len(vc.short_head(HOME, "household")) + 1:]
    assert said(out) == "The kitchen light is on, and the bins go out tonight."
    assert t.rows[-1].get("handed_over") is True and "short" not in t.rows[-1]
    assert "asked again with every tool" in caplog.text and "kitchen" not in caplog.text   # never the words


def test_the_marker_is_never_said_aloud():
    """Asked again, and that fails too (or the marker comes back): the speaker says it went wrong, not the marker."""
    _, out = ask([[ev("run_completed", vc.NEED_MORE)], [ev("run_completed", vc.NEED_MORE)]], "turn the lights off")
    assert vc.NEED_MORE not in said(out) and said(out) == vc.FAILED


def test_the_hand_over_is_counted_for_the_metrics():
    links = FakeLinks(Runs([ev("run_completed", vc.NEED_MORE)], [ev("run_completed", "Done.")]))
    make = _app(links, HOME)
    app = {}

    def keep():
        a = make()
        app["a"] = a
        return a
    _post(keep, {"text": "turn the lights off", "device_id": "pe1"})
    assert 'logos_voice_handed_over_total{agent="household"} 1' in app["a"]["voice_stats"].render()


def lines_of(text):
    return [json.loads(x) for x in text.splitlines() if x.strip()]


def test_streamed_the_marker_is_never_spoken_and_the_full_answer_is(monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    client, text = ask([[ev("token", "[need "), ev("token", "more]"), ev("run_completed", vc.NEED_MORE)],
                        [ev("token", "The hall light is on. "), ev("token", "The bins go out tonight."),
                         ev("run_completed", "The hall light is on. The bins go out tonight.")]],
                       "is the hall light on", body={"stream": True}, raw=True)
    lines = lines_of(text)
    spoken = [tts.unmark(x["speech"])[0] for x in lines if x["type"] == "speech" and not x.get("filler")]
    assert spoken == ["The hall light is on.", "The bins go out tonight."]
    assert len(client.started) == 2 and vc.SHORT_MARK not in client.started[1][1]["instructions"]
    assert lines[-1]["type"] == "end" and vc.NEED_MORE not in tts.unmark(lines[-1]["speech"])[0]


def test_a_retry_with_thinking_after_a_short_turn_has_the_whole_prompt(monkeypatch):
    async def post_unbacked(*a, **k):
        return True
    monkeypatch.setattr(vc, "post_unbacked", post_unbacked)
    client, out = ask([[ev("run_completed", "Hoovering the hall now.")],
                       [ev("run_completed", "The robot is busy.")]], "hoover the hall")
    (_, k1), (_, k2) = client.started
    assert k1["instructions"].startswith(vc.SHORT_MARK)
    assert vc.SHORT_MARK not in k2["instructions"] and vc.THINK_RULE in k2["instructions"]


def test_the_guard_keeps_the_speakers_tools_under_the_names_hermes_sends():
    """9 Dec: hermes names an MCP tool ``mcp__<server>__<tool>`` on the wire; the short list had one underscore, so a
    short turn went out without the weather, the calendar and the house tools."""
    kept = [n for n in DOUBLE if mg.speaker_tool({"type": "function", "function": {"name": n}})]
    assert kept == ["mcp__house__set_lights", "mcp__calendar__list_events", "mcp__logos_web__weather", "set_timer"]


def test_the_short_prompt_tells_the_household_agent_how_to_read_a_named_persons_plans():
    cal = {"enabled": True}
    head = vc.short_head({"name": "household", "role": "household", "calendar": cal}, "household")
    assert 'list_events with people "full"' in head
    assert "list_events" not in vc.short_head({"name": "juno", "role": "person", "calendar": cal}, "juno")
    assert "list_events" not in vc.short_head({"name": "household", "role": "household"}, "household")      # no calendar tool
    assert len(vc.short_head({"name": "household", "role": "household", "calendar": cal}, "household")) < 2000


def test_a_speaker_turn_at_the_service_gets_busy_times_unless_it_asks_full():
    """The short prompt leaves out the soul, so the default is the service's: busy times for a speaker ticket."""
    from tests.unit import test_household_agent_origin as o
    cfg, svc = o.service()
    plain = o.call(svc, o.ticket("speaker:pe1"))
    assert plain["people_events"] == 0 and plain["events"] == []
    assert o.call(svc, o.ticket("speaker:pe1"), people="full")["people_events"] == 2


# ── a short turn that says it cannot, and a request that names a brain page (22 Dec) ──────────────────────────────

NO_ACCESS = "I don't have access to information about the boiler. I can only help with lights and timers."


def test_what_gives_up_and_what_does_not():
    for a in (NO_ACCESS, "I’m not sure when that is.", "I do not know that.", "I can't help with that.",
              "Je ne sais pas.", "Je n'ai pas accès à cette information."):
        assert vc.gives_up(a), a
    for a in ("Kitchen lights off.", "You don't have any timers running.", "Nothing on the calendar today.",
              "The heating is not set up, so I can't help with that.", "Le chauffage n'est pas configuré.", "I'm not sure which light you mean, the kitchen or the hall?", ""):
        assert not vc.gives_up(a), a


def test_a_short_turn_that_says_it_has_no_access_is_asked_again_with_every_tool(caplog, monkeypatch):
    notes = []

    async def post_unbacked(*a, **k):
        notes.append(k.get("note"))
        return True
    monkeypatch.setattr(vc, "post_unbacked", post_unbacked)
    caplog.set_level("INFO")
    t = vt.Timings(None)
    client, out = ask([[ev("run_completed", NO_ACCESS)], [ev("run_completed", "In March.")]],
                      "when was the boiler last serviced", timings=t)
    (t1, k1), (t2, k2) = client.started
    assert k1["session_id"] == k2["session_id"]
    assert k1["instructions"].startswith(vc.SHORT_MARK) and vc.SHORT_MARK not in k2["instructions"]
    assert k2["instructions"] == k1["instructions"][len(vc.short_head(HOME, "household")) + 1:]
    assert t2 != t1 and t2 == f"{t1}\n\n{vc.NO_ACCESS_NOTE}"
    assert said(out) == "In March." and t.rows[-1].get("handed_over") is True
    assert notes == [vc.no_access_chat_note(NO_ACCESS)] and notes[0].startswith("Not said aloud: “I don't have access")
    assert "said it could not" in caplog.text and "boiler" not in caplog.text            # never the words


def test_it_is_said_as_it_is_when_a_tool_was_called_or_the_thing_is_not_set_up_or_the_switch_is_off():
    from gateway import speaker_tests
    client, out = ask([[tool("mcp_calendar_list_events"),
                        ev("run_completed", "I don't see anything about that on the calendar.")]], "what's on today")
    assert len(client.started) == 1 and said(out).startswith("I don't see anything")
    vc._chains.clear()
    client, out = ask([[ev("run_completed", "The heating is not set up, so I can't help with that.")]],
                      "what's the heating at")
    assert len(client.started) == 1
    vc._chains.clear()
    client, out = ask([[ev("run_completed", "I'm not sure.")]], "is the balcony light on?")     # the short turn's own tools
    assert len(client.started) == 1
    vc._chains.clear()
    speaker_tests.save("no_access_full", False)
    client, out = ask([[ev("run_completed", NO_ACCESS)]], "when was the boiler last serviced")
    assert len(client.started) == 1 and said(out).startswith("I don't have access")


def test_streamed_a_first_sentence_that_gives_up_is_not_spoken(monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    client, text = ask([[ev("token", "I don't have access to that. "), ev("token", "Sorry."),
                         ev("run_completed", "I don't have access to that. Sorry.")],
                        [ev("token", "In March."), ev("run_completed", "In March.")]],
                       "when was the boiler last serviced", body={"stream": True}, raw=True)
    spoken = [tts.unmark(x["speech"])[0] for x in lines_of(text) if x["type"] == "speech" and not x.get("filler")]
    assert spoken == ["In March."] and len(client.started) == 2


def test_the_words_that_name_a_brain_page():
    words = vc.topic_words([{"path": "topics/boiler-service.md"}, {"path": "topics/lessons.md"}, {"path": "people/sam.md"},
                            {"path": "projects/House/Kitchen refit.md"}, {"path": "daily/2026-12-03.md"},
                            {"path": "topics/2026-plans.md"}, {"path": "lists.md"}])
    assert words == {"boiler", "service", "kitchen", "refit"}
    assert vc.names_topic("When do the boilers get looked at?", words)
    assert vc.names_topic("how is the refit going", words)
    assert not vc.names_topic("what's on the shopping list", words) and not vc.names_topic("anything", frozenset())


def test_a_request_that_names_a_brain_page_is_not_short_and_a_command_still_is(monkeypatch):
    import time as _time
    monkeypatch.setitem(vc._topics, "household", (_time.monotonic(), frozenset({"boiler", "service", "kitchen"})))
    t = vt.Timings(None)
    client, out = ask([[ev("run_completed", "In March.")]], "when was the boiler last serviced", timings=t)
    assert vc.SHORT_MARK not in client.started[0][1]["instructions"] and "short" not in t.rows[-1]
    vc._chains.clear()
    client, _ = ask([[ev("run_completed", "Kitchen lights off.")]], "turn the kitchen lights off please", timings=t)
    assert client.started[0][1]["instructions"].startswith(vc.SHORT_MARK)
    vc._chains.clear()
    from gateway import speaker_tests
    speaker_tests.save("brain_topics_full", False)
    client, _ = ask([[ev("run_completed", "In March.")]], "when was the boiler last serviced", timings=t)
    assert client.started[0][1]["instructions"].startswith(vc.SHORT_MARK)


def test_the_brain_page_names_are_read_once_and_kept(monkeypatch):
    import asyncio
    from gateway import brain_reader
    calls = []

    def list_index(runtime, agent):
        calls.append(agent)
        return {"pages": [{"path": "topics/boiler-service.md"}]}
    monkeypatch.setattr(brain_reader, "list_index", list_index)
    monkeypatch.setattr(vc, "_topics", {})

    class Backend:
        runtime = object()

    async def go():
        app = {"sandbox_backend": Backend()}
        first = await vc.topic_words_for(app, "household")
        return first, await vc.topic_words_for(app, "household"), await vc.topic_words_for({}, "other")
    first, second, none = asyncio.run(go())
    assert first == second == {"boiler", "service"} and calls == ["household"] and none == frozenset()
