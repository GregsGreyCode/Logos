"""Agent settings in the dashboard (story E6): an agent's personality, model and chat settings,
changed by the people it belongs to (and by whoever manages Logos, or a household admin with agents_all for the
agent's household), then "Restart now".

    GET  /api/v2/agents/{name}/settings                    everything the page shows
    PUT  /api/v2/agents/{name}/settings                    {soul | soul_reset | soul_restore, model,
                                                            display_name, voice_echo, speaker_name, mail_calendar,
                                                            speaker_think, confirm}
    GET  /api/v2/agents/{name}/settings/soul/{version}     one earlier version of the personality
    POST /api/v2/agents/{name}/settings/apply              recreate the sandbox (scripts/logos-agent up)
    GET  /api/v2/agents/{name}/settings/apply              how that is going
    POST /api/v2/agents/{name}/stop | /start               F12: stop the agent and keep it, or start it
    GET  /api/v2/agents/{name}/power                       how that is going, and whether it is stopped

Everything is checked here, whatever the page allowed; the choices are kept outside the repo by
:mod:`gateway.agent_settings`. "Apply" runs ``scripts/logos-agent up <name> --no-model-load``, the
same code path as by hand, in the background: never while the agent is writing a reply (it waits
up to WAIT_IDLE_S for it to finish), one agent at a time, and the model server is left alone (the model
guard loads the model at its window when the agent next asks). See docs/agent-settings.md.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import yaml
from aiohttp import web

import gateway.auth.db as auth_db
from gateway import agent_chat, agent_outages
from gateway.auth import rbac
from gateway import agent_settings as S
from gateway.lib.redact import redact_sensitive_text

logger = logging.getLogger(__name__)

WAIT_IDLE_S = 180.0          # how long "apply" waits for a reply in progress to finish
POLL_S = 5.0
UP_TIMEOUT_S = 600.0
MAX_LINES = 40
RUNNING = ("waiting", "restarting")
CHAT_KEYS = ("display_name", "voice_echo", "speaker_name", "speaker_think")



def _soul_most(runtime, name, agent) -> int:
    """The most characters this agent's SOUL.md may have: it follows the agent's context (agent_runtime.soul_max_chars),
    the context `up` last gave it, as remembered beside the model's window; nothing is asked of the model server."""
    from gateway import agent_runtime as ar
    try:
        seen = json.loads(runtime.model_windows_file().read_text())      # what `up` last gave this agent
        return ar.soul_max_chars(seen.get(f"agent {name}") or (agent.get("model") or {}).get("context_length"))
    except Exception:
        return ar.SOUL_MAX_CHARS

def _speaker_off(env, name) -> bool:
    try:
        from gateway import permission_table
        return bool(permission_table.speaker_off(env, name, "answers"))
    except Exception:
        return False


def _window_view(runtime, name, m, pm, over) -> dict:
    """The context window as the agent has it (10 Dec): ``auto`` when no size was picked (it follows the window the
    model is loaded with, agent_runtime.context_for), ``auto_now`` what that gives with the window last seen,
    ``loaded`` that window, ``running`` what the agent was last started with. Read from what `up` remembered
    (model-windows.json): nothing is asked of the model server."""
    from gateway import local_models as lm
    fixed = pm.get("context_auto") is False
    out = {"auto": not fixed and not (over.get("model") or {}).get("context_length"), "auto_offered": not fixed,
           "auto_now": 0, "loaded": 0, "running": 0}
    try:
        seen = json.loads(runtime.model_windows_file().read_text())
        key = f"{lm.server(m)} {m.get('default')}"
        out["loaded"] = int(seen.get(key) or 0)
        out["auto_now"] = int(lm.auto_context(out["loaded"], int(seen.get(f"{key} slots") or 0)) or 0)
        out["running"] = int(seen.get(f"agent {name}") or 0)
    except Exception:
        pass
    return out


def _err(status: int, error: str, message: str = "", **extra) -> web.Response:
    return web.json_response({"error": error, "message": message, **extra}, status=status)


def _runtime(request: web.Request):
    return agent_chat.runtime_of(request.app.get("sandbox_backend"))


async def _agent(request: web.Request):
    """(name, owners, user, runtime) for an agent this person may change: one they may use, or any shown agent for
    whoever manages Logos, or any agent of their household for a household admin (``request["agent_household"]``: the
    agent's household, as the server works it out). Anything else is a 404, as for the agent's other pages."""
    from gateway import dashboard_api as d, households_api
    user = d._user(request)
    name = request.match_info["name"]
    runtime = _runtime(request)
    if runtime is None:
        raise web.HTTPServiceUnavailable(text='{"error":"no_backend"}', content_type="application/json")
    shown = await asyncio.to_thread(agent_chat.sync_definitions, runtime, auth_db)
    home = households_api.agent_household(await households_api.where_for(request.app, user), name) if name in shown else None
    request["agent_household"] = home
    if name not in shown or not (agent_chat.may_use(shown[name], user["username"])
                                 or rbac.is_admin(user, "agents_all", household=home)):
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    return name, shown[name], user, runtime


# ── what is set where ────────────────────────────────────────────────────────────────────────

def locked(runtime: Any, name: str) -> Dict[str, str]:
    """Settings this machine's own agents/*.local.yaml files fix (they win over the dashboard)."""
    from gateway import agent_runtime as ar
    path = runtime.definition_path(name)
    out: Dict[str, str] = {}
    for local in (path.with_name(ar.ALL_LOCAL), path.with_suffix(".local.yaml")):
        try:
            data = (yaml.safe_load(local.read_text()) or {}) if local.exists() else {}
        except (OSError, yaml.YAMLError):
            data = {}
        if not isinstance(data, dict):
            continue
        why = f"Set on this machine in agents/{local.name}, which comes first."
        for key in (*CHAT_KEYS, "subagents", "web_confirm", "timezone", "session_reset", "consolidation"):
            if key in data:
                out[key] = why
        if "consolidate" in (data.get("schedules") or {}):
            out["consolidation"] = why
        if "speaker_wake" in data:
            out["speaker_name"] = why
        model = data.get("model") or {}
        if isinstance(model, dict) and ("default" in model or "context_length" in model):
            out["model"] = why
        mail = data.get("mail") or {}
        if isinstance(mail, dict) and "calendar" in mail:
            out["mail_calendar"] = why
    return out


def _reads_web(definition: Mapping[str, Any]) -> bool:
    from gateway import web_host
    return web_host.uses_web(definition)


def mail_calendar_person(definition: Mapping[str, Any]) -> str:
    """C6 (Settings › Email): the person whose new email may become calendar suggestions, when the agent reads
    their mail and has their calendar; "" when the switch does not apply to this agent."""
    mail, cal = definition.get("mail") or {}, definition.get("calendar") or {}
    if not (isinstance(mail, dict) and isinstance(cal, dict)):
        return ""
    if mail.get("enabled") and mail.get("person") and cal.get("enabled") and cal.get("person"):
        return str(mail["person"])
    return ""


def mail_calendar_view(runtime: Any, name: str) -> Optional[dict]:
    """The "Calendar events from email" switch for one agent, or None when it does not apply. Blocking."""
    from gateway import agent_runtime as ar
    agent, plain = runtime.load(name), runtime.load(name, settings=False)
    person = mail_calendar_person(agent)
    if not person:
        return None
    return {"agent": name, "person": person, "value": ar.mail_calendar(agent),
            "default": bool((plain.get("mail") or {}).get("calendar")),
            "locked": locked(runtime, name).get("mail_calendar"), "pending": S.pending(runtime.env, name),
            "lowered": mail_calendar_lowered(runtime.env, name)}


def mail_calendar_lowered(env: Mapping[str, str], name: str) -> bool:
    """Whoever manages Logos turned this agent's calendar events from email off in Settings › Permissions (its Calendar
    cell, or its reading altogether): the lower of the two wins, so this switch then does nothing until it is turned
    back on there. The page says so beside the switch."""
    try:
        from gateway import permission_table
        cells = permission_table.overrides(env).get(name) or {}
    except Exception:
        return False
    return cells.get("calendar.from_email") == "none" or cells.get("email.read") == "none"


def mail_drafts_lowered(env: Mapping[str, str], name: str) -> bool:
    """Whoever manages Logos lowered this agent's "Save drafts in the mailbox" in Settings › Permissions (to Suggest:
    drafts in the chat only; to No access; or its reading altogether): the person's own "Let it save drafts here"
    switches then do nothing, so Settings › Email shows them off and greyed. What they chose is kept."""
    try:
        from gateway import permission_table
        cells = permission_table.overrides(env).get(name) or {}
    except Exception:
        return False
    return cells.get("email.draft") in ("none", "suggest") or cells.get("email.read") == "none"


def listing(runtime: Any, definition: Mapping[str, Any]) -> Optional[dict]:
    """The model server's list of models (a GET; nothing is loaded), or None when it does not answer."""
    from gateway import local_models
    base = local_models.server(definition.get("model") or {})
    if not base:
        return None
    try:
        return local_models.listing_v0(runtime.runner.http, base)
    except Exception:
        return None


def _others(runtime: Any, name: str) -> Dict[str, Mapping[str, Any]]:
    """The other agents' model blocks (they share the model server)."""
    out = {}
    for other in runtime.defined():
        if other == name:
            continue
        try:
            d = runtime.load(other)
        except Exception:
            continue
        if d.get("sandbox", True) is not False and d.get("dashboard") is not False:
            out[other] = d.get("model") or {}
    return out


def _speaks(definition: Mapping[str, Any]) -> bool:
    """Whether the agent may answer on the house speaker: one set up for it, or (28 Nov: "should we
    have it be dynamic") any agent with people of its own while the speaker's wake words are on, so a name
    chosen in Logos (Settings or the agent's own set_my_name) becomes its wake word too."""
    from gateway import tts_host, wake_host
    if wake_host.uses_wake(definition) or tts_host.uses_speaker(definition):
        return True
    owners = definition.get("owners")
    try:
        on = wake_host.settings() is not None
    except Exception:                    # a broken speaker file: as if off
        on = False
    return bool(on and owners and definition.get("sandbox", True) is not False)


def _taken_wake_words(runtime: Any, name: str, people: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """Wake words (:func:`S.wake_key`) other agents use, and the people's names (so "Hey Alex" never
    wakes an agent) -> who has them."""
    from gateway import wake_host
    taken = {}
    for person, shown in (people or {}).items():
        for phrase in (person, f"Hey {person}"):
            if S.wake_key(phrase):
                taken.setdefault(S.wake_key(phrase), shown)
    for other in runtime.defined():
        if other == name:
            continue
        try:
            d = runtime.load(other)
        except Exception:
            continue
        for p in wake_host.phrases_of(other, d):
            taken[S.wake_key(p["phrase"])] = str(d.get("display_name") or other)
    return taken


def people_names(env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """Every person's names (username, display name, its first word) -> their display name: an
    agent is never called what a person is called. Blocking; {} when the accounts cannot be read."""
    from gateway import agent_runtime as ar
    rows: List[Mapping[str, Any]] = []
    try:
        rows = list(auth_db.list_users(page=1, limit=1000)[0])
    except Exception as e:
        logger.info("agent names: the accounts could not be read (%s)", type(e).__name__)
    try:
        rows += ar.household_members(os.environ if env is None else env)
    except Exception:
        pass
    out: Dict[str, str] = {}
    for r in rows:
        shown = str(r.get("display_name") or r.get("username") or "").strip()
        for n in (r.get("username"), r.get("display_name"), shown.split()[0] if shown else ""):
            n = str(n or "").strip()
            if n:
                out.setdefault(n, shown or n)
    return out


def taken_names(runtime: Any, name: str, people: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """What the other agents are called (name, display name, speaker name, Matrix name) and what the
    people are called, as :func:`S.name_key` -> who. Blocking."""
    taken: Dict[str, str] = {}
    for n, shown in (people or {}).items():
        if S.name_key(n):
            taken.setdefault(S.name_key(n), shown)
    for other in runtime.defined():
        if other == name:
            continue
        try:
            d = runtime.load(other)
        except Exception:
            continue
        shown = str(d.get("display_name") or other)
        mx = str((d.get("matrix") or {}).get("display_name") or "")
        for n in (other, d.get("display_name"), d.get("speaker_name"), mx):
            if n and S.name_key(str(n)):
                taken[S.name_key(str(n))] = shown
    return taken


def set_names(runtime: Any, name: str, plain: Mapping[str, Any], current: Mapping[str, Any],
              lock: Mapping[str, str], new: Dict[str, Any], values: Mapping[str, Any],
              people: Optional[Mapping[str, str]] = None) -> List[str]:
    """The one place an agent's names are checked and set, for its people (Agents › Settings) and
    for the agent itself (``set_my_name``, gateway/agent_rename.py). ``values`` may hold
    ``display_name`` and ``speaker_name``; ``new`` (a copy of the overlay) is changed in place.
    Returns the keys that change. Raises :class:`S.Invalid` saying why not, with ``new`` untouched."""
    out = dict(new)
    if "display_name" in values:
        if lock.get("display_name"):
            raise S.Invalid(lock["display_name"])
        value = S.check_display_name(values["display_name"])
        if S.name_key(value) != S.name_key(str(current.get("display_name") or name)):
            S.check_not_taken(value, taken_names(runtime, name, people))
        if value == str(plain.get("display_name") or name):
            out.pop("display_name", None)
        else:
            out["display_name"] = value
    if "speaker_name" in values:
        if lock.get("speaker_name"):
            raise S.Invalid(lock["speaker_name"])
        if not _speaks(plain):
            raise S.Invalid("This agent does not speak on the house speaker.")
        value = S.check_speaker_name(values["speaker_name"], _taken_wake_words(runtime, name, people))
        if S.name_key(value) != S.name_key(str(current.get("speaker_name") or "")):
            S.check_not_taken(value, taken_names(runtime, name, people))
        if value == str(plain.get("speaker_name") or ""):
            out.pop("speaker_name", None)
            out.pop("speaker_wake", None)
        else:
            # "Hey <name>" only: a bare name wakes the speaker by accident too easily.
            out["speaker_name"], out["speaker_wake"] = value, [f"Hey {value}"]
    changed = sorted(k for k in set(out) | set(new) if out.get(k) != new.get(k))
    new.clear()
    new.update(out)
    return changed


def _tidy_time(runtime: Any, name: str, agent: Mapping[str, Any]) -> Optional[str]:
    """When the nightly tidy-up of this agent's brain runs ("01:30"), as its jobs are made (agent_runtime._make_jobs);
    None when it is not one time every night."""
    from gateway import agent_slots
    try:
        slot = runtime.slot(name, agent)
    except Exception:
        slot = 0
    return S.nightly_time(agent_slots.job_schedule(agent, "consolidate", "0 3 * * *", slot,
                                                   (agent.get("consolidation") or {}).get("schedule")))


def day_view(runtime: Any, name: str, agent: Mapping[str, Any], plain: Mapping[str, Any], lock: Mapping[str, str]) -> dict:
    """Day and night (16 Dec), for whoever manages Logos: its clock, when a new conversation starts, the nightly
    tidy-up of its brain. Each with what its definition says, and whether this machine's files fix it."""
    def reset(a: Mapping[str, Any]) -> dict:
        r = a.get("session_reset") or {}
        return {"on": str(r.get("mode") or "none") != "none", "hour": int(r.get("at_hour") or 0)}

    def tidy(a: Mapping[str, Any]) -> dict:
        return {"on": bool((a.get("consolidation") or {}).get("enabled", True)), "time": _tidy_time(runtime, name, a)}
    return {"timezone": {"value": str(agent.get("timezone") or "UTC"), "default": str(plain.get("timezone") or "UTC"),
                         "locked": lock.get("timezone")},
            "session_reset": {**reset(agent), "default": reset(plain), "locked": lock.get("session_reset")},
            "tidy": {**tidy(agent), "default": tidy(plain), "locked": lock.get("consolidation")}}


def settings_view(runtime: Any, name: str, owners: Optional[List[str]], models: Optional[dict],
                  manager: bool = False, floor: Optional[dict] = None) -> dict:
    """Everything the Settings page shows for one agent. Blocking. ``manager``: for whoever manages Logos, who also
    sees the Sub-agents switch (9 Dec; docs/subagents.md)."""
    from gateway import agent_runtime as ar, wake_host
    env = runtime.env
    agent, plain = runtime.load(name), runtime.load(name, settings=False)
    lock = locked(runtime, name)
    own = S.own_soul(runtime.repo, env, agent)
    total = len(runtime.soul_text(agent))
    m, pm = agent.get("model") or {}, plain.get("model") or {}
    over = S.overlay(env, name)
    chat: Dict[str, Any] = {"display_name": {"value": str(agent.get("display_name") or name),
                                             "default": str(plain.get("display_name") or name),
                                             "locked": lock.get("display_name")}}
    if agent.get("voice"):
        chat["voice_echo"] = {"value": bool(agent.get("voice_echo")), "default": bool(plain.get("voice_echo")),
                              "locked": lock.get("voice_echo")}
    if _speaks(plain):
        chat["speaker_name"] = {"value": str(agent.get("speaker_name") or ""), "default": str(plain.get("speaker_name") or ""),
                                "locked": lock.get("speaker_name"),
                                # "Answers at the speaker" turned off in Settings › Permissions: the name wakes nothing.
                                "off": _speaker_off(env, name),
                                "wake": [p["phrase"] for p in wake_host.phrases_of(name, agent)]}
        # Think before answering at the speaker (3 Dec): read by Logos each turn, so no restart.
        from gateway import voice_converse
        chat["speaker_think"] = {"value": voice_converse.think_mode(agent),
                                 "default": voice_converse.think_mode(plain), "locked": lock.get("speaker_think")}
    return {
        "name": name, "display_name": str(agent.get("display_name") or name),
        "shared": owners is None or len(owners) > 1,
        "soul": {"text": own, "default": S.default_soul(runtime.repo, agent), "custom": S.soul_file(env, name) is not None,
                 "limit": S.SOUL_LIMIT, "total": total, "total_limit": _soul_most(runtime, name, agent),
                 "history": S.history(env, name)},
        "changes": S.changes(env, name),
        "model": {"default": str(m.get("default") or ""), "context_length": int(m.get("context_length") or 0),
                  "vision": bool(m.get("vision")), "local": m.get("provider") == "lmstudio",
                  "definition": {"default": str(pm.get("default") or ""), "context_length": int(pm.get("context_length") or 0)},
                  **_window_view(runtime, name, m, pm, over),
                  "custom": "model" in over, "locked": lock.get("model"),
                  "server_up": models is not None, "choices": S.model_choices(models) if models is not None else [],
                  "context_choices": list(S.CONTEXT_CHOICES), "floor": floor},
        "chat": chat,
        **({"subagents": {"value": agent.get("subagents") is True, "default": plain.get("subagents") is True,
                          "locked": lock.get("subagents")}} if manager else {}),
        **({"day": day_view(runtime, name, agent, plain, lock)} if manager else {}),
        # After reading the web (10 Dec; docs/web-confirm.md): only for an agent that has the web tools at all.
        **({"web_confirm": {"value": ar.web_confirm(agent), "default": ar.web_confirm(plain),
                            "locked": lock.get("web_confirm")}} if _reads_web(plain) else {}),
        "mail_calendar": mail_calendar_view(runtime, name),
        "pending": waits(runtime, name, agent),
    }


def waits(runtime: Any, name: str, agent: Mapping[str, Any]) -> bool:
    """Something it was not set up with yet: a setting saved here, or its household's house rules (changed, or it is
    in another household now). Blocking."""
    from gateway import house_rules, households
    return S.pending(runtime.env, name) or \
        house_rules.version(house_rules.of_agent(runtime, agent, households)) != S.house_applied(runtime.env, name)


def change(runtime: Any, name: str, body: Mapping[str, Any], by: str, models: Optional[dict],
           people: Optional[Mapping[str, str]] = None, admin: bool = False, manager: bool = False,
           floor: Optional[Mapping[str, Any]] = None) -> dict:
    """Check every change in ``body`` first, then keep them all. Blocking. ``admin``: ``by`` manages Logos or is an
    admin of the agent's household. ``manager``: ``by`` manages Logos (the Sub-agents switch is theirs alone).

    Returns {"changed": [...], "warnings": [...]} or, when a warning must be agreed to and
    ``body.confirm`` is not set, {"confirm": [...warnings]} with nothing kept."""
    from gateway import agent_runtime as ar, model_gateway
    env = runtime.env
    agent, plain = runtime.load(name), runtime.load(name, settings=False)
    lock = locked(runtime, name)
    over = S.overlay(env, name)
    new = json.loads(json.dumps(over))
    changed: List[str] = []
    warnings: List[dict] = []

    def refuse_locked(key: str) -> None:
        if lock.get(key):
            raise S.Invalid(lock[key])

    soul_op = None
    if "soul" in body:
        text = S.check_soul(body["soul"], redact_sensitive_text)
        soul_op = ("save", text, "edited")
    elif body.get("soul_reset"):
        soul_op = ("reset",)
    elif body.get("soul_restore"):
        text = S.check_soul(S.history_text(env, name, str(body["soul_restore"])), redact_sensitive_text)
        soul_op = ("save", text, "restored")
    if soul_op and soul_op[0] == "save":
        own = S.own_soul(runtime.repo, env, agent)
        total = len(runtime.soul_text(agent)) - len(own.rstrip()) + len(soul_op[1].rstrip())
        most = _soul_most(runtime, name, agent)
        if total > most:
            raise S.Invalid(f"With the shared rules that comes to {total:,} characters; the most is {most:,}. Shorten it.")

    names = {k: body[k] for k in ("display_name", "speaker_name") if k in body}
    if names:
        set_names(runtime, name, plain, agent, lock, new, names, people)
    if "voice_echo" in body:
        refuse_locked("voice_echo")
        if not agent.get("voice"):
            raise S.Invalid("This agent does not take voice notes.")
        if not isinstance(body["voice_echo"], bool):
            raise S.Invalid("Voice note text is on or off.")
        if body["voice_echo"] == bool(plain.get("voice_echo")):
            new.pop("voice_echo", None)
        else:
            new["voice_echo"] = body["voice_echo"]
    if "speaker_think" in body:
        from gateway import voice_converse
        refuse_locked("speaker_think")
        if not _speaks(plain):
            raise S.Invalid("This agent does not speak on the house speaker.")
        if body["speaker_think"] not in voice_converse.THINK_CHOICES:
            raise S.Invalid("Think before answering is Only when asked or Always.")
        if body["speaker_think"] == voice_converse.think_mode(plain):
            new.pop("speaker_think", None)
        else:
            new["speaker_think"] = body["speaker_think"]
    if "subagents" in body:
        # Sub-agents hold the one shared model for a long turn, so not every person an agent belongs to may turn
        # them on: whoever manages Logos only. The limits stay Logos's own (agent_runtime.SUBAGENTS).
        if not manager:
            raise S.Invalid("Only whoever manages Logos can change this.")
        refuse_locked("subagents")
        if not isinstance(body["subagents"], bool):
            raise S.Invalid("Sub-agents is on or off.")
        if body["subagents"] == (plain.get("subagents") is True):
            new.pop("subagents", None)
        else:
            new["subagents"] = body["subagents"]
    # Day and night (16 Dec): whoever manages Logos only. They move when the agent uses the one shared model at night,
    # and a wrong clock moves every job it has.
    if any(k in body for k in ("timezone", "session_reset", "tidy")) and not manager:
        raise S.Invalid("Only whoever manages Logos can change this.")
    if "timezone" in body:
        refuse_locked("timezone")
        if not S.valid_timezone(body["timezone"]):
            raise S.Invalid("That is not a timezone this machine knows.")
        if body["timezone"] == str(plain.get("timezone") or "UTC"):
            new.pop("timezone", None)
        else:
            new["timezone"] = body["timezone"]
    if "session_reset" in body:
        refuse_locked("session_reset")
        want = body["session_reset"]
        hour = want.get("hour") if isinstance(want, dict) else None
        if not isinstance(want, dict) or not isinstance(want.get("on"), bool) \
                or isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23:
            raise S.Invalid("A new conversation each day is on or off, at an hour from 0 to 23.")
        pr = plain.get("session_reset") or {}
        block = {"mode": "daily" if want["on"] else "none", "at_hour": hour}
        if block["mode"] == str(pr.get("mode") or "none") and (not want["on"] or hour == int(pr.get("at_hour") or 0)):
            new.pop("session_reset", None)
        else:
            new["session_reset"] = block
    if "tidy" in body:
        refuse_locked("consolidation")
        want = body["tidy"]
        if not isinstance(want, dict) or not isinstance(want.get("on"), bool):
            raise S.Invalid("The nightly tidy-up is on or off.")
        block: Dict[str, Any] = {}
        if want["on"] != bool((plain.get("consolidation") or {}).get("enabled", True)):
            block["enabled"] = want["on"]
        if want.get("time") and want["time"] != _tidy_time(runtime, name, plain):
            block["schedule"] = S.nightly_schedule(want["time"])
        if block:
            new["consolidation"] = block
        else:
            new.pop("consolidation", None)
    if "web_confirm" in body:
        # Anyone the agent belongs to (whoever may change its other settings): the yes it asks for is theirs, and it
        # guards their own things. Whoever manages Logos can fix it in agents/<name>.local.yaml (then locked here).
        refuse_locked("web_confirm")
        if not _reads_web(plain):
            raise S.Invalid("This agent does not read the web.")
        if not isinstance(body["web_confirm"], bool):
            raise S.Invalid("Ask after reading the web is on or off.")
        if body["web_confirm"] == ar.web_confirm(plain):
            new.pop("web_confirm", None)
        else:
            new["web_confirm"] = body["web_confirm"]
    if "mail_calendar" in body:
        # C6, from Settings › Email: the person whose mail it is, whoever manages Logos or an admin of the agent's
        # household (``admin``; not another owner of a shared agent: it is about that person's mail).
        refuse_locked("mail_calendar")
        person = mail_calendar_person(agent)
        if not person:
            raise S.Invalid("This agent does not read a person's email with their calendar.")
        if not admin and by.strip().lower() != person.strip().lower():
            raise S.Invalid("Only the person whose email it is, or your household's admin, can change this.")
        if not isinstance(body["mail_calendar"], bool):
            raise S.Invalid("Calendar events from email is on or off.")
        if body["mail_calendar"] == bool((plain.get("mail") or {}).get("calendar")):
            new.pop("mail", None)
        else:
            new["mail"] = {"calendar": body["mail_calendar"]}
    if "model" in body:
        refuse_locked("model")
        if (plain.get("model") or {}).get("provider") != "lmstudio":
            raise S.Invalid("This agent's model is not on the local model server, so it is not changed here.")
        if models is None:
            raise S.Invalid("The model server is not answering, so the models cannot be checked. Try again when it is on.")
        block, warns = S.check_model(body["model"], S.model_choices(models), agent.get("model") or {},
                                     _others(runtime, name), floor=floor)
        warnings += warns
        pm = plain.get("model") or {}
        if block["default"] == str(pm.get("default") or ""):
            block.pop("vision")                  # the definition's own model: it says whether it sees
            # Nothing kept when the window follows the model (10 Dec), or, for a definition that fixes its own
            # (context_auto: false), when the size is the definition's. A size picked otherwise is kept even when
            # it equals the definition's number: that number is only a fallback, not what the agent runs with.
            if "context_length" not in block or (pm.get("context_auto") is False
                                                 and block["context_length"] == int(pm.get("context_length") or 0)):
                block = {}
        if block:
            new["model"] = block
        else:
            new.pop("model", None)
        merged = json.loads(json.dumps(plain))
        ar.merge(merged, {"model": new.get("model") or {}})
        try:
            model_gateway.require_local_only(name, merged)
        except ValueError as e:
            raise S.Invalid(str(e))

    needs = [w for w in warnings if w.get("confirm")]
    if needs and not body.get("confirm"):
        return {"confirm": warnings}

    if new != over:
        changed += sorted(k for k in set(new) | set(over) if new.get(k) != over.get(k))
        S.save_overlay(env, name, new)
    if soul_op:
        row = (S.save_soul(env, runtime.repo, agent, soul_op[1], by, soul_op[2]) if soul_op[0] == "save"
               else S.reset_soul(env, runtime.repo, agent, by))
        if row is not None:
            changed.append("soul")
    return {"changed": changed, "warnings": warnings}


# ── telling the agent's people (4 Dec) ──────────────────────────────────────────────────────────────────────────

def people_of(runtime: Any, name: str, owners: Optional[List[str]]) -> List[str]:
    """Everyone the agent belongs to: its owners; for one open to everyone (the household agent), its household's
    members. Blocking."""
    from gateway import households as hh, permission_notices as pn
    if owners is not None:
        return sorted({str(o).strip().lower() for o in owners if str(o).strip()})
    from gateway.permissions import load_agents
    agents = load_agents(runtime)
    return pn.members_of(runtime.env, agents, hh.agent_home(agents.get(name) or {}))


async def tell_people(app: Any, runtime: Any, name: str, owners: Optional[List[str]], user: Mapping[str, str],
                      changed: Optional[List[str]] = None, action: str = "") -> int:
    """A save or a stop/start: kept in the agent's change log (who, when, what kind), and its other people told
    (permission_notices.agent_change: a notification, and a phone alert at Alert). Never raises; returns how many
    people were told."""
    try:
        await asyncio.to_thread(S.log_change, runtime.env, name, str(user.get("username") or ""),
                                str(user.get("display_name") or ""), list(changed or []), action)
    except Exception as e:
        logger.warning("agent settings: the change was not logged: %s", type(e).__name__)
    try:
        from gateway import permission_notices as pn
        people = await asyncio.to_thread(people_of, runtime, name, owners)
        shown = str((await asyncio.to_thread(runtime.load, name)).get("display_name") or name)
        notices = pn.agent_change(name, shown, people, user, changed or (), action)
        for m in notices.values():
            m["room"] = f"agent-change-{name}"
        return await pn.tell(app, notices, runtime.env)
    except Exception as e:
        logger.warning("agent settings: the agent's people were not told: %s", type(e).__name__)
        return 0


# ── handlers ─────────────────────────────────────────────────────────────────────────────────

async def floor_of(app: Any, name: str, definition: Mapping[str, Any]) -> Optional[dict]:
    """What this agent's window must hold (docs/models-page.md, "Fixed prompt size"): {fixed, estimated, context_min,
    context_comfortable, window_min, window_comfortable}, from the size of its own requests' fixed part; None when it
    is not known."""
    from gateway import model_fit, model_stats
    stats = app.get("model_stats")
    if stats is None:
        return None
    try:
        est = await model_stats.estimates(app)
        shown = str(definition.get("display_name") or name)
        f = stats.floor_of(name, est) or stats.floor_of(shown, est)
    except Exception:
        return None
    if not f:
        return None
    n = model_fit.window_need(f["need_fixed"])
    return {"fixed": n["fixed"], "estimated": bool(f["estimated"]), **{k: n[k] for k in (
        "context_min", "context_comfortable", "window_min", "window_comfortable")}} if n else None


async def handle_settings(request: web.Request) -> web.Response:
    name, owners, user, runtime = await _agent(request)
    jobs = request.app.setdefault("agent_settings_jobs", {})
    definition = await asyncio.to_thread(runtime.load, name)
    # The model server's list, kept for 20 s: an AI computer that is off can take seconds to not answer.
    cache = request.app.setdefault("agent_settings_models", {})
    base = str((definition.get("model") or {}).get("base_url") or "")
    hit = cache.get(base)
    if hit and time.monotonic() - hit[0] < 20 and not (request.method == "PUT" and hit[1] is None):
        models = hit[1]
    else:
        models = await asyncio.to_thread(listing, runtime, definition)
        cache[base] = (time.monotonic(), models)
    floor = await floor_of(request.app, name, definition)
    if request.method == "GET":
        view = await asyncio.to_thread(settings_view, runtime, name, owners, models, rbac.is_logos_admin(user), floor)
        # Whether it runs, and Stop or Start: the agents list has it only for the reader's own agents.
        state = (await asyncio.to_thread(states_of, request.app, runtime, [name])).get(name)
        return web.json_response({**view, "apply": apply_view(jobs.get(name)), "state": state,
                                  "can_power": may_power(owners, user, request.get("agent_household"))})
    if (jobs.get(name) or {}).get("state") in RUNNING:
        return _err(409, "restarting", "The agent is restarting. Change it again once it is back.")
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict) or not body:
        return _err(400, "bad_request", "Nothing to change.")
    people = await asyncio.to_thread(people_names, runtime.env) if "display_name" in body or "speaker_name" in body else {}
    before = await asyncio.to_thread(runtime.load, name)
    was_pending = await asyncio.to_thread(S.pending, runtime.env, name)
    try:
        done = await asyncio.to_thread(change, runtime, name, body, user["username"], models, people,
                                       rbac.is_admin(user, "agents_all", household=request.get("agent_household")),
                                       rbac.is_logos_admin(user), floor)
    except S.Invalid as e:
        return _err(400, "invalid", str(e))
    if "confirm" in done:
        return _err(409, "confirm", "Check these first.", warnings=done["confirm"])
    if done["changed"]:
        auth_db.write_audit_log(user["id"], "agent_settings", target_type="agent", target_id=name,
                                metadata={"changed": done["changed"]}, ip_address=request.remote)
        logger.info("agent settings: %s changed %s for %s", user["username"], ", ".join(done["changed"]), name)
        await tell_people(request.app, runtime, name, owners, user, changed=done["changed"])
    if set(done["changed"]) & {"display_name", "speaker_name"}:
        # A new name is used at once, as when the agent renames itself (gateway/agent_rename.py):
        # Matrix, the wake words, the dashboard; the rest of the settings wait for the restart.
        from gateway import agent_rename
        only_names = set(done["changed"]) <= set(agent_rename.NAME_KEYS)
        await agent_rename.apply_live(request.app, runtime, name, before, by=user["username"],
                                      mark_applied=only_names and not was_pending)
    view = await asyncio.to_thread(settings_view, runtime, name, owners, models, rbac.is_logos_admin(user), floor)
    return web.json_response({**view, "apply": apply_view(jobs.get(name)), "changed": done["changed"], "warnings": done["warnings"]})


async def handle_soul_version(request: web.Request) -> web.Response:
    name, _owners, _user, runtime = await _agent(request)
    try:
        text = await asyncio.to_thread(S.history_text, runtime.env, name, request.match_info["version"])
    except S.Invalid as e:
        return _err(404, "not_found", str(e))
    return web.json_response({"text": text})


def job_view(job: Optional[Mapping[str, Any]]) -> dict:
    if not job:
        return {"state": "idle"}
    end = job.get("finished") or time.time()
    return {k: job.get(k) for k in ("state", "message", "started", "finished", "by")} | {
        "seconds": int(end - job["started"]), "lines": list(job.get("lines") or [])[-12:]}


def apply_view(job: Optional[Mapping[str, Any]]) -> dict:
    """The agent's restart as its own settings page is shown it. One asked for in Settings › Permissions
    (gateway/permission_restart.py) is marked ``permissions``, with its household: while it only waits for the agent
    to be idle its state is "queued", which this page says and can stop (7 Dec: it showed nothing of it)."""
    view = job_view(job)
    if job and job.get("permissions"):
        view.update(permissions=True, household=job.get("household"))
    return view


async def is_busy(app: web.Application, runtime: Any, name: str) -> bool:
    """Is the agent in the middle of a reply? Its own conversations say (as for the logo's
    "working"); when it cannot be asked, any reply the model guard is writing counts."""
    from gateway import dashboard_api as d
    links = app.get("agent_links")
    if links is not None:
        try:
            return await d.agent_is_working(await links.client(name), time.time())
        except Exception as e:
            logger.info("agent settings: could not ask %s whether it is busy: %s", name, type(e).__name__)
    progress = await asyncio.to_thread(d.model_progress, runtime)
    return bool(progress.get("live"))


async def run_up(runtime: Any, name: str, job: dict, extra: tuple = (), reason: str = "settings") -> int:
    """``scripts/logos-agent up <name> --no-model-load``, its output into ``job["lines"]``. ``extra``: further
    arguments (the Permissions page passes ``--permissions-as-built`` to put an agent back). ``reason``: why Logos
    restarts it, for the marker and the outage history (gateway/agent_outages.py REASONS)."""
    script = Path(runtime.repo) / "scripts" / "logos-agent"
    env = {**os.environ, **({} if runtime.env is os.environ else dict(runtime.env)), "LOGOS_RESTART_REASON": reason}
    proc = await asyncio.create_subprocess_exec(
        sys.executable, str(script), "up", name, "--no-model-load", *extra, cwd=str(runtime.repo), env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)

    async def read() -> None:
        async for raw in proc.stdout:
            line = redact_sensitive_text(raw.decode(errors="replace").rstrip())[:300]
            if line:
                job["lines"] = (job["lines"] + [line])[-MAX_LINES:]
    try:
        await asyncio.wait_for(read(), UP_TIMEOUT_S)
    except asyncio.TimeoutError:
        proc.kill()
        job["lines"].append("Stopped waiting after ten minutes.")
    return await proc.wait()


async def _apply(app: web.Application, runtime: Any, name: str, job: dict, user: Mapping[str, str], ip: Any) -> None:
    shown = str((await asyncio.to_thread(runtime.load, name)).get("display_name") or name)
    try:
        deadline = time.monotonic() + WAIT_IDLE_S
        while await is_busy(app, runtime, name):
            if time.monotonic() > deadline:
                job.update(state="failed", message=f"{shown} was still answering after {int(WAIT_IDLE_S // 60)} minutes, "
                                                   "so it was not restarted. Your settings are saved: try again in a while.")
                return
            job.update(state="waiting", message=f"Waiting for {shown} to finish its reply…")
            await asyncio.sleep(POLL_S)
        job.update(state="restarting", message=f"Recreating {shown}: about a minute without replies.")
        rc = await run_up(runtime, name, job)
        if rc == 0:
            job.update(state="done", message=f"{shown} is back, with the new settings.")
        else:
            job.update(state="failed", message=f"{shown} did not come back cleanly. The details are below; "
                                               "your settings are saved.")
        for key in ("models_overview", "activity_cache"):
            app.pop(key, None)
    except Exception as e:
        logger.exception("agent settings: applying for %s failed", name)
        job.update(state="failed", message=f"It did not work ({type(e).__name__}). Your settings are saved.")
    finally:
        job["finished"] = time.time()
        auth_db.write_audit_log(user["id"], "agent_restart", target_type="agent", target_id=name,
                                metadata={"result": job["state"], "seconds": int(job["finished"] - job["started"])},
                                ip_address=ip)


async def handle_apply(request: web.Request) -> web.Response:
    name, _owners, user, runtime = await _agent(request)
    jobs = request.app.setdefault("agent_settings_jobs", {})
    if request.method == "GET":
        return web.json_response(apply_view(jobs.get(name)))

    def busy() -> Optional[web.Response]:
        other = next((n for d in (jobs, request.app.get("agent_power_jobs") or {}) for n, j in d.items()
                      if j.get("state") in RUNNING), None)
        # `up` also refreshes the shared services (gateway, guard, wake words): one at a time.
        return _err(409, "busy", "An agent is restarting already. Try again when it is back.", agent=other) if other else None
    if busy() is not None:
        return busy()
    if await asyncio.to_thread(runtime.is_stopped, name):
        # F12: a stopped agent stays stopped; `up` would refuse anyway.
        return _err(409, "stopped", "This agent is stopped. Your settings are saved: start it, then apply them.")
    # Looked for again after that wait, and taken with no await between (7 Dec, as Restart now in Settings ›
    # Permissions: the look came before the wait, so two presses at once both found the place free and two `up`s ran).
    if busy() is not None:
        return busy()
    job = {"state": "waiting", "message": "Starting…", "started": time.time(), "finished": None,
           "lines": [], "by": user["username"]}
    jobs[name] = job
    tasks = request.app.setdefault("agent_settings_tasks", set())
    task = asyncio.create_task(_apply(request.app, runtime, name, job, user, request.remote))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return web.json_response(job_view(job), status=202)


# ── F12: stop and start ──────────────────────────────────────────────────────────────────────

def may_power(owners: Optional[List[str]], user: Mapping[str, str], household: Optional[str] = None) -> bool:
    """Who may stop or start an agent (30 Nov): whoever manages Logos, any agent; a household admin, any agent of
    their household (``household``: the agent's, worked out on the server); anyone else only their own (one whose owners
    name them; an agent with no owner list is for admins only)."""
    return rbac.is_admin(user, "agents_all", household=household) or (
        owners is not None and str(user.get("username") or "").strip().lower() in owners)


def state_of(runtime: Any, name: str, status: Any) -> str:
    """"running", "stopped" (on purpose), "restarting" (Logos is on it) or "down". ``status``: the sandbox's own
    (gateway/sandbox_backend.py), None when it has none. Blocking."""
    if status is not None and status.running:
        return "running"
    if runtime.is_stopped(name):
        return "stopped"
    return "restarting" if agent_outages.planned(runtime.env, name) else "down"


def states_of(app: Any, runtime: Any, names: Any) -> Dict[str, str]:
    """:func:`state_of` for several agents; {} when the sandboxes cannot be asked. Blocking."""
    try:
        up = {st.name: st for st in app["sandbox_backend"].list()}
        return {n: state_of(runtime, n, up.get(n)) for n in names}
    except Exception as e:
        logger.info("agent settings: could not ask how the agents are: %s", type(e).__name__)
        return {}


async def _power(app: web.Application, runtime: Any, name: str, action: str, job: dict,
                 user: Mapping[str, str], ip: Any, owners: Optional[List[str]] = None) -> None:
    shown = str((await asyncio.to_thread(runtime.load, name)).get("display_name") or name)
    try:
        if action == "stop":
            ph = await asyncio.to_thread(runtime.stop, name, user["username"])
            ok = ph == "Stopped"
            job.update(state="done" if ok else "failed",
                       message=f"{shown} is stopped. It stays stopped until someone starts it." if ok
                       else f"{shown} did not stop cleanly (it is {ph}).")
        else:
            rc = await asyncio.to_thread(runtime.start, name)
            job.update(state="done" if rc == 0 else "failed",
                       message=f"{shown} is running again." if rc == 0 else f"{shown} did not start cleanly.")
        for key in ("models_overview", "activity_cache"):
            app.pop(key, None)
    except Exception as e:
        logger.exception("agent %s: %s failed", name, action)
        job.update(state="failed", message=redact_sensitive_text(str(e))[:300] or f"It did not work ({type(e).__name__}).")
    finally:
        job["finished"] = time.time()
        auth_db.write_audit_log(user["id"], f"agent_{action}", target_type="agent", target_id=name,
                                metadata={"result": job["state"], "seconds": int(job["finished"] - job["started"])},
                                ip_address=ip)
    if job.get("state") == "done":
        await tell_people(app, runtime, name, owners, user, action=action)


async def handle_power(request: web.Request) -> web.Response:
    name, owners, user, runtime = await _agent(request)
    jobs = request.app.setdefault("agent_power_jobs", {})
    if request.method == "GET":
        return web.json_response({**job_view(jobs.get(name)), "stopped": await asyncio.to_thread(runtime.is_stopped, name),
                                  "can_power": may_power(owners, user, request.get("agent_household"))})
    if not may_power(owners, user, request.get("agent_household")):        # checked here, whatever the page showed
        return _err(403, "forbidden", "Only your household's admin, or the agent's own person, can stop or start it.")
    action = request.path.rsplit("/", 1)[-1]
    # Starting may recreate the agent, which refreshes the shared services: one change at a time.
    busy = next((n for d in (jobs, request.app.get("agent_settings_jobs") or {}) for n, j in d.items()
                 if j.get("state") in RUNNING), None)
    if busy:
        return _err(409, "busy", "An agent is stopping, starting or restarting already. Try again in a minute.", agent=busy)
    if action == "start" and agent_outages.planned(runtime.env, name):      # a deploy or another page is on it
        return _err(409, "busy", "It is restarting already. Give it a minute or so.", agent=name)
    job = {"state": "restarting", "message": "Stopping…" if action == "stop" else "Starting…", "started": time.time(),
           "finished": None, "lines": [], "by": user["username"], "action": action}
    jobs[name] = job
    tasks = request.app.setdefault("agent_settings_tasks", set())
    task = asyncio.create_task(_power(request.app, runtime, name, action, job, user, request.remote, owners))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return web.json_response(job_view(job), status=202)


def register(app: web.Application) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/agents/{name}/settings", handle_settings)
    app.router.add_put("/api/v2/agents/{name}/settings", require_csrf(handle_settings))
    app.router.add_get("/api/v2/agents/{name}/settings/soul/{version}", handle_soul_version)
    app.router.add_get("/api/v2/agents/{name}/settings/apply", handle_apply)
    app.router.add_post("/api/v2/agents/{name}/settings/apply", require_csrf(handle_apply))
    app.router.add_get("/api/v2/agents/{name}/power", handle_power)
    app.router.add_post("/api/v2/agents/{name}/stop", require_csrf(handle_power))
    app.router.add_post("/api/v2/agents/{name}/start", require_csrf(handle_power))
