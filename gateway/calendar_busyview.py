"""What the household's other people's phones see of a person's own calendar: a copy with each private event
stripped to a title-less "Busy" block (``view-<name>`` links point at it; nothing points at the real calendar).

Pure standard library: the same file runs in the Radicale image (written to ``etc/busyview.py`` in the volume by the
set-up step, called by the server's storage hook after every change), and in the tests.

Layout, under ``collection-root`` (never a login, never listed on anyone's phone)::

    busyviews/<owner>                <owner>'s copy: the items and ``.Radicale.props``, a plain folder
    busyviews/.state.<owner>.json    what the copy was made from (kept beside it, never inside what is served)

A rebuild changes only what changed (each new or changed item is read, stripped and written beside, then renamed over; a
removed one is deleted), so Radicale's own cache of the folder and its sync tokens stay warm: a phone that syncs after one
change gets that change, not the whole calendar. A rebuild holds Radicale's own storage lock (the storage hook runs while the
server holds it; the set-up step and the command line take it), and every read of the server holds it too, so no one reads a
copy half way. A rebuild that fails removes that owner's copy: the viewers see nothing, never the real calendar.

A private event is one with a ``CLASS`` anywhere in it that is not ``PUBLIC`` (``PRIVATE``, ``CONFIDENTIAL``, and by
RFC 5545 an unknown value). Its copy keeps only when it is: DTSTART, DTEND or DURATION, RRULE, RDATE, EXDATE and
RECURRENCE-ID, each checked against its own grammar, with the title "Busy", a fixed time stamp, and a UID and file name
from a keyed hash of the owner and the original (stable, revealing nothing). Everything else is left out. A private event
that is all-day or free (transparent), or cancelled, is not copied at all: it is no block of busy time, as in Logos. When a
series is private, so is every change to one of its occurrences; a private change to one occurrence of a public series is
stripped alone and keeps the series' UID (the series shows it anyway). A time zone is copied from a definition rebuilt
from its offsets and rules, with no free text. An event that is not private is copied as it is, alarms and all; an item
with no private event in it is the same bytes.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import shutil
import sys
import time
from typing import Dict, Iterator, List, Optional, Tuple

try:
    import fcntl
except ImportError:                                  # not the server's platform: no lock to take
    fcntl = None  # type: ignore

BUSY = "Busy"
VIEWS = "busyviews"
PERSONAL = "personal"
UID_SUFFIX = "@busy.invalid"
STAMP = "19700101T000000Z"                           # the same on every busy block: an edit changes nothing in the file
LOCK_FILE = ".Radicale.lock"                         # in the storage folder (the parent of collection-root)
HANDLED = 10                                         # the hook's exit status for a failure it dealt with (copies removed)

#: Calendar properties a copy keeps (the name people know it by, its colour, what it holds).
KEEP_PROPS = ("tag", "D:displayname", "ICAL:calendar-color", "C:supported-calendar-component-set")

# One grammar per property (RFC 5545): a value that does not fit is not copied, whatever it says.
_DATE = r"\d{8}"
_DATETIME = r"\d{8}T\d{6}Z?"
_DT_OR_DATE = rf"(?:{_DATETIME}|{_DATE})"
_DURATION = r"[+-]?P(?:\d{1,4}W|(?:\d{1,4}D)?(?:T(?:\d{1,4}H)?(?:\d{1,4}M)?(?:\d{1,4}S)?)?)"
_DAYS = "MO|TU|WE|TH|FR|SA|SU"
_RRULE_PARTS = {
    "FREQ": r"(?:SECONDLY|MINUTELY|HOURLY|DAILY|WEEKLY|MONTHLY|YEARLY)",
    "UNTIL": _DT_OR_DATE, "COUNT": r"\d{1,6}", "INTERVAL": r"\d{1,4}",
    "BYSECOND": r"\d{1,2}(?:,\d{1,2})*", "BYMINUTE": r"\d{1,2}(?:,\d{1,2})*", "BYHOUR": r"\d{1,2}(?:,\d{1,2})*",
    "BYDAY": rf"(?:[+-]?\d{{1,2}})?(?:{_DAYS})(?:,(?:[+-]?\d{{1,2}})?(?:{_DAYS}))*",
    "BYMONTHDAY": r"[+-]?\d{1,2}(?:,[+-]?\d{1,2})*", "BYYEARDAY": r"[+-]?\d{1,3}(?:,[+-]?\d{1,3})*",
    "BYWEEKNO": r"[+-]?\d{1,2}(?:,[+-]?\d{1,2})*", "BYMONTH": r"\d{1,2}(?:,\d{1,2})*",
    "BYSETPOS": r"[+-]?\d{1,3}(?:,[+-]?\d{1,3})*", "WKST": rf"(?:{_DAYS})"}
_OFFSET = re.compile(r"^[+-]\d{4}(?:\d{2})?$")
_ZONE = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-]*(?:/[A-Za-z][A-Za-z0-9_+\-]*){0,2}$")   # an IANA name: America/New_York, Etc/GMT+5, UTC
_PARAM_RANGE = "THISANDFUTURE"
_TZ_PROPS = ("DTSTART", "TZOFFSETFROM", "TZOFFSETTO", "RRULE", "RDATE")
_TZ_NEUTRAL = "tz-"


class Bad(ValueError):
    """An item that cannot be read as a calendar object: it is left out of the copy."""


def private_class(value: str) -> bool:
    """Whether a CLASS value makes an event private: anything but PUBLIC (a CLASS line that is empty is one too)."""
    return str(value or "").strip().upper() != "PUBLIC"


# ── reading an iCalendar text ────────────────────────────────────────────────────────────────────

_UNFOLD = re.compile(r"\r?\n[ \t]")


class Line:
    __slots__ = ("name", "params", "value")

    def __init__(self, name: str, params: List[Tuple[str, str]], value: str):
        self.name, self.params, self.value = name, params, value

    def text(self) -> str:
        return self.name + "".join(f";{k}={v}" if v is not None else f";{k}" for k, v in self.params) + ":" + self.value


class Comp:
    def __init__(self, name: str):
        self.name = name
        self.lines: List[Line] = []
        self.children: List["Comp"] = []


def parse_line(raw: str) -> Line:
    """``NAME;PARAM=v;PARAM="a:b":value`` -> a Line; the first colon outside quotes ends the name and parameters."""
    quoted, cut = False, -1
    for i, ch in enumerate(raw):
        if ch == '"':
            quoted = not quoted
        elif ch == ":" and not quoted:
            cut = i
            break
    if cut < 1:
        raise Bad("not a content line")
    head, value = raw[:cut], raw[cut + 1:]
    parts, buf, quoted = [], "", False
    for ch in head:
        if ch == '"':
            quoted = not quoted
        if ch == ";" and not quoted:
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    parts.append(buf)
    name = parts[0].strip().upper()
    if not re.fullmatch(r"[A-Z0-9-]+", name):
        raise Bad("odd property name")
    params = []
    for p in parts[1:]:
        k, eq, v = p.partition("=")
        params.append((k.strip().upper(), v if eq else None))
    return Line(name, params, value)


def parse(text: str) -> Comp:
    """The one VCALENDAR in ``text`` as a tree; raises Bad for anything else, or unbalanced."""
    root = Comp("")
    stack = [root]
    for raw in _UNFOLD.sub("", text).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not raw.strip():
            continue
        line = parse_line(raw)
        if line.name == "BEGIN":
            comp = Comp(line.value.strip().upper())
            stack[-1].children.append(comp)
            stack.append(comp)
        elif line.name == "END":
            if len(stack) < 2 or stack[-1].name != line.value.strip().upper():
                raise Bad("unbalanced")
            stack.pop()
        else:
            if len(stack) < 2:
                raise Bad("property outside a component")
            stack[-1].lines.append(line)
    if len(stack) != 1 or len(root.children) != 1 or root.children[0].name != "VCALENDAR":
        raise Bad("not one VCALENDAR")
    return root.children[0]


def first(comp: Comp, name: str) -> Optional[Line]:
    return next((ln for ln in comp.lines if ln.name == name), None)


def is_private(comp: Comp) -> bool:
    """Any CLASS line that is not PUBLIC, in the component or any component inside it (parameters and repeats included)."""
    return any(private_class(ln.value) for ln in comp.lines if ln.name == "CLASS") or any(is_private(c) for c in comp.children)


# ── writing one ──────────────────────────────────────────────────────────────────────────────────

def fold(line: str) -> str:
    out, cur, size = [], "", 0
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > 75:
            out.append(cur)
            cur, size = " ", 1
        cur += ch
        size += n
    out.append(cur)
    return "\r\n".join(out)


def emit(lines: List[str]) -> bytes:
    return ("\r\n".join(fold(ln) for ln in lines) + "\r\n").encode("utf-8")


def _raw_lines(comp: Comp) -> List[str]:
    out = [f"BEGIN:{comp.name}"] + [ln.text() for ln in comp.lines]
    for c in comp.children:
        out += _raw_lines(c)
    return out + [f"END:{comp.name}"]


def keyed(key: bytes, what: str) -> str:
    return hmac.new(key, what.encode("utf-8", "replace"), hashlib.sha256).hexdigest()


def _date_list(value: str, periods: bool = False) -> Optional[str]:
    """A comma list of dates and date-times (and, for RDATE, periods), or None."""
    out = []
    for part in value.strip().split(","):
        part = part.strip().upper()
        if re.fullmatch(_DT_OR_DATE, part) or (
                periods and re.fullmatch(rf"{_DATETIME}/(?:{_DATETIME}|{_DURATION})", part)):
            out.append(part)
        else:
            return None
    return ",".join(out) or None


def clean_rrule(value: str) -> Optional[str]:
    parts, seen = [], set()
    for chunk in value.strip().upper().split(";"):
        k, eq, v = chunk.partition("=")
        if not eq or k not in _RRULE_PARTS or k in seen or not re.fullmatch(_RRULE_PARTS[k], v):
            return None
        seen.add(k)
        parts.append(f"{k}={v}")
    return ";".join(parts) if "FREQ" in seen else None


def clean_value(name: str, value: str) -> Optional[str]:
    """``value`` of a time property as its grammar allows, else None."""
    value = value.strip()
    if name in ("DTSTART", "DTEND", "RECURRENCE-ID"):
        v = value.upper()
        return v if re.fullmatch(_DT_OR_DATE, v) else None
    if name == "DURATION":
        v = value.upper()
        return v if re.fullmatch(_DURATION, v) and not v.endswith(("P", "T")) else None
    if name == "RRULE":
        return clean_rrule(value)
    if name == "EXDATE":
        return _date_list(value)
    if name == "RDATE":
        return _date_list(value, periods=True)
    return None


def zone_id(tzid: str, key: bytes, owner: str) -> str:
    """The name a time zone goes by in a busy block: its own when it is an IANA name, else a neutral one."""
    tzid = tzid.strip().strip('"')
    return tzid if len(tzid) <= 40 and _ZONE.fullmatch(tzid) else _TZ_NEUTRAL + keyed(key, f"tz:{owner}:{tzid}")[:12]


def _params(ln: Line, name: str, zones: Dict[str, str], key: bytes, owner: str, defined: frozenset,
            raw_zones: Optional[set] = None) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for k, v in ln.params:
        v = (v or "").strip().strip('"')
        if k == "VALUE" and v.upper() in ("DATE", "DATE-TIME", "PERIOD"):
            out.append((k, v.upper()))
        elif k == "RANGE" and v.upper() == _PARAM_RANGE and name == "RECURRENCE-ID":
            out.append((k, _PARAM_RANGE))
        elif k == "TZID" and name != "RRULE" and v and raw_zones is not None and v in raw_zones and v in defined:
            # a change to a date of a public series, in a zone a public event of the item uses: that zone, under its own name
            out.append((k, f'"{v}"' if re.search(r"[,;:]", v) else v))
        elif k == "TZID" and name != "RRULE" and v and (v in defined or _ZONE.fullmatch(v)):
            zones[v] = zone_id(v, key, owner)           # a zone nothing defines and no IANA name is dropped: floating
            out.append((k, zones[v]))
    return out


def _is_all_day(ev: Comp) -> bool:
    ds = first(ev, "DTSTART")
    return bool(ds) and (any(k == "VALUE" and (v or "").upper() == "DATE" for k, v in ds.params) or "T" not in ds.value.upper())


def _uid_of(ev: Comp) -> str:
    ln = first(ev, "UID")
    return ln.value.strip() if ln else ""


def _utc_of(value: str, tzid: str) -> Optional[str]:
    """A local date-time (``20261110T100000``) in the zone ``tzid`` as UTC (``20261110T090000Z``), by the system's own zone
    data; None when it cannot be told (no such zone, or no data)."""
    try:
        import datetime as dt
        import zoneinfo
        if not _ZONE.fullmatch(tzid) or not re.fullmatch(r"\d{8}T\d{6}", value):
            return None
        local = dt.datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=zoneinfo.ZoneInfo(tzid))
        return local.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    except Exception:
        return None


def uses_zone(ev: Comp, names: frozenset) -> bool:
    return any(k == "TZID" and (v or "").strip().strip('"') in names for ln in ev.lines for k, v in ln.params)


def busy_event(ev: Comp, key: bytes, owner: str = "", real_uid: bool = False,
               zones: Optional[Dict[str, str]] = None, defined: frozenset = frozenset(),
               broken: frozenset = frozenset(), raw_zones: Optional[set] = None) -> Optional[List[str]]:
    """The title-less copy of one private VEVENT, or None when it is no block of busy time (all-day, free, cancelled) or
    its times cannot be copied safely. ``real_uid``: a change to one occurrence of a public series keeps the series' UID."""
    zones = {} if zones is None else zones
    uid = _uid_of(ev)
    # A change to one date of a public series carries the series' UID exactly as its (public, copied) main event has it,
    # whatever it looks like (Exchange's are long): two UIDs in one object would split the series. Else a keyed hash.
    shown = uid if real_uid and uid and "\r" not in uid and "\n" not in uid else keyed(key, f"uid:{owner}:{uid}")[:32] + UID_SUFFIX
    out = ["BEGIN:VEVENT", f"UID:{shown}", f"DTSTAMP:{STAMP}"]
    tr, st = first(ev, "TRANSP"), first(ev, "STATUS")
    if (tr and tr.value.strip().upper() == "TRANSPARENT") or (st and st.value.strip().upper() == "CANCELLED") or _is_all_day(ev):
        return None
    in_broken = uses_zone(ev, broken)
    if in_broken and (first(ev, "RRULE") or first(ev, "RDATE") or first(ev, "RECURRENCE-ID")):
        return None                                  # a zone whose rules cannot be copied: a repeating event is left out
    got = {}
    for name in ("DTSTART", "DTEND", "DURATION", "RRULE", "RDATE", "EXDATE", "RECURRENCE-ID"):
        for ln in (x for x in ev.lines if x.name == name):
            value = clean_value(name, ln.value)
            if value is None:
                continue
            tzid = next(((v or "").strip().strip('"') for k, v in ln.params if k == "TZID"), "")
            if tzid in broken:                       # one time, said in UTC; or left out when that cannot be told
                utc = _utc_of(value, tzid) if name in ("DTSTART", "DTEND") else None
                if utc is None:
                    return None
                got.setdefault(name, []).append(Line(name, [], utc).text())
                continue
            got.setdefault(name, []).append(Line(name, _params(ln, name, zones, key, owner, defined,
                                                                raw_zones if real_uid else None), value).text())
    if "DTSTART" not in got:
        return None
    if "DTEND" in got and "DURATION" in got:
        got.pop("DURATION")
    for name in ("DTSTART", "DTEND", "DURATION", "RRULE", "RDATE", "EXDATE", "RECURRENCE-ID"):
        out += got.get(name, [])[:1 if name in ("DTSTART", "DTEND", "DURATION", "RRULE", "RECURRENCE-ID") else 50]
    return out + [f"SUMMARY:{BUSY}", "END:VEVENT"]


def clean_timezone(tz: Comp, name: str) -> Optional[List[str]]:
    """A VTIMEZONE rebuilt from its offsets and rules under ``name``: no names, comments or other text. None when any of its
    observances cannot be copied whole (a rule that does not fit the grammar, a missing offset): half a zone would put a
    time an hour out, so the whole zone is dropped."""
    out = ["BEGIN:VTIMEZONE", f"TZID:{name}"]
    parts = 0
    for sub in tz.children:
        if sub.name not in ("STANDARD", "DAYLIGHT"):
            continue
        lines = []
        for ln in sub.lines:
            v = ln.value.strip().upper()
            if ln.name == "DTSTART" and re.fullmatch(_DATETIME, v) and not v.endswith("Z"):
                lines.append(f"DTSTART:{v}")
            elif ln.name in ("TZOFFSETFROM", "TZOFFSETTO") and _OFFSET.fullmatch(v):
                lines.append(f"{ln.name}:{v}")
            elif ln.name == "RRULE":
                if not clean_rrule(v):
                    return None
                lines.append(f"RRULE:{clean_rrule(v)}")
            elif ln.name == "RDATE":
                if not _date_list(v):
                    return None
                lines.append(f"RDATE:{_date_list(v)}")
        if not {x.split(":")[0] for x in lines} >= {"DTSTART", "TZOFFSETFROM", "TZOFFSETTO"}:
            return None
        out += [f"BEGIN:{sub.name}"] + lines + [f"END:{sub.name}"]
        parts += 1
    return out + ["END:VTIMEZONE"] if parts else None


def strip_item(data: bytes, key: bytes, owner: str = "") -> Optional[bytes]:
    """The copy of one calendar object for the household's other people: the same bytes when nothing in it is private;
    else the private events stripped to busy blocks (private tasks and other private components left out). None: leave it
    out (it cannot be read, or nothing of it may be shown)."""
    try:
        cal = parse(data.decode("utf-8", "replace"))
    except Bad:
        return None
    events = [c for c in cal.children if c.name == "VEVENT"]
    others = [c for c in cal.children if c.name not in ("VEVENT", "VTIMEZONE")]
    private_series = {_uid_of(e) for e in events if not first(e, "RECURRENCE-ID") and is_private(e)}
    public_series = {_uid_of(e) for e in events if not first(e, "RECURRENCE-ID") and not is_private(e)}
    hidden = lambda e: is_private(e) or _uid_of(e) in private_series
    if not any(hidden(e) for e in events) and not any(is_private(c) for c in others):
        return data
    zones: Dict[str, str] = {}
    defined = frozenset((first(c, "TZID").value.strip().strip('"') if first(c, "TZID") else "") for c in cal.children if c.name == "VTIMEZONE")
    # a zone whose rules cannot all be copied is dropped whole: what uses it is said in UTC, or left out (never an hour out)
    broken = frozenset(n for n in defined if n and not any(
        clean_timezone(c, "x") for c in cal.children if c.name == "VTIMEZONE" and first(c, "TZID")
        and first(c, "TZID").value.strip().strip('"') == n))
    body: List[List[str]] = []
    masters: Dict[str, List[str]] = {}               # a series' own event in the copy, by its real UID
    skipped: Dict[str, List[str]] = {}               # a series -> the EXDATE lines for changed dates that are not copied
    used_raw: set = {(v or "").strip().strip('"') for e in events if not hidden(e) for ln in e.lines for k, v in ln.params if k == "TZID"}
    for c in cal.children:
        if c.name == "VEVENT":
            rid = first(c, "RECURRENCE-ID")
            uid = _uid_of(c)
            if hidden(c):
                lines = busy_event(c, key, owner, real_uid=bool(rid) and uid in public_series and uid not in private_series,
                                   zones=zones, defined=defined, broken=broken, raw_zones=used_raw)
                if lines:
                    body.append(lines)
                    if not rid:
                        masters[uid] = lines
                elif rid and (uid in public_series or uid in private_series) and not uses_zone(c, broken):
                    # a changed date that is no block (cancelled, free, all day): its date is taken out of the series
                    value = clean_value("RECURRENCE-ID", rid.value)
                    if value:
                        if uid in private_series:
                            params = _params(rid, "EXDATE", zones, key, owner, defined)
                        else:
                            params = [(k, (v or "").strip().strip('"')) for k, v in rid.params if k in ("TZID", "VALUE") and
                                      re.fullmatch(r"[A-Za-z0-9_+\-/ .]{1,60}", (v or "").strip().strip('"'))]
                        skipped.setdefault(uid, []).append(Line("EXDATE", [(k, v) for k, v in params if k != "RANGE"], value).text())
            else:                                    # a public event is never left out: it keeps its zone as it is
                lines = _raw_lines(c)
                body.append(lines)
                if not rid:
                    masters[uid] = lines
                for ln in c.lines:
                    for k, v in ln.params:
                        if k == "TZID":
                            used_raw.add((v or "").strip().strip('"'))
        elif c.name != "VTIMEZONE" and not is_private(c):
            body.append(_raw_lines(c))
    for uid, extra in skipped.items():               # properties come before any component inside the event
        lines = masters.get(uid)
        if lines is not None:
            at = next((i for i, ln in enumerate(lines[1:], 1) if ln.startswith("BEGIN:")), len(lines) - 1)
            lines[at:at] = extra
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Logos//busy view//EN"]
    for c in cal.children:
        if c.name != "VTIMEZONE":
            continue
        tzid = first(c, "TZID")
        raw = tzid.value.strip().strip('"') if tzid else ""
        if raw in used_raw:                          # a public event uses it: its zone, never dropped: rebuilt under the same
            clean = clean_timezone(c, raw)           # name when it can be (no comments or other text), else as it is
            out += clean if clean else _raw_lines(c)
        if raw in zones and (zones[raw] != raw or raw not in used_raw):
            clean = clean_timezone(c, zones[raw])    # what a private event uses: rebuilt, under its own name
            if clean:
                out += clean
    for lines in body:
        out += lines
    out.append("END:VCALENDAR")
    if not any(ln.startswith(("BEGIN:VEVENT", "BEGIN:VTODO", "BEGIN:VJOURNAL")) for ln in out):
        return None
    return emit(out)


def has_private(data: bytes) -> bool:
    """Whether a calendar object holds a private event (for tests and checks)."""
    try:
        cal = parse(data.decode("utf-8", "replace"))
    except Bad:
        return False
    return is_private(cal)


# ── the copy of one person's calendar ────────────────────────────────────────────────────────────

def out_name(source: str, key: bytes, private: bool, owner: str = "") -> str:
    return f"busy-{keyed(key, f'file:{owner}:{source}')[:24]}.ics" if private else source


def load_key(path: str) -> bytes:
    with open(path, "rb") as f:
        key = f.read().strip()
    if len(key) < 32:
        raise RuntimeError("the copy's key is missing or short")
    return key


def _fingerprint(key: bytes) -> str:
    """What the copies were made with: this file's own text and the key (never the key itself)."""
    try:
        with open(__file__, "rb") as f:
            code = hashlib.sha256(f.read()).hexdigest()[:16]
    except OSError:
        code = "?"
    return f"{code}:{keyed(key, 'fingerprint')[:16]}"


@contextlib.contextmanager
def storage_lock(top: str) -> Iterator[None]:
    """Radicale's own write lock (``<storage>/.Radicale.lock``, flock), so a rebuild never runs beside a change or
    another rebuild. The storage hook does not take it: the server holds it while the hook runs."""
    path = os.path.join(os.path.dirname(os.path.normpath(top)), LOCK_FILE)
    if fcntl is None or not os.path.isdir(os.path.dirname(path)):
        yield
        return
    with open(path, "a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _state_path(views: str, owner: str) -> str:
    return os.path.join(views, f".state.{owner}.json")


def _state(views: str, owner: str) -> dict:
    try:
        with open(_state_path(views, owner)) as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _dirty_path(views: str, owner: str) -> str:
    return os.path.join(views, f".dirty.{owner}")


def _drop(views: str, owner: str) -> None:
    """Nothing is served for ``owner``: no copy (and so nothing for a link to reach), no state, no dirty mark."""
    path = os.path.join(views, owner)
    if os.path.islink(path):
        os.remove(path)
    else:
        shutil.rmtree(path, ignore_errors=True)
    if os.path.lexists(path):
        return                                       # not all gone: the dirty mark stays, the next run empties it again
    for gone in (_state_path(views, owner), _dirty_path(views, owner)):
        try:
            os.remove(gone)
        except OSError:
            pass


def _sig(path: str) -> list:
    st = os.lstat(path)
    return [st.st_mtime_ns, st.st_size, st.st_ino]


def _write(path: str, data: bytes) -> None:
    """Whole or not at all: written beside, then renamed over."""
    tmp = os.path.join(os.path.dirname(path), f".tmp-{time.time_ns():x}")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


#: Tests set this to a function called between the steps of a rebuild (it may raise, as a kill would stop it there).
STEP = None


def _step(label: str) -> None:
    if STEP is not None:
        STEP(label)


def _unlink(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _unlink_item(dest: str, name: str) -> None:
    """An item of the copy gone, and the server's cache entry of it with it."""
    _unlink(os.path.join(dest, name))
    _unlink(os.path.join(dest, ".Radicale.cache", "item", name))


def _rebuild_owner(top: str, owner: str, key: bytes) -> bool:
    """Brings ``busyviews/<owner>`` (a plain folder: Radicale's own cache of it, and so its sync tokens, stay warm) up to
    date, changing only what changed. The storage lock is held, so no reader sees it half way. A kill at any step leaves
    it safe and the next run finishes it:

    1. read what changed (nothing is touched);
    2. take away the full copy of every item that is private now or gone (before anything else is written);
    3. write ``.dirty.<owner>``;
    4. write the busy copies, then the public ones, and take out what no item of this run made (what an earlier run left);
    5. save the state, then remove the dirty mark.

    A dirty mark left behind (a run that did not reach 5) means the folder is emptied and made whole again."""
    views = os.path.join(top, VIEWS)
    dest = os.path.join(views, owner)
    src = os.path.join(top, owner, PERSONAL)
    if not os.path.isdir(src) or os.path.islink(src):
        if os.path.isdir(views):
            _drop(views, owner)
        return False
    os.makedirs(views, exist_ok=True)
    fp = _fingerprint(key)
    state = _state(views, owner)
    dirty = _dirty_path(views, owner)
    usable = (state.get("fingerprint") == fp and os.path.isdir(dest) and not os.path.islink(dest)
              and isinstance(state.get("items"), dict) and not os.path.lexists(dirty))
    if not usable:
        with open(dirty, "w"):
            pass
        _step("marked")
        _drop_folder(views, owner)                   # another script or key, none yet, or a run that did not finish: all again
        os.mkdir(dest)
    old: Dict[str, list] = state["items"] if usable else {}
    try:
        for name in os.listdir(dest):                # a half-written file of a crashed run
            if name.startswith(".tmp-"):
                os.remove(os.path.join(dest, name))
        props_path = os.path.join(src, ".Radicale.props")
        props_sig = _sig(props_path) if os.path.exists(props_path) else None
        # 1. what changed, and which of it is private now
        sources: Dict[str, list] = {}
        for name in sorted(os.listdir(src)):
            path = os.path.join(src, name)
            if name.startswith(".") or os.path.islink(path) or not os.path.isfile(path):
                continue
            sources[name] = _sig(path)
        made: Dict[str, list] = {}
        todo: List[str] = []
        for name, sig in sources.items():
            was = old.get(name)
            if was and was[0] == sig and (was[1] is None or os.path.exists(os.path.join(dest, was[1]))):
                made[name] = was
            else:
                todo.append(name)
        gone = [n for n in old if n not in sources]
        busy: Dict[str, Tuple[list, Optional[str], Optional[bytes]]] = {}
        plain: List[str] = []
        for name in todo:
            with open(os.path.join(src, name), "rb") as f:
                data = f.read()
            copy = strip_item(data, key, owner)
            if copy is not data:
                target = out_name(name, key, True, owner) if copy is not None else None
                busy[name] = (sources[name], target, copy)
            else:
                plain.append(name)
        # 2. the full copy of what is private now, or gone, is taken away first
        for name in gone:
            if old[name][1]:
                _unlink_item(dest, old[name][1])
                _step("unlinked")
        for name, (sig, target, copy) in busy.items():
            was = old.get(name)
            if was and was[1] and was[1] != target:
                _unlink_item(dest, was[1])
                _step("unlinked")
        # 3. from here a kill is finished by emptying the folder
        changed = len(todo) + len(gone)
        if changed and not os.path.lexists(dirty):
            with open(dirty, "w"):
                pass
            _step("marked")
        # 4. the busy copies, then the others
        for name, (sig, target, copy) in busy.items():
            if target is not None and copy is not None:
                _write(os.path.join(dest, target), copy)
                _step("written")
            made[name] = [sig, target]
        for name in plain:
            with open(os.path.join(src, name), "rb") as f:
                data = f.read()
            _write(os.path.join(dest, name), data)       # a public item is copied as it is
            _step("written")
            was = old.get(name)
            if was and was[1] and was[1] != name:
                _unlink_item(dest, was[1])
            made[name] = [sources[name], name]
        targets = {v[1] for v in made.values() if v[1]}
        for name in os.listdir(dest):                # what no item made: left by a run that stopped
            if not name.startswith(".") and name not in targets:
                _unlink_item(dest, name)
                changed += 1
        _step("swept")
        if not usable or state.get("props") != props_sig or not os.path.exists(os.path.join(dest, ".Radicale.props")):
            props = {}
            try:
                with open(props_path) as f:
                    raw = json.load(f)
                props = {k: v for k, v in raw.items() if k in KEEP_PROPS} if isinstance(raw, dict) else {}
            except (OSError, ValueError):
                pass
            props.setdefault("tag", "VCALENDAR")
            _write(os.path.join(dest, ".Radicale.props"), json.dumps(props, ensure_ascii=False).encode("utf-8"))
        if usable and not changed and state.get("props") == props_sig and set(made) == set(old):
            return True                              # nothing to do: the copy is current
        tmp_state = _state_path(views, owner) + f".{time.time_ns():x}"
        with open(tmp_state, "w") as f:
            json.dump({"fingerprint": fp, "items": made, "props": props_sig}, f)
        os.replace(tmp_state, _state_path(views, owner))
        _step("saved")
        _unlink(dirty)
    except BaseException:
        _drop(views, owner)                          # this owner's copy only: nothing is served for them
        raise
    return True


def _drop_folder(views: str, owner: str) -> None:
    """The copy's folder and state emptied for a whole rebuild; the dirty mark stays until that is done."""
    path = os.path.join(views, owner)
    if os.path.islink(path):
        os.remove(path)
    else:
        shutil.rmtree(path, ignore_errors=True)
    try:
        os.remove(_state_path(views, owner))
    except OSError:
        pass


def rebuild_owner(top: str, owner: str, key: bytes, locked: bool = False) -> bool:
    """Make ``owner``'s copy current. True when a copy is being served, False when the owner has no calendar (nothing is).
    Any failure removes that owner's link and re-raises: nothing is better than the real calendar. ``locked``: the caller
    holds Radicale's storage lock already (the storage hook)."""
    with contextlib.nullcontext() if locked else storage_lock(top):
        return _rebuild_owner(top, owner, key)


def owners_of(top: str) -> List[str]:
    return sorted(d for d in os.listdir(top) if d != VIEWS and not d.startswith(".")
                  and os.path.isdir(os.path.join(top, d, PERSONAL)) and not os.path.islink(os.path.join(top, d)))


def rebuild_all(top: str, key: bytes, locked: bool = False) -> Dict[str, bool]:
    """Every owner's copy; one that fails is left unserved and the others go on. Copies of owners that are gone are removed."""
    done: Dict[str, bool] = {}
    with contextlib.nullcontext() if locked else storage_lock(top):
        owners = owners_of(top)
        for owner in owners:
            try:
                done[owner] = _rebuild_owner(top, owner, key)
            except Exception as err:                 # fail closed for this one (its link is gone); say so; go on
                print(f"busyview: {owner}: {type(err).__name__}", file=sys.stderr)
                done[owner] = False
        views = os.path.join(top, VIEWS)
        if os.path.isdir(views):
            known = set(owners)
            for d in os.listdir(views):
                who = (d[len(".state."):].split(".json")[0] if d.startswith(".state.")
                       else d[len(".dirty."):] if d.startswith(".dirty.") else d)
                if who not in known and not d.startswith(".tmp-"):
                    p = os.path.join(views, d)
                    if os.path.islink(p) or os.path.isfile(p):
                        os.remove(p)
                    else:
                        shutil.rmtree(p, ignore_errors=True)
    return done


def count_private(top: str) -> Dict[str, Tuple[int, int]]:
    """``{owner: (items with a private event, events whose CLASS is none of PUBLIC, PRIVATE, CONFIDENTIAL)}`` for the
    set-up step: it tells a person once how many of theirs a calendar app made private. Counts only, never a title."""
    out: Dict[str, Tuple[int, int]] = {}
    for owner in owners_of(top):
        src = os.path.join(top, owner, PERSONAL)
        n = odd = 0
        for name in os.listdir(src):
            path = os.path.join(src, name)
            if name.startswith(".") or os.path.islink(path) or not os.path.isfile(path):
                continue
            try:
                with open(path, "rb") as f:
                    cal = parse(f.read().decode("utf-8", "replace"))
            except (OSError, Bad):
                continue
            classes = []

            def walk(c: Comp) -> None:
                classes.extend(ln.value.strip().upper() for ln in c.lines if ln.name == "CLASS")
                for k in c.children:
                    walk(k)
            walk(cal)
            if any(v != "PUBLIC" for v in classes):
                n += 1
            odd += sum(1 for v in classes if v not in ("PUBLIC", "PRIVATE", "CONFIDENTIAL"))
        out[owner] = (n, odd)
    return out


def owner_in(top: str, path: str) -> Optional[str]:
    """Whose personal calendar a storage path is in: the owner; "" for the root (everyone); None for any other path."""
    path = os.path.normpath(path) if path else ""
    base = os.path.normpath(top)
    if not path or path == base:
        return ""
    if not path.startswith(base + os.sep):
        return None
    parts = path[len(base) + 1:].split(os.sep)
    if len(parts) > 1 and parts[1] != PERSONAL:
        return None
    return parts[0] if parts[0] and parts[0] != VIEWS and not parts[0].startswith(".") else None


def _drop_owners(top: str, owners: Optional[List[str]]) -> None:
    """Nothing is served for these owners (all of them when None)."""
    views = os.path.join(top, VIEWS)
    if not os.path.isdir(views):
        return
    for o in (owners_of(top) if owners is None else owners):
        _drop(views, o)


def main(argv: List[str]) -> int:
    """``busyview.py --root <collection-root> --key <file> [--path P] [--to=P] [--locked]``: the storage hook (``--locked``:
    the server holds its lock) and the set-up step (which does not). A change in one person's own calendar (or a move
    between two) rebuilds those people's copies; the root, and any path that is no person's own calendar, rebuilds every
    copy. Exit 0 done, 10 a failure dealt with: the copies it could not make current are removed (only those)."""
    args: Dict[str, str] = {}
    flags = set()
    it = iter(argv)
    for a in it:
        if a == "--locked":
            flags.add("locked")
        elif a.startswith("--") and "=" in a:
            k, _, v = a[2:].partition("=")
            args[k] = v
        elif a.startswith("--"):
            args[a[2:]] = next(it, "")
    top = args.get("root", "")
    if not top or not os.path.isdir(top):
        return HANDLED
    locked = "locked" in flags
    paths = [args[k] for k in ("path", "to") if args.get(k)]
    touched = [owner_in(top, p) for p in paths]
    everyone = not paths or any(o is None or o == "" for o in touched)
    wanted = None if everyone else sorted(set(touched))   # type: ignore[arg-type]
    try:
        key = load_key(args.get("key", ""))
    except Exception as err:
        print(f"busyview: {type(err).__name__}: {err}", file=sys.stderr)
        _drop_owners(top, wanted)
        return HANDLED
    try:
        if wanted is None:
            return 0 if all(v or not os.path.isdir(os.path.join(top, o, PERSONAL)) for o, v in
                            rebuild_all(top, key, locked=locked).items()) else HANDLED
        for owner in wanted:
            try:
                rebuild_owner(top, owner, key, locked=locked)
            except Exception as err:
                print(f"busyview: {owner}: {type(err).__name__}: {err}", file=sys.stderr)
                return HANDLED                        # that owner's link is gone; any other is still current
        return 0
    except Exception as err:
        print(f"busyview: {type(err).__name__}: {err}", file=sys.stderr)
        _drop_owners(top, wanted)
        return HANDLED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
