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


def test_french_is_answered_in_french_in_a_french_voice(home):
    """V3.4: Béré speaks French; Home Assistant still says the pipeline's "en"."""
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
    assert set(vc.FRENCH) == {vc.SLOW, vc.OFF, vc.DOWN, vc.FAILED}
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
    """Greg, 28 Nov: after "Clapham" there was no chance to say "no, Clacton"."""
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
    """Greg, 1 Dec: a TV show kept the household speaker talking for ten minutes, "shut up" included."""
    from gateway import voice_converse as vc
    for heard in ("no one's talking to you. So shut up.", "I'm not talking to you!", "Be quiet",
                  "I didn't ask you to do anything.", "I'm not talking to you! Why are you talking?", "tais-toi"):
        assert vc.keep_listening(heard, "Understood.") is False, heard
    assert vc.keep_listening("add a reminder", "For when?", followups=0)
    assert vc.keep_listening("tomorrow", "Morning or evening?", followups=1)
    assert not vc.keep_listening("Do you see me now?", "Could you clarify?", followups=2)
    assert vc.keep_listening("Talk to me about the bins", "Which bins?")   # "talk" alone is not a dismissal


def test_speech_without_the_wake_word_is_answered_only_as_the_follow_up_asked_for(home, monkeypatch):
    """Greg, 1 Dec: Home Assistant kept listening after an empty hearing and, seven minutes on, answered the TV."""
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
            out.append(await say("and the lounge", after=8))         # a third: the speaker waits for its name
            out.append(await say("Hi, I'm on the telly", after=420)) # seven minutes on, no wake word
            out.append(await say("lights on", woken=True, after=5))  # called by name again
            return out
    out = asyncio.run(run())
    assert [bool(o["speech"]) for o in out] == [True, True, True, False, False, True]
    assert out[3]["continue"] is False and out[4]["continue"] is False and out[5]["continue"] is True


def test_nothing_heard_ends_the_turn_and_a_follow_up_not_meant_for_it_is_not_answered(home, monkeypatch):
    """Greg, 1 Dec: an empty hearing kept Home Assistant listening; a TV line got answered."""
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
    """Greg, 2 Dec: "turn on the kitchen" went to the model (off at the time) instead of being a quick command; the
    wake word, heard as "Hi Home" / "Hey Holm" / "A home.", was left in front of it."""
    from gateway.voice_converse import without_wake
    home, finn = {"name": "household", "speaker_name": "Home"}, {"name": "alex", "speaker_name": "Finn"}
    for said in ("Hey Home, turn on the kitchen.", "Hi Home, turn on the kitchen.", "Okay Home turn on the kitchen",
                 "Hey Holm, turn on the kitchen.", "A home. Turn on the kitchen.", "Hey hum, turn on the kitchen."):
        assert without_wake(said, "household", home).lower().rstrip(".") == "turn on the kitchen", said
    assert without_wake("Hey fun, kitchen on", "alex", finn) == "kitchen on"
    for said in ("Hey Mira, turn on the kitchen", "Hi Hannah, turn on the kitchen", "Hey, what's on today",
                 "Hello there, turn on the kitchen"):
        assert without_wake(said, "household", home) == said, said
    assert without_wake("Hey Fred, kitchen on", "alex", finn) == "Hey Fred, kitchen on"


# ── a turn the agent could not take goes in its chat (Greg, 3 Dec) ────────────────────────────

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
    """The agent's own Matrix login, and what Logos sent with it."""
    from gateway import matrix_host as mh
    sent = []
    monkeypatch.setattr(mh, "agent_matrix_login", lambda runtime, name: (f"@{name}-agent:example.org", "tok"))
    monkeypatch.setattr(mh.MatrixHost, "__init__", lambda self, runtime: None)
    monkeypatch.setattr(mh.MatrixHost, "send_as", lambda self, token, room, content: sent.append((token, room, content)) or "$ev1")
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


def test_the_ai_computer_off_the_words_go_in_the_agents_chat_and_not_the_log(home, monkeypatch, matrix, caplog):
    _model_off(monkeypatch)
    caplog.set_level("INFO")
    links = ChatLinks(FakeClient([]))
    out, app = _turn(links, HEARD)
    assert tts.unmark(out["speech"])[0] == vc.OFF and links._client.started == []
    (token, room, content), = matrix
    assert token == "tok" and room == "!home:example.org"
    assert content["body"] == "🔊 Heard at the house speaker:\n> “turn on the kitchen”\n\nNot done: the AI computer is off."
    assert content["msgtype"] == "m.notice" and content["org.logos.speaker"] == {"heard": HEARD, "late": False}
    # the phone alert follows Settings › Notifications › At the house speaker, as for the agent's own post
    from gateway import alert_text
    assert alert_text.speaker_for(app["alert_speaker"], "$ev1", "@household-agent:example.org") == {"late": False, "user": None}
    assert "kitchen" in app["alert_text"].get("$ev1")[1]
    assert not any("kitchen" in r.getMessage() for r in caplog.records)                # never the words in the log
    assert any("sounded like one" in r.getMessage() for r in caplog.records)           # counted, without the words
    assert app["voice_stats"].missed == {"household": 1}
    assert 'logos_voice_quick_missed_total{agent="household"} 1' in app["voice_stats"].render()


def test_an_agent_that_cannot_be_reached_has_the_words_put_in_its_chat(home, monkeypatch, matrix):
    out, _ = _turn(ChatLinks(None, down=True), HEARD)
    assert tts.unmark(out["speech"])[0] == vc.DOWN
    (_, _, content), = matrix
    assert content["body"].endswith("“turn on the kitchen”\n\nNot done: Home could not be reached.")


def test_while_its_plugin_listens_the_agent_posts_it_itself_encrypted(home, monkeypatch, matrix):
    from gateway import fast_home_api as api

    class Fast:                                      # FastHome's speaker-post queue, with the agent's plugin listening
        def __init__(self):
            self.posts = {}

        def listening(self, agent):
            return True

        def queue_post(self, agent, heard, answer, who=""):
            self.posts.setdefault(agent, []).append({"heard": heard, "answer": answer, "who": who})

        def attempt(self, *a, **k):
            return api.Result()
    _model_off(monkeypatch)
    f = Fast()
    _turn(ChatLinks(FakeClient([])), "what's on tomorrow", fast=f)
    assert f.posts == {"household": [{"heard": "what's on tomorrow", "answer": "Not done: the AI computer is off.", "who": ""}]}
    assert matrix == []                              # not sent by Logos


def test_the_plugin_counts_as_listening_only_while_it_polls():
    from gateway import fast_home_api as api
    now = [1000.0]
    f = api.FastHome.__new__(api.FastHome)
    f.clock, f.posts, f.waiters, f.polled = (lambda: now[0]), {}, {}, {}
    assert not f.listening("household")
    asyncio.run(f.wait_posts("household", wait=0.01))
    assert f.listening("household")
    now[0] += api.WAIT_S + 20
    assert not f.listening("household")


def test_an_answered_turn_posts_nothing_extra(home, matrix):
    out, _ = _turn(ChatLinks(FakeClient([ev("run_completed", "Done.")])), HEARD)
    assert tts.unmark(out["speech"])[0] == "Done." and matrix == []                  # the agent posts its own


def test_an_agent_without_a_chat_has_nothing_posted(home, matrix):
    links = ChatLinks(None, down=True)
    links.runtime.load = lambda name: {"name": name, "model": {}}
    _turn(links, HEARD)
    assert matrix == []
