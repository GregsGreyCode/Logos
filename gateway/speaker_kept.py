"""A speaker request kept until the AI computer is back (9 Dec).

Until now a request at the house speaker that needed the agent while the model could not answer (the AI computer off,
or busy with a game) was never kept: a spoken command done hours later can be wrong, and nobody is there to hear the
answer. So the speaker asks (gateway/voice_converse.py): "... Shall I do it when it's back?"

- **Yes**: the request is kept here, and a line in the agent's chat says so. When the model answers again, Logos
  hands it to the agent in a speaker conversation of its own (``voice-<agent>-kept-<id>``), told when it was asked
  and that its answer is read, not heard. The agent's ``logos-speaker-chat`` plugin posts the exchange in the chat as
  a message that alerts ("asked earlier, done now"). Nothing is said aloud.
- **No**, anything else, or no answer: not kept; the chat gets its "Not done" line, as before.

Kept in ``<LOGOS_HOME>/speaker-kept.json`` (0600): the agent, the words, who asked (a login, when the voice was
recognised), the language and the time. At most :data:`MOST`, for at most :data:`KEEP_S`; a request the agent could
not do in :data:`TRIES` goes is dropped with a line in the chat. The words are never logged.

Off with ``LOGOS_SPEAKER_KEEP=off`` in the dashboard's environment.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

FILE = "speaker-kept.json"
ENV = "LOGOS_SPEAKER_KEEP"
KEEP_S = 12 * 3600            # as a chat message that waits (gateway/outage_rules.py message_max_age_s)
MOST = 20
TRIES = 3
ASK_S = 25.0                  # how long the speaker's question waits for its yes or no
LOOK_S = 30.0                 # between looks at whether the model is back, while something is kept
SESSION_MARK = "-kept-"       # infra/agent-plugins/logos-speaker-chat: such a session's exchange is posted as done late

ASK = {"en": "Shall I do it when it's back?", "fr": "Je le fais quand il sera de retour ?"}
KEPT = {"en": "OK. I'll do it when it's back, and put the answer in the chat.",
        "fr": "D'accord. Je le ferai à son retour, et je mettrai la réponse dans le chat."}
DROPPED = {"en": "OK, I'll leave it.", "fr": "D'accord, je laisse."}
_NO = re.compile(r"^\W*(no\b|nope\b|nah\b|don'?t\b|do not\b|never ?mind\b|cancel\b|forget it\b|leave it\b|non\b|laisse\b|"
                 r"pas la peine\b|annule\b|oublie\b)", re.I)
_YES = re.compile(r"^\W*(yes\b|yeah\b|yep\b|yup\b|sure\b|ok\b|okay\b|please\b|do it\b|do that\b|go ahead\b|go on\b|"
                  r"oui\b|ouais\b|d'accord\b|vas-y\b|allez-y\b|s'il (te|vous) pla[iî]t\b|fais-le\b)", re.I)
INSTRUCTIONS = (
    "This was asked at the house speaker at {at}, while the AI computer could not answer. The person was asked "
    "whether to do it once it was back, and said yes. It is now {now}. Do it now with your tools if it still makes "
    "sense at this time; if it was only for that moment (a light, a timer, what is playing), do not do it and say "
    "so. Your answer is posted in the chat and is not said aloud: write it for reading, short, and begin with what "
    "was asked and that it is now done (or why not).")


def enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    return (env if env is not None else os.environ).get(ENV, "").strip().lower() not in ("0", "off", "false", "no")


def line(table: Mapping[str, str], lang: str) -> str:
    return table.get("fr" if str(lang or "").lower().startswith("fr") else "en", table["en"])


def reply(text: str) -> Optional[bool]:
    """What the person answered the speaker's question: True (yes), False (no), None (something else: a new request)."""
    t = " ".join(str(text or "").split())
    if not t or len(t) > 60:
        return None
    if _NO.search(t):
        return False
    return True if _YES.search(t) else None


def session_for(agent: str, kept_id: str) -> str:
    return f"voice-{re.sub(r'[^a-z0-9-]+', '-', str(agent).lower())}{SESSION_MARK}{kept_id}"


class Store:
    """The kept requests, in memory and in ``folder/speaker-kept.json`` (0600), written whole on every change."""

    def __init__(self, folder: Path, clock: Any = time.time):
        self.path, self.clock, self._lock = Path(folder) / FILE, clock, threading.Lock()
        self.rows: List[Dict[str, Any]] = []
        try:
            data = json.loads(self.path.read_text())
            self.rows = [r for r in data if isinstance(r, dict) and r.get("id") and r.get("agent") and r.get("words")]
        except (OSError, ValueError):
            pass

    def _write(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(self.rows, f)
            os.replace(tmp, self.path)
        except OSError as e:
            logger.warning("speaker kept: not written (%s)", type(e).__name__)

    def add(self, agent: str, words: str, who: str = "", lang: str = "en", at: Optional[float] = None) -> Dict[str, Any]:
        row = {"id": secrets.token_hex(4), "agent": agent, "words": " ".join(str(words).split())[:600], "who": who or "",
               "lang": lang or "en", "at": float(self.clock() if at is None else at), "tries": 0}
        with self._lock:
            self.rows = (self.rows + [row])[-MOST:]
            self._write()
        return dict(row)

    def waiting(self) -> List[Dict[str, Any]]:
        """What is still to do, oldest first; what waited longer than :data:`KEEP_S` is dropped here."""
        now = self.clock()
        with self._lock:
            keep = [r for r in self.rows if now - float(r.get("at") or 0) <= KEEP_S]
            if len(keep) != len(self.rows):
                self.rows = keep
                self._write()
            return [dict(r) for r in keep]

    def done(self, kept_id: str) -> None:
        with self._lock:
            self.rows = [r for r in self.rows if r.get("id") != kept_id]
            self._write()

    def tried(self, kept_id: str) -> int:
        with self._lock:
            n = 0
            for r in self.rows:
                if r.get("id") == kept_id:
                    r["tries"] = n = int(r.get("tries") or 0) + 1
            self._write()
            return n


def store_of(app: Any) -> Store:
    st = app.get("speaker_kept")
    if st is None:
        home = Path(os.environ.get("LOGOS_HOME") or str(Path(os.environ.get("HOME") or Path.home()) / ".logos"))
        st = app["speaker_kept"] = Store(home)
    return st


async def run_one(app: Any, row: Mapping[str, Any]) -> str:
    """Hand one kept request to its agent now: ``done``, ``off`` (the model cannot answer: it stays kept),
    ``down`` (the agent is not reachable: it stays kept) or ``failed``."""
    from gateway import agent_chat, model_ready, voice_converse, voice_id
    links = app.get("agent_links")
    if links is None:
        return "down"
    agent = str(row["agent"])
    try:
        definition = await asyncio.to_thread(links.runtime.load, agent)
        backup = await asyncio.to_thread(agent_chat.has_backup, definition)
        ready = await model_ready.check(app, links.runtime, definition, backup)
        if ready["on"] is False:
            return "off"
        await links.health(agent)
        client = await links.client(agent)
    except Exception as e:
        logger.info("speaker kept: %s not reachable (%s)", agent, type(e).__name__)
        return "down"
    try:
        async for payload in agent_chat.wake_model(definition.get("model") or {}, links.runtime.runner.http, backup=backup):
            if payload.get("error_type") == agent_chat.MODEL_OFF:
                return "off"
    except Exception as e:
        logger.info("speaker kept: the model was not woken (%s)", type(e).__name__)
    name = await asyncio.to_thread(voice_id.display_name, row.get("who") or "") if row.get("who") else ""
    asked = f"[Speaker: {name}] {row['words']}" if name else str(row["words"])
    told = INSTRUCTIONS.format(at=time.strftime("%H:%M", time.localtime(float(row["at"]))), now=time.strftime("%H:%M on %A"))
    outcome = "failed"
    try:
        async for kind, value in voice_converse.answer_deltas(client, asked, session_id=session_for(agent, str(row["id"])),
                                                              instructions=told):
            if kind == "done":
                outcome = "done" if str(value or "").strip() else "failed"
            elif kind == "failed":
                outcome = "failed"
    except Exception as e:
        logger.info("speaker kept: %s's run did not finish (%s)", agent, type(e).__name__)
    return outcome


async def look(app: Any) -> int:
    """One look: each kept request whose agent's model answers again is done, oldest first, one at a time.
    Returns how many were done."""
    store, n, off = store_of(app), 0, set()
    for row in store.waiting():
        if row["agent"] in off:
            continue
        out = await run_one(app, row)
        if out == "done":
            store.done(row["id"])
            n += 1
            logger.info("speaker kept: one of %s's done after %.0f min; the answer is in its chat", row["agent"],
                        (time.time() - float(row["at"])) / 60)
        elif out in ("off", "down"):
            off.add(row["agent"])
        elif store.tried(row["id"]) >= TRIES:
            store.done(row["id"])
            logger.info("speaker kept: one of %s's dropped after %d tries", row["agent"], TRIES)
            try:
                from gateway import voice_converse
                links = app.get("agent_links")
                definition = await asyncio.to_thread(links.runtime.load, row["agent"])
                await voice_converse.post_not_done(app, links.runtime, row["agent"], definition, row["words"], "gave_up",
                                                   row.get("who") or "")
            except Exception as e:
                logger.info("speaker kept: its chat was not told (%s)", type(e).__name__)
    return n


async def _loop(app: Any) -> None:
    while True:
        await asyncio.sleep(LOOK_S)
        try:
            if store_of(app).waiting():
                await look(app)
        except asyncio.CancelledError:
            raise
        except Exception as e:                       # never stops looking
            logger.warning("speaker kept: a look failed (%s)", type(e).__name__)


async def _start(app: Any) -> None:
    app["speaker_kept_task"] = asyncio.ensure_future(_loop(app))


async def _stop(app: Any) -> None:
    task = app.get("speaker_kept_task")
    if task:
        task.cancel()


def register(app: Any) -> None:
    store_of(app)
    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
