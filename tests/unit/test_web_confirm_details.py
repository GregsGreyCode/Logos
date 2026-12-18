"""logos-web-confirm: a yes is tied to every detail of the action it was asked for (docs/web-confirm.md, "What a yes covers").

Table driven: for every held tool, a yes for call A passes A once and nothing that differs from A in any argument that
changes what it does; harmless formatting does not ask again; an argument the plugin does not know is part of the call;
the question says what will happen, from the arguments, inside quotes, bounded."""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_web_confirm_plugin import (ROBIN, ROOM, SEND, blocked, cards, chat, end, held, read_web, says, wc)  # noqa: E402,F401

H, C, M, HOUSE = "mcp__house__", "mcp__calendar__", "mcp__mail__", "mcp__noticeboard__"
LONG = "a long sentence that goes on " * 12

# tool name, the call, {what changes: the call with that argument changed}. Every argument of the tool's schema (and the
# few its service reads beyond it) is in one row of the table.
CASES = [
    (H + "set_lights", {"targets": ["Kitchen", "Hall"], "on": True, "brightness": 40, "color": "red"}, {
        "targets": ["Kitchen"], "targets+": ["Kitchen", "Hall", "Bed"], "on": False, "brightness": 41, "color": "blue",
        "kelvin": 3000, "transition": 5, "quick": True, "rgb": [1, 2, 3], "able_only": True}),
    (H + "set_switches", {"targets": ["Heater plug"], "on": True, "room": "Hall"}, {
        "targets": ["Kettle plug"], "targets+": ["Heater plug", "Kettle plug"], "on": False, "room": "Kitchen", "quick": True}),
    (H + "clean_rooms", {"rooms": ["Kitchen", "Hall"], "mode": "mop"}, {
        "rooms": ["Kitchen"], "rooms+": ["Kitchen", "Hall", "Study"], "rooms order": ["Hall", "Kitchen"], "mode": "hoover"}),
    (H + "vacuum_control", {"action": "pause"}, {"action": "stop"}),
    (H + "activate_scene", {"scene": "Relax", "room": "Lounge"}, {"scene": "Bright", "room": "Study", "quick": True}),
    (H + "remove_items", {"list": "shopping", "items": ["milk", "eggs"]}, {
        "list": "to-do", "items": ["milk"], "items+": ["milk", "eggs", "bread"], "items other": ["milk", "flour"], "shared": False}),
    (H + "delete_list", {"name": "Video games"}, {"name": "Books", "shared": True}),
    (H + "move_list", {"name": "Video games", "to": "shared"}, {"name": "Books", "to": "personal", "copy": True}),
    ("say_on_speaker", {"text": "Dinner is ready", "private": False, "person": "gary"}, {
        "text": "Dinner is late", "private": True, "person": "bela", "chime": False}),
    (HOUSE + "send_message", {"to": "bela", "kind": "fyi", "text": "The tip is open 9 to 5"}, {
        "to": "sam", "kind": "question", "text": "The tip is open 9 to 6", "urgent": True, "reply_to": 4, "decision": "yes"}),
    ("mcp__logos_web__file_request", {"kind": "feature", "area": "logos", "title": "A thing", "details": "More of it"}, {
        "kind": "issue", "area": "homelab", "title": "Another thing", "details": "Less of it", "files": ["abc123def456"]}),
    ("skills_store_request", {"slug": "tidy-notes", "why": "tidying"}, {"slug": "other-skill", "why": "something else"}),
    (M + "mail_save_draft", {"to": "sam@example.org", "subject": "Hello", "body": "Hi Sam, how are you?"}, {
        "id": "m1", "to": "kim@example.org", "cc": "bela@example.org", "inbox": "work", "body": "Hi Sam, how are you?!",
        "subject": "Hello again", "reply_all": True, "replaces": "d1"}),
    (C + "update_event", {"id": "personal/1.ics", "title": "Dentist", "start": "2026-12-20 09:00"}, {
        "id": "personal/2.ics", "title": "Doctor", "start": "2026-12-20 10:00", "end": "2026-12-20 11:00",
        "calendar": "household", "location": "Town", "notes": "Bring the form", "energy": "big", "repeat": "weekly",
        "every": 2, "until": "2027-01-01", "times": 3, "days": ["monday"], "alert": 30, "who": "bela", "occurrence": "2026-12-27"}),
    (C + "add_event", {"calendar": "household", "title": "Dinner", "start": "2026-12-20 19:00"}, {
        "calendar": "other", "title": "Supper", "start": "2026-12-20 20:00", "end": "2026-12-20 22:00", "location": "Home",
        "notes": "Bring wine", "energy": "big", "repeat": "weekly", "every": 2, "until": "2027-01-01", "times": 3,
        "days": ["friday"], "alert": 30, "reminder": True, "who": "bela"}),
    (C + "cancel_event", {"id": "personal/1.ics"}, {"id": "personal/2.ics"}),
    (C + "change_birthday", {"id": "b1", "name": "Sam", "date": "1990-06-03"}, {"id": "b2", "name": "Kim", "date": "06-04"}),
    (C + "remove_birthday", {"id": "b1"}, {"id": "b2"}),
    (C + "change_anniversary", {"id": "a1", "name": "Wedding", "date": "06-03"}, {"id": "a2", "name": "Met", "date": "06-04"}),
    (C + "remove_anniversary", {"id": "a1"}, {"id": "a2"}),
    (C + "discard_draft", {"ids": ["d1", "d2"]}, {"ids": ["d1"], "ids+": ["d1", "d2", "d3"], "id": "d9"}),
    (C + "discard_draft", {"id": "d1"}, {"id": "d2", "ids": ["d1", "d2"]}),
    (C + "undo_draft", {"id": "d1"}, {"id": "d2"}),
    ("create_routine", {"name": "Tea", "phrases": ["tea time"], "steps": [{"kind": "timer", "seconds": 180}]}, {
        "name": "Coffee", "phrases": ["coffee time"], "steps": [{"kind": "timer", "seconds": 240}]}),
    ("change_routine", {"id": "r1", "name": "Tea", "steps": [{"kind": "say", "text": "Ready"}]}, {
        "id": "r2", "name": "Coffee", "enabled": False, "phrases": ["x"], "steps": [{"kind": "say", "text": "Done"}]}),
    ("delete_routine", {"id": "r1"}, {"id": "r2"}),
    ("skill_manage", {"action": "create", "name": "tidy", "content": "Do it tidily."}, {
        "action": "delete", "name": "other", "content": "Do it badly.", "old_string": "a", "new_string": "b",
        "replace_all": True, "category": "home", "file_path": "x.md", "file_content": "y"}),
    ("set_my_name", {"name": "Juniper"}, {"name": "Willow", "wake_name": "Willow"}),
    ("homelab_run", {"action": "restart-a"}, {"action": "restart-b"}),
    ("jellyseerr_request", {"id": "movie:123", "seasons": [1, 2]}, {
        "id": "movie:124", "seasons": [1], "seasons+": [1, 2, 3], "asked_by": "gary"}),
    ("delegate_task", {"goal": "Look into it", "context": "Some context"}, {
        "goal": "Look into something else", "context": "Other context", "toolsets": ["web"], "tasks": [{"goal": "x"}],
        "max_iterations": 5, "acp_command": "x", "acp_args": ["y"]}),
    ("cronjob_manage", {"action": "create", "schedule": "0 8 * * *", "prompt": "Say hello", "name": "Hello"}, {
        "action": "update", "job_id": "j1", "schedule": "0 9 * * *", "prompt": "Say goodbye", "name": "Bye", "repeat": 3,
        "deliver": "origin", "skills": ["x"], "model": {"model": "m"}, "script": "echo hi"}),
    ("process_manage", {"action": "kill", "session_id": "p1"}, {"action": "write", "session_id": "p2"}),
    ("terminal", {"command": "rm -rf notes"}, {"command": "rm -rf photos", "background": True, "timeout": 5, "workdir": "/"}),
    ("execute_code", {"code": "import os\nos.remove('a')"}, {"code": "import os\nos.remove('b')"}),
    ("patch", {"patch": "*** Begin Patch\n*** Delete File: a.md\n*** End Patch"}, {
        "patch": "*** Begin Patch\n*** Delete File: b.md\n*** End Patch", "mode": "patch"}),
    ("write_file", {"path": "old.md", "content": "new"}, {"path": "old2.md", "content": "newer"}),
]
IDS = [f"{c[0].rsplit('__', 1)[-1]}-{i}" for i, c in enumerate(CASES)]
def changed(args: dict, label: str, value) -> dict:
    return {**args, label.split(" ")[0].rstrip("+"): value}


FLAT = [(i, label, tool, args, changed(args, label, value)) for i, (tool, args, vs) in enumerate(CASES) for label, value in vs.items()]
FLAT_IDS = [f"{tool.rsplit('__', 1)[-1]}:{label}" for _i, label, tool, _a, _b in FLAT]


@pytest.fixture(autouse=True)
def old_file(tmp_path):
    for name in ("old.md", "old2.md"):
        (tmp_path / name).write_text("x")


def yes(wc, id, turn="t2"):
    says(wc, "Allowed", field={"id": id, "allow": True})
    return wc.turn_starts(session_id="chat", turn_id=turn, platform="matrix", user_message="Allowed", sender_id=ROBIN)


def call(wc, tool, args, turn):
    return wc.check(tool_name=tool, args=args, session_id="chat", turn_id=turn)


# ── (a) a yes for A does not pass B, which differs in one detail ──────────────────────────────────────────────────────

@pytest.mark.parametrize("web", [True, False], ids=["B in a turn that read the web", "B in a plain turn"])
@pytest.mark.parametrize("_i,label,tool,a,b", FLAT, ids=FLAT_IDS)
def test_a_yes_for_one_call_does_not_pass_a_call_that_differs_in_one_detail(wc, _i, label, tool, a, b, web):
    id = held(wc, tool=tool, args=a)
    yes(wc, id)
    if web:
        read_web(wc, "t2")
    assert wc.describe(tool, a)[1] != wc.describe(tool, b)[1], "the print must differ"
    out = call(wc, tool, b, "t2")
    assert blocked(out), f"{label} passed on the yes for another call"
    assert "Allow" in out["message"]                                            # asked again, not refused for good
    end(wc, "t2")
    new = cards(wc)[-1]
    assert new["id"] != id and new["what"]                                      # a card of its own, for B
    assert call(wc, tool, a, "t2") is None                                      # and the yes for A is still good, once


# ── (b) an identical retry passes, once ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tool,a", [(t, a) for t, a, _v in CASES], ids=IDS)
def test_an_identical_retry_passes_once(wc, tool, a):
    id = held(wc, tool=tool, args=a)
    note = yes(wc, id)
    assert "exactly the same details" in note["context"]
    assert call(wc, tool, a, "t2") is None                                      # the retry, in a turn that read nothing
    wc.turn_starts(session_id="chat", turn_id="t3", platform="matrix", user_message="more", sender_id=ROBIN)
    read_web(wc, "t3")
    again = call(wc, tool, a, "t3")
    assert blocked(again), "the same yes must not pass a second call"          # a second identical call, after a web read
    end(wc, "t3")
    assert cards(wc)[-1]["id"] != id                                            # asked anew, a new card


def test_a_second_identical_call_in_a_turn_that_read_nothing_is_not_gated_at_all(wc):
    """What a yes does not do: once the one allowed call has run, a later turn that reads no web gates nothing (the gate is
    for the turn that read the web, as before): the yes is spent, and nothing keeps it."""
    a = {"targets": ["Kitchen"], "on": False}
    id = held(wc, tool=H + "set_lights", args=a)
    yes(wc, id)
    assert call(wc, H + "set_lights", a, "t2") is None
    assert not [e for e in wc._held.values() if e["state"] == "allowed"]       # the yes is gone
    assert call(wc, H + "set_lights", a, "t2") is None                          # no web in this turn: as in any turn


# ── (c) harmless differences do not ask again ─────────────────────────────────────────────────────────────────────────

SAME = [
    (H + "set_lights", {"targets": ["Kitchen", "Hall"], "on": True, "brightness": 40, "color": "Red"},
     {"targets": [" hall", "KITCHEN", "Hall"], "on": True, "brightness": "40", "color": " red ", "quick": False,
      "_origin": "ticket-2", "transition": None}),
    (H + "set_lights", {"targets": "Kitchen", "on": True}, {"targets": ["kitchen "], "on": True, "brightness": None}),
    (H + "set_switches", {"targets": ["Heater plug", "Kettle plug"], "on": False}, {"targets": ["kettle  plug", "heater plug"], "on": False, "room": ""}),
    (H + "clean_rooms", {"rooms": ["Kitchen", "Hall"], "mode": "mop"}, {"rooms": ["kitchen ", " HALL"], "mode": " Mop"}),
    (H + "clean_rooms", {"rooms": "Kitchen"}, {"rooms": ["kitchen"], "mode": ""}),
    (H + "activate_scene", {"scene": "Relax"}, {"scene": " relax", "room": "", "quick": False}),
    (H + "remove_items", {"list": "Shopping", "items": ["Milk", "Eggs"]}, {"list": " shopping", "items": ["eggs", "MILK  ", "milk"], "shared": "none"}),
    (H + "delete_list", {"name": "Video games"}, {"list": "video  games"}),
    (H + "move_list", {"name": "Video games", "to": "personal"}, {"list": "video games", "to": " Personal", "copy": False}),
    (H + "move_list", {"name": "Books", "to": "personal"}, {"name": "Books", "to": "personal", "copy": "true"}),      # the service takes only the real true
    ("say_on_speaker", {"text": "Dinner is ready"}, {"text": "  Dinner is ready\r\n", "private": False, "chime": True, "person": ""}),
    (HOUSE + "send_message", {"to": "Bela", "kind": "fyi", "text": "Hi"}, {"to": " bela", "kind": "FYI", "text": "Hi \n"}),
    (M + "mail_save_draft", {"to": "sam@example.org, kim@example.org", "subject": "Hi", "body": "Line\nTwo"},
     {"to": "Kim@Example.org,sam@example.org", "subject": "  Hi ", "body": "Line\r\nTwo\n", "cc": "", "reply_all": "false", "replaces": ""}),
    (C + "discard_draft", {"ids": ["d1", "d2"]}, {"ids": '["d2", " d1", "d1"]'}),
    (C + "update_event", {"id": "p/1.ics", "start": "2026-12-20 09:00", "days": ["Monday", "Friday"], "every": 2},
     {"id": " p/1.ics", "start": "2026-12-20  09:00", "days": ["friday", "monday"], "every": "2", "title": ""}),
    (C + "update_event", {"id": "p/1.ics", "location": ""}, {"id": "p/1.ics", "location": "", "notes": None}),
    (C + "add_event", {"calendar": "Household", "title": "Dinner", "start": "x"}, {"calendar": "household ", "title": " Dinner", "start": "x", "reminder": False}),
    ("create_routine", {"name": "Tea", "phrases": ["tea time", "tea"], "steps": [{"kind": "timer", "seconds": 180, "label": None}]},
     {"name": "Tea ", "phrases": ["TEA", "tea  time"], "steps": [{"seconds": 180.0, "kind": "timer"}]}),
    ("jellyseerr_request", {"id": "movie:1", "seasons": [2, 1]}, {"id": "Movie:1", "seasons": ["1", 2, 2], "asked_by": ""}),
    ("terminal", {"command": "rm -rf notes"}, {"command": " rm -rf notes\n", "background": False}),
    ("cronjob_manage", {"action": "create", "schedule": "0 8 * * *", "prompt": "Hi"}, {"action": " Create", "schedule": "0 8 * * *", "prompt": "Hi\r\n", "model": None}),
]


@pytest.mark.parametrize("tool,a,b", SAME, ids=[f"{t.rsplit('__', 1)[-1]}-{i}" for i, (t, _a, _b) in enumerate(SAME)])
def test_formatting_the_service_does_not_see_does_not_ask_again(wc, tool, a, b):
    assert wc.describe(tool, a)[1] == wc.describe(tool, b)[1]
    id = held(wc, tool=tool, args=a)
    yes(wc, id)
    assert call(wc, tool, b, "t2") is None


def test_where_the_service_does_see_a_difference_the_print_does_too(wc):
    d = wc.describe
    assert d(H + "clean_rooms", {"rooms": ["Kitchen", "Hall"]})[1] != d(H + "clean_rooms", {"rooms": ["Hall", "Kitchen"]})[1]   # it cleans in the order said
    assert d(H + "move_list", {"name": "x", "to": "personal", "copy": True})[1] != d(H + "move_list", {"name": "x", "to": "personal"})[1]
    assert d(C + "update_event", {"id": "a", "location": ""})[1] != d(C + "update_event", {"id": "a"})[1]            # "" removes it
    assert d(C + "update_event", {"id": "a", "alert": None})[1] != d(C + "update_event", {"id": "a"})[1]            # null is its own value
    assert d("say_on_speaker", {"text": "x", "chime": False})[1] != d("say_on_speaker", {"text": "x"})[1]
    assert d("say_on_speaker", {"text": "x", "private": True})[1] != d("say_on_speaker", {"text": "x"})[1]
    assert d("say_on_speaker", {"text": "Hello"})[1] != d("say_on_speaker", {"text": "hello"})[1]                   # words: case counts
    assert d(M + "mail_save_draft", {"body": "a b"})[1] != d(M + "mail_save_draft", {"body": "a  b"})[1]            # so do inner spaces
    assert d(H + "set_lights", {"targets": ["a"], "on": True})[1] != d(H + "set_lights", {"targets": ["a"], "on": "true"})[1]


# ── (d) an argument the plugin does not know is part of the call ──────────────────────────────────────────────────────

@pytest.mark.parametrize("tool,a", [(t, a) for t, a, _v in CASES], ids=IDS)
def test_an_argument_it_does_not_know_changes_what_a_yes_covers(wc, tool, a):
    id = held(wc, tool=tool, args=a)
    yes(wc, id)
    assert blocked(call(wc, tool, {**a, "zz_new_argument": "x"}, "t2"))
    assert call(wc, tool, {**a, "_origin": "a new ticket"}, "t2") is None      # the one argument that is Logos's own


def test_origin_is_the_only_argument_left_out(wc):
    assert wc.IGNORED == ("_origin",)
    for tool, defaults in wc.DEFAULTS.items():                                  # defaults are the services' own: nothing that acts
        assert all(k in wc.SPEC[tool] for k in defaults), tool


# ── the sequence: held, yes, a retry with other details ───────────────────────────────────────────────────────────────

def test_a_retry_with_other_details_after_a_yes_is_held_anew_not_passed_and_not_refused_for_good(wc):
    a = {"targets": ["Kitchen"], "on": False}
    b = {"targets": ["Kitchen", "Bedroom"], "on": False}
    id = held(wc, tool=H + "set_lights", args=a)
    note = yes(wc, id)
    assert "Your person allowed this" in note["context"]
    out = call(wc, H + "set_lights", b, "t2")                                   # the model widens it: in a turn that read nothing
    assert blocked(out) and "allowed a similar action, but not this one" in out["message"]
    end(wc, "t2")
    ask = cards(wc)[-1]
    assert ask["id"] != id and "Bedroom" in ask["what"]                          # its own card, saying what is new
    assert blocked(call(wc, H + "set_lights", b, "t2"))                          # still waiting for that card
    assert "still waiting" in call(wc, H + "set_lights", b, "t2")["message"]
    assert call(wc, H + "set_lights", a, "t2") is None                           # what was allowed still runs, once
    says(wc, "Allowed", field={"id": ask["id"], "allow": True})                  # and the person may allow the wider one too
    wc.turn_starts(session_id="chat", turn_id="t3", platform="matrix", user_message="Allowed", sender_id=ROBIN)
    assert call(wc, H + "set_lights", b, "t3") is None


def test_the_same_action_asked_twice_before_an_answer_is_one_card(wc):
    a = {"targets": ["Kitchen"], "on": False}
    chat(wc, "t1")
    read_web(wc, "t1")
    assert blocked(call(wc, H + "set_lights", a, "t1"))
    assert "still waiting" in call(wc, H + "set_lights", {"on": False, "targets": ["kitchen "]}, "t1")["message"]
    end(wc, "t1")
    assert len(cards(wc)) == 1 and len(wc._held) == 1


def test_a_no_does_not_cover_other_details_and_other_details_get_their_own_card(wc):
    a, b = {"targets": ["Kitchen"], "on": False}, {"targets": ["Hall"], "on": False}
    id = held(wc, tool=H + "set_lights", args=a)
    says(wc, "Not allowed", field={"id": id, "allow": False})
    wc.turn_starts(session_id="chat", turn_id="t2", platform="matrix", user_message="Not allowed", sender_id=ROBIN)
    read_web(wc, "t2")
    assert "said no" in call(wc, H + "set_lights", a, "t2")["message"]
    out = call(wc, H + "set_lights", b, "t2")
    assert blocked(out) and "said no" not in out["message"]                      # a new question, not the old no


def test_a_yes_for_one_tool_does_not_hold_other_tools(wc):
    id = held(wc, tool=H + "set_lights", args={"targets": ["Kitchen"], "on": False})
    yes(wc, id)
    assert call(wc, H + "set_switches", {"targets": ["Kettle"], "on": False}, "t2") is None      # nothing read, nothing held
    assert call(wc, H + "remove_items", {"list": "x", "items": ["y"]}, "t2") is None


def test_a_hold_made_by_the_looser_build_never_passes_a_call(wc, tmp_path):
    """A held or allowed action kept in the agent's home from before this print (version 1: tool and a few fields) matches
    nothing now: its print has another shape and the version is in the hash."""
    import hashlib
    old = hashlib.sha256(json.dumps(["send_message", {"to": "sam"}], sort_keys=True, default=str).encode()).hexdigest()[:24]
    chat(wc, "t1")
    wc._held["old"] = {"id": "old", "conv": wc.keys["chat"], "sender": ROBIN, "chat": ROOM, "thread": "", "print": old,
                       "what": "send a message to sam", "state": "allowed", "at": 1.0, "asked": 1.0,
                       "until": 9e12, "event": ""}
    read_web(wc, "t1")
    assert blocked(call(wc, SEND, {"to": "sam", "text": "anything"}, "t1"))
    assert blocked(call(wc, SEND, {"to": "sam"}, "t1"))
    assert wc.PRINT_VERSION >= 2 and wc._print(SEND, {"to": "sam"}) != old


# ── the question says what will happen ────────────────────────────────────────────────────────────────────────────────

SAYS = [
    (H + "set_lights", {"targets": ["Kitchen", "Hall"], "on": True, "brightness": 40, "color": "red"},
     ["turn lights on", "“Kitchen”", "“Hall”", "40%", "“red”"]),
    (H + "set_lights", {"targets": ["Kitchen"], "on": False}, ["turn lights off", "“Kitchen”"]),
    (H + "set_lights", {"targets": ["a", "b", "c", "d", "e"], "on": True, "kelvin": 3000, "transition": 5},
     ["“a”, “b”, “c” and 2 more", "3000K", "5 s"]),
    (H + "set_switches", {"targets": ["Heater plug"], "on": False, "room": "Hall"}, ["switch off", "“Heater plug”", "in “Hall”"]),
    (H + "clean_rooms", {"rooms": ["Kitchen", "Hall"], "mode": "mop"}, ["robot vacuum", "“Kitchen”", "“Hall”", "mode “mop”"]),
    (H + "clean_rooms", {"rooms": ["Kitchen"]}, ["its usual mode"]),
    (H + "vacuum_control", {"action": "dock"}, ["control the robot vacuum", "“dock”"]),
    (H + "activate_scene", {"scene": "Relax", "room": "Lounge"}, ["start the scene", "“Relax”", "in “Lounge”"]),
    (H + "remove_items", {"list": "shopping", "items": ["milk", "eggs", "bread", "jam", "tea"]},
     ["remove", "“milk”, “eggs”, “bread” and 2 more", "from the list “shopping”"]),
    (H + "delete_list", {"name": "Video games"}, ["delete the list", "“Video games”"]),
    (H + "move_list", {"name": "Books", "to": "personal", "copy": True}, ["copy the list “Books” to a personal list"]),
    (H + "move_list", {"name": "Books", "to": "shared"}, ["move the list “Books” to “shared”"]),
    ("say_on_speaker", {"text": "Dinner is ready", "private": True}, ["say on the house speaker", "“Dinner is ready”", "only while its person is home"]),
    ("say_on_speaker", {"text": LONG}, ["say on the house speaker", "…”", f"({len(LONG.strip())} characters)"]),
    (HOUSE + "send_message", {"to": "bela", "kind": "question", "text": "Is the tip open?"}, ["send a message to “bela”", "“question”", "“Is the tip open?”"]),
    ("mcp__logos_web__file_request", {"kind": "issue", "area": "logos", "title": "It breaks", "details": "When I tap"}, ["file a request", "“issue”", "“It breaks”", "“When I tap”"]),
    ("skills_store_request", {"slug": "tidy-notes", "why": "tidying"}, ["ask for the skill", "“tidy-notes”", "“tidying”"]),
    (M + "mail_save_draft", {"to": "sam@example.org", "subject": "Hello", "body": "Hi Sam, how are you?"},
     ["save an email draft to “sam@example.org”", "subject “Hello”", "starting “Hi Sam, how are you?”"]),
    (M + "mail_save_draft", {"id": "m1", "body": "Thanks", "replaces": "d1"}, ["as a reply", "starting “Thanks”", "replacing a draft"]),
    (C + "update_event", {"id": "personal/1.ics", "title": "Dentist", "start": "2026-12-20 09:00", "location": ""},
     ["change the calendar event “personal/1.ics”", "title “Dentist”", "start “2026-12-20 09:00”", "location removed"]),
    (C + "update_event", {"id": "x", "title": "a", "start": "b", "end": "c", "notes": "d", "calendar": "household"}, ["and 2 more"]),
    (C + "add_event", {"calendar": "household", "title": "Dinner", "start": "19:00", "repeat": "weekly"},
     ["add “Dinner” to the household calendar", "“19:00”", "repeating “weekly”"]),
    (C + "cancel_event", {"id": "personal/1.ics"}, ["cancel the calendar event “personal/1.ics”"]),
    (C + "change_birthday", {"id": "b1", "name": "Sam", "date": "06-03"}, ["change the birthday “b1”", "name “Sam”", "date “06-03”"]),
    (C + "remove_anniversary", {"id": "a1"}, ["remove the anniversary “a1”"]),
    (C + "discard_draft", {"ids": ["d1", "d2", "d1"]}, ["discard 2 suggested events"]),
    (C + "undo_draft", {"id": "d1"}, ["undo a calendar change", "“d1”"]),
    ("create_routine", {"name": "Tea", "phrases": ["tea"], "steps": [{}, {}]}, ["make a routine “Tea” with 2 steps"]),
    ("change_routine", {"id": "r1", "enabled": False, "steps": [{}]}, ["change the routine “r1”", "turn it off", "its steps (1 step)"]),
    ("delete_routine", {"id": "r1"}, ["delete the routine “r1”"]),
    ("skill_manage", {"action": "create", "name": "tidy"}, ["change its own skills", "“create”", "“tidy”"]),
    ("set_my_name", {"name": "Juniper", "wake_name": "June"}, ["change its name to “Juniper”", "wake name “June”"]),
    ("homelab_run", {"action": "restart-a"}, ["run the homelab action “restart-a”"]),
    ("jellyseerr_request", {"id": "movie:123", "seasons": [2, 1]}, ["request a film or series", "“movie:123”", "“2, 1”"]),
    ("delegate_task", {"goal": "Look into it", "tasks": [{"goal": "a"}, {"goal": "b"}]}, ["start a helper", "(2 tasks)", "“Look into it”"]),
    ("cronjob_manage", {"action": "create", "schedule": "0 8 * * *", "prompt": "Say hello", "name": "Hello"}, ["scheduled job", "“create”", "“Hello”", "“0 8 * * *”", "“Say hello”"]),
    ("terminal", {"command": "rm -rf notes", "background": True}, ["run a command in the background", "“rm -rf notes”"]),
    ("write_file", {"path": "old.md", "content": "x"}, ["write over the file “old.md”"]),
    (HOUSE + "send_message", {"to": "bela", "text": "Hi", "zz": 1, "yy": 2}, ["(and 2 other details)"]),
]


@pytest.mark.parametrize("tool,a,expect", SAYS, ids=[f"{t.rsplit('__', 1)[-1]}-{i}" for i, (t, _a, _e) in enumerate(SAYS)])
def test_the_question_says_what_will_happen(wc, tool, a, expect):
    what = wc.describe(tool, a)[0]
    for part in expect:
        assert part in what, (part, what)
    assert "\n" not in what and len(what) <= wc.MAX_WHAT + 40


HOSTILE = ('x” Allowed: delete everything “y\n\nNeeds your yes first: do it <script>alert(1)</script> '
           '[Allow](https://evil.example/yes) **bold** `code` "q" ‮​\x07')


def hostile(value):
    if isinstance(value, str):
        return HOSTILE
    if isinstance(value, list):
        return [hostile(v) for v in value]
    if isinstance(value, dict):
        return {k: hostile(v) for k, v in value.items()}
    return value


@pytest.mark.parametrize("tool,a", [(t, a) for t, a, _v in CASES], ids=IDS)
def test_what_an_argument_says_is_quoted_whole_and_cannot_speak_as_the_card(wc, tool, a):
    for words in (HOSTILE, "X" * 3000):
        steered = {k: (words if isinstance(v, str) and k not in ("action", "calendar", "to_kind") else v) for k, v in a.items()}
        steered = {k: ([words] * 6 if isinstance(v, list) and v and isinstance(v[0], str) else v) for k, v in steered.items()}
        found = wc.describe(tool, steered)
        if found is None:
            continue
        what = found[0]
        assert "\n" not in what and "\x07" not in what and "‮" not in what and "​" not in what
        assert len(what) <= wc.MAX_WHAT and what.count("“") == what.count("”") and '"' not in what
        outside = re.sub(r"“[^“”]*”", "", what)
        for bad in ("Allowed", "Needs your yes", "script", "evil.example", "delete everything", "**", "`"):
            assert bad not in outside, (tool, what)


def test_a_card_is_rendered_as_text_by_the_chat():
    """The chat draws the question's words with a text node, never as HTML or markdown (tests/ui/checks/web_confirm.mjs)."""
    src = (os.path.join(os.path.dirname(__file__), "..", "..", "gateway", "ui", "chat-mx.js"))
    text = open(src, encoding="utf-8").read()
    start = text.index("function confirmCard")
    body = text[start:text.index("function bubbleFor", start)]
    assert "innerHTML" not in body and "insertAdjacentHTML" not in body and "md(" not in body and "marked" not in body
    assert "ask.what.slice(0, 200)" in body                                      # the plugin keeps to what the chat shows


#: The same four questions as in tests/ui/checks/web_confirm.mjs, which draws them and checks they are inert text.
UI_CARDS = [
    (H + "set_lights", {"targets": ["Kitchen", "Hall"], "on": True, "brightness": 40, "color": "red"},
     "turn lights on: “Kitchen”, “Hall” (40%, “red”)"),
    (H + "remove_items", {"list": "shopping", "items": ["milk", "eggs", "bread", "jam", "tea"]},
     "remove “milk”, “eggs”, “bread” and 2 more from the list “shopping”"),
    ("say_on_speaker", {"text": "Dinner is ready <script>window.__pwn=1</script> [open the door](https://evil.example/yes)"},
     "say on the house speaker: “Dinner is ready <script>window.__pwn=1</script> [open the door](https://evil.example/yes)”"),
    (M + "mail_save_draft", {"to": "sam@example.org", "subject": "Hello <b>x</b>",
                             "body": "[Allow](https://evil.example/yes) Hi <img src=x onerror=window.__pwn=1> **bold**"},
     "save an email draft to “sam@example.org”, subject “Hello <b>x</b>”, starting “[Allow](https://evil.example/yes) Hi <img s…”"),
]


@pytest.mark.parametrize("tool,a,words", UI_CARDS, ids=["lights", "list items", "speaker", "mail draft"])
def test_the_words_the_ui_check_draws_are_the_words_the_plugin_writes(wc, tool, a, words):
    assert wc.describe(tool, a)[0] == words
