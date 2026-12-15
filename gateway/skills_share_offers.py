"""Logos suggests sharing a skill (16 Dec 2026): "Gary has used its skill "bin-day" 5 times", in Notifications, with
**Share with the household** and **Not now**.

Plain code, no model: the agent is not involved and never learns of it. A skill is offered when it is the agent's own
(``skills_library.skills_of`` already leaves out hermes's own, hub and archived ones), it did not come from the library,
it is not shared yet, it has been loaded ``THRESHOLD`` times, its agent uses the library and belongs to someone, and
its offer was not dismissed. Only the name and the counts are used, never a skill's text.

* Reading an agent's skills starts a helper container, so it is done in the background, about every
  ``REFRESH_SECONDS`` per agent (``start``), and kept in memory. The feed reads that and never waits on a helper.
* Who sees an offer: whoever may use the agent, which is who may Share its skills (``skills_library._readable``).
* **Share with the household** opens the skill's own page, where the usual Share flow starts (the privacy check and
  the exact text). **Not now** is kept for good in ``skills-share-offers.json`` beside the library.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from gateway import skills_library as sl

logger = logging.getLogger(__name__)

THRESHOLD = 3                 # loads before a skill is offered
REFRESH_SECONDS = 30 * 60     # how often each agent's skills are looked at
FIRST_LOOK_SECONDS = 90       # after start-up, once the dashboard has settled
FILE = "skills-share-offers.json"      # in ~/.config/logos
KIND = "skill_share"
CACHE_KEY = "skill_share_cache"
STORE_KEY = "skill_share_offers"


def path(env: Optional[Mapping[str, str]] = None) -> Path:
    return sl.path(env).with_name(FILE)


class Dismissed:
    """The offers set aside, in one owner-only JSON file: ``{"dismissed": [{"agent", "skill", "by", "at"}],
    "offered": {"<agent>/<skill>": when first offered}}``."""

    def __init__(self, file: Path):
        self.file = Path(file)
        self._lock = threading.Lock()

    def _read(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return d if isinstance(d, dict) else {}

    def _load(self) -> List[dict]:
        rows = self._read().get("dismissed")
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []

    def _offered(self) -> Dict[str, float]:
        got = self._read().get("offered")
        return {str(k): float(v) for k, v in got.items() if isinstance(v, (int, float))} if isinstance(got, dict) else {}

    def _write(self, rows: List[dict], offered: Mapping[str, float]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"dismissed": rows, "offered": dict(offered)}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.file)
        os.chmod(self.file, 0o600)

    def keys(self) -> set:
        return {(str(r.get("agent")), str(r.get("skill"))) for r in self._load()}

    def since(self, agent: str, skills: Iterable[str], now: float) -> Dict[str, float]:
        """When each of this agent's offers was first made, kept so that a restart of the dashboard does not make an
        old offer look new. An offer that is no longer made is forgotten."""
        with self._lock:
            offered, want = self._offered(), {f"{agent}/{s}" for s in skills}
            mine = {k for k in offered if k.startswith(agent + "/")}
            if want != mine:
                for k in mine - want:
                    offered.pop(k)
                for k in want - mine:
                    offered[k] = int(now)
                self._write(self._load(), offered)
            return {s: offered[f"{agent}/{s}"] for s in skills}

    def dismiss(self, agent: str, skill: str, by: str, now: float = 0.0) -> bool:
        """Set the offer aside for good. False when it already was."""
        with self._lock:
            rows = self._load()
            if any(r.get("agent") == agent and r.get("skill") == skill for r in rows):
                return False
            rows.append({"agent": agent, "skill": skill, "by": by, "at": int(now or time.time())})
            self._write(rows, self._offered())
            return True


# ── the rule ─────────────────────────────────────────────────────────────────────────────────

def rule(rows: Optional[Iterable[Mapping[str, Any]]]) -> List[Dict[str, Any]]:
    """From one agent's own skills (``skills_of`` rows): those loaded often enough that did not come from the library,
    as ``{"name", "loads"}``. Whether one is shared or was dismissed is looked at when the feed is drawn."""
    return [{"name": str(r["name"]), "loads": int(r.get("loads") or 0)} for r in rows or []
            if r.get("name") and not r.get("library_id") and int(r.get("loads") or 0) >= THRESHOLD]


def offers_for(agent: Mapping[str, Any], rows: Optional[Iterable[Mapping[str, Any]]]) -> List[Dict[str, Any]]:
    """What ``rule`` offers for this agent definition: nothing when it does not use the library."""
    return rule(rows) if sl.uses_library(agent) else []


# ── the background look ──────────────────────────────────────────────────────────────────────

def cache(app: Any) -> Dict[str, dict]:
    """``{agent: {"at", "skills": {name: {"loads", "since"}}}}``, in memory."""
    return app.setdefault(CACHE_KEY, {})


def refresh_agent(app: Any, runtime: Any, name: str, agent: Mapping[str, Any], now: float = 0.0) -> None:
    """Look at one agent's skills now (blocks: it may start a helper). A failed read leaves what was known."""
    now = now or time.time()
    try:
        rows = sl.skills_of(runtime, name, now) if sl.uses_library(agent) else []
    except Exception as e:
        logger.info("skill offers: %s could not be read (%s)", name, type(e).__name__)
        return
    if rows is None:
        return
    got = offers_for(agent, rows)
    try:
        since = _dismissed(app, getattr(runtime, "env", None)).since(name, [o["name"] for o in got], now)
    except OSError:
        since = {}
    found = {o["name"]: {"loads": o["loads"], "since": since.get(o["name"]) or now} for o in got}
    cache(app)[name] = {"at": now, "skills": found}


def refresh(app: Any, now: float = 0.0, force: bool = False) -> int:
    """Look at each agent not looked at for ``REFRESH_SECONDS``. Blocks; run it off the request path. Returns how many."""
    from gateway import agent_chat
    from gateway import dashboard_api as d
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is None:
        return 0
    now = now or time.time()
    n = 0
    shown = agent_chat.sync_definitions(runtime, d.auth_db)
    for name in sorted(shown):
        if not force and now - (cache(app).get(name) or {}).get("at", 0) < REFRESH_SECONDS:
            continue
        try:
            agent = runtime.load(name)
        except Exception:
            continue
        refresh_agent(app, runtime, name, agent, now)
        n += 1
    for gone in set(cache(app)) - set(shown):
        cache(app).pop(gone, None)
    return n


async def start(app: Any) -> None:
    async def loop() -> None:
        await asyncio.sleep(FIRST_LOOK_SECONDS)
        while True:
            try:
                await asyncio.to_thread(refresh, app)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning("skill offers: the look failed (%s)", type(e).__name__)
            await asyncio.sleep(REFRESH_SECONDS / 4)           # each agent is due every REFRESH_SECONDS
    app["skill_share_watch"] = asyncio.create_task(loop())

    async def stop(_app: Any) -> None:
        _app["skill_share_watch"].cancel()
    app.on_cleanup.append(stop)


# ── the feed ─────────────────────────────────────────────────────────────────────────────────

def _dismissed(app: Any, env: Optional[Mapping[str, str]] = None) -> Dismissed:
    got = app.get(STORE_KEY)
    if got is None:
        got = Dismissed(path(env))
        app[STORE_KEY] = got
    return got


def _library(app: Any, env: Optional[Mapping[str, str]] = None) -> sl.Library:
    lib = app.get("skills_library")
    if lib is None:
        lib = sl.Library(sl.path(env))
        app["skills_library"] = lib
    return lib


def link_of(agent: str, name: str) -> str:
    return "#/skills/" + urllib.parse.quote(f"{agent}~{name}", safe="~") + "?share=1"


def notifications_for(app: Any, agents: Mapping[str, Mapping[str, Any]], env: Optional[Mapping[str, str]] = None) -> List[Dict[str, Any]]:
    """The offers for someone: ``agents`` is the agents they may use (``dashboard_api._visible_agents``), which are the
    ones whose skills they may Share. Reads only memory and two small files; never starts a helper."""
    mine = {n: a for n, a in agents.items() if n in cache(app)}
    if not mine:
        return []
    try:
        shared = {(e["from_agent"], e["skill"]) for e in _library(app, env).entries() if not e.get("store")}
        gone = _dismissed(app, env).keys()
    except Exception:
        return []
    out = []
    for name, a in mine.items():
        shown = str((a.get("definition") or {}).get("display_name") or name)
        for skill, o in sorted(cache(app)[name]["skills"].items()):
            if (name, skill) in shared or (name, skill) in gone:
                continue
            out.append({"id": f"skillshare:{name}:{skill}", "kind": KIND, "type": "update", "ts": o["since"], "agent": name,
                        "title": f"{shown} has used its skill “{skill}” {o['loads']} times",
                        "go": "Share with the household", "link": link_of(name, skill),
                        "dismiss": {"agent": name, "name": skill}})
    return out


# ── Not now ──────────────────────────────────────────────────────────────────────────────────

async def handle_dismiss(request: Any) -> Any:
    """POST /api/v2/skills/share-offers/dismiss {agent, name}: for good, for everyone who could see it. Whoever may Share
    that agent's skills; anyone else: 404."""
    from gateway import dashboard_api as d
    try:
        body = await request.json()
        agent, name = str(body["agent"]), str(body["name"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return sl._no(400, "bad_request")
    if not sl._AGENT.fullmatch(agent) or not sl.NAME.fullmatch(name) or not await sl._readable(request, agent):
        return sl._no(404, "not_found")
    from aiohttp import web
    user = d._user(request)
    runtime = sl._runtime(request)
    new = await asyncio.to_thread(_dismissed(request.app, getattr(runtime, "env", None)).dismiss, agent, name, user["username"])
    if new:
        await asyncio.to_thread(sl._audit, user, "skill_share_offer_dismissed", agent=agent, skill=name)
    return web.json_response({"ok": True})


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_post("/api/v2/skills/share-offers/dismiss", require_csrf(handle_dismiss))
