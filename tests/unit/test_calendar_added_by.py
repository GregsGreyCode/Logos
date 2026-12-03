"""Who added an event (household admin, 3 Dec): X-LOGOS-BY, and an agent changing someone else's Household or Other
event only with their OK (gateway/calendar_service.py, BY_MARK / Service._may_change)."""

import datetime as dt
import urllib.parse

import pytest

from gateway import calendar_service as cs
from tests.unit.test_calendar_service import FakeDAV, NOW

HOUSEHOLD = {"path": "/household/calendar/", "label": "Household"}
OTHER = {"path": "/household/other/", "label": "Other"}


def own(name):
    return {"path": f"/{name}/personal/", "label": "Own"}


@pytest.fixture
def svc():
    dav = FakeDAV()
    dav.cals = {"/alex/personal/": {}, "/robin/personal/": {}, "/household/calendar/": {}, "/household/other/": {}}
    shared = {"household": HOUSEHOLD, "other": OTHER}
    agents = {
        "alex-agent": {"token": "ta", "timezone": "Europe/London", "person": "alex", "busy": {},
                       "full": {"personal": own("alex"), **shared}, "read": {"robin": own("robin")}},
        "robin-agent": {"token": "tr", "timezone": "Europe/London", "person": "robin", "busy": {},
                        "full": {"personal": own("robin"), **shared}, "read": {"alex": own("alex")}},
        "household": {"token": "th", "timezone": "Europe/London", "read": {}, "full": dict(shared),
                      "busy": {"alex": {"paths": ["/alex/personal/"], "label": "Alex"}}},
        "edit:alex": {"token": "ea", "timezone": "Europe/London", "person": "alex", "editor": True, "busy": {},
                      "read": {}, "full": {"personal": own("alex"), "robin": own("robin"), **shared}},
    }
    people = {p: {"label": p.capitalize(), "timezone": "Europe/London", "own": f"/{p}/personal/",
                  "shared": ["/household/calendar/"]} for p in ("alex", "robin")}
    return cs.Service(dav, agents, log=lambda m: None, clock=lambda: NOW, people=people)


def raw(svc, event_id):
    key, _, name = event_id.partition("/")
    path = {"household": "/household/calendar/", "other": "/household/other/"}.get(key, "/alex/personal/")
    return svc.dav.cals[path][urllib.parse.quote(name)][0]


def by_of(svc, event_id):
    return cs.events_in(raw(svc, event_id))[0]["by"]


def test_an_agent_stamps_its_person_and_the_household_agent_household(svc):
    a = svc.add_event("alex-agent", "household", "Bins", "2026-11-21 19:00")["added"]["id"]
    h = svc.add_event("household", "other", "Boiler service", "2026-11-22 10:00")["added"]["id"]
    p = svc.add_event("alex-agent", "personal", "Run", "2026-11-22 08:00")["added"]["id"]
    assert "X-LOGOS-BY:alex" in raw(svc, a)
    assert by_of(svc, a) == "alex" and by_of(svc, h) == "household" and by_of(svc, p) == "alex"


def test_the_calendar_screen_stamps_the_person(svc):
    e = svc.add_event("edit:alex", "other", "Plumber", "2026-11-21 09:00")["added"]["id"]
    assert by_of(svc, e) == "alex"


def test_a_change_or_a_move_keeps_who_added_it(svc):
    e = svc.add_event("robin-agent", "household", "Dinner", "2026-11-21 19:00")["added"]["id"]
    svc.update_event("robin-agent", e, title="Dinner out", start="2026-11-21 20:00")
    assert by_of(svc, e) == "robin"
    svc.update_event("edit:alex", e, title="Dinner at home")          # the screen: not stopped, and not restamped
    assert by_of(svc, e) == "robin"
    moved = svc.update_event("robin-agent", e, calendar="other")["updated"]["id"]
    assert moved.startswith("other/") and by_of(svc, moved) == "robin"


def test_an_unstamped_event_moved_out_of_ones_own_calendar_becomes_ones_own(svc):
    svc.dav.cals["/alex/personal/"]["phone.ics"] = (cs.build_event(
        "phone", "Party", dt.datetime(2026, 11, 21, 19, tzinfo=dt.timezone.utc),
        dt.datetime(2026, 11, 21, 22, tzinfo=dt.timezone.utc), False, now=NOW), '"1"')
    moved = svc.update_event("alex-agent", "personal/phone.ics", calendar="household")["updated"]["id"]
    assert by_of(svc, moved) == "alex"


def test_another_persons_household_or_other_event_needs_their_ok(svc):
    for key in ("household", "other"):
        e = svc.add_event("robin-agent", key, "Robin's dentist", "2026-11-21 09:00")["added"]["id"]
        for change in (lambda: svc.update_event("alex-agent", e, title="Moved"),
                       lambda: svc.update_event("alex-agent", e, start="2026-11-22 09:00"),
                       lambda: svc.update_event("alex-agent", e, calendar="personal"),
                       lambda: svc.cancel_event("alex-agent", e),
                       lambda: svc.cancel_event("household", e)):
            with pytest.raises(cs.Refused, match="added by Robin.*Robin's OK.*noticeboard"):
                change()
        assert by_of(svc, e) == "robin"                                 # untouched
        # Robin's agent, asked through the noticeboard, may: it is its own person's.
        svc.update_event("robin-agent", e, title="Dentist (moved)")
        svc.cancel_event("robin-agent", e)


def test_own_unstamped_and_household_agent_events_are_open(svc):
    mine = svc.add_event("alex-agent", "household", "Bins", "2026-11-21 19:00")["added"]["id"]
    svc.update_event("alex-agent", mine, title="Bins out")
    hh = svc.add_event("household", "household", "Boiler", "2026-11-22 10:00")["added"]["id"]
    svc.update_event("household", hh, title="Boiler service")            # the household agent: its own
    svc.update_event("alex-agent", hh, title="Boiler check")             # a person's agent: the household's, open
    svc.dav.cals["/household/other/"]["old.ics"] = (cs.build_event(
        "old", "Old thing", dt.datetime(2026, 11, 23, 9, tzinfo=dt.timezone.utc),
        dt.datetime(2026, 11, 23, 10, tzinfo=dt.timezone.utc), False, now=NOW), '"1"')
    svc.update_event("household", "other/old.ics", title="Old thing (moved)")     # unstamped: open to every agent
    svc.update_event("robin-agent", "other/old.ics", title="Old thing again")
    svc.cancel_event("alex-agent", "other/old.ics")
    svc.cancel_event("household", hh)
    svc.cancel_event("alex-agent", mine)


def test_the_calendar_screen_is_not_stopped(svc):
    e = svc.add_event("robin-agent", "household", "Robin's thing", "2026-11-21 09:00")["added"]["id"]
    svc.update_event("edit:alex", e, title="Changed by Alex")
    svc.cancel_event("edit:alex", e)


def test_list_events_says_who_added_a_shared_event(svc):
    svc.add_event("robin-agent", "household", "Dinner", "2026-11-21 19:00")
    svc.add_event("household", "other", "Boiler", "2026-11-21 10:00")
    svc.add_event("alex-agent", "personal", "Run", "2026-11-21 08:00")
    got = {e["title"]: e for e in svc.list_events("alex-agent", "2026-11-21")["events"]}
    assert (got["Dinner"]["added_by"], got["Dinner"]["added_by_name"]) == ("robin", "Robin")
    assert got["Boiler"]["added_by_name"] == "the household agent"
    assert "added_by" not in got["Run"]                                  # one's own calendar: no need
