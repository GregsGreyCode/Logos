"""Private requests at the speaker go to the person's own chat with Home (4 Dec, approved by the household admin).

Home's (the household agent's) speaker exchanges are posted in the household's shared room by its
logos-speaker-chat plugin (infra/agent-plugins/logos-speaker-chat). A turn that was private to the person asking is
posted in that person's own chat with Home instead. Which turns: gateway/speaker_privacy.py (``Watch.personal``: the
tools the agent called, never the words), and only when the voice was recognised for certain (``Watch.who``).

Each person has a switch, Settings › Speaker › "Private requests go to my chat with Home" (the ``speaker_private``
pref, "on" or "off"; **on** unless they switch it off). Their own chat with Home is a direct, encrypted Matrix room
between them and Home:

- **found**: a room Home is in with that person and no one else (they may have started one from the chat), or the
  one Logos made before (kept in ``~/.logos/speaker-private-rooms.json``: agent → person → room id and state);
- **else made**, by Home's own account (``matrix_host.direct_room``, as a person's agent's room is made), with the
  person invited. They join it from the Chats list or from Settings › Speaker. Until they have joined, their private
  requests still go to the shared room (a message they cannot read yet is no better), and the Speaker page says so.

The plugin asks as it posts (``op: speaker_held`` on the fast-home path, gateway/fast_home_api.py), and gets
``{held, room}``: ``room`` is the person's own chat when the turn goes there, else "" (the shared room). The answer is
from what is known already (the turn's watch, the switch, the room's state checked at most every ``FRESH_S``), within
the plugin's 3 s; a room still to be made or joined is seen to in the background.

Nothing here reads or keeps what was said; the room ids stay on this machine.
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
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

FILE = "speaker-private-rooms.json"
PREF = "speaker_private"            # dashboard_api.PREFS: "on" | "off"; not set = on
JOINED, INVITED, NONE = "joined", "invited", "none"
FRESH_S = 600.0                     # a room's state is asked again after this
ASK_S = 2.0                         # at most this long while the plugin waits


def wanted(prefs: Mapping[str, Any]) -> bool:
    """The person's switch: on unless they switched it off."""
    return prefs.get(PREF) != "off"


def wanted_by(username: str) -> bool:
    from gateway import notify_prefs
    return wanted(notify_prefs.prefs_of_username(username))


def household(definition: Optional[Mapping[str, Any]]) -> bool:
    return (definition or {}).get("role") == "household"


def uses(definition: Optional[Mapping[str, Any]], username: str) -> bool:
    """Whether the person uses this household agent (agent_chat.may_use on its owners)."""
    owners = (definition or {}).get("owners")
    if owners is None:
        return True
    owners = [owners] if isinstance(owners, str) else owners
    return str(username or "").lower() in [str(o).lower() for o in owners or []]


class Matrix:
    """The few Matrix calls this needs, as the household agent (its own token, read once and kept)."""

    def __init__(self, runtime: Any) -> None:
        from gateway import matrix_host as mh
        self.rt = runtime
        self.mx = mh.MatrixHost(runtime)
        self._logins: Dict[str, Tuple[str, str]] = {}

    def login(self, agent: str) -> Tuple[str, str]:
        if agent not in self._logins:
            from gateway import matrix_host as mh
            uid, token = mh.agent_matrix_login(self.rt, agent)
            if not uid or not token:
                raise RuntimeError("the agent has no chat login")
            self._logins[agent] = (uid, token)
        return self._logins[agent]

    def forget(self, agent: str) -> None:
        self._logins.pop(agent, None)

    def person(self, username: str) -> str:
        return self.mx.user_id(username)

    def call(self, agent: str, path: str) -> dict:
        _, token = self.login(agent)
        got = self.mx._call(path, token=token)
        if got.get("errcode") == "M_UNKNOWN_TOKEN":
            self.forget(agent)
        return got

    def members(self, agent: str, room: str) -> Optional[Dict[str, str]]:
        """``{user id: membership}`` of the room (join, invite, leave…), or None when Home is not in it."""
        got = self.call(agent, f"/_matrix/client/v3/rooms/{urllib.parse.quote(room)}/members")
        if got.get("errcode") or not isinstance(got.get("chunk"), list):
            return None
        return {str(e.get("state_key")): str((e.get("content") or {}).get("membership") or "")
                for e in got["chunk"] if e.get("type") == "m.room.member"}

    def joined_rooms(self, agent: str) -> list:
        got = self.call(agent, "/_matrix/client/v3/joined_rooms")
        return [str(r) for r in got.get("joined_rooms") or []]

    def make(self, agent: str, person: str) -> str:
        uid, token = self.login(agent)
        return self.mx.direct_room(token, uid, person)


class Rooms:
    """Each person's own chat with each household agent: kept in ``path``, found, made and checked here."""

    def __init__(self, path: Path, matrix: Callable[[], Any], clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self.matrix = matrix                 # () -> Matrix (made when first needed: it needs the runtime)
        self.clock = clock
        self.lock = threading.Lock()
        self._busy: set = set()

    # ── the file ──

    def _read(self) -> Dict[str, Dict[str, dict]]:
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, data: Mapping[str, Any]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def get(self, agent: str, username: str) -> dict:
        entry = (self._read().get(agent) or {}).get(username.lower())
        return dict(entry) if isinstance(entry, dict) and entry.get("room") else {}

    def _set(self, agent: str, username: str, entry: Optional[dict]) -> None:
        with self.lock:
            data = self._read()
            people = data.setdefault(agent, {})
            if entry:
                people[username.lower()] = entry
            else:
                people.pop(username.lower(), None)
            self._write(data)

    # ── what the plugin is told ──

    def ready(self, agent: str, username: str) -> str:
        """The person's own chat with the agent if they have joined it, else "". Blocking (asks Matrix when the kept
        state is older than FRESH_S or not joined yet)."""
        entry = self.get(agent, username)
        if entry and entry.get("state") == JOINED and self.clock() - float(entry.get("checked") or 0) < FRESH_S:
            return str(entry["room"])
        if not entry:
            return ""
        return str(entry["room"]) if self.check(agent, username, entry) == JOINED else ""

    def check(self, agent: str, username: str, entry: Optional[dict] = None) -> str:
        """Ask Matrix whether the kept room is still theirs: joined, invited, or none (forgotten). Blocking."""
        entry = entry or self.get(agent, username)
        if not entry:
            return NONE
        m = self.matrix()
        members = m.members(agent, str(entry["room"]))
        if members is None:                                  # Home left it, or it is gone
            self._set(agent, username, None)
            return NONE
        person = m.person(username)
        others = {u for u, s in members.items() if s in ("join", "invite") and u not in (person, m.login(agent)[0])}
        state = {"join": JOINED, "invite": INVITED}.get(members.get(person, ""), NONE)
        if state == NONE or others:                          # they left it, or it is not theirs alone any more
            self._set(agent, username, None)
            return NONE
        self._set(agent, username, {**entry, "state": state, "checked": self.clock()})
        return state

    def ensure(self, agent: str, username: str, shared_room: str = "") -> Tuple[str, str]:
        """Find or make the person's own chat with the agent: (room id, state). Blocking; one at a time per person."""
        key = (agent, username.lower())
        with self.lock:
            if key in self._busy:
                entry = self.get(agent, username)
                return str(entry.get("room") or ""), str(entry.get("state") or NONE)
            self._busy.add(key)
        try:
            state = self.check(agent, username)
            if state != NONE:
                entry = self.get(agent, username)
                return str(entry["room"]), state
            m = self.matrix()
            me, person = m.login(agent)[0], m.person(username)
            for room in m.joined_rooms(agent):               # one they started themselves, with Home alone
                if room == shared_room:
                    continue
                members = m.members(agent, room) or {}
                inside = {u for u, s in members.items() if s in ("join", "invite")}
                if inside == {me, person}:
                    st = JOINED if members.get(person) == "join" else INVITED
                    self._set(agent, username, {"room": room, "state": st, "checked": self.clock(), "made": False})
                    return room, st
            room = m.make(agent, person)
            self._set(agent, username, {"room": room, "state": INVITED, "checked": self.clock(), "made": True})
            logger.info("speaker private: made %s's own chat with %s (invited)", username, agent)
            return room, INVITED
        finally:
            with self.lock:
                self._busy.discard(key)


def _rooms(app: Any) -> Optional[Rooms]:
    rooms = app.get("speaker_rooms") if app is not None else None
    if rooms is None and app is not None:
        from gateway import agent_chat
        from gateway.local_config import get_logos_home
        made: Dict[str, Any] = {}

        def matrix() -> Matrix:
            if "m" not in made:
                rt = agent_chat.runtime_of(app.get("sandbox_backend"))
                if rt is None:
                    raise RuntimeError("no agent runtime")
                made["m"] = Matrix(rt)
            return made["m"]
        rooms = Rooms(Path(get_logos_home()) / FILE, matrix)
        app["speaker_rooms"] = rooms
    return rooms


def _later(app: Any, fn: Callable[[], Any]) -> None:
    """Run a blocking step in the background (never waited for, never raises)."""
    async def run() -> None:
        try:
            await asyncio.to_thread(fn)
        except Exception as e:
            logger.info("speaker private: not done just now (%s)", type(e).__name__)
    tasks = app.setdefault("speaker_private_tasks", set())
    task = asyncio.ensure_future(run())
    tasks.add(task)
    task.add_done_callback(tasks.discard)


async def route(app: Any, agent: str, session_id: str) -> str:
    """Where the plugin posts this speaker turn: the asking person's own chat with Home (its room id), or "" for the
    shared room as before. Never raises; answers within ASK_S."""
    from gateway import speaker_privacy
    watch = speaker_privacy.TURNS.get(agent, session_id)
    if watch is None or not watch.personal or not watch.who or not household(watch.definition):
        return ""
    who = str(watch.who)
    try:
        if not await asyncio.to_thread(wanted_by, who):
            return ""
        rooms = _rooms(app)
        room = await asyncio.wait_for(asyncio.to_thread(rooms.ready, agent, who), ASK_S)
    except Exception as e:
        logger.info("speaker private: shared room this time (%s)", type(e).__name__)
        room = ""
        rooms = app.get("speaker_rooms")
    if not room and rooms is not None:
        shared = str(((watch.definition or {}).get("matrix") or {}).get("home_room") or "")
        _later(app, lambda: rooms.ensure(agent, who, shared))      # made (or its invitation seen) for next time
        logger.info("speaker private: %s's own chat with %s is not joined yet: the shared room this time", who, agent)
    elif room:
        logger.info("speaker private: posted in %s's own chat with %s", who, agent)
    return room


# ── Settings › Speaker ───────────────────────────────────────────────────────────────────────

def _their_home(rt: Any, username: str) -> Tuple[str, Optional[dict]]:
    """The household agent this person uses (the first), with its definition; ("", None) when none."""
    from gateway.households_api import agents_of
    for name, a in sorted(agents_of(rt).items(), key=lambda x: (x[0] != "household", x[0])):
        if household(a) and uses(a, username):
            return name, a
    return "", None


async def handle_get(request: Any) -> Any:
    """GET /api/v2/speaker/private — your switch, your household agent, and your own chat with it:
    {on, available, agent, agent_name, state: joined|invited|none, room}."""
    from aiohttp import web
    from gateway import agent_chat, matrix_host as mh
    from gateway.dashboard_api import _user, prefs_of
    user = _user(request)
    if not user.get("id"):
        raise web.HTTPUnauthorized()
    prefs = await asyncio.to_thread(prefs_of, user["id"])
    out: Dict[str, Any] = {"on": wanted(prefs), "available": False, "agent": "", "agent_name": "", "state": NONE, "room": ""}
    rt = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if rt is None:
        return web.json_response(out)
    agent, definition = await asyncio.to_thread(_their_home, rt, user["username"])
    if not agent or not mh.uses_matrix(definition or {}):
        return web.json_response(out)
    out.update(available=True, agent=agent, agent_name=str((definition or {}).get("speaker_name")
                                                           or (definition or {}).get("display_name") or agent))
    rooms = _rooms(request.app)
    entry = rooms.get(agent, user["username"])
    if entry:
        try:
            state = await asyncio.wait_for(asyncio.to_thread(rooms.check, agent, user["username"], entry), 5)
        except Exception:
            state = str(entry.get("state") or NONE)
        entry = rooms.get(agent, user["username"])
        out.update(state=state, room=str(entry.get("room") or "") if state != NONE else "")
    return web.json_response(out)


async def handle_chat(request: Any) -> Any:
    """POST /api/v2/speaker/private/chat — find or make your own chat with your household agent (you are invited)."""
    from aiohttp import web
    from gateway import agent_chat, matrix_host as mh
    from gateway.dashboard_api import _user
    user = _user(request)
    if not user.get("id"):
        raise web.HTTPUnauthorized()
    rt = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    agent, definition = await asyncio.to_thread(_their_home, rt, user["username"]) if rt is not None else ("", None)
    if not agent or not mh.uses_matrix(definition or {}):
        return web.json_response({"error": "no_home", "message": "You have no household agent with a chat."}, status=409)
    shared = str(((definition or {}).get("matrix") or {}).get("home_room") or "")
    try:
        room, state = await asyncio.wait_for(asyncio.to_thread(_rooms(request.app).ensure, agent, user["username"], shared), 30)
    except Exception as e:
        logger.info("speaker private: the chat could not be made (%s)", type(e).__name__)
        return web.json_response({"error": "not_made", "message": "Your chat could not be made just now."}, status=502)
    return web.json_response({"room": room, "state": state})


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/speaker/private", handle_get)
    app.router.add_post("/api/v2/speaker/private/chat", require_csrf(handle_chat))
