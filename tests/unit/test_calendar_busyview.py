"""The copy of a person's calendar that the household's other people's phones read (gateway/calendar_busyview.py):
a private event is only a title-less "Busy" block there; the copy is rebuilt after every change, whole and in one step,
and a failed rebuild leaves nothing to read, never the real calendar."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("logos_busyview_test", REPO / "gateway" / "calendar_busyview.py")
bv = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = bv
spec.loader.exec_module(bv)

KEY = b"k" * 32
SECRETS = ("Surprise", "Hillside", "hide the cake", "secret@example.invalid", "mailto:", "attach.example", "X-SECRET", "Bela", "SECRETCAT", "uid-private")


def ics(*events, extra="", tz=""):
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Phone//EN", "X-WR-CALNAME:Secret calendar", extra, tz, *events, "END:VCALENDAR", ""]).replace("\r\n\r\n", "\r\n")


def event(uid="uid-private", cls="CLASS:PRIVATE", start="DTSTART:20261110T100000Z", end="DTEND:20261110T110000Z", more=()):
    return "\r\n".join(["BEGIN:VEVENT", f"UID:{uid}", "DTSTAMP:20261101T000000Z", start, end, "SUMMARY:Surprise party for Bela",
                        "LOCATION:Hillside Hall", "DESCRIPTION:hide the cake",
                        "ATTENDEE;CN=Sam:mailto:secret@example.invalid", "ORGANIZER:mailto:secret@example.invalid", "URL:https://attach.example/x",
                        "ATTACH:https://attach.example/file", "CATEGORIES:SECRETCAT", "X-SECRET:one", "SEQUENCE:3", *([cls] if cls else []), *more,
                        "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-PT15M", "DESCRIPTION:Surprise alarm", "END:VALARM", "END:VEVENT"])


def strip(text, key=KEY):
    out = bv.strip_item(text.encode("utf-8") if isinstance(text, str) else text, key)
    return out


def lines(data):
    return data.decode().split("\r\n")


def assert_clean(data):
    text = data.decode()
    for s in SECRETS:
        assert s not in text, s
    for p in ("LOCATION", "DESCRIPTION", "ATTENDEE", "ORGANIZER", "URL:", "ATTACH", "CATEGORIES", "X-", "VALARM", "SEQUENCE", "CLASS"):
        assert p not in text, p


# ── stripping ────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_private_event_keeps_only_its_times_and_says_busy():
    out = strip(ics(event()))
    assert_clean(out)
    got = lines(out)
    assert "SUMMARY:Busy" in got and "DTSTART:20261110T100000Z" in got and "DTEND:20261110T110000Z" in got
    assert got[0] == "BEGIN:VCALENDAR" and got.count("BEGIN:VEVENT") == 1
    uid = next(l for l in got if l.startswith("UID:"))
    assert uid.endswith("@busy.invalid") and "private" not in uid.lower()
    assert strip(ics(event()))  == out                                                     # stable
    assert strip(ics(event()), b"z" * 32) != out                                           # keyed
    vobject = pytest.importorskip("vobject")
    ev = vobject.readOne(out.decode()).vevent
    assert ev.summary.value == "Busy"


@pytest.mark.parametrize("cls", ["CLASS:PRIVATE", "CLASS:CONFIDENTIAL", "class:private", "Class:Confidential", "CLASS;X-A=b:PRIVATE", "CLASS:X-TOP-SECRET", "CLASS: private "])
def test_every_way_of_saying_private_is_private(cls):
    out = strip(ics(event(cls=cls)))
    assert_clean(out)


@pytest.mark.parametrize("cls", ["", "CLASS:PUBLIC", "class:public", "CLASS:"])
def test_a_public_event_is_copied_as_it_is_alarms_and_all(cls):
    raw = ics(event(cls=cls)).encode()
    assert strip(raw) is raw or strip(raw) == raw


def test_folded_lines_cannot_hide_the_class_or_leave_text_behind():
    folded = event().replace("CLASS:PRIVATE", "CLA\r\n SS:PRI\r\n\tVATE").replace("SUMMARY:Surprise party for Bela", "SUMMARY:Surprise party\r\n  for Bela")
    out = strip(ics(folded))
    assert_clean(out)
    assert b"SUMMARY:Busy" in out
    assert all(len(l.encode()) <= 75 for l in lines(out))


def test_each_event_in_a_file_is_judged_alone_and_a_timezone_is_kept_clean():
    tz = ("BEGIN:VTIMEZONE\r\nTZID:Europe/London\r\nX-SECRET:zone\r\nBEGIN:STANDARD\r\nDTSTART:19701025T020000\r\nTZOFFSETFROM:+0100\r\n"
          "TZOFFSETTO:+0000\r\nTZNAME:GMT\r\nCOMMENT:secret note\r\nRRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU\r\nEND:STANDARD\r\nEND:VTIMEZONE")
    pub = event(uid="uid-public", cls="", start="DTSTART;TZID=Europe/London:20261111T090000", end="DTEND;TZID=Europe/London:20261111T100000").replace("Surprise party for Bela", "Dentist")
    priv = event(start="DTSTART;TZID=Europe/London:20261110T100000", end="DTEND;TZID=Europe/London:20261110T110000")
    out = strip(ics(pub, priv, tz=tz)).decode()
    assert "Dentist" in out and "Surprise party" not in out                              # the public one is as it was
    assert "TZID:Europe/London" in out and "TZOFFSETTO:+0000" in out and "RRULE:FREQ=YEARLY" in out
    assert "secret note" not in out and "X-SECRET:zone" not in out.split("BEGIN:VEVENT")[0]
    assert "DTSTART;TZID=Europe/London:20261110T100000" in out
    assert out.count("SUMMARY:Busy") == 1 and out.count("BEGIN:VEVENT") == 2


def test_an_all_day_event_stays_all_day_and_transparency_and_cancellation_are_kept():
    out = strip(ics(event(start="DTSTART;VALUE=DATE:20261110", end="DTEND;VALUE=DATE:20261111", more=("TRANSP:TRANSPARENT", "STATUS:CANCELLED")))).decode()
    assert "DTSTART;VALUE=DATE:20261110" in out and "DTEND;VALUE=DATE:20261111" in out
    assert "TRANSP:TRANSPARENT" in out and "STATUS:CANCELLED" in out
    out = strip(ics(event(more=("STATUS:TENTATIVE",)))).decode()
    assert "STATUS" not in out and "TRANSP" not in out


def test_repeats_and_their_changes():
    series = event(more=("RRULE:FREQ=WEEKLY;COUNT=4;BYDAY=TU", "EXDATE:20261117T100000Z", "RDATE:20261121T100000Z", "DURATION:PT1H")).replace("DTEND:20261110T110000Z\r\n", "")
    out = strip(ics(series)).decode()
    for want in ("RRULE:FREQ=WEEKLY;COUNT=4;BYDAY=TU", "EXDATE:20261117T100000Z", "RDATE:20261121T100000Z", "DURATION:PT1H"):
        assert want in out
    # a private change to one date of a public series: only that one is stripped
    master = event(uid="s1", cls="", more=("RRULE:FREQ=WEEKLY;COUNT=3",)).replace("Surprise party for Bela", "Choir")
    over = event(uid="s1", cls="CLASS:PRIVATE", more=("RECURRENCE-ID;RANGE=THISANDFUTURE:20261117T100000Z",))
    out = strip(ics(master, over)).decode()
    assert "SUMMARY:Choir" in out and out.count("SUMMARY:Busy") == 1 and "Surprise party" not in out
    assert "RECURRENCE-ID;RANGE=THISANDFUTURE:20261117T100000Z" in out
    # a private series: its changes are stripped too, whatever they say
    master = event(uid="s2", cls="CLASS:PRIVATE", more=("RRULE:FREQ=WEEKLY;COUNT=3",))
    over = event(uid="s2", cls="CLASS:PUBLIC", more=("RECURRENCE-ID:20261117T100000Z",)).replace("Bela", "Bela2")
    over2 = event(uid="s2", cls="", more=("RECURRENCE-ID:20261124T100000Z",))
    out = strip(ics(master, over, over2)).decode()
    assert out.count("SUMMARY:Busy") == 3 and "Surprise" not in out and "Bela" not in out
    uids = {l for l in out.split("\r\n") if l.startswith("UID:")}
    assert len(uids) == 1 and "s2" not in uids.pop()


def test_what_a_calendar_app_reads_back_expands_the_same(tmp_path):
    pytest.importorskip("vobject")
    from gateway import calendar_service as cs
    import datetime as dt
    series = event(more=("RRULE:FREQ=WEEKLY;COUNT=4",))
    a, b = dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc), dt.datetime(2026, 12, 31, tzinfo=dt.timezone.utc)
    real = [(e["start"], e["end"]) for e in cs.instances(ics(series), a, b)]
    copy = cs.instances(strip(ics(series)).decode(), a, b)
    assert [(e["start"], e["end"]) for e in copy] == real and len(real) == 4
    assert {e["title"] for e in copy} == {"Busy"} and not any(e["location"] or e["notes"] for e in copy)


def test_odd_and_hostile_files():
    assert strip(b"") is None and strip(b"hello") is None and strip(b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nEND:VCALENDAR\r\n") is None
    assert strip(ics("BEGIN:VEVENT\r\nCLASS:PRIVATE\r\nSUMMARY:x\r\nEND:VEVENT")) is None            # private and no start: nothing safe to copy
    assert strip(b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\nBEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n") is None
    # not UTF-8 text: a public one is copied byte for byte, a private one is stripped
    raw = ics(event(cls="")).encode("utf-8").replace(b"Surprise", b"Surpr\xe9se")
    assert strip(raw) == raw
    out = strip(ics(event()).encode().replace(b"Surprise", b"Surpr\xe9se").replace(b"Hillside", b"Hill\xffside"))
    assert b"Surpr" not in out and b"Hill" not in out and b"SUMMARY:Busy" in out
    # junk in a time property is dropped, and an event with no usable start is not copied at all
    junk = event(start="DTSTART:20261110T100000Z\r\nX-A:1", more=("DTEND:2026\x00", "RRULE:FREQ=WEEKLY;X=<script>"))
    out = strip(ics(junk)).decode()
    assert "script" not in out and "\x00" not in out
    # a title that tries to end the event and write another stays inside one line of the original, and is not copied
    evil = event().replace("Surprise party for Bela", "x\\nEND:VEVENT\\nBEGIN:VEVENT\\nSUMMARY:y")
    out = strip(ics(evil)).decode()
    assert out.count("BEGIN:VEVENT") == 1 and "SUMMARY:y" not in out and "x\\n" not in out


def test_a_private_task_never_reaches_the_copy():
    task = "BEGIN:VTODO\r\nUID:t\r\nSUMMARY:Secret task\r\nCLASS:PRIVATE\r\nEND:VTODO"
    assert strip(ics(task)) is None
    out = strip(ics(event(uid="a", cls="").replace("Surprise party for Bela", "Choir"), task)).decode()
    assert "Secret task" not in out and "Choir" in out


# ── the copy of a calendar ───────────────────────────────────────────────────────────────────────────────────

def make_top(tmp_path, owners=("gary", "bela")):
    top = tmp_path / "collection-root"
    for o in owners:
        (top / o / "personal").mkdir(parents=True)
        (top / o / "personal" / ".Radicale.props").write_text(json.dumps(
            {"tag": "VCALENDAR", "D:displayname": o.title(), "ICAL:calendar-color": "#123456", "C:calendar-description": "secret description",
             "C:calendar-timezone": "BEGIN:VTIMEZONE", "C:supported-calendar-component-set": "VEVENT"}))
    (tmp_path / "key").write_bytes(KEY.hex().encode() + b"\n")
    return top


def put(top, owner, name, text):
    p = top / owner / "personal" / name
    p.write_text(text) if isinstance(text, str) else p.write_bytes(text)
    return p


def served(top, owner):
    link = top / "busyviews" / owner
    return {p.name: p.read_bytes() for p in link.iterdir() if not p.name.startswith(".")} if link.is_symlink() or link.exists() else None


def test_a_copy_has_the_public_events_as_they_are_and_the_private_ones_stripped(tmp_path):
    top = make_top(tmp_path)
    put(top, "gary", "pub.ics", ics(event(uid="pub", cls="").replace("Surprise party for Bela", "Dentist")))
    put(top, "gary", "priv.ics", ics(event()))
    put(top, "gary", "junk.ics", "not a calendar")
    put(top, "gary", "noext", ics(event(uid="x", cls="").replace("Surprise party for Bela", "Choir")))
    assert bv.rebuild_owner(str(top), "gary", KEY)
    got = served(top, "gary")
    assert set(got) == {"pub.ics", "noext"} | {n for n in got if n.startswith("busy-")} and len(got) == 3
    assert got["pub.ics"] == (top / "gary" / "personal" / "pub.ics").read_bytes()
    private = next(v for k, v in got.items() if k.startswith("busy-"))
    assert_clean(private)
    assert not any("priv" in k or "uid-private" in k for k in got)                            # the file name says nothing
    link = top / "busyviews" / "gary"
    assert link.is_symlink() and (top / "busyviews" / os.readlink(link)).is_dir()
    props = json.loads((link / ".Radicale.props").read_text())
    assert props == {"tag": "VCALENDAR", "D:displayname": "Gary", "ICAL:calendar-color": "#123456", "C:supported-calendar-component-set": "VEVENT"}
    assert (top / "gary" / "personal" / "priv.ics").read_text().count("Surprise")           # the real one is untouched


def test_a_rebuild_reads_only_what_changed_and_leaves_one_generation(tmp_path, monkeypatch):
    top = make_top(tmp_path)
    for i in range(20):
        put(top, "gary", f"e{i}.ics", ics(event(uid=f"u{i}", cls="CLASS:PRIVATE" if i % 2 else "")))
    bv.rebuild_owner(str(top), "gary", KEY)
    seen = []
    real = bv.strip_item
    monkeypatch.setattr(bv, "strip_item", lambda data, key: (seen.append(1), real(data, key))[1])
    bv.rebuild_owner(str(top), "gary", KEY)
    assert seen == []                                                                       # nothing changed: nothing parsed
    put(top, "gary", "e3.ics", ics(event(uid="u3", cls="", start="DTSTART:20261112T100000Z", end="DTEND:20261112T110000Z")))
    (top / "gary" / "personal" / "e4.ics").unlink()
    bv.rebuild_owner(str(top), "gary", KEY)
    assert seen == [1]
    got = served(top, "gary")
    assert len(got) == 19 and b"20261112T100000Z" in got["e3.ics"] and "e4.ics" not in got
    assert len([d for d in (top / "busyviews").iterdir() if d.name.startswith(".gen-gary-")]) == 1


def test_a_failed_rebuild_serves_nothing_never_the_real_calendar(tmp_path, monkeypatch):
    top = make_top(tmp_path)
    put(top, "gary", "priv.ics", ics(event()))
    bv.rebuild_owner(str(top), "gary", KEY)
    assert served(top, "gary")
    put(top, "gary", "priv2.ics", ics(event(uid="b")))
    monkeypatch.setattr(bv, "strip_item", lambda data, key: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        bv.rebuild_owner(str(top), "gary", KEY)
    assert not (top / "busyviews" / "gary").exists() and not (top / "busyviews" / "gary").is_symlink()
    assert not [d for d in (top / "busyviews").iterdir() if d.name.startswith(".gen-gary-")]   # no half-written copy either


def test_the_link_is_moved_over_in_one_step(tmp_path, monkeypatch):
    top = make_top(tmp_path)
    put(top, "gary", "a.ics", ics(event(cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    first = os.readlink(top / "busyviews" / "gary")
    seen = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (seen.append((os.path.basename(a), os.readlink(top / "busyviews" / "gary"))), real(a, b))[1])
    put(top, "gary", "b.ics", ics(event(uid="b", cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    assert seen and seen[-1][1] == first                                                   # until the swap, the old copy was served whole
    assert set(served(top, "gary")) == {"a.ics", "b.ics"}


def test_rebuilding_twice_changes_nothing(tmp_path):
    top = make_top(tmp_path)
    put(top, "gary", "priv.ics", ics(event()))
    put(top, "gary", "pub.ics", ics(event(uid="p", cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    a = served(top, "gary")
    bv.rebuild_owner(str(top), "gary", KEY)
    assert served(top, "gary") == a


def test_a_person_with_no_calendar_has_no_copy_and_a_leaver_loses_theirs(tmp_path):
    top = make_top(tmp_path)
    assert bv.rebuild_all(str(top), KEY) == {"bela": True, "gary": True}
    import shutil
    shutil.rmtree(top / "bela")
    assert bv.rebuild_all(str(top), KEY) == {"gary": True}
    assert sorted(d.name for d in (top / "busyviews").iterdir()) == sorted(["gary", os.readlink(top / "busyviews" / "gary")])


# ── the storage hook ─────────────────────────────────────────────────────────────────────────────────────────

def hook(top, tmp_path, *args):
    return bv.main(["--root", str(top), "--key", str(tmp_path / "key"), *args])


def test_the_hook_brings_the_copy_up_to_date_after_a_change_and_ignores_other_calendars(tmp_path):
    top = make_top(tmp_path)
    (top / "household" / "calendar").mkdir(parents=True)
    assert hook(top, tmp_path, "--path", str(top), "--to=") == 0                           # the root: everyone
    assert served(top, "gary") == {} and served(top, "bela") == {}
    put(top, "gary", "priv.ics", ics(event()))
    assert hook(top, tmp_path, "--path", str(top / "gary" / "personal" / "priv.ics"), "--to=") == 0
    assert len(served(top, "gary")) == 1 and served(top, "bela") == {}
    put(top, "bela", "x.ics", ics(event(uid="x", cls="")))
    put(top, "gary", "late.ics", ics(event(uid="l")))
    assert hook(top, tmp_path, "--path", str(top / "household" / "calendar" / "a.ics"), "--to=") == 0   # not a person's own: nothing to do
    assert len(served(top, "gary")) == 1 and served(top, "bela") == {}
    assert hook(top, tmp_path, "--path", str(top / "bela" / "personal" / "x.ics"), f"--to={top}/gary/personal/late.ics") == 0   # a move: both
    assert len(served(top, "gary")) == 2 and len(served(top, "bela")) == 1


def test_a_hook_that_cannot_work_leaves_the_others_nothing_to_read(tmp_path):
    top = make_top(tmp_path)
    put(top, "gary", "priv.ics", ics(event()))
    hook(top, tmp_path, "--path", str(top))
    assert served(top, "gary")
    (tmp_path / "key").write_text("short")
    assert hook(top, tmp_path, "--path", str(top / "gary" / "personal" / "priv.ics"), "--to=") == 1
    assert not (top / "busyviews" / "gary").exists() and not (top / "busyviews" / "bela").exists()
    (tmp_path / "key").write_bytes(KEY.hex().encode())
    assert hook(top, tmp_path, "--path", str(top)) == 0 and served(top, "gary")


def test_the_hook_as_the_server_runs_it(tmp_path):
    """The command Radicale runs, with its own placeholders filled in, through a shell."""
    from tests.unit.test_calendar_host import ch
    top = make_top(tmp_path)
    put(top, "gary", "priv.ics", ics(event()))
    cmd = ch.BUSYVIEW % {"path": f"'{top}/gary/personal/priv.ics'", "to_path": ""}
    cmd = cmd.replace(ch.PYTHON, sys.executable).replace(f"{ch.ROOT}/collections/collection-root", str(top)) \
        .replace(f"{ch.ROOT}/etc/busyview.py", str(REPO / "gateway" / "calendar_busyview.py")).replace(f"{ch.ROOT}/etc/busyview.key", str(tmp_path / "key"))
    assert subprocess.run(cmd + "true", shell=True).returncode == 0
    assert len(served(top, "gary")) == 1
    bad = cmd.replace(str(tmp_path / "key"), str(tmp_path / "nokey"))
    put(top, "gary", "other.ics", ics(event(uid="o")))
    assert subprocess.run(bad + "true", shell=True).returncode == 0
    assert not (top / "busyviews" / "gary").exists()                                       # the shell's fallback took the links away


def test_a_calendar_of_thousands_rebuilds_fast(tmp_path):
    top = make_top(tmp_path, owners=("gary",))
    for i in range(3000):
        put(top, "gary", f"e{i}.ics", ics(event(uid=f"u{i}", cls="CLASS:PRIVATE" if i % 5 == 0 else "")))
    t0 = time.time()
    bv.rebuild_owner(str(top), "gary", KEY)
    first = time.time() - t0
    put(top, "gary", "e7.ics", ics(event(uid="u7", cls="CLASS:PRIVATE")))
    t0 = time.time()
    bv.rebuild_owner(str(top), "gary", KEY)
    again = time.time() - t0
    print(f"busyview: 3000 events, first {first:.2f}s, one changed {again:.2f}s")
    assert again < 2.0 and first < 30
    assert len(served(top, "gary")) == 3000
