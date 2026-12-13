"""The house speaker's way in: Home Assistant -> /api/v2/voice/converse -> an agent (Voice V1)."""
import asyncio
import stat
from datetime import datetime
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import tts
from gateway import voice_converse as vc
from gateway.hermes_client import HermesHTTPError



@pytest.fixture(autouse=True)
def _fresh_follow_ups():
    """voice_converse remembers follow-ups per speaker across requests: each test starts with none."""
    from gateway import voice_converse
    voice_converse._chains.clear()
    yield
    voice_converse._chains.clear()

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    return tmp_path


def test_the_token_is_made_once_and_kept_private(home):
    t = vc.token()
    assert t == vc.token() and len(t) > 30
    path = home / "logos" / vc.TOKEN_FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert vc.authorised(f"Bearer {t}")
    assert not vc.authorised("Bearer nope") and not vc.authorised(t) and not vc.authorised("")


def test_one_conversation_per_speaker_per_day():
    day = datetime(2026, 11, 27, 9)
    a = vc.session_for("household", "abc/123", day)
    assert a == "voice-household-abc-123-20261127"
    assert vc.session_for("household", "abc/123", datetime(2026, 11, 27, 22)) == a
    assert vc.session_for("household", "abc/123", datetime(2026, 11, 28, 9)) != a
    assert vc.session_for("household", "", day) == "voice-household-speaker-20261127"


def test_what_the_speaker_says_has_no_markdown():
    assert vc.spoken("**Yes**, the bins go out *tonight*.") == "Yes, the bins go out tonight."
    assert vc.spoken("Today:\n- dentist at 10\n- gym at 6") == "Today: dentist at 10. gym at 6."
    assert vc.spoken("See [the forecast](https://x.y/z) 🌧️") == "See the forecast."
    assert vc.spoken("Here:\n```\ncode\n```\nDone.") == "Here: Done."
    assert vc.spoken("Two options.\n[Buy Example Kettle](#/buy/of_aaaaaaaaaaaaaaaaaaaaaaaa)\nButtons are in the chat.") == "Two options. Buttons are in the chat."
    assert vc.spoken("Two options.\n[Example Kettle](#/buy/of_aaaaaaaaaaaaaaaaaaaaaaaa)\nThe cards are in the chat.") == "Two options. The cards are in the chat."
    long = vc.spoken("This is a sentence. " * 80)
    assert len(long) < vc.MAX_SPOKEN + 40 and long.endswith("The rest is in the chat.")


def test_a_question_keeps_the_speaker_listening():
    assert vc.expects_reply("Which room?")
    assert vc.expects_reply('Shall I add "milk"?')
    assert not vc.expects_reply("Done. The lights are off.")


class FakeClient:
    def __init__(self, events, delay=0.0, fail_start=False):
        self.events, self.delay, self.fail_start = events, delay, fail_start
        self.started = []

    async def start_run(self, text, **kw):
        if self.fail_start:
            raise HermesHTTPError(503, "no", method="POST", path="/v1/runs")
        self.started.append((text, kw))
        return "run-1"

    async def stream_events(self, run_id):
        for ev in self.events:
            await asyncio.sleep(self.delay)
            yield ev


def ev(type_, text=""):
    return SimpleNamespace(type=type_, text=text,
                           terminal=type_ in ("run_completed", "run_failed", "run_cancelled", "run_interrupted"))


def test_a_turn_is_told_it_will_be_spoken_and_returns_the_answer():
    c = FakeClient([ev("token", "It's "), ev("token", "sunny."), ev("run_completed", "It's sunny.")])
    assert asyncio.run(vc.collect(c, "weather?", session_id="s")) == ("ok", "It's sunny.")
    text, kw = c.started[0]
    assert text == "weather?" and kw["session_id"] == "s" and "read out" in kw["instructions"]


def test_a_slow_turn_says_the_answer_will_be_in_the_chat():
    c = FakeClient([ev("token", "x"), ev("run_completed", "x")], delay=0.2)
    assert asyncio.run(vc.collect(c, "hi", session_id="s", wait=0.05)) == ("slow", vc.SLOW)


def test_a_failed_or_unreachable_turn_says_so():
    assert asyncio.run(vc.collect(FakeClient([ev("run_failed")]), "hi", session_id="s")) == ("failed", vc.FAILED)
    assert asyncio.run(vc.collect(FakeClient([], fail_start=True), "hi", session_id="s")) == ("down", vc.DOWN)


class FakeLinks:
    def __init__(self, client):
        self._client = client
        self.runtime = SimpleNamespace(load=lambda name: {"name": name, "model": {}},
                                       runner=SimpleNamespace(http=None))
        self.asked = []

    async def health(self, name):
        self.asked.append(name)

    async def client(self, name):
        return self._client


def _post(make, headers, body):
    async def run():
        async with TestClient(TestServer(make())) as client:
            r = await client.post(vc.PATH, json=body, headers=headers)
            return r.status, (await r.json() if r.status == 200 else None)
    return asyncio.run(run())


def test_the_endpoint_answers_only_the_speakers_token(home):
    links = FakeLinks(FakeClient([ev("run_completed", "**Which** room?")]))

    def app():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        return a
    auth = {"Authorization": f"Bearer {vc.token()}"}
    assert _post(app, {}, {"text": "lights"})[0] == 401
    assert _post(app, {"Authorization": "Bearer wrong"}, {"text": "lights"})[0] == 401
    assert _post(app, auth, {"text": "  "})[0] == 400
    status, out = _post(app, auth, {"text": "turn the lights on", "device_id": "pe1"})
    assert status == 200
    assert tts.unmark(out["speech"]) == ("Which room?", "en_GB-northern_english_male-medium")   # marked (V3.3)
    assert out["continue"] is True and out["agent"] == "household"
    assert out["conversation_id"].startswith("voice-household-pe1-")
    assert links.asked == ["household"]


def test_an_agent_that_is_down_is_spoken_about_not_raised(home):
    class Down(FakeLinks):
        async def health(self, name):
            raise RuntimeError("not running")
    def app():
        a = web.Application()
        a["agent_links"] = Down(None)
        vc.register(a)
        return a
    status, out = _post(app, {"Authorization": f"Bearer {vc.token()}"}, {"text": "hi"})
    assert status == 200 and tts.unmark(out["speech"])[0] == vc.DOWN and out["continue"] is False


def test_an_answer_that_is_all_details_says_it_is_in_the_chat_never_something_went_wrong(home):
    """7 Dec: the model began every reply with "Details:" (copied from its earlier ones): nothing was before it, and
    the speaker said FAILED. The details stay off the speaker (they may be private); the chat line is said."""
    links = FakeLinks(FakeClient([ev("run_completed", "Details: Your dentist is on Thursday at 10:30.")]))

    def app():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        return a
    status, out = _post(app, {"Authorization": f"Bearer {vc.token()}"}, {"text": "when is my dentist", "device_id": "pe1"})
    assert status == 200
    words = tts.unmark(out["speech"])[0]
    assert words == vc.ONLY_IN_CHAT and "dentist" not in words


def test_french_is_answered_in_french_in_a_french_voice(home):
    """V3.4: Béla speaks French; Home Assistant still says the pipeline's "en"."""
    from gateway import speaker_tests
    speaker_tests.save("firm_second_try", False)     # the fake answers with no tool call (gateway/misheard.py)
    links = FakeLinks(FakeClient([ev("run_completed", "C'est fait, la cuisine est allumée.")]))

    def app():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        return a
    status, out = _post(app, {"Authorization": f"Bearer {vc.token()}"},
                        {"text": "Allume la lumière de la cuisine", "language": "en"})
    assert status == 200
    words, voice = tts.unmark(out["speech"])
    assert words == "C'est fait, la cuisine est allumée." and voice == "fr_FR-tom-medium"
    assert links._client.started[0][1]["instructions"].endswith(vc.IN_FRENCH)


def test_english_keeps_the_instructions_as_they_were(home):
    links = FakeLinks(FakeClient([ev("run_completed", "Done.")]))

    def app():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        return a
    _post(app, {"Authorization": f"Bearer {vc.token()}"}, {"text": "turn the kitchen lights on"})
    assert vc.IN_FRENCH not in links._client.started[0][1]["instructions"]


def test_the_speakers_own_lines_have_french_versions():
    assert set(vc.FRENCH) == {vc.SLOW, vc.DOWN, vc.FAILED, vc.ONLY_IN_CHAT, vc.DID_NOT_CATCH}      # the model-off lines: tests/unit/test_request_record.py
    from gateway import speech_lang
    assert all(speech_lang.detect(t) == "fr" for t in vc.FRENCH.values())


# ── how fast it answers (/metrics) ──────────────────────────────────────────────────────────

def test_turn_times_are_a_prometheus_histogram():
    st = vc.Stats()
    st.observe("household", "qwen3.6", "first", "ok", 40.2)
    st.observe("household", "qwen3.6", "followup", "ok", 7.7)
    st.observe("household", "qwen3.6", "followup", "ok", 8.1)
    text = st.render()
    lab = 'agent="household",model="qwen3.6",turn="followup",outcome="ok"'
    assert "# TYPE logos_voice_turn_seconds histogram" in text
    assert f'logos_voice_turn_seconds_bucket{{{lab},le="6"}} 0' in text
    assert f'logos_voice_turn_seconds_bucket{{{lab},le="10"}} 2' in text
    assert f'logos_voice_turn_seconds_bucket{{{lab},le="+Inf"}} 2' in text
    assert f"logos_voice_turn_seconds_count{{{lab}}} 2" in text
    assert f"logos_voice_turn_seconds_sum{{{lab}}} 15.800" in text
    assert vc.Stats().render() == ""


def test_the_nightly_check_time():
    assert vc.probe_time({}) == (4, 30)
    assert vc.probe_time({vc.PROBE_AT_ENV: "off"}) is None
    assert vc.probe_time({vc.PROBE_AT_ENV: "23:05"}) == (23, 5)
    assert vc.probe_time({vc.PROBE_AT_ENV: "25:00"}) is None
    assert vc.seconds_until((4, 30), datetime(2026, 11, 27, 4, 0)) == 1800
    assert vc.seconds_until((4, 30), datetime(2026, 11, 27, 5, 0)) == 23.5 * 3600


def test_the_nightly_check_asks_the_same_two_questions_in_a_fresh_conversation(home):
    c = FakeClient([ev("run_completed", "Friday.")])
    app = {"agent_links": FakeLinks(c), "voice_stats": vc.Stats()}
    asyncio.run(vc.run_probe(app))
    assert [t for t, _ in c.started] == list(vc.PROBE)
    sessions = {kw["session_id"] for _, kw in c.started}
    assert len(sessions) == 1 and next(iter(sessions)).startswith("voice-probe-household-")
    assert set(app["voice_stats"].probe) == {("household", "unknown", "first"), ("household", "unknown", "followup")}
    assert "logos_voice_probe_seconds{" in app["voice_stats"].render()


def test_a_spoken_turn_is_measured(home):
    links = FakeLinks(FakeClient([ev("run_completed", "Done.")]))
    seen = {}

    def app():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        seen["stats"] = a["voice_stats"]
        return a
    assert _post(app, {"Authorization": f"Bearer {vc.token()}"}, {"text": "hi", "device_id": "pe1"})[0] == 200
    (key, row), = seen["stats"].turns.items()
    assert key[0] == "household" and key[3] == "ok" and row[-1] == 1


def test_the_speaker_listens_again_after_an_answer_unless_the_person_closed():
    """28 Nov: after "Clapham" there was no chance to say "no, Clacton"."""
    assert vc.keep_listening("Turn on the lights", "Which room?")
    assert not vc.keep_listening("What's the weather in Clacton?", "Sunny and nine degrees in Clapham.")   # 1 Dec: only
    assert not vc.keep_listening("Add milk", "Done.")                                                      # when asked
    for closing in ("Thanks", "thank you!", "That's all", "no thanks", "Never mind.", "OK thanks", "merci", "c'est tout", "Bye"):
        assert not vc.keep_listening(closing, "You're welcome."), closing
    assert not vc.keep_listening("Thanks", "Anything else?")  # closed stays closed (30 Nov)         # a question still waits for the answer
    assert "never say you will look something up" in vc.INSTRUCTIONS


def test_a_spoken_answer_loses_its_offer_of_more_help():
    from gateway import voice_converse as vc
    assert vc.drop_offers("The bins go out on Tuesday. Anything else?") == "The bins go out on Tuesday."
    assert vc.drop_offers("Done. Is there anything else I can help with?") == "Done."
    assert vc.drop_offers("Added milk. Let me know if you need more.") == "Added milk."
    assert vc.drop_offers("C'est mardi. Autre chose ?") == "C'est mardi."
    assert vc.drop_offers("Which list, shopping or jobs?") == "Which list, shopping or jobs?"   # a real question stays
    assert vc.drop_offers("Anything else?") == "Anything else?"                                # never empties it


def test_a_closed_conversation_stays_closed_even_if_the_goodbye_asks():
    from gateway import voice_converse as vc
    for heard in ("no", "nope", "no, that's all", "I'm good", "that'll do", "thanks", "stop", "okay stop", "stop there"):
        assert vc.keep_listening(heard, "Bye! Anything else?") is False, heard
    assert vc.keep_listening("what's on tomorrow?", "Nothing is on tomorrow. Anything else?") is True


def test_an_offer_of_more_help_is_spotted():
    from gateway import voice_converse as vc
    assert vc.has_offer("Done. Anything else?") and not vc.has_offer("Which list?")


def test_told_to_go_away_or_followed_up_too_long_the_speaker_waits_for_its_name():
    """1 Dec: a TV show kept the household speaker talking for ten minutes, "shut up" included."""
    from gateway import voice_converse as vc
    for heard in ("no one's talking to you. So shut up.", "I'm not talking to you!", "Be quiet",
                  "I didn't ask you to do anything.", "I'm not talking to you! Why are you talking?", "tais-toi"):
        assert vc.keep_listening(heard, "Understood.") is False, heard
    assert vc.keep_listening("add a reminder", "For when?", followups=0)
    assert vc.keep_listening("tomorrow", "Morning or evening?", followups=1)
    assert vc.keep_listening("play more music", "Would you like a scene?", followups=2)       # 10 Dec: 3, was 2
    assert not vc.keep_listening("Do you see me now?", "Could you clarify?", followups=3)
    assert vc.keep_listening("Talk to me about the bins", "Which bins?")   # "talk" alone is not a dismissal


def test_speech_without_the_wake_word_is_answered_only_as_the_follow_up_asked_for(home, monkeypatch):
    """1 Dec: Home Assistant kept listening after an empty hearing and, seven minutes on, answered the TV."""
    from gateway import wake_host
    links = FakeLinks(FakeClient([ev("run_completed", "Which room?")]))
    clock = {"t": 1000.0}
    vc._chains.clear()
    monkeypatch.setattr(vc.time, "monotonic", lambda: clock["t"])
    woke = {"at": None}
    monkeypatch.setattr(wake_host, "in_use", lambda env=None: True)
    monkeypatch.setattr(wake_host, "woken_since", lambda t: woke["at"] is not None and woke["at"] >= t)
    monkeypatch.setattr(wake_host, "agent_for", lambda cid="", env=None, now=None: None)
    auth = {"Authorization": f"Bearer {vc.token()}"}

    async def run():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        async with TestClient(TestServer(a)) as client:
            async def say(text, woken=False, after=0.0):
                clock["t"] += after
                woke["at"] = vc.time.time() + 5 if woken else None   # handed out during this request
                r = await client.post(vc.PATH, json={"text": text, "device_id": "pe1"}, headers=auth)
                return await r.json()
            out = [await say("turn the lights on", woken=True)]
            out.append(await say("kitchen", after=8))                # the follow-up it asked for
            out.append(await say("and then the hall", after=8))      # a second one
            out.append(await say("and the lounge", after=8))         # a third (10 Dec: three, was two)
            out.append(await say("and the study", after=8))          # a fourth: the speaker waits for its name
            out.append(await say("Hi, I'm on the telly", after=420)) # seven minutes on, no wake word
            out.append(await say("lights on", woken=True, after=5))  # called by name again
            return out
    out = asyncio.run(run())
    assert [bool(o["speech"]) for o in out] == [True, True, True, True, False, False, True]
    assert out[4]["continue"] is False and out[5]["continue"] is False and out[6]["continue"] is True


def test_nothing_heard_ends_the_turn_and_a_follow_up_not_meant_for_it_is_not_answered(home, monkeypatch):
    """1 Dec: an empty hearing kept Home Assistant listening; a TV line got answered."""
    from gateway import wake_host
    from gateway.stt import NOTHING_HEARD
    vc._chains.clear()
    links = FakeLinks(FakeClient([ev("run_completed", "[not for me]")]))

    def app():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        return a
    auth = {"Authorization": f"Bearer {vc.token()}"}
    status, out = _post(app, auth, {"text": NOTHING_HEARD, "device_id": "pe1"})
    assert status == 200 and out["speech"] == "" and out["continue"] is False and links.asked == []
    status, out = _post(app, auth, {"text": "Hi, I'm on the telly", "device_id": "pe1"})
    assert status == 200 and out["speech"] == "" and out["continue"] is False
    assert "[not for me]" in vc.MAYBE_NOT_FOR_YOU


def test_a_misheard_name_in_front_is_taken_off_too():
    """2 Dec: "turn on the kitchen" went to the model (off at the time) instead of being a quick command; the
    wake word, heard as "Hi Home" / "Hey Holm" / "A home.", was left in front of it."""
    from gateway.voice_converse import without_wake
    home, juno = {"name": "household", "speaker_name": "Home"}, {"name": "alex", "speaker_name": "Juno"}
    for said in ("Hey Home, turn on the kitchen.", "Hi Home, turn on the kitchen.", "Okay Home turn on the kitchen",
                 "Hey Holm, turn on the kitchen.", "A home. Turn on the kitchen.", "Hey hum, turn on the kitchen."):
        assert without_wake(said, "household", home).lower().rstrip(".") == "turn on the kitchen", said
    assert without_wake("Hey june, kitchen on", "alex", juno) == "kitchen on"
    for said in ("Hey Luna, turn on the kitchen", "Hi Hannah, turn on the kitchen", "Hey, what's on today",
                 "Hello there, turn on the kitchen"):
        assert without_wake(said, "household", home) == said, said
    assert without_wake("Hey Fred, kitchen on", "alex", juno) == "Hey Fred, kitchen on"


# ── a turn the agent could not take goes in its chat (3 Dec) ────────────────────────────

HEARD = "turn on the kitchen"


class ChatLinks(FakeLinks):
    """An agent with a chat (its home room); ``down``: its sandbox cannot be reached."""

    def __init__(self, client, down=False):
        super().__init__(client)
        self.down = down
        self.runtime.load = lambda name: {"name": name, "display_name": "Home", "model": {},
                                          "matrix": {"enabled": True, "home_room": "!home:example.org"}}

    async def health(self, name):
        if self.down:
            raise RuntimeError("not running")


@pytest.fixture
def matrix(monkeypatch):
    """Anything Logos itself would send to Matrix (nothing: it holds no keys for the agent's room)."""
    from gateway import matrix_host as mh
    sent = []
    monkeypatch.setattr(mh.MatrixHost, "_call", lambda self, *a, **k: sent.append((a, k)) or {"event_id": "$x"})
    return sent


def _model_off(monkeypatch):
    from gateway import agent_chat

    async def off(model, http, backup=False):
        yield {"type": "error", "error_type": agent_chat.MODEL_OFF, "error_title": agent_chat.MODEL_OFF_MESSAGE}
    monkeypatch.setattr(agent_chat, "wake_model", off)
    monkeypatch.setattr(agent_chat, "has_backup", lambda definition: False)


def _turn(links, text, fast=None):
    from gateway import alert_text
    seen = {}

    async def run():
        a = web.Application()
        a["agent_links"] = links
        a["alert_text"], a["alert_speaker"] = alert_text.Kept(), alert_text.Kept()
        if fast is not None:
            a["fast_home"] = fast
        vc.register(a)
        seen["app"] = a
        async with TestClient(TestServer(a)) as c:
            r = await c.post(vc.PATH, json={"text": text, "device_id": "pe1"}, headers={"Authorization": f"Bearer {vc.token()}"})
            out = await r.json()
            await asyncio.sleep(0.3)                    # the post goes after the answer, never holding it up
            return out
    out = asyncio.run(run())
    return out, seen["app"]


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def _fast(home, clock=None):
    """Logos's real queue for the agent's logos-fast-home plugin (gateway/fast_home_api.py)."""
    from gateway import fast_home_api as api
    f = api.FastHome({"XDG_CONFIG_HOME": str(home)}, clock=clock or Clock())
    f.attempt = lambda *a, **k: api.Result()           # never a quick command here
    return f


def _plugin_gets(f, agent="household"):
    """What the agent's plugin gets when it next asks (``op: wait``)."""
    return asyncio.run(f.wait_posts(agent, wait=0.01))


def _held_file(home):
    from gateway import fast_home_api as api
    return home / "logos" / api.HELD_FILE


def _when(at, now):
    from gateway import fast_home_api as api
    return api.when_heard(at, now)


def _message(post):
    """The Matrix message the agent's own client sends for a post (logos-speaker-chat's content_for)."""
    import importlib.util
    from pathlib import Path
    path = Path(vc.__file__).resolve().parent.parent / "infra" / "agent-plugins" / "logos-speaker-chat" / "__init__.py"
    spec = importlib.util.spec_from_file_location("speaker_chat_for_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.content_for(post["heard"], post["answer"], False, None, post.get("who", ""))


def test_the_ai_computer_off_the_turn_is_held_for_the_agent_and_not_logged(home, monkeypatch, matrix, caplog):
    _model_off(monkeypatch)
    monkeypatch.setenv("LOGOS_SPEAKER_KEEP", "off")      # as before 9 Dec: nothing is asked, nothing kept
    caplog.set_level("INFO")
    links = ChatLinks(FakeClient([]))
    f = _fast(home)
    out, app = _turn(links, HEARD, fast=f)
    assert tts.unmark(out["speech"])[0] == vc.model_off_line("en", "model_off", "Home") and links._client.started == []
    assert matrix == []                                                                 # Logos sends nothing itself
    assert f.held("household") == 1
    assert stat.S_IMODE(_held_file(home).stat().st_mode) == 0o600                       # kept on disk, Logos only
    post, = _plugin_gets(f)
    at = _when(f.clock(), f.clock())
    assert at.startswith("At ") and post["answer"] == f"{at} Not done: the AI computer is off."
    assert _message(post)["body"] == f"🔊 Heard at the house speaker:\n> “turn on the kitchen”\n\n{at} Not done: the AI computer is off."
    assert f.held("household") == 0 and not _held_file(home).exists()                   # gone once the plugin has it
    assert not any("kitchen" in r.getMessage() for r in caplog.records)                # never the words in the log
    assert any("sounded like one" in r.getMessage() for r in caplog.records)           # counted, without the words
    assert app["voice_stats"].missed == {"household": 1}
    assert 'logos_voice_quick_missed_total{agent="household"} 1' in app["voice_stats"].render()


def test_an_agent_that_cannot_be_reached_gets_the_turn_when_its_plugin_asks_again(home, monkeypatch, matrix):
    clock = Clock()
    f = _fast(home, clock)
    out, _ = _turn(ChatLinks(None, down=True), HEARD, fast=f)
    assert tts.unmark(out["speech"])[0] == vc.DOWN and matrix == []
    heard_at = clock.t
    clock.t += 3 * 3600                                                                 # back three hours later
    post, = _plugin_gets(f)
    assert post["heard"] == HEARD
    assert post["answer"] == f"{_when(heard_at, clock.t)} Not done: Home could not be reached."


def test_while_its_plugin_listens_the_turn_goes_to_it_at_once(home, monkeypatch, matrix):
    _model_off(monkeypatch)
    monkeypatch.setenv("LOGOS_SPEAKER_KEEP", "off")      # as before 9 Dec: nothing is asked, nothing kept
    f = _fast(home)
    _plugin_gets(f)                                     # the plugin is polling
    assert f.listening("household")
    _turn(ChatLinks(FakeClient([])), "what's on tomorrow", fast=f)
    post, = _plugin_gets(f)
    assert post["heard"] == "what's on tomorrow" and post["answer"].endswith("Not done: the AI computer is off.")
    assert post["outcome"] == "not_done" and post["why"] == "off" and post["asked_at"] == post["at"]
    assert matrix == []


def test_held_turns_go_in_order_and_outlive_a_restart_of_logos(home):
    clock = Clock()
    f = _fast(home, clock)
    for words in ("first", "second", "third"):
        clock.t += 60
        f.queue_post("household", words, "Not done: the AI computer is off.", "", True)
    f.queue_post("household", "quick", "Done: kitchen lights off.")             # a quick command's: not kept on disk
    again = _fast(home, clock)                                                  # Logos restarted
    assert again.held("household") == 3
    got = _plugin_gets(again)
    assert [p["heard"] for p in got] == ["first", "second", "third"]
    assert [p["answer"][:3] for p in got] == ["At "] * 3
    assert _plugin_gets(again) == [] and not _held_file(home).exists()
    assert _fast(home, clock).held("household") == 0                            # never posted twice


def test_held_turns_stay_until_the_plugin_says_it_posted_them(home):
    # 7 Dec review: a poll left open by an agent that just went down took them for good
    from gateway import fast_home_api as api
    clock = Clock()
    f = _fast(home, clock)
    f.queue_post("household", "first", "Not done: the AI computer is off.", "", True)
    f.queue_post("household", "quick", "Done: kitchen lights off.")
    lost = asyncio.run(f.wait_posts("household", wait=0.01, acks=[]))           # sent to a dead socket
    assert [p["heard"] for p in lost] == ["first", "quick"] and lost[0]["id"]
    assert _held_file(home).exists() and f.held("household") == 1
    assert asyncio.run(f.wait_posts("household", wait=0.01, acks=[])) == []     # not again at once
    assert _fast(home, clock).posts["household"][0]["id"] == lost[0]["id"]     # its id outlives a restart
    clock.t += api.RESEND_S
    f.waiters.clear()                                                           # a new event loop below
    again = asyncio.run(f.wait_posts("household", wait=0.01, acks=[]))
    assert [p["heard"] for p in again] == ["first"]
    assert asyncio.run(f.wait_posts("household", wait=0.01, acks=[again[0]["id"]])) == []
    assert f.held("household") == 0 and not _held_file(home).exists()


def test_the_plugin_tells_logos_which_held_turns_it_posted(monkeypatch, tmp_path):
    from tests.unit.test_fast_home import _plugin
    p = _plugin(monkeypatch, tmp_path)
    sent, chat = [], SimpleNamespace(post=lambda *a, **k: a[0] != "no room")
    answers = iter([{"posts": [{"heard": "first", "answer": "a", "id": "x1"}, {"heard": "no room", "answer": "b", "id": "x2"},
                               {"heard": "quick", "answer": "c"}]}, {}, {"posts": []}])

    def post(body, timeout=0, conf=None):
        sent.append(dict(body))
        try:
            return next(answers)
        except StopIteration:
            raise SystemExit
    monkeypatch.setattr(p, "_post", post)
    monkeypatch.setattr(p, "_runner", lambda: object())
    monkeypatch.setattr(p, "_speaker_chat", lambda: chat)
    monkeypatch.setattr(p.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit):
        p._poll_forever()
    assert [b["ack"] for b in sent] == [[], ["x1"], ["x1"], []]                # kept over a failed wait


def test_held_turns_go_after_a_day_and_at_most_twenty_are_kept(home):
    from gateway import fast_home_api as api
    clock = Clock()
    f = _fast(home, clock)
    for i in range(api.HOLD_MAX + 5):
        f.queue_post("household", f"turn {i}", "Not done: the AI computer is off.", "", True)
    assert f.held("household") == api.HOLD_MAX
    assert _fast(home, clock).posts["household"][0]["heard"] == "turn 5"        # the oldest went first
    clock.t += api.HOLD_S + 1
    assert f.held("household") == 0 and _fast(home, clock).held("household") == 0
    assert _plugin_gets(f) == [] and not _held_file(home).exists()


def test_a_held_turn_from_the_day_before_says_yesterday():
    import time as _t
    now = _t.mktime((2026, 12, 3, 9, 0, 0, 0, 0, -1))
    assert _when(now - 11 * 3600, now) == f"Yesterday at {_t.strftime('%H:%M', _t.localtime(now - 11 * 3600))}."
    assert _when(now - 600, now) == "At 08:50."


def test_the_plugin_counts_as_listening_only_while_it_polls(home):
    from gateway import fast_home_api as api
    clock = Clock()
    f = _fast(home, clock)
    assert not f.listening("household")
    _plugin_gets(f)
    assert f.listening("household")
    clock.t += api.WAIT_S + 20
    assert not f.listening("household")


def test_an_answered_turn_posts_nothing_extra(home, matrix):
    from gateway import speaker_tests
    speaker_tests.save("firm_second_try", False)     # the fake answers with no tool call (gateway/misheard.py)
    f = _fast(home)
    out, _ = _turn(ChatLinks(FakeClient([ev("run_completed", "Done.")])), HEARD, fast=f)
    assert tts.unmark(out["speech"])[0] == "Done." and matrix == []                  # the agent posts its own
    assert f.held("household") == 0


def test_an_agent_without_a_chat_has_nothing_held(home, matrix):
    links = ChatLinks(None, down=True)
    links.runtime.load = lambda name: {"name": name, "model": {}}
    f = _fast(home)
    _turn(links, HEARD, fast=f)
    assert matrix == [] and f.held("household") == 0


def test_a_restart_of_the_agent_starts_the_speaker_conversation_afresh(tmp_path):
    env = {"XDG_STATE_HOME": str(tmp_path)}
    noon = datetime(2026, 11, 27, 12)
    before = vc.session_for("household", "pe1", noon, env=env)
    assert before == "voice-household-pe1-20261127"
    vc.note_up("household", env=env, at=datetime(2026, 11, 27, 13, 5, 9).timestamp())
    assert vc.session_for("household", "pe1", noon, env=env) == before                      # not before it happened
    after = vc.session_for("household", "pe1", datetime(2026, 11, 27, 14), env=env)
    assert after == "voice-household-pe1-20261127-r130509"
    assert vc.session_for("gary", "pe1", datetime(2026, 11, 27, 14), env=env) == "voice-gary-pe1-20261127"   # the agent restarted only
    assert vc.session_for("household", "pe1", datetime(2026, 11, 28, 9), env=env) == "voice-household-pe1-20261128"   # a new day: as ever
    (tmp_path / "logos" / "agent-up" / "household").write_text("rubbish")
    assert vc.session_for("household", "pe1", datetime(2026, 11, 27, 14), env=env) == before


def test_a_question_inside_the_answer_keeps_listening():
    """8 Dec: the agent asked, then went on ("… lights? I can set them warm. Let me know!"), and the mic closed."""
    assert vc.keep_listening("tea time", "Would you like me to turn on the living room lights? I can set them warm. Let me know!")
    assert vc.keep_listening("x", "I'm not sure what you mean, could you clarify? I don't have any timers.")
    assert vc.keep_listening("x", "Balcony light on. Anything else?")                 # as before
    assert not vc.keep_listening("x", "You asked “what's on?”, and nothing is on today.")
    assert not vc.keep_listening("x", "Done: balcony light on.")
    assert not vc.keep_listening("thanks", "Is there anything else? I can help.")


# -- 9 Dec: "Shall I do it when it's back?" (gateway/speaker_kept.py) -------------------------------------------------

def _turns(links, texts, fast, between=None):
    """Several turns at one speaker, one app; ``between(app)`` runs after the last."""
    from gateway import alert_text
    seen = {}

    async def run():
        a = web.Application()
        a["agent_links"] = links
        a["alert_text"], a["alert_speaker"] = alert_text.Kept(), alert_text.Kept()
        a["fast_home"] = fast
        vc.register(a)
        seen["app"] = a
        outs = []
        async with TestClient(TestServer(a)) as c:
            for text in texts:
                r = await c.post(vc.PATH, json={"text": text, "device_id": "pe1"},
                                 headers={"Authorization": f"Bearer {vc.token()}"})
                outs.append(await r.json())
                await asyncio.sleep(0.2)
            if between is not None:
                seen["between"] = await between(a)
        return outs
    return asyncio.run(run()), seen


@pytest.fixture
def keeping(home, monkeypatch):
    from gateway import speaker_kept
    monkeypatch.setenv("LOGOS_HOME", str(home / "logos-home"))
    monkeypatch.delenv("LOGOS_SPEAKER_KEEP", raising=False)
    vc._keep_q.clear()
    vc._chains.clear()
    yield speaker_kept
    vc._keep_q.clear()


def test_the_ai_computer_off_the_speaker_asks_and_a_yes_keeps_the_request_until_it_is_back(home, monkeypatch, matrix,
                                                                                         keeping, caplog):
    from gateway import agent_chat, model_ready
    _model_off(monkeypatch)
    caplog.set_level("INFO")
    client = FakeClient([])
    f = _fast(home)

    async def back(app):
        store = keeping.store_of(app)
        row, = store.waiting()
        assert row["words"] == "email the plumber about friday" and row["agent"] == "household" and row["tries"] == 0
        assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
        assert await keeping.look(app) == 0 and len(store.waiting()) == 1      # still off: it stays kept, not counted
        assert client.started == []

        async def on(model, http, backup=False):
            return
            yield
        monkeypatch.setattr(agent_chat, "wake_model", on)

        async def deltas(c, text, *, session_id, instructions, seen=None):
            client.started.append((text, session_id, instructions))
            yield "done", "Emailed the plumber."
        monkeypatch.setattr(vc, "answer_deltas", deltas)
        assert await keeping.look(app) == 1 and store.waiting() == []
        return client.started

    (first, second), seen = _turns(ChatLinks(client), ["email the plumber about friday", "Yes please"], f, back)
    said = tts.unmark(first["speech"])[0]
    assert said == vc.model_off_line("en", "model_off", "Home") + " Shall I do it when it's back?"
    assert first["continue"] is True                                           # the yes is heard without the name
    assert tts.unmark(second["speech"])[0] == keeping.KEPT["en"] and second["continue"] is False
    post, = _plugin_gets(f)                                                    # one line in the chat: kept, not "Not done"
    assert post["heard"] == "email the plumber about friday" and post["answer"].endswith(vc.NOT_DONE["kept"])
    (text, session_id, told), = seen["between"]
    assert text == "email the plumber about friday" and session_id.startswith("voice-household-kept-")
    assert "said yes" in told and "not said aloud" in told
    assert not any("plumber" in r.getMessage() for r in caplog.records)        # never the words in the log


@pytest.mark.parametrize("reply, line", [("No thanks", "DROPPED"), ("what time is it", None)])
def test_a_no_or_anything_else_keeps_nothing(home, monkeypatch, matrix, keeping, reply, line):
    _model_off(monkeypatch)
    f = _fast(home)

    async def kept(app):
        return keeping.store_of(app).waiting()
    (first, second), seen = _turns(ChatLinks(FakeClient([])), ["email the plumber", reply], f, kept)
    assert seen["between"] == []
    if line:
        assert tts.unmark(second["speech"])[0] == getattr(keeping, line)["en"]
        post, = _plugin_gets(f)
        assert post["answer"].endswith("Not done: the AI computer is off.")
    else:                                                                      # a request of its own, answered as one
        assert tts.unmark(second["speech"])[0] not in (keeping.KEPT["en"], keeping.DROPPED["en"])
        post = _plugin_gets(f)[0]                                              # and the first one's chat says so at once
        assert post["heard"] == "email the plumber" and post["answer"].endswith("Not done: the AI computer is off.")


def test_a_kept_request_is_dropped_after_twelve_hours_and_after_three_failed_goes(tmp_path, keeping):
    clock = Clock()
    store = keeping.Store(tmp_path, clock)
    a = store.add("household", "one", "gary", "en")
    assert keeping.Store(tmp_path, clock).waiting()[0]["words"] == "one"       # outlives a restart
    assert [store.tried(a["id"]) for _ in range(3)] == [1, 2, 3]
    clock.t += keeping.KEEP_S + 1
    assert store.waiting() == [] and keeping.Store(tmp_path, clock).waiting() == []


def test_a_kept_requests_answer_is_posted_as_done_late_and_alerts():
    import importlib.util
    from pathlib import Path
    path = Path(vc.__file__).resolve().parent.parent / "infra" / "agent-plugins" / "logos-speaker-chat" / "__init__.py"
    spec = importlib.util.spec_from_file_location("speaker_chat_kept_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    from gateway import speaker_kept
    assert mod.KEPT_MARK == speaker_kept.SESSION_MARK
    assert mod.is_speaker_session(speaker_kept.session_for("household", "ab12"), "household")
    m = mod.content_for("email the plumber", "Emailed.", True, None, "Gary", kept=True)
    assert m["msgtype"] == "m.text" and m["body"].startswith("🔊 Gary asked at the house speaker earlier, done now:")
    assert m[mod.KEY]["kept"] is True and m[mod.KEY]["late"] is True


def test_not_done_and_kept_posts_carry_outcome_why_and_kept_id(home):
    from types import SimpleNamespace as NS
    f = _fast(home)
    app = {"fast_home": f}
    definition = {"matrix": {"home_room": "!r:example.org"}, "display_name": "Home"}
    import gateway.matrix_host as mh
    orig = mh.uses_matrix
    mh.uses_matrix = lambda d: True
    try:
        for why, outcome, shown in (("off", "not_done", "off"), ("game", "not_done", "game"),
                                    ("kept", "kept", "off"), ("kept_testing", "kept", "testing"),
                                    ("gave_up", "not_done", "gave_up")):
            asyncio.run(vc.post_not_done(app, NS(), "household", definition, "lights", why, "",
                                         "ab12" if outcome == "kept" else ""))
            got, = f.posts["household"][-1:]
            assert got["outcome"] == outcome and got["why"] == shown
            assert got.get("kept_id", "") == ("ab12" if outcome == "kept" else "")
    finally:
        mh.uses_matrix = orig
