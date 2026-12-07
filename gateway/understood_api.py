"""What Logos understands by itself, on the Routines page, and the household's own wordings (7 Dec).

The model is gateway/understood.py (the catalogue, the wordings, their checks). This is its door and the places a
wording is used:

    GET    /api/v2/understood                    the kinds (examples, where, sentences), this household's wordings,
                                                 its quick commands (fast_home.Library.commands), what was heard
                                                 and not understood, the phrases left to the agent, can_edit
    POST   /api/v2/understood/check              {means, say} -> {problem}: as Save would answer, changing nothing
    POST   /api/v2/understood/wordings           {means, say} -> the page again, with the new one's id
    DELETE /api/v2/understood/wordings/{id}      -> the page again

Who: anyone in the household, as the quick commands' routes (fast_home_api._mine); someone who manages several
households picks one with ``?household=<id>``, as Settings › Household words (household_words_api.household_for).
Every change is audited like the quick commands' (``wording_added``, ``wording_removed``), never with the words.

**The rewrite** (:func:`at_entry`): once at each way in, before any matcher: the chat's ``op: try``
(fast_home_api.handle_agent, before the timers), the speaker (voice_converse.handle_converse, on the words without
the wake word, so every branch after it sees the same words), and the end-of-speech mirror
(voice_complete.whole, whose words FastHome.whole then gets). Not while a question waits for its answer there (a
timer's "which one?", "Which list?", "Which room?", "Want me to remember …?"): the words are then that answer.
Logged: only the wording's id.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, List, Mapping, Optional, Tuple

from gateway import understood as u

logger = logging.getLogger(__name__)

PATH = "/api/v2/understood"


# ── where a wording is used ──────────────────────────────────────────────────────────────────

def waiting(app: Any, agent: str, context: str, offer_context: str = "") -> bool:
    """A question waits for its answer in ``context`` (a timer's "which one?", "Which list?", "Which room?") or, for
    this agent, in ``offer_context`` ("Want me to remember …?")."""
    timers = app.get("timers")
    if timers is not None:
        from gateway import timers_api
        p = getattr(timers, "pending", {}).get(context)
        if p is not None and timers.clock() - p.at <= timers_api.FOLLOW_S:
            return True
    fast = app.get("fast_home")
    if fast is not None:
        from gateway import fast_home_api, quick_lists
        now = fast.clock()
        q = fast.lists.asks.get(context)
        if q is not None and now - q.at <= quick_lists.ASK_S:
            return True
        s = fast.scene_asks.get(context)
        if s is not None and now - s.at <= fast_home_api.ASK_S:
            return True
        o = fast.offers.get((agent, offer_context or context))
        if o is not None and now - o.at < fast_home_api.OFFER_S:
            return True
    return False


def household_of_agent(app: Any, definition: Mapping[str, Any]) -> Optional[str]:
    fast = app.get("fast_home")
    try:
        if fast is not None:
            return fast.household(definition)
        from gateway import fast_home_api, routines_api
        return fast_home_api.household_of(routines_api._env(app), definition)
    except Exception:
        return None


def rewritten(app: Any, agent: str, definition: Optional[Mapping[str, Any]], text: str, context: str = "",
              offer_context: str = "") -> str:
    """Blocking. ``text``, or the meaning of the household wording it is (``definition``: the agent's, None to read
    it). Never raises."""
    try:
        if not str(text or "").strip():
            return text
        if definition is None:
            definition = app["fast_home"].definition(agent)
        hid = household_of_agent(app, definition)
        if not hid:
            return text
        from gateway import routines_api
        rows = u.Wordings(routines_api._env(app), hid).all()
        if not rows or (context and waiting(app, agent, context, offer_context)):
            return text
        got = u.rewrite(text, rows)
        if got is None:
            return text
        logger.info("understood: wording %s used by %s", got[1], agent)
        return got[0]
    except Exception as e:                       # never in the way: the words go on as they were
        logger.info("understood: no rewrite (%s)", type(e).__name__)
        return text


async def at_entry(app: Any, agent: str, definition: Optional[Mapping[str, Any]], text: str, context: str = "",
                   offer_context: str = "") -> str:
    return await asyncio.to_thread(rewritten, app, agent, definition, text, context, offer_context)


# ── the page ─────────────────────────────────────────────────────────────────────────────────

def _resolve(app: Any, user: Mapping[str, Any], asked: str) -> Tuple[str, bool, List[Dict[str, str]]]:
    """Blocking: (the household, whether it has Home Assistant, the households this person may switch to)."""
    from gateway import fast_home_api, households as hh, household_words_api as hwa
    from gateway.households_api import agents_of
    fast = app["fast_home"]
    rt = fast_home_api._runtime(app)
    home: Optional[Dict[str, Any]] = None
    try:
        home = hwa.household_for(app, user, asked)
    except hwa.NoHousehold:
        if asked:
            raise
    except Exception:
        if asked:
            raise hwa.NoHousehold("That household could not be found just now.")
    if asked:
        hid = (home or {}).get("id") or hh.FIRST
    else:
        hid = fast_home_api.person_household(rt, fast.env, str(user.get("username") or ""))[0]
        if not hid and home and home.get("id"):
            hid = home["id"]                     # whoever manages Logos, in no household: the first
        if not hid:
            raise hwa.NoHousehold("You are not in a household.")
    try:
        house = hh.addon_on(fast.env, agents_of(rt), hid, "house")
    except Exception:
        house = False
    return hid, house, list((home or {}).get("choices") or [])


async def _mine(request: Any) -> Tuple[Any, str, Dict[str, str], bool, List[Dict[str, str]]]:
    from aiohttp import web
    from gateway import fast_home_api, household_words_api as hwa
    user = fast_home_api._signed_in(request)
    asked = str(request.query.get("household") or "")[:24]
    try:
        hid, house, choices = await asyncio.to_thread(_resolve, request.app, user, asked)
    except hwa.NoHousehold as e:
        raise web.HTTPForbidden(text=json.dumps({"error": "no_household", "message": str(e)}),
                                content_type="application/json")
    return request.app["fast_home"], hid, user, house, choices


def _lists(fast: Any, hid: str, rt: Any) -> List[str]:
    """The household's list names, from its house agent (for the {list} sample); [] when they cannot be read."""
    try:
        from gateway import quick_lists
        agent = fast.house_agent(hid, rt)
        if agent is None or not quick_lists.uses_lists(fast.definition(agent)):
            return []
        got = fast.call(agent, "list_items", {"shared": True})
        return [str(l.get("list") or "") for l in got.get("lists") or [] if isinstance(l, dict)]
    except Exception:
        return []


def _routines(app: Any, hid: str, rt: Any) -> Dict[str, str]:
    """Every spoken routine phrase of the household's agents (its key -> the routine's name)."""
    from gateway import fast_home_api, routines as ro, routines_api
    from gateway.households_api import agents_of
    out: Dict[str, str] = {}
    env = routines_api._env(app)
    first = getattr(rt, "_first_household_owners", None) or (lambda: ())
    try:
        agents = agents_of(rt)
    except Exception:
        return out
    for name, d in sorted(agents.items()):
        try:
            if not routines_api.uses(d) or fast_home_api.household_of(env, d, first) != hid:
                continue
            for a in routines_api.store(app, name).all():
                if a["trigger"].get("kind") == "phrase":
                    for p in a["trigger"].get("phrases") or []:
                        out.setdefault(ro.key_of(p), a["name"])
        except Exception:
            continue
    return out


def check_context(app: Any, fast: Any, hid: str, house: bool) -> u.Context:
    """Blocking: everything a wording is checked against, for this household (the house asked when it has one)."""
    from gateway import fast_home_api
    rt = fast_home_api._runtime(app)
    cat = fast.house_catalogue(hid, rt) if house else None
    return u.context(cat, _lists(fast, hid, rt) if house else [], fast.library(hid), _routines(app, hid, rt),
                     u.Wordings(fast.env, hid).all())


def view(fast: Any, hid: str, house: bool, choices: List[Dict[str, str]]) -> Dict[str, Any]:
    """Blocking: what the page shows."""
    lib = fast.library(hid)
    # 7 Dec: what the speaker heard and did not understand, and the phrases left to the agent (undone twice), shown
    # at the end of Ready-made (Settings › Quick commands had them).
    return {"household": hid, "households": choices, "can_edit": True, "house": house,
            "kinds": u.catalogue_view(), "blanks": u.blanks_view(), "max": u.MAX_WORDINGS,
            "wordings": [u.wording_view(w) for w in u.Wordings(fast.env, hid).all()],
            "commands": lib.commands() if house else [],
            "heard": lib.heard_list() if house else [],
            "blocked": [p for p in lib.listing() if p["source"] == "blocked"] if house else []}


async def _body(request: Any) -> Dict[str, Any]:
    from gateway import fast_home_api
    return await fast_home_api._body(request)


def _refused(message: str, status: int = 409) -> Any:
    from aiohttp import web
    return web.json_response({"error": "refused", "message": message}, status=status)


def _audit(user: Mapping[str, str], action: str, hid: str) -> None:
    from gateway import fast_home_api
    fast_home_api._audit(user, action, hid)


async def handle_get(request: Any) -> Any:
    from aiohttp import web
    fast, hid, _, house, choices = await _mine(request)
    return web.json_response(await asyncio.to_thread(view, fast, hid, house, choices))


async def handle_check(request: Any) -> Any:
    from aiohttp import web
    fast, hid, _, house, _choices = await _mine(request)
    body = await _body(request)
    say, means = body.get("say"), body.get("means")
    if not isinstance(say, str) or not isinstance(means, str):
        return web.json_response({"error": "bad_request"}, status=400)

    def check() -> str:
        return u.problem(say, means, check_context(request.app, fast, hid, house))
    return web.json_response({"problem": await asyncio.to_thread(check)})


async def handle_add(request: Any) -> Any:
    from aiohttp import web
    fast, hid, user, house, choices = await _mine(request)
    body = await _body(request)
    say, means = body.get("say"), body.get("means")
    if not isinstance(say, str) or not isinstance(means, str):
        return web.json_response({"error": "bad_request"}, status=400)

    def add() -> Dict[str, Any]:
        ctx = check_context(request.app, fast, hid, house)
        return u.Wordings(fast.env, hid).add(say, means, str(user.get("username") or ""), ctx)
    try:
        new = await asyncio.to_thread(add)
    except u.Refused as e:
        return _refused(str(e))
    _audit(user, "wording_added", hid)
    return web.json_response({**(await asyncio.to_thread(view, fast, hid, house, choices)), "id": new["id"]})


async def handle_remove(request: Any) -> Any:
    from aiohttp import web
    fast, hid, user, house, choices = await _mine(request)
    wid = request.match_info["id"]
    if not await asyncio.to_thread(u.Wordings(fast.env, hid).remove, wid):
        return _refused("That wording is no longer there.", 404)
    _audit(user, "wording_removed", hid)
    return web.json_response(await asyncio.to_thread(view, fast, hid, house, choices))


def register(app: Any) -> None:
    """Called by fast_home_api.register, beside the quick commands' routes."""
    from gateway.auth.middleware import require_csrf
    app.router.add_get(PATH, handle_get)
    app.router.add_post(PATH + "/check", require_csrf(handle_check))
    app.router.add_post(PATH + "/wordings", require_csrf(handle_add))
    app.router.add_delete(PATH + "/wordings/{id}", require_csrf(handle_remove))
