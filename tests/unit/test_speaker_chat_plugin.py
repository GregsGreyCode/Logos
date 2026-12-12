"""logos-speaker-chat: a house speaker exchange is posted in the agent's Matrix room (V1.3)."""
import asyncio
import importlib.util
import json
import logging
import sys
import threading
import types
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos-speaker-chat" / "__init__.py"
CONF = {"LOGOS_AGENT_NAME": "household", "MATRIX_HOME_ROOM": "!room:example.org"}
OWN = "!own:example.org"          # the asking person's own chat with the household agent


def load(monkeypatch, tmp_path, conf=CONF):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for k in CONF:
        monkeypatch.delenv(k, raising=False)
    for k, v in conf.items():
        monkeypatch.setenv(k, v)
    spec = importlib.util.spec_from_file_location("logos_speaker_chat_test", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class MatrixAdapter:
    def __init__(self, fail_first=False):
        self.sent, self.fail_first = [], fail_first
        self._client = types.SimpleNamespace(crypto=self)
        self.shared = 0

    async def share_keys(self):
        self.shared += 1

    async def _send_room_message(self, room, content):
        if self.fail_first:
            self.fail_first = False
            raise RuntimeError("no session keys")
        self.sent.append((room, content))
        return "$event"

    def _markdown_to_html(self, text):
        return f"<p>{text}</p>"


class Runner:
    """A gateway runner with its loop on a thread, as hermes's gateway has."""
    def __init__(self, adapter):
        self.adapters = {"matrix": adapter}
        room = CONF["MATRIX_HOME_ROOM"]
        self.session_store = types.SimpleNamespace(list_sessions=lambda: [
            types.SimpleNamespace(session_key=f"agent:main:matrix:group:{room}:$thread", session_id="thread-sid"),
            types.SimpleNamespace(session_key=f"agent:main:api_server:dm:voice-household-sat", session_id="voice-sid"),
            types.SimpleNamespace(session_key=f"agent:main:matrix:group:{room}", session_id="room-sid"),
            types.SimpleNamespace(session_key=f"agent:main:matrix:dm:{OWN}", session_id="own-sid")])
        self._gateway_loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._gateway_loop.run_forever, daemon=True)
        self.thread.start()

    def drain(self):
        done = threading.Event()
        self._gateway_loop.call_soon_threadsafe(lambda: self._gateway_loop.call_soon(done.set))
        done.wait(2)

    def stop(self):
        self._gateway_loop.call_soon_threadsafe(self._gateway_loop.stop)
        self.thread.join(2)


@pytest.fixture
def mirrored(monkeypatch):
    calls = []
    mirror = types.ModuleType("gateway.mirror")
    mirror.mirror_to_session = lambda *a, **k: calls.append((a, k)) or True
    monkeypatch.setitem(sys.modules, "gateway.mirror", mirror)
    return calls


def test_only_this_agents_speaker_sessions(monkeypatch, tmp_path):
    m = load(monkeypatch, tmp_path)
    assert m.is_speaker_session("voice-household-satellite1-20261127", "household")
    assert not m.is_speaker_session("voice-probe-household-20261127-043000", "household")   # the nightly check
    assert not m.is_speaker_session("voice-gary-satellite1-20261127", "household")
    assert not m.is_speaker_session("20261127_101010_abcd", "household")                  # a Matrix chat
    assert not m.is_speaker_session("voice-household-x", "")


def test_result_fields_are_in_the_key_only_when_given(monkeypatch, tmp_path):
    m = load(monkeypatch, tmp_path)
    assert m.content_for("hi", "ok", False)["org.logos.speaker"] == {"heard": "hi", "late": False}
    c = m.content_for("hi", "Kept", True, outcome="kept", why="off", asked_at=7, kept_id="ab")["org.logos.speaker"]
    assert c["outcome"] == "kept" and c["why"] == "off" and c["asked_at"] == 7.0 and c["kept_id"] == "ab"
    assert m.content_for("hi", "ok", False, by="logos")["org.logos.speaker"]["outcome"] == "done"
    k = m.content_for("hi", "ok", True, kept=True, kept_id="ab")["org.logos.speaker"]
    assert k["outcome"] == "done" and k["kept"] is True and k["kept_id"] == "ab"


def test_a_kept_session_gives_done_and_its_id(monkeypatch, tmp_path):
    m = load(monkeypatch, tmp_path)
    sent = []

    async def send(adapter, room, content):
        sent.append(content)
    monkeypatch.setattr(m, "_send", send)
    monkeypatch.setattr(m, "logos_settings", lambda: {})
    asyncio.run(m._held_then_send(object(), "!r", "hi", "done", True, "", "voice-household-kept-ab12"))
    assert sent[0]["org.logos.speaker"]["kept_id"] == "ab12" and sent[0]["org.logos.speaker"]["outcome"] == "done"


def test_content_quotes_the_words_heard_inside_the_agents_message(monkeypatch, tmp_path):
    m = load(monkeypatch, tmp_path)
    c = m.content_for("  what's on\n tomorrow? ", "**Dentist** at ten.", False, lambda t: "<p><b>Dentist</b> at ten.</p>")
    assert c["msgtype"] == "m.notice"                       # answered out loud: a record, not unread
    assert c["body"] == "🔊 Heard at the house speaker:\n> “what's on tomorrow?”\n\n**Dentist** at ten."
    assert c["org.logos.speaker"] == {"heard": "what's on tomorrow?", "late": False}
    assert "<blockquote>“what&#x27;s on tomorrow?”</blockquote><p><b>Dentist</b>" in c["formatted_body"]
    late = m.content_for("hi", "<b>x</b>", True)
    assert late["msgtype"] == "m.text"                      # the speaker said it would be in the chat
    assert late["org.logos.speaker"]["late"] is True
    assert "<p>&lt;b&gt;x&lt;/b&gt;</p>" in late["formatted_body"]       # no html helper: escaped


def test_a_speaker_turn_is_posted_in_the_home_room_and_the_chat_is_told(monkeypatch, tmp_path, mirrored, caplog):
    m = load(monkeypatch, tmp_path)
    adapter = MatrixAdapter()
    runner = Runner(adapter)
    monkeypatch.setattr(m, "_runner", lambda: runner)
    try:
        with caplog.at_level(logging.INFO, logger="logos.speaker_chat"):
            m.started(session_id="voice-household-sat-20261127", turn_id="t1")
            m.finished(session_id="voice-household-sat-20261127", turn_id="t1",
                       user_message="Add oat milk to the shopping list", assistant_response="Done, oat milk is on it.")
            runner.drain()
            for _ in range(50):
                if mirrored:
                    break
                threading.Event().wait(0.02)
    finally:
        runner.stop()
    (room, content), = adapter.sent
    assert room == "!room:example.org"
    assert content["msgtype"] == "m.notice" and "oat milk" in content["body"]
    (args, kw), = mirrored
    assert args[:2] == ("matrix", "!room:example.org") and kw["role"] == "user"
    assert kw["session_id"] == "room-sid"                    # the room's own conversation, not a thread
    assert "house speaker" in args[2] and "Add oat milk" in args[2]
    assert "oat milk" not in caplog.text.lower()            # never the words


def test_late_answer_is_a_normal_message(monkeypatch, tmp_path, mirrored):
    m = load(monkeypatch, tmp_path)
    adapter = MatrixAdapter(fail_first=True)
    runner = Runner(adapter)
    monkeypatch.setattr(m, "_runner", lambda: runner)
    try:
        m.started(session_id="voice-household-sat-20261127", turn_id="t2")
        m._started["t2"] -= m.SPEAKER_WAIT_S + 1
        m.finished(session_id="voice-household-sat-20261127", turn_id="t2", user_message="plan a week of dinners",
                   assistant_response="Here is the plan…")
        runner.drain()
    finally:
        runner.stop()
    (_, content), = adapter.sent
    assert content["msgtype"] == "m.text" and adapter.shared == 1     # retried once after sharing keys


def test_other_turns_and_empty_answers_are_not_posted(monkeypatch, tmp_path):
    m = load(monkeypatch, tmp_path)
    posted = []
    monkeypatch.setattr(m, "post", lambda *a, **k: posted.append(a))
    m.finished(session_id="20261127_room_session", turn_id="a", user_message="hi", assistant_response="hello")
    m.finished(session_id="voice-probe-household-20261127-043000", turn_id="b", user_message="What day is it today?",
               assistant_response="Friday.")
    m.finished(session_id="voice-household-sat-20261127", turn_id="c", user_message="hi", assistant_response=None)
    m.finished(session_id="voice-household-sat-20261127", turn_id="d", user_message="", assistant_response="x")
    m.finished(session_id="voice-household-sat-20261127", turn_id="e", user_message="I'm on the telly",
               assistant_response="[not for me]")                    # not said to it (1 Dec): no post
    m.finished(session_id="voice-household-sat-20261127", turn_id="f", user_message="read me my mail",
               assistant_response="[need more]")                     # a short turn handed over (5 Dec): no post
    assert posted == []


def test_without_a_home_room_or_matrix_nothing_breaks(monkeypatch, tmp_path):
    m = load(monkeypatch, tmp_path, {"LOGOS_AGENT_NAME": "household"})
    runner = Runner(MatrixAdapter())
    assert m.post("hi", "hello", False, runner=runner) is False
    runner.stop()
    m = load(monkeypatch, tmp_path)
    assert m.post("hi", "hello", False, runner=types.SimpleNamespace(adapters={}, _gateway_loop=None)) is False
    monkeypatch.setattr(m, "_runner", lambda: None)
    m.finished(session_id="voice-household-sat-20261127", turn_id="e", user_message="hi", assistant_response="hello")


def test_settings_fall_back_to_the_agents_env_file(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("LOGOS_AGENT_NAME=dev\nMATRIX_HOME_ROOM=!dm:example.org\n")
    m = load(monkeypatch, tmp_path, {})
    assert m.settings() == {"LOGOS_AGENT_NAME": "dev", "MATRIX_HOME_ROOM": "!dm:example.org"}


def test_registers_both_hooks(monkeypatch, tmp_path):
    m = load(monkeypatch, tmp_path)
    got = []
    m.register(types.SimpleNamespace(register_hook=lambda name, fn: got.append(name)))
    assert got == ["pre_llm_call", "post_llm_call"]


def test_no_room_conversation_yet_means_no_mirror(monkeypatch, tmp_path, mirrored):
    m = load(monkeypatch, tmp_path)
    assert m.room_session(types.SimpleNamespace(session_store=types.SimpleNamespace(list_sessions=lambda: [])), "!r") is None
    assert m.room_session(types.SimpleNamespace(), "!r") is None
    m._mirror(types.SimpleNamespace(), "!r", "hi", "hello")
    assert mirrored == []


def test_who_spoke_is_named_when_logos_recognised_the_voice(monkeypatch, tmp_path, mirrored):
    m = load(monkeypatch, tmp_path)
    assert m.speaker_of("[Speaker: Béla] Add milk") == ("Béla", "Add milk")
    assert m.speaker_of("Add milk") == ("", "Add milk")
    assert m.speaker_of("[Speaker: ] x")[0] == ""
    c = m.content_for("Add milk", "Done.", False, who="Béla")
    assert c["body"].startswith("🔊 Béla at the house speaker:\n> “Add milk”")
    assert c["org.logos.speaker"] == {"heard": "Add milk", "late": False, "who": "Béla"}
    assert "Béla at the house speaker:" in c["formatted_body"]
    assert "Béla said it" in m.mirror_text("Add milk", "Done.", "Béla")
    assert "who said it is not known" in m.mirror_text("Add milk", "Done.")
    adapter = MatrixAdapter()
    runner = Runner(adapter)
    monkeypatch.setattr(m, "_runner", lambda: runner)
    try:
        m.finished(session_id="voice-household-sat-20261127", turn_id="t9",
                   user_message="[Speaker: Gary] What's on today?", assistant_response="Nothing much.")
        runner.drain()
    finally:
        runner.stop()
    (_, content), = adapter.sent
    assert content["org.logos.speaker"]["heard"] == "What's on today?" and content["org.logos.speaker"]["who"] == "Gary"


# ── a private answer held from the speaker (3 Dec): the post alerts ─────────────────────────────────────────────────

FAST = {"LOGOS_FAST_HOME_URL": "http://logos.invalid/api/v2/fast-home", "LOGOS_FAST_HOME_TOKEN": "tok"}


def test_a_held_answer_is_a_normal_message_that_says_it_was_private(monkeypatch, tmp_path):
    m = load(monkeypatch, tmp_path)
    c = m.content_for("any new email?", "The bank wrote about the loan.", False, held=True)
    assert c["msgtype"] == "m.text"                          # alerts: the speaker said it is in the chat
    assert c["body"] == ("🔒 From the speaker (private, so not said aloud):\n> “any new email?”\n\n"
                         "The bank wrote about the loan.")
    assert c["org.logos.speaker"] == {"heard": "any new email?", "late": False, "held": True}
    assert c["formatted_body"].startswith("<p>🔒 <em>From the speaker (private, so not said aloud):</em></p>")
    named = m.content_for("any new email?", "x", False, who="Alex", held=True)
    assert named["body"].startswith("🔒 From the speaker, Alex asked (private, so not said aloud):")
    quiet = m.content_for("any new email?", "x", False)
    assert quiet["msgtype"] == "m.notice" and "held" not in quiet["org.logos.speaker"]   # answered aloud: quiet
    assert "was private" in m.mirror_text("any new email?", "x", held=True)
    assert "private" not in m.mirror_text("any new email?", "x")


def test_ask_held_asks_logos_on_the_fast_home_path(monkeypatch, tmp_path):
    m = load(monkeypatch, tmp_path, {**CONF, **FAST})
    sent = []

    class Reply:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self.data

    answers = [b'{"held": true}', b'{"held": false}', b"{}"]
    monkeypatch.setattr(m.urllib.request, "urlopen",
                        lambda req, timeout: sent.append((req, timeout)) or Reply(answers.pop(0)))
    assert m.ask_held("voice-household-sat-20261203") is True
    assert m.ask_held("voice-household-sat-20261203") is False
    assert m.ask_held("voice-household-sat-20261203") is False
    req, timeout = sent[0]
    assert req.full_url == FAST["LOGOS_FAST_HOME_URL"] and req.get_method() == "POST"
    assert req.get_header("Authorization") == "Bearer tok"
    assert json.loads(req.data) == {"agent": "household", "op": "speaker_held",
                                    "session_id": "voice-household-sat-20261203"}
    assert m.ask_held("") is False and len(sent) == 3                           # no session: not asked

    def broken(req, timeout):
        raise OSError("refused")
    monkeypatch.setattr(m.urllib.request, "urlopen", broken)
    assert m.ask_held("voice-household-sat-20261203") is False                 # Logos not there: as before
    m2 = load(monkeypatch, tmp_path)                                            # no fast-home door: never asks
    assert m2.ask_held("voice-household-sat-20261203") is False


def _post_turn(monkeypatch, tmp_path, held, mirrored, own="", adapter=None):
    m = load(monkeypatch, tmp_path, {**CONF, **FAST})
    asked = []
    monkeypatch.setattr(m, "ask_route", lambda sid, *a, **k: asked.append(sid) or (held, own))
    adapter = adapter or MatrixAdapter()
    runner = Runner(adapter)
    monkeypatch.setattr(m, "_runner", lambda: runner)
    try:
        m.started(session_id="voice-household-sat-20261203", turn_id="h1")
        m.finished(session_id="voice-household-sat-20261203", turn_id="h1",
                   user_message="[Speaker: Alex] any new email?", assistant_response="The bank wrote.")
        for _ in range(100):
            if adapter.sent and mirrored:
                break
            threading.Event().wait(0.02)
    finally:
        runner.stop()
    assert asked == ["voice-household-sat-20261203"]
    return adapter.sent


def test_a_held_turn_is_posted_alerting(monkeypatch, tmp_path, mirrored):
    (_, content), = _post_turn(monkeypatch, tmp_path, True, mirrored)
    assert content["msgtype"] == "m.text" and content["org.logos.speaker"]["held"] is True
    assert content["body"].startswith("🔒 From the speaker, Alex asked (private, so not said aloud):")
    assert "was private" in mirrored[0][0][2]


def test_a_turn_said_aloud_stays_a_quiet_notice(monkeypatch, tmp_path, mirrored):
    (_, content), = _post_turn(monkeypatch, tmp_path, False, mirrored)
    assert content["msgtype"] == "m.notice" and "held" not in content["org.logos.speaker"]
    assert content["body"].startswith("🔊 Alex at the house speaker:")


def test_ask_route_gives_the_persons_own_chat(monkeypatch, tmp_path):
    m = load(monkeypatch, tmp_path, {**CONF, **FAST})

    class Reply:
        def __init__(self, data):
            self.data = data

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self.data

    answers = [b'{"held": false, "room": "!own:example.org"}', b'{"held": true, "room": ""}',
               b'{"held": false, "room": "not a room id"}', b'{"held": true}', b'[]']
    monkeypatch.setattr(m.urllib.request, "urlopen", lambda req, timeout: Reply(answers.pop(0)))
    assert m.ask_route("voice-household-sat-20261204") == (False, OWN)
    assert m.ask_route("voice-household-sat-20261204") == (True, "")
    assert m.ask_route("voice-household-sat-20261204") == (False, "")          # never anything but a room id
    assert m.ask_held("voice-household-sat-20261204") is True                   # the older question still answers
    assert m.ask_route("voice-household-sat-20261204") == (False, "")


def test_a_private_request_is_posted_in_the_persons_own_chat(monkeypatch, tmp_path, mirrored):
    (room, content), = _post_turn(monkeypatch, tmp_path, False, mirrored, own=OWN)
    assert room == OWN and content["org.logos.speaker"]["own"] is True
    assert content["body"].startswith("🔊 Alex at the house speaker:") and content["msgtype"] == "m.notice"
    for _ in range(100):
        if mirrored:
            break
        threading.Event().wait(0.02)
    (args, kwargs), = mirrored
    assert args[1] == OWN and kwargs["session_id"] == "own-sid"                # that chat's conversation is told
    assert "this chat of theirs alone" in args[2]


def test_a_held_private_request_alerts_in_the_persons_own_chat(monkeypatch, tmp_path, mirrored):
    (room, content), = _post_turn(monkeypatch, tmp_path, True, mirrored, own=OWN)
    assert room == OWN and content["msgtype"] == "m.text" and content["org.logos.speaker"]["held"] is True


def test_the_home_room_when_the_persons_own_chat_refuses(monkeypatch, tmp_path, mirrored):
    class Refusing(MatrixAdapter):
        async def _send_room_message(self, room, content):
            if room == OWN:
                raise RuntimeError("not in this room")
            return await super()._send_room_message(room, content)
    Refusing.__name__ = "MatrixAdapter"                 # how the plugin finds the Matrix adapter
    (room, content), = _post_turn(monkeypatch, tmp_path, False, mirrored, own=OWN, adapter=Refusing())
    assert room == CONF["MATRIX_HOME_ROOM"]
