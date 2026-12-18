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
SECRETS = ("Surprise", "Example Clinic", "hide the cake", "secret@example.invalid", "mailto:", "attach.example", "X-SECRET", "Bela", "SECRETCAT", "uid-private")


def ics(*events, extra="", tz=""):
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Phone//EN", "X-WR-CALNAME:Secret calendar", extra, tz, *events, "END:VCALENDAR", ""]).replace("\r\n\r\n", "\r\n")


def event(uid="uid-private", cls="CLASS:PRIVATE", start="DTSTART:20261110T100000Z", end="DTEND:20261110T110000Z", more=()):
    return "\r\n".join(["BEGIN:VEVENT", f"UID:{uid}", "DTSTAMP:20261101T000000Z", start, end, "SUMMARY:Surprise party for Bela",
                        "LOCATION:Example Clinic", "DESCRIPTION:hide the cake",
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


@pytest.mark.parametrize("cls", ["CLASS:PRIVATE", "CLASS:CONFIDENTIAL", "class:private", "Class:Confidential", "CLASS;X-A=b:PRIVATE", "CLASS:X-TOP-SECRET", "CLASS: private ", "CLASS:"])
def test_every_way_of_saying_private_is_private(cls):
    out = strip(ics(event(cls=cls)))
    assert_clean(out)


@pytest.mark.parametrize("cls", ["", "CLASS:PUBLIC", "class:public", "CLASS;X-A=b:PUBLIC"])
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


def test_a_private_block_is_only_busy_time_all_day_free_and_cancelled_ones_are_not_copied():
    # Logos shows no block for an all-day or free event, so a phone does not either
    assert strip(ics(event(start="DTSTART;VALUE=DATE:20261110", end="DTEND;VALUE=DATE:20261111"))) is None
    assert strip(ics(event(more=("TRANSP:TRANSPARENT",)))) is None
    assert strip(ics(event(more=("STATUS:CANCELLED",)))) is None
    out = strip(ics(event(more=("TRANSP:OPAQUE", "STATUS:TENTATIVE", "SEQUENCE:9", "LAST-MODIFIED:20261105T000000Z", "CREATED:20261101T000000Z")))).decode()
    for gone in ("STATUS", "TRANSP", "SEQUENCE", "LAST-MODIFIED", "CREATED"):
        assert gone not in out
    assert "DTSTAMP:19700101T000000Z" in out and "20261101T000000Z" not in out


def test_an_edit_of_the_title_changes_nothing_in_the_busy_file():
    a = strip(ics(event()))
    b = strip(ics(event(more=("SEQUENCE:4", "LAST-MODIFIED:20270101T000000Z")).replace("Surprise party for Bela", "Another title").replace("DTSTAMP:20261101", "DTSTAMP:20270101")))
    assert a == b


def test_the_owner_is_in_the_hash_so_two_people_with_one_uid_differ():
    assert strip_for("gary") != strip_for("bela") and strip_for("gary") == strip_for("gary")


def strip_for(owner):
    return bv.strip_item(ics(event()).encode(), KEY, owner)


def test_a_class_anywhere_in_the_event_makes_it_private():
    nested = event(cls="").replace("BEGIN:VALARM", "BEGIN:VALARM\r\nCLASS:PRIVATE")
    assert b"SUMMARY:Busy" in strip(ics(nested))
    twice = event(cls="CLASS:PUBLIC", more=("CLASS:CONFIDENTIAL",))
    out = strip(ics(twice))
    assert b"SUMMARY:Busy" in out and b"Surprise" not in out
    with_params = event(cls="CLASS;X-A=\"b:c\":PRIVATE")
    assert b"Surprise" not in strip(ics(with_params))
    assert b"Secret task" not in (strip(ics("BEGIN:VTODO\r\nUID:t\r\nSUMMARY:Secret task\r\nBEGIN:VALARM\r\nCLASS:PRIVATE\r\nEND:VALARM\r\nEND:VTODO", event(uid="p", cls=""))) or b"")


def test_values_are_checked_by_their_own_grammar_not_by_their_characters():
    out = strip(ics(event(start="DTSTART:20261110T100000Z", more=("RRULE:FREQ=WEEKLY;BYDAY=MO,TU;COUNT=3", "EXDATE:20261117T100000Z,20261124T100000Z")))).decode()
    assert "RRULE:FREQ=WEEKLY;BYDAY=MO,TU;COUNT=3" in out and "EXDATE:20261117T100000Z,20261124T100000Z" in out
    for bad in ("RRULE:FREQ=WEEKLY;BYDAY=Surprise", "RRULE:FREQ=WEEKLY;X-NOTE=hide the cake", "RRULE:COUNT=3", "RRULE:FREQ=WEEKLY;COUNT=3;COUNT=4",
                "RRULE:FREQ=Example Clinic;COUNT=3", "RRULE:FREQ=WEEKLY;UNTIL=Surprise"):
        out = strip(ics(event(more=(bad,)))).decode()
        assert "RRULE" not in out and "Surprise" not in out and "Example Clinic" not in out and "cake" not in out, bad
    for bad in ("EXDATE:Surprise,party", "EXDATE:20261117T100000Z,hide", "RDATE:2026-11-17", "DURATION:Example Clinic", "DURATION:PT"):
        out = strip(ics(event(end="X-NONE:1", more=(bad,)))).decode()
        assert bad.split(":")[0] not in out.replace("DTSTART", "") or "Example Clinic" not in out
        assert "Surprise" not in out and "Example Clinic" not in out and "hide" not in out
    out = strip(ics(event(more=("RDATE;VALUE=PERIOD:20261201T100000Z/PT1H", "DURATION:PT2H")))).decode()
    assert "RDATE;VALUE=PERIOD:20261201T100000Z/PT1H" in out


ZONE = ("BEGIN:VTIMEZONE\r\nTZID:{tzid}\r\nX-LIC-LOCATION:Somewhere\r\nBEGIN:DAYLIGHT\r\nTZNAME:Secret Summer\r\nCOMMENT:hide the cake\r\nDTSTART:19700329T020000\r\n"
        "TZOFFSETFROM:-0500\r\nTZOFFSETTO:-0400\r\nRRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU\r\nEND:DAYLIGHT\r\nBEGIN:STANDARD\r\nDTSTART:19701101T020000\r\n"
        "TZOFFSETFROM:-0400\r\nTZOFFSETTO:-0500\r\nRRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU\r\nEND:STANDARD\r\nEND:VTIMEZONE")


@pytest.mark.parametrize("tzid", ["America/New_York", "Etc/GMT+5", "America/Argentina/Buenos_Aires", "W. Europe Standard Time", "Customized Time Zone 1", "Surprise party for Bela"])
def test_a_time_zone_keeps_its_rule_and_never_a_word_of_free_text(tzid):
    quoted = f'"{tzid}"' if " " in tzid else tzid
    ev = event(start=f"DTSTART;TZID={quoted}:20261110T100000", end=f"DTEND;TZID={quoted}:20261110T110000", more=("RRULE:FREQ=WEEKLY;COUNT=40",))
    out = strip(ics(ev, tz=ZONE.format(tzid=tzid))).decode()
    assert "Secret Summer" not in out and "hide the cake" not in out and "X-LIC" not in out and "Somewhere" not in out
    assert "Surprise" not in out
    assert out.count("BEGIN:VTIMEZONE") == 1 and "TZOFFSETTO:-0400" in out and "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU" in out
    zone = next(l for l in out.split("\r\n") if l.startswith("DTSTART;TZID="))
    named = zone.split("TZID=")[1].split(":")[0]
    assert f"TZID:{named}" in out                                                      # the event and its definition agree
    if tzid.replace("/", "").replace("_", "").replace("+", "").isalnum() and " " not in tzid:
        assert named == tzid                                                           # an IANA name stays
    else:
        assert named.startswith("tz-") and tzid not in out                             # anything else gets a neutral name


def test_a_weekly_event_across_the_clock_change_stays_at_its_local_time():
    import datetime as dt
    from gateway import calendar_service as cs
    ev = event(start="DTSTART;TZID=America/New_York:20261026T090000", end="DTEND;TZID=America/New_York:20261026T100000", more=("RRULE:FREQ=WEEKLY;COUNT=8",))
    out = strip(ics(ev, tz=ZONE.format(tzid="America/New_York"))).decode()
    a, b = dt.datetime(2026, 10, 1, tzinfo=dt.timezone.utc), dt.datetime(2026, 12, 31, tzinfo=dt.timezone.utc)
    real = [e["start"] for e in cs.instances(ics(ev, tz=ZONE.format(tzid="America/New_York")), a, b)]
    copy = [e["start"] for e in cs.instances(out, a, b)]
    assert copy == real and len(real) == 8
    assert {x.hour for x in (e.astimezone(dt.timezone.utc) for e in real)} == {13, 14}   # it did cross the change
    assert all(e.astimezone().tzinfo is not None for e in copy)


def test_a_private_change_to_one_date_of_a_public_series_keeps_the_series_uid_and_one_busy_block():
    master = event(uid="series-1", cls="", more=("RRULE:FREQ=WEEKLY;COUNT=3",)).replace("Surprise party for Bela", "Choir")
    over = event(uid="series-1", cls="CLASS:PRIVATE", start="DTSTART:20261117T130000Z", end="DTEND:20261117T140000Z", more=("RECURRENCE-ID:20261117T100000Z",))
    out = strip(ics(master, over)).decode()
    assert {l for l in out.split("\r\n") if l.startswith("UID:")} == {"UID:series-1"}
    assert out.count("SUMMARY:Busy") == 1 and "Choir" in out and "Surprise party" not in out
    # a series that is private: every change is hashed alike, and none shows the real UID
    out = strip(ics(event(uid="series-2", cls="CLASS:PRIVATE", more=("RRULE:FREQ=WEEKLY;COUNT=3",)), event(uid="series-2", cls="", more=("RECURRENCE-ID:20261117T100000Z",)))).decode()
    assert len({l for l in out.split("\r\n") if l.startswith("UID:")}) == 1 and "series-2" not in out
    # an override with nothing to show (all-day) takes its date out of the public series
    over = event(uid="series-1", cls="CLASS:PRIVATE", start="DTSTART;VALUE=DATE:20261117", end="DTEND;VALUE=DATE:20261118", more=("RECURRENCE-ID:20261117T100000Z",))
    out = strip(ics(master, over)).decode()
    assert "SUMMARY:Busy" not in out and "EXDATE:20261117T100000Z" in out and "Surprise party" not in out
    assert out.index("EXDATE") < out.index("BEGIN:VALARM")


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
    out = strip(ics(event()).encode().replace(b"Surprise", b"Surpr\xe9se").replace(b"Example Clinic", b"Clin\xffic"))
    assert b"Surpr" not in out and b"Clin" not in out and b"SUMMARY:Busy" in out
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
    folder = top / "busyviews" / owner
    return {p.name: p.read_bytes() for p in folder.iterdir() if not p.name.startswith(".")} if folder.is_dir() else None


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
    assert link.is_dir() and not link.is_symlink()
    props = json.loads((link / ".Radicale.props").read_text())
    assert props == {"tag": "VCALENDAR", "D:displayname": "Gary", "ICAL:calendar-color": "#123456", "C:supported-calendar-component-set": "VEVENT"}
    assert (top / "gary" / "personal" / "priv.ics").read_text().count("Surprise")           # the real one is untouched


def test_a_rebuild_reads_only_what_changed_and_keeps_the_folder_and_its_other_files(tmp_path, monkeypatch):
    top = make_top(tmp_path)
    for i in range(20):
        put(top, "gary", f"e{i}.ics", ics(event(uid=f"u{i}", cls="CLASS:PRIVATE" if i % 2 else "")))
    bv.rebuild_owner(str(top), "gary", KEY)
    folder = top / "busyviews" / "gary"
    (folder / ".Radicale.cache").mkdir()                                                   # what the server keeps in it
    (folder / ".Radicale.cache" / "warm").write_text("x")
    inodes = {p.name: p.stat().st_ino for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")}
    seen = []
    real = bv.strip_item
    monkeypatch.setattr(bv, "strip_item", lambda data, key, owner="": (seen.append(1), real(data, key, owner))[1])
    bv.rebuild_owner(str(top), "gary", KEY)
    assert seen == []                                                                       # nothing changed: nothing parsed
    put(top, "gary", "e3.ics", ics(event(uid="u3", cls="", start="DTSTART:20261112T100000Z", end="DTEND:20261112T110000Z")))   # private -> public
    (top / "gary" / "personal" / "e4.ics").unlink()
    bv.rebuild_owner(str(top), "gary", KEY)
    assert seen == [1]
    got = served(top, "gary")
    assert len(got) == 19 and b"20261112T100000Z" in got["e3.ics"] and "e4.ics" not in got
    assert (folder / ".Radicale.cache" / "warm").exists()                                   # the server's cache of it is not thrown away
    after = {p.name: p.stat().st_ino for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")}
    assert all(after[n] == i for n, i in inodes.items() if n in after and n not in ("e3.ics",) and not n.startswith("busy-" + "x"))  # the rest untouched
    assert not [p for p in folder.iterdir() if p.name.startswith(".tmp-")]
    assert sorted(p.name for p in (top / "busyviews").iterdir()) == [".state.gary.json", "gary"]


def test_an_event_made_public_or_private_changes_its_file_name_and_leaves_no_other(tmp_path):
    top = make_top(tmp_path)
    put(top, "gary", "x.ics", ics(event(uid="x", cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    assert set(served(top, "gary")) == {"x.ics"}
    put(top, "gary", "x.ics", ics(event(uid="x", cls="CLASS:PRIVATE")))
    bv.rebuild_owner(str(top), "gary", KEY)
    only = served(top, "gary")
    assert len(only) == 1 and next(iter(only)).startswith("busy-")
    put(top, "gary", "x.ics", ics(event(uid="x", cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    assert set(served(top, "gary")) == {"x.ics"}


def test_a_failed_rebuild_serves_nothing_never_the_real_calendar(tmp_path, monkeypatch):
    top = make_top(tmp_path)
    put(top, "gary", "priv.ics", ics(event()))
    bv.rebuild_owner(str(top), "gary", KEY)
    assert served(top, "gary")
    put(top, "gary", "priv2.ics", ics(event(uid="b")))
    monkeypatch.setattr(bv, "strip_item", lambda data, key, owner="": (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        bv.rebuild_owner(str(top), "gary", KEY)
    assert not (top / "busyviews" / "gary").exists() and not (top / "busyviews" / "gary").is_symlink()
    assert not [d for d in (top / "busyviews").iterdir() if d.name.startswith(".state.gary")]   # no half-written copy either


def test_a_file_is_written_whole_or_not_at_all(tmp_path, monkeypatch):
    top = make_top(tmp_path)
    put(top, "gary", "a.ics", ics(event(cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    seen = []
    real = os.replace
    folder = top / "busyviews" / "gary"

    def spy(a, b):
        seen.append((os.path.basename(a), os.path.basename(b), sorted(p.name for p in folder.iterdir() if not p.name.startswith("."))))
        return real(a, b)
    monkeypatch.setattr(os, "replace", spy)
    put(top, "gary", "b.ics", ics(event(uid="b", cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    assert any(a.startswith(".tmp-") and b == "b.ics" and names == ["a.ics"] for a, b, names in seen)   # written aside, then renamed over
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
    assert sorted(d.name for d in (top / "busyviews").iterdir()) == [".state.gary.json", "gary"]


# ── the storage hook ─────────────────────────────────────────────────────────────────────────────────────────

def hook(top, tmp_path, *args):
    return bv.main(["--root", str(top), "--key", str(tmp_path / "key"), *args])


def test_the_hook_brings_the_copy_up_to_date_after_a_change_and_does_a_full_rebuild_for_any_other_path(tmp_path):
    top = make_top(tmp_path)
    (top / "household" / "calendar").mkdir(parents=True)
    assert hook(top, tmp_path, "--path", str(top), "--to=") == 0                           # the root: everyone
    assert served(top, "gary") == {} and served(top, "bela") == {}
    put(top, "gary", "priv.ics", ics(event()))
    assert hook(top, tmp_path, "--path", str(top / "gary" / "personal" / "priv.ics"), "--to=") == 0
    assert len(served(top, "gary")) == 1 and served(top, "bela") == {}                     # only gary's was rebuilt
    put(top, "bela", "x.ics", ics(event(uid="x", cls="")))
    put(top, "gary", "late.ics", ics(event(uid="l")))
    assert hook(top, tmp_path, "--path", str(top / "bela" / "personal" / "x.ics")) == 0   # one person: only theirs
    assert len(served(top, "gary")) == 1 and len(served(top, "bela")) == 1
    # a path that is no person's own calendar is never "nothing": everything is looked at
    assert hook(top, tmp_path, "--path", str(top / "household" / "calendar" / "a.ics"), "--to=") == 0
    assert len(served(top, "gary")) == 2
    put(top, "gary", "later.ics", ics(event(uid="m")))
    assert hook(top, tmp_path, "--path", "/somewhere/else", "--to=") == 0
    assert len(served(top, "gary")) == 3
    put(top, "gary", "last.ics", ics(event(uid="n")))
    assert hook(top, tmp_path) == 0 and len(served(top, "gary")) == 4                      # no path at all: everything
    # a move between two calendars rebuilds both
    put(top, "bela", "moved.ics", ics(event(uid="mv")))
    put(top, "gary", "late2.ics", ics(event(uid="l2")))
    assert hook(top, tmp_path, "--path", str(top / "bela" / "personal" / "moved.ics"), f"--to={top}/gary/personal/late2.ics") == 0
    assert len(served(top, "gary")) == 5 and len(served(top, "bela")) == 2


def test_a_hook_that_cannot_work_removes_only_what_it_could_not_make_current(tmp_path):
    top = make_top(tmp_path)
    put(top, "gary", "priv.ics", ics(event()))
    put(top, "bela", "priv.ics", ics(event(uid="b")))
    hook(top, tmp_path, "--path", str(top))
    assert served(top, "gary") and served(top, "bela")
    (tmp_path / "key").write_text("short")
    assert hook(top, tmp_path, "--path", str(top / "gary" / "personal" / "priv.ics"), "--to=") == bv.HANDLED
    assert not (top / "busyviews" / "gary").exists() and served(top, "bela")               # gary's is gone; bela's is still her last good copy
    (tmp_path / "key").write_bytes(KEY.hex().encode())
    assert hook(top, tmp_path, "--path", str(top)) == 0 and served(top, "gary")
    # one owner whose rebuild raises: only theirs goes, the others are made current
    put(top, "gary", "bad.ics", ics(event(uid="c")))
    put(top, "bela", "new.ics", ics(event(uid="d")))
    real = bv.strip_item
    bv.strip_item = lambda data, key, owner="": (_ for _ in ()).throw(RuntimeError("x")) if owner == "gary" else real(data, key, owner)
    try:
        assert hook(top, tmp_path, "--path", str(top)) == bv.HANDLED
    finally:
        bv.strip_item = real
    assert not (top / "busyviews" / "gary").exists() and len(served(top, "bela")) == 2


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


# ── owners with a dash in the name, the state beside the copy, two processes at once ─────────────────────────

def test_an_owner_whose_name_starts_like_another_keeps_their_own_copy(tmp_path):
    top = make_top(tmp_path, owners=("sam", "sam-b"))
    put(top, "sam", "a.ics", ics(event(uid="a")))
    put(top, "sam-b", "b.ics", ics(event(uid="b")))
    bv.rebuild_all(str(top), KEY)
    for i in range(3):                                         # each rebuild of one changes the other's copy not at all
        put(top, "sam", f"a{i}.ics", ics(event(uid=f"a{i}")))
        bv.rebuild_owner(str(top), "sam", KEY)
        assert len(served(top, "sam-b")) == 1
    assert len(served(top, "sam")) == 4
    bv.rebuild_all(str(top), KEY)
    assert sorted(d.name for d in (top / "busyviews").iterdir()) == [".state.sam-b.json", ".state.sam.json", "sam", "sam-b"]
    import shutil
    shutil.rmtree(top / "sam")                                 # a leaver: only their copy goes
    bv.rebuild_all(str(top), KEY)
    assert served(top, "sam") is None and len(served(top, "sam-b")) == 1
    assert sorted(d.name for d in (top / "busyviews").iterdir()) == [".state.sam-b.json", "sam-b"]


def test_what_a_copy_was_made_from_is_kept_beside_it_never_in_it(tmp_path):
    top = make_top(tmp_path)
    put(top, "gary", "p.ics", ics(event()))
    bv.rebuild_owner(str(top), "gary", KEY)
    folder = top / "busyviews" / "gary"
    assert sorted(p.name for p in folder.iterdir()) == [".Radicale.props"] + [n for n in sorted(os.listdir(folder)) if n.startswith("busy-")]
    state = json.loads((top / "busyviews" / ".state.gary.json").read_text())
    assert state["fingerprint"] and "items" in state and "gen" not in state


def test_a_changed_script_or_key_rebuilds_everything(tmp_path, monkeypatch):
    top = make_top(tmp_path)
    for i in range(5):
        put(top, "gary", f"e{i}.ics", ics(event(uid=f"u{i}")))
    bv.rebuild_owner(str(top), "gary", KEY)
    seen = []
    real = bv.strip_item
    monkeypatch.setattr(bv, "strip_item", lambda data, key, owner="": (seen.append(1), real(data, key, owner))[1])
    bv.rebuild_owner(str(top), "gary", KEY)
    assert seen == []                                          # as it was: nothing read
    monkeypatch.setattr(bv, "_fingerprint", lambda key: "another script")
    bv.rebuild_owner(str(top), "gary", KEY)
    assert len(seen) == 5                                      # the code changed: every item again
    seen.clear()
    monkeypatch.undo()
    monkeypatch.setattr(bv, "strip_item", lambda data, key, owner="": (seen.append(1), real(data, key, owner))[1])
    bv.rebuild_owner(str(top), "gary", KEY)
    assert len(seen) == 5                                      # and back (the fingerprint differs from the last made)
    seen.clear()
    bv.rebuild_owner(str(top), "gary", b"z" * 40)
    assert len(seen) == 5                                      # another key: every hash is new


def test_a_rebuild_with_nothing_changed_writes_nothing(tmp_path):
    top = make_top(tmp_path)
    put(top, "gary", "p.ics", ics(event()))
    bv.rebuild_owner(str(top), "gary", KEY)
    folder = top / "busyviews" / "gary"
    before = {p.name: p.stat().st_mtime_ns for p in folder.iterdir()}
    state = (top / "busyviews" / ".state.gary.json").stat().st_mtime_ns
    bv.rebuild_owner(str(top), "gary", KEY)
    assert {p.name: p.stat().st_mtime_ns for p in folder.iterdir()} == before and (top / "busyviews" / ".state.gary.json").stat().st_mtime_ns == state


WORKER = '''
import sys
sys.path.insert(0, sys.argv[1])
import calendar_busyview as bv
top, owners, rounds = sys.argv[2], sys.argv[3].split(","), int(sys.argv[4])
key = b"k" * 32
bad = 0
for i in range(rounds):
    for o in owners:
        try:
            bv.rebuild_owner(top, o, key)
        except Exception as e:
            bad += 1
            print("FAIL", o, type(e).__name__, e)
sys.exit(1 if bad else 0)
'''


def test_two_processes_rebuilding_at_once_never_break_each_others_copy(tmp_path):
    import subprocess
    top = make_top(tmp_path, owners=("gary", "bela"))
    for i in range(60):
        put(top, "gary", f"e{i}.ics", ics(event(uid=f"g{i}", cls="CLASS:PRIVATE" if i % 3 == 0 else "")))
        put(top, "bela", f"e{i}.ics", ics(event(uid=f"b{i}")))
    script = tmp_path / "worker.py"
    script.write_text(WORKER)
    procs = [subprocess.Popen([sys.executable, str(script), str(REPO / "gateway"), str(top), "gary,bela", "12"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in range(2)]
    # a third keeps changing a file, so there is always something to rebuild
    for i in range(12):
        put(top, "gary", "e1.ics", ics(event(uid="g1", start=f"DTSTART:2026111{i % 9 + 1}T100000Z", end=f"DTEND:2026111{i % 9 + 1}T110000Z", cls="")))
        time.sleep(0.02)
    outs = [p.communicate(timeout=120)[0] for p in procs]
    assert [p.returncode for p in procs] == [0, 0], outs
    assert len(served(top, "gary")) == 60 and len(served(top, "bela")) == 60
    assert sorted(d.name for d in (top / "busyviews").iterdir()) == [".state.bela.json", ".state.gary.json", "bela", "gary"]


def test_the_rebuild_waits_for_a_flock_on_the_storage_lock_file_and_the_hook_does_not(tmp_path):
    """The primitive: ``flock`` on ``<storage>/.Radicale.lock``. That the SERVER takes this same lock on this same file is
    proved against the real server (test_calendar_busyview_host.py: a real request waits while a rebuild holds it)."""
    import fcntl
    top = make_top(tmp_path)
    put(top, "gary", "p.ics", ics(event()))
    lock = open(tmp_path / ".Radicale.lock", "a+")                # the file next to collection-root, as the server's
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
    script = tmp_path / "worker.py"
    script.write_text(WORKER)
    p = subprocess.Popen([sys.executable, str(script), str(REPO / "gateway"), str(top), "gary", "1"], stdout=subprocess.PIPE, text=True)
    time.sleep(0.8)
    assert p.poll() is None and not (top / "busyviews" / "gary").exists()    # waits for it
    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    assert p.wait(timeout=30) == 0 and served(top, "gary") is not None
    # the hook is told it holds the lock already and must not wait for it
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
    assert hook(top, tmp_path, "--locked", "--path", str(top)) == 0
    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    lock.close()


def test_what_set_up_says_to_a_person_is_only_a_count(tmp_path):
    top = make_top(tmp_path)
    put(top, "gary", "a.ics", ics(event(uid="a")))
    put(top, "gary", "b.ics", ics(event(uid="b", cls="CLASS:CONFIDENTIAL")))
    put(top, "gary", "c.ics", ics(event(uid="c", cls="CLASS:X-ODD")))
    put(top, "gary", "d.ics", ics(event(uid="d", cls="")))
    assert bv.count_private(str(top)) == {"bela": (0, 0), "gary": (3, 1)}


# ── a rebuild that is stopped at any step ──────────────────────────────────────────────────────────────────

class Killed(BaseException):
    """What a SIGKILL does to the run: nothing after it runs, and no handler of the script's own (so not an Exception)."""


def kill_at(monkeypatch, index):
    """The rebuild stopped as a kill would, at its ``index``-th step; the script's own clean-up does not run."""
    count = [0]

    def step(label):
        if count[0] == index:
            count[0] += 1
            raise Killed(label)
        count[0] += 1
    monkeypatch.setattr(bv, "STEP", step)
    monkeypatch.setattr(bv, "_drop", lambda *a, **k: None)
    return count


def count_steps(top, owner):
    seen = []
    bv.STEP = lambda label: seen.append(label)
    try:
        bv.rebuild_owner(str(top), owner, KEY)
    finally:
        bv.STEP = None
    return len(seen)


def no_full_private_copy(top, owner):
    got = served(top, owner) or {}
    return not any(b"Private thing" in v for v in got.values())


def scene(tmp_path):
    top = make_top(tmp_path)
    for i in range(4):
        put(top, "gary", f"p{i}.ics", ics(event(uid=f"p{i}", cls="")))
    put(top, "gary", "gone.ics", ics(event(uid="gone", cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    # one event is ticked, one is deleted, one is changed and one is new
    put(top, "gary", "p0.ics", ics(event(uid="p0", cls="CLASS:PRIVATE").replace("Surprise party for Bela", "Private thing")))
    (top / "gary" / "personal" / "gone.ics").unlink()
    put(top, "gary", "p1.ics", ics(event(uid="p1", cls="", start="DTSTART:20261112T100000Z", end="DTEND:20261112T110000Z")))
    put(top, "gary", "new.ics", ics(event(uid="new", cls="CLASS:PRIVATE").replace("Surprise party for Bela", "Private thing")))
    later = time.time_ns() + 10_000_000_000
    for n in ("p0.ics", "p1.ics"):                       # a clock too coarse to tell two writes apart must not matter here
        os.utime(top / "gary" / "personal" / n, ns=(later, later))
    return top


def test_a_rebuild_stopped_at_any_step_leaves_no_full_copy_of_a_private_event_and_the_next_run_finishes(tmp_path, monkeypatch):
    probe = scene(tmp_path / "probe")
    steps = count_steps(probe, "gary")
    assert steps >= 8, steps
    for i in range(steps):
        top = scene(tmp_path / f"k{i}")
        kill_at(monkeypatch, i)
        with pytest.raises(Killed):
            bv.rebuild_owner(str(top), "gary", KEY)
        monkeypatch.undo()
        left = served(top, "gary") or {}
        # the full copy of what was ticked is the first thing taken away: once past that, nothing private is served in full
        if i >= 2:
            assert no_full_private_copy(top, "gary"), i
            assert "p0.ics" not in left, i
        # the next run, from any stop, gives the same as a clean one
        assert bv.rebuild_owner(str(top), "gary", KEY)
        assert no_full_private_copy(top, "gary"), i
        got = served(top, "gary")
        clean = served(probe, "gary")
        assert got.keys() == clean.keys() and all(got[k] == clean[k] for k in got), i
        assert not any(p.name.startswith(".dirty") for p in (top / "busyviews").iterdir()), i


def test_the_full_copy_of_the_event_just_ticked_is_gone_before_anything_is_written(tmp_path, monkeypatch):
    top = make_top(tmp_path)
    put(top, "gary", "x.ics", ics(event(uid="x", cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    assert b"Example Clinic" in served(top, "gary")["x.ics"]
    put(top, "gary", "x.ics", ics(event(uid="x", cls="CLASS:PRIVATE")))
    seen = []

    def step(label):
        seen.append(label)
        if label == "unlinked":
            raise Killed(label)                      # stopped as soon as the first thing is done
    monkeypatch.setattr(bv, "STEP", step)
    monkeypatch.setattr(bv, "_drop", lambda *a, **k: None)
    with pytest.raises(Killed):
        bv.rebuild_owner(str(top), "gary", KEY)
    assert served(top, "gary") == {}                                           # not served in full; the busy one is not written yet


def test_a_run_that_left_a_dirty_mark_empties_the_folder_and_makes_it_whole_even_for_set_up_and_the_command_line(tmp_path):
    top = make_top(tmp_path)
    put(top, "gary", "x.ics", ics(event(uid="x", cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    (top / "busyviews" / "gary" / "orphan-of-a-killed-run.ics").write_text(ics(event(uid="o")))     # a full copy no item makes
    (top / "busyviews" / ".dirty.gary").write_text("")
    assert bv.rebuild_all(str(top), KEY) == {"bela": True, "gary": True}
    assert set(served(top, "gary")) == {"x.ics"} and not (top / "busyviews" / ".dirty.gary").exists()
    # an orphan with no dirty mark is swept too, and so is its cache entry
    cache = top / "busyviews" / "gary" / ".Radicale.cache" / "item"
    cache.mkdir(parents=True)
    (top / "busyviews" / "gary" / "orphan.ics").write_text("x")
    (cache / "orphan.ics").write_text("x")
    (cache / "x.ics").write_text("keep")
    bv.rebuild_owner(str(top), "gary", KEY)
    assert set(served(top, "gary")) == {"x.ics"} and not (cache / "orphan.ics").exists() and (cache / "x.ics").exists()


def test_the_cache_entry_of_an_item_taken_away_goes_with_it(tmp_path):
    top = make_top(tmp_path)
    put(top, "gary", "x.ics", ics(event(uid="x", cls="")))
    bv.rebuild_owner(str(top), "gary", KEY)
    cache = top / "busyviews" / "gary" / ".Radicale.cache" / "item"
    cache.mkdir(parents=True)
    (cache / "x.ics").write_text("the full event, as the server read it")
    put(top, "gary", "x.ics", ics(event(uid="x", cls="CLASS:PRIVATE")))
    bv.rebuild_owner(str(top), "gary", KEY)
    assert not (cache / "x.ics").exists()


# ── long UIDs, cancelled dates of a private series, zones that cannot be copied ──────────────────────────────

def vevent(*lines):
    return "\r\n".join(["BEGIN:VEVENT", "DTSTAMP:20261101T000000Z", *lines, "END:VEVENT"])


def unfolded(data):
    return data.decode().replace("\r\n ", "").split("\r\n")


@pytest.mark.parametrize("uid", ["x" * 200, "a/b c#d%e" + "y" * 150, "ünï-" + "z" * 120 + "@exchange.example"])
def test_a_private_change_to_a_date_of_a_public_series_carries_the_series_uid_exactly_however_long_or_odd(uid):
    master = vevent(f"UID:{uid}", "DTSTART:20261201T180000Z", "DTEND:20261201T190000Z", "SUMMARY:Choir", "RRULE:FREQ=WEEKLY;COUNT=3")
    change = vevent(f"UID:{uid}", "RECURRENCE-ID:20261208T180000Z", "DTSTART:20261208T200000Z", "DTEND:20261208T210000Z",
                    "SUMMARY:Therapy", "CLASS:PRIVATE")
    out = unfolded(strip(ics(master, change)))
    uids = [l for l in out if l.startswith("UID:")]
    assert uids == [f"UID:{uid}", f"UID:{uid}"], uids                         # one UID in the object: the series'
    assert "Therapy" not in "".join(out)


def test_a_cancelled_or_free_date_of_a_private_series_is_taken_out_of_its_busy_blocks():
    master = vevent("UID:s", "DTSTART:20261201T180000Z", "DTEND:20261201T190000Z", "SUMMARY:Therapy", "CLASS:PRIVATE", "RRULE:FREQ=WEEKLY;COUNT=3")
    off = vevent("UID:s", "RECURRENCE-ID:20261208T180000Z", "DTSTART:20261208T180000Z", "DTEND:20261208T190000Z", "STATUS:CANCELLED", "CLASS:PRIVATE")
    free = vevent("UID:s", "RECURRENCE-ID:20261215T180000Z", "DTSTART:20261215T180000Z", "DTEND:20261215T190000Z", "TRANSP:TRANSPARENT", "CLASS:PRIVATE")
    out = unfolded(strip(ics(master, off, free)))
    assert out.count("BEGIN:VEVENT") == 1 and "EXDATE:20261208T180000Z" in out and "EXDATE:20261215T180000Z" in out
    assert "Therapy" not in "".join(out) and "STATUS" not in "".join(out)


BAD_ZONE = ("BEGIN:VTIMEZONE\r\nTZID:{name}\r\nBEGIN:STANDARD\r\nDTSTART:19701025T020000\r\nTZOFFSETFROM:+0100\r\nTZOFFSETTO:+0000\r\n"
            "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU\r\nEND:STANDARD\r\nBEGIN:DAYLIGHT\r\nDTSTART:19700329T010000\r\nTZOFFSETFROM:+0000\r\n"
            "TZOFFSETTO:+0100\r\nRRULE:FREQ=Surprise;BYMONTH=3\r\nEND:DAYLIGHT\r\nEND:VTIMEZONE")


def test_a_zone_with_a_rule_that_does_not_fit_is_dropped_whole_not_copied_half():
    tz = BAD_ZONE.format(name="Europe/London")
    once = vevent("UID:o", "DTSTART;TZID=Europe/London:20260710T100000", "DTEND;TZID=Europe/London:20260710T110000", "SUMMARY:Private thing", "CLASS:PRIVATE")
    weekly = vevent("UID:w", "DTSTART;TZID=Europe/London:20260710T100000", "DTEND;TZID=Europe/London:20260710T110000",
                    "SUMMARY:Private thing", "CLASS:PRIVATE", "RRULE:FREQ=WEEKLY")
    out = unfolded(strip(ics(once, weekly, tz=tz)))
    text = "\r\n".join(out)
    assert "VTIMEZONE" not in text and "Surprise" not in text and "TZID" not in text
    assert out.count("BEGIN:VEVENT") == 1                                          # the repeating one is left out
    assert "DTSTART:20260710T090000Z" in out and "DTEND:20260710T100000Z" in out   # July: one hour ahead of UTC, the real time


def test_a_zone_of_another_name_that_cannot_be_copied_leaves_no_undefined_zone_behind():
    tz = BAD_ZONE.format(name="Custom Zone (Office)")
    once = vevent("UID:o", "DTSTART;TZID=Custom Zone (Office):20260710T100000", "DTEND;TZID=Custom Zone (Office):20260710T110000",
                  "SUMMARY:Private thing", "CLASS:PRIVATE")
    public = vevent("UID:p", "DTSTART;TZID=Custom Zone (Office):20260711T100000", "DTEND;TZID=Custom Zone (Office):20260711T110000", "SUMMARY:Dentist")
    other = vevent("UID:q", "DTSTART:20260712T100000Z", "DTEND:20260712T110000Z", "SUMMARY:Choir", "CLASS:PRIVATE")
    out = strip(ics(once, public, other, tz=tz))
    text = out.decode()
    assert "tz-" not in text and "Private thing" not in text
    assert "DTSTART;TZID=Custom Zone (Office):20260711T100000" in text and "Dentist" in text    # a public event is never dropped
    assert text.count("BEGIN:VEVENT") == 2 and "DTSTART:20260712T100000Z" in text
    assert strip(ics(once, tz=tz)) is None                                         # nothing left to show: the item is left out


OUTLOOK_ZONE = ("BEGIN:VTIMEZONE\r\nTZID:(UTC+00:00) Dublin, Edinburgh, Lisbon, London\r\nBEGIN:STANDARD\r\nDTSTART:16011028T020000\r\n"
                "TZOFFSETFROM:+0100\r\nTZOFFSETTO:+0000\r\nRRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=-1SU;BYMONTH=10\r\nEND:STANDARD\r\n"
                "BEGIN:DAYLIGHT\r\nDTSTART:16010325T010000\r\nTZOFFSETFROM:+0000\r\nTZOFFSETTO:+0100\r\n"
                "RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=-1SU;BYMONTH=3\r\nEND:DAYLIGHT\r\nEND:VTIMEZONE")


def test_a_public_series_with_a_private_date_in_an_outlook_style_zone_keeps_its_public_dates_at_the_right_times():
    z = 'TZID="(UTC+00:00) Dublin, Edinburgh, Lisbon, London"'
    master = vevent("UID:ch", f"DTSTART;{z}:20261020T180000", f"DTEND;{z}:20261020T190000", "SUMMARY:Choir", "RRULE:FREQ=WEEKLY;COUNT=4")
    change = vevent("UID:ch", f"RECURRENCE-ID;{z}:20261103T180000", f"DTSTART;{z}:20261103T200000", f"DTEND;{z}:20261103T210000",
                    "SUMMARY:Therapy", "CLASS:PRIVATE")
    out = strip(ics(master, change, tz=OUTLOOK_ZONE))
    text = "\r\n".join(unfolded(out))
    assert "Therapy" not in text and text.count("BEGIN:VEVENT") == 2
    assert f"DTSTART;{z}:20261020T180000" in text and "RRULE:FREQ=WEEKLY;COUNT=4" in text      # the series, as it was
    assert text.count("BEGIN:VTIMEZONE") == 1 and "TZOFFSETTO:+0000" in text and "BYDAY=-1SU" in text   # its zone, the same rules
    assert "TZID:(UTC+00:00) Dublin, Edinburgh, Lisbon, London" in text
    assert f"RECURRENCE-ID;{z}:20261103T180000" in text and "SUMMARY:Busy" in text


def test_a_zone_only_a_private_part_uses_gets_a_neutral_name_and_no_free_text():
    zone_a = OUTLOOK_ZONE
    zone_b = ("BEGIN:VTIMEZONE\r\nTZID:Secret Office Zone\r\nX-SECRET:zone\r\nBEGIN:STANDARD\r\nDTSTART:19701025T020000\r\nTZOFFSETFROM:+0100\r\n"
              "TZOFFSETTO:+0000\r\nCOMMENT:private note\r\nRRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU\r\nEND:STANDARD\r\nEND:VTIMEZONE")
    za = 'TZID="(UTC+00:00) Dublin, Edinburgh, Lisbon, London"'
    master = vevent("UID:ch", f"DTSTART;{za}:20261020T180000", f"DTEND;{za}:20261020T190000", "SUMMARY:Choir", "RRULE:FREQ=WEEKLY;COUNT=4")
    change = vevent("UID:ch", "RECURRENCE-ID;TZID=Secret Office Zone:20261103T180000", "DTSTART;TZID=Secret Office Zone:20261103T200000",
                    "DTEND;TZID=Secret Office Zone:20261103T210000", "SUMMARY:Therapy", "CLASS:PRIVATE")
    text = "\r\n".join(unfolded(strip(ics(master, change, tz=zone_a + "\r\n" + zone_b))))
    for word in ("Secret Office", "private note", "X-SECRET", "Therapy"):
        assert word not in text, word
    assert "Choir" in text and f"DTSTART;{za}:20261020T180000" in text and "SUMMARY:Busy" in text
    assert "TZID=tz-" in text and text.count("BEGIN:VTIMEZONE") == 2
