"""An agent that is down: planned by Logos, or not, and the history of it (14 Dec 2026).

Two small records in one file beside the other Logos state (``agent-outages.json`` next to ``routines.json``):

* ``restarting``: ``{agent: {"reason", "since"}}``, the marker "Logos is restarting this agent, because X, since T".
  :meth:`AgentRuntime.up` sets it as it starts to recreate the sandbox and clears it when it ends, so every path
  that recreates an agent (a deploy, a settings change, the Permissions page's restart, a model switch, a new
  household, a start of a stopped agent, the revive after a reboot) is covered. Who asks says why with the
  ``LOGOS_RESTART_REASON`` environment variable (the deploy sets ``update``; the dashboard's runs of
  ``scripts/logos-agent up`` pass theirs). It expires after :data:`EXPIRE_S`: a crashed deploy cannot hide a real
  outage for ever.
* ``history``: ``[{"agent", "start", "end", "reason"}]``, one line for each outage that is over, kept
  :data:`KEEP_DAYS` days and at most :data:`KEEP_MAX` lines. ``reason`` is a key of :data:`REASONS`, or
  :data:`UNEXPECTED`.

Standard library only: scripts/logos-agent and scripts/logos-deploy load it by path (agent_runtime._sibling).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

EXPIRE_S = 600                      # a marker older than this no longer explains anything
KEEP_DAYS = 30
KEEP_MAX = 100
ENV_REASON = "LOGOS_RESTART_REASON"
DEFAULT = "restart"
UNEXPECTED = "unexpected"
# reason -> what follows "is restarting for" / "(" ... ")": short, plain words.
REASONS = {
    "update": "an update",
    "settings": "a settings change",
    "permissions": "a permissions change",
    "model": "a model change",
    "household": "a household change",
    "rename": "a new name",
    "reboot": "a reboot",
    "start": "a start",
    DEFAULT: "a restart",
}


def path(env: Mapping[str, str]) -> Path:
    base = env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos"
    return Path(base) / "agent-outages.json"


def _load(env: Mapping[str, str]) -> Dict[str, Any]:
    try:
        data = json.loads(path(env).read_text())
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    data["restarting"] = data["restarting"] if isinstance(data.get("restarting"), dict) else {}
    data["history"] = [h for h in data.get("history") or [] if isinstance(h, dict) and "agent" in h and "start" in h and "end" in h]
    return data


def _save(env: Mapping[str, str], data: Mapping[str, Any]) -> None:
    p = path(env)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, sort_keys=True))
        os.replace(tmp, p)
    except OSError:
        pass                        # a note that could not be kept never stops a restart


def reason_key(reason: Optional[str]) -> str:
    r = str(reason or "").strip().lower()
    return r if r in REASONS else DEFAULT


def begin(env: Mapping[str, str], agent: str, reason: Optional[str] = None, now: Optional[float] = None) -> None:
    """Logos starts to recreate ``agent``. ``reason`` defaults to ``$LOGOS_RESTART_REASON``."""
    data = _load(env)
    data["restarting"][agent] = {"reason": reason_key(reason or env.get(ENV_REASON)), "since": now if now is not None else time.time()}
    _save(env, data)


def finish(env: Mapping[str, str], agent: str, ok: bool, now: Optional[float] = None) -> None:
    """The recreate ended. When it worked, the outage goes into the history with its reason."""
    now = now if now is not None else time.time()
    data = _load(env)
    mark = data["restarting"].pop(agent, None)
    if mark and ok:
        _add(data, agent, float(mark.get("since") or now), now, str(mark.get("reason") or DEFAULT))
    _save(env, data)


def _add(data: Dict[str, Any], agent: str, start: float, end: float, reason: str) -> None:
    data["history"].append({"agent": agent, "start": round(start, 1), "end": round(end, 1), "reason": reason})
    cutoff = end - KEEP_DAYS * 86400
    data["history"] = [h for h in data["history"] if float(h["end"]) >= cutoff][-KEEP_MAX:]


def planned(env: Mapping[str, str], agent: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """``{"reason", "since"}`` while Logos is restarting ``agent`` (the marker not yet expired), else None."""
    now = now if now is not None else time.time()
    mark = _load(env)["restarting"].get(agent)
    if not isinstance(mark, dict):
        return None
    since = float(mark.get("since") or 0)
    if now - since > EXPIRE_S:
        return None
    return {"reason": reason_key(mark.get("reason")), "since": since}


def history(env: Mapping[str, str], now: Optional[float] = None) -> List[Dict[str, Any]]:
    now = now if now is not None else time.time()
    return [h for h in _load(env)["history"] if float(h["end"]) >= now - KEEP_DAYS * 86400]


def observe(env: Mapping[str, str], seen: Dict[str, Dict[str, Any]], agent: str, down: bool, now: float) -> None:
    """One look at ``agent`` (the Notifications feed and the phone-alert watch both look). ``seen`` is the caller's
    memory of the outages open now. Times are those of the looks, so about two minutes at best; a planned restart's
    start is the marker's own time and its end is the runtime's, which it recorded itself."""
    if down:
        o = seen.setdefault(agent, {"since": now, "reason": None})
        m = planned(env, agent, now)
        if m:
            o["reason"] = m["reason"]
            o["since"] = min(o["since"], m["since"])
        return
    o = seen.pop(agent, None)
    if not o:
        return
    data = _load(env)
    if any(h["agent"] == agent and float(h["end"]) >= o["since"] - 5 for h in data["history"]):
        return                      # the runtime wrote this one when its restart ended
    _add(data, agent, o["since"], now, o["reason"] or UNEXPECTED)
    _save(env, data)


def clock(ts: float, tz: Any = None) -> str:
    import datetime as dt
    return dt.datetime.fromtimestamp(ts, tz).strftime("%H:%M")
