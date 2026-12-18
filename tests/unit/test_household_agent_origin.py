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


def test_a_person_in_a_household_only_room_gets_the_people_in_full():
    cfg, svc = service()
    assert cfg["agents"]["household"]["household_agent"] is True
    out = call(svc, ticket("person:gary"))
    assert titles(out) == {"Trip to Lisbon", "Dentist"} and out["people_events"] == 2 and "note" not in out


def test_the_speaker_gets_busy_times_unless_the_call_says_full():
    cfg, svc = service()
    out = call(svc, ticket("speaker:pe1"))
    assert out["events"] == [] and out["people_events"] == 0 and {b["who"] for b in out["busy"]} == {"Gary", "Bela"}
    assert 'people "full"' in out["note"] and "Lisbon" not in json.dumps(out)
    full = call(svc, ticket("speaker:pe1"), people="full")
    assert titles(full) == {"Trip to Lisbon", "Dentist"} and full["people_events"] == 2
    assert call(svc, ticket("person:gary"), people="busy")["people_events"] == 0          # in chat: full unless asked
    assert call(svc, ticket("speaker:pe1"), people="busy")["people_events"] == 0
    assert call(svc, ticket("job:digest"), people="full")["people_events"] == 0           # "full" never overrides a refusal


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
    assert ot.read(KEY, t, "household", now=SVC_NOW)["origin"] == "person:gary" and svc.origin_of("household", t) == ("person", "")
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


class FakeMatrix:
    rooms, uid = {}, "@house-agent:x"

    def __init__(self, rt):
        pass

    def members(self, agent, room):
        return self.rooms[room]

    def login(self, agent):
        return self.uid, "tok"


def wired(monkeypatch, person_ids, defs, rooms):
    from gateway import households as hh
    from gateway import speaker_private
    FakeMatrix.rooms = rooms
    monkeypatch.setattr(speaker_private, "Matrix", FakeMatrix)
    monkeypatch.setattr(hh, "person_matrix_ids", lambda env: dict(person_ids))
    monkeypatch.setattr(hh, "matrix_id_of", lambda env: (lambda u: f"@{u}:x"))        # the id a username makes
    fast = SimpleNamespace(env={}, definition=lambda a: defs.get(a), runtime_of=lambda: SimpleNamespace(defined=lambda: list(defs)))
    return to.of({"fast_home": fast})


def test_the_room_check_the_gateway_wires(monkeypatch):
    rooms = {"!ok:x": {"@house-agent:x": "join", GARY: "join"},
             "!guest:x": {"@house-agent:x": "join", GARY: "join", "@out:x": "join"},
             "!invited:x": {"@house-agent:x": "join", GARY: "join", "@out:x": "invite"},
             "!knock:x": {"@house-agent:x": "join", GARY: "join", "@out:x": "knock"},
             "!left:x": {"@house-agent:x": "join", GARY: "join", "@out:x": "leave"},
             "!unknown:x": None}
    defs = {"household": {"role": "household", "owners": ["gary", "bela"]}, "gary": {"owners": ["gary"]}}
    o = wired(monkeypatch, {"gary": GARY, "bela": "@bela:x"}, defs, rooms)
    got = {room: o.mixed("household", room) for room in rooms}
    assert got == {"!ok:x": False, "!guest:x": True, "!invited:x": True, "!knock:x": True, "!left:x": False, "!unknown:x": True}
    assert o.mixed("gary", "!guest:x") is False                                # only a household agent's rooms are checked


def test_a_person_set_up_by_hand_is_known_by_the_id_their_username_makes(monkeypatch):
    # no `person:` block in their agent's definition: the id is the one `@username:server` (docs/people.md)
    defs = {"household": {"role": "household", "owners": ["gary", "bela"]}}
    rooms = {"!home:x": {"@house-agent:x": "join", "@gary:x": "join", "@bela:x": "join"}}
    o = wired(monkeypatch, {}, defs, rooms)
    assert o.mixed("household", "!home:x") is False                             # not "mixed" for everyone
    assert o.people("household") == {"@gary:x": "gary", "@bela:x": "bela"}


def test_who_is_outside_the_household(monkeypatch):
    defs = {"household": {"role": "household", "owners": ["gary", "bela"]},
            "gary": {"owners": ["gary"]},                         # a member's own agent: its person reads the room anyway
            "pair": {"owners": ["gary", "bela"]},                 # an agent of two household people
            "other": {"owners": ["kim"]},                         # another household's person's agent
            "everyone": {},                                       # an agent with no owners: not a person's
            "mixedup": {"owners": ["gary", "kim"]},               # one owner outside
            "house2": {"role": "household", "owners": ["kim"]}}   # another household's agent
    base = {"@house-agent:x": "join", GARY: "join"}
    rooms = {name: {**base, **{m: "join" for m in members}} for name, members in {
        "own-agent": ["@gary-agent:x"], "pair-agent": ["@pair-agent:x"], "household-agent-itself": ["@household-agent:x"],
        "other-agent": ["@other-agent:x"], "ownerless-agent": ["@everyone-agent:x"], "one-owner-out": ["@mixedup-agent:x"],
        "other-household-agent": ["@house2-agent:x"], "other-household-person": ["@kim:x"], "bot": ["@bot:x"],
        "removed": ["@sam:x"], "other-server": ["@gary-agent:elsewhere"]}.items()}
    o = wired(monkeypatch, {"gary": GARY, "bela": "@bela:x", "kim": "@kim:x", "sam": "@sam:x"}, defs, rooms)
    got = {name: o.mixed("household", name) for name in rooms}
    assert {n for n, v in got.items() if not v} == {"own-agent", "pair-agent", "household-agent-itself"}


REASONS = [("no_key", None, "unchecked"), ("no_ticket", None, "unchecked"), ("bad_ticket", "x.y", "unchecked"),
           ("other_agent", lambda: ticket(agent="gary"), "unchecked"),
           ("expired", lambda: ticket(now=SVC_NOW - ot.TTL_S - 5), "unchecked"),
           ("origin_job", lambda: ticket("job:digest"), "not_person"), ("origin_agent", lambda: ticket("agent"), "not_person"),
           ("origin_unknown", lambda: ticket("unknown"), "unchecked"), ("mixed", lambda: ticket(mixed=True), "outside")]


@pytest.mark.parametrize("why,value,cls", REASONS)
def test_a_demoted_read_says_why_in_a_fixed_word_and_tells_the_model_the_cause_class(why, value, cls):
    logged = []
    cfg, svc = service()
    svc.log = logged.append
    if why == "no_key":
        svc.origin_key = b""
    out = call(svc, value() if callable(value) else value)
    assert svc.origin_of("household", value() if callable(value) else value)[1] == why
    assert [m for m in logged if "demoted" in m] == [f"household list_events people demoted: {why}"]
    assert out["note"] == cs.DEMOTED_NOTES[cls]
    assert "Lisbon" not in "".join(logged)                                      # no content in the log


def test_the_notes_say_the_cause_in_fixed_words():
    assert "someone from outside the household" in cs.DEMOTED_NOTES["outside"]
    assert "not asked by a household person" in cs.DEMOTED_NOTES["not_person"]
    assert "could not check who asked" in cs.DEMOTED_NOTES["unchecked"]


def test_household_and_other_lowered_to_read_keep_their_titles_and_count_for_no_one():
    cfg, svc = hr.build(levels={"household": {"calendar.household_write": "none", "calendar.other_write": "none"}})
    svc.origin_key = KEY
    svc.add_event("gary", "household", "Family dinner", "2026-11-21 19:00")
    assert "household" in svc.agents["household"]["read"]
    for value, kw in ((ticket(mixed=True), {}), (ticket("speaker:pe1"), {}), (ticket(), {"people": "busy"})):
        out = call(svc, value, **kw)
        assert "Family dinner" in titles(out) and out["people_events"] == 0 and "Lisbon" not in json.dumps(out), (value, kw)
    assert call(svc, ticket())["people_events"] == 2                            # the people's own events only: not Family dinner


def test_health_says_the_key_and_how_many_people_it_reads():
    cfg, svc = service()
    import hashlib
    facts = svc.origin_facts()
    assert facts["origin_key"] == hashlib.sha256(KEY).hexdigest()[:8] and facts["household_people"] == {"household": 2, "household-b2": 1}
    svc.origin_key = b""
    assert svc.origin_facts()["origin_key"] == ""


def test_other_agents_ignore_people_and_never_see_the_note():
    cfg, svc = service()
    for value in ("full", "busy", "junk"):
        out = svc.list_events("gary", "2026-11-21", people=value)
        assert {"Trip to Lisbon", "Dentist"} <= titles(out) and "people_events" not in out and "note" not in out


# ── the plugin's ticket is the one the service accepts ──────────────────────────────────────────────────────────

def test_the_ticket_the_plugin_puts_on_the_call_is_accepted_by_the_service(monkeypatch, tmp_path):
    from tests.unit.test_turn_origin import Gateway, _plugin_module
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for k, v in (("LOGOS_FAST_HOME_TOKEN", "tok"), ("LOGOS_FAST_HOME_URL", "http://door.invalid/x"), ("LOGOS_AGENT_NAME", "household")):
        monkeypatch.setenv(k, v)
    plugin = _plugin_module()
    signed = ot.sign(KEY, "household", "person:gary", "t1", now=SVC_NOW)
    gw = lambda body, **kw: {"ticket": signed, "exp": int(__import__("time").time()) + 600, "kind": "person"}
    monkeypatch.setattr(plugin, "_post", gw)
    plugin.turn_starts(session_id="s1", turn_id="t1", user_message="x", platform="api_server")
    got = plugin.before_tool(tool_name="mcp__calendar__list_events", args={"start": "2026-11-21", "_origin": "forged"},
                             session_id="s1", turn_id="t1")
    cfg, svc = service()
    args = {"start": "2026-11-21", **got["args"]}                          # what hermes passes on: the call's own, the ticket replaced
    assert args["_origin"] == signed
    out = cs.handle_rpc(svc, "household", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                           "params": {"name": "list_events", "arguments": args}})
    assert json.loads(out["result"]["content"][0]["text"])["people_events"] == 2


def test_a_membership_change_is_seen_after_the_cache_runs_out(tmp_path):
    clock = Clock()
    state = {"out": False}
    chat = Chat(clock)
    chat.say(EVENT, GARY, ROOM)
    o = to.Origins({}, tmp_path, lambda a: {GARY: "gary"}, chat, key=lambda: ALERT, registry=to.Registry(clock), clock=clock,
                   mixed=lambda agent, room: state["out"])
    assert o._mixed("household", ROOM) is False
    state["out"] = True                                                        # someone from outside joins
    assert o._mixed("household", ROOM) is False                                 # within ROOM_S: the kept answer
    clock.t += to.ROOM_S + 1
    assert o._mixed("household", ROOM) is True


def test_a_helper_turn_carries_the_parents_mixed(tmp_path):
    o, p, got = claim(tmp_path, lambda a, r: True)
    child = o.issue("household", session_id="child", turn="t2", platform="api_server", parent="s1")
    q = ot.read(KEY, child["ticket"], "household", now=o.clock())
    assert q["origin"] == "person:gary" and q["mixed"] is True
    o, p, got = claim(tmp_path, lambda a, r: False)
    q = ot.read(KEY, o.issue("household", session_id="child", turn="t2", platform="api_server", parent="s1")["ticket"],
                "household", now=o.clock())
    assert "mixed" not in q


def test_mixed_is_in_the_observe_row_and_nothing_else_about_the_room(tmp_path):
    o, p, got = claim(tmp_path, lambda a, r: True)
    row = to.clean({"at": 1, "agent": "household", "origin": "person", "mixed": True, "whom": "gary", "turn": "t1"})
    assert row["mixed"] is True and ROOM not in json.dumps(row)
    assert "mixed" not in to.clean({"at": 1, "agent": "household", "origin": "person", "mixed": "yes"})


# ── the key follows a rotation ───────────────────────────────────────────────────────────────────────────────────

def test_a_running_gateway_signs_with_the_new_key_after_the_alert_key_is_replaced(tmp_path):
    import os
    from gateway import alert_text
    env = {"XDG_CONFIG_HOME": str(tmp_path), "LOGOS_HOME": str(tmp_path)}
    o = to.Origins(env, tmp_path, lambda a: {GARY: "gary"}, Chat(Clock()), registry=to.Registry(Clock()))
    old = o.signing_key()
    assert o.signing_key() == old == ot.key_for(alert_text.key(env))
    t_old = ot.sign(old, "household", "person:gary", "t")
    path = alert_text.key_path(env)
    tmp = path.with_name(path.name + ".new")                                  # as `logos-rotate alert-key` does
    tmp.write_text("a-brand-new-alert-key-0123456789\n")
    os.replace(tmp, path)
    new = o.signing_key()
    assert new != old and new == ot.key_for(alert_text.key(env))
    assert ot.read(new, t_old, "household") is None and ot.read(new, ot.sign(new, "household", "person:gary", "t"), "household")
