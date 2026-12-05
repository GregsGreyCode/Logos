"""Skills an agent wanted and did not have (5 Dec): "skill wanted" requests, for its people to see.

An agent that is asked for something it has no tool and no skill for looks in the household's shared skills
library (gateway/skills_library.py). When nothing there fits either, it can now say so: the third tool of the
``logos-skills-library`` plugin, ``skills_library_want(what, why?)``, posts one short line of what it wanted to be
able to do. Its people read these under **Wanted** in Settings › Skills and set each aside (Dismiss) or close it
(Done, when a skill or a tool now covers it). Nothing else happens by itself: no skill is fetched, written or
bought. docs/skills.md.

What is kept, in ``~/.config/logos/skills-wanted.json`` (owner-only, beside the library)::

    {"wanted": {id: {"agent", "what", "why", "first_at", "last_at", "count", "state", "state_by", "state_at",
                     "household", "again"}}}

* **Short, and nothing private.** ``what`` is one line of at most :data:`MAX_WHAT` characters, ``why`` at most
  :data:`MAX_WHY`. Both go through the privacy filter a shared skill goes through (names from the household's
  private list, contact details, addresses, account numbers, dates of birth, passwords); a line it stops is not
  kept, and the agent is told to say it without the detail.
* **One per need.** The same agent asking for nearly the same thing (the same words but for small ones, or most of
  them: :func:`same`) within :data:`MERGE_DAYS` days of the last time is counted on the request it already made,
  not written again.
* **Set aside stays set aside.** A dismissed request stays hidden; the same need asked again within
  :data:`KEEP_DAYS` days is counted there and the agent is told its people have seen it. One marked done that is
  asked for again is opened again, marked "asked again": it evidently was not done.
* **Bounded.** At most :data:`MAX_OPEN_AGENT` open requests an agent, :data:`NEW_A_DAY` new ones a day, and
  :data:`MAX_OPEN` open in all; settled ones are dropped after :data:`KEEP_DAYS` days.

Who sees them: an agent's own people, in full; whoever manages Logos or a household admin (``agents_all``, as for
the agents' skill names) the one line, never the ``why``. Who settles one: the agent's own people, or an admin
with ``skills_wanted`` for the agent's household. The permission "Take from the household's library" at No access
(Settings › Permissions) refuses this tool too, as it does search and take.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from gateway.auth import rbac

logger = logging.getLogger(__name__)

FILE = "skills-wanted.json"                      # in ~/.config/logos
MAX_WHAT = 160
MAX_WHY = 400
MIN_WHAT = 8
MERGE_DAYS = 7
KEEP_DAYS = 30
MAX_OPEN = 200
MAX_OPEN_AGENT = 20
NEW_A_DAY = 5
SAME_SHARE = 0.6                                 # of the words two lines have between them
OPEN, DISMISSED, DONE = "open", "dismissed", "done"
_ID = re.compile(r"[a-f0-9]{8,16}")
_DAY = 86400.0

# Words that say nothing about the need.
_SMALL = {
    "the", "and", "for", "with", "from", "into", "onto", "that", "this", "these", "those", "its", "their", "his", "her",
    "your", "our", "can", "could", "able", "way", "ways", "how", "want", "wants", "wanted", "need", "needs", "needed",
    "skill", "skills", "tool", "tools", "something", "some", "any", "are", "was", "were", "has", "have", "had", "not",
    "you", "they", "them", "when", "what", "which", "who", "about", "does", "did", "get", "let", "lets", "being",
    "une", "des", "les", "pour", "avec", "dans", "sur", "que", "qui", "pouvoir", "comment",
}


def path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config")
    return Path(base) / "logos" / FILE


def clean(text: Any, cap: int) -> str:
    """One line, no control characters, at most ``cap`` characters (cut at a word, with an ellipsis)."""
    t = " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())
    if len(t) <= cap:
        return t
    cut = t[:cap - 1]
    if " " in cut[cap // 2:]:
        cut = cut[:cut.rindex(" ")]
    return cut.rstrip(" ,;:.-") + "…"


def words(what: str) -> frozenset:
    """The words of a need that carry it: lower case, small words out, a plural's final s off."""
    out = set()
    for w in re.findall(r"[^\W_]+", str(what or "").lower()):
        if len(w) < 3 or w in _SMALL:
            continue
        out.add(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return frozenset(out)


def same(a: str, b: str) -> bool:
    """Whether two lines ask for nearly the same thing: the same carrying words, or at least :data:`SAME_SHARE` of
    all the words the two have between them."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return " ".join(str(a).lower().split()) == " ".join(str(b).lower().split())
    return wa == wb or len(wa & wb) / len(wa | wb) >= SAME_SHARE


class Store:
    """The wanted requests, in one owner-only JSON file (see the module's words)."""

    def __init__(self, file: Path):
        self.file = Path(file)
        self._lock = threading.Lock()

    def _load(self) -> Dict[str, dict]:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        w = d.get("wanted") if isinstance(d, dict) else None
        return {k: v for k, v in w.items() if isinstance(v, dict)} if isinstance(w, dict) else {}

    def _save(self, wanted: Mapping[str, dict]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"wanted": wanted}, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, self.file)
        os.chmod(self.file, 0o600)

    @staticmethod
    def _pruned(wanted: Dict[str, dict], now: float) -> Dict[str, dict]:
        """Without the settled ones nobody asked for again in :data:`KEEP_DAYS` days."""
        return {k: e for k, e in wanted.items()
                if e.get("state", OPEN) == OPEN
                or now - max(float(e.get("state_at") or 0), float(e.get("last_at") or 0)) < KEEP_DAYS * _DAY}

    def want(self, agent: str, what: str, why: str = "", household: Optional[str] = None, now: float = 0.0,
             store: str = "") -> dict:
        """Note that ``agent`` wanted ``what``. -> ``{"result", "entry"}``; result: ``new``, ``again`` (counted on the
        request it already made), ``reopened`` (it was marked done), ``set_aside`` (its people dismissed it),
        ``too_many`` (this agent's open requests, or its new ones today), ``full``. Texts are cleaned and cut here.
        ``store``: the slug of a skill in the skill store it asked for (gateway/skills_store.py); the same slug is
        the same request, whatever the words."""
        now = now or time.time()
        what, why = clean(what, MAX_WHAT), clean(why, MAX_WHY)
        with self._lock:
            wanted = self._pruned(self._load(), now)
            mine = [(k, e) for k, e in wanted.items() if e.get("agent") == agent]
            hit = None
            for k, e in sorted(mine, key=lambda x: -float(x[1].get("last_at") or 0)):
                state = e.get("state", OPEN)
                recent = now - float(e.get("last_at") or 0) < (MERGE_DAYS if state == OPEN else KEEP_DAYS) * _DAY
                if recent and (e.get("store") == store if store or e.get("store") else same(what, e.get("what", ""))):
                    hit = (k, e)
                    break
            if hit:
                k, e = hit
                state = e.get("state", OPEN)
                e["count"] = int(e.get("count") or 1) + 1
                e["last_at"] = now
                if why and state != DISMISSED:
                    e["why"] = why
                result = "again"
                if state == DISMISSED:
                    result = "set_aside"
                elif state == DONE:
                    e.update(state=OPEN, again=True)
                    e.pop("state_by", None)
                    e.pop("state_at", None)
                    result = "reopened"
                self._save(wanted)
                return {"result": result, "entry": {"id": k, **e}}
            open_mine = [e for _, e in mine if e.get("state", OPEN) == OPEN]
            today = [e for _, e in mine if now - float(e.get("first_at") or 0) < _DAY]
            if len(open_mine) >= MAX_OPEN_AGENT or len(today) >= NEW_A_DAY:
                return {"result": "too_many", "entry": None}
            if len([e for e in wanted.values() if e.get("state", OPEN) == OPEN]) >= MAX_OPEN:
                return {"result": "full", "entry": None}
            k = secrets.token_hex(5)
            e = {"agent": agent, "what": what, "why": why, "first_at": now, "last_at": now, "count": 1, "state": OPEN}
            if household is not None:
                e["household"] = household
            if store:
                e["store"] = store
            wanted[k] = e
            self._save(wanted)
            return {"result": "new", "entry": {"id": k, **e}}

    def entries(self, state: str = OPEN) -> List[dict]:
        """The requests in ``state``, the one asked for last first."""
        out = [{"id": k, **e} for k, e in self._load().items() if e.get("state", OPEN) == state]
        return sorted(out, key=lambda e: -float(e.get("last_at") or 0))

    def get(self, wid: str) -> Optional[dict]:
        e = self._load().get(wid)
        return {"id": wid, **e} if e else None

    def settle(self, wid: str, state: str, by: str, now: float = 0.0) -> Optional[dict]:
        """Dismiss an open request or mark it done. None when there is none open with that id."""
        if state not in (DISMISSED, DONE):
            raise ValueError("state")
        now = now or time.time()
        with self._lock:
            wanted = self._pruned(self._load(), now)
            e = wanted.get(wid)
            if not e or e.get("state", OPEN) != OPEN:
                return None
            e.update(state=state, state_by=by, state_at=now)
            e.pop("again", None)
            self._save(wanted)
            return {"id": wid, **e}

    def settle_store(self, slug: str, by: str, mine: Any, now: float = 0.0) -> int:
        """Mark done every open request for this store skill by an agent ``mine(agent)`` lets through (it was added
        to their household's library). Returns how many."""
        now = now or time.time()
        with self._lock:
            wanted = self._pruned(self._load(), now)
            n = 0
            for e in wanted.values():
                if e.get("store") == slug and e.get("state", OPEN) == OPEN and mine(e.get("agent") or ""):
                    e.update(state=DONE, state_by=by, state_at=now)
                    e.pop("again", None)
                    n += 1
            if n:
                self._save(wanted)
            return n


# ── what the agent is told ───────────────────────────────────────────────────────────────────

TELL = {
    "new": "Noted for your people: they see it under Wanted in Settings › Skills. Nothing more happens by itself, so "
           "tell your person plainly that you cannot do this yet. Do not ask for it again.",
    "again": "You asked for this before; it is counted once more on the same request. Your people see it under Wanted "
             "in Settings › Skills. Tell your person plainly that you cannot do this yet.",
    "reopened": "Your people had marked this done, and it is open again for them to look at. Search the library once "
                "more first (skills_library_search): the skill may be there under other words.",
    "set_aside": "Your people have seen this request and set it aside. Do not ask for it again; tell your person "
                 "plainly that you cannot do this.",
    "too_many": "You have asked for enough for now; your people need to look at what is there first (Settings › "
                "Skills, Wanted). Nothing was added.",
    "full": "The list of wanted skills is full until someone looks at it (Settings › Skills, Wanted). Nothing was added.",
}
TOO_SHORT = "Say in one short line what you wanted to be able to do, e.g. the kind of task, not the person or the details."
PRIVATE = ("Not kept: the line has {rule} in it. Say what you wanted to be able to do in general words, with no names, "
           "numbers, addresses or other personal details, and ask once more.")
NO_FILTER = "The privacy check could not run just now, so nothing was kept. Try again later."


def private_rule(text: str, check: Any) -> str:
    """What stops a line from being kept (the rule's words), or ""; the checks a shared skill's line goes through."""
    from gateway import skills_library as sl
    from gateway.web_service import Refused
    if not text:
        return ""
    if sl.DOB.search(text):
        return "a date of birth"
    extra = sl.skill_rule(text)
    if extra:
        return extra
    try:
        check.check(text)
    except Refused as e:
        m = re.search(r"contains (.+?)[,.]", str(e))
        return m.group(1) if m else str(e).split(".")[0]
    return ""


_stores: Dict[str, Store] = {}


def _store(request: Any) -> Store:
    """The store beside this install's library (``app["skills_wanted"]`` when a test gave one)."""
    given = request.app.get("skills_wanted")
    if given is not None:
        return given
    from gateway import skills_library as sl
    file = path(getattr(sl._runtime(request), "env", None))
    return _stores.setdefault(str(file), Store(file))


async def agent_wants(request: Any, runtime: Any, agent: str, body: Mapping[str, Any], scope: Any) -> Any:
    """The ``want`` action of the agents' one path (gateway/skills_library.py ``handle_agent``, which has already
    checked the agent's token, that it uses the library, and Settings › Permissions)."""
    import asyncio
    from aiohttp import web
    from gateway import skills_library as sl
    what, why = clean(body.get("what"), MAX_WHAT), clean(body.get("why"), MAX_WHY)
    if len(what) < MIN_WHAT or not words(what):
        return web.json_response({"error": "too_short", "tell": TOO_SHORT}, status=400)
    try:
        check = await asyncio.to_thread(sl.privacy_filter, runtime)
    except Exception as e:
        logger.warning("skills wanted: the privacy check could not start (%s)", type(e).__name__)
        return web.json_response({"error": "no_filter", "tell": NO_FILTER}, status=503)
    rule = private_rule(what, check) or private_rule(why, check)
    if rule:
        logger.info("skills wanted: a request by agent %s was not kept (the privacy check)", agent)
        return web.json_response({"error": "private", "tell": PRIVATE.format(rule=rule)}, status=422)
    home = (scope.where.agent(agent) or "") if scope.walls else None
    got = await asyncio.to_thread(_store(request).want, agent, what, why, home)
    logger.info("skills wanted: agent %s: %s", agent, got["result"])           # never the words
    out = {"result": got["result"], "tell": TELL[got["result"]]}
    if got["entry"]:
        out["times"] = int(got["entry"].get("count") or 1)
    return web.json_response(out, status=429 if got["result"] in ("too_many", "full") else 200)


# ── the dashboard ────────────────────────────────────────────────────────────────────────────

def _may_settle(user: Mapping[str, Any], a: Mapping[str, Any]) -> bool:
    return bool(a.get("yours")) or rbac.is_admin(user, "skills_wanted", household=a.get("household"))


async def handle_list(request: Any) -> Any:
    """GET /api/v2/skills/wanted: ``{wanted: [...]}``, the open requests of the agents this person sees listed
    (``?brief=1``: ``{open: n}``). ``why`` only for the agent's own people."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api as d
    from gateway import skills_library as sl
    user = d._user(request)
    agents = await sl._agents(request, user)
    rows = [e for e in await asyncio.to_thread(_store(request).entries) if e.get("agent") in agents]
    if request.query.get("brief") == "1":
        return web.json_response({"open": len(rows)})
    return web.json_response({"wanted": [
        {"id": e["id"], "agent": e["agent"], "agent_name": agents[e["agent"]]["display_name"], "what": e.get("what", ""),
         "why": e.get("why", "") if agents[e["agent"]]["yours"] else "",
         "first_at": e.get("first_at", 0), "last_at": e.get("last_at", 0), "count": int(e.get("count") or 1),
         "again": bool(e.get("again")), "may_settle": _may_settle(user, agents[e["agent"]]),
         **({"store": e["store"]} if e.get("store") else {})} for e in rows]})


async def handle_settle(request: Any) -> Any:
    """POST /api/v2/skills/wanted/{id}/dismiss or /done: the agent's own people, or an admin with ``skills_wanted``
    for the agent's household."""
    import asyncio
    from aiohttp import web
    from gateway import dashboard_api as d
    from gateway import skills_library as sl
    wid, how = request.match_info["id"], request.match_info["how"]
    state = {"dismiss": DISMISSED, "done": DONE}.get(how)
    user = d._user(request)
    store = _store(request)
    got = await asyncio.to_thread(store.get, wid) if _ID.fullmatch(wid) and state else None
    agents = await sl._agents(request, user)
    if not got or got.get("state", OPEN) != OPEN or got.get("agent") not in agents:
        return sl._no(404, "not_found")
    if not _may_settle(user, agents[got["agent"]]):
        return sl._no(403, "forbidden", "Only the agent’s own people, your household’s admin, or whoever manages Logos, can do that.")
    if await asyncio.to_thread(store.settle, wid, state, user["username"]) is None:
        return sl._no(404, "not_found")
    await asyncio.to_thread(sl._audit, user, "skill_wanted_" + state, id=wid, agent=got["agent"])
    return web.json_response({"ok": True})


async def store_added(request: Any, slug: str, home: Optional[str], by: str) -> int:
    """A store skill went into a household's library (``home``; None with no households at all): the open requests
    for it by that household's agents are done. Never raises; returns how many."""
    import asyncio
    from gateway import skills_library as sl
    try:
        scope = await sl._scope(request)
        mine = (lambda agent: (scope.where.agent(agent) or "") == (home or "")) if scope.walls else (lambda agent: True)
        return await asyncio.to_thread(_store(request).settle_store, slug, by, mine)
    except Exception as e:
        logger.warning("skills wanted: requests for a store skill were not closed (%s)", type(e).__name__)
        return 0


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/skills/wanted", handle_list)
    app.router.add_post("/api/v2/skills/wanted/{id}/{how:dismiss|done}", require_csrf(handle_settle))
