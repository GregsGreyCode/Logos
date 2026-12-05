"""An agent's reply says what it wrote in the phone alert (gateway/alert_text.py, logos-alert-text)."""
import asyncio
import importlib.util
import json
import stat
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import alert_text as at
from gateway import push

PLUGIN = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos-alert-text" / "__init__.py"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    return tmp_path


def test_each_agent_has_its_own_token_and_the_key_stays_private(home):
    g, h = at.token_for("gary"), at.token_for("household")
    assert g != h and at.token_for("gary") == g
    assert at.valid("gary", g) and not at.valid("household", g) and not at.valid("gary", "") and not at.valid("", g)
    mode = stat.S_IMODE((home / "logos" / at.KEY_FILE).stat().st_mode)
    assert mode == 0o600


def test_only_its_own_messages():
    assert at.sender_is("gary", "@gary-agent:logos.local")
    assert not at.sender_is("gary", "@gary:logos.local")                 # Gary himself
    assert not at.sender_is("gary", "@household-agent:logos.local")
    assert not at.sender_is("gr", "@gary-agent:logos.local")


def test_the_words_a_phone_shows():
    assert at.shorten("**Bins** go out\n\ntonight") == "Bins go out tonight"
    assert at.shorten("# Plan\n- one\n- two") == "Plan one two"
    long = "word " * 100
    s = at.shorten(long)
    assert len(s) <= at.SHOWN + 1 and s.endswith("…") and not s.endswith(" …")


def test_kept_for_two_minutes_then_forgotten():
    now = [0.0]
    k = at.Kept(clock=lambda: now[0])
    k.put("$e", "gary", "Hello")
    assert k.get("$e") == ("gary", "Hello")
    now[0] = at.KEEP_S + 1
    assert k.get("$e") is None and k.items == {}


def test_waits_for_words_that_arrive_just_after_the_push():
    async def run():
        k = at.Kept()
        asyncio.get_running_loop().call_later(0.05, k.put, "$e", "gary", "Your dentist is at 10:30")
        return await at.wait_words(k, "$e", "@gary-agent:x", timeout=1)
    assert asyncio.run(run()) == "Your dentist is at 10:30"


def test_a_persons_message_never_waits_and_a_late_note_gives_up():
    async def run():
        k = at.Kept()
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        person = await at.wait_words(k, "$p", "@gary:x", timeout=5)
        fast = loop.time() - t0
        late = await at.wait_words(k, "$q", "@gary-agent:x", timeout=0.1)
        return person, fast, late, k.waiting
    person, fast, late, waiting = asyncio.run(run())
    assert person is None and fast < 1 and late is None and waiting == {}      # far from the 5 s it would wait (0.05 s is within the reach of a busy machine)


def test_the_endpoint_takes_only_a_signed_note(home):
    app = web.Application()
    at.register(app)
    good = {"agent": "gary", "token": at.token_for("gary"), "event_id": "$e1", "text": "Done: **3 items** added"}
    bodies = [good, {**good, "event_id": "$e2", "token": at.token_for("household")},
              {**good, "event_id": "$e3", "agent": "household"}, {**good, "event_id": "not-an-event"}, {"agent": "gary"}]

    async def run():
        async with TestClient(TestServer(app)) as client:
            return [(await client.post(at.PATH, json=b)).status for b in bodies]
    assert asyncio.run(run()) == [200, 403, 403, 400, 400]
    assert app["alert_text"].get("$e1") == ("gary", "Done: 3 items added")
    assert app["alert_text"].get("$e2") is None and app["alert_text"].get("$e3") is None


# ── the alert ────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def app(tmp_path, monkeypatch):
    sent = []

    async def fake_send(session, sub, message, key):
        sent.append((sub["username"], message))
        return 201
    monkeypatch.setattr(push, "send", fake_send)
    monkeypatch.setattr(push, "alerts_private", lambda who: who == "bela")
    monkeypatch.setattr(at, "WAIT_S", 0.2)
    a = web.Application()
    push.register(a, tmp_path)
    at.register(a)
    a["sent"] = sent
    return a


def notify(app, n, keys):
    async def run():
        async with TestClient(TestServer(app)) as client:
            await client.post(push.NOTIFY_PATH, json={"notification": {**n, "devices": [
                {"app_id": "logos.web", "pushkey": k} for k in keys]}})
    asyncio.run(run())
    return dict(app["sent"])


def test_an_agents_reply_says_what_it_wrote_except_to_private_phones(app):
    g = app["push_store"].add("gary", "https://push.example/1", "p", "a", "Pixel")
    b = app["push_store"].add("bela", "https://push.example/2", "p", "a", "Pixel")
    app["alert_text"].put("$e", "household", "The green bin goes out tonight")
    by = notify(app, {"event_id": "$e", "room_id": "!g", "room_name": "Household Group", "sender": "@household-agent:x",
                      "sender_display_name": "Household agent", "counts": {"unread": 1}}, [g, b])
    assert by["gary"]["title"] == "Household Group"
    assert by["gary"]["body"] == "Household agent: The green bin goes out tonight"
    assert by["bela"]["title"] == "Logos" and "bin" not in json.dumps(by["bela"])


def test_words_from_another_agent_are_not_used(app):
    g = app["push_store"].add("gary", "https://push.example/1", "p", "a", "Pixel")
    app["alert_text"].put("$e", "household", "Pretending to be Gary's agent")
    by = notify(app, {"event_id": "$e", "room_id": "!r", "sender": "@gary-agent:x",
                      "sender_display_name": "Gary's agent", "counts": {"unread": 1}}, [g])
    assert by["gary"]["body"] == "New message"


def test_without_a_note_it_says_new_message_as_before(app):
    g = app["push_store"].add("gary", "https://push.example/1", "p", "a", "Pixel")
    by = notify(app, {"event_id": "$x", "room_id": "!r", "sender": "@gary-agent:x",
                      "sender_display_name": "Gary's agent", "counts": {"unread": 1}}, [g])
    assert by["gary"] == {"title": "Gary's agent", "body": "New message", "room": "!r", "link": "#/chat/room/!r?event=%24x",
                        "event": "$x", "unread": 1}


# ── the agent's plugin ───────────────────────────────────────────────────────────────────────

def load_plugin():
    spec = importlib.util.spec_from_file_location("logos_alert_text_plugin", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_plugin_hands_over_text_replies_after_sending(monkeypatch):
    p = load_plugin()
    notes, order = [], []
    monkeypatch.setattr(p, "note", lambda event_id, text, conf, **kw: notes.append((event_id, text, conf["LOGOS_AGENT_NAME"], kw.get("room"))))

    class Adapter:
        async def _send_room_message(self, chat_id, content):
            order.append("sent")
            return "$new"

    conf = {p.TOKEN_ENV: "t", p.URL_ENV: "http://x/api/v2/alert-text", p.AGENT_ENV: "gary"}
    p.patch(Adapter, conf)

    async def run():
        a = Adapter()
        out = [await a._send_room_message("!r", {"msgtype": "m.text", "body": "Hello"}),
               await a._send_room_message("!r", {"msgtype": "m.image", "body": "photo.jpg"}),
               await a._send_room_message("!r", {"msgtype": "m.text", "body": "* edit",
                                                 "m.relates_to": {"rel_type": "m.replace", "event_id": "$new"}})]
        await asyncio.sleep(0.05)
        return out
    assert asyncio.run(run()) == ["$new"] * 3
    assert notes == [("$new", "Hello", "gary", "!r")]                     # the room: Agents today counts per person


def test_the_plugin_does_nothing_without_its_settings():
    p = load_plugin()

    class Adapter:
        async def _send_room_message(self, chat_id, content):
            return "$e"
    before = Adapter._send_room_message
    p.patch(Adapter, {p.TOKEN_ENV: "", p.URL_ENV: "", p.AGENT_ENV: ""})
    assert Adapter._send_room_message is before


def test_a_failed_note_never_raises():
    p = load_plugin()
    assert p.note("$e", "hi", {p.TOKEN_ENV: "t", p.URL_ENV: "http://127.0.0.1:9/nothing", p.AGENT_ENV: "gary"}, timeout=0.5) is False


def test_the_deploy_tools_can_load_it_without_aiohttp():
    """scripts/logos-agent and logos-deploy run with the system Python, which has no aiohttp (23 Nov)."""
    import subprocess
    import sys
    code = ("import sys, importlib.util; sys.modules['aiohttp'] = None; "
            f"spec = importlib.util.spec_from_file_location('m', {str(Path(at.__file__))!r}); "
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); print(m.PATH)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == at.PATH


# ── an exchange at the house speaker (2 Dec) ─────────────────────────────────────────────────

def test_the_plugin_says_when_a_message_is_a_speaker_exchange(monkeypatch):
    """logos-speaker-chat posts through the same send; its org.logos.speaker mark goes along with the words.

    Each note goes to the thread pool and is never waited on, so notes can finish in any order:
    match them by event id, not by position (the first one is held back to prove it)."""
    import time
    p = load_plugin()
    notes = {}

    def note(event_id, text, conf, **kw):
        if event_id == "$1":
            time.sleep(0.05)
        notes[event_id] = kw.get("speaker")
    monkeypatch.setattr(p, "note", note)

    class Adapter:
        sent = 0

        async def _send_room_message(self, chat_id, content):
            Adapter.sent += 1
            return f"${Adapter.sent}"
    p.patch(Adapter, {p.TOKEN_ENV: "t", p.URL_ENV: "http://x/api/v2/alert-text", p.AGENT_ENV: "house"})

    async def run():
        a = Adapter()
        await a._send_room_message("!r", {"msgtype": "m.notice", "body": "🔊 Alex at the house speaker: …",
                                          p.SPEAKER_KEY: {"heard": "what's on", "late": False, "who": "Alex"}})
        await a._send_room_message("!r", {"msgtype": "m.text", "body": "🔊 Heard at the house speaker: …",
                                          p.SPEAKER_KEY: {"heard": "what's on", "late": True}})
        await a._send_room_message("!r", {"msgtype": "m.text", "body": "Hello"})
    asyncio.run(run())                                                    # waits for the thread pool on the way out
    assert notes == {"$1": {"who": "Alex", "late": False}, "$2": {"who": "", "late": True}, "$3": None}


def test_the_plugin_sends_the_speaker_field(monkeypatch):
    p = load_plugin()
    sent = {}

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        sent.update(json.loads(req.data))
        return Resp()
    monkeypatch.setattr(p.urllib.request, "urlopen", fake_urlopen)
    conf = {p.TOKEN_ENV: "t", p.URL_ENV: "http://x/api/v2/alert-text", p.AGENT_ENV: "house"}
    assert p.note("$e", "hi", conf, speaker={"who": "Alex", "late": True})
    assert sent["speaker"] == {"who": "Alex", "late": True}
    sent.clear()
    assert p.note("$e", "hi", conf) and "speaker" not in sent and "room" not in sent
    assert p.note("$e", "hi", conf, room="!abc:example.org") and sent["room"] == "!abc:example.org"


def test_the_speaker_chat_post_carries_what_the_note_needs():
    """What logos-speaker-chat puts in the message is what this plugin reads."""
    spec = importlib.util.spec_from_file_location("logos_speaker_chat_for_alert", PLUGIN.parents[1] / "logos-speaker-chat" / "__init__.py")
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)
    p = load_plugin()
    assert sc.KEY == p.SPEAKER_KEY
    assert p.speaker_of(sc.content_for("what's on", "Nothing.", False, who="Alex")) == {"who": "Alex", "late": False}
    assert p.speaker_of(sc.content_for("what's on", "Nothing.", True)) == {"who": "", "late": True}
    assert p.speaker_of(sc.content_for("any mail?", "The bank.", False, who="Alex", held=True)) == {
        "who": "Alex", "late": False, "held": True}                                # held as private (3 Dec)


def test_the_endpoint_keeps_whose_speaker_exchange_it_was(home, monkeypatch):
    monkeypatch.setattr(at, "user_by_name", lambda name: {"Alex": "alex"}.get(name))
    app = web.Application()
    at.register(app)
    base = {"agent": "house", "token": at.token_for("house"), "text": "🔊 Alex at the house speaker"}
    bodies = [{**base, "event_id": "$a", "speaker": {"who": "Alex", "late": False}},
              {**base, "event_id": "$b", "speaker": {"who": "Stranger", "late": True}},
              {**base, "event_id": "$c", "speaker": {"late": False}},
              {**base, "event_id": "$d"},
              {**base, "event_id": "$e", "speaker": {"who": "Alex", "late": False, "held": True}}]

    async def run():
        async with TestClient(TestServer(app)) as client:
            return [(await client.post(at.PATH, json=b)).status for b in bodies]
    assert asyncio.run(run()) == [200] * 5
    sp = app["alert_speaker"]
    assert at.speaker_for(sp, "$a", "@house-agent:x") == {"late": False, "user": "alex"}
    assert at.speaker_for(sp, "$b", "@house-agent:x") == {"late": True, "user": None}       # a name no one has
    assert at.speaker_for(sp, "$c", "@house-agent:x") == {"late": False, "user": None}      # voice not recognised
    assert at.speaker_for(sp, "$d", "@house-agent:x") is None                               # not at the speaker
    assert at.speaker_for(sp, "$a", "@other-agent:x") is None                               # only its own messages
    assert at.speaker_for(sp, "$a", "@alex:x") is None
    # held as private: the speaker told them it is in the chat, so it alerts them as a late answer does
    assert at.speaker_for(sp, "$e", "@house-agent:x") == {"late": True, "user": "alex"}


def test_the_speaker_is_found_by_the_name_it_gave(monkeypatch):
    import gateway.auth.db as auth_db
    users = [{"username": "alex", "display_name": "Alex P"}, {"username": "sam", "display_name": None},
             {"username": "kim", "display_name": "Jo"}, {"username": "lee", "display_name": "Jo"}]
    monkeypatch.setattr(auth_db, "list_users", lambda **kw: (users, len(users)))
    assert at.user_by_name("Alex P") == "alex" and at.user_by_name("alex") == "alex"
    assert at.user_by_name("Sam") == "sam"                                  # voice_id.display_name: login capitalised
    assert at.user_by_name("Jo") is None                                    # two people: not sure, so not anyone's
    assert at.user_by_name("") is None and at.user_by_name("Nobody") is None
