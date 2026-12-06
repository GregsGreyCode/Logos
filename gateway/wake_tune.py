"""The wake words learn from their misses (2 Dec): each phrase's threshold and boost, tuned within hard bounds.

Where a miss or a false wake is seen, as numbers only (phrase id, when, levels; never sound or words):

- **In the wake service** (gateway/wake.py ``events.json``): ``retry``, a name heard within seconds of a
  "maybe" the second check turned down for the same phrase (the person had to say it again), and
  ``recheck``, a wake the first spotter missed and only the second check caught.
- **Here, from what the speaker then heard** (:func:`record`, called by gateway/voice_converse.py):
  ``words``, the words of a turn begin with an agent's wake phrase but the wake service did not fire on it
  (Home Assistant's own wake word woke the speaker, or another agent's name was taken); ``false``, a fresh
  wake followed by nothing said, an answer of "[not for me]", or "I'm not talking to you".

:func:`tune` (once a day at most per phrase) moves a phrase one small step: more willing after at least
:data:`MIN_EVENTS` misses on two different days and twice as many misses as false wakes; stricter after as
many false wakes against misses. The evidence used for a step is not used again. Never past
:func:`bounds`: never as willing as the second check's spotter (wake.LENIENT_*), a bare name never below
:data:`BARE_FLOOR` (most wake without the second check), and never more than :data:`MAX_DROP` /
:data:`MAX_RISE` from what the agent's definition says. The result goes into names.json
(gateway/wake_host.py write_names, through :func:`apply`), which the wake service reads again.

Files (in ~/.local/state/logos/wake, owner-only): ``tuning.json`` (each phrase's current step) and
``signals.json`` (the dashboard's own events).
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from gateway import wake

TUNING_FILE = "tuning.json"
SIGNALS_FILE = "signals.json"
KEEP_SIGNALS = 500
SIGNALS_S = 30 * 86400
WINDOW_S = 14 * 86400        # the evidence looked at
EVERY_S = 86400              # one step a day per phrase, at most
MIN_EVENTS = 3               # never from a single event (nor two): three, on two different days
MIN_DAYS = 2
STEP, BOOST_STEP = 0.02, 0.25
MAX_DROP, MAX_RISE = 0.08, 0.15
FLOOR = round(wake.LENIENT_THRESHOLD + 0.02, 3)          # the first spotter stays stricter than the willing one
BARE_FLOOR = 0.15
MAX_BOOST = wake.LENIENT_BOOST - 0.5
MISS_KINDS = ("retry", "words", "recheck")
FALSE_KINDS = ("false",)


def _dir(env: Optional[Mapping[str, str]] = None) -> Path:
    from gateway import wake_host
    return wake_host.state_dir(env)


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def record(kind: str, pid: str, env: Optional[Mapping[str, str]] = None, now: Optional[float] = None) -> None:
    """Note a miss (``words``) or a false wake (``false``) seen from the dashboard's side."""
    if kind not in ("words", "false") or not pid:
        return
    now = time.time() if now is None else now
    folder = _dir(env)
    if not folder.is_dir():                    # the wake words are not set up here
        return
    path = folder / SIGNALS_FILE
    rows = [r for r in _read(path).get("events") or [] if isinstance(r, dict) and now - float(r.get("at") or 0) < SIGNALS_S]
    _write(path, {"events": (rows + [{"kind": kind, "id": pid, "at": round(now, 2)}])[-KEEP_SIGNALS:]})


def events(env: Optional[Mapping[str, str]] = None) -> List[dict]:
    """Every event, the wake service's and the dashboard's, oldest first."""
    folder = _dir(env)
    rows = [r for r in _read(folder / wake.EVENTS_FILE).get("events") or [] if isinstance(r, dict)]
    rows += [r for r in _read(folder / SIGNALS_FILE).get("events") or [] if isinstance(r, dict)]
    return sorted(rows, key=lambda r: float(r.get("at") or 0))


def bounds(base: float, bare: bool) -> tuple:
    """(lowest threshold, highest threshold, lowest boost, highest boost) a phrase may be tuned to."""
    low = max(FLOOR, base - MAX_DROP, BARE_FLOOR if bare else 0.0, wake.MIN_THRESHOLD)
    high = min(wake.MAX_THRESHOLD, base + MAX_RISE)
    return round(min(low, base), 3), round(max(high, base), 3), wake.BOOST, MAX_BOOST


def _days(rows: Iterable[Mapping[str, Any]]) -> int:
    return len({datetime.fromtimestamp(float(r.get("at") or 0)).date() for r in rows})


def decide(base: float, bare: bool, current: Mapping[str, float], misses: List[Mapping[str, Any]],
           falses: List[Mapping[str, Any]]) -> Optional[dict]:
    """One step from ``current`` ({threshold, boost}), or None. Pure."""
    low, high, bmin, bmax = bounds(base, bare)
    thr = float(current.get("threshold", base))
    boost = float(current.get("boost", wake.BOOST))
    m, f = len(misses), len(falses)
    if m >= MIN_EVENTS and _days(misses) >= MIN_DAYS and m >= 2 * f:
        if thr > low + 1e-9:
            return {"threshold": round(max(low, thr - STEP), 3), "boost": boost, "why": "missed"}
        if boost < bmax - 1e-9:
            return {"threshold": thr, "boost": round(min(bmax, boost + BOOST_STEP), 2), "why": "missed"}
        return None
    if f >= MIN_EVENTS and _days(falses) >= MIN_DAYS and f >= 2 * m:
        if boost > bmin + 1e-9:
            return {"threshold": thr, "boost": round(max(bmin, boost - BOOST_STEP), 2), "why": "false wakes"}
        if thr < high - 1e-9:
            return {"threshold": round(min(high, thr + STEP), 3), "boost": boost, "why": "false wakes"}
    return None


def _bare(phrase: str) -> bool:
    return len(wake.spell(phrase).split()) == len(wake.name_words(phrase))


def _pid(phrase: str) -> str:
    return wake.phrase_id(phrase)


def tune(phrases: List[Mapping[str, Any]], env: Optional[Mapping[str, str]] = None,
         now: Optional[float] = None) -> List[dict]:
    """Look at the evidence and take at most one step per phrase. ``phrases``: the agents' own (base) ones,
    from wake_host.all_phrases. Returns the steps taken (for the log)."""
    now = time.time() if now is None else now
    folder = _dir(env)
    if not folder.is_dir():
        return []
    state = _read(folder / TUNING_FILE).get("phrases") or {}
    rows = events(env)
    steps = []
    for p in phrases:
        pid = _pid(p["phrase"])
        mine = state.get(pid) or {}
        if now - float(mine.get("tuned_at") or 0) < EVERY_S:
            continue
        since = max(float(mine.get("since") or 0), now - WINDOW_S)
        recent = [r for r in rows if r.get("id") == pid and float(r.get("at") or 0) > since]
        step = decide(float(p["threshold"]), _bare(p["phrase"]), mine,
                      [r for r in recent if r.get("kind") in MISS_KINDS],
                      [r for r in recent if r.get("kind") in FALSE_KINDS])
        if step is None:
            continue
        state[pid] = {"threshold": step["threshold"], "boost": step["boost"], "base": float(p["threshold"]),
                      "tuned_at": now, "since": now, "why": step["why"]}
        steps.append({"id": pid, **step})
    if steps:
        _write(folder / TUNING_FILE, {"phrases": state})
    return steps


def apply(phrases: List[Mapping[str, Any]], env: Optional[Mapping[str, str]] = None) -> List[dict]:
    """The phrases with their tuned threshold and boost, clamped to :func:`bounds` of their own base (so a
    changed definition, or an edited file, can never push one past them)."""
    state = _read(_dir(env) / TUNING_FILE).get("phrases") or {}
    out = []
    for p in phrases:
        p = dict(p)
        t = state.get(_pid(p["phrase"]))
        if isinstance(t, dict):
            base = float(p["threshold"])
            low, high, bmin, bmax = bounds(base, _bare(p["phrase"]))
            try:
                p["threshold"] = round(min(max(float(t.get("threshold", base)), low), high), 3)
                p["boost"] = round(min(max(float(t.get("boost", wake.BOOST)), bmin), bmax), 2)
            except (TypeError, ValueError):
                pass
        out.append(p)
    return out


def reset(env: Optional[Mapping[str, str]] = None) -> None:
    """Forget every step (back to the definitions' values)."""
    path = _dir(env) / TUNING_FILE
    if path.exists():
        _write(path, {"phrases": {}})


def status(phrases: List[Mapping[str, Any]], env: Optional[Mapping[str, str]] = None,
           now: Optional[float] = None) -> List[dict]:
    """For Settings › Your voice (admin): each phrase's values now, and its recent misses and false wakes."""
    now = time.time() if now is None else now
    rows = [r for r in events(env) if now - float(r.get("at") or 0) <= WINDOW_S]
    tuned = {p["phrase"]: p for p in apply(phrases, env)}
    state = _read(_dir(env) / TUNING_FILE).get("phrases") or {}
    out = []
    for p in phrases:
        pid = _pid(p["phrase"])
        mine = [r for r in rows if r.get("id") == pid]
        t = tuned.get(p["phrase"], p)
        low, high, _, bmax = bounds(float(p["threshold"]), _bare(p["phrase"]))
        out.append({
            "id": pid, "phrase": p["phrase"], "agent": p.get("agent"), "base": float(p["threshold"]),
            "threshold": float(t["threshold"]), "boost": float(t.get("boost", wake.BOOST)),
            "lowest": low, "highest": high, "max_boost": bmax, "why": (state.get(pid) or {}).get("why"),
            "tuned_at": (state.get(pid) or {}).get("tuned_at"),
            "wakes": sum(1 for r in mine if r.get("kind") in ("detect", "recheck")),
            "misses": sum(1 for r in mine if r.get("kind") in MISS_KINDS),
            "false": sum(1 for r in mine if r.get("kind") in FALSE_KINDS),
            "maybes": sum(1 for r in mine if r.get("kind") == "maybe"),
            "recent": [{k: r.get(k) for k in ("kind", "at", "loud", "room", "gain") if r.get(k) is not None}
                       for r in reversed(mine) if r.get("kind") in MISS_KINDS + FALSE_KINDS][:8],
        })
    return out


def misses_since(since: float, env: Optional[Mapping[str, str]] = None) -> Dict[str, int]:
    """Missed wake words since ``since``, by phrase id (for /metrics and "How the speaker is doing")."""
    out: Dict[str, int] = {}
    for r in events(env):
        if r.get("kind") in MISS_KINDS and float(r.get("at") or 0) >= since:
            out[str(r.get("id"))] = out.get(str(r.get("id")), 0) + 1
    return out
