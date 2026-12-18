"""The household agent reads its people's calendars in full only on a call its origin ticket vouches for (docs/calendar.md,
docs/turn-origin.md): the ticket (gateway/origin_ticket.py), where `mixed` is decided (gateway/turn_origin.py), the
calendar service's check, and what it returns otherwise. Through the real ticket and service code; nothing here ran
against a live chat server."""
import json
from types import SimpleNamespace

import pytest

pytest.importorskip("vobject")

from gateway import origin_ticket as ot
from gateway import turn_origin as to
from tests.unit import test_household_agent_reads as hr
from tests.unit.test_turn_origin import ALERT, GARY, KEY, NOW, ROOM, Chat, Clock, EVENT, origins

cs = hr.cs
SVC_NOW = hr.tcs.NOW.timestamp()


def service():
    cfg, svc = hr.build()
    svc.origin_key = KEY
    svc.clock = lambda: hr.tcs.NOW
    return cfg, svc


def ticket(origin="person:gary", agent="household", mixed=False, now=None, key=KEY):
    return ot.sign(key, agent, origin, "t1", now=SVC_NOW if now is None else now, mixed=mixed)


def call(svc, ticket_value, **args):
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_events", "arguments": {
        "start": "2026-11-21", **({"_origin": ticket_value} if ticket_value is not None else {}), **args}}}
    out = cs.handle_rpc(svc, "household", req)
    return json.loads(out["result"]["content"][0]["text"])


def titles(out):
    return {e["title"] for e in out["events"]}


def test_a_person_or_the_speaker_in_a_household_only_room_gets_the_people_in_full():
    cfg, svc = service()
    assert cfg["agents"]["household"]["household_agent"] is True
    for origin in ("person:gary", "speaker:pe1"):
        out = call(svc, ticket(origin))
        assert titles(out) == {"Trip to Lisbon", "Dentist"} and out["people_events"] == 2 and "note" not in out


@pytest.mark.parametrize("why,value", [
    ("mixed", lambda: ticket(mixed=True)),
    ("no ticket", lambda: None),
    ("empty", lambda: ""),
    ("not a ticket", lambda: "x.y"),
    ("another key", lambda: ticket(key=ot.key_for(b"another-alert-key-0123456789abcdef"))),
    ("another agent's", lambda: ticket(agent="gary")),
    ("expired", lambda: ticket(now=SVC_NOW - ot.TTL_S - 5)),
    ("a timed job", lambda: ticket("job:digest")),
    ("an agent", lambda: ticket("agent")),
    ("unknown", lambda: ticket("unknown")),
    ("a routine", lambda: ticket("routine:r1")),
    ("an accepted request", lambda: ticket("accepted:n1")),
    ("a bare person", lambda: ticket("person")),
])
def test_anything_else_gets_busy_times_only(why, value):
    cfg, svc = service()
    out = call(svc, value())
    assert out["events"] == [] and out["people_events"] == 0, why
    assert {b["who"] for b in out["busy"]} == {"Gary", "Bela"} and out["note"], why
    blob = json.dumps(out)
    assert "Lisbon" not in blob and "Airport" not in blob and "Dentist" not in blob, why


def test_the_household_calendar_stays_in_full_whatever_the_ticket():
    cfg, svc = service()
    svc.add_event("household", "household", "Bins", "2026-11-21 08:00")
    assert titles(call(svc, None)) == {"Bins"}


def test_without_a_key_the_service_fails_closed():
    cfg, svc = service()
    svc.origin_key = b""
    assert call(svc, ticket())["people_events"] == 0


def test_people_busy_asks_for_the_old_shape_whatever_the_ticket():
    cfg, svc = service()
    out = call(svc, ticket(), people="busy")
    assert out["events"] == [] and out["people_events"] == 0 and {b["who"] for b in out["busy"]} == {"Gary", "Bela"}
    assert "note" not in out                                                   # asked for, not a limit


def test_a_persons_own_agent_never_needs_a_ticket():
    cfg, svc = service()
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_events", "arguments": {"start": "2026-11-21"}}}
    out = json.loads(cs.handle_rpc(svc, "gary", req)["result"]["content"][0]["text"])
    assert {"Trip to Lisbon", "Dentist"} <= titles(out) and "people_events" not in out


def test_the_service_checks_like_the_ticket_module_does():
    cfg, svc = service()
    t = ticket()
    assert ot.read(KEY, t, "household", now=SVC_NOW)["origin"] == "person:gary" and svc.origin_allows_people("household", t)
    assert ot.read(KEY, ticket(mixed=True), "household", now=SVC_NOW)["mixed"] is True
    assert "mixed" not in ot.read(KEY, t, "household", now=SVC_NOW)


# ── where `mixed` is decided ────────────────────────────────────────────────────────────────────────────────────

def claim(tmp_path, mixed, agent="household"):
    clock = Clock()
    chat = Chat(clock)
    chat.say(EVENT, GARY, ROOM)
    o = to.Origins({}, tmp_path, lambda a: {GARY: "gary"}, chat, key=lambda: ALERT, registry=to.Registry(clock), clock=clock, mixed=mixed)
    got = o.issue(agent, session_id="s1", turn="t1", platform="matrix", events=[to.Candidate(EVENT, ROOM)])
    return o, ot.read(KEY, got["ticket"], agent, now=clock()), got


def test_a_chat_turn_is_mixed_when_its_room_has_someone_outside(tmp_path):
    asked = []
    o, p, _ = claim(tmp_path, lambda agent, room: asked.append((agent, room)) or True)
    assert p["origin"] == "person:gary" and p["mixed"] is True and asked == [("household", ROOM)]
    o, p, _ = claim(tmp_path, lambda agent, room: False)
    assert p["origin"] == "person:gary" and "mixed" not in p


def test_a_room_that_cannot_be_asked_about_is_mixed_and_is_asked_once_a_while(tmp_path):
    def boom(agent, room):
        raise OSError("down")
    o, p, _ = claim(tmp_path, boom)
    assert p["mixed"] is True
    n = []
    o, p, _ = claim(tmp_path, lambda a, r: n.append(1) or False)
    o._mixed("household", ROOM)
    o._mixed("household", ROOM)
    assert len(n) == 1                                                         # kept for to.ROOM_S


def test_no_room_check_without_one_wired(tmp_path):
    o, p, _ = claim(tmp_path, None)
    assert "mixed" not in p


def test_the_room_check_the_gateway_wires(monkeypatch):
    from gateway import speaker_private
    members = {"!ok:x": {"@house-agent:x": "join", GARY: "join"},
               "!guest:x": {"@house-agent:x": "join", GARY: "join", "@out:x": "join"},
               "!invited:x": {"@house-agent:x": "join", GARY: "join", "@out:x": "invite"},
               "!left:x": {"@house-agent:x": "join", GARY: "join", "@out:x": "leave"},
               "!unknown:x": None}

    class FakeMatrix:
        def __init__(self, rt):
            pass

        def members(self, agent, room):
            return members[room]

        def login(self, agent):
            return "@house-agent:x", "tok"

    monkeypatch.setattr(speaker_private, "Matrix", FakeMatrix)
    from gateway import households as hh
    monkeypatch.setattr(hh, "person_matrix_ids", lambda env: {"gary": GARY, "bela": "@bela:x"})
    defs = {"household": {"role": "household", "owners": ["gary", "bela"]}, "gary": {"owners": ["gary"]}}
    fast = SimpleNamespace(env={}, definition=lambda a: defs.get(a), runtime_of=lambda: None)
    app = {"fast_home": fast}
    o = to.of(app)
    got = {room: o.mixed("household", room) for room in members}
    assert got == {"!ok:x": False, "!guest:x": True, "!invited:x": True, "!left:x": False, "!unknown:x": True}
    assert o.mixed("gary", "!guest:x") is False                                # only a household agent's rooms are checked
