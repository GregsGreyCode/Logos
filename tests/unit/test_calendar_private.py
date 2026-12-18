"""Private events: the "Private" tick on an event in a person's own calendar (CLASS:PRIVATE), and what each viewer gets of
it (gateway/calendar_service.py): the owner and their agent the event, marked; everyone else of the household only a
"Busy" block with the time; nothing derived from it (free time, history, logs, drafts, alerts, energy) says more."""
import datetime as dt
import json
import urllib.parse

import pytest

from gateway import calendar_alerts, calendar_service as cs, home
from tests.unit.test_calendar_service import FakeDAV

NOW = dt.datetime(2026, 11, 18, 12, 0, tzinfo=dt.timezone.utc)
GARY = {"path": "/gary/personal/", "label": "Gary's own calendar"}
BELA = {"path": "/bela/personal/", "label": "Béla's own calendar"}
HOUSE = {"path": "/household/calendar/", "label": "Household"}
TITLE = "Surprise party for Bela"
PLACE = "Example Clinic"
NOTE = "Hide the cake"
BUSY_KEYS = {"who", "busy_from", "busy_until"}
LAZY = dict(timezone="Europe/London", busy={})


class Dav(FakeDAV):
    """The fake calendar server, answering a missing event in the real server's words and with this module's Refused."""

    def get(self, path):
        try:
            return super().get(path)
        except Exception:
            raise cs.Refused(cs.NO_SUCH_EVENT)


@pytest.fixture
def logs():
    return []


@pytest.fixture
def svc(logs):
    a = {
        "gary": {"token": "tg", **LAZY, "person": "gary", "full": {"personal": GARY, "household": HOUSE}, "read": {"bela": {"path": "/bela/personal/", "label": "Béla"}}},
        "bela": {"token": "tb", **LAZY, "person": "bela", "full": {"personal": BELA, "household": HOUSE}, "read": {"gary": {"path": "/gary/personal/", "label": "Gary"}}},
        # the household agent: Household in full, each person's own calendar read (the service sees it as no one's)
        "household": {"token": "th", **LAZY, "household_agent": True, "full": {"household": HOUSE},
                      "read": {"gary": {"path": "/gary/personal/", "label": "Gary"}, "bela": {"path": "/bela/personal/", "label": "Béla"}}},
        "sam": {"token": "ts", **LAZY, "person": "sam", "full": {"household": HOUSE},
                "busy": {"gary": {"paths": ["/gary/personal/"], "label": "Gary"}}},
        "edit:gary": {"timezone": "Europe/London", "person": "gary", "editor": True, "busy": {}, "read": {},
                      "full": {"personal": GARY, "household": HOUSE, "bela": {"path": "/bela/personal/", "label": "Béla"}}},
        "edit:bela": {"timezone": "Europe/London", "person": "bela", "editor": True, "busy": {}, "read": {},
                      "full": {"personal": BELA, "household": HOUSE, "gary": {"path": "/gary/personal/", "label": "Gary"}}},
        "person:gary": {"timezone": "Europe/London", "read_only": True, "busy": {}, "read": {},
                        "full": {"personal": GARY, "household": HOUSE, "bela": {"path": "/bela/personal/", "label": "Béla"}}},
        "person:bela": {"timezone": "Europe/London", "read_only": True, "busy": {}, "read": {},
                        "full": {"personal": BELA, "household": HOUSE, "gary": {"path": "/gary/personal/", "label": "Gary"}}},
    }
    people = {"gary": {"label": "Gary", "timezone": "Europe/London", "own": "/gary/personal/", "shared": ["/household/calendar/"]},
              "bela": {"label": "Béla", "timezone": "Europe/London", "own": "/bela/personal/", "shared": ["/household/calendar/"]}}
    return cs.Service(Dav(), a, log=logs.append, clock=lambda: NOW, people=people)


def add_private(svc, start="2026-11-21 19:00", **kw):
    return svc.add_event("gary", "personal", TITLE, start, location=PLACE, notes=NOTE, private=True, **kw)["added"]


def key(event_id):
    return urllib.parse.quote(event_id.split("/", 1)[1])


def stored(svc, event_id):
    return svc.dav.cals["/gary/personal/"][key(event_id)][0]


OTHERS = ["bela", "household", "person:bela", "edit:bela"]
OWNERS = ["gary", "edit:gary", "person:gary"]


# ── the property in the file ─────────────────────────────────────────────────────────────────────────────────

def test_the_tick_is_the_standard_class_property_and_comes_back(svc):
    added = add_private(svc)
    assert added["private"] is True
    assert "CLASS:PRIVATE" in stored(svc, added["id"]).split("\r\n")
    ev = cs.events_in(stored(svc, added["id"]))[0]
    assert ev["private"] is True
    plain = svc.add_event("gary", "personal", "Dentist", "2026-11-21 10:00")["added"]
    assert "CLASS" not in stored(svc, plain["id"]) and cs.events_in(stored(svc, plain["id"]))[0]["private"] is False


@pytest.mark.parametrize("value,private", [("PRIVATE", True), ("CONFIDENTIAL", True), ("private", True), (" Confidential ", True),
                                           ("X-SECRET", True), ("PUBLIC", False), ("public", False), ("", True)])
def test_an_event_a_phone_made_private_is_private_here(svc, value, private):
    ics = cs.build_event("p1@x", "Phone made", dt.datetime(2026, 11, 21, 19, tzinfo=dt.timezone.utc),
                         dt.datetime(2026, 11, 21, 20, tzinfo=dt.timezone.utc), False, now=NOW).replace(
        "SUMMARY:Phone made", f"SUMMARY:Phone made\r\nCLASS:{value}")
    assert cs.events_in(ics)[0]["private"] is private


def test_unticking_removes_the_property_and_ticking_adds_it(svc):
    plain = svc.add_event("gary", "personal", "Dentist", "2026-11-21 10:00")["added"]
    assert svc.update_event("gary", plain["id"], private=True)["updated"]["private"] is True
    assert "CLASS:PRIVATE" in stored(svc, plain["id"])
    out = svc.update_event("gary", plain["id"], private=False)
    assert "private" not in out["updated"] and "CLASS" not in stored(svc, plain["id"])
    svc.update_event("gary", plain["id"], title="Dentist 2")                 # a change that does not say leaves it as it is
    svc.update_event("gary", plain["id"], private="true")
    svc.update_event("gary", plain["id"], title="Dentist 3")
    assert "CLASS:PRIVATE" in stored(svc, plain["id"])
    # a phone's CONFIDENTIAL is also taken off by unticking
    svc.dav.cals["/gary/personal/"][key(plain["id"])] = (stored(svc, plain["id"]).replace("CLASS:PRIVATE", "CLASS:CONFIDENTIAL"), '"9"')
    svc.update_event("gary", plain["id"], private=False)
    assert "CLASS" not in stored(svc, plain["id"])


def test_only_an_event_in_ones_own_calendar_can_be_private(svc):
    with pytest.raises(cs.Refused, match="own calendar"):
        svc.add_event("gary", "household", "Bins", "2026-11-21 07:00", private=True)
    with pytest.raises(cs.Refused, match="own calendar"):
        svc.add_event("edit:bela", "gary", "On Gary's", "2026-11-21 07:00", private=True)     # another person's calendar, from the screen
    hh = svc.add_event("gary", "household", "Bins", "2026-11-21 07:00")["added"]
    with pytest.raises(cs.Refused, match="own calendar"):
        svc.update_event("gary", hh["id"], private=True)
    assert "CLASS" not in svc.dav.cals["/household/calendar/"][key(hh["id"])][0]
    # a CLASS a phone wrote on a Household event means nothing there: everyone sees it
    ics = svc.dav.cals["/household/calendar/"][key(hh["id"])][0].replace("SUMMARY:Bins", "SUMMARY:Bins\r\nCLASS:PRIVATE")
    svc.dav.cals["/household/calendar/"][key(hh["id"])] = (ics, '"7"')
    got = svc.list_events("bela", "2026-11-21")
    assert [e["title"] for e in got["events"]] == ["Bins"] and "private" not in got["events"][0]


def test_a_reminder_cannot_be_private_and_the_refusal_says_so(svc):
    with pytest.raises(cs.Refused, match="reminder cannot be private"):
        svc.add_event("gary", "personal", "Call school", "2026-11-21 09:00", reminder=True, private=True)
    assert not svc.dav.cals.get("/gary/personal/")                                  # nothing was written
    added = svc.add_event("gary", "personal", "Call school", "2026-11-21 09:00", reminder=True)["added"]
    assert "CLASS" not in stored(svc, added["id"]) and "private" not in added


def test_any_class_line_counts_not_only_the_first_and_one_inside_the_event_too():
    mk = lambda extra: cs.build_event("p1@x", "t", dt.datetime(2026, 11, 21, 19, tzinfo=dt.timezone.utc),
                                      dt.datetime(2026, 11, 21, 20, tzinfo=dt.timezone.utc), False, now=NOW).replace("SUMMARY:t", "SUMMARY:t" + extra)
    assert cs.events_in(mk("\r\nCLASS:PUBLIC\r\nCLASS:CONFIDENTIAL"))[0]["private"] is True
    assert cs.events_in(mk("\r\nCLASS;X-A=b:PUBLIC\r\nCLASS:PRIVATE"))[0]["private"] is True
    assert cs.events_in(mk("\r\nCLASS:PUBLIC"))[0]["private"] is False
    nested = mk("").replace("END:VEVENT", "BEGIN:VALARM\r\nACTION:DISPLAY\r\nTRIGGER:-PT5M\r\nCLASS:PRIVATE\r\nEND:VALARM\r\nEND:VEVENT")
    assert cs.events_in(nested)[0]["private"] is True


def test_moving_a_private_event_to_a_shared_calendar_needs_it_made_public_first(svc):
    added = add_private(svc)
    with pytest.raises(cs.Refused, match="not private"):
        svc.update_event("gary", added["id"], calendar="household")
    moved = svc.update_event("gary", added["id"], calendar="household", private=False)["updated"]
    assert moved["calendar"] == "household" and "private" not in moved
    assert "CLASS" not in svc.dav.cals["/household/calendar/"][key(moved["id"])][0]


# ── who sees what ─────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("who", OWNERS)
def test_the_owner_and_their_agent_get_the_event_marked_private(svc, who):
    add_private(svc)
    out = svc.list_events(who, "2026-11-21")
    assert [(e["title"], e["location"], e["notes"], e["private"]) for e in out["events"]] == [(TITLE, PLACE, NOTE, True)]
    assert "busy" not in out


@pytest.mark.parametrize("who", OTHERS)
def test_everyone_else_of_the_household_gets_a_time_block_and_nothing_else(svc, who):
    added = add_private(svc)
    svc.add_event("gary", "personal", "Dentist", "2026-11-21 10:00")              # a public one, for contrast
    out = svc.list_events(who, "2026-11-21")
    assert [e["title"] for e in out["events"]] == ["Dentist"]                       # the private one is not an event here
    assert len(out["busy"]) == 1
    block = out["busy"][0]
    assert set(block) == BUSY_KEYS                                                  # the whole key set: nothing more
    assert block["busy_from"] == "2026-11-21 19:00" and block["busy_until"] == "2026-11-21 20:00"
    assert block["who"] in ("Gary", "Gary's own calendar")
    text = json.dumps(out, ensure_ascii=False)
    uid = added["id"].split("/", 1)[1].split(".ics")[0]
    for secret in (TITLE, "Surprise", PLACE, NOTE, uid, "CLASS", "PRIVATE"):
        assert secret not in text


def test_a_busy_only_agent_still_gets_the_same_block(svc):
    add_private(svc)
    out = svc.list_events("sam", "2026-11-21")
    assert out["events"] == [] and [set(b) for b in out["busy"]] == [BUSY_KEYS]


@pytest.mark.parametrize("who", OTHERS)
def test_a_private_event_still_counts_as_busy_time(svc, who):
    add_private(svc, start="2026-11-21 10:00")
    free = svc.find_free_time(who, "2026-11-21", "2026-11-21", 60, "09:00", "12:00")
    assert free["free"] and all(not (x["from"] < "2026-11-21 11:00" and x["until"] > "2026-11-21 10:00") for x in free["free"])
    assert TITLE not in json.dumps(free)


def test_every_occurrence_of_a_repeating_private_event_is_busy_for_others(svc):
    ics = cs.build_event("r1@x", TITLE, dt.datetime(2026, 11, 20, 18, tzinfo=dt.timezone.utc), dt.datetime(2026, 11, 20, 19, tzinfo=dt.timezone.utc),
                         False, PLACE, NOTE, NOW, rrule="FREQ=WEEKLY;COUNT=4", private=True)
    svc.dav.cals["/gary/personal/"]["r1@x.ics"] = (ics, '"1"')
    mine = svc.list_events("gary", "2026-11-20", "2026-12-12")
    assert len(mine["events"]) == 4 and all(e["private"] and e["repeats"] for e in mine["events"])
    for who in OTHERS:
        out = svc.list_events(who, "2026-11-20", "2026-12-12")
        assert out["events"] == [] and len(out["busy"]) == 4 and all(set(b) == BUSY_KEYS for b in out["busy"])
        assert TITLE not in json.dumps(out)


def test_a_private_change_to_one_date_of_a_public_series_is_busy_alone_and_a_private_series_hides_its_changes(svc):
    base = cs.build_event("s1@x", "Choir", dt.datetime(2026, 11, 20, 18, tzinfo=dt.timezone.utc), dt.datetime(2026, 11, 20, 19, tzinfo=dt.timezone.utc),
                          False, "", "", NOW, rrule="FREQ=WEEKLY;COUNT=3")
    override = ("BEGIN:VEVENT\r\nUID:s1@x\r\nDTSTAMP:20261101T000000Z\r\nRECURRENCE-ID:20261127T180000Z\r\nDTSTART:20261127T200000Z\r\n"
                "DTEND:20261127T210000Z\r\nSUMMARY:Secret rehearsal\r\nCLASS:PRIVATE\r\nEND:VEVENT\r\n")
    svc.dav.cals["/gary/personal/"]["s1@x.ics"] = (base.replace("END:VCALENDAR", override + "END:VCALENDAR"), '"1"')
    out = svc.list_events("bela", "2026-11-20", "2026-12-05")
    assert sorted(e["start"] for e in out["events"]) == ["2026-11-20 18:00", "2026-12-04 18:00"]      # the public dates
    assert [b["busy_from"] for b in out["busy"]] == ["2026-11-27 20:00"] and "Secret" not in json.dumps(out)
    # the series private, a change to one date public by itself: still hidden
    priv = base.replace("RRULE:FREQ=WEEKLY;COUNT=3", "RRULE:FREQ=WEEKLY;COUNT=3\r\nCLASS:PRIVATE")
    svc.dav.cals["/gary/personal/"]["s1@x.ics"] = (priv.replace("END:VCALENDAR", override.replace("CLASS:PRIVATE\r\n", "") + "END:VCALENDAR"), '"2"')
    svc.cache.forget("/gary/personal/")
    out = svc.list_events("bela", "2026-11-20", "2026-12-05")
    assert out["events"] == [] and len(out["busy"]) == 3 and "Secret" not in json.dumps(out)


# ── changing one ─────────────────────────────────────────────────────────────────────────────────────────

def test_nobody_but_the_owner_can_open_change_or_cancel_a_private_event(svc, logs):
    added = add_private(svc)
    eid = added["id"].split("/", 1)[1]
    # the person on the Calendar screen, in someone else's calendar: refused in the words of an event that is not there
    with pytest.raises(cs.Refused) as e1:
        svc.update_event("edit:bela", "gary/" + eid, title="Gone")
    with pytest.raises(cs.Refused) as e2:
        svc.cancel_event("edit:bela", "gary/" + eid)
    with pytest.raises(cs.Refused) as e3:
        svc.update_event("edit:bela", "gary/" + eid, private=False)
    with pytest.raises(cs.Refused) as missing:
        svc.cancel_event("edit:bela", "gary/nothing@x.ics")
    assert str(e1.value) == str(e2.value) == str(e3.value) == str(missing.value)
    # the agents that only see it as busy have no calendar to change it in at all
    for agent in ("bela", "household", "sam"):
        with pytest.raises(cs.Refused) as r:
            svc.cancel_event(agent, "gary/" + eid)
        assert TITLE not in str(r.value) and "private" not in str(r.value).lower()
    assert "CLASS:PRIVATE" in stored(svc, added["id"]) and TITLE in stored(svc, added["id"])
    # a public event of theirs is still open to the person on the Calendar screen, as before
    plain = svc.add_event("gary", "personal", "Dentist", "2026-11-21 10:00")["added"]
    assert svc.update_event("edit:bela", "gary/" + plain["id"].split("/", 1)[1], title="Dentist!")["updated"]["title"] == "Dentist!"
    # the owner changes and cancels theirs
    assert svc.update_event("edit:gary", added["id"], start="2026-11-21 20:00")["updated"]["private"] is True
    svc.cancel_event("gary", added["id"])


def test_another_persons_agent_cannot_set_or_clear_it(svc):
    with pytest.raises(cs.Refused):
        svc.add_event("bela", "gary", "x", "2026-11-21", private=True)            # not a calendar it can change at all
    added = add_private(svc)
    with pytest.raises(cs.Refused):
        svc.update_event("bela", added["id"], private=False)


# ── everything derived ───────────────────────────────────────────────────────────────────────────────────

def test_history_keeps_no_title_of_a_private_event_and_only_its_owner_reads_the_line(svc):
    added = add_private(svc)
    svc.update_event("gary", added["id"], title="Renamed secret", start="2026-11-21 20:00")
    svc.cancel_event("gary", added["id"])
    mine = svc.history("edit:gary")["history"]
    assert [h["action"] for h in mine] == ["removed", "changed", "added"] and {h["title"] for h in mine} == {"A private event"}
    assert not any(h.get("was") or h.get("start") for h in mine)
    assert svc.history("edit:bela")["history"] == [] and svc.history("household")["history"] == []
    rows = svc.drafts.run("SELECT * FROM history")
    assert TITLE not in json.dumps([dict(r) for r in rows]) and "Renamed" not in json.dumps([dict(r) for r in rows])
    # a public event's line is read by both, as before
    svc.add_event("gary", "personal", "Dentist", "2026-11-22 10:00")
    assert [h["title"] for h in svc.history("edit:bela")["history"]] == ["Dentist"]


def test_nothing_about_a_private_event_reaches_the_logs(svc, logs):
    added = add_private(svc)
    svc.list_events("gary", "2026-11-21")
    svc.list_events("bela", "2026-11-21")
    svc.find_free_time("household", "2026-11-21", "2026-11-21")
    svc.update_event("gary", added["id"], title="Renamed secret", location="Elsewhere")
    with pytest.raises(cs.Refused):
        svc.update_event("edit:bela", added["id"], title="x")
    svc.cancel_event("gary", added["id"])
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "update_event", "arguments": {"id": added["id"], "title": "x"}}}
    cs.handle_rpc(svc, "edit:bela", rpc)
    text = "\n".join(logs)
    for secret in (TITLE, "Surprise", PLACE, NOTE, "Renamed", "Elsewhere"):
        assert secret not in text
    assert logs                                                                       # it did log (ids and counts)


def test_energy_counts_for_the_owner_and_never_for_others_own_calendar(svc):
    svc.drafts.run("INSERT INTO energy (person, settings, changed, by) VALUES (?, ?, ?, ?)",
                   ("gary", json.dumps({"on": True}), 0, "gary"))
    add_private(svc, energy="big")
    lo, hi = dt.date(2026, 11, 16), dt.date(2026, 11, 29)
    assert [o["title"] for o in svc._outings("gary", "gary", lo, hi)] == [TITLE]
    assert svc._outings("bela", "gary", lo, hi, shared_only=True) == []                      # what others may know of anyone's load
    out = svc.energy_load("bela", "2026-11-21", person="gary")
    assert TITLE not in json.dumps(out)


def test_a_draft_from_email_is_not_private_unless_the_person_said_so(svc):
    got = svc.propose_event("gary", "personal", "Dentist check-up", "2026-11-25 10:00", source="email", sure=True)["added"]
    assert "CLASS" not in stored(svc, got["id"]) and "private" not in got
    got = svc.propose_event("gary", "personal", "Therapy", "2026-11-26 10:00", source="your words", private=True, sure=True)["added"]
    assert got["private"] is True and "CLASS:PRIVATE" in stored(svc, got["id"])
    drafted = svc.propose_event("gary", "personal", "Interview", "2026-11-27 10:00", source="email", private=True, sure=False)["draft"]
    assert "CLASS" not in "".join(v[0] for v in svc.dav.cals["/gary/personal/"].values() if "Interview" in v[0])
    added = svc.accept_draft("gary", drafted["id"])["added"]
    assert "CLASS:PRIVATE" in stored(svc, added["id"])
    with pytest.raises(cs.Refused):
        svc.propose_event("gary", "household", "Party", "2026-11-28 10:00", source="x", private=True, sure=True)


class Bridge:
    """The gateway's own code (home.py, calendar_alerts.py, dashboard_api.py, household_words_api.py) over the real service:
    each person's read-only key is their own agent key, as calendar_host hands them out."""
    KEYS = {"t-gary": "person:gary", "t-bela": "person:bela", "t-sam": "sam", "t-edit-bela": "edit:bela"}

    def __init__(self, svc, monkeypatch):
        from gateway import calendar_host
        bridge = self

        class Host:
            def __init__(self, rt):
                pass

            def token_for(self, name):
                return ""

            def reader_token(self, name, kind=""):
                return {"gary": "t-gary", "bela": "t-bela", "sam": "t-sam"}.get(name, "") if not kind else ""

            def service_url(self):
                return "http://svc/mcp"
        self.calls = []
        monkeypatch.setattr(calendar_host, "CalendarHost", Host)
        monkeypatch.setattr(calendar_host, "uses_calendar", lambda d: True)
        monkeypatch.setattr(home, "today_in", lambda tz, now=None: dt.date(2026, 11, 18))
        monkeypatch.setattr(home, "_post", self.post)
        self.svc = svc

    def post(self, url, body, token):
        req = json.loads(body)["params"]
        self.calls.append((token, req["name"]))
        agent = self.KEYS[token]
        got = getattr(self.svc, {"list_calendars": "calendars"}.get(req["name"], req["name"]))(agent, **req["arguments"])
        return {"result": {"content": [{"type": "text", "text": json.dumps(got)}]}}


def test_alerts_are_for_the_owner_only_by_the_real_path(svc, monkeypatch):
    add_private(svc, alert=30)
    bridge = Bridge(svc, monkeypatch)
    agents = lambda user: {"x": {"owners": [user], "definition": {"timezone": "Europe/London"}}}
    # the real events_for of calendar_alerts, for each person, reading with their own key
    tz = dt.timezone.utc
    since = dt.datetime(2026, 11, 21, 18, 20, tzinfo=tz).timestamp()
    now = dt.datetime(2026, 11, 21, 18, 40, tzinfo=tz).timestamp()
    monkeypatch.setattr(home, "today_in", lambda tz_, now_=None: dt.date(2026, 11, 20))
    mine, tz_g, own_types = calendar_alerts.events_for(object(), agents("gary"), "gary", now)
    ring = calendar_alerts.due(mine, "gary", since, now, tz_g, tuple(own_types))
    assert [ev["title"] for _, ev, _ in ring] == [TITLE]                                  # the owner is alerted
    theirs, tz_b, types_b = calendar_alerts.events_for(object(), agents("bela"), "bela", now)
    assert theirs == [] and calendar_alerts.due(theirs, "bela", since, now, tz_b, tuple(types_b)) == []
    # and even handed the busy block itself, nothing rings for anyone else
    busy_only = home.calendar_range(object(), "x", {"timezone": "Europe/London"}, "bela", "2026-11-20", "2026-11-22")
    assert busy_only["events"] == [] and len(busy_only["busy"]) == 1
    assert calendar_alerts.due(busy_only["events"] + [{"id": "b", "busy": True, "calendar": "gary", "title": "Busy", "alert": 30,
                                                       "start": "2026-11-21 19:00", "end": "2026-11-21 20:00"}], "bela", since, now, tz_b) == []
    assert {t for t, _ in bridge.calls} == {"t-gary", "t-bela"}


def test_home_the_calendar_screen_and_the_widgets_get_no_title_for_another_person(svc, monkeypatch):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api as d
    add_private(svc, start="2026-11-19 19:00")
    add_private(svc, start="2026-11-25 19:00")
    Bridge(svc, monkeypatch)
    definition = {"timezone": "Europe/London"}
    today = home.calendar_today(object(), "x", definition, "bela")
    coming = home.calendar_coming(object(), "x", definition, "bela")
    rng = home.calendar_range(object(), "x", definition, "bela", "2026-11-01", "2026-11-30")
    for out in (today, coming, rng):
        assert TITLE not in json.dumps(out) and PLACE not in json.dumps(out) and NOTE not in json.dumps(out)
    assert today["events"] == [] and [set(b) for b in today["busy"]] == [BUSY_KEYS]
    assert len(rng["busy"]) == 2 and [set(b) for b in rng["busy"]] == [BUSY_KEYS] * 2
    # its owner reads it from the same functions
    mine = home.calendar_range(object(), "x", definition, "gary", "2026-11-01", "2026-11-30")
    assert [e["title"] for e in mine["events"]] == [TITLE, TITLE] and all(e["private"] for e in mine["events"])
    # the route the Calendar screen, the Month widget and the next widget read, for each person
    user = {"name": "bela"}
    monkeypatch.setattr(d, "_user", lambda r: {"id": "u", "username": user["name"], "display_name": user["name"], "role": "user"})

    async def visible(request, username):
        return {"x": {"owners": [username], "definition": definition}}
    monkeypatch.setattr(d, "_visible_agents", visible)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: object())
    monkeypatch.setattr(home, "changeable", lambda rt, username, post=None: None)

    async def run(name):
        user["name"] = name
        app = web.Application()
        app.router.add_get("/api/v2/calendar", d.handle_calendar)
        async with TestClient(TestServer(app)) as c:
            r = await c.get("/api/v2/calendar?start=2026-11-01&end=2026-11-30")
            return await r.text()
    seen_by_bela = asyncio.run(run("bela"))
    assert "Surprise party" not in seen_by_bela and PLACE not in seen_by_bela and "private" not in seen_by_bela
    assert '"busy"' in seen_by_bela and "busy_from" in seen_by_bela
    mine_text = asyncio.run(run("gary"))
    assert "Surprise party" in mine_text and PLACE in mine_text


def test_nothing_a_widget_or_the_voice_words_get_from_the_calendar_has_a_private_word(svc, monkeypatch):
    from gateway import household_words_api as hwa
    add_private(svc, start="2026-11-19 19:00")
    svc.add_event("gary", "personal", "Dentist", "2026-11-20 10:00", location="Zorbel Surgery")
    Bridge(svc, monkeypatch)
    got = hwa.calendar_events(object(), ["gary", "bela"], today=dt.date(2026, 11, 18))
    assert [(u, e["title"]) for u, e in got if u == "gary"] == [("gary", "Dentist")]            # gary's own read: the public one only
    names = [n for _, e in got for n in hwa.event_names(e)]
    assert ("Zorbel", "place") in names or ("Surgery", "place") in names                         # a public place still counts
    assert not any(w in ("Example", "Clinic", "Hall") for w, _ in names)
    assert PLACE not in json.dumps([e for _, e in got])
    # bela reads gary's calendar too, and only ever sees the block
    assert all(TITLE not in json.dumps(e) for u, e in got if u == "bela")


def test_the_one_read_hides_another_persons_private_event_for_every_path(svc):
    add_private(svc, start="2026-11-21 19:00")
    a, b = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc), dt.datetime(2026, 11, 23, tzinfo=dt.timezone.utc)
    own = svc._read("gary", ["/gary/personal/"], a, b)["/gary/personal/"]
    assert [e["title"] for e in own] == [TITLE] and own[0]["location"] == PLACE and not own[0].get("hidden")
    for agent in ("bela", "household", "edit:bela", "sam", "person:bela"):
        seen = svc._read(agent, ["/gary/personal/"], a, b)["/gary/personal/"]
        assert len(seen) == 1 and seen[0]["hidden"] is True
        assert (seen[0]["title"], seen[0]["location"], seen[0]["notes"], seen[0]["name"]) == ("", "", "", "")
        assert TITLE not in json.dumps(seen, default=str) and PLACE not in json.dumps(seen, default=str)
        assert seen[0]["start"] == own[0]["start"] and seen[0]["end"] == own[0]["end"]
    # the cache underneath is shared: reading as the owner afterwards still gives the whole event
    assert svc._read("gary", ["/gary/personal/"], a, b)["/gary/personal/"][0]["title"] == TITLE


def test_the_household_agent_never_gets_it_in_full_even_when_asked_for_people_in_full(svc):
    add_private(svc, start="2026-11-21 19:00")
    svc.add_event("gary", "personal", "Dentist", "2026-11-21 10:00")
    out = svc.list_events("household", "2026-11-21", people="full", origin="person")
    assert [e["title"] for e in out["events"]] == ["Dentist"] and out["people_events"] == 1
    assert len(out["busy"]) == 1 and set(out["busy"][0]) == BUSY_KEYS and TITLE not in json.dumps(out)
    out = svc.list_events("household", "2026-11-21", people="full", origin="speaker")
    assert TITLE not in json.dumps(out) and out["people_events"] == 1
    out = svc.list_events("household", "2026-11-21", origin="")
    assert TITLE not in json.dumps(out) and out["people_events"] == 0


def test_a_series_with_one_private_date_is_changed_by_another_editor_without_touching_that_date(svc):
    svc.add_event("gary", "personal", "Choir", "2026-11-20 18:00", repeat="weekly", times=3)
    name = urllib.parse.unquote(next(iter(svc.dav.cals["/gary/personal/"])))
    master = svc.dav.cals["/gary/personal/"][urllib.parse.quote(name)][0]
    private_date = ("BEGIN:VEVENT\r\nUID:" + master.split("UID:")[1].split("\r\n")[0] + "\r\nDTSTAMP:20261101T000000Z\r\n"
                    "DTSTART:20261127T200000Z\r\nDTEND:20261127T210000Z\r\nRECURRENCE-ID:20261127T180000Z\r\nSUMMARY:Therapy instead\r\n"
                    "CLASS:PRIVATE\r\nEND:VEVENT\r\nEND:VCALENDAR")
    svc.dav.cals["/gary/personal/"][urllib.parse.quote(name)] = (master.replace("END:VCALENDAR", private_date), '"2"')
    # another person sees the series, and the moved date only as busy time
    seen = svc.list_events("bela", "2026-11-20", "2026-12-10")
    assert [e["title"] for e in seen["events"]] == ["Choir", "Choir"] and len(seen["busy"]) == 1
    assert "Therapy" not in json.dumps(seen)
    eid = "gary/" + name
    out = svc.update_event("edit:bela", eid, title="Choir (new hall)")
    assert out["updated"]["title"] == "Choir (new hall)"
    after = svc.dav.cals["/gary/personal/"][urllib.parse.quote(name)][0]
    assert "Therapy instead" in after and after.count("CLASS:PRIVATE") == 1                  # the private date is as it was
    with pytest.raises(cs.Refused) as r:
        svc.cancel_event("edit:bela", eid)
    assert str(r.value) == "Only Gary can change when this repeats or cancel it." and "Therapy instead" in svc.dav.cals["/gary/personal/"][urllib.parse.quote(name)][0]
    with pytest.raises(cs.Refused) as r:
        svc.update_event("edit:bela", eid, calendar="household")
    assert str(r.value) == "Only Gary can change when this repeats or cancel it." and "Therapy instead" in svc.dav.cals["/gary/personal/"][urllib.parse.quote(name)][0]
    assert "Therapy" not in json.dumps(svc.list_events("bela", "2026-11-20", "2026-12-10"))
    # its owner still sees and may cancel all of it
    assert "Therapy instead" in json.dumps(svc.list_events("gary", "2026-11-20", "2026-12-10"))


def series_with_private_date(svc):
    svc.add_event("gary", "personal", "Choir", "2026-11-20 18:00", repeat="weekly", times=3)
    name = urllib.parse.unquote(next(iter(svc.dav.cals["/gary/personal/"])))
    k = urllib.parse.quote(name)
    master = svc.dav.cals["/gary/personal/"][k][0]
    part = ("BEGIN:VEVENT\r\nUID:" + master.split("UID:")[1].split("\r\n")[0] + "\r\nDTSTAMP:20261101T000000Z\r\n"
            "DTSTART:20261127T200000Z\r\nDTEND:20261127T210000Z\r\nRECURRENCE-ID:20261127T180000Z\r\nSUMMARY:Therapy instead\r\n"
            "CLASS:PRIVATE\r\nEND:VEVENT\r\n")
    svc.dav.cals["/gary/personal/"][k] = (master.replace("END:VCALENDAR", part + "END:VCALENDAR"), '"2"')
    return "gary/" + name, k, part


@pytest.mark.parametrize("change", [
    dict(private=False), dict(private="false"), dict(private=True),
    dict(start="2026-11-21 18:00"), dict(repeat="none"), dict(repeat="daily"), dict(every=2), dict(until="2026-12-01"),
    dict(times=2), dict(days="mon"), dict(calendar="household"), dict(calendar="household", private=False),
], ids=lambda c: ",".join(f"{k}={v}" for k, v in c.items()))
def test_another_editor_cannot_untick_move_stop_or_re_rule_a_series_with_a_private_date(svc, change):
    eid, k, part = series_with_private_date(svc)
    before = svc.dav.cals["/gary/personal/"][k]
    with pytest.raises(cs.Refused) as r:
        svc.update_event("edit:bela", eid, **change)
    assert "Therapy" not in str(r.value)
    assert svc.dav.cals["/gary/personal/"][k] == before                       # not a byte of it changed
    assert part in svc.dav.cals["/gary/personal/"][k][0]
    assert "Therapy" not in json.dumps(svc.list_events("bela", "2026-11-20", "2026-12-10"))


def test_another_editor_can_rename_the_series_and_the_private_date_stays_byte_for_byte_and_hidden(svc):
    eid, k, part = series_with_private_date(svc)
    svc.update_event("edit:bela", eid, title="Choir (new hall)", location="Hall", notes="bring music")
    after = svc.dav.cals["/gary/personal/"][k][0]
    blocks = [b for b in after.split("BEGIN:VEVENT")[1:] if "CLASS:PRIVATE" in b]
    assert len(blocks) == 1 and "Choir (new hall)" in after
    # the file is written again, so the lines may be in another order; the private date has the very same lines
    assert sorted(blocks[0].split("END:VEVENT")[0].split("\r\n")) == sorted(part.split("BEGIN:VEVENT")[1].split("END:VEVENT")[0].split("\r\n"))
    assert "Therapy" not in json.dumps(svc.list_events("bela", "2026-11-20", "2026-12-10"))


def test_another_editor_cannot_cancel_a_series_with_a_private_date(svc):
    eid, k, part = series_with_private_date(svc)
    with pytest.raises(cs.Refused) as r:
        svc.cancel_event("edit:bela", eid)
    assert str(r.value) == "Only Gary can change when this repeats or cancel it." and part in svc.dav.cals["/gary/personal/"][k][0]


def test_the_owner_still_changes_all_of_it(svc):
    eid, k, part = series_with_private_date(svc)
    svc.update_event("edit:gary", "personal/" + eid.split("/", 1)[1], repeat="none")
    assert "Therapy" not in svc.dav.cals["/gary/personal/"][k][0]


def test_a_hidden_event_is_refused_before_anything_else_is_looked_at(svc):
    """A private series and a private yearly one answer in the words of an event that is not there, not 'a repeating event'."""
    svc.add_event("gary", "personal", "Therapy", "2026-11-20 18:00", repeat="weekly", times=3, private=True)
    name = urllib.parse.unquote(next(iter(svc.dav.cals["/gary/personal/"])))
    for call in (lambda: svc.update_event("edit:bela", "gary/" + name, title="x"), lambda: svc.cancel_event("edit:bela", "gary/" + name),
                 lambda: svc.update_event("edit:bela", "gary/" + name, calendar="household")):
        with pytest.raises(cs.Refused) as r:
            call()
        assert str(r.value) == cs.NO_SUCH_EVENT
    assert svc.dav.cals["/gary/personal/"][urllib.parse.quote(name)][0].count("Therapy") >= 1 and len(svc.dav.cals["/gary/personal/"]) == 1


def test_a_private_draft_is_not_added_to_a_shared_calendar_unless_made_not_private(svc):
    drafted = svc.propose_event("gary", "personal", "Interview", "2026-11-27 10:00", source="email", private=True, sure=False)["draft"]
    with pytest.raises(cs.Refused, match="private"):
        svc.accept_draft("gary", drafted["id"], calendar="household")
    assert not svc.dav.cals.get("/household/calendar/")
    added = svc.accept_draft("gary", drafted["id"], calendar="household", private=False)["added"]
    assert "CLASS" not in svc.dav.cals["/household/calendar/"][key(added["id"])][0]


def test_an_event_moved_in_or_out_never_loses_private_quietly(svc):
    # a phone made one private in the Household calendar: moving it somewhere else keeps a decision to be made
    plain = svc.add_event("gary", "household", "Bins", "2026-11-21 07:00")["added"]
    ics = svc.dav.cals["/household/calendar/"][key(plain["id"])][0].replace("SUMMARY:Bins", "SUMMARY:Bins\r\nCLASS:PRIVATE")
    svc.dav.cals["/household/calendar/"][key(plain["id"])] = (ics, '"3"')
    out = svc.update_event("gary", plain["id"], calendar="personal")["updated"]
    assert out["private"] is True and "CLASS:PRIVATE" in stored(svc, out["id"])                 # into the person's own: it stays private
    rows = [dict(r) for r in svc.drafts.run("SELECT * FROM history WHERE action IN ('moved_in', 'moved_out')")]
    assert rows and all(r["title"] == "A private event" for r in rows) and "Bins" not in json.dumps(rows)
    again = svc.add_event("gary", "personal", "Therapy", "2026-11-22 10:00", private=True)["added"]
    with pytest.raises(cs.Refused, match="not private"):
        svc.update_event("gary", again["id"], calendar="household")


def test_ticking_an_event_hides_what_its_history_already_said(svc):
    plain = svc.add_event("gary", "personal", "Dentist", "2026-11-21 10:00")["added"]
    svc.update_event("gary", plain["id"], title="Dentist, Smith St", start="2026-11-21 11:00")
    assert [h["title"] for h in svc.history("edit:bela")["history"]] == ["Dentist, Smith St", "Dentist"]
    svc.update_event("gary", plain["id"], private=True)
    assert svc.history("edit:bela")["history"] == []
    mine = svc.history("edit:gary")["history"]
    assert {h["title"] for h in mine} == {"A private event"} and not any(h.get("was") or h.get("start") for h in mine)
    rows = json.dumps([dict(r) for r in svc.drafts.run("SELECT * FROM history")])
    assert "Dentist" not in rows and "Smith" not in rows


def test_the_pages_of_a_history_are_counted_after_the_private_lines_are_left_out(svc):
    for i in range(cs.HISTORY_PAGE + 5):
        svc.add_event("gary", "personal", f"Secret {i}", "2026-11-21 10:00", private=True)
    svc.add_event("gary", "personal", "Dentist", "2026-11-22 10:00")
    page = svc.history("edit:bela")
    assert [h["title"] for h in page["history"]] == ["Dentist"] and page["more"] is False


def test_the_owners_own_lists_say_private_too(svc):
    svc.drafts.run("INSERT INTO energy (person, settings, changed, by) VALUES (?, ?, ?, ?)", ("gary", json.dumps({"on": True}), 0, "gary"))
    svc.add_event("gary", "personal", TITLE, "2026-11-19 19:00", location=PLACE, private=True)
    svc.add_event("gary", "personal", "Dentist", "2026-11-20 19:00")
    waiting = svc.untagged_events("gary")["events"]
    assert {e["title"]: e.get("private", False) for e in waiting} == {TITLE: True, "Dentist": False}
    load = svc.energy_load("edit:gary", "2026-11-19")
    counted = {c["title"]: c.get("private", False) for p in load["people"] for c in p.get("counted", [])}
    assert counted == {TITLE: True, "Dentist": False}


def test_a_hidden_event_never_has_an_alert_of_any_number_not_even_zero():
    ev = {"title": "x", "start": "2026-11-21T19:00", "end": "2026-11-21T20:00", "all_day": False, "alert": 10, "location": "Example Clinic",
          "cancelled": False, "transparent": False}
    got = cs.hidden_event(ev)
    assert got["alert"] is None and got["title"] == "" and got["location"] == ""
    assert cs.hidden_event({**ev, "alert": 0})["alert"] is None


def test_an_agent_shared_by_two_people_gets_its_persons_private_events_only_as_busy_time(svc):
    from gateway import calendar_host as ch
    own = ch.calendars_for({"calendar": {"person": "gary"}, "owners": ["gary"]}, ["gary", "bela"])
    shared = ch.calendars_for({"calendar": {"person": "gary"}, "owners": ["gary", "bela"]}, ["gary", "bela"])
    unknown = ch.calendars_for({"calendar": {"person": "gary"}}, ["gary", "bela"])
    assert "shared" not in own and shared["shared"] is True and unknown["shared"] is True
    added = add_private(svc)
    mine = {"person": "gary", "full": {"personal": GARY}, "read": {}}
    svc.agents["family"] = {"token": "tf", **LAZY, **mine, "shared": shared["shared"]}
    svc.agents["gary-alone"] = {"token": "tg2", **LAZY, **mine}
    seen = svc.list_events("gary-alone", "2026-11-20", "2026-11-22")
    assert TITLE in json.dumps(seen)                                           # theirs alone: in full
    seen = svc.list_events("family", "2026-11-20", "2026-11-22")
    assert TITLE not in json.dumps(seen) and PLACE not in json.dumps(seen) and len(seen["busy"]) == 1
    eid = added["id"]
    with pytest.raises(cs.Refused):
        svc.update_event("family", eid, title="Gone")
    with pytest.raises(cs.Refused):
        svc.add_event("family", "personal", "Another", "2026-11-22 10:00", private=True)
    assert TITLE in json.dumps(svc.list_events("gary", "2026-11-20", "2026-11-22"))


def test_the_edit_forms_real_payload_renames_a_series_with_a_private_date_and_a_changed_time_is_refused(svc):
    eid, k, part = series_with_private_date(svc)
    first = svc.list_events("edit:bela", "2026-11-20", "2026-11-21")["events"][0]
    form = dict(title="Choir (new hall)", location="Hall", notes="bring music", start=first["start"], end=first["end"],
                occurrence=first["start"])                      # what the Calendar screen sends: its times as it read them
    assert svc.update_event("edit:bela", eid, **form)["updated"]["title"] == "Choir (new hall)"
    stored_now = svc.dav.cals["/gary/personal/"][k][0]
    assert "Choir (new hall)" in stored_now and stored_now.count("CLASS:PRIVATE") == 1 and "RRULE" in stored_now
    with pytest.raises(cs.Refused) as r:
        svc.update_event("edit:bela", eid, **{**form, "start": "2026-11-20 19:00", "end": "2026-11-20 20:00"})
    assert str(r.value) == "Only Gary can change when this repeats or cancel it."
    with pytest.raises(cs.Refused):
        svc.update_event("edit:bela", eid, **{**form, "repeat": "daily"})


def test_a_move_into_ones_own_calendar_can_tick_private_in_the_same_save(svc):
    for who, house, mine in (("edit:gary", "household", "personal"), ("gary", "household", "personal")):
        added = svc.add_event("edit:gary", house, "Away day", "2026-11-25 10:00")["added"]
        out = svc.update_event(who, added["id"], calendar=mine, private=True)
        assert out["updated"]["private"] is True and out["updated"]["id"].startswith("personal/")
        name = out["updated"]["id"].split("/", 1)[1]
        assert "CLASS:PRIVATE" in svc.dav.cals["/gary/personal/"][urllib.parse.quote(name)][0]
        assert "Away day" not in json.dumps(svc.list_events("bela", "2026-11-24", "2026-11-26"))
    added = svc.add_event("edit:gary", "household", "Other day", "2026-11-26 10:00")["added"]
    with pytest.raises(cs.Refused):                                  # into someone else's calendar: refused
        svc.update_event("edit:gary", added["id"], calendar="bela", private=True)
    with pytest.raises(cs.Refused):                                  # a non-owner ticking in the owner's calendar: refused
        svc.update_event("edit:bela", added["id"], private=True)
    assert "Other day" in json.dumps(svc.list_events("gary", "2026-11-25", "2026-11-27"))


def test_a_shared_agent_has_its_own_words_for_setting_private_and_does_not_see_hidden_events_in_its_lists(svc):
    added = add_private(svc)
    plain = svc.add_event("gary", "personal", "Dentist", "2026-11-22 09:00")["added"]
    svc.agents["family"] = {"token": "tf", **LAZY, "person": "gary", "full": {"personal": GARY, "household": HOUSE}, "read": {}, "shared": True}
    for call in (lambda: svc.add_event("family", "personal", "x", "2026-11-22 10:00", private=True),
                 lambda: svc.update_event("family", plain["id"], private=False)):
        with pytest.raises(cs.Refused) as r:
            call()
        assert str(r.value) == ("This agent is shared, so it does not see or set private events: Gary ticks Private on the "
                                "Calendar screen.")
    svc.agents["family"]["fill"] = True
    got = json.dumps(svc.untagged_events("family"))
    assert "Dentist" in got and TITLE not in got and '"personal/"' not in got
    with pytest.raises(cs.Refused) as r:
        svc.set_kind("family", added["id"], "date")
    assert str(r.value) == cs.NO_SUCH_EVENT


def test_an_event_in_another_persons_own_calendar_cannot_be_taken_and_hidden_by_a_move(svc):
    added = svc.add_event("gary", "personal", "Dentist", "2026-11-23 09:00")["added"]
    eid = "gary/" + added["id"].split("/", 1)[1]
    with pytest.raises(cs.Refused) as r:                                  # a person on the screen
        svc.update_event("edit:bela", eid, calendar="personal", private=True)
    assert str(r.value) == "This event is in Gary's own calendar: it cannot be made private while it moves out of it."
    with pytest.raises(cs.Refused):                                       # an agent never gets that far: it may not change it at all
        svc.update_event("bela", eid, calendar="personal", private=True)
    assert "Dentist" in json.dumps(svc.list_events("gary", "2026-11-22", "2026-11-24"))   # still Gary's, still public
