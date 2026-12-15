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


# ── an answer written into the chat as it comes (15 Dec, docs/streaming.md) ──────────────────

def hold(app, steps, hold_s=None, monkeypatch=None):
    """Steps in one running app: ("note", event, state, text), ("push", event, key) or ("wait", s). Returns how many
    alerts had gone out after each step, and what the last push was answered."""
    if hold_s is not None:
        monkeypatch.setattr(at, "HOLD_S", hold_s)

    async def run():
        counts, answers = [], []
        async with TestClient(TestServer(app)) as client:
            for step in steps:
                if step[0] == "note":
                    app["alert_writing"].put(step[1], "gary", step[2], step[3])
                    if step[3]:
                        app["alert_text"].put(step[1], "gary", step[3])
                elif step[0] == "push":
                    r = await client.post(push.NOTIFY_PATH, json={"notification": {
                        "event_id": step[1], "room_id": "!r", "sender": "@gary-agent:x", "sender_display_name": "Gary's agent",
                        "counts": {"unread": 1}, "devices": [{"app_id": "logos.web", "pushkey": k} for k in step[2:]]}})
                    answers.append(await r.json())
                else:
                    await asyncio.sleep(step[1])
                await asyncio.sleep(0.03)
                counts.append(len(app["sent"]))
        return counts, answers
    return asyncio.run(run())


def test_the_alert_waits_until_the_answer_is_written(app):
    g = app["push_store"].add("gary", "https://push.example/1", "p", "a", "Pixel")
    counts, answers = hold(app, [("note", "$e", "writing", "The"), ("push", "$e", g, "unknown"),
                                 ("note", "$e", "writing", "The dentist is"),
                                 ("note", "$e", "done", "The dentist is at 10:30 on Friday"),
                                 ("note", "$e", "writing", "late and ignored")])
    assert counts == [0, 0, 0, 1, 1]                                     # one alert, at the end
    assert answers == [{"rejected": ["unknown"]}]                        # the Matrix server was answered at once
    assert app["sent"][0][1]["body"] == "The dentist is at 10:30 on Friday"


def test_an_answer_already_done_alerts_at_once_and_a_private_phone_says_nothing(app):
    g = app["push_store"].add("gary", "https://push.example/1", "p", "a", "Pixel")
    b = app["push_store"].add("bela", "https://push.example/2", "p", "a", "Pixel")
    counts, _ = hold(app, [("note", "$e", "done", "Yes, booked"), ("push", "$e", g, b)])
    assert counts == [0, 2]
    by = dict(app["sent"])
    assert by["gary"]["body"] == "Yes, booked" and by["bela"]["title"] == "Logos" and "booked" not in json.dumps(by["bela"])


def test_words_before_a_tool_get_no_alert_once_the_answer_followed(app):
    g = app["push_store"].add("gary", "https://push.example/1", "p", "a", "Pixel")
    counts, _ = hold(app, [("note", "$a", "writing", "Let me check"), ("push", "$a", g), ("note", "$a", "drop", ""),
                           ("note", "$b", "writing", "You"), ("push", "$b", g), ("note", "$b", "done", "You are free")])
    assert counts == [0, 0, 0, 0, 0, 1] and app["sent"][0][1]["body"] == "You are free"


def test_an_agent_that_never_says_done_still_alerts_with_what_it_wrote(app, monkeypatch):
    g = app["push_store"].add("gary", "https://push.example/1", "p", "a", "Pixel")
    counts, _ = hold(app, [("note", "$e", "writing", "The"), ("push", "$e", g), ("note", "$e", "writing", "The plan is"),
                           ("wait", 0.5)], 0.3, monkeypatch)
    assert counts == [0, 0, 0, 1] and app["sent"][0][1]["body"] == "The plan is"


def test_what_is_held_goes_out_when_logos_stops(app):
    g = app["push_store"].add("gary", "https://push.example/1", "p", "a", "Pixel")
    counts, _ = hold(app, [("note", "$e", "writing", "The plan"), ("push", "$e", g)])
    assert counts == [0, 0] and [m["body"] for _, m in app["sent"]] == ["The plan"]


def test_only_the_agent_itself_can_hold_its_alert():
    async def run():
        w = at.Writing()
        w.put("$e", "gary", "writing", "Hi")
        w.put("$e", "other", "drop", "")
        return w.get("$e", "@gary-agent:x")["state"], w.get("$e", "@other-agent:x")
    assert asyncio.run(run()) == ("writing", None)


def test_the_endpoint_takes_the_state(home):
    app = web.Application()
    at.register(app)
    base = {"agent": "gary", "token": at.token_for("gary"), "event_id": "$e", "text": "The"}

    async def run():
        async with TestClient(TestServer(app)) as client:
            return [(await client.post(at.PATH, json={**base, **more})).status for more in (
                {"state": "nonsense"}, {"state": "writing"}, {"state": "done", "text": "The whole"}, {"event_id": "$w"})]
    assert asyncio.run(run()) == [400, 200, 200, 200]
    it = app["alert_writing"].get("$e", "@gary-agent:x")
    assert (it["state"], it["words"]) == ("done", "The whole")
    assert app["alert_writing"].get("$w", "@gary-agent:x") is None       # a message sent whole: never held


def streamed(monkeypatch, script):
    """``script(consumer, adapter)`` as hermes's stream consumer would run it, with the plugin on; the notes, in order."""
    import inspect
    p = load_plugin()
    notes = []

    def note(event_id, text, conf, **kw):
        notes.append((event_id, text, kw.get("state", "")))
    monkeypatch.setattr(p, "note", note)

    class Result:
        success = True

    class Adapter:
        n = 0

        async def _send_room_message(self, chat_id, content):
            Adapter.n += 1
            return f"${Adapter.n}"

        async def edit_message(self, chat_id, message_id, content, *, finalize=False):
            return Result()

    class Consumer:
        async def run(self, a):
            await script(self, a)

        def _reset_segment_state(self, *, preserve_no_edit=False):
            pass

        async def _suppress_silence_marker(self):
            pass
    p.patch(Adapter, {p.TOKEN_ENV: "t", p.URL_ENV: "http://x", p.AGENT_ENV: "gary"}, Consumer)
    assert "metadata" not in inspect.signature(Adapter.edit_message).parameters      # hermes looks (logos-reactions)

    async def run():
        a = Adapter()
        try:
            await asyncio.create_task(Consumer().run(a))
        except (RuntimeError, asyncio.CancelledError):
            pass
        await a._send_room_message("!r", {"msgtype": "m.text", "body": "whole"})     # outside an answer: as before
        while p._TASKS:
            await asyncio.sleep(0.01)
    asyncio.run(run())
    return [n for n in notes if n[1] != "whole"], [n for n in notes if n[1] == "whole"]


def say(text):
    return "!r", {"msgtype": "m.text", "body": text}


def test_the_plugin_says_writing_then_done(monkeypatch):
    async def script(c, a):
        await a._send_room_message(*say("The"))
        await a.edit_message("!r", "$1", "The bins")
        await a.edit_message("!r", "$1", "The bins " + "x" * 500)
        await a.edit_message("!r", "$1", "The bins " + "x" * 900)        # the opening is known: no more until the end
    notes, whole = streamed(monkeypatch, script)
    assert [(e, len(t), s) for e, t, s in notes] == [("$1", 3, "writing"), ("$1", 8, "writing"), ("$1", 509, "writing"),
                                                     ("$1", 909, "done")]
    assert whole == [("$2", "whole", "")]


def test_the_plugin_alerts_for_the_answer_not_the_words_before_a_tool(monkeypatch):
    async def script(c, a):
        await a._send_room_message(*say("Let me check"))
        c._reset_segment_state()
        await a._send_room_message(*say("You are free"))
        await a._send_room_message(*say("and the rest of a very long answer"))
    notes, _ = streamed(monkeypatch, script)
    assert [(e, s) for e, _, s in notes] == [("$1", "writing"), ("$1", "drop"), ("$2", "writing"), ("$3", "drop"), ("$2", "done")]
    assert notes[-1][1] == "You are free"


def test_the_plugin_ends_an_answer_that_was_stopped_failed_or_taken_back(monkeypatch):
    async def fails(c, a):
        await a._send_room_message(*say("Half an"))
        raise RuntimeError("stopped")

    async def cancelled(c, a):
        await a._send_room_message(*say("Half an"))
        raise asyncio.CancelledError

    async def silent(c, a):
        await a._send_room_message(*say("NO"))
        await c._suppress_silence_marker()

    async def only_a_tool(c, a):                                         # the words before a tool, then nothing more
        await a._send_room_message(*say("Let me check"))
        c._reset_segment_state()
    ends = [streamed(monkeypatch, s)[0][-1][2] for s in (fails, cancelled, silent, only_a_tool)]
    assert ends == ["done", "done", "drop", "done"]


def test_a_hermes_without_its_stream_consumer_is_as_before(monkeypatch):
    p = load_plugin()
    assert p.patch_consumer(None, {}) is False and p.patch_consumer(object, {}) is False
