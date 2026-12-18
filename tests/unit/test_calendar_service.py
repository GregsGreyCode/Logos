"""gateway/calendar_service.py: how agents use the calendars (story C3)."""
import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("vobject")

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("logos_calendar_service_test", REPO / "gateway" / "calendar_service.py")
cs = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cs
spec.loader.exec_module(cs)

LONDON = ZoneInfo("Europe/London")
NOW = dt.datetime(2026, 11, 18, 12, 0, tzinfo=dt.timezone.utc)


class FakeDAV:
    """Calendars as {path: {name: (ics, etag)}}; items returns everything in the calendar (the
    service filters by time itself). ``version`` moves on every change, like Radicale's."""

    def __init__(self):
        self.cals = {"/gary/personal/": {}, "/bela/personal/": {}, "/household/calendar/": {}}
        self.n = 0
        self.reads = []                 # paths read with items()
        self.frozen = None              # a version that never moves, to test the service's own writes

    def version(self, path):
        return self.frozen if self.frozen is not None else f"v{self.n}"

    def items(self, path, start, end):
        import urllib.parse
        self.reads.append(path)
        return [(urllib.parse.unquote(name), ics) for name, (ics, _) in self.cals[path].items()]   # as CalDAV.items

    def _split(self, path):
        cal, name = path.rsplit("/", 1)
        return self.cals[cal + "/"], name

    def get(self, path):
        cal, name = self._split(path)
        if name not in cal:
            raise cs.Refused("There is no such event.")
        return cal[name]

    def put(self, path, ics, etag=""):
        cal, name = self._split(path)
        if etag and cal.get(name, (None, None))[1] != etag:
            raise cs.Refused("Someone changed this event meanwhile.")
        self.n += 1
        cal[name] = (ics, f'"{self.n}"')

    def delete(self, path, etag):
        cal, name = self._split(path)
        self.n += 1
        cal.pop(name, None)


def agents():
    return {
        "gary": {"token": "tg", "timezone": "Europe/London",
                 "full": {"personal": {"path": "/gary/personal/", "label": "Gary's own calendar"},
                          "household": {"path": "/household/calendar/", "label": "Household"}},
                 "busy": {}},
        "household": {"token": "th", "timezone": "Europe/London",
                      "full": {"household": {"path": "/household/calendar/", "label": "Household"}},
                      "busy": {"gary": {"paths": ["/gary/personal/"], "label": "Gary"},
                               "bela": {"paths": ["/bela/personal/"], "label": "Béla"}}},
    }


@pytest.fixture
def svc():
    return cs.Service(FakeDAV(), agents(), log=lambda m: None, clock=lambda: NOW)


def test_times():
    assert cs.parse_when("2026-11-21", LONDON) == (dt.date(2026, 11, 21), True)
    when, day = cs.parse_when("2026-07-01 19:00", LONDON)
    assert not day and cs.as_utc(when, LONDON).hour == 18            # summer time
    with pytest.raises(cs.Refused):
        cs.parse_when("next tuesday", LONDON)
    with pytest.raises(cs.Refused):
        cs.window("2026-11-01", "2027-06-01", LONDON)                # too long


def test_event_text_round_trips_and_escapes():
    ics = cs.build_event("u1@logos", "Dinner; Mum, Dad", dt.datetime(2026, 11, 21, 19, tzinfo=LONDON),
                         dt.datetime(2026, 11, 21, 21, tzinfo=LONDON), False, "Café", "line1\nline2" + "é" * 80, NOW)
    assert all(len(l.encode()) <= 75 for l in ics.split("\r\n"))
    ev = cs.events_in(ics)[0]
    assert (ev["title"], ev["location"]) == ("Dinner; Mum, Dad", "Café")
    assert ev["notes"].startswith("line1\nline2")
    assert not ev["all_day"] and not ev["repeats"]


def test_add_list_move_cancel(svc):
    added = svc.add_event("gary", "household", "Dinner with Mum", "2026-11-21 19:00")["added"]
    assert added["end"] == "2026-11-21 20:00"                         # one hour by default
    listed = svc.list_events("gary", "2026-11-21")
    assert [e["title"] for e in listed["events"]] == ["Dinner with Mum"]
    assert "busy" not in listed                                       # Gary's agent sees no busy-only calendars
    moved = svc.update_event("gary", added["id"], start="2026-11-22 18:30")["updated"]
    assert (moved["start"], moved["end"]) == ("2026-11-22 18:30", "2026-11-22 19:30")   # keeps its length
    assert svc.cancel_event("gary", added["id"])["cancelled"]["title"] == "Dinner with Mum"
    assert svc.list_events("gary", "2026-11-22")["events"] == []


def test_an_event_moves_between_calendars_its_agent_may_change(svc):
    added = svc.add_event("gary", "personal", "Dinner with Mum", "2026-11-21 19:00", location="Home")["added"]
    moved = svc.update_event("gary", added["id"], calendar="household", start="2026-11-21 19:30")["updated"]
    assert moved["calendar"] == "household" and moved["id"].startswith("household/")
    assert moved["id"].partition("/")[2] == added["id"].partition("/")[2]       # same event, same name
    listed = svc.list_events("gary", "2026-11-21")["events"]
    assert [(e["id"], e["calendar"], e["start"], e["location"]) for e in listed] == [
        (moved["id"], "household", "2026-11-21 19:30", "Home")]
    back = svc.update_event("gary", moved["id"], calendar="personal")["updated"]
    assert back["id"] == added["id"]
    assert [e["calendar"] for e in svc.list_events("gary", "2026-11-21")["events"]] == ["personal"]
    same = svc.update_event("gary", added["id"], calendar="personal", title="Dinner")["updated"]
    assert same["id"] == added["id"] and same["title"] == "Dinner"            # its own calendar: no move
    for bad in ("bela", "nope"):
        with pytest.raises(cs.Refused):
            svc.update_event("gary", added["id"], calendar=bad)
    assert [e["id"] for e in svc.list_events("gary", "2026-11-21")["events"]] == [added["id"]]   # nothing half done


def test_all_day_event_end_is_inclusive(svc):
    added = svc.add_event("gary", "personal", "Trip", "2026-12-01", "2026-12-03")["added"]
    assert (added["start"], added["end"], added["all_day"]) == ("2026-12-01", "2026-12-03", True)
    ev = cs.events_in(next(iter(svc.dav.cals["/gary/personal/"].values()))[0])[0]
    assert ev["end"] == dt.date(2026, 12, 4)                          # iCalendar end is exclusive


def test_an_event_switches_between_all_day_and_timed(svc):
    # 30 Nov: untick "all day" to give it times, or the other way round, without re-adding it.
    added = svc.add_event("gary", "personal", "Dentist", "2026-12-01")["added"]
    timed = svc.update_event("gary", added["id"], start="2026-12-01 09:30")["updated"]
    assert (timed["all_day"], timed["start"], timed["end"]) == (False, "2026-12-01 09:30", "2026-12-01 10:30")
    longer = svc.update_event("gary", added["id"], start="2026-12-01 09:30", end="2026-12-03 18:00")["updated"]
    assert longer["end"] == "2026-12-03 18:00"                                   # timed, over several days
    back = svc.update_event("gary", added["id"], start="2026-12-02", end="2026-12-04")["updated"]
    assert (back["all_day"], back["start"], back["end"]) == (True, "2026-12-02", "2026-12-04")
    ev = cs.events_in(next(iter(svc.dav.cals["/gary/personal/"].values()))[0])[0]
    assert ev["all_day"] and ev["start"] == dt.date(2026, 12, 2) and ev["end"] == dt.date(2026, 12, 5)
    day = svc.update_event("gary", added["id"], start="2026-12-02 08:00")["updated"]
    assert day["end"] == "2026-12-02 09:00"                                      # an hour, not its old three days
    assert [e["all_day"] for e in svc.list_events("gary", "2026-12-02")["events"]] == [False]
    with pytest.raises(cs.Refused, match="same way"):
        svc.update_event("gary", added["id"], end="2026-12-05")                  # end alone in the other kind


def test_timed_events_may_run_over_several_days(svc):
    added = svc.add_event("gary", "personal", "Weekend away", "2026-11-21 14:00", "2026-11-23 18:00")["added"]
    assert (added["start"], added["end"], added["all_day"]) == ("2026-11-21 14:00", "2026-11-23 18:00", False)
    assert [e["title"] for e in svc.list_events("gary", "2026-11-22")["events"]] == ["Weekend away"]


def test_a_birthday_lists_its_year_of_birth_when_known(bsvc):
    bsvc.add_birthday("gary", "Jo", "1990-11-25")
    bsvc.add_birthday("gary", "Sam", "11-26")
    got = {e["birthday"]: e.get("born") for e in bsvc.list_events("gary", "2026-11-24", "2026-11-27")["events"]}
    assert got == {"Jo": 1990, "Sam": None}


def test_an_agent_given_busy_times_only_sees_no_titles(svc):
    svc.add_event("gary", "personal", "Doctor about my knee", "2026-11-21 10:00", "2026-11-21 11:00",
                  location="Surgery", notes="private")
    out = svc.list_events("household", "2026-11-21")
    assert out["events"] == []
    assert out["busy"] == [{"who": "Gary", "busy_from": "2026-11-21 10:00", "busy_until": "2026-11-21 11:00"}]
    assert "knee" not in json.dumps(out) and "Surgery" not in json.dumps(out)


def test_agents_cannot_reach_beyond_their_calendars(svc):
    with pytest.raises(cs.Refused):
        svc.add_event("household", "personal", "x", "2026-11-21")
    added = svc.add_event("gary", "personal", "Mine", "2026-11-21 09:00")["added"]
    with pytest.raises(cs.Refused):
        svc.cancel_event("household", added["id"])                    # not its calendar
    for bad in ("household/../gary/personal/x.ics", "household/x", "nope/x.ics", ""):
        with pytest.raises(cs.Refused):
            svc.cancel_event("gary", bad)


def test_repeating_events_are_read_only(svc):
    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:r1\r\nDTSTAMP:20261101T000000Z\r\n"
           "DTSTART:20261102T180000Z\r\nDTEND:20261102T190000Z\r\nRRULE:FREQ=WEEKLY\r\nSUMMARY:Gym\r\n"
           "END:VEVENT\r\nEND:VCALENDAR\r\n")
    svc.dav.put("/gary/personal/r1.ics", ics)
    with pytest.raises(cs.Refused, match="repeating"):
        svc.update_event("gary", "personal/r1.ics", start="2026-11-03 18:00")
    with pytest.raises(cs.Refused, match="repeating"):
        svc.cancel_event("gary", "personal/r1.ics")


def test_find_free_time_skips_everyones_busy_times(svc):
    svc.add_event("gary", "personal", "Work", "2026-11-21 09:00", "2026-11-21 17:00")
    svc.dav.put("/bela/personal/b.ics", cs.build_event("b@x", "Class", dt.datetime(2026, 11, 21, 18, tzinfo=LONDON),
                                                        dt.datetime(2026, 11, 21, 19, tzinfo=LONDON), False, now=NOW))
    out = svc.find_free_time("household", "2026-11-21", "2026-11-21", 60, "08:00", "21:00")
    assert out["free"] == [{"from": "2026-11-21 08:00", "until": "2026-11-21 09:00"},
                           {"from": "2026-11-21 17:00", "until": "2026-11-21 18:00"},
                           {"from": "2026-11-21 19:00", "until": "2026-11-21 21:00"}]
    assert set(out["checked"]) == {"Household", "Gary", "Béla"}


def test_rpc(svc):
    tools = cs.handle_rpc(svc, "gary", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    assert {t["name"] for t in tools} == {"list_calendars", "list_events", "add_event", "update_event",
                                          "cancel_event", "find_free_time",
                                          "add_birthday", "change_birthday", "remove_birthday", "add_anniversary", "change_anniversary", "remove_anniversary",
                                          "propose_event", "list_drafts", "accept_draft", "discard_draft", "undo_draft",
                                          "energy_load", "energy_check", "protect_rest", "suggest_energy_rules",
                                          "untagged_events", "set_kind"}
    bad = cs.handle_rpc(svc, "gary", {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                      "params": {"name": "add_event", "arguments": {"calendar": "work", "title": "x",
                                                                                     "start": "2026-11-21"}}})
    assert bad["result"]["isError"] and "Not done" in bad["result"]["content"][0]["text"]
    assert svc.agent_for_token("th") == "household" and svc.agent_for_token("nope") is None


def test_a_reader_key_reads_everything_and_changes_nothing(svc):
    svc.agents["person:gary"] = {"token": "rg", "timezone": "Europe/London", "read_only": True, "busy": {},
                                 "full": {"personal": {"path": "/gary/personal/", "label": "Your own calendar"},
                                          "bela": {"path": "/bela/personal/", "label": "Béla"}}}
    svc.dav.put("/bela/personal/b.ics", cs.build_event("b@x", "Pilates", dt.datetime(2026, 11, 21, 18, tzinfo=LONDON),
                                                        dt.datetime(2026, 11, 21, 19, tzinfo=LONDON), False, now=NOW))
    assert [e["title"] for e in svc.list_events("person:gary", "2026-11-21")["events"]] == ["Pilates"]
    for change in (lambda: svc.add_event("person:gary", "personal", "x", "2026-11-21"),
                   lambda: svc.cancel_event("person:gary", "bela/b.ics")):
        with pytest.raises(cs.Refused, match="read-only"):
            change()
    assert all(c["access"] == "read only" for c in svc.calendars("person:gary")["calendars"])


def test_a_person_agent_sees_the_other_calendar_but_cannot_change_it(svc):
    svc.agents["gary"]["read"] = {"bela": {"path": "/bela/personal/", "label": "Béla"}}
    svc.dav.put("/bela/personal/p.ics", cs.build_event("p@x", "Pilates", dt.datetime(2026, 11, 21, 18, tzinfo=LONDON),
                                                        dt.datetime(2026, 11, 21, 19, tzinfo=LONDON), False, now=NOW))
    ev = svc.list_events("gary", "2026-11-21")["events"]
    assert [(e["title"], e["calendar"], e.get("read_only")) for e in ev] == [("Pilates", "bela", True)]
    with pytest.raises(cs.Refused, match="someone else"):
        svc.add_event("gary", "bela", "Dinner", "2026-11-21 19:00")
    with pytest.raises(cs.Refused, match="someone else"):
        svc.cancel_event("gary", "bela/p.ics")
    free = svc.find_free_time("gary", "2026-11-21", "2026-11-21", 60, "17:00", "21:00")
    assert free["free"] == [{"from": "2026-11-21 17:00", "until": "2026-11-21 18:00"},     # her Pilates counts
                            {"from": "2026-11-21 19:00", "until": "2026-11-21 21:00"}]
    assert "Béla" in free["checked"]
    assert {"name": "bela", "shows": "Béla", "access": "read only (see, never change)"} in svc.calendars("gary")["calendars"]


# ── reading fast: repeats expanded here, months kept until the calendar changes ──

VTZ = ("BEGIN:VTIMEZONE\r\nTZID:Europe/London\r\nBEGIN:DAYLIGHT\r\nTZOFFSETFROM:+0000\r\nTZOFFSETTO:+0100\r\n"
       "TZNAME:BST\r\nDTSTART:19700329T010000\r\nRRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU\r\nEND:DAYLIGHT\r\n"
       "BEGIN:STANDARD\r\nTZOFFSETFROM:+0100\r\nTZOFFSETTO:+0000\r\nTZNAME:GMT\r\nDTSTART:19701025T020000\r\n"
       "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n")


def vcal(*vevents):
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + VTZ + "".join(
        "BEGIN:VEVENT\r\nDTSTAMP:20260101T000000Z\r\n" + v + "END:VEVENT\r\n" for v in vevents) + "END:VCALENDAR\r\n"


def titles(out):
    return [(e["start"], e["title"]) for e in out["events"]]


def test_repeats_are_expanded_with_exceptions_and_time_zones(svc):
    # Weekly 18:00 London time from October, across the clocks going back: one week skipped
    # (EXDATE), one moved to 20:00 (RECURRENCE-ID), one cancelled.
    svc.dav.put("/gary/personal/gym.ics", vcal(
        "UID:gym\r\nDTSTART;TZID=Europe/London:20261005T180000\r\nDTEND;TZID=Europe/London:20261005T190000\r\n"
        "RRULE:FREQ=WEEKLY;UNTIL=20261201T000000Z\r\nEXDATE;TZID=Europe/London:20261019T180000\r\nSUMMARY:Gym\r\n",
        "UID:gym\r\nRECURRENCE-ID;TZID=Europe/London:20261102T180000\r\nDTSTART;TZID=Europe/London:20261102T200000\r\n"
        "DTEND;TZID=Europe/London:20261102T210000\r\nSUMMARY:Gym (late)\r\n",
        "UID:gym\r\nRECURRENCE-ID:20261109T180000Z\r\nDTSTART:20261109T180000Z\r\nDTEND:20261109T190000Z\r\n"
        "STATUS:CANCELLED\r\nSUMMARY:Gym\r\n"))
    svc.dav.put("/gary/personal/bday.ics", vcal(
        "UID:bday\r\nDTSTART;VALUE=DATE:20001020\r\nDTEND;VALUE=DATE:20001021\r\nRRULE:FREQ=YEARLY\r\nSUMMARY:Birthday\r\n"))
    out = svc.list_events("gary", "2026-10-01", "2026-11-30")
    assert titles(out) == [("2026-10-05 18:00", "Gym"), ("2026-10-12 18:00", "Gym"),   # 19 Oct skipped
                           ("2026-10-20", "Birthday"),
                           ("2026-10-26 18:00", "Gym"),                                  # 18:00 after the clocks change
                           ("2026-11-02 20:00", "Gym (late)"),                           # moved; 9 Nov cancelled
                           ("2026-11-16 18:00", "Gym"), ("2026-11-23 18:00", "Gym"), ("2026-11-30 18:00", "Gym")]
    assert all(e["repeats"] and e["id"] in ("personal/gym.ics", "personal/bday.ics") for e in out["events"])
    assert titles(svc.list_events("gary", "2026-11-09")) == []


def test_all_day_events_follow_the_readers_own_days(svc):
    # 1 July in London starts at 23:00 UTC on 30 June: 30 June's all-day event is not on 1 July.
    svc.dav.put("/gary/personal/d.ics", vcal("UID:d\r\nDTSTART;VALUE=DATE:20260630\r\nDTEND;VALUE=DATE:20260701\r\nSUMMARY:WFH\r\n"))
    assert titles(svc.list_events("gary", "2026-07-01")) == []
    assert titles(svc.list_events("gary", "2026-06-30")) == [("2026-06-30", "WFH")]


def test_a_repeat_read_comes_from_the_cache_until_the_calendar_changes(svc):
    svc.add_event("gary", "personal", "Dentist", "2026-11-21 10:00")
    first = svc.list_events("gary", "2026-11-21", "2026-11-27")
    svc.dav.reads.clear()
    assert svc.list_events("gary", "2026-11-21", "2026-11-27") == first
    assert svc.list_events("gary", "2026-11-23")["events"] == []      # another range in the same month
    assert svc.dav.reads == []
    # Changed on a phone (not through this service): the calendar's version moves, it is read again.
    svc.dav.put("/gary/personal/phone.ics", cs.build_event("phone@x", "Added on the phone",
                                                           dt.datetime(2026, 11, 22, 9, tzinfo=LONDON),
                                                           dt.datetime(2026, 11, 22, 10, tzinfo=LONDON), False, now=NOW))
    assert "Added on the phone" in [e["title"] for e in svc.list_events("gary", "2026-11-21", "2026-11-27")["events"]]
    assert "/gary/personal/" in svc.dav.reads


def test_the_services_own_changes_show_at_once(svc):
    svc.dav.frozen = "same"         # even if the server's version did not move (same second)
    svc.list_events("gary", "2026-11-21")
    added = svc.add_event("gary", "personal", "Haircut", "2026-11-21 15:00")["added"]
    assert titles(svc.list_events("gary", "2026-11-21")) == [("2026-11-21 15:00", "Haircut")]
    svc.update_event("gary", added["id"], title="Haircut (moved)", start="2026-11-21 16:00")
    assert titles(svc.list_events("gary", "2026-11-21")) == [("2026-11-21 16:00", "Haircut (moved)")]
    svc.cancel_event("gary", added["id"])
    assert titles(svc.list_events("gary", "2026-11-21")) == []


def test_no_version_means_no_cache(svc):
    svc.dav.frozen = ""             # changed within the last second, or the server would not say
    svc.list_events("gary", "2026-11-21")
    svc.list_events("gary", "2026-11-21")
    assert svc.dav.reads.count("/gary/personal/") == 2 and not svc.cache.chunks


def test_the_cache_never_shows_a_calendar_outside_the_readers_own(svc):
    svc.agents["outsider"] = {"token": "to", "timezone": "Europe/London", "busy": {},
                              "full": {"household": {"path": "/household/calendar/", "label": "Household"}}}
    svc.add_event("gary", "personal", "Doctor about my knee", "2026-11-21 10:00", location="Surgery")
    assert titles(svc.list_events("gary", "2026-11-21")) == [("2026-11-21 10:00", "Doctor about my knee")]
    assert any(path == "/gary/personal/" for path, _ in svc.cache.chunks)   # Gary's calendar is cached now
    svc.dav.reads.clear()
    for who in ("outsider", "household"):                             # no access / busy times only
        out = svc.list_events(who, "2026-11-21")
        assert out["events"] == [] and "knee" not in json.dumps(out) and "Surgery" not in json.dumps(out)
    assert "busy" not in svc.list_events("outsider", "2026-11-21")
    assert svc.list_events("household", "2026-11-21")["busy"][0]["who"] == "Gary"
    assert "/gary/personal/" not in svc.dav.reads                     # the busy times came from the cache
    free = svc.find_free_time("outsider", "2026-11-21", "2026-11-21", 60, "09:00", "12:00")
    assert free["free"] == [{"from": "2026-11-21 09:00", "until": "2026-11-21 12:00"}]   # his time is not seen
    with pytest.raises(cs.Refused):
        svc.cancel_event("outsider", "personal/" + next(iter(svc.dav.cals["/gary/personal/"])))


def test_calendars_are_read_at_the_same_time(svc):
    import threading
    import time
    lock, now, most = threading.Lock(), [0], [0]
    plain = svc.dav.items

    def slow(path, start, end):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.2)
        with lock:
            now[0] -= 1
        return plain(path, start, end)
    svc.dav.items = slow
    svc.agents["gary"]["read"] = {"bela": {"path": "/bela/personal/", "label": "Béla"}}
    svc.list_events("gary", "2026-11-21")
    assert most[0] == 3          # all three asked at once (a time limit, 0.5 s beside 0.2 s reads, was within the reach of a busy machine)


def test_months_and_cache_bounds():
    utc = dt.timezone.utc
    assert cs.months(dt.datetime(2026, 11, 30, 23, tzinfo=utc), dt.datetime(2027, 1, 2, tzinfo=utc)) == [
        dt.datetime(2026, 11, 1, tzinfo=utc), dt.datetime(2026, 12, 1, tzinfo=utc), dt.datetime(2027, 1, 1, tzinfo=utc)]
    c = cs.EventCache(size=2)
    for i in range(3):
        c.put("/p/", dt.datetime(2026, i + 1, 1, tzinfo=utc), "v", [])
    assert len(c.chunks) == 2 and c.get("/p/", dt.datetime(2026, 1, 1, tzinfo=utc), "v") is None
    march = dt.datetime(2026, 3, 1, tzinfo=utc)
    assert c.get("/p/", march, "v") == [] and c.get("/p/", march, "w") is None and c.get("/p/", march, "") is None


def test_caldav_version_and_items():
    import email.utils
    import time
    sent = []
    when = [time.time() - 60]

    def http(method, url, headers, body):
        sent.append((method, body.decode() if body else ""))
        if method == "PROPFIND":
            stamp_ = email.utils.formatdate(when[0], usegmt=True)
            return 207, {}, (f'<D:multistatus xmlns:D="DAV:"><D:response><D:href>/p/</D:href><D:propstat><D:prop>'
                             f'<D:getlastmodified>{stamp_}</D:getlastmodified></D:prop></D:propstat></D:response>'
                             f'</D:multistatus>').encode()
        return 207, {}, (f'<D:multistatus xmlns:D="DAV:" xmlns:C="{cs.CALDAV}"><D:response><D:href>/p/a%40b.ics</D:href>'
                         f'<D:propstat><D:prop><C:calendar-data>BEGIN:VCALENDAR</C:calendar-data></D:prop></D:propstat>'
                         f'</D:response></D:multistatus>').encode()
    dav = cs.CalDAV("http://x", "u", "p", http=http)
    assert dav.version("/p/").endswith("GMT")
    when[0] = time.time()                                             # changed just now: not trusted yet
    assert dav.version("/p/") == ""
    assert dav.items("/p/", NOW, NOW + dt.timedelta(days=1)) == [("a@b.ics", "BEGIN:VCALENDAR")]
    assert "expand" not in sent[-1][1] and "time-range" in sent[-1][1]


# ── birthdays (F53): the only repeating events an agent may add or change, checked by their marker ──

BDAY = {"path": "/household/birthdays/", "label": "Birthdays"}
ANNIV = {"path": "/household/anniversaries/", "label": "Anniversaries"}


@pytest.fixture
def bsvc():
    dav = FakeDAV()
    dav.cals["/household/birthdays/"] = {}
    dav.cals["/household/anniversaries/"] = {}
    a = agents()
    for who in ("gary", "household"):
        a[who]["full"]["birthdays"] = dict(BDAY)
        a[who]["full"]["anniversaries"] = dict(ANNIV)
    a["sam"] = {"token": "ts", "timezone": "Europe/London", "busy": {},
                "full": {"personal": {"path": "/gary/personal/", "label": "Sam's own"}}}     # not in the household
    return cs.Service(dav, a, log=lambda m: None, clock=lambda: NOW)


def test_a_birthday_is_a_yearly_all_day_event_with_the_marker(bsvc):
    added = bsvc.add_birthday("gary", "Sam", "1990-12-03")["added"]
    assert added["id"].startswith("birthdays/") and added["date"] == "1990-12-03" and added["name"] == "Sam"
    ics = bsvc.dav.cals["/household/birthdays/"][added["id"].partition("/")[2].replace("@", "%40")][0]
    assert "RRULE:FREQ=YEARLY" in ics and "X-LOGOS-BIRTHDAY:Sam" in ics and "TRANSP:TRANSPARENT" in ics
    assert "DTSTART;VALUE=DATE:19901203" in ics
    for year in ("2026", "2027"):
        out = bsvc.list_events("gary", f"{year}-12-03")["events"]
        assert [(e["title"], e["all_day"], e["repeats"], e.get("birthday")) for e in out] == [
            ("🎂 Sam", True, True, "Sam")]
    # The household agent sees it, and it never makes anyone busy
    assert bsvc.list_events("household", "2026-12-03")["busy"] == []


def test_without_a_year_and_on_29_february(bsvc):
    assert bsvc.add_birthday("gary", "Alex", "06-02")["added"]["date"] == "06-02"
    assert [e["title"] for e in bsvc.list_events("gary", "2027-06-02")["events"]] == ["🎂 Alex"]
    bsvc.add_birthday("gary", "Robin", "--02-29")
    assert [e["title"] for e in bsvc.list_events("gary", "2027-02-28")["events"]] == ["🎂 Robin"]
    assert [e["title"] for e in bsvc.list_events("gary", "2028-02-29")["events"]] == ["🎂 Robin"]
    assert bsvc.list_events("gary", "2028-02-28")["events"] == []


def test_birthday_input_is_checked(bsvc):
    for name, date in (("", "1990-12-03"), ("Sam", "3 December"), ("Sam", "1990-02-30"), ("Sam", "13-01"),
                       ("Sam", "1800-01-01")):
        with pytest.raises(cs.Refused):
            bsvc.add_birthday("gary", name, date)
    # A name cannot carry iCalendar of its own: it is one plain line
    bsvc.add_birthday("gary", "Sam\r\nRRULE:FREQ=DAILY;X", "12-03")
    ics = next(iter(bsvc.dav.cals["/household/birthdays/"].values()))[0]
    assert [ln for ln in ics.split("\r\n") if ln.startswith("RRULE")] == ["RRULE:FREQ=YEARLY"]


def test_one_birthday_per_person(bsvc):
    bsvc.add_birthday("gary", "Sam", "12-03")
    with pytest.raises(cs.Refused, match="already there"):
        bsvc.add_birthday("household", "sam", "1990-12-04")


def test_change_and_remove_a_birthday(bsvc):
    bid = bsvc.add_birthday("gary", "Sam", "1990-12-03")["added"]["id"]
    changed = bsvc.change_birthday("household", bid, date="12-04")["changed"]       # either agent of the household
    assert changed == {"id": bid, "name": "Sam", "date": "12-04", "repeats": "every year"}
    assert [e["title"] for e in bsvc.list_events("gary", "2026-12-04")["events"]] == ["🎂 Sam"]
    # One titled the old way ("Sam's birthday", before 4 Dec) takes the new title when changed with its id alone
    file = bid.partition("/")[2].replace("@", "%40")
    ics, etag = bsvc.dav.cals["/household/birthdays/"][file][:2]
    bsvc.dav.cals["/household/birthdays/"][file] = (ics.replace("SUMMARY:🎂 Sam", "SUMMARY:Sam's birthday"), etag) + tuple(bsvc.dav.cals["/household/birthdays/"][file][2:])
    bsvc._changed("/household/birthdays/" + file) if hasattr(bsvc, "_changed") else None
    assert bsvc.change_birthday("gary", bid)["changed"] == {"id": bid, "name": "Sam", "date": "12-04", "repeats": "every year"}
    assert [e["title"] for e in bsvc.list_events("gary", "2026-12-04")["events"]] == ["🎂 Sam"]
    assert bsvc.change_birthday("gary", bid, name="Samuel")["changed"]["date"] == "12-04"     # the date kept
    assert [e["birthday"] for e in bsvc.list_events("gary", "2027-12-04")["events"]] == ["Samuel"]
    assert bsvc.remove_birthday("gary", bid)["removed"] == {"id": bid, "name": "Samuel"}
    assert bsvc.list_events("gary", "2026-12-04")["events"] == []


def test_anniversaries_have_their_own_calendar(bsvc):
    # 30 Nov: a wedding anniversary added as a birthday read "…'s birthday"; anniversaries go in their own
    # shared calendar, kept the same way as Birthdays.
    added = bsvc.add_anniversary("gary", "Mum and Dad's wedding", "1986-12-06")["added"]
    assert added["id"].startswith("anniversaries/") and added["date"] == "1986-12-06"
    ics = bsvc.dav.cals["/household/anniversaries/"][added["id"].partition("/")[2].replace("@", "%40")][0]
    assert "RRULE:FREQ=YEARLY" in ics and "X-LOGOS-ANNIVERSARY:Mum and Dad's wedding" in ics
    assert "X-LOGOS-SINCE:1986" in ics and "SUMMARY:Mum and Dad's wedding\r\n" in ics and "BIRTH" not in ics
    (ev,) = bsvc.list_events("household", "2027-12-06")["events"]
    assert (ev["title"], ev["anniversary"], ev["since"], ev.get("birthday")) == (
        "Mum and Dad's wedding", "Mum and Dad's wedding", 1986, None)
    assert bsvc.change_anniversary("gary", added["id"], date="12-07")["changed"]["date"] == "12-07"
    with pytest.raises(cs.Refused, match="'mum and dad's wedding' is already there"):
        bsvc.add_anniversary("gary", "mum and dad's wedding", "01-02")
    with pytest.raises(cs.Refused, match="what the anniversary is"):
        bsvc.add_anniversary("gary", " ", "01-02")
    # Each calendar only through its own tools
    with pytest.raises(cs.Refused, match="add_anniversary"):
        bsvc.add_event("gary", "anniversaries", "Our wedding", "2026-07-06")
    with pytest.raises(cs.Refused, match="change_anniversary or remove_anniversary"):
        bsvc.update_event("gary", added["id"], title="x")
    with pytest.raises(cs.Refused, match="not one"):
        bsvc.remove_birthday("gary", added["id"])
    bid = bsvc.add_birthday("gary", "Sam", "12-03")["added"]["id"]
    with pytest.raises(cs.Refused, match="not one"):
        bsvc.remove_anniversary("gary", bid)
    # Outside the household: none
    with pytest.raises(cs.Refused):
        bsvc.add_anniversary("sam", "Ours", "06-02")
    assert bsvc.remove_anniversary("gary", added["id"])["removed"]["name"] == "Mum and Dad's wedding"


def test_the_server_checks_the_marker_not_the_agent(bsvc):
    # A yearly event made on a phone (no marker) is not a birthday these tools may change
    bsvc.dav.put("/household/birthdays/phone.ics", vcal(
        "UID:phone\r\nDTSTART;VALUE=DATE:20001020\r\nDTEND;VALUE=DATE:20001021\r\nRRULE:FREQ=YEARLY\r\nSUMMARY:Jo\r\n"))
    for change in (lambda: bsvc.change_birthday("gary", "birthdays/phone.ics", date="10-21"),
                   lambda: bsvc.remove_birthday("gary", "birthdays/phone.ics")):
        with pytest.raises(cs.Refused, match="not a birthday"):
            change()
    # A weekly event carrying the marker is not one either
    bsvc.dav.put("/household/birthdays/weekly.ics", vcal(
        "UID:w\r\nDTSTART;VALUE=DATE:20261020\r\nDTEND;VALUE=DATE:20261021\r\nRRULE:FREQ=WEEKLY\r\n"
        "X-LOGOS-BIRTHDAY:Jo\r\nSUMMARY:Jo\r\n"))
    with pytest.raises(cs.Refused, match="not a birthday"):
        bsvc.remove_birthday("gary", "birthdays/weekly.ics")
    # The birthday tools only work in Birthdays, even on a marked event elsewhere
    bsvc.dav.put("/gary/personal/marked.ics", vcal(
        "UID:m\r\nDTSTART;VALUE=DATE:20261020\r\nDTEND;VALUE=DATE:20261021\r\nRRULE:FREQ=YEARLY\r\n"
        "X-LOGOS-BIRTHDAY:Jo\r\nSUMMARY:Jo\r\n"))
    with pytest.raises(cs.Refused):
        bsvc.remove_birthday("gary", "personal/marked.ics")
    # A title or notes cannot smuggle the marker in through add_event
    ev = bsvc.add_event("gary", "personal", "Tea\r\nX-LOGOS-BIRTHDAY:Jo", "2026-11-21", notes="X-LOGOS-BIRTHDAY:Jo")["added"]
    ics = bsvc.dav.cals["/gary/personal/"][ev["id"].partition("/")[2].replace("@", "%40")][0]
    assert not any(ln.startswith("X-LOGOS-BIRTHDAY") for ln in ics.split("\r\n"))


def test_birthdays_change_only_with_the_birthday_tools(bsvc):
    with pytest.raises(cs.Refused, match="add_birthday"):
        bsvc.add_event("gary", "birthdays", "Sam's birthday", "2026-12-03")
    ev = bsvc.add_event("gary", "personal", "Sam's birthday", "2026-12-03")["added"]
    with pytest.raises(cs.Refused, match="add_birthday"):
        bsvc.update_event("gary", ev["id"], calendar="birthdays")
    bid = bsvc.add_birthday("gary", "Sam", "12-03")["added"]["id"]
    for change in (lambda: bsvc.update_event("gary", bid, title="x"), lambda: bsvc.cancel_event("gary", bid)):
        with pytest.raises(cs.Refused, match="change_birthday or remove_birthday"):
            change()
    # Outside the household, and with a read-only key: no birthdays to change
    with pytest.raises(cs.Refused):
        bsvc.add_birthday("sam", "Alex", "06-02")
    bsvc.agents["person:gary"] = {"token": "rg", "timezone": "Europe/London", "read_only": True, "busy": {},
                                  "full": {"birthdays": dict(BDAY)}}
    with pytest.raises(cs.Refused, match="read-only"):
        bsvc.remove_birthday("person:gary", bid)


def test_birthday_tools_over_rpc(bsvc):
    call = lambda name, args: cs.handle_rpc(bsvc, "gary", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",  # noqa: E731
                                                           "params": {"name": name, "arguments": args}})["result"]
    out = call("add_birthday", {"name": "Sam", "date": "12-03"})
    assert not out["isError"]
    bid = json.loads(out["content"][0]["text"])["added"]["id"]
    assert not call("change_birthday", {"id": bid, "date": "12-05"})["isError"]
    assert not call("remove_birthday", {"id": bid})["isError"]
    assert call("remove_birthday", {"id": bid})["isError"]


# ── draft events (C6) ─────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def dsvc():
    a = agents()
    a["gary"]["person"] = "gary"
    a["edit:gary"] = {"token": "eg", "timezone": "Europe/London", "busy": {}, "read": {}, "person": "gary", "editor": True,
                      "full": {"personal": {"path": "/gary/personal/", "label": "Your own calendar"},
                               "household": {"path": "/household/calendar/", "label": "Household"}}}
    return cs.Service(FakeDAV(), a, log=lambda m: None, clock=lambda: NOW)


def _events(svc, day="2026-12-02"):
    return [e["title"] for e in svc.list_events("gary", day)["events"]]


def test_a_draft_waits_for_a_yes_and_is_added_when_given(dsvc):
    out = dsvc.propose_event("gary", "personal", "Check-up", "2026-12-02 10:30", source="email from the dentist",
                             sender="Dentist <Info@Dentist.example>")
    d = out["draft"]
    assert d["sender"] == "info@dentist.example" and d["status"] == "open" and _events(dsvc) == []
    again = dsvc.propose_event("gary", "personal", "Check-up", "2026-12-02 10:30", source="the same email")
    assert again["already"]["id"] == d["id"]                                  # no duplicate
    assert [x["id"] for x in dsvc.list_drafts("gary")["drafts"]] == [d["id"]]
    added = dsvc.accept_draft("edit:gary", d["id"])["added"]
    assert added["calendar"] == "personal" and _events(dsvc) == ["Check-up"]
    assert dsvc.list_drafts("gary")["drafts"] == [] and dsvc.list_drafts("gary")["counting"] == {"info@dentist.example": 1}
    with pytest.raises(cs.Refused, match="added already"):
        dsvc.accept_draft("gary", d["id"])
    dsvc.undo_draft("gary", d["id"])
    assert _events(dsvc) == []


def test_an_event_added_for_a_waiting_draft_takes_it_out_of_the_drafts(dsvc):
    """1 Dec: told yes, the agent used add_event; the drafts stayed in his notifications."""
    d = dsvc.propose_event("gary", "personal", "Shop parcel delivery (part 1)", "2026-12-04", source="email from a shop")["draft"]
    other = dsvc.propose_event("gary", "personal", "Dentist check-up", "2026-12-04 10:00", source="email")["draft"]
    assert d["day"] == "Friday 4 December" and "accept_draft" in dsvc.propose_event(
        "gary", "personal", "Club night", "2026-12-08 19:00", source="email")["note"]
    out = dsvc.add_event("gary", "personal", "Shop curtain tracks delivery", "2026-12-04 09:00")
    assert out["drafts_closed"] == [d["id"]] and "accept_draft" in out["note"]
    waiting = [x["id"] for x in dsvc.list_drafts("gary")["drafts"]]
    assert d["id"] not in waiting and other["id"] in waiting               # a different event's draft stays


def test_three_of_your_own_yeses_trust_a_sender_and_an_undo_ends_it(dsvc):
    for day in (2, 3, 4):
        d = dsvc.propose_event("gary", "personal", f"Class {day}", f"2026-12-0{day} 18:00", source="email", sender="club@x.example")["draft"]
        out = dsvc.accept_draft("edit:gary", d["id"])
    assert out["trusted"] == "club@x.example" and "straight in" in out["note"]
    auto = dsvc.propose_event("gary", "personal", "Class 5", "2026-12-05 18:00", source="email", sender="club@x.example")
    assert auto["automatic"] and _events(dsvc, "2026-12-05") == ["Class 5"]
    listed = dsvc.list_drafts("gary")
    assert listed["trusted_senders"] == ["club@x.example"] and listed["added_on_their_own"][0]["title"] == "Class 5"
    undone = dsvc.undo_draft("edit:gary", auto["added"]["draft"])
    assert undone["untrusted"] == "club@x.example" and _events(dsvc, "2026-12-05") == []
    again = dsvc.propose_event("gary", "personal", "Class 6", "2026-12-06 18:00", source="email", sender="club@x.example")
    assert "draft" in again                                                    # asks first again


def test_an_agent_cannot_make_a_sender_trusted(dsvc):
    # Only the person's own Add (their editor key) counts: an email that talks its agent into accepting does not.
    for day in (2, 3, 4, 5):
        d = dsvc.propose_event("gary", "personal", f"Offer {day}", f"2026-12-0{day} 09:00", source="email", sender="promo@x.example")["draft"]
        dsvc.accept_draft("gary", d["id"])
    assert dsvc.list_drafts("gary")["trusted_senders"] == [] and dsvc.list_drafts("gary")["counting"] == {}
    assert "draft" in dsvc.propose_event("gary", "personal", "Offer 6", "2026-12-06 09:00", source="email", sender="promo@x.example")


def test_a_no_starts_the_count_again(dsvc):
    for day, yes in ((2, True), (3, True), (4, False), (5, True)):
        d = dsvc.propose_event("gary", "personal", f"Thing {day}", f"2026-12-0{day} 09:00", source="email", sender="a@x.example")["draft"]
        (dsvc.accept_draft if yes else dsvc.discard_draft)("edit:gary", d["id"])
    assert dsvc.list_drafts("gary")["counting"] == {"a@x.example": 1}


def test_drafts_are_checked_like_events_and_only_for_a_persons_agent(dsvc):
    with pytest.raises(cs.Refused):
        dsvc.propose_event("gary", "bela", "x", "2026-12-02", source="photo")            # someone else's: never
    with pytest.raises(cs.Refused, match="dates|times"):
        dsvc.propose_event("gary", "personal", "x", "2026-12-02", "2026-12-02 10:00", source="photo")
    with pytest.raises(cs.Refused, match="sender"):
        dsvc.propose_event("gary", "personal", "x", "2026-12-02", source="email", sender="not an address")
    with pytest.raises(cs.Refused, match="person"):
        dsvc.propose_event("household", "household", "x", "2026-12-02", source="photo")
    trip = dsvc.propose_event("gary", "household", "Trip", "2026-12-02", "2026-12-04", source="your screenshot")["draft"]
    assert trip["all_day"] and trip["end"] == "2026-12-04"
    dsvc.accept_draft("edit:gary", trip["id"])
    ev = [e for e in dsvc.list_events("gary", "2026-12-03")["events"] if e["title"] == "Trip"]
    assert ev and ev[0]["calendar"] == "household"
    with pytest.raises(cs.Refused, match="person"):
        dsvc.list_drafts("household")                                                   # no person: no drafts


def test_old_and_past_drafts_are_put_away(dsvc):
    dsvc.propose_event("gary", "personal", "Yesterday", "2026-11-17 09:00", source="photo")
    dsvc.propose_event("gary", "personal", "Soon", "2026-11-20 09:00", source="photo")
    assert [d["title"] for d in dsvc.list_drafts("gary")["drafts"]] == ["Soon"]


# ── Repeating events an agent makes (Luna's request, 1 Dec; Gary: create only) ─────────────────────────────────────

def test_an_agent_can_add_a_repeating_event(svc):
    added = svc.add_event("gary", "personal", "Pilates", "2026-12-07 18:00", repeat="weekly", days=["thursday", "Monday"],
                          until="2027-01-31")["added"]
    assert added["repeats"] == "every week on Monday, Thursday until 2027-01-31"
    assert "only your person" in added["note"]
    listed = svc.list_events("gary", "2026-12-07", "2026-12-17")["events"]
    assert [e["start"] for e in listed] == ["2026-12-07 18:00", "2026-12-10 18:00", "2026-12-14 18:00", "2026-12-17 18:00"]
    assert all(e["repeats"] for e in listed)
    assert svc.list_events("gary", "2027-02-01", "2027-02-28")["events"] == []          # nothing after 'until'
    # and from then on it is a series: changed only on the phone
    with pytest.raises(cs.Refused, match="repeating"):
        svc.update_event("gary", added["id"], title="Yoga")
    with pytest.raises(cs.Refused, match="repeating"):
        svc.cancel_event("gary", added["id"])


def test_repeat_rules_as_written():
    day = dt.date(2026, 12, 31)
    assert cs.parse_repeat("", day, True, LONDON) == ("", "")
    assert cs.parse_repeat("yearly", day, True, LONDON) == ("FREQ=YEARLY", "every year")
    assert cs.parse_repeat("monthly", day, True, LONDON, every=2, times=6) == (
        "FREQ=MONTHLY;INTERVAL=2;COUNT=6", "every 2 months (months without a 31th are skipped) 6 times in all")
    assert cs.parse_repeat("daily", day, True, LONDON, until="2027-01-05")[0] == "FREQ=DAILY;UNTIL=20270105"
    # a timed series ends at the end of that day where the person lives, in UTC (summer time: 22:59:59Z)
    start = dt.datetime(2027, 6, 1, 9, tzinfo=LONDON)
    assert cs.parse_repeat("weekly", start, False, LONDON, until="2027-07-01")[0] == "FREQ=WEEKLY;UNTIL=20270701T225959Z"
    for bad in (dict(repeat="fortnightly"), dict(repeat="weekly", every=0), dict(repeat="weekly", every=100),
                dict(repeat="weekly", until="2027-01-01", times=3), dict(repeat="weekly", until="2026-01-01"),
                dict(repeat="weekly", until="2027-01-01 10:00"), dict(repeat="weekly", times=0),
                dict(repeat="monthly", days=["monday"]), dict(repeat="weekly", days=["someday"]),
                dict(repeat="", every=2), dict(repeat="weekly", every="two")):
        r = bad.pop("repeat")
        with pytest.raises(cs.Refused):
            cs.parse_repeat(r, day, True, LONDON, **bad)


def test_a_bad_repeat_writes_nothing(svc):
    with pytest.raises(cs.Refused):
        svc.add_event("gary", "personal", "Bins", "2026-12-07", repeat="weekly", until="2026-01-01")
    assert svc.list_events("gary", "2026-12-07")["events"] == []


def test_a_one_off_event_can_be_made_to_repeat_once(svc):
    added = svc.add_event("gary", "household", "Bin day", "2026-12-08")["added"]
    made = svc.update_event("gary", added["id"], repeat="weekly", every=2)["updated"]
    assert made["repeats"] == "every 2 weeks" and "only your person" in made["note"]
    listed = svc.list_events("gary", "2026-12-01", "2026-12-31")["events"]
    assert [e["start"] for e in listed] == ["2026-12-08", "2026-12-22"]
    with pytest.raises(cs.Refused, match="repeating"):                    # now a series: no second change
        svc.update_event("gary", added["id"], repeat="weekly")
    # moved and made to repeat in one go: the series starts at the new start
    other = svc.add_event("gary", "personal", "Piano", "2026-12-09 17:00")["added"]
    svc.update_event("gary", other["id"], start="2026-12-10 16:00", repeat="weekly", times=2)
    assert [e["start"] for e in svc.list_events("gary", "2026-12-01", "2026-12-31")["events"] if e["title"] == "Piano"] == [
        "2026-12-10 16:00", "2026-12-17 16:00"]


def test_repeat_over_rpc(svc):
    out = cs.handle_rpc(svc, "gary", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "add_event", "arguments": {"calendar": "personal", "title": "Book club", "start": "2026-12-03 19:30",
                                           "repeat": "monthly", "times": 3}}})
    text = out["result"]["content"][0]["text"]
    assert "every month" in text and "3 times in all" in text
    names = {t["name"]: t for t in cs.TOOLS}
    for tool in ("add_event", "update_event"):
        assert {"repeat", "every", "until", "times", "days"} <= set(names[tool]["inputSchema"]["properties"])


def test_the_calendar_screen_passes_a_repeat_through():
    from gateway import home
    args = home.change_args("add", {"calendar": "other", "title": "Rent", "start": "2026-12-01", "repeat": "monthly"})
    assert args["repeat"] == "monthly"
    assert "repeat" not in home.change_args("update", {"id": "personal/x.ics", "repeat": ""})
    with pytest.raises(ValueError):
        home.change_args("add", {"calendar": "other", "title": "Rent", "start": "2026-12-01", "repeat": "hourly"})
    # 4 Dec: every so many (the form's Custom), only with a repeat; 1 is just the repeat
    args = home.change_args("update", {"id": "personal/x.ics", "repeat": "monthly", "every": 3})
    assert (args["repeat"], args["every"]) == ("monthly", "3")
    assert "every" not in home.change_args("update", {"id": "personal/x.ics", "repeat": "weekly", "every": "1"})
    assert "every" not in home.change_args("update", {"id": "personal/x.ics", "every": "3"})
    assert "every" not in home.change_args("update", {"id": "personal/x.ics", "repeat": "none", "every": "3"})
    with pytest.raises(ValueError):
        home.change_args("add", {"calendar": "other", "title": "Rent", "start": "2026-12-01", "repeat": "monthly", "every": "x"})


def test_every_so_many_is_read_back_and_changed(svc):
    # 4 Dec: a reminder every 3 months read "Every month" in its form; the form's Custom sets and shows the number
    svc.add_event("gary", "personal", "Turn the mattress", "2026-12-06", repeat="monthly", every=3)
    (ev,) = svc.list_events("gary", "2026-12-06")["events"]
    assert (ev["rule"], ev["every"]) == ("monthly", 3)
    assert [e["start"] for e in svc.list_events("gary", "2027-01-01", "2027-03-31")["events"]] == ["2027-03-06"]
    svc.add_event("gary", "personal", "Bins", "2026-12-07", repeat="weekly")
    assert "every" not in svc.list_events("gary", "2026-12-07")["events"][0]


def test_an_event_alert_is_kept_changed_and_taken_off(svc):
    # 2 Dec: an alert chosen when adding or changing an event; Logos sends it (calendar_alerts.py).
    added = svc.add_event("gary", "personal", "Dentist", "2026-11-21 10:00", alert="30")["added"]
    assert added["alert"] == 30
    (path,) = [p for p in svc.dav.cals["/gary/personal/"]]
    ics = svc.dav.cals["/gary/personal/"][path][0]
    assert "X-LOGOS-ALERT:30" in ics and "VALARM" not in ics          # Logos sends it; the phone does not ring it too
    assert svc.list_events("gary", "2026-11-21")["events"][0]["alert"] == 30
    svc.update_event("gary", added["id"], title="Dentist (check-up)")                  # left out: kept
    assert svc.list_events("gary", "2026-11-21")["events"][0]["alert"] == 30
    svc.update_event("gary", added["id"], alert=60)
    ics = svc.dav.cals["/gary/personal/"][path][0]
    assert ics.count("X-LOGOS-ALERT") == 1 and "X-LOGOS-ALERT:60" in ics
    assert svc.list_events("gary", "2026-11-21")["events"][0]["alert"] == 60
    svc.update_event("gary", added["id"], alert="none")
    assert "X-LOGOS-ALERT" not in svc.dav.cals["/gary/personal/"][path][0]
    assert "alert" not in svc.list_events("gary", "2026-11-21")["events"][0]
    assert "alert" not in svc.add_event("gary", "personal", "Walk", "2026-11-22 10:00")["added"]
    assert svc.add_event("gary", "personal", "Call", "2026-11-22 12:00", alert=0)["added"]["alert"] == 0
    for bad in ("soon", -5, 20000):
        with pytest.raises(cs.Refused, match="alert"):
            svc.add_event("gary", "personal", "Bad", "2026-11-23 10:00", alert=bad)


def test_the_alert_is_offered_to_agents_and_passed_through():
    add = next(t for t in cs.TOOLS if t["name"] == "add_event")["inputSchema"]["properties"]
    upd = next(t for t in cs.TOOLS if t["name"] == "update_event")["inputSchema"]["properties"]
    assert "alert" in add and "alert" in upd


def test_a_reminder_is_a_timed_note_never_busy_never_counted_and_rung_at_its_time(svc):
    # 2 Dec: reminders in any calendar you may change, not counted in the energy budget.
    added = svc.add_event("gary", "household", "Put the bins out", "2026-11-21 19:00", reminder=True,
                          energy="heavy", end="2026-11-21 23:00")["added"]
    assert added["reminder"] is True and added["alert"] == 0 and "energy" not in added and "end" not in added
    (ics, _), = svc.dav.cals["/household/calendar/"].values()
    assert "X-LOGOS-REMINDER:1" in ics and "TRANSP:TRANSPARENT" in ics and "X-LOGOS-ALERT:0" in ics and "VALARM" not in ics
    assert "X-LOGOS-ENERGY" not in ics
    (ev,) = svc.list_events("gary", "2026-11-21")["events"]
    assert ev["reminder"] is True and ev["start"] == "2026-11-21 19:00"
    assert cs.classify({**ev, "energy": "heavy", "reminder": True}) == ("", False)
    assert svc.list_events("household", "2026-11-21").get("busy", []) == []              # never busy
    moved = svc.update_event("gary", added["id"], start="2026-11-21 20:00", energy="heavy")["updated"]
    assert moved["start"] == "2026-11-21 20:00"
    (ics, _), = svc.dav.cals["/household/calendar/"].values()
    assert "X-LOGOS-REMINDER:1" in ics and "X-LOGOS-ENERGY" not in ics
    with pytest.raises(cs.Refused, match="time"):
        svc.update_event("gary", added["id"], start="2026-11-22")
    with pytest.raises(cs.Refused, match="time"):
        svc.add_event("gary", "personal", "Call school", "2026-11-22", reminder=True)
    assert svc.add_event("gary", "personal", "Call school", "2026-11-22 09:00", reminder=True, alert=10)["added"]["alert"] == 10


# ── a whole series, changed or deleted by the person on the Calendar screen (2 Dec) ─────────────────────────

def test_the_person_fixes_a_yearly_event_made_too_long_and_an_agent_still_cannot(dsvc):
    # 2 Dec: a yearly event meant as one day, made from 11 May to 11 July by mistake.
    added = dsvc.add_event("edit:gary", "personal", "Allotment open day", "2026-05-11", "2026-07-11", repeat="yearly")["added"]
    seen = [e for e in dsvc.list_events("gary", "2027-05-01", "2027-07-31")["events"] if e["title"] == "Allotment open day"]
    assert [(e["start"], e["end"], e["rule"]) for e in seen] == [("2027-05-11", "2027-07-12", "yearly")]   # (an all-day end: the day after)
    with pytest.raises(cs.Refused, match="Calendar screen"):
        dsvc.update_event("gary", added["id"], end="2027-05-11")              # an agent: not a series
    # The 2027 one opened on the screen, its end set to its start: every year is one day now, from 2026.
    dsvc.update_event("edit:gary", added["id"], start="2027-05-11", end="2027-05-11", occurrence="2027-05-11")
    years = [(e["start"], e["end"]) for y in (2026, 2027, 2028)
             for e in dsvc.list_events("gary", f"{y}-05-01", f"{y}-07-31")["events"] if e["title"] == "Allotment open day"]
    assert years == [("2026-05-11", "2026-05-12"), ("2027-05-11", "2027-05-12"), ("2028-05-11", "2028-05-12")]


def test_a_series_moves_by_the_one_opened_and_drops_its_odd_dates(dsvc):
    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:r1\r\nDTSTAMP:20261101T000000Z\r\n"
           "DTSTART:20261102T180000Z\r\nDTEND:20261102T190000Z\r\nRRULE:FREQ=WEEKLY\r\nEXDATE:20261109T180000Z\r\n"
           "SUMMARY:Gym\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nUID:r1\r\nDTSTAMP:20261101T000000Z\r\n"
           "RECURRENCE-ID:20261116T180000Z\r\nDTSTART:20261117T180000Z\r\nDTEND:20261117T190000Z\r\nSUMMARY:Gym\r\n"
           "END:VEVENT\r\nEND:VCALENDAR\r\n")
    dsvc.dav.put("/gary/personal/r1.ics", ics)
    # Monday 23 Nov 18:00 opened, moved to Tuesday 24 Nov 19:30: every Monday becomes a Tuesday at 19:30.
    dsvc.update_event("edit:gary", "personal/r1.ics", start="2026-11-24 19:30", end="2026-11-24 20:30",
                      occurrence="2026-11-23 18:00", title="Gym class")
    got = [(e["start"], e["title"]) for e in dsvc.list_events("gary", "2026-11-01", "2026-11-30")["events"]]
    assert got == [("2026-11-03 19:30", "Gym class"), ("2026-11-10 19:30", "Gym class"),
                   ("2026-11-17 19:30", "Gym class"), ("2026-11-24 19:30", "Gym class")]
    # Only the title changed: nothing moves.
    dsvc.update_event("edit:gary", "personal/r1.ics", title="Gym", start="2026-11-24 19:30", occurrence="2026-11-24 19:30")
    assert [e["start"] for e in dsvc.list_events("gary", "2026-11-01", "2026-11-30")["events"]][0] == "2026-11-03 19:30"


def test_the_person_deletes_a_whole_series_and_an_agent_cannot(dsvc):
    added = dsvc.add_event("edit:gary", "household", "Bins", "2026-12-08", repeat="weekly")["added"]
    with pytest.raises(cs.Refused, match="repeating"):
        dsvc.cancel_event("gary", added["id"])
    dsvc.cancel_event("edit:gary", added["id"])
    assert dsvc.list_events("gary", "2026-12-01", "2026-12-31")["events"] == []


def test_the_same_event_proposed_again_is_one_draft_and_a_discarded_one_is_not_asked_again(dsvc):
    """2 Dec: one email's event showed several times in Notifications, and came back after it was discarded."""
    d = dsvc.propose_event("gary", "personal", "Backup plan renewal", "2026-12-09 09:00", sender="billing@backup.example")["draft"]
    for title, when in (("backup plan renewal", "2026-12-09 09:00"), ("Backup plan renewal due", "2026-12-09"),
                        ("Backup Plan: renewal", "2026-12-09 12:00")):
        again = dsvc.propose_event("gary", "personal", title, when, sender="billing@backup.example")
        assert (again.get("already") or again.get("updated"))["id"] == d["id"], title       # never a second one
    assert [x["id"] for x in dsvc.list_drafts("gary")["drafts"]] == [d["id"]]
    other = dsvc.propose_event("gary", "personal", "Backup plan renewal", "2026-12-10 09:00")
    assert "draft" in other                                                   # another day is another event
    dsvc.discard_draft("gary", d["id"])
    back = dsvc.propose_event("gary", "personal", "Backup plan renewal", "2026-12-09 09:00")
    assert back["already"]["id"] == d["id"] and "discarded" in back["note"]
    assert d["id"] not in [x["id"] for x in dsvc.list_drafts("gary")["drafts"]]


def test_a_proposed_event_keeps_its_alert_straight_in_and_as_a_draft(dsvc):
    """A restaurant booking from an email: one phone alert two hours before, whether it goes in or waits as a draft."""
    got = dsvc.propose_event("gary", "personal", "The Example Arms (table for 2)", "2026-12-12 19:30", "2026-12-12 21:30",
                             source="email", alert=120, sure=True)
    assert got["added"]["alert"] == 120
    ev = [e for e in dsvc.list_events("gary", "2026-12-12", "2026-12-12")["events"] if "Example Arms" in e["title"]]
    assert len(ev) == 1 and ev[0].get("alert") == 120
    waits = dsvc.propose_event("gary", "personal", "Table at the Test Kitchen", "2026-12-13 20:00", source="email",
                               alert=120, sure=False)["draft"]
    added = dsvc.accept_draft("gary", waits["id"])["added"]
    assert added["alert"] == 120
    none = dsvc.propose_event("gary", "personal", "Dentist", "2026-12-14 09:00", source="email", sure=True)
    assert "alert" not in none["added"]
    with pytest.raises(cs.Refused):
        dsvc.propose_event("gary", "personal", "Too late", "2026-12-15 09:00", source="email", alert=99999)
    tool = next(t for t in cs.TOOLS if t["name"] == "propose_event")
    assert tool["inputSchema"]["properties"]["alert"]["maximum"] == 10080


def test_each_email_about_one_parcel_updates_it_and_never_asks_again(dsvc):
    """3 Dec: every Amazon email about one parcel offered another "add to calendar" beside the event already
    there. The same thing, told again, brings the draft or the event up to date instead. (The event itself only when the
    person switched on "Update events when a later email changes them", 4 Dec: the next test is with it off.)"""
    assert dsvc.set_email_updates("edit:gary", True) == {"on": True}
    first = dsvc.propose_event("gary", "personal", "Google TV Streamer delivery", "2026-12-03 08:00", "2026-12-03 22:00",
                               sender="shipment-tracking@shop.example")["draft"]
    dsvc.accept_draft("gary", first["id"])
    later = dsvc.propose_event("gary", "personal", "Parcel delivery — Google TV Streamer (4K)", "2026-12-03 18:00",
                               "2026-12-03 22:00", sender="shipment-tracking@shop.example")
    assert "updated_event" in later and "without asking" in later["note"]
    ev = [e for e in dsvc.list_events("gary", "2026-12-03", "2026-12-03")["events"] if "Streamer" in e["title"]]
    assert len(ev) == 1 and ev[0]["start"].endswith("18:00")
    moved = dsvc.propose_event("gary", "personal", "Your Google TV Streamer is now arriving Friday", "2026-12-04 12:00",
                               "2026-12-04 16:00", sender="shipment-tracking@shop.example")
    assert "updated_event" in moved                                            # moved to another day: same sender
    assert [e["title"] for e in dsvc.list_events("gary", "2026-12-03", "2026-12-05")["events"] if "Streamer" in e["title"]] \
        == ["Google TV Streamer delivery"]
    again = dsvc.propose_event("gary", "personal", "Google TV Streamer (4K) delivery", "2026-12-04 12:00", "2026-12-04 16:00",
                               sender="shipment-tracking@shop.example")
    assert "already" in again                                                  # nothing new to say: left alone
    assert dsvc.list_drafts("gary")["drafts"] == []
    other = dsvc.propose_event("gary", "personal", "Kettle delivery", "2026-12-04 12:00", sender="shipment-tracking@shop.example")
    assert "draft" in other                                                    # another parcel is another event
    by_hand = dsvc.add_event("gary", "personal", "Dentist check-up", "2026-12-08 09:00")
    assert "already" in dsvc.propose_event("gary", "personal", "Dentist check-up reminder", "2026-12-08 09:00")


def test_a_later_email_changes_an_event_only_when_the_person_said_so(dsvc):
    """4 Dec (the household admin): off unless switched on. Off, a later email's change to an event already in the
    calendar waits as a suggestion, Add/Discard like a new one; on, it is changed as before. The calendar service
    enforces it, whatever the agent is told."""
    assert dsvc.email_updates("gary") == {"on": False} and dsvc.list_drafts("gary")["auto_update"] is False
    with pytest.raises(cs.Refused, match="Only the person"):
        dsvc.set_email_updates("gary", True)                                  # never by an agent (an email could ask)
    first = dsvc.propose_event("gary", "personal", "Google TV Streamer delivery", "2026-12-03 08:00", "2026-12-03 22:00",
                               sender="shipment-tracking@shop.example")["draft"]
    dsvc.accept_draft("edit:gary", first["id"])
    later = dsvc.propose_event("gary", "personal", "Parcel delivery — Google TV Streamer (4K)", "2026-12-03 18:00",
                               "2026-12-03 22:00", sender="shipment-tracking@shop.example")
    assert "draft" in later and "updated_event" not in later and "Do not change the event" in later["note"]
    change = later["draft"]
    assert change["replaces"] and change["was"]["start"] == "2026-12-03 08:00" and change["start"] == "2026-12-03 18:00"
    ev = lambda: [e for e in dsvc.list_events("gary", "2026-12-03", "2026-12-05")["events"] if "Streamer" in e["title"]]  # noqa: E731
    assert [e["start"] for e in ev()] == ["2026-12-03 08:00"]                  # not changed yet
    assert [d["id"] for d in dsvc.list_drafts("gary")["drafts"]] == [change["id"]]
    # Moved again before they answered: the one suggestion is brought up to date, not a second.
    again = dsvc.propose_event("gary", "personal", "Your Google TV Streamer is now arriving Friday", "2026-12-04 12:00",
                               "2026-12-04 16:00", sender="shipment-tracking@shop.example")
    assert again["draft"]["id"] == change["id"] and len(dsvc.list_drafts("gary")["drafts"]) == 1
    # Discarded: the event stays; the same change is not asked about again; an Add count is not touched.
    counting = dsvc.list_drafts("gary")["counting"]
    dsvc.discard_draft("edit:gary", change["id"])
    assert [e["start"] for e in ev()] == ["2026-12-03 08:00"] and dsvc.list_drafts("gary")["counting"] == counting
    assert "already" in dsvc.propose_event("gary", "personal", "Google TV Streamer arriving", "2026-12-04 12:00",
                                           "2026-12-04 16:00", sender="shipment-tracking@shop.example")
    # A new change, accepted on the Calendar screen: the event moves; it is not an Add and cannot be undone as one.
    third = dsvc.propose_event("gary", "personal", "Google TV Streamer delivery", "2026-12-03 12:00", "2026-12-03 14:00",
                               sender="shipment-tracking@shop.example")["draft"]
    out = dsvc.accept_draft("edit:gary", third["id"])
    assert "changed" in out["note"] and "trusted" not in out
    assert [(e["start"], e["end"]) for e in ev()] == [("2026-12-03 12:00", "2026-12-03 14:00")]
    assert dsvc.list_drafts("gary")["counting"] == counting
    with pytest.raises(cs.Refused, match="not undone here"):
        dsvc.undo_draft("edit:gary", third["id"])
    # Added by hand, then a later email with another time: a suggestion too.
    dsvc.add_event("gary", "personal", "Dentist check-up", "2026-12-08 09:00")
    moved = dsvc.propose_event("gary", "personal", "Dentist check-up", "2026-12-08 11:00", sender="info@dentist.example")
    assert moved["draft"]["replaces"] and moved["draft"]["was"]["start"] == "2026-12-08 09:00"
    assert "already" in dsvc.propose_event("gary", "personal", "Dentist check-up reminder", "2026-12-08 09:00")
    # Switched on by the person (their own key): the next change goes straight in, as before.
    assert dsvc.set_email_updates("edit:gary", True) == {"on": True} and dsvc.email_updates("gary") == {"on": True}
    on = dsvc.propose_event("gary", "personal", "Google TV Streamer delivery", "2026-12-03 15:00", "2026-12-03 17:00",
                            sender="shipment-tracking@shop.example")
    assert "updated_event" in on and [e["start"] for e in ev()] == ["2026-12-03 15:00"]
    by_hand = dsvc.propose_event("gary", "personal", "Dentist check-up", "2026-12-08 10:00", sender="info@dentist.example")
    assert "updated_event" in by_hand
    assert [e["start"] for e in dsvc.list_events("gary", "2026-12-08", "2026-12-08")["events"]] == ["2026-12-08 10:00"]


def test_two_deadlines_on_one_day_from_one_sender_are_two_suggestions(dsvc):
    """4 Dec: two certificates' expiry emails, one sender, one day. The second was folded into the first (most of the
    title's words in common), so one deadline never reached the calendar, and the agent, told only "already proposed",
    proposed it again. Two things are two drafts; a real repeat says which draft it was taken for."""
    a = dsvc.propose_event("gary", "personal", "First certificate exam eligibility expires", "2027-03-03",
                           source="email from an exam board", sender="noreply@exams.example")["draft"]
    b = dsvc.propose_event("gary", "personal", "Second certificate exam eligibility expires", "2027-03-03",
                           source="email from an exam board", sender="noreply@exams.example")
    assert "draft" in b and b["draft"]["id"] != a["id"]
    assert sorted(x["title"] for x in dsvc.list_drafts("gary")["drafts"]) == [
        "First certificate exam eligibility expires", "Second certificate exam eligibility expires"]
    again = dsvc.propose_event("gary", "personal", "Reminder: first certificate exam eligibility expires", "2027-03-03",
                               sender="noreply@exams.example")
    assert again["already"]["id"] == a["id"]                                   # the same thing, told again: still one
    assert "'First certificate exam eligibility expires'" in again["note"] and "same thing" in again["note"]
    assert len(dsvc.list_drafts("gary")["drafts"]) == 2


def test_same_thing():
    assert cs.same_thing("Google TV Streamer delivery", "Parcel delivery — Google TV Streamer (4K)")
    assert not cs.same_thing("Dunelm parcel: cushions", "Dunelm parcel: lamp shade")
    assert not cs.same_thing("Kettle delivery", "Google TV Streamer delivery")
    # Two things that share most of their words are still two things (4 Dec: two certificates' deadlines, one day).
    assert not cs.same_thing("First certificate exam eligibility expires", "Second certificate exam eligibility expires")
    assert not cs.same_thing("ABC exam eligibility expires", "ABD exam eligibility expires")
    assert cs.same_thing("ABC exam eligibility expires", "Reminder: ABC exam eligibility expires soon")


def test_same_title():
    assert cs.same_title("Dentist", "dentist!") and cs.same_title("Renewal", "Plan renewal due")
    assert not cs.same_title("Dentist", "Dental") and not cs.same_title("", "x")


def test_a_persons_further_calendar_is_changed_by_them_seen_by_the_one_it_names_and_asks_no_kind_of_plan(svc):
    # 3 Dec (calendar_host extras): Béla's own further calendar, which Gary sees with his own keys and never changes.
    svc.dav.cals["/bela/training/"] = {}
    entry = {"path": "/bela/training/", "label": "Training", "extra": True, "colour": "#0ea5e9"}
    svc.agents["bela"] = {"timezone": "Europe/London", "person": "bela", "read": {}, "busy": {},
                          "full": {"personal": {"path": "/bela/personal/", "label": "Béla's own calendar"}, "training": entry}}
    svc.agents["edit:gary"] = {"timezone": "Europe/London", "person": "gary", "editor": True, "busy": {},
                               "full": {"personal": {"path": "/gary/personal/", "label": "Your own calendar"}},
                               "read": {"training": entry}}
    made = svc.add_event("bela", "training", "Long run", "2026-11-21 09:00", "2026-11-21 11:00")
    mine = svc.list_events("bela", "2026-11-21")["events"]
    assert mine[0]["id"].startswith("training/")
    assert [(e["title"], e["calendar"]) for e in mine] == [("Long run", "training")] and "energy" not in mine[0]
    his = svc.list_events("edit:gary", "2026-11-21")["events"]
    assert [(e["title"], e["calendar"], e.get("read_only")) for e in his] == [("Long run", "training", True)]
    for change in (lambda: svc.add_event("edit:gary", "training", "X", "2026-11-21 19:00"),
                   lambda: svc.cancel_event("edit:gary", his[0]["id"])):
        with pytest.raises(cs.Refused, match="never change"):
            change()
    listed = {c["name"]: c for c in svc.calendars("edit:gary")["calendars"]}
    assert listed["training"]["extra"] is True and listed["training"]["colour"] == "#0ea5e9"
    assert listed["training"]["access"].startswith("read only") and "extra" not in listed["personal"]
    assert svc.list_events("gary", "2026-11-21")["events"] == []          # his agent: nothing of it


def test_an_event_type_is_emptied_only_by_the_person_who_made_it_moved_or_deleted(svc):
    # 3 Dec: deleting an event type asks whether its events move to another type or go with it.
    svc.dav.cals["/bela/trips/"] = {}
    entry = {"path": "/bela/trips/", "label": "Trips", "extra": True, "colour": "#0ea5e9", "owner": "bela", "shared_with": ["gary"]}
    own = {"personal": {"path": "/bela/personal/", "label": "Your own calendar"}, "trips": entry}
    svc.dav.cals.setdefault("/bela/personal/", {})
    svc.agents["edit:bela"] = {"timezone": "Europe/London", "person": "bela", "editor": True, "busy": {}, "read": {}, "full": own}
    svc.agents["bela"] = {"timezone": "Europe/London", "person": "bela", "busy": {}, "read": {}, "full": own}
    svc.agents["edit:gary"] = {"timezone": "Europe/London", "person": "gary", "editor": True, "busy": {}, "read": {},
                               "full": {"personal": {"path": "/gary/personal/", "label": "Your own calendar"}, "trips": entry}}
    svc.add_event("edit:bela", "trips", "Rome", "2026-11-21 09:00")
    svc.add_event("edit:gary", "trips", "Train", "2026-11-22 09:00")          # shared with him: his to change too
    svc.add_event("edit:bela", "trips", "Yoga", "2026-11-23 09:00", repeat="weekly")
    listed = {c["name"]: c for c in svc.calendars("edit:gary")["calendars"]}
    assert listed["trips"]["extra"] is True and "mine" not in listed["trips"]
    assert listed["trips"]["shared"] is True                                  # shared with him: its alerts ring him too
    assert {c["name"]: c for c in svc.calendars("edit:bela")["calendars"]}["trips"]["mine"] is True
    assert "shared" not in {c["name"]: c for c in svc.calendars("edit:bela")["calendars"]}["trips"]
    from gateway import home
    seen = {c["key"]: c for c in home.listed_calendars(svc.calendars("edit:gary"))}
    assert seen["trips"]["shared"] is True and "shared" not in seen["personal"]       # passed on to calendar_alerts
    for who in ("edit:gary", "bela", "gary"):                                  # not theirs, or an agent
        with pytest.raises(cs.Refused, match="Only the person who made it"):
            svc.empty_calendar(who, "trips")
    with pytest.raises(cs.Refused):
        svc.empty_calendar("edit:bela", "personal")                           # never a calendar that is not an added type
    assert svc.empty_calendar("edit:bela", "trips", peek=True) == {"calendar": "trips", "events": 3}
    assert len(svc.dav.cals["/bela/trips/"]) == 3
    for bad in ("trips", "birthdays", "nope"):
        with pytest.raises(cs.Refused):
            svc.empty_calendar("edit:bela", "trips", to=bad)
    assert svc.empty_calendar("edit:bela", "trips", to="personal") == {"calendar": "trips", "events": 3, "moved_to": "personal"}
    assert svc.dav.cals["/bela/trips/"] == {}
    titles = sorted(e["title"] for e in svc.list_events("edit:bela", "2026-11-21", "2026-11-23")["events"] if e["calendar"] == "personal")
    assert titles == ["Rome", "Train", "Yoga"]
    svc.add_event("edit:bela", "trips", "Again", "2026-11-24 09:00")
    assert svc.empty_calendar("edit:bela", "trips") == {"calendar": "trips", "events": 1, "deleted": True}
    assert svc.dav.cals["/bela/trips/"] == {}


# ── 7 Dec review ──────────────────────────────────────────────────────────────────────────────────────────

def test_a_weekly_class_keeps_its_time_when_the_clocks_change(dsvc):
    """Written in UTC, an 18:00 class made in December came at 19:00 from the end of March."""
    added = dsvc.add_event("gary", "personal", "Class", "2026-12-08 18:00", repeat="weekly")["added"]
    (ics, _), = dsvc.dav.cals["/gary/personal/"].values()
    assert "DTSTART;TZID=Europe/London:20261208T180000" in ics and "BEGIN:VTIMEZONE" in ics
    summer = dsvc.list_events("gary", "2027-06-01", "2027-06-08")["events"]
    assert [e["start"] for e in summer] == ["2027-06-01 18:00", "2027-06-08 18:00"]
    # moved on the Calendar screen (the one opened, to 19:00): still the person's time all year
    dsvc.update_event("edit:gary", added["id"], start="2027-06-01 19:00", occurrence="2027-06-01 18:00")
    assert [e["start"] for e in dsvc.list_events("gary", "2026-12-08")["events"]] == ["2026-12-08 19:00"]
    assert [e["start"] for e in dsvc.list_events("gary", "2027-06-01")["events"]] == ["2027-06-01 19:00"]
    # a one-off made to repeat, too
    one = dsvc.add_event("gary", "personal", "Piano", "2026-12-09 17:00")["added"]
    dsvc.update_event("gary", one["id"], repeat="weekly")
    assert [e["start"] for e in dsvc.list_events("gary", "2027-06-02")["events"]] == ["2027-06-02 17:00"]


def test_a_phone_series_renamed_on_the_calendar_screen_keeps_its_zone_and_odd_dates(dsvc):
    dsvc.dav.put("/gary/personal/p.ics", vcal(
        "UID:p\r\nDTSTART;TZID=Europe/London:20261208T180000\r\n"
        "DTEND;TZID=Europe/London:20261208T190000\r\nRRULE:FREQ=WEEKLY\r\nEXDATE;TZID=Europe/London:20270608T180000\r\n"
        "SUMMARY:Choir\r\n", "UID:p\r\nRECURRENCE-ID;TZID=Europe/London:20270615T180000\r\n"
        "DTSTART;TZID=Europe/London:20270616T180000\r\nDTEND;TZID=Europe/London:20270616T190000\r\nSUMMARY:Choir\r\n"))
    june = lambda: [e["start"] for e in dsvc.list_events("gary", "2027-06-01", "2027-06-22")["events"]]  # noqa: E731
    before = june()
    assert before == ["2027-06-01 18:00", "2027-06-16 18:00", "2027-06-22 18:00"]
    dsvc.update_event("edit:gary", "personal/p.ics", title="Choir practice", alert=30)
    assert june() == before
    (ics, _) = dsvc.dav.cals["/gary/personal/"]["p.ics"]
    assert "DTSTART;TZID=Europe/London:20261208T180000" in ics
    # a summer one opened and saved as it is: nothing moves, nothing is lost
    dsvc.update_event("edit:gary", "personal/p.ics", title="Choir", start="2027-06-22 18:00", end="2027-06-22 19:00",
                      occurrence="2027-06-22 18:00")
    assert june() == before


def test_an_older_utc_series_saved_as_it_is_does_not_move(dsvc):
    # Made before 7 Dec: 18:00Z in December shows at 19:00 in June. Opened there and saved unchanged: left as it was.
    dsvc.dav.put("/gary/personal/u.ics", vcal(
        "UID:u\r\nDTSTART:20261208T180000Z\r\nDTEND:20261208T190000Z\r\nRRULE:FREQ=WEEKLY\r\n"
        "EXDATE:20270608T180000Z\r\nSUMMARY:Gym\r\n"))
    june = lambda: [e["start"] for e in dsvc.list_events("gary", "2027-06-01", "2027-06-15")["events"]]  # noqa: E731
    assert june() == ["2027-06-01 19:00", "2027-06-15 19:00"]
    dsvc.update_event("edit:gary", "personal/u.ics", title="Gym", start="2027-06-01 19:00", occurrence="2027-06-01 19:00")
    assert june() == ["2027-06-01 19:00", "2027-06-15 19:00"]
    assert [e["start"] for e in dsvc.list_events("gary", "2026-12-08")["events"]] == ["2026-12-08 18:00"]


def test_an_email_is_not_taken_for_something_else_already_in_the_calendar(dsvc):
    """A one-word event ("Work", a birthday, someone else's "Dentist") swallowed a new email's event that day."""
    dsvc.agents["gary"]["full"]["birthdays"] = {"path": "/household/birthdays/", "label": "Birthdays"}
    dsvc.dav.cals["/household/birthdays/"] = {}
    dsvc.agents["gary"]["read"] = {"bela": {"path": "/bela/personal/", "label": "Béla"}}
    dsvc.add_birthday("gary", "Sam", "2000-12-12")
    dsvc.add_event("gary", "personal", "Work", "2026-12-12 09:00", "2026-12-12 17:00")
    dsvc.dav.put("/bela/personal/d.ics", cs.build_event("d@x", "Dentist", dt.datetime(2026, 12, 12, 10, tzinfo=LONDON),
                                                        dt.datetime(2026, 12, 12, 11, tzinfo=LONDON), False))
    for title, when in (("Sam's birthday party at the pizza place", "2026-12-12 19:00"),
                        ("Work Christmas drinks", "2026-12-12 18:00"), ("Dentist appointment for Gary", "2026-12-12 14:00")):
        assert "draft" in dsvc.propose_event("gary", "personal", title, when, source="email"), title
    # the same thing, told again, is still found
    assert "already" in dsvc.propose_event("gary", "personal", "Work", "2026-12-12 09:00", "2026-12-12 17:00")
    assert not cs.same_event("Work", "Work Christmas drinks", "2026-12-12 09:00", "2026-12-12 18:00")
    assert cs.same_event("Work", "Work shift", "2026-12-12 09:00", "2026-12-12 09:00")
    assert cs.same_event("Dentist check-up", "Dentist check-up reminder")


def test_an_event_added_on_the_calendar_screen_leaves_the_drafts_alone(dsvc):
    """An open 'Christmas market' draft was marked added when the person added 'Christmas dinner' that day."""
    d = dsvc.propose_event("gary", "personal", "Christmas market", "2026-12-20", source="email")["draft"]
    out = dsvc.add_event("edit:gary", "personal", "Christmas dinner", "2026-12-20 19:00")
    assert "drafts_closed" not in out and [x["id"] for x in dsvc.list_drafts("gary")["drafts"]] == [d["id"]]
    told = dsvc.add_event("gary", "personal", "Christmas market trip", "2026-12-20 10:00")     # an agent: told which
    assert told["drafts_closed"] == [d["id"]] and "'Christmas market'" in told["note"]


def test_a_zone_vobject_took_from_pytz_is_replaced_by_a_real_one():
    # A TZID read without its VTIMEZONE is looked up in pytz, which vobject keeps; its repeats miss the clock changes.
    pytz = pytest.importorskip("pytz")
    from vobject.icalendar import getTzid, registerTzid
    registerTzid("Europe/Paris", pytz.timezone("Europe/Paris"))
    cs.vtimezone(ZoneInfo("Europe/Paris"))
    assert not hasattr(getTzid("Europe/Paris", False), "localize")



def _rpc(svc, agent, name, args):
    import json as _json
    r = cs.handle_rpc(svc, agent, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": name, "arguments": args}})["result"]
    assert not r.get("isError"), r
    return _json.loads(r["content"][0]["text"])


def test_a_date_the_agent_is_sure_of_goes_straight_in_8_dec(dsvc):
    """8 Dec: "the agents can add it in without me having to confirm, unless they are unsure"."""
    out = _rpc(dsvc, "gary", "propose_event", {"calendar": "personal", "title": "Property inspection",
                                               "start": "2026-12-03 11:30", "source": "email from the agent",
                                               "sender": "lettings@agent.example"})
    assert out["automatic"] and out["added"]["title"] == "Property inspection" and "ADDED" in out["note"]
    assert _events(dsvc, "2026-12-03") == ["Property inspection"]
    out = _rpc(dsvc, "gary", "propose_event", {"calendar": "personal", "title": "Gig", "start": "2026-12-05",
                                               "source": "email from a venue", "sender": "news@venue.example",
                                               "unsure": "may be an advert"})
    assert out["draft"]["status"] == "open" and "NOT added" in out["note"] and _events(dsvc, "2026-12-05") == []


def test_one_senders_two_titles_for_one_appointment_are_one_8_dec(dsvc):
    a = dsvc.propose_event("gary", "personal", "Annual property inspection", "2026-12-03 11:30",
                           source="email", sender="lettings@agent.example")
    b = dsvc.propose_event("gary", "personal", "Property inspection (agency)", "2026-12-03 11:30",
                           end="2026-12-03 14:30", source="email", sender="lettings@agent.example")
    assert "draft" in a and ("updated" in b or "already" in b), b
    # two deadlines on one date from one sender stay two
    c = dsvc.propose_event("gary", "personal", "First certificate exam expires", "2026-12-04",
                           source="email", sender="exams@board.example")
    d = dsvc.propose_event("gary", "personal", "Second certificate exam expires", "2026-12-04",
                           source="email", sender="exams@board.example")
    assert "draft" in c and "draft" in d
