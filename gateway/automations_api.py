"""Automations, running (6 Dec): the phrase is heard, the timer starts at once, and its line is said when it ends.

What an automation is, and how it is checked and kept, is :mod:`gateway.automations` (pure). This runs them:

- **Started on the fast path, before the model.** A request that is exactly one of an agent's phrases is taken here,
  at the house speaker (gateway/voice_converse.py, :func:`at_speaker`) and in the agent's chat (its logos-fast-home
  plugin's ``op: try``, :func:`in_chat`), answered in a few fixed words, and never reaches the agent (which need not
  even be running). It comes after the timers and the speaker's own answers (the time, the volume, "stop"), which a
  phrase may not be, and **before the quick commands**: a phrase that is both a quick command and an automation
  starts the automation, and the page warns about it (:func:`warnings`).
- **The steps**, in order (:func:`_run`):
  ``timer`` starts one of Logos's own timers (gateway/timers_api.py ``Timers.start``: the same store, the Timers
  card, the speakers' LED ring) for the speaker that heard the phrase, carrying the steps that follow it
  (``Timer.then``). The run stops there. When that timer ends it does not ring: the timers' loop hands it back
  (:func:`after_timer`) and the steps go on. Cancelled ("cancel the tea timer", the Timers card), nothing follows.
  ``say`` says its line: as part of the answer when nothing was waited for; after a timer, on the speaker that
  heard the phrase, with the chime a timer's own announcement has (gateway/timers_api.py :func:`announce`, in the
  agent's voice); for one started in the chat, or when the speaker could not say it, as a message in the agent's chat
  (handed to its plugin, which posts with the agent's own client, as a speaker exchange is).
  So for "timer, then say": **the line replaces the ring.** It is said once; there is nothing to stop.
- **Made and changed** by people on the agent's Routines page (the routes below; whoever may open that agent's
  routines, as its Routines routes), and by the agent itself when a person asks (:func:`agent_op`, its
  ``list_automations``, ``create_automation``, ``change_automation`` and ``delete_automation`` tools, through the
  logos-fast-home plugin's door, ``op: automation``).

    GET    /api/v2/agents/{name}/automations          this agent's automations, each with its sentence and warnings
    POST   /api/v2/agents/{name}/automations          a new one {name?, trigger, steps}
    PUT    /api/v2/agents/{name}/automations/{id}     what is named is changed {name?, enabled?, trigger?, steps?}
    DELETE /api/v2/agents/{name}/automations/{id}

A timer that ended while Logos was down is picked up when it starts again; a line more than ``LATE_S`` late is not
said aloud to a room that no longer expects it: it goes to the chat.

Never logged: a phrase, a label or a line. Only the agent, that one ran, and how many steps.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any, Dict, List, Mapping, Optional

from gateway import automations as au
from gateway import timers as tm
from gateway import timers_api
from gateway.timers_api import Result

logger = logging.getLogger(__name__)

PATH = "/api/v2/agents/{name}/automations"
LATE_S = 600.0                  # a line due this long ago is not said aloud any more (Logos was down): the chat instead
WHERE = "the Routines page, under Automations"
NOTE = ("[Logos: this started the automation “{name}”, run by Logos without you a moment ago. {who}said “{heard}”; "
        "the answer was “{reply}”. Nothing is left for you to do; list_automations shows what it does.]")
TIMERS_OFF = "Not saved: timers are turned off for you, and this automation has a timer step. Say so."
_ROOM = re.compile(r"^![^\s:]{1,120}:[^\s]{1,120}$")
_DEVICE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


def uses(definition: Mapping[str, Any]) -> bool:
    """Every agent in a sandbox may have automations (the same agents whose plugin reaches Logos at all)."""
    return (definition or {}).get("sandbox") is not False


def _env(app: Any) -> Mapping[str, str]:
    for key in ("fast_home", "timers"):
        svc = app.get(key)
        if svc is not None and getattr(svc, "env", None) is not None:
            return svc.env
    return os.environ


def store(app: Any, agent: str) -> au.Store:
    return au.Store(_env(app), agent)


# ── running ──────────────────────────────────────────────────────────────────────────────────

async def _say(app: Any, agent: str, text: str, where: str, chat: str, late: bool = False) -> str:
    """Say a line after a wait: on the speaker that heard the phrase, else (or when that fails) in the agent's chat.
    Returns "speaker", "chat" or "" (nowhere to say it). Never raises."""
    env = _env(app)
    if where and not late:
        try:
            conf = await asyncio.to_thread(timers_api.speaker_conf, env)
            entity = conf["speakers"].get(where) or conf["entity"]
            if entity:
                from gateway import speaker_voice
                words = speaker_voice.said(app, agent, text)
                await asyncio.to_thread(app.get("timers_announce") or timers_api.announce, entity, words,
                                        conf["sound"], env)
                return "speaker"
        except Exception as e:
            logger.warning("automations: %s: the speaker did not say its line (%s); the chat instead", agent,
                           str(e)[:80])
    fast = app.get("fast_home")
    if fast is None:
        return ""
    try:
        await asyncio.to_thread(fast.queue_post, agent, "", text, "", False, True, chat if _ROOM.match(chat or "") else "")
        return "chat"
    except Exception as e:
        logger.warning("automations: %s: its line was not handed to the chat (%s)", agent, type(e).__name__)
        return ""


async def _run(app: Any, steps: List[Mapping[str, Any]], ctx: Mapping[str, Any], *, agent: str, household: str,
               who: str, where: str, lang: str, first: bool, late: bool = False) -> List[str]:
    """Do ``steps`` in order, up to and including the next timer (which carries the rest). ``first``: this is the
    answer to the phrase itself, so a line is part of what is answered, not announced. Returns what to answer."""
    said: List[str] = []
    fr = lang == "fr"
    for i, step in enumerate(steps):
        kind = step.get("kind")
        if kind == "timer":
            svc = app.get("timers")
            if svc is None:
                said.append("Les minuteurs ne fonctionnent pas pour le moment." if fr else "Timers are not running just now.")
                break
            rest = [dict(s) for s in steps[i + 1:]]
            try:
                t = svc.start(int(step["seconds"]), str(step.get("label") or ""), household, who, agent, lang,
                              where=where, then={**ctx, "steps": rest} if rest else None)
            except ValueError:
                said.append("Il y a déjà trop de minuteurs." if fr else "That's too many timers at once.")
                break
            said.append(tm.said_set(t, lang))
            break                                        # the rest waits for it (after_timer)
        if kind == "say":
            if first:
                said.append(str(step.get("text") or ""))
            else:
                await _say(app, agent, str(step.get("text") or ""), where, str(ctx.get("chat") or ""), late)
        # an unknown kind cannot be here: steps are checked when stored and again when a timer hands them back
    return said


async def start(app: Any, agent: str, definition: Mapping[str, Any], a: Mapping[str, Any], heard: str, *,
                where: str = "", who: str = "", lang: str = "en", chat: str = "") -> Result:
    """Run automation ``a`` from its first step; the answer to the phrase that started it."""
    household = await asyncio.to_thread(timers_api.household_for_agent, app, definition)
    ctx = {"automation": a["id"], "name": a["name"], "chat": chat if _ROOM.match(chat or "") else ""}
    said = await _run(app, list(a["steps"]), ctx, agent=agent, household=household, who=who,
                      where=where if _DEVICE.match(where or "") else "", lang=lang if lang in ("en", "fr") else "en",
                      first=True)
    logger.info("automations: one of %s's started (%d step%s, %s)", agent, len(a["steps"]),
                "" if len(a["steps"]) == 1 else "s", "speaker" if where else "chat")
    reply = " ".join(p for p in said if p) or "Done."
    return Result(True, reply, "automation", note=NOTE.format(
        name=a["name"], who=f"{who} " if who else "They ", heard=" ".join(heard.split())[:200], reply=reply))


async def after_timer(app: Any, t: Any) -> None:
    """The timers' loop: an automation's timer ended (it did not ring). Its next steps, checked again. Never raises."""
    try:
        ctx = t.then if isinstance(t.then, Mapping) else {}
        try:
            steps = au.check_steps(ctx.get("steps"))
        except au.Invalid:
            logger.warning("automations: a timer's next steps could not be used; nothing more is done")
            return
        svc = app.get("timers")
        late = svc is not None and svc.clock() - float(t.end) > LATE_S
        await _run(app, steps, {k: v for k, v in ctx.items() if k != "steps"}, agent=t.agent, household=t.household,
                   who=t.who, where=t.where, lang=t.lang, first=False, late=late)
        logger.info("automations: one of %s's went on after its timer (%d step%s%s)", t.agent or "?", len(steps),
                    "" if len(steps) == 1 else "s", ", late" if late else "")
    except Exception as e:                           # never the timers' problem
        logger.warning("automations: the steps after a timer failed (%s)", type(e).__name__)


async def attempt(app: Any, agent: str, definition: Mapping[str, Any], text: str, *, where: str = "", who: str = "",
                  lang: str = "en", chat: str = "") -> Result:
    """The automation these words start, started and answered; else ``Result()``. Never raises."""
    try:
        text = str(text or "").strip()
        if not text or len(text) > 300 or not uses(definition):
            return Result()
        a = await asyncio.to_thread(lambda: store(app, agent).match(text))
        if a is None:
            return Result()
        return await start(app, agent, definition, a, text, where=where, who=who, lang=lang, chat=chat)
    except Exception as e:
        logger.warning("automations: failed for %s (%s)", agent, type(e).__name__)
        return Result()


async def at_speaker(app: Any, agent: str, definition: Mapping[str, Any], words: str, device: str,
                     who: str = "", lang: str = "en") -> Result:
    """voice_converse: a phrase that starts one of this agent's automations. The exchange is posted in the agent's
    chat like a timer's."""
    out = await attempt(app, agent, definition, words, where=device, who=who, lang=lang)
    fast = app.get("fast_home")
    if out.handled and fast is not None:
        fast.queue_post(agent, words, out.reply, who)
    return out


async def in_chat(app: Any, agent: str, text: str, chat_id: str, who: str) -> Result:
    """The chat's ``op: try``: a phrase that starts one, answered before the model."""
    fast = app.get("fast_home")
    try:
        definition = await asyncio.to_thread(fast.definition, agent) if fast is not None else {}
    except Exception:
        return Result()
    out = await attempt(app, agent, definition, text, who=who or timers_api.owner_of(definition), chat=str(chat_id or ""))
    if out.handled:
        logger.info("chat: automation by %s", agent)
    return out


# ── what else a phrase means ─────────────────────────────────────────────────────────────────

def warnings(app: Any, agent: str, a: Mapping[str, Any], definition: Optional[Mapping[str, Any]] = None) -> List[str]:
    """Blocking. For the page and the agent: a phrase of ``a`` that is also a quick command. The automation is what
    happens (it is looked at first); the warning says what no longer does."""
    out: List[str] = []
    fast = app.get("fast_home")
    lib = None
    try:
        if fast is not None:
            hid = fast.household(definition if definition is not None else fast.definition(agent))
            lib = fast.library(hid) if hid else None
    except Exception:
        lib = None
    from gateway import fast_home as fh
    from gateway import quick_lists as ql
    for p in (a.get("trigger") or {}).get("phrases") or []:
        q = str(p).rstrip(".!?")
        hit = lib.lookup(p) if lib is not None else None
        if hit is not None:
            out.append(f"“{q}” is also a quick command ({hit[1].get('does') or 'a quick command'}). "
                       "This automation is done instead.")
        elif ql.parse(p) is not None:
            out.append(f"“{q}” is also how a list is changed. This automation is done instead.")
        elif fh.homeish(p):
            out.append(f"“{q}” sounds like a light command. This automation is done instead of it.")
    return out


def _view(app: Any, agent: str, a: Mapping[str, Any], definition: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    return {**au.view(a), "warnings": warnings(app, agent, a, definition)}


def listing(app: Any, agent: str, definition: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Blocking. What the page shows: the automations, and the limits its forms keep to."""
    return {"automations": [_view(app, agent, a, definition) for a in store(app, agent).all()],
            "kinds": {"triggers": sorted(au.TRIGGERS), "steps": sorted(au.STEPS)},
            "limits": {"automations": au.MAX_AUTOMATIONS, "phrases": au.MAX_PHRASES, "steps": au.MAX_STEPS,
                       "name": au.MAX_NAME, "phrase": au.MAX_PHRASE, "say": au.MAX_SAY, "label": au.MAX_LABEL,
                       "timer_min": au.MIN_TIMER_S, "timer_max": au.MAX_TIMER_S}}


# ── the agent's tools ────────────────────────────────────────────────────────────────────────

def _from_agent(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The tool's arguments as an automation's parts: ``phrases`` is short for a phrase trigger."""
    out: Dict[str, Any] = {k: body[k] for k in ("name", "enabled", "trigger", "steps") if k in body and body[k] is not None}
    if "phrases" in body and body["phrases"] is not None and "trigger" not in out:
        out["trigger"] = {"kind": "phrase", "phrases": body["phrases"]}
    return out


async def agent_op(app: Any, agent: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """``op: automation`` {action: list | create | change | delete, ...} from the agent's plugin. What it answers is
    for the agent: ``done``, and ``tell`` (what to say, or why not)."""
    fast = app.get("fast_home")
    action = str(body.get("action") or "")
    try:
        definition = await asyncio.to_thread(fast.definition, agent) if fast is not None else {}
    except Exception:
        definition = {}
    if not uses(definition):
        return {"done": False, "tell": "Automations are not available to you."}
    st = store(app, agent)
    try:
        if action == "list":
            rows = await asyncio.to_thread(lambda: [_view(app, agent, a, definition) for a in st.all()])
            return {"done": True, "automations": rows,
                    "tell": (f"These are the automations people can see and change on {WHERE}." if rows else
                             "There are none yet. You can make one with create_automation when a person asks.")}
        if action in ("create", "change"):
            parts = _from_agent(body)
            if any(isinstance(s, Mapping) and s.get("kind") == "timer" for s in parts.get("steps") or []):
                from gateway import permission_table
                if not timers_api.uses_timers(definition) or permission_table.timers_off(_env(app), agent):
                    return {"done": False, "tell": TIMERS_OFF}
            if action == "create":
                a = await asyncio.to_thread(st.create, parts, {"kind": "agent", "name": agent})
            else:
                a = await asyncio.to_thread(st.change, str(body.get("id") or ""), parts)
            shown = await asyncio.to_thread(_view, app, agent, a, definition)
            logger.info("automations: %s %s one (%d step%s)", agent, "made" if action == "create" else "changed",
                        len(a["steps"]), "" if len(a["steps"]) == 1 else "s")
            return {"done": True, "id": a["id"], "automation": shown,
                    "tell": (f"Saved{'' if a['enabled'] else ' (it is off)'}: {shown['sentence']}. Tell them in one "
                             f"sentence what it does, and that they can see and change it on {WHERE}."
                             + (" Also tell them: " + " ".join(shown["warnings"]) if shown["warnings"] else ""))}
        if action == "delete":
            gone = await asyncio.to_thread(st.delete, str(body.get("id") or ""))
            if gone:
                logger.info("automations: %s deleted one", agent)
            return {"done": gone, "tell": "Deleted. Say so in a few words." if gone else
                    "There is no automation with that id; list_automations shows them. Nothing was deleted."}
    except au.Invalid as e:
        return {"done": False, "tell": f"Not saved: {e} Nothing was made or changed; say so, or put it right and try again."}
    except KeyError:
        return {"done": False, "tell": "There is no automation with that id; list_automations shows them. Nothing was changed."}
    return {"done": False, "tell": "Unknown action. Use list, create, change or delete."}


# ── HTTP, for people ─────────────────────────────────────────────────────────────────────────

def _refused(message: str, status: int = 409) -> Any:
    from aiohttp import web
    return web.json_response({"error": "refused", "message": message}, status=status)


async def _mine(request: Any) -> Any:
    """(agent, the signed-in person, its definition): the same rule as the agent's Routines routes
    (dashboard_api._agent_or_404: an agent this person may see, else 404)."""
    from gateway.dashboard_api import _agent_or_404
    name, info, user = await _agent_or_404(request)
    return name, user, (info or {}).get("definition") or {}


async def _json(request: Any) -> Any:
    try:
        return await request.json()
    except Exception:
        return None


def _audit(user: Mapping[str, str], action: str, agent: str, request: Any) -> None:
    try:
        import gateway.auth.db as auth_db
        auth_db.write_audit_log(user.get("id") or None, action, target_type="agent", target_id=agent,
                                ip_address=request.remote)
    except Exception:
        pass


async def handle_list(request: Any) -> Any:
    from aiohttp import web
    name, _user, definition = await _mine(request)
    return web.json_response(await asyncio.to_thread(listing, request.app, name, definition))


async def handle_create(request: Any) -> Any:
    from aiohttp import web
    name, user, definition = await _mine(request)
    body = await _json(request)
    try:
        a = await asyncio.to_thread(store(request.app, name).create, body,
                                    {"kind": "person", "name": str(user.get("username") or "").lower()})
    except au.Invalid as e:
        return _refused(str(e))
    _audit(user, "automation_made", name, request)
    out = await asyncio.to_thread(listing, request.app, name, definition)
    return web.json_response({**out, "id": a["id"]})


async def handle_change(request: Any) -> Any:
    from aiohttp import web
    name, user, definition = await _mine(request)
    body = await _json(request)
    try:
        a = await asyncio.to_thread(store(request.app, name).change, request.match_info["id"], body)
    except KeyError:
        return _refused("That automation is no longer there.", 404)
    except au.Invalid as e:
        return _refused(str(e))
    _audit(user, "automation_changed", name, request)
    out = await asyncio.to_thread(listing, request.app, name, definition)
    return web.json_response({**out, "id": a["id"]})


async def handle_delete(request: Any) -> Any:
    from aiohttp import web
    name, user, definition = await _mine(request)
    if not await asyncio.to_thread(store(request.app, name).delete, request.match_info["id"]):
        return _refused("That automation is no longer there.", 404)
    _audit(user, "automation_deleted", name, request)
    return web.json_response(await asyncio.to_thread(listing, request.app, name, definition))


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get(PATH, handle_list)
    app.router.add_post(PATH, require_csrf(handle_create))
    app.router.add_put(PATH + "/{id}", require_csrf(handle_change))
    app.router.add_delete(PATH + "/{id}", require_csrf(handle_delete))
