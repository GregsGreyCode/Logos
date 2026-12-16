"""A routine's agent step that met a model that was not free, kept and done once afterwards (11 Dec).

A routine's last step may be the agent's ("ask the agent ..."). Until now it was handed over at once, whatever the
model was doing: at the house speaker the turn went on and, when the model was held, off or busy, it was not done, and in the chat
the conversation was parked by the guard's refusal (infra/agent-plugins/logos-waitlist) and sent again without the routine's note. The step
itself was never what waited.

Now Logos looks first (:func:`free`, one place for both paths: ``routines_api._run``). When the model is held for a
test, busy, or the AI computer is off or on a game:

- the step is **parked** here (:func:`park`) with its text, its note for the agent and where it came from; the run's
  record says ``parked`` with the reason; Logos's own steps are done at once as always, and the answer says so in one
  line ("... does the last step when the model test is done, and puts the answer in the chat");
- every :data:`LOOK_S` seconds, while something is parked, :func:`look` asks again; when the model is free the step is
  handed to the agent in a conversation of its own (``routine-<agent>-<id>``, never ``voice-``: it is not a speaker
  exchange), told when it was started and that its answer is read, and the answer is posted in the agent's chat;
- the run's step then reads ``done`` (or ``failed`` with the reason).

**Done once, never twice.** A row is written as ``handing`` *before* the agent is called and removed when the step ends
either way. A row found ``handing`` at start (Logos stopped in the middle) is not run again: it is recorded as failed
and said in the chat. An agent that called a tool and then failed is not asked again either. Only a hand-over that
never began (the model refused it again, the agent was not reachable) is tried again, at most :data:`TRIES` times. A
routine that was turned off, deleted or lost the right to ask meanwhile is not run: its step is ``skipped``. One step of
the same routine waits at a time. At most :data:`MOST` wait, none longer than :data:`KEEP_S`.

Kept in ``<LOGOS_HOME>/routine-waits.json`` (0600). The words of a step are never logged.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import threading
import time
import weakref
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

FILE = "routine-waits.json"
MOST = 20
KEEP_S = 12 * 3600            # as a chat message that waits (gateway/outage_rules.py message_max_age_s)
TRIES = 3
LOOK_S = 30.0
#: Why the step waits, as kept in the run's record.
REASON = {"off": "the AI computer was off", "game": "the AI computer was busy with a game",
          "testing": "the model was being tested", "busy": "the model was busy"}
NEXT = {"off": "when the AI computer is back", "game": "when the AI computer is free again",
        "testing": "when the model test is done", "busy": "when the model is free"}
NEXT_FR = {"off": "quand l'ordinateur IA sera de retour", "game": "quand l'ordinateur IA sera de nouveau libre",
           "testing": "quand le test du modèle sera fini", "busy": "quand le modèle sera libre"}
LATE_NOTE = ("It was started at {at}, while the model was not free; it is now {now}. Do it now if it still makes "
             "sense; if it was only for that moment, do not, and say so. Your answer is posted in the chat: write it "
             "for reading, short.")
_WHY = {"model_testing": "testing", "model_off_game": "game"}


def line(why: str, name: str, lang: str = "en") -> str:
    """What Logos says when it parks the step: the routine does its last step later and puts the answer in the chat."""
    why = why if why in NEXT else "busy"
    if str(lang or "").lower().startswith("fr"):
        return f"{name} fera la dernière étape {NEXT_FR[why]}, et mettra la réponse dans le chat."
    return f"{name} does the last step {NEXT[why]}, and puts the answer in the chat."


class Store:
    """The parked steps, in memory and in ``folder/routine-waits.json`` (0600), written whole on every change."""

    def __init__(self, folder: Path, clock: Any = time.time):
        self.path, self.clock, self._lock = Path(folder) / FILE, clock, threading.Lock()
        self.rows: List[Dict[str, Any]] = []
        try:
            data = json.loads(self.path.read_text())
            self.rows = [r for r in data if isinstance(r, dict) and r.get("id") and r.get("agent") and r.get("routine")
                         and r.get("ask")]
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
            logger.warning("routine waits: not written (%s)", type(e).__name__)

    def add(self, row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """Keep a step; None when this routine's step already waits, or too many do."""
        with self._lock:
            if any(r["agent"] == row["agent"] and r["routine"] == row["routine"] for r in self.rows) \
                    or len(self.rows) >= MOST:
                return None
            new = {"id": "w" + secrets.token_hex(4), "tries": 0, "state": "waiting", "at": float(self.clock()), **row}
            self.rows.append(new)
            self._write()
            return dict(new)

    def all(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.rows]

    def set(self, wait_id: str, **fields: Any) -> None:
        with self._lock:
            for r in self.rows:
                if r.get("id") == wait_id:
                    r.update(fields)
            self._write()

    def remove(self, wait_id: str) -> None:
        with self._lock:
            self.rows = [r for r in self.rows if r.get("id") != wait_id]
            self._write()

    def tried(self, wait_id: str) -> int:
        with self._lock:
            n = 0
            for r in self.rows:
                if r.get("id") == wait_id:
                    r["tries"] = n = int(r.get("tries") or 0) + 1
            self._write()
            return n


def store_of(app: Any) -> Store:
    st = app.get("routine_waits")
    if st is None:
        home = Path(os.environ.get("LOGOS_HOME") or str(Path(os.environ.get("HOME") or Path.home()) / ".logos"))
        st = Store(home)
        try:
            app["routine_waits"] = st
        except Exception:                      # an application already running does not take new keys
            pass
    return st


def park(app: Any, agent: str, row: Mapping[str, Any]) -> bool:
    """Blocking. Keep a step to be done later; False when this routine's step already waits (or too many do)."""
    return store_of(app).add({**row, "agent": agent}) is not None


# ── is the model free? ───────────────────────────────────────────────────────────────────────

async def free(app: Any, agent: str, definition: Mapping[str, Any]) -> Tuple[Optional[bool], str]:
    """``(True | False | None, why)``: the model can answer this agent now; cannot (``why``: off, game, testing, busy);
    or is not known (handed over as ever). Never raises."""
    seam = app.get("routine_free")
    if seam is not None:
        try:
            got = seam()
            if asyncio.iscoroutine(got):
                got = await got
            return got
        except Exception:
            return None, ""
    try:
        links = app.get("agent_links")
        if links is None:
            return None, ""
        from gateway import agent_chat, model_ready
        backup = await asyncio.to_thread(agent_chat.has_backup, definition)
        r = await model_ready.check(app, links.runtime, definition, backup)
        if r["on"] is False:
            return False, _WHY.get(r["reason"], "off")
        if r["on"] is True and model_ready.busy(app):
            return False, "busy"
        return r["on"], ""
    except Exception as e:
        logger.info("routine waits: not checked (%s)", type(e).__name__)
        return None, ""


# ── doing one ────────────────────────────────────────────────────────────────────────────────

def _clock(at: float) -> str:
    return time.strftime("%H:%M", time.localtime(at))


async def _end(app: Any, store: Store, row: Mapping[str, Any], outcome: str, reason: str, text: str = "") -> None:
    """The step is over, one way or the other: recorded, removed, and said in the chat."""
    from gateway import routines_api as api
    await asyncio.to_thread(api.store(app, row["agent"]).run_step, row["routine"], row["run"], int(row["step"]),
                            outcome, reason)
    store.remove(row["id"])
    if text:
        await asyncio.to_thread(api._post, app, row["agent"], text, row.get("chat") or "")


async def run_one(app: Any, row: Mapping[str, Any]) -> str:
    """Hand one parked step to its agent now: ``done``, ``off`` (the model is not free: it stays), ``failed`` (over,
    or kept for another try), ``skipped`` (the routine no longer asks it). Never twice: see the module's words."""
    from gateway import agent_chat, routines_api as api, voice_converse
    store, agent, name = store_of(app), str(row["agent"]), str(row.get("name") or "")
    links = app.get("agent_links")
    if links is None:
        return "off"
    try:
        definition = await asyncio.to_thread(links.runtime.load, agent)
    except Exception as e:
        logger.info("routine waits: %s not reachable (%s)", agent, type(e).__name__)
        return "off"
    step = {"kind": "ask_agent", "text": row["ask"]}
    mine = await asyncio.to_thread(lambda: next((a for a in api.store(app, agent).all() if a["id"] == row["routine"]), None))
    if mine is None or not mine.get("enabled", True) or await asyncio.to_thread(api.forbidden, app, agent, definition, step):
        await _end(app, store, row, "skipped", "the routine was turned off or deleted meanwhile")
        return "skipped"
    ok, _why = await free(app, agent, definition)
    if ok is not True:
        return "off"
    try:
        await links.health(agent)
        client = await links.client(agent)
    except Exception as e:
        logger.info("routine waits: %s not reachable (%s)", agent, type(e).__name__)
        return "off"
    backup = await asyncio.to_thread(agent_chat.has_backup, definition)
    try:
        async for payload in agent_chat.wake_model(definition.get("model") or {}, links.runtime.runner.http, backup=backup):
            if payload.get("error_type") == agent_chat.MODEL_OFF:
                return "off"
    except Exception as e:
        logger.info("routine waits: the model was not woken (%s)", type(e).__name__)
    test = bool(row.get("test"))              # started from the Routines page: not late, and the chat line says so
    told = str(row.get("handover") or "") + ("" if test else " " + LATE_NOTE.format(
        at=_clock(float(row["at"])), now=time.strftime("%H:%M on %A")))
    store.set(row["id"], state="handing")                  # before the agent is called: a restart must not do it twice
    # Why this turn runs (gateway/turn_origin.py): the routine. What it may do is every family when a person made it,
    # when an agent did in a turn a person's own ask was behind (its ticket said so when it made or changed the routine),
    # nothing else (what its steps could not do themselves is not its to ask the agent for).
    from gateway import origin_ticket, turn_origin
    session = f"routine-{agent}-{row['id']}"
    by = mine.get("by") or {}
    touched = mine.get("touched")                           # an agent changed it since: only in a person's own turn
    person = ((str(by.get("kind")) == "person" or (str(by.get("kind")) == "agent" and by.get("asked") is True))
              and (not isinstance(touched, dict) or touched.get("asked") is True))
    turn_origin.register_run(agent, session, f"routine:{row['routine']}", origin_ticket.FAMILIES if person else ())
    outcome, tools, answer = "failed", 0, ""
    try:
        async for kind, value in voice_converse.answer_deltas(client, str(row["ask"]), session_id=session,
                                                              instructions=told):
            if kind == "tool":
                tools += 1
            elif kind == "done":
                answer = str(value or "").strip()
                outcome = "done" if answer else "failed"
            elif kind == "failed":
                outcome = "failed"
    except Exception as e:
        logger.info("routine waits: %s's run did not finish (%s)", agent, type(e).__name__)
    now = _clock(time.time())
    if outcome == "done":
        await _end(app, store, row, "done", f"at {now}" if test else f"at {now}, when the model was free",
                   f"Routine “{name}”, its last step, done at {now}{'' if test else ' (it waited for the model)'}:\n{answer[:1200]}")
        return "done"
    if tools:
        await _end(app, store, row, "failed", "stopped part way; not tried again so nothing is done twice",
                   f"Routine “{name}”: its last step stopped part way, so it was not tried again.")
        return "failed"
    if (await free(app, agent, definition))[0] is not True:        # refused again: not its fault, not counted
        store.set(row["id"], state="waiting")
        return "off"
    if store.tried(row["id"]) >= TRIES:
        await _end(app, store, row, "failed", "the agent could not do it",
                   f"Routine “{name}”: its last step could not be done, so it was dropped.")
        return "failed"
    store.set(row["id"], state="waiting")
    return "failed"


_locks: "weakref.WeakKeyDictionary[Any, asyncio.Lock]" = weakref.WeakKeyDictionary()


async def look(app: Any) -> int:
    """One look: each parked step whose model is free is done, oldest first, one at a time. Returns how many were done."""
    loop = asyncio.get_running_loop()
    lock = _locks.get(loop)
    if lock is None:
        lock = _locks[loop] = asyncio.Lock()
    async with lock:
        store, n, off = store_of(app), 0, set()
        now = time.time()
        for row in sorted(store.all(), key=lambda r: float(r.get("at") or 0)):
            if now - float(row.get("at") or 0) > KEEP_S:
                await _end(app, store, row, "failed", "the model was not free within 12 hours",
                           f"Routine “{row.get('name') or ''}”: its last step was not done, the model was not free "
                           "within 12 hours.")
                continue
            if row["agent"] in off or row.get("state") == "handing":
                continue
            out = await run_one(app, row)
            if out == "done":
                n += 1
                logger.info("routine waits: one of %s's done after %.0f min", row["agent"], (time.time() - float(row["at"])) / 60)
            elif out == "off":
                off.add(row["agent"])
        return n


async def _loop(app: Any) -> None:
    while True:
        await asyncio.sleep(LOOK_S)
        try:
            if store_of(app).all():
                await look(app)
        except asyncio.CancelledError:
            raise
        except Exception as e:                       # never stops looking
            logger.warning("routine waits: a look failed (%s)", type(e).__name__)


async def _start(app: Any) -> None:
    """A step found ``handing`` was being done when Logos stopped: not done again, and said."""
    store = store_of(app)
    for row in store.all():
        if row.get("state") == "handing":
            try:
                await _end(app, store, row, "failed",
                           "Logos restarted while it was being done; not tried again so nothing is done twice",
                           f"Routine “{row.get('name') or ''}”: Logos restarted while its last step was being done, "
                           "so it was not tried again.")
            except Exception as e:
                logger.warning("routine waits: a step was not closed (%s)", type(e).__name__)
    app["routine_waits_task"] = asyncio.ensure_future(_loop(app))


async def _stop(app: Any) -> None:
    task = app.get("routine_waits_task")
    if task:
        task.cancel()


def register(app: Any) -> None:
    store_of(app)
    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
