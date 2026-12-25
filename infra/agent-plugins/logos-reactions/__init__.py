"""logos-reactions: emoji reactions on an agent's messages reach the agent (22 Nov).

hermes's Matrix adapter acts on a reaction only when it lands on one of its own prompts (an
approval, the model picker, a choice picker) and drops every other one, so a 👎 under a wrong
answer told the agent nothing. With this plugin a reaction on one of the agent's own messages:

- is told to the agent at the start of its next turn in that conversation, with the start of the
  message it was on ("Alex reacted 👍 to your message: "…""). The agent does not reply to it:
  a reply to every 👍 would be noise and would hold one of the AI computer's two slots;
- for 👎 and ❤️, also adds a dated line to ``topics/lessons.md`` in the agent's brain, so the
  nightly consolidation and the weekly digest learn from it (judgement.md);
- for ❓ and 🔁, starts a turn, as if the person had replied to that message "Explain that
  more." or "Try that again a different way." (docs/messages.md lists them);
- 🔁 on the person's **own** message sends it again (23 Nov: a question whose answer failed
  when the model was unloaded). The message is fetched from Matrix and decrypted with the agent's
  keys, and answered as if just sent. Only its sender can do this, and only for text;
- answers ``/emojis`` (or ``/emoji``, ``/reactions``) with that list, without the model.

Only messages the agent sent since this plugin was installed are known: Matrix sends are now
recorded in hermes's own sent-message index (``rich_sent_store``, which Telegram already uses),
and a reaction on anything not in it is left alone. A reaction taken away again is not told.
"""
from __future__ import annotations

import contextvars
import functools
import json
import logging
import os
import sys
import threading
import time

import sys as _sys
_HERE = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))
if _HERE not in _sys.path:                     # logos_note.py sits beside the plugins (infra/agent-plugins)
    _sys.path.insert(0, _HERE)
from logos_note import from_logos, note_reaction  # noqa: E402

logger = logging.getLogger("logos.reactions")
ADAPTER_MODULE_SUFFIX = "platforms__matrix.adapter"
HOME = os.environ.get("HERMES_HOME", "/opt/data")
LESSONS = os.path.join(HOME, "brain", "topics", "lessons.md")
LOG = os.path.join(HOME, "logs", "reactions.log")
EXCERPT = 120                  # characters of the reacted message quoted to the agent
NOTE_MAX = 6                   # notes kept per conversation until its next turn
NOTE_MAX_AGE = 24 * 3600

COMMANDS = {"❓": "Explain that more.", "❔": "Explain that more.",
            "🔁": "Try that again a different way.", "🔄": "Try that again a different way."}
LESSON_WORDS = {"👎": "didn't like", "❤️": "loved"}
LESSONS_HEAD = "# Lessons\n\nHow I work better: rules from what went wrong, and reactions to work out.\n\n"

RESEND = {"🔁", "🔄"}
# A message sent again needs an id of its own: hermes admits each message id once, and refused the
# same one with another payload ("admission_conflict", 23 Nov). Its 👀/✅ and any reply still go
# on the person's real message: the adapter maps this suffix back (patch below).
AGAIN = "#again-"


def real_id(event_id):
    return event_id.split(AGAIN, 1)[0] if isinstance(event_id, str) else event_id

HELP = ("React to any of my messages and I'll see it the next time we talk. I don't reply to a reaction, "
        "except these:\n"
        "- ❓ explain that more\n"
        "- 🔁 try that again a different way (on your own message: I answer it again)\n"
        "- 👎 that wasn't right: I note it and learn from it\n"
        "- ❤️ that was just right: I note that too\n"
        "Any other emoji, like 👍, just tells me how it landed.")

# The id of the reaction event being handled (hermes's _on_reaction has it; the handlers below are not given it). A turn this
# plugin starts from it tells logos-origin (note_reaction), so Logos checks the person's reaction itself.
_REACTION = contextvars.ContextVar("logos_reaction_event", default="")

NOTES: dict = {}               # session id -> [{"text", "at"}]
_lock = threading.Lock()


def _log(event: str, **fields) -> None:
    fields.update(at=time.strftime("%Y-%m-%d %H:%M:%S"), event=event)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(fields, default=str) + "\n")
    except OSError:
        pass


def plain(key: str) -> str:
    """The emoji without variation selectors or skin tones: '👍🏽' -> '👍', '❤' -> '❤️'."""
    key = "".join(c for c in (key or "") if c != "️" and not 0x1F3FB <= ord(c) <= 0x1F3FF).strip()
    return "❤️" if key == "❤" else key


def excerpt(text: str, limit: int = EXCERPT) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def note_text(name: str, key: str, text: str) -> str:
    line = f'{name} reacted {key} to your message: "{excerpt(text)}".'
    if plain(key) in LESSON_WORDS:
        line += " It is noted in topics/lessons.md."
    return line + " A reaction needs no reply; let it guide what you say next."


def add_note(session_id: str, text: str, now: float) -> None:
    if not session_id:
        return
    with _lock:
        notes = [n for n in NOTES.get(session_id, []) if now - n["at"] < NOTE_MAX_AGE]
        notes.append({"text": text, "at": now})
        NOTES[session_id] = notes[-NOTE_MAX:]


def _note_for_next_turn(session_id="", **_):
    with _lock:
        notes = NOTES.pop(session_id, None) if session_id else None
    fresh = [n["text"] for n in notes or [] if time.time() - n["at"] < NOTE_MAX_AGE]
    return {"context": from_logos("\n".join(fresh))} if fresh else None


def write_lesson(name: str, key: str, text: str, path: str = "", today: str = "") -> bool:
    words = LESSON_WORDS.get(plain(key))
    if not words:
        return False
    path = path or LESSONS
    today = today or time.strftime("%Y-%m-%d")
    said = f'{name} {words} this reply ({plain(key)} reaction): "{excerpt(text)}"'
    line = f"- {today}: {said}\n"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        new = not os.path.exists(path)
        if not new:
            # One reply, one line: the same reaction comes again when the chat is read from further back (an agent
            # made anew), and a page of repeats hides the rules on it.
            with open(path, encoding="utf-8") as f:
                if any(row.rstrip("\n").endswith(said) for row in f):
                    return False
        with open(path, "a", encoding="utf-8") as f:
            f.write((LESSONS_HEAD if new else "") + line)
        return True
    except OSError as e:
        logger.warning("reactions: could not write lessons.md: %s", e)
        return False


# ── what the agent sent ──────────────────────────────────────────────────────

def _sent_store():
    from gateway import rich_sent_store
    return rich_sent_store


async def _record(chat_id, event_id, text) -> None:
    try:
        await _sent_store().record_async(str(chat_id), str(event_id), text)
    except Exception:
        pass


def _lookup(chat_id, event_id):
    try:
        return _sent_store().lookup(str(chat_id), str(event_id))
    except Exception:
        return None


# ── the reaction ─────────────────────────────────────────────────────────────

def _session_id(adapter, source) -> str:
    runner = getattr(adapter, "gateway_runner", None)
    try:
        return runner.session_store.peek_session_id(runner._session_key_for_source(source)) or ""
    except Exception:
        return ""


def _authorized(adapter, source) -> bool:
    runner = getattr(adapter, "gateway_runner", None)
    check = getattr(runner, "_is_user_authorized", None)
    if check is None:
        return False
    try:
        return bool(check(source))
    except Exception:
        return False


async def _message(adapter, room_id: str, event_id: str):
    """(sender, content) of the message ``event_id``, fetched and decrypted; None when it cannot be read."""
    from mautrix.types import EventID, EventType, RoomID
    client = getattr(adapter, "_client", None)
    if client is None:
        return None
    evt = await client.get_event(RoomID(room_id), EventID(event_id))
    who = str(getattr(evt, "sender", ""))
    if getattr(evt, "type", None) == EventType.ROOM_ENCRYPTED:
        crypto = getattr(client, "crypto", None)
        if crypto is None:
            return None
        evt = await crypto.decrypt_megolm_event(evt)
    content = evt.content
    content = content if isinstance(content, dict) else (content.serialize() if hasattr(content, "serialize") else {})
    return who, content


async def _conversation(adapter, room_id: str, event_id: str) -> dict:
    """The conversation the message ``event_id`` is in, as the relation hermes reads it from: empty for the main
    chat. A reaction's turn was built with no relation at all, so 🔁 on a message in a side conversation sent it
    again into the main chat, and the answer came there (5 Dec: asked to "deliver in this conversation", the agent
    then meant the main chat). Only the conversation is passed on, never what the message replied to."""
    try:
        found = await _message(adapter, room_id, event_id)
        rel = (found[1].get("m.relates_to") or {}) if found else {}
        if rel.get("rel_type") == "m.thread" and rel.get("event_id"):
            return {"rel_type": "m.thread", "event_id": str(rel["event_id"])}
    except Exception as e:
        logger.info("reactions: could not tell the message's conversation (%s)", type(e).__name__)
    return {}


async def _own_text(adapter, room_id: str, event_id: str, sender: str):
    """The text of ``sender``'s own message ``event_id``, fetched and decrypted; None otherwise."""
    found = await _message(adapter, room_id, event_id)
    if not found or found[0] != sender:
        return None                                   # only its sender may send it again
    content = found[1]
    if content.get("msgtype") not in ("m.text",) or (content.get("m.relates_to") or {}).get("rel_type") == "m.replace":
        return None
    return str(content.get("body") or "") or None


async def resend(adapter, room_id: str, event_id: str, sender: str) -> bool:
    """🔁 on the person's own message: answer it again, as if just sent."""
    try:
        body = await _own_text(adapter, room_id, event_id, sender)
    except Exception as e:                                       # not found, not decryptable: nothing to do
        logger.info("reactions: could not read the message to send again (%s)", type(e).__name__)
        return False
    if not body:
        return False
    content = {"msgtype": "m.text", "body": body}
    where = await _conversation(adapter, room_id, event_id)
    ctx = await adapter._resolve_message_context(room_id, sender, event_id, body, content, where, mention_claimed=True)
    if ctx is None or not _authorized(adapter, ctx[5]):
        _log("refused", room=room_id[:12])
        return True
    fresh = f"{event_id}{AGAIN}{int(time.time() * 1000)}"
    event = await adapter._build_inbound_event(room_id, sender, fresh, body, content, where, ctx=ctx)
    if event is not None:
        _log("resend", room=room_id[:12])
        note_reaction(room_id, event.message_id, _REACTION.get())
        await adapter.handle_message(event)
    return True


async def on_reaction(adapter, room_id: str, reacts_to: str, key: str, sender: str) -> bool:
    """A reaction no hermes prompt claimed. True when it was on one of the agent's messages, or a
    🔁 on the person's own message."""
    text = _lookup(room_id, reacts_to)
    if not text:
        return await resend(adapter, room_id, reacts_to, sender) if plain(key) in RESEND else False
    emoji = plain(key)
    command = COMMANDS.get(emoji)
    body = command or ""
    content = {"msgtype": "m.text", "body": body}
    # The reaction addresses the agent as plainly as an @mention would (group rooms ask for one).
    # hermes takes the message text from this context, not from what _build_inbound_event is given.
    where = await _conversation(adapter, room_id, reacts_to)      # the answer belongs where the message is
    ctx = await adapter._resolve_message_context(room_id, sender, reacts_to, body, content, where, mention_claimed=True)
    if ctx is None:
        return True
    display_name, source = ctx[4], ctx[5]
    if not _authorized(adapter, source):
        _log("refused", room=room_id[:12])
        return True
    name = display_name or sender
    if command:
        # The turn's id is the reacted message's: hermes puts its 👀 / ✅ on it. An id of no real
        # event showed in Element X as two "Unsupported event" lines (22 Nov).
        event = await adapter._build_inbound_event(room_id, sender, reacts_to, body, content, where, ctx=ctx)
        if event is not None:
            event.reply_to_message_id = reacts_to
            event.reply_to_text = text
            event.reply_to_author_id = getattr(adapter, "_user_id", None)
            _log("command", emoji=emoji, room=room_id[:12])
            note_reaction(room_id, event.message_id, _REACTION.get())
            await adapter.handle_message(event)
        return True
    wrote = write_lesson(name, emoji, text)
    add_note(_session_id(adapter, source), note_text(name, emoji, text), time.time())
    _log("noted", emoji=emoji, lesson=wrote, room=room_id[:12])
    return True


# ── patching the Matrix adapter ──────────────────────────────────────────────

def patch(cls) -> None:
    if getattr(cls, "_logos_reactions", False):
        return
    send_room_message = cls._send_room_message
    edit_message = cls.edit_message
    last_handler = cls._handle_choice_picker_reaction

    async def _send_room_message(self, chat_id, msg_content):
        event_id = await send_room_message(self, chat_id, msg_content)
        await _record(chat_id, event_id, (msg_content or {}).get("body"))
        return event_id

    # 10 Dec: an answer written as it comes, inside a conversation, came as its first words and then the rest as more
    # messages. hermes looks at what edit_message takes before each edit and, seeing one that takes anything (**kwargs),
    # passed it the conversation's details (metadata=), which hermes's own edit_message does not take: every edit failed
    # and hermes sent the rest as new messages. wraps() makes this one look like the one it stands in for.
    @functools.wraps(edit_message)
    async def _edit_message(self, chat_id, message_id, content, *args, **kwargs):
        result = await edit_message(self, chat_id, message_id, content, *args, **kwargs)
        if getattr(result, "success", False):
            await _record(chat_id, message_id, content)
        return result

    async def _handle_choice_picker_reaction(self, room_id, reacts_to, key, sender):
        if await last_handler(self, room_id, reacts_to, key, sender):
            return True
        try:
            return await on_reaction(self, room_id, reacts_to, key, sender)
        except Exception as e:
            logger.warning("reactions: %s", e)
            return False

    duplicate = getattr(cls, "_is_duplicate_event", None)

    # hermes's _on_reaction asks this about the reaction's own event id before it calls the handlers (which are not given
    # it), and runs them in the same task: the id is kept for the rest of that task. (Looked up on the class at each call,
    # so it holds whenever the adapter bound its handlers. A message's task keeps its own id the same way, and nothing reads it.)
    def _is_duplicate_event(self, event_id):
        _REACTION.set(str(event_id or ""))
        return duplicate(self, event_id)

    send_reaction = getattr(cls, "_send_reaction", None)
    relation = getattr(cls, "_apply_relation_metadata", None)

    async def _send_reaction(self, room_id, event_id, emoji):
        return await send_reaction(self, room_id, real_id(event_id), emoji)

    def _apply_relation_metadata(self, msg_content, *args, reply_to=None, **kwargs):
        return relation(self, msg_content, *args, reply_to=real_id(reply_to), **kwargs)

    if duplicate is not None:
        cls._is_duplicate_event = _is_duplicate_event
    if send_reaction is not None:
        cls._send_reaction = _send_reaction
    if relation is not None:
        cls._apply_relation_metadata = _apply_relation_metadata
    cls._send_room_message = _send_room_message
    cls.edit_message = _edit_message
    cls._handle_choice_picker_reaction = _handle_choice_picker_reaction
    cls._logos_reactions = True
    logger.info("Matrix: reactions on the agent's messages reach the agent")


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
            patch(cls)
            return
        time.sleep(0.2)
    logger.error("Matrix: the adapter never loaded; reactions stay unheard")


def _help(raw_args: str = "", **_) -> str:
    return HELP


def register(ctx):
    ctx.register_hook("pre_llm_call", _note_for_next_turn)
    for name in ("emojis", "emoji", "reactions"):   # /emoji too (27 Nov: easier to type)
        ctx.register_command(name, handler=_help, description="What reacting with an emoji does")
    cls = _find_adapter_class()
    if cls is not None:
        patch(cls)
    else:
        threading.Thread(target=_patch_when_loaded, daemon=True, name="logos-reactions").start()
