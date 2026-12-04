"""A reply to the agent's own message, or "@Nova" (its name) typed by hand, counts as an @mention (household admin, 4 Dec).

With ``matrix.require_mention: true`` hermes' Matrix adapter answers a group room only when the message
names the agent: ``m.mentions.user_ids`` (MSC3952), a ``matrix.to`` pill, or the agent's user id or
localpart (``household-agent``) in the text. A reply carries none of these for sure: Element X puts the
replied-to sender in ``m.mentions`` only in some versions, and the ``> <@agent:server>`` quote that once
named the agent is stripped by mautrix before hermes sees it (newer clients no longer send it at all).

This wraps ``MatrixAdapter._resolve_message_context`` (the per-message gate, looked up for every message,
so patching it at any time works): when the agent requires a mention, the message is in a room (not a
DM), does not already name the agent, and answers (``m.in_reply_to``) an event the agent itself sent, it
is passed on as mentioned. Whose the replied-to event is comes from hermes' record of what it sent
(``gateway.rich_sent_store``), else from the server (an encrypted event's sender is not encrypted).
Answers are remembered, bounded. Anything that fails leaves the message as it was: not mentioned.
A reply to someone else's message (a person's, another agent's) is not a mention.

Its name typed after an @ counts too ("@Nova, lights off"), for a name typed in full rather than picked
from Element X's list (which makes a pill, already a mention) or from the Logos web chat: the names
Logos gives in ``LOGOS_MENTION_NAMES`` (what Logos calls it, its wake name) and its Matrix display
name, read from the server (so a rename counts at once), without the robot. Only with the @: the bare
word ("home") is too common to mean the agent. A quoted reply's ``> `` lines are not read.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time

logger = logging.getLogger("logos.reply_mention")
ADAPTER_MODULE_SUFFIX = "platforms__matrix.adapter"
OWN: dict = {}                   # (room id, event id) -> whether the agent sent it (bounded below)
MAX_OWN = 2000
NAMES_ENV = "LOGOS_MENTION_NAMES"
NAME_TTL = 600.0                 # seconds the Matrix display name is trusted before it is read again
_shown: dict = {"name": "", "at": 0.0}


def clean_name(raw) -> str:
    """'Household \U0001F916' -> 'Household': letters, digits, spaces and ' . - only."""
    return " ".join(re.sub(r"[^\w\s'.-]", " ", str(raw or "")).split())


def typed_names(display_name: str = "") -> list:
    names = [clean_name(n) for n in os.environ.get(NAMES_ENV, "").split(",")] + [clean_name(display_name)]
    out: list = []
    for n in names:
        if len(n) > 1 and n.lower() not in (o.lower() for o in out):
            out.append(n)
    return out


def own_words(body: str) -> str:
    """The message without a reply's quote (its leading ``> `` lines)."""
    lines = str(body or "").split("\n")
    i = 0
    while i < len(lines) and lines[i].startswith(">"):
        i += 1
    return "\n".join(lines[i:])


def names_typed(body: str, names) -> bool:
    """``@<name>`` in the message's own words, the name whole (not "@Homer" for "Home")."""
    words = own_words(body)
    for n in names:
        if re.search(r"(?<![\w@])@" + re.escape(n) + r"(?![\w])", words, re.IGNORECASE):
            return True
    return False


async def display_name(adapter) -> str:
    """The agent's own Matrix display name, cached for NAME_TTL; '' when it cannot be read."""
    now = time.monotonic()
    if _shown["at"] and now - _shown["at"] < NAME_TTL:
        return _shown["name"]
    client, me = getattr(adapter, "_client", None), str(getattr(adapter, "_user_id", "") or "")
    name = ""
    if client is not None and me:
        try:
            name = str(await client.get_displayname(me) or "")
        except Exception:
            name = _shown["name"]                  # keep the last one known
    _shown.update(name=name, at=now)
    return name


def replied_to(relates_to) -> str:
    """The event id a message replies to, or ''."""
    if not isinstance(relates_to, dict):
        return ""
    reply = relates_to.get("m.in_reply_to")
    return str(reply.get("event_id") or "") if isinstance(reply, dict) else ""


def _remember(key, own: bool) -> bool:
    if len(OWN) > MAX_OWN:
        for k in list(OWN)[: MAX_OWN // 2]:
            OWN.pop(k, None)
    OWN[key] = own
    return own


def _sent_by_us(room_id: str, event_id: str) -> bool:
    try:
        from gateway import rich_sent_store
        return rich_sent_store.lookup(str(room_id), str(event_id)) is not None
    except Exception:
        return False


async def is_own(adapter, room_id: str, event_id: str) -> bool:
    """Did the agent send ``event_id``?"""
    key = (str(room_id), str(event_id))
    if key in OWN:
        return OWN[key]
    me = str(getattr(adapter, "_user_id", "") or "")
    if not me:
        return False
    if _sent_by_us(room_id, event_id):
        return _remember(key, True)
    client = getattr(adapter, "_client", None)
    if client is None:
        return False
    try:
        try:
            from mautrix.types import EventID, RoomID
        except ImportError:                      # outside the sandbox (tests): plain strings
            EventID = RoomID = str
        evt = await client.get_event(RoomID(room_id), EventID(event_id))
    except Exception as e:                       # not found, no access: not a reply to the agent
        logger.info("Matrix: could not look up the message replied to (%s)", type(e).__name__)
        return False
    return _remember(key, str(getattr(evt, "sender", "")) == me)


async def counts_as_mention(adapter, room_id, body, source_content, relates_to, mention_claimed) -> bool:
    """True when the gate would drop this message for want of a mention, and it replies to the agent or
    types its name after an @."""
    if mention_claimed or not getattr(adapter, "_require_mention", False):
        return False
    target = replied_to(relates_to)
    if not target and "@" not in own_words(body):
        return False                             # neither a reply nor an @: nothing to check
    content = source_content if isinstance(source_content, dict) else {}
    try:
        if adapter._content_mentions_bot(body or "", content):
            return False                         # already mentioned: nothing to add
        if await adapter._is_dm_room(room_id):
            return False                         # a one-to-one chat always answers
    except Exception:
        return False
    if "@" in own_words(body) and names_typed(body, typed_names(await display_name(adapter))):
        return True
    return bool(target) and await is_own(adapter, room_id, target)


def patch_adapter(cls) -> None:
    original = cls._resolve_message_context
    if getattr(original, "_logos_reply_mention", False):
        return

    async def _resolve_message_context(self, room_id, sender, event_id, body, source_content, relates_to,
                                       mention_claimed=False, voice_gate=None):
        try:
            if await counts_as_mention(self, room_id, body, source_content, relates_to, mention_claimed):
                logger.info("Matrix: message %s in %s replies to the agent or names it: answering it as if @mentioned",
                            event_id, room_id)
                mention_claimed = True
        except Exception as e:
            logger.warning("Matrix: reply check failed (%s)", type(e).__name__)
        return await original(self, room_id, sender, event_id, body, source_content, relates_to,
                              mention_claimed=mention_claimed, voice_gate=voice_gate)

    _resolve_message_context._logos_reply_mention = True
    cls._resolve_message_context = _resolve_message_context


def _find_adapter_class():
    for name, mod in list(sys.modules.items()):
        if name.endswith(ADAPTER_MODULE_SUFFIX) and hasattr(mod, "MatrixAdapter"):
            return mod.MatrixAdapter
    return None


def _patch_when_loaded(timeout: float = 600.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        cls = _find_adapter_class()
        if cls is not None:
            patch_adapter(cls)
            logger.info("Matrix: a reply to the agent, or @ and its name, counts as an @mention")
            return
        time.sleep(0.2)
    logger.error("Matrix: the adapter never loaded; a reply to the agent does not count as an @mention")


def register(ctx):
    cls = _find_adapter_class()
    if cls is not None:
        patch_adapter(cls)
        logger.info("Matrix: a reply to the agent, or @ and its name, counts as an @mention")
    else:
        threading.Thread(target=_patch_when_loaded, daemon=True, name="logos-reply-mention").start()
