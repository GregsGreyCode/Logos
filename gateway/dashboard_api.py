"""JSON endpoints for the v2 dashboard (the pages under ``gateway/ui/``).

Everything here answers for the signed-in user only:

* an agent is visible when its definition's ``owners`` allows the user
  (:func:`gateway.agent_chat.may_use`); anything else is a 404;
* a conversation is visible when it is one of the user's own web
  conversations, or, for an agent that belongs to that one person alone, any
  of its Matrix (or old Telegram) conversations and scheduled jobs. On a shared
  agent (the household one) a person sees their own Matrix conversations and
  the scheduled jobs, never anyone else's conversations.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import os
import re
import logging
import time
import secrets
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from aiohttp import web

import gateway.auth.db as auth_db
from gateway import agent_chat, turn_origin
from gateway import households
from gateway.auth import rbac
from gateway.agent_links import AgentLinkError
from gateway.hermes_client import HermesError
from gateway.lib.redact import redact_sensitive_text

logger = logging.getLogger(__name__)

WEB_PREFIX = "web-"


def _user(request: web.Request) -> Dict[str, str]:
    user = request.get("current_user") or {}
    uid = str(user.get("sub") or user.get("id") or "")
    row = (auth_db.get_user_by_id(uid) if uid else None) or {}
    return {"id": uid, "username": str(row.get("username") or ""),
            "display_name": str(row.get("display_name") or row.get("username") or ""),
            "role": str(user.get("role") or row.get("role") or "user")}


def conversation_prefix(user_id: str) -> str:
    """Prefix of the hermes session ids of this user's web conversations."""
    return agent_chat.session_id_for(user_id, "")[: -len("default")]


# Where a hermes session came from, as the dashboard names it.
CHAT_SOURCES = {"matrix": "matrix", "telegram": "telegram"}
SCHEDULED_SOURCE = "cron"
MAX_REASONING = 8000       # characters of one step's reasoning shown in the viewer
MAX_TOOL_TEXT = 4000       # characters of one tool call's arguments or result


def _matrix_localpart(user_id: Any) -> str:
    """``@alex:example.org`` -> ``alex``; anything else -> ``""``."""
    text = str(user_id or "")
    return text[1:].split(":", 1)[0] if text.startswith("@") and ":" in text else ""


def visible_conversation(session: Mapping[str, Any], user_id: str, sole_owner: bool,
                         username: str = "") -> Optional[str]:
    """Where the session happened (``web``, ``matrix``, ``telegram``, ``scheduled``) when the user
    may see it, else ``None``.

    * Web conversations: only the person who had them.
    * Matrix and Telegram: everything on an agent that is the user's alone. On a shared agent, only
      the user's own (hermes keeps one session per person, in direct chats and in the Household room
      alike), matched by Matrix id; Telegram has no such match, so none.
    * Scheduled jobs (hermes cron): visible to everyone the agent belongs to.
    """
    sid = str(session.get("id") or "")
    if sid.startswith(conversation_prefix(user_id)):
        return "web"
    source = str(session.get("source") or "")
    if source in CHAT_SOURCES:
        if sole_owner:
            return CHAT_SOURCES[source]
        if source == "matrix" and username and _matrix_localpart(session.get("user_id")) == username:
            return "matrix"
        return None
    if source == SCHEDULED_SOURCE:
        return "scheduled"
    return None


async def _visible_agents(request: web.Request, username: str) -> Dict[str, dict]:
    """``{name: {"definition", "owners"}}`` for the agents this user may use."""
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return {}
    shown = await asyncio.to_thread(agent_chat.sync_definitions, runtime, auth_db)
    out = {}
    for name, owners in shown.items():
        if agent_chat.may_use(owners, username):
            out[name] = {"owners": owners, "definition": await asyncio.to_thread(runtime.load, name)}
    return out


async def _agent_or_404(request: web.Request) -> tuple[str, dict, Dict[str, str]]:
    user = _user(request)
    name = request.match_info["name"]
    agents = await _visible_agents(request, user["username"])
    if name not in agents:
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    return name, agents[name], user


LOOKS = ("glass", "hud", "warm", "paper", "pop", "blueprint", "broadsheet", "clay", "contrast", "amber")
# Looks with one mode only (the HUD dark only, decided 20 Nov 2026; Blueprint and Console amber dark, Broadsheet light).
ONE_MODE = {"hud": "dark", "blueprint": "dark", "amber": "dark", "broadsheet": "light"}
MODES = ("dark", "light", "auto")


def look_of(user_id: str) -> Optional[Dict[str, str]]:
    """The person's chosen look (one of LOOKS) and light/dark mode, kept with their login
    (user_settings.ui_theme as "look:mode"), so it follows them from one device to another. None until
    they choose."""
    getter = getattr(auth_db, "get_user_settings", None)
    row = getter(user_id) if (user_id and getter) else None
    look, _, mode = str((row or {}).get("ui_theme") or "").partition(":")
    if look not in LOOKS:
        return None
    return {"look": look, "mode": mode if mode in MODES else "dark"}


# ST1: the dashboard's options each person sets in Settings, kept with their login (user_settings.ui_prefs).
PREFS = {"panel": ("slide", "open"), "thinking": (True, False), "jobs": (True, False),
         # 10 Dec: "Debug details" in a chat (counts and times of the agent's model requests); off unless chosen
         "debug": (True, False),
         # ST3: how much the agents move, and when their names show on their marks
         "motion": ("full", "calm", "still"), "names": ("hover", "always"),
         # Home's widgets were rearranged once the calendar became one (22 Nov): an older choice gets it added
         "widgets_v2": (True, False),
         # Ask became a widget (2 Dec): an older choice gets it once, at its end
         "widgets_ask": (True, False),
         # Skills (5 Dec) and Email (9 Dec) joined the side menu: a menu chosen before gets each once (side-nav.js)
         "side_nav_skills": (True, False), "side_nav_email": (True, False),
         # Animations of the screens (slides, swipes, fades, loading), apart from the agents' movement (motion)
         "animations": ("on", "off"),
         # A sound and a buzz when a thrown agent bounces on the Agents screen (on unless off)
         "bounce_sound": ("on", "off"), "bounce_buzz": ("on", "off"),
         # How an agent's answer is laid out in its chat (9 Dec, a preview): in a bubble, or as a page (full width,
         # headings, wide tables, code to copy; never folded)
         "chat_style": ("bubbles", "page"),
         # Your own messages when answers are a page (9 Dec): the question as a heading over its answer, a quiet tint
         # on the right, or the bubble as before
         "text_mine": ("small", "medium", "large"), "text_agent": ("small", "medium", "large"),
         # The type of a message's words in a monospace look (Console amber): that look's own, or proportional (default)
         "read_font": ("look", "sans"),
         "chat_mine": ("heading", "quiet", "accent", "tint", "outline", "pill", "bar", "note", "rule", "band", "quote", "label", "bubble"),
         # What a phone alert shows (23 Nov): who wrote it, or nothing but "Logos · New message"
         "alerts": ("who", "private"),
         # Home on a phone (28 Nov): the desktop's widgets in its order ("same"), or a list of its own ("own": widget_phone)
         "phone_layout": ("same", "own"),
         # The Models dashboard's range (13 Dec): how far back its charts look
         "models_range": ("1h", "24h", "7d", "30d"),
         # What's new after an update (1 Dec): Settings › Notifications › Show what's new after updates
         "whats_new": ("on", "off"),
         # How far the Calendar's List looks ahead (2 Dec): two weeks, four weeks or three months
         "calendar_list": ("2w", "4w", "3m"),
         # Where a week's energy bar is drawn on the Calendar's month (9 Dec): along the bottom of the week's row,
         # along its top, or not at all (the day's card and the warnings still say it)
         "energy_bar": ("below", "above", "off"),
         # What that bar counts (9 Dec): outings against the week's budget, or weekday evenings still free
         "energy_bar_shows": ("outings", "evenings"),
         # A phone's round + keeps a place of its own on each page (9 Dec; gateway/ui/add-move.js "add_at_pages")
         "add_each": (True, False),
         # Where the page's own messages appear on a computer (2 Dec): top right, top left, bottom right, bottom left
         "notice_corner": ("tr", "tl", "br", "bl"),
         # "Logos has been updated" while you are on it: a bar that asks, or a reload by itself once nothing is being typed
         "update_reload": ("ask", "auto"),
         # Signing out of Logos (4 Dec): ask about chat on this device, keep it connected, or disconnect it every time
         "signout_chat": ("ask", "keep", "drop"),
         # How long a reply you Send from Logos waits before it leaves (4 Dec): seconds; Undo or Send now meanwhile
         "mail_send_wait": ("0", "10", "30", "60", "300", "600", "1800"),
         # Private requests at the speaker go to your own chat with Home (4 Dec; gateway/speaker_private.py): on unless off
         "speaker_private": ("on", "off"),
         # Which hand holds the phone (5 Dec; Settings › Layout › Phone hand): "left" moves thumb controls to the left
         "hand": ("right", "left"),
         # The computer's side menu (Settings › Layout › Side menu): a rail of icons that opens over the page, or kept open
         "side_menu": ("icons", "open"),
         "opens_on": ("auto", "home", "chat", "calendar", "lists"),     # where Logos starts (gateway/ui/opens-on.js)
         # The first-run setup (9 Dec; gateway/ui/onboarding.js, docs/onboarding.md): "todo" is written when an account
         # is first used (start_onboarding, below), so the page opens the setup by itself; "done" once its last step
         # was reached, "skipped" after Skip for now. An account without it (everyone from before) is never sent there.
         "onboarded": ("todo", "done", "skipped")}
# ST2: your own colours, any "#rrggbb" (the page keeps text readable whatever is picked); "" = the look's own
COLOUR_PREFS = ("primary", "attention")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_CAL_KEY = re.compile(r"^[a-z0-9_-]{1,40}$")
_STEP_KEY = re.compile(r"^[a-z]{1,20}$")
_AGENT_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_TIP_KEY = re.compile(r"^[a-z][A-Za-z0-9]{0,29}(\.[a-z0-9]{1,20})?$")


# Home's widgets, each person's own choice (22 Nov); the calendar is always there.
# Ask (2 Dec): the box that asks your agent, a widget like the others.
WIDGETS = ("next", "calendar", "messages", "lists", "lights", "weather", "coming", "month", "ask")
# Every widget comes in two sizes, each person's own choice in Edit (23 Nov: one person's To-do compact, another's full;
# 24 Nov: "every widget gets a Compact and a Full version"). Each widget decides what Compact leaves out.
SIZE_NAMES = ("compact", "full")
# Weather (24 Nov): more than one place, in the order you keep them.
MAX_WEATHER_PLACES = 8
# The Lists screen: at most this many lists kept in your order (more than anyone has)
MAX_LISTS_ORDER = 200
MAX_ROUTINES_HOME = 24
_ROUTINE_KEY = re.compile(r"^(job:)?[a-z0-9][a-z0-9_-]{0,39}/[A-Za-z0-9_-]{1,40}$")
# F41: the screens whose first-visit tips someone has seen (gateway/ui/tips.js)
TIP_SCREENS = ("home", "agents", "chat", "notifications", "routines")      # the first ones; now any short name (_TIP_KEY)
# F51: the screens a phone's bottom bar can hold (gateway/ui/app.js TAB_ICON): Home always first, 2 to 5 of them
# before your initial (30 Nov)
PHONE_TAB_SCREENS = ("home", "chat", "calendar", "lists", "brain", "agents", "noticeboard", "settings", "people", "models", "advisor",
                     "skills", "email")
# The desktop's side menu (3 Dec; gateway/ui/side-nav.js): the screens shown between Home and Settings, in order;
# the others are under More. Home, Settings and what is under Manage stay where they are.
SIDE_NAV_SCREENS = ("chat", "noticeboard", "calendar", "lists", "brain", "agents", "skills", "email")


def _place_ok(value: Any) -> bool:
    if value is None:
        return True
    if not isinstance(value, dict) or set(value) != {"name", "lat", "lon"}:
        return False
    try:
        return (isinstance(value["name"], str) and 0 < len(value["name"]) <= 120
                and -90 <= float(value["lat"]) <= 90 and -180 <= float(value["lon"]) <= 180)
    except (TypeError, ValueError):
        return False


BAND_WIDGETS = {"marquee"}           # the widgets in Home's title band, not on the board (widgets.js BAND)


def _list_key(k: Any) -> bool:
    """A list as the Lists screen names it: "personal/<name>" or "shared/<name>"."""
    return isinstance(k, str) and k.partition("/")[0] in ("personal", "shared") and 0 < len(k.partition("/")[2]) <= 200


def lists_on_home(prefs: Mapping[str, Any], kind: str, name: str) -> bool:
    """Whether this list is in the person's Home widget: what they chose on the Lists screen (the pin on each list), else
    as Home always was: every shared list, no personal one."""
    chosen = prefs.get("lists_home")
    said = chosen.get(f"{kind}/{name}") if isinstance(chosen, dict) else None
    return said if isinstance(said, bool) else kind == "shared"


def home_lists_of(prefs: Mapping[str, Any], shared: List[Mapping[str, Any]], personal: List[Mapping[str, Any]]) -> Dict[str, Any]:
    """Home's Lists for one person: the lists they keep on Home, in the order of their Lists screen (``lists_order``;
    a list not placed yet after the rest, shared before personal, as given). ``offered``: how many lists there are to
    choose from, so an empty widget can say "choose" and not "there are none"."""
    rows = [{**l, "kind": "shared"} for l in shared] + [{**l, "kind": "personal"} for l in personal]
    order = prefs.get("lists_order")
    at = {k: i for i, k in enumerate(order if isinstance(order, list) else [])}
    key = lambda l: f"{l['kind']}/{l.get('name')}"
    kept = [l for l in rows if lists_on_home(prefs, l["kind"], str(l.get("name") or ""))]
    kept = [l for _, l in sorted(enumerate(kept), key=lambda x: (at.get(key(x[1]), len(at) + x[0])))]
    return {"lists": kept, "offered": len(rows)}


def wants_personal_on_home(prefs: Mapping[str, Any]) -> bool:
    chosen = prefs.get("lists_home")
    return isinstance(chosen, dict) and any(v is True and str(k).startswith("personal/") for k, v in chosen.items())


_BLOCK_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")     # a block of an arrangeable screen (the Models page)


def _pref_ok(key: str, value: Any) -> bool:
    if key == "widgets":
        from gateway.widgets import KINDS          # F42: the homelab widgets too
        return isinstance(value, list) and len(value) == len(set(value)) and all(w in WIDGETS or w in KINDS for w in value)
    if key == "tips_seen":
        # The sets of tips someone has seen (gateway/ui/tips.js SETS: "home", "home.phone", "chat.2", …). Any short
        # names, not a fixed list (6 Dec): a page newer or older than this server must never have its list refused,
        # or dropped whole on the next read, which showed every tip again.
        return (isinstance(value, list) and len(value) <= 200 and len(value) == len(set(map(str, value)))
                and all(isinstance(t, str) and bool(_TIP_KEY.match(t)) for t in value))
    if key == "phone_tabs":
        return (isinstance(value, list) and 2 <= len(value) <= 5 and all(isinstance(t, str) and t in PHONE_TAB_SCREENS for t in value)
                and len(value) == len(set(value)) and value[0] == "home")
    if key == "side_nav":
        return (isinstance(value, list) and all(isinstance(t, str) and t in SIDE_NAV_SCREENS for t in value)
                and len(value) == len(set(value)))
    if key == "weather_place":
        return _place_ok(value)
    if key == "weather_places":
        return (isinstance(value, list) and len(value) <= MAX_WEATHER_PLACES and all(p is not None and _place_ok(p) for p in value)
                and len({(round(float(p["lat"]), 2), round(float(p["lon"]), 2)) for p in value}) == len(value))
    if key == "routines_home":
        # Home's Routines widget: the routines chosen, in order: "<agent>/<id>" or "job:<agent>/<job>"
        return (isinstance(value, list) and len(value) <= MAX_ROUTINES_HOME and len(value) == len(set(map(str, value)))
                and all(isinstance(k, str) and bool(_ROUTINE_KEY.fullmatch(k)) for k in value))
    if key == "widget_sizes":
        from gateway.widgets import KINDS
        return (isinstance(value, dict) and len(value) <= 40
                and all((w in WIDGETS or w in KINDS) and v in SIZE_NAMES for w, v in value.items()))
    if key == "widget_grid":
        # F49: the desktop Home layout: {widget: {x, y, w, h}} on a 12-column grid (h 0: as tall as its content)
        from gateway.widgets import KINDS
        def cell(c: Any) -> bool:
            # hs (30 Nov): the size (compact/full) a stretched height was made at; it applies only at that size
            if isinstance(c, dict) and "hs" in c:
                if c["hs"] not in SIZE_NAMES:
                    return False
                c = {k: v for k, v in c.items() if k != "hs"}
            return (isinstance(c, dict) and set(c) == {"x", "y", "w", "h"} and all(isinstance(c[k], int) and not isinstance(c[k], bool) for k in c)
                    and 0 <= c["x"] <= 11 and 1 <= c["w"] <= 12 and c["x"] + c["w"] <= 12 and 0 <= c["y"] <= 1_000_000 and 0 <= c["h"] <= 1_000_000)      # no practical limit: a widget may go as far down as you like
        return (isinstance(value, dict) and len(value) <= 40 and all((w in WIDGETS or w in KINDS) and cell(c) for w, c in value.items()))
    if key == "models_grid":
        # The Models page's own layout (8 Dec; gateway/ui/board.js arrangeable): the same 12-column places as Home's,
        # for its blocks ("queue", "speed", "server-192-0-2-10-8080", …): short plain names, not a fixed list
        def place(c: Any) -> bool:
            return (isinstance(c, dict) and set(c) == {"x", "y", "w", "h"} and all(isinstance(c[k], int) and not isinstance(c[k], bool) for k in c)
                    and 0 <= c["x"] <= 11 and 1 <= c["w"] <= 12 and c["x"] + c["w"] <= 12 and 0 <= c["y"] <= 1_000_000 and 0 <= c["h"] <= 1_000_000)
        return (isinstance(value, dict) and len(value) <= 40
                and all(isinstance(b, str) and bool(_BLOCK_KEY.match(b)) and place(c) for b, c in value.items()))
    if key in ("models_order", "models_folded", "models_shown", "models_hidden"):       # folded to one line; what was added to the page (8 Dec)
        # Its blocks in this person's order (a phone's list; it follows the desktop's layout, reading down then across)
        return (isinstance(value, list) and len(value) <= 40 and len(set(map(str, value))) == len(value)
                and all(isinstance(b, str) and bool(_BLOCK_KEY.match(b)) for b in value))
    if key in ("widget_grid_width", "models_grid_width"):
        # The board width (px) the desktop layout was arranged at: Home re-tidies it for a different width (30 Nov)
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 20_000
    if key == "band_place":
        # Where the Las Vegas sign sits in the title band and how wide it is (2 Dec): {widget: {c, w}}, the centre and
        # the width as fractions of the free space between the date and the buttons
        def place(p: Any) -> bool:
            return (isinstance(p, dict) and set(p) == {"c", "w"}
                    and all(isinstance(p[k], (int, float)) and not isinstance(p[k], bool) and p[k] == p[k] for k in p)
                    and 0 <= p["c"] <= 1 and 0 < p["w"] <= 1)
        return isinstance(value, dict) and all(w in BAND_WIDGETS and place(p) for w, p in value.items())
    if key == "widgets_offered":
        # The household widgets already put on this person's Home once (offer_widgets): never again, even if taken off
        from gateway.widgets import KINDS
        return isinstance(value, list) and len(value) <= 60 and all(isinstance(w, str) and w in KINDS for w in value)
    if key == "widget_phone":
        # Home's own phone list (phone_layout "own"): [{id, size}] in its order, each widget once
        from gateway.widgets import KINDS
        return (isinstance(value, list) and len(value) <= 40
                and all(isinstance(i, dict) and set(i) == {"id", "size"} and isinstance(i["id"], str)
                        and (i["id"] in WIDGETS or i["id"] in KINDS) and i["size"] in SIZE_NAMES for i in value)
                and len({i["id"] for i in value}) == len(value))
    if key == "lists_order":
        # The Lists screen's board (29 Nov): the lists in your order, each "personal/<name>" or "shared/<name>", once
        return (isinstance(value, list) and len(value) <= MAX_LISTS_ORDER and len(set(value)) == len(value)
                and all(isinstance(k, str) and k.partition("/")[0] in ("personal", "shared") and 0 < len(k.partition("/")[2]) <= 200
                        for k in value))
    if key == "lists_home":
        # Which lists are in your Home's Lists widget (4 Dec, the pin on each list): {"<kind>/<name>": true or
        # false}, only the ones you chose; a list not in it follows the default (lists_on_home: shared yes, personal no)
        return (isinstance(value, dict) and len(value) <= MAX_LISTS_ORDER
                and all(_list_key(k) and isinstance(v, bool) for k, v in value.items()))
    if key == "lists_open":
        # The lists open on the Lists screen (4 Dec: each one folds to its head; the screen opens as you left it): the
        # keys of the open ones, each once. A list not in it is folded, so a list never touched starts folded.
        return (isinstance(value, list) and len(value) <= MAX_LISTS_ORDER and len(set(map(str, value))) == len(value)
                and all(_list_key(k) for k in value))
    if key == "home_list_first":
        # Until 4 Dec: the list Home's widget opened on. No longer read (Home opens on the first list of your order);
        # still accepted so a page loaded before the update can save it without an error.
        return isinstance(value, str) and len(value) <= 200
    if key == "calendar_colours":
        # Your own colour for each calendar (29 Nov): {calendar key: "#rrggbb"}; only your screen changes
        return (isinstance(value, dict) and len(value) <= 40
                and all(isinstance(k, str) and bool(_CAL_KEY.match(k)) and isinstance(v, str) and bool(_HEX.match(v))
                        for k, v in value.items()))
    if key == "calendar_hidden":
        # The Calendar screen's switches, kept with your login (F53): the calendar keys you switched off, each once
        return (isinstance(value, list) and len(value) <= 40 and len(set(value)) == len(value)
                and all(isinstance(k, str) and bool(_CAL_KEY.match(k)) for k in value))
    if key == "chat_mine_for":
        # One agent's own look for your messages (11 Dec; Settings › Agent settings): {agent name: a "chat_mine" style},
        # only the agents given one; the others follow "chat_mine". Names are checked against your agents on saving.
        return (isinstance(value, dict) and len(value) <= 40
                and all(isinstance(k, str) and bool(_AGENT_NAME.match(k)) and isinstance(v, str) and v in PREFS["chat_mine"]
                        for k, v in value.items()))
    if key == "add_at_pages":
        # Each page's own place for its round + (9 Dec): {page: {x, y}}, as "calendar_add_at" below
        return (isinstance(value, dict) and set(value) <= {"calendar", "routines", "lists"}
                and all(isinstance(p, dict) and set(p) == {"x", "y"}
                        and all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in p.values())
                        for p in value.values()))
    if key == "calendar_add_at":
        # Where a phone's round + was dragged to (the Calendar's, 6 Dec; every page's, 7 Dec; gateway/ui/add-move.js): its centre
        # as fractions of the screen's width and height; None puts it back where the style sheet has it
        return value is None or (isinstance(value, dict) and set(value) == {"x", "y"}
                                 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1
                                         for v in value.values()))
    if key == "whats_new_seen":
        # The version last shown in What's new, and the days it was shown and looked for (gateway/whats_new.py)
        from gateway.whats_new import valid_state
        return valid_state(value)
    if key in ("brain_pins", "brain_recent"):
        # The Brain's Pinned and Recent pages (4 Dec), per agent: {agent: [path or "folder/"]}; set on the Brain screen
        from gateway.brain_api import shelf_ok
        return shelf_ok(value)
    if key == "brain_tabs":
        # The pages open as tabs on the Brain screen (13 Dec), per agent; set on the Brain screen
        from gateway.brain_api import tabs_ok
        return tabs_ok(value)
    if key in COLOUR_PREFS:
        return isinstance(value, str) and (value == "" or bool(_HEX.match(value)))
    if key == "onboard_step":
        # The step of the first-run setup someone was on, to resume there. Any short name, not a fixed list: a page
        # newer or older than this server must not have its step refused.
        return isinstance(value, str) and bool(_STEP_KEY.match(value))
    from gateway import notify_prefs                # muting by kind (30 Nov)
    muting = notify_prefs.valid(key, value)
    if muting is not None:
        return muting
    return key in PREFS and value in PREFS[key]


def prefs_of(user_id: str) -> Dict[str, Any]:
    getter = getattr(auth_db, "get_user_settings", None)
    row = getter(user_id) if (user_id and getter) else None
    try:
        saved = json.loads((row or {}).get("ui_prefs") or "{}")
    except ValueError:
        saved = {}
    return {k: v for k, v in (saved if isinstance(saved, dict) else {}).items() if _pref_ok(k, v)}


def start_onboarding(user_id: str) -> bool:
    """Mark an account as new, once: its first page opens the first-run setup (gateway/ui/onboarding.js). Called where an
    account is first used (an accepted invitation, the first setup of a new Logos), never for an account that already has
    an answer (todo, done or skipped). True when it was marked."""
    if not user_id:
        return False
    raw = _raw_ui(str(user_id))
    if "onboarded" in raw:
        return False
    raw["onboarded"] = "todo"
    auth_db.update_user_settings(str(user_id), ui_prefs=json.dumps(raw, sort_keys=True))
    return True


def agent_colours() -> Dict[str, str]:
    getter = getattr(auth_db, "get_agent_colours", None)
    return getter() if getter else {}


def matrix_id_of(request: web.Request, username: str) -> Optional[str]:
    """The person's Matrix ID (@username:server), for connecting their browser (M1); None without Matrix.
    A server name once found is kept; none found is read again next time, so chat set up after the gateway
    started (matrix.env written, scripts/logos-matrix up) shows without a restart."""
    name = request.app.get("matrix_server_name")
    if not name:
        runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
        if runtime is not None:
            try:
                from gateway.matrix_host import MatrixHost
                name = MatrixHost(runtime).settings()["MATRIX_SERVER_NAME"]
            except Exception:
                name = None
        if name:
            request.app["matrix_server_name"] = name
    return f"@{username}:{name}" if name and username else None


_VERSION: Optional[dict] = None


def version() -> dict:
    """What this Logos runs: the commit, its date and, on a release, its name (Settings shows it at the end of the list, as
    Matrix apps show theirs). Read once per start; every deploy restarts the dashboard."""
    global _VERSION
    if _VERSION is None:
        try:
            out = subprocess.run(["git", "log", "-1", "--format=%h %ct"], cwd=Path(__file__).resolve().parent.parent,
                                 capture_output=True, text=True, timeout=5).stdout.split()
            _VERSION = {"commit": out[0], "date": int(out[1])} if len(out) == 2 else {}
            if _VERSION:                               # a release (a tag on this very commit) is named
                tag = subprocess.run(["git", "describe", "--tags", "--exact-match"], cwd=Path(__file__).resolve().parent.parent,
                                     capture_output=True, text=True, timeout=5)
                if tag.returncode == 0 and tag.stdout.strip():
                    _VERSION["release"] = tag.stdout.strip()
        except (OSError, subprocess.SubprocessError, ValueError):
            _VERSION = {}
    return _VERSION


# Home's widgets for everyone (2 Dec: "[a member]'s account doesn't have the widgets we've built ... add the non admin
# ones to all users"): Home's first look, before Edit, on the desktop and on a phone with its own layout.
DEFAULT_HOME = ["weather", "calendar", "messages", "next", "lists", "lights", "coming"]   # phone-layout.js DEFAULT_WIDGETS


def offer_widgets(user: Mapping[str, Any], prefs: Dict[str, Any], ready: List[str]) -> Optional[Dict[str, Any]]:
    """The prefs with each household widget set up here (``ready``) and never given to this person put at the end of their
    Home, once: one they take off stays off. Whoever manages Logos set them up and chose where they go, so for them they
    only count as given. None when nothing changes."""
    given = [w for w in prefs.get("widgets_offered") or [] if isinstance(w, str)]
    new = [w for w in ready if w not in given]
    if not new:
        return None
    out = {**prefs, "widgets_offered": (given + new)[-60:]}
    if not rbac.is_admin(user, "widgets_admin"):
        mine = list(prefs.get("widgets")) if isinstance(prefs.get("widgets"), list) else list(DEFAULT_HOME)
        out["widgets"] = mine + [w for w in new if w not in mine]
        phone = prefs.get("widget_phone")
        if isinstance(phone, list):
            have = {i.get("id") for i in phone if isinstance(i, dict)}
            out["widget_phone"] = (phone + [{"id": w, "size": "full"} for w in new if w not in have])[:40]
    return out


def _offer_widgets_saved(app: Any, user: Mapping[str, Any], prefs: Dict[str, Any]) -> Dict[str, Any]:
    """offer_widgets, kept with the person's login (seen_until and read_ids left as they are)."""
    w = app.get("widgets")
    if w is None:
        return prefs
    from gateway.widgets import household_ready
    try:
        changed = offer_widgets(user, prefs, household_ready(w.path))
    except Exception:                                    # pragma: no cover - Home as it was, never an error
        return prefs
    if changed is None:
        return prefs
    raw = _raw_ui(str(user["id"]))
    raw.update({k: changed[k] for k in ("widgets", "widget_phone", "widgets_offered") if k in changed})
    auth_db.update_user_settings(str(user["id"]), ui_prefs=json.dumps(raw, sort_keys=True))
    return changed


async def handle_me(request: web.Request) -> web.Response:
    user = _user(request)
    look, prefs, colours = await asyncio.gather(asyncio.to_thread(look_of, user["id"]), asyncio.to_thread(prefs_of, user["id"]),
                                                asyncio.to_thread(agent_colours))
    prefs = await asyncio.to_thread(_offer_widgets_saved, request.app, user, prefs)
    matrix = await asyncio.to_thread(matrix_id_of, request, user["username"])
    admins = await asyncio.to_thread(_admin_names)
    return web.json_response({**user, "look": look, "prefs": prefs, "agent_colours": colours, "matrix_id": matrix,
                              "admins": admins, "admin_capabilities": rbac.admin_capabilities(user),
                              **await asyncio.to_thread(_admin_roles, user), "version": version(),
                              "passkeys": _passkeys_on(request.app)})


def _passkeys_on(app: Any) -> bool:
    """Fingerprint or face sign-in is configured (gateway/auth/passkeys.py): Settings then has Sign-in."""
    from gateway.auth import passkeys
    return passkeys.enabled(app)


def _admin_roles(user: Mapping[str, Any]) -> Dict[str, Any]:
    """Blocking: the two admin roles for GET /api/v2/me (docs/roles.md): ``logos_admin`` (whoever manages Logos: every
    capability, everywhere), ``household_admin`` (``[{id, name}]``: the households this person is a household admin of)
    and ``household_capabilities`` (``{household id: [capability, ...]}``)."""
    from gateway import households as hh
    caps = rbac.household_capabilities(user)
    data = hh.read(os.environ) if caps else None
    names = {str(h.get("id")): str(h.get("name") or h.get("id")) for h in (data or {}).get("households") or []
             if isinstance(h, dict)}
    return {"logos_admin": rbac.is_logos_admin(user),
            "household_admin": [{"id": hid, "name": names.get(hid, hid)} for hid in caps],
            "household_capabilities": caps}


def _admin_names() -> List[str]:
    """Who manages Logos, by name: a page that someone else cannot change says "Ask Alex" (Settings)."""
    try:
        rows, _total = auth_db.list_users(limit=10, role="admin", status="active")
    except Exception:
        return []
    return [str(r.get("display_name") or r.get("username") or "") for r in sorted(rows, key=lambda r: r.get("created_at") or 0) if r]


async def handle_agent_colour(request: web.Request) -> web.Response:
    """PUT /api/v2/agents/{name}/colour {colour}: an agent's colour, the same for everyone. Only the
    people who may use the agent can set it: your own agent, and the household agent by either of you."""
    name, _agent, user = await _agent_or_404(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    colour = str((body or {}).get("colour") or "")
    if not _HEX.match(colour):
        return web.json_response({"error": "bad_colour"}, status=400)
    await asyncio.to_thread(auth_db.set_agent_colour, name, colour.lower(), user["username"])
    from gateway import speaker_ring
    speaker_ring.poke(request.app)                  # the house speakers' ring changes colour too
    return web.json_response({"name": name, "colour": colour.lower()})


async def handle_set_prefs(request: web.Request) -> web.Response:
    """PUT /api/v2/me/prefs {key: value, ...}: change some of your own options; unknown ones are refused."""
    user = _user(request)
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict) or not body or not all(_pref_ok(k, v) for k, v in body.items()):
        return web.json_response({"error": "bad_prefs", "allowed": {**{k: list(v) for k, v in PREFS.items()},
                                                                   **{k: "#rrggbb" for k in COLOUR_PREFS},
                                                                   "widgets": list(WIDGETS), "tips_seen": list(TIP_SCREENS), "weather_place": "{name, lat, lon}",
                                                                   "weather_places": f"[{{name, lat, lon}}], up to {MAX_WEATHER_PLACES}",
                                                                   "widget_sizes": {"<widget>": list(SIZE_NAMES)},
                                                                   "widget_phone": [{"id": "<widget>", "size": list(SIZE_NAMES)}]}},
                                 status=400)
    if "chat_mine_for" in body:
        # only agents this person may use keep a look of their own; a name that is gone (or never was) is dropped
        mine = await _visible_agents(request, user["username"])
        body = {**body, "chat_mine_for": {k: v for k, v in body["chat_mine_for"].items() if k in mine}}
    merged = {**await asyncio.to_thread(prefs_of, user["id"]), **body}
    seen = await asyncio.to_thread(_seen_until, user["id"])           # kept alongside, not settings
    read = await asyncio.to_thread(_read_ids, user["id"])
    stored = {**merged, **({"seen_until": seen} if seen else {}), **({"read_ids": read} if read else {})}
    await asyncio.to_thread(auth_db.update_user_settings, user["id"], ui_prefs=json.dumps(stored, sort_keys=True))
    if "calendar_hidden" in body:
        # F53: your own agent's morning briefing skips the calendars you switched off; told in the background
        tasks = request.app.setdefault("calendar_hidden_tasks", set())
        task = asyncio.create_task(_share_calendar_hidden(request, user["username"], list(body["calendar_hidden"])))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
    return web.json_response(merged)


async def _share_calendar_hidden(request: web.Request, username: str, hidden: List[str]) -> None:
    from gateway import home
    try:
        runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
        name = home.calendar_writer(await _visible_agents(request, username), username) if runtime else None
        if name:
            await asyncio.to_thread(home.share_hidden, runtime, name, hidden)
    except Exception as e:                          # the switches are saved; only the briefing misses them
        logger.info("calendar switches: %s's agent was not told (%s)", username, type(e).__name__)


async def handle_set_look(request: web.Request) -> web.Response:
    """PUT /api/v2/me/look {look, mode}: the signed-in person's own look; nobody sets another's."""
    user = _user(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    look, mode = str((body or {}).get("look") or ""), str((body or {}).get("mode") or "dark")
    if look not in LOOKS or mode not in MODES:
        return web.json_response({"error": "bad_look", "looks": list(LOOKS), "modes": list(MODES)}, status=400)
    # A one-mode look (ONE_MODE) is shown in its own mode by the page, but the mode kept is the person's choice, so
    # the next look they pick opens in it again (15 Dec: Broadsheet's light used to stay on every look after it).
    await asyncio.to_thread(auth_db.update_user_settings, user["id"], ui_theme=f"{look}:{mode}")
    return web.json_response({"look": look, "mode": mode})


MODEL_CHECK_SECONDS = 20
# 17 Dec ("opening the app took 11 s with the AI computer off"): a look at a model server that is off waits for its
# connection to time out (3 s, local_models.reachable), and every page's first question (Home, Agents, the logo's
# activity) asked it again whenever the last look was over 20 s old, each in its own thread. Now nothing a page asks
# waits for that look: it is answered with the last one seen, and a fresh look is taken in the background, one per
# server at a time. Only the very first look (none taken yet: the minute's background check below takes one as the
# dashboard starts) is waited for, and then at most FIRST_LOOK_S; unknown until then.
FIRST_LOOK_S = 0.5


async def _look_once(app: Any, key: str, base: str, look) -> None:
    """Take one look (``look()``: blocking, its answer kept in ``app[key][base]`` with the time), one per server at a
    time: a look already under way is waited for, not started again."""
    tasks = app.setdefault(f"{key}_looking", {})
    task = tasks.get(base)
    if task is None or task.done():
        async def run() -> None:
            try:
                value = await asyncio.to_thread(look)
            except Exception:                              # what a look that fails means is the caller's (look) to say
                value = None
            app.setdefault(key, {})[base] = (asyncio.get_running_loop().time(), value)
        task = tasks[base] = asyncio.ensure_future(run())
    await asyncio.shield(task)


async def _kept_or_look(app: Any, key: str, base: str, look, ages: float, wait: bool) -> Tuple[bool, Any]:
    """``(known, value)``: the last look at ``base`` (taken within ``ages`` s, else a fresh one started in the
    background and the last one answered meanwhile). ``wait``: wait for the fresh look (the background check)."""
    cache = app.setdefault(key, {})
    now = asyncio.get_running_loop().time()
    kept = cache.get(base)
    if kept is not None and now - kept[0] <= ages:
        return True, kept[1]
    fresh = asyncio.ensure_future(_look_once(app, key, base, look))
    if kept is not None and not wait:
        return True, kept[1]
    try:
        await (fresh if wait else asyncio.wait_for(asyncio.shield(fresh), FIRST_LOOK_S))
    except asyncio.TimeoutError:
        return False, None
    kept = cache.get(base)
    return (kept is not None), (kept[1] if kept else None)


async def model_server_up(request: Any, definition: Mapping[str, Any], wait: bool = False) -> Optional[bool]:
    """Whether this agent's local model server is answering: True, False, or None when the
    agent has no local model (or nothing is known yet). Looked at again when the last look is over 20 seconds old,
    in the background: the last look answers meanwhile (``wait``: wait for the fresh one). ``request`` may be the
    app itself (the background watch below)."""
    from gateway import local_models
    app = getattr(request, "app", request)
    base = local_models.server(definition.get("model") or {})
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if not base or runtime is None:
        return None
    http = runtime.runner.http
    known, up = await _kept_or_look(app, "model_server_up", base, lambda: bool(local_models.reachable(http, base)),
                                    MODEL_CHECK_SECONDS, wait)
    if not known:
        return None
    since = app.setdefault("model_server_off_since", {})
    seen = app.setdefault("model_server_seen", {})
    if seen.get(base) != up or base not in seen:
        seen[base] = up
        note_ai(app, bool(up))
    if up:
        since.pop(base, None)
    else:
        since.setdefault(base, time.time())         # first seen off (story D2: "offline since 19:40")
    return up


async def model_loaded(request: web.Request, definition: Mapping[str, Any]) -> Optional[bool]:
    """Whether this agent's model is loaded on the model server right now: True, False, or None when that
    cannot be told (no local model, or the server is off). Drives the floating agents' moods: asleep
    (on, nothing loaded) or awake (loaded). Looked at again when over 20 seconds old, in the background, as
    :func:`model_server_up`."""
    from gateway import local_models
    base = local_models.server(definition.get("model") or {})
    model_id = str((definition.get("model") or {}).get("default") or "")
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if not base or not model_id or runtime is None:
        return None
    if await model_server_up(request, definition) is not True:
        return None
    http = runtime.runner.http

    def look():
        try:
            return set(local_models.loaded(http, base))
        except Exception:                                   # answered a moment ago, not now: unknown
            return None
    _known, ids = await _kept_or_look(request.app, "model_loaded_ids", base, look, MODEL_CHECK_SECONDS, False)
    return None if ids is None else model_id in ids


TESTING_CHECK_SECONDS = 10


async def testing_until(app: Any) -> Optional[float]:
    """When the model test's hold on the model ends (epoch seconds), or None when the model is not held (11 Dec: a
    model test on its own; the agents wait until then, gateway/model_guard.py ``Hold``). From the guard's own
    health, asked at most every 10 seconds. For the chat's line and the logo, as ``model_up`` is."""
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is None:
        return None
    cache = app.setdefault("testing_until", [-1e9, None])
    now = asyncio.get_running_loop().time()
    if now - cache[0] > TESTING_CHECK_SECONDS:
        from gateway import metrics, model_ready
        cache[0] = now                                  # before the asking: one look at a time
        try:
            health = await metrics.guard_health(runtime)
            cache[1] = model_ready.held_until((health or {}).get("hold"))
            busy = (health or {}).get("busy")
            cache[2:] = [str(busy.get("reason") or "") if isinstance(busy, dict) else ""]
        except Exception:
            cache[1:] = [None, ""]
    until = cache[1]
    return until if until and until > time.time() else None


async def model_busy(app: Any) -> str:
    """Why the model is not free for the household just now, as the guard's health says (asked with
    :func:`testing_until`, at most every 10 seconds): "testing" (held for a model test), "line" (its line is long),
    or "" when it is free. A message the web chat kept is sent when this is ""."""
    await testing_until(app)
    cache = app.get("testing_until") or []
    return str(cache[2] or "") if len(cache) > 2 else ""


def model_off_since(request: web.Request, definition: Mapping[str, Any]) -> Optional[float]:
    """When this agent's model server was first seen off (epoch seconds), or None while it is on."""
    from gateway import local_models
    base = local_models.server(definition.get("model") or {})
    return (request.app.get("model_server_off_since") or {}).get(base)


async def handle_model(request: web.Request) -> web.Response:
    """GET /api/v2/model?agent=<name> — is this agent's model server answering? Polled by web chat
    while a message waits for the model server (story D2). Checked at most every 20 seconds."""
    user = _user(request)
    agents = await _visible_agents(request, user["username"])
    name = request.query.get("agent", "")
    if name not in agents:
        return web.json_response({"error": "not_found"}, status=404)
    definition = agents[name]["definition"]
    up = await model_server_up(request, definition)
    return web.json_response({"model_up": up, "off_since": model_off_since(request, definition),
                              "testing_until": await testing_until(request.app), "busy": await model_busy(request.app)})


def _stopped(runtime: Any) -> set:
    """F12: the agents stopped on purpose."""
    from gateway import agent_runtime as ar
    env = getattr(runtime, "env", None)
    return set(ar.stopped_agents(env)) if isinstance(env, Mapping) else set()


async def handle_agents(request: web.Request) -> web.Response:
    """GET /api/v2/agents — the agents this user can talk to."""
    user = _user(request)
    agents = await _visible_agents(request, user["username"])
    backend = request.app.get("sandbox_backend")
    try:
        states = {st.name: st for st in await asyncio.to_thread(backend.list)} if backend else {}
    except Exception:
        states = {}
    runtime = agent_chat.runtime_of(backend)
    from gateway import households_api
    from gateway.agent_settings_api import may_power
    from gateway import agent_outages
    env = getattr(runtime, "env", None)
    env = env if isinstance(env, Mapping) else os.environ
    stopped = await asyncio.to_thread(_stopped, runtime)
    where = await households_api.where_for(request.app, user)
    hnames = await asyncio.to_thread(households_api.names_of, runtime)
    out: List[dict] = []
    for name, info in sorted(agents.items()):
        row = auth_db.get_agent_by_name(name) or {}
        definition = info["definition"]
        owners = info["owners"]
        st = states.get(name)
        out.append({
            "name": name, "id": row.get("id"),
            "display_name": str(definition.get("display_name") or name),
            "running": bool(st and st.running), "state": st.state if st else "missing",
            # Logos is recreating it now (a deploy, a settings change, a start): no Start is offered meanwhile
            "restarting": not (st and st.running) and agent_outages.planned(env, name) is not None,
            # F12: stopped on purpose (it stays stopped), and whether this person may stop or start it
            "stopped": name in stopped, "can_power": may_power(owners, user, households_api.agent_household(where, name)),
            "shared": owners is None or len(owners) > 1,
            # The household agent (role household): the screens name it by display_name, never a fixed word (4 Dec)
            "household": definition.get("role") == "household",
            # Which household (for its group's levels, chat-mx.js: GET /api/v2/households/<id>/room-levels)
            "household_id": households.agent_home(definition),
            # The household's name: its chat (the agent's home room) is listed and titled by it, never by the room's own name
            "household_name": (hnames.get(households.agent_home(definition) or "")
                               or households.household_name(None, households.agent_home(definition)))
            if definition.get("role") == "household" else None,
            "model": str((definition.get("model") or {}).get("default") or ""),
            "voice": bool(definition.get("voice")),
            "model_up": await model_server_up(request, definition),
            "model_loaded": await model_loaded(request, definition),
            "has_backup": await asyncio.to_thread(agent_chat.has_backup, definition),
            # M2: the agent's own Matrix account (@<name>-agent:server), for finding its room
            "matrix_id": (await asyncio.to_thread(matrix_id_of, request, f"{name}-agent"))
            if (definition.get("matrix") or {}).get("enabled") else None,
            # Its home room (the household's group, or its person's chat), where its reminders and briefings go: the
            # chat's group panel will not remove it from there without a clear yes (4 Dec).
            "home_room": str((definition.get("matrix") or {}).get("home_room") or "") or None
            if (definition.get("matrix") or {}).get("enabled") else None,
        })
    # Agents this person cannot use are shown by name and up/down only.
    others = []
    if runtime is not None:
        shown = await asyncio.to_thread(agent_chat.sync_definitions, runtime, auth_db)
        for name in sorted(set(shown) - set(agents)):
            definition = await asyncio.to_thread(runtime.load, name)
            st = states.get(name)
            others.append({"name": name, "display_name": str(definition.get("display_name") or name),
                           "running": bool(st and st.running)})
    return web.json_response({"agents": out, "others": others})


async def _client(request: web.Request, name: str):
    links = request.app.get("agent_links")
    if links is None:
        raise web.HTTPServiceUnavailable(text='{"error":"no_agents_running"}', content_type="application/json")
    try:
        return await links.client(name)
    except AgentLinkError as e:
        raise web.HTTPServiceUnavailable(text='{"error":"agent_unreachable"}',
                                         content_type="application/json") from e


async def handle_conversations(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/conversations — newest first, chats and scheduled jobs."""
    name, info, user = await _agent_or_404(request)
    sole_owner = info["owners"] is not None and len(info["owners"]) == 1
    client = await _client(request, name)
    sessions: List[dict] = []
    try:
        # One listing per kind: hundreds of scheduled-job sessions would otherwise push the
        # chats out of a single page of 200.
        for source, limit in (("api_server", 200), ("matrix", 200), ("telegram", 100),
                              (SCHEDULED_SOURCE, 100)):
            sessions += (await client.list_sessions(limit=limit, source=source)).get("data") or []
    except HermesError as e:
        logger.warning("conversations: %s unreachable: %s", name, e)
        return web.json_response({"error": "agent_unreachable"}, status=503)
    prefix = conversation_prefix(user["id"])
    out, seen = [], set()
    for s in sessions:
        sid = str(s.get("id") or "")
        where = visible_conversation(s, user["id"], sole_owner, user["username"])
        if not where or not s.get("message_count") or sid in seen:
            continue
        seen.add(sid)
        out.append({
            "id": sid, "where": where,
            # A web conversation can be continued: this is the id the page sends back to /chat.
            "chat_id": sid[len(prefix):] if where == "web" else None,
            "title": str(s.get("title") or s.get("preview") or "Conversation")[:120],
            "last_active": s.get("last_active") or s.get("started_at"),
            "messages": s.get("message_count") or 0,
        })
    out.sort(key=lambda c: c["last_active"] or 0, reverse=True)
    return web.json_response({"conversations": out})


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):      # multi-part content: keep the text parts
        return "\n".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
    return "" if content is None else str(content)


def _clip(text: str, limit: int) -> str:
    text = redact_sensitive_text(text)
    return text if len(text) <= limit else text[:limit] + f"\n… ({len(text) - limit} more characters)"


def _tool_calls(raw: Any) -> List[dict]:
    """hermes stores an assistant message's tool calls as a JSON list (OpenAI shape)."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    calls = []
    for c in raw if isinstance(raw, list) else []:
        fn = (c or {}).get("function") or {}
        args = fn.get("arguments")
        if not isinstance(args, str):
            args = json.dumps(args, ensure_ascii=False) if args is not None else ""
        calls.append({"id": str(c.get("id") or c.get("call_id") or ""),
                      "name": str(fn.get("name") or c.get("name") or "tool"), "args": args})
    return calls


def fold_messages(raw: List[Mapping[str, Any]], sources: bool = False) -> List[dict]:
    """hermes messages -> the turns of a conversation.

    Each assistant turn keeps what it said (``text``), the names of the tools it used (``tools``) and,
    for the viewer, its ``steps``: per model call, the reasoning and each tool call with its
    arguments and result. Secrets that look like keys or tokens are masked."""
    out: List[dict] = []
    by_call: Dict[str, dict] = {}
    for m in sorted(raw, key=lambda m: float(m.get("timestamp") or 0)):
        role = m.get("role")
        if role == "tool":
            result = _clip(_text_of(m.get("content")), MAX_TOOL_TEXT)
            call = by_call.get(str(m.get("tool_call_id") or ""))
            if sources and out and out[-1]["role"] == "assistant":      # from the whole result, before it is cut
                found = web_sources(str((call or {}).get("name") or m.get("tool_name") or ""), _text_of(m.get("content")))
                if found:
                    out[-1].setdefault("sources", []).extend(found)
            if call is not None:
                call["result"] = result
            elif out and out[-1]["role"] == "assistant":      # no id to match: keep it with its turn
                out[-1]["steps"].append({"reasoning": "", "calls": [
                    {"name": str(m.get("tool_name") or "tool"), "args": "", "result": result}]})
            if out and out[-1]["role"] == "assistant":
                out[-1]["tools"].append(str(m.get("tool_name") or "tool"))
            continue
        text = _text_of(m.get("content")).strip()
        if role == "assistant":
            reasoning = str(m.get("reasoning") or m.get("reasoning_content") or "").strip()
            step = {"reasoning": _clip(reasoning, MAX_REASONING) if reasoning else "", "calls": []}
            for c in _tool_calls(m.get("tool_calls")):
                call = {"name": c["name"], "args": _clip(c["args"], MAX_TOOL_TEXT), "result": None}
                step["calls"].append(call)
                if c["id"]:
                    by_call[c["id"]] = call
            if out and out[-1]["role"] == "assistant" and not out[-1]["text"]:
                turn = out[-1]                 # the turn's tool calls came first, then its words
                turn["text"] = text
            else:
                turn = {"role": "assistant", "text": text, "tools": [], "steps": []}
                out.append(turn)
            if step["reasoning"] or step["calls"]:
                turn["steps"].append(step)
        elif role == "user" and text:
            out.append({"role": "user", "text": text, "tools": [], "steps": []})
    return [m for m in out if m["text"] or m["tools"] or m["steps"]]


async def handle_conversation_messages(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/conversations/{sid} — what was said, which tools ran, and how the
    agent got there (its reasoning and each tool call)."""
    name, info, user = await _agent_or_404(request)
    sid = request.match_info["sid"]
    sole_owner = info["owners"] is not None and len(info["owners"]) == 1
    client = await _client(request, name)
    try:
        session = await client.get_session(sid)
        if isinstance(session.get("session"), dict):
            session = session["session"]
        where = visible_conversation({**session, "id": sid}, user["id"], sole_owner, user["username"])
        if not where:
            raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
        raw = await client.get_session_messages(sid)
    except HermesError as e:
        status = 404 if getattr(e, "status", None) == 404 else 503
        return web.json_response({"error": "not_found" if status == 404 else "agent_unreachable"}, status=status)
    usage = {k: session.get(k) for k in ("model", "input_tokens", "output_tokens", "reasoning_tokens",
                                          "tool_call_count", "api_call_count") if session.get(k) is not None}
    return web.json_response({"where": where, "usage": usage,
                              "messages": fold_messages(raw.get("data") or [])})


def _plain(text: str) -> str:
    return " ".join(str(text or "").split())[:240]


# ── a reply whose tools did not all work (the chat's "1 tool problem") ──────────
# A tool's result says so itself: JSON with an ``error`` (or ``success``/``ok`` false), text that starts as an
# error (the model guard's rule, gateway/model_guard.py result_failed), or a ``warning`` beside what it found (the
# web reader's, when the results are about something else). The tools wrap what they return (a line saying it is
# data, a ``result`` that is JSON again), so the JSON is looked for inside.
PROBLEM_REPLIES = 60          # at most this many replies are answered for, the newest first
_JSON_START = re.compile(r"[{]")
_CUT_WARNING = re.compile(r'[{,]\s*\\*"warning\\*"\s*:\s*\\*"')


def _inner_json(text: str, depth: int = 0) -> Optional[dict]:
    """The JSON object a tool's result is, under what wraps it; None when it is plain text."""
    for m in itertools.islice(_JSON_START.finditer(text), 4):
        try:
            got, _ = json.JSONDecoder().raw_decode(text[m.start():])
        except ValueError:
            continue
        if not isinstance(got, dict):
            continue
        inner = got.get("result")
        if isinstance(inner, str) and depth < 2 and set(got) <= {"result", "note"}:
            return _inner_json(inner, depth + 1) or got
        return got
    return None


def tool_problem(result: Any) -> str:
    """``failed``, ``warning`` or "" for one tool result."""
    from gateway import model_guard
    text = str(result or "").strip()
    if not text:
        return ""
    got = _inner_json(text)
    if got is not None:
        if got.get("error") or got.get("success") is False or got.get("ok") is False:
            return "failed"
        return "warning" if got.get("warning") else ""
    if _CUT_WARNING.search(text[:1500]):                 # a long result is cut for the viewer, so it no longer parses
        return "warning"
    return "failed" if model_guard.result_failed(text) else ""


SOURCES_MOST = 10             # links under one reply: the pages it read, then what its searches found


def web_sources(tool: str, result: str) -> List[dict]:
    """The web addresses one tool result brought: ``[{"url", "title", "kind"}]``, ``read`` for a page read_page read,
    ``found`` for a result of search_web. None from a search that came back about something else, or a page not read."""
    if not tool.endswith(("search_web", "read_page")):
        return []
    got = _inner_json(str(result or ""))
    if not got or got.get("error") or got.get("warning"):
        return []
    rows = [got] if tool.endswith("read_page") else [r for r in got.get("results") or [] if isinstance(r, dict)]
    kind = "read" if tool.endswith("read_page") else "found"
    return [{"url": str(r["url"])[:500], "title": " ".join(str(r.get("title") or "").split())[:160], "kind": kind}
            for r in rows if str(r.get("url") or "").startswith(("https://", "http://"))]


def turn_sources(turn: Mapping[str, Any]) -> List[dict]:
    """A reply's links, each once: the pages read first, then what was found, at most SOURCES_MOST."""
    seen: Dict[str, dict] = {}
    for src in sorted(turn.get("sources") or [], key=lambda x: x["kind"] != "read"):
        seen.setdefault(src["url"], src)
    return list(seen.values())[:SOURCES_MOST]


def turn_problems(turn: Mapping[str, Any]) -> List[dict]:
    """The tools of one reply that ended badly: ``[{"tool", "kind", "times"}]``. A tool counts only when its last
    call in the reply had a problem: one that failed and then worked when tried again was put right by the agent."""
    last: Dict[str, str] = {}
    times: Dict[str, int] = {}
    for step in turn.get("steps") or []:
        for call in step.get("calls") or []:
            name, kind = str(call.get("name") or "tool"), tool_problem(call.get("result"))
            last[name] = kind
            if kind:
                times[name] = times.get(name, 0) + 1
    return [{"tool": name, "kind": kind, "times": times[name]} for name, kind in last.items() if kind]


WHY_MOST = 400                # a problem's own words, as shown under a reply
_CUT_WORDS = re.compile(r'[{,]\s*\\*"(?:warning|error)\\*"\s*:\s*\\*"(.*?)(?:\\*"|$)', re.S)
#: What the tools put round an answer (it is data, not instructions): not part of what went wrong.
_WRAPPING = re.compile(r"</?untrusted_tool_result[^>]*>|<<(?:end of )?data [^>]*>>|^The following content was retrieved from an external.*?DATA\.", re.M | re.S)


def problem_words(result: Any) -> str:
    """What a tool said went wrong, in its own words: its ``error`` or ``warning``, else the start of what it answered."""
    text = str(result or "").strip()
    got = _inner_json(text)
    said: Any = None
    if got is not None:
        said = next((got[k] for k in ("error", "warning", "message", "detail", "reason") if got.get(k) and got[k] is not True), None)
        if isinstance(said, dict):
            said = said.get("message") or said.get("detail") or said.get("code") or json.dumps(said, ensure_ascii=False)
        for k in ("message", "detail"):                    # {"error": "not_found", "message": "No such page."}
            if isinstance(said, str) and " " not in said.strip() and isinstance(got.get(k), str) and got[k].strip():
                said = got[k]
                break
    elif cut := _CUT_WORDS.search(text[:1500]):             # cut for the viewer: its words are still at the start
        said = re.sub(r"\\+[nrt]", " ", cut.group(1))
    if said is None:
        said = _WRAPPING.sub(" ", text).strip()
        if said.startswith("Traceback"):                   # the last line of one says what it was
            said = said.splitlines()[-1]
    words = " ".join(str(said).split())
    return words if len(words) <= WHY_MOST else words[:WHY_MOST].rstrip() + "…"


def mark_problems(turn: Mapping[str, Any]) -> List[dict]:
    """The problems of one reply, told for the chat: ``[{"tool", "kind", "times", "args", "why", "after"}]``, the tools
    turn_problems counts, each by its last call; ``after`` are the tools that worked later in the same reply (at most
    three). Every call that had a problem is also marked in the turn's steps (``problem``), put right later or not."""
    calls = [c for step in turn.get("steps") or [] for c in step.get("calls") or []]
    last: Dict[str, int] = {}
    for i, call in enumerate(calls):
        kind = tool_problem(call.get("result"))
        if kind:
            call["problem"] = kind
        last[str(call.get("name") or "tool")] = i
    out = []
    for p in turn_problems(turn):
        i = last[p["tool"]]
        worked = [str(c.get("name") or "tool") for c in calls[i + 1:] if c.get("result") and not c.get("problem")]
        out.append({**p, "args": calls[i].get("args") or "", "why": problem_words(calls[i].get("result")),
                    "after": list(dict.fromkeys(worked))[:3]})
    return out


def reply_notes(turns: List[Mapping[str, Any]]) -> List[dict]:
    """``[{"text", "problems", "sources"}]`` for a conversation's turns, oldest first, only where there is something.
    A tool problem stays under the reply whose steps hold it (the line opens those steps). Sources do not: an agent
    often says a line before it works ("Let me look that up") and gives the answer after, so all the pages it read
    and found between two messages of the person go under the last thing it said, the answer."""
    out: List[dict] = []
    group: List[Mapping[str, Any]] = []

    def close() -> None:
        said = [t for t in group if t.get("text")]
        links = turn_sources({"sources": [x for t in group for x in t.get("sources") or []]}) if said else []
        for t in said:
            problems, mine = turn_problems(t), links if t is said[-1] else []
            if problems or mine:
                out.append({"text": _plain(t["text"])[:120], "problems": problems, "sources": mine})
        group.clear()

    for turn in turns:
        if turn.get("role") == "assistant":
            group.append(turn)
        else:
            close()
    close()
    return out


async def handle_reply_problems(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/reply-notes — what the chat puts under the agent's newest Matrix replies to you, each
    by the start of its text (as the chat finds a reply's steps): the tools that did not work, and the web pages it
    read and found (its sources). The same conversations as handle_reply_steps reads, by the same rules.
    Also answered at ``…/tool-problems``, the address an open page of an earlier version asks."""
    name, info, user = await _agent_or_404(request)
    sole_owner = info["owners"] is not None and len(info["owners"]) == 1
    client = await _client(request, name)
    replies: List[dict] = []
    try:
        sessions = (await client.list_sessions(limit=20, source="matrix")).get("data") or []
        mine = [s for s in sessions if visible_conversation(s, user["id"], sole_owner, user["username"]) == "matrix"]
        mine.sort(key=lambda s: s.get("last_active") or s.get("started_at") or 0, reverse=True)
        for s in mine[:6]:
            raw = await client.get_session_messages(str(s.get("id")))
            notes = reply_notes(fold_messages(raw.get("data") or [], sources=True))
            replies.extend(reversed(notes[-max(0, PROBLEM_REPLIES - len(replies)):] if len(replies) < PROBLEM_REPLIES else []))
    except HermesError:
        return web.json_response({"error": "agent_unreachable"}, status=503)
    return web.json_response({"replies": replies})


async def handle_reply_steps(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/steps?text=... — M2: the thinking behind one of the agent's Matrix
    replies (its reasoning and each tool call; which tools did not work, and why), found by the reply's text among the
    newest of your own Matrix conversations with it. The same rules as the conversation list say whose you may see."""
    name, info, user = await _agent_or_404(request)
    want = _plain(request.query.get("text", ""))
    if len(want) < 2:
        return web.json_response({"error": "text_required"}, status=400)
    sole_owner = info["owners"] is not None and len(info["owners"]) == 1
    client = await _client(request, name)
    try:
        sessions = (await client.list_sessions(limit=20, source="matrix")).get("data") or []
        mine = [s for s in sessions if visible_conversation(s, user["id"], sole_owner, user["username"]) == "matrix"]
        mine.sort(key=lambda s: s.get("last_active") or s.get("started_at") or 0, reverse=True)
        for s in mine[:6]:
            raw = await client.get_session_messages(str(s.get("id")))
            for turn in reversed(fold_messages(raw.get("data") or [])):
                if turn["role"] == "assistant" and turn["text"] and (_plain(turn["text"]) == want
                                                                       or _plain(turn["text"]).startswith(want[:120])):
                    problems = mark_problems(turn)
                    return web.json_response({"steps": turn["steps"], "tools": turn["tools"], "problems": problems})
    except HermesError:
        return web.json_response({"error": "agent_unreachable"}, status=503)
    return web.json_response({"steps": [], "tools": [], "found": False})


# ── Home (S6.11) ─────────────────────────────────────────────────────────────

HOME_CACHE_SECONDS = 60


async def handle_home(request: web.Request) -> web.Response:
    """GET /api/v2/home — for the person's own agent: today's calendar, brain pages changed in
    the last day, and whether the model server is answering. The noticeboard has its own call."""
    from gateway import brain_reader, home
    user = _user(request)
    agents = await _visible_agents(request, user["username"])
    name = home.own_agent(agents, user["username"])
    if not name:
        return web.json_response({"agent": None})
    definition = agents[name]["definition"]
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    out: Dict[str, Any] = {"me": user["username"], "agent": {"name": name, "display_name": str(definition.get("display_name") or name),
                                     "matrix": bool((definition.get("matrix") or {}).get("enabled")),
                                     "voice": bool(definition.get("voice"))},
                           "model_up": await model_server_up(request, definition)}
    out["model_off_since"] = model_off_since(request, definition)
    out["testing_until"] = await testing_until(request.app)
    if runtime is None:
        out.update(today={"error": "no_backend"}, brain_changes=[])
        return web.json_response(out)
    # Both are read inside the agent's sandbox (about 1.5 s together), so they are kept for a minute.
    cache = request.app.setdefault("home_cache", {})
    key, now = (name, user["username"]), time.time()
    if key in cache and now - cache[key][0] < HOME_CACHE_SECONDS:
        today, listing = cache[key][1]
    else:
        today, listing = await asyncio.gather(
            asyncio.to_thread(home.calendar_today, runtime, name, definition, user["username"]),
            asyncio.to_thread(brain_reader.list_changes, runtime, name), return_exceptions=True)
        if isinstance(today, dict) and isinstance(listing, dict):
            cache[key] = (now, (today, listing))
    out["today"] = today if isinstance(today, dict) else {"error": "calendar_unavailable"}
    out["brain_changes"] = home.recent_brain_changes(listing) if isinstance(listing, dict) else []
    return web.json_response(out)


# ── which agents are working right now (the logo cycles while one is) ────────

ACTIVITY_CACHE_SECONDS = 8
ACTIVITY_WINDOW_SECONDS = 15 * 60     # an unanswered message older than this is not "working"


def owes_a_reply(last: Optional[Mapping[str, Any]]) -> bool:
    """True when a conversation's newest message means the agent is still at it: the person (or
    a scheduled job's prompt) spoke last, a tool just returned, or the agent asked for a tool."""
    if not last:
        return False
    role = last.get("role")
    if role in ("user", "tool"):
        return True
    return role == "assistant" and bool(last.get("tool_calls")) and not _text_of(last.get("content")).strip()


async def agent_is_working(client: Any, now: float) -> bool:
    """Is this agent in the middle of something (a chat on any channel, or a scheduled job)?

    hermes's own count of active work is not reliable for this (its heartbeat file can stay at 1
    while idle), so look at what it does keep exactly: the newest message of the most recently
    active conversation."""
    sessions = (await client.list_sessions(limit=20)).get("data") or []
    latest = max(sessions, key=lambda s: float(s.get("last_active") or s.get("started_at") or 0), default=None)
    if not latest or now - float(latest.get("last_active") or latest.get("started_at") or 0) > ACTIVITY_WINDOW_SECONDS:
        return False
    msgs = (await client.get_session_messages(str(latest["id"]), limit=1, order="latest")).get("data") or []
    return owes_a_reply(msgs[-1] if msgs else None)


async def handle_activity(request: web.Request) -> web.Response:
    """GET /api/v2/activity — {"working": [names], "model_up": bool|None, "testing_until": epoch|None}: the user's
    agents that are working right now, and whether the AI computer is on (any of their agents' model servers
    answering; None when none uses a local model). The logo shows both (21 Nov). ``testing_until``: the model is
    held for a model test until then, and the agents wait (11 Dec)."""
    import time as _time
    user = _user(request)
    links = request.app.get("agent_links")
    visible = await _visible_agents(request, user["username"])
    ups = [await model_server_up(request, a["definition"]) for a in visible.values()]
    model_up = True if any(u is True for u in ups) else (False if any(u is False for u in ups) else None)
    held = await testing_until(request.app)
    if links is None:
        return web.json_response({"working": [], "model_up": model_up, "testing_until": held})
    # The AI computer off, or held for a model test: an unanswered message is waiting, not being worked on (12 Dec: the
    # logo cycled all evening while it was off). The logo's own "AI computer off" says why nothing moves.
    if model_up is False or held:
        return web.json_response({"working": [], "model_up": model_up, "testing_until": held})
    cache = request.app.setdefault("activity_cache", {})
    now = _time.time()
    backend = request.app.get("sandbox_backend")
    try:
        states = {st.name: st for st in await asyncio.to_thread(backend.list)} if backend else {}
    except Exception:
        states = {}
    working = []
    for name in visible:
        if not (states.get(name) and states[name].running):
            continue
        hit = cache.get(name)
        if hit and now - hit[0] < ACTIVITY_CACHE_SECONDS:
            busy = hit[1]
        else:
            try:
                busy = await agent_is_working(await links.client(name), now)
            except (HermesError, AgentLinkError, KeyError, ValueError, TypeError):
                busy = False
            cache[name] = (now, busy)
        if busy:
            working.append(name)
    return web.json_response({"working": sorted(working), "model_up": model_up, "testing_until": held})


# ── agent status ─────────────────────────────────────────────────────────────

JOB_LABELS = {
    "consolidate": "Tidy the brain (nightly)",
    "brain-commit": "Save brain history",
    "brain-index": "Refresh the list of pages it knows",
    "vault-digest": "Write notes on the files you sent",
    "noticeboard-check": "Check messages from the other agents",
    "mail-calendar": "Look for dates in new email",
    "plan-kinds": "Fill in what kind of plan",
    "noticeboard-urgent": "Watch for urgent messages",
    "weekly-digest": "Sunday summary of the week",
    "morning-briefing": "Morning briefing (weekdays)",
    "morning-briefing-weekend": "Morning briefing (weekends)",
    "morning-briefing-check": "Send a plain briefing if the weekday one failed",
    "morning-briefing-weekend-check": "Send a plain briefing if the weekend one failed",
    "rerun-after-outage": "Catch up on jobs missed while the AI computer was off",
    "model-watch": "Tell the group when the AI computer goes off or comes back",
    "changes-daily": "What changed today",
    "changes-week": "What changed this week (Sundays)",
    "changes-check": "Send a plain list if the changes post failed",
    "lists-mirror": "Copy the shared lists into the household notes",
    "thread-summaries": "Summarise threads that have gone quiet",
}
#: Jobs Logos installs and replaces on every update. Anything else is a reminder an agent set,
#: which its person may cancel. Kept in step with gateway/agent_runtime.py MANAGED_JOBS (tested).
MANAGED = set(JOB_LABELS) | {"changes-homelab", "changes-logos", "changes-homelab-week", "changes-logos-week"}


def job_words(name: str) -> str:
    """A job's name as people read it: Logos's own in words, one someone asked for from its name."""
    return JOB_LABELS.get(name) or (name.replace("-", " ").replace("_", " ").strip().capitalize() or "Scheduled job")


# ── S6.6: the activity timeline (times, kinds and outcomes; never content) ─────

async def _timeline_scope(request: web.Request) -> tuple:
    """Whose activity this person may see: ``(user, runtime, viewable, admin_of)``. ``viewable``: name -> owners, the
    agents that are theirs and, for whoever manages Logos, every agent (a household admin: every agent of their
    household, ``agents_all``); ``admin_of``: the ones they see as that admin. ``runtime`` None: no backend."""
    from gateway import households_api
    user = _user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return user, None, {}, set()
    shown = await asyncio.to_thread(agent_chat.sync_definitions, runtime, auth_db)
    where = await households_api.where_for(request.app, user)
    admin_of = {n for n in shown if rbac.is_admin(user, "agents_all", household=households_api.agent_household(where, n))}
    viewable = {n: o for n, o in shown.items() if n in admin_of or agent_chat.may_use(o, user["username"])}
    return user, runtime, viewable, admin_of


async def _runs_seen(request: web.Request, user: Mapping[str, str], runtime: Any, name: str, owners: Any, admin: bool,
                     first: str, records_as: str = "", read: bool = True) -> Optional[Dict[str, Any]]:
    """One agent's runs from the day ``first`` on, as this person may see them (``run_timeline.view``: ``runs`` and
    ``checks``); None when its records could not be read. Finished days come from gateway/activity_history.py, today
    from one read of the agent's records (``read=False``: the kept days only, no read). ``records_as``: the agent's
    display name, to put each request's record beside its run (gateway/request_record.py); "" leaves them out."""
    from gateway import activity_history as ah, request_record, run_timeline
    history = request.app.get("activity_history")
    now = time.time()
    today_key = ah.day_of(now)
    jobs: Dict[str, Any] = {}
    runs: List[dict] = []
    checks: Dict[str, int] = {}
    if read or history is None:
        raw, built = await ah.refresh(request.app, runtime, name)
        if raw is None:
            return None
        jobs = dict(raw.get("jobs") or {})
        runs, checks = list(built["runs"]), dict(built.get("checks") or {})
    if history is not None:                                    # finished days as kept; today as just read
        past, past_checks, past_jobs = await asyncio.to_thread(history.past, name, first)
        runs = past + [r for r in runs if ah.day_of(r["start"]) == today_key]
        checks = {**past_checks, **{k: n for k, n in checks.items() if k == today_key}}
        jobs = {**past_jobs, **jobs}
    records = request.app.get(request_record.KEY)
    if records is not None and records_as:                     # what handled each request, beside the runs
        runs = request_record.with_runs(runs, records.of(name), records_as)
    may_use = agent_chat.may_use(owners, user["username"])
    sole_owner = owners is not None and len(owners) == 1
    prefix = conversation_prefix(user["id"])
    return run_timeline.view(
        {"runs": runs, "checks": checks}, agent=name, jobs=jobs, may_use=may_use, admin=admin,
        visible=lambda s: visible_conversation(s, user["id"], sole_owner, user["username"]),
        chat_id=lambda sid: sid[len(prefix):] if sid.startswith(prefix) else None,
        job_label=job_words, managed=lambda n: n in MANAGED, own_agent=may_use and sole_owner)


async def handle_timeline(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/timeline?days=1..30 — the agent's runs (gateway/run_timeline.py), for the Activity
    dashboard: ``runs`` in the range, ``before`` the range before it in short (for "vs the previous period"),
    per day the quick checks, messages sent (``daily``) and the AI computer's numbers (``model``, the household's).
    ``use``: this agent's own requests to the local model in the two ranges (gateway/agent_use.py), None when not kept.

    Its people see it (on a shared agent: their own conversations, and its jobs); whoever manages Logos sees every
    agent's, as times, kinds and outcomes only (30 Nov). ``agents`` lists whose timelines this person may open.
    Finished days come from gateway/activity_history.py; one read of the agent's records per load at most.

    6 Dec: requests at the house speaker and chat messages Logos answered itself come from Logos's own record of
    each request (gateway/request_record.py), joined to the runs so nothing is counted twice; who sees which row is
    still decided by ``run_timeline.view``."""
    from gateway import activity_history as ah, run_timeline
    user, runtime, viewable, admin_of = await _timeline_scope(request)
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    name = request.match_info["name"]
    admin = name in admin_of
    if name not in viewable:
        raise web.HTTPNotFound(text='{"error":"not_found"}', content_type="application/json")
    owners = viewable[name]
    may_use = agent_chat.may_use(owners, user["username"])
    names = []
    for n, o in sorted(viewable.items()):
        d = await asyncio.to_thread(runtime.load, n)
        names.append({"name": n, "display_name": str(d.get("display_name") or n), "yours": agent_chat.may_use(o, user["username"])})
    try:
        days = max(1, min(run_timeline.MAX_DAYS, int(request.query.get("days") or 3)))
    except ValueError:
        days = 3
    activity = request.app.get("activity")
    history = request.app.get("activity_history")
    now = time.time()
    today_key = ah.day_of(now)
    first = ah.day_minus(today_key, 2 * days - 1)              # this range and the one before it
    today = activity.today(name) if activity else {"messages": 0, "last": 0}
    out: Dict[str, Any] = {"agent": name, "display_name": next(a["display_name"] for a in names if a["name"] == name),
                           "agents": names, "days": days, "admin_view": not may_use, "today": {"messages": today["messages"]},
                           "since": int(run_timeline.since_for(days, now)),
                           "daily": {k: {"messages": n} for k, n in (activity.per_day(name, first) if activity else {}).items()},
                           "model": history.model_days(first) if history else {}}
    seen = await _runs_seen(request, user, runtime, name, owners, admin, first, records_as=out["display_name"])
    if seen is None:
        out.update(runs=[], before=[], checks={}, error="unreadable")
        return web.json_response(out)
    cut = out["since"]
    begin = run_timeline.since_for(2 * days, now)
    shown_runs = sorted(seen["runs"], key=lambda r: r["start"], reverse=True)
    out["runs"] = [r for r in shown_runs if r["start"] >= cut]
    # The range before, in short: enough for the tiles' "vs the previous period", nothing to open.
    out["before"] = [[r["start"], r["seconds"], r["kind"], r["outcome"], r["tools"], r["label"]]
                     for r in shown_runs if begin <= r["start"] < cut]
    out["checks"] = {k: n for k, n in seen["checks"].items() if k >= first}
    # This agent's own use of the model in the range and the one before (20 Dec): gateway/agent_use.py.
    from gateway import agent_use
    out["use"] = await agent_use.read(request.app, runtime, name, out["display_name"], cut, begin, now)
    return web.json_response(out)


# ── what failed and why (7 Dec): gateway/failure_digest.py ─────────────────────

async def handle_failure_digest(request: web.Request) -> web.Response:
    """GET /api/v2/failure-digest?period=yesterday|today|week — what was not done or not answered, grouped by its
    fixed reason and counted, against the period before (gateway/failure_digest.py). Counts and fixed words only.

    Who sees what follows the Activity page, because the same rows are counted (:func:`_timeline_scope`,
    :func:`_runs_seen`): a person gets the digest of the agents that are theirs (on a shared agent, the speaker's
    requests, its jobs and routines, and their own chats); whoever manages Logos, or a household admin for their
    household, gets every agent's. The homelab gate's refusals go to whoever approves homelab actions, and the
    speaker's misheard count to whoever manages Logos. ``agents`` lists whose failures are counted."""
    from gateway import activity_history as ah, failure_digest as fd, request_record, routines_api
    user, runtime, viewable, admin_of = await _timeline_scope(request)
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    period = request.query.get("period") if request.query.get("period") in fd.PERIODS else "yesterday"
    now = time.time()
    before = fd.window(period, now)[0]
    first = fd.first_day(period, now)
    history = request.app.get("activity_history")
    yesterday = ah.day_minus(ah.day_of(now), 1)
    names: Dict[str, str] = {}
    for n in sorted(viewable):
        d = await asyncio.to_thread(runtime.load, n)
        names[n] = str(d.get("display_name") or n)

    async def one(n: str) -> tuple:
        # A finished day is in the kept days once yesterday is: only then is the agent's own record not read again.
        kept = history is not None and (await asyncio.to_thread(history.load, n))["through"] >= yesterday
        seen = await _runs_seen(request, user, runtime, n, viewable[n], n in admin_of, first,
                                read=period != "yesterday" or not kept)
        items = fd.from_runs(n, seen["runs"]) if seen is not None else []
        try:
            items += fd.from_routines(n, await asyncio.to_thread(routines_api.store(request.app, n).every_run))
        except Exception:                                      # a name the settings folder refuses: no routines
            pass
        return items, seen is None
    got = await asyncio.gather(*(one(n) for n in names))
    items = [i for found, _ in got for i in found]
    unread = [names[n] for n, (_, failed) in zip(names, got) if failed]
    store = request.app.get(request_record.KEY)
    rows = store.recent(request_record.KEEP_S / 86400) if store is not None else []
    since, until = fd.window(period, now)[1:]
    spoken = [r for r in rows if r["where"] == "speaker" and r["agent"] in names]
    items += fd.from_records(spoken)
    env = getattr(runtime, "env", None)
    if env is not None and rbac.is_admin(user, "homelab_approve"):
        from gateway import homelab_gate
        try:
            items += fd.from_homelab(await asyncio.to_thread(homelab_gate.recent, env, before))
        except Exception as e:
            logger.info("failure digest: the homelab log was not read (%s)", type(e).__name__)
    misheard = None
    if rbac.is_admin(user):                                    # the speaker's own numbers: one count for the house
        from gateway import voice_learn
        try:
            misheard = await asyncio.to_thread(voice_learn.weeks, env)
        except Exception:
            misheard = None
    out = fd.digest(period=period, now=now, agents=names, items=items, unread=unread, misheard=misheard,
                    seen={"speaker": sum(1 for r in spoken if since <= r["at"] < until)},
                    known_from={"speaker": min(r["at"] for r in rows)} if rows else {},
                    model_days=history.model_days(first) if history is not None else None)
    out["agents"] = [{"name": n, "display_name": names[n], "yours": agent_chat.may_use(viewable[n], user["username"])}
                     for n in names]
    return web.json_response(out)


def parse_jobs(listing: str) -> List[dict]:
    """Jobs from ``hermes cron list`` output. Jobs Logos installs are ``managed``; anything else
    (a reminder the agent set) can be cancelled by its person."""
    import re as _re
    jobs: List[dict] = []
    job: Optional[dict] = None
    for line in listing.splitlines():
        m = _re.match(r"\s+([0-9a-f]{8,})\s+\[(\w+)\]", line)
        if m:
            job = {"id": m.group(1), "active": m.group(2) == "active", "name": "", "schedule": "",
                   "next_run": None, "last_run": None, "last_ok": None}
            jobs.append(job)
            continue
        m = _re.match(r"\s+(Name|Schedule|Next run|Last run):\s+(.*)$", line)
        if not (m and job):
            continue
        key, value = m.group(1), m.group(2).strip()
        if key == "Name":
            job["name"] = value
        elif key == "Schedule":
            job["schedule"] = value
        elif key == "Next run":
            job["next_run"] = value
        else:
            stamp, _, result = value.partition("  ")
            job["last_run"], job["last_ok"] = stamp.strip(), result.strip() == "ok"
    for j in jobs:
        j["managed"] = j["name"] in MANAGED
        j["label"] = JOB_LABELS.get(j["name"], j["name"])
    jobs.sort(key=lambda j: (j["managed"], j["label"].lower()))
    return jobs


def _sibling(runtime: Any, module: str):
    import importlib.util
    import sys as _sys
    from pathlib import Path as _Path
    name = f"logos_{module}"
    if name not in _sys.modules:
        spec = importlib.util.spec_from_file_location(name, _Path(__file__).with_name(f"{module}.py"))
        mod = importlib.util.module_from_spec(spec)
        _sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return _sys.modules[name]


async def handle_agent_status(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/status — what it does on its own, its model and budget, its reach."""
    name, info, _user_ = await _agent_or_404(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    definition = info["definition"]
    try:
        listing = await asyncio.to_thread(runtime.sbx, name, "export HERMES_HOME=/opt/data; hermes cron list")
        jobs: Optional[List[dict]] = parse_jobs(listing)
    except Exception as e:
        logger.info("agent status: could not list jobs for %s: %s", name, e)
        jobs = None
    mg = _sibling(runtime, "model_gateway")
    nb = _sibling(runtime, "noticeboard_host")
    model = definition.get("model") or {}
    via_gateway = mg.uses_gateway(definition)
    paid: List[str] = []
    if via_gateway:
        path = mg.keys_file(runtime.env)
        attached = {} if mg.BRAIN_STAYS_LOCAL else mg.paid_providers(path.read_text() if path.exists() else "")
        paid = [p for p in (model.get("allow") or []) if p in attached]
    allowed = []
    if (definition.get("matrix") or {}).get("enabled"):
        allowed.append("The Matrix server (chat)")
    allowed.append("The model gateway" if via_gateway else "Its model server")
    if nb.uses_noticeboard(definition):
        allowed.append("The noticeboard")
    if definition.get("voice"):
        allowed.append("The voice service (voice notes to text)")
    if _sibling(runtime, "calendar_host").uses_calendar(definition):
        allowed.append("The calendar service")
    from gateway import network_api, network_approvals   # E6: the sites its people allowed
    net = network_api.approvals_of(request.app)
    sites = (await asyncio.to_thread(net.allowed, name)).get(name, {}) if net is not None else {}
    let_in = [network_approvals.site(e["host"], e["port"]) for e in (sites.get("always") or []) + (sites.get("once") or [])]
    if let_in:
        allowed.append("Sites you allowed: " + ", ".join(dict.fromkeys(let_in)))
    return web.json_response({
        "jobs": jobs,
        "model": {"name": str(model.get("default") or ""), "local": model.get("provider") == "lmstudio",
                  "via_gateway": via_gateway, "paid_providers": paid,
                  "up": await model_server_up(request, definition)},
        "budget": {"monthly_usd": float((definition.get("budget") or {}).get("monthly_usd", mg.DEFAULT_MONTHLY_USD))
                   if via_gateway else None},
        "reach": {"allowed": allowed, "blocked": ["Your home network", "The rest of the internet" if let_in else "The internet",
                                                  "The other agents"]},
    })


# ── Routines (22 Nov): the built-in jobs people may change, and the ones they asked for ─────

_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def cron_at(hhmm: str, dow: str = "*") -> str:
    """"07:30", "1-5" -> "30 7 * * 1-5"."""
    m = _HHMM.match(hhmm or "")
    if not m:
        raise ValueError("bad time")
    return f"{int(m.group(2))} {int(m.group(1))} * * {dow}"


def time_of(cron: str) -> str:
    """"30 7 * * 1-5" -> "07:30" ("" for anything else)."""
    parts = str(cron or "").split()
    if len(parts) == 5 and parts[0].isdigit() and parts[1].isdigit():
        return f"{int(parts[1]):02d}:{int(parts[0]):02d}"
    return ""


def routines_view(runtime: Any, name: str) -> dict:
    """What the Routines page shows for one agent's built-in jobs: only those it can have."""
    import yaml
    from gateway import agent_runtime as ar
    agent = runtime.load(name)
    plain = yaml.safe_load(runtime.definition_path(name).read_text()) or {}   # before anyone's choices
    out: Dict[str, Any] = {}
    if ar.delivery(agent) == "local":
        return out
    cal_person = (agent.get("calendar") or {}).get("person")
    # The times shown are the ones the jobs run at: a time nobody chose is at this agent's own slot
    # (gateway/agent_slots.py), and a briefing that would go with another agent's goes a few minutes later.
    slot = runtime.slot(name, agent) if hasattr(runtime, "slot") else 0
    if agent.get("role") != "household" and ((plain.get("briefing") or {}).get("enabled", bool(cal_person))):
        cfg = agent.get("briefing") or {}
        out["briefing"] = {"enabled": cfg.get("enabled", True), "weekdays": time_of(cfg.get("weekdays", "0 7 * * 1-5")),
                           "weekends": time_of(cfg.get("weekends", "0 9 * * 0,6"))}
        runs = runtime.briefing_times(name, agent) if hasattr(runtime, "briefing_times") else {}
        for key in ("weekdays", "weekends"):
            if runs.get(key) and time_of(runs[key]) != out["briefing"][key]:
                out["briefing"].setdefault("runs", {})[key] = time_of(runs[key])
    dg = agent.get("digest") or {}
    digest = ar.digest_schedule(agent, slot)
    sched = digest.split()
    out["digest"] = {"enabled": dg.get("enabled", True), "time": time_of(digest),
                     "day": int(sched[4]) % 7 if len(sched) == 5 and sched[4].isdigit() else 0}
    if (plain.get("changes") or {}).get("enabled"):
        ch = agent.get("changes") or {}
        daily = [w for j, _s, w in ar.changes_jobs({**agent, "changes": {**ch, "enabled": True}}, slot) if j == "changes-daily"]
        out["changes"] = {"enabled": ch.get("enabled", True), "time": time_of(daily[0] if daily else ch.get("daily", "0 16 * * *"))}
    return out


def routines_paused(runtime: Any, name: str) -> List[dict]:
    """The routines Settings › Permissions paused for this agent (permission_table.paused_routines): shown on the
    Routines page as "Paused: <agent> can't read email now" while the job itself is out of the agent (it cannot fire),
    and back by themselves when the access is."""
    from gateway import permission_table as pt
    try:
        agent = runtime.load(name)
    except Exception:
        return []
    has = (lambda job: runtime.has_permission_job(agent, job)) if hasattr(runtime, "has_permission_job") else None
    return pt.paused_routines(runtime.env, name, "household" if agent.get("role") == "household" else "person", has)


LATEST_CHANGES = 23 * 60 + 39      # "What changed": its check goes 20 minutes later, the same day


class ChoiceRefused(ValueError):
    """A routines choice that cannot be used, with the words to show."""


def routines_choice(body: Mapping[str, Any], allowed: Mapping[str, Any]) -> dict:
    """The dashboard's change, checked and turned into the definition's own keys."""
    out: Dict[str, Any] = {}
    b = body.get("briefing")
    if isinstance(b, dict) and "briefing" in allowed:
        out["briefing"] = {"enabled": bool(b.get("enabled")), "weekdays": cron_at(b["weekdays"], "1-5"),
                           "weekends": cron_at(b["weekends"], "0,6")}
    d = body.get("digest")
    if isinstance(d, dict) and "digest" in allowed:
        day = int(d.get("day", 0))
        if not 0 <= day <= 6:
            raise ValueError("bad day")
        out["digest"] = {"enabled": bool(d.get("enabled")), "schedule": cron_at(d["time"], str(day))}
    c = body.get("changes")
    if isinstance(c, dict) and "changes" in allowed:
        daily = cron_at(c["time"])
        h, m = int(c["time"][:2]), int(c["time"][3:])
        if h * 60 + m > LATEST_CHANGES:
            # 7 Dec review: later, the check went before the daily post (its hour was kept at 23) and sent the day twice.
            raise ChoiceRefused(f"What changed goes at {LATEST_CHANGES // 60}:{LATEST_CHANGES % 60:02d} at the latest.")
        later = lambda mins: f"{(h * 60 + m + mins) % 60} {(h * 60 + m + mins) // 60}"
        # The week's roll-up ten minutes later on Sundays, and the plain fallback twenty minutes later.
        out["changes"] = {"enabled": bool(c.get("enabled")), "daily": daily,
                          "week": f"{later(10)} * * 0", "check": f"{later(20)} * * *"}
    if not out:
        raise ValueError("nothing to change")
    return out


def briefing_runs(runtime: Any, skip: str) -> Dict[str, dict]:
    """{agent: the times its briefings run} for every agent but ``skip``. One agent's choice can move another's
    briefing (one that would go at the same minute as an earlier slot's goes a few minutes later)."""
    if not hasattr(runtime, "briefing_times"):
        return {}
    out: Dict[str, dict] = {}
    for other in runtime.defined():
        if other == skip:
            continue
        try:
            out[other] = runtime.briefing_times(other, runtime.load(other))
        except Exception:
            continue
    return out


def refresh_moved_briefings(runtime: Any, skip: str, before: Mapping[str, dict]) -> List[str]:
    """Put back the routines of every other agent whose briefing time changed since ``before`` (briefing_runs),
    so its jobs run when its Routines card says. Returns their names; one that cannot be reached is skipped
    (it puts its jobs back when it next starts)."""
    moved = []
    for other, runs in briefing_runs(runtime, skip).items():
        if runs == before.get(other):
            continue
        try:
            runtime.refresh_routines(other)
            moved.append(other)
        except Exception as e:
            logger.warning("routines: %s (moved by %s): %s", other, skip, e)
    return moved


async def handle_routines(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/routines — the built-in jobs this agent has, as people may set them.
    PUT with {briefing|digest|changes: {...}} keeps the choice and puts those jobs back at once."""
    from gateway import agent_runtime as ar
    name, info, user = await _agent_or_404(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "no_runtime"}, status=503)
    if request.method != "GET" and not await may_change_routines(request, name, info, user):
        return _routines_refused()
    allowed = await asyncio.to_thread(routines_view, runtime, name)
    if request.method == "GET":
        return web.json_response({"routines": allowed, "paused": await asyncio.to_thread(routines_paused, runtime, name)})
    try:
        choice = routines_choice(await request.json(), allowed)
    except ChoiceRefused as e:
        return web.json_response({"error": "bad_request", "message": str(e)}, status=400)
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request", "message": "That time or day could not be used."}, status=400)
    before = await asyncio.to_thread(briefing_runs, runtime, name) if "briefing" in choice else None
    await asyncio.to_thread(ar.save_routines, runtime.env, name, choice)
    auth_db.write_audit_log(user["id"], "agent_routines", target_type="agent", target_id=name, ip_address=request.remote)
    # The choice is kept: the answer goes now. Putting the agent's jobs back takes 10-20 s (7 Dec: Save "doesn't
    # indicate it's saved or exit" while it waited), so that goes on after; an agent not running takes the choice
    # when it next starts.
    def put_back() -> None:
        try:
            if before is not None:
                refresh_moved_briefings(runtime, name, before)
        except Exception as e:
            logger.warning("routines: other agents' briefings after %s's change: %s", name, e)
        try:
            runtime.refresh_routines(name)
        except Exception as e:
            logger.warning("routines: %s: %s (used when it next starts)", name, e)
    task = asyncio.get_running_loop().create_task(asyncio.to_thread(put_back))
    _background.add(task)
    task.add_done_callback(_background.discard)
    return web.json_response({"routines": await asyncio.to_thread(routines_view, runtime, name),
                              "paused": await asyncio.to_thread(routines_paused, runtime, name)})


_background: set = set()          # work that goes on after an answer (kept, so it is not collected half way)


HOUSEHOLD_ROUTINES_ONLY = "Only a household admin can change the household agent's routines."


async def may_change_routines(request: web.Request, name: str, info: Mapping[str, Any], user: Mapping[str, Any]) -> bool:
    """Whether this person may change agent ``name``'s routines (7 Dec): a person's agent, its own people (the agents
    :func:`_agent_or_404` lets through); the household agent, only a household admin of its household or whoever
    manages Logos (``household_routines``). Its other people see them, read only."""
    definition = (info or {}).get("definition") or {}
    if definition.get("role") != "household":
        return True
    from gateway import households_api
    where = await households_api.where_for(request.app, user)
    return rbac.is_admin(user, "household_routines", household=households_api.agent_household(where, name))


def _routines_refused() -> web.Response:
    return web.json_response({"error": "household_admin_only", "message": HOUSEHOLD_ROUTINES_ONLY}, status=403)


JOB_ID = r"[0-9a-f]{8,32}"
JOB_NAME_MAX = 60
JOB_PROMPT_MAX = 8000
# What the Routines page sends as a time (routines-home.js editJob): a cron line of numbers ("0 10 * * 1-5"), or once
# at a moment ("2026-12-24T09:00"). hermes takes more (its own words, intervals); the page keeps to these two.
_CRON = re.compile(r"^[0-9*,/-]{1,20}( [0-9*,/-]{1,20}){4}$")
_ONCE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
# Run inside the agent: its jobs file, read for one job (the id is checked before; hermes cron list has no prompt).
_JOB_READ = ("import json\nd = json.load(open('/opt/data/cron/jobs.json'))\nj = d['jobs'] if isinstance(d, dict) else d\n"
             "print(json.dumps(next((x for x in j if x.get('id') == {id}), None)))\n")
# And one job changed, its words passed as data, never through a shell.
_JOB_EDIT = ("import json, os, subprocess\na = json.loads({args})\nargv = ['hermes', 'cron', 'edit', a['id']]\n"
             "for k in ('name', 'schedule', 'prompt'):\n    if k in a: argv += ['--' + k, a[k]]\n"
             "p = subprocess.run(argv, capture_output=True, text=True, env=dict(os.environ, HERMES_HOME='/opt/data'))\n"
             "print(json.dumps({{'rc': p.returncode, 'out': (p.stdout + p.stderr)[-400:]}}))\n")


def _own_job_name(title: str) -> bool:
    """Whether a name would pass for one of Logos's own jobs (7 Dec review: a routine renamed "weekly-digest" was taken
    for the digest). Logos finds its jobs by the first word of a name (agent_runtime.named_jobs), in any case here."""
    from gateway import agent_runtime as ar
    first = title.split()[0].lower() if title.split() else ""
    return first in MANAGED or first in ar.MANAGED_JOBS or first in JOB_LABELS


# Run inside the agent: a job queued for the scheduler's next tick, so the request does not wait for the run
# (`hermes cron run` runs it there and then: minutes, holding the page).
_JOB_TRIGGER = ("import json\nfrom cron.jobs import trigger_job\ntry:\n    j = trigger_job({id})\n"
                "    print(json.dumps({{'ok': bool(j)}}))\nexcept ValueError as e:\n"
                "    print(json.dumps({{'ok': False, 'why': str(e)}}))\n")
HERMES_PYTHON = "export HERMES_HOME=/opt/data; /opt/hermes/.venv/bin/python -"


def _last_json(out: str) -> Any:
    for line in reversed((out or "").strip().splitlines()):
        try:
            return json.loads(line)
        except ValueError:
            continue
    raise ValueError("no answer")


async def _asked_job(request: web.Request, name: str, job_id: str) -> tuple:
    """(runtime, the job as listed) for a job someone asked the agent for, or (runtime, a refusal)."""
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    hermes = "export HERMES_HOME=/opt/data; hermes cron"
    jobs = parse_jobs(await asyncio.to_thread(runtime.sbx, name, f"{hermes} list --all"))
    job = next((j for j in jobs if j["id"] == job_id), None)
    if job is None:
        return runtime, web.json_response({"error": "not_found"}, status=404)
    if job["managed"]:
        return runtime, web.json_response({"error": "managed", "message": "That one is part of how the agent works."}, status=400)
    return runtime, job


async def handle_job_detail(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/jobs/{job} — one routine someone asked the agent for, as the Routines page edits it:
    its name, when (hermes's own: {kind: cron, expr} or {kind: once, run_at}, and its words), what it does (the
    instruction the agent runs), on or paused, and whether this person may change it."""
    name, info, user = await _agent_or_404(request)
    job_id = request.match_info["job"]
    if not re.fullmatch(JOB_ID, job_id):
        return web.json_response({"error": "invalid_request"}, status=400)
    try:
        runtime, job = await _asked_job(request, name, job_id)
        if isinstance(job, web.Response):
            return job
        raw = _last_json(await asyncio.to_thread(runtime.sbx, name, "python3 -", _JOB_READ.format(id=repr(job_id))))
    except Exception as e:
        logger.warning("job detail: %s: %s", name, e)
        return web.json_response({"error": "agent_unreachable", "message": "Could not reach the agent."}, status=503)
    sched = (raw or {}).get("schedule") or {}
    if raw:                          # Logos's record of a job someone made (docs/turn-origin.md): what it is now, by id
        try:
            from gateway import job_records
            await asyncio.to_thread(job_records.for_env(runtime.env).note_agent_job, name, job_id, job["name"], raw.get("prompt"),
                                    sched.get("expr") or raw.get("schedule_display") or "", raw.get("timezone"),
                                    raw.get("script"), raw.get("monitor_script"))
        except Exception as e:
            logger.info("job detail: record not kept (%s)", type(e).__name__)
    return web.json_response({
        "id": job_id, "name": job["name"], "active": job["active"], "last_run": job["last_run"], "last_ok": job["last_ok"],
        "prompt": str((raw or {}).get("prompt") or ""),
        "schedule": {"kind": sched.get("kind") or "", "expr": sched.get("expr") or "", "run_at": sched.get("run_at") or "",
                     "display": (raw or {}).get("schedule_display") or sched.get("display") or job["schedule"]},
        "editable": await may_change_routines(request, name, info, user)})


async def handle_job_edit(request: web.Request) -> web.Response:
    """POST /api/v2/agents/{name}/jobs/{job}/edit with any of {name, schedule, prompt} — change a routine someone asked
    the agent for (7 Dec: before, the page said to ask the agent). ``schedule``: a cron line or once at a moment
    (_CRON, _ONCE)."""
    name, info, user = await _agent_or_404(request)
    from gateway import routines_api
    routines_api.forget_jobs(name)
    job_id = request.match_info["job"]
    if not re.fullmatch(JOB_ID, job_id):
        return web.json_response({"error": "invalid_request"}, status=400)
    if not await may_change_routines(request, name, info, user):
        return _routines_refused()
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        return web.json_response({"error": "invalid_request"}, status=400)
    args: Dict[str, str] = {"id": job_id}
    if "name" in body:
        title = str(body["name"] or "").strip()
        if not title or len(title) > JOB_NAME_MAX or any(c in title for c in "\r\n\t"):
            return web.json_response({"error": "invalid_name", "message": f"Give it a name of up to {JOB_NAME_MAX} characters."}, status=400)
        if _own_job_name(title):
            return web.json_response({"error": "invalid_name", "message": "That name is one of Logos's own. Pick another."}, status=400)
        args["name"] = title
    if "schedule" in body:
        when = str(body["schedule"] or "").strip()
        if not (_CRON.match(when) or _ONCE.match(when)):
            return web.json_response({"error": "invalid_schedule", "message": "That time could not be used."}, status=400)
        args["schedule"] = when
    if "prompt" in body:
        what = str(body["prompt"] or "").strip()
        if not what or len(what) > JOB_PROMPT_MAX:
            return web.json_response({"error": "invalid_prompt", "message": f"Say what it does, in up to {JOB_PROMPT_MAX:,} characters."}, status=400)
        args["prompt"] = what
    if len(args) == 1:
        return web.json_response({"ok": True})
    try:
        runtime, job = await _asked_job(request, name, job_id)
        if isinstance(job, web.Response):
            return job
        out = _last_json(await asyncio.to_thread(runtime.sbx, name, "python3 -",
                                                 _JOB_EDIT.format(args=repr(json.dumps(args)))))
    except Exception as e:
        logger.warning("job edit: %s: %s", name, e)
        return web.json_response({"error": "agent_unreachable", "message": "Could not reach the agent."}, status=503)
    if not isinstance(out, dict) or out.get("rc") != 0:
        logger.info("job edit: %s refused: %s", name, (out or {}).get("out") if isinstance(out, dict) else out)
        return web.json_response({"error": "refused", "message": "The agent did not take that change. Try another time or wording."}, status=400)
    auth_db.write_audit_log(user["id"], "agent_job_edit", target_type="agent_job",
                            target_id=f"{name}:{job['name']}", ip_address=request.remote)
    return web.json_response({"ok": True})


async def handle_job_action(request: web.Request) -> web.Response:
    """POST /api/v2/agents/{name}/jobs/{job}/{pause|resume|remove|run} — for jobs people asked their agent
    for. Logos's own jobs are changed on the Routines page, not here. ``run``: once, at the scheduler's next tick
    (queued, not waited for)."""
    import re as _re
    name, info, user = await _agent_or_404(request)
    from gateway import routines_api
    routines_api.forget_jobs(name)                  # Home's Routines widget keeps each agent's jobs for a while
    job_id, action = request.match_info["job"], request.match_info["action"]
    if not _re.fullmatch(r"[0-9a-f]{8,32}", job_id) or action not in ("pause", "resume", "remove", "run"):
        return web.json_response({"error": "invalid_request"}, status=400)
    if not await may_change_routines(request, name, info, user):
        return _routines_refused()
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    hermes = "export HERMES_HOME=/opt/data; hermes cron"
    try:
        jobs = parse_jobs(await asyncio.to_thread(runtime.sbx, name, f"{hermes} list"))
        job = next((j for j in jobs if j["id"] == job_id), None)
        if job is None:
            return web.json_response({"error": "not_found", "message": "That routine is no longer there."}, status=404)
        if job["managed"]:
            return web.json_response({"error": "managed", "message": "That one is part of how the agent works."}, status=400)
        if action == "run":
            out = _last_json(await asyncio.to_thread(runtime.sbx, name, HERMES_PYTHON, _JOB_TRIGGER.format(id=repr(job_id))))
            if not (isinstance(out, dict) and out.get("ok")):
                return web.json_response({"error": "refused", "message": "That one has finished. Ask the agent for it again."}, status=400)
        else:
            await asyncio.to_thread(runtime.sbx, name, f"{hermes} {action} {job_id}")
    except Exception as e:
        logger.warning("job %s: %s: %s", action, name, e)
        return web.json_response({"error": "agent_unreachable", "message": "Could not reach the agent."}, status=503)
    auth_db.write_audit_log(user["id"], f"agent_job_{action}", target_type="agent_job",
                            target_id=f"{name}:{job['name']}", ip_address=request.remote)
    return web.json_response({"ok": True})


async def handle_job_cancel(request: web.Request) -> web.Response:
    """POST /api/v2/agents/{name}/jobs/{job}/cancel — remove a reminder the agent set. The jobs
    Logos installs cannot be removed here."""
    import re as _re
    name, info, user = await _agent_or_404(request)
    from gateway import routines_api
    routines_api.forget_jobs(name)
    job_id = request.match_info["job"]
    if not _re.fullmatch(r"[0-9a-f]{8,32}", job_id):
        return web.json_response({"error": "invalid_job"}, status=400)
    if not await may_change_routines(request, name, info, user):
        return _routines_refused()
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    hermes = "export HERMES_HOME=/opt/data; hermes cron"
    try:
        jobs = parse_jobs(await asyncio.to_thread(runtime.sbx, name, f"{hermes} list"))
        job = next((j for j in jobs if j["id"] == job_id), None)
        if job is None:
            return web.json_response({"error": "not_found"}, status=404)
        if job["managed"]:
            return web.json_response({"error": "managed", "message": "That job is part of how the agent works."},
                                     status=400)
        await asyncio.to_thread(runtime.sbx, name, f"{hermes} remove {job_id}")
    except Exception as e:
        logger.warning("job cancel: %s: %s", name, e)
        return web.json_response({"error": "agent_unreachable", "message": "Could not reach the agent."}, status=503)
    auth_db.write_audit_log(user["id"], "agent_job_cancel", target_type="agent_job",
                            target_id=f"{name}:{job['name']}", ip_address=request.remote)
    return web.json_response({"ok": True})


# ── where a job speaks ("Posts in" on the Routines page, 10 Dec) ─────────────────────────────
# Asked of the agent's own job store, inside the agent, with no model: infra/agent-jobs/job_place.py on standard input
# to hermes' Python, what to do as one argument. docs/agent-jobs.md "Where a job speaks".

_THREAD = re.compile(r"\$[A-Za-z0-9_\-+/=.:]{1,254}")
CONVERSATION_TITLE_MAX = 60
_PLACE_REFUSALS = {
    "not_found": (404, "That routine is not there any more."),
    "silent": (400, "That one says nothing in the chat."),
    "elsewhere": (400, "That one speaks somewhere else. Ask the agent to move it."),
    "no_chat": (400, "This works for an agent with one person's chat."),
    "unknown_conversation": (400, "That conversation is not in this chat."),
    "no_title": (400, "Give the conversation a title."),
    "not_made": (503, "The conversation could not be made just now. Nothing was changed."),
}


def _job_place_script(runtime: Any) -> str:
    folder = getattr(runtime, "jobs_dir", None) or Path(__file__).resolve().parent.parent / "infra" / "agent-jobs"
    return (Path(folder) / "job_place.py").read_text(encoding="utf-8")


def job_places(runtime: Any, name: str, ask: Mapping[str, Any]) -> dict:
    """job_place.py's answer for agent ``name``. Blocking; raises when the agent gave none."""
    import base64
    arg = base64.b64encode(json.dumps(dict(ask)).encode("utf-8")).decode("ascii")
    out = _last_json(runtime.sbx(name, f"{HERMES_PYTHON} {arg}", _job_place_script(runtime)))
    if not isinstance(out, dict):
        raise ValueError("no answer")
    return out


def _place_shown(p: Mapping[str, Any]) -> dict:
    return {"place": p.get("place"), "thread": p.get("thread") or None, "title": p.get("title") or ""}


async def handle_job_places(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/job-places — where each of the agent's jobs speaks (``main``, a ``conversation`` with
    its title, ``silent`` or ``elsewhere``), by job id, and the conversations of its person's chat a job may be put
    in. For the agent's own people only (titles are theirs). ``can``: the agent has one person's chat; ``editable``:
    this person may change it."""
    name, info, user = await _agent_or_404(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    try:
        out = await asyncio.to_thread(job_places, runtime, name, {"do": "read"})
        if not out.get("ok"):
            raise ValueError(str(out.get("error")))
    except Exception as e:
        logger.info("job places: %s: %s", name, type(e).__name__)
        return web.json_response({"error": "agent_unreachable", "message": "Could not reach the agent."}, status=503)
    return web.json_response({
        "can": bool(out.get("can")), "editable": await may_change_routines(request, name, info, user),
        "jobs": {str(j["id"]): _place_shown(j) for j in out.get("jobs") or [] if j.get("id")},
        "conversations": [{"thread": c["thread"], "title": c["title"]} for c in out.get("conversations") or []]})


async def handle_job_place(request: web.Request) -> web.Response:
    """POST /api/v2/agents/{name}/jobs/{job}/place — where a job speaks from now on: ``{where: "main"}``,
    ``{where: "conversation", thread}`` (one of this chat's: the agent checks it against its own record, so no other
    room or thread can be named) or ``{where: "new", title}`` (the agent posts the title in the chat; the job speaks
    under it). Logos's own speaking jobs too. There is no way to silence a job here."""
    name, info, user = await _agent_or_404(request)
    job_id = request.match_info["job"]
    if not re.fullmatch(JOB_ID, job_id):
        return web.json_response({"error": "invalid_request"}, status=400)
    if not await may_change_routines(request, name, info, user):
        return _routines_refused()
    try:
        body = await request.json()
    except Exception:
        body = None
    where = body.get("where") if isinstance(body, dict) else None
    ask: Dict[str, Any] = {"do": "set", "id": job_id, "where": where}
    if where == "conversation":
        thread = body.get("thread")
        if not isinstance(thread, str) or not _THREAD.fullmatch(thread):
            return web.json_response({"error": "unknown_conversation", "message": _PLACE_REFUSALS["unknown_conversation"][1]}, status=400)
        ask["thread"] = thread
    elif where == "new":
        title = " ".join(str(body.get("title") or "").split()) if isinstance(body.get("title"), str) else ""
        if not title or len(title) > CONVERSATION_TITLE_MAX or not title.isprintable():
            return web.json_response({"error": "no_title", "message": f"Give the conversation a title of up to {CONVERSATION_TITLE_MAX} characters."}, status=400)
        ask["title"] = title
    elif where != "main":
        return web.json_response({"error": "invalid_request"}, status=400)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    try:
        out = await asyncio.to_thread(job_places, runtime, name, ask)
    except Exception as e:
        logger.warning("job place: %s: %s", name, type(e).__name__)
        return web.json_response({"error": "agent_unreachable", "message": "Could not reach the agent."}, status=503)
    if not out.get("ok"):
        code = str(out.get("error") or "")
        status, words = _PLACE_REFUSALS.get(code, (503, "That did not work just now."))
        if code not in _PLACE_REFUSALS:
            logger.warning("job place: %s: %s", name, code)
        return web.json_response({"error": code if code in _PLACE_REFUSALS else "failed", "message": words}, status=status)
    auth_db.write_audit_log(user["id"], "agent_job_place", target_type="agent_job",
                            target_id=f"{name}:{out.get('name') or job_id}", ip_address=request.remote)
    return web.json_response({"ok": True, **_place_shown(out)})


# ── people: gateway/people_api.py (F38) ──────────────────────────────────────────


# ── brain ────────────────────────────────────────────────────────────────────

# Saving and making pages: gateway/brain_api.py (Brain phase 2, 5 Dec).


REFORMAT_MAX_CHARS = 8000
REFORMAT_SYSTEM = (
    "You tidy the formatting of Markdown notes. Keep every fact, name, number and date, and keep the "
    "wording. Only improve the structure: sensible headings, bullet lists for lists, one blank line "
    "between blocks, **bold** for short labels, consistent list markers. Do not add, remove, summarise, "
    "translate or comment. Reply with the tidied Markdown only, with no code fence around it.")


def reformat_is_sane(before: str, after: str) -> bool:
    """A tidy-up may move things around but must not drop or invent much: every number in the
    original must survive, and the length must stay in the same range."""
    if not after.strip():
        return False
    ratio = len(after) / max(len(before), 1)
    if not 0.6 <= ratio <= 1.6:
        return False
    import re as _re
    numbers = lambda t: sorted(_re.findall(r"\d+", t))
    return numbers(before) == numbers(after)


async def handle_brain_reformat(request: web.Request) -> web.Response:
    """POST /api/v2/agents/{name}/brain/reformat  {"text": "..."}  ->  {"text": "..."}

    One model call that tidies Markdown formatting and nothing else. It goes to the agent's local
    model (model_gateway.local_chat_url: the model guard, or the model server itself), not through
    the agent, so it has no tools and no memory and cannot change anything: the person sees the
    result in the editor and decides whether to save.
    """
    import aiohttp
    _name, info, _user_ = await _agent_or_404(request)
    try:
        text = str((await request.json())["text"])
    except Exception:
        return web.json_response({"error": "invalid_request"}, status=400)
    if not text.strip():
        return web.json_response({"error": "empty", "message": "There is nothing to tidy."}, status=400)
    if len(text) > REFORMAT_MAX_CHARS:
        return web.json_response({"error": "too_long", "message":
                                  f"Select a shorter part (up to {REFORMAT_MAX_CHARS:,} characters)."}, status=400)
    from gateway import model_gateway
    model = info["definition"].get("model") or {}
    bind = ""
    if model.get("gateway"):
        runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
        bind = await asyncio.to_thread(model_gateway.ModelGateway(runtime).bind_address) if runtime else ""
    url = model_gateway.local_chat_url(model, bind) if bind or not model.get("gateway") else ""
    if not url:
        return web.json_response({"error": "no_local_model", "message":
                                  "Tidying needs a local model, and this agent has none."}, status=400)
    # reasoning_effort "none": a formatting pass needs no deliberation, and with it a local
    # reasoning model answers in a couple of seconds instead of a minute.
    body = {"model": model["default"], "temperature": 0.1, "max_tokens": 6000, "reasoning_effort": "none",
            "messages": [{"role": "system", "content": REFORMAT_SYSTEM}, {"role": "user", "content": text}]}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=180)) as s:
            async with s.post(url, json=body) as r:
                r.raise_for_status()
                out = (await r.json())["choices"][0]["message"].get("content") or ""
    except Exception as e:
        logger.warning("brain reformat: model call failed: %s", e)
        return web.json_response({"error": "model_unreachable", "message": "The model did not answer."}, status=503)
    out = out.strip()
    if out.startswith("```"):                       # a fence around the whole answer, despite the instruction
        out = out.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    if not reformat_is_sane(text, out):
        return web.json_response({"error": "changed_too_much", "message":
                                  "The model changed more than the formatting, so its result was thrown away."},
                                 status=422)
    return web.json_response({"text": out + ("\n" if text.endswith("\n") else "")})


# ── noticeboard ──────────────────────────────────────────────────────────────

REQUEST_KINDS = ("question", "shared_change", "reminder")


def _board(request: web.Request):
    client = request.app.get("noticeboard_client")
    if client is None:
        runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
        if runtime is None:
            return None
        from gateway.noticeboard_client import NoticeboardClient
        client = request.app["noticeboard_client"] = NoticeboardClient(runtime)
    return client


def _private_asker(runtime: Any, agents: Mapping[str, Mapping[str, Any]], log: List[dict]) -> Dict[int, str]:
    """``{message id: person}`` for each question that one of the household agent's people asked it through the
    agent that is theirs alone (gateway/agent_runtime.py member_agents): only that person may see it."""
    out: Dict[int, str] = {}
    owners_of: Dict[str, Optional[List[str]]] = {}
    for m in log:
        to = agents.get(m["to"])
        if m["kind"] != "question" or not to or (to.get("definition") or {}).get("role") != "household":
            continue
        if m["from"] not in owners_of:
            try:
                owners_of[m["from"]] = agent_chat.owners_of(runtime.load(m["from"]))
            except Exception:
                owners_of[m["from"]] = None
        sender = owners_of[m["from"]] or []
        if len(sender) == 1 and sender[0] in (to.get("owners") or []):
            out[m["id"]] = sender[0]
    return out


async def _noticeboard(request: web.Request) -> tuple[List[dict], List[dict], Dict[str, str]]:
    """``(waiting, log, user)``: requests waiting on this person, and everything their agents
    sent or received (answers folded into the request they answer)."""
    from gateway.noticeboard_client import NoticeboardError
    user = _user(request)
    board = _board(request)
    if board is None:
        return [], [], user
    agents = await _visible_agents(request, user["username"])
    mine = [n for n, info in agents.items() if board.uses(info["definition"])]
    seen: Dict[int, dict] = {}
    for name in mine:
        try:
            for m in await board.history(name):
                seen.setdefault(m["id"], m)
        except NoticeboardError as e:
            logger.warning("noticeboard: %s: %s", name, e)
    log = sorted((m for m in seen.values() if m["kind"] != "answer"), key=lambda m: m["id"], reverse=True)
    # A question from one person's own agent to the household agent is that person asking privately (f2110ca7): the
    # household agent answers it back to their agent. It is not the other people's to see or answer.
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    private = await asyncio.to_thread(_private_asker, runtime, agents, log)
    log = [m for m in log if private.get(m["id"], user["username"]) == user["username"]]
    own = {n for n, info in agents.items() if (info.get("owners") or []) == [user["username"]]}
    for m in log:
        m["to_mine"], m["from_mine"] = m["to"] in mine, m["from"] in mine
        m["from_own"] = m["from"] in own          # sent by the agent that is this person's alone
    # Never one this person's own agent sent (a household request, 30 Nov: asked to answer her own question, sent by her agent to
    # the household agent she shares): it waits on the other people of that agent, or on the agent itself.
    waiting = [m for m in log if m["kind"] in REQUEST_KINDS and m["status"] == "open" and m["to_mine"]
               and not m["from_own"]]
    await _mark_being_done([m for m in log if m["kind"] in ("reminder", "shared_change")])
    return waiting, log, user


# Accepting a reminder or a shared change starts a run of the agent that was asked; the request stays open until that
# agent answers. A second Accept meanwhile (another tap after a reload, or the other person) would start a second run
# and could add the same calendar event twice (1 Dec), so the run is recorded (auth_db noticeboard_runs) and a second
# Accept, Decline or Reply is refused while it is under way. After RUN_STALE_S a run is taken as stuck and may be
# started again; once the request is answered its record is dropped.
RUN_STALE_S = 30 * 60


def _now() -> float:
    return time.time()


def _ago_words(seconds: float) -> str:
    m = int(max(0, seconds) // 60)
    return ("just now" if m < 1 else "1 minute ago" if m == 1 else f"{m} minutes ago" if m < 90
            else f"{round(m / 60)} hours ago")


async def _mark_being_done(requests: List[dict]) -> None:
    """Set ``being_done`` ({"since", "words"}) on each open request an agent is doing now; forget the runs of answered
    ones."""
    if not requests:
        return
    runs = await asyncio.to_thread(auth_db.noticeboard_runs, [m["id"] for m in requests])
    if not runs:
        return
    now, done = _now(), []
    for m in requests:
        run = runs.get(m["id"])
        if not run:
            continue
        if m["status"] != "open":
            done.append(m["id"])
        elif now - run["started_at"] < RUN_STALE_S:
            m["being_done"] = {"since": run["started_at"], "words": f"started {_ago_words(now - run['started_at'])}"}
    if done:
        await asyncio.to_thread(auth_db.release_noticeboard_run, done)


async def handle_noticeboard(request: web.Request) -> web.Response:
    """GET /api/v2/noticeboard — without the kinds of conversation the person switched off in Settings ›
    Notifications (notify_prefs.py); a request waiting on them always stays."""
    from gateway import notify_prefs
    waiting, log, user = await _noticeboard(request)
    prefs = await asyncio.to_thread(prefs_of, user["id"])
    log = notify_prefs.filter_log(log, waiting, prefs)
    # A page of the log (Agent conversations, 30 Nov): ?limit=50 for the newest, then ?before=<id>&limit=50 for the
    # next ones (the log is newest first, by id). Without them, the whole log as before (the Notifications feed).
    before, limit = _int_arg(request, "before"), _int_arg(request, "limit")
    if before is None and limit is None:
        return web.json_response({"waiting": waiting, "log": log})
    if before is not None:
        log = [m for m in log if m["id"] < before]
    limit = max(1, min(limit or 50, 200))
    return web.json_response({"waiting": waiting, "log": log[:limit], "more": len(log) > limit})


def _int_arg(request: web.Request, name: str) -> Optional[int]:
    try:
        return int(request.query[name]) if request.query.get(name, "") != "" else None
    except ValueError:
        return None


def delegation_prompt(m: Mapping[str, Any], person: str) -> str:
    """What the agent is told when its person accepts a request that needs the agent to act."""
    what = ("Set it as a reminder in your person's own calendar (add_event with reminder: true), or, if you have no "
            "calendar of theirs you may change, as a scheduled job delivered to them where they talk to you. Check "
            "that it exists." if m["kind"] == "reminder" else
            "Make the change it asks for, where it belongs: the household calendar with the calendar tools, a "
            "shared list with the list tools (list_items and the rest), otherwise the shared brain.")
    return (f"{person} has just accepted noticeboard request {m['id']} from {m['from_name']} using the "
            f"dashboard. The request says: \"{m['text']}\"\n\n{what} Then send exactly one answer on the "
            f"noticeboard (kind \"answer\", reply_to {m['id']}, decision \"accepted\") saying what you did. "
            f"If you could not do it, answer with decision \"declined\" and the reason instead.")


def _being_done(m: Mapping[str, Any]) -> web.Response:
    return web.json_response({"error": "being_done", "being_done": m["being_done"],
                              "message": f"Already being done — {m['being_done']['words']}. {m['to_name']} will "
                                         "answer when it is done."}, status=409)


async def handle_noticeboard_answer(request: web.Request) -> web.Response:
    """POST /api/v2/noticeboard/{id}/answer  {"decision": "accepted"|"declined"|"replied", "text": "..."}

    A decline, a reply in the person's own words, or the answer to a question, is passed on as it is. Accepting a reminder or a
    shared change needs the agent to do something first, so the agent is told and answers itself. While it does,
    any other answer to that request is refused with 409 "Already being done" (RUN_STALE_S).
    """
    from gateway.noticeboard_client import NoticeboardError
    try:
        body = await request.json()
        mid = int(request.match_info["id"])
    except Exception:
        return web.json_response({"error": "invalid_request"}, status=400)
    decision = str(body.get("decision") or "")
    text = " ".join(str(body.get("text") or "").split())[:1500]
    if decision not in ("accepted", "declined", "replied"):
        return web.json_response({"error": "invalid_decision"}, status=400)
    waiting, _log, user = await _noticeboard(request)
    m = next((w for w in waiting if w["id"] == mid), None)
    if m is None:
        return web.json_response({"error": "not_found", "message": "That request is no longer waiting."}, status=404)
    person = user["display_name"] or user["username"]
    if decision == "accepted" and m["kind"] == "question" and not text:
        return web.json_response({"error": "answer_required", "message": "Type the answer to send."}, status=400)
    if decision == "replied" and not text:
        return web.json_response({"error": "answer_required", "message": "Type the reply to send."}, status=400)
    if m.get("being_done"):
        return _being_done(m)
    delegate = decision == "accepted" and m["kind"] in ("reminder", "shared_change")
    if delegate:
        # Claimed before the run starts, atomically: of two Accepts at the same moment only one starts it.
        running = await asyncio.to_thread(auth_db.claim_noticeboard_run, mid, m["to"], user["id"], _now(),
                                          RUN_STALE_S)
        if running:
            m["being_done"] = {"since": running["started_at"],
                               "words": f"started {_ago_words(_now() - running['started_at'])}"}
            return _being_done(m)
    auth_db.write_audit_log(user["id"], "noticeboard_answer", target_type="noticeboard_message",
                            target_id=str(mid), metadata={"decision": decision, "agent": m["to"]},
                            ip_address=request.remote)
    if delegate:
        try:
            client = await _client(request, m["to"])
            session = agent_chat.session_id_for(user["id"], f"noticeboard-{mid}")
            turn_origin.register_run(m["to"], session, f"accepted:{mid}")     # the person's Accept is why this turn runs
            await client.start_run(delegation_prompt(m, person), session_id=session)
        except HermesError as e:
            await asyncio.to_thread(auth_db.release_noticeboard_run, [mid])     # nothing started: Accept may be tried again
            logger.warning("noticeboard: could not ask %s to act: %s", m["to"], e)
            return web.json_response({"error": "agent_unreachable",
                                      "message": f"Could not reach {m['to_name']} to do this."}, status=503)
        except BaseException:
            await asyncio.to_thread(auth_db.release_noticeboard_run, [mid])
            raise
        return web.json_response({"ok": True, "delegated": True})
    try:
        sent = await _board(request).answer(m["to"], m["from"], mid, decision,
                                            text or f"{person} declined." if decision == "declined" else text)
    except NoticeboardError as e:
        return web.json_response({"error": "refused", "message": str(e)}, status=409)
    # When the asking agent will see it (household request, 30 Nov), shown on the card for a moment.
    return web.json_response({"ok": True, "delegated": False, "when_read": (sent or {}).get("when_read", "")})


# A voice note may be long (23 Nov: "the maximum transcription time is quite low"): the page records up to
# 30 minutes at 32 kbit/s (about 7 MB), so the limit here is 100 MB, and the voice service accepts the same.
# On this server speech takes about a fifth of its length to transcribe: 30 minutes is about 6.
VOICE_MAX_BYTES = 100 * 1024 * 1024
VOICE_TIMEOUT_S = 1800
VOICE_JOB_KEEP_S = 1800
_VOICE_SUFFIXES = {"audio/webm": ".webm", "video/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".m4a",
                   "audio/mpeg": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/aac": ".aac"}


def audio_suffix(content_type: str) -> Optional[str]:
    """File suffix for a browser recording's content type, or None when it is not audio we take."""
    return _VOICE_SUFFIXES.get((content_type or "").split(";", 1)[0].strip().lower())


class VoiceError(Exception):
    def __init__(self, status: int, error: str, message: str):
        super().__init__(message)
        self.status, self.error, self.message = status, error, message


async def _transcribe(app: web.Application, name: str, audio: bytes, suffix: str) -> str:
    """The recording's words from the voice service (with the agent's own token), or a VoiceError."""
    import aiohttp
    from gateway import voice_host
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    host = voice_host.VoiceHost(runtime)
    tokens = app.setdefault("voice_tokens", {})
    if name not in tokens:
        tokens[name] = await asyncio.to_thread(host.token_for, name)
    if not tokens[name]:
        tokens.pop(name)
        raise VoiceError(503, "no_voice", f"Voice is not set up for this agent yet (scripts/logos-agent up {name}).")
    base = app.get("voice_base_url") or await asyncio.to_thread(host.base_url)
    app["voice_base_url"] = base
    form = aiohttp.FormData()
    form.add_field("file", audio, filename="recording" + suffix, content_type="application/octet-stream")
    form.add_field("model", "whisper-1")
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=VOICE_TIMEOUT_S)) as s:
            async with s.post(base + "/audio/transcriptions", data=form,
                              headers={"Authorization": f"Bearer {tokens[name]}"}) as r:
                if r.status == 401:
                    tokens.pop(name, None)          # the agent was set up again; read its token afresh next time
                if r.status == 422:
                    raise VoiceError(422, "unreadable", "That recording could not be read. Try again.")
                r.raise_for_status()
                return str((await r.json()).get("text") or "").strip()
    except VoiceError:
        raise
    except Exception as e:
        logger.warning("voice: transcription for %s failed: %s", name, type(e).__name__)
        raise VoiceError(503, "voice_unreachable", "The voice service did not answer.")


async def _read_recording(request: web.Request) -> tuple:
    """(bytes, suffix) of the recording sent, or a VoiceError."""
    suffix = audio_suffix(request.headers.get("Content-Type", ""))
    if suffix is None:
        raise VoiceError(415, "not_audio", "That is not a recording.")
    chunks, size = [], 0
    async for chunk in request.content.iter_chunked(65536):
        size += len(chunk)
        if size > VOICE_MAX_BYTES:
            raise VoiceError(413, "too_large", "That recording is too long.")
        chunks.append(chunk)
    if not size:
        raise VoiceError(400, "empty", "Nothing was recorded.")
    return b"".join(chunks), suffix


def _voice_failed(e: VoiceError) -> web.Response:
    return web.json_response({"error": e.error, "message": e.message}, status=e.status)


def _voice_note_heard(app: web.Application, user: Mapping[str, Any], audio: bytes) -> None:
    """A recording a signed-in person made in Logos is their voice: once it has been turned into words, their
    voice print (if they made one) learns from it, in the background (gateway/voice_id.py ``note``: only an
    embedding is kept, never the recording)."""
    try:
        from gateway import voice_id
        voice_id.note_later(app, str(user.get("username") or ""), audio)
    except Exception:                                   # never in the way of the words
        pass


async def handle_voice(request: web.Request) -> web.Response:
    """POST /api/v2/agents/{name}/voice  (body: the recording)  ->  {"text": "..."}

    The microphone button in web chat. The recording goes to the voice service with the
    agent's own token, exactly as a voice note in chat does, and only its words come back;
    the page then sends the recording at once as a voice message (gateway/ui/voice.js).

    With ``?job=1`` it answers at once with {"job": id} and works in the background, and the words are
    fetched with GET .../voice/{id}: a long recording does not hold one connection open for minutes
    (a proxy may cut a quiet one), and the words are still there if the page was reloaded meanwhile.
    """
    from gateway import voice_host
    name, info, user = await _agent_or_404(request)
    if not voice_host.uses_voice(info["definition"]):
        return web.json_response({"error": "no_voice", "message": "Voice is not switched on for this agent."},
                                 status=400)
    try:
        audio, suffix = await _read_recording(request)
        if not request.query.get("job"):
            text = await _transcribe(request.app, name, audio, suffix)
            _voice_note_heard(request.app, user, audio)
            return web.json_response({"text": text})
    except VoiceError as e:
        return _voice_failed(e)
    jobs = request.app.setdefault("voice_jobs", {})
    now = time.time()
    for k in [k for k, j in jobs.items() if now - j["at"] > VOICE_JOB_KEEP_S]:
        jobs.pop(k, None)
    job = secrets.token_urlsafe(12)
    jobs[job] = {"user": user["id"], "agent": name, "state": "working", "at": now, "seconds": None}

    async def work():
        began = time.time()
        try:
            jobs[job].update(text=await _transcribe(request.app, name, audio, suffix), state="done")
            _voice_note_heard(request.app, user, audio)
        except VoiceError as e:
            jobs[job].update(state="failed", message=e.message)
        except Exception:
            logger.exception("voice: job for %s failed", name)
            jobs[job].update(state="failed", message="That did not work. Try again.")
        jobs[job]["seconds"] = round(time.time() - began, 1)
    request.app.setdefault("voice_tasks", set())
    task = asyncio.create_task(work())
    request.app["voice_tasks"].add(task)
    task.add_done_callback(request.app["voice_tasks"].discard)
    return web.json_response({"job": job}, status=202)


async def handle_voice_job(request: web.Request) -> web.Response:
    """GET /api/v2/agents/{name}/voice/{job} -> {"state": "working"|"done"|"failed", "text"?, "message"?}"""
    name, _info, user = await _agent_or_404(request)
    j = request.app.get("voice_jobs", {}).get(request.match_info["job"])
    if not j or j["user"] != user["id"] or j["agent"] != name:
        return web.json_response({"error": "unknown_job", "message": "That recording is no longer kept."}, status=404)
    out = {"state": j["state"]}
    if j["state"] == "done":
        out["text"] = j["text"]
    if j["state"] == "failed":
        out["message"] = j["message"]
    return web.json_response(out)


MODELS_CACHE_SECONDS = 30
#: The model gateway's usage records take seconds to read once its log is large (19 Dec: 9 s for a month of calls), so they
#: are read apart from the status: again in the background once this old, while the last ones are shown.
USAGE_FRESH_SECONDS = 300
USAGE_KEEP_SECONDS = 6 * 3600     # older than this, the page waits for new ones


def _alive(http, url: str) -> bool:
    """Does anything answer at ``url``? An HTTP error status still means the service is up."""
    import urllib.error
    try:
        http(url, timeout=3)
        return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def models_status(runtime: Any, definitions: Mapping[str, Mapping[str, Any]]) -> dict:
    """Health of everything a model call passes through. Blocking; run in a thread."""
    from gateway import local_models, model_gateway, noticeboard_host, voice_host
    http = runtime.runner.http
    gw = model_gateway.ModelGateway(runtime)
    bind = gw.bind_address()
    servers = []
    for base, wanted in local_models.wanted(definitions).items():
        up = local_models.reachable(http, base)
        loaded: Dict[str, int] = {}
        if up:
            try:
                loaded = local_models.loaded(http, base)
            except Exception:
                up = False
        servers.append({"up": up, "wanted": sorted(wanted),
                        "loaded": [{"model": m, "context": c} for m, c in sorted(loaded.items())],
                        "ready": bool(up and all(local_models.is_ready(loaded, m, c) for m, c in wanted.items()))})
    return {
        "model_server": servers[0] if servers else None,
        "services": [
            {"name": "Model gateway", "what": "passes every model call on, enforces limits", "up": gw.running()},
            {"name": "Model guard", "what": "refuses at once when the model server is off",
             "up": _alive(http, f"http://{bind}:{model_gateway.GUARD_PORT}/guard/health")},
            {"name": "Voice", "what": "voice notes to text",
             "up": _alive(http, f"http://{bind}:{voice_host.PORT}/health")},
            {"name": "Noticeboard", "what": "messages between agents",
             "up": _alive(http, f"http://{bind}:{noticeboard_host.PORT}/health")},
            {"name": "Dashboard", "what": "this page and web chat", "up": True},
        ] + _house_services(runtime, http, bind),
        # Which agents' sandboxes are Ready: an agent whose sandbox is gone answers nobody.
        "sandboxes": _sandboxes(runtime, definitions),
    }


#: Services checked only where their container exists (dev may not run them all).
HOUSE_SERVICES = (
    ("logos-matrix", "Matrix", "chat with the agents (the Logos chat)", "http://127.0.0.1:6167/_matrix/client/versions"),
    ("logos-calendar", "Calendar server", "the calendars the phones sync", "http://127.0.0.1:5232/"),
    ("logos-calendar-service", "Calendar service", "how agents use the calendars", "http://{bind}:8095/health"),
    ("logos-house", "House service", "how the household agent works the lights", "http://{bind}:8098/health"),
    ("logos-mail", "Mail service", "how agents read their person's email", "http://{bind}:8099/health"),
    ("logos-advisor", "Claude Advisor", "questions to Claude, approved first", "http://{bind}:8100/health"),
    ("logos-alerts", "Homelab alerts", "what the household agent knows of the homelab's alerts", "http://{bind}:8102/health"),
    ("logos-embed", "Embedder", "how agents search the files they were sent by meaning", "http://{bind}:8108/health"),
)


def _house_services(runtime: Any, http, bind: str) -> List[dict]:
    names = set(runtime.run(["docker", "ps", "-a", "--format", "{{.Names}}"], check=False).split())
    return [{"name": label, "what": what, "up": _alive(http, url.format(bind=bind))}
            for container, label, what, url in HOUSE_SERVICES if container in names]


def _sandboxes(runtime: Any, definitions: Mapping[str, Any]) -> Dict[str, bool]:
    try:
        phases = runtime.phases()
    except Exception:
        phases = {}
    return {name: phases.get(name) == "Ready" for name in sorted(definitions)}


def answering_now(agent: dict, server_up: Optional[bool]) -> dict:
    """Who would answer this agent's next message: the local model, a paid fallback, or nobody."""
    if server_up:
        return {"kind": "local", "label": "Local model"}
    for share in agent.get("fallbacks") or []:
        if not share["spent_out"]:
            return {"kind": "paid", "label": f"{share['provider']} · {share['model']}"}
    if agent.get("fallbacks"):
        return {"kind": "none", "label": "Nothing: the local model is off and the paid limit is spent"}
    return {"kind": "none", "label": "Nothing: the local model is off and no paid fallback is set up"}


async def usage_records(app: Any, runtime: Any, image: str) -> dict:
    """The model gateway's usage records as last read: ``{"raw", "read_at", "error"}``. Old ones are answered at once and
    read again in the background; only a first read, or one after hours of none, is waited for. One read at a time. A read
    that fails keeps the last figures, with the error, and is tried again after ``USAGE_FRESH_SECONDS``."""
    from datetime import datetime, timezone
    from gateway import model_usage
    clock = asyncio.get_running_loop().time
    held = app.get("models_usage")
    known = held is not None and held["read"] is not None and clock() - held["read"] < USAGE_KEEP_SECONDS
    task = app.get("models_usage_task")

    async def read() -> None:
        before = app.get("models_usage") or {"raw": {}, "read": None, "read_at": None}
        try:
            raw = await asyncio.to_thread(model_usage.fetch, runtime, image)
            app["models_usage"] = {"raw": raw, "read": clock(), "tried": clock(), "error": None,
                                   "read_at": datetime.now(timezone.utc).isoformat()}
        except Exception as e:
            logger.warning("models: could not read the gateway's records: %s", type(e).__name__)
            app["models_usage"] = {**before, "tried": clock(), "error": "The model gateway's records could not be read."}

    if (task is None or task.done()) and (not known or clock() - held["tried"] >= USAGE_FRESH_SECONDS):
        task = app["models_usage_task"] = asyncio.create_task(read())
    if not known:
        await asyncio.shield(task)         # someone leaving the page does not stop the read for the others
    return app["models_usage"]


async def models_overview(app: web.Application, runtime: Any) -> dict:
    """Status and spend for every agent, cached for half a minute; the spend may be older (:func:`usage_records`)."""
    from gateway import model_gateway, model_usage
    loop = asyncio.get_running_loop()
    cached = app.get("models_overview")
    if cached and loop.time() - cached[0] < MODELS_CACHE_SECONDS:
        return cached[1]

    def read_definitions() -> Dict[str, Mapping[str, Any]]:
        definitions = {}
        for name in runtime.defined():
            d = runtime.load(name)
            # Agents hidden from the dashboard (a dev agent defined but never started on this
            # machine) stay out of the figures and the alerts too.
            if (d.get("sandbox", True) is not False and d.get("dashboard") is not False
                    and (d.get("model") or {}).get("gateway")):
                definitions[name] = d
        return definitions

    definitions = await asyncio.to_thread(read_definitions)
    image = next((str(d["image"]) for d in definitions.values() if d.get("image")), "")
    usage = await usage_records(app, runtime, image) if image else {"raw": {}, "read_at": None, "error": None}

    def build() -> dict:
        gw = model_gateway.ModelGateway(runtime)
        # The brain stays local: a key in models.env is not attached to anything.
        attached = {} if model_gateway.BRAIN_STAYS_LOCAL else model_gateway.paid_providers(gw._keys_text())
        chains = {n: model_gateway.fallback_chain({**d, "name": n}, attached) for n, d in definitions.items()}
        out = model_usage.summarise(usage["raw"], definitions, chains)
        if usage["read_at"]:
            out["as_of"] = usage["read_at"]
        out["status"] = models_status(runtime, definitions)
        out["paid_providers"] = sorted(attached)
        out["error"] = usage["error"]
        server = out["status"]["model_server"]
        for agent in out["agents"]:
            agent["now"] = answering_now(agent, server["up"] if server else None)
            agent["test"] = definitions[agent["name"]].get("role") == "test"
        return out

    data = await asyncio.to_thread(build)
    app["models_overview"] = (loop.time(), data)
    return data


async def handle_models(request: web.Request) -> web.Response:
    """GET /api/v2/models — model status for everyone; spend for the agents this person may
    use, or for all of them when they manage Logos."""
    user = _user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    data = dict(await models_overview(request.app, runtime))
    everything = rbac.is_admin(user, "models")
    if not everything:
        mine = set(await _visible_agents(request, user["username"]))
        data["agents"] = [a for a in data["agents"] if a["name"] in mine]
        data["providers"], data["daily"], data["total"] = [], [], None      # whole-household figures
    data["all_agents"] = everything
    return web.json_response(data)


# ── the local model server (llama-swap or LM Studio) ──────────────────────────────────────

def _local_definitions(runtime: Any) -> Dict[str, Mapping[str, Any]]:
    out = {}
    for name in runtime.defined():
        d = runtime.load(name)
        if d.get("sandbox", True) is not False and d.get("dashboard") is not False:
            out[name] = d
    return out


def _port_answers(base: str, timeout: float = 1.0) -> bool:
    """Whether anything listens at a model server's address. A Windows PC whose model server is stopped (a game is
    running) does not refuse the connection, it says nothing, so each question then waited its whole time limit
    and the Models page took about 15 seconds to show (7 Dec). On a home network a second is ample."""
    import socket
    from urllib.parse import urlsplit
    u = urlsplit(base if "//" in base else "//" + base)
    try:
        with socket.create_connection((u.hostname or "", u.port or (443 if u.scheme == "https" else 80)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def local_model_view(runtime: Any) -> dict:
    """Everything the "Local model" section shows, one block per local model server. Blocking."""
    from gateway import agent_settings, local_models, model_gateway, model_server
    http = runtime.runner.http
    known = model_server.hardware(runtime.env)
    servers = []
    defs = _local_definitions(runtime)
    try:
        applied = json.loads(runtime.model_windows_file().read_text())
        applied = applied if isinstance(applied, dict) else {}
    except (AttributeError, OSError, ValueError):
        applied = {}
    for base, want in sorted(model_server.wanted(defs).items()):
        key = model_server.server_key(base)
        hw = known.get(key, {})
        view: Dict[str, Any] = {"server": key, "want": want, "up": False, "hardware": hw}
        try:
            if not _port_answers(base):
                raise ConnectionError("nothing listens there")
            listed = [model_server.describe(m) for m in model_server.models(http, base)]
            vram = float(hw.get("vram_gb") or 0)
            ours = next((m for m in listed if m["key"] in want), None)
            swap = local_models.kind(http, base) == local_models.LLAMA_SWAP
            view.update(up=True, loaded=[m for m in listed if m["instances"]], downloaded=len(listed),
                        kind=local_models.LLAMA_SWAP if swap else local_models.LM_STUDIO,
                        checks=model_server.checks(want, listed, vram, swap),
                        advice=[] if swap else model_server.advice(ours, vram))
            if swap:                          # GPU, tokens per second and cache from the PC (cached 15 s)
                from gateway import model_server_metrics
                snap = model_server_metrics.SCRAPER.get(http, base)
                for m in view["loaded"]:
                    m["live"] = model_server_metrics.live(snap, m["key"])
            for m in view["loaded"]:          # the context each agent gets, and the one it runs with now
                inst = (m["instances"] or [{}])[0]
                m["contexts"] = model_server.contexts(
                    defs, m["key"], int(inst.get("context_length") or 0), int(inst.get("parallel") or 0),
                    applied, lambda n: bool((agent_settings.overlay(runtime.env, n).get("model") or {}).get("context_length")))
        except Exception as e:
            view.update(_model_server_off(type(e).__name__))
            view["advice"] = model_server.advice(None, float(hw.get("vram_gb") or 0))
        servers.append(view)
    gw = model_gateway.ModelGateway(runtime)
    logs = runtime.runner.run(["docker", "logs", "--since", "168h", model_gateway.GUARD_CONTAINER])
    return {"servers": servers,
            "queue": model_server.queue(http, f"http://{gw.bind_address()}:{model_gateway.GUARD_PORT}/guard/health"),
            "speed": model_server.speed(((logs.stdout or "") + (logs.stderr or "")).splitlines())}


def _model_server_off(kind: str, pc: Optional[Mapping[str, Any]] = None) -> Dict[str, str]:
    """What the Models page says of a model server that did not answer (7 Dec): the reason the AI computer's own
    watcher gave when it was heard from lately (gateway/model_ready.from_pc), in plain words; the error's name is
    kept apart for whoever looks into it. ``{"off", "title", "error", "error_kind"}``."""
    from gateway import model_pc, model_ready
    try:
        pc = model_pc.view() if pc is None else pc
        why = model_ready.from_pc(pc)
    except Exception:
        pc, why = {}, None
    if why == model_ready.GAME:
        game = str(pc.get("game") or "").strip()
        return {"off": "game", "title": "Busy with a game", "error_kind": kind,
                "error": f"The AI computer is running a game{f' ({game})' if game else ''}, so its model server is stopped. "
                         "The agents answer again when the game is closed."}
    if why == model_ready.OFF:
        return {"off": "stopped", "title": "Model server stopped", "error_kind": kind,
                "error": "The AI computer is on, but its model server is not running. Messages wait until it is back."}
    return {"off": "unknown", "title": "Not answering", "error_kind": kind,
            "error": "The model server did not answer: the AI computer may be off or asleep. Messages wait until it is back."}


async def handle_local_model(request: web.Request) -> web.Response:
    """GET /api/v2/models/local — each local model server (llama-swap or LM Studio): what is loaded, checks, advice; the queue and speed."""
    _user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    view = await asyncio.to_thread(local_model_view, runtime)
    view["can_change"] = rbac.is_admin(_user(request), "models")
    return web.json_response(view)


def model_progress(runtime: Any) -> dict:
    """Replies the model is writing now, from the model guard (F33): numbers only, never text."""
    from gateway import model_gateway, model_ready
    gw = model_gateway.ModelGateway(runtime)
    try:
        h = json.loads(runtime.runner.http(f"http://{gw.bind_address()}:{model_gateway.GUARD_PORT}/guard/health", timeout=3))
    except Exception:
        return {"live": None}
    keys = ("seconds", "who", "thinking_chars", "answer_chars")
    line = ((h.get("queue") or {}).get("line") or []) if isinstance(h.get("queue"), dict) else []
    return {"live": [{k: r.get(k) for k in keys} for r in (h.get("live") or []) if isinstance(r, dict)],
            # replies waiting their turn (one runs at a time), in the order they will go: who and how long
            "waiting": [{"who": r.get("who"), "seconds": r.get("seconds")} for r in line if isinstance(r, dict)],
            "model_server_off": bool(h.get("model_server_off")),
            # held for a model test until then (epoch seconds): replies wait, and the chat says so
            "hold_until": model_ready.held_until(h.get("hold"))}


async def handle_model_progress(request: web.Request) -> web.Response:
    """GET /api/v2/models/progress — for the chat's "still thinking" line. Any signed-in person."""
    _user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"live": None})
    return web.json_response(await asyncio.to_thread(model_progress, runtime))


async def handle_model_queue(request: web.Request) -> web.Response:
    """GET /api/v2/models/queue — what has the model now, who waits and what held it lately (8 Dec; the Models page
    and the Model queue widget). Any signed-in person; the agents' names only for whoever manages the models."""
    admin = rbac.is_admin(_user(request), "models")
    one = str(request.query.get("agent") or "")
    if one:
        # One agent's own requests, for its Activity page (9 Dec): for whoever may open that page, with its name;
        # nothing of any other agent, not even that something else has the model.
        _u, runtime, viewable, _a = await _timeline_scope(request)
        if runtime is None or one not in viewable:
            return web.json_response({"error": "not_found"}, status=404)
        d = await asyncio.to_thread(runtime.load, one)
        # debug=1: with the guard's counts for that agent's turns (10 Dec, the chat's "Debug details")
        debug = request.query.get("debug") == "1"
        return web.json_response(queue_of_agent(await model_queue(request, True, tools=True, debug=debug),
                                                {one, str(d.get("display_name") or one)}, debug))
    return web.json_response(await model_queue(request, admin, admin))


def queue_of_agent(q: Mapping[str, Any], names: set, debug: bool = False) -> dict:
    """The model's queue cut down to one agent's requests: its own running, waiting and recent rows, and how many
    others are ahead of it in the line (a number only). Never another agent's name or work. ``tool``: what its turn
    in progress is doing, in words ("checking the calendar", gateway/run_timeline.py ``doing_words``); absent when
    that is not known. The kind of thing only: never a tool's name, what it was asked or what it found.
    ``debug``: with ``debug`` (gateway/model_server.py ``debug_of``): this agent's turn in progress and its finished
    turns in numbers, and there the tools by name; still nothing of what was asked or found."""
    if not q.get("known", True) or "running" not in q:
        return {"known": False}
    from gateway import model_server, run_timeline
    called = q.get("tools") if isinstance(q.get("tools"), Mapping) else {}
    tool = next((w for w in (run_timeline.doing_words(called.get(n)) for n in sorted(names)) if w), "")
    mine = lambda rows: [r for r in rows or [] if r.get("agent") in names]
    line = q.get("waiting") or []
    first = next((i for i, r in enumerate(line) if r.get("agent") in names), None)
    busy_other = any(r.get("agent") not in names for r in q.get("running") or [])
    ahead = (first + (1 if busy_other else 0)) if first is not None else 0
    return {"known": True, "off": bool(q.get("off")), "running": mine(q.get("running")), "waiting": mine(line),
            "recent": mine(q.get("recent")), "names": True, "can_stop": False,
            "ahead": ahead, **({"tool": tool} if tool else {}),
            **({"debug": model_server.debug_of(q["debug"], names, mine(q.get("running")), mine(line), ahead)}
               if debug and isinstance(q.get("debug"), Mapping) else {})}


@rbac.require_admin("models", who=lambda r: _user(r))
async def handle_model_queue_stop(request: web.Request) -> web.Response:
    """POST /api/v2/models/queue/stop {"id"} — stop a running or waiting request (8 Dec: a long turn asked at the
    house speaker could not be stopped). Whoever manages the models. The agent's turn ends with "Stopped."."""
    from gateway import model_gateway, model_server
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    try:
        wanted = int((await request.json()).get("id"))
    except Exception:
        return web.json_response({"error": "bad_request", "message": "Which request?"}, status=400)
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    url = f"http://{model_gateway.ModelGateway(runtime).bind_address()}:{model_gateway.GUARD_PORT}/guard/health"
    done = await asyncio.to_thread(model_server.queue_stop, runtime.runner.http, url, wanted)
    logger.info("models: request %s %s by %s", wanted, "stopped" if done else "not stopped (already ended)",
                _user(request).get("username"))
    return web.json_response({"stopped": done, **(await model_queue(request, True, True))})


async def model_queue(request: web.Request, names: bool, stop: bool = False, tools: bool = False, debug: bool = False) -> dict:
    """The model's queue now (gateway/model_server.py ``queue_now``); ``{"known": False}`` when it cannot be read."""
    from gateway import model_gateway, model_server
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return {"known": False}
    url = f"http://{model_gateway.ModelGateway(runtime).bind_address()}:{model_gateway.GUARD_PORT}/guard/health"
    got = await asyncio.to_thread(model_server.queue_now, runtime.runner.http, url, names, stop, **({"tools": True} if tools else {}),
                                  **({"debug": True} if debug else {}))
    if got is None:
        return {"known": False}
    # What is parked until the AI computer is back: the agents tell Logos themselves (gateway/parked_work.py), so this is
    # a list in memory. Every five minutes a look, behind this answer, at who has never reported (an agent not made
    # again since 9 Dec is still read the old way, gateway/waiting_work.py).
    from gateway import parked_work, waiting_work
    told = None
    if getattr(runtime, "env", None) is not None:        # (a stand-in runtime in a test has none: no store is opened)
        try:
            told = parked_work.store(runtime.env)
        except Exception as e:
            logger.info("parked work: the store could not be opened (%s)", type(e).__name__)
    if waiting_work.stale(time.time()) and not waiting_work.reading.get("task"):
        async def read() -> None:
            try:
                await asyncio.to_thread(waiting_work.refresh, runtime, 0.0, told)
            except Exception as e:
                logger.info("waiting work: the read failed (%s)", type(e).__name__)
            finally:
                waiting_work.reading["task"] = None
        waiting_work.reading["task"] = asyncio.create_task(read())
    return {"known": True, **got, **waiting_work.view(waiting_work.cached(told), names)}


@rbac.require_admin("models", who=lambda r: _user(r))
async def handle_local_model_action(request: web.Request) -> web.Response:
    """POST /api/v2/models/local/{action} with {"server": "host:port", ...}. Admin only.
    ``reload``: the agents' model on that server, with Logos's window. ``unload``: {"instance"} of a
    model no agent uses. ``hardware``: {"gpu", "vram_gb"} for that server (0 forgets it). Only servers
    an agent definition names can be acted on."""
    from gateway import model_server
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "no_backend"}, status=503)
    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    servers = {model_server.server_key(b): (b, w) for b, w in model_server.wanted(_local_definitions(runtime)).items()}
    key = str(body.get("server") or "")
    if key not in servers:
        return web.json_response({"error": "unknown_server"}, status=400)
    base, want = servers[key]
    action, who = request.match_info["action"], _user(request)["username"]
    try:
        if action == "reload":
            model, w = next(iter(sorted(want.items())))
            config = await asyncio.to_thread(model_server.reload, runtime.runner.http, base, model, w["load"])
            logger.info("local model reloaded by %s: %s on %s", who, model, key)
            return web.json_response({"done": "reloaded", "model": model, "config": config.get("load_config")})
        if action == "unload":
            instance = str(body.get("instance") or "")
            await asyncio.to_thread(model_server.unload, runtime.runner.http, base, instance, sorted(want))
            logger.info("local model unloaded by %s: %s on %s", who, instance, key)
            return web.json_response({"done": "unloaded", "instance": instance})
        if action == "hardware":
            saved = await asyncio.to_thread(model_server.set_hardware, runtime.env, key,
                                            str(body.get("gpu") or ""), body.get("vram_gb") or 0)
            logger.info("model server hardware set by %s for %s", who, key)
            return web.json_response({"done": "saved", "hardware": saved})
    except (ValueError, TypeError) as e:
        return web.json_response({"error": str(e)}, status=400)
    except Exception as e:
        return web.json_response({"error": f"The model server refused ({type(e).__name__})."}, status=502)
    return web.json_response({"error": "unknown_action"}, status=404)


# ── the advisor: each person approves their own agent's questions to Claude (story A1) ───────

def _advisor(request: web.Request):
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return None, None
    from gateway import advisor_host
    return advisor_host.AdvisorHost(runtime), advisor_host.dashboard_token(runtime.env)


def _advisor_call(host, token: str, method: str, path: str, body: Optional[dict] = None):
    import urllib.error
    import urllib.request
    req = urllib.request.Request(host.base() + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")
    except OSError:
        return 503, {"error": "The advisor is not running."}


async def _advisor_admin(request: web.Request, user: Mapping[str, Any], person: str) -> bool:
    """advisor_budgets for this person: whoever manages Logos, or a household admin of the person's household."""
    from gateway import households_api
    where = await households_api.where_for(request.app, user)
    return rbac.is_admin(user, "advisor_budgets", household=households_api.person_household(where, person))


async def _advisor_budget_ok(request: web.Request, user: Mapping[str, Any], person: str) -> bool:
    """Whether this person may change ``person``'s budget (4 Dec): whoever manages Logos, anyone's; a household admin,
    the people of their own household, their own budget included (decided 4 Dec)."""
    if rbac.is_logos_admin(user):
        return True
    return await _advisor_admin(request, user, person)


def advisor_figures(body: Mapping[str, Any]) -> Dict[str, Any]:
    """Another person's Advisor, as whoever manages budgets sees it (4 Dec): the figures only — the budget, how many
    questions are waiting and how they went, what they cost, and the budget asks (written to the admin). Never a
    question, an answer, a note or which agent asked: those are the person's own."""
    history = [r for r in body.get("history") or [] if isinstance(r, Mapping)]
    counts: Dict[str, int] = {}
    for r in history:
        counts[str(r.get("status") or "")] = counts.get(str(r.get("status") or ""), 0) + 1
    return {"budget": body.get("budget"), "key": body.get("key"), "admin": body.get("admin"),
            "waiting": len(body.get("pending") or []), "counts": counts,
            "cost_usd": round(sum(float(r.get("cost") or 0) for r in history), 2),
            "budget_requests": body.get("budget_requests") or [], "budget_log": body.get("budget_log") or [],
            "pending": [], "history": [], "figures_only": True}


async def handle_advisor(request: web.Request) -> web.Response:
    """GET /api/v2/advisor[?person=] - the signed-in person's waiting questions, log and budget.
    Whoever manages budgets (advisor_budgets) may ask for another person's, and gets the figures only
    (advisor_figures): the questions and answers are the person's own. Approving is always the person's own."""
    user = _user(request)
    person = request.query.get("person") or user["username"]
    if person != user["username"] and not await _advisor_admin(request, user, person):
        return web.json_response({"error": "forbidden"}, status=403)
    host, token = _advisor(request)
    if host is None:
        return web.json_response({"error": "no_backend"}, status=503)
    # Your own page, for someone who manages budgets (4 Dec): everyone's figures, kept to the people you may change.
    manages = person == user["username"] and rbac.is_admin_anywhere(user, "advisor_budgets")
    status, body = await asyncio.to_thread(_advisor_call, host, token, "GET",
                                           f"/approvals/{person}" + ("?everyone=1" if manages else ""))
    if status == 200:
        if person != user["username"]:
            body = advisor_figures(body)
        everyone = body.get("everyone") if manages else None
        if isinstance(everyone, dict):
            everyone = {p: v for p, v in everyone.items() if await _advisor_budget_ok(request, user, p)}
        body["everyone"] = everyone or None
        body["can_approve"] = person == user["username"]
        body["person"] = person
    return web.json_response(body, status=status)


async def handle_advisor_decide(request: web.Request) -> web.Response:
    """POST /api/v2/advisor/{id}/{send|decline} - only for the person the question belongs to."""
    user = _user(request)
    action = request.match_info["action"]
    if action not in ("send", "decline"):
        return web.json_response({"error": "not_found"}, status=404)
    try:
        body = await request.json()
    except Exception:
        body = {}
    host, token = _advisor(request)
    if host is None:
        return web.json_response({"error": "no_backend"}, status=503)
    status, out = await asyncio.to_thread(
        _advisor_call, host, token, "POST", f"/approvals/{user['username']}/{request.match_info['rid']}/{action}",
        {"approver": user["username"], "model": str((body or {}).get("model") or "")})
    logger.info("advisor %s by %s: %s", action, user["username"], status)
    return web.json_response(out, status=status)


async def handle_advisor_ask(request: web.Request) -> web.Response:
    """POST /api/v2/advisor/ask {question, model, search} - the signed-in person's own question to Claude (7 Dec),
    sent at once: they typed it and pressed Send. Always as themselves; the advisor makes the same checks as for an
    agent's question and takes it from their budget."""
    user = _user(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    host, token = _advisor(request)
    if host is None:
        return web.json_response({"error": "no_backend"}, status=503)
    status, out = await asyncio.to_thread(
        _advisor_call, host, token, "POST", f"/approvals/{user['username']}/ask",
        {"question": str(body.get("question") or ""), "model": str(body.get("model") or ""),
         "search": body.get("search") is True})
    logger.info("advisor own question by %s: %s", user["username"], status)
    return web.json_response(out, status=status)


ADVISOR_LOCAL_SYSTEM = "You are helping someone at home. Answer the question; you do not know who they are."
ADVISOR_LOCAL_MAX_CHARS = 8000


def local_answer_text(out: str) -> str:
    """The local model's answer without its thinking (a reasoning model may put it inline)."""
    import re
    return re.sub(r"(?s)<think>.*?</think>", "", out or "").strip()


async def handle_advisor_local(request: web.Request) -> web.Response:
    """POST /api/v2/advisor/local {question} -> {answer, model, seconds}: the same question to the house's own model
    (7 Dec, the Advisor's side by side), to compare with Claude's answer. One call with the words Claude gets and
    nothing else: no agent, no tools, no memory, nothing kept. It goes through the model guard, so it waits its turn
    behind the agents' replies, and never through the model gateway, which could reach a paid provider."""
    import time
    import aiohttp
    user = _user(request)
    try:
        question = str((await request.json()).get("question") or "").strip()
    except Exception:
        return web.json_response({"error": "invalid_request"}, status=400)
    if len(question) < 10 or len(question) > ADVISOR_LOCAL_MAX_CHARS:
        return web.json_response({"error": "Write the whole question (up to 8,000 characters)."}, status=400)
    from gateway import model_gateway
    agents = await _visible_agents(request, user["username"])
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    url, model = "", {}
    for info in agents.values():
        m = (info.get("definition") or {}).get("model") or {}
        bind = ""
        if m.get("gateway"):
            bind = await asyncio.to_thread(model_gateway.ModelGateway(runtime).bind_address) if runtime else ""
        url = model_gateway.local_chat_url(m, bind) if bind or not m.get("gateway") else ""
        if url:
            model = m
            break
    if not url:
        return web.json_response({"error": "There is no local model to ask."}, status=400)
    body = {"model": model["default"], "temperature": 0.3, "max_tokens": 4000,
            "messages": [{"role": "system", "content": ADVISOR_LOCAL_SYSTEM}, {"role": "user", "content": question}]}
    started = time.monotonic()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=600)) as s:
            async with s.post(url, json=body) as r:
                r.raise_for_status()
                out = (await r.json())["choices"][0]["message"].get("content") or ""
    except Exception as e:
        logger.warning("advisor local: model call failed: %s", type(e).__name__)
        return web.json_response({"error": "The local model did not answer."}, status=503)
    answer = local_answer_text(out)
    if not answer:
        return web.json_response({"error": "The local model gave no answer."}, status=502)
    return web.json_response({"answer": answer, "model": str(model["default"]), "seconds": round(time.monotonic() - started, 1)})


async def handle_advisor_budget(request: web.Request) -> web.Response:
    """POST /api/v2/advisor-budget/ask {reason}: the signed-in person asks the admin for more.
    POST /api/v2/advisor-budget/{person}/{raise|reset|no} {dollars}: whoever manages budgets answers (4 Dec):
    whoever manages Logos for anyone, a household admin for the people of their own household (themselves too). The
    advisor takes the change from the dashboard with who made it and what was checked (advisor_service.change_budget)."""
    user = _user(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    host, token = _advisor(request)
    if host is None:
        return web.json_response({"error": "no_backend"}, status=503)
    person, action = request.match_info.get("person", ""), request.match_info["action"]
    if action == "ask":
        status, out = await asyncio.to_thread(_advisor_call, host, token, "POST",
                                              f"/approvals/{user['username']}/budget/ask",
                                              {"reason": str(body.get("reason") or "")})
    elif action in ("raise", "reset", "no") and person:
        if not await _advisor_budget_ok(request, user, person):
            return web.json_response({"error": "forbidden"}, status=403)
        status, out = await asyncio.to_thread(_advisor_call, host, token, "POST", f"/approvals/{person}/budget/{action}",
                                              {"admin": user["username"], "dollars": body.get("dollars") or 0,
                                               "checked": "logos" if rbac.is_logos_admin(user) else "household"})
    else:
        return web.json_response({"error": "not_found"}, status=404)
    logger.info("advisor budget %s %s by %s: %s", action, person, user["username"], status)
    return web.json_response(out, status=status)


# ── notifications (21 Nov) ─────────────────────────────────────────
# The Notifications tab: what changed in the brains of the agents you use, the AI computer going off and back on,
# and the server's other kinds (phones behind on a brain, sites an agent wants, renames, homelab approvals, speaker
# safety alerts, voice print, permission notices, ringing timers, calendar suggestions, birthdays, widget problems,
# update reminders), newest first, for a week. The page adds what lives in the browser (your agents' messages
# you have not read, from Matrix) and the noticeboard. "New" is anything after the last time you opened
# it (seen_until, kept with your login, so the phone and the desktop agree).
NOTIFY_DAYS = 7
AI_EVENTS_MAX = 60


def _ai_events_path(app: Any) -> Optional[Path]:
    runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
    if runtime is None:
        return None
    env = getattr(runtime, "env", None) or os.environ
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", str(Path.home())), ".config")
    return Path(base) / "logos" / "ai-events.json"


def ai_events(app: Any) -> List[Dict[str, Any]]:
    if "ai_events" not in app:
        events: List[Dict[str, Any]] = []
        path = _ai_events_path(app)
        try:
            loaded = json.loads(path.read_text()) if path and path.exists() else []
            events = [e for e in loaded if isinstance(e, dict) and "ts" in e and "up" in e]
        except (OSError, ValueError):
            events = []
        app["ai_events"] = events
    return app["ai_events"]


def note_ai(app: Any, up: bool) -> None:
    """Record the AI computer going off or coming back on (a change only; the first look is not one)."""
    events = ai_events(app)
    last = app.get("ai_last_up")
    app["ai_last_up"] = up
    if last is None:
        if not events or events[-1]["up"] == up:
            return
    elif last == up:
        return
    if events and events[-1]["up"] == up:
        return
    events.append({"ts": time.time(), "up": up})
    del events[:-AI_EVENTS_MAX]
    path = _ai_events_path(app)
    if path:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(events))
        except OSError:
            logger.warning("notifications: could not save the AI computer's on/off record")


AI_OFF_ALERT_S = 30 * 60           # an outage this long alerts the phone (at Alert), at most once a day


def _off_words(seconds: float) -> str:
    """3 min, 2 h, 5.2 h (rounded half up, as the page does)."""
    if seconds < 3600:
        return f"{max(1, int(seconds / 60 + 0.5))} min"
    return f"{int(seconds / 360 + 0.5) / 10:g} h"


def ai_items(events: List[Mapping[str, Any]], now: float, since: float, tz: Any = None) -> List[Dict[str, Any]]:
    """The AI computer's off periods for Notifications (16 Dec: one line per outage was most of the feed):
    * one ``update`` line per day (in ``tz``, the day an outage began) for the outages that are over, id
      ``ai-day:<date>``, kept in place as the day goes on: "AI computer was off 3 times", "5.2 h in all", with each
      span in ``spans`` (``[[off, on], ...]``) for the page to show when opened;
    * an outage still going on: its own live line (``problem``, id ``ai:<off>``). It asks for a phone alert
      (``alert``) once it has lasted :data:`AI_OFF_ALERT_S`; ``alert_key`` is the day, so it alerts once a day at
      most (notify_watch.py)."""
    import datetime as _dt
    spans: List[List[float]] = []
    live: Optional[float] = None
    off: Optional[float] = None
    for e in sorted(events, key=lambda e: float(e["ts"])):
        if not e["up"]:
            off = float(e["ts"]) if off is None else off
        elif off is not None:
            spans.append([off, float(e["ts"])])
            off = None
    live = off
    day = lambda ts: _dt.datetime.fromtimestamp(ts, tz).date().isoformat()
    clock = lambda ts: _dt.datetime.fromtimestamp(ts, tz).strftime("%H:%M")
    days: Dict[str, List[List[float]]] = {}
    for a, b in spans:
        if b >= since:
            days.setdefault(day(a), []).append([a, b])
    items: List[Dict[str, Any]] = []
    for date, ss in days.items():
        total = sum(b - a for a, b in ss)
        n = len(ss)
        items.append({"id": f"ai-day:{date}", "kind": "ai", "type": "update", "up": True, "day": date,
                      "ts": max(b for _, b in ss), "spans": [[round(a, 1), round(b, 1)] for a, b in ss],
                      "off_s": round(total), "title": "AI computer was off" + (f" {n} times" if n > 1 else ""),
                      "text": (f"{_off_words(total)} in all" if n > 1 else
                               f"{clock(ss[0][0])}\u2013{clock(ss[0][1])} ({_off_words(total)})")})
    if live is not None:
        items.append({"id": f"ai:{int(live)}", "kind": "ai", "type": "problem", "up": False, "ts": live,
                      "title": "AI computer is off", "text": "Messages wait until it is back.",
                      "alert": now - live >= AI_OFF_ALERT_S, "alert_key": f"ai-off:{day(now)}"})
    return items


def _seen_until(user_id: str) -> float:
    row = auth_db.get_user_settings(user_id) if user_id else None
    try:
        raw = json.loads((row or {}).get("ui_prefs") or "{}")
        return float(raw.get("seen_until") or 0) if isinstance(raw, dict) else 0.0
    except (ValueError, TypeError):
        return 0.0


READ_KEEP = 400                    # notifications read one by one, remembered (the feed holds a week)


def _raw_ui(user_id: str) -> Dict[str, Any]:
    row = auth_db.get_user_settings(user_id) if user_id else None
    try:
        raw = json.loads((row or {}).get("ui_prefs") or "{}")
    except (ValueError, TypeError):
        raw = {}
    return raw if isinstance(raw, dict) else {}


def _read_ids(user_id: str) -> List[str]:
    ids = _raw_ui(user_id).get("read_ids")
    return [str(i) for i in ids][-READ_KEEP:] if isinstance(ids, list) else []


def _mark_read(user_id: str, ids: List[str], everything: bool = False) -> Dict[str, Any]:
    """Notifications read one by one (a tap), or everything up to now (Mark all read)."""
    raw = _raw_ui(user_id)
    if everything:
        raw["seen_until"] = round(time.time(), 3)
        raw["read_ids"] = []
    else:
        have = [str(i) for i in raw.get("read_ids") or [] if isinstance(i, (str, int))]
        raw["read_ids"] = (have + [i for i in ids if i not in have])[-READ_KEEP:]
    auth_db.update_user_settings(user_id, ui_prefs=json.dumps(raw, sort_keys=True))
    return {"seen_until": float(raw.get("seen_until") or 0), "read_ids": raw["read_ids"]}


def _set_seen_until(user_id: str, ts: float) -> None:
    row = auth_db.get_user_settings(user_id) or {}
    try:
        raw = json.loads(row.get("ui_prefs") or "{}")
    except ValueError:
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    raw["seen_until"] = round(ts, 3)
    auth_db.update_user_settings(user_id, ui_prefs=json.dumps(raw, sort_keys=True))


async def handle_notifications(request: web.Request) -> web.Response:
    """GET /api/v2/notifications — {"items": [...], "seen_until": ts}.

    Each item has a ``type`` (21 Nov), so what needs you stands apart from what merely happened:
      * ``needs``: something to do (a brain page with two copies to merge);
      * ``problem``: something wrong right now (the AI computer off, an agent not running);
      * ``update``: what happened (brain changes, the AI computer back on, an earlier outage).
    The page adds ``needs`` (requests, Advisor questions and budget asks) and ``message`` (unread chat)."""
    user = _user(request)
    items = await notification_items(request, user)
    seen = await asyncio.to_thread(_seen_until, user["id"])
    read = await asyncio.to_thread(_read_ids, user["id"])
    # Muting by kind (30 Nov): the kinds switched off in Settings › Notifications are left out; the page
    # leaves out its own (your agents' unread messages, Advisor questions) by ``hidden``.
    from gateway import notify_prefs
    prefs = await asyncio.to_thread(prefs_of, user["id"])
    items = notify_prefs.filter_items(items, prefs)
    # The line of Settings › Notifications each belongs to, for Mute on the notification itself (noticeboard.js).
    items = [{**i, "group": g} if (g := notify_prefs.item_group(i)) else i for i in items]
    # ``alerts``: where the phone alerts still out for the person lead, so the page asks for one back only on the
    # screen it leads to (notify.js visited).
    from gateway import push as _push
    return web.json_response({"items": items[:60], "seen_until": seen, "read_ids": read,
                              "alerts": _push.links_out(request.app, user["username"]),
                              "hidden": notify_prefs.hidden_groups(prefs)})


def _agent_down_items(app: Any, runtime: Any, agents: Mapping[str, Any], states: Mapping[str, Any],
                      stopped: set, now: float, since: float) -> List[Dict[str, Any]]:
    """Agents that should be running and are not (blocking). A deploy's restart says nothing at all while the agent is
    back in time (gateway/agent_outages.py GRACE_S), then is a problem. While Logos itself is recreating one for
    another reason (the marker of gateway/agent_outages.py: a settings change...) it says so, as an ``update`` that sends no phone alert;
    otherwise it is a problem until the agent is back. Each look also keeps the outage record (when it went down,
    when it came back, why), shown afterwards as one history line each. Times are those of the looks (the feed's
    and the phone-alert watch's, every two minutes at best)."""
    from gateway import agent_outages as ao
    env = getattr(runtime, "env", None)
    env = env if isinstance(env, Mapping) else os.environ
    seen = app.setdefault("agent_outages_seen", {})
    out: List[Dict[str, Any]] = []
    for name, a in agents.items():
        if name in stopped or a["definition"].get("role") == "test":      # F12: stopped on purpose; a test agent
            seen.pop(name, None)
            continue
        shown = str(a["definition"].get("display_name") or name)
        down = bool(states) and not (states.get(name) and states[name].running)    # as the agent list says
        ao.observe(env, seen, name, down, now)
        if not down:
            continue
        mark = ao.planned(env, name, now)
        o = seen.get(name) or {}
        reason = mark["reason"] if mark else o.get("reason")
        since = float(mark["since"] if mark else o.get("since") or now)
        # 16 Dec: a deploy's restart says nothing while the agent is back within ao.GRACE_S of the deploy's end (an
        # agent seen down during a deploy with no marker, after the dashboard itself restarted, counts too).
        update = reason == ao.UPDATE or (not reason and ao.deploy_at(env, since, now) is not None)
        if update and now < ao.quiet_until(env, since, now):
            continue
        if update:
            out.append({"id": f"down:{name}", "kind": "agent_down", "type": "problem", "ts": now, "agent": name,
                        "title": f"{shown} is not running",
                        "text": "It did not come back after the Logos update. The Household Admin can start it again.",
                        "link": f"#/agents/{name}/settings"})
        elif mark:
            out.append({"id": f"restarting:{name}", "kind": "agent_restarting", "type": "update", "ts": mark["since"],
                        "agent": name, "title": f"{shown} is restarting {'after' if mark['reason'] == ao.CRASH else 'for'} "
                                                f"{ao.REASONS[mark['reason']]}",
                        "text": "It answers again in a minute or so.", "link": f"#/agents/{name}/settings"})
        elif (getattr(states.get(name), "state", "") == "error" and now - since < ao.REVIVE_S
              and ao.may_try(env, name, now)):
            # 19 Dec: Logos starts it again by itself (gateway/agent_revive.py); a problem only if that does not work.
            out.append({"id": f"restarting:{name}", "kind": "agent_restarting", "type": "update", "ts": since,
                        "agent": name, "title": f"{shown} is restarting after a crash",
                        "text": "It answers again in a minute or so.", "link": f"#/agents/{name}/settings"})
        elif reason == ao.CRASH:
            out.append({"id": f"down:{name}", "kind": "agent_down", "type": "problem", "ts": now, "agent": name,
                        "title": f"{shown} is not running",
                        "text": "It crashed, and Logos could not start it again. The Household Admin can try once more.",
                        "link": f"#/agents/{name}/settings"})
        else:
            out.append({"id": f"down:{name}", "kind": "agent_down", "type": "problem", "ts": now, "agent": name,
                        "title": f"{shown} is not running",
                        "text": "It cannot answer or run its jobs. The Household Admin can start it again.",
                        "link": f"#/agents/{name}/settings"})
    names = {n: str(a["definition"].get("display_name") or n) for n, a in agents.items()}
    for h in ao.history(env, now):
        if h["agent"] not in names or h["agent"] in stopped or float(h["end"]) < since or ao.quiet_update(env, h, now):
            continue
        why = "stopped unexpectedly" if h["reason"] == ao.UNEXPECTED else ao.REASONS.get(h["reason"], ao.REASONS[ao.DEFAULT]).split(" ", 1)[-1]
        tz = _local_zone(agents[h["agent"]])
        out.append({"id": f"outage:{h['agent']}:{int(h['start'])}", "kind": "agent_outage", "type": "update",
                    "ts": float(h["end"]), "agent": h["agent"],
                    "title": f"{names[h['agent']]} was not running {ao.clock(h['start'], tz)}\u2013{ao.clock(h['end'], tz)} ({why})",
                    "text": "Logos started it again." if h["reason"] == ao.CRASH else "It is back.", "link": f"#/agents/{h['agent']}/settings"})
    return out


def _local_zone(agent: Mapping[str, Any]) -> Any:
    try:
        return ZoneInfo(str((agent.get("definition") or {}).get("timezone") or "UTC"))
    except Exception:
        return None


async def notification_items(request: Any, user: Mapping[str, Any], for_alerts: bool = False) -> List[Dict[str, Any]]:
    """Everything for this person's Notifications, newest first, before their muting. ``request`` may be anything
    with an ``app`` (the phone-alert watch, notify_watch.py, asks with no request, ``for_alerts``: without the
    brain changes, which never alert, and the kinds that send their own alerts)."""
    from gateway import brain_reader
    now = time.time()
    since = now - NOTIFY_DAYS * 86400
    items: List[Dict[str, Any]] = []
    agents = await _visible_agents(request, user["username"])
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is not None and not for_alerts:
        names = sorted(agents)
        listings = await asyncio.gather(*(asyncio.to_thread(brain_reader.list_changes, runtime, n) for n in names),
                                        return_exceptions=True)
        for name, listing in zip(names, listings):
            if not isinstance(listing, dict):
                continue
            shown = str(agents[name]["definition"].get("display_name") or name)
            for c in listing.get("changes") or []:
                ts = float(c.get("when") or 0)
                if ts < since:
                    continue
                path = str(c.get("path") or "")
                items.append({"id": f"brain:{name}:{path}:{int(ts)}", "kind": "brain", "ts": ts, "agent": name,
                              "who": shown, "title": str(c.get("title") or path),
                              "text": str(c.get("summary") or ""), "added": c.get("added") or 0,
                              "removed": c.get("removed") or 0,
                              "link": f"#/brain/{name}/" + "/".join(urllib.parse.quote(p) for p in path.split("/")),
                              "type": "update"})
            for c in listing.get("conflicts") or []:
                path = str(c.get("path") or "")
                items.append({"id": f"conflict:{name}:{path}", "kind": "conflict", "type": "needs",
                              "ts": float(c.get("modified") or now), "agent": name, "who": shown,
                              "title": f"Two copies of {c.get('title') or c.get('of') or path}",
                              "text": "Changed on a phone and here before they synced. Keep what you want, delete the copy.",
                              "link": f"#/brain/{name}/" + "/".join(urllib.parse.quote(p) for p in path.split("/"))})
    # Agents that should be running and are not: a problem until they are back.
    backend = request.app.get("sandbox_backend")
    try:
        states = {st.name: st for st in await asyncio.to_thread(backend.list)} if backend else {}
    except Exception:
        states = {}
    stopped = await asyncio.to_thread(_stopped, runtime)
    items.extend(await asyncio.to_thread(_agent_down_items, request.app, runtime, agents, states, stopped, now, since))
    # The AI computer: one line a day for its off periods, in the person's own agent's time zone; one live line while off.
    from gateway import home
    own = home.own_agent(agents, user["username"])
    items.extend(ai_items(ai_events(request.app), now, since, _local_zone(agents[own]) if own else None))
    if not for_alerts:                  # these send their own phone alerts as they happen
        # E6: a site an agent's sandbox refused, waiting for its person's answer; and the answers of the week.
        from gateway import network_api
        items.extend(await asyncio.to_thread(network_api.notification_items, request.app, user["username"],
                                             {n: str(a["definition"].get("display_name") or n) for n, a in agents.items()},
                                             now, since))
        # An agent that asked for a new name, waiting for its person's Confirm (gateway/agent_rename.py).
        from gateway import agent_rename
        items.extend(await asyncio.to_thread(agent_rename.notifications_for, request.app, user["username"],
                                             {n: str(a["definition"].get("display_name") or n) for n, a in agents.items()},
                                             now, since))
        # F27: a homelab change an agent asked for, waiting for an admin's Approve (gateway/homelab_gate.py).
        from gateway import homelab_gate
        items.extend(await asyncio.to_thread(homelab_gate.notifications_for, request.app, user,
                                             {n: str(a["definition"].get("display_name") or n) for n, a in agents.items()},
                                             now, since))
        # Someone at the house speaker who said they were you, with a voice that was not yours (impostor.py).
        from gateway import impostor
        items.extend(await asyncio.to_thread(impostor.notifications_for, user["username"], now))
        # Your voice print switched on (the speaker recognises you now), or went back to learning (voice_id.py, VO.3).
        from gateway import voice_id
        home = next((str(a["definition"].get("display_name") or n) for n, a in agents.items()
                     if a["definition"].get("role") == "household"), "")
        items.extend(await asyncio.to_thread(voice_id.notifications_for, user["username"], now, None, home))
        # Whoever manages Logos changed what one of your agents may do (gateway/permission_notices.py).
        from gateway import permission_notices
        items.extend(await asyncio.to_thread(permission_notices.notifications_for, user["username"], now,
                                             getattr(runtime, "env", None)))
        # Someone else reset your password or changed your role (gateway/account_notices.py, 4 Dec).
        from gateway import account_notices
        items.extend(await asyncio.to_thread(account_notices.notifications_for, user["username"], now,
                                             getattr(runtime, "env", None)))
        # A timer or alarm ringing now, with Stop (gateway/timers_api.py; its phone alert went when it started).
        timers = request.app.get("timers")
        if timers is not None and timers.store.ringing(None):
            from gateway import fast_home_api
            try:
                hid = (await asyncio.to_thread(fast_home_api.person_household, runtime, timers.env, user["username"]))[0]
            except Exception:
                hid = None
            items.extend(timers.notifications_for(hid, user["username"]))
    # Calendar suggestions waiting for Add or Discard, and birthdays today or tomorrow (30 Nov: notify_watch.py).
    from gateway import notify_watch
    items.extend(await notify_watch.calendar_items(request.app, runtime, agents, user, now))
    # Logos suggests sharing a skill an agent keeps using (gateway/skills_share_offers.py): memory only, no helper.
    if not for_alerts:
        from gateway import skills_share_offers
        items.extend(await asyncio.to_thread(skills_share_offers.notifications_for, request.app, agents,
                                             getattr(runtime, "env", None)))
    # E3 step 2: a reply your agent saved in your Drafts, waiting for you to send it (gateway/mail_connect.py).
    from gateway import mail_connect
    items.extend(await mail_connect.drafts_notifications(request.app, runtime, user["username"], now))
    items.sort(key=lambda i: -i["ts"])
    # F42: a widget whose last check needs someone (a service down, a disk full) says so here too.
    w = request.app.get("widgets")
    if w is not None:
        items.extend(w.needs(rbac.is_admin(user, "widgets_admin")))
        items.sort(key=lambda i: i.get("ts") or 0, reverse=True)
    # The testing ground found a better model (7 Dec): Switch the agents to it? Whoever manages the models approves.
    if rbac.is_admin(user, "models"):
        from gateway import testing_ground
        try:
            waiting = await asyncio.to_thread(testing_ground.notification, request.app.get("testing_ground_store") or testing_ground.Store())
        except Exception:
            waiting = None
        try:                                # a night that compared nothing because a model failed (11 Dec)
            failed = await asyncio.to_thread(testing_ground.night_notice, request.app.get("testing_ground_store") or testing_ground.Store())
        except Exception:
            failed = None
        try:                                # Model improvement: proposed fixes waiting for Approve (15 Dec)
            from gateway import model_improvement as _mi
            fixes = await asyncio.to_thread(lambda: _mi.notification(_mi.load_settings(request.app.get("model_improvement_path")),
                                                                     _mi.load_proposals(request.app.get("model_improvement_dir"))))
        except Exception:
            fixes = None
        for item in (waiting, failed, fixes):
            if item:
                items.append(item)
                items.sort(key=lambda i: i.get("ts") or 0, reverse=True)
    # Whoever manages Logos is reminded when an update is ready (23 Nov); the others cannot install it.
    if rbac.is_admin(user, "updates"):
        from gateway import updates
        ready = updates.reminder(request.app)
        if ready:
            items.append(ready)
            items.sort(key=lambda i: i.get("ts") or 0, reverse=True)
    return items


async def handle_notification_settings(request: web.Request) -> web.Response:
    """GET /api/v2/notifications/settings — Settings › Notifications: each kind, its choices and the one chosen,
    the Agent conversations switches, and a do-not-disturb's end. Changed with PUT /api/v2/me/prefs
    (notify_levels, conversations_off, notify_mute_until)."""
    from gateway import notify_prefs
    user = _user(request)
    prefs = await asyncio.to_thread(prefs_of, user["id"])
    w = request.app.get("widgets")
    if w is not None:
        from gateway.widgets import problem_widgets
        shown = await asyncio.to_thread(problem_widgets, rbac.is_admin(user, "widgets_admin"), w.path)
    else:
        shown = []
    return web.json_response(notify_prefs.settings_for(prefs, lambda cap: rbac.is_admin(user, cap), widgets=shown))


async def handle_notifications_seen(request: web.Request) -> web.Response:
    """POST /api/v2/notifications/seen — everything up to now has been seen."""
    user = _user(request)
    ts = time.time()
    await asyncio.to_thread(_set_seen_until, user["id"], ts)
    return web.json_response({"seen_until": ts})


async def handle_notifications_read(request: web.Request) -> web.Response:
    """POST /api/v2/notifications/read {ids: [...]} (one tapped) or {all: true} (Mark all read)."""
    user = _user(request)
    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        return web.json_response({"error": "bad_request"}, status=400)
    from gateway import push
    if body.get("all") is True:
        out = await asyncio.to_thread(_mark_read, user["id"], [], True)
        await push.take_back(request.app, user["username"])      # 22 Dec: read here, so off the phones too
        return web.json_response(out)
    ids = body.get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > 100 or not all(isinstance(i, str) and 0 < len(i) <= 200 for i in ids):
        return web.json_response({"error": "bad_request"}, status=400)
    out = await asyncio.to_thread(_mark_read, user["id"], ids)
    await push.take_back_noted(request.app, user["username"], [f"n-{i}"[:120] for i in ids])
    return web.json_response(out)


async def _watch_ai(app: web.Application) -> None:
    """Check the AI computer every minute, so its going off or on is noticed with no one looking."""
    async def loop() -> None:
        while True:
            try:
                runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
                if runtime is not None:
                    seen = None
                    for name in await asyncio.to_thread(runtime.defined):
                        definition = await asyncio.to_thread(runtime.load, name)
                        seen = await model_server_up(app, definition, wait=True)
                        if seen is not None:
                            break                        # one server is enough: there is one AI computer
                    if seen is not None:
                        # The house speakers' ring shows "the model cannot answer" (gateway/speaker_ring.py): off when
                        # the server does not answer (off, or a game) or the guard holds it for a model test.
                        from gateway import speaker_ring
                        speaker_ring.model_seen(app, seen is False or bool(await testing_until(app)))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("notifications: AI computer check failed: %s", exc)
            await asyncio.sleep(60)
    app["ai_watch"] = asyncio.create_task(loop())

    async def stop(_app: web.Application) -> None:
        _app["ai_watch"].cancel()
    app.on_cleanup.append(stop)


# ── Home's widgets (22 Nov): Coming up, Lights, Weather ─────────────────────────────────

WEATHER_CACHE_SECONDS = 20 * 60


async def handle_home_coming(request: web.Request) -> web.Response:
    """GET /api/v2/home/coming — your calendar from tomorrow to two weeks ahead."""
    from gateway import home
    user = _user(request)
    agents = await _visible_agents(request, user["username"])
    name = home.own_agent(agents, user["username"])
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if not name or runtime is None:
        return web.json_response({"error": "no_calendar"})
    out = await asyncio.to_thread(home.calendar_coming, runtime, name, agents[name]["definition"], user["username"])
    return web.json_response(out)


CALENDAR_CACHE_SECONDS = 60


async def handle_calendar(request: web.Request) -> web.Response:
    """GET /api/v2/calendar?start=YYYY-MM-DD&end=YYYY-MM-DD — the Calendar screen (27 Nov): every event in
    that range (both days included, at most 62 days) in the calendars this person may read, as Home reads them.
    One call per month shown; each answer is kept a minute per person and range."""
    from gateway import home
    user = _user(request)
    start, end = request.query.get("start", ""), request.query.get("end", "")
    if not home.parse_range(start, end):
        return web.json_response({"error": "bad_range"}, status=400)
    agents = await _visible_agents(request, user["username"])
    name = home.own_agent(agents, user["username"])
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if not name or runtime is None:
        return web.json_response({"error": "no_calendar"})
    cache = request.app.setdefault("calendar_cache", {})
    key, now = (user["username"], start, end), time.time()
    if key in cache and now - cache[key][0] < CALENDAR_CACHE_SECONDS:
        return web.json_response(cache[key][1])
    out = await asyncio.to_thread(home.calendar_range, runtime, name, agents[name]["definition"], user["username"], start, end)
    # whose chat "Ask your agent" opens, and which calendars this screen may change: with the person's editor key,
    # what the calendar service says (theirs, the household's and their household's people's: 30 Nov); else
    # through that person's own agent (only those this person has: Other is the household's alone)
    have = {c.get("key") for c in out.get("calendars") or []}
    mine = await asyncio.to_thread(home.changeable, runtime, user["username"])
    if mine is None:
        mine = list(home.CHANGEABLE) if home.calendar_writer(agents, user["username"]) else []
    out = {**out, "agent": name, "can_change": [k for k in mine if k in have]}
    if not out.get("error"):
        for k in [k for k, v in cache.items() if now - v[0] >= CALENDAR_CACHE_SECONDS]:
            cache.pop(k, None)
        cache[key] = (now, out)
    return web.json_response(out)


def _calendar_changed(app: Any) -> None:
    """A calendar write: everyone's next look is fresh (Household is shared), Notifications included (2 Dec:
    a suggestion discarded on the Calendar stayed in Notifications, and on the bell, until tapped)."""
    app.setdefault("calendar_cache", {}).clear()
    app.setdefault("notify_calendar_cache", {}).clear()
    app.setdefault("home_cache", {}).clear()           # Home's Coming up and the widgets: a Private tick shows at once


async def handle_calendar_change(request: web.Request) -> web.Response:
    """POST /api/v2/calendar/{action} (add, update, cancel) — a change made on the Calendar screen with the person's
    own editor key: their calendar, the household's, Other and the own calendars of their household's people (30 Nov);
    a repeating event only as a whole series. Without an editor key yet, through their own agent, with exactly its rights."""
    from gateway import home
    user = _user(request)
    action = request.match_info["action"]
    try:
        body = await request.json()
    except ValueError:
        body = None
    try:
        args = home.change_args(action, body if isinstance(body, dict) else {})
    except ValueError as e:
        return web.json_response({"error": "refused", "message": str(e)}, status=400)
    agents = await _visible_agents(request, user["username"])
    name = home.calendar_writer(agents, user["username"])
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "no_calendar", "message": "The calendar could not be reached just now."}, status=503)
    out = await asyncio.to_thread(home.calendar_change, runtime, name, action, args, None, user["username"])
    if out.get("error") == "no_calendar":
        return web.json_response({"error": "no_calendar", "message": "You have no calendar here to change."}, status=403)
    _calendar_changed(request.app)           # everyone's next look is fresh (Household is shared)
    return web.json_response(out, status=200 if not out.get("error") else 409 if out["error"] == "refused" else 503)


async def handle_calendar_types(request: web.Request) -> web.Response:
    """Event types (3 Dec): the calendars a person adds on the Calendar screen, each with a name, a colour and
    the people of their household who have access. GET /api/v2/calendar/types — theirs and the ones shared with them,
    and whom they may give access; POST /api/v2/calendar/types/save {key?, name, colour?, shared_with} — add one or
    change one of their own; POST /api/v2/calendar/types/delete {key, events: move|delete|count, to?}."""
    from gateway import home
    user = _user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "calendar_unavailable", "message": "The calendar could not be reached just now."}, status=503)
    if request.method == "GET":
        out = await asyncio.to_thread(home.calendar_types, runtime, user["username"])
        return web.json_response(out, status=_energy_status(out))
    try:
        body = await request.json()
    except ValueError:
        body = None
    body = body if isinstance(body, dict) else {}
    what = request.match_info.get("what")
    if what not in ("save", "delete"):
        return web.json_response({"error": "bad_request"}, status=400)
    async with request.app.setdefault("calendar_types_lock", asyncio.Lock()):     # one change at a time: one file
        fn = home.calendar_type_save if what == "save" else home.calendar_type_delete
        out = await asyncio.to_thread(fn, runtime, user["username"], body)
    if not out.get("error") and body.get("events") != "count":
        _calendar_changed(request.app)
    return web.json_response(out, status=_energy_status(out))


def _energy_status(out: Dict[str, Any]) -> int:
    err = out.get("error")
    return 200 if not err else 403 if err == "no_calendar" else 400 if err in ("refused", "bad_month", "bad_request") else 503


async def handle_calendar_energy(request: web.Request) -> web.Response:
    """F52 Energy budget, always with the person's own keys (the calendar service checks again):
    GET /api/v2/calendar/energy?month=YYYY-MM — their load a week, for the Calendar screen's load bars (or
    ?from=YYYY-MM&to=YYYY-MM, up to 13 months as {"by_month": {...}}: the months either side, kept ahead);
    POST /api/v2/calendar/energy/check {calendar, start, end, energy, who, id?} — what a change would break, saving
    nothing (the form's warning before saving); POST /api/v2/calendar/energy/rest {start, end, title?} — keep days free."""
    from gateway import home
    user = _user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "calendar_unavailable"}, status=503)
    if request.method == "GET" and request.query.get("from"):
        out = await asyncio.to_thread(home.energy_months, runtime, user["username"], request.query.get("from", ""),
                                      request.query.get("to", ""))
        return web.json_response(out, status=_energy_status(out))
    if request.method == "GET":
        out = await asyncio.to_thread(home.energy_month, runtime, user["username"], request.query.get("month", ""))
        return web.json_response(out, status=_energy_status(out))
    try:
        body = await request.json()
    except ValueError:
        body = None
    body = body if isinstance(body, dict) else {}
    what = request.match_info.get("what")
    if what == "check":
        try:
            args = home.energy_check_args(body)
        except ValueError as e:
            return web.json_response({"error": "refused", "message": str(e)}, status=400)
        out = await asyncio.to_thread(home.energy_call, runtime, user["username"], "energy_check", args)
    elif what == "rest":
        args = {k: str(body[k])[:10] for k in ("start", "end") if body.get(k)}
        if body.get("title"):                       # the + screen's "Keep free" (2 Dec): its own words
            args["title"] = str(body["title"]).strip()[:80]
        out = await asyncio.to_thread(home.energy_call, runtime, user["username"], "protect_rest", args)
        _calendar_changed(request.app)
    else:
        return web.json_response({"error": "not_found"}, status=404)
    return web.json_response(out, status=_energy_status(out))


async def handle_my_energy(request: web.Request) -> web.Response:
    """GET /api/v2/me/energy — your energy budget's rules (Settings › Energy budget), the defaults, and any suggestion from
    your agent. PUT {settings?, suggestion?: "use" | "dismiss"} — only you change them, with your own key."""
    from gateway import home
    user = _user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "calendar_unavailable"}, status=503)
    if request.method == "GET":
        out = await asyncio.to_thread(home.energy_call, runtime, user["username"], "energy_settings", {})
        return web.json_response(out, status=_energy_status(out))
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict) or not ({"settings", "suggestion"} & set(body)) or \
            body.get("suggestion") not in (None, "use", "dismiss") or not isinstance(body.get("settings", {}), dict):
        return web.json_response({"error": "bad_request", "message": "Send {settings} or {suggestion: use|dismiss}."}, status=400)
    args = {k: body[k] for k in ("settings", "suggestion") if body.get(k) is not None}
    out = await asyncio.to_thread(home.energy_call, runtime, user["username"], "set_energy", args)
    _calendar_changed(request.app)
    return web.json_response(out, status=_energy_status(out))


async def handle_email_updates(request: web.Request) -> web.Response:
    """GET /api/v2/me/calendar-email-updates — Settings › Email, "Update events when a later email changes them" (4 Dec):
    ``{on}``, off unless you switched it on. PUT {on: bool} — only you, with your own key; the calendar service keeps it
    and enforces it (a change from a later email otherwise waits as a suggestion on the Calendar screen)."""
    from gateway import home
    user = _user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "calendar_unavailable"}, status=503)
    if request.method == "GET":
        out = await asyncio.to_thread(home.energy_call, runtime, user["username"], "email_updates", {})
        return web.json_response(out, status=_energy_status(out))
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
        return web.json_response({"error": "bad_request", "message": "Send {on: true} or {on: false}."}, status=400)
    out = await asyncio.to_thread(home.energy_call, runtime, user["username"], "set_email_updates", {"on": body["on"]})
    return web.json_response(out, status=_energy_status(out))


async def handle_calendar_drafts(request: web.Request) -> web.Response:
    """GET /api/v2/calendar/drafts — draft events waiting for you (C6), those added on their own this week, and the
    senders you trust. POST /api/v2/calendar/drafts/{id}/{accept|discard|undo} {calendar?}, and
    POST /api/v2/calendar/senders/forget {address}: always with your own editor key."""
    from gateway import home
    user = _user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "calendar_unavailable"}, status=503)
    if request.method == "GET":
        return web.json_response(await asyncio.to_thread(home.drafts, runtime, user["username"]))
    try:
        body = await request.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    action = request.match_info.get("action") or "forget"
    target = request.match_info.get("id") or str(body.get("address") or "")
    if not target or len(target) > 300:
        return web.json_response({"error": "bad_request"}, status=400)
    out = await asyncio.to_thread(home.draft_action, runtime, user["username"], action, target,
                                  str(body.get("calendar") or "")[:40])
    _calendar_changed(request.app)
    if not out.get("error") and action in ("accept", "discard"):     # answered: its alert leaves the phone at once
        from gateway import push
        await push.take_back(request.app, user["username"], [f"n-draft:{target}"[:120]])
    return web.json_response(out, status=200 if not out.get("error") else 409 if out["error"] == "refused" else 503)


async def handle_calendar_history(request: web.Request) -> web.Response:
    """GET /api/v2/calendar/history[?calendar=<key>][&before=<id>] — what was added, changed, moved or removed in the
    calendars you see, newest first, with who did it: always with your own editor key, so never a calendar you know
    only the busy times of."""
    from gateway import home
    user = _user(request)
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if runtime is None:
        return web.json_response({"error": "calendar_unavailable"}, status=503)
    try:
        before = max(0, int(request.query.get("before") or 0))
    except ValueError:
        before = 0
    out = await asyncio.to_thread(home.calendar_history, runtime, user["username"], str(request.query.get("calendar") or "")[:40], before)
    return web.json_response(out, status=200 if not out.get("error") else 409 if out["error"] == "refused" else 503)


async def handle_home_lights(request: web.Request) -> web.Response:
    """GET /api/v2/home/lights — rooms, how many lights are on, and each room's scenes; POST {targets, on,
    brightness?, rgb? | kelvin?} switches them (a colour or white only reaches the lights that can take it);
    POST {scene, room} sets one of a room's scenes.
    Through the house service as the household agent (or your own), with its limits."""
    from gateway import home
    user = _user(request)
    agents = await _visible_agents(request, user["username"])
    name = home.house_agent(agents, user["username"])
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    from gateway import households as hh
    if not hh.ha_ready(getattr(runtime, "env", None) or os.environ):
        # No Home Assistant on this machine at all (12 Dec, a clean install): Home says so, not that no agent can.
        return web.json_response({"error": "no_ha"})
    if not name or runtime is None:
        return web.json_response({"error": "no_house"})
    if request.method == "POST":
        try:
            body = await request.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and "scene" in body:      # one of a room's saved scenes (6 Dec): {scene, room}
            scene, room = body.get("scene"), body.get("room")
            if not (isinstance(scene, str) and isinstance(room, str) and scene.strip() and room.strip()
                    and len(scene) <= 80 and len(room) <= 60):
                return web.json_response({"error": "bad_request"}, status=400)
            out = await asyncio.to_thread(home.set_scene, runtime, name, scene.strip(), room.strip())
            if out.get("error"):
                return web.json_response(out, status=502)
            return web.json_response(await asyncio.to_thread(home.lights, runtime, name))
        try:
            targets = [str(t)[:60] for t in body["targets"]][:20]
            on = body["on"]
            level = body.get("brightness")
            if not targets or not isinstance(on, bool):
                raise ValueError
            if level is not None and (isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= 100):
                raise ValueError
            # A colour (three 0-255) or a white (kelvin, 2000 warm to 6500 cool), with on: true, never both (4 Dec).
            rgb, kelvin = body.get("rgb"), body.get("kelvin")
            if rgb is not None and not (isinstance(rgb, list) and len(rgb) == 3 and all(
                    isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in rgb)):
                raise ValueError
            if kelvin is not None and (isinstance(kelvin, bool) or not isinstance(kelvin, int) or not 2000 <= kelvin <= 6500):
                raise ValueError
            if (rgb is not None or kelvin is not None) and (on is not True or (rgb is not None and kelvin is not None)):
                raise ValueError
        except (ValueError, KeyError, TypeError, AttributeError):
            return web.json_response({"error": "bad_request"}, status=400)
        out = await asyncio.to_thread(home.set_lights, runtime, name, targets, on, None, level, rgb, kelvin)
        if out.get("error"):
            return web.json_response(out, status=502)
    return web.json_response(await asyncio.to_thread(home.lights, runtime, name))


def _prepared_lists():
    """F50: lists kept by Logos for a household without Home Assistant (gateway/prepared_lists.py)."""
    from gateway import prepared_lists
    return prepared_lists


async def handle_home_lists(request: web.Request) -> web.Response:
    """GET /api/v2/home/lists — the lists this person keeps on Home, as they are now, in the order of their Lists
    screen (4 Dec; before: every shared list). The shared ones are read as before (the household's agent, in Home
    Assistant, or the ones Logos keeps). A personal list is read only when its owner chose it for Home, and only
    through their own agent's house key, exactly as the Lists screen reads it: the house service gives a personal list
    to its owner's agent and to nobody else, so it can reach no one else's Home. Each list says its ``kind``."""
    from gateway import home
    user = _user(request)
    prefs = await asyncio.to_thread(prefs_of, user["id"])
    agents = await _visible_agents(request, user["username"])
    name = home.house_agent(agents, user["username"])
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if not name or runtime is None:
        prepared = await asyncio.to_thread(_prepared_lists().get, runtime, user["username"], False)   # F50
        if not prepared or prepared.get("error") or not isinstance(prepared.get("lists"), list):
            return web.json_response(prepared or {"error": "no_house"})
        return web.json_response({**prepared, **home_lists_of(prefs, prepared["lists"], [])})
    out = await asyncio.to_thread(home.lists, runtime, name)
    if out.get("error") or not isinstance(out.get("lists"), list):
        return web.json_response(out)
    mine: List[Dict[str, Any]] = []
    if wants_personal_on_home(prefs):
        own, personal = home.lists_agent(agents, user["username"])
        if own and personal:
            got = await asyncio.to_thread(home.all_lists, runtime, own)
            mine = [{"name": l["name"], "id": l.get("id", ""),
                     "items": [{k: i.get(k, "") for k in ("text", "due", "details")} for i in l.get("items") or [] if not i.get("done")]}
                    for l in got.get("lists") or [] if l.get("kind") == "personal"]
    return web.json_response({**out, **home_lists_of(prefs, out["lists"], mine)})


async def handle_home_lists_tick(request: web.Request) -> web.Response:
    """POST /api/v2/home/lists/tick {list, item, done?} — tick an item off a shared list in Home Assistant, or
    (done: false) put it back. Through the house service as the household agent (or your own), with its limits."""
    from gateway import home
    user = _user(request)
    try:
        body = await request.json()
        list_name, item = str(body["list"]).strip()[:80], str(body["item"]).strip()[:200]
        done = body.get("done", True)
        if not list_name or not item or not isinstance(done, bool):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return web.json_response({"error": "bad_request"}, status=400)
    agents = await _visible_agents(request, user["username"])
    name = home.house_agent(agents, user["username"])
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    if not name or runtime is None:
        out = await asyncio.to_thread(_prepared_lists().apply, runtime, user["username"], "tick" if done else "untick",
                                      {"list": list_name, "items": [item]})                    # F50
        if out is None:
            return web.json_response({"error": "no_house"}, status=503)
        return web.json_response(out, status=200 if out.get("ok") else 409)
    out = await asyncio.to_thread(home.tick_item, runtime, name, list_name, item, done)
    return web.json_response(out, status=200 if out.get("ok") else 409)


async def handle_lists(request: web.Request) -> web.Response:
    """GET /api/v2/lists — the Lists screen (28 Nov): your personal lists and the shared ones, ticked items too.
    ``personal`` says whether you have personal lists (your own agent works the lists)."""
    from gateway import home
    user = _user(request)
    agents = await _visible_agents(request, user["username"])
    name, personal = home.lists_agent(agents, user["username"])
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    others = await asyncio.to_thread(housemates, runtime, user["username"])
    if not name or runtime is None:
        prepared = await asyncio.to_thread(_prepared_lists().get, runtime, user["username"])      # F50
        return web.json_response({**prepared, "personal": False, "others": others} if prepared else
                                 {"error": "no_lists", "personal": False, "lists": []})
    out = await asyncio.to_thread(home.all_lists, runtime, name)
    return web.json_response({**out, "personal": personal, "others": others})


def housemates(runtime: Any, username: str) -> List[str]:
    """Blocking: the first names of the others in this person's household, for the Lists screen's words ("Sam and
    you see it", 4 Dec: not "you both", whatever the number). Only their own household's; [] when unknown."""
    try:
        from gateway import households as hh
        from gateway.households_api import agents_of
        from gateway.permission_notices import members_of
        agents = agents_of(runtime)
        homes = hh.homes(runtime.env, agents)
        hid = (homes or {}).get(username)
        if homes is not None and not hid:
            return []
        out = []
        for who in members_of(runtime.env, agents, hid):
            if who == username:
                continue
            row = auth_db.get_user_by_username(who)
            if not row or row.get("status", "active") != "active":
                continue
            out.append((str(row.get("display_name") or "").strip() or who).split()[0])
        return sorted(out, key=str.casefold)[:12]
    except Exception:
        return []


async def handle_lists_change(request: web.Request) -> web.Response:
    """POST /api/v2/lists/{action} (add, tick, untick, change, reorder, remove, create, move, delete, rename) — one change on the Lists
    screen, through your own agent's house key with exactly its rights (or the shared agent's, for shared lists)."""
    from gateway import home
    user = _user(request)
    action = request.match_info["action"]
    try:
        body = await request.json()
    except ValueError:
        body = None
    agents = await _visible_agents(request, user["username"])
    name, personal = home.lists_agent(agents, user["username"])
    runtime = agent_chat.runtime_of(request.app.get("sandbox_backend"))
    try:
        args = home.list_args(action, body if isinstance(body, dict) else {}, personal)
    except ValueError as e:
        return web.json_response({"error": "refused", "message": str(e)}, status=400)
    if not name or runtime is None:
        out = await asyncio.to_thread(_prepared_lists().apply, runtime, user["username"], action, args)    # F50
        if out is None:
            return web.json_response({"error": "no_lists", "message": "Lists are not set up."}, status=503)
        if out.get("ok") and action in ("delete", "rename"):
            auth_db.write_audit_log(user["id"], f"list_{action}", target_type="list", target_id=args["name"][:40],
                                    ip_address=request.remote)
        return web.json_response(out, status=200 if out.get("ok") else 409)
    out = await asyncio.to_thread(home.list_change, runtime, name, action, args)
    if not out.get("error") and action in ("move", "delete", "rename"):
        auth_db.write_audit_log(user["id"], f"list_{action}", target_type="list", target_id=args["name"][:40],
                                ip_address=request.remote)
    if not out.get("error") and action == "rename" and out.get("kind") == "shared" and out.get("renamed_from"):
        # The routines that add to it go on adding to it (9 Dec: a step holds the list's name).
        from gateway import routines_api
        n = await asyncio.to_thread(routines_api.list_renamed, request.app, runtime, user["username"],
                                    str(out["renamed_from"]), str(out.get("list") or args["new_name"]))
        if n:
            out["routines_updated"] = n
            out["note"] = (f"“{out['renamed_from']}” is “{out.get('list') or args['new_name']}” now, and in the "
                           f"{'routine that adds' if n == 1 else f'{n} routines that add'} to it.")
    return web.json_response(out, status=200 if not out.get("error") else 409 if out["error"] == "refused" else 503)


def weather_places_of(prefs: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The places Home's Weather shows, in your order: ``weather_places``, else the one ``weather_place`` chosen before."""
    if isinstance(prefs.get("weather_places"), list):
        return list(prefs["weather_places"])
    return [prefs["weather_place"]] if prefs.get("weather_place") else []


async def weather_for(places: List[Mapping[str, Any]], cache: Dict[Any, Any], fetch=None) -> List[Dict[str, Any]]:
    """Each place's now, today and tomorrow (``{"place", "lat", "lon", ...}``, or ``{"place", "error"}``), asked at once."""
    from gateway import home
    fetch = fetch or home.weather

    async def one(place: Mapping[str, Any]) -> Dict[str, Any]:
        key = (round(float(place["lat"]), 2), round(float(place["lon"]), 2))
        base = {"place": place["name"], "lat": key[0], "lon": key[1]}
        if key in cache and time.time() - cache[key][0] < WEATHER_CACHE_SECONDS:
            return {**cache[key][1], **base}
        try:
            out = await asyncio.to_thread(fetch, *key)
        except Exception:
            return {**base, "error": "weather_unavailable"}
        cache[key] = (time.time(), out)
        return {**out, **base}
    return list(await asyncio.gather(*(one(p) for p in places)))


async def handle_weather(request: web.Request) -> web.Response:
    """GET /api/v2/weather — today and tomorrow in each place you chose (``weather_places``), in your order.

    ``{"places": [...]}``, with the first place's numbers also at the top (as before there was more than one)."""
    user = _user(request)
    places = weather_places_of(await asyncio.to_thread(prefs_of, user["id"]))
    if not places:
        return web.json_response({"error": "no_place", "places": []})
    out = await weather_for(places, request.app.setdefault("weather_cache", {}))
    first = out[0]
    top = {"error": "weather_unavailable", "place": first["place"]} if first.get("error") else first
    return web.json_response({**top, "places": out})


async def handle_weather_places(request: web.Request) -> web.Response:
    """GET /api/v2/weather/places?q=Exampleton — places to pick from (name, rounded lat/lon)."""
    from gateway import home
    _user(request)
    q = (request.query.get("q") or "").strip()
    if len(q) < 2:
        return web.json_response({"places": []})
    try:
        return web.json_response({"places": await asyncio.to_thread(home.places, q)})
    except Exception:
        return web.json_response({"error": "places_unavailable", "places": []})


def register(app: web.Application) -> None:
    from gateway.auth.middleware import require_csrf
    app.router.add_get("/api/v2/notifications", handle_notifications)
    app.router.add_get("/api/v2/notifications/settings", handle_notification_settings)
    app.router.add_post("/api/v2/notifications/seen", require_csrf(handle_notifications_seen))
    app.router.add_post("/api/v2/notifications/read", require_csrf(handle_notifications_read))
    app.on_startup.append(_watch_ai)
    from gateway import notify_watch          # phone alerts for calendar suggestions, birthdays, problems (30 Nov)
    app.on_startup.append(notify_watch.start)
    from gateway import agent_revive          # a crashed agent is started again, once (19 Dec)
    app.on_startup.append(agent_revive.start)
    from gateway import skills_share_offers   # Logos suggests sharing a skill an agent keeps using (16 Dec)
    app.on_startup.append(skills_share_offers.start)
    from gateway import calendar_alerts       # event alerts and reminders, at their time (2 Dec)
    app.on_startup.append(calendar_alerts.start)
    from gateway import model_pc_watch        # the model PC's watcher went quiet (11 Dec)
    app.on_startup.append(model_pc_watch.start)
    app.router.add_post("/api/v2/agents/{name}/voice", require_csrf(handle_voice))
    app.router.add_get("/api/v2/agents/{name}/voice/{job}", handle_voice_job)
    app.router.add_get("/api/v2/agents/{name}/status", handle_agent_status)
    app.router.add_post("/api/v2/agents/{name}/jobs/{job}/cancel", require_csrf(handle_job_cancel))
    app.router.add_get("/api/v2/agents/{name}/jobs/{job}", handle_job_detail)
    app.router.add_post("/api/v2/agents/{name}/jobs/{job}/edit", require_csrf(handle_job_edit))
    app.router.add_get("/api/v2/agents/{name}/job-places", handle_job_places)
    app.router.add_post("/api/v2/agents/{name}/jobs/{job}/place", require_csrf(handle_job_place))
    app.router.add_post("/api/v2/agents/{name}/jobs/{job}/{action}", require_csrf(handle_job_action))
    app.router.add_get("/api/v2/agents/{name}/routines", handle_routines)
    app.router.add_get("/api/v2/agents/{name}/timeline", handle_timeline)
    from gateway import agent_figures                              # the agent at a glance (7 Dec)
    app.router.add_get("/api/v2/agents/{name}/figures", agent_figures.handle_figures)
    app.router.add_get("/api/v2/failure-digest", handle_failure_digest)
    app.router.add_put("/api/v2/agents/{name}/routines", require_csrf(handle_routines))
    app.router.add_get("/api/v2/activity", handle_activity)
    app.router.add_get("/api/v2/home", handle_home)
    app.router.add_get("/api/v2/home/coming", handle_home_coming)
    app.router.add_get("/api/v2/calendar", handle_calendar)
    app.router.add_get("/api/v2/calendar/drafts", handle_calendar_drafts)
    app.router.add_get("/api/v2/calendar/history", handle_calendar_history)
    app.router.add_post("/api/v2/calendar/drafts/{id}/{action}", require_csrf(handle_calendar_drafts))
    app.router.add_post("/api/v2/calendar/senders/forget", require_csrf(handle_calendar_drafts))
    app.router.add_get("/api/v2/calendar/energy", handle_calendar_energy)                # F52
    app.router.add_post("/api/v2/calendar/energy/{what}", require_csrf(handle_calendar_energy))
    app.router.add_get("/api/v2/calendar/types", handle_calendar_types)                  # event types (3 Dec)
    app.router.add_post("/api/v2/calendar/types/{what}", require_csrf(handle_calendar_types))
    app.router.add_post("/api/v2/calendar/{action}", require_csrf(handle_calendar_change))
    app.router.add_get("/api/v2/home/lights", handle_home_lights)
    app.router.add_post("/api/v2/home/lights", require_csrf(handle_home_lights))
    app.router.add_get("/api/v2/home/lists", handle_home_lists)
    app.router.add_post("/api/v2/home/lists/tick", require_csrf(handle_home_lists_tick))
    app.router.add_get("/api/v2/lists", handle_lists)
    app.router.add_post("/api/v2/lists/{action}", require_csrf(handle_lists_change))
    app.router.add_get("/api/v2/weather", handle_weather)
    app.router.add_get("/api/v2/weather/places", handle_weather_places)
    app.router.add_get("/api/v2/model", handle_model)
    app.router.add_get("/api/v2/models", handle_models)
    app.router.add_get("/api/v2/models/local", handle_local_model)
    app.router.add_get("/api/v2/models/progress", handle_model_progress)
    app.router.add_get("/api/v2/models/queue", handle_model_queue)
    app.router.add_post("/api/v2/models/queue/stop", handle_model_queue_stop)
    app.router.add_get("/api/v2/advisor", handle_advisor)
    app.router.add_post("/api/v2/advisor/ask", require_csrf(handle_advisor_ask))
    app.router.add_post("/api/v2/advisor/local", require_csrf(handle_advisor_local))
    app.router.add_post("/api/v2/advisor/{rid}/{action}", require_csrf(handle_advisor_decide))
    app.router.add_post("/api/v2/advisor-budget/{action}", require_csrf(handle_advisor_budget))
    app.router.add_post("/api/v2/advisor-budget/{person}/{action}", require_csrf(handle_advisor_budget))
    app.router.add_post("/api/v2/models/local/{action}", require_csrf(handle_local_model_action))
    from gateway import brain_api               # listing (ETag), changes, page, search, backlinks, pins (4 Dec); saving (5 Dec)
    brain_api.register(app)
    app.router.add_post("/api/v2/agents/{name}/brain/reformat", require_csrf(handle_brain_reformat))
    app.router.add_get("/api/v2/noticeboard", handle_noticeboard)
    app.router.add_post("/api/v2/noticeboard/{id}/answer", require_csrf(handle_noticeboard_answer))
    app.router.add_get("/api/v2/me", handle_me)
    app.router.add_put("/api/v2/me/look", require_csrf(handle_set_look))
    app.router.add_put("/api/v2/me/prefs", require_csrf(handle_set_prefs))
    app.router.add_get("/api/v2/me/energy", handle_my_energy)                            # F52
    app.router.add_put("/api/v2/me/energy", require_csrf(handle_my_energy))
    app.router.add_get("/api/v2/me/calendar-email-updates", handle_email_updates)       # 4 Dec
    app.router.add_put("/api/v2/me/calendar-email-updates", require_csrf(handle_email_updates))
    app.router.add_put("/api/v2/agents/{name}/colour", require_csrf(handle_agent_colour))
    app.router.add_get("/api/v2/agents", handle_agents)
    app.router.add_get("/api/v2/agents/{name}/conversations", handle_conversations)
    app.router.add_get("/api/v2/agents/{name}/steps", handle_reply_steps)
    app.router.add_get("/api/v2/agents/{name}/reply-notes", handle_reply_problems)
    app.router.add_get("/api/v2/agents/{name}/tool-problems", handle_reply_problems)
    app.router.add_get("/api/v2/agents/{name}/conversations/{sid}", handle_conversation_messages)
