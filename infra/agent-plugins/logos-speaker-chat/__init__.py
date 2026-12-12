"""logos-speaker-chat: what is said through the house speaker shows in the agent's chat (story V1.3).

The house speaker reaches the agent through Logos (gateway/voice_converse.py), which runs it over
hermes's HTTP API in a session of its own per speaker per day (``voice-<agent>-<device>-<day>``). That
exchange used to live only there: the people's Matrix room never saw it, and "I'll put the answer in
our chat" was not true.

As such a turn finishes, this posts it in the agent's main Matrix room (``MATRIX_HOME_ROOM``, where its
scheduled messages go; for the household agent, the household's shared room), through the agent's own Matrix client,
so it is end-to-end encrypted like any of its replies:

    🔊 Heard at the house speaker:
    > “What's on tomorrow?”

    The dentist at ten, then nothing until the evening.

- **It is the agent's message**, not the person's: the words heard are quoted inside it. When Logos
  recognised the voice (voice prints, gateway/voice_id.py) the words arrive as ``[Speaker: Alex] ...``
  and the post says "🔊 Alex at the house speaker:"; otherwise only that it was the house speaker.
- **The full answer**, not the shortened spoken one, with ``org.logos.speaker`` ({heard, late}) in the
  message for the Logos chat to show it as a speaker exchange. Element X shows the text.
- **A notice when it was answered out loud** (``m.notice``: a record, which does not count as unread
  and which agents do not answer); **a normal message when it came too late** for the speaker (it said
  the answer would be in the chat), so it is noticed.
- **A normal message when the answer was private** (3 Dec, approved by the household admin): Logos did not
  let the speaker say it (gateway/speaker_privacy.py: a private tool while private details may not be said
  aloud) and the speaker said "That's private, so I've put it in your chat." As it posts, this asks Logos
  whether the turn was held (``op: speaker_held`` with the session id, on the fast-home path the sandbox may
  reach, ``LOGOS_FAST_HOME_URL``, with that plugin's token; in the background, never delaying the answer).
  Held, the post starts "🔒 From the speaker (private, so not said aloud):" and carries ``held: true``, so
  it alerts like a late answer. No answer from Logos, and it is posted as before.
- **A private request goes to the person's own chat with Home** (4 Dec, approved by the household admin). The same
  question to Logos answers ``{held, room}``: ``room`` is the asking person's own chat with this (household) agent when
  the voice was recognised for certain, the turn was private to them (the tools it called: gateway/speaker_privacy.py),
  their switch (Settings › Speaker › "Private requests go to my chat with Home") is on and they have joined that chat
  (gateway/speaker_private.py); then the exchange is posted there, and that chat's conversation is told, instead of the
  home room. No room (or no answer): the home room, as before.
- **Done by Logos** (6 Dec): an exchange Logos did itself (a quick command, a timer, a routine: handed over by
  logos-fast-home with ``by: logos``) carries ``by: "logos"`` in ``org.logos.speaker``, and the Logos chat adds
  "done by Logos" to its label. The agent's own answers carry nothing.
- **Phone alerts follow Settings › Notifications › At the house speaker** (2 Dec): the post goes through
  the adapter's send, which logos-alert-text wraps; its note to Logos carries ``org.logos.speaker``'s who,
  late and held, so Logos never alerts the person who was there (unless the answer came late or was held as
  private) and alerts the others by their choice (gateway/notify_prefs.speaker_chat_alerts). The notice does
  reach the push: the room is encrypted, so Matrix's own rule that keeps notices quiet cannot see it is one.
- **The chat conversation is told** (hermes's own delivery mirror, as for scheduled messages), so "what
  did I just ask the speaker?" in the chat has an answer.
- **A request kept until the AI computer was back** (9 Dec, gateway/speaker_kept.py: the speaker asked "Shall I do
  it when it's back?" and the person said yes) runs in a session ``voice-<agent>-kept-<id>``. Its exchange is posted
  as "🔊 Asked at the house speaker earlier, done now:", a normal message that alerts (``late`` and ``kept``).
- Only this agent's speaker sessions: the nightly timing check (``voice-probe-…``) is not posted.
- It never delays the answer: the post goes on the gateway's loop in the background, and any failure
  is only logged. Nothing here logs what was said.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import threading
import time
import urllib.request

import sys as _sys
_HERE = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))
if _HERE not in _sys.path:                     # logos_note.py sits beside the plugins (infra/agent-plugins)
    _sys.path.insert(0, _HERE)
from logos_note import without_notes  # noqa: E402

logger = logging.getLogger("logos.speaker_chat")

HOME = os.environ.get("HERMES_HOME", "/opt/data")
AGENT_ENV, ROOM_ENV = "LOGOS_AGENT_NAME", "MATRIX_HOME_ROOM"
KEY = "org.logos.speaker"
HEADER = "🔊 Heard at the house speaker:"
HELD_HEADER = "🔒 From the speaker (private, so not said aloud):"
KEPT_HEADER = "🔊 Asked at the house speaker earlier, done now:"
KEPT_MARK = "-kept-"         # gateway/speaker_kept.py SESSION_MARK
FAST_TOKEN_ENV, FAST_URL_ENV = "LOGOS_FAST_HOME_TOKEN", "LOGOS_FAST_HOME_URL"   # logos-fast-home's door to Logos
HELD_TIMEOUT = 3.0
SPEAKER_WAIT_S = 42.0       # voice_converse.py WAIT_S (45) less the time before the run starts here
MAX_HEARD = 2000            # voice_converse MAX_TEXT
MAX_ANSWER = 20000          # well inside a Matrix event (64 KB)
KEEP_S = 3600

_SAFE = re.compile(r"[^A-Za-z0-9_-]")
_TAG = re.compile(r"^\[Speaker: ([^\]\n]{1,60})\]\s*")
_started: dict = {}         # turn_id -> monotonic start
_lock = threading.Lock()


def settings() -> dict:
    """The agent's name and home room: from the environment, else its .env."""
    got = {k: os.environ.get(k, "") for k in (AGENT_ENV, ROOM_ENV)}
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


def logos_settings() -> dict:
    """Logos's fast-home path and this agent's token for it (shared with logos-fast-home): to ask whether a
    speaker turn's answer was held as private."""
    got = {k: os.environ.get(k, "") for k in (FAST_TOKEN_ENV, FAST_URL_ENV, AGENT_ENV)}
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


_ROOM = re.compile(r"^![!-~]{1,254}$")


def ask_route(session_id: str, conf=None, timeout: float = HELD_TIMEOUT) -> tuple:
    """``(held, room)``: whether Logos held this speaker turn's answer as private (gateway/speaker_privacy.py), and the
    asking person's own chat to post it in instead of the home room ("" for the home room; gateway/speaker_private.py).
    ``(False, "")`` when Logos cannot be asked or does not answer: then the post is as before."""
    conf = conf if conf is not None else logos_settings()
    if not session_id or not all(conf.get(k) for k in (FAST_TOKEN_ENV, FAST_URL_ENV, AGENT_ENV)):
        return False, ""
    body = {"agent": conf[AGENT_ENV], "op": "speaker_held", "session_id": str(session_id)}
    req = urllib.request.Request(conf[FAST_URL_ENV], data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + conf[FAST_TOKEN_ENV]})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            got = json.loads(r.read() or b"{}")
    except Exception as e:
        logger.info("speaker chat: could not ask Logos whether the answer was private (%s)", type(e).__name__)
        return False, ""
    got = got if isinstance(got, dict) else {}
    room = str(got.get("room") or "")
    return got.get("held") is True, room if _ROOM.match(room) else ""


def ask_held(session_id: str, conf=None, timeout: float = HELD_TIMEOUT) -> bool:
    """Whether Logos held this speaker turn's answer as private (:func:`ask_route`'s first half)."""
    return ask_route(session_id, conf, timeout)[0]


def is_speaker_session(session_id, agent: str) -> bool:
    """``voice-<agent>-<device>-<day>`` (voice_converse.session_for); not the nightly check."""
    sid = str(session_id or "")
    return bool(agent) and sid.startswith(f"voice-{_SAFE.sub('-', agent)}-")


def heard_of(text) -> str:
    return " ".join(str(text or "").split())[:MAX_HEARD]


def speaker_of(text) -> tuple:
    """``(who, words)``: the name Logos recognised by voice ("" when it did not) and the words alone (7 Dec: without
    the note Logos puts after a spoken request, gateway/misheard.py)."""
    t = without_notes(text)
    m = _TAG.match(t)
    return (m.group(1).strip(), t[m.end():]) if m else ("", t)


def header_for(who: str, held: bool = False, kept: bool = False) -> str:
    if kept:
        return f"🔊 {who} asked at the house speaker earlier, done now:" if who else KEPT_HEADER
    if held:
        return f"🔒 From the speaker, {who} asked (private, so not said aloud):" if who else HELD_HEADER
    return f"🔊 {who} at the house speaker:" if who else HEADER


def content_for(heard: str, answer: str, late: bool, to_html=None, who: str = "", held: bool = False,
                by: str = "", kept: bool = False, outcome: str = "", why: str = "", asked_at=None,
                kept_id: str = "") -> dict:
    """The Matrix message: the words heard, quoted, then the answer. A notice (quiet) unless the speaker said the
    answer is in the chat: it came late, or it was held as private. ``by``: ``logos`` when Logos did it itself.
    ``outcome``/``why``/``asked_at``/``kept_id`` (12 Dec) are put in the key only when set; a kept session's
    exchange is outcome ``done``, as is one Logos did itself; an ordinary agent answer has none."""
    heard = heard_of(heard)
    answer = str(answer or "").strip()[:MAX_ANSWER]
    outcome = outcome or ("done" if kept or by == "logos" else "")
    extra = {k: v for k, v in (("outcome", outcome), ("why", why), ("kept_id", kept_id)) if v}
    if asked_at:
        extra["asked_at"] = float(asked_at)
    head = header_for(who, held, kept)
    body = f"{head}\n> “{heard}”\n\n{answer}"
    answer_html = ""
    if to_html is not None:
        try:
            answer_html = to_html(answer) or ""
        except Exception:
            answer_html = ""
    if not answer_html:
        answer_html = "<p>" + html.escape(answer).replace("\n", "<br>") + "</p>"
    said = html.escape(head[2:])
    formatted = (f"<p>{head[:1]} <em>{said}</em></p>"
                 f"<blockquote>“{html.escape(heard)}”</blockquote>{answer_html}")
    return {"msgtype": "m.text" if late or held else "m.notice", "body": body,
            "format": "org.matrix.custom.html", "formatted_body": formatted,
            KEY: {"heard": heard, "late": bool(late), **({"held": True} if held else {}), **({"who": who} if who else {}),
                  **({"by": "logos"} if by == "logos" else {}), **({"kept": True} if kept else {}),
                  **extra}}


def mirror_text(heard: str, answer: str, who: str = "", held: bool = False, own: bool = False) -> str:
    """What the chat conversation is told (as a note in the people's turn, like a scheduled message). ``own``: posted
    in the person's own chat with the agent (a private request), not the household's room."""
    said = f"{who} said it (recognised by voice)" if who else "who said it is not known"
    private = (" Your answer was private, so the speaker did not say it: it said the answer is in the chat."
               if held else "")
    where = (" It was private to them, so it is posted in this chat of theirs alone, not the household's room."
             if own else " It is also posted in this chat.")
    return (f"[Logos: this was said to you through the house speaker a moment ago; {said}.{where}"
            f"{private}] Heard: “{heard_of(heard)}” You answered: "
            f"“{' '.join(str(answer or '').split())[:4000]}”")


def _runner():
    try:
        import gateway.run as gr                      # the module global is replaced when the gateway starts
        return gr._gateway_runner_ref()
    except Exception:
        return None


def _matrix_adapter(runner):
    for adapter in list((getattr(runner, "adapters", None) or {}).values()):
        if type(adapter).__name__ == "MatrixAdapter" or str(getattr(getattr(adapter, "platform", None), "value", "")) == "matrix":
            return adapter
    return None


async def _send(adapter, room: str, content: dict) -> str:
    try:
        return await adapter._send_room_message(room, content)
    except Exception:
        crypto = getattr(getattr(adapter, "_client", None), "crypto", None)
        if crypto is None:
            raise
        await crypto.share_keys()                      # as the adapter's own send: once more after sharing keys
        return await adapter._send_room_message(room, content)


def room_session(runner, room: str):
    """The room's own conversation (not one of its threads): session key ``agent:<profile>:matrix:<dm|group>:<room>``.
    Named exactly: hermes's own search by room also finds the threads, and can pick one of those."""
    store = getattr(runner, "session_store", None)
    try:
        entries = store.list_sessions() if store is not None else []
    except Exception:
        return None
    for e in entries:                                   # newest first
        key = str(getattr(e, "session_key", "") or "")
        if ":matrix:" in key and key.endswith(f":{room}") and getattr(e, "session_id", None):
            return str(e.session_id)
    return None


def _mirror(runner, room: str, heard: str, answer: str, who: str = "", held: bool = False, own: bool = False) -> None:
    try:
        from gateway.mirror import mirror_to_session
        sid = room_session(runner, room)
        ok = bool(sid) and mirror_to_session("matrix", room, mirror_text(heard, answer, who, held, own),
                                             source_label="logos-speaker-chat",
                                             role="user", session_id=sid)
        logger.info("speaker chat: %s", "the chat conversation was told" if ok else "no chat conversation to tell yet")
    except Exception as e:
        logger.info("speaker chat: could not tell the chat conversation (%s)", type(e).__name__)


async def _held_then_send(adapter, room: str, heard: str, answer: str, late: bool, who: str, session_id: str,
                          by: str = "", outcome: str = "", why: str = "", asked_at=None, kept_id: str = "") -> tuple:
    """Ask Logos whether the answer was held as private and where it goes (off the loop), then post; returns
    ``(held, the room it was posted in)``."""
    held, own = False, ""
    if session_id and all(logos_settings().values()):
        held, own = await asyncio.get_running_loop().run_in_executor(None, ask_route, session_id)
    content = content_for(heard, answer, late, getattr(adapter, "_markdown_to_html", None), who, held, by,
                          kept=KEPT_MARK in session_id, outcome=outcome, why=why, asked_at=asked_at,
                          kept_id=kept_id or (session_id.split(KEPT_MARK, 1)[1] if KEPT_MARK in session_id else ""))
    if own:
        content[KEY]["own"] = True
        try:
            await _send(adapter, own, content)
            return held, own
        except Exception as e:                          # their own chat refused it: the home room, as before
            logger.warning("speaker chat: the person's own chat refused the post (%s); the home room instead",
                           type(e).__name__)
    await _send(adapter, room, content)
    return held, room


def post(heard: str, answer: str, late: bool, conf=None, runner=None, who: str = "", session_id: str = "",
         by: str = "", outcome: str = "", why: str = "", asked_at=None, kept_id: str = "") -> bool:
    """Hand the post to the gateway's loop; never waits for it. ``by``: ``logos`` for an exchange Logos did itself.
    ``outcome``, ``why``, ``asked_at``, ``kept_id``: a turn not done or kept, as data (see :func:`content_for`)."""
    conf = conf or settings()
    room = conf.get(ROOM_ENV, "")
    if not room:
        logger.info("speaker chat: this agent has no home room; not posted")
        return False
    runner = runner if runner is not None else _runner()
    adapter = _matrix_adapter(runner) if runner is not None else None
    loop = getattr(runner, "_gateway_loop", None)
    if adapter is None or loop is None or not loop.is_running():
        logger.info("speaker chat: Matrix is not connected; not posted")
        return False
    fut = asyncio.run_coroutine_threadsafe(_held_then_send(adapter, room, heard, answer, late, who, session_id, by, outcome, why, asked_at, kept_id),
        loop)

    def done(f):
        e = f.exception()
        if e is not None:
            logger.warning("speaker chat: the post failed (%s)", type(e).__name__)
            return
        held, posted = f.result()
        held, own = bool(held), posted != room
        logger.info("speaker chat: posted in %s%s", "the person's own chat (a private request)" if own else "the home room",
                    " (private: held from the speaker, alerting)" if held else " (late answer)" if late else "")
        threading.Thread(target=_mirror, args=(runner, posted, heard, answer, who, held, own), daemon=True,
                         name="logos-speaker-mirror").start()

    fut.add_done_callback(done)
    return True


PLAIN_MAX = 400
PLAIN_NOTE = ("[Logos: one of your routines said this in the chat just now, by itself: “{text}”. It is done; "
              "nothing is left for you to do.]")
_ROOM_ID = re.compile(r"^![^\s:]{1,120}:\S{1,120}$")


def post_plain(text: str, room: str = "", conf=None, runner=None) -> bool:
    """A line of its own, as an ordinary message (6 Dec: a routine's ``say`` step in the chat, handed over by
    Logos through logos-fast-home): in ``room`` (the chat it was started in) or the home room, and that chat's
    conversation is told. Never waits for it; the words are not logged."""
    text = " ".join(str(text or "").split())[:PLAIN_MAX]
    conf = conf or settings()
    room = room if _ROOM_ID.match(str(room or "")) else conf.get(ROOM_ENV, "")
    if not text or not room:
        logger.info("speaker chat: no words or no room; the line was not posted")
        return False
    runner = runner if runner is not None else _runner()
    adapter = _matrix_adapter(runner) if runner is not None else None
    loop = getattr(runner, "_gateway_loop", None)
    if adapter is None or loop is None or not loop.is_running():
        logger.info("speaker chat: Matrix is not connected; the line was not posted")
        return False
    fut = asyncio.run_coroutine_threadsafe(_send(adapter, room, {"msgtype": "m.text", "body": text}), loop)

    def done(f):
        e = f.exception()
        if e is not None:
            logger.warning("speaker chat: the line was not posted (%s)", type(e).__name__)
            return
        logger.info("speaker chat: a routine's line was posted")
        threading.Thread(target=_tell_plain, args=(runner, room, text), daemon=True, name="logos-speaker-mirror").start()

    fut.add_done_callback(done)
    return True


def _tell_plain(runner, room: str, text: str) -> None:
    try:
        from gateway.mirror import mirror_to_session
        sid = room_session(runner, room)
        if sid:
            mirror_to_session("matrix", room, PLAIN_NOTE.format(text=text), source_label="logos-speaker-chat",
                              role="user", session_id=sid)
    except Exception as e:
        logger.info("speaker chat: could not tell the chat conversation (%s)", type(e).__name__)


def started(session_id=None, turn_id=None, **_):
    if turn_id is None or not is_speaker_session(session_id, settings().get(AGENT_ENV, "")):
        return None
    now = time.monotonic()
    with _lock:
        for k in [k for k, t in _started.items() if now - t > KEEP_S]:
            del _started[k]
        _started[turn_id] = now
    return None


def finished(session_id=None, turn_id=None, user_message=None, assistant_response=None, **_):
    conf = settings()
    if not is_speaker_session(session_id, conf.get(AGENT_ENV, "")):
        return None
    with _lock:
        t0 = _started.pop(turn_id, None)
    answer = assistant_response if isinstance(assistant_response, str) else ""
    who, words = speaker_of(user_message if isinstance(user_message, str) else "")
    heard = heard_of(words)
    if answer.strip().lower() == "[not for me]":       # gateway/voice_converse.py NOT_FOR_ME: it was not said to it
        logger.info("speaker chat: not posted (not meant for the agent)")
        return None
    if answer.strip().lower() == "[need more]":        # gateway/voice_converse.py NEED_MORE: asked again with every tool
        logger.info("speaker chat: not posted (asked again with every tool)")
        return None
    if not heard or not answer.strip():
        logger.info("speaker chat: nothing to post (no %s)", "words" if not heard else "answer")
        return None
    late = (t0 is not None and time.monotonic() - t0 >= SPEAKER_WAIT_S) or KEPT_MARK in str(session_id or "")
    try:
        post(heard, answer, late, conf, who=who, session_id=str(session_id or ""))
    except Exception as e:                              # never the turn's problem
        logger.warning("speaker chat: not posted (%s)", type(e).__name__)
    return None


def register(ctx):
    ctx.register_hook("pre_llm_call", started)
    ctx.register_hook("post_llm_call", finished)
