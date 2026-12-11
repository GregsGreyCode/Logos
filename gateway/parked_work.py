"""One stored list of what the agents have parked until the AI computer is back (9 Dec).

Each agent tells Logos what it has parked (its plugin ``logos_parked.py``: chat messages on its waiting list, scheduled
jobs it will run again, a noticeboard check the outage stopped). The agent still does the retrying; Logos only knows.

    POST /api/v2/agent-parked  {agent, token, seq, items: [{kind, key, place | name, since, until, why?}]}
        ->  {"ok": true, "kept": n}

**A report is the agent's whole parked set**, so it simply replaces that agent's rows, in one transaction. Nothing is
reconciled: a lost report is put right by the next. ``seq`` only grows; an older one is dropped (a slow report that
arrives after a newer one). At most :data:`MAX_ITEMS` items and :data:`MAX_BODY` bytes, :data:`PER_MINUTE` reports a
minute per agent.

**What is kept**: per item its kind, an opaque key (the agent's salted hash: Logos cannot turn it back into a session),
a platform's name or a job's name, when it was parked and until when it is still tried, and why it is parked
(``why``, 11 Dec: "off" when the item does not say, else "testing", "busy" or "timeout"; docs/model-downtime.md).
No message text, session id or room id is ever sent, and anything that is not one of those fields is refused, not
stored.

**Reading costs nothing when nothing changed**: the rows are held in memory and read from the database again only
after a report changed them. The Models page asks every 2.5 seconds; that is a list in memory.

An agent whose rows are older than three of its ten-minute reports is shown as not heard from, with its rows as last
told, not dropped and not shown as current. Rows past their ``until`` by a day are dropped, and so is every row
of an agent silent for a day (an agent that was removed).

Every sandboxed agent has this one path (policy rule ``parked_work``), shared ones too: the Household agent parks
work as well. Signed with the agent's own token, worked out from its name under the alert key like
gateway/agent_prefs.py.

Standard library only at the top: scripts/logos-agent loads this file by path (agent_runtime._sibling).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

PATH = "/api/v2/agent-parked"
TOKEN_ENV, URL_ENV = "LOGOS_PARKED_TOKEN", "LOGOS_PARKED_URL"
DB_FILE = "parked_work.db"
KINDS = ("message", "job", "noticeboard")
MAX_ITEMS = 200
MAX_BODY = 32 * 1024
PER_MINUTE = 30
HEARTBEAT = 600.0            # an agent with something parked reports at least this often (logos_parked.HEARTBEAT)
QUIET_AFTER = 3 * HEARTBEAT  # older than this: "not heard from"
PRUNE_AFTER = 86400.0        # a row this long past its `until` is dropped
_AGENT = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_KEY = re.compile(r"[0-9a-f]{8,40}")
_LABEL = re.compile(r"[\w .:+/()'-]{0,80}")
_FIELDS = {"kind", "key", "place", "name", "since", "until", "why"}
WHYS = ("off", "testing", "busy", "timeout")     # gateway/outage_rules.py WHYS


def uses_parked(agent: Mapping[str, Any]) -> bool:
    return (agent or {}).get("sandbox") is not False


def token_for(agent: str, env: Optional[Mapping[str, str]] = None, key: Optional[bytes] = None) -> str:
    if key is None:
        from gateway import alert_text
        key = alert_text.key(env)
    return hmac.new(key, f"parked-work:{agent}".encode(), hashlib.sha256).hexdigest()


def valid(agent: str, token: str, env: Optional[Mapping[str, str]] = None) -> bool:
    try:
        return bool(agent) and bool(token) and hmac.compare_digest(token_for(agent, env), token)
    except RuntimeError:
        return False


class Refused(ValueError):
    pass


def clean(items: Any, now: float) -> List[dict]:
    """The items of a report, checked: only the known fields, in their shapes. Anything else refuses the report."""
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise Refused("items")
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict) or not set(it) <= _FIELDS:
            raise Refused("fields")
        kind, key = it.get("kind"), it.get("key")
        if kind not in KINDS or not isinstance(key, str) or not _KEY.fullmatch(key) or key in seen:
            raise Refused("item")
        label = it.get("place") if kind == "message" else it.get("name")
        label = "" if label is None else label
        since, until = it.get("since"), it.get("until")
        if (not isinstance(label, str) or not _LABEL.fullmatch(label) or isinstance(since, bool)
                or not isinstance(since, (int, float)) or not 0 < since <= now + 3600
                or not (until is None or (isinstance(until, (int, float)) and not isinstance(until, bool) and 0 < until < now + 400 * 86400))):
            raise Refused("item")
        why = it.get("why", "off")
        if why not in WHYS:
            raise Refused("item")
        seen.add(key)
        out.append({"kind": kind, "key": key, "label": label, "since": float(since), "until": None if until is None else float(until),
                    "why": why})
    return out


class Store:
    """The list, in one small database beside Logos's other state. Reads are from memory."""

    def __init__(self, folder: Path):
        self.db = Path(folder) / DB_FILE
        self._lock = threading.Lock()
        self._rows: Optional[List[dict]] = None        # None: read again at the next ask
        self._agents: Optional[Dict[str, dict]] = None
        self.reads = 0                                  # how often the database was read (the tests count it)
        Path(folder).mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("CREATE TABLE IF NOT EXISTS parked (agent TEXT NOT NULL, key TEXT NOT NULL, kind TEXT NOT NULL, "
                      "label TEXT NOT NULL, since REAL NOT NULL, until REAL, PRIMARY KEY (agent, key))")
            c.execute("CREATE TABLE IF NOT EXISTS reporters (agent TEXT PRIMARY KEY, seq INTEGER NOT NULL, reported_at REAL NOT NULL)")
            if "why" not in {r[1] for r in c.execute("PRAGMA table_info(parked)")}:      # a store from before 11 Dec
                c.execute("ALTER TABLE parked ADD COLUMN why TEXT NOT NULL DEFAULT 'off'")

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db, timeout=5)
        c.execute("PRAGMA synchronous=NORMAL")       # with the write-ahead log: no disk sync per report (a list that
        return c                                     # the agents tell again anyway)

    def accept(self, agent: str, seq: int, items: List[dict], now: float) -> str:
        """One agent's whole set replaces what it told before, in one transaction. "kept", or "old" for a report
        older than the one already kept."""
        with self._lock, self._conn() as c:
            row = c.execute("SELECT seq FROM reporters WHERE agent = ?", (agent,)).fetchone()
            if row and seq <= int(row[0]):
                return "old"
            had = c.execute("SELECT key, kind, label, since, until, why FROM parked WHERE agent = ? ORDER BY key", (agent,)).fetchall()
            new = sorted(((i["key"], i["kind"], i["label"], i["since"], i["until"], i.get("why") or "off") for i in items),
                         key=lambda n: n[0])
            if had != new:
                c.execute("DELETE FROM parked WHERE agent = ?", (agent,))
                c.executemany("INSERT INTO parked (agent, key, kind, label, since, until, why) VALUES (?, ?, ?, ?, ?, ?, ?)",
                              [(agent, *n) for n in new])
            c.execute("DELETE FROM parked WHERE until IS NOT NULL AND until < ?", (now - PRUNE_AFTER,))
            c.execute("INSERT INTO reporters (agent, seq, reported_at) VALUES (?, ?, ?) "
                      "ON CONFLICT(agent) DO UPDATE SET seq = excluded.seq, reported_at = excluded.reported_at", (agent, seq, now))
            self._rows = self._agents = None
        return "kept"

    def _load(self) -> None:
        with self._lock:
            if self._rows is not None and self._agents is not None:
                return
            with self._conn() as c:
                self.reads += 1
                agents = {a: {"seq": int(s), "reported_at": float(t)} for a, s, t in c.execute("SELECT agent, seq, reported_at FROM reporters")}
                rows = [{"agent": a, "key": k, "kind": kind, "label": label, "since": since, "until": until, "why": why or "off"}
                        for a, k, kind, label, since, until, why in
                        c.execute("SELECT agent, key, kind, label, since, until, why FROM parked ORDER BY since, agent, key")]
            self._rows, self._agents = rows, agents

    def rows(self, now: float) -> List[dict]:
        """Every parked item, oldest first, each with when its agent last reported. From memory unless a report came."""
        self._load()
        agents = self._agents or {}
        heard = {a: v.get("reported_at", 0.0) for a, v in agents.items()}
        # Not shown: a row a day past its time, and every row of an agent silent for a day (one that was removed).
        return [{**r, "reported_at": heard.get(r["agent"], 0.0)} for r in self._rows or []
                if (r["until"] is None or r["until"] >= now - PRUNE_AFTER) and heard.get(r["agent"], 0.0) >= now - PRUNE_AFTER]

    def reporters(self) -> Dict[str, dict]:
        """The agents that have ever reported: {name: {seq, reported_at}}."""
        self._load()
        return dict(self._agents or {})

    def forget(self, agent: str) -> None:
        """An agent that was removed: its rows and its place among the reporters."""
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM parked WHERE agent = ?", (agent,))
            c.execute("DELETE FROM reporters WHERE agent = ?", (agent,))
            self._rows = self._agents = None


_stores: Dict[str, Store] = {}


def store(env: Optional[Mapping[str, str]] = None) -> Store:
    """The one store of this Logos (beside its other state, ~/.config/logos)."""
    import os
    from gateway import alert_text
    folder = alert_text._config_dir(env if env is not None else os.environ)
    got = _stores.get(str(folder))
    if got is None:
        got = _stores[str(folder)] = Store(folder)
    return got


# ── the path ───────────────────────────────────────────────────────────────�

_recent: Dict[str, List[float]] = {}          # agent -> when it reported lately (in memory)
_defined: Dict[str, Any] = {"at": 0.0, "names": frozenset()}
DEFINED_SECONDS = 60.0


def too_many(agent: str, now: float) -> bool:
    seen = [t for t in _recent.get(agent, []) if now - t < 60]
    if len(seen) >= PER_MINUTE:
        _recent[agent] = seen
        return True
    seen.append(now)
    _recent[agent] = seen
    return False


def is_defined(runtime: Any, agent: str, now: float) -> bool:
    """Is this an agent of this Logos? The list is read at most once a minute (and once more for a name not in it:
    an agent made a moment ago)."""
    if now - _defined["at"] >= DEFINED_SECONDS or agent not in _defined["names"]:
        if now - _defined["at"] >= 1.0 or not _defined["names"]:
            _defined.update(at=now, names=frozenset(runtime.defined()))
    return agent in _defined["names"]


async def handle(request: Any) -> Any:
    import asyncio
    from aiohttp import web
    from gateway import agent_chat
    if (request.content_length or 0) > MAX_BODY:
        return web.json_response({"error": "too_large"}, status=413)
    try:
        raw = await request.content.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            return web.json_response({"error": "too_large"}, status=413)
        body = json.loads(raw)
        agent, token, seq = str(body["agent"]), str(body["token"]), body["seq"]
        if isinstance(seq, bool) or not isinstance(seq, int) or seq <= 0:
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        return web.json_response({"error": "bad_request"}, status=400)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    env = getattr(runtime, "env", None)
    if not _AGENT.fullmatch(agent) or not valid(agent, token, env):
        return web.json_response({"error": "forbidden"}, status=403)
    now = time.time()
    if too_many(agent, now):
        return web.json_response({"error": "slow_down"}, status=429)
    if runtime is None or not await asyncio.to_thread(is_defined, runtime, agent, now):
        return web.json_response({"error": "forbidden"}, status=403)
    try:
        items = clean(body.get("items"), now)
    except Refused as e:
        logger.info("parked work: a report of %s was refused (%s)", agent, e)
        return web.json_response({"error": "bad_items"}, status=400)
    if getattr(runtime, "env", None) is None:
        return web.json_response({"error": "not_here"}, status=503)
    kept = await asyncio.to_thread(store(runtime.env).accept, agent, seq, items, now)
    return web.json_response({"ok": True, "kept": len(items) if kept == "kept" else 0, "old": kept == "old"})


def register(app: Any) -> None:
    app.router.add_post(PATH, handle)
