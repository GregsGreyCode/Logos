"""What an agent said, for the phone alert (23 Nov: option 1 of "who and what").

Matrix messages are end-to-end encrypted, so the alert the Matrix server asks Logos to send
(push.py) knows who wrote but not what. Agents run on this server, so their replies are written
here anyway: each agent's ``logos-alert-text`` plugin hands Logos the first words of a reply as
it sends it (``POST /api/v2/alert-text``), and the alert shows them.

- Kept in memory only, for two minutes, then forgotten: never on disk, never logged.
- Each agent signs with its own token, an HMAC of its name under a key only Logos holds
  (``~/.config/logos/alert-text.key``, 0600), so Logos checks it without reading the agent's files.
- An agent can only describe its own messages: the alert uses the words only when the Matrix
  server says the message was sent by ``@<that agent>-agent``.
- The sandbox may reach only this one path on the dashboard (its network policy, ``alerts``).
- People's own messages stay "New message": only their phones can read them (option 2, docs/push.md).
- Whoever chose private alerts in Settings never gets the words.
- An answer still being written (docs/streaming.md) says so (``state``); its alert waits until it is done
  (``Writing``), two minutes at most, and then shows the opening words written by then.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import hmac
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

# aiohttp only in the handlers: the deploy tools load this file with the system Python, which has none.

logger = logging.getLogger(__name__)

PATH = "/api/v2/alert-text"
TOKEN_ENV = "LOGOS_ALERT_TOKEN"
URL_ENV = "LOGOS_ALERT_URL"
KEY_FILE = "alert-text.key"
KEEP_S = 120                     # long enough for the Matrix server's push; then forgotten
MAX_KEPT = 500
SHOWN = 180                      # characters in the alert; a phone shows two or three lines
WAIT_S = 2.5                     # the push can arrive just before the agent's note does


def _config_dir(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", str(Path.home())), ".config")
    return Path(base) / "logos"


def key_path(env: Optional[Mapping[str, str]] = None) -> Path:
    return _config_dir(env if env is not None else os.environ) / KEY_FILE


def key(env: Optional[Mapping[str, str]] = None) -> bytes:
    """Made once, kept beside Logos's other keys, owner-only. ``scripts/logos-rotate alert-key``
    replaces it (docs/secrets.md)."""
    path = key_path(env)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:            # made just now by the dashboard or a deploy
            time.sleep(0.1)
        else:
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(32) + "\n")
    value = path.read_text().strip().encode()
    if len(value) < 16:
        # Never sign with an empty or cut-short key (a crash between creating and writing the file):
        # anyone could work the tokens out. Refuse until the file is fixed (logos-rotate alert-key).
        raise RuntimeError(f"{path} is empty or too short; run scripts/logos-rotate alert-key")
    return value


def token_for(agent: str, env: Optional[Mapping[str, str]] = None) -> str:
    return hmac.new(key(env), f"alert-text:{agent}".encode(), hashlib.sha256).hexdigest()


def valid(agent: str, token: str, env: Optional[Mapping[str, str]] = None) -> bool:
    try:
        expected = token_for(agent, env)
    except RuntimeError:
        logger.warning("alert text: the alert key is unusable; refusing every token")
        return False
    return bool(agent) and bool(token) and hmac.compare_digest(expected, token)


def request_token(request: Any, body: Mapping[str, Any]) -> str:
    """The agent's token: ``Authorization: Bearer`` (E7: where OpenShell puts the real value in for a
    placeholder; it never resolves one in a body), else the older ``token`` field of the body."""
    auth = str(request.headers.get("Authorization") or "")
    if auth[:7].lower() == "bearer ":
        return auth[7:].strip()
    return str(body.get("token") or "")


def sender_is(agent: str, sender: str) -> bool:
    """The Matrix account Logos made for the agent is @<name>-agent (matrix_host)."""
    return bool(agent) and str(sender or "").startswith(f"@{agent}-agent:")


_MARKS = re.compile(r"(\*\*|__|`{1,3}|^#{1,6}\s+|^>\s?|^\s*[-*]\s+)", re.M)


def shorten(text: str) -> str:
    """The first words as a phone shows them: no Markdown marks, one line, cut at a word."""
    t = " ".join(_MARKS.sub("", str(text or "")).split())
    if len(t) <= SHOWN:
        return t
    cut = t[:SHOWN].rsplit(" ", 1)[0] or t[:SHOWN]
    return cut.rstrip(",;:.") + "…"


class Kept:
    """event_id -> (agent, words, when), for a couple of minutes."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.items: Dict[str, Tuple[str, str, float]] = {}
        self.waiting: Dict[str, asyncio.Event] = {}

    def _tidy(self) -> None:
        now = self.clock()
        for k in [k for k, (_, _, t) in self.items.items() if now - t > KEEP_S]:
            del self.items[k]
        while len(self.items) > MAX_KEPT:
            del self.items[next(iter(self.items))]

    def put(self, event_id: str, agent: str, words: str) -> None:
        self._tidy()
        self.items[event_id] = (agent, words, self.clock())
        ev = self.waiting.pop(event_id, None)
        if ev:
            ev.set()

    def get(self, event_id: str) -> Optional[Tuple[str, str]]:
        self._tidy()
        got = self.items.get(event_id)
        return (got[0], got[1]) if got else None

    async def wait(self, event_id: str, timeout: float = WAIT_S) -> Optional[Tuple[str, str]]:
        got = self.get(event_id)
        if got or timeout <= 0:
            return got
        ev = self.waiting.setdefault(event_id, asyncio.Event())
        try:
            await asyncio.wait_for(ev.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        finally:
            if self.waiting.get(event_id) is ev and not ev.is_set():
                self.waiting.pop(event_id, None)
        return self.get(event_id)


def words_for(kept: "Kept", event_id: str, sender: str) -> Optional[str]:
    got = kept.get(event_id)
    return got[1] if got and sender_is(got[0], sender) else None


async def wait_words(kept: "Kept", event_id: str, sender: str, timeout: Optional[float] = None) -> Optional[str]:
    """The words for an alert, when the message is from an agent that said what it was."""
    if not event_id or "-agent:" not in str(sender or ""):
        return None                                   # a person's message: never waits
    got = await kept.wait(event_id, WAIT_S if timeout is None else timeout)
    return got[1] if got and sender_is(got[0], sender) else None


# ── an answer written into the chat as it comes (15 Dec) ───────────────────────────────────
# Its first message is a word or two, and edits alert no one, so the alert said "Sure". The agent's note says the
# message is being written; push.py holds the alert until the agent says it is done, or HOLD_S has gone by (an
# agent stopped dead, a very long answer), and then shows its opening words as they are by then.

HOLD_S = 120.0
STATES = ("writing", "done", "drop")


class Writing:
    """event_id -> how far an answer being written is. In memory only, forgotten as the words are."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.items: Dict[str, Dict[str, Any]] = {}

    def put(self, event_id: str, agent: str, state: str, words: str) -> None:
        now = self.clock()
        for k in [k for k, v in self.items.items() if now - v["at"] > HOLD_S + KEEP_S]:
            del self.items[k]
        it = self.items.get(event_id)
        if it is None:
            while len(self.items) >= MAX_KEPT:
                self.items.pop(next(iter(self.items)))["over"].set()
            it = self.items[event_id] = {"agent": agent, "state": "", "words": "", "at": now, "over": asyncio.Event()}
        if it["agent"] != agent or it["state"] in ("done", "drop"):
            return                                        # another agent's message, or already over
        it["state"], it["words"] = state, words or it["words"]
        if state != "writing":
            it["over"].set()

    def get(self, event_id: str, sender: str) -> Optional[Dict[str, Any]]:
        it = self.items.get(event_id)
        return it if it and sender_is(it["agent"], sender) else None

    async def wait(self, it: Mapping[str, Any]) -> None:
        """Until the answer is over, or HOLD_S after it began."""
        left = HOLD_S - (self.clock() - it["at"])
        if left > 0:
            try:
                await asyncio.wait_for(it["over"].wait(), left)
            except asyncio.TimeoutError:
                pass

    def release(self) -> None:
        """Logos is stopping: what is held goes out now, with the words so far."""
        for it in self.items.values():
            it["over"].set()


# ── an exchange at the house speaker (2 Dec) ───────────────────────────────────────────
# logos-speaker-chat posts each exchange at the house speaker in the agent's chat, with ``org.logos.speaker``
# {heard, late, who} in the (encrypted) message. The agent's logos-alert-text note for that message carries
# {who, late} along (``speaker``), so push.py can tell it apart: whose it was decides who gets an alert
# (notify_prefs.speaker_chat_alerts). Kept like the words, two minutes in memory, for the agent's own messages.

def user_by_name(name: str) -> Optional[str]:
    """The login of the person the speaker recognised, from the name it gave (voice_id.display_name: their display
    name, else their login capitalised). None when no one, or more than one person, answers to it."""
    n = str(name or "").strip().casefold()
    if not n:
        return None
    try:
        from gateway.auth import db as auth_db
        users, _ = auth_db.list_users(limit=500)
    except Exception:                                  # pragma: no cover - then it counts as a voice not recognised
        logger.warning("alert text: could not read the people's names")
        return None
    found = {str(u["username"]) for u in users if u.get("username") and n in (
        str(u["username"]).casefold(), str(u.get("display_name") or str(u["username"]).capitalize()).casefold())}
    return found.pop() if len(found) == 1 else None


def speaker_of(body: Mapping[str, Any]) -> Optional[Tuple[bool, str]]:
    """``(late, who)`` from a note's ``speaker`` field; None when the message is not a speaker exchange. An answer held
    as private (``held``, gateway/speaker_privacy.py) counts as late: the speaker said it is in the chat, so it alerts."""
    sp = body.get("speaker")
    if not isinstance(sp, dict):
        return None
    who = sp.get("who")
    who = who.strip()[:60] if isinstance(who, str) else ""
    return bool(sp.get("late")) or sp.get("held") is True, who


def speaker_for(kept: Optional["Kept"], event_id: str, sender: str) -> Optional[Dict[str, Any]]:
    """{"late": bool, "user": login or None} when the agent said this message is an exchange at the house speaker."""
    got = kept.get(event_id) if kept is not None and event_id else None
    if not got or not sender_is(got[0], sender):
        return None
    late, _, user = got[1].partition(":")
    return {"late": late == "1", "user": user or None}


# ── who the message was for, so Agents today counts per person (5 Dec) ─────────────────────
# The plugin also says which room the message went to. Logos asks the Matrix server, as that agent, who is in it
# (so an agent can only name rooms it is in), and counts the message for each person who has joined: their own
# chat, and any group they are in. A speaker exchange counts only for the person the speaker recognised; when
# no one was recognised it counts for no one (the room is the household's, but the words were said out loud).

PEOPLE_FRESH_S = 600.0                                    # a room's members are asked again after this


class RoomPeople:
    """``people(agent, room)`` -> the logins of the people who have joined that room (kept ``PEOPLE_FRESH_S``)."""

    def __init__(self, matrix, clock=time.time) -> None:
        self.matrix = matrix                              # () -> an object with members(agent, room) (speaker_private.Matrix)
        self.clock = clock
        self.kept: Dict[Tuple[str, str], Tuple[float, list]] = {}

    def people(self, agent: str, room: str) -> list:
        hit = self.kept.get((agent, room))
        if hit and self.clock() - hit[0] < PEOPLE_FRESH_S:
            return hit[1]
        members = self.matrix().members(agent, room)
        if members is None:                               # the agent is not in it, or the server did not answer
            return []
        got = sorted({uid[1:].split(":", 1)[0] for uid, m in members.items()
                      if m == "join" and uid.startswith("@") and not uid.split(":", 1)[0].endswith("-agent")})
        if len(self.kept) > 500:
            self.kept.clear()
        self.kept[(agent, room)] = (self.clock(), got)
        return got


def _matrix_for(app: "web.Application"):
    """() -> speaker_private.Matrix, made when first needed (it needs the agent runtime)."""
    made: Dict[str, Any] = {}

    def matrix():
        if "m" not in made:
            from gateway import agent_chat, speaker_private
            rt = agent_chat.runtime_of(app.get("sandbox_backend"))
            if rt is None:
                raise RuntimeError("no agent runtime")
            made["m"] = speaker_private.Matrix(rt)
        return made["m"]
    return matrix


def room_of(body: Mapping[str, Any]) -> str:
    room = body.get("room")
    return room if isinstance(room, str) and room.startswith("!") and len(room) <= 255 else ""


async def count_for_people(app: "web.Application", activity: Any, agent: str, room: str,
                           speaker: Optional[Tuple[bool, str]], user: Optional[str], at: float) -> None:
    """Add the message to the count of each person it was for (never raises: counting is never worth an error)."""
    try:
        if speaker is not None:
            people = [user] if user else []
        elif room:
            people = await asyncio.to_thread(app["alert_room_people"].people, agent, room)
        else:
            people = []                                   # an older plugin that does not say the room
        if people:
            await asyncio.to_thread(activity.seen_by, agent, people, at)
    except Exception as e:
        logger.info("alert text: could not tell whose chat it was (%s)", type(e).__name__)


async def handle_put(request: "web.Request") -> "web.Response":
    """POST /api/v2/alert-text {agent, token, event_id, text, room?, speaker?: {who, late}, state?: writing | done |
    drop} — from an agent's plugin."""
    from aiohttp import web
    try:
        body = await request.json()
        agent, token = str(body["agent"]), request_token(request, body)
        event_id, text = str(body["event_id"]), str(body.get("text") or "")
        speaker = speaker_of(body)
        state = str(body.get("state") or "")
    except (ValueError, KeyError, TypeError, AttributeError):
        return web.json_response({"error": "bad_request"}, status=400)
    if not re.fullmatch(r"[a-z0-9_-]{1,64}", agent) or not valid(agent, token):
        return web.json_response({"error": "forbidden"}, status=403)
    if not event_id.startswith("$") or len(event_id) > 255 or (state and state not in STATES):
        return web.json_response({"error": "bad_request"}, status=400)
    activity = request.app.get("activity")
    counted = activity.record(agent, event_id) if activity is not None else False   # counted, never its text
    user = None
    if speaker is not None:
        # before the words: push.py waits for the words, then reads this
        late, who = speaker
        user = await asyncio.to_thread(user_by_name, who) if who else None
        request.app["alert_speaker"].put(event_id, agent, f"{int(late)}:{user or ''}")
    if counted:
        tasks = request.app["alert_count_tasks"]
        task = asyncio.ensure_future(count_for_people(request.app, activity, agent, room_of(body), speaker, user,
                                                      activity.clock()))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
    words = shorten(text[:4000])
    if state:
        request.app["alert_writing"].put(event_id, agent, state, words)      # before the words: push.py waits for those
    if words:
        request.app["alert_text"].put(event_id, agent, words)
    if words and state in ("", "done"):
        logger.info("alert text: %s's reply noted for its alert", agent)          # that it came; never what
    return web.json_response({"kept": bool(words)})


def register(app: "web.Application") -> None:
    app["alert_text"] = Kept()
    app["alert_writing"] = Writing()
    app["alert_speaker"] = Kept()                         # event id -> (agent, "<late 0|1>:<login or empty>")
    app["alert_room_people"] = RoomPeople(_matrix_for(app))
    app["alert_count_tasks"] = set()
    app.router.add_post(PATH, handle_put)
