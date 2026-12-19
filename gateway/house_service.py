"""The Logos house service: how the agents work the lights (story H1) and the shared lists.

The agent never holds a Home Assistant login. It calls this service (MCP over HTTP, one bearer
token per agent), and the service calls Home Assistant with its own non-admin account. What the
agent may touch is decided here, not left to the agent or to Home Assistant (whose users cannot
be limited to some devices):

  * Only the domains in the agent's definition (``light`` and ``scene`` to start with), minus
    anything in its ``exclude`` list.
  * Switches and plugs (``switch``, 4 Dec), on and off only, and only the ones the household's admin
    ticked in Settings › Switches and plugs (``switches`` in the config; none to start with: a switch
    can be a boiler or a freezer). The list is held here: a switch that is not ticked does not exist
    for any agent, by name or by entity id, whatever its definition gives it.
  * The robot vacuum (``vacuum``, 4 Dec): one robot, and only when this machine's private config names
    it (``vacuum`` in the config; none to start with, so no agent has it until the household's admin
    sets it up). Rooms by the names the config and the robot give, three fixed ways of cleaning, and
    pause, resume, stop and back to its dock. See "The robot vacuum" below.
  * Other devices (``device``, 19 Dec): humidifiers and dehumidifiers, fans, TVs and speakers, with their own settings,
    and only when this machine's private config turns them on (``devices`` in the config; none to start with). See
    "Other devices" below.
  * Only these Home Assistant services can ever be called to change something (``SERVICES``):
    ``light.turn_on``, ``light.turn_off``, ``scene.turn_on``, ``switch.turn_on``, ``switch.turn_off``,
    for the robot ``vacuum.send_command`` (with the one command ``room_clean``), ``vacuum.pause``,
    ``vacuum.stop``, ``vacuum.return_to_base`` and ``vacuum.start`` (only to resume a paused clean),
    for the other devices those in ``DEVICE_SERVICES``,
    and for the shared lists ``todo.add_item``, ``todo.update_item`` and ``todo.remove_item``;
    ``todo.get_items`` (a read) is called by the service itself to show a list. Nothing the agent
    sends is passed through as a service name or as raw service data.
  * Locks, alarms, heating, covers, cameras, sirens, valves and water heaters (``NEVER``) are
    refused whatever the definition says: they need a confirmation step this service does not have yet.

The shared lists (shopping, to-do) are Home Assistant to-do lists (``todo.*``), so the household's people
see the same list in the Home Assistant app and every agent with the ``todo`` domain works on it.

Creating a list (``create_list``) is the one thing that needs a Home Assistant ADMIN: a new list
is a new "Local To-do" config entry. When the optional admin login is configured
(``ha_admin_url``/``ha_admin_token``), :class:`ListMaker` holds it and can do three things with it:
run the ``local_todo`` config flow with a checked name, (for ``move_list`` to personal, after
the items are copied) remove the one Local To-do entry with that name, and (``rename_list``, 9 Dec,
from the Lists screen only) give that entry and its list another name. It never reads states or calls
services; everything else, including finding the new list afterwards, uses the non-admin login.
The admin token is never logged or returned. At most ``CREATE_PER_DAY`` lists per agent a day.

Personal lists (28 Nov) are lists only their person sees, e.g. a list of video games to
play: this service keeps them, not Home Assistant, one file per person (``<person>.json`` in
``$HOUSE_LISTS``, the ``logos-lists`` volume; written whole and atomically, mode 0600). An agent
with ONE owner (``person`` in its config) works on that person's personal lists with the same
tools as the shared ones; the household agent has no person, so it gets none. The person comes
from the config, never from anything the agent sends, so no agent can reach another person's
lists. Every list in an answer says which kind it is: "personal" or "shared".

``move_list`` turns one kind into the other. To shared: a new Home Assistant list (as
create_list), the open items copied, then the personal list removed. To personal (4 Dec: only a
person on Logos's Lists screen, never an agent: household lists are the household's): every item
copied, then the Home Assistant list removed with the admin login, but only a Local To-do list
whose config entry has exactly that name. All or nothing: anything else (the Shopping List
integration, a list renamed in Home Assistant, no admin login) is refused before anything is
copied, and a removal that fails all the same takes the copy back. ``copy: true`` copies the items
to a personal list and leaves the shared one (agents may).

Rooms are Home Assistant's AREAS (29 Nov: rely on Hue as little as possible), so a room holds
every light in it whatever its make. A light whose state lists member lights (a Hue room or zone, or
a Home Assistant light group) still counts as a zone when no area has its name ("TV Wall"), and when
every light of one is being switched the group is sent instead of its lights, so a Hue Bridge changes
them in one go. Hue scenes carry their room's name. The areas come over Home Assistant's websocket
API (the REST API gives them to admins only); when they cannot be read, the groups are the rooms.

The robot vacuum (4 Dec). An agent names rooms, a preset or "everywhere", and one of three words (clean,
hoover, mop). The service turns the names into the robot's own room numbers (read from the robot each
time), reads the number of the map in use from Home Assistant each time, and builds the one call itself
from fixed values (``VACUUM_MODES``): no text of the agent's is ever a command, a parameter name or a
parameter value. Rooms the config hides are never offered and never cleaned, "everywhere" included.
A clean is refused while the robot is cleaning or paused. ``vacuum.start`` is sent only to a paused
robot: on any other it would start a clean of the whole home.

Other devices (19 Dec). A device is one Home Assistant device with a humidifier, a fan or a media player on it. Its
controls (``device_controls``) are built from what Home Assistant says it can do, each with the values it takes; an agent
names a device, one control and a value, and the service checks the value and makes the one call itself. Never here: a
device with anything of ``NEVER`` or a robot vacuum on it, one the machine's config leaves out, entities hidden in Home
Assistant, "diagnostic" ones, and buttons. A voice speaker gives only its player, never its microphone or wake word. A
plug or switch with nothing else on it stays with Settings › Switches and plugs.

It runs in a plain Python image with no DNS (``ha_url`` is an address, not a name).
Run:  python house_service.py  (config from $HOUSE_CONFIG, personal lists in $HOUSE_LISTS)
"""

from __future__ import annotations

import base64
import hmac
import html
import json
import os
import re
import socket
import ssl
import struct
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple

PROTOCOL_VERSION = "2025-06-18"
#: Domains an agent may be given. Anything else is refused even if a definition names it.
SUPPORTED_DOMAINS = ("light", "scene", "todo", "switch", "vacuum", "device")
#: What ``control_device`` may call (19 Dec), besides switch.turn_on and turn_off.
DEVICE_SERVICES = {("humidifier", "turn_on"), ("humidifier", "turn_off"), ("humidifier", "set_humidity"),
                   ("humidifier", "set_mode"), ("fan", "turn_on"), ("fan", "turn_off"), ("fan", "set_percentage"),
                   ("fan", "set_preset_mode"), ("fan", "oscillate"), ("media_player", "turn_on"),
                   ("media_player", "turn_off"), ("media_player", "volume_set"), ("media_player", "volume_mute"),
                   ("media_player", "media_play"), ("media_player", "media_pause"), ("media_player", "media_stop"),
                   ("media_player", "media_next_track"), ("media_player", "media_previous_track"),
                   ("media_player", "select_source"), ("select", "select_option"), ("number", "set_value")}
SERVICES = {("light", "turn_on"), ("light", "turn_off"), ("scene", "turn_on"),
            ("switch", "turn_on"), ("switch", "turn_off"),
            ("vacuum", "send_command"), ("vacuum", "pause"), ("vacuum", "stop"), ("vacuum", "return_to_base"),
            ("vacuum", "start"),
            ("todo", "add_item"), ("todo", "update_item"), ("todo", "remove_item")} | DEVICE_SERVICES
MAX_ITEMS = 30                  # items in one call
TITLE_MAX = 60                  # the Home Assistant app cuts longer titles in the list; the rest goes in details
MOVE_ITEM, SET_DUE_DATE, SET_DESCRIPTION = 8, 16, 64   # Home Assistant TodoListEntityFeature bits
#: Never, whatever the definition says: these need a confirmation step first.
NEVER = ("lock", "alarm_control_panel", "climate", "cover", "camera", "siren", "valve", "water_heater")
MAX_TARGETS = 40
MAX_SWITCHES = 10               # switches in one call
SWITCHES_MAX = 100              # switches the admin may tick
SWITCH_ID_RE = re.compile(r"switch\.[a-z0-9_]{1,200}")
SWITCHES_PLACE = "Settings › Switches and plugs"
NONE_TICKED = (f"No switch or plug is chosen for Logos yet. The Household Admin ticks the ones Logos may switch in "
               f"{SWITCHES_PLACE}.")
# The robot vacuum (4 Dec). What a word means is fixed here; nothing else is ever sent as a way of cleaning.
VACUUM_ID_RE = re.compile(r"vacuum\.[a-z0-9_]{1,200}")
VACUUM_SELECT_RE = re.compile(r"select\.[a-z0-9_]{1,200}")
VACUUM_SENSOR_RE = re.compile(r"sensor\.[a-z0-9_]{1,200}")
VACUUM_COMMAND = "room_clean"   # the one command vacuum.send_command is ever given
VACUUM_MODES = {"clean": {"clean_mode": "Vacuum and mop", "fan_speed": "Standard", "water_level": "Medium"},
                "hoover": {"clean_mode": "Vacuum", "fan_speed": "Max"},
                # Mop only: the fan is named as well ("Quiet", what the robot takes when none is given), because a
                # call that names any of the three is not filled in from the robot's last settings.
                "mop": {"clean_mode": "Mop", "fan_speed": "Quiet", "water_level": "Medium"}}
VACUUM_MODE_WORDS = {"clean": "clean", "hoover": "hoover", "vacuum": "hoover", "mop": "mop"}
VACUUM_CLEAN_MODES = ("Vacuum and mop", "Vacuum", "Mop")
VACUUM_FAN_SPEEDS = ("Quiet", "Standard", "Turbo", "Max", "Boost_IQ")
VACUUM_WATER_LEVELS = ("Low", "Medium", "High")
VACUUM_ACTIONS = {"pause": "pause", "resume": "start", "stop": "stop", "dock": "return_to_base"}
VACUUM_SENSORS = {"battery": "battery", "task": "task_status", "dock": "dock_status", "error": "error_message"}
VACUUM_MAX_ROOMS = 30           # rooms in one clean, and room names in one call
VACUUM_MAX_PRESETS = 20
VACUUM_ROOM_ID_MAX = 9999
VACUUM_EVERYWHERE = {"everywhere", "all", "everything", "whole house", "whole home", "house", "home", "all rooms",
                     "every room"}
VACUUM_NOT_SET_UP = ("No robot vacuum is set up for Logos on this machine. The Household Admin sets one up in the "
                     "machine's own settings (docs/house.md, The robot vacuum).")
# Other devices (19 Dec)
DEVICE_MAIN = ("humidifier", "fan", "media_player")     # a device is one with at least one of these
DEVICE_PARTS = DEVICE_MAIN + ("switch", "select", "number")      # what its controls are made from
DEVICE_READINGS = ("sensor", "binary_sensor")
DEVICE_CONFIG_MAX = 200         # names in the machine's lists
DEVICE_OPTIONS_MAX = 40         # values offered for one control
DEVICE_TRIES = 4                # looks at the device after a change (cloud devices take a few seconds)
DEVICES_NOT_SET_UP = ("Other devices are not turned on for Logos on this machine. The Household Admin turns them on in "
                      "the machine's own settings (docs/house.md, Other devices).")
AREAS_FOR = 60.0                # seconds the areas are kept before being read again
SETTLE_SECONDS = 1.5            # Hue reports the new state about a second after the command
EVERYWHERE = {"all", "everything", "everywhere", "whole house", "house", "home", "all lights"}
LIST_NAME_MAX = 40
LIST_NAME_RE = re.compile(r"(?:[^\W_]|[ '\u2019&-])+")      # letters (any language), digits, spaces, ' & -
CREATE_PER_DAY = 5              # new lists per agent in 24 hours
CREATE_WAIT = 5.0               # seconds to wait for the new list to show up in Home Assistant's states
RECENT_SCENES = 6                # a room's scenes set lately, as many as Home's room sheet leads with
PERSON_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")    # a dashboard username: the name of its file
PERSONAL_LISTS_MAX = 50         # personal lists one person may have
PERSONAL_ITEMS_MAX = 500        # items on one personal list
NOT_PERSONAL = ("Personal lists belong to one person and their own agent; you work on the shared lists only "
                "(leave shared out).")
NO_ADMIN = ("Creating lists needs Home Assistant admin access: the Household Admin can turn it on (docs/house.md, "
            "'Creating lists'). Until then, the Household Admin can add one in Home Assistant: Settings > Devices & "
            "services > Add integration > Local To-do.")


# Settings › Permissions, stage 2 (4 Dec): what a lowered agent is told, so it can say where to change it.
LIGHTS_OFF = ("The lights are turned off for you in Settings › Permissions: you can neither see nor switch them. "
              "Your household admin, or whoever manages Logos, can change that there.")
LIGHTS_LOOK_ONLY = ("You may look at the lights but not switch them: that is set in Settings › Permissions. Your "
                    "household admin, or whoever manages Logos, can change it there.")
SCENES_OFF = ("Scenes are turned off for you in Settings › Permissions. Your household admin, or whoever manages Logos, "
              "can change that there.")
_THERE = "Your household admin, or whoever manages Logos, can change that there."
SWITCHES_OFF = (f"Switches and plugs are turned off for you in Settings › Permissions: you can neither see nor switch "
                f"them. {_THERE}")
SWITCHES_LOOK_ONLY = (f"You may look at the switches and plugs but not switch them: that is set in Settings › "
                      f"Permissions. {_THERE}")
VACUUM_OFF = (f"The robot vacuum is turned off for you in Settings › Permissions: you can neither see nor start it. "
              f"{_THERE}")
VACUUM_LOOK_ONLY = (f"You may look at what the robot vacuum is doing but not start, stop or send it anywhere: that is "
                    f"set in Settings › Permissions. {_THERE}")
DEVICES_OFF = (f"The home's other devices are turned off for you in Settings › Permissions: you can neither see nor change "
               f"them. {_THERE}")
DEVICES_LOOK_ONLY = (f"You may look at the home's other devices but not change them: that is set in Settings › "
                     f"Permissions. {_THERE}")
LISTS_OFF = f"The lists are turned off for you in Settings › Permissions: you can neither see nor change them. {_THERE}"
LISTS_LOOK_ONLY = f"You may look at the lists but not change them: that is set in Settings › Permissions. {_THERE}"
SHARED_OFF = (f"The shared lists are turned off for you in Settings › Permissions: you can neither see nor change "
              f"them. {_THERE}")
SHARED_LOOK_ONLY = (f"You may look at the shared lists but not change them: that is set in Settings › Permissions. "
                    f"{_THERE}")
PERSONAL_OFF = (f"Your person's personal lists are turned off for you in Settings › Permissions: you can neither see "
                f"nor change them. {_THERE}")
PERSONAL_LOOK_ONLY = (f"You may look at your person's personal lists but not change them: that is set in Settings › "
                      f"Permissions. {_THERE}")


class Refused(Exception):
    """Something the service will not do. ``str()`` is written for the agent to read."""


def norm(text: Any) -> str:
    """'The Kitchen lights' -> 'kitchen'; how names are compared."""
    s = re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower())
    s = re.sub(r"\b(the|lights?|lamps?)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# ── Home Assistant ───────────────────────────────────────────────────────────

def ws_commands(url: str, token: str, types: List[Any], timeout: float = 10.0) -> List[Any]:
    """The results of commands on Home Assistant's websocket API (this image has no websocket
    library): each a type ("config/area_registry/list") or a whole command ({"type", ...}). Raises
    OSError or ValueError when they cannot be had."""
    u = urllib.parse.urlsplit(url)
    secure = u.scheme == "https"
    port = u.port or (443 if secure else 80)
    sock = socket.create_connection((u.hostname, port), timeout=timeout)
    try:
        if secure:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname)
        f = sock.makefile("rb")

        def read(n: int) -> bytes:
            got = f.read(n)
            if len(got) != n:
                raise OSError("Home Assistant closed the websocket")
            return got

        def frame(opcode: int, data: bytes) -> None:
            mask = os.urandom(4)
            n = len(data)
            head = bytes([0x80 | opcode]) + (bytes([0x80 | n]) if n < 126 else
                                             bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else
                                             bytes([0x80 | 127]) + struct.pack(">Q", n))
            sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

        def message() -> Dict[str, Any]:
            parts, size = [], 0
            while True:
                first, second = read(2)
                n = second & 0x7F
                if n == 126:
                    n = struct.unpack(">H", read(2))[0]
                elif n == 127:
                    n = struct.unpack(">Q", read(8))[0]
                size += n
                if size > 32_000_000:
                    raise ValueError("websocket message too large")
                data, opcode = read(n), first & 0x0F
                if opcode == 8:
                    raise OSError("Home Assistant closed the websocket")
                if opcode == 9:
                    frame(10, data)
                elif opcode in (0, 1):
                    parts.append(data)
                    if first & 0x80:
                        return json.loads(b"".join(parts))

        sock.sendall((f"GET {u.path.rstrip('/')}/api/websocket HTTP/1.1\r\nHost: {u.hostname}:{port}\r\n"
                      "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                      f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\n\r\n").encode())
        if b" 101 " not in f.readline():
            raise OSError("Home Assistant would not open a websocket")
        while f.readline() not in (b"\r\n", b""):
            pass
        message()                                                   # auth_required
        frame(1, json.dumps({"type": "auth", "access_token": token}).encode())
        if message().get("type") != "auth_ok":
            raise OSError("Home Assistant refused the websocket login")
        results = []
        for i, kind in enumerate(types, 1):
            command = dict(kind) if isinstance(kind, dict) else {"type": kind}
            kind = command["type"]
            frame(1, json.dumps({**command, "id": i}).encode())
            reply = message()
            while reply.get("id") != i:
                reply = message()
            if not reply.get("success"):
                raise ValueError(f"Home Assistant refused {kind}")
            results.append(reply.get("result"))
        return results
    finally:
        sock.close()


def entity_areas(areas: List[Dict[str, Any]], entities: List[Dict[str, Any]],
                 devices: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """From the three registries: {entity id: {"area": name or "", "platform", "hidden", "category", "device"}}. An
    entity's own area wins over its device's. ``category`` is Home Assistant's entity category ("config" or
    "diagnostic" for a device's own settings, such as a speaker's mute switch; "" for the thing itself). ``device``:
    the Home Assistant device it belongs to ("" for none), so a robot vacuum's own switches can be told apart."""
    names = {a.get("area_id"): str(a.get("name") or "") for a in areas}
    of_device = {d.get("id"): d.get("area_id") for d in devices}
    return {str(e.get("entity_id")): {"area": names.get(e.get("area_id") or of_device.get(e.get("device_id")), ""),
                                      "platform": str(e.get("platform") or ""),
                                      "hidden": bool(e.get("hidden_by")),
                                      "category": str(e.get("entity_category") or ""),
                                      "device": str(e.get("device_id") or "")} for e in entities}


class HomeAssistant:
    def __init__(self, url: str, token: str, http: Optional[Callable] = None, ws: Optional[Callable] = None,
                 clock: Callable[[], float] = time.monotonic, log: Callable[[str], None] = print):
        self.url = url.rstrip("/")
        self.token = token
        self.http = http or self._urllib
        self.ws = ws or (ws_commands if http is None else None)      # a stand-in http: no areas unless given too
        self.clock, self.log = clock, log
        self._areas: Optional[Dict[str, Dict[str, Any]]] = None
        self._areas_at: Optional[float] = None
        self.device_names: Dict[str, str] = {}       # Home Assistant device id -> its name (19 Dec)

    def registry(self) -> Optional[Dict[str, Dict[str, Any]]]:
        """Where each entity is (:func:`entity_areas`), or None when Home Assistant has never said."""
        if self.ws is None:
            return None
        now = self.clock()
        if self._areas_at is None or now - self._areas_at >= AREAS_FOR:
            self._areas_at = now
            try:
                got = self.ws(self.url, self.token, [
                    "config/area_registry/list", "config/entity_registry/list", "config/device_registry/list"])
                self._areas = entity_areas(*got)
                self.device_names = {str(d.get("id")): html.unescape(str(d.get("name_by_user") or d.get("name") or ""))
                                     for d in got[2]}   # some integrations leave &quot; in a name
            except (OSError, ValueError, TypeError, AttributeError, KeyError) as e:
                self.log(f"areas could not be read ({e}); "
                         + ("using the last ones" if self._areas is not None else "light groups are the rooms"))
        return self._areas

    @staticmethod
    def _urllib(method: str, url: str, headers: Dict[str, str], body: Optional[bytes]) -> Tuple[int, bytes]:
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except OSError:
            return 0, b""

    def _call(self, method: str, path: str, payload: Any = None) -> Any:
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"}
        body = json.dumps(payload).encode() if payload is not None else None
        status, raw = self.http(method, self.url + path, headers, body)
        if status == 0:
            raise Refused("Home Assistant is not answering, so nothing was changed. Say so; do not retry in a loop.")
        if status in (401, 403):
            raise Refused("Home Assistant refused the house service's login. Tell your people; it needs fixing by hand.")
        if status >= 400:
            raise Refused(f"Home Assistant refused the request ({status}).")
        return json.loads(raw or b"null")

    def states(self) -> List[Dict[str, Any]]:
        return self._call("GET", "/api/states") or []

    def service(self, domain: str, service: str, data: Dict[str, Any]) -> None:
        if (domain, service) not in SERVICES:
            raise Refused(f"{domain}.{service} is not something this service does.")
        if domain == "vacuum" and not vacuum_data_ok(service, data):
            raise Refused("That is not something this service asks of the robot vacuum.")
        self._call("POST", f"/api/services/{domain}/{service}", data)

    def todo_items(self, entity_id: str) -> List[Dict[str, Any]]:
        """Every item on one to-do list, open and done (``todo.get_items`` returns a response)."""
        if not entity_id.startswith("todo."):
            raise Refused("That is not a list.")
        got = self._call("POST", "/api/services/todo/get_items?return_response", {"entity_id": entity_id}) or {}
        return list((((got.get("service_response") or {}).get(entity_id)) or {}).get("items") or [])

    def todo_move(self, entity_id: str, uid: str, previous_uid: Optional[str]) -> None:
        """Move one item to just after ``previous_uid`` (None: to the top). Home Assistant has this on its
        websocket only (todo/item/move), not as a service."""
        if not entity_id.startswith("todo."):
            raise Refused("That is not a list.")
        if self.ws is None:
            raise Refused("Items on the shared lists cannot be moved here.")
        command = {"type": "todo/item/move", "entity_id": entity_id, "uid": uid}
        if previous_uid:
            command["previous_uid"] = previous_uid
        try:
            self.ws(self.url, self.token, [command])
        except (OSError, ValueError) as e:
            raise Refused(f"Home Assistant did not move it ({e}), so nothing was changed.")


class ListMaker:
    """The admin login, good for three things: a new Local To-do list (Home Assistant's
    ``local_todo`` config flow), removing one by its name and (9 Dec) renaming one. It has no way to read
    states or call services."""

    def __init__(self, url: str, token: str, http: Optional[Callable] = None, ws: Optional[Callable] = None):
        self._ha = HomeAssistant(url, token, http, ws)

    def _call(self, method: str, path: str, payload: Any = None) -> Any:
        try:
            return self._ha._call(method, path, payload)
        except Refused as e:
            if "login" in str(e):
                raise Refused("Home Assistant refused the admin login used for creating lists. "
                              "Tell your people; it needs fixing by hand (docs/house.md).")
            raise

    def create(self, name: str) -> None:
        """Run the flow for a list called ``name`` (already checked). Raises Refused if Home
        Assistant does not make it."""
        flow = self._call("POST", "/api/config/config_entries/flow",
                          {"handler": "local_todo", "show_advanced_options": False}) or {}
        flow_id = str(flow.get("flow_id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", flow_id) or flow.get("type") != "form":
            raise Refused("Home Assistant would not start a new list "
                          f"({flow.get('reason') or flow.get('type') or 'no answer'}).")
        try:
            done = self._call("POST", f"/api/config/config_entries/flow/{flow_id}", {"todo_list_name": name}) or {}
        except Refused:
            self._abandon(flow_id)
            raise
        if done.get("type") != "create_entry":
            self._abandon(flow_id)
            why = done.get("reason") or ", ".join(str(v) for v in (done.get("errors") or {}).values())
            raise Refused(f"Home Assistant did not make the list ({why or done.get('type') or 'no answer'}).")

    @staticmethod
    def _norm(name: str) -> str:
        return re.sub(r"\s+", " ", str(name or "")).strip().lower()

    def removable(self) -> Dict[str, str]:
        """{name (case and spacing ignored): config entry id} of every Local To-do list that :meth:`remove` can
        remove: a name held by exactly one entry. One admin read; raises Refused when Home Assistant says no."""
        entries = self._call("GET", "/api/config/config_entries/entry?domain=local_todo") or []
        seen: Dict[str, List[str]] = {}
        for e in entries:
            if isinstance(e, dict) and e.get("domain") == "local_todo":
                seen.setdefault(self._norm(e.get("title")), []).append(str(e.get("entry_id") or ""))
        return {k: v[0] for k, v in seen.items()
                if k and len(v) == 1 and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", v[0])}

    def can_remove(self, name: str) -> bool:
        """Whether :meth:`remove` would remove a list called ``name``: the same rules, nothing changed (4 Dec: a move
        to personal checks this before it copies anything)."""
        return self._norm(name) in self.removable()

    def remove(self, name: str) -> bool:
        """Remove the Local To-do list whose config entry is called ``name`` (case and spacing
        ignored; exactly one such entry). False, with nothing removed, when there is none: another
        kind of list (the Shopping List integration) or one renamed in Home Assistant."""
        entry_id = self.removable().get(self._norm(name), "")
        if not entry_id:
            return False
        self._call("DELETE", f"/api/config/config_entries/entry/{entry_id}")
        return True

    def rename(self, name: str, new: str, entity_id: str) -> bool:
        """Rename the Local To-do list whose config entry is called ``name`` (as :meth:`remove` finds it) to ``new``
        (9 Dec). False, with nothing changed, when there is no such entry. Two admin commands on Home Assistant's
        websocket (it has no other way): the name the list is shown under (the entity registry's, which is what
        every screen and agent reads), then the config entry's title, so that Logos still knows the list as one it
        made and can remove it later. The entity id and the items stay as they are. If the title will not change
        the name is put back, so the two never disagree."""
        entry_id = self.removable().get(self._norm(name), "")
        if not entry_id or not entity_id.startswith("todo."):
            return False
        ws = self._ha.ws
        if ws is None:
            raise Refused("Home Assistant cannot be asked to rename a list from here.")
        named = {"type": "config/entity_registry/update", "entity_id": entity_id}
        try:
            ws(self._ha.url, self._ha.token, [{**named, "name": new}])
        except (OSError, ValueError) as e:
            raise Refused(f"Home Assistant did not rename it ({e}), so nothing was changed.")
        try:
            ws(self._ha.url, self._ha.token, [{"type": "config_entries/update", "entry_id": entry_id, "title": new}])
        except (OSError, ValueError) as e:
            try:
                ws(self._ha.url, self._ha.token, [{**named, "name": None}])
            except (OSError, ValueError):
                pass
            raise Refused(f"Home Assistant did not rename it ({e}), so nothing was changed.")
        return True

    def _abandon(self, flow_id: str) -> None:
        try:
            self._ha._call("DELETE", f"/api/config/config_entries/flow/{flow_id}")
        except Exception:
            pass


# ── personal lists (28 Nov) ────────────────────────────────────────────

class PersonalLists:
    """Each person's own lists, one JSON file each: ``{"version", "owner", "lists": [{"name", "owner",
    "created_at", "items": [{"text", "done", "added_at", "done_at", "details"?, "due"?}]}]}``.
    Times are UTC, ``2026-11-28T09:30:00Z``. Callers hold :attr:`lock` from load to save."""

    def __init__(self, root: str, clock: Callable[[], float] = time.time):
        self.root, self.clock = root, clock
        self.lock = threading.RLock()

    def now(self) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock()))

    def _path(self, person: str) -> str:
        if not PERSON_RE.fullmatch(person or ""):
            raise Refused("Personal lists need a person.")
        return os.path.join(self.root, person + ".json")

    def load(self, person: str) -> List[Dict[str, Any]]:
        try:
            with open(self._path(person), encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            raise Refused("The personal lists could not be read just now, so nothing was changed. Say so.")
        return [l for l in (data.get("lists") or []) if isinstance(l, dict) and l.get("name")]

    def save(self, person: str, lists: List[Dict[str, Any]]) -> None:
        """Write the whole file at once: a temporary file beside it, flushed, then renamed over it."""
        path = self._path(person)
        os.makedirs(self.root, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.root, prefix=f".{person}.", suffix=".tmp")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "owner": person, "lists": lists}, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        try:                                          # so the rename itself survives a power cut
            dfd = os.open(self.root, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass


# ── the scenes set lately (6 Dec) ─────────────────────────────────────────────

class RecentScenes:
    """When each scene was last set, by anyone (Home's Lights widget, an agent, a quick command): one small JSON file,
    ``{"scenes": {entity id: epoch seconds}}``. Home's room sheet leads with a room's latest ones. Ids and times only.
    A file that cannot be read or written never fails a call: there is simply nothing recent."""
    FILE = ".scenes-recent.json"        # a dot first: never a person's lists file (PERSON_RE)
    KEEP = 300

    def __init__(self, root: str, clock: Callable[[], float] = time.time):
        self.root, self.clock = root, clock
        self.lock = threading.Lock()

    def _path(self) -> str:
        return os.path.join(self.root, self.FILE)

    def load(self) -> Dict[str, float]:
        try:
            with open(self._path(), encoding="utf-8") as f:
                rows = (json.load(f) or {}).get("scenes") or {}
            return {str(k): float(v) for k, v in rows.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    def note(self, eid: str) -> None:
        with self.lock:
            rows = self.load()
            rows[eid] = round(self.clock(), 1)
            rows = dict(sorted(rows.items(), key=lambda kv: kv[1])[-self.KEEP:])
            try:
                os.makedirs(self.root, mode=0o700, exist_ok=True)
                fd, tmp = tempfile.mkstemp(dir=self.root, prefix=".scenes.", suffix=".tmp")
                try:
                    os.fchmod(fd, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        json.dump({"scenes": rows}, f)
                    os.replace(tmp, self._path())
                except BaseException:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
                    raise
            except OSError:
                pass


# ── what the house looks like ────────────────────────────────────────────────

class House:
    """The allowed part of Home Assistant's states, with rooms worked out."""

    def __init__(self, states: List[Dict[str, Any]], domains: List[str], exclude: List[str],
                 registry: Optional[Dict[str, Dict[str, Any]]] = None, switches: Any = ()):
        """``switches``: the entity ids the household's admin ticked (Settings › Switches and plugs). A switch not
        among them is not in this house at all, for any agent."""
        allowed = {d for d in domains if d in SUPPORTED_DOMAINS}
        skip = set(exclude or [])
        where = registry or {}
        ticked = {str(e) for e in switches or ()}
        self.where = where
        # Never a room light: one hidden in Home Assistant, and a voice speaker's own LED ring.
        for eid, r in where.items():
            if eid.startswith("light.") and (r.get("hidden") or (r.get("platform") == "esphome"
                                                                 and eid.endswith("_led_ring"))):
                skip.add(eid)
        self.by_id: Dict[str, Dict[str, Any]] = {}
        for s in states:
            eid = str(s.get("entity_id") or "")
            domain = eid.split(".", 1)[0]
            if domain == "switch" and eid not in ticked:
                continue
            if domain == "vacuum":                # the robot is the Service's own business (its config), never a light
                continue
            if domain in allowed and domain not in NEVER and eid not in skip:
                self.by_id[eid] = s
        self.groups: Dict[str, Dict[str, Any]] = {}      # light group entity id -> state
        self.lights: Dict[str, Dict[str, Any]] = {}
        for eid, s in self.by_id.items():
            if not eid.startswith("light."):
                continue
            members = (s.get("attributes") or {}).get("entity_id")
            if isinstance(members, list) and members:
                self.groups[eid] = s
            else:
                self.lights[eid] = s
        # A room, zone or group switches its members itself: one with a member that is excluded,
        # never allowed or unknown is never sent as a whole, only as its allowed lights (split).
        everything = {str(s.get("entity_id") or ""): s for s in states}
        self.split: Dict[str, List[str]] = {}
        for rid in self.groups:
            leaves = self._leaves(rid, everything)
            if any(l not in self.lights for l in leaves):
                self.split[rid] = sorted(l for l in leaves if l in self.lights)
        # A scene may set anything: Home Assistant's own scenes list what they set (only allowed
        # lights pass), and a Hue scene sets its room (only a room sent whole passes).
        rooms_by_name = {norm(self.name(s)): rid for rid, s in self.groups.items()}
        self.scenes = {}
        self.scene_lights: Dict[str, List[str]] = {}     # scene -> the single lights it sets (for a quick undo)
        for eid, s in self.by_id.items():
            if not eid.startswith("scene."):
                continue
            a = s.get("attributes") or {}
            sets = a.get("entity_id")
            if isinstance(sets, list) and sets:
                if all(m in self.lights or (m in self.groups and m not in self.split) for m in sets):
                    self.scenes[eid] = s
                    self.scene_lights[eid] = sorted({l for m in sets for l in self._leaves(m, self.by_id)
                                                     if l in self.lights})
            elif a.get("group_name"):
                rid = rooms_by_name.get(norm(a.get("group_name")))
                if rid is not None and rid not in self.split:
                    self.scenes[eid] = s
                    self.scene_lights[eid] = sorted(l for l in self._leaves(rid, self.by_id) if l in self.lights)
        # The rooms: the areas, plus any group no area is named after (a zone). Without areas: the groups.
        self.areas = registry is not None
        self.rooms: Dict[str, Dict[str, Any]] = dict(self.groups)
        if self.areas:
            in_area: Dict[str, List[str]] = {}
            for eid in sorted(self.lights):
                area = str((where.get(eid) or {}).get("area") or "")
                if area:
                    in_area.setdefault(area, []).append(eid)
            named = {norm(a) for a in in_area}
            self.rooms = {rid: g for rid, g in self.groups.items()
                          if str((g.get("attributes") or {}).get("hue_type") or "") != "room"
                          and norm(self.name(g)) not in named}
            for area, members in in_area.items():
                rid = "area." + (re.sub(r"[^a-z0-9]+", "_", area.lower()).strip("_") or str(len(self.rooms)))
                self.rooms[rid] = {"entity_id": rid, "attributes": {"friendly_name": area, "hue_type": "room",
                                                                   "entity_id": members}}
        self.lists = {eid: s for eid, s in self.by_id.items() if eid.startswith("todo.")}
        self.switches = {eid: s for eid, s in self.by_id.items() if eid.startswith("switch.")}

    def area_of(self, eid: str) -> str:
        """The room Home Assistant has it in (its area), or ''."""
        return str((self.where.get(eid) or {}).get("area") or "")

    def resolve_switches(self, targets: List[str], room: str = "") -> List[str]:
        """Names (or entity ids) -> the ticked switches they name. ``room`` tells two of the same name apart."""
        if not self.switches:
            raise Refused(NONE_TICKED)
        names = ", ".join(sorted(self.name(s) for s in self.switches.values()))
        out: List[str] = []
        for raw in targets:
            said = str(raw or "").strip()
            want = switch_norm(said)
            if not want:
                continue
            if SWITCH_ID_RE.fullmatch(said.lower()) and said.lower() not in self.switches:
                raise Refused(f"'{said}' is not among the switches and plugs Logos may switch. The Household Admin "
                              f"chooses them in {SWITCHES_PLACE}. Yours: {names}.")
            hits = [eid for eid, s in self.switches.items()
                    if said.lower() == eid or want in (switch_norm(self.name(s)), switch_norm(eid.split(".", 1)[1].replace("_", " ")))]
            if not hits:                              # "the heater" for "Heater plug"
                hits = [eid for eid, s in self.switches.items() if want == switch_bare(self.name(s))]
            if len(hits) > 1 and room:
                hits = [h for h in hits if norm(self.area_of(h)) == norm(room)]
            if len(hits) > 1:
                rooms = ", ".join(sorted(self.area_of(h) or "no room" for h in hits))
                raise Refused(f"'{said}' is the name of several switches ({rooms}). Say which room.")
            if not hits:
                raise Refused(f"There is no switch or plug called '{said}' that Logos may switch. Yours: {names}. "
                              f"The Household Admin chooses them in {SWITCHES_PLACE}.")
            out += hits
        unique = list(dict.fromkeys(out))
        if not unique:
            raise Refused("Say which switch or plug, by its name.")
        if len(unique) > MAX_SWITCHES:
            raise Refused(f"That is more than {MAX_SWITCHES} switches at once.")
        return unique

    @staticmethod
    def _leaves(eid: str, everything: Dict[str, Dict[str, Any]], seen: frozenset = frozenset()) -> set:
        """The single entities a group switches, through groups inside groups."""
        members = ((everything.get(eid) or {}).get("attributes") or {}).get("entity_id")
        if eid in seen or not (isinstance(members, list) and members):
            return {eid}
        out: set = set()
        for m in members:
            out |= House._leaves(str(m), everything, seen | {eid})
        return out

    @staticmethod
    def name(s: Dict[str, Any]) -> str:
        return str((s.get("attributes") or {}).get("friendly_name") or s.get("entity_id"))

    def members(self, room_id: str) -> List[str]:
        return [m for m in (self.rooms[room_id].get("attributes") or {}).get("entity_id") or [] if m in self.lights]

    def room_kind(self, room_id: str) -> str:
        return str((self.rooms[room_id].get("attributes") or {}).get("hue_type") or "group")

    def together(self, targets: List[str]) -> List[str]:
        """Areas and zones as their lights; then, where every light of a group is among them, the group."""
        lights: List[str] = []
        for t in targets:
            if t in self.rooms:
                lights += self.members(t)
            elif t in self.groups:
                lights += self.split.get(t) or sorted(self._leaves(t, self.groups))
            else:
                lights.append(t)
        left = dict.fromkeys(lights)
        out: List[str] = []
        whole = {g: self._leaves(g, self.groups) for g in self.groups if g not in self.split}
        for g in sorted(whole, key=lambda g: (-len(whole[g]), g)):
            if len(whole[g]) > 1 and whole[g] <= left.keys():
                out.append(g)
                for l in whole[g]:
                    del left[l]
        return out + list(left)

    def room_of(self, light_id: str) -> str:
        """The room (not zone) a light is in, by name, or ''."""
        for rid in sorted(self.rooms, key=lambda r: (self.room_kind(r) != "room", r)):
            if light_id in self.members(rid):
                return self.name(self.rooms[rid])
        return ""

    def resolve_lights(self, targets: List[str]) -> List[str]:
        """Names (a room, a zone, a light, or 'everything') -> entity ids to send the command to.
        A whole Hue room or zone is sent as the group itself, so Hue changes it in one go."""
        out: List[str] = []
        for raw in targets:
            want = norm(raw)
            if not want:
                continue
            if want in EVERYWHERE:
                rooms = [r for r in self.rooms if self.room_kind(r) == "room"] or list(self.rooms)
                covered = {m for r in rooms for m in self.members(r)}
                out += rooms + [l for l in self.lights if l not in covered]
                continue
            every = {**self.rooms, **self.lights}
            exact = str(raw).strip().lower()
            hits = [eid for eid, s in every.items() if exact in (self.name(s).lower(), eid.lower())]
            if not hits:
                hits = [eid for eid, s in every.items()
                        if want in (norm(self.name(s)), norm(eid.split(".", 1)[1].replace("_", " ")))]
                rooms = [h for h in hits if h in self.rooms]
                if len(rooms) == 1 and all(h in rooms or h in self.members(rooms[0]) for h in hits):
                    hits = rooms                 # "the bathroom" = the room, not also its one lamp
            if not hits:
                hits = [eid for eid, s in every.items() if want in norm(self.name(s))]
                if len(hits) > 1:
                    names = sorted(self.name(every[h]) for h in hits)
                    raise Refused(f"'{raw}' could mean several lights: {', '.join(names)}. Say which.")
            if not hits:                                  # "kitchen counter": the room and the light's name
                words = set(want.split())
                hits = [eid for eid, s in every.items()
                        if words <= set(norm(self.name(s)).split()) | set(norm(eid.split(".", 1)[1].replace("_", " ")).split())]
                if len(hits) > 1:
                    names = sorted(self.name(every[h]) for h in hits)
                    raise Refused(f"'{raw}' could mean several lights: {', '.join(names)}. Say which.")
            if not hits:
                raise Refused(f"There is no light or room called '{raw}'. "
                              f"Rooms: {', '.join(sorted(self.name(s) for s in self.rooms.values())) or 'none'}. "
                              "Use list_lights to see every light.")
            out += hits
        flat = self.together(out) if self.areas else [l for e in out for l in self.split.get(e, [e])]
        unique = list(dict.fromkeys(flat))
        if not unique:
            raise Refused("Say which lights: a room, a light, or 'everything'.")
        if len(unique) > MAX_TARGETS:
            raise Refused(f"That is more than {MAX_TARGETS} lights at once; name rooms instead.")
        return unique

    def scene_view(self, eid: str) -> Dict[str, str]:
        """A scene as Logos's quick commands see it: its own name and its room ("Relax", "Living Room")."""
        a = self.scenes[eid].get("attributes") or {}
        room = str(a.get("group_name") or "")
        if not room:                                  # Home Assistant's own scene: the one room of all it sets
            rooms = {self.room_of(l) for l in self.scene_lights.get(eid) or []}
            room = rooms.pop() if len(rooms) == 1 else ""
        return {"id": eid, "name": str(a.get("name") or self.name(self.scenes[eid])), "room": room}

    def resolve_scene(self, scene: str, room: str = "") -> str:
        if scene in self.scenes and not room:         # its id, as fast_index gave it (Logos's quick commands)
            return scene
        want, where = norm(scene), norm(room)
        found = []
        for eid, s in self.scenes.items():
            a = s.get("attributes") or {}
            scene_name = norm(a.get("name") or self.name(s))
            group = norm(a.get("group_name") or "")
            if where and group != where and not norm(self.name(s)).startswith(where):
                continue
            if want in (scene_name, norm(self.name(s))):
                found.append(eid)
        if len(found) == 1:
            return found[0]
        if not found:
            raise Refused(f"There is no scene '{scene}'{' in ' + room if room else ''}. Use list_scenes.")
        rooms = sorted({str((self.scenes[e].get("attributes") or {}).get("group_name") or "?") for e in found})
        raise Refused(f"'{scene}' is a scene in several rooms ({', '.join(rooms)}). Say which room.")


    def resolve_list(self, name: str) -> str:
        """'shopping' -> todo.shopping_list. With one list, an empty name means that one."""
        if not self.lists:
            raise Refused("There are no shared lists in Home Assistant yet. The Household Admin can add one "
                          "(Settings > Devices & services > Add integration > Local To-do).")
        want = list_norm(name)
        if not want:
            if len(self.lists) == 1:
                return next(iter(self.lists))
            raise Refused(f"Say which list: {', '.join(sorted(self.name(s) for s in self.lists.values()))}.")
        hits = [eid for eid, s in self.lists.items()
                if want in (list_norm(self.name(s)), list_norm(eid.split(".", 1)[1].replace("_", " ")))]
        if not hits:
            hits = [eid for eid, s in self.lists.items() if want in list_norm(self.name(s))]
        if len(hits) == 1:
            return hits[0]
        names = ", ".join(sorted(self.name(self.lists[h]) for h in hits) if hits
                          else sorted(self.name(s) for s in self.lists.values()))
        raise Refused(f"'{name}' could be several lists: {names}. Say which." if hits
                      else f"There is no list called '{name}'. Lists: {names}.")


def vacuum_data_ok(service: str, data: Any) -> bool:
    """Whether ``data`` is one of the few things this service ever sends to ``vacuum.<service>``: the last check
    before Home Assistant, whatever built it. ``send_command`` only as ``room_clean`` with whole numbers for the
    rooms and the map and a way of cleaning from the fixed lists; every other call with the robot's id alone."""
    if not isinstance(data, dict) or not isinstance(data.get("entity_id"), str) \
            or not VACUUM_ID_RE.fullmatch(data["entity_id"]):
        return False
    if service != "send_command":
        return set(data) == {"entity_id"}
    params = data.get("params")
    if set(data) != {"entity_id", "command", "params"} or data["command"] != VACUUM_COMMAND \
            or not isinstance(params, dict):
        return False
    if not {"room_ids", "map_id", "clean_mode", "fan_speed"} <= set(params) \
            or not set(params) <= {"room_ids", "map_id", "clean_mode", "fan_speed", "water_level"}:
        return False
    ids = params["room_ids"]
    whole = lambda n: type(n) is int and 0 <= n <= VACUUM_ROOM_ID_MAX
    return (isinstance(ids, list) and 0 < len(ids) <= VACUUM_MAX_ROOMS and all(whole(i) for i in ids)
            and whole(params["map_id"]) and params["clean_mode"] in VACUUM_CLEAN_MODES
            and params["fan_speed"] in VACUUM_FAN_SPEEDS
            and ("water_level" not in params or params["water_level"] in VACUUM_WATER_LEVELS))


def vacuum_norm(text: Any) -> str:
    """'The Living-Room' -> 'living room'; how the robot's room and preset names are compared."""
    s = re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower())
    return re.sub(r"\s+", " ", re.sub(r"\b(the|my|our)\b", " ", s)).strip()


def vacuum_bare(text: Any) -> str:
    """'living room' -> 'living': the name without the word 'room', for "the living" said for "Living Room"."""
    return re.sub(r"\s+", " ", re.sub(r"\brooms?\b", " ", vacuum_norm(text))).strip()


def _vacuum_words(text: Any, most: int) -> str:
    """A name or a description from the machine's config: one line of ordinary text, or ''."""
    if not isinstance(text, str):
        return ""
    t = re.sub(r"\s+", " ", text).strip()
    return t if 0 < len(t) <= most and t.isprintable() else ""


def vacuum_settings(raw: Any) -> Optional[Dict[str, Any]]:
    """The machine's robot vacuum config, checked whole: None when there is none; ValueError (saying what is wrong)
    for one that cannot be used, so that a mistake turns the robot off instead of being half understood.

    ``{"entity": "vacuum.example_robot", "room_names": {"3": "Study"}, "hide_rooms": [4], "presets": {"after
    dinner": {"rooms": ["Kitchen", "Hall"], "mode": "hoover", "description": "..."}}}``; optional ``map_select``
    and ``sensors`` ({"battery", "task", "dock", "error"}) when Home Assistant's ids for them are not the robot's
    own id with the usual endings."""
    if raw is None or raw == {}:
        return None
    if not isinstance(raw, dict):
        raise ValueError("the robot vacuum's config must be an object")
    unknown = set(raw) - {"entity", "map_select", "sensors", "room_names", "hide_rooms", "presets"}
    if unknown:
        raise ValueError(f"unknown keys: {', '.join(sorted(map(str, unknown)))}")
    entity = raw.get("entity")
    if not isinstance(entity, str) or not VACUUM_ID_RE.fullmatch(entity):
        raise ValueError("entity must be the robot's Home Assistant id, such as vacuum.example_robot")
    obj = entity.split(".", 1)[1]
    select = raw.get("map_select", f"select.{obj}_switch_map")
    if not isinstance(select, str) or not VACUUM_SELECT_RE.fullmatch(select):
        raise ValueError("map_select must be a select's id")
    given = raw.get("sensors", {})
    if not isinstance(given, dict) or set(given) - set(VACUUM_SENSORS):
        raise ValueError(f"sensors may name only {', '.join(VACUUM_SENSORS)}")
    sensors = {}
    for key, ending in VACUUM_SENSORS.items():
        sid = given.get(key, f"sensor.{obj}_{ending}")
        if not isinstance(sid, str) or not VACUUM_SENSOR_RE.fullmatch(sid):
            raise ValueError(f"sensors.{key} must be a sensor's id")
        sensors[key] = sid

    def room_id(v: Any) -> int:
        n = int(v) if isinstance(v, str) and v.isdigit() else v
        if type(n) is not int or not 0 <= n <= VACUUM_ROOM_ID_MAX:
            raise ValueError(f"{v!r} is not a room number")
        return n

    names_raw = raw.get("room_names", {})
    if not isinstance(names_raw, dict):
        raise ValueError("room_names must be an object: the robot's room number, then the name to use")
    names: Dict[str, str] = {}
    for k, v in names_raw.items():
        name = _vacuum_words(v, 60)
        if not name:
            raise ValueError(f"room_names[{k!r}] must be a short name")
        names[str(room_id(k))] = name
    hide_raw = raw.get("hide_rooms", [])
    if not isinstance(hide_raw, list):
        raise ValueError("hide_rooms must be a list of room numbers")
    hide = sorted({room_id(v) for v in hide_raw})
    presets_raw = raw.get("presets", {})
    if not isinstance(presets_raw, dict) or len(presets_raw) > VACUUM_MAX_PRESETS:
        raise ValueError(f"presets must be an object of at most {VACUUM_MAX_PRESETS}")
    presets: Dict[str, Dict[str, Any]] = {}
    seen = set()
    for k, v in presets_raw.items():
        name = _vacuum_words(k, 40)
        key = vacuum_norm(name)
        if not key or key in VACUUM_EVERYWHERE or key in VACUUM_MODE_WORDS or key in seen:
            raise ValueError(f"preset {k!r} needs a short name of its own")
        seen.add(key)
        if not isinstance(v, dict) or set(v) - {"rooms", "mode", "description"}:
            raise ValueError(f"preset {name!r} may have rooms, mode and description")
        rooms = v.get("rooms")
        if rooms != "everywhere":
            if not isinstance(rooms, list) or not 0 < len(rooms) <= VACUUM_MAX_ROOMS:
                raise ValueError(f"preset {name!r} needs rooms: a list of names or numbers, or \"everywhere\"")
            rooms = [room_id(r) if type(r) is int else _vacuum_words(r, 60) for r in rooms]
            if any(r == "" for r in rooms):
                raise ValueError(f"preset {name!r}: a room is a name or a number")
        one: Dict[str, Any] = {"rooms": rooms}
        if "mode" in v:
            if v["mode"] not in VACUUM_MODES:
                raise ValueError(f"preset {name!r}: mode is one of {', '.join(VACUUM_MODES)}")
            one["mode"] = v["mode"]
        if "description" in v:
            words = _vacuum_words(v["description"], 200)
            if not words:
                raise ValueError(f"preset {name!r}: description is one short line")
            one["description"] = words
        presets[name] = one
    return {"entity": entity, "map_select": select, "sensors": sensors, "room_names": names, "hide_rooms": hide,
            "presets": presets}


def switch_norm(text: Any) -> str:
    """'The Heater plug' -> 'heater plug'; how the names of switches are compared."""
    s = re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower())
    return re.sub(r"\s+", " ", re.sub(r"\b(the|my|our)\b", " ", s)).strip()


def switch_bare(text: Any) -> str:
    """'Heater plug' -> 'heater': the name without the word for what it is."""
    return re.sub(r"\s+", " ", re.sub(r"\b(plugs?|switch(?:es)?|sockets?|outlets?)\b", " ", switch_norm(text))).strip()


def switch_view(s: Dict[str, Any], room: str = "") -> Dict[str, Any]:
    out: Dict[str, Any] = {"name": House.name(s), "state": s.get("state")}
    if room:
        out["room"] = room
    return out


def list_norm(text: Any) -> str:
    """'The shopping list' -> 'shopping'; how list names are compared."""
    s = re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower())
    s = re.sub(r"\btodos?\b", "to do", s)                 # "todo", "to-do" and "to do" are one name
    s = re.sub(r"\b(the|our|my|lists?)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_list_name(text: Any) -> str:
    """A new list's name: one line, 1-40 letters, digits, spaces and ' & -."""
    name = re.sub(r"\s+", " ", str(text or "")).strip()
    if not name:
        raise Refused("Say what the new list is called.")
    if len(name) > LIST_NAME_MAX:
        raise Refused(f"A list name is at most {LIST_NAME_MAX} characters; keep it short (e.g. 'Wedding').")
    if not LIST_NAME_RE.fullmatch(name):
        raise Refused("A list name is letters, numbers, spaces and ' & - only.")
    return name


def clean_item(text: Any) -> str:
    """One item as it goes on the list: one line, trimmed, at most 200 characters."""
    item = re.sub(r"\s+", " ", str(text or "")).strip()
    if not item:
        raise Refused("An item cannot be empty.")
    if len(item) > 200:
        raise Refused("An item is at most 200 characters; keep it short.")
    return item


def clean_due(value: Any) -> str:
    """A due date as YYYY-MM-DD, or ''."""
    due = str(value or "").strip()
    if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
        raise Refused("A due date is written YYYY-MM-DD (run date first to work it out).")
    return due


def entry(raw: Any) -> Dict[str, str]:
    """One item to add: a plain string, or {"item", "details", "due"}."""
    if isinstance(raw, dict):
        out = {"item": clean_item(raw.get("item")), "details": str(raw.get("details") or "").strip(),
               "due": clean_due(raw.get("due"))}
    else:
        out = {"item": clean_item(raw), "details": "", "due": ""}
    if len(out["details"]) > 1000:
        raise Refused("Details are at most 1000 characters.")
    if len(out["item"]) > TITLE_MAX:
        raise Refused(f"'{out['item'][:40]}...' is too long for a title ({len(out['item'])} characters; the app "
                      f"cuts them after about {TITLE_MAX}). Keep the title short in their words and put "
                      "the rest in details.")
    return out


# Home Assistant's colour modes (supported_color_modes): any of these is a light that takes a colour; one with
# only color_temp takes whites (a warm-to-cool temperature); onoff/brightness take neither (Home's Lights widget, 4 Dec).
COLOUR_MODES = {"hs", "xy", "rgb", "rgbw", "rgbww"}


def light_can(s: Dict[str, Any]) -> str:
    """"colour", "white" (colour temperature only) or "" (on/off and brightness only)."""
    modes = set((s.get("attributes") or {}).get("supported_color_modes") or [])
    return "colour" if modes & COLOUR_MODES else "white" if "color_temp" in modes else ""


def light_view(s: Dict[str, Any]) -> Dict[str, Any]:
    a = s.get("attributes") or {}
    out: Dict[str, Any] = {"name": House.name(s), "state": s.get("state")}
    can = light_can(s)
    if can:
        out["can"] = can
    if s.get("state") == "on":
        if a.get("brightness") is not None:
            out["brightness"] = round(int(a["brightness"]) * 100 / 255)
        if a.get("color_mode") == "color_temp" and a.get("color_temp_kelvin"):
            out["kelvin"] = int(a["color_temp_kelvin"])
        elif a.get("rgb_color"):
            out["rgb"] = list(a["rgb_color"])
    return out


# ── the service ──────────────────────────────────────────────────────────────

# ── the other devices (19 Dec) ────────────────────────────────────────────────

def device_settings(raw: Any) -> Optional[Dict[str, Any]]:
    """The machine's ``devices`` config, checked: ``{"devices": "all" | [names], "exclude": [names or entity ids]}``.
    None when there is none; ValueError for one with a mistake (then no agent has any)."""
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) - {"devices", "exclude"}:
        raise ValueError("it must hold devices and exclude, nothing else")
    which, out = raw.get("devices"), raw.get("exclude", [])
    for label, names in (("devices", [] if which == "all" else which), ("exclude", out)):
        if not isinstance(names, list) or len(names) > DEVICE_CONFIG_MAX \
                or any(not isinstance(n, str) or not n.strip() for n in names):
            raise ValueError(f"{label} must be a list of names" + (' or "all"' if label == "devices" else ""))
    return {"devices": "all" if which == "all" else sorted(set(which)), "exclude": sorted(set(out))}


def device_norm(text: Any) -> str:
    return re.sub(r"^the ", "", re.sub(r"\s+", " ", re.sub(r"[\W_]+", " ", str(text or "").lower())).strip())


def home_devices(states: List[Dict[str, Any]], where: Dict[str, Dict[str, Any]], names: Dict[str, str],
                 cfg: Dict[str, Any], exclude: Any = ()) -> List[Dict[str, Any]]:
    """The devices an agent may have: ``[{"name", "room", "parts": {entity id: state}, "readings": {...}}]``."""
    barred = {device_norm(n) for n in cfg["exclude"]}
    barred_ids = {n.strip().lower() for n in cfg["exclude"]} | {str(e).lower() for e in exclude or ()}
    only = None if cfg["devices"] == "all" else {device_norm(n) for n in cfg["devices"]}
    by_id = {str(s.get("entity_id") or ""): s for s in states}
    kinds: Dict[str, set] = {}                          # device -> every domain on it, hidden or not
    for eid, r in where.items():
        if r.get("device"):
            kinds.setdefault(r["device"], set()).add(eid.split(".", 1)[0])
    found: Dict[str, Dict[str, Any]] = {}
    for eid, r in sorted(where.items()):
        dev, domain = r.get("device"), eid.split(".", 1)[0]
        if not dev or eid not in by_id or r.get("hidden") or r.get("category") == "diagnostic" or eid in barred_ids:
            continue
        if kinds[dev] & (set(NEVER) | {"vacuum"}) or ("assist_satellite" in kinds[dev] and domain != "media_player"):
            continue
        name = names.get(dev) or ""
        if not name or device_norm(name) in barred or (only is not None and device_norm(name) not in only):
            continue
        d = found.setdefault(dev, {"name": name, "room": "", "parts": {}, "readings": {}})
        if domain in DEVICE_PARTS:
            d["parts"][eid] = by_id[eid]
        elif domain in DEVICE_READINGS:
            d["readings"][eid] = by_id[eid]
        if domain in DEVICE_MAIN and not d["room"]:
            d["room"] = str(r.get("area") or "")
    return sorted((d for d in found.values() if any(e.split(".", 1)[0] in DEVICE_MAIN for e in d["parts"])),
                  key=lambda d: (d["name"].lower(), d["room"].lower()))


def part_name(s: Dict[str, Any], device: str) -> str:
    """'Dehumidifier Child lock' on the device Dehumidifier -> 'child lock'."""
    name = House.name(s)
    if name.lower().startswith(device.lower()):
        name = name[len(device):]
    return name.strip().lower() or "power"


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        n = float(str(value).strip().rstrip("%").strip())
    except ValueError:
        return None
    return n if abs(n) < 1e9 else None                   # never nan or infinity


def _tidy(n: Any) -> Any:
    return int(n) if isinstance(n, float) and n == int(n) else n


def device_controls(d: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What can be set on a device, from what Home Assistant says each part can do: ``{"control", "value", "takes"}`` for
    the agent, and ``part`` and ``call`` (value -> service, data) for the service alone. ``takes`` is "on or off", a
    ``[low, high]`` range or a list of the values. A part that is not reachable gives none."""
    out: List[Dict[str, Any]] = []
    have = {e.split(".", 1)[0] for e in d["parts"]}
    taken: set = set()

    def add(eid: str, control: str, value: Any, takes: Any, call: Callable[[Any], Tuple[str, Dict[str, Any]]]) -> None:
        name, n = control, 2
        while name in taken:
            name, n = f"{control} {n}", n + 1
        taken.add(name)
        out.append({"control": name, "value": value, "takes": takes, "part": eid, "call": call})

    def on_off(v: bool) -> Tuple[str, Dict[str, Any]]:
        return ("turn_on" if v else "turn_off"), {}

    order = {k: i for i, k in enumerate(DEVICE_PARTS)}
    for eid, s in sorted(d["parts"].items(), key=lambda kv: (order[kv[0].split(".", 1)[0]], kv[0])):
        domain, a, state = eid.split(".", 1)[0], s.get("attributes") or {}, str(s.get("state") or "")
        if state in ("unavailable", ""):
            continue
        can = a.get("supported_features") if isinstance(a.get("supported_features"), int) else 0
        onoff = "on" if state not in ("off", "standby") else "off"
        if domain == "humidifier":
            add(eid, "power", onoff, "on or off", on_off)
            low, high = _number(a.get("min_humidity")), _number(a.get("max_humidity"))
            if low is not None and high is not None:
                add(eid, "target humidity", a.get("humidity"), [_tidy(low), _tidy(high)],
                    lambda v: ("set_humidity", {"humidity": int(round(v))}))
            if can & 1 and a.get("available_modes"):
                add(eid, "mode", a.get("mode"), list(a["available_modes"]), lambda v: ("set_mode", {"mode": v}))
        elif domain == "fan":
            if "humidifier" not in have:                 # on those the fan is the machine's own: power is the machine's
                add(eid, "power", onoff, "on or off", on_off)
            if can & 1:
                # 0 would turn the fan off (and on some the whole machine): that is what power is for
                add(eid, "fan speed", a.get("percentage"), [1, 100],
                    lambda v: ("set_percentage", {"percentage": int(round(v))}))
            if can & 8 and a.get("preset_modes"):
                add(eid, "fan mode", a.get("preset_mode"), list(a["preset_modes"]),
                    lambda v: ("set_preset_mode", {"preset_mode": v}))
            if can & 2:
                add(eid, "swing", "on" if a.get("oscillating") else "off", "on or off",
                    lambda v: ("oscillate", {"oscillating": v}))
        elif domain == "media_player":
            powers = (["on"] if can & 128 else []) + (["off"] if can & 256 else [])
            if powers:
                add(eid, "power", onoff, "on or off" if len(powers) == 2 else powers,
                    lambda v: ("turn_on" if v in (True, "on") else "turn_off", {}))
            if can & 4:
                level = _number(a.get("volume_level"))
                add(eid, "volume", None if level is None else int(round(level * 100)), [0, 100],
                    lambda v: ("volume_set", {"volume_level": round(v / 100, 2)}))
            if can & 8:
                add(eid, "mute", "on" if a.get("is_volume_muted") else "off", "on or off",
                    lambda v: ("volume_mute", {"is_volume_muted": v}))
            plays = {"play": "media_play", "pause": "media_pause", "stop": "media_stop", "next": "media_next_track",
                     "previous": "media_previous_track"}
            bits = {"play": 16384, "pause": 1, "stop": 4096, "next": 32, "previous": 16}
            offered = [k for k in plays if can & bits[k]]
            if offered:
                add(eid, "playback", state, offered, lambda v: (plays[v], {}))
            if can & 2048 and a.get("source_list"):
                add(eid, "source", a.get("source"), list(a["source_list"]), lambda v: ("select_source", {"source": v}))
        elif domain == "switch":
            add(eid, part_name(s, d["name"]), onoff, "on or off", on_off)
        elif domain == "select" and a.get("options"):
            add(eid, part_name(s, d["name"]), state, list(a["options"]), lambda v: ("select_option", {"option": v}))
        elif domain == "number":
            low, high = _number(a.get("min")), _number(a.get("max"))
            if low is not None and high is not None:
                add(eid, part_name(s, d["name"]), _tidy(_number(state)), [_tidy(low), _tidy(high)],
                    lambda v: ("set_value", {"value": v}))
    return out


def control_value(c: Dict[str, Any], said: Any) -> Any:
    """What the agent said, as the control takes it, or Refused with what it does take."""
    takes = c["takes"]
    if takes == "on or off":
        got = {"on": True, "true": True, "off": False, "false": False}.get(str(said).strip().lower())
        if got is None:
            raise Refused(f"'{c['control']}' takes on or off.")
        return got
    if len(takes) == 2 and all(isinstance(t, (int, float)) for t in takes):
        n = _number(said)
        if n is None or not takes[0] <= n <= takes[1]:
            raise Refused(f"'{c['control']}' takes a number from {takes[0]} to {takes[1]}.")
        return _tidy(n)
    text = "on" if said is True else "off" if said is False else str(said).strip()
    for t in takes:
        if text == str(t):
            return t
    hits = [t for t in takes if device_norm(t) == device_norm(text)]
    if len(hits) != 1:
        raise Refused(f"'{c['control']}' takes one of: {', '.join(map(str, takes[:DEVICE_OPTIONS_MAX]))}.")
    return hits[0]


def device_view(d: Dict[str, Any], full: bool = False) -> Dict[str, Any]:
    """One device for an agent: what it is doing, its readings, and (``full``) every control with what it takes."""
    controls = device_controls(d)
    out: Dict[str, Any] = {"name": d["name"], "room": d["room"]}
    if not controls:
        out["state"] = "not reachable"
        return out
    readings, problems = {}, []
    for eid, s in sorted(d["readings"].items()):
        state, a = str(s.get("state") or ""), s.get("attributes") or {}
        if state in ("unavailable", "unknown", "") or len(state) > 100:
            continue
        name = part_name(s, d["name"])
        if eid.startswith("sensor."):
            readings[name] = (state + " " + str(a.get("unit_of_measurement") or "")).strip()
        elif a.get("device_class") == "problem":
            if state == "on":
                problems.append(name)
        else:
            readings[name] = state
    if readings:
        out["readings"] = readings
    if problems:
        out["problems"] = problems
    if full:
        out["controls"] = [{"control": c["control"], "now": c["value"],
                            "takes": f"{c['takes'][0]} to {c['takes'][1]}" if len(c["takes"]) == 2 and all(
                                isinstance(t, (int, float)) for t in c["takes"]) else
                            c["takes"] if isinstance(c["takes"], str) else c["takes"][:DEVICE_OPTIONS_MAX]}
                           for c in controls]
    else:
        out["now"] = {c["control"]: c["value"] for c in controls if c["value"] is not None}
    return out


class Service:
    """``agents``: name -> {"token", "domains": [...], "exclude": [entity ids]}, and for an agent lowered in
    Settings › Permissions also "levels" ({"light": "none" | "read", "scene": "none", "todo": "none" | "read",
    "personal": "none" | "read", "switch": "none" | "read"}: what it is refused; ``todo`` is the shared lists,
    ``personal`` its person's own) and
    "dashboard_token" (Logos's own screens: its person switching the lights or working the lists themselves, whom the
    levels do not bind). ``person=True`` on a call means it came with that token; for the lists the same is kept for
    the length of the call in ``_screen`` (one thread a request), so every list tool need not carry it."""

    def __init__(self, ha: HomeAssistant, agents: Dict[str, Dict[str, Any]], log: Callable[[str], None] = print,
                 sleep: Callable[[float], None] = time.sleep, lists_admin: Optional[ListMaker] = None,
                 clock: Callable[[], float] = time.time, personal: Optional[PersonalLists] = None,
                 switches: Any = (), settings_token: str = "", vacuum: Any = None,
                 recent: Optional[RecentScenes] = None, devices: Any = None):
        """``devices``: the machine's other-devices config (the config's ``devices``); with none, or one that cannot be
        used, there are none for any agent. ``switches``: the entity ids ticked in Settings › Switches and plugs (the config's ``switches``).
        ``settings_token``: Logos's own, for that screen's list of every switch (never an agent's).
        ``vacuum``: the machine's robot vacuum config (the config's ``vacuum``); with none, or one that cannot be
        used, there is no robot for any agent."""
        self.ha, self.agents, self.log, self.sleep = ha, agents, log, sleep
        try:
            self.vacuum = vacuum_settings(vacuum)
        except ValueError as e:
            log(f"the robot vacuum is off: its config cannot be used ({e})")
            self.vacuum = None
        try:
            self.devices = device_settings(devices)
        except ValueError as e:
            log(f"the other devices are off: their config cannot be used ({e})")
            self.devices = None
        self.switches = sorted({str(e) for e in switches or () if SWITCH_ID_RE.fullmatch(str(e))})[:SWITCHES_MAX]
        self.settings_token = str(settings_token or "")
        self.lists_admin, self.clock = lists_admin, clock
        self.personal = personal                       # None: no personal lists (no volume for them)
        self.recent = recent                           # None: nowhere to keep which scenes were set lately
        self._lists_lock = personal.lock if personal is not None else threading.RLock()
        self._created: Dict[str, List[float]] = {}     # agent -> when it created lists (rate limit)
        self._create_lock = threading.Lock()
        self._screen = threading.local()               # .on: this call came with a dashboard token (handle_rpc)

    def agent_for_token(self, token: str) -> Optional[str]:
        for name, a in self.agents.items():
            if token and a.get("token") and hmac.compare_digest(token.encode(), a["token"].encode()):
                return name
        return None

    def person_for_token(self, token: str) -> Optional[str]:
        """The agent whose lights Logos's own screens are using with this token (its ``dashboard_token``), or None."""
        for name, a in self.agents.items():
            mine = a.get("dashboard_token")
            if token and mine and hmac.compare_digest(token.encode(), str(mine).encode()):
                return name
        return None

    def level(self, agent: str, domain: str, person: bool = False) -> str:
        """``none``, ``read`` or ``tell`` (everything its domains give): the level Settings › Permissions leaves it."""
        if person or getattr(self._screen, "on", False):
            return "tell"
        lv = (self.agents[agent].get("levels") or {}).get(domain)
        return lv if lv in ("none", "read") else "tell"

    def list_levels(self, agent: str) -> Tuple[str, str]:
        """``(shared, personal)``: what Settings › Permissions leaves it of the shared lists and of its person's own
        (``none`` for an agent with no person of its own, as ever)."""
        return self.level(agent, "todo"), (self.level(agent, "personal") if self._owner(agent) else "none")

    def _need_lists(self, agent: str, change: bool = False) -> None:
        """Before every list tool. ``change``: adding, ticking, changing, removing, making: not only looking. Which
        list it is (shared or personal) is checked again once it is found (:meth:`_find`)."""
        if "todo" not in (self.agents[agent].get("domains") or []):
            raise Refused("You are not set up to control todos.")
        levels = self.list_levels(agent)
        if "tell" in levels:
            return
        if levels == ("none", "none"):
            raise Refused(LISTS_OFF)
        if change:
            raise Refused(LISTS_LOOK_ONLY)

    def _may_change(self, agent: str, kind: str) -> None:
        shared, personal = self.list_levels(agent)
        if kind == "shared" and shared != "tell":
            raise Refused(SHARED_OFF if shared == "none" else SHARED_LOOK_ONLY)
        if kind == "personal" and personal != "tell":
            raise Refused(PERSONAL_OFF if personal == "none" else PERSONAL_LOOK_ONLY)

    def house(self, agent: str) -> House:
        a = self.agents[agent]
        return House(self.ha.states(), list(a.get("domains") or []), list(a.get("exclude") or []), self.ha.registry(),
                     self.switches)

    def is_settings(self, token: str) -> bool:
        return bool(token and self.settings_token
                    and hmac.compare_digest(token.encode(), self.settings_token.encode()))

    def all_switches(self) -> Dict[str, Any]:
        """Every switch and plug Home Assistant has, for the admin's pick-list (Settings › Switches and plugs): name,
        room, state and whether it is ticked. Only ever answered to Logos's own settings token. A device's own
        settings (a speaker's mute, a child lock: Home Assistant's "config" and "diagnostic" entities) and switches
        hidden in Home Assistant are left out: they are not things in the home to switch. So is every switch on the same
        Home Assistant device as a robot vacuum (5 Dec): "find the robot", "this room is selected for cleaning" are
        the robot's own settings, which some integrations do not mark as such. The robot vacuum's cleaning never uses
        them (it names rooms by number, ``room_clean``)."""
        where = self.ha.registry() or {}
        robots = {str(r.get("device") or "") for eid, r in where.items() if eid.startswith("vacuum.")} - {""}
        ticked = set(self.switches)
        rows = []
        for s in self.ha.states():
            eid = str(s.get("entity_id") or "")
            r = where.get(eid) or {}
            if not SWITCH_ID_RE.fullmatch(eid) or r.get("hidden") or r.get("category") \
                    or (r.get("device") in robots and eid not in ticked):    # one ticked before stays, to untick
                continue
            rows.append({"id": eid, "name": House.name(s), "room": str(r.get("area") or ""),
                         "state": str(s.get("state") or ""), "ticked": eid in ticked})
        rows.sort(key=lambda x: (x["room"].lower() or "~", x["name"].lower(), x["id"]))
        gone = sorted(ticked - {x["id"] for x in rows})
        return {"switches": rows, "gone": gone}

    def _need(self, agent: str, domain: str, change: bool = False, person: bool = False) -> None:
        """``change``: switching, not only looking. A scene sets lights, so starting one needs the lights too."""
        if domain not in (self.agents[agent].get("domains") or []):
            raise Refused(f"You are not set up to control {domain}s.")
        if person:
            return
        lv = self.level(agent, domain)
        if domain == "light" and (lv == "none" or (change and lv == "read")):
            raise Refused(LIGHTS_OFF if lv == "none" else LIGHTS_LOOK_ONLY)
        if domain == "switch" and (lv == "none" or (change and lv == "read")):
            raise Refused(SWITCHES_OFF if lv == "none" else SWITCHES_LOOK_ONLY)
        if domain == "vacuum" and (lv == "none" or (change and lv == "read")):
            raise Refused(VACUUM_OFF if lv == "none" else VACUUM_LOOK_ONLY)
        if domain == "device" and (lv == "none" or (change and lv == "read")):
            raise Refused(DEVICES_OFF if lv == "none" else DEVICES_LOOK_ONLY)
        if domain == "scene":
            if lv != "tell":
                raise Refused(SCENES_OFF)
            if change and self.level(agent, "light") != "tell":
                raise Refused(LIGHTS_OFF if self.level(agent, "light") == "none" else LIGHTS_LOOK_ONLY)

    # tools

    def list_lights(self, agent: str, room: str = "", person: bool = False) -> Dict[str, Any]:
        self._need(agent, "light", person=person)
        h = self.house(agent)
        rooms = []
        placed = set()
        for rid in sorted(h.rooms, key=lambda r: (h.room_kind(r) != "room", h.name(h.rooms[r]))):
            if room and norm(room) != norm(h.name(h.rooms[rid])):
                continue
            members = h.members(rid)
            if h.room_kind(rid) == "room":
                placed.update(members)
            on = sum(1 for m in members if h.lights[m].get("state") == "on")
            rooms.append({"room": h.name(h.rooms[rid]), "kind": h.room_kind(rid),
                          "on": f"{on} of {len(members)}", "lights": [light_view(h.lights[m]) for m in members]})
        if room and not rooms:
            raise Refused(f"There is no room called '{room}'. Rooms: "
                          f"{', '.join(sorted(h.name(s) for s in h.rooms.values())) or 'none'}.")
        out: Dict[str, Any] = {"rooms": rooms}
        loose = [light_view(s) for eid, s in sorted(h.lights.items()) if eid not in placed]
        if loose and not room:
            out["not_in_a_room"] = loose
        self.log(f"{agent} list_lights{' ' + room if room else ''}: {len(rooms)} rooms")
        return out

    def set_lights(self, agent: str, targets: List[str], on: Any, brightness: Any = None, kelvin: Any = None,
                   color: str = "", transition: Any = None, quick: bool = False, rgb: Any = None,
                   able_only: bool = False, person: bool = False) -> Dict[str, Any]:
        """``quick`` (Logos's quick commands, gateway/fast_home.py; never in the agents' tool list): the
        same checks and the same call, but no wait for the lights to report back; the answer says what
        each light was before (for undo) instead of what it is after.
        ``able_only`` (Home's Lights widget, 4 Dec): a colour or a white goes only to the lights that can take it
        (a colour: colour lights; a white: colour and white lights); the others in a room are left as they are."""
        self._need(agent, "light", change=True, person=person)
        if not isinstance(on, bool):
            raise Refused("Say on: true or on: false.")
        h = self.house(agent)
        ids = h.resolve_lights(targets if isinstance(targets, list) else [targets])
        if able_only and on and (kelvin not in (None, "") or color or rgb not in (None, "")):
            want = ("colour", "white") if kelvin not in (None, "") else ("colour",)
            leaves = {x for i in ids for x in (h._leaves(i, h.by_id) if i in h.groups else
                                               (h.members(i) if i in h.rooms else {i}))}
            able = [l for l in sorted(leaves) if l in h.lights and light_can(h.lights[l]) in want]
            if not able:
                raise Refused("None of those lights can change colour." if want == ("colour",)
                              else "None of those lights can change their white.")
            ids = h.together(able)
        before = [{"id": l, **{k: v for k, v in light_view(h.lights[l]).items() if k in ("state", "brightness")}}
                  for l in sorted({x for i in ids for x in (h._leaves(i, h.by_id) if i in h.groups else
                                   (h.members(i) if i in h.rooms else {i}))}) if l in h.lights]
        data: Dict[str, Any] = {"entity_id": ids}
        try:
            if transition not in (None, ""):
                data["transition"] = max(0.0, min(float(transition), 60.0))
            if on:
                if brightness not in (None, ""):
                    b = int(brightness)
                    if not 1 <= b <= 100:
                        raise Refused("Brightness is a percentage from 1 to 100 (use on: false for off).")
                    data["brightness_pct"] = b
                if kelvin not in (None, "") and color:
                    raise Refused("Give a colour or a white temperature (kelvin), not both.")
                if kelvin not in (None, ""):
                    data["color_temp_kelvin"] = max(2000, min(int(kelvin), 6500))
                if color:
                    if not re.fullmatch(r"[a-z]{3,20}", str(color).strip().lower().replace(" ", "")):
                        raise Refused("A colour is one plain name, like 'red', 'orange' or 'warmwhite'.")
                    data["color_name"] = str(color).strip().lower().replace(" ", "")
                if rgb not in (None, "") and not color and kelvin in (None, ""):
                    # A colour as it was read (light_view's "rgb"): how a quick undo puts a scene's colours back.
                    if not (isinstance(rgb, list) and len(rgb) == 3 and all(isinstance(c, int) and not isinstance(c, bool)
                                                                            and 0 <= c <= 255 for c in rgb)):
                        raise Refused("rgb is three numbers from 0 to 255.")
                    data["rgb_color"] = list(rgb)
        except (TypeError, ValueError):
            raise Refused("Brightness, kelvin and transition are numbers.")
        self.ha.service("light", "turn_on" if on else "turn_off", data)
        self.log(f"{agent} set_lights {'on' if on else 'off'} {','.join(ids)}"
                 + "".join(f" {k}={v}" for k, v in data.items() if k != "entity_id") + (" (quick)" if quick else ""))
        if quick:
            return {"done": "on" if on else "off", "ids": ids, "before": before}
        self.sleep(SETTLE_SECONDS)
        after = self.house(agent)
        now = []
        for eid in ids:
            s = after.by_id.get(eid)
            if s is not None:
                now.append(light_view(s))
        # Counts, not each light: given every light's state, the agents read them all out (12 Dec), whatever their
        # rules said. Only a light that did not do it is named.
        want = "on" if on else "off"
        unavailable = [v["name"] for v in now if v["state"] == "unavailable"]
        missed = [v["name"] for v in now if v["state"] not in ("unavailable", want)]
        out: Dict[str, Any] = {"done": want, "lights": len(now)}
        if unavailable:
            out["not_reachable"] = unavailable
        if missed:
            out["not_changed"] = missed
        out["say"] = ("Confirm in a few words (the room, or Done). Name only the lights listed as not reachable or "
                      "not changed." if unavailable or missed else "Confirm in a few words (the room, or Done); do not "
                      "name the lights.")
        return out

    def fast_index(self, agent: str, speaker: str = "", person: bool = False) -> Dict[str, Any]:
        """What Logos's quick commands match words against (gateway/fast_home.py): the lights and rooms
        this agent may control (the same filter as its own tools), with ids, rooms and states. Not in
        the agents' tool list; Logos calls it with the agent's own token, so it sees what the agent sees."""
        self._need(agent, "light", person=person)
        h = self.house(agent)
        lights = []
        for eid, s in sorted(h.lights.items()):
            v = light_view(s)
            lights.append({"id": eid, "name": v["name"], "room": h.room_of(eid), "state": v["state"],
                           **({"brightness": v["brightness"]} if "brightness" in v else {})})
        rooms = [{"id": rid, "name": h.name(h.rooms[rid]), "kind": h.room_kind(rid), "lights": h.members(rid)}
                 for rid in sorted(h.rooms)]
        out: Dict[str, Any] = {"lights": lights, "rooms": rooms}
        # The ticked switches and plugs it may switch (4 Dec): on and off by name, never as part of a room.
        if "switch" in (self.agents[agent].get("domains") or []) and self.level(agent, "switch", person) == "tell":
            switches = [{"id": eid, "name": h.name(s), "room": h.area_of(eid), "state": str(s.get("state") or "")}
                        for eid, s in sorted(h.switches.items())]
            if switches:
                out["switches"] = switches
        if "scene" in (self.agents[agent].get("domains") or []) and self.level(agent, "scene", person) == "tell":
            out["scenes"] = [h.scene_view(eid) for eid in sorted(h.scenes)]
        # The room of the house speaker that heard it (an assist_satellite's area), for "which room?" (3 Dec).
        if speaker and re.fullmatch(r"assist_satellite\.[a-z0-9_]+", speaker):
            out["speaker_room"] = str(((self.ha.registry() or {}).get(speaker) or {}).get("area") or "")
        return out

    def list_scenes(self, agent: str, room: str = "", person: bool = False, recent: bool = False) -> Dict[str, Any]:
        """``recent`` (Logos's own screens ask for it; never in the agents' tool list): each room also says which of
        its scenes were set lately."""
        self._need(agent, "scene", person=person)
        h = self.house(agent)
        by_room: Dict[str, List[str]] = {}
        # For Logos's own screens (6 Dec): each room's scenes set lately, newest first (Home's room sheet leads with them).
        # Asked for by name: the screens use the agent's own token unless something is lowered for it in Permissions.
        lately = self.recent.load() if (recent or person) and self.recent is not None else {}
        used: Dict[str, List[Tuple[float, str]]] = {}
        for eid, s in h.scenes.items():
            a = s.get("attributes") or {}
            where = str(a.get("group_name") or "")
            if room and norm(where) != norm(room):
                continue
            name = str(a.get("name") or House.name(s))
            by_room.setdefault(where or "Other", []).append(name)
            if eid in lately:
                used.setdefault(where or "Other", []).append((lately[eid], name))
        if room and not by_room:
            raise Refused(f"No scenes for '{room}'.")
        self.log(f"{agent} list_scenes{' ' + room if room else ''}")
        out = []
        for r, n in sorted(by_room.items()):
            row: Dict[str, Any] = {"room": r, "scenes": sorted(n)}
            if used.get(r):
                row["recent"] = list(dict.fromkeys(name for _, name in sorted(used[r], reverse=True)))[:RECENT_SCENES]
            out.append(row)
        return {"scenes": out}

    def activate_scene(self, agent: str, scene: str, room: str = "", quick: bool = False,
                       person: bool = False) -> Dict[str, Any]:
        """``quick`` (Logos's quick commands; never in the agents' tool list): the answer also says what each
        light the scene sets was before (state, brightness, white or colour), so it can be put back."""
        self._need(agent, "scene", change=True, person=person)
        h = self.house(agent)
        eid = h.resolve_scene(scene, room)
        before = []
        if quick:
            for l in h.scene_lights.get(eid) or []:
                v = light_view(h.lights[l])
                before.append({"id": l, **{k: v[k] for k in ("state", "brightness", "kelvin", "rgb") if k in v}})
        self.ha.service("scene", "turn_on", {"entity_id": eid})
        if self.recent is not None:
            self.recent.note(eid)
        a = h.scenes[eid].get("attributes") or {}
        self.log(f"{agent} activate_scene {eid}" + (" (quick)" if quick else ""))
        out: Dict[str, Any] = {"activated": {"scene": str(a.get("name") or h.name(h.scenes[eid])),
                                             "room": str(a.get("group_name") or "")}}
        if quick:
            out["before"] = before
        return out

    # switches and plugs (4 Dec): on and off, and only the ones ticked in Settings

    def list_switches(self, agent: str, room: str = "", person: bool = False) -> Dict[str, Any]:
        self._need(agent, "switch", person=person)
        h = self.house(agent)
        rows = [switch_view(s, h.area_of(eid)) for eid, s in sorted(h.switches.items(), key=lambda kv: h.name(kv[1]).lower())
                if not room or norm(h.area_of(eid)) == norm(room)]
        out: Dict[str, Any] = {"switches": rows}
        if not h.switches:
            out["note"] = NONE_TICKED
        self.log(f"{agent} list_switches: {len(rows)}")
        return out

    def set_switches(self, agent: str, targets: Any, on: Any, room: str = "", quick: bool = False,
                     person: bool = False) -> Dict[str, Any]:
        """On or off, nothing else. ``quick`` (Logos's quick commands; never in the agents' tool list): no wait for
        the switches to report back; the answer says what each was before (for undo)."""
        self._need(agent, "switch", change=True, person=person)
        if not isinstance(on, bool):
            raise Refused("Say on: true or on: false.")
        h = self.house(agent)
        ids = h.resolve_switches(targets if isinstance(targets, list) else [targets], str(room or ""))
        before = [{"id": i, "state": str(h.switches[i].get("state") or "")} for i in ids]
        self.ha.service("switch", "turn_on" if on else "turn_off", {"entity_id": ids})
        self.log(f"{agent} set_switches {'on' if on else 'off'} {','.join(ids)}" + (" (quick)" if quick else ""))
        if quick:
            return {"done": "on" if on else "off", "ids": ids, "before": before}
        self.sleep(SETTLE_SECONDS)
        after = self.house(agent)
        now = [switch_view(after.switches[i], after.area_of(i)) for i in ids if i in after.switches]
        out: Dict[str, Any] = {"done": "on" if on else "off", "now": now}
        unavailable = [v["name"] for v in now if v["state"] == "unavailable"]
        if unavailable:
            out["not_reachable"] = unavailable
        return out

    # the other devices (19 Dec): one device, one control, one checked value

    def _devices(self, agent: str, change: bool = False, person: bool = False) -> List[Dict[str, Any]]:
        self._need(agent, "device", change=change, person=person)
        if self.devices is None:
            raise Refused(DEVICES_NOT_SET_UP)
        where = self.ha.registry()
        if where is None:
            raise Refused("Home Assistant did not say which devices there are, so nothing was changed. Say so.")
        return home_devices(self.ha.states(), where, self.ha.device_names, self.devices,
                            self.agents[agent].get("exclude"))

    @staticmethod
    def _one_device(devices: List[Dict[str, Any]], said: Any, room: Any = "") -> Dict[str, Any]:
        want = device_norm(said)
        if not want:
            raise Refused("Say which device, by its name.")
        hits = [d for d in devices if device_norm(d["name"]) == want] or \
               [d for d in devices if device_norm(f"{d['room']} {d['name']}") == want]
        if room:
            hits = [d for d in hits if norm(d["room"]) == norm(room)]
        if len(hits) > 1:
            raise Refused(f"'{said}' is the name of several devices "
                          f"({', '.join(d['room'] or 'no room' for d in hits)}). Say which room.")
        if not hits:
            raise Refused(f"There is no device called '{said}'{f' in {room}' if room else ''}. Yours: "
                          f"{', '.join(d['name'] for d in devices) or 'none'}.")
        return hits[0]

    def list_devices(self, agent: str, device: Any = "", room: Any = "", person: bool = False) -> Dict[str, Any]:
        devices = self._devices(agent, person=person)
        if device:
            out: Dict[str, Any] = device_view(self._one_device(devices, device, room), full=True)
        else:
            out = {"devices": [device_view(d) for d in devices if not room or norm(d["room"]) == norm(room)]}
        self.log(f"{agent} list_devices{' ' + str(device)[:60] if device else ''}")
        return out

    def control_device(self, agent: str, device: Any, control: Any, value: Any, room: Any = "",
                       person: bool = False) -> Dict[str, Any]:
        d = self._one_device(self._devices(agent, change=True, person=person), device, room)
        controls = device_controls(d)
        if not controls:
            raise Refused(f"{d['name']} is not reachable just now, so nothing was changed. Say so.")
        c = next((c for c in controls if device_norm(c["control"]) == device_norm(control)), None)
        if c is None:
            raise Refused(f"{d['name']} has no '{control}'. It has: {', '.join(c['control'] for c in controls)}.")
        wanted = control_value(c, value)
        service, data = c["call"](wanted)
        self.ha.service(c["part"].split(".", 1)[0], service, {"entity_id": c["part"], **data})
        shown = "on" if wanted is True else "off" if wanted is False else wanted
        self.log(f"{agent} control_device {c['part']} {service} {shown}")
        now = None
        for _ in range(DEVICE_TRIES):                    # a cloud device says so a few seconds later
            self.sleep(SETTLE_SECONDS)
            try:
                after = self._one_device(self._devices(agent, person=person), d["name"], d["room"])
            except Refused:                              # it was sent all the same: never answered as "Not done"
                continue
            now = next((x["value"] for x in device_controls(after) if x["control"] == c["control"]), None)
            if now == shown or c["control"] == "playback":
                break
        out = {"done": f"{d['name']}: {c['control']} {shown}", "now": now}
        if now != shown and c["control"] != "playback":
            out["note"] = "It was sent, but the device does not show it yet. Say it was sent, not that it is done."
        return out

    # the robot vacuum (4 Dec): rooms by name, three ways of cleaning, pause, resume, stop, dock

    def _vacuum_need(self, agent: str, change: bool = False, person: bool = False) -> Dict[str, Any]:
        if self.vacuum is None:
            raise Refused(VACUUM_NOT_SET_UP)
        self._need(agent, "vacuum", change=change, person=person)
        return self.vacuum

    def _vacuum_now(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        """One read of Home Assistant: the robot's own state, the rooms it may be sent to (renamed as the config
        says, the hidden ones gone) and the sensors beside it."""
        states = {str(s.get("entity_id") or ""): s for s in self.ha.states()}
        robot = states.get(cfg["entity"])
        if robot is None:
            raise Refused("Home Assistant does not have the robot vacuum right now, so nothing was done.")
        attrs = robot.get("attributes") or {}
        hidden = set(cfg["hide_rooms"])
        rooms: List[Tuple[int, str]] = []
        every: Dict[int, str] = {}
        for r in attrs.get("rooms") or []:
            rid = r.get("id") if isinstance(r, dict) else None
            if type(rid) is not int or not 0 <= rid <= VACUUM_ROOM_ID_MAX:
                continue
            name = cfg["room_names"].get(str(rid)) or _vacuum_words(r.get("name"), 60) or f"Room {rid}"
            every[rid] = name
            if rid not in hidden:
                rooms.append((rid, name))

        def reading(key: str) -> str:
            v = str((states.get(cfg["sensors"][key]) or {}).get("state") or "").strip()
            return "" if v.lower() in ("", "unknown", "unavailable", "none") else v

        return {"state": str(robot.get("state") or ""), "attrs": attrs, "rooms": rooms, "every": every,
                "reading": reading, "map": str((states.get(cfg["map_select"]) or {}).get("state") or "")}

    @staticmethod
    def _vacuum_presets(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
        return [{"name": name, "rooms": p["rooms"], **({"mode": p["mode"]} if "mode" in p else {}),
                 **({"description": p["description"]} if "description" in p else {})}
                for name, p in sorted(cfg["presets"].items())]

    def vacuum_status(self, agent: str, person: bool = False) -> Dict[str, Any]:
        cfg = self._vacuum_need(agent, person=person)
        now = self._vacuum_now(cfg)
        attrs = now["attrs"]
        out: Dict[str, Any] = {"state": now["state"]}
        battery = now["reading"]("battery") or str(attrs.get("battery_level") if attrs.get("battery_level") is not None else "")
        if re.fullmatch(r"\d{1,3}(\.\d+)?", battery):
            out["battery_percent"] = int(float(battery))
        task = now["reading"]("task") or _vacuum_words(attrs.get("task_status"), 120)
        if task:
            out["task"] = task
        active = [now["every"].get(i, f"Room {i}") for i in attrs.get("active_room_ids") or [] if type(i) is int]
        if active:
            out["cleaning_rooms"] = active
        dock = now["reading"]("dock")
        if dock:
            out["dock"] = dock
        error = now["reading"]("error") or _vacuum_words(attrs.get("error_message"), 200)
        if error and error.lower() not in ("no error", "no_error", "ok", "0", "none"):
            out["error"] = error
        out["rooms"] = [name for _, name in now["rooms"]]
        presets = self._vacuum_presets(cfg)
        if presets:
            out["presets"] = presets
        self.log(f"{agent} vacuum_status: {now['state']}")
        return out

    def _vacuum_rooms(self, cfg: Dict[str, Any], now: Dict[str, Any], wanted: List[str]) -> Tuple[List[int], Optional[str]]:
        """Names, a preset's name or "everywhere" -> the robot's room numbers, in the order said, and the way of
        cleaning of the one preset named (None otherwise). Refuses a name that is not a room it may clean."""
        rooms = now["rooms"]
        if not rooms:
            raise Refused("The robot vacuum has not said which rooms it knows, so nothing was started.")
        valid = ", ".join(name for _, name in rooms)
        presets = {vacuum_norm(n): (n, p) for n, p in cfg["presets"].items()}

        def one_room(said: Any, by_preset: str = "") -> List[int]:
            where = f" (in the preset '{by_preset}')" if by_preset else ""
            if type(said) is int:                 # only ever from the machine's config, never from a caller
                if said not in {rid for rid, _ in rooms}:
                    raise Refused(f"Room {said}{where} is not a room the robot may clean. Rooms: {valid}.")
                return [said]
            want = vacuum_norm(said)
            hits = [rid for rid, name in rooms if vacuum_norm(name) == want]
            if not hits and vacuum_bare(said):
                hits = [rid for rid, name in rooms if vacuum_bare(name) == vacuum_bare(said)]
            if len(hits) > 1:
                raise Refused(f"'{said}'{where} is the name of several rooms. Rooms: {valid}.")
            if not hits:
                raise Refused(f"There is no room called '{said}'{where} that the robot may clean, so nothing was "
                              f"started. Rooms: {valid}." + (f" Presets: {', '.join(sorted(cfg['presets']))}."
                                                             if cfg["presets"] else ""))
            return hits

        out: List[int] = []
        modes: List[Optional[str]] = []
        for raw in wanted:
            want = vacuum_norm(raw)
            if not want:
                continue
            if want in VACUUM_EVERYWHERE:
                out += [rid for rid, _ in rooms]
            elif want not in {vacuum_norm(name) for _, name in rooms} and want in presets:
                name, preset = presets[want]
                modes.append(preset.get("mode"))
                if preset["rooms"] == "everywhere":
                    out += [rid for rid, _ in rooms]
                else:
                    for r in preset["rooms"]:
                        out += one_room(r, name)
            else:
                out += one_room(raw)
        ids = list(dict.fromkeys(out))
        if not ids:
            raise Refused(f"Say which rooms. Rooms: {valid}.")
        if len(ids) > VACUUM_MAX_ROOMS:
            raise Refused(f"That is more than {VACUUM_MAX_ROOMS} rooms at once.")
        return ids, (modes[0] if len(modes) == 1 else None)

    def clean_rooms(self, agent: str, rooms: Any, mode: Any = None, person: bool = False) -> Dict[str, Any]:
        """Start one clean. Everything sent to Home Assistant is built here from whole numbers the robot and Home
        Assistant gave and from ``VACUUM_MODES``; of what the caller sent, nothing goes further than this method."""
        cfg = self._vacuum_need(agent, change=True, person=person)
        wanted = [rooms] if isinstance(rooms, str) else rooms
        if not isinstance(wanted, list) or not wanted or len(wanted) > VACUUM_MAX_ROOMS \
                or any(not isinstance(r, str) or len(r) > 80 for r in wanted):
            raise Refused('Say which rooms, by name: rooms: ["Kitchen"], a preset\'s name, or "everywhere".')
        said = None
        if mode not in (None, ""):
            said = VACUUM_MODE_WORDS.get(mode.strip().lower()) if isinstance(mode, str) else None
            if said is None:
                raise Refused("mode is one of: clean (hoover and mop), hoover (hoover only), mop (mop only).")
        now = self._vacuum_now(cfg)
        ids, preset_mode = self._vacuum_rooms(cfg, now, wanted)
        how = said or preset_mode or "clean"
        state = now["state"]
        if state in ("unavailable", "unknown", ""):
            raise Refused("The robot vacuum is not reachable right now, so nothing was started.")
        if state in ("cleaning", "paused"):
            doing = [now["every"].get(i, f"Room {i}") for i in now["attrs"].get("active_room_ids") or [] if type(i) is int]
            what = "cleaning" if state == "cleaning" else "paused in the middle of a clean"
            raise Refused(f"The robot vacuum is already {what}" + (f" ({', '.join(doing)})" if doing else "")
                          + ", so nothing new was started. Stop it first, or wait until it is back on its dock.")
        if state == "error":
            error = now["reading"]("error") or _vacuum_words(now["attrs"].get("error_message"), 200)
            raise Refused("The robot vacuum reports a problem" + (f" ({error})" if error else "")
                          + ", so nothing was started. Someone has to look at it.")
        found = re.search(r"ID:\s*(\d{1,4})\b", now["map"]) or re.fullmatch(r"\s*(\d{1,4})\s*", now["map"])
        if not found:
            raise Refused("Home Assistant does not say which map the robot vacuum is using, so nothing was started.")
        params: Dict[str, Any] = {"room_ids": ids, "map_id": int(found.group(1)), **VACUUM_MODES[how]}
        self.ha.service("vacuum", "send_command",
                        {"entity_id": cfg["entity"], "command": VACUUM_COMMAND, "params": params})
        names = [now["every"][i] for i in ids]
        self.log(f"{agent} clean_rooms {how} rooms={ids} map={params['map_id']}")
        return {"started": how, "rooms": names,
                "note": "Sent to the robot. vacuum_status says how it is going; never say it is done from memory."}

    def vacuum_control(self, agent: str, action: Any, person: bool = False) -> Dict[str, Any]:
        cfg = self._vacuum_need(agent, change=True, person=person)
        act = action.strip().lower() if isinstance(action, str) else ""
        if act not in VACUUM_ACTIONS:
            raise Refused("action is one of: pause, resume, stop, dock.")
        state = self._vacuum_now(cfg)["state"]
        if state in ("unavailable", "unknown", ""):
            raise Refused("The robot vacuum is not reachable right now, so nothing was done.")
        if act == "pause" and state != "cleaning":
            raise Refused(f"The robot vacuum is not cleaning (it is {state}), so there is nothing to pause.")
        if act == "resume" and state != "paused":         # vacuum.start on anything else cleans the whole home
            raise Refused(f"The robot vacuum is not paused (it is {state}), so there is nothing to resume. To clean, "
                          f"use clean_rooms.")
        if act in ("stop", "dock") and state == "docked":
            raise Refused("The robot vacuum is on its dock already.")
        self.ha.service("vacuum", VACUUM_ACTIONS[act], {"entity_id": cfg["entity"]})
        self.log(f"{agent} vacuum_control {act} (was {state})")
        return {"done": act, "was": state}

    # lists: the shared ones in Home Assistant, and each person's own (28 Nov)

    def _owner(self, agent: str) -> str:
        """Whose personal lists this agent works on: its one owner, or '' (the household agent, or
        personal lists not turned on). Only ever from the config, never from the agent."""
        p = str(self.agents[agent].get("person") or "")
        return p if self.personal is not None and PERSON_RE.fullmatch(p) else ""

    def _person(self, agent: str) -> str:
        """:meth:`_owner`, or '' while Settings › Permissions has its personal lists at No access: the agent then
        works as one with no person of its own (the shared lists only)."""
        owner = self._owner(agent)
        return owner if owner and self.level(agent, "personal") != "none" else ""

    def _items(self, eid: str) -> List[Dict[str, Any]]:
        return [{"item": str(i.get("summary") or ""), "done": i.get("status") == "completed",
                 "details": str(i.get("description") or ""), "due": str(i.get("due") or "")}
                for i in self.ha.todo_items(eid)]

    @staticmethod
    def _personal_items(l: Dict[str, Any]) -> List[Dict[str, Any]]:
        return [{"item": str(i.get("text") or ""), "done": bool(i.get("done")),
                 "details": str(i.get("details") or ""), "due": str(i.get("due") or "")}
                for i in l.get("items") or []]

    @staticmethod
    def _show(i: Dict[str, Any]) -> Any:
        """An item for the agent: its title, or the title with its details and due date."""
        extra = {k: i[k] for k in ("details", "due") if i.get(k)}
        return {"item": i["item"], **extra} if extra else i["item"]

    @staticmethod
    def _features(h: "House", eid: str) -> int:
        try:
            return int((h.lists[eid].get("attributes") or {}).get("supported_features") or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _pick(on_list: List[str], items: Any) -> List[str]:
        """The items on a list as written there, for names the agent gave (case and spacing
        ignored; a unique partial match counts)."""
        wanted = items if isinstance(items, list) else [items]
        if not wanted or len(wanted) > MAX_ITEMS:
            raise Refused(f"Name between 1 and {MAX_ITEMS} items.")
        out = []
        for raw in wanted:
            want = clean_item(raw).lower()
            hits = [s for s in on_list if s.strip().lower() == want] or [s for s in on_list if want in s.lower()]
            if not hits:
                raise Refused(f"'{raw}' is not on the list. Use list_items to see what is.")
            if len(set(hits)) > 1:
                raise Refused(f"'{raw}' could be {', '.join(sorted(set(hits)))}. Say which.")
            out.append(hits[0])
        return out

    def _match(self, eid: str, items: Any) -> List[str]:
        return self._pick([str(i.get("summary") or "") for i in self.ha.todo_items(eid)], items)

    def _find(self, agent: str, name: str, shared: Optional[bool] = None, change: bool = False) -> Tuple[str, Any, Any]:
        """The list called ``name``: ``("shared", House, entity id)`` or ``("personal", every personal
        list, that list)``. An agent with no person looks only in Home Assistant, as before personal
        lists. ``shared`` True or False looks in one kind only. Hold ``_lists_lock``.

        Settings › Permissions: a kind at No access is not looked in (asked for by name, it is refused, saying where
        that is set); ``change`` refuses a list of a kind it may only look at."""
        kind, where, which = self._find_seen(agent, name, shared)
        if change:
            self._may_change(agent, kind)
        return kind, where, which

    def _find_seen(self, agent: str, name: str, shared: Optional[bool]) -> Tuple[str, Any, Any]:
        person = self._person(agent)
        if shared is False and not person:
            raise Refused(PERSONAL_OFF if self._owner(agent) else NOT_PERSONAL)
        shared_off = self.level(agent, "todo") == "none"
        if shared_off and (shared is True or not person):
            raise Refused(SHARED_OFF)
        if shared is True or not person:
            h = self.house(agent)
            return "shared", h, h.resolve_list(name)
        mine = self.personal.load(person)
        h, unread = None, ""
        if shared_off:
            shared, unread = False, " (the shared lists are turned off for you in Settings › Permissions)"
        if shared is None:
            try:
                h = self.house(agent)
            except Refused as e:                  # Home Assistant down: the personal lists still work
                unread = f" (the shared lists could not be read just now: {e})"
        cands = [("personal", l["name"], l["name"]) for l in mine]
        if h is not None:
            cands += [("shared", eid, h.name(s)) for eid, s in sorted(h.lists.items())]
        label = lambda c: f"{c[2]} ({c[0]})"
        if not cands:
            raise Refused(("You have no personal lists yet" if shared is False else "There are no lists yet")
                          + f"; make one with create_list.{unread}")
        want = list_norm(name)
        if not want:
            if len(cands) != 1:
                raise Refused(f"Say which list: {', '.join(sorted(label(c) for c in cands))}.")
            hit = cands[0]
        else:
            def keys(c):
                out = {list_norm(c[2])}
                if c[0] == "shared":
                    out.add(list_norm(c[1].split(".", 1)[1].replace("_", " ")))
                return out
            hits = [c for c in cands if want in keys(c)] or [c for c in cands if want in list_norm(c[2])]
            if len(hits) > 1:                      # "my games" is the personal one, "our/shared games" the other
                said = re.sub(r"\s+", " ", str(name)).strip().lower()
                prefer = ("personal" if re.match(r"(my|personal)\b", said) else
                          "shared" if re.match(r"(our|shared|the shared|household)\b", said) else "")
                hits = [c for c in hits if c[0] == prefer] if sum(c[0] == prefer for c in hits) == 1 else hits
            if not hits:
                raise Refused(f"There is no list called '{name}'. Lists: "
                              f"{', '.join(sorted(label(c) for c in cands))}.{unread}")
            if len(hits) > 1:
                raise Refused(f"'{name}' could be several lists: {', '.join(sorted(label(c) for c in hits))}. "
                              "Say which: shared: true for the shared one, shared: false for the personal one.")
            hit = hits[0]
        if hit[0] == "shared":
            return "shared", h, hit[1]
        return "personal", mine, next(l for l in mine if l["name"] == hit[1])

    def _view(self, kind: str, where: Any, which: Any, done: Any) -> Dict[str, Any]:
        if kind == "shared":
            items, name = self._items(which), where.name(where.lists[which])
            # "id": its Home Assistant entity, so a link can open this very list in the app (21 Nov).
            extra: Dict[str, Any] = {"id": which}
        else:
            items, name, extra = self._personal_items(which), which["name"], {}
        return {"list": name, "kind": kind, **extra,
                "open": [self._show(i) for i in items if not i["done"]],
                **({"done": [i["item"] for i in items if i["done"]]} if done is True else {})}

    def list_items(self, agent: str, list_name: str = "", done: Any = False, shared: Optional[bool] = None) -> Dict[str, Any]:
        self._need_lists(agent)
        person = self._person(agent)
        shared_off = self.level(agent, "todo") == "none"
        with self._lists_lock:
            if not person:
                if shared is False:
                    raise Refused(PERSONAL_OFF if self._owner(agent) else NOT_PERSONAL)
                h = self.house(agent)
                eids = [h.resolve_list(list_name)] if list_name or len(h.lists) == 1 else sorted(h.lists)
                if not eids:
                    h.resolve_list("")                       # says there are no lists
                lists = [self._view("shared", h, eid, done) for eid in eids]
                self.log(f"{agent} list_items {','.join(eids)}")
                return {"lists": lists}
            if list_name:
                kind, where, which = self._find(agent, list_name, shared)
                self.log(f"{agent} list_items {kind}")
                view = self._view(kind, where, which, done)
                if kind == "shared":
                    self._mark_movable(where, [view])
                return {"lists": [view]}
            lists, out = [], {}
            if shared is True and shared_off:
                raise Refused(SHARED_OFF)
            if shared is not False and not shared_off:
                try:
                    h = self.house(agent)
                    lists += [self._view("shared", h, eid, done) for eid in sorted(h.lists)]
                    self._mark_movable(h, lists)
                except Refused as e:
                    out["note"] = f"The shared lists could not be read just now: {e}"
            if shared is not True:
                mine = self.personal.load(person)
                lists += [self._view("personal", mine, l, done) for l in mine]
            self.log(f"{agent} list_items: {len(lists)} lists")
            return {"lists": lists, **out}

    def create_list(self, agent: str, name: Any, shared: Optional[bool] = None) -> Dict[str, Any]:
        """A new list. A person's own agent makes a personal one unless ``shared`` is true; the
        household agent makes shared ones only (a Home Assistant Local To-do list). A name that is
        already a list of that kind gives that list back instead. Lists are read fresh on every
        call (there is no cache to refresh), so add_items can use the new one at once."""
        self._need_lists(agent, change=True)
        person = self._person(agent)
        if shared is None:                   # (never a shared one in place of a personal one it may not make)
            shared = not person
        name = clean_list_name(name)
        if not shared:
            if not person:
                raise Refused(PERSONAL_OFF if self._owner(agent) else NOT_PERSONAL)
            self._may_change(agent, "personal")
            return self._create_personal(agent, person, name)
        self._may_change(agent, "shared")
        with self._create_lock:
            h = self.house(agent)
            same = self._same_list(h, name)
            if same:
                self.log(f"{agent} create_list: '{name}' is already {same}")
                return {"list": h.name(h.lists[same]), "kind": "shared", "id": same, "already_existed": True}
            if self.lists_admin is None:
                raise Refused(NO_ADMIN)
            now = self.clock()
            recent = [t for t in self._created.get(agent, []) if now - t < 86400]
            if len(recent) >= CREATE_PER_DAY:
                raise Refused(f"You have made {CREATE_PER_DAY} lists today, the most in a day. "
                              "Use an existing list, or ask again tomorrow.")
            self._created[agent] = recent + [now]
            before = set(h.lists)
            self.lists_admin.create(name)
            self.log(f"house: {agent} created list {name}")
            waited, found = 0.0, None
            while True:
                h = self.house(agent)                   # the non-admin login: can it see the new list?
                new = [e for e in h.lists if e not in before]
                found = self._same_list(h, name, among=new) or (new[0] if len(new) == 1 else None)
                if found or waited >= CREATE_WAIT:
                    break
                self.sleep(0.5)
                waited += 0.5
        if not found:
            self.log(f"house: {agent} created list {name} but the house service cannot see it")
            return {"list": name, "kind": "shared", "created": True,
                    "note": ("Home Assistant made the list, but it is not showing up for the house service "
                             "yet. Say so; it may need a moment, or the Household Admin may need to check it.")}
        self.log(f"house: {agent} list {name} is {found}")
        return {"list": h.name(h.lists[found]), "kind": "shared", "id": found, "created": True}

    @staticmethod
    def _same_name(name: str, have: str) -> bool:
        want = list_norm(name)
        return bool(want and want == list_norm(have)) or (
            re.sub(r"\s+", " ", name).strip().lower() == re.sub(r"\s+", " ", have).strip().lower())

    def _create_personal(self, agent: str, person: str, name: str) -> Dict[str, Any]:
        with self._lists_lock:
            mine = self.personal.load(person)
            same = next((l for l in mine if self._same_name(name, l["name"])), None)
            if same:
                return {"list": same["name"], "kind": "personal", "already_existed": True}
            if len(mine) >= PERSONAL_LISTS_MAX:
                raise Refused(f"You have {PERSONAL_LISTS_MAX} personal lists, the most there can be. "
                              "Use one of them, or delete one you no longer need.")
            mine.append({"name": name, "owner": person, "created_at": self.personal.now(), "items": []})
            self.personal.save(person, mine)
        self.log(f"{agent} created personal list for {person}")
        return {"list": name, "kind": "personal", "created": True}

    @staticmethod
    def _same_list(h: "House", name: str, among: Optional[List[str]] = None) -> Optional[str]:
        """The list already called ``name`` (case, spacing and words like 'list' ignored)."""
        for eid in (among if among is not None else sorted(h.lists)):
            if Service._same_name(name, h.name(h.lists[eid])):
                return eid
        return None

    def add_items(self, agent: str, list_name: str, items: Any, shared: Optional[bool] = None) -> Dict[str, Any]:
        self._need_lists(agent, change=True)
        wanted = items if isinstance(items, list) else [items]
        if not wanted or len(wanted) > MAX_ITEMS:
            raise Refused(f"Add between 1 and {MAX_ITEMS} items.")
        entries = [entry(raw) for raw in wanted]          # check them all before changing anything
        with self._lists_lock:
            kind, where, which = self._find(agent, list_name, shared, change=True)
            if kind == "shared":
                return self._add_shared(agent, where, which, entries)
            return self._add_personal(agent, where, which, entries)

    def _add_shared(self, agent: str, h: "House", eid: str, entries: List[Dict[str, str]]) -> Dict[str, Any]:
        features = self._features(h, eid)
        current = {i["item"].strip().lower(): i for i in self._items(eid)}
        added, already, reopened, dropped = [], [], [], []
        for e in entries:
            item = e["item"]
            extra: Dict[str, Any] = {}
            if e["details"]:
                if features & SET_DESCRIPTION:
                    extra["description"] = e["details"]
                else:
                    dropped.append(item)
            if e["due"]:
                if features & SET_DUE_DATE:
                    extra["due_date"] = e["due"]
                else:
                    dropped.append(item)
            have = current.get(item.lower())
            if have and not have["done"]:
                already.append(have["item"])
            elif have:
                self.ha.service("todo", "update_item", {"entity_id": eid, "item": have["item"],
                                                        "status": "needs_action", **extra})
                reopened.append(have["item"])
            else:
                self.ha.service("todo", "add_item", {"entity_id": eid, "item": item, **extra})
                current[item.lower()] = {"item": item, "done": False}
                added.append(item)
        self.log(f"{agent} add_items {eid}: {len(added)} added, {len(reopened)} back, {len(already)} already")
        out: Dict[str, Any] = {"list": h.name(h.lists[eid]), "added": added}
        if reopened:
            out["back_on_the_list"] = reopened
        if already:
            out["already_on_it"] = already
        if dropped:
            out["details_not_kept"] = sorted(set(dropped))
            out["note"] = "This list cannot hold details or due dates; only the titles were saved."
        return out

    @staticmethod
    def _set_extra(i: Dict[str, Any], details: str, due: str) -> None:
        for key, value in (("details", details), ("due", due)):
            if value:
                i[key] = value

    def _add_personal(self, agent: str, mine: List[Dict[str, Any]], l: Dict[str, Any],
                      entries: List[Dict[str, str]], done: Optional[List[bool]] = None) -> Dict[str, Any]:
        """``done``: for each entry, whether it goes on already ticked (a list moved from Home Assistant)."""
        person, now = self._person(agent), self.personal.now()
        items = l.setdefault("items", [])
        current = {str(i.get("text") or "").strip().lower(): i for i in items}
        new = {e["item"].lower() for e in entries} - set(current)
        if len(items) + len(new) > PERSONAL_ITEMS_MAX:
            raise Refused(f"A personal list holds at most {PERSONAL_ITEMS_MAX} items; tidy it up first.")
        added, already, reopened = [], [], []
        for n, e in enumerate(entries):
            ticked = bool(done and done[n])
            have = current.get(e["item"].lower())
            if have and (not have.get("done") or ticked):
                already.append(have["text"])
            elif have:
                have.update(done=False, done_at=None)
                self._set_extra(have, e["details"], e["due"])
                reopened.append(have["text"])
            else:
                i = {"text": e["item"], "done": ticked, "added_at": now, "done_at": now if ticked else None}
                self._set_extra(i, e["details"], e["due"])
                items.append(i)
                current[e["item"].lower()] = i
                added.append(e["item"])
        self.personal.save(person, mine)
        self.log(f"{agent} add_items personal: {len(added)} added, {len(reopened)} back, {len(already)} already")
        out: Dict[str, Any] = {"list": l["name"], "added": added}
        if reopened:
            out["back_on_the_list"] = reopened
        if already:
            out["already_on_it"] = already
        return out

    def change_item(self, agent: str, list_name: str, item: Any, new_title: Any = None,
                    details: Any = None, due: Any = None, shared: Optional[bool] = None) -> Dict[str, Any]:
        """Rename an item, or set its details or due date ("" clears them)."""
        self._need_lists(agent, change=True)
        with self._lists_lock:
            kind, where, which = self._find(agent, list_name, shared, change=True)
            if kind == "personal":
                return self._change_personal(agent, where, which, item, new_title, details, due)
            h, eid = where, which
            name = self._match(eid, [item])[0]
            data: Dict[str, Any] = {"entity_id": eid, "item": name}
            if new_title not in (None, ""):
                data["rename"] = entry(new_title)["item"]
            features = self._features(h, eid)
            if details is not None:
                if not features & SET_DESCRIPTION:
                    raise Refused("This list cannot hold details.")
                if len(str(details)) > 1000:
                    raise Refused("Details are at most 1000 characters.")
                data["description"] = str(details).strip() or None      # "" clears them, as due does
            if due is not None:
                if not features & SET_DUE_DATE:
                    raise Refused("This list cannot hold due dates.")
                data["due_date"] = clean_due(due) or None
            if len(data) == 2:
                raise Refused("Say what to change: new_title, details or due.")
            self.ha.service("todo", "update_item", data)
            self.log(f"{agent} change_item {eid}")
            return {"list": h.name(h.lists[eid]), "changed": data.get("rename", name)}

    def _change_personal(self, agent: str, mine: List[Dict[str, Any]], l: Dict[str, Any], item: Any,
                         new_title: Any, details: Any, due: Any) -> Dict[str, Any]:
        items = l.setdefault("items", [])
        name = self._pick([str(i.get("text") or "") for i in items], [item])[0]
        it = next(i for i in items if i.get("text") == name)
        changes: Dict[str, Any] = {}
        if new_title not in (None, ""):
            title = entry(new_title)["item"]
            if title.lower() != name.lower() and any(str(i.get("text") or "").lower() == title.lower() for i in items):
                raise Refused(f"'{title}' is already on the list.")
            changes["text"] = title
        if details is not None:
            if len(str(details)) > 1000:
                raise Refused("Details are at most 1000 characters.")
            changes["details"] = str(details).strip()
        if due is not None:
            changes["due"] = clean_due(due)
        if not changes:
            raise Refused("Say what to change: new_title, details or due.")
        for key, value in changes.items():
            if value or key == "text":
                it[key] = value
            else:
                it.pop(key, None)                 # "" clears details or the due date
        self.personal.save(self._person(agent), mine)
        self.log(f"{agent} change_item personal")
        return {"list": l["name"], "changed": it["text"]}

    # ── the order of the items (1 Dec: "drag or otherwise change the order of items in any list") ──

    @staticmethod
    def _open_one(order: List[str], open_: List[str], item: Any) -> str:
        try:
            return Service._pick(open_, [item])[0]
        except Refused:
            if order and any(t in order and t not in open_ for t in Service._pick(order, [item])):
                raise Refused(f"'{item}' is ticked off; only items still to do can be moved.")
            raise

    @staticmethod
    def _after_what(order: List[str], open_: List[str], moving: str, to: Any, after: Any,
                    before: Any) -> Tuple[Optional[str], str]:
        """Where ``moving`` goes: ``(the item it goes just after, or None for the very top; in words)``.
        ``order`` is every item on the list now, ``open_`` the ones not ticked, both by title. Only the
        open items count: "top" is above the first open one, "bottom" under the last."""
        given = [k for k, v in (("to", to), ("after", after), ("before", before)) if v not in (None, "")]
        if len(given) != 1:
            raise Refused("Say where it goes: to 'top' or 'bottom', or after or before another item (one of them).")
        if given == ["to"] and str(to).strip().lower() not in ("top", "bottom"):
            raise Refused("to is 'top' or 'bottom'.")
        rest = [t for t in open_ if t != moving]
        if not rest:
            return None, "it is the only item to do"
        if given == ["to"] and str(to).strip().lower() == "bottom":
            return rest[-1], "at the bottom"
        if given == ["after"]:
            anchor = Service._pick(rest, [after])[0]
            return anchor, f"after {anchor}"
        anchor = rest[0] if given == ["to"] else Service._pick(rest, [before])[0]
        full = [t for t in order if t != moving]
        at = full.index(anchor)
        return (full[at - 1] if at else None), ("at the top" if given == ["to"] else f"before {anchor}")

    def move_item(self, agent: str, list_name: str, item: Any, to: Any = None, after: Any = None,
                  before: Any = None, shared: Optional[bool] = None) -> Dict[str, Any]:
        """Put an item still to do somewhere else in its list: top, bottom, or after or before another."""
        self._need_lists(agent, change=True)
        with self._lists_lock:
            kind, where, which = self._find(agent, list_name, shared, change=True)
            if kind == "personal":
                items = which.setdefault("items", [])
                order = [str(i.get("text") or "") for i in items]
                open_ = [str(i.get("text") or "") for i in items if not i.get("done")]
                name = self._open_one(order, open_, item)
                prev, words = self._after_what(order, open_, name, to, after, before)
                it = next(i for i in items if i.get("text") == name)
                items.remove(it)
                items.insert(next(n for n, i in enumerate(items) if i.get("text") == prev) + 1 if prev else 0, it)
                self.personal.save(self._person(agent), where)
                self.log(f"{agent} move_item personal")
                return {"list": which["name"], "moved": name, "where": words,
                        "open": [str(i.get("text") or "") for i in items if not i.get("done")]}
            h, eid = where, which
            if not self._features(h, eid) & MOVE_ITEM:
                raise Refused("This list cannot be put in another order.")
            got = self.ha.todo_items(eid)
            order = [str(i.get("summary") or "") for i in got]
            open_ = [str(i.get("summary") or "") for i in got if i.get("status") != "completed"]
            name = self._open_one(order, open_, item)
            prev, words = self._after_what(order, open_, name, to, after, before)
            uid = {str(i.get("summary") or ""): str(i.get("uid") or "") for i in got}
            if not uid.get(name) or (prev and not uid.get(prev)):
                raise Refused("Home Assistant did not say which item is which, so nothing was moved.")
            self.ha.todo_move(eid, uid[name], uid[prev] if prev else None)
            self.log(f"{agent} move_item {eid}")
            now = [str(i.get("summary") or "") for i in self.ha.todo_items(eid) if i.get("status") != "completed"]
            return {"list": h.name(h.lists[eid]), "moved": name, "where": words, "open": now}

    def tick_items(self, agent: str, list_name: str, items: Any, shared: Optional[bool] = None) -> Dict[str, Any]:
        self._need_lists(agent, change=True)
        with self._lists_lock:
            kind, where, which = self._find(agent, list_name, shared, change=True)
            if kind == "personal":
                names = self._pick([str(i.get("text") or "") for i in which.get("items") or []], items)
                now = self.personal.now()
                for i in which.get("items") or []:
                    if i.get("text") in names and not i.get("done"):
                        i.update(done=True, done_at=now)
                self.personal.save(self._person(agent), where)
                self.log(f"{agent} tick_items personal: {len(names)}")
                return {"list": which["name"], "ticked": names}
            h, eid = where, which
            names = self._match(eid, items)
            for name in names:
                self.ha.service("todo", "update_item", {"entity_id": eid, "item": name, "status": "completed"})
            self.log(f"{agent} tick_items {eid}: {len(names)}")
            return {"list": h.name(h.lists[eid]), "ticked": names}

    def remove_items(self, agent: str, list_name: str, items: Any, shared: Optional[bool] = None) -> Dict[str, Any]:
        self._need_lists(agent, change=True)
        with self._lists_lock:
            kind, where, which = self._find(agent, list_name, shared, change=True)
            if kind == "personal":
                names = self._pick([str(i.get("text") or "") for i in which.get("items") or []], items)
                which["items"] = [i for i in which.get("items") or [] if i.get("text") not in names]
                self.personal.save(self._person(agent), where)
                self.log(f"{agent} remove_items personal: {len(names)}")
                return {"list": which["name"], "removed": names}
            h, eid = where, which
            names = self._match(eid, items)
            self.ha.service("todo", "remove_item", {"entity_id": eid, "item": names})
            self.log(f"{agent} remove_items {eid}: {len(names)}")
            return {"list": h.name(h.lists[eid]), "removed": names}

    def _why_kept(self, h: House, eid: str, removable: Optional[Dict[str, str]] = None) -> str:
        """'' when the shared list ``eid`` can be taken out of Home Assistant from here (:meth:`ListMaker.remove`);
        else why not, in plain words that follow "can't be made yours: ". Nothing is changed. ``removable``:
        :meth:`ListMaker.removable`, when it has been read already. (4 Dec: a move to personal asks this before it
        copies anything, so it never leaves a copy beside a shared list that stayed.)"""
        if self.lists_admin is None:
            return ("taking a list out of Home Assistant needs the admin login, which is not set up (the Household "
                    "Admin can turn it on: docs/house.md, 'Creating lists')")
        platform = str((h.where.get(eid) or {}).get("platform") or "")
        if platform == "shopping_list":
            return "it's Home Assistant's built-in shopping list, which Logos can't remove"
        if platform and platform != "local_todo":
            return f"it comes from Home Assistant's {platform.replace('_', ' ')} integration, which Logos can't remove"
        if removable is None:
            try:
                removable = self.lists_admin.removable()
            except Refused as e:
                return f"Logos could not check that with Home Assistant ({str(e).rstrip('.')})"
        if ListMaker._norm(h.name(h.lists[eid])) in removable:
            return ""
        if platform == "local_todo":
            return ("it was renamed in Home Assistant after it was made, so Logos can't tell which list to remove "
                    "(it can be removed in the Home Assistant app)")
        return "it isn't a Local To-do list made under this name, so Logos can't remove it"

    def _mark_movable(self, h: House, views: List[Dict[str, Any]]) -> None:
        """On the Lists screen only (a person; agents never make a household list theirs): ``"movable": false`` and
        ``"not_movable"`` (why) on each shared list that cannot be made personal, so the screen does not offer it.
        One admin read for them all; when that read fails nothing is marked (a move still checks)."""
        if not getattr(self._screen, "on", False):
            return
        shared = [v for v in views if v.get("kind") == "shared" and v.get("id") in h.lists]
        if not shared:
            return
        try:
            removable = self.lists_admin.removable() if self.lists_admin is not None else {}
        except Exception:
            return
        for v in shared:
            why = self._why_kept(h, v["id"], removable)
            if why:
                v.update(movable=False, not_movable=why)

    def move_list(self, agent: str, name: Any, to: Any, copy: Any = False) -> Dict[str, Any]:
        """A personal list becomes shared (a new Home Assistant list with its open items), or a
        shared one becomes personal: every item copied, then the Home Assistant list removed.

        4 Dec: household lists belong to the household, so only a person on Logos's own Lists screen (the dashboard
        token, as for deleting one) may make one theirs, never an agent. And it is all or nothing: a shared list that
        cannot leave Home Assistant (:meth:`_why_kept`) is refused before anything is copied, and if removing it fails
        all the same, the copy is taken back. ``copy`` (to personal): copy its items to a personal list and leave the
        shared list as it is; an agent may do that, as it changes nothing of the household's."""
        self._need_lists(agent, change=True)
        person = self._person(agent)
        if not person:
            raise Refused(PERSONAL_OFF if self._owner(agent) else NOT_PERSONAL)
        self._may_change(agent, "personal")          # a move takes a list out of one kind and puts it in the other:
        self._may_change(agent, "shared")            # it changes both
        if not str(name or "").strip():
            raise Refused("Say which list to move.")
        to = str(to or "").strip().lower()
        if to not in ("shared", "personal"):
            raise Refused("Say to: 'shared' or 'personal'.")
        with self._lists_lock:
            if to == "shared":
                _, mine, l = self._find(agent, str(name or ""), shared=False)
                made = self.create_list(agent, l["name"], shared=True)      # refused: nothing has changed
                if not made.get("id"):
                    return {**made, "note": (made.get("note", "") + " The personal list is kept as it is; "
                                             "try the move again in a moment.").strip()}
                open_items = [{"item": str(i.get("text") or ""), "details": str(i.get("details") or ""),
                               "due": str(i.get("due") or "")} for i in l.get("items") or [] if not i.get("done")]
                copied = self._add_shared(agent, self.house(agent), made["id"], open_items) if open_items else {}
                mine.remove(l)
                self.personal.save(person, mine)
                self.log(f"house: {agent} moved a personal list of {person} to shared {made['id']}")
                out: Dict[str, Any] = {"list": made["list"], "kind": "shared", "id": made["id"],
                                       "moved_items": len(open_items)}
                if made.get("already_existed"):
                    out["joined_the_shared_list"] = True
                ticked = sum(1 for i in l.get("items") or [] if i.get("done"))
                if ticked:
                    out["ticked_items_left_out"] = ticked
                if copied.get("details_not_kept"):
                    out["details_not_kept"], out["note"] = copied["details_not_kept"], copied["note"]
                return out
            _, h, eid = self._find(agent, str(name or ""), shared=True)
            title = h.name(h.lists[eid])
            copy = copy is True
            if not copy and not getattr(self._screen, "on", False):
                raise Refused(f"“{title}” is a household list: an agent can't make it personal. Your person can, on "
                              "the Lists screen; or copy its items to a personal list instead (copy: true), which "
                              "leaves the household list as it is.")
            why = "" if copy else self._why_kept(h, eid)
            if why:
                self.log(f"house: {agent} move of shared {eid} to personal refused, nothing changed")
                raise Refused(f"“{title}” can't be made yours: {why}. Nothing was changed. You can copy its items "
                              "to a list of your own instead.")
            items = self._items(eid)
            mine = self.personal.load(person)
            before = self.personal.load(person)          # what goes back if the shared list will not go after all
            l = next((x for x in mine if self._same_name(title, x["name"])), None)
            if l is None:
                if len(mine) >= PERSONAL_LISTS_MAX:
                    raise Refused(f"You have {PERSONAL_LISTS_MAX} personal lists, the most there can be.")
                try:
                    clean = clean_list_name(title)
                except Refused:
                    clean = clean_list_name(re.sub(r"[^\w '’&-]+", " ", title)[:LIST_NAME_MAX] or "List")
                l = {"name": clean, "owner": person, "created_at": self.personal.now(), "items": []}
                mine.append(l)
            entries = [{"item": clean_item(i["item"][:200]), "details": i["details"][:1000], "due": i["due"]}
                       for i in items if i["item"].strip()]
            self._add_personal(agent, mine, l, entries, done=[i["done"] for i in items if i["item"].strip()])
            if copy:
                self.log(f"house: {agent} copied shared {eid} to {person}'s personal lists")
                return {"list": l["name"], "kind": "personal", "copied_items": len(entries), "shared_list_kept": True}
            try:
                removed, why = bool(self.lists_admin.remove(title)), ""
            except Exception as e:                     # whatever it was, the copy goes back
                removed, why = False, str(e).rstrip(".")
            if not removed:
                self.personal.save(person, before)
                self.log(f"house: {agent} move of shared {eid} to personal undone: Home Assistant kept the list")
                raise Refused(f"“{title}” can't be made yours: Home Assistant did not remove it"
                              f"{f' ({why})' if why else ''}. Nothing was changed: it is still shared, and no copy "
                              "was kept.")
            self.log(f"house: {agent} moved shared {eid} to {person}'s personal lists")
            return {"list": l["name"], "kind": "personal", "moved_items": len(entries), "shared_list_removed": True}

    def delete_list(self, agent: str, name: Any, shared: Optional[bool] = None) -> Dict[str, Any]:
        """Delete a list, with everything on it: one of the person's own, or (4 Dec) a shared one, but only from
        Logos's own Lists screen (its person pressing Delete and saying yes: the dashboard token), never on an agent's
        say-so. A shared list goes from Home Assistant through the admin login, as a move to personal does; only a
        Local To-do list made under its name can go (:meth:`ListMaker.remove`)."""
        self._need_lists(agent, change=True)
        person = self._person(agent)
        screen = bool(getattr(self._screen, "on", False))
        if not person and not screen:
            raise Refused(PERSONAL_OFF if self._owner(agent) else NOT_PERSONAL)
        if not str(name or "").strip():
            raise Refused("Say which list to delete.")
        with self._lists_lock:
            kind, where, which = self._find(agent, str(name or ""), shared)
            if kind == "shared":
                title = where.name(where.lists[which])
                if not screen:
                    raise Refused(f"'{title}' is a shared list. Shared lists are deleted by a person, on the Lists "
                                  "screen or in the Home Assistant app, not here.")
                self._may_change(agent, "shared")
                if self.lists_admin is None:
                    raise Refused("Deleting a shared list needs Home Assistant admin access: the Household Admin can "
                                  "turn it on (docs/house.md, 'Creating lists'). Until then it can be deleted in the "
                                  "Home Assistant app.")
                why = self._why_kept(where, which)        # never a same-named Local To-do list in place of this one
                if why:
                    raise Refused(f"“{title}” can't be deleted here: {why}. It can be deleted in the Home Assistant app.")
                count = len(self._items(which))
                if not self.lists_admin.remove(title):
                    raise Refused(f"'{title}' is not a Local To-do list made under this name, so it cannot be deleted "
                                  "from here. It can be deleted in the Home Assistant app.")
                self.log(f"house: {agent} deleted shared list {which} (Lists screen)")
                return {"deleted": title, "kind": "shared", "items": count}
            self._may_change(agent, "personal")
            where.remove(which)
            self.personal.save(person, where)
        self.log(f"{agent} deleted a personal list of {person}")
        return {"deleted": which["name"], "kind": "personal", "items": len(which.get("items") or [])}

    def rename_list(self, agent: str, name: Any, new_name: Any, shared: Optional[bool] = None) -> Dict[str, Any]:
        """Give a list another name (9 Dec: "edit list titles (personal and shared lists)"): one of the person's own, or
        a shared one. Only from Logos's own Lists screen (its person, the dashboard token), never on an agent's say-so.
        The items, their order and what is ticked stay. A shared list is renamed in Home Assistant with the admin
        login (:meth:`ListMaker.rename`); only a Local To-do list made under its name can be, as for deleting one."""
        self._need_lists(agent, change=True)
        if not getattr(self._screen, "on", False):
            raise Refused("Lists are renamed by a person, on the Lists screen, not here.")
        if not str(name or "").strip():
            raise Refused("Say which list to rename.")
        new = clean_list_name(new_name)
        with self._lists_lock:
            kind, where, which = self._find(agent, str(name or ""), shared)
            self._may_change(agent, kind)
            if kind == "shared":
                title = where.name(where.lists[which])
                if title == new:
                    return {"list": title, "kind": "shared", "id": which, "unchanged": True}
                other = self._same_list(where, new, among=[e for e in sorted(where.lists) if e != which])
                if other:
                    raise Refused(f"There is already a shared list called “{where.name(where.lists[other])}”.")
                if self.lists_admin is None:
                    raise Refused("Renaming a shared list needs Home Assistant admin access: the Household Admin can "
                                  "turn it on (docs/house.md, 'Creating lists'). Until then it can be renamed in the "
                                  "Home Assistant app.")
                why = self._why_kept(where, which)        # never a same-named Local To-do list in place of this one
                if why:
                    raise Refused(f"“{title}” can't be renamed here: {why.replace('remov', 'renam')}. "
                                  "It can be renamed in the Home Assistant app.")
                if not self.lists_admin.rename(title, new, which):
                    raise Refused(f"'{title}' is not a Local To-do list made under this name, so it cannot be renamed "
                                  "from here. It can be renamed in the Home Assistant app.")
                self.log(f"house: {agent} renamed shared list {which} (Lists screen)")
                return {"list": new, "kind": "shared", "id": which, "renamed_from": title}
            person = self._person(agent)
            if which["name"] == new:
                return {"list": new, "kind": "personal", "unchanged": True}
            other = next((x for x in where if x is not which and self._same_name(new, x["name"])), None)
            if other:
                raise Refused(f"You already have a list called “{other['name']}”.")
            was, which["name"] = which["name"], new
            self.personal.save(person, where)
        self.log(f"{agent} renamed a personal list of {person} (Lists screen)")
        return {"list": new, "kind": "personal", "renamed_from": was}


# ── MCP over HTTP ────────────────────────────────────────────────────────────

TOOLS = [
    {"name": "list_lights",
     "description": ("Every light you can control, room by room, with whether it is on, its brightness (%) and "
                     "colour. 'unavailable' means it cannot be reached (often switched off at the wall)."),
     "inputSchema": {"type": "object", "properties": {
         "room": {"type": "string", "description": "Only this room. Default: every room."}}}},
    {"name": "set_lights",
     "description": ("Turn lights on or off, or change their brightness or colour. Name rooms ('Kitchen'), "
                     "zones ('TV Wall'), single lights ('Bed') or 'everything'."),
     "inputSchema": {"type": "object", "properties": {
         "targets": {"type": "array", "items": {"type": "string"},
                     "description": "Rooms, zones or lights, e.g. ['Kitchen'] or ['Lounge Left', 'Lounge Right']."},
         "on": {"type": "boolean", "description": "true to turn on (or change), false to turn off."},
         "brightness": {"type": "integer", "description": "1-100 (%), with on: true."},
         "kelvin": {"type": "integer", "description": "White temperature 2000 (warm) to 6500 (cool), with on: true."},
         "color": {"type": "string", "description": "A colour name such as 'red' or 'blue', with on: true."},
         "transition": {"type": "number", "description": "Seconds to fade over, 0-60."}},
         "required": ["targets", "on"]}},
    {"name": "list_scenes",
     "description": "The saved scenes (Relax, Bright, Nightlight...), by room.",
     "inputSchema": {"type": "object", "properties": {
         "room": {"type": "string", "description": "Only this room."}}}},
    {"name": "activate_scene",
     "description": "Switch a room to one of its saved scenes, by the names list_scenes gives.",
     "inputSchema": {"type": "object", "properties": {
         "scene": {"type": "string", "description": "e.g. 'Relax'."},
         "room": {"type": "string", "description": "e.g. 'Living Room'. Needed when several rooms have the scene."}},
         "required": ["scene"]}},
    {"name": "list_switches",
     "description": ("The switches and smart plugs you may switch, with whether each is on. Only the ones the "
                     "Household Admin chose in Settings › Switches and plugs are here; no others exist for you."),
     "inputSchema": {"type": "object", "properties": {
         "room": {"type": "string", "description": "Only this room. Default: every room."}}}},
    {"name": "set_switches",
     "description": ("Turn switches or smart plugs on or off, by the names list_switches gives. On and off only. "
                     "Only when asked: a plug may have something behind it that must not lose power."),
     "inputSchema": {"type": "object", "properties": {
         "targets": {"type": "array", "items": {"type": "string"},
                     "description": "The names, e.g. ['Heater plug']."},
         "on": {"type": "boolean", "description": "true to turn on, false to turn off."},
         "room": {"type": "string", "description": "The room, when two switches have the same name."}},
         "required": ["targets", "on"]}},
    {"name": "list_devices",
     "description": ("The home's other devices (dehumidifier, fans, TV, speakers): what each is doing, its readings and "
                     "any problem (a full tank). With device: every control it has and the values each takes. Call it "
                     "before answering any question about one; never answer from memory."),
     "inputSchema": {"type": "object", "properties": {
         "device": {"type": "string", "description": "One device, e.g. 'Dehumidifier', for all its controls."},
         "room": {"type": "string", "description": "Only this room. Default: every room."}}}},
    {"name": "control_device",
     "description": ("Set one control of one of the home's other devices, as list_devices (with device) gives them: "
                     "power, target humidity, fan speed, volume, source and so on. Only when asked. Not for lights, "
                     "plugs or the robot vacuum: they have their own tools."),
     "inputSchema": {"type": "object", "properties": {
         "device": {"type": "string", "description": "The device's name, e.g. 'Dehumidifier'."},
         "control": {"type": "string", "description": "e.g. 'power', 'target humidity', 'volume'."},
         "value": {"type": "string", "description": "on, off, a number, or one of the values it takes."},
         "room": {"type": "string", "description": "The room, when two devices have the same name."}},
         "required": ["device", "control", "value"]}},
    {"name": "vacuum_status",
     "description": ("What the robot vacuum is doing now: its state, battery, the rooms it is cleaning, its dock, any "
                     "problem it reports, the rooms it can be sent to and the household's presets. Call it before "
                     "answering any question about the robot; never answer from memory."),
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "clean_rooms",
     "description": ("Send the robot vacuum to clean rooms. Only when your person asks you directly, in chat or at "
                     "the speaker. mode: clean = hoover and mop, hoover = hoover only (strongest), mop = mop only. "
                     "It refuses while the robot is already cleaning."),
     "inputSchema": {"type": "object", "properties": {
         "rooms": {"type": "array", "items": {"type": "string"},
                   "description": ("Room names as vacuum_status gives them, e.g. ['Kitchen', 'Hall']; or one preset's "
                                   "name; or ['everywhere'].")},
         "mode": {"type": "string", "enum": ["clean", "hoover", "mop"],
                  "description": ("The word the person used. Leave out when they only named a preset: the preset's "
                                  "own way of cleaning is then used.")}},
         "required": ["rooms"]}},
    {"name": "vacuum_control",
     "description": ("Pause the robot vacuum, resume a paused clean, stop it, or send it back to its dock. Only when "
                     "your person asks you directly."),
     "inputSchema": {"type": "object", "properties": {
         "action": {"type": "string", "enum": ["pause", "resume", "stop", "dock"]}},
         "required": ["action"]}},
    {"name": "list_items",
     "description": ("What is on the shared lists in Home Assistant (shopping, to-do), the ones everyone in the household sees "
                     "in the Home Assistant app. Without a list name: every list."),
     "inputSchema": {"type": "object", "properties": {
         "list": {"type": "string", "description": "e.g. 'shopping'. Default: every list."},
         "done": {"type": "boolean", "description": "Also show ticked-off items."}}}},
    {"name": "add_items",
     "description": ("Put items on a shared list. Items already on it are not added twice; a ticked-off item "
                     "goes back on."),
     "inputSchema": {"type": "object", "properties": {
         "list": {"type": "string", "description": "e.g. 'shopping'. Can be left out when there is one list."},
         "items": {"type": "array", "items": {"anyOf": [
             {"type": "string"},
             {"type": "object", "properties": {
                 "item": {"type": "string", "description": "A short title in their words (at most 60 characters)."},
                 "details": {"type": "string", "description": "The rest of what they said, shown under the title."},
                 "due": {"type": "string", "description": "YYYY-MM-DD, when they gave a date."}},
              "required": ["item"]}]},
                   "description": ("One entry per item: a plain title ('2 lemons'), or {item, details, due} when "
                                   "there is more to say than fits a short title.")}},
         "required": ["items"]}},
    {"name": "create_list",
     "description": ("Make a new shared list in Home Assistant (e.g. 'Wedding'), when a person asks for one. "
                     "If a list with that name exists, you get that one back instead. Then add the items "
                     "with add_items."),
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": ("The new list's name, at most 40 characters: letters, "
                                                    "numbers, spaces and ' & -.")}},
         "required": ["name"]}},
    {"name": "change_item",
     "description": "Rename an item on a shared list, or set its details or due date ('' clears them).",
     "inputSchema": {"type": "object", "properties": {
         "list": {"type": "string"},
         "item": {"type": "string", "description": "The item as it is on the list now."},
         "new_title": {"type": "string"},
         "details": {"type": "string"},
         "due": {"type": "string", "description": "YYYY-MM-DD, or '' to clear."}},
         "required": ["item"]}},
    {"name": "move_item",
     "description": ("Put an item somewhere else in a shared list's order: to the top or the bottom, or just "
                     "after or before another item. Only items still to do. Give one of to, after, before."),
     "inputSchema": {"type": "object", "properties": {
         "list": {"type": "string"},
         "item": {"type": "string", "description": "The item to move, as it is on the list."},
         "to": {"type": "string", "enum": ["top", "bottom"]},
         "after": {"type": "string", "description": "The item it goes just after."},
         "before": {"type": "string", "description": "The item it goes just before."}},
         "required": ["item"]}},
    {"name": "tick_items",
     "description": "Tick items off a shared list (bought, or done). They stay on it as done until removed.",
     "inputSchema": {"type": "object", "properties": {
         "list": {"type": "string"},
         "items": {"type": "array", "items": {"type": "string"}}},
         "required": ["items"]}},
    {"name": "remove_items",
     "description": "Take items off a shared list altogether (added by mistake, no longer wanted).",
     "inputSchema": {"type": "object", "properties": {
         "list": {"type": "string"},
         "items": {"type": "array", "items": {"type": "string"}}},
         "required": ["items"]}},
]
LIST_TOOLS = {"list_items", "add_items", "change_item", "move_item", "tick_items", "remove_items", "create_list"}

# A person's own agent sees the same list tools, told about their personal lists too (28 Nov),
# with a `shared` choice for when a name is both kinds, and two more tools.
PERSONAL_DESCRIPTIONS = {
    "list_items": ("What is on the lists: the shared ones in Home Assistant (shopping, to-do), which everyone "
                   "in the household sees, and your person's personal lists, which only they see. Each list says "
                   "kind: 'shared' or 'personal'. Without a list name: every list."),
    "add_items": ("Put items on a list, shared or personal, found by its name. Items already on it are not "
                  "added twice; a ticked-off item goes back on."),
    "create_list": ("Make a new list when your person asks for one. It is PERSONAL (only they see it) unless "
                    "you pass shared: true, which makes a shared list in Home Assistant that everyone in the household sees. If a "
                    "list with that name exists, you get that one back instead. Then add the items with add_items."),
    "change_item": "Rename an item on a list, or set its details or due date ('' clears them).",
    "move_item": ("Put an item somewhere else in a list's order, shared or personal: to the top or the bottom, "
                  "or just after or before another item. Only items still to do. Give one of to, after, before."),
    "tick_items": "Tick items off a list (bought, or done). They stay on it as done until removed.",
    "remove_items": "Take items off a list altogether (added by mistake, no longer wanted).",
}
SHARED_FLAG = {"shared": {"type": "boolean", "description": (
    "Only when a shared list and a personal list have the same name: true for the shared one, false for "
    "the personal one. Leave it out otherwise.")}}
CREATE_FLAG = {"shared": {"type": "boolean", "description": (
    "true: a shared list everyone in the household sees. Leave it out for a personal list, only for your person.")}}
PERSONAL_TOOLS = [
    {"name": "move_list",
     "description": ("Make one of your person's personal lists shared (everyone in the household sees it; its open items go to "
                     "a new Home Assistant list). Household (shared) lists belong to the household: you can't make one "
                     "personal or delete it (your person can, on the Lists screen), but to: 'personal' with copy: true "
                     "copies its items to a personal list and leaves the household list as it is. "
                     "Only when your person asks, after saying what changes."),
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "The list, e.g. 'Video games'."},
         "to": {"type": "string", "enum": ["shared", "personal"]},
         "copy": {"type": "boolean", "description": (
             "With to: 'personal' only: copy a household list's items to a personal list; the household list stays.")}},
         "required": ["name", "to"]}},
    {"name": "delete_list",
     "description": ("Delete one of your person's personal lists with everything on it. Only when they ask, "
                     "after they say yes. Shared lists cannot be deleted here."),
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "The personal list, e.g. 'Video games'."}},
         "required": ["name"]}},
]


def _personal_view(t: Dict[str, Any]) -> Dict[str, Any]:
    schema = dict(t["inputSchema"])
    flag = CREATE_FLAG if t["name"] == "create_list" else SHARED_FLAG
    schema["properties"] = {**schema.get("properties", {}), **flag}
    return {**t, "description": PERSONAL_DESCRIPTIONS.get(t["name"], t["description"]), "inputSchema": schema}


def tools_for(svc: Service, agent: str, lowered: bool = True) -> List[Dict[str, Any]]:
    """The tools this agent is offered. ``lowered=False``: as its domains alone give them, before Settings ›
    Permissions took any away (a call to one of those is answered with why, not with "unknown tool")."""
    domains = svc.agents[agent].get("domains") or []
    light, scene = (svc.level(agent, "light"), svc.level(agent, "scene")) if lowered else ("tell", "tell")
    light_tools = {"list_lights", "set_lights"} if light == "tell" else {"list_lights"} if light == "read" else set()
    scene_tools = {"list_scenes", "activate_scene"} if scene == "tell" and light == "tell" else set()
    switch = svc.level(agent, "switch") if lowered else "tell"
    switch_tools = ({"list_switches", "set_switches"} if switch == "tell" else
                    {"list_switches"} if switch == "read" else set())
    # The lists: looking needs one kind it may read; every other tool one kind it may change. Moving a list changes
    # both kinds; deleting one is a personal list's only.
    owner = svc._owner(agent)
    shared, personal = svc.list_levels(agent) if lowered else ("tell", "tell" if owner else "none")
    list_tools = (LIST_TOOLS if "tell" in (shared, personal) else
                  {"list_items"} if "read" in (shared, personal) else set())
    # The robot vacuum: only when this machine's config has one.
    vacuum = (svc.level(agent, "vacuum") if lowered else "tell") if svc.vacuum is not None else "none"
    vacuum_tools = ({"vacuum_status", "clean_rooms", "vacuum_control"} if vacuum == "tell" else
                    {"vacuum_status"} if vacuum == "read" else set())
    # The other devices: only when this machine's config turns them on.
    device = (svc.level(agent, "device") if lowered else "tell") if svc.devices is not None else "none"
    device_tools = ({"list_devices", "control_device"} if device == "tell" else
                    {"list_devices"} if device == "read" else set())
    out = [t for t in TOOLS if (t["name"] in light_tools and "light" in domains)
           or (t["name"] in scene_tools and "scene" in domains)
           or (t["name"] in switch_tools and "switch" in domains)
           or (t["name"] in vacuum_tools and "vacuum" in domains)
           or (t["name"] in device_tools and "device" in domains)
           or (t["name"] in list_tools and "todo" in domains)]
    if "todo" in domains and owner and personal != "none":
        own = {"move_list"} if (shared, personal) == ("tell", "tell") else set()
        own |= {"delete_list"} if personal == "tell" else set()
        out = [_personal_view(t) if t["name"] in LIST_TOOLS else t for t in out] + \
              [t for t in PERSONAL_TOOLS if t["name"] in own]
    return out


def handle_rpc(svc: Service, agent: str, req: Dict[str, Any], person: bool = False) -> Optional[Dict[str, Any]]:
    """``person``: the call came with the agent's ``dashboard_token`` (Logos's own screens): the lights, scenes and
    lists as the agent's domains give them, whatever Settings › Permissions lowered for the agent itself."""
    method, rid = req.get("method"), req.get("id")
    if rid is None:
        return None
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or PROTOCOL_VERSION
        result: Any = {"protocolVersion": version, "capabilities": {"tools": {}},
                       "serverInfo": {"name": "logos-house", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tools_for(svc, agent, lowered=not person)}
    elif method == "tools/call":
        params = req.get("params") or {}
        # The origin ticket the agent's logos-origin plugin puts on a gated call (gateway/origin_ticket.py): not an argument of
        # any tool, so taken off here, at the one entry, before anything reads the arguments. Nothing checks it.
        args = {k: v for k, v in (params.get("arguments") or {}).items() if k != "_origin"}
        name = params.get("name")
        # Which kind of list (28 Nov): only a person's own agent is offered it; a model may send "true" as text.
        flag = str(args.get("shared")).strip().lower()
        shared = True if flag == "true" else False if flag == "false" else None
        calls = {
            "list_lights": lambda: svc.list_lights(agent, args.get("room") or "", person=person),
            "set_lights": lambda: svc.set_lights(agent, args.get("targets") or [], args.get("on"),
                                                 args.get("brightness"), args.get("kelvin"),
                                                 args.get("color") or "", args.get("transition"),
                                                 quick=args.get("quick") is True, rgb=args.get("rgb"),
                                                 able_only=args.get("able_only") is True, person=person),
            "fast_index": lambda: svc.fast_index(agent, str(args.get("speaker") or ""), person=person),
            "list_scenes": lambda: svc.list_scenes(agent, args.get("room") or "", person=person,
                                                   recent=args.get("recent") is True),
            "activate_scene": lambda: svc.activate_scene(agent, args.get("scene") or "", args.get("room") or "",
                                                         quick=args.get("quick") is True, person=person),
            "list_switches": lambda: svc.list_switches(agent, args.get("room") or "", person=person),
            "set_switches": lambda: svc.set_switches(agent, args.get("targets") or [], args.get("on"),
                                                     args.get("room") or "", quick=args.get("quick") is True,
                                                     person=person),
            "list_devices": lambda: svc.list_devices(agent, args.get("device") or "", args.get("room") or "", person=person),
            "control_device": lambda: svc.control_device(agent, args.get("device"), args.get("control"),
                                                         args.get("value"), args.get("room") or "", person=person),
            "vacuum_status": lambda: svc.vacuum_status(agent, person=person),
            "clean_rooms": lambda: svc.clean_rooms(agent, args.get("rooms"), args.get("mode"), person=person),
            "vacuum_control": lambda: svc.vacuum_control(agent, args.get("action"), person=person),
            "list_items": lambda: svc.list_items(agent, args.get("list") or "", args.get("done"), shared),
            "add_items": lambda: svc.add_items(agent, args.get("list") or "", args.get("items"), shared),
            "create_list": lambda: svc.create_list(agent, args.get("name"), shared),
            "change_item": lambda: svc.change_item(agent, args.get("list") or "", args.get("item"),
                                                   args.get("new_title"), args.get("details"), args.get("due"), shared),
            "move_item": lambda: svc.move_item(agent, args.get("list") or "", args.get("item"), args.get("to"),
                                               args.get("after"), args.get("before"), shared),
            "tick_items": lambda: svc.tick_items(agent, args.get("list") or "", args.get("items"), shared),
            "remove_items": lambda: svc.remove_items(agent, args.get("list") or "", args.get("items"), shared),
            "move_list": lambda: svc.move_list(agent, args.get("name") or args.get("list"), args.get("to"),
                                               args.get("copy")),
            "delete_list": lambda: svc.delete_list(agent, args.get("name") or args.get("list"), shared),
            "rename_list": lambda: svc.rename_list(agent, args.get("name") or args.get("list"), args.get("new_name"),
                                                   shared),
        }
        # What its domains give it: a tool Settings › Permissions took away still answers, with why (the methods refuse).
        offered = {t["name"] for t in tools_for(svc, agent, lowered=False)}
        if "set_lights" in offered:
            offered.add("fast_index")
        if person and "todo" in (svc.agents[agent].get("domains") or []):
            offered.add("delete_list")           # the Lists screen deletes a shared list (4 Dec); never offered to a model
            offered.add("rename_list")           # the Lists screen renames a list (9 Dec); never offered to a model            # Logos's quick commands only: not listed, same permissions
        if name not in calls or name not in offered:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"unknown tool: {name}"}}
        svc._screen.on = person                  # Logos's own screens: the lists too are its person's, not lowered
        try:
            payload = calls[name]()
            result = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}], "isError": False}
        except Refused as e:
            svc.log(f"{agent} {name} refused: {e}")
            result = {"content": [{"type": "text", "text": f"Not done: {e}"}], "isError": True}
        except Exception as e:                       # never leak a traceback to the agent
            svc.log(f"{agent} {name} FAILED: {type(e).__name__}: {e}")
            result = {"content": [{"type": "text", "text": "Not done: the house service hit an error."}],
                      "isError": True}
        finally:
            svc._screen.on = False
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def handle_settings(svc: Service, req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Logos's own settings token (Settings › Switches and plugs): one read, ``all_switches``. Nothing else, and
    never a change: the ticked list itself is the config Logos writes."""
    rid = req.get("id")
    if rid is None:
        return None
    params = req.get("params") or {}
    if req.get("method") != "tools/call" or params.get("name") != "all_switches":
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "only all_switches"}}
    try:
        result = {"content": [{"type": "text", "text": json.dumps(svc.all_switches(), ensure_ascii=False)}],
                  "isError": False}
    except Refused as e:
        result = {"content": [{"type": "text", "text": f"Not done: {e}"}], "isError": True}
    except Exception as e:                           # never leak a traceback
        svc.log(f"settings all_switches FAILED: {type(e).__name__}: {e}")
        result = {"content": [{"type": "text", "text": "Not done: the house service hit an error."}], "isError": True}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def make_handler(svc: Service):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send(self, status: int, body: Any = None, headers: Tuple[Tuple[str, str], ...] = ()):
            data = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            if body is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"status": "ok", "agents": sorted(svc.agents)})
            self._send(405, {"error": "use POST"}, (("Allow", "POST"),))

        def do_DELETE(self):
            self._send(200, {})

        def do_POST(self):
            if self.path.rstrip("/") != "/mcp":
                return self._send(404, {"error": "not found"})
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            agent = svc.agent_for_token(token)
            person = False
            if agent is None:                    # Logos's own screens, for an agent lowered in Settings › Permissions
                agent = svc.person_for_token(token)
                person = agent is not None
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if 0 < length <= 1_000_000 else b""
            settings = agent is None and svc.is_settings(token)
            if agent is None and not settings:
                return self._send(401, {"error": "unknown or missing token"})
            try:
                req = json.loads(raw)
            except ValueError:
                return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            if settings:                         # Logos's own settings screen: the one read it has
                answer = handle_settings(svc, req) if isinstance(req, dict) else None
                return self._send(200, answer) if answer else self._send(202)
            if isinstance(req, list):
                answers = [x for x in (handle_rpc(svc, agent, r, person) for r in req if isinstance(r, dict)) if x]
                return self._send(200, answers) if answers else self._send(202)
            answer = handle_rpc(svc, agent, req, person) if isinstance(req, dict) else None
            return self._send(200, answer) if answer else self._send(202)

    return Handler


def main() -> None:
    config = json.load(open(os.environ.get("HOUSE_CONFIG", "/data/config.json")))
    ha = HomeAssistant(config["ha_url"], config["ha_token"])
    admin = (ListMaker(config["ha_admin_url"], config["ha_admin_token"])
             if config.get("ha_admin_url") and config.get("ha_admin_token") else None)
    lists_dir = os.environ.get("HOUSE_LISTS", "")      # the logos-lists volume; without it, no personal lists
    svc = Service(ha, config["agents"], log=lambda m: print(m, flush=True), lists_admin=admin,
                  personal=PersonalLists(lists_dir) if lists_dir else None,
                  recent=RecentScenes(lists_dir) if lists_dir else None,
                  switches=config.get("switches") or (), settings_token=config.get("settings_token") or "",
                  vacuum=config.get("vacuum"), devices=config.get("devices"))
    port = int(os.environ.get("HOUSE_PORT", "8098"))
    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(svc))
    print(f"house service: {len(config['agents'])} agents, MCP on :{port}, "
          f"creating lists {'on' if admin else 'off'}, {len(svc.switches)} switches ticked, "
          f"robot vacuum {'on' if svc.vacuum else 'off'}, other devices {'on' if svc.devices else 'off'}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
