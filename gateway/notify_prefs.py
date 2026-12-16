"""Muting notifications by kind (30 Nov: "muting abilities in the app for different kinds of notifications").

Each person (each dashboard login) chooses, per kind of notification, how much it may interrupt:

  * ``alert``  - shown in Notifications and sent to their phones (the default, as before);
  * ``quiet``  - shown in Notifications and counted on the bell, but no phone alert;
  * ``off``    - not shown, not counted, no phone alert.

Kinds that never reach a phone today have only ``show`` and ``off``. Some kinds can never be ``off``
(only quiet): a safety alert (someone at the speaker said they were you), and anything an agent is
blocked on until the person answers (a site it wants to reach, a request waiting on them).

The Agent conversations feed (what the agents tell and ask each other, ``#/noticeboard/log``, opened from
Settings › Notifications, not from the Notifications page) has its own switches, per noticeboard message kind: ``show`` or ``off``. A request waiting on this person always shows.
Agents talking among themselves never reaches Notifications or a phone (14 Dec); the one exception is a shared change
that was made, shown in Notifications as the change itself, so the Shared changes switch governs that too.

A do-not-disturb (``notify_mute_until``) holds back every phone alert until then, apart from the kinds that
cannot be switched off.

One chat can be muted on its own (1 Dec; ``chat_mutes``): ``{room id: {"mode": "all"|"mentions", "until": t}}``,
``until`` 0 meaning until the person turns it back on. ``mentions``: only a message that names them or answers them
still alerts (chat_allows). It holds back only that chat's message alerts (push.py handle_notify): what reaches
Notifications (a request waiting on them, say) follows the kinds above. A timed mute ends by itself (an entry past
its time is ignored, and dropped the next time the list is saved).

Everything is kept with the person's login, in ``user_settings.ui_prefs`` (dashboard_api.prefs_of), so it
follows them between devices; the server filters the feeds and the phone alerts, so every screen agrees.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Union

logger = logging.getLogger(__name__)

ALERT, QUIET, OFF, SHOW = "alert", "quiet", "off", "show"
PUSHED = (ALERT, QUIET, OFF)
SHOWN = (SHOW, OFF)

# The list as the person sees it, in this order. ``levels``: the choices it has, in the order shown; ``default``:
# the one used until the person chooses (else the first);
# ``locked``: why it cannot be switched off (only for a kind that cannot); ``always``: safety, or an agent blocked
# on the person, so a do-not-disturb lets it through too. ``short``: the one line Settings shows when ``text`` is longer
# (the whole text is behind the row's ⓘ, or in the side panel on a desktop).
GROUPS: List[Dict[str, Any]] = [
    {"id": "agent_messages", "name": "Messages from your agents",
     "text": "Replies, briefings and reminders your agents send you.", "levels": PUSHED},
    # 2 Dec: muting the exchanges at the house speaker that logos-speaker-chat posts in an agent's chat.
    # Who gets a phone alert: speaker_chat_alerts (push.py). Off also leaves them out of Notifications (notify.js);
    # a message in a chat cannot be taken out of the chat, so it stays there.
    {"id": "speaker_chat", "name": "At the house speaker",
     "short": "Others talking to the speaker, posted in the agent's chat.",
     "text": "Someone else talking to the house speaker: the exchange is posted in the agent's chat. What you say "
             "there never alerts your phone (you were there), except an answer that came too late to be spoken. "
             "Off: no alert at all, not even that, and not in Notifications; it stays in the chat.",
     "levels": PUSHED, "default": QUIET},
    {"id": "people_messages", "name": "Messages from people",
     "short": "Direct and group messages from your household.",
     "text": "Direct and group messages from the people in your household. Quiet: they wait in Chat.",
     "levels": (ALERT, QUIET), "locked": "They always stay in Chat."},
    {"id": "requests", "name": "Requests waiting on you",
     "text": "An agent asks you to accept, answer or confirm something.",
     "levels": (ALERT, QUIET), "locked": "An agent waits for your answer.", "always": True},
    {"id": "network", "name": "Sites an agent wants to reach",
     "short": "An agent needs your yes or no to open a website.",
     "text": "An agent was stopped from opening a website and needs your yes or no.",
     "levels": (ALERT, QUIET), "locked": "The agent is stuck until you answer.", "always": True},
    {"id": "speaker", "name": "Someone at the speaker said they were you",
     "short": "Their voice did not match yours; they were treated as a guest.",
     "text": "Their voice did not match yours, so they were treated as a guest.",
     "levels": (ALERT, QUIET), "locked": "A safety alert: you should always know.", "always": True},
    # 4 Dec: whoever manages Logos changed what this person's agent may do (gateway/permission_notices.py). It is
    # about their own agent, so it can be made quiet but never switched off; not urgent, so a pause holds it back.
    # Also (4 Dec): someone else changed your agent's settings (instructions, model, names), or stopped or started it.
    {"id": "permissions", "name": "Changes to your agents",
     "short": "Someone else changed your agent, what it may do, or stopped it.",
     "text": "Someone else changed one of your agents: what it may do (Settings › Permissions: what changed, and from "
             "what to what), its instructions, model or names (what kind of change, not the words), or stopped or "
             "started it.",
     "levels": (ALERT, QUIET), "locked": "It is about your own agent: you should always know."},
    # 4 Dec: someone else reset your password, or changed your role (Logos admin, household admin), from People
    # (gateway/account_notices.py). About your own sign-in: Quiet at most, never Off.
    {"id": "account", "name": "Changes to your account",
     "short": "Your password was reset, or your role changed.",
     "text": "Someone else reset your password, made you a Logos admin or an ordinary member, or made you your "
             "household's admin or no longer. It says who, and nothing else. Also: someone needs adding to the Logos "
             "app at Spotify that you made.",
     "levels": (ALERT, QUIET), "locked": "It is about your own sign-in: you should always know."},
    {"id": "voice", "name": "Your voice print",
     "text": "The speaker starts recognising your voice, or goes back to learning it.", "levels": PUSHED},
    {"id": "calendar_alerts", "name": "Event alerts and reminders",
     "text": "The alerts you set on events, and your reminders, at their time.",
     "levels": PUSHED},
    # 2 Dec: a timer or alarm that ends (gateway/timers_api.py), to whoever set it; it rings on the speaker too.
    {"id": "timers", "name": "Timers",
     "short": "A timer or alarm you set ends.",
     "text": "A timer or alarm you set ends. It also rings on the house speaker, and waits in Notifications, with "
             "Stop, until someone stops it.", "levels": PUSHED},
    {"id": "calendar_suggestions", "name": "Calendar suggestions",
     "short": "Your agent found an event; it waits for Add or Discard.",
     "text": "Your agent found an event (in an email, say) and waits for your Add or Discard on the Calendar.",
     "levels": PUSHED},
    # 4 Dec (E3 step 2): a reply your agent wrote waits in your Drafts for you to read and send (gateway/mail_connect.py
    # drafts_notifications). In Notifications only unless you choose Alert; it goes when the draft is sent or discarded.
    {"id": "mail_drafts", "name": "Drafts to send",
     "short": "A reply your agent wrote waits in your Drafts.",
     "text": "A reply your agent wrote is in your Drafts, waiting for you to read it and send it yourself. "
             "Shown in Notifications; your phone stays quiet, unless you choose Alert.",
     "levels": PUSHED, "default": QUIET},
    {"id": "mail_not_sent", "name": "A reply that was not sent",
     "short": "A reply you sent from Logos did not leave.",
     "text": "You pressed Send on a draft in Logos and it did not leave: the mailbox refused it, the draft changed "
             "while it waited, or Logos restarted during the wait. It is still in your Drafts.",
     "levels": PUSHED},
    {"id": "birthdays", "name": "Birthdays",
     "short": "Birthdays and anniversaries today or tomorrow.",
     "text": "A birthday or anniversary today or tomorrow, from the household's calendars you can see. "
             "Shown in Notifications; your phone stays quiet, unless you choose Alert (then after your morning starts).",
     "levels": PUSHED, "default": QUIET},
    # 30 Nov: a phone alert is optional for these two; Quiet (no alert) is as it was. One alert per new
    # problem, never one per refresh.
    {"id": "agent_problems", "name": "Problems with an agent",
     "short": "An agent is not running, or the AI computer is off.",
     "text": "An agent is not running, or the AI computer is off (one line a day). An agent restarted by a Logos "
             "update shows only if it is not back within 5 minutes. Alert: an agent at once; the AI computer once it "
             "has been off half an hour, once a day at most.",
     "levels": PUSHED, "default": QUIET},
    # 11 Dec: the model PC's watcher stopped reporting, or reports again (gateway/model_pc_watch.py). Only for whoever
    # manages the models; Alert unless made Quiet.
    {"id": "model_pc", "name": "Model PC watcher",
     "short": "The model PC's watcher stops reporting, or reports again.",
     "text": "The watcher on the model PC stops reporting while the model server still answers, so a game would not "
             "pause the model; and when it reports again.",
     "levels": (ALERT, QUIET), "admin": "models"},
    {"id": "homelab", "name": "Homelab alerts",
     "text": "A Home widget needs a look: a service down, a disk full.", "levels": PUSHED, "default": QUIET},
    # 16 Dec: Logos suggests sharing a skill an agent keeps using (gateway/skills_share_offers.py). Never alerts.
    {"id": "skill_share", "name": "Skills worth sharing",
     "short": "Logos suggests sharing a skill your agent keeps using.",
     "text": "Logos suggests sharing a skill your agent has used several times with the household. You choose; nothing "
             "is shared until you check it.", "levels": SHOWN},
    {"id": "brain", "name": "Brain changes",
     "text": "Pages your agents changed, and pages with two copies to tidy up.", "levels": SHOWN},
    # 4 Dec: a check of Settings › Health turned red (gateway/health.py). Quiet (no phone alert: there is nothing in
    # Notifications for it) until whoever manages Logos switches it on there or here.
    {"id": "health", "name": "Logos health",
     "short": "A check in Settings › Health starts failing.",
     "text": "A check in Settings › Health (the AI computer, the disk, the agents) starts failing: a phone "
             "alert, once per check, when it turns red. Quiet: no alert (the page still shows it).",
     "levels": (ALERT, QUIET), "default": QUIET, "admin": "health"},
    {"id": "updates", "name": "Logos updates",
     "text": "A new version of Logos is ready to install.", "levels": SHOWN, "admin": "updates"},
]
GROUP = {g["id"]: g for g in GROUPS}

# What each Notifications item's ``kind`` belongs to. A kind not listed is always shown and alerts (the default).
FEED_KIND = {
    "chat": "agent_messages",
    "rename": "requests", "rename_done": "requests", "advisor": "requests", "budget": "requests",
    "homelab": "requests", "homelab_done": "requests",          # F27: a homelab change waiting for an admin
    "model_switch": "requests",                                 # the testing ground's "Switch the agents to …?"
    "model_test": "requests",                                   # ...and its night that compared nothing (a model failed)
    "model_fix": "requests",                                    # Model improvement: proposed fixes waiting (15 Dec)
    "network": "network", "network_done": "network",
    "speaker_claim": "speaker",
    "voiceprint": "voice",
    "permissions": "permissions", "account": "account",
    "agent_down": "agent_problems", "agent_restarting": "agent_problems", "agent_outage": "agent_problems", "ai": "agent_problems",
    "widget": "homelab",
    "calendar_draft": "calendar_suggestions", "birthday": "birthdays", "timer": "timers",
    "mail_draft": "mail_drafts", "mail_not_sent": "mail_not_sent",
    "brain": "brain", "conflict": "brain", "skill_share": "skill_share",
    "logos-update": "updates",
}

# The Agent conversations feed: the noticeboard's message kinds (gateway/noticeboard.py KINDS). Answers are
# shown on the request they answer, so they follow it. Since 14 Dec agents' messages to each other are not in
# Notifications, so these govern the log alone, apart from Shared changes (below).
CONVERSATIONS: List[Dict[str, str]] = [
    {"id": "fyi", "name": "Things agents tell each other", "text": "News one agent passes to another; no answer expected."},
    {"id": "question", "name": "Questions", "text": "One agent asks another, or its person, something."},
    {"id": "reminder", "name": "Reminders", "text": "One agent asks another to remind its person of something."},
    # The only kind that also reaches Notifications (14 Dec): a shared change that was made, shown as the change.
    {"id": "shared_change", "name": "Shared changes", "short": "An agent asks to change something shared.",
     "text": "An agent asks to change the household calendar, a shared list or the household brain. Once made, the "
             "change also shows in Notifications. Off: in neither."},
]
CONVERSATION_KINDS = tuple(c["id"] for c in CONVERSATIONS)

MUTE_MAX_SECONDS = 2 * 86400          # a do-not-disturb ends within two days
CHAT_MUTES = "chat_mutes"
CHAT_MUTE_MODES = ("all", "mentions")
CHAT_MUTE_MAX = 300                   # chats muted at once
CHAT_MUTE_MAX_SECONDS = 8 * 86400     # a timed chat mute (the longest offered is "until tomorrow morning")
_ROOM_ID = re.compile(r"^![!-~]{1,254}$")
MORNING_DEFAULT = "07:00"             # "Until tomorrow morning", and when birthday alerts may arrive
# When the person's morning starts (30 Nov): weekdays (Mon-Fri) and weekends (Sat-Sun) apart.
MORNING_KEYS = {"weekday": "morning_time", "weekend": "morning_time_weekend"}
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# Homelab alerts, one line per Home widget that can raise a problem (30 Nov): "widget:<id>" in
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
    if key == CHAT_MUTES:
        return (isinstance(value, dict) and len(value) <= CHAT_MUTE_MAX
                and all(isinstance(k, str) and bool(_ROOM_ID.match(k)) and _chat_mute_ok(v) for k, v in value.items()))
    if key == "notify_mute_until":
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and 0 <= value <= time.time() + MUTE_MAX_SECONDS)
    if key in MORNING_KEYS.values():
        return isinstance(value, str) and bool(_HHMM.match(value))
    return None


def _chat_mute_ok(v: Any) -> bool:
    if not isinstance(v, dict) or set(v) != {"mode", "until"} or v["mode"] not in CHAT_MUTE_MODES:
        return False
    u = v["until"]
    return (isinstance(u, (int, float)) and not isinstance(u, bool)
            and (u == 0 or 0 < u <= time.time() + CHAT_MUTE_MAX_SECONDS))


def chat_mute(prefs: Mapping[str, Any], room: str, now: Optional[float] = None) -> Optional[str]:
    """How the chat ``room`` is muted for this person now: "all", "mentions", or None (not muted, or its time is up)."""
    mutes = prefs.get(CHAT_MUTES)
    v = mutes.get(room) if isinstance(mutes, dict) and room else None
    if not isinstance(v, dict) or v.get("mode") not in CHAT_MUTE_MODES:
        return None
    until = v.get("until") or 0
    if isinstance(until, (int, float)) and until and until <= (now or time.time()):
        return None
    return v["mode"]


def chat_allows(prefs: Mapping[str, Any], room: str, mentioned: bool, now: Optional[float] = None) -> bool:
    """Whether a message alert from chat ``room`` may reach this person's phone, as far as muting that chat goes."""
    mode = chat_mute(prefs, room, now)
    return mode is None or (mode == "mentions" and mentioned)


def names_person(text: str, names: Iterable[str]) -> bool:
    """Whether ``text`` names the person: one of ``names`` (their display name, login, Matrix ID) as a whole word,
    with or without an @, whatever the case."""
    if not text:
        return False
    for n in names:
        n = str(n or "").strip().lstrip("@")
        if len(n) < 2:
            continue
        if re.search(r"(?<!\w)@?" + re.escape(n) + r"(?!\w)", text, re.IGNORECASE):
            return True
    return False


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


def speaker_chat_alerts(prefs: Mapping[str, Any], me: str, spoke: Optional[str], late: bool,
                        now: Optional[float] = None) -> bool:
    """A phone alert for ``me`` about an exchange at the house speaker posted in a chat (the ``speaker_chat`` line).

    ``spoke``: the login of whoever the speaker recognised by voice; None when it did not (then the exchange is
    someone else's for everyone). ``late``: the speaker said the answer would be in the chat.
      * Off: never.
      * Your own exchange: never (you were there), but a late answer alerts you at Alert and at Quiet.
      * Someone else's, or a voice not recognised: only at Alert.
    A do-not-disturb holds it back as any other alert."""
    lv = level(prefs, "speaker_chat")
    if lv == OFF:
        return False
    mine = bool(spoke) and str(spoke).lower() == str(me or "").lower()
    if mine and not late:
        return False
    if lv != ALERT and not mine:
        return False
    return not muted_until(prefs, now)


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


def _sends_from_logos() -> bool:
    from gateway import mail_service
    return bool(mail_service.SEND_FROM_LOGOS)


def settings_for(prefs: Mapping[str, Any], is_admin: Union[bool, Callable[[str], bool]],
                 now: Optional[float] = None, widgets: Iterable[Any] = ()) -> Dict[str, Any]:
    """What Settings › Notifications shows: each kind with its choices and what is chosen now.

    A kind with ``admin`` (an admin capability name, gateway/auth/rbac.py) is shown only to whoever has that
    capability: ``is_admin`` is either ``capability -> bool`` or one bool for every capability."""
    allowed = is_admin if callable(is_admin) else (lambda _cap: bool(is_admin))
    groups = []
    for g in GROUPS:
        if g.get("admin") and not allowed(g["admin"]):
            continue
        if g["id"] == "mail_not_sent" and not _sends_from_logos():      # 11 Dec: nothing is sent from Logos
            continue
        groups.append({"id": g["id"], "name": g["name"], "text": g["text"], "short": g.get("short", g["text"]), "levels": list(g["levels"]),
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
