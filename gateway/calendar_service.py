"""The Logos calendar service: how agents use the household's calendars (story C3).

Agents never hold a calendar password. They call this service (MCP over HTTP, one bearer token
per agent), and it reads and writes Radicale with its own account. What each agent may see is
decided here, from the agent definitions, not left to the agent:

  * ``full`` calendars: the agent sees event details and may add, move and cancel events.
    A person's agent has its person's own calendar and the shared Household calendar.
  * ``busy`` calendars: the agent sees only when someone is busy, never what or where.
    The household agent has this for each person, so it can plan without reading their diaries.

Repeating events can be read but not changed here (they are changed on the phone), so an agent
can never move or cancel a whole series by mistake. The one exception is birthdays (F53):
add_birthday, change_birthday and remove_birthday write a yearly all-day event in the Birthdays
calendar carrying an ``X-LOGOS-BIRTHDAY`` marker, and change or remove only an event this service
finds that marker on. The agent's word is never taken for it.

It runs in the Radicale image (which has vobject and time zone data), on a private Docker network
with the Radicale container. Run:  python calendar_service.py  (config from $CALENDAR_CONFIG)
"""

from __future__ import annotations

import base64
import datetime as dt
import email.utils
import hmac
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from collections import OrderedDict
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

PROTOCOL_VERSION = "2025-06-18"
MAX_RANGE_DAYS = 92
MAX_TEXT = 1000
DAV, CALDAV = "DAV:", "urn:ietf:params:xml:ns:caldav"
NAME_RE = re.compile(r"^[A-Za-z0-9._@+-]{1,200}\.ics$")
BIRTHDAYS = "birthdays"                 # the calendar key birthdays live in (F53)
ANNIVERSARIES = "anniversaries"         # and anniversaries, kept the same way (Greg, 30 Nov: a wedding is not a birthday)


class Yearly:
    """One kind of yearly date kept in its own shared calendar, changed only with its own tools: the marker this
    service writes on each, the year it began (when known), and how it is titled and spoken of."""

    def __init__(self, key: str, kind: str, label: str, marker: str, year: str, year_field: str, ask: str,
                 title: Callable[[str], str], said: Callable[[str], str]):
        self.key, self.kind, self.label, self.marker, self.year = key, kind, label, marker, year
        self.field, self.year_field, self.ask, self.title, self.said = kind, year_field, ask, title, said
        self.add, self.change, self.remove = f"add_{kind}", f"change_{kind}", f"remove_{kind}"


YEARLY = {BIRTHDAYS: Yearly(BIRTHDAYS, "birthday", "Birthdays", "x-logos-birthday", "x-logos-birth-year", "born",
                            "Say whose birthday it is.", lambda n: f"{n}'s birthday", lambda n: f"{n}'s birthday"),
          ANNIVERSARIES: Yearly(ANNIVERSARIES, "anniversary", "Anniversaries", "x-logos-anniversary", "x-logos-since",
                                "since", "Say what the anniversary is.", lambda n: n, lambda n: f"'{n}'")}
MARKERS = tuple(y.marker for y in YEARLY.values())
MAX_NAME = 80
TRUST_AFTER = 3                         # Yes taps from one sender before its events go straight in (issue #93)
DRAFT_DAYS = 30                         # an open draft nobody answered is put away after this
ADDED_SHOWN_DAYS = 7                    # an event added on its own stays listed (with Undo) this long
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


def build_event(uid: str, title: str, start: Any, end: Any, all_day: bool, location: str = "",
                notes: str = "", now: Optional[dt.datetime] = None) -> str:
    now = now or dt.datetime.now(dt.timezone.utc)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Logos//calendar service//EN", "BEGIN:VEVENT",
             f"UID:{uid}", f"DTSTAMP:{stamp(now)}"]
    if all_day:
        lines += [f"DTSTART;VALUE=DATE:{start.strftime('%Y%m%d')}", f"DTEND;VALUE=DATE:{end.strftime('%Y%m%d')}"]
    else:
        lines += [f"DTSTART:{stamp(start)}", f"DTEND:{stamp(end)}"]
    lines.append(f"SUMMARY:{esc(title)}")
    if location:
        lines.append(f"LOCATION:{esc(location)}")
    if notes:
        lines.append(f"DESCRIPTION:{esc(notes)}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(fold(l) for l in lines) + "\r\n"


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
            "transparent": str(val("transp", "")).upper() == "TRANSPARENT",
            "cancelled": str(val("status", "")).upper() == "CANCELLED",
            "birthday": str(val("x-logos-birthday", "") or ""),
            "born": str(val("x-logos-birth-year", "") or ""),
            "anniversary": str(val("x-logos-anniversary", "") or ""),
            "since": str(val("x-logos-since", "") or "")}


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
        out += [{**_fields(v), "repeats": True} for v in moved]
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
                trusted INTEGER DEFAULT 0, since REAL, PRIMARY KEY (person, address));""")
        self.db.commit()

    def run(self, sql: str, args: tuple = ()) -> List[sqlite3.Row]:
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
            self.db.commit()
            return rows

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


def sender_address(text: Any) -> str:
    """The plain lower-case address from 'Dentist <info@dentist.example>' or 'info@dentist.example'; '' if none."""
    s = str(text or "").strip()
    m = re.search(r"<([^<>]+)>", s)
    s = (m.group(1) if m else s).strip().lower()
    return s if ADDRESS_RE.match(s) else ""


class Service:
    """``agents``: name -> {"token", "timezone", "full": {key: {"path", "label"}}, "read": {key: {"path", "label"}},
    "busy": {key: {"paths", "label"}}}. ``full`` calendars can be changed; ``read`` ones (another
    person's) are seen in full but never changed; ``busy`` ones show only when someone is busy."""

    def __init__(self, dav: CalDAV, agents: Dict[str, Dict[str, Any]], log: Callable[[str], None] = print,
                 clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc),
                 drafts: Optional[Drafts] = None):
        self.dav, self.agents, self.log, self.clock = dav, agents, log, clock
        self.drafts = drafts or Drafts()
        self.cache = EventCache()
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="caldav")
        self._locks: Dict[str, threading.Lock] = {}
        self._locks_lock = threading.Lock()

    # reading: only ever called with paths taken from the asking agent's own definition

    def _read(self, paths: List[str], a: dt.datetime, b: dt.datetime) -> Dict[str, List[Dict[str, Any]]]:
        """Each calendar's event instances that may fall in [a, b) (``overlaps`` decides exactly),
        the calendars read at the same time."""
        paths = list(dict.fromkeys(paths))
        if len(paths) <= 1:
            return {p: self._read_one(p, a, b) for p in paths}
        return dict(zip(paths, self.pool.map(lambda p: self._read_one(p, a, b), paths)))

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

    def agent_for_token(self, token: str) -> Optional[str]:
        for name, a in self.agents.items():
            if token and a.get("token") and hmac.compare_digest(token.encode(), a["token"].encode()):
                return name
        return None

    def tz(self, agent: str) -> ZoneInfo:
        return ZoneInfo(self.agents[agent].get("timezone") or "UTC")

    def _full(self, agent: str, key: str) -> Dict[str, str]:
        # Every change goes through here: a person's reader key (the dashboard's Home) changes nothing.
        if self.agents[agent].get("read_only"):
            raise Refused("This is a read-only view of the calendars: nothing can be changed with it.")
        full = self.agents[agent].get("full") or {}
        if key in (self.agents[agent].get("read") or {}):
            raise Refused(f"'{key}' is someone else's calendar: you can see it but never change it. "
                          "It needs their OK first: send their agent a question through the noticeboard with "
                          "the whole change; their agent asks them and makes it if they agree.")
        if key not in full:
            raise Refused(f"'{key}' is not a calendar you can change. Yours: {', '.join(full) or 'none'}.")
        return full[key]

    def _target(self, agent: str, event_id: str) -> Tuple[str, str]:
        key, _, name = str(event_id or "").partition("/")
        cal = self._full(agent, key)
        if not NAME_RE.match(name):
            raise Refused(f"'{event_id}' is not an event id. Use the id list_events gives.")
        return key, cal["path"] + urllib.parse.quote(name)

    # tools

    def calendars(self, agent: str) -> Dict[str, Any]:
        a = self.agents[agent]
        access = "read only" if a.get("read_only") else "read and change"
        return {"calendars": [{"name": k, "shows": v["label"], "access": access} for k, v in (a.get("full") or {}).items()]
                + [{"name": k, "shows": v["label"], "access": "read only (see, never change)"} for k, v in (a.get("read") or {}).items()]
                + [{"name": k, "shows": v["label"], "access": "busy times only"} for k, v in (a.get("busy") or {}).items()],
                "timezone": a.get("timezone") or "UTC"}

    def list_events(self, agent: str, start: str, end: str = "") -> Dict[str, Any]:
        tz = self.tz(agent)
        a, b = window(start, end, tz)
        events, busy = [], []
        me = self.agents[agent]
        seen = [(read_only, key, cal) for read_only, cals in ((False, me.get("full") or {}), (True, me.get("read") or {}))
                for key, cal in cals.items()]
        busy_only = me.get("busy") or {}
        got = self._read([cal["path"] for _, _, cal in seen] + [p for cal in busy_only.values() for p in cal["paths"]], a, b)
        for read_only, key, cal in seen:
            for ev in got[cal["path"]]:
                if ev["cancelled"] or not overlaps(ev, a, b, tz):
                    continue
                item = {"id": f"{key}/{ev['name']}", "calendar": key, "title": ev["title"],
                        "start": show(ev["start"], tz), "end": show(ev["end"], tz),
                        "all_day": ev["all_day"], "location": ev["location"],
                        "notes": ev["notes"][:300], "repeats": ev["repeats"]}
                if read_only:
                    item["read_only"] = True        # someone else's: never change it
                y = YEARLY.get(key)
                if y and ev.get(y.field):
                    item[y.field] = ev[y.field]         # marked by this service: change it with its own tools
                    if ev.get(y.year_field, "").isdigit():
                        item[y.year_field] = int(ev[y.year_field])  # the year of birth, or since when, if known
                events.append(item)
        for key, cal in busy_only.items():
            for start_, end_ in self._busy([ev for p in cal["paths"] for ev in got[p]], a, b, tz):
                busy.append({"who": cal["label"], "busy_from": show(start_, tz), "busy_until": show(end_, tz)})
        events.sort(key=lambda e: (e["start"], e["title"]))
        busy.sort(key=lambda x: (x["busy_from"], x["who"]))
        self.log(f"{agent} list_events {a:%Y-%m-%d}..{b:%Y-%m-%d}: {len(events)} events, {len(busy)} busy")
        out: Dict[str, Any] = {"from": show(a, tz), "until": show(b, tz), "events": events}
        if self.agents[agent].get("busy"):
            out["busy"] = busy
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
                  location: str = "", notes: str = "") -> Dict[str, Any]:
        cal = self._full(agent, calendar)
        self._not_birthdays(calendar)
        title = str(title or "").strip()
        if not title:
            raise Refused("An event needs a title.")
        tz = self.tz(agent)
        s, s_day = parse_when(start, tz)
        if end:
            e, e_day = parse_when(end, tz)
            if e_day != s_day:
                raise Refused("Give the start and end both as dates (all day) or both as times.")
        else:
            e = s + dt.timedelta(hours=1) if not s_day else s
        if s_day:
            e = e + dt.timedelta(days=1)            # all-day: the end date is included
        if e <= s:
            raise Refused("The end must be after the start.")
        uid = f"{uuid.uuid4()}@logos"
        name = f"{uid}.ics"
        self._put(cal["path"] + urllib.parse.quote(name),
                  build_event(uid, title[:MAX_TEXT], s, e, s_day, str(location or "")[:MAX_TEXT],
                              str(notes or "")[:MAX_TEXT], self.clock()))
        self.log(f"{agent} add_event {calendar}/{name}")
        return {"added": {"id": f"{calendar}/{name}", "calendar": calendar, "title": title,
                          "start": show(s, tz), "end": show(e - dt.timedelta(days=1) if s_day else e, tz),
                          "all_day": s_day}}

    def _load_single(self, path: str):
        import vobject
        ics, etag = self.dav.get(path)
        cal = vobject.readOne(ics)
        events = cal.contents.get("vevent", [])
        for y in YEARLY.values():
            if any(y.marker in ev.contents for ev in events):
                raise Refused(f"This is a{'n' if y.kind[0] in 'aeiou' else ''} {y.kind}: use {y.change} or {y.remove}.")
        if len(events) != 1 or "rrule" in events[0].contents or "recurrence-id" in events[0].contents:
            raise Refused("This is a repeating event. Change or cancel it on the phone; tell your person so.")
        return cal, events[0], etag

    def update_event(self, agent: str, event_id: str, title: str = "", start: str = "", end: str = "",
                     location: Optional[str] = None, notes: Optional[str] = None,
                     calendar: str = "") -> Dict[str, Any]:
        key, path = self._target(agent, event_id)
        # Moving it to another calendar (Greg, 29 Nov: from yours to Household without asking an agent) needs the
        # right to change both; it keeps its UID, is written in the new one first, then taken out of the old.
        dest = self._full(agent, calendar) if calendar and calendar != key else None
        if dest is not None:
            self._not_birthdays(calendar)
        cal, ev, etag = self._load_single(path)
        tz = self.tz(agent)
        old_s, old_e = ev.dtstart.value, (ev.dtend.value if "dtend" in ev.contents else None)
        all_day = not isinstance(old_s, dt.datetime)
        length = (old_e - old_s) if old_e is not None else (dt.timedelta(days=1) if all_day else dt.timedelta(hours=1))
        switched = False
        if start:
            s, s_day = parse_when(start, tz)
            if s_day != all_day:
                # Béré, 30 Nov: an all-day event given times, or a timed one made all-day, without re-adding it.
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
        if "dtend" not in ev.contents:
            ev.contents.pop("duration", None)
            ev.add("dtend")
        for prop, value in ((ev.dtstart, s), (ev.dtend, e)):
            if all_day:
                prop.value = value.date() if isinstance(value, dt.datetime) else value
                prop.params.pop("TZID", None)
                prop.params["VALUE"] = ["DATE"]
            else:
                prop.params.pop("TZID", None)       # written in UTC from now on
                prop.params.pop("VALUE", None)
                prop.value = vutc(as_utc(value, tz))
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
        if "dtstamp" in ev.contents:
            ev.dtstamp.value = vutc(self.clock())
        if "sequence" in ev.contents:
            ev.sequence.value = str(int(ev.sequence.value or 0) + 1)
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
        self.log(f"{agent} update_event {event_id}")
        return {"updated": {"id": event_id, "calendar": key, "title": str(ev.summary.value) if "summary" in ev.contents else "",
                            "start": show(s, tz), "end": show(e - dt.timedelta(days=1) if all_day else e, tz),
                            "all_day": all_day}}

    def cancel_event(self, agent: str, event_id: str) -> Dict[str, Any]:
        key, path = self._target(agent, event_id)
        _, ev, etag = self._load_single(path)
        title = str(ev.summary.value) if "summary" in ev.contents else ""
        try:
            self.dav.delete(path, etag)
        finally:
            self._changed(path)
        self.log(f"{agent} cancel_event {event_id}")
        return {"cancelled": {"id": event_id, "title": title}}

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
        return {"changed": self._birthday_out(event_id, new_name, month, day, year)}

    def _remove_yearly(self, agent: str, y: Yearly, event_id: str) -> Dict[str, Any]:
        _, path, ev, etag = self._load_yearly(agent, event_id, y)
        try:
            self.dav.delete(path, etag)
        finally:
            self._changed(path)
        self.log(f"{agent} {y.remove} {event_id}")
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
        for k in ("location", "notes", "source", "sender", "event_id"):
            if r[k]:
                out[k] = r[k]
        if r["automatic"]:
            out["automatic"] = True
        return out

    def propose_event(self, agent: str, calendar: str, title: str, start: str, end: str = "", location: str = "",
                      notes: str = "", source: str = "", sender: str = "") -> Dict[str, Any]:
        """A draft for the person to confirm; straight into the calendar when it came by email from a sender they
        trust (three of their own Yes taps). Checked exactly like add_event first."""
        person = self._owner(agent)
        self._full(agent, calendar)
        self._not_birthdays(calendar)
        title = str(title or "").strip()[:MAX_TEXT]
        if not title:
            raise Refused("A draft needs a title.")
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
        open_same = self.drafts.run("SELECT * FROM drafts WHERE person = ? AND title = ? AND start = ? "
                                    "AND status IN ('open', 'added')", (person, title, show(s, tz)))
        if open_same:
            return {"already": self._draft_out(open_same[0], tz),
                    "note": "This is already proposed or in the calendar; nothing new was made."}
        did = uuid.uuid4().hex[:10]
        now = self.clock().timestamp()
        self.drafts.run("INSERT INTO drafts (id, person, created, calendar, title, start, end_, location, notes, source, "
                        "sender, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')",
                        (did, person, now, calendar, title, show(s, tz), e_txt, str(location or "")[:MAX_TEXT],
                         str(notes or "")[:MAX_TEXT], str(source or "")[:200], address))
        self.log(f"{agent} propose_event {did}")
        if address and self.drafts.trusted(person, address):
            added = self._add_draft(agent, did, automatic=True)
            return {"added": added, "automatic": True,
                    "note": (f"Added straight away: {person} trusts {address}. Tell them in one line what was "
                             f"added and from whom, and that they can undo it (undo_draft '{did}').")}
        return {"draft": self._draft_out(self.drafts.get(person, did), tz),
                "note": "Saved as a draft. Ask your person in one line; they can also add it on the Calendar screen."}

    def _add_draft(self, agent: str, did: str, calendar: str = "", automatic: bool = False) -> Dict[str, Any]:
        person = self._owner(agent)
        r = self.drafts.get(person, did)
        if r["status"] != "open":
            raise Refused(f"That draft is {r['status']} already.")
        cal = calendar or r["calendar"]
        added = self.add_event(agent, cal, r["title"], r["start"], r["end_"], r["location"], r["notes"])["added"]
        self.drafts.run("UPDATE drafts SET status = 'added', event_id = ?, automatic = ?, decided = ?, calendar = ? "
                        "WHERE id = ?", (added["id"], 1 if automatic else 0, self.clock().timestamp(), cal, did))
        return {**added, "draft": did}

    def accept_draft(self, agent: str, draft_id: str, calendar: str = "") -> Dict[str, Any]:
        person = self._owner(agent)
        added = self._add_draft(agent, draft_id, calendar)
        out: Dict[str, Any] = {"added": added}
        r = self.drafts.get(person, draft_id)
        # Only the person's own tap counts towards trusting a sender (their editor key), never an agent's call.
        if self.agents[agent].get("editor") and r["sender"]:
            if self.drafts.count_yes(person, r["sender"], self.clock().timestamp()):
                out["trusted"] = r["sender"]
                out["note"] = f"From now on, events from {r['sender']} go straight in (each one can be undone)."
        self.log(f"{agent} accept_draft {draft_id}")
        return out

    def discard_draft(self, agent: str, draft_id: str) -> Dict[str, Any]:
        person = self._owner(agent)
        r = self.drafts.get(person, draft_id)
        if r["status"] != "open":
            raise Refused(f"That draft is {r['status']} already.")
        self.drafts.run("UPDATE drafts SET status = 'discarded', decided = ? WHERE id = ?", (self.clock().timestamp(), draft_id))
        if self.agents[agent].get("editor") and r["sender"]:
            self.drafts.forget(person, r["sender"])          # a No starts that sender's count again
        self.log(f"{agent} discard_draft {draft_id}")
        return {"discarded": draft_id}

    def undo_draft(self, agent: str, draft_id: str) -> Dict[str, Any]:
        """Take an added draft's event out again; one added on its own also takes its sender off the trusted list."""
        person = self._owner(agent)
        r = self.drafts.get(person, draft_id)
        if r["status"] != "added":
            raise Refused("Only a draft that was added can be undone.")
        try:
            self.cancel_event(agent, r["event_id"])
        except Refused:
            pass                                            # already changed or gone in the calendar: nothing to take out
        self.drafts.run("UPDATE drafts SET status = 'undone', decided = ? WHERE id = ?", (self.clock().timestamp(), draft_id))
        out: Dict[str, Any] = {"undone": draft_id}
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
                "trust_after": TRUST_AFTER}

    def forget_sender(self, agent: str, address: str) -> Dict[str, Any]:
        person = self._owner(agent)
        a = sender_address(address)
        if not a:
            raise Refused("Give the sender's email address.")
        self.drafts.forget(person, a)
        self.log(f"{agent} forget_sender")
        return {"forgotten": a}

    def find_free_time(self, agent: str, start: str, end: str, minutes: int = 60,
                       earliest: str = "08:00", latest: str = "21:00") -> Dict[str, Any]:
        """Times in the window when everyone this agent can see is free, within earliest..latest each day."""
        tz = self.tz(agent)
        a, b = window(start, end, tz)
        try:
            minutes = max(15, min(int(minutes or 60), 12 * 60))
            lo, hi = dt.time.fromisoformat(earliest or "08:00"), dt.time.fromisoformat(latest or "21:00")
        except ValueError:
            raise Refused("Give minutes as a number and earliest/latest as HH:MM.")
        me = self.agents[agent]
        paths = ([cal["path"] for cal in list((me.get("full") or {}).values()) + list((me.get("read") or {}).values())]
                 + [p for cal in (me.get("busy") or {}).values() for p in cal["paths"]])
        got = self._read(paths, a, b)
        busy = self._busy([ev for p in dict.fromkeys(paths) for ev in got[p]], a, b, tz)
        slots, day = [], a.astimezone(tz).date()
        while dt.datetime.combine(day, dt.time(), tz) < b and len(slots) < 12:
            s = max(as_utc(dt.datetime.combine(day, lo, tz), tz), a, self.clock())
            e = min(as_utc(dt.datetime.combine(day, hi, tz), tz), b)
            for free_s, free_e in gaps(busy, s, e):
                if free_e - free_s >= dt.timedelta(minutes=minutes):
                    slots.append({"from": show(free_s, tz), "until": show(free_e, tz)})
            day += dt.timedelta(days=1)
        who = [v["label"] for v in (self.agents[agent].get("busy") or {}).values()]
        self.log(f"{agent} find_free_time {a:%Y-%m-%d}..{b:%Y-%m-%d}: {len(slots)} slots")
        seen = list((self.agents[agent].get("full") or {}).values()) + list((self.agents[agent].get("read") or {}).values())
        return {"free": slots[:12], "checked": [v["label"] for v in seen] + who,
                "minutes": minutes}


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

WHEN = "A date 'YYYY-MM-DD' (all day) or a local time 'YYYY-MM-DD HH:MM'."
TOOLS = [
    {"name": "list_calendars",
     "description": "Which calendars you can use, and whether you may change them or only see busy times.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_events",
     "description": ("Events between two dates (repeating events included), with their ids. Where you may only "
                     "see busy times, you get when someone is busy, never what or where."),
     "inputSchema": {"type": "object", "properties": {
         "start": {"type": "string", "description": "First day or time, e.g. '2026-11-21'."},
         "end": {"type": "string", "description": "Last day (included) or end time. Default: the start day."}},
         "required": ["start"]}},
    {"name": "add_event",
     "description": "Add an event to a calendar you may change ('personal', 'household' or 'other').",
     "inputSchema": {"type": "object", "properties": {
         "calendar": {"type": "string", "description": "A calendar from list_calendars that you may change."},
         "title": {"type": "string"},
         "start": {"type": "string", "description": WHEN},
         "end": {"type": "string", "description": WHEN + " Default: one hour after the start, or the same day."},
         "location": {"type": "string"}, "notes": {"type": "string"}},
         "required": ["calendar", "title", "start"]}},
    {"name": "update_event",
     "description": ("Move or rename an event, by the id from list_events. Leave out what stays the same. "
                     "Moving only the start keeps its length. A start given as a date makes a timed event "
                     "all-day; a start with a time makes an all-day event timed (one hour unless you give the "
                     "end). `calendar` moves it to another calendar you may "
                     "change (its id changes). Repeating events cannot be changed here."),
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "string"}, "title": {"type": "string"},
         "calendar": {"type": "string", "description": "Move it to this calendar ('personal', 'household' or 'other')."},
         "start": {"type": "string", "description": WHEN}, "end": {"type": "string", "description": WHEN},
         "location": {"type": "string", "description": "'' removes it."},
         "notes": {"type": "string", "description": "'' removes them."}},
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
         "latest": {"type": "string", "description": "HH:MM, default 21:00."}},
         "required": ["start", "end"]}},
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
     "description": ("Save a DRAFT event for your person to confirm: for something you found in a screenshot, a "
                     "photo, a forwarded message or an email, rather than something they asked you to add. They "
                     "see it on the Calendar screen with Add and Discard. For an email give `sender` (the address "
                     "it came from): events from a sender your person has added three times go straight in."),
     "inputSchema": {"type": "object", "properties": {
         "calendar": {"type": "string", "description": "'personal', or 'household' for things the household does together."},
         "title": {"type": "string"},
         "start": {"type": "string", "description": WHEN},
         "end": {"type": "string", "description": WHEN + " Default: one hour after the start, or the same day."},
         "location": {"type": "string"}, "notes": {"type": "string"},
         "source": {"type": "string", "description": "Where it came from, in a few words: 'your screenshot', 'email from the dentist'."},
         "sender": {"type": "string", "description": "For an email only: the sender's address."}},
         "required": ["calendar", "title", "start", "source"]}},
    {"name": "list_drafts",
     "description": "The drafts waiting for your person, the events added on their own this week, and the trusted senders.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "accept_draft",
     "description": "Add a draft to the calendar, only after your person has said yes to it.",
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "string"}, "calendar": {"type": "string", "description": "Another calendar than proposed."}},
         "required": ["id"]}},
    {"name": "discard_draft",
     "description": "Throw a draft away when your person says no.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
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
        args = params.get("arguments") or {}
        name = params.get("name")
        calls = {
            "list_calendars": lambda: svc.calendars(agent),
            "list_events": lambda: svc.list_events(agent, args.get("start"), args.get("end") or ""),
            "add_event": lambda: svc.add_event(agent, args.get("calendar"), args.get("title"), args.get("start"),
                                               args.get("end") or "", args.get("location") or "", args.get("notes") or ""),
            "update_event": lambda: svc.update_event(agent, args.get("id"), args.get("title") or "",
                                                     args.get("start") or "", args.get("end") or "",
                                                     args.get("location"), args.get("notes"),
                                                     args.get("calendar") or ""),
            "cancel_event": lambda: svc.cancel_event(agent, args.get("id")),
            "find_free_time": lambda: svc.find_free_time(agent, args.get("start"), args.get("end"),
                                                         args.get("minutes") or 60, args.get("earliest") or "08:00",
                                                         args.get("latest") or "21:00"),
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
                                                       args.get("sender") or ""),
            "list_drafts": lambda: svc.list_drafts(agent),
            "accept_draft": lambda: svc.accept_draft(agent, args.get("id"), args.get("calendar") or ""),
            "discard_draft": lambda: svc.discard_draft(agent, args.get("id")),
            "undo_draft": lambda: svc.undo_draft(agent, args.get("id")),
            "forget_sender": lambda: svc.forget_sender(agent, args.get("address")),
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
                return self._send(200, {"status": "ok", "agents": sorted(svc.agents)})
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
    svc = Service(dav, config["agents"], log=lambda m: print(m, flush=True), drafts=drafts)
    port = int(os.environ.get("CALENDAR_PORT", "8095"))
    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(svc))
    print(f"calendar service: {len(config['agents'])} agents, MCP on :{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
