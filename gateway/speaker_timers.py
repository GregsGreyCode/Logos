"""Logos's timers on the house speakers' LED ring, and ringing on the speakers themselves (3 Dec: "make Logos
the only timer system. I don't want HA [timers], but I want to keep the speed of the local agent").

Home Assistant's own timers showed on the Voice PE's LED ring (the "Timer tick" effect: a segment that shrinks as the
time runs out) and rang on the speaker itself (its own sound, its own "Stop" word, a press of the button stops it).
Logos's timers (gateway/timers.py, gateway/timers_api.py) now do the same, through:

- the Logos firmware (repo ``logos-voice-pe``, firmware/logos-voice-pe.yaml): an API action ``logos_timers(total_seconds,
  seconds_left, timer_name, ringing)`` that draws the timer as the official firmware draws a Home Assistant timer, and
  rings with the official ``timer_ringing`` switch;
- Logos's Home Assistant integration (``custom_components/logos`` 0.3.0): the service ``logos.speaker_timers`` that
  calls that action on each speaker and says, speaker by speaker, whether it could ("ok", "no_firmware", ...).

Which speakers: every house speaker Logos knows (``TIMER_SPEAKERS`` and ``ANNOUNCE_ENTITY`` in
~/.config/logos/speaker), all showing the same thing: the soonest running timer of the speakers' household (the
household of the speaker's agent) or one set at a speaker. A kitchen timer set in the hall is seen in the kitchen, as a
timer set on Home or in the chat is. A finished timer rings on every speaker that shows it (when it rings on the speaker
at all: one set away from the speaker rings there only while its person's phone is home); stopped on one (its "Stop"
word, its button, "Okay Nabu"), it stops everywhere and on the phone.

When: on every change (set, cancel, pause, resume, more or less time, a ring starting or stopping), a quarter of a
second later so a burst is one call; once a minute while a timer runs or rings (a speaker that missed one catches up);
when the gateway starts; and when the integration says Home Assistant started or a speaker came back
(``POST /api/v2/voice/speakers``, the speaker's token as for converse). The speaker counts down by itself in between.

How a timer rings (``TIMER_RING`` in ~/.config/logos/speaker):

- ``both`` (the default): Logos says which timer it is once ("Your pasta timer is done."), then the speaker rings;
- ``tone``: the speaker rings at once, no words (as Home Assistant's timers did);
- ``words``: no ringing on the speaker; Logos says it every 20 s, as before.

A speaker without the firmware, without the integration (or an older one), or out of reach: Logos says it every 20 s
on it, as before (only the announcement speaker; see gateway/timers_api.py :func:`ring`).

Never logged: a timer's name. Only how many speakers took it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

SERVICE = "logos/speaker_timers"
SYNC_PATH = "/api/v2/voice/speakers"
DEBOUNCE_S = 0.25
REPUSH_S = 60.0                 # while a timer runs or rings
RETRY_S = 20.0                  # after a failed call
NO_INTEGRATION_S = 600.0        # Home Assistant has no logos.speaker_timers: asked again after this
CALL_TIMEOUT_S = 15.0
HOUSEHOLD_S = 300.0             # the speakers' household, looked up again after this
RING_MODES = ("both", "tone", "words")
OK = "ok"


class NoIntegration(Exception):
    """Home Assistant has no ``logos.speaker_timers`` (the integration is missing or older than 0.3.0)."""


def ring_mode(values: Mapping[str, str]) -> str:
    mode = str(values.get("TIMER_RING") or "").strip().lower()
    return mode if mode in RING_MODES else "both"


def speakers(conf: Mapping[str, Any]) -> List[str]:
    """Every house speaker: each speaker device's own (``TIMER_SPEAKERS``), then the announcement speaker."""
    out: List[str] = []
    for ent in list((conf.get("speakers") or {}).values()) + [conf.get("entity") or ""]:
        if ent and ent not in out:
            out.append(ent)
    return out


def wanted(timers: List[Any], ring_device: Mapping[str, str], household: Optional[str], now: float) -> Dict[str, Any]:
    """What the speakers should show: ``{"seconds", "left", "name", "ringing", "key"}``. ``timers``: the live ones
    (gateway.timers.Timer); ``ring_device``: timer id -> where it rings by itself (timers_api)."""
    from gateway import timers as tm

    def ours(t: Any) -> bool:
        return bool(t.where) or not household or t.household == household
    mine = [t for t in timers if ours(t)]
    running = sorted((t for t in mine if t.state == tm.RUNNING and t.kind == "timer"), key=lambda t: t.end)
    ringing = any(t.state == tm.RINGING and ring_device.get(t.id) in ("target", "others") for t in mine)
    out: Dict[str, Any] = {"seconds": 0, "left": 0, "name": "", "ringing": ringing}
    if running:
        t = running[0]
        left = max(1, int(math.ceil(t.end - now)))
        out.update(seconds=max(int(t.duration), left), left=left, name=(t.said or t.label or "")[:40])
        out["key"] = (t.id, out["seconds"], round(t.end), ringing)
    else:
        out["key"] = (None, 0, 0, ringing)
    return out


def call(env: Mapping[str, str], entities: List[str], body: Mapping[str, Any]) -> Dict[str, str]:
    """Home Assistant's ``logos.speaker_timers`` with a response: speaker -> "ok", "no_firmware", "unavailable",
    "not_a_speaker". Raises NoIntegration, or OSError / ValueError on any other failure."""
    from gateway import house_host
    ha = house_host.ha_settings(env)
    data = {"entity_id": entities, "seconds": int(body["seconds"]), "left": int(body["left"]),
            "name": str(body["name"]), "ringing": bool(body["ringing"])}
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
    """One per gateway (``app["speaker_timers"]``): keeps the speakers showing what :func:`wanted` says."""

    def __init__(self, app: Any, clock=time.time):
        self.app = app
        self.clock = clock
        self.wake: Optional[asyncio.Event] = None
        self.force = True                           # the first push clears whatever a speaker still shows
        self.sent: Optional[Tuple] = None           # the key last sent (and to which speakers)
        self.status: Dict[str, str] = {}            # speaker -> how the last call went for it
        self.failed = False
        self.no_integration_until = 0.0
        self.active = False                         # a timer shown or ringing: pushed again every minute
        self.lock = asyncio.Lock()
        self._household: Tuple[float, Optional[str]] = (-1e9, None)
        self.task: Optional[asyncio.Task] = None

    # ── asking for a push ───────────────────────────────────────────────────────────────────

    def poke(self, force: bool = False) -> None:
        """Something changed (from any thread): push in a moment. ``force``: send even if it looks the same (a
        speaker or Home Assistant came back), and ask Home Assistant again even if it had no integration."""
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

    # ── what to push ────────────────────────────────────────────────────────────────────────

    async def household(self) -> Optional[str]:
        at, hid = self._household
        if self.clock() - at < HOUSEHOLD_S:
            return hid
        try:
            from gateway import speaker_button
            hid = await asyncio.to_thread(speaker_button.speaker_household, self.app)
        except Exception:
            hid = None
        self._household = (self.clock(), hid)
        return hid

    async def conf(self) -> Dict[str, Any]:
        from gateway import timers_api
        svc = self.app.get("timers")
        return await asyncio.to_thread(timers_api.speaker_conf, svc.env if svc is not None else os.environ)

    async def push(self, force: bool = False) -> Dict[str, str]:
        """Send what the speakers should show, when it changed (or ``force``). Returns speaker -> status (the last
        known, when nothing was sent). Never raises."""
        async with self.lock:
            force, self.force = force or self.force, False
            svc = self.app.get("timers")
            if svc is None:
                return {}
            try:
                conf = await self.conf()
            except Exception:
                return dict(self.status)
            entities = speakers(conf)
            if not entities:
                return {}
            now = self.clock()
            from gateway import timers_api
            live = [t for t in svc.store.live(None) if not timers_api.silent(self.app, t)]      # never a test agent's
            want = wanted(live, svc.ring_device, await self.household(), now)
            self.active = bool(want["seconds"] or want["ringing"])
            key = (want["key"], tuple(entities))
            if not force and not self.failed and key == self.sent:
                return dict(self.status)
            if now < self.no_integration_until:
                return dict(self.status)
            fn = self.app.get("speaker_timers_call") or call
            try:
                status = await asyncio.to_thread(fn, svc.env, entities, want)
            except NoIntegration:
                self.no_integration_until = now + NO_INTEGRATION_S
                status = {e2: "no_integration" for e2 in entities}
                self.failed = False
                self.sent = key
            except Exception as e:
                if not self.failed:
                    logger.warning("speaker timers: Home Assistant unreachable (%s)", type(e).__name__)
                self.failed = True
                status = {e2: "unreachable" for e2 in entities}
            else:
                self.no_integration_until = 0.0
                self.failed = False
                self.sent = key
            if status != self.status:
                n = sum(1 for v in status.values() if v == OK)
                logger.info("speaker timers: %d of %d speaker%s take Logos timers%s", n, len(entities),
                            "" if len(entities) == 1 else "s",
                            "" if n == len(entities) else " (" + ", ".join(sorted(set(v for v in status.values()
                                                                                       if v != OK))) + ")")
            self.status = status
            return dict(status)

    # ── the loop ────────────────────────────────────────────────────────────────────────────

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.wake = asyncio.Event()
        self.wake.set()                             # at start: push (force) once
        while True:
            timeout = RETRY_S if self.failed else REPUSH_S if self.active else None
            try:
                await asyncio.wait_for(self.wake.wait(), timeout)
            except asyncio.TimeoutError:
                self.force = True
            self.wake.clear()
            await asyncio.sleep(DEBOUNCE_S)
            self.wake.clear()
            try:
                await self.push()
            except Exception as e:                  # never take the dashboard down
                logger.warning("speaker timers: push failed: %s", type(e).__name__)


async def _start(app: Any) -> None:
    pusher = app.get("speaker_timers")
    if pusher is None:
        pusher = app["speaker_timers"] = Pusher(app)
    svc = app.get("timers")
    if svc is not None:
        svc.listeners.append(pusher.poke)
    pusher.task = asyncio.ensure_future(pusher.run())


async def _stop(app: Any) -> None:
    pusher = app.get("speaker_timers")
    if pusher is not None and pusher.task is not None:
        pusher.task.cancel()


async def handle_sync(request: Any) -> Any:
    """The integration: Home Assistant started, or a speaker came back. Everything is sent again."""
    from aiohttp import web
    from gateway import voice_converse
    if not voice_converse.authorised(request.headers.get("Authorization", "")):
        raise web.HTTPUnauthorized(text='{"error":"unauthorised"}', content_type="application/json")
    pusher = request.app.get("speaker_timers")
    if pusher is not None:
        pusher.poke(force=True)
    from gateway import speaker_ring
    speaker_ring.poke(request.app, force=True)      # the ring's colours and "model off", in that order (16 Dec)
    logger.info("speaker timers: a speaker or Home Assistant came back; timers sent again")
    return web.json_response({"ok": True})


def register(app: Any) -> None:
    app.router.add_post(SYNC_PATH, handle_sync)
    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)
