"""The house speaker's button, set for each household (3 Dec: "long push to talk to Home is good. Let's put this
in settings so it's configurable for the household").

The speaker (a Home Assistant Voice PE) has one button in the middle. Its firmware does the single press itself and
tells Home Assistant about the others, as an event entity (``Button press``: double_press, triple_press, long_press).
The Logos firmware adds a second one (``Stop``: press, stop_word, ring_ended) so Logos also hears of a press, and of the
speaker's own "Stop" word, while one of its timers rings; and (``ring_ended``, 3 Dec) that a ring Logos started on the
speaker itself (gateway/speaker_timers.py) ended there some other way ("Okay Nabu", its 15-minute cap). Logos's Home Assistant integration (repo ``logos-voice-pe``,
``custom_components/logos``) passes each to Logos here, and does what Logos answers:

    POST /api/v2/voice/button {device_id, event}    Authorization: Bearer <the speaker's token, as for converse>
    -> {"action": "none"}                           nothing to do
    -> {"action": "listen", "agent", "say"}         say "Yes?" in the agent's voice, then listen without a wake word
                                                    (Home Assistant's assist_satellite.start_conversation)
    -> {"action": "say", "say"}                     say it (assist_satellite.announce)

What each press does, Settings › Speaker › The speaker's button (the household's admin changes it; everyone sees it):

- **Press** (fixed): stops what is playing. On the speaker itself; a Logos timer ringing stops too.
- **Hold**: talk to the household's agent (the default), to another agent of the household that speaks at the
  speaker, or nothing. The agent chosen gets the next words (gateway/wake_host.py :func:`press`), as if its name had
  woken the speaker.
- **Double press**: nothing (the default), stop all timers, or one of the household's quick commands (Settings ›
  Quick commands).
- The speaker's own **"Stop"** word (on during every announcement, so during each ring): the ringing stops.

Kept in ``<LOGOS_HOME>/speaker-button/<household id>.json`` (0600). Logged: the event and what was done, never words.

    GET /api/v2/speaker/button          the speaker's household's settings and choices (its people, its household admins,
                                        whoever manages Logos; anyone else 403)
    PUT /api/v2/speaker/button {hold?, double?}     that household's admin (or whoever manages Logos) only

The speaker belongs to one household (households.speaker_config: ``LOGOS_SPEAKER_HOUSEHOLD``, or ``"speaker": "<id>"``
in the households file; by default that of the agent that answers it, the first household).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from gateway.auth import rbac

logger = logging.getLogger(__name__)

PATH = "/api/v2/speaker/button"
EVENT_PATH = "/api/v2/voice/button"
EVENTS = ("press", "double_press", "triple_press", "long_press", "stop_word", "ring_ended")
NOTHING = "nothing"
STOP_TIMERS = "stop_timers"
QUICK = "quick:"
LISTEN_SAY = "Yes?"             # said in the agent's voice before the speaker listens: which agent, and that it does
PRESS_TEXT = "Stops what is playing"
_HID = re.compile(r"^[a-z][a-z0-9-]{0,40}$")


# ── the file ─────────────────────────────────────────────────────────────────────────────────

def folder(env: Mapping[str, str]) -> Path:
    return Path(env.get("LOGOS_HOME") or Path(env.get("HOME") or Path.home()) / ".logos") / "speaker-button"


def load(env: Mapping[str, str], hid: str) -> Dict[str, str]:
    """What was chosen (``{}``: the defaults). Never raises."""
    if not _HID.match(hid or ""):
        return {}
    try:
        data = json.loads((folder(env) / f"{hid}.json").read_text())
    except (OSError, ValueError):
        return {}
    return {k: str(v) for k, v in data.items() if k in ("hold", "double") and isinstance(v, str)} \
        if isinstance(data, dict) else {}


def save(env: Mapping[str, str], hid: str, values: Mapping[str, str]) -> None:
    if not _HID.match(hid or ""):
        raise ValueError("bad household id")
    d = folder(env)
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = d / f"{hid}.json.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({k: values[k] for k in ("hold", "double") if k in values}, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, d / f"{hid}.json")


# ── the choices ──────────────────────────────────────────────────────────────────────────────

def household_agent(agents: Mapping[str, Mapping[str, Any]], hid: str) -> str:
    from gateway import households as hh
    return hh.household_agents(agents).get(hid) or hh.agent_name(hid)


def _household_speakers(agents: Mapping[str, Mapping[str, Any]], hid: str, env: Mapping[str, str],
                        first_owners=lambda: ()) -> List[str]:
    """The household's agents on the speaker: its own first, then those that speak at the speaker (a voice or a wake
    word of their own)."""
    from gateway import fast_home_api, households as hh, tts_host, wake_host
    home = household_agent(agents, hid)
    out = [home] if home in agents else []
    for name in sorted(agents):
        d = agents[name] or {}
        if name == home or not (tts_host.uses_speaker(d) or wake_host.uses_wake(d)) or hh.agent_home(d) not in (None, hid):
            continue                                       # not on the speaker, or another household's own agent
        try:
            if fast_home_api.household_of(env, d, first_owners) == hid:
                out.append(name)
        except Exception:
            continue
    return out


def _answers_off(env: Mapping[str, str], name: str) -> bool:
    """"Answers at the speaker" at No access in Settings › Permissions: a hold would only be refused."""
    from gateway import permission_table
    return permission_table.speaker_off(env, name, "answers")


def speaking_agents(agents: Mapping[str, Mapping[str, Any]], hid: str, env: Mapping[str, str],
                    first_owners=lambda: ()) -> List[str]:
    """The agents a hold may talk to: the household's own first, then the household's agents that speak at the
    speaker; less any whose "Answers at the speaker" is turned off (it would only say it may not answer)."""
    return [n for n in _household_speakers(agents, hid, env, first_owners) if not _answers_off(env, n)]


def turned_off(agents: Mapping[str, Mapping[str, Any]], hid: str, env: Mapping[str, str],
               first_owners=lambda: ()) -> List[str]:
    """The display names of the household's speaker agents left out of Hold: "Answers at the speaker" is off."""
    return [display(agents, n) for n in _household_speakers(agents, hid, env, first_owners) if _answers_off(env, n)]


def display(agents: Mapping[str, Mapping[str, Any]], name: str) -> str:
    return str((agents.get(name) or {}).get("display_name") or name)


def options(agents: Mapping[str, Mapping[str, Any]], hid: str, env: Mapping[str, str],
            phrases: List[Mapping[str, Any]], first_owners=lambda: ()) -> Dict[str, List[Dict[str, str]]]:
    """``{"hold": [...], "double": [...]}``, each ``{value, label, short}``; the default first."""
    home = household_agent(agents, hid)
    hold = [{"value": n, "label": f"Talk to {display(agents, n)}",
             "short": "The household's agent" if n == home else "Answers only its own people"}
            for n in speaking_agents(agents, hid, env, first_owners)]
    hold.append({"value": NOTHING, "label": "Nothing", "short": "Holding it does nothing"})
    double = [{"value": NOTHING, "label": "Nothing", "short": "A double press does nothing"},
              {"value": STOP_TIMERS, "label": "Stop all timers", "short": "Ringing or not, every timer of the household"}]
    for p in phrases:
        if p.get("source") == "blocked" or not p.get("key"):
            continue
        double.append({"value": QUICK + str(p["key"]), "label": f"“{p.get('phrase') or p['key']}”",
                       "short": f"Quick command: {p.get('does') or 'the lights'}"})
    return {"hold": hold, "double": double}


def chosen(values: Mapping[str, str], opts: Mapping[str, List[Mapping[str, str]]]) -> Dict[str, str]:
    """What is in force: the saved choice while it is still one of the options, else the default (the first)."""
    out = {}
    for k in ("hold", "double"):
        ok = [o["value"] for o in opts.get(k) or []]
        out[k] = values.get(k) if values.get(k) in ok else (ok[0] if ok else NOTHING)
    return out


# ── where things are ─────────────────────────────────────────────────────────────────────────

def _runtime(app: Any) -> Any:
    links = app.get("agent_links")
    rt = getattr(links, "runtime", None)
    if rt is not None:
        return rt
    from gateway import agent_chat
    return agent_chat.runtime_of(app.get("sandbox_backend"))


def _env(app: Any) -> Mapping[str, str]:
    rt = _runtime(app)
    return getattr(rt, "env", None) or os.environ


def _agents(rt: Any) -> Dict[str, dict]:
    from gateway.households_api import agents_of
    return agents_of(rt)


def _first(rt: Any):
    return getattr(rt, "_first_household_owners", None) or (lambda: ())


def _phrases(app: Any, hid: str) -> List[Mapping[str, Any]]:
    fast = app.get("fast_home")
    if fast is None:
        return []
    try:
        return fast.library(hid).listing()
    except Exception:
        return []


def state(app: Any, hid: str) -> Dict[str, Any]:
    """Blocking: the household's button, as the page and the speaker see it."""
    rt = _runtime(app)
    env = _env(app)
    agents = _agents(rt) if rt is not None else {}
    opts = options(agents, hid, env, _phrases(app, hid), _first(rt))
    return {"household": hid, "press": PRESS_TEXT, **chosen(load(env, hid), opts), "options": opts,
            "hold_off": turned_off(agents, hid, env, _first(rt))}


def speaker_household(app: Any) -> Optional[str]:
    """Blocking: the household the house speaker belongs to: the one configured (``LOGOS_SPEAKER_HOUSEHOLD``, or
    ``"speaker"`` in the households file: households.speaker_config), else that of the agent that answers it by default
    (the first household's agent on every install from before)."""
    return speaker_household_of(_runtime(app), _env(app))


def speaker_household_of(rt: Any, env: Mapping[str, str]) -> Optional[str]:
    """:func:`speaker_household` from a runtime and its environment (no app: household_words_api's sync)."""
    from gateway import fast_home_api, households as hh
    configured = hh.speaker_config(env)
    if configured:
        return configured
    if rt is None:
        return None
    try:
        definition = rt.load(os.environ.get("LOGOS_VOICE_AGENT") or "household")
    except Exception:
        return None
    return fast_home_api.household_of(env, definition, _first(rt))


# ── a press ──────────────────────────────────────────────────────────────────────────────────

def _say(app: Any, agent: str, words: str) -> str:
    from gateway import speaker_voice
    try:
        return speaker_voice.said(app, agent, words)
    except Exception:
        return words


async def on_event(app: Any, event: str, device: str) -> Dict[str, Any]:
    """What a press (or the speaker's stop word) does; see the module's docstring. Never raises."""
    from gateway import timers_api
    if event not in EVENTS:
        return {"action": "none"}
    svc = app.get("timers")
    if event in ("press", "stop_word", "ring_ended"):
        # The speaker has already cut what it was playing (a ring, too); a Logos timer must stop ringing as well, or
        # it would ring again in 20 seconds.
        if event == "stop_word":
            hit = timers_api.stop_by_word(app, "speaker stop word")
        else:
            hit = svc.stop_ringing("button" if event == "press" else "speaker") if svc is not None else []
        logger.info("speaker: %s; %d ringing timer%s stopped", event.replace("_", " "), len(hit), "" if len(hit) == 1 else "s")
        return {"action": "none"}
    hid = await asyncio.to_thread(speaker_household, app)
    if not hid:
        logger.info("speaker: %s: the speaker is in no household", event.replace("_", " "))
        return {"action": "none"}
    now = await asyncio.to_thread(state, app, hid)
    if event == "long_press":
        agent = now["hold"]
        if agent == NOTHING:
            logger.info("speaker: hold: set to nothing")
            return {"action": "none"}
        from gateway import wake_host
        wake_host.press(agent)
        logger.info("speaker: hold -> %s", agent)
        return {"action": "listen", "agent": agent, "say": _say(app, agent, LISTEN_SAY)}
    if event == "double_press":
        what = now["double"]
        first = now["options"]["hold"][0]["value"] if now["options"]["hold"] else NOTHING
        from gateway import households as hh
        home = first if first != NOTHING else hh.agent_name(hid)          # whose voice says what was done
        if what == STOP_TIMERS:
            done = svc.stop_all(hid) if svc is not None else []
            logger.info("speaker: double press: %d timer%s stopped", len(done), "" if len(done) == 1 else "s")
            words = ("There are no timers." if not done else "Timer stopped." if len(done) == 1
                     else f"All {len(done)} timers stopped.")
            return {"action": "say", "say": _say(app, home, words)}
        if what.startswith(QUICK):
            return await _quick(app, hid, what[len(QUICK):], device, home)
        logger.info("speaker: double press: set to nothing")
        return {"action": "none"}
    logger.info("speaker: %s: nothing to do", event.replace("_", " "))
    return {"action": "none"}


async def _quick(app: Any, hid: str, key: str, device: str, home: str) -> Dict[str, Any]:
    """A quick command from the household's library, as if its words were said at the speaker."""
    fast = app.get("fast_home")
    if fast is None:
        return {"action": "none"}

    def run():
        entry = fast.library(hid).phrase(key)
        if not entry:
            return None, ""
        agent = str(entry.get("agent") or home)
        return agent, fast.attempt(agent, str(entry.get("phrase") or key), f"button:{device[:80]}")
    try:
        agent, out = await asyncio.to_thread(run)
    except Exception as e:
        logger.warning("speaker: double press: the quick command failed (%s)", type(e).__name__)
        return {"action": "say", "say": _say(app, home, "That didn't work just now.")}
    if agent is None:
        logger.info("speaker: double press: the quick command is gone")
        return {"action": "say", "say": _say(app, home, "That quick command is gone. Choose another in Settings.")}
    logger.info("speaker: double press: quick command %s by %s", out.intent or "declined", agent)
    if not out.handled:
        return {"action": "say", "say": _say(app, agent, "That didn't work just now.")}
    return {"action": "say", "say": _say(app, agent, out.reply)}


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────

async def handle_event(request: Any) -> Any:
    from aiohttp import web
    from gateway import voice_converse
    if not voice_converse.authorised(request.headers.get("Authorization", "")):
        raise web.HTTPUnauthorized(text='{"error":"unauthorised"}', content_type="application/json")
    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    event = str(body.get("event") or "")
    device = str(body.get("device_id") or "speaker")
    if event not in EVENTS:
        return web.json_response({"error": "unknown_event"}, status=400)
    try:
        out = await on_event(request.app, event, device)
    except Exception as e:                      # the speaker is never left with an error
        logger.warning("speaker: %s failed (%s)", event, type(e).__name__)
        out = {"action": "none"}
    return web.json_response(out)


async def _mine(request: Any):
    """The speaker's household and who is asking. The page is the speaker's own household's: whoever is in it (or is
    its household admin, or manages Logos) sees it; anyone else is refused (another household's people have no say in
    it, whatever household they are in)."""
    from aiohttp import web
    from gateway import fast_home_api
    from gateway.dashboard_api import _user
    user = _user(request)
    if not user["id"]:
        raise web.HTTPUnauthorized()
    rt = _runtime(request.app)
    hid = await asyncio.to_thread(speaker_household, request.app)
    if not hid:
        raise web.HTTPForbidden(text='{"error":"no_speaker","message":"The speaker is in no household."}',
                                content_type="application/json")
    mine, _ = await asyncio.to_thread(fast_home_api.person_household, rt, _env(request.app), user["username"]) \
        if rt is not None else (None, False)
    if mine != hid and not rbac.is_admin(user, "speaker_button", household=hid):
        raise web.HTTPForbidden(text=json.dumps({"error": "not_your_speaker" if mine else "no_household",
                                                 "message": "The house speaker belongs to another household." if mine
                                                 else "You are not in a household."}),
                                content_type="application/json")
    return hid, user


def _named(app: Any, hid: str) -> Dict[str, Any]:
    """The household's name, and whether there are several households (the page then says whose speaker it is)."""
    from gateway import households as hh
    data = hh.read(_env(app))
    return {"household_name": hh.household_name(data, hid), "several": len((data or {}).get("households") or []) > 1}


async def handle_get(request: Any) -> Any:
    from aiohttp import web
    hid, user = await _mine(request)
    out = await asyncio.to_thread(state, request.app, hid)
    return web.json_response({**out, **_named(request.app, hid),
                              "can_change": rbac.is_admin(user, "speaker_button", household=hid)})


_NOT_ADMIN = {"error": "admin_only", "message": "Only your household's admin can change the button."}


async def _my_household(request: Any) -> Optional[str]:
    """The household the button is changed for: the speaker's own (configured on the server, never one the browser
    names). A household admin of another household is refused."""
    return await asyncio.to_thread(speaker_household, request.app)


@rbac.require_admin("speaker_button", body=_NOT_ADMIN, household=_my_household)
async def handle_put(request: Any) -> Any:
    from aiohttp import web
    hid, user = await _mine(request)
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict) or not ({"hold", "double"} & set(body)):
        return web.json_response({"error": "bad_request"}, status=400)
    now = await asyncio.to_thread(state, request.app, hid)
    values = {k: now[k] for k in ("hold", "double")}
    for k in ("hold", "double"):
        if k in body:
            if body[k] not in [o["value"] for o in now["options"][k]]:
                return web.json_response({"error": "bad_choice", "message": "That is not one of the choices."}, status=400)
            values[k] = body[k]
    await asyncio.to_thread(save, _env(request.app), hid, values)
    try:
        import gateway.auth.db as auth_db
        auth_db.write_audit_log(user.get("id") or None, "speaker_button_changed", target_type="household", target_id=hid)
    except Exception:
        pass
    logger.info("speaker: the button's settings changed for a household")
    out = await asyncio.to_thread(state, request.app, hid)
    return web.json_response({**out, **_named(request.app, hid), "can_change": True})


def register(app: Any) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_post(EVENT_PATH, handle_event)
    app.router.add_get(PATH, handle_get)
    app.router.add_put(PATH, require_csrf(handle_put))
