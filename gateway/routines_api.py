"""Routines with steps, running (6 Dec): the phrase is heard, Logos does the steps, and the agent is asked only for
the one step that is its own.

What such a routine is, and how it is checked and kept, is :mod:`gateway.routines` (pure). This runs them:

- **Started on the fast path, before the model.** A request that is exactly one of an agent's phrases is taken here,
  at the house speaker (gateway/voice_converse.py, :func:`at_speaker`) and in the agent's chat (its logos-fast-home
  plugin's ``op: try``, :func:`in_chat`), answered in a few fixed words, and does not reach the agent (which need
  not even be running) unless its last step asks it something. It comes after the timers and the speaker's own
  answers (the time, the volume, "stop"), which a phrase may not be, and **before the quick commands**: a phrase
  that is both a quick command and a routine starts the routine, and the page warns about it (:func:`warnings`).
- **The steps**, in order (:func:`_run`), each with the executor Logos already had for it:
  ``timer``: one of Logos's own timers (gateway/timers_api.py ``Timers.start``), for the speaker that heard the
  phrase, carrying the steps that follow it (``Timer.then``). The run stops there; when the timer ends it does not
  ring, the timers' loop hands it back (:func:`after_timer`) and the steps go on. Cancelled, nothing follows.
  ``wait``: the same with nothing to see, kept in this process only (a restart of Logos ends it).
  ``say``: part of the answer when nothing was waited for; after a wait, announced on the speaker that heard the
  phrase (gateway/timers_api.py :func:`announce`, in the agent's voice), or posted in the agent's chat.
  ``scene``, ``lights``, ``list_add``: the house service, with this agent's own token, exactly as a quick command
  calls it (gateway/fast_home_api.py: ``activate_scene``, ``set_lights`` / ``set_switches``, ``add_items``). So the
  house service's own limits hold: lights and ticked switches only, the lists this agent may change.
  ``ask_agent``: the last step, and the only one the agent does. At the speaker the turn goes on to the agent with
  the step's request in place of the phrase, through the same code as any spoken request (so who may hear private
  things, a model that is off, an agent that is down, are all handled as ever). In the chat the message goes on to
  the agent with a note saying what to do.
- **Checked twice.** When a step is made (:func:`prepare`): what Settings › Permissions took from the agent refuses
  it, and a scene, a light or a list is looked up in the house as this agent sees it and kept by id and name. And
  again each time it runs: permissions may have changed, a light may be gone.
- **A step that cannot be done is skipped and the rest go on**, with one plain line in the agent's chat saying
  which and why. (A timer that could not start is the exception: what waits for it is not done early.)
- **Every run leaves a record** (:meth:`gateway.routines.Store.runs`): when, where, each step's outcome and, when it
  was not done, a fixed reason. Numbers and outcomes only.
- **Made and changed** by people on the agent's Routines page (the routes below; whoever may open that agent's
  routines), and by the agent when a person asks (:func:`agent_op`: ``list_routines``, ``routine_options``,
  ``create_routine``, ``change_routine``, ``delete_routine``, through the plugin's door, ``op: routine``).

    GET    /api/v2/agents/{name}/routines/spoken           these routines, each with its sentence, warnings, last runs
    GET    /api/v2/agents/{name}/routines/spoken/options   the scenes, rooms and lights, and lists a step may use
    POST   /api/v2/agents/{name}/routines/spoken           a new one {name?, trigger, steps}
    PUT    /api/v2/agents/{name}/routines/spoken/{id}      what is named is changed {name?, enabled?, trigger?, steps?}
    DELETE /api/v2/agents/{name}/routines/spoken/{id}

(``/routines`` itself is the page's "At a time" routines, gateway/dashboard_api.py; hence the sub-path.)

    GET    /api/v2/routines                                every routine this person may see, across agents (7 Dec:
                                                           the one Routines page; read only, :func:`handle_all`)

Never logged: a phrase, a label, a line or a request. Only the agent, that one ran, and how many steps.
"""
from __future__ import annotations

import asyncio
import logging
import os
import json
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

from gateway import routine_waits
from gateway import routines as ro
from gateway import timers as tm
from gateway import timers_api

logger = logging.getLogger(__name__)

PATH = "/api/v2/agents/{name}/routines/spoken"
LATE_S = 600.0                  # a line due this long ago is not said aloud any more (Logos was down): the chat instead
WHERE = "the Routines page, under “When you say”"
NOTE = ("[Logos: this started the routine “{name}”, run by Logos without you a moment ago. {who}said “{heard}”; "
        "the answer was “{reply}”. Nothing is left for you to do; list_routines shows what it does.]")
#: For the agent, when a routine's last step is its own (the chat: its plugin adds this to the turn; the speaker: it
#: goes with the turn's instructions).
ASK_NOTE = ("“{heard}” started the routine “{name}”. {did} Its last step is yours: do this now, as if they "
            "had asked it themselves, and answer only that: “{ask}”")   # marked as Logos's by logos-fast-home (logos_note.py)
#: For the agent's chat when the last step waits for the model (the message does not go on to the agent).
NOTE_PARKED = ("[Logos: this started the routine “{name}”. Logos did its own steps; its last step, yours, waits until the "
               "model is free, and Logos will ask you then. Nothing to do now.]")
HOUSE_AWAY = "the house could not be asked"
_ROOM = re.compile(r"^![^\s:]{1,120}:[^\s]{1,120}$")
_DEVICE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
_waits: set = set()             # the waits now running (kept so they are not collected; a restart ends them)


@dataclass
class Result:
    handled: bool = False
    reply: str = ""
    intent: str = ""
    note: str = ""                  # what the agent's chat session is told
    ask_agent: str = ""             # the routine's last step is the agent's: this request goes on to it
    handover: str = ""              # ... with this, for the agent (the chat)
    run: str = ""                   # the run's id in the routine's record ("" when it could not be kept)

    def as_dict(self) -> Dict[str, Any]:
        return {"handled": self.handled, "reply": self.reply, "intent": self.intent, "note": self.note,
                "handover": self.handover}


def uses(definition: Mapping[str, Any]) -> bool:
    """Every agent in a sandbox may have these routines (the same agents whose plugin reaches Logos at all)."""
    return (definition or {}).get("sandbox") is not False


def _env(app: Any) -> Mapping[str, str]:
    for key in ("fast_home", "timers"):
        svc = app.get(key)
        if svc is not None and getattr(svc, "env", None) is not None:
            return svc.env
    return os.environ


def list_renamed(app: Any, runtime: Any, username: str, old: str, new: str) -> int:
    """Blocking. A household list was renamed on the Lists screen (9 Dec): the routines of every agent in that
    person's household that add to it now add to it under its new name (a step holds the list's name, so they would
    have stopped finding it). Only that household's agents: another household's list of the same name is not this
    one. How many routines changed; 0 when it cannot be worked out (they are then as they were)."""
    try:
        from gateway import households as hh
        from gateway.households_api import agents_of
        agents = agents_of(runtime)
        homes = hh.homes(runtime.env, agents)
        hid = (homes or {}).get(username)
        if homes is not None and not hid:
            return 0
        n = 0
        for name, agent in agents.items():
            if homes is not None and hh.agent_household(agent, homes) != hid:
                continue
            try:
                n += store(app, name).rename_list(old, new)
            except Exception:
                continue
        return n
    except Exception:
        return 0


def store(app: Any, agent: str) -> ro.Store:
    svc = app.get("timers")
    clock = getattr(svc, "clock", None)
    return ro.Store(_env(app), agent, clock=clock) if clock is not None else ro.Store(_env(app), agent)


def agent_name(agent: str, definition: Optional[Mapping[str, Any]]) -> str:
    """What the agent is called on the page and in a sentence."""
    return str((definition or {}).get("display_name") or agent)


# ── what the agent may do now, and what the house has ────────────────────────────────────────

def forbidden(app: Any, agent: str, definition: Mapping[str, Any], step: Mapping[str, Any]) -> str:
    """Why this agent may not do this step now ("" when it may): what its definition does not give it, or what
    Settings › Permissions took away. Asked when a step is made and again each time it runs. Blocking."""
    from gateway import fast_home_api, permission_table
    env, kind, name = _env(app), step.get("kind"), agent_name(agent, definition)
    perms = "in Settings › Permissions"
    if kind == "timer":
        if not timers_api.uses_timers(definition) or permission_table.timers_off(env, agent):
            return f"timers are turned off for {name} {perms}"
    if kind in ("scene", "lights"):
        if app.get("fast_home") is None or not fast_home_api.uses_fast_home(definition):
            return f"{name} does not have the house's lights"
        if permission_table.level_of(env, agent, "lights.lights") in ("none", "read"):
            return f"the lights are turned off for {name} {perms}"
        if kind == "scene" and permission_table.level_of(env, agent, "lights.scenes") == "none":
            return f"scenes are turned off for {name} {perms}"
    if kind == "list_add":
        if app.get("fast_home") is None:
            return f"{name} does not have the household's lists"
        if permission_table.lists_off(env, agent):
            return f"the household's lists are turned off for {name} {perms}"
    return ""


class _House:
    """The house as this agent sees it, asked at most once for one request: its catalogue and its shared lists."""

    def __init__(self, app: Any, agent: str):
        self.fast, self.agent = app.get("fast_home"), agent
        self._cat: Any = None
        self._lists: Optional[List[str]] = None

    def cat(self) -> Any:
        if self._cat is None:
            if self.fast is None:
                raise ro.Invalid("This step needs the house, which is not set up here.")
            try:
                self._cat = self.fast.catalogue(self.agent)
            except Exception:
                raise ro.Invalid("The house could not be asked just now, so this step could not be checked. Nothing was saved.")
        return self._cat

    def lists(self) -> List[str]:
        if self._lists is None:
            if self.fast is None:
                raise ro.Invalid("This step needs the household's lists, which are not set up here.")
            try:
                got = self.fast.call(self.agent, "list_items", {"shared": True}).get("lists") or []
            except Exception:
                raise ro.Invalid("The lists could not be read just now, so this step could not be checked. Nothing was saved.")
            self._lists = [str(l.get("list") or "") for l in got if isinstance(l, Mapping) and l.get("kind", "shared") == "shared"
                           and l.get("list")]
        return self._lists


def _scene(raw: Mapping[str, Any], house: _House) -> Dict[str, Any]:
    from gateway import fast_home as fh
    cat = house.cat()
    said = str(raw.get("scene") or raw.get("name") or "")[:120]
    room = str(raw.get("room") or "")[:120]
    hits = [sc for sc in cat.scenes if sc.id == said] or [
        sc for sc in cat.scenes if fh.same_name(fh._bare(said), fh._bare(sc.name)) and (not room or fh.room_is(room, sc.room))]
    if len(hits) != 1:
        raise ro.Invalid("That is not one scene of this house" + (" (several rooms have one of that name: say which room)"
                                                                 if len(hits) > 1 else "") + ". routine_options lists the scenes.")
    sc = hits[0]
    return {"kind": "scene", "scene": sc.id, "name": sc.name, **({"room": sc.room} if sc.room else {})}


def _lights(raw: Mapping[str, Any], house: _House) -> Dict[str, Any]:
    from gateway import fast_home as fh
    cat = house.cat()
    wanted = raw.get("entities") if raw.get("entities") is not None else raw.get("targets")
    wanted = [wanted] if isinstance(wanted, str) else wanted
    if not isinstance(wanted, list) or not wanted or len(wanted) > ro.MAX_TARGETS:
        raise ro.Invalid(f"A lights step names 1 to {ro.MAX_TARGETS} rooms or lights.")
    by_id = {t.id: t for t in cat.targets}
    picked: List[Any] = []
    for w in wanted:
        w = str(w or "")[:120]
        if w in by_id:
            got = [by_id[w]]
        elif fh.normalise(w) in ("everything", "all", "all the lights"):
            got = cat.everything()
        else:
            got, conf = cat.find(fh.normalise(w))
            got = got if len(got) == 1 and conf >= 1.0 else []
        if not got:
            raise ro.Invalid("One of those is not a room or light this house has (a routine only switches lights, and the "
                             "switches and plugs an admin ticked). routine_options lists them.")
        picked += [t for t in got if t not in picked]
    if not isinstance(raw.get("on"), bool):
        raise ro.Invalid("A lights step is on or off: true or false.")
    out: Dict[str, Any] = {"kind": "lights", "entities": [t.id for t in picked], "names": {t.id: t.name for t in picked},
                           "what": fh.what(picked, cat), "on": raw["on"]}
    if raw.get("brightness") is not None:
        if any(not l.startswith("light.") for t in picked for l in t.lights):
            raise ro.Invalid("A brightness is for lights only: a switch or a plug is just on or off.")
        out["brightness"] = raw["brightness"]
    return out


def _list(raw: Mapping[str, Any], house: _House) -> Dict[str, Any]:
    from gateway import quick_lists as ql
    lists = house.lists()
    want = ql.bare(str(raw.get("list") or "")[:120])
    hits = [n for n in lists if ql.bare(n) == want] if want else (lists if len(lists) == 1 else [])
    if len(hits) != 1:
        raise ro.Invalid("That is not one of the household's shared lists (a routine never adds to a personal list). "
                         "routine_options lists them.")
    return {"kind": "list_add", "list": hits[0], "item": raw.get("item")}


_FROM_HOUSE = {"scene": _scene, "lights": _lights, "list_add": _list}


def prepare(app: Any, agent: str, definition: Mapping[str, Any], parts: Mapping[str, Any]) -> Dict[str, Any]:
    """Blocking. The parts a page or a tool sent, with each step that names something of the house looked up there
    (as this agent sees it) and kept by id and name. :class:`gateway.routines.Invalid` when a step is one the agent
    may not do now, or names something the house does not have. The model's own checks come after (Store)."""
    out = dict(parts)
    if not isinstance(out.get("steps"), list):
        return out
    house = _House(app, agent)
    steps: List[Any] = []
    for raw in out["steps"]:
        if isinstance(raw, Mapping) and raw.get("kind") in ro.STEPS:
            raw = {k: v for k, v in raw.items() if k != "by"}
            why = forbidden(app, agent, definition, raw)
            if why:
                raise ro.Invalid(f"Not possible now: {why}.")
            if raw["kind"] in _FROM_HOUSE:
                raw = _FROM_HOUSE[raw["kind"]](raw, house)
        steps.append(raw)
    out["steps"] = steps
    return out


def options(app: Any, agent: str, definition: Mapping[str, Any]) -> Dict[str, Any]:
    """Blocking. What a step may name, as this agent sees the house now: its scenes, its rooms and lights, the
    household's lists; and for each kind it may not use now, why."""
    house = _House(app, agent)
    off = {k: forbidden(app, agent, definition, {"kind": k}) for k in ("timer", "scene", "lights", "list_add")}
    out: Dict[str, Any] = {"scenes": [], "targets": [], "lists": [], "off": {k: v for k, v in off.items() if v}}
    if not off["lights"]:
        try:
            cat = house.cat()
            out["targets"] = sorted(({"id": t.id, "name": t.name, "kind": t.kind,
                                      "room": cat.room_of(t.id) if t.kind == "light" else "",
                                      "dimmable": all(l.startswith("light.") for l in t.lights)} for t in cat.targets),
                                    key=lambda t: (t["kind"] != "room", t["name"].lower()))
            if not off["scene"]:
                out["scenes"] = sorted(({"id": sc.id, "name": sc.name, "room": sc.room} for sc in cat.scenes),
                                       key=lambda x: (x["room"].lower(), x["name"].lower()))
        except ro.Invalid:
            out["off"]["lights"] = out["off"]["scene"] = f"{HOUSE_AWAY} just now"
    elif not off["scene"]:
        out["off"]["scene"] = off["lights"]
    if not off["list_add"]:
        try:
            out["lists"] = sorted(house.lists(), key=str.lower)
        except ro.Invalid:
            out["off"]["list_add"] = "the lists could not be read just now"
    return out


# ── doing one step with the house (blocking) ─────────────────────────────────────────────────

def _do_scene(fast: Any, agent: str, step: Mapping[str, Any], lang: str) -> Tuple[str, str, str]:
    from gateway import fast_home as fh
    cat = fast.catalogue(agent)
    sc = next((x for x in cat.scenes if x.id == step["scene"]), None)
    if sc is None or sc.name != step["name"]:
        return "failed", "the house no longer has that scene under that name", ""
    fast.call(agent, "activate_scene", {"scene": sc.id, "quick": True})
    return "done", "", fh.scene_sentence([sc], lang)


def _do_lights(fast: Any, agent: str, step: Mapping[str, Any], lang: str) -> Tuple[str, str, str]:
    from gateway import fast_home as fh
    cat = fast.catalogue(agent)
    by_id = {t.id: t for t in cat.targets}
    if any(i not in by_id or by_id[i].name != step["names"].get(i) for i in step["entities"]):
        return "failed", "a room or light it names is gone or was renamed", ""
    level = step.get("brightness")
    entry = {"action": "brightness" if level is not None else "on" if step["on"] else "off",
             "entities": step["entities"], "brightness": level, "source": "routine"}
    m = fh.from_entry("", entry, cat)
    fast._switch(agent, m.entities, bool(step["on"]), level)
    return "done", "", fh.sentence(m, cat, lang, level)


def _do_list(fast: Any, agent: str, step: Mapping[str, Any], lang: str) -> Tuple[str, str, str]:
    from gateway import quick_lists as ql
    out = fast.call(agent, "add_items", {"list": step["list"], "items": [step["item"]], "shared": True})
    added = list(out.get("added") or []) + list(out.get("back_on_the_list") or [])
    already = list(out.get("already_on_it") or [])
    return "done", "it was on the list already" if already and not added else "", ql.said_added(added, already, step["list"], lang)


_DO = {"scene": _do_scene, "lights": _do_lights, "list_add": _do_list}


def _house_step(app: Any, agent: str, step: Mapping[str, Any], lang: str) -> Tuple[str, str, str]:
    """Blocking. (outcome, why not, what to answer) for a scene, lights or list step. Never raises."""
    from gateway import fast_home_api
    fast = app.get("fast_home")
    if fast is None:
        return "failed", "the house is not set up here", ""
    try:
        return _DO[str(step["kind"])](fast, agent, step, lang)
    except fast_home_api.HouseRefused:
        return "failed", "the house refused it or did not answer", ""        # its own words are for the agent: not kept
    except Exception as e:
        logger.warning("routines: %s: a %s step failed (%s)", agent, step.get("kind"), type(e).__name__)
        return "failed", "it did not work", ""


# ── running ──────────────────────────────────────────────────────────────────────────────────

def _post(app: Any, agent: str, text: str, chat: str) -> bool:
    """A plain line for the agent's chat (its plugin posts it). Blocking."""
    fast = app.get("fast_home")
    if fast is None:
        return False
    try:
        fast.queue_post(agent, "", text, "", False, True, chat if _ROOM.match(chat or "") else "")
        return True
    except Exception as e:
        logger.warning("routines: %s: a line was not handed to the chat (%s)", agent, type(e).__name__)
        return False


async def _say(app: Any, agent: str, text: str, where: str, chat: str, late: bool = False) -> str:
    """Say a line after a wait: on the speaker that heard the phrase, else (or when that fails, or the agent may not
    speak up there: Settings › Permissions) in the agent's chat. Returns "speaker", "chat" or "". Never raises."""
    env = _env(app)
    from gateway import permission_table
    if where and not late and not permission_table.speaker_off(env, agent, "say"):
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
            logger.warning("routines: %s: the speaker did not say its line (%s); the chat instead", agent,
                           str(e)[:80])
    return "chat" if await asyncio.to_thread(_post, app, agent, text, chat) else ""


async def _tell_presser(app: Any, agent: str, ctx: Mapping[str, Any], who: str, text: str) -> None:
    """A line after a wait or a timer, in a run started by hand (a button on Home): nothing is posted in the chat, so
    whoever pressed it is told on their phone (the Timers line of Settings › Notifications), and on the house speaker
    as an ordinary timer set away from it would be (while their phone is home, or when no phone of theirs is tracked; not when
    the agent may not speak up there). Never raises."""
    if not who or not text:
        return
    try:
        from gateway import push
        await push.send_to(app, who, timers_api.GROUP, {
            "title": str(ctx.get("name") or "Routine")[:80], "body": text[:300], "link": "#/home",
            "room": f"routine-{ctx.get('run') or ctx.get('routine') or ''}"})
    except Exception as e:
        logger.warning("routines: %s: the phone alert for a pressed routine failed (%s)", agent, type(e).__name__)
    try:
        env = _env(app)
        from gateway import permission_table, presence, speaker_voice
        if permission_table.speaker_off(env, agent, "say"):
            return
        try:
            home = who not in presence.trackers(env) or await presence.at_home(who, env)
        except Exception:
            home = True
        conf = await asyncio.to_thread(timers_api.speaker_conf, env)
        if home and conf.get("entity"):
            await asyncio.to_thread(app.get("timers_announce") or timers_api.announce, conf["entity"],
                                    speaker_voice.said(app, agent, text), conf["sound"], env)
    except Exception as e:
        logger.warning("routines: %s: the speaker did not say a pressed routine's line (%s)", agent, str(e)[:80])


@dataclass
class _Ran:
    said: List[str]                 # what to answer (the first part of a run only)
    problems: int = 0
    ask: str = ""                   # the last step is the agent's: its request
    parked: str = ""                # ... but the model was not free: why (routine_waits.REASON key); it waits there


async def _run(app: Any, steps: List[Mapping[str, Any]], ctx: Mapping[str, Any], *, agent: str, household: str,
               who: str, where: str, lang: str, first: bool, late: bool = False,
               definition: Optional[Mapping[str, Any]] = None, heard: str = "") -> _Ran:
    """Do ``steps`` in order, up to and including the next timer or wait (which carries the rest). ``first``: this is
    the answer to the phrase itself, so what a step says is part of what is answered, not announced. Each step's
    outcome is kept in the run's record; one that could not be done is skipped, the rest go on, and the agent's chat
    gets one line saying which and why."""
    out = _Ran([])
    fr = lang == "fr"
    aid, rid, at = str(ctx.get("routine") or ""), str(ctx.get("run") or ""), int(ctx.get("at") or 0)
    chat = str(ctx.get("chat") or "")
    st = store(app, agent)
    if definition is None:
        fast = app.get("fast_home")
        try:
            definition = await asyncio.to_thread(fast.definition, agent) if fast is not None else {}
        except Exception:
            definition = {}
    name = agent_name(agent, definition)
    failed: List[str] = []

    async def note(i: int, outcome: str, reason: str = "") -> None:
        await asyncio.to_thread(st.run_step, aid, rid, at + i, outcome, reason)
        if outcome in ("failed", "skipped"):
            failed.append(f"step {at + i + 1} ({ro.step_words(steps[i], name).split(' (')[0]}) was not done: {reason}.")

    for i, step in enumerate(steps):
        kind = step.get("kind")
        why = await asyncio.to_thread(forbidden, app, agent, definition, step)
        if why and kind not in ro.WAITS:
            await note(i, "skipped", why)
            continue
        if kind in ro.WAITS:
            rest = [dict(s) for s in steps[i + 1:]]
            then = {**{k: v for k, v in ctx.items() if k != "steps"}, "at": at + i + 1, "steps": rest}
            problem = why
            if kind == "timer" and not problem:
                svc = app.get("timers")
                if svc is None:
                    problem = "timers are not running just now"
                    out.said.append("Les minuteurs ne fonctionnent pas pour le moment." if fr else "Timers are not running just now.")
                else:
                    try:
                        t = svc.start(int(step["seconds"]), str(step.get("label") or ""), household, who, agent, lang,
                                      where=where, then=then if rest else None)
                        out.said.append(tm.said_set(t, lang))
                    except ValueError:
                        problem = "there were too many timers already"
                        out.said.append("Il y a déjà trop de minuteurs." if fr else "That's too many timers at once.")
            elif kind == "wait" and not problem:
                await note(i, "waiting")                 # kept before the wait begins: it may be over at once
                task = asyncio.ensure_future(_after_wait(app, int(step["seconds"]), then, agent=agent, household=household,
                                                         who=who, where=where, lang=lang))
                _waits.add(task)
                task.add_done_callback(_waits.discard)
            if problem:                                   # what waits for it is not done early
                await note(i, "skipped" if why else "failed", problem + ("; the steps after it were not done" if rest else ""))
            elif kind == "timer":
                # A timer with nothing after it is an ordinary timer: it rings, and nothing comes back here.
                await note(i, "started" if rest else "done")
            break                                         # the rest waits for it (after_timer, _after_wait)
        if kind == "say":
            if first:
                out.said.append(str(step.get("text") or ""))
                await note(i, "done")
            elif ctx.get("hand"):                         # started by hand: nothing is posted in the chat, on any later part;
                await _tell_presser(app, agent, ctx, who, str(step.get("text") or ""))   # whoever pressed it is told
                await note(i, "done")
            else:
                how = await _say(app, agent, str(step.get("text") or ""), where, chat, late)
                await note(i, "done" if how else "failed", "" if how else "there was nowhere to say it")
        elif kind in _DO:
            outcome, reason, reply = await asyncio.to_thread(_house_step, app, agent, step, lang)
            if first and reply:
                out.said.append(reply)
            await note(i, outcome, reason)
        elif kind == "ask_agent":
            if first:
                ok, why = await routine_waits.free(app, agent, definition)
                if ok is False:
                    said = " ".join(p for p in out.said if p)
                    did = f"Logos did its other steps just now and answered “{said}”." if said else ""
                    ask = str(step.get("text") or "")
                    row = {"routine": aid, "run": rid, "step": at + i, "name": str(ctx.get("name") or ""), "ask": ask,
                           "handover": ASK_NOTE.format(heard=" ".join(heard.split())[:200], name=ctx.get("name") or "",
                                                       did=did, ask=ask),
                           "chat": chat, "where": "speaker" if where else "chat", "who": who, "lang": lang, "why": why}
                    if await asyncio.to_thread(routine_waits.park, app, agent, row):
                        await note(i, "parked", routine_waits.REASON.get(why, ""))
                        out.said.append(routine_waits.line(why, ctx.get("name") or name, lang))
                        out.parked = why
                    else:
                        await note(i, "skipped", "the same step already waits for the model")
                else:
                    out.ask = str(step.get("text") or "")
                    await note(i, "handed")
            else:                                         # cannot be: an ask is never after a timer or a wait
                await note(i, "skipped", "the agent can only be asked at once")
        # an unknown kind cannot be here: steps are checked when stored and again when a timer hands them back
    if failed:
        out.problems = len(failed)
        line = f"Routine “{ctx.get('name') or ''}”: " + " ".join(f[:1].upper() + f[1:] if n else f for n, f in enumerate(failed))
        await asyncio.to_thread(_post, app, agent, line[:600], chat)
        if first:
            one = len(failed) == 1
            out.said.append(("Une étape n'a pas pu être faite : c'est noté dans le chat." if one else
                             "Des étapes n'ont pas pu être faites : c'est noté dans le chat.") if fr else
                            ("One step could not be done: the chat says why." if one else
                             "Some steps could not be done: the chat says why."))
    return out


async def start(app: Any, agent: str, definition: Mapping[str, Any], a: Mapping[str, Any], heard: str, *,
                where: str = "", who: str = "", lang: str = "en", chat: str = "", test: bool = False, hand: bool = False) -> Result:
    """Run routine ``a`` from its first step; the answer to the phrase that started it. ``test``: started from the
    Routines page; ``hand``: a button on Home (each kept as such in its record)."""
    household = await asyncio.to_thread(timers_api.household_for_agent, app, definition)
    where = where if _DEVICE.match(where or "") else ""
    rid = await asyncio.to_thread(store(app, agent).run_start, a["id"], "hand" if hand else "test" if test else "speaker" if where else "chat",
                                  str(a["trigger"].get("kind") or ""), list(a["steps"]))
    ctx = {"routine": a["id"], "name": a["name"], "chat": chat if _ROOM.match(chat or "") else "", "run": rid, "at": 0,
           **({"hand": True} if hand else {})}                  # a press: a later `say` posts nothing; its presser is told (_tell_presser)
    ran = await _run(app, list(a["steps"]), ctx, agent=agent, household=household, who=who, where=where,
                     lang=lang if lang in ("en", "fr") else "en", first=True, definition=definition, heard=heard)
    logger.info("routines: one of %s's started (%d step%s, %s%s)", agent, len(a["steps"]),
                "" if len(a["steps"]) == 1 else "s", "hand" if hand else "speaker" if where else "chat",
                f", {ran.problems} not done" if ran.problems else "")
    said = " ".join(p for p in ran.said if p)
    short = " ".join(heard.split())[:200]
    if ran.ask:
        did = f"Logos did its other steps just now and answered “{said}”." if said else ""
        return Result(False, said, "routine", ask_agent=ran.ask, run=rid,
                      handover=ASK_NOTE.format(heard=short, name=a["name"], did=did, ask=ran.ask))
    reply = said or "Done."
    if ran.parked:
        return Result(True, reply, "routine", note=NOTE_PARKED.format(name=a["name"]), run=rid)
    return Result(True, reply, "routine", run=rid, note=NOTE.format(
        name=a["name"], who=f"{who} " if who else "They ", heard=short, reply=reply))


async def _go_on(app: Any, ctx: Mapping[str, Any], *, agent: str, household: str, who: str, where: str, lang: str,
                 late: bool = False) -> int:
    """The steps a timer or a wait carried, checked again and run. Returns how many there were."""
    try:
        steps = ro.check_steps(ctx.get("steps"))
    except ro.Invalid:
        logger.warning("routines: the steps after a wait could not be used; nothing more is done")
        return 0
    rest = {k: v for k, v in ctx.items() if k != "steps"}
    at = int(rest.get("at") or 0)
    if at > 0:                                             # the timer or the wait itself: over
        await asyncio.to_thread(store(app, agent).run_step, str(rest.get("routine") or ""), str(rest.get("run") or ""),
                                at - 1, "done")
    await _run(app, steps, rest, agent=agent, household=household, who=who, where=where, lang=lang, first=False, late=late)
    return len(steps)


async def after_timer(app: Any, t: Any) -> None:
    """The timers' loop: a routine's timer ended (it did not ring). Its next steps. Never raises."""
    try:
        ctx = t.then if isinstance(t.then, Mapping) else {}
        svc = app.get("timers")
        late = svc is not None and svc.clock() - float(t.end) > LATE_S
        n = await _go_on(app, ctx, agent=t.agent, household=t.household, who=t.who, where=t.where, lang=t.lang, late=late)
        logger.info("routines: one of %s's went on after its timer (%d step%s%s)", t.agent or "?", n,
                    "" if n == 1 else "s", ", late" if late else "")
    except Exception as e:                           # never the timers' problem
        logger.warning("routines: the steps after a timer failed (%s)", type(e).__name__)


async def _after_wait(app: Any, seconds: int, ctx: Mapping[str, Any], **who: Any) -> None:
    """A ``wait`` step: so many seconds, then the steps it carried. Never raises."""
    try:
        await (app.get("routines_sleep") or asyncio.sleep)(seconds)
        await _go_on(app, ctx, **who)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.warning("routines: the steps after a wait failed (%s)", type(e).__name__)


async def attempt(app: Any, agent: str, definition: Mapping[str, Any], text: str, *, where: str = "", who: str = "",
                  lang: str = "en", chat: str = "") -> Result:
    """The routine these words start, started and answered; else ``Result()``. Never raises."""
    try:
        text = str(text or "").strip()
        if not text or len(text) > 300 or not uses(definition):
            return Result()
        a = await asyncio.to_thread(lambda: store(app, agent).match(text))
        if a is None:
            return Result()
        return await start(app, agent, definition, a, text, where=where, who=who, lang=lang, chat=chat)
    except Exception as e:
        logger.warning("routines: failed for %s (%s)", agent, type(e).__name__)
        return Result()


async def at_speaker(app: Any, agent: str, definition: Mapping[str, Any], words: str, device: str,
                     who: str = "", lang: str = "en") -> Result:
    """voice_converse: a phrase that starts one of this agent's routines. The exchange is posted in the agent's
    chat like a timer's (when the last step is the agent's, its own turn is what is posted)."""
    out = await attempt(app, agent, definition, words, where=device, who=who, lang=lang)
    fast = app.get("fast_home")
    if out.handled and fast is not None:
        fast.queue_post(agent, words, out.reply, who, by="logos")
    return out


async def in_chat(app: Any, agent: str, text: str, chat_id: str, who: str) -> Result:
    """The chat's ``op: try``: a phrase that starts one, answered before the model."""
    fast = app.get("fast_home")
    try:
        definition = await asyncio.to_thread(fast.definition, agent) if fast is not None else {}
    except Exception:
        return Result()
    out = await attempt(app, agent, definition, text, who=who or timers_api.owner_of(definition), chat=str(chat_id or ""))
    if out.handled or out.ask_agent:
        logger.info("chat: routine by %s", agent)
    return out


# ── what else a phrase means ─────────────────────────────────────────────────────────────────

def clashes(app: Any, agent: str, a: Mapping[str, Any], definition: Optional[Mapping[str, Any]] = None) -> List[Dict[str, str]]:
    """Blocking. For the page and the agent: each phrase of ``a`` that is also one of the household's own phrases
    (a command for lights, a scene or a list) or sounds like one. The routine is what happens (it is looked at first);
    each is ``{phrase, other, kind, warning}``: what the other does, and the sentence for the builder."""
    out: List[Dict[str, str]] = []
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
            other = str(hit[1].get("does") or "")
            out.append({"phrase": q, "other": other, "kind": "household",
                        "warning": f"Same words as a household phrase: “{q}”{f' ({other})' if other else ''}. "
                                   "This routine is done instead."})
        elif ql.parse(p) is not None:
            out.append({"phrase": q, "other": "", "kind": "list",
                        "warning": f"Same words as changing a list: “{q}”. This routine is done instead."})
        elif fh.homeish(p):
            out.append({"phrase": q, "other": "", "kind": "lights",
                        "warning": f"“{q}” sounds like a light command. This routine is done instead of it."})
    return out


def warnings(app: Any, agent: str, a: Mapping[str, Any], definition: Optional[Mapping[str, Any]] = None) -> List[str]:
    """Blocking. :func:`clashes`, as the sentences for the builder and for the agent."""
    return [c["warning"] for c in clashes(app, agent, a, definition)]


def _view(app: Any, agent: str, a: Mapping[str, Any], definition: Optional[Mapping[str, Any]] = None,
          runs: bool = False) -> Dict[str, Any]:
    found = clashes(app, agent, a, definition)
    out = {**ro.view(a, agent_name(agent, definition)), "warnings": [c["warning"] for c in found],
           "clashes": [{k: c[k] for k in ("phrase", "other", "kind")} for c in found]}
    if runs:
        out["runs"] = store(app, agent).runs(a["id"])
    return out


def listing(app: Any, agent: str, definition: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Blocking. What the page shows: the routines (with their last runs), and the limits its forms keep to."""
    return {"routines": [_view(app, agent, a, definition, runs=True) for a in store(app, agent).all()],
            "agent": agent_name(agent, definition),
            "kinds": {"triggers": sorted(ro.TRIGGERS), "steps": sorted(ro.STEPS)},
            "limits": {"routines": ro.MAX_ROUTINES, "phrases": ro.MAX_PHRASES, "steps": ro.MAX_STEPS,
                       "name": ro.MAX_NAME, "phrase": ro.MAX_PHRASE, "say": ro.MAX_SAY, "label": ro.MAX_LABEL,
                       "ask": ro.MAX_ASK, "item": ro.MAX_ITEM, "targets": ro.MAX_TARGETS,
                       "timer_min": ro.MIN_TIMER_S, "timer_max": ro.MAX_TIMER_S,
                       "wait_min": ro.MIN_WAIT_S, "wait_max": ro.MAX_WAIT_S}}


# ── the agent's tools ────────────────────────────────────────────────────────────────────────

def _from_agent(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The tool's arguments as a routine's parts: ``phrases`` is short for a phrase trigger."""
    out: Dict[str, Any] = {k: body[k] for k in ("name", "enabled", "trigger", "steps") if k in body and body[k] is not None}
    if "phrases" in body and body["phrases"] is not None and "trigger" not in out:
        out["trigger"] = {"kind": "phrase", "phrases": body["phrases"]}
    return out


def _for_agent(got: Mapping[str, Any]) -> Dict[str, Any]:
    """:func:`options` as the agent gets it: names, never ids (a step names a thing as it is called)."""
    return {"scenes": [{"name": s["name"], "room": s["room"]} for s in got["scenes"]],
            "rooms": [t["name"] for t in got["targets"] if t["kind"] == "room"],
            "lights": [{"name": t["name"], "room": t["room"]} for t in got["targets"] if t["kind"] != "room"],
            "lists": list(got["lists"]), "not_now": dict(got["off"])}


# 7 Dec, speaker test "routines_asked_only" (gateway/speaker_tests.py): "Turn off Balk." at the speaker, and the
# household agent called change_routine three times (nothing was changed, by luck). A spoken request makes, changes or
# deletes a routine only when it asks for one: it names a routine, or says "when I say", "every day", "each morning".
_ASKS_ROUTINE = re.compile(
    r"\b(?:routines?|when (?:i|we) say|whenever (?:i|we) say|if (?:i|we) say|every (?:day|morning|evening|night|week|"
    r"weekday|time|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|each (?:day|morning|evening|night|week)|"
    r"every \w+ (?:at|in the)|quand (?:je|on) dis|chaque (?:jour|matin|soir|semaine)|tous les (?:jours|matins|soirs))\b", re.I)
SPOKEN_NO = ("Not done: routines are not made, changed or deleted on a spoken request unless a routine was asked for. "
             "Nothing was changed. Do what was asked with the house tools: set_lights for lights (on, off, brightness), "
             "activate_scene for a scene, set_switches for a plug.")


def asks_routine(words: str) -> bool:
    return bool(_ASKS_ROUTINE.search(str(words or "")))


def spoken_refusal(agent: str) -> Optional[Dict[str, Any]]:
    """``{"done": False, "tell"}`` when ``agent`` is answering a spoken request that did not ask for a routine and the
    speaker test is on; else None."""
    try:
        from gateway import speaker_tests, timers_api
        words = timers_api.speaking_words(agent)
        if words is None or not speaker_tests.on("routines_asked_only") or asks_routine(words):
            return None
    except Exception:
        return None
    logger.info("routines: %s tried to change a routine on a spoken request that asked for none: refused", agent)
    return {"done": False, "tell": SPOKEN_NO}


def asked_by_person(app: Any, agent: str, ticket: Any) -> bool:
    """Whether the turn the agent made or changed a routine in was a person's own (the ticket's origin: a person, the
    speaker or an accepted request), read and checked here with Logos's key. False for no ticket, a bad one, an
    old one, another agent's. Blocking-light: a signature and a clock. Records a fact; refuses nothing."""
    try:
        from gateway import origin_ticket as ot, turn_origin
        return ot.by_person(ot.read(turn_origin.of(app).signing_key(), ticket, agent)) if ticket else False
    except Exception:
        return False


async def agent_op(app: Any, agent: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """``op: routine`` {action: list | options | create | change | delete, ...} from the agent's plugin. What it
    answers is for the agent: ``done``, and ``tell`` (what to say, or why not)."""
    fast = app.get("fast_home")
    action = str(body.get("action") or "")
    try:
        definition = await asyncio.to_thread(fast.definition, agent) if fast is not None else {}
    except Exception:
        definition = {}
    if not uses(definition):
        return {"done": False, "tell": "These routines are not available to you."}
    # "options" too (7 Dec): at the speaker the agent read the routine options for "turn on kitchen to a hundred
    # percent", then tried to make a routine of it four times, and never touched the lights.
    if action in ("create", "change", "delete", "options"):
        refused = spoken_refusal(agent)
        if refused:
            return refused
    st = store(app, agent)
    try:
        if action == "list":
            rows = await asyncio.to_thread(lambda: [_view(app, agent, a, definition) for a in st.all()])
            return {"done": True, "routines": rows,
                    "tell": ("These are the routines that start when someone says a phrase. Your scheduled jobs are the "
                             f"routines that start at a time: name both when asked what routines there are. People see "
                             f"and change them on {WHERE}." if rows else
                             "No routine starts with a phrase yet (your scheduled jobs are the ones that start at a time). "
                             "You can make one with create_routine when a person asks.")}
        if action == "options":
            got = await asyncio.to_thread(options, app, agent, definition)
            return {"done": True, **_for_agent(got),
                    "tell": "Name a scene, a room, a light or a list in a step exactly as it is here. What is under "
                            "not_now cannot be used in a step now: say why if asked."}
        if action in ("create", "change"):
            parts = await asyncio.to_thread(prepare, app, agent, definition, _from_agent(body))
            by = {"kind": "agent", "name": agent, "asked": asked_by_person(app, agent, body.get("origin"))}
            if action == "create":
                a = await asyncio.to_thread(st.create, parts, by)
            else:
                a = await asyncio.to_thread(st.change, str(body.get("id") or ""), parts, by)
            shown = await asyncio.to_thread(_view, app, agent, a, definition)
            logger.info("routines: %s %s one (%d step%s)", agent, "made" if action == "create" else "changed",
                        len(a["steps"]), "" if len(a["steps"]) == 1 else "s")
            return {"done": True, "id": a["id"], "routine": shown,
                    "tell": (f"Saved{'' if a['enabled'] else ' (it is off)'}: {shown['sentence']}. Tell them in one "
                             f"sentence what it does, and that they can see and change it on {WHERE}."
                             + (" Also tell them: " + " ".join(shown["warnings"]) if shown["warnings"] else ""))}
        if action == "delete":
            gone = await asyncio.to_thread(st.delete, str(body.get("id") or ""))
            if gone:
                logger.info("routines: %s deleted one", agent)
            return {"done": gone, "tell": "Deleted. Say so in a few words." if gone else
                    "There is no routine with that id; list_routines shows them. Nothing was deleted."}
    except ro.Invalid as e:
        return {"done": False, "tell": f"Not saved: {e} Nothing was made or changed; say so, or put it right and try again."}
    except KeyError:
        return {"done": False, "tell": "There is no routine with that id; list_routines shows them. Nothing was changed."}
    return {"done": False, "tell": "Unknown action. Use list, options, create, change or delete."}


# ── HTTP, for people ─────────────────────────────────────────────────────────────────────────

def _refused(message: str, status: int = 409) -> Any:
    from aiohttp import web
    return web.json_response({"error": "refused", "message": message}, status=status)


async def _mine(request: Any, change: bool = False) -> Any:
    """(agent, the signed-in person, its definition): the same rule as the agent's other Routines routes
    (dashboard_api._agent_or_404: an agent this person may see, else 404). ``change``: and may change its routines
    (dashboard_api.may_change_routines: the household agent's, only a household admin), else 403."""
    from aiohttp import web
    from gateway.dashboard_api import _agent_or_404, may_change_routines, HOUSEHOLD_ROUTINES_ONLY
    name, info, user = await _agent_or_404(request)
    if change and not await may_change_routines(request, name, info, user):
        raise web.HTTPForbidden(text=json.dumps({"error": "household_admin_only", "message": HOUSEHOLD_ROUTINES_ONLY}),
                                content_type="application/json")
    return name, user, (info or {}).get("definition") or {}


async def _json(request: Any) -> Any:
    try:
        return await request.json()
    except Exception:
        return None


def _audit(user: Mapping[str, str], action: str, agent: str, request: Any, routine: str = "") -> None:
    try:
        import gateway.auth.db as auth_db
        auth_db.write_audit_log(user.get("id") or None, action, target_type="agent", target_id=f"{agent}/{routine}" if routine else agent,
                                ip_address=request.remote)
    except Exception:
        pass


async def handle_list(request: Any) -> Any:
    from aiohttp import web
    name, _user, definition = await _mine(request)
    return web.json_response(await asyncio.to_thread(listing, request.app, name, definition))


async def handle_options(request: Any) -> Any:
    from aiohttp import web
    name, _user, definition = await _mine(request)
    return web.json_response(await asyncio.to_thread(options, request.app, name, definition))


def _made(app: Any, name: str, definition: Mapping[str, Any], body: Any, by: Mapping[str, str]) -> Dict[str, Any]:
    return store(app, name).create(prepare(app, name, definition, body) if isinstance(body, Mapping) else body, by)


def _changed(app: Any, name: str, definition: Mapping[str, Any], aid: str, body: Any) -> Dict[str, Any]:
    return store(app, name).change(aid, prepare(app, name, definition, body) if isinstance(body, Mapping) else body)


async def handle_create(request: Any) -> Any:
    from aiohttp import web
    name, user, definition = await _mine(request, change=True)
    body = await _json(request)
    try:
        a = await asyncio.to_thread(_made, request.app, name, definition, body,
                                    {"kind": "person", "name": str(user.get("username") or "").lower()})
    except ro.Invalid as e:
        return _refused(str(e))
    _audit(user, "routine_made", name, request)
    out = await asyncio.to_thread(listing, request.app, name, definition)
    return web.json_response({**out, "id": a["id"]})


async def handle_change(request: Any) -> Any:
    from aiohttp import web
    name, user, definition = await _mine(request, change=True)
    body = await _json(request)
    try:
        a = await asyncio.to_thread(_changed, request.app, name, definition, request.match_info["id"], body)
    except KeyError:
        return _refused("That routine is no longer there.", 404)
    except ro.Invalid as e:
        return _refused(str(e))
    _audit(user, "routine_changed", name, request)
    out = await asyncio.to_thread(listing, request.app, name, definition)
    return web.json_response({**out, "id": a["id"]})


async def handle_delete(request: Any) -> Any:
    from aiohttp import web
    name, user, definition = await _mine(request, change=True)
    if not await asyncio.to_thread(store(request.app, name).delete, request.match_info["id"]):
        return _refused("That routine is no longer there.", 404)
    _audit(user, "routine_deleted", name, request)
    return web.json_response(await asyncio.to_thread(listing, request.app, name, definition))


# ── every routine this person may see, for the one Routines page (7 Dec) ──────────────────────

ALL_PATH = "/api/v2/routines"
RECENT = 3                                        # runs of each routine the list carries, for its state
#: The jobs behind each built-in routine (gateway/agent_runtime.py ROUTINE_JOBS): its last run is theirs.
BUILT_IN_JOBS = {"briefing": ("morning-briefing", "morning-briefing-weekend"), "digest": ("weekly-digest",),
                 "changes": ("changes-daily", "changes-week")}
ASKED_FOR = "A routine someone asked for"          # as the Activity timeline words it (gateway/run_timeline.py view)
LAST_RUNS = "/opt/data/cron/.last_runs.json"      # each job's last run by name (carry_monitor_state.py remember)


def _jobs(runtime: Any, name: str) -> Optional[List[Dict[str, Any]]]:
    """The agent's scheduled jobs as /status lists them (dashboard_api.parse_jobs); None when it did not answer
    (stopped, or not running). Blocking."""
    from gateway import dashboard_api as da
    try:
        jobs = da.parse_jobs(runtime.sbx(name, "export HERMES_HOME=/opt/data; hermes cron list"))
    except Exception:
        return None
    # A job Logos created again (each start, each change of a routine) has no last run of its own; the one before it
    # did (7 Dec: "Not run yet" on a digest that went out on Sunday). Kept by name in the agent's cron folder
    # (infra/agent-jobs/carry_monitor_state.py remember). Only for those: a new one someone asked for may reuse an
    # old name ("reminder") and has not run.
    from gateway import agent_runtime as ar
    if any(not j["last_run"] and j["name"] in ar.MANAGED_JOBS for j in jobs):
        try:
            kept = json.loads(runtime.sbx(name, f"cat {LAST_RUNS} 2>/dev/null || echo '{{}}'").strip().splitlines()[-1])
        except Exception:
            kept = {}
        for j in jobs:
            old = kept.get(j["name"]) if isinstance(kept, dict) and j["name"] else None
            if not j["last_run"] and j["name"] in ar.MANAGED_JOBS and isinstance(old, dict) and old.get("last_run_at"):
                j["last_run"], j["last_ok"] = str(old["last_run_at"]), old.get("last_status") == "ok"
    return jobs


def _timed(runtime: Any, name: str, yours: bool) -> Dict[str, Any]:
    """The "At a time" routines of one agent: its built-in ones as people may set them, the jobs it runs and the
    ones Settings › Permissions paused. For someone who sees the agent only as an admin, a job someone asked for
    is not named (its name may say what it is for), as on the Activity timeline. Blocking."""
    from gateway import dashboard_api as da
    try:
        built_in = da.routines_view(runtime, name)
    except Exception:
        built_in = {}
    jobs = _jobs(runtime, name)
    if jobs is not None and not yours:
        jobs = [j if j["managed"] else {**j, "name": "", "label": ASKED_FOR} for j in jobs]
    try:
        paused = da.routines_paused(runtime, name)
    except Exception:
        paused = []
    return {"built_in": built_in, "jobs": jobs, "paused": paused}


def _spoken(app: Any, name: str, definition: Mapping[str, Any], yours: bool) -> List[Dict[str, Any]]:
    """The "When you say" routines of one agent, each with its last run only. For an admin's view of someone
    else's agent: whether it is on, the kinds of its steps and its last run's outcomes (fixed words), never its
    name, phrases or words. Blocking."""
    if not uses(definition):
        return []
    try:
        rows = listing(app, name, definition)["routines"] if yours else [
            {"id": a["id"], "enabled": a["enabled"], "steps": [{"kind": s["kind"], "by": ro.step_by(s)} for s in a["steps"]],
             "runs": store(app, name).runs(a["id"])} for a in store(app, name).all()]
    except Exception as e:                       # a name the settings folder refuses, a file that cannot be read
        logger.info("routines: %s's could not be listed (%s)", name, type(e).__name__)
        return []
    # ``recent``: the last RECENT runs, for the row's state (a failure behind a later good run still shows); yours only.
    return [{**{k: v for k, v in r.items() if k != "runs"}, "last": (r.get("runs") or [None])[0],
             **({"recent": (r.get("runs") or [])[:RECENT]} if yours else {})} for r in rows]


async def handle_all(request: Any) -> Any:
    """GET /api/v2/routines — every routine this person may see, across agents, for the one Routines page. Read
    only: each change still goes through that agent's own routes (and their check).

    Whose: the Activity timeline's rule (dashboard_api._timeline_scope): the agents that are theirs (their own, and
    the household's agent they share), and, for whoever manages Logos or a household admin for their household,
    every other agent too, seen as an admin (``yours`` false): times, kinds and outcomes, no names someone chose."""
    from aiohttp import web
    from gateway import agent_chat, dashboard_api as da
    user, runtime, viewable, _admin_of = await da._timeline_scope(request)
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    stopped = await asyncio.to_thread(da._stopped, runtime)

    async def one(name: str, owners: Any) -> Dict[str, Any]:
        definition = await asyncio.to_thread(runtime.load, name)
        yours = agent_chat.may_use(owners, user["username"])
        # 7 Dec: the household agent's are changed only by a household admin; its other people see them.
        editable = yours and await da.may_change_routines(request, name, {"definition": definition}, user)
        timed, spoken = await asyncio.gather(asyncio.to_thread(_timed, runtime, name, yours),
                                             asyncio.to_thread(_spoken, request.app, name, definition, yours))
        return {"name": name, "display_name": agent_name(name, definition), "yours": yours, "editable": editable,
                "household": definition.get("role") == "household", "stopped": name in stopped,
                "spoken_ok": uses(definition), "timed": timed, "spoken": spoken}

    agents = await asyncio.gather(*(one(n, o) for n, o in sorted(viewable.items())))
    return web.json_response({"agents": list(agents)})


_tests: set = set()                               # the agent's step of a test run, held until it ends


async def _test_ask(app: Any, agent: str, row: Mapping[str, Any]) -> None:
    """The agent's step of a test run, done as a waiting step is (routine_waits.run_one). Never raises."""
    outcome = "failed"
    try:
        outcome = await routine_waits.run_one(app, row)
        if outcome not in ("done", "skipped"):            # run_one leaves the record for a step it will try again
            why = "the model was not free just now" if outcome == "off" else "the agent could not do it"
            await asyncio.to_thread(store(app, agent).run_step, row["routine"], row["run"], int(row["step"]), "failed", why)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.warning("routines: %s: the agent's step of a test failed (%s)", agent, type(e).__name__)
        await asyncio.to_thread(store(app, agent).run_step, row["routine"], row["run"], int(row["step"]), "failed", "it did not work")


_pressed: Dict[Tuple[str, str], float] = {}
PRESS_GAP = 3.0                                   # seconds: a second press of the same routine at once (two devices) is the same press


async def _run_now(request: Any, name: str, user: Mapping[str, str], definition: Mapping[str, Any], a: Mapping[str, Any],
                   *, hand: bool) -> Any:
    """Run ``a`` now as if its first phrase was said in this person's chat (the same ``start`` as a spoken one), kept in
    its record as ``test`` (the Routines page's Test) or ``hand`` (a button on Home). The agent's step, if it has one, is
    done in a conversation of its own and its answer posted in the chat (routine_waits.run_one). Test posts what the
    routine said in the chat, never on a speaker; a press posts and speaks nothing of what the routine says, in any later
    part either (``hand`` travels in the run's context through waits and timers), and a second press of the same routine
    within ``PRESS_GAP`` seconds answers ``again`` without running it."""
    from aiohttp import web
    import secrets
    who = str(user.get("username") or "")                 # as the speaker and the chat pass it: a timer's owner
    if hand:
        now = time.monotonic()
        for k in [k for k, t0 in _pressed.items() if now - t0 > PRESS_GAP]:
            _pressed.pop(k, None)
        if (name, a["id"]) in _pressed:
            return web.json_response({"reply": "", "run": "", "asked": False, "problems": 0, "steps": 0, "again": True})
        _pressed[(name, a["id"])] = now
    heard = ((a.get("trigger") or {}).get("phrases") or [a["name"]])[0]
    out = await start(request.app, name, definition, a, heard, who=who, test=not hand, hand=hand)
    _audit(user, "routine_pressed" if hand else "routine_tested", name, request, a["id"])
    if out.ask_agent:
        row = {"id": "t" + secrets.token_hex(4), "agent": name, "routine": a["id"], "run": out.run, "step": len(a["steps"]) - 1,
               "name": a["name"], "ask": out.ask_agent, "handover": out.handover, "chat": "", "where": "chat", "who": who,
               "lang": "en", "at": time.time(), "test": True}
        task = asyncio.ensure_future(_test_ask(request.app, name, row))
        _tests.add(task)
        task.add_done_callback(_tests.discard)
    if not hand and out.reply and out.reply != "Done." and not out.ask_agent:     # Test says what the routine said, in the chat
        await asyncio.to_thread(_post, request.app, name, f"Test of “{a['name']}”: {out.reply}", "")
    runs = await asyncio.to_thread(lambda: store(request.app, name).runs(a["id"]))
    mine = next((r for r in runs if r["id"] == out.run), None)
    steps = (mine or {}).get("steps", [])
    problems = sum(1 for s in steps if s.get("outcome") in ("failed", "skipped"))
    asked = bool(out.ask_agent) or any(s.get("outcome") in ("handed", "parked") for s in steps)   # handed over, or waiting for the model
    return web.json_response({"reply": out.reply, "run": out.run, "asked": asked, "problems": problems,
                              "steps": len(steps)})


async def handle_run(request: Any) -> Any:
    """POST …/routines/spoken/<id>/run — Test: a routine you may change, run now (see ``_run_now``)."""
    name, user, definition = await _mine(request, change=True)
    aid = request.match_info["id"]
    a = await asyncio.to_thread(lambda: next((x for x in store(request.app, name).all() if x["id"] == aid), None))
    if a is None:
        return _refused("That routine is no longer there.", 404)
    if not a.get("enabled", True):
        return _refused("It is off. Turn it on to test it.")
    return await _run_now(request, name, user, definition, a, hand=False)


async def handle_press(request: Any) -> Any:
    """POST …/routines/spoken/<id>/press — a button on Home: the routine is run now, exactly as saying its phrase would,
    by anyone who may use the agent (``_mine`` without ``change``: an agent that is theirs, else 404), which is who may
    say the phrase to it. Not "may change": the household agent's people press its routines though only its admin
    changes them. The run is kept with where ``hand`` and audited as ``routine_pressed`` by that person."""
    name, user, definition = await _mine(request)
    aid = request.match_info["id"]
    if not uses(definition):
        return _refused("That routine is no longer there.", 404)
    a = await asyncio.to_thread(lambda: next((x for x in store(request.app, name).all() if x["id"] == aid), None))
    if a is None:
        return _refused("That routine is no longer there.", 404)
    if not a.get("enabled", True):
        return _refused("That routine is off. Turn it on in Routines.")
    return await _run_now(request, name, user, definition, a, hand=True)


WIDGET_JOBS_MAX = 40


JOBS_KEPT = 90.0                                  # seconds an agent's timed jobs are kept (each read is a call into its sandbox)
JOBS_WAIT = 8.0                                   # seconds one agent's jobs may take
_jobs_kept: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}


def forget_jobs(name: str) -> None:
    """An agent's timed jobs changed (removed, paused, renamed): the widget's kept list of them is dropped."""
    _jobs_kept.pop(name, None)


async def _jobs_of(runtime: Any, name: str) -> Optional[List[Dict[str, Any]]]:
    got = _jobs_kept.get(name)
    if got and time.monotonic() - got[0] < JOBS_KEPT:
        return got[1]
    try:
        jobs = await asyncio.wait_for(asyncio.to_thread(_jobs, runtime, name), JOBS_WAIT)
    except Exception:
        return None
    if jobs is not None:
        _jobs_kept[name] = (time.monotonic(), jobs)
    return jobs


async def widget_listing(request: Any) -> Dict[str, Any]:
    """What Home's Routines widget may offer this person, as ``routines``: every "When you say" routine of every agent
    they may use (``on`` says whether it is enabled; pressing one is saying its phrase), and the timed jobs of an agent
    whose routines they may change (their Run now). ``key`` is what a choice keeps: ``<agent>/<id>`` or
    ``job:<agent>/<job>``. Timed jobs cost a call into each agent, so they are listed only when asked for
    (``?jobs=1``, as the chooser does) or when this person has chosen one. ``known``: the agents whose routines were read
    in full, ``jobs_known``: those whose jobs were; a chosen key is gone only when its agent is in the right list and the
    key is not. Read only."""
    from gateway import agent_chat, dashboard_api as da
    user = da._user(request)
    if agent_chat.runtime_of(request.app.get("sandbox_backend")) is None:
        return {"state": "unreachable", "error": "Logos cannot reach its agents just now.", "at": time.time()}
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    visible = await da._visible_agents(request, user["username"])
    mine = await asyncio.to_thread(da.prefs_of, user["id"]) if user.get("id") else {}
    chose = [k for k in (mine.get("routines_home") or []) if isinstance(k, str)]
    want_jobs = bool(request.query.get("jobs")) or any(k.startswith("job:") for k in chose)

    async def one(name: str, info: Mapping[str, Any]) -> Dict[str, Any]:
        definition = info.get("definition") or {}
        shown = agent_name(name, definition)
        rows: List[Dict[str, Any]] = []
        got: Dict[str, Any] = {"rows": rows, "known": False, "jobs_known": False}
        try:
            if uses(definition):
                for x in await asyncio.to_thread(lambda: store(request.app, name).all()):
                    rows.append({"key": f"{name}/{x['id']}", "name": x["name"], "agent": shown, "kind": "say",
                                 "on": bool(x.get("enabled", True))})
            got["known"] = True
        except Exception as e:                                   # one agent's file must not take the widget down
            logger.info("routines: %s's could not be listed for Home (%s)", name, type(e).__name__)
        if want_jobs:
            try:
                if await da.may_change_routines(request, name, info, user):
                    jobs = await _jobs_of(runtime, name)
                    if jobs is not None:
                        got["jobs_known"] = True
                        every = [{"key": f"job:{name}/{j['id']}", "name": j.get("label") or j["name"], "agent": shown, "kind": "job",
                                  "on": bool(j.get("active", True))}
                                 for j in jobs if not j.get("managed") and j.get("name")]
                        # At most WIDGET_JOBS_MAX offered; a chosen one past that is still listed, so it is never taken for gone.
                        rows += every[:WIDGET_JOBS_MAX] + [r for r in every[WIDGET_JOBS_MAX:] if r["key"] in chose]
                else:
                    got["jobs_known"] = True                     # nothing to list: none offered, so none chosen can be kept
            except Exception:
                pass
        return {"name": name, **got}

    got = await asyncio.gather(*(one(n, i) for n, i in sorted(visible.items())))
    return {"state": "ok", "summary": "", "at": time.time(), "routines": [r for g in got for r in g["rows"]],
            "known": [g["name"] for g in got if g["known"]], "jobs_known": [g["name"] for g in got if g["jobs_known"]] if want_jobs else []}


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    routine_waits.register(app)
    app.router.add_get(ALL_PATH, handle_all)
    app.router.add_get(PATH, handle_list)
    app.router.add_get(PATH + "/options", handle_options)
    app.router.add_post(PATH, require_csrf(handle_create))
    app.router.add_post(PATH + "/{id}/run", require_csrf(handle_run))
    app.router.add_post(PATH + "/{id}/press", require_csrf(handle_press))
    app.router.add_put(PATH + "/{id}", require_csrf(handle_change))
    app.router.add_delete(PATH + "/{id}", require_csrf(handle_delete))
