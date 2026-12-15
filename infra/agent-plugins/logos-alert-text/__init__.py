"""logos-alert-text: the phone alert for an agent's reply says what it wrote (gateway/alert_text.py).

Matrix messages are end-to-end encrypted, so the alert Logos sends a phone knows who wrote but not
what. As this agent sends a text reply, this hands Logos the reply's event id and its text over the
one path the sandbox may reach on the dashboard (``LOGOS_ALERT_URL``), signed with the agent's own
token (``LOGOS_ALERT_TOKEN``). Logos keeps the first words in memory for two minutes for the alert.

It never delays or stops a reply: the note goes after the message is sent, in the background, and
any failure is ignored (the alert then says "New message", as before). Nothing here logs text.
Only text and notices: photos, files and voice keep the plain alert.

An exchange at the house speaker (logos-speaker-chat posts it through this same send, marked
``org.logos.speaker``) also says so in the note, with who spoke (the name the speaker recognised, or
nothing) and whether the answer came late: Logos then alerts by Settings › Notifications › At the house
speaker, and never alerts the person who was there (gateway/notify_prefs.speaker_chat_alerts).

The note also names the room (5 Dec), so Agents today on Home counts each person's own chats only.

An answer written into the chat as it comes (docs/streaming.md) starts as a message of a word or two, so its note
says ``state``: "writing" (Logos holds the alert), then "done" with the opening words once the answer has ended, or
"drop" for a message that gets no alert of its own: words before a tool when the answer came after them, the
second message of a very long answer, an answer taken back (15 Dec).
"""
from __future__ import annotations

import asyncio
import contextvars
import functools
import json
import logging
import os
import sys
import threading
import time
import urllib.request

logger = logging.getLogger("logos.alert_text")
ADAPTER_MODULE_SUFFIX = "platforms__matrix.adapter"
HOME = os.environ.get("HERMES_HOME", "/opt/data")
TOKEN_ENV, URL_ENV, AGENT_ENV = "LOGOS_ALERT_TOKEN", "LOGOS_ALERT_URL", "LOGOS_AGENT_NAME"
TEXT_TYPES = {"m.text", "m.notice"}
SENT_CHARS = 1000                   # Logos shows about 180; this is plenty to cut at a word
OPENING_CHARS = 400                 # an answer being written: its words so far are handed over until this many have gone
SPEAKER_KEY = "org.logos.speaker"   # logos-speaker-chat's mark on an exchange at the house speaker


def settings() -> dict:
    """The agent's name, token and Logos's address: from the environment, else its .env."""
    got = {k: os.environ.get(k, "") for k in (TOKEN_ENV, URL_ENV, AGENT_ENV)}
    if all(got.values()):
        return got
    try:
        with open(os.path.join(HOME, ".env"), encoding="utf-8") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k in got and not got[k]:
                    got[k] = v
    except OSError:
        pass
    return got


def note(event_id: str, text: str, conf: dict, timeout: float = 3.0, speaker=None, room: str = "", state: str = "") -> bool:
    # The token goes in the Authorization header: with an OpenShell placeholder (E7, docs/secrets.md)
    # that is the only place the real value is put in. A real token also goes in the body, for an older Logos.
    fields = {"agent": conf[AGENT_ENV], "event_id": event_id, "text": text[:SENT_CHARS]}
    if speaker:
        fields["speaker"] = speaker
    if room:
        fields["room"] = room                               # whose chat it was: Agents today counts per person
    if state:
        fields["state"] = state                             # an answer being written: writing, done or drop
    if not conf[TOKEN_ENV].startswith("openshell:resolve:"):
        fields["token"] = conf[TOKEN_ENV]
    req = urllib.request.Request(conf[URL_ENV], data=json.dumps(fields).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + conf[TOKEN_ENV]})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 300
    except Exception as e:                                  # never the text, only that it failed
        logger.info("alert text: Logos did not take it (%s)", type(e).__name__)
        return False


def text_of(content) -> str:
    if not isinstance(content, dict) or content.get("msgtype") not in TEXT_TYPES:
        return ""
    if (content.get("m.relates_to") or {}).get("rel_type") == "m.replace":
        return ""                                           # an edit: the phone was told already
    return str(content.get("body") or "")


def speaker_of(content):
    """{who, late, held?} for an exchange at the house speaker that logos-speaker-chat posts (``org.logos.speaker``):
    Logos alerts for it by the "At the house speaker" line, and by whose it was. None for any other message."""
    sp = content.get(SPEAKER_KEY) if isinstance(content, dict) else None
    if not isinstance(sp, dict):
        return None
    who = sp.get("who")
    return {"who": who if isinstance(who, str) else "", "late": bool(sp.get("late")),
            **({"held": True} if sp.get("held") is True else {})}


# ── an answer written into the chat as it comes ───────────────────────────────────────────────
_WRITING: "contextvars.ContextVar" = contextvars.ContextVar("logos_alert_writing", default=None)
_TASKS: set = set()                                         # kept, or the event loop may drop a task that still runs


class Writing:
    """One answer while hermes's stream consumer writes it. It may take several messages: a new one after each tool
    (a new *part*), and more within a part when it is very long. One alert comes of it: for the first message of the
    last part, with that message's opening words. Notes go one after the other, so "done" is never overtaken."""

    def __init__(self, conf, send=None):
        self.conf, self.send = conf, send or note
        self.first, self.room, self.text = "", "", ""       # the part's first message, its chat and its words so far
        self.handed = 0                                      # how many characters of it Logos has
        self.new_part, self.taken_back, self.over = False, False, False
        self.last = None

    def _note(self, event_id, text, state, tries=1):
        before = self.last

        def go():
            for left in range(tries, 0, -1):
                if self.send(event_id, text, self.conf, room=self.room, state=state) is not False:
                    return
                if left > 1:
                    time.sleep(1)

        async def run():
            if before is not None:
                await asyncio.wait([before])
            await asyncio.get_running_loop().run_in_executor(None, go)
        self.last = asyncio.get_running_loop().create_task(run())
        _TASKS.add(self.last)
        self.last.add_done_callback(_TASKS.discard)

    def sent(self, event_id, room, text):
        self.room = room if isinstance(room, str) and room.startswith("!") else ""
        if self.first and not self.new_part:                 # more of the same part: the alert is its first message's
            self._note(event_id, text, "drop")
            return
        if self.first:
            self._note(self.first, self.text, "drop")        # words before a tool: the answer has come after them
        self.first, self.text, self.handed, self.new_part = event_id, text, len(text), False
        self._note(event_id, text, "writing")

    def edited(self, event_id, text):
        if event_id != self.first or not text:
            return
        self.text = text
        if self.handed < OPENING_CHARS and len(text) > self.handed:
            self.handed = len(text)                          # so an agent that stops dead still leaves an opening
            self._note(event_id, text, "writing")

    def finish(self):
        self.over = True
        if self.first:
            self._note(self.first, self.text, "drop" if self.taken_back else "done", tries=3)


def _writing():
    w = _WRITING.get()
    return w if w is not None and not w.over else None


def _find_consumer_class():
    try:
        from gateway.stream_consumer import GatewayStreamConsumer
        return GatewayStreamConsumer
    except Exception:                                        # a hermes without it: alerts say the first words sent
        return None


def patch_consumer(cls, conf) -> bool:
    """hermes's stream consumer says when an answer begins, goes on after a tool, is taken back and ends (finished,
    stopped or cancelled: ``run`` returns in every case)."""
    if cls is None or not all(hasattr(cls, n) for n in ("run", "_reset_segment_state")):
        return False
    if getattr(cls, "_logos_alert_text", False):
        return True
    run, reset = cls.run, cls._reset_segment_state
    silence = getattr(cls, "_suppress_silence_marker", None)

    @functools.wraps(run)
    async def _run(self, *args, **kwargs):
        w = Writing(conf)
        mark = _WRITING.set(w)
        try:
            return await run(self, *args, **kwargs)
        finally:
            _WRITING.reset(mark)
            w.finish()

    @functools.wraps(reset)
    def _reset(self, *args, **kwargs):
        w = _writing()
        if w is not None:
            w.new_part = True
        return reset(self, *args, **kwargs)

    cls.run, cls._reset_segment_state = _run, _reset
    if silence is not None:
        @functools.wraps(silence)
        async def _silence(self, *args, **kwargs):
            w = _writing()
            if w is not None:
                w.taken_back = True
            return await silence(self, *args, **kwargs)
        cls._suppress_silence_marker = _silence
    cls._logos_alert_text = True
    return True


def _find_adapter_class():
    for name, mod in list(sys.modules.items()):
        if name.endswith(ADAPTER_MODULE_SUFFIX) and hasattr(mod, "MatrixAdapter"):
            return mod.MatrixAdapter
    return None


def patch(cls, conf=None, consumer=None) -> None:
    if getattr(cls, "_logos_alert_text", False) or not hasattr(cls, "_send_room_message"):
        return
    conf = conf or settings()
    if not all(conf.get(k) for k in (TOKEN_ENV, URL_ENV, AGENT_ENV)):
        logger.info("alert text: not set up for this agent; alerts say \"New message\"")
        return
    original = cls._send_room_message
    edit = getattr(cls, "edit_message", None)
    held = edit is not None and patch_consumer(consumer or _find_consumer_class(), conf)

    async def _send_room_message(self, chat_id, msg_content, *args, **kwargs):
        event_id = await original(self, chat_id, msg_content, *args, **kwargs)
        text = text_of(msg_content)
        writing = _writing()
        if event_id and text and writing is not None:
            writing.sent(str(event_id), chat_id, text)
        elif event_id and text:
            loop = asyncio.get_running_loop()
            sp = speaker_of(msg_content)
            extra = {"speaker": sp} if sp else {}
            if isinstance(chat_id, str) and chat_id.startswith("!"):
                extra["room"] = chat_id
            send = functools.partial(note, str(event_id), text, conf, **extra)
            loop.run_in_executor(None, send)                                 # after sending; never waited on
        return event_id

    cls._send_room_message = _send_room_message
    if held:
        # wraps(): hermes looks at what edit_message takes before each edit (see logos-reactions)
        @functools.wraps(edit)
        async def _edit_message(self, chat_id, message_id, content, *args, **kwargs):
            result = await edit(self, chat_id, message_id, content, *args, **kwargs)
            writing = _writing()
            if writing is not None and getattr(result, "success", False):
                writing.edited(str(message_id), str(content or ""))
            return result
        cls.edit_message = _edit_message
    cls._logos_alert_text = True
    logger.info("Matrix: phone alerts for this agent's replies say what it wrote%s",
                "" if held else " (an answer written as it comes: its first words only)")


def _patch_when_loaded(timeout: float = 600.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        cls = _find_adapter_class()
        if cls is not None:
            patch(cls)
            return
        time.sleep(0.2)
    logger.error("Matrix: the adapter never loaded; alerts say \"New message\"")


def register(ctx):
    cls = _find_adapter_class()
    if cls is not None:
        patch(cls)
    else:
        threading.Thread(target=_patch_when_loaded, daemon=True, name="logos-alert-text").start()
