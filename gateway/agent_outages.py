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

An update says nothing (16 Dec): an agent recreated by a deploy (reason ``update``) is not in Notifications at all,
neither while it restarts nor as a history line, as long as it is back within :data:`GRACE_S` of the end of the deploy
it was restarted in (``deploy-history.jsonl`` and ``deploy-status.json``, which scripts/logos-deploy writes in the same
folder). Still down after that, it is a problem ("is not running"), and once back its history line shows. Crashes and
other stops are as before.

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
GRACE_S = 5 * 60                    # an agent back this soon after its deploy ended: the update says nothing
DEPLOY_MAX_S = 3600                 # a deploy that never wrote its end counts as over this long after it began
DEPLOY_SLACK_S = 60                 # a look that saw the agent down just before the deploy wrote its start
UPDATE = "update"
CRASH = "crash"                     # Logos started it again by itself (gateway/agent_revive.py)
RETRY_AFTER_S = 3600                # one that crashes again this soon after a try is left for a person
REVIVE_S = 3 * 60                   # a crash says "is being restarted" this long before it is a problem
FAILED_KEEP_S = 86400               # a restart that failed explains the agent being down this long at most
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
    CRASH: "a crash",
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
    data["failed"] = data["failed"] if isinstance(data.get("failed"), dict) else {}
    data["tried"] = data["tried"] if isinstance(data.get("tried"), dict) else {}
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
    data["failed"].pop(agent, None)
    if mark and ok:
        _add(data, agent, float(mark.get("since") or now), now, str(mark.get("reason") or DEFAULT))
    elif mark:
        data["failed"][agent] = mark            # why it went down, for when it is seen down or back (16 Dec)
    _save(env, data)


def _add(data: Dict[str, Any], agent: str, start: float, end: float, reason: str) -> None:
    data["history"].append({"agent": agent, "start": round(start, 1), "end": round(end, 1), "reason": reason})
    cutoff = end - KEEP_DAYS * 86400
    data["failed"] = data["failed"] if isinstance(data.get("failed"), dict) else {}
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


def failed(env: Mapping[str, str], agent: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """``{"reason", "since"}`` of a restart by Logos that did not work (the agent not seen back since; a day at most)."""
    now = now if now is not None else time.time()
    mark = _load(env)["failed"].get(agent)
    if not isinstance(mark, dict) or now - float(mark.get("since") or 0) > FAILED_KEEP_S:
        return None
    return {"reason": reason_key(mark.get("reason")), "since": float(mark.get("since") or 0)}


def any_planned(env: Mapping[str, str], now: Optional[float] = None) -> bool:
    """Logos is restarting some agent now."""
    return any(planned(env, name, now) for name in _load(env)["restarting"])


def deploying(env: Mapping[str, str], now: Optional[float] = None) -> bool:
    """A deploy is running now."""
    try:
        status = json.loads((path(env).parent / "deploy-status.json").read_text())
    except (OSError, ValueError):
        return False
    start = _utc(status.get("started")) if isinstance(status, dict) and status.get("state") == "running" else None
    return start is not None and (now if now is not None else time.time()) - start < DEPLOY_MAX_S


def tried(env: Mapping[str, str], agent: str, now: Optional[float] = None) -> None:
    """Logos starts a crashed agent again by itself: noted before it does, so it is done once."""
    data = _load(env)
    data["tried"][agent] = {"ts": now if now is not None else time.time(), "back": False}
    _save(env, data)


def came_back(env: Mapping[str, str], agent: str) -> None:
    """The agent runs: a later crash is a new one."""
    data = _load(env)
    t = data["tried"].get(agent)
    if isinstance(t, dict) and not t.get("back"):
        t["back"] = True
        _save(env, data)


def may_try(env: Mapping[str, str], agent: str, now: Optional[float] = None) -> bool:
    """Whether Logos may start this crashed agent again by itself (gateway/agent_revive.py)."""
    now = now if now is not None else time.time()
    if failed(env, agent, now):
        return False
    t = _load(env)["tried"].get(agent)
    return not isinstance(t, dict) or (bool(t.get("back")) and now - float(t.get("ts") or 0) >= RETRY_AFTER_S)


def history(env: Mapping[str, str], now: Optional[float] = None) -> List[Dict[str, Any]]:
    now = now if now is not None else time.time()
    return [h for h in _load(env)["history"] if float(h["end"]) >= now - KEEP_DAYS * 86400]


def observe(env: Mapping[str, str], seen: Dict[str, Dict[str, Any]], agent: str, down: bool, now: float) -> None:
    """One look at ``agent`` (the Notifications feed and the phone-alert watch both look). ``seen`` is the caller's
    memory of the outages open now. Times are those of the looks, so about two minutes at best; a planned restart's
    start is the marker's own time and its end is the runtime's, which it recorded itself."""
    if down:
        o = seen.setdefault(agent, {"since": now, "reason": None})
        m = planned(env, agent, now) or failed(env, agent, now)
        if m:
            o["reason"] = m["reason"]
            o["since"] = min(o["since"], m["since"])
        return
    o = seen.pop(agent, None)
    data = _load(env)
    if data["failed"].pop(agent, None) is not None:
        _save(env, data)
    if not o:
        return
    if any(h["agent"] == agent and float(h["end"]) >= o["since"] - 5 for h in data["history"]):
        return                      # the runtime wrote this one when its restart ended
    # Down during a deploy with no marker seen (the dashboard restarting meanwhile): counted as the update's.
    _add(data, agent, o["since"], now, o["reason"] or (UPDATE if deploy_at(env, o["since"], now) else UNEXPECTED))
    _save(env, data)


def _utc(stamp: Any) -> Optional[float]:
    import datetime as dt
    try:
        return dt.datetime.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return None


def deploys(env: Mapping[str, str], now: Optional[float] = None) -> List[Dict[str, float]]:
    """The recent deploys of this machine, ``[{"start", "end"}]`` oldest first, from what scripts/logos-deploy writes
    beside this file: the finished ones (``deploy-history.jsonl``) and one still running (``deploy-status.json``).
    A running deploy ends at ``now`` (at most :data:`DEPLOY_MAX_S` after it began)."""
    now = now if now is not None else time.time()
    folder = path(env).parent
    out: List[Dict[str, float]] = []
    try:
        lines = (folder / "deploy-history.jsonl").read_text(errors="replace").splitlines()[-50:]
    except OSError:
        lines = []
    rows: List[Any] = []
    for line in lines:
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    try:
        status = json.loads((folder / "deploy-status.json").read_text())
    except (OSError, ValueError):
        status = None
    if isinstance(status, dict) and status.get("state") == "running":
        rows.append({**status, "finished": None})
    for row in rows:
        if not isinstance(row, dict):
            continue
        start = _utc(row.get("started"))
        if start is None:
            continue
        end = _utc(row.get("finished")) if row.get("finished") else min(now, start + DEPLOY_MAX_S)
        if end is not None and end >= start:
            out.append({"start": start, "end": end})
    return sorted(out, key=lambda w: w["start"])


def deploy_at(env: Mapping[str, str], ts: float, now: Optional[float] = None) -> Optional[Dict[str, float]]:
    """The deploy that was running at ``ts``, if any."""
    for w in deploys(env, now):
        if w["start"] - DEPLOY_SLACK_S <= ts <= w["end"]:
            return w
    return None


def quiet_until(env: Mapping[str, str], start: float, now: Optional[float] = None) -> float:
    """Until when an agent down for an update since ``start`` says nothing: :data:`GRACE_S` after the end of its
    deploy (after ``start`` when the deploy is not known: one run by hand with ``logos-agent up``)."""
    w = deploy_at(env, start, now)
    return max(start, w["end"] if w else start) + GRACE_S


def quiet_update(env: Mapping[str, str], line: Mapping[str, Any], now: Optional[float] = None) -> bool:
    """A history line of an update's restart that was over in time: not shown."""
    return (str(line.get("reason")) == UPDATE
            and float(line["end"]) <= quiet_until(env, float(line["start"]), now))


def clock(ts: float, tz: Any = None) -> str:
    import datetime as dt
    return dt.datetime.fromtimestamp(ts, tz).strftime("%H:%M")
