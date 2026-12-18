"""The Logos calendar service: how agents use the household's calendars (story C3).

Agents never hold a calendar password. They call this service (MCP over HTTP, one bearer token
per agent), and it reads and writes Radicale with its own account. What each agent may see is
decided here, from the agent definitions, not left to the agent:

  * ``full`` calendars: the agent sees event details and may add, move and cancel events.
    A person's agent has its person's own calendar, Household, Other, Birthdays and Anniversaries,
    and its person's event types; the other household people's own calendars are ``read``.
  * ``busy`` calendars: the agent sees only when someone is busy, never what or where. (The household agent's people
    are ``read``; it is given them as busy times only for a call its origin ticket does not vouch for, or when it
    asks for ``people: "busy"``.)

Repeating events can be read but not changed here (the person changes them on the Calendar screen), so an agent
can never move or cancel a whole series by mistake. An agent may make one (an agent's request, 1 Dec):
add_event with ``repeat``, or update_event giving a one-off event a ``repeat``; from then on it is a
series like any other, changed or cancelled only by the person on the Calendar screen (the admin's call: create only). The one exception is birthdays (F53):
add_birthday, change_birthday and remove_birthday write a yearly all-day event in the Birthdays
calendar carrying an ``X-LOGOS-BIRTHDAY`` marker, and change or remove only an event this service
finds that marker on. The agent's word is never taken for it.

It runs in the Radicale image (which has vobject and time zone data), on a private Docker network
with the Radicale container. Run:  python calendar_service.py  (config from $CALENDAR_CONFIG)
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import email.utils
import hmac
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from collections import OrderedDict
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from zoneinfo import ZoneInfo

PROTOCOL_VERSION = "2025-06-18"
MAX_RANGE_DAYS = 92
MAX_TEXT = 1000
DAV, CALDAV = "DAV:", "urn:ietf:params:xml:ns:caldav"
NAME_RE = re.compile(r"^[A-Za-z0-9._@+-]{1,200}\.ics$")
# Private events: a person's own calendar's event whose CLASS is anything but PUBLIC (PRIVATE, CONFIDENTIAL, and by RFC 5545
# an unknown value) is for them alone. Everyone else only ever gets a time block, "Busy" (the same words as the phones'
# copy of the calendar, gateway/calendar_busyview.py). Only a person's own ``/<person>/personal/`` calendar has the flag:
# Household, Other, Birthdays and their event types are for everyone they are shared with.
PERSONAL_PATH = re.compile(r"^/([^/]+)/personal/$")
PRIVATE_WORDS = "A private event"
NO_SUCH_EVENT = "There is no such event (it may have been changed or deleted on a phone)."
REPEATING_WORDS = ("This is a repeating event. Only your person can change or cancel it, on the Calendar "
                   "screen; tell them so.")


def private_class(value: Any) -> bool:
    """A CLASS value that makes an event private: anything but PUBLIC (RFC 5545: an unknown one is private too)."""
    return str(value or "").strip().upper() != "PUBLIC"


def comp_private(comp: Any) -> bool:
    """Whether a vobject component has a CLASS that is not PUBLIC, whichever of its CLASS lines (a repeated one, one with
    parameters) or any component inside it."""
    return (any(private_class(c.value) for c in comp.contents.get("class", []))
            or any(comp_private(child) for child in comp.components()))
BIRTHDAYS = "birthdays"                 # the calendar key birthdays live in (F53)
ANNIVERSARIES = "anniversaries"         # and anniversaries, kept the same way (30 Nov: a wedding is not a birthday)



def title_words(title: str) -> List[str]:
    """A title's words for matching: lower case, letters and digits only."""
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", str(title or "")).casefold())


def same_title(a: str, b: str) -> bool:
    """The same event's title: equal words, or the words of one inside the other's (in order)."""
    x, y = title_words(a), title_words(b)
    if not x or not y:
        return False
    short, long_ = (x, y) if len(x) <= len(y) else (y, x)
    return any(long_[i:i + len(short)] == short for i in range(len(long_) - len(short) + 1))


#: Words that say what kind of message it is, not which thing (3 Dec: each Amazon email about one parcel asked
#: again, "Parcel delivery — Google TV Streamer (4K)" beside "Google TV Streamer delivery" already in the calendar).
FILLER = set("""a an the your you my our of for from to on in at by is are be with and or this that it its now new
parcel package delivery delivered delivering deliver arriving arrives arrival due expected shipment shipped dispatched
order ordered update updated reminder confirmation confirmed booking booked""".split())


#: Words in the title of an event added from an email that say a parcel is coming or going (a delivery slot, a
#: collection), which is not an outing (18 Dec: "Parcel delivery 14:47-15:47" counted towards the week's budget).
DROP_OFF = set("parcel parcels package packages delivery deliveries collection courier shipment".split())


def thing_words(title: str) -> set:
    return {w for w in title_words(title) if w not in FILLER and len(w) > 1}


def same_thing(a: str, b: str) -> bool:
    """The same thing, told again: the same title (see same_title), or every word that names the one is among the
    other's, two at least ("Google TV Streamer delivery" / "Parcel delivery — Google TV Streamer (4K)"). Not the same
    when each has a naming word the other lacks (4 Dec: "First certificate exam eligibility expires" and "Second
    certificate exam eligibility expires", one sender, one day, were folded into one suggestion and a deadline lost):
    two things that share most of their words are still two things."""
    if same_title(a, b):
        return True
    x, y = thing_words(a), thing_words(b)
    return len(x & y) >= 2 and (x <= y or y <= x)


def same_slot(a: str, b: str, a_start: Any = None, b_start: Any = None) -> bool:
    """One sender's two emails about one appointment, titled differently ("Annual property inspection", "Property
    inspection (agency)", 8 Dec): two naming words in common and the very same start time (not a whole day: two
    deadlines on one date stay two things)."""
    a_start, b_start = str(a_start or ""), str(b_start or "")
    return len(a_start) > 10 and a_start == b_start and len(thing_words(a) & thing_words(b)) >= 2


def same_event(a: str, b: str, a_start: Any = None, b_start: Any = None) -> bool:
    """An event already in the calendar is this one (7 Dec review): the same thing (see same_thing), and when one title
    is a single naming word ("Work", "Dentist") inside the other's longer one, at the same time too. "Work" and "Work
    Christmas drinks" on one day are two events."""
    if not same_thing(a, b):
        return False
    if title_words(a) == title_words(b) or min(len(thing_words(a)), len(thing_words(b))) >= 2:
        return True
    return bool(a_start) and a_start == b_start


class Yearly:
    """One kind of yearly date kept in its own shared calendar, changed only with its own tools: the marker this
    service writes on each, the year it began (when known), and how it is titled and spoken of."""

    def __init__(self, key: str, kind: str, label: str, marker: str, year: str, year_field: str, ask: str,
                 title: Callable[[str], str], said: Callable[[str], str]):
        self.key, self.kind, self.label, self.marker, self.year = key, kind, label, marker, year
        self.field, self.year_field, self.ask, self.title, self.said = kind, year_field, ask, title, said
        self.add, self.change, self.remove = f"add_{kind}", f"change_{kind}", f"remove_{kind}"


YEARLY = {BIRTHDAYS: Yearly(BIRTHDAYS, "birthday", "Birthdays", "x-logos-birthday", "x-logos-birth-year", "born",
                            "Say whose birthday it is.", lambda n: f"🎂 {n}", lambda n: f"{n}'s birthday"),
          ANNIVERSARIES: Yearly(ANNIVERSARIES, "anniversary", "Anniversaries", "x-logos-anniversary", "x-logos-since",
                                "since", "Say what the anniversary is.", lambda n: n, lambda n: f"'{n}'")}
# A birthday's title is "🎂 Sam" (4 Dec; before, "Sam's birthday"): the calendar is already Birthdays, so the cake
# and the name say it all in a month's small cell. In sentences it stays "Sam's birthday" (``said``).
MARKERS = tuple(y.marker for y in YEARLY.values())
MAX_NAME = 80
TRUST_AFTER = 3                         # Yes taps from one sender before its events go straight in (issue #93)
DRAFT_DAYS = 30                         # an open draft nobody answered is put away after this
ADDED_SHOWN_DAYS = 7                    # an event added on its own stays listed (with Undo) this long
HISTORY_DAYS = 90                       # what happened to each calendar is kept this long (Calendar › settings › History)
HISTORY_PAGE = 200                      # and shown this many at a time, newest first
ADDRESS_RE = re.compile(r"^[^@\s<>]{1,64}@[^@\s<>]{1,190}$")


class Refused(Exception):
    """Something the service will not do. ``str()`` is written for the agent to read."""


# ── times ────────────────────────────────────────────────────────────────────

def parse_when(text: str, tz: ZoneInfo) -> Tuple[Any, bool]:
    """'2026-11-21' -> (date, True); '2026-11-21 19:00' or ISO with offset -> (aware datetime, False)."""
    s = str(text or "").strip().replace("T", " ")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return dt.date.fromisoformat(s), True
    try:
        when = dt.datetime.fromisoformat(s)
    except ValueError:
        raise Refused(f"'{text}' is not a date or time. Use 'YYYY-MM-DD' or 'YYYY-MM-DD HH:MM'.")
    if when.tzinfo is None:
        when = when.replace(tzinfo=tz)
    return when, False


def as_utc(when: Any, tz: ZoneInfo) -> dt.datetime:
    if isinstance(when, dt.datetime):
        return (when if when.tzinfo else when.replace(tzinfo=tz)).astimezone(dt.timezone.utc)
    return dt.datetime.combine(when, dt.time(), tz).astimezone(dt.timezone.utc)


def show(when: Any, tz: ZoneInfo) -> str:
    if isinstance(when, dt.datetime):
        return (when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)).astimezone(tz).strftime("%Y-%m-%d %H:%M")
    return when.isoformat()


def vutc(when: dt.datetime) -> dt.datetime:
    """The same instant in vobject's own UTC, which it writes as ...Z (it cannot name Python's)."""
    from vobject.icalendar import utc
    return when.astimezone(dt.timezone.utc).replace(tzinfo=utc)


def stamp(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def window(start: str, end: str, tz: ZoneInfo) -> Tuple[dt.datetime, dt.datetime]:
    a, a_day = parse_when(start, tz)
    b, b_day = parse_when(end or start, tz)
    a, b = as_utc(a, tz), as_utc(b, tz)
    if b_day:
        b += dt.timedelta(days=1)                       # an end date includes that whole day
    if b <= a:
        raise Refused("The end must be after the start.")
    if b - a > dt.timedelta(days=MAX_RANGE_DAYS):
        raise Refused(f"Ask for at most {MAX_RANGE_DAYS} days at a time.")
    return a, b


# ── iCalendar ────────────────────────────────────────────────────────────────

def esc(text: str) -> str:
    return (str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def fold(line: str) -> str:
    out, cur = [], line.encode()
    while len(cur) > 75:
        cut = 75
        while (cur[cut] & 0xC0) == 0x80:                # never split a UTF-8 character
            cut -= 1
        out.append(cur[:cut].decode())
        cur = b" " + cur[cut:]
    out.append(cur.decode())
    return "\r\n".join(out)


def local_zone(tz: Any) -> bool:
    """A zone with clock changes worth naming (TZID): not UTC, not a bare offset."""
    return isinstance(tz, ZoneInfo) and tz.key not in ("UTC", "Etc/UTC", "GMT", "Etc/GMT")


def vtimezone(tz: ZoneInfo) -> Any:
    """The VTIMEZONE for ``tz``, which a TZID needs beside it (RFC 5545)."""
    from vobject.icalendar import TimezoneComponent, getTzid, registerTzid
    comp = TimezoneComponent(tzinfo=tz)
    comp.tzid.value = tz.key            # the image's vobject (0.9.9) would name a ZoneInfo by its abbreviation
    # Known to vobject by that name, as a parsed VTIMEZONE is: otherwise it looks the name up in pytz while writing,
    # and keeps that for every later read, whose repeats then miss the clock changes.
    known = getTzid(tz.key, False)
    if known is None or hasattr(known, "localize"):
        registerTzid(tz.key, comp.tzinfo)
    return comp


def is_utc(tzinfo: Any) -> bool:
    from vobject.icalendar import tzinfo_eq, utc
    return tzinfo_eq(tzinfo, utc)


def build_event(uid: str, title: str, start: Any, end: Any, all_day: bool, location: str = "",
                notes: str = "", now: Optional[dt.datetime] = None, energy: str = "", who: Optional[List[str]] = None,
                rrule: str = "", alert: Optional[int] = None, reminder: bool = False, by: str = "",
                tz: Any = None, private: bool = False) -> str:
    now = now or dt.datetime.now(dt.timezone.utc)
    # 7 Dec review: a timed series is written in the person's zone (TZID), not UTC, so 18:00 stays 18:00 after
    # the clocks change. A one-off event stays in UTC.
    zoned = bool(rrule) and not all_day and local_zone(tz)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Logos//calendar service//EN",
             *(vtimezone(tz).serialize().strip().split("\r\n") if zoned else []),
             "BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp(now)}"]
    if all_day:
        lines += [f"DTSTART;VALUE=DATE:{start.strftime('%Y%m%d')}", f"DTEND;VALUE=DATE:{end.strftime('%Y%m%d')}"]
    elif zoned:
        local = lambda w: as_utc(w, tz).astimezone(tz).strftime("%Y%m%dT%H%M%S")
        lines += [f"DTSTART;TZID={tz.key}:{local(start)}", f"DTEND;TZID={tz.key}:{local(end)}"]
    else:
        lines += [f"DTSTART:{stamp(start)}", f"DTEND:{stamp(end)}"]
    if rrule:
        lines.append(f"RRULE:{rrule}")
    lines.append(f"SUMMARY:{esc(title)}")
    if private:
        lines.append("CLASS:PRIVATE")                       # the standard property: a phone's calendar app shows it as Private
    if location:
        lines.append(f"LOCATION:{esc(location)}")
    if notes:
        lines.append(f"DESCRIPTION:{esc(notes)}")
    if energy:
        lines.append(f"X-LOGOS-ENERGY:{energy}")             # F52: how much it takes out of whoever goes
        if energy == "rest":
            lines.append("TRANSP:TRANSPARENT")               # a day kept free is not busy
    if who:
        lines.append(f"X-LOGOS-ENERGY-WHO:{','.join(who)}")   # F52: who goes, for a shared calendar's event
    if reminder:
        lines += [f"{REMINDER_MARK.upper()}:1", "TRANSP:TRANSPARENT"]      # a reminder is never busy
    if alert is not None:
        lines.append(f"{ALERT_MARK.upper()}:{alert}")
    if by:
        lines.append(f"{BY_MARK.upper()}:{by}")             # who added it (3 Dec): never rewritten after
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(fold(l) for l in lines) + "\r\n"


# Alerts (2 Dec): how long before an event the phone says so. Logos sends it itself, as a phone alert through
# its app (gateway/calendar_alerts.py), from X-LOGOS-ALERT (minutes before the start). Not a VALARM: the phones' own
# calendars ring those only once they have synced, every few hours (2 Dec: two reminders set minutes ahead never
# rang), and both would ring for one planned well ahead. An alarm set on a phone is the phone's own; Logos leaves it.
ALERT_MARK = "x-logos-alert"
MAX_ALERT = 7 * 24 * 60                 # a week before, at most
# Reminders (2 Dec): a time to be told something, in any calendar you may change, not an event: never busy,
# never counted in the energy budget, an alert at its time unless another is picked. Written as a short VEVENT
# (REMINDER_LENGTH) marked X-LOGOS-REMINDER, so every phone calendar shows it; Logos sends its alert.
REMINDER_MARK = "x-logos-reminder"
REMINDER_LENGTH = dt.timedelta(minutes=15)
# Who added an event (household admin, 3 Dec): Household and Other are everyone's, so any agent adds there freely,
# but changing, moving or cancelling an event someone else added there needs their OK, asked through the noticeboard,
# like a change in their own calendar. X-LOGOS-BY is written when this service adds an event: the person's login for
# their agent and for their own Calendar screen, HOUSEHOLD_BY for an agent with no person (the household agent).
# It is kept on every change and move, never rewritten. An event without it (added before 3 Dec, or on a phone) is
# open to every agent: nothing says whose it is.
BY_MARK = "x-logos-by"
HOUSEHOLD_BY = "household"
OWNED_SHARED = ("household", "other")
# Calendars of an agent's own that Settings › Permissions may have made look-only (in ``read``, beside other people's).
DEMOTED_NOTES = {
    "outside": "This chat has someone from outside the household: other people's calendars are busy times only here. "
               "Tell the person that, and do not guess what they are doing.",
    "not_person": "This was not asked by a household person: other people's calendars are busy times only here.",
    "unchecked": "Logos could not check who asked: other people's calendars are busy times only here. Tell the person "
                 "that, and do not guess what they are doing.",
}


def demoted_class(why: str) -> str:
    """The cause class of a demoted read, in the words the agent is told (a fixed set)."""
    if why == "mixed":
        return "outside"
    if why in ("origin_job", "origin_agent", "origin_routine", "origin_accepted"):
        return "not_person"
    return "unchecked"


LOWERED_KEYS = ("personal", "household", "other")   # the shared calendars where whose an event is matters


def parse_alert(value: Any) -> Optional[int]:
    """Minutes before the start, or None for no alert ('' / 'none' / None). Raises Refused for anything else."""
    if value is None or str(value).strip().lower() in ("", "none", "off", "no"):
        return None
    try:
        n = int(str(value).strip())
    except ValueError:
        raise Refused("An alert is how many minutes before the start, e.g. 10, 30 or 60.")
    if not 0 <= n <= MAX_ALERT:
        raise Refused("An alert is from 0 minutes to a week (10080 minutes) before the start.")
    return n


def alert_of(ev) -> Optional[int]:
    """The Logos alert of a VEVENT, in minutes before its start; None when it has none."""
    if ALERT_MARK not in ev.contents:
        return None
    try:
        n = int(str(ev.contents[ALERT_MARK][0].value).strip())
    except ValueError:
        return None
    return n if 0 <= n <= MAX_ALERT else None


REPEATS = {"daily": ("DAILY", "day"), "weekly": ("WEEKLY", "week"), "monthly": ("MONTHLY", "month"),
           "yearly": ("YEARLY", "year")}
WEEKDAYS = {"mo": "MO", "tu": "TU", "we": "WE", "th": "TH", "fr": "FR", "sa": "SA", "su": "SU"}
DAY_NAMES = {"MO": "Monday", "TU": "Tuesday", "WE": "Wednesday", "TH": "Thursday", "FR": "Friday",
             "SA": "Saturday", "SU": "Sunday"}
MAX_EVERY, MAX_TIMES = 99, 500


def parse_repeat(repeat: Any, start: Any, all_day: bool, tz: ZoneInfo, every: Any = None, until: Any = "",
                 times: Any = None, days: Any = None) -> Tuple[str, str]:
    """The RRULE for an event an agent makes repeat, and how it reads ("every 2 weeks on Monday, until
    2027-03-01"). '' and '' when it does not repeat. Checked here, so a series is never written half right."""
    kind = str(repeat or "").strip().lower()
    if kind in ("", "none", "no", "never"):
        if every not in (None, "") or until or times not in (None, "") or days:
            raise Refused("Say how it repeats (repeat: daily, weekly, monthly or yearly) before every, until, times or days.")
        return "", ""
    if kind not in REPEATS:
        raise Refused(f"'{repeat}' is not a repeat. Use daily, weekly, monthly or yearly.")
    freq, unit = REPEATS[kind]
    parts, words = [f"FREQ={freq}"], []
    try:
        n = int(every) if every not in (None, "") else 1
    except (TypeError, ValueError):
        raise Refused("'every' is a whole number: 2 for every other week, and so on.")
    if not 1 <= n <= MAX_EVERY:
        raise Refused(f"'every' is between 1 and {MAX_EVERY}.")
    if n > 1:
        parts.append(f"INTERVAL={n}")
    words.append(f"every {n} {unit}s" if n > 1 else f"every {unit}")
    if days:
        if kind != "weekly":
            raise Refused("'days' is only for weekly repeats.")
        picked = []
        for d in (days if isinstance(days, list) else [days]):
            code = WEEKDAYS.get(str(d).strip().lower()[:2])
            if not code:
                raise Refused(f"'{d}' is not a day of the week.")
            if code not in picked:
                picked.append(code)
        order = list(DAY_NAMES)
        picked.sort(key=order.index)
        parts.append("BYDAY=" + ",".join(picked))
        words.append("on " + ", ".join(DAY_NAMES[c] for c in picked))
    first_day = start if all_day else as_utc(start, tz).astimezone(tz).date()
    if kind == "monthly" and first_day.day > 28:
        words.append(f"(months without a {first_day.day}th are skipped)")
    given = lambda v: v not in (None, "", [])                  # 0 is given (and refused below), not left out
    if until and given(times):
        raise Refused("Give 'until' or 'times', not both.")
    if until:
        last, last_is_day = parse_when(until, tz)
        if not last_is_day:
            raise Refused("'until' is a date, e.g. '2027-06-30' (the last day it may happen).")
        if last < first_day:
            raise Refused("'until' is before the first time.")
        if all_day:
            parts.append(f"UNTIL={last:%Y%m%d}")
        else:   # the end of that day where the person lives, in UTC (RFC 5545, with a UTC or a TZID start)
            end_of_day = dt.datetime.combine(last, dt.time(23, 59, 59), tzinfo=tz)
            parts.append("UNTIL=" + stamp(end_of_day))
        words.append(f"until {last:%Y-%m-%d}")
    elif given(times):
        try:
            k = int(times)
        except (TypeError, ValueError):
            raise Refused("'times' is a whole number: how many times in all.")
        if not 1 <= k <= MAX_TIMES:
            raise Refused(f"'times' is between 1 and {MAX_TIMES}.")
        parts.append(f"COUNT={k}")
        words.append(f"{k} times in all")
    return ";".join(parts), " ".join(words)


MAX_DISCARD = 50          # drafts discarded in one call


_QUOTE_FREE = {ord(c): " " for c in "“”\"[]()<>`"}      # a title cannot close the quote or carry a link


def say_title(title: Any) -> str:
    """A draft's title inside words for the person: whitespace collapsed, cut at 80, in quotes."""
    t = " ".join(str(title or "").translate(_QUOTE_FREE).replace("; ", ", ").split())
    return "“" + (t if len(t) <= 80 else t[:79] + "…") + "”"


def say_titles(titles: List[str], most: int = 8) -> str:
    """Up to ``most`` titles, then "and N more"."""
    out = "; ".join(say_title(t) for t in titles[:most])
    return out + (f"; and {len(titles) - most} more" if len(titles) > most else "")


def birthday_name(text: str, ask: str = "Say whose birthday it is.") -> str:
    """A person's name for a birthday (or what an anniversary is of): one line, plain (it is also the marker's
    value), at most 80 characters."""
    name = " ".join(re.sub(r"[\\;,:\x00-\x1f]", " ", str(text or "")).split())[:MAX_NAME].strip()
    if not name:
        raise Refused(ask)
    return name


def parse_birthday(text: str) -> Tuple[int, int, Optional[int]]:
    """'1990-06-03' -> (6, 3, 1990); '06-03' or '--06-03' (no year known) -> (6, 3, None)."""
    s = str(text or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s) or re.fullmatch(r"(?:--)?()(\d{2})-(\d{2})", s)
    if not m:
        raise Refused(f"'{text}' is not a birthday. Use 'YYYY-MM-DD', or 'MM-DD' when the year is not known.")
    year = int(m.group(1)) if m.group(1) else None
    try:
        dt.date(year or 2000, int(m.group(2)), int(m.group(3)))     # 2000: 29 February is a date
    except ValueError:
        raise Refused(f"'{text}' is not a date.")
    if year is not None and not 1900 <= year <= 2100:
        raise Refused("Give the year as four digits, or leave it out.")
    return int(m.group(2)), int(m.group(3)), year


def build_birthday(uid: str, name: str, month: int, day: int, year: Optional[int], now: dt.datetime,
                   kind: Optional["Yearly"] = None) -> str:
    """A yearly all-day event, free (not busy), with the marker only this service writes. Without a year it starts
    this year; 29 February falls on 28 February in other years."""
    y = kind or YEARLY[BIRTHDAYS]
    first = year or now.year
    if (month, day) == (2, 29):
        while first % 4 or (first % 100 == 0 and first % 400):
            first -= 1                                  # the leap year before, so the start is a real date
    start = dt.date(first, month, day)
    rule = "FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1" if (month, day) == (2, 29) else "FREQ=YEARLY"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Logos//calendar service//EN", "BEGIN:VEVENT",
             f"UID:{uid}", f"DTSTAMP:{stamp(now)}", f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
             f"DTEND;VALUE=DATE:{start + dt.timedelta(days=1):%Y%m%d}", f"RRULE:{rule}",
             f"SUMMARY:{esc(y.title(name))}", "TRANSP:TRANSPARENT", f"{y.marker.upper()}:{name}"]
    if year:
        lines.append(f"{y.year.upper()}:{year}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(fold(l) for l in lines) + "\r\n"


def _fields(ev) -> Dict[str, Any]:
    def val(name, default=None):
        return ev.contents[name][0].value if name in ev.contents else default
    start = val("dtstart")
    end = val("dtend")
    if end is None:
        dur = val("duration")
        end = start + dur if dur else (start + dt.timedelta(days=1) if not isinstance(start, dt.datetime) else start)
    return {"uid": val("uid", ""), "title": val("summary", "") or "", "start": start, "end": end,
            "all_day": not isinstance(start, dt.datetime),
            "location": val("location", "") or "", "notes": val("description", "") or "",
            "repeats": "rrule" in ev.contents or "rdate" in ev.contents or "recurrence-id" in ev.contents,
            "rule": (re.search(r"FREQ=(DAILY|WEEKLY|MONTHLY|YEARLY)", str(val("rrule", "")).upper()) or [None, ""])[1].lower(),
            # every 3 months: 3 (4 Dec: the form's own "every so many"); 1 when the rule does not say
            "every": int((re.search(r"INTERVAL=(\d{1,4})", str(val("rrule", "")).upper()) or [None, "1"])[1]) or 1,
            "transparent": str(val("transp", "")).upper() == "TRANSPARENT",
            "cancelled": str(val("status", "")).upper() == "CANCELLED",
            "birthday": str(val("x-logos-birthday", "") or ""),
            "born": str(val("x-logos-birth-year", "") or ""),
            "anniversary": str(val("x-logos-anniversary", "") or ""),
            "since": str(val("x-logos-since", "") or ""),
            "energy": str(val("x-logos-energy", "") or "").strip().lower(),
            "who": [w for w in str(val("x-logos-energy-who", "") or "").lower().replace(" ", "").split(",") if w],
            "alert": alert_of(ev),
            "reminder": REMINDER_MARK in ev.contents,
            "by": str(val(BY_MARK, "") or "").strip().lower(),
            "private": comp_private(ev),
            "yearly": "rrule" in ev.contents and "FREQ=YEARLY" in str(val("rrule", "")).upper()}


def events_in(ics: str) -> List[Dict[str, Any]]:
    """The VEVENTs in a calendar object, as plain dicts (a repeating one as written, not expanded)."""
    import vobject
    return [_fields(ev) for cal in vobject.readComponents(ics) for ev in cal.contents.get("vevent", [])]


MAX_OCCURRENCES = 5000                  # per repeating event per window: a guard, not a limit people meet


def _instant(when: Any, tz: Any) -> dt.datetime:
    """An event time as a UTC instant. A date is midnight in ``tz``; a floating time is read as UTC,
    as :func:`show` does."""
    if isinstance(when, dt.datetime):
        return (when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone.utc)
    return dt.datetime.combine(when, dt.time(), tz).astimezone(dt.timezone.utc)


def overlaps(ev: Dict[str, Any], a: dt.datetime, b: dt.datetime, tz: Any) -> bool:
    """Whether an event instance is in the window [a, b), all-day ones by ``tz``'s days (RFC 4791 9.9)."""
    s, e = _instant(ev["start"], tz), _instant(ev["end"], tz)
    return (a <= s < b) if e <= s else (s < b and e > a)


def _recurrence_key(when: Any) -> Any:
    if isinstance(when, dt.datetime):
        return when.astimezone(dt.timezone.utc) if when.tzinfo else when
    return dt.datetime.combine(when, dt.time())


HIDDEN_KEEP = ("start", "end", "all_day", "cancelled", "transparent")


def hidden_event(ev: Dict[str, Any]) -> Dict[str, Any]:
    """What anyone but its person gets of a private event: when, and that it is busy time; every other field blank."""
    out: Dict[str, Any] = {k: ("" if isinstance(v, str) else False if isinstance(v, bool) else None if v is None else
                               0 if isinstance(v, (int, float)) else type(v)())
                           for k, v in ev.items() if k not in HIDDEN_KEEP}
    out.update({k: ev[k] for k in HIDDEN_KEEP if k in ev})
    out.update({"title": "", "name": "", "private": True, "hidden": True})
    if "alert" in ev:
        out["alert"] = None                          # never a number: 0 is "at the start", and it is not theirs to be told
    return out


def instances(ics: str, a: dt.datetime, b: dt.datetime) -> List[Dict[str, Any]]:
    """The event instances in a calendar object that may fall in [a, b): repeats expanded here,
    with EXDATE, RDATE and moved or cancelled instances (RECURRENCE-ID) applied, the way the
    server's own expand does. Generous by a day at each end; :func:`overlaps` decides exactly."""
    import vobject
    out: List[Dict[str, Any]] = []
    lo, hi = a - dt.timedelta(days=1), b + dt.timedelta(days=1)
    for cal in vobject.readComponents(ics):
        vevents = cal.contents.get("vevent", [])
        masters = [v for v in vevents if "recurrence-id" not in v.contents]
        master = masters[0] if len(masters) == 1 else None
        if master is None or not ("rrule" in master.contents or "rdate" in master.contents):
            out += [_fields(v) for v in vevents]
            continue
        base = _fields(master)
        length = base["end"] - base["start"]
        moved = [v for v in vevents if v is not master]
        replaced = {_recurrence_key(v.recurrence_id.value) for v in moved}
        rules = master.getrruleset(addRDate=True)
        aware = isinstance(base["start"], dt.datetime) and base["start"].tzinfo is not None
        span = ((lo - length, hi) if aware else
                ((lo - length).replace(tzinfo=None), hi.replace(tzinfo=None)))
        for n, when in enumerate(rules.between(*span, inc=True)):
            if n >= MAX_OCCURRENCES:
                break
            if _recurrence_key(when) in replaced:
                continue                            # moved or cancelled: its own VEVENT says how
            start = when if isinstance(base["start"], dt.datetime) else when.date()
            out.append({**base, "start": start, "end": start + length, "repeats": True})
        out += [{**_fields(v), "repeats": True, "yearly": base["yearly"], "rule": base["rule"], "every": base["every"],
                 "private": base["private"] or _fields(v)["private"]} for v in moved]
    return out


# ── CalDAV ───────────────────────────────────────────────────────────────────

class CalDAV:
    def __init__(self, base: str, user: str, password: str, http: Optional[Callable] = None):
        self.base = base.rstrip("/")
        self.auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        self.http = http or self._urllib

    @staticmethod
    def _urllib(method: str, url: str, headers: Dict[str, str], body: Optional[bytes]) -> Tuple[int, Dict[str, str], bytes]:
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers or {}), e.read()

    def call(self, method: str, path: str, body: str = "", **headers: str) -> Tuple[int, Dict[str, str], bytes]:
        h = {"Authorization": self.auth, **{k.replace("_", "-"): v for k, v in headers.items()}}
        return self.http(method, self.base + path, h, body.encode() if body else None)

    def items(self, path: str, start: dt.datetime, end: dt.datetime) -> List[Tuple[str, str]]:
        """(name, calendar data) of every event object in ``path`` that overlaps the window, as stored
        (repeating ones not expanded: :func:`instances` does that).

        Not the server's ``<C:expand>``: Radicale then drops the time-range filter and parses and
        expands every event in the calendar, seconds for a calendar imported with years of history.
        Without it the time range is answered from Radicale's index."""
        s, e = stamp(start), stamp(end)
        body = (f'<?xml version="1.0" encoding="utf-8"?><C:calendar-query xmlns:D="DAV:" xmlns:C="{CALDAV}">'
                f'<D:prop><C:calendar-data/></D:prop>'
                f'<C:filter><C:comp-filter name="VCALENDAR"><C:comp-filter name="VEVENT">'
                f'<C:time-range start="{s}" end="{e}"/></C:comp-filter></C:comp-filter></C:filter></C:calendar-query>')
        status, _, raw = self.call("REPORT", path, body, Depth="1", Content_Type="application/xml; charset=utf-8")
        if status != 207:
            raise Refused(f"The calendar server did not answer ({status}).")
        found = []
        for resp in ET.fromstring(raw).iter(f"{{{DAV}}}response"):
            href = resp.findtext(f"{{{DAV}}}href") or ""
            data = resp.find(f".//{{{CALDAV}}}calendar-data")
            if data is not None and data.text:
                found.append((urllib.parse.unquote(href.rstrip("/").rsplit("/", 1)[-1]), data.text))
        return found

    def version(self, path: str) -> str:
        """A token that changes whenever anything in the calendar changes, or "" when it can't be
        trusted yet. It is the calendar's last-modified time (Radicale: the newest file or folder
        time, from a few stat calls; its ctag and sync-token read every event, 10x slower). That has
        one-second steps, so a calendar changed within the last second gives "": a change later in
        that same second would not move it."""
        before = time.time()
        body = '<?xml version="1.0" encoding="utf-8"?><D:propfind xmlns:D="DAV:"><D:prop><D:getlastmodified/></D:prop></D:propfind>'
        status, _, raw = self.call("PROPFIND", path, body, Depth="0", Content_Type="application/xml; charset=utf-8")
        if status != 207:
            return ""
        try:
            text = (ET.fromstring(raw).findtext(f".//{{{DAV}}}getlastmodified") or "").strip()
            changed = email.utils.parsedate_to_datetime(text).timestamp()
        except (ET.ParseError, TypeError, ValueError):
            return ""
        return text if before >= changed + 1 else ""

    def get(self, path: str) -> Tuple[str, str]:
        status, headers, raw = self.call("GET", path)
        if status == 404:
            raise Refused("There is no such event (it may have been changed or deleted on a phone).")
        if status != 200:
            raise Refused(f"The calendar server did not answer ({status}).")
        etag = next((v for k, v in headers.items() if k.lower() == "etag"), "")
        return raw.decode(), etag

    def put(self, path: str, ics: str, etag: str = "") -> None:
        cond = {"If_Match": etag} if etag else {"If_None_Match": "*"}
        status, _, _ = self.call("PUT", path, ics, Content_Type="text/calendar; charset=utf-8", **cond)
        if status == 412:
            raise Refused("Someone changed this event meanwhile. Read it again, then retry.")
        if status not in (200, 201, 204):
            raise Refused(f"The calendar server refused the change ({status}).")

    def delete(self, path: str, etag: str) -> None:
        status, _, _ = self.call("DELETE", path, **({"If_Match": etag} if etag else {}))
        if status == 412:
            raise Refused("Someone changed this event meanwhile. Read it again, then retry.")
        if status not in (200, 204, 404):
            raise Refused(f"The calendar server refused the change ({status}).")


# ── what was read, kept ──────────────────────────────────────────────────────

DAY = dt.timedelta(days=1)


def month_of(when: dt.datetime) -> dt.datetime:
    return dt.datetime(when.year, when.month, 1, tzinfo=dt.timezone.utc)


def next_month(m: dt.datetime) -> dt.datetime:
    return m.replace(year=m.year + m.month // 12, month=m.month % 12 + 1)


def months(a: dt.datetime, b: dt.datetime) -> List[dt.datetime]:
    """The calendar months (UTC) that [a, b) touches."""
    out, m = [], month_of(a.astimezone(dt.timezone.utc))
    while m < b:
        out.append(m)
        m = next_month(m)
    return out


class EventCache:
    """Each calendar's event instances, a calendar month (UTC) at a time, with the calendar's
    version (:meth:`CalDAV.version`) when they were read. Kept by calendar path: who may see a
    calendar is decided before anything is looked up here."""

    def __init__(self, size: int = 240):
        self.size, self.lock = size, threading.Lock()
        self.chunks: "OrderedDict[Tuple[str, dt.datetime], Tuple[str, List[Dict[str, Any]]]]" = OrderedDict()

    def get(self, path: str, month: dt.datetime, version: str) -> Optional[List[Dict[str, Any]]]:
        with self.lock:
            hit = self.chunks.get((path, month))
            if not hit or not version or hit[0] != version:
                return None
            self.chunks.move_to_end((path, month))
            return hit[1]

    def put(self, path: str, month: dt.datetime, version: str, events: List[Dict[str, Any]]) -> None:
        if not version:
            return
        with self.lock:
            self.chunks[(path, month)] = (version, events)
            self.chunks.move_to_end((path, month))
            while len(self.chunks) > self.size:
                self.chunks.popitem(last=False)

    def forget(self, path: str) -> None:
        with self.lock:
            for k in [k for k in self.chunks if k[0] == path]:
                del self.chunks[k]


# ── the service ──────────────────────────────────────────────────────────────

# ── draft events (C6): what an agent found in a screenshot, a photo, a forwarded message or an email ─────────

#: Words too common to tie an event to a draft.
_COMMON_WORDS = {"with", "from", "your", "event", "meeting", "appointment", "call", "today", "tomorrow", "part",
                 "delivery", "parcel", "order", "booking", "reminder", "the", "and", "for"}



def id_list(value: Any) -> List[str]:
    """The ids of a batch call, always as text: a list, a JSON list (or one JSON string) in a string, or one bare id.
    A bare id is never read as JSON, so one like "2580e86890" (digits, e, digits) stays an id, not a number."""
    if isinstance(value, str):
        text = value.strip()
        if text[:1] in ('[', '"'):
            try:
                value = json.loads(text)
            except ValueError:
                pass
    if not isinstance(value, list):
        value = [value]
    return [str(i if i is not None else "").strip() for i in value]


class Drafts:
    """Draft events and the senders each person trusts, in SQLite in the service's own state volume: no agent can
    reach it except through the tools below. Only a person's own Add (their editor key, the Calendar screen) counts
    towards trusting a sender; an agent's accept never does, so no email can put its own sender on the list."""

    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS drafts (id TEXT PRIMARY KEY, person TEXT, created REAL, calendar TEXT,
                title TEXT, start TEXT, end_ TEXT, location TEXT, notes TEXT, source TEXT, sender TEXT,
                status TEXT, event_id TEXT, automatic INTEGER DEFAULT 0, decided REAL);
            CREATE TABLE IF NOT EXISTS senders (person TEXT, address TEXT, yes INTEGER DEFAULT 0,
                trusted INTEGER DEFAULT 0, since REAL, PRIMARY KEY (person, address));
            CREATE TABLE IF NOT EXISTS energy (person TEXT PRIMARY KEY, settings TEXT, changed REAL, by TEXT,
                suggestion TEXT);
            CREATE TABLE IF NOT EXISTS email_updates (person TEXT PRIMARY KEY, auto INTEGER DEFAULT 0, changed REAL);
            CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, path TEXT, action TEXT,
                title TEXT, start TEXT, was TEXT DEFAULT '', by TEXT DEFAULT '', via TEXT DEFAULT '',
                event TEXT DEFAULT '', draft TEXT DEFAULT '', note TEXT DEFAULT '', private INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS history_path ON history (path, id);""")
        have = {r[1] for r in self.db.execute("PRAGMA table_info(drafts)")}
        if "energy" not in have:
            self.db.execute("ALTER TABLE drafts ADD COLUMN energy TEXT DEFAULT ''")    # F52: what the draft takes
        # 4 Dec: a draft that changes an event already in the calendar (``replaces``: its id; ``was``: its old
        # start, end and place as JSON; ``of_draft``: the draft it was added from, kept in step when accepted).
        # A phone alert asked for with the draft, minutes before the start ('' for none): used when it is added.
        for col in ("replaces", "was", "of_draft", "alert"):
            if col not in have:
                self.db.execute(f"ALTER TABLE drafts ADD COLUMN {col} TEXT DEFAULT ''")
        if "private" not in have:
            self.db.execute("ALTER TABLE drafts ADD COLUMN private INTEGER DEFAULT 0")   # a draft the person asked to be private
        if "private" not in {r[1] for r in self.db.execute("PRAGMA table_info(history)")}:
            self.db.execute("ALTER TABLE history ADD COLUMN private INTEGER DEFAULT 0")
        self.db.commit()

    def run(self, sql: str, args: tuple = ()) -> List[sqlite3.Row]:
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
            self.db.commit()
            return rows

    def run_count(self, sql: str, args: tuple = ()) -> int:
        """Run a write and say how many rows it changed (0: someone else got there first)."""
        with self.lock:
            n = self.db.execute(sql, args).rowcount
            self.db.commit()
            return n

    def get(self, person: str, did: str) -> sqlite3.Row:
        rows = self.run("SELECT * FROM drafts WHERE id = ? AND person = ?", (str(did or ""), person))
        if not rows:
            raise Refused(f"There is no draft '{did}'. Use the id list_drafts gives.")
        return rows[0]

    def sender(self, person: str, address: str) -> Optional[sqlite3.Row]:
        rows = self.run("SELECT * FROM senders WHERE person = ? AND address = ?", (person, address))
        return rows[0] if rows else None

    def trusted(self, person: str, address: str) -> bool:
        row = self.sender(person, address) if address else None
        return bool(row and row["trusted"])

    def count_yes(self, person: str, address: str, now: float) -> bool:
        """One more Yes from this person for this sender; True when that makes it trusted."""
        row = self.sender(person, address)
        yes = (row["yes"] if row else 0) + 1
        newly = yes >= TRUST_AFTER and not (row and row["trusted"])
        self.run("INSERT INTO senders (person, address, yes, trusted, since) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT(person, address) DO UPDATE SET yes = excluded.yes, trusted = excluded.trusted, "
                 "since = CASE WHEN excluded.trusted = 1 AND senders.trusted = 0 THEN excluded.since ELSE senders.since END",
                 (person, address, yes, 1 if yes >= TRUST_AFTER else 0, now if yes >= TRUST_AFTER else None))
        return newly

    def forget(self, person: str, address: str) -> None:
        self.run("UPDATE senders SET yes = 0, trusted = 0, since = NULL WHERE person = ? AND address = ?", (person, address))

    def auto_update(self, person: str) -> bool:
        """Whether a later email may change this person's events already in the calendar without asking (Settings ›
        Email, "Update events when a later email changes them"). Off unless they switched it on (4 Dec)."""
        rows = self.run("SELECT auto FROM email_updates WHERE person = ?", (person,))
        return bool(rows and rows[0]["auto"])

    def set_auto_update(self, person: str, on: bool, now: float) -> None:
        self.run("INSERT INTO email_updates (person, auto, changed) VALUES (?, ?, ?) ON CONFLICT(person) DO UPDATE "
                 "SET auto = excluded.auto, changed = excluded.changed", (person, 1 if on else 0, now))


def sender_address(text: Any) -> str:
    """The plain lower-case address from 'Dentist <info@dentist.example>' or 'info@dentist.example'; '' if none."""
    s = str(text or "").strip()
    m = re.search(r"<([^<>]+)>", s)
    s = (m.group(1) if m else s).strip().lower()
    return s if ADDRESS_RE.match(s) else ""


# ── energy (F52): a calendar that protects your energy ──────────────────────────────────────────────────────────
# 29 Nov: "we add too many people into our calendar because there is space but in reality we're low on energy".
# Anything outside the house is an outing (a work evening too). Each event may say how much it takes, in the event
# itself (X-LOGOS-ENERGY); an untagged timed event counts as a normal outing, marked as guessed.
# 2 Dec: it is social energy, so an event says what KIND of plan it is (friends out, friends at ours, a call,
# work, an errand, a trip or big day, a rest day) and each person says what each kind costs them (their "weights");
# time with friends that runs long counts as a big event (hosting a whole evening drains as much as going out).
# The older tags (home, light, normal, heavy) are still read as the weight itself. Whose budget: someone's own
# calendar counts for them; Household for everyone in the household; Other for no one (2 Dec: no "who goes").
# Each person's rules are their own, off until they switch them on; nothing is ever refused because of them: a
# change is saved and the warning said.

KINDS = ("friends_out", "friends_home", "date", "call", "work", "errand", "big")   # date: the two of them (2 Dec)
FRIENDS = ("friends_out", "friends_home")
LEVELS = ("none", "light", "normal", "heavy")             # what a kind may cost
OLD_TAGS = ("home", "light", "normal", "heavy")           # the weight itself (before 2 Dec, and still accepted)
ENERGY = KINDS + ("rest",) + OLD_TAGS
# Calendars whose events never count, so never show or ask what kind of plan they are (2 Dec: no energy for Other).
NO_ENERGY = ("other", "birthdays", "anniversaries")
KIND_WORDS = {"friends_out": "friends, out", "friends_home": "friends at ours", "date": "a date, the two of you",
              "call": "a call", "work": "work",
              "errand": "an errand or appointment", "big": "a trip or big day"}
ENERGY_WORDS = {"home": "nothing", "none": "nothing", "light": "a light outing", "normal": "an outing",
                "heavy": "a big event", "rest": "a rest day"}
WEIGHTS = {"friends_out": "normal", "friends_home": "normal", "date": "light", "call": "normal", "work": "normal",
           "errand": "none", "big": "heavy"}
EVENING = dt.time(17, 0)                # a weekday evening is from 17:00
# name: (on by default, number by default, lowest, highest)
RULES = {
    "week": (True, 3, 1, 14),           # at most n outings a week (Monday to Sunday)
    "row": (True, 2, 1, 7),             # at most n days out in a row
    "evenings": (True, 2, 0, 5),        # at least n weekday evenings free a week
    "weekend": (True, 1, 1, 2),         # at least n days of each weekend with nothing out
    "quiet": (True, 1, 1, 4),           # at least n quiet weekends (nothing out) a month
    "heavy": (True, 2, 1, 4),           # a big event (a wedding, a trip) counts n
    "recovery": (False, 1, 1, 3),       # n days with nothing out after a big event (asked when switched on)
    "long": (True, 4, 2, 10),           # time with friends of n hours or more counts as a big event
}
MAX_WHY = 300
# Time off the budget (9 Dec: "we need a way of marking off a specific amount of time"): days that are not counted
# (a holiday, visitors), as [{"from", "to"}] in a person's settings. What happens on them counts for nothing, so
# no rule is broken by them and the week's bar says so.
OFF_MAX, OFF_DAYS = 24, 366


def clean_off(raw: Any) -> List[Dict[str, str]]:
    if not isinstance(raw, list) or len(raw) > OFF_MAX:
        raise Refused(f"'off' is a list of at most {OFF_MAX} {{from, to}} with dates as YYYY-MM-DD.")
    out = []
    for r in raw:
        try:
            a, b = dt.date.fromisoformat(str(r["from"])), dt.date.fromisoformat(str(r["to"]))
        except (KeyError, TypeError, ValueError):
            raise Refused("Each time off is {from, to} with dates as YYYY-MM-DD.")
        if b < a or (b - a).days >= OFF_DAYS:
            raise Refused("A time off ends on or after the day it starts, and is at most a year.")
        out.append({"from": a.isoformat(), "to": b.isoformat()})
    return sorted({(o["from"], o["to"]): o for o in out}.values(), key=lambda o: (o["from"], o["to"]))


# Fewer outings during an event type (9 Dec, a request: a type that tracks days of lower energy should lower the
# budget while it is on): {type key: n} in a person's settings, for event types of their own. While an event of that type is
# on (its days, run together), more than n outings breaks the rule. The type's name is said to that person only.
DURING_MAX, DURING_TOP = 12, 7
_TYPE_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")


def clean_during(raw: Any) -> Dict[str, int]:
    if not isinstance(raw, dict) or len(raw) > DURING_MAX:
        raise Refused(f"'during' is {{event type: most outings while it is on}}, at most {DURING_MAX} types.")
    for k, n in raw.items():
        if not isinstance(k, str) or not _TYPE_KEY.match(k):
            raise Refused("'during' names event types by their key.")
        if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= DURING_TOP:
            raise Refused(f"'during': a whole number of outings from 0 to {DURING_TOP}.")
    return dict(sorted(raw.items()))


def off_spans(st: Dict[str, Any]) -> List[Tuple[dt.date, dt.date]]:
    return [(dt.date.fromisoformat(o["from"]), dt.date.fromisoformat(o["to"])) for o in st.get("off") or []]


def is_off(d: dt.date, off: Any) -> bool:
    return any(a <= d <= b for a, b in off or ())


def energy_defaults() -> Dict[str, Any]:
    return {"on": False, "checkin": False, "rules": {k: {"on": on, "n": n} for k, (on, n, _, _) in RULES.items()},
            "weights": dict(WEIGHTS), "off": [], "during": {}}


def clean_energy(raw: Any, base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A person's energy settings, checked: {"on", "checkin", "rules": {name: {"on", "n"}}}. What ``raw`` leaves
    out stays as in ``base`` (the defaults when none)."""
    base = base or energy_defaults()
    out = {"on": bool(base.get("on")), "checkin": bool(base.get("checkin")),
           "rules": {k: dict((base.get("rules") or {}).get(k) or energy_defaults()["rules"][k]) for k in RULES},
           "weights": {k: v for k, v in {**WEIGHTS, **(base.get("weights") or {})}.items() if k in KINDS and v in LEVELS}}
    try:
        out["off"] = clean_off(base.get("off") or [])
    except Refused:
        out["off"] = []
    if not isinstance(raw, dict):
        raise Refused("The energy settings are {on, checkin, rules: {name: {on, n}}, weights: {kind: level}}.")
    if raw.get("off") is not None:
        out["off"] = clean_off(raw["off"])
    try:
        out["during"] = clean_during(base.get("during") or {})
    except Refused:
        out["during"] = {}
    if raw.get("during") is not None:
        out["during"] = clean_during(raw["during"])
    weights = raw.get("weights")
    if weights is not None:
        if not isinstance(weights, dict):
            raise Refused("'weights' is {kind: level}.")
        for k, v in weights.items():
            if k not in KINDS:
                raise Refused(f"There is no kind '{k}'. The kinds: {', '.join(KINDS)}.")
            if v not in LEVELS:
                raise Refused(f"Kind '{k}' costs one of: {', '.join(LEVELS)}.")
            out["weights"][k] = v
    for flag in ("on", "checkin"):
        if flag in raw:
            if not isinstance(raw[flag], bool):
                raise Refused(f"'{flag}' is true or false.")
            out[flag] = raw[flag]
    rules = raw.get("rules")
    if rules is not None:
        if not isinstance(rules, dict):
            raise Refused("'rules' is {name: {on, n}}.")
        for k, v in rules.items():
            if k not in RULES:
                raise Refused(f"There is no rule '{k}'. The rules: {', '.join(RULES)}.")
            if not isinstance(v, dict):
                raise Refused(f"Rule '{k}' is {{on, n}}.")
            if "on" in v:
                if not isinstance(v["on"], bool):
                    raise Refused(f"Rule '{k}': 'on' is true or false.")
                out["rules"][k]["on"] = v["on"]
            if "n" in v:
                lo, hi = RULES[k][2], RULES[k][3]
                if isinstance(v["n"], bool) or not isinstance(v["n"], int) or not lo <= v["n"] <= hi:
                    raise Refused(f"Rule '{k}': n is a whole number from {lo} to {hi}.")
                out["rules"][k]["n"] = v["n"]
    return out


def energy_tag(text: Any) -> str:
    """'' or one of ENERGY; anything else is refused."""
    tag = str(text or "").strip().lower()
    if tag and tag not in ENERGY:
        raise Refused(f"energy is one of: {', '.join(ENERGY)}.")
    return tag


def classify(ev: Dict[str, Any]) -> Tuple[str, bool]:
    """(tag, guessed): the event's own tag; else an untagged timed (busy) event is a normal outing, guessed; anything
    else ("", False) counts for nothing."""
    tag = str(ev.get("energy") or "").strip().lower()
    if ev.get("cancelled") or ev.get("reminder") or ev.get("birthday") or ev.get("anniversary"):
        return "", False                    # a reminder, a birthday or an anniversary takes nothing (2 Dec)
    if tag in ENERGY:
        return tag, False
    # A yearly event is a day to remember, not an outing (2 Dec): birthdays and anniversaries imported from
    # Google came in as timed events (02:00 to 16:00) and counted as guessed outings. Only a tag makes one count.
    if ev.get("all_day") or ev.get("transparent") or ev.get("yearly"):
        return "", False
    # Added from an email and titled as a parcel delivery or collection (``from_email``, see Service._read): not an
    # outing, even when the job gave it no kind. Only a tag makes one count.
    if ev.get("from_email") and DROP_OFF & set(title_words(ev.get("title") or "")):
        return "", False
    return "normal", True


def local_days(ev: Dict[str, Any], tz: Any) -> List[dt.date]:
    """The days (in ``tz``) an event covers; at most 62."""
    if ev.get("all_day"):
        s, e = ev["start"], ev["end"]
        s = s.date() if isinstance(s, dt.datetime) else s
        e = e.date() if isinstance(e, dt.datetime) else e
        n = max(1, (e - s).days)
        return [s + dt.timedelta(days=k) for k in range(min(n, 62))]
    s, e = _instant(ev["start"], tz).astimezone(tz), _instant(ev["end"], tz).astimezone(tz)
    last = (e - dt.timedelta(microseconds=1)).date() if e > s else s.date()
    n = max(1, (last - s.date()).days + 1)
    return [s.date() + dt.timedelta(days=k) for k in range(min(n, 62))]


def evenings_of(ev: Dict[str, Any], tz: Any, days: List[dt.date]) -> set:
    """The days whose evening (from 17:00) the event takes: all of them for an all-day outing."""
    if ev.get("all_day"):
        return set(days)
    s, e = _instant(ev["start"], tz).astimezone(tz), _instant(ev["end"], tz).astimezone(tz)
    out = set()
    for d in days:
        if max(s, dt.datetime.combine(d, EVENING, tz)) < min(e, dt.datetime.combine(d + DAY, dt.time(), tz)):
            out.add(d)
    return out


def level_of(ev: Dict[str, Any], tag: str, rules: Dict[str, Any], weights: Optional[Dict[str, str]] = None) -> str:
    """What a tag costs this person: none, light, normal, heavy or rest. A kind is weighed by their weights; time
    with friends of the 'long' rule's hours or more (or all day) is heavy."""
    if tag in ("rest",) + OLD_TAGS:
        return "none" if tag == "home" else tag
    level = ({**WEIGHTS, **(weights or {})}).get(tag, "normal")
    long_ = (rules.get("long") or {"on": False})
    if tag in FRIENDS and level in ("light", "normal") and long_.get("on"):
        if ev.get("all_day"):
            return "heavy"
        try:
            s, e = _instant(ev["start"], dt.timezone.utc), _instant(ev["end"], dt.timezone.utc)
            if (e - s) >= dt.timedelta(hours=int(long_.get("n") or 4)):
                return "heavy"
        except Exception:
            pass
    return level


def outing(ev: Dict[str, Any], tz: Any, rules: Dict[str, Any], title: str = "", ref: str = "",
           weights: Optional[Dict[str, str]] = None, off: Any = None) -> Optional[Dict[str, Any]]:
    """What an event takes out of a person: {"days", "evenings", "weight", "heavy", "guessed", "tag", "title", "id"},
    or None when it is not an outing. A rest day is one too, with weight 0 and "tag": "rest"."""
    tag, guessed = classify(ev)
    if not tag:
        return None
    level = level_of(ev, tag, rules, weights)
    if level not in ("light", "normal", "heavy", "rest"):
        return None
    days = local_days(ev, tz)
    if off and level != "rest":             # days marked as time off the budget count for nothing
        days = [d for d in days if not is_off(d, off)]
        if not days:
            return None
    heavy = rules["heavy"]["n"] if rules["heavy"]["on"] else 1
    weight = {"light": 0.5, "normal": 1.0, "heavy": float(heavy), "rest": 0.0}[level]
    return {"days": days, "evenings": evenings_of(ev, tz, days) if level != "rest" else set(), "weight": weight,
            "heavy": level == "heavy", "level": level, "guessed": guessed, "tag": tag, "title": title or ev.get("title") or "",
            "id": ref or ev.get("name") or "", "private": bool(ev.get("private"))}


def monday_of(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def num(x: float) -> str:
    """2 -> '2', 2.5 -> '2½'."""
    whole = int(x)
    return str(whole) if x == whole else (f"{whole}½" if whole else "½")


def span_words(a: dt.date, b: dt.date) -> str:
    """'7–13 Dec', '28 Dec – 3 Jan'."""
    if a == b:
        return f"{a.day} {a:%b}"
    if a.month == b.month:
        return f"{a.day}–{b.day} {b:%b}"
    return f"{a.day} {a:%b} – {b.day} {b:%b}"


def assess(rules: Dict[str, Any], outs: List[Dict[str, Any]], lo: dt.date, hi: dt.date,
           during: Any = None) -> List[Dict[str, Any]]:
    """Every rule broken between ``lo`` and ``hi`` (both included): {"rule", "days" (the days it is about), and what
    it says}. Weeks and months are looked at only when they are wholly inside."""
    R = {k: v for k, v in rules.items() if v.get("on")}
    out_days: Dict[dt.date, List[Dict[str, Any]]] = {}
    evenings, rest = set(), set()
    for o in outs:
        if o["tag"] == "rest":
            rest.update(o["days"])
            continue
        for d in o["days"]:
            out_days.setdefault(d, []).append(o)
        evenings |= o["evenings"]
    found: List[Dict[str, Any]] = []
    weeks = []
    w = monday_of(lo) if lo.weekday() == 0 else monday_of(lo) + dt.timedelta(days=7)
    while w + dt.timedelta(days=6) <= hi:
        weeks.append(w)
        w += dt.timedelta(days=7)
    for w in weeks:
        days = {w + dt.timedelta(days=k) for k in range(7)}
        if "week" in R:
            total = sum(o["weight"] for o in outs if o["tag"] != "rest" and days & set(o["days"]))
            if total > R["week"]["n"]:
                found.append({"rule": "week", "days": days, "total": total, "n": R["week"]["n"], "from": w})
        if "evenings" in R:
            free = [d for d in sorted(days) if d.weekday() < 5 and d not in evenings]
            if len(free) < R["evenings"]["n"]:
                found.append({"rule": "evenings", "days": {d for d in days if d.weekday() < 5}, "free": len(free),
                              "n": R["evenings"]["n"], "from": w})
    if "row" in R:
        run: List[dt.date] = []
        for d in sorted(out_days) + [None]:
            if d is not None and run and d == run[-1] + DAY:
                run.append(d)
                continue
            if len(run) > R["row"]["n"]:
                found.append({"rule": "row", "days": set(run), "length": len(run), "n": R["row"]["n"], "from": run[0],
                              "to": run[-1]})
            run = [d] if d is not None else []
    if "weekend" in R:
        d = lo + dt.timedelta(days=(5 - lo.weekday()) % 7)
        while d + DAY <= hi:
            pair = [d, d + DAY]
            free = [x for x in pair if x not in out_days]
            if len(free) < R["weekend"]["n"]:
                found.append({"rule": "weekend", "days": set(pair), "free": len(free), "n": R["weekend"]["n"], "from": d})
            d += dt.timedelta(days=7)
    if "quiet" in R:
        m = dt.date(lo.year, lo.month, 1)
        while m <= hi:
            nm = dt.date(m.year + m.month // 12, m.month % 12 + 1, 1)
            if m >= lo and nm - DAY <= hi:
                sats = [m + dt.timedelta(days=k) for k in range((nm - m).days) if (m + dt.timedelta(days=k)).weekday() == 5]
                quiet = [s for s in sats if s not in out_days and s + DAY not in out_days]
                if len(quiet) < R["quiet"]["n"]:
                    found.append({"rule": "quiet", "days": {x for s in sats for x in (s, s + DAY)}, "quiet": len(quiet),
                                  "n": R["quiet"]["n"], "month": m})
            m = nm
    if "recovery" in R:
        for o in outs:
            if not o["heavy"]:
                continue
            end = max(o["days"])
            for k in range(1, R["recovery"]["n"] + 1):
                d = end + dt.timedelta(days=k)
                if d in out_days and not any(x is o for x in out_days[d]) and lo <= d <= hi:
                    found.append({"rule": "recovery", "days": {d}, "day": d, "after": end, "n": R["recovery"]["n"]})
    for d in sorted(rest):
        if d in out_days and lo <= d <= hi:
            found.append({"rule": "rest", "days": {d}, "day": d})
    for span in during or ():                  # while an event of a type is on: at most n outings
        total = sum(o["weight"] for o in outs if o["tag"] != "rest" and span["days"] & set(o["days"]))
        if total > span["n"]:
            found.append({"rule": "during", "days": set(span["days"]), "total": total, "n": span["n"],
                          "label": span["label"], "from": min(span["days"]), "to": max(span["days"])})
    return found


def breach_words(b: Dict[str, Any], own: bool = True) -> str:
    """One broken rule in plain words: "3 days out in a row, Thu–Sat"; "4 this week (7–13 Dec), your budget is 3"."""
    r = b["rule"]
    if r == "week":
        w = b["from"]
        return f"{num(b['total'])} this week ({span_words(w, w + dt.timedelta(days=6))}), {'your budget is' if own else 'budget'} {b['n']}"
    if r == "row":
        return f"{b['length']} days out in a row, {b['from']:%a}–{b['to']:%a}"
    if r == "evenings":
        w = b["from"]
        free = "no weekday evening" if not b["free"] else f"only {b['free']} weekday evening{'s' if b['free'] != 1 else ''}"
        return f"{free} free in the week of {span_words(w, w + dt.timedelta(days=6))}, {'you keep' if own else 'keeps'} {b['n']}"
    if r == "weekend":
        s = b["from"]
        return (f"out both days of the weekend {span_words(s, s + DAY)}" if b["n"] == 1
                else f"out on the weekend {span_words(s, s + DAY)}, {'you keep' if own else 'keeps'} it free")
    if r == "quiet":
        name = f"{b['month']:%B}"
        return (f"no quiet weekend left in {name}" if not b["quiet"]
                else f"only {b['quiet']} quiet weekend{'s' if b['quiet'] != 1 else ''} left in {name}, {'you want' if own else 'wants'} {b['n']}")
    if r == "recovery":
        return f"out on {b['day']:%a} {b['day'].day} {b['day']:%b}, too soon after a big event ({b['after']:%a} {b['after'].day})"
    if r == "during":
        many = f"{num(b['total'])} outing{'' if b['total'] == 1 else 's'}"
        keep = "none" if not b["n"] else str(b["n"])
        if own:
            return f"{many} during {b['label']} ({span_words(b['from'], b['to'])}), you keep it to {keep}"
        return f"{many} on {span_words(b['from'], b['to'])}, keeps those days to {keep}"      # never the type's name
    if r == "rest":
        return f"{b['day']:%a} {b['day'].day} {b['day']:%b} is a rest day{' you kept free' if own else ''}"
    return r


def week_load(rules: Dict[str, Any], outs: List[Dict[str, Any]], w: dt.date, off: Any = None) -> Dict[str, Any]:
    """One week (from Monday ``w``): how many outings, the budget, which days are out, free weekday evenings."""
    days = {w + dt.timedelta(days=k) for k in range(7)}
    counted = [o for o in outs if o["tag"] != "rest" and days & set(o["days"])]
    total = sum(o["weight"] for o in counted)
    out_days = sorted({d for o in counted for d in o["days"] if d in days})
    evenings = {d for o in counted for d in o["evenings"]}
    budget = rules["week"]["n"] if rules["week"]["on"] else None
    aim = rules["evenings"]["n"] if rules["evenings"]["on"] else None
    free = len([d for d in days if d.weekday() < 5 and d not in evenings])
    return {"evenings_aim": aim, "evenings_short": aim is not None and free < aim,
            "off_days": sorted(d.isoformat() for d in days if is_off(d, off)),
            "from": w.isoformat(), "to": (w + dt.timedelta(days=6)).isoformat(), "outings": total,
            "said": num(total), "budget": budget, "over": budget is not None and total > budget,
            "full": budget is not None and total >= budget,
            "days_out": [d.isoformat() for d in out_days],
            "free_evenings": len([d for d in days if d.weekday() < 5 and d not in evenings]),
            "guessed": len([o for o in counted if o["guessed"]]),
            "rest_days": sorted({d.isoformat() for o in outs if o["tag"] == "rest" for d in o["days"] if d in days})}


def month_quiet(rules: Dict[str, Any], outs: List[Dict[str, Any]], m: dt.date, today: dt.date) -> Dict[str, Any]:
    """A month's weekends: which are still free (nothing out), which are kept free (rest days), and one to keep."""
    nm = dt.date(m.year + m.month // 12, m.month % 12 + 1, 1)
    out_days = {d for o in outs if o["tag"] != "rest" for d in o["days"]}
    rest = {d for o in outs if o["tag"] == "rest" for d in o["days"]}
    sats = [m + dt.timedelta(days=k) for k in range((nm - m).days) if (m + dt.timedelta(days=k)).weekday() == 5]
    free = [s for s in sats if s not in out_days and s + DAY not in out_days]
    kept = [s for s in free if s in rest and s + DAY in rest]
    ahead = [s for s in free if s not in kept and s >= today]
    aim = rules["quiet"]["n"] if rules["quiet"]["on"] else 0
    return {"month": m.strftime("%Y-%m"), "name": m.strftime("%B"), "aim": aim,
            "free_weekends": [s.isoformat() for s in free], "kept_weekends": [s.isoformat() for s in kept],
            "suggest": ahead[0].isoformat() if aim and len(kept) < aim and ahead else "",
            "short": bool(aim) and len(free) < aim}


class Service:
    """``agents``: name -> {"token", "timezone", "full": {key: {"path", "label"}}, "read": {key: {"path", "label"}},
    "busy": {key: {"paths", "label"}}}. ``full`` calendars can be changed; ``read`` ones (another
    person's) are seen in full but never changed; ``busy`` ones show only when someone is busy.

    ``people`` (F52): name -> {"label", "timezone", "own": their calendar's path, "shared": the paths of their
    household's Household calendar (Other counts for no one)}: whose energy budget an event counts against."""

    def __init__(self, dav: CalDAV, agents: Dict[str, Dict[str, Any]], log: Callable[[str], None] = print,
                 clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc),
                 drafts: Optional[Drafts] = None, people: Optional[Dict[str, Dict[str, Any]]] = None,
                 origin_key: bytes = b""):
        self.dav, self.agents, self.log, self.clock = dav, agents, log, clock
        self.origin_key = origin_key
        self.people = people or {}
        self.drafts = drafts or Drafts()
        self.cache = EventCache()
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="caldav")
        self._locks: Dict[str, threading.Lock] = {}
        self._locks_lock = threading.Lock()

    # reading: only ever called with paths taken from the asking agent's own definition

    def _read(self, agent: str, paths: List[str], a: dt.datetime, b: dt.datetime) -> Dict[str, List[Dict[str, Any]]]:
        """Each calendar's event instances that may fall in [a, b) (``overlaps`` decides exactly),
        the calendars read at the same time, as ``agent`` may see them: this is the one way into a calendar's events, and
        another person's private event comes out of it as :func:`hidden_event` (its time and nothing else, ``hidden``
        true). Full only for the person whose own calendar it is, so a read path added later is hidden by default."""
        paths = list(dict.fromkeys(paths))
        if len(paths) <= 1:
            got = {p: self._read_one(p, a, b) for p in paths}
        else:
            got = dict(zip(paths, self.pool.map(lambda p: self._read_one(p, a, b), paths)))
        got = self._mark_mailed(got)
        return {p: ([hidden_event(ev) if ev.get("private") else ev for ev in evs] if self._hides(agent, p) else evs)
                for p, evs in got.items()}

    def _mark_mailed(self, got: Dict[str, List[Dict[str, Any]]]) -> Dict[str, List[Dict[str, Any]]]:
        """Mark ``from_email`` on a parcel delivery or collection added from an email (a draft with a sender that
        became this event), so ``classify`` does not count it as an outing. The drafts are asked only when a
        title has one of the DROP_OFF words; the cached events are copied, never changed."""
        if not any(DROP_OFF & set(title_words(ev.get("title") or "")) for evs in got.values() for ev in evs):
            return got
        mailed = {str(r["event_id"]).partition("/")[2] for r in self.drafts.run(
            "SELECT event_id FROM drafts WHERE status = 'added' AND sender != '' AND event_id IS NOT NULL")}
        return {p: [{**ev, "from_email": True} if ev.get("name") in mailed else ev for ev in evs]
                for p, evs in got.items()}

    def _read_one(self, path: str, a: dt.datetime, b: dt.datetime) -> List[Dict[str, Any]]:
        want = months(a - DAY, b + DAY)            # a day each side: all-day events in any time zone
        version = self.dav.version(path)
        with self._locks_lock:
            lock = self._locks.setdefault(path, threading.Lock())
        with lock:                                  # one read per calendar at a time; the next one hits
            have = {m: self.cache.get(path, m, version) for m in want}
            missing = [m for m in want if have[m] is None]
            if missing:
                lo, hi = missing[0] - 2 * DAY, next_month(missing[-1]) + 2 * DAY
                found = [{**ev, "name": name, "notes": ev["notes"][:300]}
                         for name, ics in self.dav.items(path, lo, hi) for ev in instances(ics, lo, hi)]
                for m in missing:
                    have[m] = [ev for ev in found if overlaps(ev, m - DAY, next_month(m) + DAY, dt.timezone.utc)]
                    self.cache.put(path, m, version, have[m])
        out, seen = [], set()
        for m in want:
            for ev in have[m]:
                key = (ev["name"], ev["start"], ev["end"], ev["title"])
                if key not in seen:
                    seen.add(key)
                    out.append(ev)
        return out

    def _put(self, path: str, ics: str, etag: str = "") -> None:
        try:
            self.dav.put(path, ics, etag)
        finally:
            self._changed(path)

    def _changed(self, path: str) -> None:
        """This service changed something in ``path``: what was read of it is out of date now."""
        self.cache.forget(path.rsplit("/", 1)[0] + "/")

    # history (16 Dec): what this service did to each calendar, for the people who see that calendar

    def _hide_history(self, path: str, key: str, old_path: str, event_id: str) -> None:
        """An event made private: its earlier history lines (its adding, its changes) say no more than "a private event"."""
        try:
            self.drafts.run("UPDATE history SET private = 1, title = ?, start = '', was = '', event = '' "
                            "WHERE path = ? AND (event = ? OR event = ?)",
                            (PRIVATE_WORDS, path.rsplit("/", 1)[0] + "/", event_id, f"{key}/{urllib.parse.unquote(path.rsplit('/', 1)[1])}"))
        except Exception as err:
            self.log(f"history not hidden: {type(err).__name__}")

    def _record(self, agent: str, path: str, action: str, title: str, start: str = "", was: Optional[Dict[str, str]] = None,
                event: str = "", note: str = "", private: bool = False) -> None:
        """One line of a calendar's history: ``action`` (added, changed, moved_in, moved_out, removed) on the calendar
        at ``path`` (its collection), by whom (the person, or the household) and how (the person on the Calendar
        screen, or an agent). Kept with the drafts, :data:`HISTORY_DAYS` days. Never in the way of the change itself.
        A change made straight in the calendar from a phone's own app does not pass here, and is not listed.
        A private event's line keeps no title, time or what changed (only that something was added, changed or removed),
        and is read back by its own person alone."""
        if private:
            title, start, was, event = PRIVATE_WORDS, "", None, ""
        try:
            now = self.clock().timestamp()
            self.drafts.run("INSERT INTO history (at, path, action, title, start, was, by, via, event, note, private) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (now, path.rsplit("/", 1)[0] + "/", action, str(title or "")[:MAX_TEXT], str(start or ""),
                             json.dumps(was, ensure_ascii=False) if was else "", self._by(agent),
                             "person" if self.agents[agent].get("editor") else "agent", str(event or ""), str(note or "")[:200],
                             1 if private else 0))
            self.drafts.run("DELETE FROM history WHERE at < ?", (now - HISTORY_DAYS * 86400,))
        except Exception as err:                    # the calendar was changed; only its history line is missing
            self.log(f"{agent} history not written: {type(err).__name__}")

    def history(self, agent: str, calendar: str = "", before: Any = 0) -> Dict[str, Any]:
        """What happened to the calendars this agent (or key) sees in full, its own and the ones it may only read,
        newest first: never a calendar it knows only the busy times of. ``calendar``: that one only; ``before``: an
        entry's id, for the ones before it."""
        a = self.agents[agent]
        seen = {**({} if a.get("household_agent") else (a.get("read") or {})), **(a.get("full") or {})}   # never its people's history
        if calendar:
            if calendar not in seen:
                raise Refused(f"'{calendar}' is not a calendar you can see. Yours: {', '.join(seen) or 'none'}.")
            seen = {calendar: seen[calendar]}
        by_path = {v["path"]: (k, str(v.get("label") or k)) for k, v in seen.items() if v.get("path")}
        if not by_path:
            return {"history": [], "days": HISTORY_DAYS, "more": False}
        try:
            before = int(before or 0)
        except (TypeError, ValueError):
            before = 0
        marks = ",".join("?" * len(by_path))
        hidden = [p for p in by_path if self._hides(agent, p)]     # another person's private lines are never read at all
        rows = self.drafts.run(f"SELECT * FROM history WHERE path IN ({marks}) AND at > ? "
                               + (f"AND NOT (private = 1 AND path IN ({','.join('?' * len(hidden))})) " if hidden else "")
                               + ("AND id < ? " if before > 0 else "") + "ORDER BY id DESC LIMIT ?",
                               (*by_path, self.clock().timestamp() - HISTORY_DAYS * 86400, *hidden,
                                *((before,) if before > 0 else ()), HISTORY_PAGE + 1))
        tz = self.tz(agent)
        out = []
        for r in rows[:HISTORY_PAGE]:
            key, label = by_path[r["path"]]
            who = self._by_name(r["by"])
            if r["via"] == "agent" and r["by"] != HOUSEHOLD_BY:
                who = f"{who}'s agent"
            item = {"id": r["id"], "at": show(dt.datetime.fromtimestamp(r["at"], dt.timezone.utc), tz), "calendar": key,
                    "shows": label, "action": r["action"], "title": r["title"], "start": r["start"],
                    "by": who[:1].upper() + who[1:]}
            if r["was"]:
                try:
                    item["was"] = json.loads(r["was"])
                except ValueError:
                    pass
            for k in ("event", "draft", "note"):
                if r[k]:
                    item[k] = r[k]
            out.append(item)
        return {"history": out, "days": HISTORY_DAYS, "more": len(rows) > HISTORY_PAGE}

    def agent_for_token(self, token: str) -> Optional[str]:
        for name, a in self.agents.items():
            if token and a.get("token") and hmac.compare_digest(token.encode(), a["token"].encode()):
                return name
        return None

    def origin_facts(self) -> Dict[str, Any]:
        """For the health answer (``logos doctor`` compares it with the gateway's): a short fingerprint of the origin-ticket
        key ("" with none), and for each household agent how many people's calendars it reads in full."""
        return {"origin_key": hashlib.sha256(self.origin_key).hexdigest()[:8] if self.origin_key else "",
                "household_people": {n: sum(1 for k in (a.get("read") or {}) if k not in LOWERED_KEYS)
                                     for n, a in self.agents.items() if a.get("household_agent")}}

    def origin_of(self, agent: str, ticket: Any) -> Tuple[str, str]:
        """What the gateway's origin ticket (gateway/origin_ticket.py, its key in the config) vouches for on a call of the
        household agent: ``("person", "")`` (a household person asked, in a chat with no one outside the household) or
        ``("speaker", "")``; else ``("", reason)`` with one fixed word: no_key, no_ticket, bad_ticket, other_agent,
        expired, origin_<kind> (a job, an agent, a routine, an accepted request, an unknown start) or mixed. Other agents:
        always ``("person", "")`` (nothing to decide)."""
        if not self.agents[agent].get("household_agent"):
            return "person", ""
        if not self.origin_key:
            return "", "no_key"
        if not ticket:
            return "", "no_ticket"
        try:
            body, mac = str(ticket).split(".")
            good = hmac.new(self.origin_key, body.encode("ascii"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(good, mac):
                return "", "bad_ticket"
            got = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            origin, exp = str(got.get("origin") or ""), got.get("exp")
            if got.get("agent") != agent:
                return "", "other_agent"
            if not isinstance(exp, (int, float)) or isinstance(exp, bool):
                return "", "bad_ticket"
            if exp <= self.clock().timestamp():
                return "", "expired"
        except (ValueError, TypeError, UnicodeError, AttributeError):
            return "", "bad_ticket"
        kind, _, who = origin.partition(":")
        if kind not in ("person", "speaker") or not who:
            return "", "origin_" + (re.sub(r"[^a-z]", "", kind.lower())[:12] or "unknown")
        if got.get("mixed") is True:
            return "", "mixed"
        return kind, ""

    def tz(self, agent: str) -> ZoneInfo:
        return ZoneInfo(self.agents[agent].get("timezone") or "UTC")

    def _full(self, agent: str, key: str, draft: bool = False) -> Dict[str, str]:
        # Every change goes through here: a person's reader key (the dashboard's Home) changes nothing. ``draft``: only
        # a draft for the person to add (propose_event), which a calendar marked ``suggest`` allows (Settings ›
        # Permissions, stage 2: the household admin set that agent to Suggest there).
        if self.agents[agent].get("read_only"):
            raise Refused("This is a read-only view of the calendars: nothing can be changed with it.")
        full = self.agents[agent].get("full") or {}
        read = self.agents[agent].get("read") or {}
        if key in read:
            mine = key in LOWERED_KEYS or (read[key].get("extra") and read[key].get("owner") == self._me(agent))
            if self.agents[agent].get("household_agent") and not mine:
                raise Refused(f"You can read '{key}', not change it: its person changes it, or asks their own agent. "
                              "Tell whoever asked.")
            if not mine:
                raise Refused(f"'{key}' is someone else's calendar: you can see it but never change it. "
                              "It needs their OK first: send their agent a question through the noticeboard with "
                              "the whole change; their agent asks them and makes it if they agree.")
            raise Refused(f"'{key}' is a calendar you may only look at (Settings › Permissions): you cannot change it or "
                          "suggest changes in it. Tell your person what to change, and they change it themselves.")
        if key not in full:
            raise Refused(f"'{key}' is not a calendar you can change. Yours: {', '.join(full) or 'none'}.")
        if full[key].get("suggest") and not draft:
            raise Refused(f"In '{key}' you may only suggest (Settings › Permissions): use propose_event; your person adds "
                          "or discards the draft on the Calendar screen. You cannot add, change, cancel or accept "
                          "anything there yourself.")
        return full[key]

    def _suggest_only(self, agent: str, key: str) -> bool:
        return bool(((self.agents[agent].get("full") or {}).get(key) or {}).get("suggest"))

    def _target(self, agent: str, event_id: str) -> Tuple[str, str]:
        key, _, name = str(event_id or "").partition("/")
        cal = self._full(agent, key)
        if not NAME_RE.match(name):
            raise Refused(f"'{event_id}' is not an event id. Use the id list_events gives.")
        return key, cal["path"] + urllib.parse.quote(name)

    def _by(self, agent: str) -> str:
        """What X-LOGOS-BY says for an event this agent (or key) adds: its person, else the household."""
        return self._me(agent) or HOUSEHOLD_BY

    def _personal_of(self, path: str) -> Optional[str]:
        """Whose own calendar (``/<person>/personal/``) a path is; None for any other calendar."""
        m = PERSONAL_PATH.match(str(path or ""))
        return m.group(1) if m else None

    def _person_label(self, person: Optional[str]) -> str:
        return str((self.people.get(person or "") or {}).get("label") or person or "their person")

    def _foreign_words(self, agent: str, path: str) -> Refused:
        """The refusal for another person's series with a private date: a person on the screen is told whose it is."""
        if self.agents[agent].get("editor"):
            owner = self._personal_of(path.rsplit("/", 1)[0] + "/")
            label = self._person_label(owner)
            return Refused(f"Only {label} can change when this repeats or cancel it.")
        return Refused(REPEATING_WORDS)

    def _sole_me(self, agent: str) -> Optional[str]:
        """The person whose private events this agent may have in full: its person, but only when no one else owns the
        agent too (a shared agent, ``shared`` in its config, is no one's: private events are busy time for it)."""
        return None if self.agents[agent].get("shared") else self._me(agent)

    def _hides(self, agent: str, path: str) -> bool:
        """Whether this agent (or key) sees the private events in this calendar only as busy time: it is another
        person's own calendar. The household agent has no person, so it is every person's."""
        owner = self._personal_of(path)
        return owner is not None and owner != self._sole_me(agent)

    def _own_personal(self, agent: str, path: str) -> bool:
        owner = self._personal_of(path)
        return owner is not None and owner == self._sole_me(agent)

    def _hidden_object(self, agent: str, path: str, events: List[Any]) -> bool:
        """Whether this object is, for this agent, an event it knows only as busy time: it is in another person's own
        calendar and its series (or its one event) is private. A public series with one private change is not hidden."""
        if not self._hides(agent, path.rsplit("/", 1)[0] + "/"):
            return False
        masters = [e for e in events if "recurrence-id" not in e.contents] or events
        return any(comp_private(e) for e in masters)

    def _private_ok(self, agent: str, path: str, private: Any, new: bool = False) -> Optional[bool]:
        """``private`` as given: True or False, or None when not said. Saying it at all (either way) is only for the
        person's own calendar: for anyone else, ticking and unticking both are refused. A new event has nothing to
        untick, so ``new`` lets a plain False through anywhere."""
        if private is None or private == "":
            return None
        on = private is True or str(private).strip().lower() in ("1", "true", "yes", "on")
        if self.agents[agent].get("shared") and self._me(agent) and (on or not new):
            raise Refused(f"This agent is shared, so it does not see or set private events: {self._person_label(self._me(agent))} "
                          "ticks Private on the Calendar screen.")
        if not self._own_personal(agent, path) and (on or not new):
            raise Refused("Only an event in your own calendar ('personal') can be private; Household, Other, Birthdays and "
                          "event types are for everyone who sees them.")
        return on

    def _by_name(self, by: str) -> str:
        if by == HOUSEHOLD_BY:
            return "the household agent"
        return str((self.people.get(by) or {}).get("label") or by)

    def _may_change(self, agent: str, key: str, ev: Any) -> None:
        """Changing, moving or cancelling an event in Household or Other (household admin, 3 Dec): an agent may when
        it added it, its person did, or no one in particular did. A person's agent may change one the household agent
        added (the household's, everyone's); the household agent only its own. One another person added needs that
        person's OK, asked through the noticeboard; their agent may then make it, it being its own person's. An
        unstamped event (from before 3 Dec, or added on a phone) is open to every agent. The person themselves, on the
        Calendar screen (their editor key), is never stopped here."""
        if key not in OWNED_SHARED or self.agents[agent].get("editor"):
            return
        by = str(ev.contents[BY_MARK][0].value).strip().lower() if BY_MARK in ev.contents else ""
        mine = self._by(agent)
        if not by or by == mine or (by == HOUSEHOLD_BY and mine != HOUSEHOLD_BY):
            return
        who = self._by_name(by)
        title = str(ev.summary.value) if "summary" in ev.contents else "this event"
        raise Refused(f"'{title}' in {key} was added by {who}: changing, moving or cancelling it needs {who}'s OK "
                      f"first. Send {who}'s agent a question through the noticeboard with the whole change; their "
                      "agent asks them and makes it if they agree.")

    # tools

    def calendars(self, agent: str) -> Dict[str, Any]:
        a = self.agents[agent]
        access = "read only" if a.get("read_only") else "read and change"
        # A person's further calendar of their own (calendar_host extras) says so, with its colour: the Calendar screen
        # shows it by its name, and asks no kind of plan for it.
        me = self._me(agent) if a.get("editor") or a.get("read_only") else None
        # It is private (an event type's name can say something private): the speaker privacy filter
        # (gateway/speaker_privacy.py) holds a spoken answer that listed one while private details may not be said.
        # "private_calendars" leads the output so the gateway sees it in hermes's short preview of the result.
        # "shared": shared with them to change (7 Dec review: its alerts ring them too, calendar_alerts).
        more = lambda v: {"extra": True, "private": True, "colour": str(v.get("colour") or ""),
                          **({"mine": True} if me and v.get("owner") == me else {}),
                          **({"shared": True} if me and me in (v.get("shared_with") or []) else {})} if v.get("extra") else {}
        listed = ([{"name": k, "shows": v["label"], "access": "suggest only (propose_event: your person adds it)"
                    if v.get("suggest") else access, **more(v)} for k, v in (a.get("full") or {}).items()]
                  + [{"name": k, "shows": v["label"], "access": "read only (see, never change)", **more(v)}
                     for k, v in (a.get("read") or {}).items()]
                  + [{"name": k, "shows": v["label"], "access": "busy times only"} for k, v in (a.get("busy") or {}).items()])
        return {"private_calendars": sum(1 for c in listed if c.get("private")), "calendars": listed,
                "timezone": a.get("timezone") or "UTC"}

    def list_events(self, agent: str, start: str, end: str = "", people: str = "", origin: str = "person",
                    why: str = "") -> Dict[str, Any]:
        """The household agent's people's calendars are in full or as busy times. ``origin`` and ``why`` are what
        :meth:`origin_of` says of the call: "person" (a chat of household people: in full unless ``people`` is "busy"),
        "speaker" (busy times unless ``people`` is "full") or "" (not vouched for, ``why`` the reason: busy times,
        whatever ``people`` says). Household and Other lowered to read stay in full. The household agent's result leads
        with ``people_events``: how many events it returns in full from people's own calendars (the speaker's privacy
        filter reads it). Other agents ignore ``people``."""
        tz = self.tz(agent)
        a, b = window(start, end, tz)
        events, busy = [], []
        me = self.agents[agent]
        house = bool(me.get("household_agent"))
        reads = dict(me.get("read") or {})
        busy_only = dict(me.get("busy") or {})
        ask = str(people or "").lower()
        persons = {k: v for k, v in reads.items() if k not in LOWERED_KEYS} if house else {}
        demoted = bool(persons) and (not origin or ask == "busy" or (origin == "speaker" and ask != "full"))
        if demoted:                                  # its people's calendars as busy times only
            busy_only.update({k: {"paths": [v["path"]], "label": v["label"]} for k, v in persons.items()})
            reads = {k: v for k, v in reads.items() if k not in persons}
            if not origin:
                self.log(f"{agent} list_events people demoted: {why or 'no_ticket'}")
        seen = [(read_only, key, cal) for read_only, cals in ((False, me.get("full") or {}), (True, reads))
                for key, cal in cals.items()]
        got = self._read(agent, [cal["path"] for _, _, cal in seen] + [p for cal in busy_only.values() for p in cal["paths"]], a, b)
        hidden: Dict[str, Tuple[Dict[str, Any], List[Dict[str, Any]]]] = {}
        for read_only, key, cal in seen:
            hide, owned = self._hides(agent, cal["path"]), self._personal_of(cal["path"]) is not None
            if hide:
                hidden[key] = (cal, [])
            for ev in got[cal["path"]]:
                if ev["cancelled"] or not overlaps(ev, a, b, tz):
                    continue
                if ev.get("hidden"):
                    hidden[key][1].append(ev)       # another person's private event: a time block only, below
                    continue
                item = {"id": f"{key}/{ev['name']}", "calendar": key, "title": ev["title"],
                        "start": show(ev["start"], tz), "end": show(ev["end"], tz),
                        "all_day": ev["all_day"], "location": ev["location"],
                        "notes": ev["notes"][:300], "repeats": ev["repeats"]}
                if ev.get("rule"):
                    item["rule"] = ev["rule"]       # daily, weekly, monthly or yearly: the form shows it
                    if ev.get("every", 1) > 1:
                        item["every"] = ev["every"]  # every 3 months: the form and the event say so (4 Dec)
                if ev.get("alert") is not None:
                    item["alert"] = ev["alert"]
                if ev.get("reminder"):
                    item["reminder"] = True
                if ev.get("by") and key in OWNED_SHARED:
                    item["added_by"] = ev["by"]                 # whose OK a change needs (see BY_MARK)
                    item["added_by_name"] = self._by_name(ev["by"])
                if read_only:
                    item["read_only"] = True        # someone else's: never change it
                if owned and ev.get("private"):
                    item["private"] = True          # its own person's: for them alone, never mentioned to anyone else
                tag, guessed = classify(ev) if key not in NO_ENERGY and not cal.get("extra") else ("", False)
                if tag:
                    item["energy"] = tag            # F52: how much it takes; a guess for an untagged timed event
                    if guessed:
                        item["energy_guessed"] = True
                if ev.get("who"):
                    item["who"] = ev["who"]
                y = YEARLY.get(key)
                if y and ev.get(y.field):
                    item[y.field] = ev[y.field]         # marked by this service: change it with its own tools
                    if ev.get(y.year_field, "").isdigit():
                        item[y.year_field] = int(ev[y.year_field])  # the year of birth, or since when, if known
                events.append(item)
        for key, cal in busy_only.items():
            for start_, end_ in self._busy([ev for p in cal["paths"] for ev in got[p]], a, b, tz):
                busy.append({"who": cal["label"], "busy_from": show(start_, tz), "busy_until": show(end_, tz)})
        for key, (cal, evs) in hidden.items():
            for start_, end_ in self._busy(evs, a, b, tz):
                busy.append({"who": cal["label"], "busy_from": show(start_, tz), "busy_until": show(end_, tz)})
        events.sort(key=lambda e: (e["start"], e["title"]))
        busy.sort(key=lambda x: (x["busy_from"], x["who"]))
        self.log(f"{agent} list_events {a:%Y-%m-%d}..{b:%Y-%m-%d}: {len(events)} events, {len(busy)} busy")
        out: Dict[str, Any] = {"from": show(a, tz), "until": show(b, tz), "events": events}
        if busy_only or busy:
            out["busy"] = busy
        if house:
            n = sum(1 for e in events if e["calendar"] in persons)
            out = {"people_events": n, **out}
            if demoted and not origin:
                out["note"] = DEMOTED_NOTES[demoted_class(why)]
            elif demoted and ask != "busy":
                out["note"] = ('Busy times only for the household\'s people here. For what a named person is doing, call '
                               'list_events again with people "full".')
        return out

    @staticmethod
    def _busy(found: List[Dict[str, Any]], a: dt.datetime, b: dt.datetime, tz: ZoneInfo) -> List[Tuple[dt.datetime, dt.datetime]]:
        spans = []
        for ev in found:
            if ev["cancelled"] or ev["transparent"] or not overlaps(ev, a, b, tz):
                continue
            if ev["all_day"]:
                continue                            # an all-day entry (a birthday, "WFH") is not "busy"
            spans.append((as_utc(ev["start"], dt.timezone.utc), as_utc(ev["end"], dt.timezone.utc)))
        return merge(spans)

    @staticmethod
    def _not_birthdays(calendar: str) -> None:
        y = YEARLY.get(calendar)
        if y:
            raise Refused(f"The {y.label} calendar holds only {y.label.lower()}: use {y.add}.")

    def add_event(self, agent: str, calendar: str, title: str, start: str, end: str = "",
                  location: str = "", notes: str = "", energy: str = "", who: Any = None,
                  repeat: Any = "", every: Any = None, until: Any = "", times: Any = None,
                  days: Any = None, close_drafts: bool = True, alert: Any = None,
                  reminder: Any = False, private: Any = None) -> Dict[str, Any]:
        cal = self._full(agent, calendar)
        reminder = str(reminder).strip().lower() in ("1", "true", "yes")
        make_private = bool(self._private_ok(agent, cal["path"], private, new=True))
        if reminder and make_private:
            raise Refused("A reminder cannot be private: it is for your person to be told, and nobody else sees it as an "
                          "event. Add it without private, or add an event with private.")
        alert_min = parse_alert(0 if reminder and alert is None else alert)
        if reminder:
            energy, who = "", None
        self._not_birthdays(calendar)
        title = str(title or "").strip()
        if not title:
            raise Refused("An event needs a title.")
        tag, who = energy_tag(energy), self._who(calendar, cal, who)
        tz = self.tz(agent)
        s, s_day = parse_when(start, tz)
        if reminder and s_day:
            raise Refused("A reminder needs a time as well as a day, e.g. '2026-12-10 09:00'.")
        if reminder:
            e = s + REMINDER_LENGTH
        elif end:
            e, e_day = parse_when(end, tz)
            if e_day != s_day:
                raise Refused("Give the start and end both as dates (all day) or both as times.")
        else:
            e = s + dt.timedelta(hours=1) if not s_day else s
        if s_day:
            e = e + dt.timedelta(days=1)            # all-day: the end date is included
        if e <= s:
            raise Refused("The end must be after the start.")
        rule, rule_words = parse_repeat(repeat, s, s_day, tz, every, until, times, days)
        uid = f"{uuid.uuid4()}@logos"
        name = f"{uid}.ics"
        warned = self._warn_quietly(agent, calendar, s, e, s_day, tag, who)
        self._put(cal["path"] + urllib.parse.quote(name),
                  build_event(uid, title[:MAX_TEXT], s, e, s_day, str(location or "")[:MAX_TEXT],
                              str(notes or "")[:MAX_TEXT], self.clock(), tag, who, rule, alert_min, reminder,
                              self._by(agent), tz, make_private))
        self.log(f"{agent} add_event {calendar}/{name}" + (" (repeating)" if rule else "") + (" (reminder)" if reminder else ""))
        self._record(agent, cal["path"], "added", title, show(s, tz), event=f"{calendar}/{name}",
                     note="repeats" if rule else "reminder" if reminder else "", private=make_private)
        out: Dict[str, Any] = {"added": {"id": f"{calendar}/{name}", "calendar": calendar, "title": title,
                                         "start": show(s, tz), "end": show(e - dt.timedelta(days=1) if s_day else e, tz),
                                         "all_day": s_day}}
        if tag:
            out["added"]["energy"] = tag
        if make_private:
            out["added"]["private"] = True
        if alert_min is not None:
            out["added"]["alert"] = alert_min
        if reminder:
            out["added"]["reminder"] = True
            out["added"].pop("end", None)
        if rule:
            out["added"]["repeats"] = rule_words
            out["added"]["note"] = "A repeating event: from now on only your person can change or cancel it, on the Calendar screen."
        elif close_drafts and not self.agents[agent].get("editor"):
            # 7 Dec review: not from the person's own Calendar screen; their drafts stay in Notifications for them.
            closed = self._close_matching_drafts(agent, show(s, tz)[:10], title, out["added"]["id"])
            if closed:
                out["drafts_closed"] = [d for d, _ in closed]
                names = ", ".join(f"'{t}'" for _, t in closed)
                out["note"] = (f"This was taken for the draft {names} waiting for your person: it is marked added. "
                               "Next time use accept_draft on the draft instead of add_event.")
        return {**out, **warned}

    def _close_matching_drafts(self, agent: str, day: str, title: str, event_id: str) -> List[Tuple[str, str]]:
        """(id, title) of the open drafts this event stands for: same person, same day, a word of the title in common
        (1 Dec: told yes, the agent added the deliveries anew and the drafts stayed waiting in his notifications)."""
        try:
            person = self._owner(agent)
        except Refused:
            return []
        words = {w for w in re.findall(r"[a-z0-9]{4,}", title.lower()) if w not in _COMMON_WORDS}
        rows = self.drafts.run("SELECT * FROM drafts WHERE person = ? AND status = 'open' AND substr(start, 1, 10) = ?",
                               (person, day))
        closed = []
        for r in rows:
            if words & {w for w in re.findall(r"[a-z0-9]{4,}", str(r["title"]).lower()) if w not in _COMMON_WORDS}:
                self.drafts.run("UPDATE drafts SET status = 'added', event_id = ?, automatic = 0, decided = ? WHERE id = ?",
                                (event_id, self.clock().timestamp(), r["id"]))
                closed.append((r["id"], str(r["title"])))
        return closed

    def _load_single(self, agent: str, path: str, series: bool = False):
        """The calendar object and its one event. A repeating one only with ``series`` (2 Dec: the person
        changes or deletes a whole series themselves, on the Calendar screen): then its main event, the rule's.
        Another person's private event is refused first, before anything else is looked at, in the words of an event
        that is not there."""
        import vobject
        ics, etag = self.dav.get(path)
        cal = vobject.readOne(ics)
        events = cal.contents.get("vevent", [])
        if self._hidden_object(agent, path, events):
            raise Refused(NO_SUCH_EVENT)
        for y in YEARLY.values():
            if any(y.marker in ev.contents for ev in events):
                raise Refused(f"This is a{'n' if y.kind[0] in 'aeiou' else ''} {y.kind}: use {y.change} or {y.remove}.")
        masters = [e for e in events if "recurrence-id" not in e.contents]
        if series and len(masters) == 1:
            return cal, masters[0], etag
        if len(events) != 1 or "rrule" in events[0].contents or "recurrence-id" in events[0].contents:
            raise Refused(REPEATING_WORDS)
        return cal, events[0], etag

    def update_event(self, agent: str, event_id: str, title: str = "", start: str = "", end: str = "",
                     location: Optional[str] = None, notes: Optional[str] = None,
                     calendar: str = "", energy: Optional[str] = None, who: Any = None,
                     repeat: Any = "", every: Any = None, until: Any = "", times: Any = None,
                     days: Any = None, alert: Any = "keep", occurrence: str = "", private: Any = None) -> Dict[str, Any]:
        """``occurrence`` (a repeating event, the person's own key only): the start of the one they opened, as
        list_events gave it; the new start and end are for it, and the whole series moves the same way.
        ``private`` (own calendar only): True makes it private, False makes it public again, None leaves it."""
        key, path = self._target(agent, event_id)
        alert_min = None if alert == "keep" else parse_alert(alert)
        tag = energy_tag(energy) if energy is not None else None
        # Moving it to another calendar (29 Nov: from yours to Household without asking an agent) needs the
        # right to change both; it keeps its UID, is written in the new one first, then taken out of the old.
        dest = self._full(agent, calendar) if calendar and calendar != key else None
        if dest is not None:
            self._not_birthdays(calendar)
        cal, ev, etag = self._load_single(agent, path, series=bool(self.agents[agent].get("editor")))
        self._may_change(agent, key, ev)
        src_folder = path.rsplit("/", 1)[0] + "/"
        wants = private is True or str(private if private is not None else "").strip().lower() in ("1", "true", "yes", "on")
        # Ticking is checked where the event ends up (so a move into one's own calendar can tick in the same save); untick,
        # and anything said by someone else about an event in another person's calendar, where it is now.
        if wants and self._personal_of(src_folder) is not None and not self._own_personal(agent, src_folder):
            who = self._person_label(self._personal_of(src_folder))     # taking another person's event and hiding it from them
            raise Refused(f"This event is in {who}'s own calendar: it cannot be made private while it moves out of it." if
                          self.agents[agent].get("editor") else
                          f"An event in {who}'s own calendar cannot be made private by moving it; only {who} ticks Private.")
        make_private = self._private_ok(agent, dest["path"] if dest is not None and wants else src_folder, private)
        had_class = any(comp_private(x) for x in cal.contents.get("vevent", []))     # private as it is now, wherever it is
        was_private = had_class and self._own_personal(agent, path.rsplit("/", 1)[0] + "/")
        foreign_private = had_class and self._hides(agent, path.rsplit("/", 1)[0] + "/")
        if foreign_private and dest is not None:
            raise self._foreign_words(agent, path)           # a public series with a private date: it stays where it is
        if dest is not None and key == "personal" and BY_MARK not in ev.contents and self._me(agent):
            ev.add(BY_MARK).value = self._me(agent)   # from its person's own calendar, unstamped (a phone's): theirs
        tz = self.tz(agent)
        series = "rrule" in ev.contents or "rdate" in ev.contents
        old_rule = str(ev.contents["rrule"][0].value).replace(" ", "").upper() if "rrule" in ev.contents else ""
        is_reminder = REMINDER_MARK in ev.contents
        if is_reminder:
            tag, who, end = None, None, ""          # a reminder has no energy, nobody going, and no end of its own
        old_s, old_e = ev.dtstart.value, (ev.dtend.value if "dtend" in ev.contents else None)
        old_title = str(ev.summary.value) if "summary" in ev.contents else ""
        old_place = str(ev.contents["location"][0].value) if "location" in ev.contents else ""
        old_key, old_path, old_day = key, path, not isinstance(old_s, dt.datetime)
        all_day = not isinstance(old_s, dt.datetime)
        length = (old_e - old_s) if old_e is not None else (dt.timedelta(days=1) if all_day else dt.timedelta(hours=1))
        switched = False
        if start:
            s, s_day = parse_when(start, tz)
            if s_day != all_day and is_reminder:
                raise Refused("A reminder needs a time as well as a day.")
            if s_day != all_day:
                # 30 Nov: an all-day event given times, or a timed one made all-day, without re-adding it.
                # Its old length means nothing in the other kind: one hour, or its own day, unless an end is given.
                all_day, switched = s_day, True
                length = dt.timedelta(days=1) if all_day else dt.timedelta(hours=1)
        else:
            s = old_s
        if end:
            e, e_day = parse_when(end, tz)
            if e_day != all_day:
                raise Refused("Give the end the same way as the start (a date, or a date and time). To switch "
                              "between all-day and timed, give the start that way too.")
            e = e + dt.timedelta(days=1) if all_day else e
        else:
            e = s + length
        if e <= s:
            raise Refused("The end must be after the start.")
        if series and start and occurrence:
            # The one opened is moved by as many days as asked (at the new time); every other one with it.
            occ, _ = parse_when(occurrence, tz)
            day = lambda w: w.astimezone(tz).date() if isinstance(w, dt.datetime) else w
            span = e - s
            if occ == s and not switched:
                s = old_s                           # 7 Dec review: its start unchanged, so the series is not moved
            else:
                first = day(old_s) + (day(s) - day(occ))
                s = first if all_day else dt.datetime.combine(first, s.astimezone(tz).time(), tz)
            e = s + span
        if series and (s != old_s or switched):
            # Moved: the single changed or skipped dates no longer line up with it (2 Dec).
            for extra in [x for x in cal.contents.get("vevent", []) if x is not ev]:
                cal.remove(extra)
            ev.contents.pop("exdate", None)
        stopped = series and str(repeat).lower() == "none"
        if stopped:                                 # the person stops it repeating: the one it started with is kept
            repeat = ""
            for extra in [x for x in cal.contents.get("vevent", []) if x is not ev]:
                cal.remove(extra)
            for prop in ("rrule", "rdate", "exdate"):
                ev.contents.pop(prop, None)
        elif series and repeat:
            ev.contents.pop("rrule", None)          # a new rule for the series, from its (new) start
        # A one-off event made to repeat (it can only be one: _load_single refuses a series): the rule starts at its
        # (new) start. After this it is a series, changed on the Calendar screen only.
        rule, rule_words = parse_repeat(repeat, s.date() if all_day and isinstance(s, dt.datetime) else s,
                                        all_day, tz, every, until, times, days)
        if foreign_private:
            # Its name, place and notes may change; anything given that DIFFERS from what is stored (when, repeat) is its person's.
            was_end = old_e if old_e is not None else old_s + length
            new_rule = str(rule or "").replace(" ", "").upper().replace("RRULE:", "")
            if s != old_s or switched or e != was_end or stopped or (rule and new_rule != old_rule):
                raise self._foreign_words(agent, path)
        if "dtend" not in ev.contents:
            ev.contents.pop("duration", None)
            ev.add("dtend")
        # 7 Dec review: a timed series not moved keeps its own zone (a phone's TZID, or UTC as Logos wrote them
        # before), so its skipped and changed dates still line up. One made or moved here is written in the person's
        # zone (TZID), so it keeps its time when the clocks change. A one-off event is written in UTC.
        repeating = not all_day and (bool(rule) or (series and not stopped))
        kept = (old_s.tzinfo if repeating and series and isinstance(old_s, dt.datetime) and old_s.tzinfo is not None
                and s == old_s and not switched else None)
        zone = tz if repeating and kept is None and local_zone(tz) else None
        for prop, value in ((ev.dtstart, s), (ev.dtend, e)):
            if all_day:
                prop.value = value.date() if isinstance(value, dt.datetime) else value
                prop.params.pop("TZID", None)
                prop.params["VALUE"] = ["DATE"]
            elif kept is not None and not is_utc(kept):
                prop.params.pop("VALUE", None)
                prop.value = as_utc(value, tz).astimezone(kept)     # vobject writes its TZID as before
            elif zone is not None:
                prop.params.pop("VALUE", None)
                prop.params.pop("X-VOBJ-ORIGINAL-TZID", None)
                prop.params["TZID"] = [zone.key]
                prop.value = as_utc(value, tz).astimezone(zone).replace(tzinfo=None)
            else:
                prop.params.pop("TZID", None)       # written in UTC
                prop.params.pop("VALUE", None)
                prop.value = vutc(as_utc(value, tz))
        if zone is not None:
            vtz = vtimezone(zone)
            if not any(str(v.tzid.value) == zone.key for v in cal.contents.get("vtimezone", [])):
                cal.add(vtz)
        if switched and not all_day:
            ev.contents.pop("transp", None)         # a timed event is busy again, like one added that way
        if title:
            if "summary" in ev.contents:
                ev.summary.value = str(title)[:MAX_TEXT]
            else:
                ev.add("summary").value = str(title)[:MAX_TEXT]
        for field, value in (("location", location), ("description", notes)):
            if value is None:
                continue
            if value == "":
                ev.contents.pop(field, None)
            elif field in ev.contents:
                ev.contents[field][0].value = str(value)[:MAX_TEXT]
            else:
                ev.add(field).value = str(value)[:MAX_TEXT]
        target = calendar if dest is not None else key
        for field, value in (("x-logos-energy", tag),
                             ("x-logos-energy-who", None if who is None else ",".join(
                                 self._who(target, dest or self._full(agent, key), who)))):
            if value is None:
                continue                            # F52: left out, it stays as it was
            ev.contents.pop(field, None)
            if value:
                ev.add(field).value = value
        if tag == "rest" and "transp" not in ev.contents:
            ev.add("transp").value = "TRANSPARENT"
        # The tick (own calendar only): written as the standard CLASS on every part of the object, so a series and the
        # changes to its single dates agree; False writes nothing (public is the default). A private event is not moved
        # into a calendar others see unless it is made public in the same breath.
        leaving = dest is not None and not self._own_personal(agent, dest["path"])
        if leaving and make_private:
            raise Refused("Only an event in your own calendar ('personal') can be private.")
        if leaving and had_class and make_private is None:
            raise Refused("It is a private event: it would show in a calendar others see. Make it not private first "
                          "(private: false), then move it.")
        if make_private is not None or (leaving and had_class):
            for x in cal.contents.get("vevent", []):
                x.contents.pop("class", None)
                if make_private and not leaving:
                    x.add("class").value = "PRIVATE"
        now_private = bool(make_private) if make_private is not None else (had_class and not leaving)
        if alert != "keep":                         # replaced (or removed): one alert per event
            ev.contents.pop(ALERT_MARK, None)
            if alert_min is not None:
                ev.add(ALERT_MARK).value = str(alert_min)
        if rule:
            ev.add("rrule").value = rule
        if "dtstamp" in ev.contents:
            ev.dtstamp.value = vutc(self.clock())
        if "sequence" in ev.contents:
            ev.sequence.value = str(int(ev.sequence.value or 0) + 1)
        now_tag = str(ev.contents["x-logos-energy"][0].value).lower() if "x-logos-energy" in ev.contents else ""
        now_who = ([w for w in str(ev.contents["x-logos-energy-who"][0].value).lower().split(",") if w]
                   if "x-logos-energy-who" in ev.contents else [])
        warned = self._warn_quietly(agent, target, s, e, all_day, now_tag, now_who,
                                    skip=urllib.parse.unquote(path.rsplit("/", 1)[1]))
        if dest is not None:
            name = path.rsplit("/", 1)[1]
            self._put(dest["path"] + name, cal.serialize())     # If-None-Match: never over another event
            try:
                self.dav.delete(path, etag)
            except Refused:
                self.dav.delete(dest["path"] + name, "")        # the old one changed meanwhile: undo the copy
                raise
            finally:
                self._changed(path)
            key, event_id = calendar, f"{calendar}/{urllib.parse.unquote(name)}"
        else:
            self._put(path, cal.serialize(), etag)
        self.log(f"{agent} update_event {event_id}" + (" (made repeating)" if rule else ""))
        # Its history: what it was before, only where that changed (the title, when, where).
        try:
            new_title = str(ev.summary.value) if "summary" in ev.contents else ""
            new_place = str(ev.contents["location"][0].value) if "location" in ev.contents else ""
            was: Dict[str, str] = {}
            if new_title != old_title:
                was["title"] = old_title
            if show(s, tz) != show(old_s, tz) or all_day != old_day:
                was["start"] = show(old_s, tz)
            elif old_e is not None and show(e, tz) != show(old_e, tz):
                was["end"] = show(old_e - dt.timedelta(days=1) if old_day else old_e, tz)
            if new_place != old_place:
                was["location"] = old_place
            if dest is not None:
                src = self._full(agent, old_key)
                self._record(agent, old_path, "moved_out", new_title, show(s, tz), {"to": str(dest.get("label") or calendar)},
                             private=had_class)
                self._record(agent, dest["path"], "moved_in", new_title, show(s, tz),
                             {**was, "from": str(src.get("label") or old_key)}, event=event_id,
                             private=now_private)
            else:
                self._record(agent, path, "changed", new_title, show(s, tz), was, event=event_id,
                             private=had_class or now_private)
            if now_private and not had_class:                # ticked now: what was written before it is private too
                self._hide_history(path, old_key, old_path, event_id)
        except Exception as err:                    # the event is saved; only its history line is missing
            self.log(f"{agent} history not written: {type(err).__name__}")
        out: Dict[str, Any] = {"updated": {"id": event_id, "calendar": key,
                                           "title": str(ev.summary.value) if "summary" in ev.contents else "",
                                           "start": show(s, tz), "end": show(e - dt.timedelta(days=1) if all_day else e, tz),
                                           "all_day": all_day}}
        if now_private:
            out["updated"]["private"] = True
        if now_tag:
            out["updated"]["energy"] = now_tag
        if rule:
            out["updated"]["repeats"] = rule_words
            out["updated"]["note"] = "It repeats now: from here on only your person can change or cancel it, on the Calendar screen."
        return {**out, **warned}

    def cancel_event(self, agent: str, event_id: str) -> Dict[str, Any]:
        """A repeating event goes as a whole series, and only with the person's own key (2 Dec)."""
        key, path = self._target(agent, event_id)
        cal, ev, etag = self._load_single(agent, path, series=bool(self.agents[agent].get("editor")))
        self._may_change(agent, key, ev)
        title = str(ev.summary.value) if "summary" in ev.contents else ""
        had_class = any(comp_private(x) for x in cal.contents.get("vevent", []))
        if had_class and self._hides(agent, path.rsplit("/", 1)[0] + "/"):
            raise self._foreign_words(agent, path)   # a public series with a private date: that date is not theirs to cancel
        was_private = had_class and self._own_personal(agent, path.rsplit("/", 1)[0] + "/")
        try:
            self.dav.delete(path, etag)
        finally:
            self._changed(path)
        self.log(f"{agent} cancel_event {event_id}")
        self._record(agent, path, "removed", title, show(ev.dtstart.value, self.tz(agent)), private=was_private)
        return {"cancelled": {"id": event_id, "title": title}}

    def empty_calendar(self, agent: str, calendar: str, to: str = "", peek: Any = False) -> Dict[str, Any]:
        """Before a further calendar of the person's own is deleted on the Calendar screen (3 Dec): every
        event in it moved to another calendar they may change (``to``), or deleted (no ``to``); ``peek`` only counts.
        Only with the person's own editor key, and only for a calendar that is theirs (never by an agent)."""
        me = self.agents[agent]
        cal = (me.get("full") or {}).get(str(calendar or ""))
        if not me.get("editor") or not cal or not cal.get("extra") or cal.get("owner") != self._me(agent):
            raise Refused("Only the person who made it empties or deletes it, on the Calendar screen.")
        lo, hi = dt.datetime(1900, 1, 1, tzinfo=dt.timezone.utc), dt.datetime(2200, 1, 1, tzinfo=dt.timezone.utc)
        names = sorted({name for name, _ in self.dav.items(cal["path"], lo, hi)})
        if peek:
            return {"calendar": calendar, "events": len(names)}
        dest = None
        if to:
            if to == calendar or to in YEARLY:
                raise Refused("Pick another calendar to move its events to.")
            dest = self._full(agent, to)
        done = 0
        try:
            for name in names:
                path = cal["path"] + urllib.parse.quote(name)
                ics, etag = self.dav.get(path)
                if dest is not None:
                    self.dav.put(dest["path"] + urllib.parse.quote(name), ics)   # If-None-Match: never over another event
                self.dav.delete(path, etag)
                done += 1
        finally:
            self._changed(cal["path"])
            if dest is not None:
                self._changed(dest["path"])
        self.log(f"{agent} empty_calendar {calendar} {'moved' if dest is not None else 'deleted'} {done}")
        if dest is not None and done:
            self._record(agent, dest["path"], "moved_in", f"{done} event{'' if done == 1 else 's'}", "",
                         {"from": str(cal.get("label") or calendar)}, note="calendar emptied")
        return {"calendar": calendar, "events": done, **({"moved_to": to} if dest is not None else {"deleted": True})}

    # birthdays (F53) and anniversaries (30 Nov): the only repeating events an agent may add or change

    def _yearly(self, agent: str, y: Yearly) -> List[Tuple[str, Dict[str, Any]]]:
        """(file name, event) of every marked one in its calendar. A yearly event is in any year from now, so one
        year's window finds them all."""
        cal = self._full(agent, y.key)
        now = self.clock()
        out, seen = [], set()
        for name, ics in self.dav.items(cal["path"], now - DAY, now + dt.timedelta(days=367)):
            for ev in events_in(ics):
                if ev[y.field] and name not in seen:
                    seen.add(name)
                    out.append((name, ev))
        return out

    def _load_yearly(self, agent: str, event_id: str, y: Yearly):
        """The birthday (or anniversary) an id names, checked here: in its calendar, one yearly all-day event, with
        the marker."""
        import vobject
        key, path = self._target(agent, event_id)
        if key != y.key:
            raise Refused(f"{y.label} are in the '{y.key}' calendar; that id is not one. Use the id list_events gives.")
        ics, etag = self.dav.get(path)
        events = vobject.readOne(ics).contents.get("vevent", [])
        ev = events[0] if len(events) == 1 else None
        rule = str(ev.rrule.value).upper() if ev is not None and "rrule" in ev.contents else ""
        if (ev is None or y.marker not in ev.contents or not rule.startswith("FREQ=YEARLY")
                or isinstance(ev.dtstart.value, dt.datetime)):
            raise Refused(f"That is not a{'n' if y.kind[0] in 'aeiou' else ''} {y.kind} added by an agent: "
                          "it can only be changed on the phone.")
        return key, path, ev, etag

    @staticmethod
    def _birthday_out(event_id: str, name: str, month: int, day: int, year: Optional[int]) -> Dict[str, Any]:
        return {"id": event_id, "name": name, "date": f"{year}-{month:02d}-{day:02d}" if year else f"{month:02d}-{day:02d}",
                "repeats": "every year"}

    def _add_yearly(self, agent: str, y: Yearly, name: str, date: str) -> Dict[str, Any]:
        cal = self._full(agent, y.key)
        name = birthday_name(name, y.ask)
        month, day, year = parse_birthday(date)
        for file, ev in self._yearly(agent, y):
            if ev[y.field].casefold() == name.casefold():
                raise Refused(f"{y.said(name)} is already there (id '{y.key}/{file}'): use {y.change}.")
        uid = f"{uuid.uuid4()}@logos"
        file = f"{uid}.ics"
        self._put(cal["path"] + urllib.parse.quote(file), build_birthday(uid, name, month, day, year, self.clock(), y))
        self.log(f"{agent} {y.add} {y.key}/{file}")
        self._record(agent, cal["path"], "added", y.said(name), f"{month:02d}-{day:02d}", event=f"{y.key}/{file}")
        return {"added": self._birthday_out(f"{y.key}/{file}", name, month, day, year)}

    def _change_yearly(self, agent: str, y: Yearly, event_id: str, name: str = "", date: str = "") -> Dict[str, Any]:
        _, path, ev, etag = self._load_yearly(agent, event_id, y)
        old_name = str(ev.contents[y.marker][0].value)
        new_name = birthday_name(name, y.ask) if str(name or "").strip() else old_name
        if date:
            month, day, year = parse_birthday(date)
        else:
            start = ev.dtstart.value
            known = ev.contents.get(y.year)
            month, day = start.month, start.day
            if "bymonthday=-1" in str(ev.rrule.value).lower():
                day = 29                                # written from 29 February
            year = int(known[0].value) if known and str(known[0].value).isdigit() else None
        if new_name.casefold() != old_name.casefold():
            for file, other in self._yearly(agent, y):
                if other[y.field].casefold() == new_name.casefold():
                    raise Refused(f"{y.said(new_name)} is already there (id '{y.key}/{file}').")
        self._put(path, build_birthday(str(ev.uid.value), new_name, month, day, year, self.clock(), y), etag)
        self.log(f"{agent} {y.change} {event_id}")
        self._record(agent, path, "changed", y.said(new_name), f"{month:02d}-{day:02d}",
                     {"title": y.said(old_name)} if new_name != old_name else None, event=event_id)
        return {"changed": self._birthday_out(event_id, new_name, month, day, year)}

    def _remove_yearly(self, agent: str, y: Yearly, event_id: str) -> Dict[str, Any]:
        _, path, ev, etag = self._load_yearly(agent, event_id, y)
        try:
            self.dav.delete(path, etag)
        finally:
            self._changed(path)
        self.log(f"{agent} {y.remove} {event_id}")
        self._record(agent, path, "removed", y.said(str(ev.contents[y.marker][0].value)))
        return {"removed": {"id": event_id, "name": str(ev.contents[y.marker][0].value)}}

    def add_birthday(self, agent: str, name: str, date: str) -> Dict[str, Any]:
        return self._add_yearly(agent, YEARLY[BIRTHDAYS], name, date)

    def change_birthday(self, agent: str, event_id: str, name: str = "", date: str = "") -> Dict[str, Any]:
        return self._change_yearly(agent, YEARLY[BIRTHDAYS], event_id, name, date)

    def remove_birthday(self, agent: str, event_id: str) -> Dict[str, Any]:
        return self._remove_yearly(agent, YEARLY[BIRTHDAYS], event_id)

    def add_anniversary(self, agent: str, name: str, date: str) -> Dict[str, Any]:
        return self._add_yearly(agent, YEARLY[ANNIVERSARIES], name, date)

    def change_anniversary(self, agent: str, event_id: str, name: str = "", date: str = "") -> Dict[str, Any]:
        return self._change_yearly(agent, YEARLY[ANNIVERSARIES], event_id, name, date)

    def remove_anniversary(self, agent: str, event_id: str) -> Dict[str, Any]:
        return self._remove_yearly(agent, YEARLY[ANNIVERSARIES], event_id)

    # ── drafts (C6) ──────────────────────────────────────────────────────────────────────────────────────────

    def _owner(self, agent: str) -> str:
        person = self.agents[agent].get("person")
        if not person or self.agents[agent].get("read_only"):
            raise Refused("Drafts are for a person's own agent: add it with add_event after asking, instead.")
        return person

    def _draft_out(self, r: Any, tz: ZoneInfo) -> Dict[str, Any]:
        out = {"id": r["id"], "calendar": r["calendar"], "title": r["title"], "start": r["start"],
               "end": r["end_"], "all_day": len(r["start"]) == 10, "status": r["status"]}
        try:                                 # say the day as this (1 Dec: "Thursday 4 December" was a Friday)
            d = dt.date.fromisoformat(r["start"][:10])
            out["day"] = f"{d:%A} {d.day} {d:%B}"
        except ValueError:
            pass
        for k in ("location", "notes", "source", "sender", "event_id", "energy", "replaces"):
            if r[k]:
                out[k] = r[k]
        if r["was"]:
            try:
                out["was"] = json.loads(r["was"])
            except ValueError:
                pass
        if r["automatic"]:
            out["automatic"] = True
        return out

    def _change_draft(self, agent: str, person: str, tz: ZoneInfo, event_id: str, of_draft: str, calendar: str,
                      title: str, when: str, end: str, loc: str, was: Mapping[str, Any], source: str, address: str,
                      tag: str) -> Dict[str, Any]:
        """A later email changes an event already in the calendar, and the person did not let such changes in
        without asking (4 Dec): the change waits as a suggestion, accepted or discarded like a new one. One per
        event: a newer change brings it up to date; the same change discarded is not asked about again."""
        mine = self.drafts.run("SELECT * FROM drafts WHERE person = ? AND replaces = ? AND status IN ('open', 'discarded') "
                               "ORDER BY created DESC", (person, event_id))
        for r in mine:
            if r["status"] == "discarded" and r["start"] == when and (r["end_"] or "") == end and (r["location"] or "") == loc:
                return {"already": self._draft_out(r, tz),
                        "note": "Your person discarded this change already; nothing new was made. Do not change the "
                                "event yourself."}
        waiting = [r for r in mine if r["status"] == "open"]
        if waiting:
            did = waiting[0]["id"]
            self.drafts.run("UPDATE drafts SET start = ?, end_ = ?, location = ?, source = ?, sender = ? WHERE id = ?",
                            (when, end, loc, source[:200], address, did))
        else:
            did = uuid.uuid4().hex[:10]
            self.drafts.run("INSERT INTO drafts (id, person, created, calendar, title, start, end_, location, notes, source, "
                            "sender, status, energy, replaces, was, of_draft) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, "
                            "'open', ?, ?, ?, ?)",
                            (did, person, self.clock().timestamp(), calendar, title, when, end, loc, source[:200], address,
                             tag, event_id, json.dumps({k: str(was.get(k) or "") for k in ("start", "end", "location")}),
                             of_draft))
        self.log(f"{agent} propose_event {did} (a change, waiting)")
        return {"draft": self._draft_out(self.drafts.get(person, did), tz),
                "note": ("This is in the calendar already. Your person changes such events only when they say so, so "
                         "the new time waits as a suggestion on their Calendar screen. Do not change the event yourself "
                         "(no update_event), and do not message them about it.")}

    def propose_event(self, agent: str, calendar: str, title: str, start: str, end: str = "", location: str = "",
                      notes: str = "", source: str = "", sender: str = "", energy: str = "",
                      sure: bool = False, alert: Any = None, private: Any = None) -> Dict[str, Any]:
        """A date the agent found. ``sure`` (8 Dec: "the agents can add it in without me having to confirm, unless they
        are unsure"; the tool's default): straight into the calendar, reported with Undo. Not sure: a draft for the
        person to confirm, unless it came by email from a sender they trust (three of their own Yes taps). A calendar
        marked Suggest only ever gets drafts. Checked exactly like add_event first."""
        person = self._owner(agent)
        want_private = bool(self._private_ok(agent, self._full(agent, calendar, draft=True)["path"], private, new=True))   # only when the person said so
        self._not_birthdays(calendar)
        title = str(title or "").strip()[:MAX_TEXT]
        if not title:
            raise Refused("A draft needs a title.")
        tag = energy_tag(energy)
        alert_min = parse_alert(alert)
        tz = self.tz(agent)
        s, s_day = parse_when(start, tz)
        e_txt = ""
        if end:
            e, e_day = parse_when(end, tz)
            if e_day != s_day:
                raise Refused("Give the start and end both as dates (all day) or both as times.")
            if (e if not s_day else e + dt.timedelta(days=1)) <= s:
                raise Refused("The end must be after the start.")
            e_txt = show(e, tz)
        address = sender_address(sender)
        if sender and not address:
            raise Refused("sender is the email address the email came from, e.g. 'info@dentist.example'.")
        # The same event again (2 Dec: one email's event showed several times in Notifications; 3 Dec: each email
        # about one parcel asked again). The same thing that day, or, from the same sender, within a week (a delivery
        # moved to another day). One the person discarded is not asked about again; one waiting is brought up to date;
        # one already in the calendar is changed to match without asking (it is the same event), and the person told.
        day = show(s, tz)[:10]
        lo, hi = ((dt.date.fromisoformat(day) + dt.timedelta(days=d)).isoformat() for d in (-7, 7))
        same = [r for r in self.drafts.run("SELECT * FROM drafts WHERE person = ? AND substr(start, 1, 10) BETWEEN ? AND ? "
                                           "AND status IN ('open', 'added', 'discarded')", (person, lo, hi))
                if (same_event(r["title"], title, r["start"], show(s, tz))
                    or (address and r["sender"] == address and same_slot(r["title"], title, r["start"], show(s, tz))))
                and (r["start"][:10] == day or (address and r["sender"] == address))
                and not r["replaces"]]
        if same:
            r = sorted(same, key=lambda r: (("discarded", "open", "added").index(r["status"]), r["start"][:10] == day))[-1]
            if r["status"] == "discarded":
                return {"already": self._draft_out(r, tz),
                        "note": "Your person discarded this event already; nothing new was made. Do not propose it again "
                                "unless they ask for it."}
            when, loc = show(s, tz), str(location or "")[:MAX_TEXT]
            vaguer = len(when) == 10 and len(r["start"]) > 10 and r["start"][:10] == when   # "that day", when the time is known
            changed = (not vaguer and (when != r["start"] or e_txt != (r["end_"] or ""))) or bool(loc and loc != (r["location"] or ""))
            if not changed:
                return {"already": self._draft_out(r, tz),
                        "note": f"Nothing new was made: this was taken as the same thing as '{r['title']}', which is already "
                                f"{'waiting as a draft' if r['status'] == 'open' else 'in the calendar'}, as it is. Proposing "
                                f"it again gives this same answer. Only if it really is a different thing, propose it "
                                f"with a title that says what differs."}
            if r["status"] == "open":
                self.drafts.run("UPDATE drafts SET start = ?, end_ = ?, location = ? WHERE id = ?",
                                (when, e_txt, loc or r["location"], r["id"]))
                self.log(f"{agent} propose_event {r['id']} updated")
                return {"updated": self._draft_out(self.drafts.get(person, r["id"]), tz),
                        "note": f"Nothing new was made: this was taken as the same thing as the draft '{r['title']}' "
                                f"already waiting, which was brought up to date. No need to ask again."}
            if r["event_id"] and not self.drafts.auto_update(person):
                return self._change_draft(agent, person, tz, r["event_id"], r["id"], r["calendar"], r["title"], when, e_txt,
                                          loc or r["location"] or "", {"start": r["start"], "end": r["end_"],
                                                                       "location": r["location"]},
                                          str(source or ""), address, r["energy"] or "")
            if r["event_id"]:
                try:
                    self.update_event(agent, r["event_id"], start=when, end=e_txt, location=loc or None)
                except Refused as exc:
                    return {"already": self._draft_out(r, tz),
                            "note": f"This is in the calendar already; it could not be changed ({exc}). Tell your person "
                                    f"in one line what the new email says."}
                self.drafts.run("UPDATE drafts SET start = ?, end_ = ?, location = ? WHERE id = ?",
                                (when, e_txt, loc or r["location"], r["id"]))
                self.log(f"{agent} propose_event {r['id']} moved the event")
                return {"updated_event": self._draft_out(self.drafts.get(person, r["id"]), tz),
                        "note": "It was in the calendar already, so it was changed to match the new email, without asking. "
                                "Tell your person in one line what changed."}
            return {"already": self._draft_out(r, tz), "note": "This is already in the calendar; nothing new was made."}
        # Already in the calendar without a draft (added by hand or by an agent): nothing new is asked about
        # 7 Dec review: only in the calendars the draft could go in (not someone else's, Birthdays or Anniversaries),
        # never a yearly one, and one word inside a longer title ("Dentist", "Dentist appointment for Sam") only at the
        # same time.
        full = self.agents[agent].get("full") or {}
        try:
            there = [e for e in self.list_events(agent, day, day).get("events") or []
                     if e.get("calendar") in full and e.get("calendar") not in YEARLY and not e.get("read_only")
                     and e.get("rule") != "yearly" and same_event(e.get("title") or "", title, e.get("start"), show(s, tz))]
        except Refused:
            there = []
        if there:
            # Added by hand or by an agent, and the new email gives another time or place: changed by the service itself
            # only when the person lets later emails do that; otherwise the change waits as a suggestion (4 Dec).
            ev, when, loc = there[0], show(s, tz), str(location or "")[:MAX_TEXT]
            vaguer = len(when) == 10 and len(ev["start"]) > 10
            differs = (not vaguer and when != ev["start"]) or bool(loc and loc != (ev.get("location") or ""))
            if differs and not ev.get("repeats") and ev.get("calendar") in (self.agents[agent].get("full") or {}):
                if not self.drafts.auto_update(person):
                    return self._change_draft(agent, person, tz, ev["id"], "", ev["calendar"], ev["title"], when, e_txt,
                                              loc or ev.get("location") or "", ev, str(source or ""), address, tag)
                try:
                    self.update_event(agent, ev["id"], start=when, end=e_txt, location=loc or None)
                except Refused as exc:
                    return {"already": {"title": ev["title"], "start": ev["start"], "id": ev["id"]},
                            "note": f"This is in the calendar already; it could not be changed ({exc}). Tell your person "
                                    f"in one line what the new email says."}
                self.log(f"{agent} propose_event moved {ev['id']}")
                return {"updated_event": {"title": ev["title"], "start": when, "end": e_txt, "id": ev["id"]},
                        "note": "It was in the calendar already, so it was changed to match the new email, without asking "
                                "(your person allows that). Tell your person in one line what changed."}
            return {"already": {"title": there[0]["title"], "start": there[0]["start"], "id": there[0]["id"]},
                    "note": "This is already in the calendar; nothing new was made."}
        did = uuid.uuid4().hex[:10]
        now = self.clock().timestamp()
        self.drafts.run("INSERT INTO drafts (id, person, created, calendar, title, start, end_, location, notes, source, "
                        "sender, status, energy, alert, private) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?)",
                        (did, person, now, calendar, title, show(s, tz), e_txt, str(location or "")[:MAX_TEXT],
                         str(notes or "")[:MAX_TEXT], str(source or "")[:200], address, tag,
                         "" if alert_min is None else str(alert_min), 1 if want_private else 0))
        self.log(f"{agent} propose_event {did}")
        trusted = bool(address and self.drafts.trusted(person, address))
        if (sure or trusted) and not self._suggest_only(agent, calendar):
            added = self._add_draft(agent, did, automatic=True)
            return {"added": added, "automatic": True,
                    "note": (f"ADDED to the calendar{f' ({person} trusts {address})' if trusted and not sure else ''}. "
                             f"Tell them in one line what was added and from where, and that they can say undo "
                             f"(undo_draft '{did}').")}
        return {"draft": self._draft_out(self.drafts.get(person, did), tz),
                "note": (f"NOT added: saved as a draft for your person to confirm. Never say it was added. Ask them in "
                         f"one line, giving the day as `day` says it and what you are unsure of; they can also add it on "
                         f"the Calendar screen. If they say yes, accept_draft '{did}' (not add_event).")}

    def _add_draft(self, agent: str, did: str, calendar: str = "", automatic: bool = False, private: Any = None) -> Dict[str, Any]:
        person = self._owner(agent)
        r = self.drafts.get(person, did)
        if r["status"] != "open":
            raise Refused(f"That draft is {r['status']} already.")
        if r["replaces"]:                                   # a change to an event already there (4 Dec)
            got = self.update_event(agent, r["replaces"], start=r["start"], end=r["end_"], location=r["location"] or None)
            now = self.clock().timestamp()
            self.drafts.run("UPDATE drafts SET status = 'added', event_id = ?, decided = ? WHERE id = ?",
                            (r["replaces"], now, did))
            if r["of_draft"]:
                self.drafts.run("UPDATE drafts SET start = ?, end_ = ?, location = ? WHERE id = ? AND person = ?",
                                (r["start"], r["end_"], r["location"], r["of_draft"], person))
            return {**(got.get("updated") or {}), "draft": did, "changed": True}
        cal = calendar or r["calendar"]
        own = self._own_personal(agent, self._full(agent, cal)["path"])
        if r["private"] and not own and str(private).strip().lower() not in ("false", "0", "no", "off"):
            raise Refused("This draft is private: it would show in a calendar others see. Add it to your own calendar, or "
                          "make it not private first (private: false).")
        got = self.add_event(agent, cal, r["title"], r["start"], r["end_"], r["location"], r["notes"], r["energy"] or "",
                             close_drafts=False, alert=r["alert"] or None, private=True if r["private"] and own else None)
        added = {**got["added"], **{k: v for k, v in got.items() if k.startswith("energy_")}}
        self.drafts.run("UPDATE drafts SET status = 'added', event_id = ?, automatic = ?, decided = ?, calendar = ? "
                        "WHERE id = ?", (added["id"], 1 if automatic else 0, self.clock().timestamp(), cal, did))
        # Its history line says where it came from, and which draft (so one added without asking can be undone there).
        self.drafts.run("UPDATE history SET draft = ?, note = ? WHERE event = ? AND action = 'added'",
                        (did, ("without asking, " if automatic else "") + f"from {r['source']}" if r["source"] else
                         ("without asking" if automatic else ""), added["id"]))
        return {**added, "draft": did}

    def accept_draft(self, agent: str, draft_id: str, calendar: str = "", private: Any = None) -> Dict[str, Any]:
        person = self._owner(agent)
        added = self._add_draft(agent, draft_id, calendar, private=private)
        out: Dict[str, Any] = {"added": added}
        r = self.drafts.get(person, draft_id)
        out["say"] = (f"Changed in the calendar: {say_title(r['title'])}." if r["replaces"]
                      else f"Added to the calendar: {say_title(r['title'])}. It is no longer a draft.")
        if r["replaces"]:
            out["note"] = f"{say_title(r['title'])} is changed to the new time."
            self.log(f"{agent} accept_draft {draft_id} (a change)")
            return out
        # Only the person's own tap counts towards trusting a sender (their editor key), never an agent's call. A change
        # to an event already there is not an Add: it never counts.
        if self.agents[agent].get("editor") and r["sender"]:
            if self.drafts.count_yes(person, r["sender"], self.clock().timestamp()):
                out["trusted"] = r["sender"]
                out["note"] = f"From now on, events from {r['sender']} go straight in (each one can be undone)."
        self.log(f"{agent} accept_draft {draft_id}")
        return out

    def _discard_one(self, agent: str, person: str, r: Any) -> bool:
        """Discard one open draft; False when it was no longer open (a press on Add came first)."""
        if not self.drafts.run_count("UPDATE drafts SET status = 'discarded', decided = ? WHERE id = ? AND person = ? "
                                     "AND status = 'open'", (self.clock().timestamp(), r["id"], person)):
            return False
        return True

    def _after_discard(self, agent: str, person: str, r: Any) -> None:
        if self.agents[agent].get("editor") and r["sender"] and not r["replaces"]:
            self.drafts.forget(person, r["sender"])          # a No starts that sender's count again

    def discard_draft(self, agent: str, draft_id: Any = "", ids: Any = None) -> Dict[str, Any]:
        """Throw away draft events: one (``draft_id``) or several (``ids``, at most MAX_DISCARD), never both. Only the
        person's own; the same effect as Discard on the Calendar screen. With ``ids`` a draft already dealt with, and an
        id that is no draft of theirs, are listed and the rest are discarded; one ``draft_id`` still refuses."""
        person = self._owner(agent)
        has_ids = ids not in (None, "", [])
        if has_ids and draft_id:
            raise Refused("Give either id (one draft) or ids (several), not both.")
        if not has_ids:
            if not draft_id:
                raise Refused("Give id (one draft) or ids (several drafts): list_drafts gives them.")
            r = self.drafts.get(person, draft_id)
            if r["status"] != "open" or not self._discard_one(agent, person, r):
                raise Refused(f"That draft is {self.drafts.get(person, draft_id)['status']} already.")
            self._after_discard(agent, person, r)
            self.log(f"{agent} discard_draft {draft_id}")
            return {"discarded": draft_id, "say": f"Discarded 1 draft event: {say_title(r['title'])}. Nothing was added "
                                                  "to the calendar and no email changed."}
        wanted = list(dict.fromkeys(id_list(ids)))
        if len(wanted) > MAX_DISCARD:
            raise Refused(f"At most {MAX_DISCARD} drafts at once: send fewer ids.")
        gone: List[str] = []
        titles: List[str] = []
        not_found: List[str] = []
        not_open: List[Dict[str, str]] = []
        failed = False
        why = ""
        try:
            for raw in wanted:
                rows = self.drafts.run("SELECT * FROM drafts WHERE id = ? AND person = ?", (raw, person)) if raw else []
                if not rows:
                    not_found.append(raw)
                elif rows[0]["status"] != "open" or not self._discard_one(agent, person, rows[0]):
                    not_open.append({"id": raw, "status": self.drafts.get(person, raw)["status"]})
                else:
                    gone.append(raw)                          # counted at once: what follows may fail
                    titles.append(rows[0]["title"])
                    self._after_discard(agent, person, rows[0])
        except Exception as exc:                              # report what was done before it
            failed, why = True, type(exc).__name__ + (f": {exc}" if str(exc) else "")
        self.log(f"{agent} discard_draft {' '.join(gone) or 'none'} (of {len(wanted)})" + (f", stopped: {why}" if failed else ""))
        say = (f"Discarded {len(gone)} draft event{'' if len(gone) == 1 else 's'}"
               + (": " + say_titles(titles) if titles else "") + ". Nothing was added to the calendar and no email changed.")
        if not_open:
            say += f" {len(not_open)} had been dealt with already."
        if not_found:
            say += f" {len(not_found)} not found."
        if failed:
            say += " It stopped on an error; the rest were left as they were."
        out: Dict[str, Any] = {"discarded": gone, "count": len(gone), "say": say}
        if not_open:
            out["already_dealt_with"] = not_open
        if not_found:
            out["not_found"] = not_found
            out["note"] = "An id that was not found is no draft of your person's: use the ids list_drafts gives."
        if failed:
            out["error"] = True
        return out

    def undo_draft(self, agent: str, draft_id: str) -> Dict[str, Any]:
        """Take an added draft's event out again; one added on its own also takes its sender off the trusted list."""
        person = self._owner(agent)
        r = self.drafts.get(person, draft_id)
        if r["status"] != "added":
            raise Refused("Only a draft that was added can be undone.")
        if r["replaces"]:
            raise Refused("A change that was accepted is not undone here: change the event itself on the Calendar screen.")
        key = str(r["event_id"] or "").partition("/")[0]
        if not self.agents[agent].get("editor") and (self._suggest_only(agent, key) or key in (self.agents[agent].get("read") or {})):
            raise Refused(f"You may not change '{key}' (Settings › Permissions): your person undoes it on the Calendar screen.")
        cancelled = True
        try:
            self.cancel_event(agent, r["event_id"])
        except Refused:
            cancelled = False                               # already changed or gone in the calendar: nothing to take out
        self.drafts.run("UPDATE drafts SET status = 'undone', decided = ? WHERE id = ?", (self.clock().timestamp(), draft_id))
        out: Dict[str, Any] = {"undone": draft_id, "say": (f"Taken out of the calendar again: {say_title(r['title'])}." if cancelled else
                                                           f"{say_title(r['title'])} was no longer in the calendar as it was added: "
                                                           "nothing was taken out.")}
        if r["sender"] and (r["automatic"] or self.drafts.trusted(person, r["sender"])):
            self.drafts.forget(person, r["sender"])
            out["untrusted"] = r["sender"]
        self.log(f"{agent} undo_draft {draft_id}")
        return out

    def list_drafts(self, agent: str) -> Dict[str, Any]:
        person = self._owner(agent)
        tz = self.tz(agent)
        now = self.clock()
        drafts = self.drafts.run("SELECT * FROM drafts WHERE person = ? AND status = 'open' AND created > ? "
                                 "ORDER BY start", (person, now.timestamp() - DRAFT_DAYS * 86400))
        today = show(now, tz)[:10]
        open_ = [self._draft_out(r, tz) for r in drafts if (r["end_"] or r["start"])[:10] >= today]
        added = self.drafts.run("SELECT * FROM drafts WHERE person = ? AND status = 'added' AND automatic = 1 "
                                "AND decided > ? ORDER BY decided DESC", (person, now.timestamp() - ADDED_SHOWN_DAYS * 86400))
        senders = self.drafts.run("SELECT address, yes, trusted FROM senders WHERE person = ? AND (trusted = 1 OR yes > 0) "
                                  "ORDER BY address", (person,))
        return {"drafts": open_, "added_on_their_own": [self._draft_out(r, tz) for r in added],
                "trusted_senders": [r["address"] for r in senders if r["trusted"]],
                "counting": {r["address"]: r["yes"] for r in senders if not r["trusted"]},
                "trust_after": TRUST_AFTER, "auto_update": self.drafts.auto_update(person)}

    def email_updates(self, agent: str) -> Dict[str, Any]:
        """The person's own "Update events when a later email changes them" (Settings › Email): off unless switched on."""
        return {"on": self.drafts.auto_update(self._owner(agent))}

    def set_email_updates(self, agent: str, on: Any) -> Dict[str, Any]:
        """Switch it: only with the person's own editor key (Settings › Email), never by an agent."""
        person = self._owner(agent)
        if not self.agents[agent].get("editor"):
            raise Refused("Only the person themselves changes this, in Settings › Email.")
        if not isinstance(on, bool):
            raise Refused("on is true or false.")
        self.drafts.set_auto_update(person, on, self.clock().timestamp())
        self.log(f"{agent} set_email_updates {'on' if on else 'off'}")
        return {"on": on}

    def forget_sender(self, agent: str, address: str) -> Dict[str, Any]:
        person = self._owner(agent)
        a = sender_address(address)
        if not a:
            raise Refused("Give the sender's email address.")
        self.drafts.forget(person, a)
        self.log(f"{agent} forget_sender")
        return {"forgotten": a}

    # ── energy (F52) ─────────────────────────────────────────────────────────────────────────────────────────────

    def _me(self, agent: str) -> Optional[str]:
        """The person an agent (or key) is for: a person's agent's or editor key's person, a reader key's owner."""
        a = self.agents[agent]
        if a.get("person"):
            return str(a["person"])
        return agent[len("person:"):] if agent.startswith("person:") else None

    def _seen_people(self, agent: str) -> List[str]:
        """Whose energy this agent may know: its own person, and the people whose calendars it sees (in full, or busy
        times only). Never anyone outside its household (F50: the calendars it has say so)."""
        a = self.agents[agent]
        seen = {self._me(agent)} | set(a.get("read") or {}) | set(a.get("busy") or {}) | set(a.get("full") or {})
        return [p for p in self.people if p in seen]

    def _who(self, key: str, cal: Dict[str, Any], who: Any) -> List[str]:
        """Who goes (F52): always [] now (2 Dec): Household is everyone in it, someone's own calendar is them,
        Other is no one. ``who`` is still taken from older agents, and left out."""
        if True:
            return []
        names = who if isinstance(who, list) else str(who).split(",")
        names = [str(n).strip().lower() for n in names if str(n).strip()]
        path = cal.get("path", "")
        members = [p for p, c in self.people.items() if path in (c.get("shared") or [])]
        if not members:
            return []                               # someone's own calendar: it counts for them alone
        bad = [n for n in names if n not in members]
        if bad:
            raise Refused(f"'who' is people of this household: {', '.join(members)}.")
        return sorted(set(names))

    def _settings(self, person: str) -> Dict[str, Any]:
        rows = self.drafts.run("SELECT settings FROM energy WHERE person = ?", (person,))
        try:
            return clean_energy(json.loads(rows[0]["settings"])) if rows and rows[0]["settings"] else energy_defaults()
        except (Refused, ValueError):
            return energy_defaults()

    def _own_types(self, person: str) -> Dict[str, Dict[str, str]]:
        """A person's own event types (their further calendars): {key: {"path", "label"}}."""
        out: Dict[str, Dict[str, str]] = {}
        for name, a in self.agents.items():
            if not a.get("editor") or self._me(name) != person:
                continue
            for key, cal in (a.get("full") or {}).items():
                if cal.get("extra") and cal.get("owner") == person:
                    out[key] = {"path": cal["path"], "label": str(cal.get("label") or key)}
        return out

    def _during(self, agent: str, person: str, st: Dict[str, Any], lo: dt.date, hi: dt.date) -> List[Dict[str, Any]]:
        """The times an event type with a lower budget is on, between ``lo`` and ``hi``: its days run together,
        [{"key", "label", "n", "days"}]."""
        want = st.get("during") or {}
        types = {k: v for k, v in self._own_types(person).items() if k in want} if want else {}
        if not types:
            return []
        tz = self._ptz(person)
        a = dt.datetime.combine(lo, dt.time(), tz).astimezone(dt.timezone.utc)
        b = dt.datetime.combine(hi + DAY, dt.time(), tz).astimezone(dt.timezone.utc)
        got = self._read(agent, [t["path"] for t in types.values()], a, b)
        out = []
        for key, t in types.items():
            days = sorted({d for ev in got[t["path"]] if not ev.get("cancelled") and overlaps(ev, a, b, tz)
                           for d in local_days(ev, tz)})
            run: List[dt.date] = []
            for d in days + [None]:
                if d is not None and run and d == run[-1] + DAY:
                    run.append(d)
                    continue
                if run:
                    out.append({"key": key, "label": t["label"], "n": want[key], "days": set(run)})
                run = [d] if d is not None else []
        return out

    def _ptz(self, person: str) -> ZoneInfo:
        try:
            return ZoneInfo(self.people.get(person, {}).get("timezone") or "UTC")
        except Exception:
            return ZoneInfo("UTC")

    def _counted_for(self, path: str) -> List[str]:
        """Whose energy an event in this calendar counts against (before 'who' narrows it)."""
        return [p for p, c in self.people.items() if path == c.get("own") or path in (c.get("shared") or [])]

    def _outings(self, agent: str, person: str, lo: dt.date, hi: dt.date, skip: str = "", shared_only: bool = False) -> List[Dict[str, Any]]:
        """Everything that counts for ``person`` from ``lo`` to ``hi`` (their days): their own calendar's events and
        their household's that they go to. ``skip``: an event's file name to leave out (the one being changed).
        ``shared_only`` (12 Dec): the shared Household calendars alone, never their own: another person's own time
        is theirs and their agent's to look after."""
        c, tz = self.people[person], self._ptz(person)
        st = self._settings(person)
        rules, weights, off = st["rules"], st["weights"], off_spans(st)
        a = dt.datetime.combine(lo, dt.time(), tz).astimezone(dt.timezone.utc)
        b = dt.datetime.combine(hi + DAY, dt.time(), tz).astimezone(dt.timezone.utc)
        paths = ([] if shared_only else [c["own"]]) + list(c.get("shared") or [])
        got = self._read(agent, paths, a, b)
        out, seen = [], set()
        for p in dict.fromkeys(paths):
            for ev in got[p]:
                if ev.get("cancelled") or not overlaps(ev, a, b, tz) or (skip and ev.get("name") == skip):
                    continue
                key = (ev.get("name"), str(ev["start"]))
                if key in seen:
                    continue
                seen.add(key)
                o = outing(ev, tz, rules, ref=f"{p}{ev.get('name', '')}", weights=weights, off=off)
                if o:
                    out.append(o)
        return out

    def _warnings(self, agent: str, key: str, s: Any, e: Any, all_day: bool, tag: str, who: List[str],
                  skip: str = "") -> List[Dict[str, Any]]:
        """What a change would break, for each person it counts for who has switched energy on:
        [{"person", "label", "own", "breaches": [...]}]."""
        cal = (self.agents[agent].get("full") or {}).get(key) or {}
        if not cal or not self.people:
            return []
        targets = [p for p in self._counted_for(cal.get("path", "")) if not (who and p not in who)]
        me, seen = self._me(agent), set(self._seen_people(agent))
        out = []
        for person in targets:
            st = self._settings(person)
            if not st["on"] or person not in seen:
                continue
            mine_ = person == me
            if not mine_ and cal.get("path", "") not in (self.people[person].get("shared") or []):
                continue                            # 12 Dec: someone else's own calendar is not ours to warn about
            tz = self._ptz(person)
            ev = {"start": s, "end": e, "all_day": all_day, "energy": tag, "title": ""}
            new = outing(ev, tz, st["rules"], weights=st["weights"], off=off_spans(st))
            if not new or new["tag"] == "rest":
                continue
            first, last = min(new["days"]), max(new["days"])
            lo = dt.date(first.year, first.month, 1) - dt.timedelta(days=8)
            hi = dt.date(last.year + last.month // 12, last.month % 12 + 1, 1) + dt.timedelta(days=7)
            # 12 Dec: for someone else only the shared plans count (and no event type of theirs: it is private)
            found = assess(st["rules"], self._outings(agent, person, lo, hi, skip, shared_only=not mine_) + [new], lo, hi,
                           self._during(agent, person, st, lo, hi) if mine_ else [])
            mine = [b for b in found if b["days"] & set(new["days"])]
            if mine:
                out.append({"person": person, "label": self.people[person].get("label") or person.capitalize(),
                            "own": person == me, "breaches": mine, "guessed": new["guessed"]})
        return out

    @staticmethod
    def _warning_text(found: List[Dict[str, Any]]) -> str:
        parts = []
        for f in found:
            words = "; ".join(breach_words(b, f["own"]) for b in f["breaches"])
            parts.append(words if f["own"] else f"{f['label']}: {words}")
        return "; ".join(parts)

    def _warn_quietly(self, agent: str, key: str, s: Any, e: Any, all_day: bool, tag: str, who: List[str],
                      skip: str = "") -> Dict[str, Any]:
        """{"energy_warning", "energy_note"} for a change about to be saved, or {}. Never stops the change."""
        try:
            found = self._warnings(agent, key, s, e, all_day, tag, who, skip)
        except Exception as err:                    # the budget is advice: a change is never lost to it
            self.log(f"{agent} energy check skipped: {type(err).__name__}")
            return {}
        if not found:
            return {}
        return {"energy_warning": self._warning_text(found),
                "energy_note": ("Saved. Pass this on to your person in plain words and offer another date; never hide "
                                "it. They decide.")}

    def energy_check(self, agent: str, calendar: str, start: str, end: str = "", energy: str = "", who: Any = None,
                     event_id: str = "") -> Dict[str, Any]:
        """What adding (or moving, with ``event_id``) an event would break, without saving anything."""
        cal = self._full(agent, calendar)
        tag, who = energy_tag(energy), self._who(calendar, cal, who)
        tz = self.tz(agent)
        s, s_day = parse_when(start, tz)
        if end:
            e, e_day = parse_when(end, tz)
            if e_day != s_day:
                raise Refused("Give the start and end both as dates (all day) or both as times.")
        else:
            e = s + dt.timedelta(hours=1) if not s_day else s
        if s_day:
            e = e + DAY
        if e <= s:
            raise Refused("The end must be after the start.")
        skip = ""
        if event_id:
            ekey, _, skip = str(event_id).partition("/")
            if not NAME_RE.match(skip):
                raise Refused(f"'{event_id}' is not an event id.")
        found = self._warnings(agent, calendar, s, e, s_day, tag, who, skip)
        me = self._me(agent)
        st = self._settings(me) if me in self.people else energy_defaults()
        counts = level_of({"start": s, "end": e, "all_day": s_day}, tag, st["rules"], st["weights"]) if tag else (
            "normal" if not s_day else "")
        return {"warning": self._warning_text(found), "fine": not found,
                "counts_as": ENERGY_WORDS.get(counts, "nothing") + (" (a guess: say which)" if not tag and counts else ""),
                "people": [{"person": f["label"], "over": [breach_words(b, f["own"]) for b in f["breaches"]]} for f in found]}

    def energy_load(self, agent: str, start: str = "", period: str = "week", person: str = "") -> Dict[str, Any]:
        """Each person's load (the people this agent may know about, or one of them): the weeks of ``period`` from
        ``start`` with outings against the budget, the month's weekends, and what is over. Titles only for the
        agent's own person; for anyone else (12 Dec), the shared Household plans alone, counts only."""
        if not self.people:
            raise Refused("The energy budget is not set up on this Logos yet.")
        me = self._me(agent)
        seen = self._seen_people(agent)
        who = [p for p in seen if not person or p == str(person).strip().lower()
               or (self.people[p].get("label") or "").lower() == str(person).strip().lower()]
        if person and not who:
            raise Refused(f"You cannot see '{person}'s calendar. You can: {', '.join(seen) or 'no one'}.")
        period = str(period or "week").lower()
        if period not in ("week", "month"):
            raise Refused("period is 'week' or 'month'.")
        out = []
        for p in who:
            tz = self._ptz(p)
            today = self.clock().astimezone(tz).date()
            day = parse_when(start, tz)[0] if start else today
            day = day.date() if isinstance(day, dt.datetime) else day
            st = self._settings(p)
            one: Dict[str, Any] = {"person": self.people[p].get("label") or p.capitalize(), "key": p, "on": st["on"]}
            if not st["on"]:
                out.append(one)
                continue
            if period == "week":
                first, last = monday_of(day), monday_of(day) + dt.timedelta(days=6)
            else:
                first = dt.date(day.year, day.month, 1)
                last = dt.date(day.year + day.month // 12, day.month % 12 + 1, 1) - DAY
            m0 = dt.date(first.year, first.month, 1)
            m1 = dt.date(last.year, last.month, 1)
            lo = monday_of(m0) - dt.timedelta(days=7)
            hi = dt.date(m1.year + m1.month // 12, m1.month % 12 + 1, 1) + dt.timedelta(days=13)
            # 12 Dec: another person's load is the Household plans alone; their own calendar is for their own agent
            outs = self._outings(agent, p, lo, hi, shared_only=p != me)
            weeks, w = [], monday_of(first)
            while w <= last:
                weeks.append(week_load(st["rules"], outs, w, off_spans(st)))
                w += dt.timedelta(days=7)
            months, m = [], m0
            while m <= m1:
                months.append(month_quiet(st["rules"], outs, m, today))
                m = dt.date(m.year + m.month // 12, m.month % 12 + 1, 1)
            wlo, whi = monday_of(first), monday_of(last) + dt.timedelta(days=6)
            found = assess(st["rules"], outs, lo, hi, self._during(agent, p, st, lo, hi) if p == me else [])
            over = [b for b in found if any(wlo <= d <= whi for d in b["days"]) and max(b["days"]) >= today]
            for b in found:                         # a week with too much during an event type is over too
                if b["rule"] == "during":
                    for wk in weeks:
                        if any(wk["from"] <= d.isoformat() <= wk["to"] for d in b["days"]):
                            wk["over"] = True
                            wk["during"] = breach_words(b, p == me)
            one.update({"weeks": weeks, "months": months, "over": [breach_words(b, p == me) for b in over],
                        "rules": {k: v["n"] for k, v in st["rules"].items() if v["on"]}, "checkin": st["checkin"]})
            if p != me:
                one["counts"] = "shared plans only"
            if p == me:
                one["counted"] = [{"title": o["title"], "days": [d.isoformat() for d in o["days"] if wlo <= d <= whi],
                                   "counts": num(o["weight"]), "energy": o["tag"], **({"guessed": True} if o["guessed"] else {}),
                                   **({"private": True} if o["private"] else {})}
                                  for o in sorted(outs, key=lambda o: o["days"][0])
                                  if any(wlo <= d <= whi for d in o["days"])]
            out.append(one)
        self.log(f"{agent} energy_load {period} for {len(out)}")
        return {"people": out, "period": period}

    def protect_rest(self, agent: str, start: str, end: str = "", title: str = "") -> Dict[str, Any]:
        """Keep a day (or days) free: an all-day 'Rest' entry in the person's own calendar, free (not busy)."""
        if "personal" not in (self.agents[agent].get("full") or {}):
            raise Refused("Rest days go in a person's own calendar: only their own agent keeps them.")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(start or "").strip()) or (
                end and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(end).strip())):
            raise Refused("Give the rest days as dates, 'YYYY-MM-DD'.")
        a, b = dt.date.fromisoformat(str(start).strip()), dt.date.fromisoformat(str(end or start).strip())
        if b < a or (b - a).days > 31:
            raise Refused("Rest days are from a day to a later one, at most a month.")
        words = str(title or "").strip()[:80] or ("Rest day" if a == b else "Rest days")
        out = self.add_event(agent, "personal", words, a.isoformat(), b.isoformat(), energy="rest")
        return {"kept_free": out["added"]}

    def suggest_energy(self, agent: str, rules: Any, why: str = "") -> Dict[str, Any]:
        """A person's own agent suggests new numbers (after the weekly "how did last week feel?"); nothing changes until
        the person says yes on Settings › Energy budget."""
        person = self.agents[agent].get("person")
        if not person or self.agents[agent].get("read_only") or person not in self.people:
            raise Refused("Only a person's own agent can suggest their energy numbers.")
        st = self._settings(person)
        clean_energy({"rules": rules}, st)          # checked now, applied only when they say yes
        sug = {"rules": rules, "why": str(why or "").strip()[:MAX_WHY], "when": self.clock().timestamp()}
        self.drafts.run("INSERT INTO energy (person, settings, suggestion) VALUES (?, ?, ?) "
                        "ON CONFLICT(person) DO UPDATE SET suggestion = excluded.suggestion",
                        (person, json.dumps(st), json.dumps(sug)))
        self.log(f"{agent} suggest_energy")
        return {"suggested": sug["rules"],
                "note": "Saved as a suggestion: your person sees it in Settings › Energy budget and decides. Nothing changed yet."}

    def energy_settings(self, agent: str) -> Dict[str, Any]:
        """A person's own settings (their keys and their agent), with the defaults and limits, and any suggestion."""
        person = self._me(agent)
        if not person or person not in self.people:
            raise Refused("There is no energy budget for this calendar.")
        rows = self.drafts.run("SELECT * FROM energy WHERE person = ?", (person,))
        sug = None
        if rows and rows[0]["suggestion"]:
            try:
                sug = json.loads(rows[0]["suggestion"])
            except ValueError:
                sug = None
        members = sorted({p for path in (self.people[person].get("shared") or []) for p in self._counted_for(path)})
        return {**self._settings(person), "defaults": energy_defaults(),
                "limits": {k: [lo, hi] for k, (_, _, lo, hi) in RULES.items()},
                "suggestion": sug, "changed": rows[0]["changed"] if rows else None, "by": rows[0]["by"] if rows else None,
                "members": [{"key": p, "name": self.people[p].get("label") or p.capitalize()} for p in members],
                "kinds": list(KINDS), "levels": list(LEVELS), "person": person,
                "types": [{"key": k, "name": v["label"]} for k, v in sorted(self._own_types(person).items())]}

    def set_energy(self, agent: str, settings: Any = None, suggestion: str = "") -> Dict[str, Any]:
        """Change a person's own settings: only with their own editor key (the Settings screen), never by an agent."""
        person = self._me(agent)
        if not self.agents[agent].get("editor") or not person or person not in self.people:
            raise Refused("Only the person themselves changes their energy budget, in Settings › Energy budget.")
        st = self._settings(person)
        rows = self.drafts.run("SELECT suggestion FROM energy WHERE person = ?", (person,))
        sug_raw = rows[0]["suggestion"] if rows else None
        keep_sug = sug_raw
        if suggestion == "use" and sug_raw:
            st = clean_energy({"rules": json.loads(sug_raw).get("rules") or {}}, st)
            keep_sug = None
        elif suggestion == "dismiss":
            keep_sug = None
        if settings is not None:
            st = clean_energy(settings, st)
        self.drafts.run("INSERT INTO energy (person, settings, changed, by, suggestion) VALUES (?, ?, ?, ?, ?) "
                        "ON CONFLICT(person) DO UPDATE SET settings = excluded.settings, changed = excluded.changed, "
                        "by = excluded.by, suggestion = excluded.suggestion",
                        (person, json.dumps(st), self.clock().timestamp(), person, keep_sug))
        self.log(f"{agent} set_energy on={st['on']}")
        return self.energy_settings(agent)

    # ── filling in what kind of plan (2 Dec): an event saved without one gets it from its agent ──────────────
    FILL_DAYS = 42

    def _fill_keys(self, agent: str) -> List[str]:
        """The calendars this agent fills in: a person's agent its person's own; the household agent Household.
        Other counts for no one, so it is left alone."""
        full = self.agents[agent].get("full") or {}
        if self.agents[agent].get("read_only") or self.agents[agent].get("editor") or agent.startswith(("person:", "edit:")):
            return []
        if self._me(agent):
            return ["personal"] if "personal" in full else []
        return ["household"] if "household" in full else []

    def untagged_events(self, agent: str, peek: Any = False) -> Dict[str, Any]:
        """The coming events (six weeks) in the calendars this agent fills in that say nothing about what kind of
        plan they are and would be counted as a guessed outing. ``peek``: only how many, and a fingerprint."""
        keys = self._fill_keys(agent)
        tz = self.tz(agent)
        a = self.clock().astimezone(dt.timezone.utc)
        b = a + dt.timedelta(days=self.FILL_DAYS)
        full = self.agents[agent].get("full") or {}
        got = self._read(agent, [full[k]["path"] for k in keys], a, b)
        out, seen = [], set()
        for k in keys:
            for ev in got[full[k]["path"]]:
                if ev.get("hidden") or ev.get("cancelled") or ev.get("name") in seen or not overlaps(ev, a, b, tz):
                    continue
                tag, guessed = classify(ev)
                if not guessed:
                    continue
                seen.add(ev.get("name"))
                out.append({"id": f"{k}/{ev['name']}", "title": ev["title"], "location": ev["location"],
                            "start": show(ev["start"], tz), "end": show(ev["end"], tz), "repeats": ev["repeats"],
                            **({"private": True} if ev.get("private") else {})})
        out.sort(key=lambda e: e["start"])
        if str(peek).strip().lower() in ("1", "true", "yes"):
            ids = ",".join(sorted(e["id"] for e in out))
            return {"waiting": len(out), "fingerprint": hashlib.sha256(ids.encode()).hexdigest()[:16] if out else ""}
        return {"events": out[:40], "kinds": {k: KIND_WORDS[k] for k in KINDS}}

    def set_kind(self, agent: str, event_id: str, kind: str) -> Dict[str, Any]:
        """Say what kind of plan an event is (X-LOGOS-ENERGY), only where nothing is said yet: a person's own
        choice is never changed. Works on a repeating event too (the whole series): nothing else about it changes."""
        import vobject
        kind = str(kind or "").strip().lower()
        if kind not in KINDS:
            raise Refused(f"kind is one of: {', '.join(KINDS)}.")
        key, path = self._target(agent, event_id)
        if key not in self._fill_keys(agent):
            raise Refused(f"You fill in only {', '.join(self._fill_keys(agent)) or 'no calendar'}.")
        ics, etag = self.dav.get(path)
        cal = vobject.readOne(ics)
        events = cal.contents.get("vevent", [])
        if self._hidden_object(agent, path, events):
            raise Refused(NO_SUCH_EVENT)
        if not events or any(y.marker in ev.contents for ev in events for y in YEARLY.values()):
            raise Refused("Not an event to fill in.")
        if any("x-logos-energy" in ev.contents and str(ev.contents["x-logos-energy"][0].value).strip() for ev in events):
            raise Refused("It already says what kind of plan it is: leave it.")
        for ev in events:
            ev.add("x-logos-energy").value = kind
        self._put(path, cal.serialize(), etag)
        self.log(f"{agent} set_kind {kind}")
        return {"id": event_id, "kind": kind, "words": KIND_WORDS[kind]}

    def find_free_time(self, agent: str, start: str, end: str, minutes: int = 60,
                       earliest: str = "08:00", latest: str = "21:00", energy: str = "normal") -> Dict[str, Any]:
        """Times in the window when everyone this agent can see is free, within earliest..latest each day. With an
        energy budget switched on (F52), only the times inside it are "free"; the others are "also_possible", each
        with what it would break."""
        tz = self.tz(agent)
        a, b = window(start, end, tz)
        try:
            minutes = max(15, min(int(minutes or 60), 12 * 60))
            lo, hi = dt.time.fromisoformat(earliest or "08:00"), dt.time.fromisoformat(latest or "21:00")
        except ValueError:
            raise Refused("Give minutes as a number and earliest/latest as HH:MM.")
        tag = energy_tag(energy) or "normal"
        me = self.agents[agent]
        paths = ([cal["path"] for cal in list((me.get("full") or {}).values()) + list((me.get("read") or {}).values())]
                 + [p for cal in (me.get("busy") or {}).values() for p in cal["paths"]])
        got = self._read(agent, paths, a, b)
        busy = self._busy([ev for p in dict.fromkeys(paths) for ev in got[p]], a, b, tz)
        budget = self._budget_check(agent, a, b, tag) if tag not in ("rest", "home") else None
        slots, also, day = [], [], a.astimezone(tz).date()
        while dt.datetime.combine(day, dt.time(), tz) < b and len(slots) < 12:
            s = max(as_utc(dt.datetime.combine(day, lo, tz), tz), a, self.clock())
            e = min(as_utc(dt.datetime.combine(day, hi, tz), tz), b)
            for free_s, free_e in gaps(busy, s, e):
                if free_e - free_s >= dt.timedelta(minutes=minutes):
                    slot = {"from": show(free_s, tz), "until": show(free_e, tz)}
                    over = budget(free_s, free_s + dt.timedelta(minutes=minutes)) if budget else ""
                    if not over:
                        slots.append(slot)
                    elif len(also) < 6:
                        also.append({**slot, "over": over})
            day += dt.timedelta(days=1)
        who = [v["label"] for v in (self.agents[agent].get("busy") or {}).values()]
        self.log(f"{agent} find_free_time {a:%Y-%m-%d}..{b:%Y-%m-%d}: {len(slots)} slots")
        seen = list((self.agents[agent].get("full") or {}).values()) + list((self.agents[agent].get("read") or {}).values())
        out = {"free": slots[:12], "checked": [v["label"] for v in seen] + who, "minutes": minutes}
        if budget:
            out["energy"] = ("'free' keeps inside the energy budget of " + ", ".join(budget.names)
                             + "; 'also_possible' would go over it (say so, and let them decide).")
            out["also_possible"] = also
        return out

    def _budget_check(self, agent: str, a: dt.datetime, b: dt.datetime, tag: str):
        """For find_free_time: a function (slot start, end) -> what it would break, "" when nothing; None when no one
        it plans for has a budget switched on. A person's agent plans for its person; the household agent for each of
        its household's people (counts only)."""
        me = self._me(agent)
        plan_for = [me] if me in self.people else [p for p in self._seen_people(agent) if p in (self.agents[agent].get("busy") or {}) or p in (self.agents[agent].get("read") or {})]
        ready = []
        for p in plan_for:
            st = self._settings(p)
            if not st["on"]:
                continue
            tz = self._ptz(p)
            first, last = a.astimezone(tz).date(), b.astimezone(tz).date()
            lo = dt.date(first.year, first.month, 1) - dt.timedelta(days=8)
            hi = dt.date(last.year + last.month // 12, last.month % 12 + 1, 1) + dt.timedelta(days=7)
            # 12 Dec: anyone but the asking agent's own person counts by the shared Household plans alone
            ready.append((p, st, tz, lo, hi, self._outings(agent, p, lo, hi, shared_only=p != me),
                          self._during(agent, p, st, lo, hi) if p == me else []))
        if not ready:
            return None

        def check(s: dt.datetime, e: dt.datetime) -> str:
            words = []
            for p, st, tz, lo, hi, outs, during in ready:
                new = outing({"start": s, "end": e, "all_day": False, "energy": tag}, tz, st["rules"], weights=st["weights"],
                             off=off_spans(st))
                if not new:
                    continue
                mine = [x for x in assess(st["rules"], outs + [new], lo, hi, during) if x["days"] & set(new["days"])]
                if mine:
                    text = "; ".join(breach_words(x, p == me) for x in mine)
                    words.append(text if p == me else f"{self.people[p].get('label') or p}: {text}")
            return "; ".join(words)
        check.names = [self.people[p].get("label") or p for p, *_ in ready]   # type: ignore[attr-defined]
        return check


def merge(spans: List[Tuple[dt.datetime, dt.datetime]]) -> List[Tuple[dt.datetime, dt.datetime]]:
    out: List[List[dt.datetime]] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


def gaps(busy: List[Tuple[dt.datetime, dt.datetime]], start: dt.datetime, end: dt.datetime):
    cur = start
    for s, e in busy:
        if e <= cur:
            continue
        if s >= end:
            break
        if s > cur:
            yield cur, min(s, end)
        cur = max(cur, e)
    if cur < end:
        yield cur, end


# ── MCP over HTTP ────────────────────────────────────────────────────────────

WHEN = ("A date 'YYYY-MM-DD' (all day) or a local time 'YYYY-MM-DD HH:MM'. Give a time only when one was said or "
        "written; with no confirmed time, give the date alone (all day), never a guessed time (1 Dec).")
ENERGY_HELP = ("For the energy budget (social energy): what kind of plan it is. friends_out (seeing friends or "
               "family out: dinner, drinks), friends_home (friends or family at theirs: hosting), date (the couple on their own: a dinner, "
               "an exhibition, a film), call (a planned phone or video call), work "
               "(a work event, a work dinner), errand (an errand, an appointment or a chore: a parcel, the dentist, rotate the mattress), big (a trip, a "
               "wedding, a party, a weekend away), rest (a day kept free). Each person weighs each kind themselves; "
               "long time with friends counts as big on its own. Always give it.")
REMINDER_HELP = ("true for a reminder, not an event: a time to tell your person something ('remind me to call the "
                 "school at 9'). Give the start with a time; no end. Never busy, never counted in the energy budget; "
                 "the phone alerts at its time unless `alert` says otherwise.")
ALERT_HELP = ("A Logos phone alert this many minutes before it starts (10, 30, 60, ...; 0 is at the start). Only "
              "when your person asks for one.")
PROPOSE_ALERT_HELP = ("A Logos phone alert this many minutes before it starts. Only for a restaurant booking "
                      "(120, two hours before) or when your person asks for one.")
PRIVATE_HELP = ("true makes it a private event: for your person alone (their own calendar only). Everyone else of the "
                "household, their agents and you at the speaker, sees only that they are busy then. Only when your person "
                "says so ('add a private event'): never decide it yourself. On update_event, false makes it public again.")
REPEAT_HELP = ("Make it a repeating event (a weekly class, a monthly bill, a yearly day that is not a birthday or "
               "anniversary: those have their own tools). Once it repeats, only your person can change or cancel it, "
               "on the Calendar screen, so get it right first.")

TOOLS = [
    {"name": "list_calendars",
     "description": ("Which calendars you can use, and whether you may change them, only read them or see only busy times. Your "
                     "person's own event types (further calendars of theirs, e.g. 'Training') are here too: call it "
                     "before looking for a calendar anywhere else."),
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_events",
     "description": ("Events between two dates (repeating events included), with their ids. Where you may only "
                     "see busy times, you get when someone is busy, never what or where; the same for another person's private "
                     "event (it appears in `busy`, with no title or id). Your own person's private event has "
                     "`private: true`: for them alone, never mention it to anyone else, to other agents, in a group chat or at "
                     "the speaker. A household or other "
                     "event's added_by says who added it: one another person added needs their OK to change."),
     "inputSchema": {"type": "object", "properties": {
         "start": {"type": "string", "description": "First day or time, e.g. '2026-11-21'."},
         "end": {"type": "string", "description": "Last day (included) or end time. Default: the start day."},
         "people": {"type": "string", "enum": ["busy", "full"],
                    "description": ("Household agent only, ignored by others: how its household people's own calendars "
                                    "come. In a chat: in full unless 'busy'. At the house speaker: busy times unless "
                                    "'full' (use it to say what a named person is doing). The result may say it gave "
                                    "busy times anyway.")}},
         "required": ["start"]}},
    {"name": "add_event",
     "description": ("Add an event to a calendar you may change ('personal', 'household', 'other', or one of your "
                     "person's event types from list_calendars). With `repeat` "
                     "it repeats (daily, weekly, monthly or yearly)."),
     "inputSchema": {"type": "object", "properties": {
         "calendar": {"type": "string", "description": "A calendar from list_calendars that you may change."},
         "title": {"type": "string"},
         "start": {"type": "string", "description": WHEN},
         "end": {"type": "string", "description": WHEN + " Default: one hour after the start, or the same day."},
         "location": {"type": "string"}, "notes": {"type": "string"},
         "energy": {"type": "string", "enum": list(ENERGY), "description": ENERGY_HELP},
         "repeat": {"type": "string", "enum": ["daily", "weekly", "monthly", "yearly"], "description": REPEAT_HELP},
         "every": {"type": "integer", "description": "With repeat: every this many days/weeks/months/years. Default 1."},
         "until": {"type": "string", "description": "With repeat: the last day it may happen, e.g. '2027-06-30'. Default: no end."},
         "times": {"type": "integer", "description": "With repeat, instead of until: how many times in all."},
         "days": {"type": "array", "items": {"type": "string"}, "description": "Weekly only: which days, e.g. ['monday', 'thursday']. Default: the start's day."},
         "alert": {"type": "integer", "minimum": 0, "maximum": 10080, "description": ALERT_HELP},
         "reminder": {"type": "boolean", "description": REMINDER_HELP},
         "private": {"type": "boolean", "description": PRIVATE_HELP},
         },
         "required": ["calendar", "title", "start"]}},
    {"name": "update_event",
     "description": ("Move or rename an event, by the id from list_events. Leave out what stays the same. "
                     "Moving only the start keeps its length. A start given as a date makes a timed event "
                     "all-day; a start with a time makes an all-day event timed (one hour unless you give the "
                     "end). `calendar` moves it to another calendar you may "
                     "change (its id changes). `repeat` makes a one-off event repeat from its start. Repeating "
                     "events cannot be changed here (your person changes them on the Calendar screen)."),
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "string"}, "title": {"type": "string"},
         "calendar": {"type": "string", "description": "Move it to this calendar ('personal', 'household' or 'other')."},
         "start": {"type": "string", "description": WHEN}, "end": {"type": "string", "description": WHEN},
         "location": {"type": "string", "description": "'' removes it."},
         "notes": {"type": "string", "description": "'' removes them."},
         "energy": {"type": "string", "enum": list(ENERGY), "description": ENERGY_HELP},
         "repeat": {"type": "string", "enum": ["daily", "weekly", "monthly", "yearly"], "description": REPEAT_HELP},
         "every": {"type": "integer", "description": "With repeat: every this many days/weeks/months/years. Default 1."},
         "until": {"type": "string", "description": "With repeat: the last day it may happen, e.g. '2027-06-30'. Default: no end."},
         "times": {"type": "integer", "description": "With repeat, instead of until: how many times in all."},
         "days": {"type": "array", "items": {"type": "string"}, "description": "Weekly only: which days, e.g. ['monday', 'thursday']. Default: the start's day."},
         "alert": {"type": ["integer", "string"], "description": ALERT_HELP + " 'none' removes it."},
         "private": {"type": "boolean", "description": PRIVATE_HELP},
         },
         "required": ["id"]}},
    {"name": "cancel_event",
     "description": "Delete an event, by the id from list_events. Repeating events cannot be cancelled here.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "find_free_time",
     "description": ("Times when every calendar you can see is free, for at least `minutes`, between "
                     "`earliest` and `latest` each day. Use it to suggest times; it books nothing."),
     "inputSchema": {"type": "object", "properties": {
         "start": {"type": "string", "description": "First day, e.g. '2026-11-21'."},
         "end": {"type": "string", "description": "Last day (included)."},
         "minutes": {"type": "integer", "description": "How long, in minutes. Default 60."},
         "earliest": {"type": "string", "description": "HH:MM, default 08:00."},
         "latest": {"type": "string", "description": "HH:MM, default 21:00."},
         "energy": {"type": "string", "enum": [k for k in ENERGY if k not in ("rest", "home")],
                    "description": "What kind of plan it is, for the energy budget (as add_event). Default normal."}},
         "required": ["start", "end"]}},
    {"name": "energy_load",
     "description": ("The energy budget (F52): how full a week or a month is for each person you can see, against "
                     "their own rules (outings a week, days in a row, free evenings, quiet weekends), what is over, "
                     "and which weekends are still free. Only counts for other people, never what they do."),
     "inputSchema": {"type": "object", "properties": {
         "start": {"type": "string", "description": "A day in the week or month, 'YYYY-MM-DD'. Default today."},
         "period": {"type": "string", "enum": ["week", "month"], "description": "Default week."},
         "person": {"type": "string", "description": "Only this person. Default everyone you can see."}}}},
    {"name": "energy_check",
     "description": ("What an event would break in the energy budget, without saving anything. add_event and "
                     "update_event say the same when they save."),
     "inputSchema": {"type": "object", "properties": {
         "calendar": {"type": "string"}, "start": {"type": "string", "description": WHEN},
         "end": {"type": "string", "description": WHEN},
         "energy": {"type": "string", "enum": list(ENERGY), "description": ENERGY_HELP},
         "id": {"type": "string", "description": "When moving an event: its id, so it is not counted twice."}},
         "required": ["calendar", "start"]}},
    {"name": "untagged_events",
     "description": ("The coming events (six weeks) in the calendar you fill in that do not say what kind of plan they "
                     "are, with their title and location. Then set_kind for each you can tell."),
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "set_kind",
     "description": ("Say what kind of plan an event is, from its title and location. Only for an event untagged_events "
                     "gave; never changes anything else, and never a kind your person already chose."),
     "inputSchema": {"type": "object", "required": ["id", "kind"], "properties": {
         "id": {"type": "string"},
         "kind": {"type": "string", "enum": list(KINDS), "description": ENERGY_HELP}}}},
    {"name": "protect_rest",
     "description": ("Keep a day or a few days free for your person (a rest day, a quiet weekend), only when they "
                     "asked or said yes: an all-day 'Rest' entry in their own calendar that the budget protects."),
     "inputSchema": {"type": "object", "properties": {
         "start": {"type": "string", "description": "First day, 'YYYY-MM-DD'."},
         "end": {"type": "string", "description": "Last day, 'YYYY-MM-DD'. Default the same day."},
         "title": {"type": "string", "description": "Default 'Rest day'."}},
         "required": ["start"]}},
    {"name": "suggest_energy_rules",
     "description": ("Suggest new numbers for your person's energy budget (after they said how last week felt). "
                     "Nothing changes: they see the suggestion in Settings and decide."),
     "inputSchema": {"type": "object", "properties": {
         "rules": {"type": "object", "description": ("{rule: {n}}, rules: week (outings a week), row (days in a row), "
                                                     "evenings (free weekday evenings), weekend (free days each "
                                                     "weekend), quiet (quiet weekends a month), heavy (what a big "
                                                     "event counts), recovery (quiet days after a big event).")},
         "why": {"type": "string", "description": "In a few words, what they said."}},
         "required": ["rules", "why"]}},
    {"name": "add_birthday",
     "description": ("Add someone's birthday to the shared Birthdays calendar: an all-day event every year. "
                     "The only way to add a repeating event. Check list_events first: one birthday per person."),
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "Whose birthday, e.g. 'Sam'."},
         "date": {"type": "string", "description": "'YYYY-MM-DD' with the year of birth, or 'MM-DD' if not known."}},
         "required": ["name", "date"]}},
    {"name": "change_birthday",
     "description": "Change the name or date of a birthday, by its id from list_events or add_birthday.",
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "string"}, "name": {"type": "string"},
         "date": {"type": "string", "description": "'YYYY-MM-DD' or 'MM-DD'."}},
         "required": ["id"]}},
    {"name": "remove_birthday",
     "description": "Remove a birthday from the Birthdays calendar, by its id.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "add_anniversary",
     "description": ("Add an anniversary (a wedding, the day two people met, a remembrance) to the shared Anniversaries "
                     "calendar: an all-day event every year. Never a birthday (add_birthday). Check list_events "
                     "first: one entry per anniversary."),
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "Its title as people say it, e.g. \"Mum and Dad's wedding\"."},
         "date": {"type": "string", "description": "'YYYY-MM-DD' with the year it began, or 'MM-DD' if not known."}},
         "required": ["name", "date"]}},
    {"name": "change_anniversary",
     "description": "Change the name or date of an anniversary, by its id from list_events or add_anniversary.",
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "string"}, "name": {"type": "string"},
         "date": {"type": "string", "description": "'YYYY-MM-DD' or 'MM-DD'."}},
         "required": ["id"]}},
    {"name": "remove_anniversary",
     "description": "Remove an anniversary from the Anniversaries calendar, by its id.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "propose_event",
     "description": ("For a date you found in a screenshot, a photo, a forwarded message or an email, rather than "
                     "one they asked you to add. When you are sure it is theirs (a booking, an appointment or a "
                     "ticket in their name, with a clear day) it goes straight into the calendar and they can say "
                     "undo. When you are not sure, give `unsure`: it is saved as a DRAFT for them to confirm "
                     "instead. For an email give `sender` (the address it came from)."),
     "inputSchema": {"type": "object", "properties": {
         "calendar": {"type": "string", "description": "'personal', or 'household' for things the household does together."},
         "title": {"type": "string"},
         "start": {"type": "string", "description": WHEN},
         "end": {"type": "string", "description": WHEN + " Default: one hour after the start, or the same day."},
         "location": {"type": "string"}, "notes": {"type": "string"},
         "source": {"type": "string", "description": "Where it came from, in a few words: 'your screenshot', 'email from the dentist'."},
         "sender": {"type": "string", "description": "For an email only: the sender's address."},
         "energy": {"type": "string", "enum": list(ENERGY), "description": ENERGY_HELP},
         "alert": {"type": "integer", "minimum": 0, "maximum": 10080, "description": PROPOSE_ALERT_HELP},
         "private": {"type": "boolean", "description": PRIVATE_HELP},
         "unsure": {"type": "string", "description": ("Only when you are not sure: what you are unsure of, in a few "
                                                      "words ('the day is not clear', 'may be an advert', 'may not "
                                                      "be going'). Then it waits as a draft for them to confirm.")}},
         "required": ["calendar", "title", "start", "source"]}},
    {"name": "list_drafts",
     "description": "The drafts waiting for your person, the events added on their own this week, and the trusted senders.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "accept_draft",
     "description": ("Add a draft to the calendar, only after your person has said yes to it. When they say yes to "
                     "drafts you proposed, use this with each draft's id (list_drafts gives them), never add_event: "
                     "the draft keeps its own day and time, and leaves their notifications."),
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "string"}, "calendar": {"type": "string", "description": "Another calendar than proposed."},
         "private": {"type": "boolean", "description": "false: add a private draft to a calendar others see, not private."}},
         "required": ["id"]}},
    {"name": "discard_draft",
     "description": ("Discard draft events (dates found in email, waiting for your person to confirm) when your person "
                     "says no, \"not needed\", \"ignore those\" or \"don't add them\" about them: one `id`, or "
                     "several at once in `ids` (list_drafts gives the ids). Only their own drafts; it adds nothing to "
                     "the calendar and changes no email. It is not for emails that need no reply (mail_no_reply). "
                     "Say what the answer's `say` says, nothing broader."),
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "string", "description": "One draft."},
         "ids": {"type": "array", "items": {"type": "string"}, "description": "Several drafts at once."}}}},
    {"name": "undo_draft",
     "description": "Take an added draft's event out of the calendar again (an event added on its own also stops trusting its sender).",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
]


def handle_rpc(svc: Service, agent: str, req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    method, rid = req.get("method"), req.get("id")
    if rid is None:
        return None
    if method == "initialize":
        version = (req.get("params") or {}).get("protocolVersion") or PROTOCOL_VERSION
        result: Any = {"protocolVersion": version, "capabilities": {"tools": {}},
                       "serverInfo": {"name": "logos-calendar", "version": "1"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = req.get("params") or {}
        # The origin ticket the agent's logos-origin plugin puts on a gated call (gateway/origin_ticket.py): not an argument of
        # any tool, so taken off here, at the one entry, before anything reads the arguments. Nothing checks it.
        args = {k: v for k, v in (params.get("arguments") or {}).items() if k != "_origin"}
        ticket = (params.get("arguments") or {}).get("_origin")       # only the household agent's list_events reads it
        name = params.get("name")
        calls = {
            "list_calendars": lambda: svc.calendars(agent),
            "list_events": lambda: svc.list_events(agent, args.get("start"), args.get("end") or "", str(args.get("people") or ""),
                                                   *svc.origin_of(agent, ticket)),
            "add_event": lambda: svc.add_event(agent, args.get("calendar"), args.get("title"), args.get("start"),
                                               args.get("end") or "", args.get("location") or "", args.get("notes") or "",
                                               args.get("energy") or "", args.get("who"), args.get("repeat") or "",
                                               args.get("every"), args.get("until") or "", args.get("times"), args.get("days"),
                                               alert=args.get("alert"), reminder=args.get("reminder") or False,
                                               private=args.get("private")),
            "update_event": lambda: svc.update_event(agent, args.get("id"), args.get("title") or "",
                                                     args.get("start") or "", args.get("end") or "",
                                                     args.get("location"), args.get("notes"),
                                                     args.get("calendar") or "", args.get("energy"), args.get("who"),
                                                     args.get("repeat") or "", args.get("every"), args.get("until") or "",
                                                     args.get("times"), args.get("days"),
                                                     alert=args["alert"] if "alert" in args else "keep",
                                                     occurrence=str(args.get("occurrence") or ""),
                                                     private=args.get("private")),
            "cancel_event": lambda: svc.cancel_event(agent, args.get("id")),
            "find_free_time": lambda: svc.find_free_time(agent, args.get("start"), args.get("end"),
                                                         args.get("minutes") or 60, args.get("earliest") or "08:00",
                                                         args.get("latest") or "21:00", args.get("energy") or "normal"),
            "energy_load": lambda: svc.energy_load(agent, args.get("start") or "", args.get("period") or "week",
                                                   args.get("person") or ""),
            "energy_check": lambda: svc.energy_check(agent, args.get("calendar"), args.get("start"), args.get("end") or "",
                                                     args.get("energy") or "", args.get("who"), args.get("id") or ""),
            "untagged_events": lambda: svc.untagged_events(agent, args.get("peek") or False),
            "set_kind": lambda: svc.set_kind(agent, args.get("id"), args.get("kind") or ""),
            "protect_rest": lambda: svc.protect_rest(agent, args.get("start"), args.get("end") or "", args.get("title") or ""),
            "suggest_energy_rules": lambda: svc.suggest_energy(agent, args.get("rules"), args.get("why") or ""),
            # The person's own, from Settings › Energy budget only (not in TOOLS: no agent's sandbox lets them through).
            "empty_calendar": lambda: svc.empty_calendar(agent, args.get("calendar"), str(args.get("to") or ""),
                                                         args.get("peek") or False),
            "energy_settings": lambda: svc.energy_settings(agent),
            "set_energy": lambda: svc.set_energy(agent, args.get("settings"), str(args.get("suggestion") or "")),
            "add_birthday": lambda: svc.add_birthday(agent, args.get("name"), args.get("date")),
            "change_birthday": lambda: svc.change_birthday(agent, args.get("id"), args.get("name") or "",
                                                           args.get("date") or ""),
            "remove_birthday": lambda: svc.remove_birthday(agent, args.get("id")),
            "add_anniversary": lambda: svc.add_anniversary(agent, args.get("name"), args.get("date")),
            "change_anniversary": lambda: svc.change_anniversary(agent, args.get("id"), args.get("name") or "",
                                                                 args.get("date") or ""),
            "remove_anniversary": lambda: svc.remove_anniversary(agent, args.get("id")),
            "propose_event": lambda: svc.propose_event(agent, args.get("calendar"), args.get("title"), args.get("start"),
                                                       args.get("end") or "", args.get("location") or "",
                                                       args.get("notes") or "", args.get("source") or "",
                                                       args.get("sender") or "", args.get("energy") or "",
                                                       sure=not str(args.get("unsure") or "").strip(),
                                                       alert=args.get("alert"), private=args.get("private")),
            "list_drafts": lambda: svc.list_drafts(agent),
            # The person's own, from the Calendar screen only (not in TOOLS).
            "calendar_history": lambda: svc.history(agent, str(args.get("calendar") or ""), args.get("before") or 0),
            "accept_draft": lambda: svc.accept_draft(agent, args.get("id"), args.get("calendar") or "", args.get("private")),
            "discard_draft": lambda: svc.discard_draft(agent, args.get("id") or "", args.get("ids")),
            "undo_draft": lambda: svc.undo_draft(agent, args.get("id")),
            "forget_sender": lambda: svc.forget_sender(agent, args.get("address")),
            # The person's own, from Settings › Email only (not in TOOLS).
            "email_updates": lambda: svc.email_updates(agent),
            "set_email_updates": lambda: svc.set_email_updates(agent, args.get("on")),
        }
        if name not in calls:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"unknown tool: {name}"}}
        try:
            payload = calls[name]()
            result = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}], "isError": False}
        except Refused as e:
            svc.log(f"{agent} {name} refused: {e}")
            result = {"content": [{"type": "text", "text": f"Not done: {e}"}], "isError": True}
        except Exception as e:                       # never leak a traceback to the agent
            svc.log(f"{agent} {name} FAILED: {type(e).__name__}: {e}")
            result = {"content": [{"type": "text", "text": "Not done: the calendar service hit an error."}],
                      "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}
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
                return self._send(200, {"status": "ok", "agents": sorted(svc.agents), **svc.origin_facts()})
            self._send(405, {"error": "use POST"}, (("Allow", "POST"),))

        def do_DELETE(self):
            self._send(200, {})

        def do_POST(self):
            if self.path.rstrip("/") != "/mcp":
                return self._send(404, {"error": "not found"})
            auth = self.headers.get("Authorization", "")
            agent = svc.agent_for_token(auth[7:].strip() if auth.lower().startswith("bearer ") else "")
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if 0 < length <= 1_000_000 else b""
            if agent is None:
                return self._send(401, {"error": "unknown or missing token"})
            try:
                req = json.loads(raw)
            except ValueError:
                return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            if isinstance(req, list):
                answers = [x for x in (handle_rpc(svc, agent, r) for r in req if isinstance(r, dict)) if x]
                return self._send(200, answers) if answers else self._send(202)
            answer = handle_rpc(svc, agent, req) if isinstance(req, dict) else None
            return self._send(200, answer) if answer else self._send(202)

    return Handler


def main() -> None:
    config = json.load(open(os.environ.get("CALENDAR_CONFIG", "/data/config.json")))
    dav = CalDAV(config["radicale"], config["user"], config["password"])
    state = os.environ.get("CALENDAR_STATE", "")
    drafts = Drafts(os.path.join(state, "drafts.db")) if state else Drafts()
    svc = Service(dav, config["agents"], log=lambda m: print(m, flush=True), drafts=drafts,
                  people=config.get("people") or {}, origin_key=bytes.fromhex(config.get("origin_key") or ""))
    port = int(os.environ.get("CALENDAR_PORT", "8095"))
    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(svc))
    print(f"calendar service: {len(config['agents'])} agents, MCP on :{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
