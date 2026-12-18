"""The household agent reads every calendar of the people of its household in full (never changes them): the rule is
computed by gateway/calendar_host.py calendars_for from the agent's ``free_busy`` people, through the real service."""
import json

import pytest

pytest.importorskip("vobject")

from tests.unit import test_calendar_host as tch
from tests.unit import test_calendar_service as tcs

ch, cs = tch.ch, tcs.cs
PEOPLE = ["bela", "gary", "sam"]
HOMES = {"gary": "household", "bela": "household", "sam": "b2"}
AGENTS = {
    "gary": {"calendar": {"enabled": True, "person": "gary"}},
    "bela": {"calendar": {"enabled": True, "person": "bela"}},
    "sam": {"calendar": {"enabled": True, "person": "sam"}},
    # an existing definition: the same free_busy map that gave busy times only before
    "household": {"role": "household", "owners": ["gary", "bela"],
                  "calendar": {"enabled": True, "free_busy": {"gary": "Gary", "bela": "Béla", "sam": "Sam"}}},
    "household-b2": {"role": "household", "household_id": "b2", "owners": ["sam"],
                     "calendar": {"enabled": True, "free_busy": {"sam": "Sam", "gary": "Gary"}}},
    "helper": {"owners": ["gary"], "calendar": {"enabled": True, "free_busy": {"bela": "Béla"}}},
}


def build(levels=None, extras=None, agents=AGENTS):
    cfg = ch.service_config(agents, {n: "t" + n for n in agents}, PEOPLE, "pw", {}, HOMES, {}, extras, levels)
    dav = tcs.FakeDAV()
    for a in cfg["agents"].values():
        for k in ("full", "read"):
            for c in a.get(k, {}).values():
                dav.cals.setdefault(c["path"], {})
        for c in a.get("busy", {}).values():
            for p in c["paths"]:
                dav.cals.setdefault(p, {})
    dav.cals["/bela/training/"] = {}
    svc = cs.Service(dav, {n: dict(a) for n, a in cfg["agents"].items()}, log=lambda m: None, clock=lambda: tcs.NOW)
    svc.add_event("gary", "personal", "Trip to Lisbon", "2026-11-21 10:00", "2026-11-21 12:00", location="Airport", notes="gate 4")
    svc.add_event("bela", "personal", "Dentist", "2026-11-21 14:00", "2026-11-21 15:00")
    svc.add_event("sam", "personal", "Sam's secret", "2026-11-21 16:00", "2026-11-21 17:00")
    return cfg, svc


def seen(svc, who):
    return {e["title"]: e for e in svc.list_events(who, "2026-11-21")["events"]}


def test_the_household_agent_reads_its_peoples_calendars_in_full():
    cfg, svc = build()
    got = seen(svc, "household")
    assert set(got) == {"Trip to Lisbon", "Dentist"}
    assert got["Trip to Lisbon"]["location"] == "Airport" and got["Trip to Lisbon"]["notes"] == "gate 4"
    assert all(e["read_only"] for e in got.values())
    out = svc.list_events("household", "2026-11-21")
    assert not out.get("busy")                                 # nothing is busy-only any more
    assert set(cfg["agents"]["household"]["read"]) == {"gary", "bela"} and cfg["agents"]["household"]["busy"] == {}


def test_a_person_outside_the_household_and_another_households_agent():
    cfg, svc = build()
    assert "Sam's secret" not in seen(svc, "household") and "/sam/personal/" not in json.dumps(cfg["agents"]["household"])
    other = svc.list_events("household-b2", "2026-11-21")
    assert [e["title"] for e in other["events"]] == ["Sam's secret"]   # its own household only
    blob = json.dumps(cfg["agents"]["household-b2"])
    assert "/gary/" not in blob and "/bela/" not in blob and "/household/" not in blob


def test_a_persons_private_event_types_are_not_given_to_it():
    extras = ch.clean_extras({"bela": [{"key": "training", "name": "Training", "colour": "#0ea5e9", "seen_by": ["gary"]}]}, PEOPLE)
    cfg, svc = build(extras=extras)
    assert "/bela/training/" not in json.dumps(cfg["agents"]["household"])
    svc.dav.put("/bela/training/x.ics", cs.build_event("x@l", "Private run", tcs.dt.datetime(2026, 11, 21, 8, tzinfo=tcs.LONDON),
                                                       tcs.dt.datetime(2026, 11, 21, 9, tzinfo=tcs.LONDON), False, "", "", tcs.NOW))
    assert "Private run" not in seen(svc, "household") and "Private run" not in json.dumps(svc.list_events("household", "2026-11-21"))


def test_a_person_without_a_calendar_account_is_left_out():
    people = ["gary"]
    cfg = ch.service_config({"household": AGENTS["household"], "gary": AGENTS["gary"]}, {"household": "t", "gary": "g"},
                            people, "pw", {}, {"gary": "household"}, {})
    assert set(cfg["agents"]["household"]["read"]) == {"gary"}


def test_the_permissions_switch_still_governs_it():
    cfg, svc = build(levels={"household": {"calendar.people_read": "none"}})
    assert cfg["agents"]["household"]["read"] == {} and cfg["agents"]["household"]["busy"] == {}
    out = svc.list_events("household", "2026-11-21")
    assert out["events"] == [] and "Lisbon" not in json.dumps(out)


def test_it_gains_no_right_to_write_to_a_persons_calendar():
    cfg, svc = build()
    got = seen(svc, "household")
    with pytest.raises(cs.Refused):
        svc.add_event("household", "gary", "x", "2026-11-22 10:00")
    with pytest.raises(cs.Refused):
        svc.add_event("household", "personal", "x", "2026-11-22 10:00")
    for call in (lambda: svc.update_event("household", got["Dentist"]["id"], start="2026-11-22 10:00"),
                 lambda: svc.cancel_event("household", got["Dentist"]["id"])):
        with pytest.raises(cs.Refused):
            call()
    assert "Dentist" in seen(svc, "bela")                      # untouched
    assert svc.add_event("household", "household", "Bins", "2026-11-22 08:00")["added"]   # Household as before


def test_the_stored_map_is_only_the_list_of_people():
    # an old definition and a fresh one give the same; a person not in the map is not given
    old = {**AGENTS, "household": {**AGENTS["household"], "calendar": {"enabled": True, "free_busy": {"gary": "Gary"}}}}
    cfg, svc = build(agents=old)
    assert set(seen(svc, "household")) == {"Trip to Lisbon"}


def test_find_free_time_still_plans_for_the_household_agents_people():
    cfg, svc = build()
    out = svc.find_free_time("household", "2026-11-21", "2026-11-21", 60, "09:00", "13:00")
    assert out["free"] == [{"from": "2026-11-21 09:00", "until": "2026-11-21 10:00"},
                          {"from": "2026-11-21 12:00", "until": "2026-11-21 13:00"}]      # around Gary's trip
