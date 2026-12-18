"""The household agent reads every calendar of the people of its household in full (never changes them): the rule is
computed by gateway/calendar_host.py calendars_for from the agent's ``free_busy`` people, through the real service."""
import json
from types import SimpleNamespace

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


def test_its_refusal_in_a_persons_calendar_is_plain_and_asks_for_no_change():
    cfg, svc = build()
    got = seen(svc, "household")
    for call in (lambda: svc.add_event("household", "gary", "x", "2026-11-22 10:00"),
                 lambda: svc.update_event("household", got["Dentist"]["id"], start="2026-11-22 10:00"),
                 lambda: svc.cancel_event("household", got["Dentist"]["id"])):
        with pytest.raises(cs.Refused) as e:
            call()
        assert "read" in str(e.value) and "changes it, or asks their own agent" in str(e.value)
        assert "noticeboard" not in str(e.value) and "question" not in str(e.value)
    svc.agents["gary"]                                                       # a person's own agent is still told to ask
    with pytest.raises(cs.Refused, match="noticeboard"):
        svc.add_event("gary", "bela", "x", "2026-11-22 10:00")


def test_a_move_into_a_persons_calendar_and_the_draft_tools_are_refused():
    cfg, svc = build()
    bins = svc.add_event("household", "household", "Bins", "2026-11-22 08:00")["added"]
    with pytest.raises(cs.Refused, match="not change"):
        svc.update_event("household", bins["id"], calendar="gary")             # a move into a person's calendar
    with pytest.raises(cs.Refused):
        svc.update_event("household", bins["id"], calendar="personal")
    assert [e["calendar"] for e in svc.list_events("household", "2026-11-22")["events"]] == ["household"]
    for call in (lambda: svc.propose_event("household", "gary", "x", "2026-11-22 10:00"),
                 lambda: svc.propose_event("household", "personal", "x", "2026-11-22 10:00"),
                 lambda: svc.accept_draft("household", "d1"), lambda: svc.undo_draft("household", "d1")):
        with pytest.raises(cs.Refused):
            call()
    with pytest.raises(cs.Refused):
        svc.list_drafts("household")


def test_its_token_returns_no_history_of_a_persons_calendar():
    cfg, svc = build()
    assert cfg["agents"]["household"]["read"] and cfg["agents"]["household"]["household_agent"]       # a real config's shape
    svc.add_event("household", "household", "Bins", "2026-11-22 08:00")
    out = svc.history("household")
    assert [h["title"] for h in out["history"]] == ["Bins"]                    # not Gary's or Béla's own, added in build()
    for cal in ("gary", "bela"):
        with pytest.raises(cs.Refused):
            svc.history("household", cal)
    assert "Lisbon" not in json.dumps(out) and "Dentist" not in json.dumps(out)
    assert {h["title"] for h in svc.history("gary")["history"]} >= {"Trip to Lisbon", "Dentist"}     # a person's agent still reads it


def test_the_services_config_carries_the_ticket_key_and_the_flag_only_for_the_household_agent():
    cfg = ch.service_config(AGENTS, {n: "t" + n for n in AGENTS}, PEOPLE, "pw", {}, HOMES, {}, None, None, "ab" * 32)
    assert cfg["origin_key"] == "ab" * 32
    assert cfg["agents"]["household"]["household_agent"] and cfg["agents"]["household-b2"]["household_agent"]
    assert not any(cfg["agents"][n].get("household_agent") for n in ("gary", "bela", "helper"))
    assert "origin_key" not in ch.service_config(AGENTS, {n: "t" + n for n in AGENTS}, PEOPLE, "pw", {}, HOMES, {})
    low = ch.service_config(AGENTS, {n: "t" + n for n in AGENTS}, PEOPLE, "pw", {}, HOMES, {}, None,
                            {"household": {"calendar.people_read": "none"}})
    assert low["agents"]["household"]["household_agent"] is True


def test_the_host_makes_the_key_from_the_alert_key(tmp_path, monkeypatch):
    from gateway import alert_text, origin_ticket
    host = ch.CalendarHost(SimpleNamespace(env={"XDG_CONFIG_HOME": str(tmp_path), "LOGOS_HOME": str(tmp_path)}))
    assert host.origin_key() == origin_ticket.key_for(alert_text.key(host.rt.env)).hex()
    monkeypatch.setattr(alert_text, "key", lambda env=None: (_ for _ in ()).throw(OSError("no key")))
    assert host.origin_key() == ""                                              # cannot be made: the service fails closed
