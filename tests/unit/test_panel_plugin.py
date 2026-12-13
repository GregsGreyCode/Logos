"""logos-panel: the agent's panel_show / panel_read tools and the chip they leave in the chat (13 Dec).

Drives the tools and the post_tool_call hook by hand. Logos's answer and the agent's own Matrix send are stand-ins; nothing
here has run inside a live agent."""
import importlib.util
import json
import sys
import types
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "infra" / "agent-plugins" / "logos-panel" / "__init__.py"
ROOM, THREAD = "!robin:example.org", "$root1"
PID = "pn_" + "ab" * 12
A, B = "of_" + "a" * 24, "of_" + "b" * 24
DATA = {"offers": [{"id": A, "note": "Cheapest"}, {"id": B}], "pick": A}


@pytest.fixture
def pp(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("LOGOS_PANELS_URL", "http://logos.example:8091/api/v2/agent-panels")
    monkeypatch.setenv("LOGOS_PANELS_TOKEN", "tok")
    monkeypatch.setenv("LOGOS_AGENT_NAME", "gary")
    spec = importlib.util.spec_from_file_location("logos_panel_test", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    env = {"HERMES_SESSION_PLATFORM": "matrix", "HERMES_SESSION_CHAT_ID": ROOM, "HERMES_SESSION_THREAD_ID": ""}
    mod.env = env
    monkeypatch.setitem(sys.modules, "gateway.session_context", types.SimpleNamespace(get_session_env=lambda k, d="": env.get(k, d)))
    mod.asked, mod.posted = [], []
    mod.answer = {"id": PID, "v": 1, "tell": "Open beside the chat."}

    class Resp:
        def __init__(self, body): self.body = body
        def read(self): return json.dumps(self.body).encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def urlopen(req, timeout=0):
        mod.asked.append(json.loads(req.data))
        if isinstance(mod.answer, Exception):
            raise mod.answer
        return Resp(mod.answer)
    monkeypatch.setattr(mod.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(mod, "send", lambda chat, content: mod.posted.append((chat, content)) or True)
    return mod


def show(pp, **more):
    return json.loads(pp.handle_show({"kind": "compare", "title": "Kettles", "data": DATA, **more}))


def test_the_room_and_thread_come_from_the_session_never_the_arguments(pp):
    pp.env["HERMES_SESSION_THREAD_ID"] = THREAD
    show(pp, room="!evil:example.org", thread="$other", token="x", agent="bela")
    sent = pp.asked[0]
    assert sent["room"] == ROOM and sent["thread"] == THREAD and sent["action"] == "show"
    assert sent["agent"] == "gary" and sent["token"] == "tok" and "evil" not in json.dumps(sent) and "$other" not in json.dumps(sent)
    assert sent["kind"] == "compare" and sent["title"] == "Kettles" and sent["data"] == DATA


def test_no_chat_no_call(pp):
    for env in ({"HERMES_SESSION_PLATFORM": "cron"}, {"HERMES_SESSION_PLATFORM": "matrix", "HERMES_CRON_SESSION": "1", "HERMES_SESSION_CHAT_ID": ROOM},
                {"HERMES_SESSION_PLATFORM": "matrix"}):
        pp.env.clear(); pp.env.update(env)
        got = show(pp)
        assert got["error"] == "no_chat" and pp.asked == []


def test_the_chip_is_posted_from_the_agent_in_the_conversation(pp):
    pp.env["HERMES_SESSION_THREAD_ID"] = THREAD
    got = show(pp)
    assert got == {"id": PID, "v": 1, "tell": "Open beside the chat."}
    assert pp.posted == []                                             # nothing until the tool has answered
    pp.shown(tool_name="panel_show", result=json.dumps(got))
    (chat, content), = pp.posted
    assert chat == ROOM
    assert content["msgtype"] == "m.notice" and content["body"] == "Comparison: Kettles"
    assert content["org.logos.panel"] == {"id": PID, "kind": "compare", "v": 1}
    assert content["m.relates_to"] == {"rel_type": "m.thread", "event_id": THREAD, "is_falling_back": True, "m.in_reply_to": {"event_id": THREAD}}
    pp.shown(tool_name="panel_show", result=json.dumps(got))             # once only
    assert len(pp.posted) == 1


def test_in_the_main_chat_the_chip_is_not_threaded(pp):
    got = show(pp)
    pp.shown(tool_name="panel_show", result=json.dumps(got))
    assert "m.relates_to" not in pp.posted[0][1]


def test_the_hook_ignores_other_tools_and_failed_shows(pp):
    pp.shown(tool_name="terminal", result="{}")
    pp.answer = {"error": "wrong_room", "tell": "That is not a chat you are in."}
    got = show(pp)
    assert got["tell"] == "That is not a chat you are in."
    pp.shown(tool_name="panel_show", result=json.dumps(got))
    assert pp.posted == []


def test_the_hook_works_without_a_result_handed_over(pp):
    show(pp)
    pp.shown(tool_name="mcp__x__panel_show")
    assert len(pp.posted) == 1 and pp.posted[0][1]["org.logos.panel"]["id"] == PID


def test_logos_not_answering_is_a_plain_sentence_not_an_error(pp):
    pp.answer = urllib.error.URLError("down")
    got = show(pp)
    assert got["error"] == "unavailable" and "did not answer" in got["tell"]
    pp.shown(tool_name="panel_show", result=json.dumps(got))
    assert pp.posted == []
    pp.answer = OSError("reset")
    assert json.loads(pp.handle_read({"id": PID}))["error"] == "unavailable"


def test_logos_refusing_gives_its_words(pp):
    pp.answer = urllib.error.HTTPError("u", 429, "x", {}, __import__("io").BytesIO(b'{"error":"slow_down","tell":"Wait a little."}'))
    assert show(pp) == {"error": "slow_down", "tell": "Wait a little."}
    pp.answer = urllib.error.HTTPError("u", 500, "x", {}, __import__("io").BytesIO(b"<html>"))
    assert "refused" in show(pp)["tell"]


def test_a_failing_matrix_send_never_breaks_the_turn(pp, monkeypatch):
    def boom(chat, content): raise RuntimeError("no adapter")
    monkeypatch.setattr(pp, "send", boom)
    got = show(pp)
    assert pp.shown(tool_name="panel_show", result=json.dumps(got)) is None


def test_read_asks_for_the_id_in_this_room(pp):
    pp.answer = {"kind": "compare", "title": "Kettles", "v": 1, "data": DATA}
    got = json.loads(pp.handle_read({"id": PID, "room": "!evil:x"}))
    assert got["data"] == DATA
    assert pp.asked[0] == {"action": "read", "room": ROOM, "thread": "", "id": PID, "agent": "gary", "token": "tok"}


def test_not_set_up_means_no_tools_and_a_plain_answer(pp, monkeypatch):
    monkeypatch.delenv("LOGOS_PANELS_TOKEN")
    monkeypatch.setattr(pp, "HOME", "/nonexistent")
    assert not pp.available() and show(pp)["error"] == "off"


def test_register_adds_both_tools_and_the_hook(pp):
    seen = {"tools": [], "hooks": []}
    ctx = types.SimpleNamespace(register_tool=lambda **kw: seen["tools"].append(kw["name"]), register_hook=lambda n, f: seen["hooks"].append(n))
    pp.register(ctx)
    assert seen == {"tools": ["panel_show", "panel_read"], "hooks": ["post_tool_call"]}
    assert len(json.dumps([pp.SHOW_SCHEMA, pp.READ_SCHEMA])) < 1600      # short schemas
