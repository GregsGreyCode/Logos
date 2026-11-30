"""Muting notifications by kind (Greg, 30 Nov: "muting abilities in the app for different kinds of notifications").

Each person (each dashboard login) chooses, per kind of notification, how much it may interrupt:

  * ``alert``  - shown in Notifications and sent to their phones (the default, as before);
  * ``quiet``  - shown in Notifications and counted on the bell, but no phone alert;
  * ``off``    - not shown, not counted, no phone alert.

Kinds that never reach a phone today have only ``show`` and ``off``. Some kinds can never be ``off``
(only quiet): a safety alert (someone at the speaker said they were you), and anything an agent is
blocked on until the person answers (a site it wants to reach, a request waiting on them).

The Agent conversations feed (what the agents tell and ask each other, ``#/noticeboard/log``) has its own
switches, per noticeboard message kind: ``show`` or ``off``. A request waiting on this person always shows.

A do-not-disturb (``notify_mute_until``) holds back every phone alert until then, apart from the kinds that
cannot be switched off.

Everything is kept with the person's login, in ``user_settings.ui_prefs`` (dashboard_api.prefs_of), so it
follows them between devices; the server filters the feeds and the phone alerts, so every screen agrees.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, Iterable, List, Mapping, Optional

logger = logging.getLogger(__name__)

ALERT, QUIET, OFF, SHOW = "alert", "quiet", "off", "show"
PUSHED = (ALERT, QUIET, OFF)
SHOWN = (SHOW, OFF)

# The list as the person sees it, in this order. ``levels``: the choices it has, in the order shown; ``default``:
# the one used until the person chooses (else the first);
# ``locked``: why it cannot be switched off (only for a kind that cannot); ``always``: safety, or an agent blocked
# on the person, so a do-not-disturb lets it through too.
GROUPS: List[Dict[str, Any]] = [
    {"id": "agent_messages", "name": "Messages from your agents",
     "text": "Replies, briefings and reminders your agents send you.", "levels": PUSHED},
    {"id": "people_messages", "name": "Messages from people",
     "text": "Direct and group messages from the people in your household. Quiet: they wait in Chat.",
     "levels": (ALERT, QUIET), "locked": "They always stay in Chat."},
    {"id": "requests", "name": "Requests waiting on you",
     "text": "An agent asks you to accept, answer or confirm something.",
     "levels": (ALERT, QUIET), "locked": "An agent waits for your answer.", "always": True},
    {"id": "network", "name": "Sites an agent wants to reach",
     "text": "An agent was stopped from opening a website and needs your yes or no.",
     "levels": (ALERT, QUIET), "locked": "The agent is stuck until you answer.", "always": True},
    {"id": "speaker", "name": "Someone at the speaker said they were you",
     "text": "Their voice did not match yours, so they were treated as a guest.",
     "levels": (ALERT, QUIET), "locked": "A safety alert: you should always know.", "always": True},
    {"id": "voice", "name": "Your voice print",
     "text": "The speaker starts recognising your voice, or goes back to learning it.", "levels": PUSHED},
    {"id": "calendar_suggestions", "name": "Calendar suggestions",
     "text": "Your agent found an event (in an email, say) and waits for your Add or Discard on the Calendar.",
     "levels": PUSHED},
    {"id": "birthdays", "name": "Birthdays",
     "text": "A birthday or anniversary today or tomorrow, from the household's calendars you can see. "
             "Shown in Notifications; your phone stays quiet, unless you choose Alert (then after your morning starts).",
     "levels": PUSHED, "default": QUIET},
    # Greg, 30 Nov: a phone alert is optional for these two; Quiet (no alert) is as it was. One alert per new
    # problem, never one per refresh.
    {"id": "agent_problems", "name": "Problems with an agent",
     "text": "An agent is not running, the AI computer is off, or a phone is behind on a brain.",
     "levels": PUSHED, "default": QUIET},
    {"id": "homelab", "name": "Homelab alerts",
     "text": "A Home widget needs a look: a service down, a disk full.", "levels": PUSHED, "default": QUIET},
    {"id": "brain", "name": "Brain changes",
     "text": "Pages your agents changed, and pages with two copies to tidy up.", "levels": SHOWN},
    {"id": "updates", "name": "Logos updates",
     "text": "A new version of Logos is ready to install.", "levels": SHOWN, "admin": True},
]
GROUP = {g["id"]: g for g in GROUPS}

# What each Notifications item's ``kind`` belongs to. A kind not listed is always shown and alerts (the default).
FEED_KIND = {
    "chat": "agent_messages",
    "rename": "requests", "rename_done": "requests", "advisor": "requests", "budget": "requests",
    "homelab": "requests", "homelab_done": "requests",          # F27: a homelab change waiting for an admin
    "network": "network", "network_done": "network",
    "speaker_claim": "speaker",
    "voiceprint": "voice",
    "agent_down": "agent_problems", "ai": "agent_problems", "sync": "agent_problems",
    "widget": "homelab",
    "calendar_draft": "calendar_suggestions", "birthday": "birthdays",
    "brain": "brain", "conflict": "brain",
    "logos-update": "updates",
}

# The Agent conversations feed: the noticeboard's message kinds (gateway/noticeboard.py KINDS). Answers are
# shown on the request they answer, so they follow it.
CONVERSATIONS: List[Dict[str, str]] = [
    {"id": "fyi", "name": "Things agents tell each other", "text": "News one agent passes to another; no answer expected."},
    {"id": "question", "name": "Questions", "text": "One agent asks another, or its person, something."},
    {"id": "reminder", "name": "Reminders", "text": "One agent asks another to remind its person of something."},
    {"id": "shared_change", "name": "Shared changes", "text": "An agent asks to change something in the household brain."},
]
CONVERSATION_KINDS = tuple(c["id"] for c in CONVERSATIONS)

MUTE_MAX_SECONDS = 2 * 86400          # a do-not-disturb ends within two days
MORNING_DEFAULT = "07:00"             # "Until tomorrow morning", and when birthday alerts may arrive
# When the person's morning starts (Greg, 30 Nov): weekdays (Mon-Fri) and weekends (Sat-Sun) apart.
MORNING_KEYS = {"weekday": "morning_time", "weekend": "morning_time_weekend"}
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# Homelab alerts, one line per Home widget that can raise a problem (Greg, 30 Nov): "widget:<id>" in
# notify_levels; a widget not chosen follows the Homelab alerts line.
WIDGET_PREFIX = "widget:"


def _widget(key: Any) -> bool:
    if not isinstance(key, str) or not key.startswith(WIDGET_PREFIX):
        return False
    from gateway.widgets import PROBLEM_KINDS
    return key[len(WIDGET_PREFIX):] in PROBLEM_KINDS


def item_group(item: Mapping[str, Any]) -> Optional[str]:
    """What a Notifications item is muted by: its kind's group, or its own widget's line."""
    group = FEED_KIND.get(str(item.get("kind") or ""))
    if group == "homelab" and str(item.get("id") or "").startswith("widget-"):
        return WIDGET_PREFIX + str(item["id"])[len("widget-"):]
    return group


def default_of(g: Mapping[str, Any]) -> str:
    return g.get("default") or g["levels"][0]


def _allowed(g: Mapping[str, Any], v: Any) -> bool:
    # "show" was the choice of a kind that had only Show / Off before it could alert (30 Nov): it reads as Quiet.
    return isinstance(v, str) and (v in g["levels"] or (v == SHOW and QUIET in g["levels"]))


def valid(key: str, value: Any) -> Optional[bool]:
    """Whether ``value`` may be kept under ``key``; None when the key is not one of these."""
    if key == "notify_levels":
        return (isinstance(value, dict) and len(value) <= len(GROUPS) + 20
                and all(k in GROUP and _allowed(GROUP[k], v) or (_widget(k) and v in PUSHED) for k, v in value.items()))
    if key == "conversations_off":
        return (isinstance(value, list) and len(set(value)) == len(value)
                and all(isinstance(k, str) and k in CONVERSATION_KINDS for k in value))
    if key == "notify_mute_until":
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and 0 <= value <= time.time() + MUTE_MAX_SECONDS)
    if key in MORNING_KEYS.values():
        return isinstance(value, str) and bool(_HHMM.match(value))
    return None


def morning_time(prefs: Mapping[str, Any], weekend: bool = False) -> str:
    v = prefs.get(MORNING_KEYS["weekend" if weekend else "weekday"])
    return v if isinstance(v, str) and _HHMM.match(v) else MORNING_DEFAULT


def morning_on(prefs: Mapping[str, Any], day: Any) -> str:
    """The person's morning on that date: the weekend's on Saturday and Sunday."""
    return morning_time(prefs, weekend=day.weekday() >= 5)


def level(prefs: Mapping[str, Any], group: Optional[str]) -> str:
    """The level the person chose for ``group``; its default when they chose none, or when the group is unknown."""
    if isinstance(group, str) and group.startswith(WIDGET_PREFIX):
        chosen = prefs.get("notify_levels", {}).get(group) if isinstance(prefs.get("notify_levels"), dict) else None
        return chosen if chosen in PUSHED else level(prefs, "homelab")
    g = GROUP.get(group or "")
    if g is None:
        return ALERT
    chosen = (prefs.get("notify_levels") or {}).get(group) if isinstance(prefs.get("notify_levels"), dict) else None
    if chosen == SHOW and QUIET in g["levels"]:
        return QUIET
    return chosen if chosen in g["levels"] else default_of(g)


def muted_until(prefs: Mapping[str, Any], now: Optional[float] = None) -> float:
    until = prefs.get("notify_mute_until")
    if not isinstance(until, (int, float)) or isinstance(until, bool):
        return 0.0
    return float(until) if float(until) > (now or time.time()) else 0.0


def unmutable(group: Optional[str]) -> bool:
    """Safety, or an agent blocked on the person: never Off, and a do-not-disturb lets it through."""
    return bool(GROUP.get(group or "", {}).get("always"))


def should_push(prefs: Mapping[str, Any], group: Optional[str], now: Optional[float] = None) -> bool:
    """A phone alert of this group, for this person: only at "alert", and not during a do-not-disturb
    (which never holds back what cannot be switched off)."""
    if level(prefs, group) != ALERT:
        return False
    return unmutable(group) or not muted_until(prefs, now)


def hidden_groups(prefs: Mapping[str, Any]) -> List[str]:
    return [g["id"] for g in GROUPS if level(prefs, g["id"]) == OFF]


def filter_items(items: Iterable[Mapping[str, Any]], prefs: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    """Notifications without the kinds switched off. A kind that is not known stays."""
    return [i for i in items if level(prefs, item_group(i)) != OFF]


def filter_log(log: Iterable[Mapping[str, Any]], waiting: Iterable[Mapping[str, Any]],
               prefs: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    """The Agent conversations feed without the kinds switched off; a request waiting on this person stays."""
    off = prefs.get("conversations_off") if isinstance(prefs.get("conversations_off"), list) else []
    if not off:
        return list(log)
    keep = {m.get("id") for m in waiting}
    return [m for m in log if m.get("kind") not in off or m.get("id") in keep]


def settings_for(prefs: Mapping[str, Any], is_admin: bool, now: Optional[float] = None,
                 widgets: Iterable[Any] = ()) -> Dict[str, Any]:
    """What Settings › Notifications shows: each kind with its choices and what is chosen now."""
    groups = []
    for g in GROUPS:
        if g.get("admin") and not is_admin:
            continue
        groups.append({"id": g["id"], "name": g["name"], "text": g["text"], "levels": list(g["levels"]),
                       "level": level(prefs, g["id"]), "locked": g.get("locked") if OFF not in g["levels"] else None})
        if g["id"] == "homelab":
            # one line each for the widgets set up here that can raise a problem (widgets.problem_widgets)
            groups[-1]["widgets"] = [{"id": WIDGET_PREFIX + kid, "widget": kid, "name": name, "levels": list(PUSHED),
                                      "level": level(prefs, WIDGET_PREFIX + kid)} for kid, name in widgets]
    off = prefs.get("conversations_off") if isinstance(prefs.get("conversations_off"), list) else []
    conversations = [{**c, "level": OFF if c["id"] in off else SHOW} for c in CONVERSATIONS]
    return {"groups": groups, "conversations": conversations, "mute_until": muted_until(prefs, now) or None,
            "morning_time": morning_time(prefs), "morning_time_weekend": morning_time(prefs, weekend=True)}


def prefs_of_username(username: str) -> Dict[str, Any]:
    """The person's options, by login name (push sends by name). Empty when they cannot be read."""
    try:
        from gateway.auth import db as auth_db
        from gateway.dashboard_api import prefs_of
        user = auth_db.get_user_by_username(username) if username else None
        return prefs_of(str(user["id"])) if user else {}
    except Exception:                                    # pragma: no cover - a lookup that fails keeps the defaults
        logger.warning("notifications: could not read %s's choices", username, exc_info=True)
        return {}


def wants_push(username: str, group: str, now: Optional[float] = None) -> bool:
    return should_push(prefs_of_username(username), group, now)
