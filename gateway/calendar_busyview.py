"""What the household's other people's phones see of a person's own calendar: a copy with each private event
stripped to a title-less "Busy" block (``view-<name>`` links point at it; nothing points at the real calendar).

Pure standard library: the same file runs in the Radicale image (written to ``etc/busyview.py`` in the volume by the
set-up step, called by the server's storage hook after every change), and in the tests.

Layout, under ``collection-root`` (never a login, never listed on anyone's phone)::

    busyviews/<owner>            a symlink to the current generation of <owner>'s copy
    busyviews/.gen-<owner>-<n>   one generation: the copied items, ``.Radicale.props``, ``.busyview-manifest.json``

A rebuild makes a whole new generation beside the old one (unchanged items are hard-linked from it, so only what
changed is read and parsed), then moves the symlink over in one step: a phone never sees a half-written copy. A rebuild
that fails removes the symlink: the viewers see nothing, never the real calendar.

A private event is one whose ``CLASS`` is anything but ``PUBLIC`` (``PRIVATE``, ``CONFIDENTIAL``, and by RFC 5545 an
unknown value). Its copy keeps only when it is (DTSTART, DTEND or DURATION, RRULE, RDATE, EXDATE, RECURRENCE-ID, TRANSP,
and STATUS when cancelled), a title "Busy", and a UID, a file name and a time stamp that reveal nothing: the UID and the
name come from a keyed hash, so they are stable. Everything else is left out. When a series is private, so is every
change to one of its occurrences; a private change to one occurrence of a public series is stripped alone.
Events that are not private are copied byte for byte (alarms and all, as phones had them before).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import sys
import time
from typing import Dict, List, Optional, Tuple

BUSY = "Busy"
VIEWS = "busyviews"
MANIFEST = ".busyview-manifest.json"
PERSONAL = "personal"
UID_SUFFIX = "@busy.invalid"

#: Calendar properties a copy keeps (the name people know it by, its colour, what it holds).
KEEP_PROPS = ("tag", "D:displayname", "ICAL:calendar-color", "C:supported-calendar-component-set")

_VALUE_OK = re.compile(r"^[A-Za-z0-9:;=,+\-/ .]*$")
_PARAM_KEEP = ("TZID", "VALUE", "RANGE")
_BUSY_PROPS = ("DTSTAMP", "DTSTART", "DTEND", "DURATION", "RRULE", "RDATE", "EXDATE", "RECURRENCE-ID")
_TZ_PROPS = ("TZID", "TZOFFSETFROM", "TZOFFSETTO", "TZNAME", "DTSTART", "RRULE", "RDATE", "EXDATE")


class Bad(ValueError):
    """An item that cannot be read as a calendar object: it is left out of the copy."""


def private_class(value: str) -> bool:
    """Whether a CLASS value makes an event private: anything but PUBLIC (or none)."""
    return str(value or "").strip().upper() not in ("", "PUBLIC")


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
    return any(private_class(ln.value) for ln in comp.lines if ln.name == "CLASS")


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


def busy_event(ev: Comp, key: bytes) -> Optional[List[str]]:
    """The title-less copy of one private VEVENT, or None when its times cannot be copied safely."""
    out = ["BEGIN:VEVENT", f"UID:{keyed(key, 'uid:' + (first(ev, 'UID').value.strip() if first(ev, 'UID') else ''))[:32]}{UID_SUFFIX}"]
    start = None
    for name in _BUSY_PROPS:
        for ln in (x for x in ev.lines if x.name == name):
            if not _VALUE_OK.match(ln.value) or len(ln.value) > 400:
                continue
            params = [(k, v) for k, v in ln.params if k in _PARAM_KEEP and v is not None and _VALUE_OK.match(v)]
            out.append(Line(name, params, ln.value.strip()).text())
            if name == "DTSTART":
                start = ln
    if start is None:
        return None
    out.append(f"SUMMARY:{BUSY}")
    tr = first(ev, "TRANSP")
    if tr and tr.value.strip().upper() in ("OPAQUE", "TRANSPARENT"):
        out.append(f"TRANSP:{tr.value.strip().upper()}")
    st = first(ev, "STATUS")
    if st and st.value.strip().upper() == "CANCELLED":
        out.append("STATUS:CANCELLED")
    return out + ["END:VEVENT"]


def clean_timezone(tz: Comp) -> List[str]:
    out = ["BEGIN:VTIMEZONE"] + [ln.text() for ln in tz.lines if ln.name == "TZID"]
    for sub in tz.children:
        if sub.name in ("STANDARD", "DAYLIGHT"):
            out.append(f"BEGIN:{sub.name}")
            out += [ln.text() for ln in sub.lines if ln.name in _TZ_PROPS and _VALUE_OK.match(ln.value)]
            out.append(f"END:{sub.name}")
    return out + ["END:VTIMEZONE"]


def strip_item(data: bytes, key: bytes) -> Optional[bytes]:
    """The copy of one calendar object for the household's other people: the bytes unchanged when no event in it is
    private; else the private events stripped to busy blocks (and private tasks left out). None: leave it out (it
    cannot be read, or nothing of it may be shown)."""
    try:
        cal = parse(data.decode("utf-8", "replace"))
    except Bad:
        return None
    events = [c for c in cal.children if c.name == "VEVENT"]
    series_private = {}
    for ev in events:
        uid = first(ev, "UID")
        k = uid.value.strip() if uid else ""
        if not first(ev, "RECURRENCE-ID") and is_private(ev):
            series_private[k] = True
    hidden = lambda ev: is_private(ev) or series_private.get((first(ev, "UID").value.strip() if first(ev, "UID") else ""), False)
    others = [c for c in cal.children if c.name not in ("VEVENT", "VTIMEZONE")]
    if not any(hidden(e) for e in events) and not any(is_private(c) for c in others):
        return data
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Logos//busy view//EN"]
    for c in cal.children:
        if c.name == "VTIMEZONE":
            out += clean_timezone(c)
        elif c.name == "VEVENT":
            lines = busy_event(c, key) if hidden(c) else _raw_lines(c)
            if lines:
                out += lines
        elif not is_private(c):
            out += _raw_lines(c)
    out.append("END:VCALENDAR")
    if not any(ln.startswith("BEGIN:VEVENT") or ln.startswith("BEGIN:VTODO") or ln.startswith("BEGIN:VJOURNAL") for ln in out):
        return None
    return emit(out)


def has_private(data: bytes) -> bool:
    """Whether a calendar object holds a private event (for tests and checks)."""
    try:
        cal = parse(data.decode("utf-8", "replace"))
    except Bad:
        return False
    return any(is_private(c) for c in cal.children)


# ── the copy of one person's calendar ────────────────────────────────────────────────────────────

def out_name(source: str, key: bytes, private: bool) -> str:
    return f"busy-{keyed(key, 'file:' + source)[:24]}.ics" if private else source


def load_key(path: str) -> bytes:
    with open(path, "rb") as f:
        key = f.read().strip()
    if len(key) < 32:
        raise RuntimeError("the copy's key is missing or short")
    return key


def _manifest(gen: str) -> Dict[str, list]:
    try:
        with open(os.path.join(gen, MANIFEST)) as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _remove_link(link: str) -> None:
    if os.path.islink(link):
        os.remove(link)


def _clear_old(views: str, owner: str, keep: str) -> None:
    for d in os.listdir(views):
        if d.startswith(f".gen-{owner}-") and d != keep:
            shutil.rmtree(os.path.join(views, d), ignore_errors=True)


def rebuild_owner(top: str, owner: str, key: bytes) -> bool:
    """Make ``owner``'s copy current. True when a copy is being served, False when the owner has no calendar (nothing is).
    Any failure removes the link and re-raises: nothing is better than the real calendar."""
    views = os.path.join(top, VIEWS)
    link = os.path.join(views, owner)
    src = os.path.join(top, owner, PERSONAL)
    if not os.path.isdir(src) or os.path.islink(src):
        _remove_link(link)
        if os.path.isdir(views):
            _clear_old(views, owner, "")
        return False
    os.makedirs(views, exist_ok=True)
    gen_name = f".gen-{owner}-{time.time_ns():x}"
    gen = os.path.join(views, gen_name)
    prev = os.path.realpath(link) if os.path.islink(link) else ""
    old = _manifest(prev) if prev and os.path.isdir(prev) else {}
    try:
        os.mkdir(gen)
        made: Dict[str, list] = {}
        for name in sorted(os.listdir(src)):
            if name.startswith("."):
                continue
            path = os.path.join(src, name)
            st = os.lstat(path)
            if not os.path.isfile(path) or os.path.islink(path):
                continue
            sig = [st.st_mtime_ns, st.st_size, st.st_ino]
            was = old.get(name)
            if was and was[0] == sig and (was[1] is None or os.path.exists(os.path.join(prev, was[1]))):
                if was[1] is not None:
                    try:
                        os.link(os.path.join(prev, was[1]), os.path.join(gen, was[1]))
                    except OSError:
                        shutil.copyfile(os.path.join(prev, was[1]), os.path.join(gen, was[1]))
                made[name] = was
                continue
            with open(path, "rb") as f:
                data = f.read()
            copy = strip_item(data, key)
            if copy is None:
                made[name] = [sig, None]
                continue
            target = out_name(name, key, copy is not data)
            with open(os.path.join(gen, target), "wb") as f:
                f.write(copy)
            made[name] = [sig, target]
        props = {}
        try:
            with open(os.path.join(src, ".Radicale.props")) as f:
                raw = json.load(f)
            props = {k: v for k, v in raw.items() if k in KEEP_PROPS} if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            pass
        props.setdefault("tag", "VCALENDAR")
        with open(os.path.join(gen, ".Radicale.props"), "w") as f:
            json.dump(props, f, ensure_ascii=False)
        with open(os.path.join(gen, MANIFEST), "w") as f:
            json.dump(made, f)
        tmp = os.path.join(views, f".lnk-{owner}-{time.time_ns():x}")
        os.symlink(gen_name, tmp)
        os.replace(tmp, link)                      # one step: the old copy, then the new one
    except BaseException:
        shutil.rmtree(gen, ignore_errors=True)
        try:
            _remove_link(link)
        finally:
            _clear_old(views, owner, "")
        raise
    _clear_old(views, owner, gen_name)
    return True


def owners_of(top: str) -> List[str]:
    return sorted(d for d in os.listdir(top) if d != VIEWS and not d.startswith(".")
                  and os.path.isdir(os.path.join(top, d, PERSONAL)) and not os.path.islink(os.path.join(top, d)))


def rebuild_all(top: str, key: bytes) -> Dict[str, bool]:
    """Every owner's copy; one that fails is left unserved and the others go on. Copies of owners that are gone are removed."""
    done: Dict[str, bool] = {}
    owners = owners_of(top)
    for owner in owners:
        try:
            done[owner] = rebuild_owner(top, owner, key)
        except Exception as err:                   # fail closed for this one; say so; go on
            print(f"busyview: {owner}: {type(err).__name__}", file=sys.stderr)
            done[owner] = False
    views = os.path.join(top, VIEWS)
    if os.path.isdir(views):
        for d in os.listdir(views):
            who = d[len(".gen-"):].rsplit("-", 1)[0] if d.startswith(".gen-") else d
            if not d.startswith(".lnk-") and who not in owners:
                p = os.path.join(views, d)
                if os.path.islink(p):
                    os.remove(p)
                else:
                    shutil.rmtree(p, ignore_errors=True)
    return done


def owner_in(top: str, path: str) -> Optional[str]:
    """Whose personal calendar a storage path is in: the owner; "" for the root (everyone); None for anything else."""
    path = os.path.normpath(path) if path else ""
    base = os.path.normpath(top)
    if not path or path == base:
        return ""
    if not path.startswith(base + os.sep):
        return None
    parts = path[len(base) + 1:].split(os.sep)
    if len(parts) > 1 and parts[1] != PERSONAL:
        return None
    return parts[0] if parts[0] and parts[0] != VIEWS else None


def main(argv: List[str]) -> int:
    """``busyview.py --root <collection-root> --key <file> [--path P] [--to=P]``: the storage hook. Exit 1 on failure,
    having removed the copies it could not make current."""
    args = {}
    for a in argv:
        if a.startswith("--") and "=" in a:
            k, _, v = a[2:].partition("=")
            args[k] = v
    it = iter(argv)
    for a in it:
        if a.startswith("--") and "=" not in a:
            args[a[2:]] = next(it, "")
    top = args.get("root", "")
    if not top or not os.path.isdir(top):
        return 1
    touched = [owner_in(top, args.get(k, "")) for k in ("path", "to") if k in args and (k == "path" or args.get(k))]
    wanted = {o for o in touched if o is not None}
    try:
        key = load_key(args.get("key", ""))
        if "" in wanted or not touched:
            ok = all(v or not os.path.isdir(os.path.join(top, o, PERSONAL)) for o, v in rebuild_all(top, key).items())
            return 0 if ok else 1
        for owner in sorted(wanted):
            rebuild_owner(top, owner, key)
        return 0
    except Exception as err:
        print(f"busyview: {type(err).__name__}: {err}", file=sys.stderr)
        views = os.path.join(top, VIEWS)
        if os.path.isdir(views):
            for d in os.listdir(views):
                _remove_link(os.path.join(views, d))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
