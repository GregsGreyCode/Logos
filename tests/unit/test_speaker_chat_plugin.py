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
    c = m.content_for("hi", "Not done", False, outcome="not_done", why="off", asked_at=7)["org.logos.speaker"]
    assert c["outcome"] == "not_done" and c["why"] == "off" and c["asked_at"] == 7.0 and "kept_id" not in c
    assert m.content_for("hi", "ok", False, by="logos")["org.logos.speaker"]["outcome"] == "done"
