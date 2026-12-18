"""A calendar's history (16 Dec): what the calendar service did to each calendar, by whom, for whoever sees that
calendar (gateway/calendar_service.py ``_record`` and ``history``; Calendar › settings › History)."""
import datetime as dt
import json

import pytest

from gateway import calendar_service as cs
from tests.unit.test_calendar_service import FakeDAV

NOW = dt.datetime(2026, 11, 20, 9, 0, tzinfo=dt.timezone.utc)
OWN = {"path": "/gary/personal/", "label": "Gary"}
HOUSE = {"path": "/household/calendar/", "label": "Household"}


@pytest.fixture
def svc():
    agents = {
        "gary": {"token": "tg", "timezone": "Europe/London", "person": "gary", "full": {"personal": OWN, "household": HOUSE}, "busy": {}},
        "edit:gary": {"token": "eg", "timezone": "Europe/London", "person": "gary", "editor": True,
                      "full": {"personal": OWN, "household": HOUSE}, "read": {}, "busy": {}},
        "bela": {"token": "tb", "timezone": "Europe/London", "person": "bela",
                 "full": {"personal": {"path": "/bela/personal/", "label": "Béla"}, "household": HOUSE},
                 "read": {"gary": OWN}, "busy": {}},
        "household": {"token": "th", "timezone": "Europe/London", "full": {"household": HOUSE},
                      "household_agent": True,
                      "read": {"gary": OWN}, "busy": {}},       # as calendars_for gives the household agent
    }
    people = {"gary": {"label": "Gary", "timezone": "Europe/London"}, "bela": {"label": "Béla", "timezone": "Europe/London"}}
    now = [NOW]
    s = cs.Service(FakeDAV(), agents, log=lambda m: None, clock=lambda: now[0], people=people)
    s.now = now
    return s


def lines(out):
    return [(h["action"], h["title"], h["calendar"], h["by"]) for h in out["history"]]


def test_adding_changing_and_removing_are_each_a_line_newest_first(svc):
    added = svc.add_event("edit:gary", "household", "Dinner", "2026-11-21 19:00", location="Home")["added"]
    svc.update_event("gary", added["id"], title="Dinner out", start="2026-11-22 18:30", location="The Anchor")
    svc.cancel_event("gary", added["id"])
    svc.add_event("household", "household", "Bins", "2026-11-23 07:00")
    out = svc.history("edit:gary")
    assert lines(out)[0] == ("added", "Bins", "household", "The household agent")
    out["history"] = out["history"][1:]
    assert lines(out) == [("removed", "Dinner out", "household", "Gary's agent"),
                          ("changed", "Dinner out", "household", "Gary's agent"),
                          ("added", "Dinner", "household", "Gary")]              # the person, on the Calendar screen
    changed = out["history"][1]
    assert changed["was"] == {"title": "Dinner", "start": "2026-11-21 19:00", "location": "Home"}    # only what changed
    assert changed["start"] == "2026-11-22 18:30" and changed["at"] == "2026-11-20 09:00" and changed["shows"] == "Household"
    assert out["history"][2]["event"] == added["id"] and out["days"] == cs.HISTORY_DAYS and out["more"] is False


def test_a_change_that_moves_nothing_says_nothing_was(svc):
    added = svc.add_event("gary", "personal", "Swim", "2026-11-21 07:00")["added"]
    svc.update_event("gary", added["id"], notes="Bring goggles")
    svc.update_event("gary", added["id"], end="2026-11-21 09:00")
    hist = svc.history("gary")["history"]
    assert hist[0]["was"] == {"end": "2026-11-21 08:00"} and "was" not in hist[1]


def test_a_move_between_calendars_is_a_line_in_each(svc):
    added = svc.add_event("gary", "personal", "Dinner", "2026-11-21 19:00")["added"]
    moved = svc.update_event("gary", added["id"], calendar="household")["updated"]
    own = svc.history("gary", "personal")["history"]
    assert [(h["action"], h.get("was")) for h in own] == [("moved_out", {"to": "Household"}), ("added", None)]
    house = svc.history("gary", "household")["history"]
    assert [(h["action"], h["was"], h["event"]) for h in house] == [("moved_in", {"from": "Gary"}, moved["id"])]


def test_each_sees_only_the_calendars_they_see_in_full(svc):
    svc.add_event("gary", "personal", "Doctor", "2026-11-21 10:00")
    svc.add_event("gary", "household", "Bins", "2026-11-21 07:00")
    svc.add_event("bela", "personal", "Surprise for Gary", "2026-11-23 10:00")
    assert [h["title"] for h in svc.history("gary")["history"]] == ["Bins", "Doctor"]          # not Béla's own calendar
    assert [h["title"] for h in svc.history("bela")["history"]] == ["Surprise for Gary", "Bins", "Doctor"]   # she reads Gary's
    assert [h["title"] for h in svc.history("household")["history"]] == ["Bins"]               # it reads Gary's calendar, never its history
    assert "Doctor" not in json.dumps(svc.history("household"))
    for who, cal in (("household", "gary"), ("gary", "bela"), ("gary", "nope")):
        with pytest.raises(cs.Refused):
            svc.history(who, cal)


def test_kept_ninety_days_and_read_a_page_at_a_time(svc, monkeypatch):
    svc.add_event("gary", "personal", "Old", "2026-11-21 10:00")
    svc.now[0] = NOW + dt.timedelta(days=cs.HISTORY_DAYS + 1)
    monkeypatch.setattr(cs, "HISTORY_PAGE", 2)
    for n in range(3):
        svc.add_event("gary", "personal", f"New {n}", "2027-03-01 10:00")
    first = svc.history("gary")
    assert [h["title"] for h in first["history"]] == ["New 2", "New 1"] and first["more"] is True
    rest = svc.history("gary", before=first["history"][-1]["id"])
    assert [h["title"] for h in rest["history"]] == ["New 0"] and rest["more"] is False       # "Old" is gone
    assert svc.drafts.run("SELECT count(*) FROM history")[0][0] == 3


def test_a_draft_added_says_where_it_came_from_and_can_be_found_to_undo(svc):
    got = svc.propose_event("gary", "personal", "Dentist", "2026-11-25 10:30", source="email from the dentist",
                            sender="info@dentist.example", sure=True)
    assert got
    hist = svc.history("gary")["history"]
    assert hist and hist[0]["action"] == "added" and hist[0]["title"] == "Dentist"
    assert hist[0]["note"] == "without asking, from email from the dentist" and hist[0]["draft"]
    svc.undo_draft("edit:gary", hist[0]["draft"])
    assert [(h["action"], h["by"]) for h in svc.history("gary")["history"]][0] == ("removed", "Gary")


def test_a_history_that_cannot_be_written_never_stops_the_change(svc, monkeypatch):
    real = svc.drafts.run
    monkeypatch.setattr(svc.drafts, "run", lambda sql, args=(): (_ for _ in ()).throw(RuntimeError("disk")) if "history" in sql else real(sql, args))
    added = svc.add_event("gary", "personal", "Swim", "2026-11-21 07:00")["added"]
    assert [e["title"] for e in svc.list_events("gary", "2026-11-21")["events"]] == ["Swim"] and added["id"]


def test_birthdays_are_listed_by_their_words(svc):
    svc.agents["gary"]["full"]["birthdays"] = {"path": "/household/birthdays/", "label": "Birthdays"}
    svc.dav.cals["/household/birthdays/"] = {}
    got = svc.add_birthday("gary", "Sam", "1990-03-04")["added"]
    svc.remove_birthday("gary", got["id"])
    assert [(h["action"], h["title"]) for h in svc.history("gary", "birthdays")["history"]] == [("removed", "Sam's birthday"), ("added", "Sam's birthday")]


def test_over_rpc_for_the_calendar_screen(svc):
    svc.add_event("gary", "personal", "Swim", "2026-11-21 07:00")
    out = cs.handle_rpc(svc, "edit:gary", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                            "params": {"name": "calendar_history", "arguments": {"calendar": "personal"}}})
    assert json.loads(out["result"]["content"][0]["text"])["history"][0]["title"] == "Swim"
    assert "calendar_history" not in [t["name"] for t in cs.TOOLS]              # not an agent's tool
