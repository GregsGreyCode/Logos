"""The agent knows it may have misheard, and a command that did nothing gets one firmer try (7 Dec, gateway/misheard.py).

Speaker tests misheard_context and firm_second_try. The three live failures of 7 Dec: "Turn off Balk." (a routine
tried three times, then "I don't have the ability to turn off devices by name like Balk"), "Turn on kitchen to a
hundred percent." (routines, a 5-second timer, "full brightness" claimed) and "It's not a one minute timer" (the timers
listed). Every name here is a generic placeholder.
"""
import asyncio
import copy
import json
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import claim_guard as cg
from gateway import fast_home as fh
from gateway import fast_home_api as api
from gateway import house_service as hs
from gateway import meaning, misheard, presence, request_record, speaker_tests, tts
from gateway import voice_converse as vc
from gateway import voice_timing as vt
from tests.unit.test_fast_home import HA, lamp, rpc


# ── a small house ────────────────────────────────────────────────────────────────────────────

STATES = [lamp("light.balcony", "Balcony light"), lamp("light.kitchen_ceiling", "Kitchen ceiling"),
          lamp("light.kitchen_counter", "Kitchen counter"), lamp("light.lounge_lamp", "Lounge lamp", "on", 50)]
AREAS = {"light.balcony": "Balcony", "light.kitchen_ceiling": "Kitchen", "light.kitchen_counter": "Kitchen",
         "light.lounge_lamp": "Lounge"}
HOUSEHOLD = {"name": "household", "role": "household", "owners": ["sam"], "model": {},
             "house": {"enabled": True, "domains": ["light", "scene"]}}


def ws(url, token, types):
    return [[{"area_id": a.lower(), "name": a} for a in sorted(set(AREAS.values()))],
            [{"entity_id": e, "area_id": a.lower(), "platform": "hue"} for e, a in AREAS.items()], []]


def house():
    ha = HA(STATES)
    svc = hs.Service(hs.HomeAssistant("http://192.0.2.10", "ha-token", http=ha, ws=ws),
                     {"household": {"token": "tok-house", "domains": ["light", "scene"], "exclude": []}},
                     log=lambda m: None, sleep=lambda s: None)
    return svc, ha


class Missing(api.FastHome):
    """Quick commands that miss the words heard (as they did on 7 Dec), and do any others (a yes to a guess)."""

    def __init__(self, *a, miss=(), **kw):
        super().__init__(*a, **kw)
        self.miss = set(miss)

    def attempt(self, agent, text, *a, **kw):
        return api.Result() if text in self.miss else super().attempt(agent, text, *a, **kw)


def fast(tmp_path, miss=()):
    svc, ha = house()
    f = Missing({"HOME": str(tmp_path)}, caller=rpc(svc), words=lambda: [], miss=miss)
    f.definition = lambda agent: HOUSEHOLD
    return f, ha


def catalogue():
    svc, _ = house()
    return fh.Catalogue.build(svc.fast_index("household"))


# ── a fake agent ─────────────────────────────────────────────────────────────────────────────

def ev(type_, text="", tool="", preview=""):
    return SimpleNamespace(type=type_, text=text, tool=tool, preview=preview,
                           terminal=type_ in ("run_completed", "run_failed", "run_cancelled", "run_interrupted"))


def tool(name, preview=""):
    return [ev("tool_started", tool=name), ev("tool_completed", tool=name, preview=preview)]


def answer(words):
    return [ev("token", words), ev("run_completed", words)]


class Runs:
    """Answers each run with the next list of events."""

    def __init__(self, *runs):
        self.runs, self.started = list(runs), []

    async def start_run(self, text, **kw):
        self.started.append((text, kw))
        return f"run-{len(self.started)}"

    async def stream_events(self, run_id):
        for e in self.runs[int(run_id.split("-")[1]) - 1]:
            yield e

    async def get_session(self, sid):
        return {}


class Links:
    def __init__(self, client):
        self._client = client
        self.runtime = SimpleNamespace(load=lambda name: dict(HOUSEHOLD), runner=SimpleNamespace(http=None))

    async def health(self, name):
        pass

    async def client(self, name):
        return self._client


@pytest.fixture(autouse=True)
def _fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    for name in ("LOGOS_VOICE_AGENT", vc.STREAM_ENV, cg.ENV, cg.RETRY_ENV):
        monkeypatch.delenv(name, raising=False)

    async def at_home(username, env=None, clock=None):
        return True
    monkeypatch.setattr(presence, "at_home", at_home)
    for d in (vc._chains, vc._guessed, vc._asked_last, vc._failed, vc._asked_back):
        d.clear()
    # 7 Dec's understanding, before the fixes that would now catch these words before the agent.
    for sid in ("clipped_names", "names_by_sound", "meaning_match", "timer_garbled_start"):
        speaker_tests.save(sid, False)
    yield
    for d in (vc._chains, vc._guessed, vc._asked_last, vc._failed, vc._asked_back):
        d.clear()


@pytest.fixture
def notes(monkeypatch):
    got = []

    async def post_unbacked(app, agent, definition, heard, said, family, username="", retried=False, note=""):
        got.append(note or family)
        return True
    monkeypatch.setattr(vc, "post_unbacked", post_unbacked)
    return got


def speak(tmp_path, client, *texts, miss=None, stream=False, records=None, timings=None):
    """Each text said to the speaker in turn; their answers (JSON, or the stream's lines)."""
    f, ha = fast(tmp_path, miss=texts if miss is None else miss)

    def make():
        a = web.Application()
        a["agent_links"] = Links(client)
        a["fast_home"] = f
        vc.register(a)
        a["voice_timings"] = timings if timings is not None else vt.Timings(None)
        if records is not None:
            a[request_record.KEY] = records
        return a

    async def run():
        out = []
        async with TestClient(TestServer(make())) as c:
            for t in texts:
                r = await c.post(vc.PATH, json={"text": t, "device_id": "pe1", **({"stream": True} if stream else {})},
                                 headers={"Authorization": f"Bearer {vc.token()}"})
                assert r.status == 200
                body = await r.text()
                out.append([json.loads(x) for x in body.splitlines()] if stream else json.loads(body))
        return out
    return asyncio.run(run()), ha


def said(out):
    return tts.unmark(out["speech"])[0]


BALK = "Turn off Balk."
EXCUSE = "I don't have the ability to turn off devices by name like Balk."
ROUTINE = tool("mcp_logos_change_routine", '{"done": true}')


# ── 1. the agent knows it may have misheard ──────────────────────────────────────────────────

def test_the_house_names_rooms_first_and_at_most_the_cap():
    cat = catalogue()
    names = fh.house_names(cat)
    assert list(names) == ["rooms", "lights"] and names["rooms"] == ["Balcony", "Kitchen", "Lounge"]
    assert "Balcony light" in names["lights"]
    assert sum(len(v) for v in fh.house_names(cat, cap=4).values()) == 4 and fh.house_names(cat, cap=4)["rooms"]


def test_near_misses_are_ranked_and_never_for_a_question_or_a_not():
    cat = catalogue()
    got = meaning.near(BALK, cat)
    assert [g.does for g in got] == ["balcony light off"] and got[0].command == "turn off Balcony"
    assert got[0].name == "the balcony light" and got[0].plain == "Balcony"
    assert [g.does for g in meaning.near("Turn on kitchen to a hundred percent.", cat)] == ["kitchen lights at 100%"]
    assert [g.does for g in meaning.near("Éteins le balk", cat)] == ["balcony light off"]
    for words in ("Is the balcony light on?", "don't turn off the balk", "It's not a one minute timer",
                  "turn off the balk and set a timer", "tell me a joke", "I'm off to bed", ""):
        assert meaning.near(words, cat) == [], words


def test_the_note_ends_the_persons_turn_never_the_instructions(tmp_path, notes):
    c = Runs(tool("mcp_house_set_lights") + answer("Balcony light off."))
    (out,), _ = speak(tmp_path, c, BALK)
    text, kw = c.started[0]
    words, note = text.split("\n\n", 1)
    assert words == BALK and note.startswith(misheard.NOTE_PREFIX) and note.endswith("]")
    assert "may be misheard or cut off" in note and "rooms: Balcony, Kitchen, Lounge" in note
    assert "set_lights or activate_scene" in note and "Set a timer only when one is asked for." in note
    assert "Logos's closest guesses: balcony light off." in note
    assert misheard.NOTE_PREFIX not in kw["instructions"] and len(c.started) == 1 and said(out) == "Balcony light off."
    assert len(note.split()) < 120


def test_the_note_is_marked_as_logos_s_like_the_plugins_notes():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos_note.py"
    spec = importlib.util.spec_from_file_location("logos_note_misheard", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.PREFIX == misheard.NOTE_PREFIX
    assert mod.without_notes(f"[Speaker: Sam] {BALK}\n\n{misheard.NOTE_PREFIX}names]") == f"[Speaker: Sam] {BALK}"
    assert mod.without_notes("plain words") == "plain words"


def test_in_french_the_note_is_french():
    ctx = misheard.Context({"rooms": ["Balcony"]}, meaning.near("Éteins le balk", catalogue()))
    note = misheard.note("fr", ctx, ["light", "scene"])
    assert "reconnaissance vocale" in note and "pièces : Balcony" in note and "Suppositions de Logos" in note
    assert "minuteur" in note


def test_switched_off_no_note(tmp_path, notes):
    speaker_tests.save("misheard_context", False)
    c = Runs(tool("mcp_house_set_lights") + answer("Balcony light off."))
    speak(tmp_path, c, BALK)
    assert c.started[0][0] == BALK


# ── 2. a failed command gets one firmer try ──────────────────────────────────────────────────

def test_balk_the_routine_and_the_excuse_then_done(tmp_path, notes, caplog):
    caplog.set_level("INFO")
    records, timings = request_record.Records(None), vt.Timings(None)
    c = Runs(ROUTINE * 3 + answer(EXCUSE), tool("mcp_house_set_lights") + answer("Balcony light off."))
    (out,), _ = speak(tmp_path, c, BALK, records=records, timings=timings)
    assert said(out) == "Balcony light off." and out["continue"] is False and len(c.started) == 2
    (first, kw1), (again, kw2) = c.started
    assert kw1["session_id"] == kw2["session_id"]                               # the same conversation
    assert again.startswith(BALK + "\n\n" + misheard.NOTE_PREFIX + "Once more, firmly.")
    for bit in (f"The words heard were “{BALK}”", "may be misheard or cut off", f"Your answer was “{EXCUSE}”",
                "no tool changed anything", "Logos's closest guesses: balcony light off.", "ask them one short question",
                "No excuses, no routines.", "No timers"):
        assert bit in again, bit
    agent = next(s for s in records.rows[-1]["path"] if s["stage"] == "agent")
    assert agent["second_try"] == "done" and "second_s" in agent and records.rows[-1]["outcome"] == "answered"
    assert "second_try" in timings.rows[-1] or "second_s" in timings.rows[-1]
    assert "firm second try: done" in caplog.text and "Balk" not in caplog.text
    assert len(notes) == 1 and "asked once more, firmly" in notes[0]


def test_kitchen_a_hundred_percent_claimed_then_done(tmp_path, notes, monkeypatch):
    first = ROUTINE * 4 + tool("mcp_logos_set_timer") + answer("The kitchen lights are now at full brightness.")
    done = tool("mcp_house_set_lights") + answer("Kitchen lights at full brightness.")
    # claim_guard's own retry (with thinking) takes it: no firm try on top.
    c = Runs(first, done)
    (out,), _ = speak(tmp_path, c, "Turn on kitchen to a hundred percent.")
    assert said(out) == "Kitchen lights at full brightness." and len(c.started) == 2
    assert "Once more, firmly" not in c.started[1][0]
    # Without that retry, the firm try does it.
    monkeypatch.setenv(cg.RETRY_ENV, "off")
    vc._chains.clear()
    c = Runs(first, done)
    (out,), _ = speak(tmp_path, c, "Turn on kitchen to a hundred percent.")
    assert said(out) == "Kitchen lights at full brightness." and len(c.started) == 2
    assert "You said “The kitchen lights are now at full brightness.” without doing it" in c.started[1][0]
    assert "Logos's closest guesses: kitchen lights at 100%." in c.started[1][0]


def test_a_garbled_timer_listed_then_set(tmp_path, notes):
    c = Runs(tool("mcp_logos_list_timers") + answer("You have no timers running."),
             tool("mcp_logos_set_timer") + answer("One minute timer, starting now."))
    (out,), _ = speak(tmp_path, c, "It's not a one minute timer")
    assert said(out) == "One minute timer, starting now." and len(c.started) == 2
    assert "They asked for a timer: set it with set_timer." in c.started[1][0]


def test_a_reply_to_its_own_question_is_judged_with_the_question(tmp_path, notes, monkeypatch):
    # 8 Dec: heard "Balcony.", asked "Would you like me to turn on the balcony light?", the reply "I meant that.", and
    # "I will turn on the Balcony light for you. It's now on." with no call: the reply alone is no command.
    monkeypatch.setenv(cg.RETRY_ENV, "off")
    c = Runs(answer("Would you like me to turn on the balcony light, or did you mean something else?"),
             answer("I will turn on the Balcony light for you. It's now on."),
             tool("mcp_house_set_lights") + answer("Balcony light on."))
    (first, out), _ = speak(tmp_path, c, "Balcony.", "I meant that.")
    assert first["continue"] is True
    assert said(out) == "Balcony light on." and len(c.started) == 3
    assert "Would you like me to turn on the balcony light" in c.started[2][0]      # the firm note quotes the question
    assert cg.claims("I will turn on the Balcony light for you. It's now on.") == ["light"]
    assert cg.claims("It's now on.") == []


def test_a_reply_that_turns_its_question_down_is_judged_alone(tmp_path, notes, monkeypatch):
    # 19 Dec: "humidity" heard as "humility", the agent offered to check what the heating "is currently set to", and
    # the reply "No, I was asking about humidity" was read as a command by the question's "set": its right answer was
    # replaced by "Sorry, I couldn't do that."
    monkeypatch.setenv(cg.RETRY_ENV, "off")
    q = ("I think you might mean target temperature for a room. Would you like me to check what your heating is "
         "currently set to?")
    right = "A good indoor humidity level is usually between 30 and 50 percent."
    c = Runs(answer(q), answer(right), answer("I don't have a humidity control system set up in the house."))
    (first, out), _ = speak(tmp_path, c, "What is a good target humility for a room?",
                            "No, I was asking about humidity")
    assert first["continue"] is True
    assert said(out) == right and len(c.started) == 2
    assert misheard.judged(q, "No, I was asking about humidity") == "No, I was asking about humidity"
    assert misheard.judged(q, "Non, je parlais de l'humidité").startswith("Non")
    assert misheard.judged(q, "I meant that.") == f"{q} I meant that."
    assert misheard.judged(q, "Nothing else.") == f"{q} Nothing else."          # "no…" inside a word declines nothing
    assert misheard.judged("", "Balcony.") == "Balcony."
    assert misheard.command_like(misheard.judged(q, "No, turn the kitchen light on"))    # a command after the no


def test_a_question_back_keeps_listening(tmp_path, notes):
    records = request_record.Records(None)
    c = Runs(ROUTINE + answer(EXCUSE), answer("Did you mean the balcony light?"))
    (out,), _ = speak(tmp_path, c, BALK, records=records)
    assert said(out) == "Did you mean the balcony light?" and out["continue"] is True
    assert next(s for s in records.rows[-1]["path"] if s["stage"] == "agent")["second_try"] == "asked"


def test_still_nothing_the_honest_line_then_a_yes_does_the_guess(tmp_path, notes):
    records = request_record.Records(None)
    c = Runs(ROUTINE + answer(EXCUSE), answer("I can't control that."))
    (out, yes), ha = speak(tmp_path, c, BALK, "Yes.", miss={BALK}, records=records)
    assert said(out) == "Sorry, I couldn't do that. Did you mean the balcony light?" and out["continue"] is True
    assert len(c.started) == 2                                                  # the yes never reached the agent
    assert said(yes) == "Done: balcony light off." and yes["continue"] is False
    assert ha.calls and ha.calls[-1][0] == "light/turn_off" and "light.balcony" in ha.calls[-1][1]["entity_id"]
    first = records.rows[0]
    assert first["outcome"] == "not_answered" and first["reason"] == "not_done"
    assert next(s for s in first["path"] if s["stage"] == "agent")["second_try"] == "failed"
    assert "did nothing for a command" in request_record.detail(first, "Home")
    assert "asked once more, it still did nothing" in " ".join(request_record.steps(first, "Home"))
    assert any("the speaker said “Sorry, I couldn't do that." in n for n in notes)


def test_a_no_to_the_guess_ends_it(tmp_path, notes):
    c = Runs(ROUTINE + answer(EXCUSE), answer("I can't control that."))
    (_, no), ha = speak(tmp_path, c, BALK, "No.", miss={BALK})
    assert said(no) == "Okay." and no["continue"] is False and len(c.started) == 2 and not ha.calls


def test_with_no_guess_the_honest_line_alone(tmp_path, notes):
    c = Runs(answer("I can't do that right now."), answer("I still can't."))
    (out,), _ = speak(tmp_path, c, "turn off the zorblax")
    assert said(out) == "Sorry, I couldn't do that." and out["continue"] is False and len(c.started) == 2


def test_after_claim_guards_retry_no_third_try(tmp_path, notes):
    """The DENIED retry ran and still failed: straight to the honest line, one extra attempt in all."""
    c = Runs(answer("There is no balcony light."), answer("There is no Balk light here."), answer("unused"))
    (out,), _ = speak(tmp_path, c, "turn off the balcony light please")
    assert len(c.started) == 2 and said(out).startswith("Sorry, I couldn't do that.")
    assert vc.THINK_RULE in c.started[1][1]["instructions"]                    # that one was claim_guard's


def test_never_for_a_question_chit_chat_a_success_or_a_not(tmp_path, notes):
    for words, events in (
            ("Is the balcony light on?", answer("I'm not sure.")),
            ("Tell me a joke.", answer("Why did the lamp go to school? To get brighter.")),
            (BALK, tool("mcp_house_set_lights") + answer("Done.")),
            ("Don't turn off the balcony.", answer("Okay, I'll leave it.")),
            ("What's the weather like?", answer("Sunny all day."))):
        vc._chains.clear()
        c = Runs(events, answer("SECOND"))
        (out,), _ = speak(tmp_path, c, words)
        assert len(c.started) == 1 and "SECOND" not in said(out), words


def test_too_little_time_left_the_honest_line_at_once(tmp_path, notes, monkeypatch):
    monkeypatch.setattr(misheard, "FIRM_MIN_S", vc.WAIT_S + 1)
    c = Runs(ROUTINE + answer(EXCUSE), answer("unused"))
    (out,), _ = speak(tmp_path, c, BALK)
    assert len(c.started) == 1 and said(out) == "Sorry, I couldn't do that. Did you mean the balcony light?"


def test_a_slow_second_try_goes_to_the_chat(tmp_path, notes, monkeypatch):
    class Slow(Runs):
        async def stream_events(self, run_id):
            if run_id == "run-2":
                await asyncio.sleep(0.5)
            async for e in super().stream_events(run_id):
                yield e
    monkeypatch.setattr(vc, "WAIT_S", 6.0)
    monkeypatch.setattr(misheard, "FIRM_MIN_S", 1.0)
    c = Slow(ROUTINE + answer(EXCUSE), answer("Balcony light off."))
    real = vc.collect

    async def short(client, text, **kw):
        if "Once more, firmly" in text:
            kw["wait"] = 0.1
        return await real(client, text, **kw)
    monkeypatch.setattr(vc, "collect", short)
    (out,), _ = speak(tmp_path, c, BALK)
    assert said(out) == vc.SLOW and len(c.started) == 2


def test_switched_off_the_excuse_is_said_as_before(tmp_path, notes):
    speaker_tests.save("firm_second_try", False)
    c = Runs(ROUTINE * 3 + answer(EXCUSE), answer("unused"))
    (out,), _ = speak(tmp_path, c, BALK)
    assert said(out) == EXCUSE and len(c.started) == 1


def test_in_french(tmp_path, notes):
    c = Runs(ROUTINE + answer("Je ne peux pas faire ça."), answer("Je ne peux toujours pas."))
    (out,), _ = speak(tmp_path, c, "Éteins le balk")
    first, again = c.started[0][0], c.started[1][0]
    assert "reconnaissance vocale" in first and "Answer in French." in again
    assert said(out) == "Désolé, je n'ai pas pu le faire. Tu voulais dire : Balcony ?" and out["continue"] is True


def test_streamed_the_excuse_is_never_said_first(tmp_path, notes, monkeypatch):
    monkeypatch.setenv(vc.STREAM_ENV, "1")
    c = Runs(ROUTINE + [ev("token", EXCUSE + " "), ev("token", "Sorry."), ev("run_completed", EXCUSE + " Sorry.")],
             tool("mcp_house_set_lights") + [ev("token", "Balcony light off. "), ev("run_completed", "Balcony light off.")])
    (lines,), _ = speak(tmp_path, c, BALK, stream=True)
    speech = [tts.unmark(x["speech"])[0] for x in lines if x["type"] == "speech" and not x.get("filler")]
    assert EXCUSE not in " ".join(speech) and speech[-1] == "Balcony light off." and len(c.started) == 2
    assert lines[-1]["type"] == "end"


def test_what_went_wrong():
    seen = cg.Seen()
    seen.complete = True
    assert misheard.went_wrong("ok", EXCUSE, [seen], BALK) == "nothing"
    assert misheard.went_wrong("ok", "Did you mean the balcony?", [seen], BALK) == ""
    assert misheard.went_wrong("ok", "Sure. Anything else?", [seen], BALK) == "nothing"     # an offer asks nothing back
    assert misheard.went_wrong("ok", "I've turned off the balcony lights.", [seen], BALK) == "claimed"
    assert misheard.went_wrong("slow", EXCUSE, [seen], BALK) == ""
    assert misheard.went_wrong("ok", EXCUSE, [cg.Seen()], BALK) == ""                         # calls not known
    did = cg.Seen()
    did.complete = True
    did.see("mcp_house_set_lights")
    assert misheard.went_wrong("ok", "Done.", [did], BALK) == ""
    failed = cg.Seen()
    failed.complete = True
    failed.see("mcp_house_set_lights")
    failed.result("mcp_house_set_lights", "Not done: no such light")
    assert misheard.went_wrong("ok", "Done.", [failed], BALK) == "nothing"
    assert misheard.command_like("Balk off", ["Balcony"]) and not misheard.command_like("Balk", ["Balcony"])
    assert not misheard.command_like("I'm off to bed") and not misheard.command_like("is the hall light on?")
    assert misheard.command_like("Can you turn off the hall?") and misheard.command_like("allume la cuisine")
    assert not misheard.command_like("n'allume pas la cuisine")


# ── the plugins: the note is never quoted back, and voice notes in the chat are marked ───────

def _plugin(name, monkeypatch, home):
    import importlib.util
    from pathlib import Path
    monkeypatch.setenv("HERMES_HOME", str(home))
    path = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / name / "__init__.py"
    spec = importlib.util.spec_from_file_location(f"{name.replace('-', '_')}_misheard_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_speaker_chat_and_quick_commands_read_the_words_without_the_note(monkeypatch, tmp_path):
    turn = f"[Speaker: Sam] {BALK}\n\n{misheard.NOTE_PREFIX}These words came from speech-to-text.]"
    chat = _plugin("logos-speaker-chat", monkeypatch, tmp_path)
    assert chat.speaker_of(turn) == ("Sam", BALK)
    home = _plugin("logos-fast-home", monkeypatch, tmp_path)
    assert home.words_of(turn) == BALK


def test_a_voice_note_is_marked_and_typed_words_are_not(monkeypatch, tmp_path):
    tag = _plugin("logos-voice-tag", monkeypatch, tmp_path)
    for voice in ('"turn off the balk"', 'Household agent: "when are the bins out"', '"buy milk"\n\nand a caption'):
        got = tag.note(user_message=voice, home=str(tmp_path))
        assert got and got["context"].startswith(misheard.NOTE_PREFIX) and "may be misheard" in got["context"], voice
    for typed in ("turn off the balk", 'I said "hi" to them', "", None, 'a "quoted" word'):
        assert tag.note(user_message=typed, home=str(tmp_path)) is None, typed
    (tmp_path / "logos-tests.json").write_text(json.dumps({"voice_note_context": False}))
    assert tag.note(user_message='"turn off the balk"', home=str(tmp_path)) is None
    (tmp_path / "logos-tests.json").write_text("not json")
    assert tag.note(user_message='"turn off the balk"', home=str(tmp_path))        # on unless Logos says off


def test_the_voice_tag_plugin_declares_its_hook():
    from pathlib import Path
    yaml = (Path(__file__).resolve().parents[2] / "infra/agent-plugins/logos-voice-tag/plugin.yaml").read_text()
    assert "provides_hooks: [pre_llm_call]" in yaml


# ── every agent's standing rule ──────────────────────────────────────────────────────────────

def test_every_agent_is_told_messages_may_be_misheard_and_when_to_ask():
    from pathlib import Path
    soul = (Path(__file__).resolve().parents[2] / "souls/_shared/judgement.md").read_text()
    block = soul[soul.index("### Typos, misspellings and mishearings"):]
    block = " ".join(block[:block.index("\n### ")].split())
    for bit in ("may have typos", "mishear or cut words off", "most likely meaning", "easy to undo",
                "say plainly what you did", "hard to undo", "sending, deleting, paying, messaging someone",
                "changing someone else's things", "ask one short question first",
                "Never say something does not exist because of how it was written", "look with your tools first",
                "Never fill in missing words with a guess presented as fact"):
        assert bit in block, bit
