"""Can the model answer right now? Asked cheaply, before a request is handed to an agent (6 Dec).

A request Logos could not do itself goes to the agent, and the agent thinks with the model on the AI computer.
When that computer is off, or busy with a game (its watcher stops the model server while one runs,
gateway/model_pc.py), the hand-over used to wait for a load that would not come and then say only that "the
model is switched off". Now Logos looks first, and says the reason it actually knows.

Two things it already has are asked, nothing new:

- **the model guard** (``/guard/health``, gateway/model_guard.py): ``model_server_off``. The guard tries the
  connection itself for up to a second, so this is given :data:`BUDGET_S` and no longer. A check that has not
  answered by then goes on in the background and its answer is kept for the next request;
- **the AI computer's own watcher** (``model_pc.view``, two small files on this machine): ``game``, ``running``,
  and whether it was heard from lately.

What they say together:

==========================================  =====================================================
the guard says the model server answers     on (whatever the watcher last said)
the guard says it does not                  off; ``model_off_game`` when the watcher names a game
no answer from the guard in time            off only if the watcher, heard from lately, says the
                                            model server is not running; otherwise not known
the guard says the model is held for the    not now: ``model_testing``, with ``until`` (11 Dec: a
model test (its ``hold``)                   model test on its own; the agents wait until it ends)
==========================================  =====================================================

Not known is never "off": the request goes on exactly as before (gateway/agent_chat.py ``wake_model`` then
finds a server that is not there, and the same line is said). An answer is reused for :data:`CACHE_S` seconds.
An agent whose model is not the local one, or that has a paid model to fall back on, is not checked at all.
Nothing here raises, and nothing here waits longer than the budget.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, Mapping, Optional

logger = logging.getLogger(__name__)

CACHE_S = 5.0            # an answer is reused this long
BUDGET_S = 0.1           # the most a request waits for the check
GAME, OFF = "model_off_game", "model_off"      # the reasons, as kept in a request's record (gateway/request_record.py)
TESTING = "model_testing"                      # the model is held for the model test until a set time (the guard's hold)
KEY = "model_ready"


def from_pc(pc: Optional[Mapping[str, Any]]) -> Optional[str]:
    """What the AI computer's watcher says by itself: a reason when it was heard from lately and the model
    server is not running there, else None (it runs, or nothing is known)."""
    if not pc or not pc.get("linked") or not pc.get("heard") or pc.get("running"):
        return None
    return GAME if pc.get("game") else OFF


def held_until(hold: Any, now: Optional[float] = None) -> Optional[float]:
    """When the guard's hold on the model ends (epoch seconds), from its ``/guard/health`` ``hold``; None for none."""
    try:
        until = float(hold["until"]) if isinstance(hold, Mapping) else float(hold or 0)
    except (KeyError, TypeError, ValueError):
        return None
    return until if until > (time.time() if now is None else now) else None


def decide(guard_off: Optional[bool], pc: Optional[Mapping[str, Any]], hold: Any = None) -> Dict[str, Any]:
    """``{"on": True | False | None, "reason": "" | "model_off_game" | "model_off" | "model_testing"}`` (the table
    above); with ``until`` when the model is held for the test."""
    until = held_until(hold)
    if until and guard_off is not True:
        return {"on": False, "reason": TESTING, "until": until}
    if guard_off is False:
        return {"on": True, "reason": ""}
    if guard_off is True:
        heard_game = bool(pc and pc.get("linked") and pc.get("heard") and pc.get("game"))
        return {"on": False, "reason": GAME if heard_game else OFF}
    reason = from_pc(pc)
    return {"on": False, "reason": reason} if reason else {"on": None, "reason": ""}


def _state(app: Any) -> Dict[str, Any]:
    state = app.get(KEY)
    if state is None:
        state = app[KEY] = {"guard": None, "guard_at": -1e9, "task": None, "pc": None, "pc_at": -1e9, "hold": None,
                                   "busy": None}
    return state


async def _pc(app: Any, state: Dict[str, Any], clock: Any) -> Optional[Mapping[str, Any]]:
    if clock() - state["pc_at"] <= CACHE_S:
        return state["pc"]
    try:
        from gateway import model_pc
        view = await asyncio.wait_for(asyncio.to_thread(model_pc.view, app.get("model_pc_path")), BUDGET_S)
        state["pc"] = {k: view.get(k) for k in ("linked", "heard", "running", "game")}
    except Exception as e:                      # not read: nothing is known from it
        logger.info("model ready: the AI computer's watcher was not read (%s)", type(e).__name__)
        state["pc"] = None
    state["pc_at"] = clock()
    return state["pc"]


async def _guard(app: Any, state: Dict[str, Any], runtime: Any, clock: Any) -> Optional[bool]:
    """The guard's ``model_server_off``, at most :data:`BUDGET_S` waited for; None when it did not say in time."""
    if clock() - state["guard_at"] <= CACHE_S:
        return state["guard"]
    if runtime is None:
        return None
    task = state["task"]
    if task is None or task.done():
        async def ask() -> None:
            try:
                from gateway import metrics
                health = await metrics.guard_health(runtime)
                state["guard"] = None if health is None else bool(health.get("off"))
                state["hold"] = None if health is None else held_until(health.get("hold"))
                state["busy"] = None if health is None else health.get("busy")
            except Exception:
                state["guard"] = state["hold"] = state["busy"] = None
            state["guard_at"] = clock()
        task = state["task"] = asyncio.ensure_future(ask())
    done, _ = await asyncio.wait({task}, timeout=BUDGET_S)       # not cancelled when late: its answer is for the next one
    return state["guard"] if done else None


def local_only(definition: Mapping[str, Any], backup: bool) -> bool:
    """This agent thinks with the local model and has nothing else to answer with."""
    from gateway import local_models
    model = (definition or {}).get("model") or {}
    return bool(local_models.server(model)) and bool(model.get("default")) and not backup


async def check(app: Any, runtime: Any, definition: Mapping[str, Any], backup: bool = False,
                clock: Any = time.monotonic) -> Dict[str, Any]:
    """Whether the model can answer this agent now: ``{"on", "reason"}`` as :func:`decide`. Never raises; adds at
    most about :data:`BUDGET_S` to a request (twice that when the watcher's files are slow to read too)."""
    try:
        if not local_only(definition, backup):
            return {"on": None, "reason": ""}
        state = _state(app)
        guard_off = await _guard(app, state, runtime, clock)
        pc = await _pc(app, state, clock)
        return decide(guard_off, pc, state.get("hold"))
    except Exception as e:
        logger.info("model ready: not checked (%s)", type(e).__name__)
        return {"on": None, "reason": ""}


def why_off(app: Any) -> str:
    """The reason to give when something else found the model off (``wake_model``): a game when the watcher,
    as last read, names one; else plainly off."""
    try:
        if held_until(_state(app).get("hold")):
            return TESTING
        pc = _state(app)["pc"]
        return GAME if pc and pc.get("linked") and pc.get("heard") and pc.get("game") else OFF
    except Exception:
        return OFF


def until(app: Any) -> Optional[float]:
    """When the model test's hold on the model ends, as last read from the guard; None when it is not held."""
    try:
        return held_until(_state(app).get("hold"))
    except Exception:
        return None


def busy(app: Any) -> Optional[Mapping[str, Any]]:
    """Why the model is not free for parked work, as the guard's ``/guard/health`` last said (``busy``: ``reason``
    ``testing`` or ``line``); None when it is free or nothing is known. Never raises; asks nothing itself (call
    :func:`check` first, which reads the guard)."""
    try:
        got = _state(app).get("busy")
        return got if isinstance(got, Mapping) and got.get("reason") else None
    except Exception:
        return None
