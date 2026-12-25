"""logos-reactions: a reaction on an agent's message reaches the agent (22 Nov)."""
import asyncio
import importlib.util
import sys
import types
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos-reactions" / "__init__.py"
ROOM = "!room:logos"
BOT = "@gary-agent:logos"
GARY = "@gary:logos"
REPLY = "The dentist is on Tuesday at 10:30. " + "Bring the forms. " * 20


@pytest.fixture
def rx(tmp_path, monkeypatch):
    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    store = {}

    async def record_async(chat_id, message_id, text):
        if text:
            store[f"{chat_id}:{message_id}"] = text
    sent = types.SimpleNamespace(record_async=record_async, lookup=lambda c, m: store.get(f"{c}:{m}"), store=store)
    gateway = types.ModuleType("gateway")
    gateway.rich_sent_store = sent
    monkeypatch.setitem(sys.modules, "gateway", gateway)
    monkeypatch.setitem(sys.modules, "gateway.rich_sent_store", sent)
    spec = importlib.util.spec_from_file_location("logos_reactions_test", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.sent = sent
    return mod


class Runner:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.session_store = types.SimpleNamespace(peek_session_id=lambda key: "sess-1" if key == "k:" + ROOM else None)

    def _session_key_for_source(self, source):
        return "k:" + source.chat_id

    def _is_user_authorized(self, source):
        return self.allowed


def adapter_class():
    """Just the parts of hermes's MatrixAdapter that the plugin touches."""
    class MatrixAdapter:
        def __init__(self, runner=None, gate=True):
            self.gateway_runner = runner or Runner()
            self._user_id = BOT
            self.gate = gate
            self.handled = []
            self.prompts = {}
            self.next_id = 0

        async def _send_room_message(self, chat_id, msg_content):
            self.next_id += 1
            return f"$e{self.next_id}"

        async def edit_message(self, chat_id, message_id, content, *, finalize=False):
            return types.SimpleNamespace(success=True)

        def _is_duplicate_event(self, event_id):
            return False

        async def _handle_choice_picker_reaction(self, room_id, reacts_to, key, sender):
            return reacts_to in self.prompts

        async def _resolve_message_context(self, room_id, sender, event_id, body, content, relates, mention_claimed=False):
            self.relations = getattr(self, "relations", []) + [relates]
            if not (self.gate or mention_claimed):
                return None
            return body, True, "dm", None, "Gary", types.SimpleNamespace(chat_id=room_id, user_id=sender)

        async def _build_inbound_event(self, room_id, sender, event_id, body, content, relates, ctx=None, **extra):
            body = ctx[0]                       # as hermes does: the text comes from the context
            return types.SimpleNamespace(text=body, message_id=event_id, source=ctx[5],
                                         reply_to_message_id=None, reply_to_text=None, reply_to_author_id=None)

        async def handle_message(self, event):
            self.handled.append(event)
    return MatrixAdapter


def run(coro):
    return asyncio.run(coro)


def sent_reply(rx, cls, text=REPLY, **kw):
    rx.patch(cls)
    a = cls(**kw)
    event_id = run(a._send_room_message(ROOM, {"msgtype": "m.text", "body": text}))
    return a, event_id


def test_what_the_agent_sends_and_edits_is_remembered(rx):
    cls = adapter_class()
    a, eid = sent_reply(rx, cls, "first words")
    assert rx.sent.lookup(ROOM, eid) == "first words"
    run(a.edit_message(ROOM, eid, "the finished answer", finalize=True))
    assert rx.sent.lookup(ROOM, eid) == "the finished answer"


def test_an_edit_inside_a_conversation_is_not_handed_what_hermes_does_not_take(rx):
    """10 Dec: an answer written as it comes, in a conversation: every edit failed ("unexpected keyword argument
    'metadata'") and the answer came as its first words, then the rest as new messages."""
    import inspect
    cls = adapter_class()
    a, eid = sent_reply(rx, cls, "first words")
    # As hermes's stream consumer does it: the conversation's details go along only if edit_message takes them.
    kwargs = dict(chat_id=ROOM, message_id=eid, content="the finished answer", finalize=False)
    params = inspect.signature(a.edit_message).parameters
    if "metadata" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        kwargs["metadata"] = {"thread_id": "$root"}
    assert run(a.edit_message(**kwargs)).success
    assert rx.sent.lookup(ROOM, eid) == "the finished answer"

    cls2 = adapter_class()                      # a hermes whose edit_message does take them: they still arrive

    async def edit_message(self, chat_id, message_id, content, *, finalize=False, metadata=None):
        self.got = metadata
        return types.SimpleNamespace(success=True)
    cls2.edit_message = edit_message
    b, eid = sent_reply(rx, cls2, "first words")
    assert "metadata" in inspect.signature(b.edit_message).parameters
    run(b.edit_message(ROOM, eid, "more", metadata={"thread_id": "$root"}))
    assert b.got == {"thread_id": "$root"}


def test_a_thumbs_up_is_told_at_the_next_turn_and_not_answered(rx):
    cls = adapter_class()
    a, eid = sent_reply(rx, cls)
    assert run(a._handle_choice_picker_reaction(ROOM, eid, "👍🏽", GARY)) is True
    assert a.handled == []
    got = rx._note_for_next_turn(session_id="sess-1")["context"]
    assert got.startswith('[Note from Logos, not from your person: Gary reacted 👍 to your message: "The dentist is on Tuesday at 10:30.')
    assert "…" in got and "needs no reply" in got and "lessons.md" not in got
    assert rx._note_for_next_turn(session_id="sess-1") is None     # told once


def test_thumbs_down_and_heart_go_into_lessons(rx, tmp_path):
    cls = adapter_class()
    a, eid = sent_reply(rx, cls)
    run(a._handle_choice_picker_reaction(ROOM, eid, "👎", GARY))
    run(a._handle_choice_picker_reaction(ROOM, eid, "❤", GARY))
    lines = (tmp_path / "brain" / "topics" / "lessons.md").read_text().splitlines()
    assert lines[0] == "# Lessons" and lines[3:4] == [lines[3]]
    lines = lines[4:]
    assert len(lines) == 2
    assert "Gary didn't like this reply (👎 reaction): \"The dentist" in lines[0] and lines[0].startswith("- 20")
    assert "Gary loved this reply (❤️ reaction)" in lines[1]
    note = rx._note_for_next_turn(session_id="sess-1")["context"]
    assert note.count("reacted") == 2 and "noted in topics/lessons.md" in note


def test_the_same_reaction_to_the_same_reply_is_one_line_whatever_the_day(rx, tmp_path):
    page = tmp_path / "lessons.md"
    assert rx.write_lesson("Gary", "❤", "The dentist is on Tuesday.", str(page), "2030-01-01")
    assert not rx.write_lesson("Gary", "❤️", "The dentist is on Tuesday.", str(page), "2030-01-02")     # come again
    assert rx.write_lesson("Gary", "👎", "The dentist is on Tuesday.", str(page), "2030-01-02")          # another reaction
    assert rx.write_lesson("Gary", "❤", "Another reply.", str(page), "2030-01-02")                      # another reply
    assert len([l for l in page.read_text().splitlines() if l.startswith("- ")]) == 3


def test_question_mark_and_repeat_start_a_turn_as_a_reply(rx):
    cls = adapter_class()
    a, eid = sent_reply(rx, cls)
    run(a._handle_choice_picker_reaction(ROOM, eid, "❓", GARY))
    run(a._handle_choice_picker_reaction(ROOM, eid, "🔁", GARY))
    assert [e.text for e in a.handled] == ["Explain that more.", "Try that again a different way."]
    assert all(e.reply_to_message_id == eid and e.reply_to_text == REPLY and e.reply_to_author_id == BOT
               for e in a.handled)
    assert all(e.message_id == eid for e in a.handled)     # a real event, for hermes's 👀 / ✅
    assert rx._note_for_next_turn(session_id="sess-1") is None


def test_reactions_on_other_messages_and_hermes_prompts_are_left_alone(rx, tmp_path):
    cls = adapter_class()
    a, eid = sent_reply(rx, cls)
    assert run(a._handle_choice_picker_reaction(ROOM, "$someone-else", "👎", GARY)) is False
    a.prompts[eid] = True                                          # hermes's own picker claims it
    assert run(a._handle_choice_picker_reaction(ROOM, eid, "👎", GARY)) is True
    assert not (tmp_path / "brain").exists() and rx.NOTES == {}


def test_someone_not_allowed_is_not_heard(rx, tmp_path):
    cls = adapter_class()
    a, eid = sent_reply(rx, cls, runner=Runner(allowed=False))
    assert run(a._handle_choice_picker_reaction(ROOM, eid, "❓", "@stranger:x")) is True
    run(a._handle_choice_picker_reaction(ROOM, eid, "👎", "@stranger:x"))
    assert a.handled == [] and rx.NOTES == {} and not (tmp_path / "brain").exists()


def test_notes_are_capped_and_patching_twice_does_nothing(rx):
    for i in range(10):
        rx.add_note("s", f"n{i}", 1000.0 + i)
    assert [n["text"] for n in rx.NOTES["s"]] == [f"n{i}" for i in range(4, 10)]
    cls = adapter_class()
    rx.patch(cls)
    first = cls._send_room_message
    rx.patch(cls)
    assert cls._send_room_message is first


def test_registers_the_hook_and_waits_for_the_adapter(rx, monkeypatch):
    hooks, started = [], []
    monkeypatch.setattr(rx.threading, "Thread", lambda **k: types.SimpleNamespace(start=lambda: started.append(k["name"])))
    for name in [n for n in sys.modules if n.endswith(rx.ADAPTER_MODULE_SUFFIX)]:
        monkeypatch.delitem(sys.modules, name)
    commands = {}
    rx.register(types.SimpleNamespace(register_hook=lambda name, fn: hooks.append(name),
                                      register_command=lambda name, handler, description="": commands.update({name: handler})))
    assert hooks == ["pre_llm_call"] and started == ["logos-reactions"]
    assert sorted(commands) == ["emoji", "emojis", "reactions"]
    assert commands["emoji"] is commands["emojis"]
    listed = commands["emojis"]("")
    for emoji in [*rx.COMMANDS, *rx.LESSON_WORDS]:
        assert emoji in listed or emoji in ("❔", "🔄")      # the look-alikes work but are not listed


def test_repeat_on_your_own_message_sends_it_again(rx, monkeypatch):
    """23 Nov: 🔁 on his question after its answer failed (the model was unloaded)."""
    cls = adapter_class()
    a, _ = sent_reply(rx, cls)
    mine = {"$q": (GARY, "When is it our turn for the bins?"), "$b": ("@bela:logos", "Béla's message")}

    async def own_text(adapter, room_id, event_id, sender):
        who, body = mine[event_id]
        return body if who == sender else None
    monkeypatch.setattr(rx, "_own_text", own_text)
    assert run(a._handle_choice_picker_reaction(ROOM, "$q", "🔁", GARY)) is True
    assert [e.text for e in a.handled] == ["When is it our turn for the bins?"]
    # an id of its own (hermes admits each id once), which maps back to the real message
    assert a.handled[0].message_id.startswith("$q#again-") and rx.real_id(a.handled[0].message_id) == "$q"
    # someone else's message, or another emoji on your own: left alone
    assert run(a._handle_choice_picker_reaction(ROOM, "$b", "🔁", GARY)) is False
    assert run(a._handle_choice_picker_reaction(ROOM, "$q", "👍", GARY)) is False
    assert len(a.handled) == 1


def test_repeat_on_a_message_that_cannot_be_read_does_nothing(rx, monkeypatch):
    cls = adapter_class()
    a, _ = sent_reply(rx, cls)

    async def broken(*_a):
        raise RuntimeError("no session key")
    monkeypatch.setattr(rx, "_own_text", broken)
    assert run(a._handle_choice_picker_reaction(ROOM, "$q", "🔁", GARY)) is False and a.handled == []


def test_repeat_on_your_own_message_needs_you_to_be_allowed(rx, monkeypatch):
    cls = adapter_class()
    a, _ = sent_reply(rx, cls, runner=Runner(allowed=False))

    async def own_text(*_a):
        return "hello"
    monkeypatch.setattr(rx, "_own_text", own_text)
    assert run(a._handle_choice_picker_reaction(ROOM, "$q", "🔁", "@stranger:x")) is True and a.handled == []


def test_hermes_marks_and_replies_land_on_the_real_message(rx):
    cls = adapter_class()
    sent = {}

    async def _send_reaction(self, room_id, event_id, emoji):
        sent["reaction"] = event_id
        return "$r"

    def _apply_relation_metadata(self, msg_content, reply_to=None, metadata=None):
        sent["reply_to"] = reply_to
    cls._send_reaction = _send_reaction
    cls._apply_relation_metadata = _apply_relation_metadata
    rx.patch(cls)
    a = cls()
    run(a._send_reaction(ROOM, "$q#again-123", "👀"))
    a._apply_relation_metadata({}, reply_to="$q#again-123", metadata=None)
    assert sent == {"reaction": "$q", "reply_to": "$q"}


def test_a_reaction_in_a_side_conversation_stays_in_it(rx, monkeypatch):
    """5 Dec: 🔁 on a message in a side conversation sent it again into the main chat."""
    cls = adapter_class()
    a, eid = sent_reply(rx, cls)
    thread = {"rel_type": "m.thread", "event_id": "$root", "m.in_reply_to": {"event_id": "$other"}}
    messages = {"$q": (GARY, {"msgtype": "m.text", "body": "Send it here", "m.relates_to": thread}),
                eid: (BOT, {"msgtype": "m.text", "body": REPLY, "m.relates_to": thread}),
                "$main": (GARY, {"msgtype": "m.text", "body": "In the main chat"})}

    async def message(adapter, room_id, event_id):
        return messages[event_id]
    monkeypatch.setattr(rx, "_message", message)
    kept = {"rel_type": "m.thread", "event_id": "$root"}            # the conversation only, not what it replied to
    assert run(a._handle_choice_picker_reaction(ROOM, "$q", "🔁", GARY)) is True
    assert a.relations[-1] == kept and a.handled[-1].text == "Send it here"
    assert run(a._handle_choice_picker_reaction(ROOM, eid, next(iter(rx.COMMANDS)), GARY)) is True
    assert a.relations[-1] == kept
    assert run(a._handle_choice_picker_reaction(ROOM, "$main", "🔁", GARY)) is True
    assert a.relations[-1] == {}

    async def broken(*_a):
        raise RuntimeError("gone")
    monkeypatch.setattr(rx, "_message", broken)                      # not readable: the main chat, as before
    assert run(a._handle_choice_picker_reaction(ROOM, eid, next(iter(rx.COMMANDS)), GARY)) is True
    assert a.relations[-1] == {}


def test_a_turn_a_reaction_starts_tells_logos_which_reaction_it_was(rx, monkeypatch):
    """The reaction's own event id (hermes asks if it is a duplicate before it calls the handlers) goes to logos-origin, so
    Logos can check the person's reaction (docs/turn-origin.md)."""
    import logos_note
    cls = adapter_class()
    a, eid = sent_reply(rx, cls)

    async def react(event_id, emoji):
        a._is_duplicate_event(event_id)                 # what hermes's _on_reaction does first, in the same task
        return await a._handle_choice_picker_reaction(ROOM, eid, emoji, GARY)
    assert run(react("$react1", "❓")) is True
    assert a.handled[-1].message_id == eid and logos_note.take_reaction(ROOM, eid) == "$react1"
    mine = {"$q": (GARY, "When is it our turn for the bins?")}

    async def own_text(adapter, room_id, event_id, sender):
        return mine[event_id][1]
    monkeypatch.setattr(rx, "_own_text", own_text)

    async def again():
        a._is_duplicate_event("$react2")
        return await a._handle_choice_picker_reaction(ROOM, "$q", "🔁", GARY)
    assert run(again()) is True
    fresh = a.handled[-1].message_id
    assert fresh.startswith("$q#again-") and logos_note.take_reaction(ROOM, fresh) == "$react2"
    run(react("$react3", "👍"))                         # a reaction that starts no turn leaves nothing behind
    assert logos_note.take_reaction(ROOM, eid) == ""
