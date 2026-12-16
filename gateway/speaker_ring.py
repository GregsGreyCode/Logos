"""The house speakers' LED ring: each agent's colour, and "the model cannot answer" (16 Dec).

The Logos firmware (repo ``logos-voice-pe``) and its Home Assistant integration (0.5.0) draw the ring in the colour of
the agent that was called, pulse it faintly red while the model cannot answer, and flash it red once for "cannot do
it". The integration's service ``logos.speaker_ring`` is how Logos tells them; the converse answer carries the rest
(``colour``, ``guest``, and ``ring: cannot``, gateway/voice_converse.py).

**The colour of an agent** is the colour the web pages already give it (Settings, the dot beside its name; table
``agent_colours``, one ``#rrggbb`` for everyone, gateway/dashboard_api.py ``handle_agent_colour``). There is no second
setting. ``#rrggbb`` becomes ``[r, g, b]`` as it is. An agent nobody picked a colour for has none: the ring keeps
the speaker's own colour for it (the web pages draw such an agent in the look's own colour, which is not one value).
Black cannot be a colour (the integration refuses all zeros): it counts as none. A very dark or a nearly white colour
is sent as it is: the firmware scales the colour so its brightest channel is full, so a dark one is shown brighter
and a nearly white one looks white (like a guest's reply, which is white).

**What is pushed**, through ``logos.speaker_ring`` (called as the timers are, gateway/speaker_timers.py):

1. ``colours``: every name each agent answers to at the speaker (its wake words, its spoken name, its own name) to its
   colour. The integration colours the ring with it at the wake word, before any answer. A name two agents claim is
   left out. An agent turned off at the speaker (Permissions) is left out.
2. ``colour``, to every house speaker: the colour of the agent that answers it by default (``LOGOS_VOICE_AGENT``,
   else Household).
3. ``model: false`` while the model cannot answer; ``model: true`` when it can again.

When: at gateway start; when an agent's colour or names change (the page calls :meth:`Pusher.poke`; the agents are
read again every minute besides); a quarter of a second after the last change, so a burst is one call; and when the
integration says Home Assistant started or a speaker came back (``POST /api/v2/voice/speakers``, handled by
gateway/speaker_timers.py, which pokes this with ``force``): then everything is sent again, in this order: the map,
each speaker's colour, ``model: false`` if the model is off (a speaker that restarted assumes the model is there).

**The model** is not polled again here. The minute-by-minute check of the AI computer that already runs for
Notifications and the logo (``dashboard_api._watch_ai``) reports to :meth:`Pusher.model_seen`: off when the model
server does not answer (the AI computer is off, a game stopped it, gateway/model_pc.py) or the guard holds it for a
model test (gateway/model_ready.py). It does not flap: the ring goes red only once the model has been seen off for
:data:`OFF_AFTER_S` (so a reload of under a minute never turns it red), and goes back at the first sight of it on.

**Older integration or firmware**: with no ``logos.speaker_ring`` in Home Assistant, Logos says so once in its log, asks
again no sooner than every :data:`NO_INTEGRATION_S` (or when a speaker or Home Assistant comes back), and nothing else
changes. A speaker without the firmware answers ``no_firmware``; that is noted once and not asked about again.

**The switch**: ``SPEAKER_RING=off`` in ~/.config/logos/speaker (as ``TIMER_RING``): nothing is pushed and the converse
answer carries no ``colour`` or ``guest``. Default on.

Never logged: an agent's name or colour, a wake word, an entity id. Only how many speakers took it.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from typing import Any, Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

SERVICE = "logos/speaker_ring"
DEBOUNCE_S = 0.25
RESCAN_S = 60.0                 # the agents' colours and names are read again (and pushed if they changed)
RETRY_S = 20.0                  # after a failed call
NO_INTEGRATION_S = 600.0        # Home Assistant has no logos.speaker_ring: asked again after this
CALL_TIMEOUT_S = 15.0
OFF_AFTER_S = 60.0              # the model must have been seen off this long before the ring says so
OK = "ok"
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_ID = re.compile(r"[^a-z0-9]+")

Colour = List[int]


class NoIntegration(Exception):
    """Home Assistant has no ``logos.speaker_ring`` (the integration is missing or older than 0.5.0)."""


# ── the switch ──────────────────────────────────────────────────────────────────────────────

def enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    """``SPEAKER_RING`` in ~/.config/logos/speaker: anything but off, 0, no or false is on."""
    from gateway import tts_host
    env = os.environ if env is None else env
    try:
        values = tts_host.parse_env((tts_host.config_dir(env) / tts_host.SETTINGS_FILE).read_text())
    except OSError:
        return True
    return str(values.get("SPEAKER_RING") or "").strip().lower() not in ("off", "0", "no", "false")


# ── colours ─────────────────────────────────────────────────────────────────────────────────

def rgb(colour: Any) -> Optional[Colour]:
    """``#rrggbb`` as ``[r, g, b]``; None for anything else, and for black."""
    if not isinstance(colour, str) or not _HEX.match(colour):
        return None
    out = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    return out if any(out) else None


def agent_colours() -> Dict[str, str]:
    import gateway.auth.db as auth_db
    getter = getattr(auth_db, "get_agent_colours", None)
    return getter() if getter else {}


def colour_of(agent: str, colours: Optional[Mapping[str, str]] = None) -> Optional[Colour]:
    """The ring colour of one agent, or None (no colour picked)."""
    try:
        return rgb((agent_colours() if colours is None else colours).get(agent))
    except Exception:
        return None


def _key(name: str) -> str:
    return _ID.sub(" ", str(name).lower()).strip()


def colour_map(definitions: Mapping[str, Mapping[str, Any]], colours: Mapping[str, str]) -> Dict[str, Colour]:
    """Every name an agent with a colour answers to at the speaker -> its colour. Names are the wake words, the
    spoken name and the agent's own name, as written. A name two agents claim is left out; so is an agent that
    does not answer at the speaker (Permissions) or is not one of the household's (``dashboard: false``)."""
    from gateway import wake_host
    try:
        answering = wake_host.answering(definitions)
    except Exception:
        answering = dict(definitions)
    names: Dict[str, Dict[str, str]] = {}                  # normalised name -> {agent: name as written}
    for agent in sorted(answering):
        d = answering[agent] or {}
        if d.get("dashboard") is False:
            continue
        try:
            written = [p["phrase"] for p in wake_host.phrases_of(agent, d)]
        except Exception:
            written = []
        written += [" ".join(str(d.get("speaker_name") or "").split()), agent]
        for w in written:
            if w and _key(w):
                names.setdefault(_key(w), {}).setdefault(agent, w)
    out: Dict[str, Colour] = {}
    for owners in names.values():
        if len(owners) != 1:
            continue
        agent, written = next(iter(owners.items()))
        c = rgb(colours.get(agent))
        if c:
            out[written] = c
    return out


def converse_fields(app: Any, agent: str, who: Any, env: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """What the converse answer adds for the ring (blocking: reads the colour table): ``colour`` of the answering
    agent when it has one; ``guest: true`` when the voice was not recognised as anyone who lives here (gateway/voice_id.py:
    the state its instructions call "treat them as a guest"; not "not sure", and nothing when nobody has a voice print
    at all, so ``who`` is None). Nothing at all with the switch off."""
    if not enabled(env):
        return {}
    from gateway import voiceprint
    out: Dict[str, Any] = {}
    c = colour_of(agent)
    if c:
        out["colour"] = c
    if who is not None and getattr(who, "state", None) == voiceprint.OTHER:
        out["guest"] = True
    return out


# ── Home Assistant ──────────────────────────────────────────────────────────────────────────

def call(env: Mapping[str, str], entities: List[str], fields: Mapping[str, Any]) -> Dict[str, str]:
    """Home Assistant's ``logos.speaker_ring`` with a response: speaker -> "ok", "no_firmware", "unavailable",
    "not_a_speaker". Raises NoIntegration, or OSError / ValueError on any other failure."""
    import json
    import urllib.error
    import urllib.request
    from gateway import house_host
    ha = house_host.ha_settings(env)
    data = {"entity_id": list(entities), **fields}
    req = urllib.request.Request(f"{ha['url']}/api/services/{SERVICE}?return_response", data=json.dumps(data).encode(),
                                 method="POST", headers={"Authorization": f"Bearer {ha['token']}",
                                                         "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=CALL_TIMEOUT_S) as r:      # noqa: S310 - fixed LAN address
            out = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            raise NoIntegration(f"answer {e.code}")
        raise OSError(f"answer {e.code}")
    got = ((out or {}).get("service_response") or {}).get("speakers") if isinstance(out, dict) else None
    if not isinstance(got, dict):
        raise ValueError("no answer per speaker")
    return {str(k): str(v) for k, v in got.items()}


class Pusher:
    """One per gateway (``app["speaker_ring"]``): keeps the speakers' rings as Logos knows them."""

    def __init__(self, app: Any, clock=time.time):
        self.app = app
        self.clock = clock
        self.wake: Optional[asyncio.Event] = None
        self.force = True                           # at start everything is sent
        self.map_sent: Optional[Dict[str, Colour]] = None
        self.colour_sent: Optional[Tuple] = None    # (colour, speakers) last sent
        self.model_sent: Optional[bool] = None      # what the speakers were last told (None: never)
        self.model_want: Optional[bool] = None      # what they should be told (None: not known yet: nothing)
        self.off_since: Optional[float] = None
        self.status: Dict[str, str] = {}
        self.failed = False
        self.no_integration_until = 0.0
        self._noted_no_integration = False
        self.lock = asyncio.Lock()
        self.task: Optional[asyncio.Task] = None

    # ── asking for a push ───────────────────────────────────────────────────────────────────

    def poke(self, force: bool = False) -> None:
        """Something changed (from any thread): push in a moment. ``force``: send everything again (Home Assistant or
        a speaker came back), and ask Home Assistant again even if it had no integration."""
        self.force = self.force or force
        if force:
            self.no_integration_until = 0.0
        if self.wake is None:
            return
        loop = getattr(self, "_loop", None)
        try:
            if loop is not None and loop.is_running():
                loop.call_soon_threadsafe(self.wake.set)
            else:
                self.wake.set()
        except RuntimeError:
            pass

    def model_seen(self, off: bool, now: Optional[float] = None) -> None:
        """The minute check of the AI computer: is the model off (not answering, or held for a model test)? Red only
        after :data:`OFF_AFTER_S` of being seen off; back at the first sight of it on."""
        now = self.clock() if now is None else now
        if off:
            if self.off_since is None:
                self.off_since = now
            want: Optional[bool] = False if now - self.off_since >= OFF_AFTER_S else self.model_want
        else:
            self.off_since = None
            want = True
        if want is not None and want != self.model_want:
            self.model_want = want
            self.poke()

    # ── what to push ────────────────────────────────────────────────────────────────────────

    def env(self) -> Mapping[str, str]:
        svc = self.app.get("timers")
        return svc.env if svc is not None else os.environ

    async def definitions(self) -> Dict[str, Mapping[str, Any]]:
        from gateway import agent_chat, wake_host
        runtime = agent_chat.runtime_of(self.app.get("sandbox_backend"))
        if runtime is None:
            return {}
        return await asyncio.to_thread(wake_host.definitions_of, runtime)

    async def colours(self) -> Dict[str, str]:
        return await asyncio.to_thread(agent_colours)

    async def conf(self) -> Dict[str, Any]:
        from gateway import timers_api
        return await asyncio.to_thread(timers_api.speaker_conf, self.env())

    async def push(self, force: bool = False) -> Dict[str, str]:
        """Send what changed (everything with ``force``). Returns speaker -> status (the last known, when nothing was
        sent). Never raises."""
        async with self.lock:
            force, self.force = force or self.force, False
            try:
                if not await asyncio.to_thread(enabled, self.env()):
                    return {}
                conf = await self.conf()
                definitions, colours = await self.definitions(), await self.colours()
            except Exception:
                return dict(self.status)
            from gateway import speaker_timers
            entities = speaker_timers.speakers(conf)
            table = colour_map(definitions, colours)
            default = os.environ.get("LOGOS_VOICE_AGENT") or "household"
            mine = colour_of(default, colours)
            if force:                                # a speaker or Home Assistant came back: it keeps nothing
                self.map_sent, self.colour_sent = None, None
                self.model_sent = True               # a restarted speaker assumes the model is there
            steps: List[Tuple[str, List[str], Dict[str, Any]]] = []
            if table != (self.map_sent or {}):
                steps.append(("map", [], {"colours": table}))
            key = (tuple(mine) if mine else None, tuple(entities))
            if mine and entities and key != self.colour_sent:
                steps.append(("colour", entities, {"colour": mine}))
            if entities and self.model_want is not None and self.model_want != bool(self.model_sent is not False):
                steps.append(("model", entities, {"model": self.model_want}))
            if not steps:
                return dict(self.status)
            now = self.clock()
            if now < self.no_integration_until:
                return dict(self.status)
            fn = self.app.get("speaker_ring_call") or call
            status: Dict[str, str] = {}
            for kind, targets, fields in steps:
                try:
                    got = await asyncio.to_thread(fn, self.env(), targets, fields)
                except NoIntegration:
                    self.no_integration_until = now + NO_INTEGRATION_S
                    if not self._noted_no_integration:
                        self._noted_no_integration = True
                        logger.info("speaker ring: Home Assistant has no logos.speaker_ring (the Logos integration is "
                                    "missing or older than 0.5.0): the ring keeps the speaker's own colour")
                    self.failed = False
                    self.status = {e: "no_integration" for e in entities}
                    return dict(self.status)
                except Exception as e:
                    if not self.failed:
                        logger.warning("speaker ring: Home Assistant unreachable (%s)", type(e).__name__)
                    self.failed = True
                    self.status = {e2: "unreachable" for e2 in entities}
                    return dict(self.status)
                self._noted_no_integration = False
                self.failed = False
                if kind == "map":
                    self.map_sent = table
                elif kind == "colour":
                    self.colour_sent = key
                else:
                    self.model_sent = bool(fields["model"])
                for e, word in got.items():
                    if word != OK:
                        status[e] = word
                    else:
                        status.setdefault(e, OK)
            if status and status != self.status:
                n = sum(1 for v in status.values() if v == OK)
                bad = sorted(set(v for v in status.values() if v != OK))
                logger.info("speaker ring: %d of %d speaker%s take the ring%s", n, len(status),
                            "" if len(status) == 1 else "s", " (" + ", ".join(bad) + ")" if bad else "")
            self.status = status or self.status
            return dict(self.status)

    # ── the loop ────────────────────────────────────────────────────────────────────────────

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.wake = asyncio.Event()
        self.wake.set()                             # at start: push once
        while True:
            try:
                await asyncio.wait_for(self.wake.wait(), RETRY_S if self.failed else RESCAN_S)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()
            await asyncio.sleep(DEBOUNCE_S)         # a burst of changes is one call
            self.wake.clear()
            try:
                await self.push()
            except Exception as e:                  # never take the dashboard down
                logger.warning("speaker ring: push failed: %s", type(e).__name__)


def poke(app: Any, force: bool = False) -> None:
    """Something about an agent's colour or names changed (or Home Assistant came back)."""
    pusher = app.get("speaker_ring") if hasattr(app, "get") else None
    if pusher is not None:
        pusher.poke(force)


def model_seen(app: Any, off: bool) -> None:
    pusher = app.get("speaker_ring") if hasattr(app, "get") else None
    if pusher is not None:
        pusher.model_seen(off)


async def _start(app: Any) -> None:
    pusher = app.get("speaker_ring")
    if pusher is None:
        pusher = app["speaker_ring"] = Pusher(app)
    pusher.task = asyncio.ensure_future(pusher.run())


async def _stop(app: Any) -> None:
    pusher = app.get("speaker_ring")
    if pusher is not None and pusher.task is not None:
        pusher.task.cancel()


def register(app: Any) -> None:
    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
