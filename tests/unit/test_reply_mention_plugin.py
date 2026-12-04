"""logos-reply-mention: in a mention-only room, a reply to the agent's own message counts as asking it."""
import asyncio
import importlib.util
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2] / "infra" / "agent-plugins" / "logos-reply-mention" / "__init__.py"
ME = "@household-agent:example.org"


def load():
    spec = importlib.util.spec_from_file_location("logos_reply_mention_test", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Evt:
    def __init__(self, sender):
        self.sender = sender


class Client:
    def __init__(self, senders, shown="Household \U0001F916"):
        self.senders, self.asked, self.shown, self.named = senders, [], shown, 0

    async def get_displayname(self, user_id):
        self.named += 1
        return self.shown

    async def get_event(self, room_id, event_id):
        self.asked.append(str(event_id))
        if str(event_id) not in self.senders:
            raise KeyError(event_id)
        return Evt(self.senders[str(event_id)])


class Adapter:
    """Just enough of hermes' Matrix adapter: the gate drops an unmentioned room message."""
    _user_id = ME
    _require_mention = True

    def __init__(self, senders=None, dms=()):
        self._client = Client(senders or {})
        self.dms = set(dms)

    def _content_mentions_bot(self, body, content):
        return ME in ((content.get("m.mentions") or {}).get("user_ids") or []) or ME in body

    async def _is_dm_room(self, room_id):
        return room_id in self.dms

    async def _resolve_message_context(self, room_id, sender, event_id, body, source_content, relates_to,
                                       mention_claimed=False, voice_gate=None):
        if await self._is_dm_room(room_id) or not self._require_mention:
            return ("answer", body)
        if mention_claimed or self._content_mentions_bot(body, source_content):
            return ("answer", body)
        return None


def reply(to):
    return {"m.in_reply_to": {"event_id": to}}


def run(adapter, room, body, content, relates_to, **k):
    return asyncio.run(adapter._resolve_message_context(room, "@person:example.org", "$new", body, content, relates_to, **k))


def setup():
    """A fresh plugin and a fresh adapter class, so no test sees another's patch or record."""
    rm = load()
    cls = type("PatchedAdapter", (Adapter,), {})
    rm.patch_adapter(cls)
    rm._sent_by_us = lambda room, event: False        # no hermes here: ask the server
    return rm, cls


def test_a_reply_to_the_agent_counts_as_a_mention():
    _rm, A = setup()
    a = A({"$agent": ME, "$person": "@other:example.org"})
    assert run(a, "!room", "thanks, and tomorrow?", {}, reply("$agent")) == ("answer", "thanks, and tomorrow?")
    assert run(a, "!room", "agreed", {}, reply("$person")) is None          # replying to a person: people only
    assert run(a, "!room", "just chatting", {}, {}) is None                 # no mention, no reply: people only
    assert run(a, "!room", "eh?", {}, reply("$gone")) is None               # an event it cannot find: as before


def test_a_mention_still_works_and_costs_no_lookup():
    _rm, A = setup()
    a = A({"$person": "@other:example.org"})
    content = {"m.mentions": {"user_ids": [ME]}}
    assert run(a, "!room", "Home: lights off", content, {}) == ("answer", "Home: lights off")
    assert run(a, "!room", "Home: lights off", content, reply("$person")) == ("answer", "Home: lights off")
    assert a._client.asked == []


def test_dms_and_rooms_that_answer_everything_are_left_alone():
    _rm, A = setup()
    a = A({"$agent": ME}, dms={"!dm"})
    assert run(a, "!dm", "hello", {}, {}) == ("answer", "hello")
    assert run(a, "!dm", "and?", {}, reply("$agent")) == ("answer", "and?")
    a._require_mention = False
    assert run(a, "!room", "anything", {}, {}) == ("answer", "anything")
    assert a._client.asked == []                                            # no server calls for either


def test_the_answer_is_remembered_and_hermes_record_is_asked_first():
    rm, A = setup()
    a = A({"$agent": ME})
    run(a, "!room", "one", {}, reply("$agent"))
    run(a, "!room", "two", {}, reply("$agent"))
    assert a._client.asked == ["$agent"]
    rm._sent_by_us = lambda room, event: event == "$sent"
    assert run(a, "!room", "three", {}, reply("$sent")) == ("answer", "three")
    assert "$sent" not in a._client.asked


def test_voice_and_keywords_pass_through_and_patching_twice_wraps_once():
    rm, A = setup()
    rm.patch_adapter(A)
    a = A({"$agent": ME})
    assert run(a, "!room", "", {"msgtype": "m.audio"}, reply("$agent"), voice_gate=object()) == ("answer", "")
    assert run(a, "!room", "parked voice", {}, {}, mention_claimed=True) == ("answer", "parked voice")


def test_the_record_stays_bounded():
    rm = load()
    for i in range(rm.MAX_OWN + 50):
        rm._remember(("!r", f"$e{i}"), True)
    assert len(rm.OWN) <= rm.MAX_OWN + 1


def test_its_name_typed_after_an_at_counts(monkeypatch):
    monkeypatch.setenv("LOGOS_MENTION_NAMES", "Household agent,Home")
    _rm, A = setup()
    a = A()
    assert run(a, "!room", "@Home lights off", {}, {}) == ("answer", "@Home lights off")
    assert run(a, "!room", "can you check, @home?", {}, {}) == ("answer", "can you check, @home?")
    assert run(a, "!room", "@Household agent: the bins", {}, {}) == ("answer", "@Household agent: the bins")
    assert run(a, "!room", "@Household the bins", {}, {}) == ("answer", "@Household the bins")   # its Matrix name
    assert run(a, "!room", "I am home at six", {}, {}) is None              # the bare word is not asking
    assert run(a, "!room", "@Homer is on TV", {}, {}) is None               # another name that starts the same
    assert run(a, "!room", "mail me at x@Home", {}, {}) is None
    assert run(a, "!room", "> Other: @Home said so\n\nfunny", {}, {}) is None   # only in the quote
    assert a._client.named == 1                                             # the Matrix name is read once
    assert run(A({}, dms={"!dm"}), "!dm", "@Home hi", {}, {}) == ("answer", "@Home hi")


def test_the_names_come_from_logos_and_the_matrix_name(monkeypatch):
    rm = load()
    monkeypatch.setenv("LOGOS_MENTION_NAMES", "Home, home,,x")
    assert rm.typed_names("Household \U0001F916") == ["Home", "Household"]
    monkeypatch.delenv("LOGOS_MENTION_NAMES")
    assert rm.typed_names("") == []
