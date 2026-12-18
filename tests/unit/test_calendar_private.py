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
TITLE = "Surprise party for Béla"
PLACE = "Hillside Hall"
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
        "household": {"token": "th", **LAZY, "full": {"household": HOUSE},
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
                                           ("X-SECRET", True), ("PUBLIC", False), ("public", False), ("", False)])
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


def test_a_reminder_is_not_made_private(svc):
    added = svc.add_event("gary", "personal", "Call school", "2026-11-21 09:00", reminder=True, private=True)["added"]
    assert "CLASS" not in stored(svc, added["id"]) and "private" not in added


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
    assert [o["title"] for o in svc._outings("gary", lo, hi)] == [TITLE]
    assert svc._outings("gary", lo, hi, shared_only=True) == []                      # what others may know of anyone's load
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


def test_alerts_are_for_the_owner_only(svc):
    added = add_private(svc, alert=30)
    mine = svc.list_events("edit:gary", "2026-11-21")["events"]
    assert mine[0]["alert"] == 30 and mine[0]["private"] is True
    others = svc.list_events("edit:bela", "2026-11-21")
    assert others["events"] == [] and "alert" not in json.dumps(others)
    tz = dt.timezone.utc
    since = dt.datetime(2026, 11, 21, 18, 20, tzinfo=tz).timestamp()
    now = dt.datetime(2026, 11, 21, 18, 40, tzinfo=tz).timestamp()
    assert len(calendar_alerts.due(mine, "gary", since, now, tz)) == 1
    busy = [{"id": "busy-0", "busy": True, "title": "Busy", "start": "2026-11-21 19:00", "end": "2026-11-21 20:00", "calendar": "gary"}]
    assert calendar_alerts.due(busy, "bela", since, now, tz) == []
    assert added["id"]


def test_the_screens_read_the_same_answer_so_home_and_widgets_get_no_title(svc):
    add_private(svc, start="2026-11-19 19:00")
    posts = []

    def post(url, body, token):
        posts.append(token)
        tool = json.loads(body)["params"]
        agent = {"tb": "person:bela"}[token]
        got = getattr(svc, tool["name"])(agent, **tool["arguments"]) if tool["name"] == "list_events" else svc.calendars(agent)
        return {"result": {"content": [{"type": "text", "text": json.dumps(got)}]}}
    rpc = lambda url, body, token: home.rpc_result(post(url, body, token))
    out = rpc("", home._call("list_events", {"start": "2026-11-19", "end": "2026-11-20"}), "tb")
    assert out["events"] == [] and [set(b) for b in out["busy"]] == [BUSY_KEYS]
    assert TITLE not in json.dumps(out)


def test_the_screens_change_form_passes_the_tick_on():
    args = home.change_args("add", {"calendar": "personal", "title": "x", "start": "2026-11-21", "private": True})
    assert args["private"] == "true"
    assert "private" not in home.change_args("add", {"calendar": "personal", "title": "x", "start": "2026-11-21", "private": False})
    assert home.change_args("update", {"id": "personal/a.ics", "private": "false"})["private"] == "false"
    with pytest.raises(ValueError):
        home.change_args("add", {"calendar": "personal", "title": "x", "start": "2026-11-21", "private": "maybe"})


def test_the_tools_say_so_and_the_soul_tells_the_agent():
    from pathlib import Path
    tools = {t["name"]: t for t in cs.TOOLS}
    for name in ("add_event", "update_event", "propose_event"):
        assert "private" in tools[name]["inputSchema"]["properties"]
    assert "private" in tools["list_events"]["description"].lower()
    soul = (Path(__file__).resolve().parents[2] / "souls" / "_shared" / "calendar.md").read_text()
    assert "private: true" in soul and "at the speaker" in soul and "group chat" in soul
