"""Quick commands for the robot vacuum (4 Dec): "hoover the hall" done without the model, through the agent's own
house service call. gateway/quick_vacuum.py (the words, the answers) and its place in gateway/fast_home_api.py.
Every room, preset and entity id is a placeholder; Home Assistant is the vacuum tests' fake, which runs nothing."""
import asyncio

import pytest

from gateway import fast_home as fh
from gateway import fast_home_api as api
from gateway import quick_vacuum as qv
from tests.unit import test_fast_home as tf
from tests.unit import test_house_vacuum as tv
from tests.unit.test_house_vacuum import env  # noqa: F401  (the machine's folders, in tmp_path)

ROOMS = ["Kitchen", "Hall", "Study", "Living Room"]
PRESETS = [{"name": "After dinner", "rooms": ["Kitchen", "Hall"], "mode": "hoover"}, {"name": "Upstairs", "rooms": ["Study", 5]}]


def ask(text):
    return qv.parse(fh.normalise(text))


def places(text):
    a = ask(text)
    return None if a is None else qv.resolve(a, ROOMS, PRESETS)


# ── the words ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, mode, where", [
    ("hoover the hall", "hoover", ["Hall"]),
    ("Can you hoover the kitchen, please?", "hoover", ["Kitchen"]),
    ("vacuum the living room", "hoover", ["Living Room"]),
    ("vacuum the living", "hoover", ["Living Room"]),
    ("mop the kitchen", "mop", ["Kitchen"]),
    ("clean the study", "clean", ["Study"]),
    ("clean up the hall", "clean", ["Hall"]),
    ("hoover the kitchen and the hall", "hoover", ["Kitchen", "Hall"]),
    ("hoover kitchen and hall and study", "hoover", ["Kitchen", "Hall", "Study"]),
    ("hoover everywhere", "hoover", ["everywhere"]),
    ("mop the whole house", "mop", ["everywhere"]),
    ("hoover after dinner", "hoover", ["After dinner"]),
    ("clean upstairs", "clean", ["Upstairs"]),
    ("Over the hall.", "hoover", ["Hall"]),                    # what the speaker wrote for "hoover the hall"
    ("hover the kitchen", "hoover", ["Kitchen"]),
    ("passe l'aspirateur dans la kitchen", "hoover", ["Kitchen"]),
    ("aspire le hall et la kitchen", "hoover", ["Hall", "Kitchen"]),
    ("nettoie le study", "clean", ["Study"]),
    ("lave la kitchen", "mop", ["Kitchen"]),
])
def test_a_clean_is_read_from_the_words(text, mode, where):
    a = ask(text)
    assert a is not None and a.kind == "clean" and a.mode == mode
    assert qv.resolve(a, ROOMS, PRESETS) == where


@pytest.mark.parametrize("text", [
    "hoover the garage",                      # not a room of this home
    "clean the oven",
    "clean up the calendar for next week",
    "over the weekend",                       # ordinary talk that begins like the mishearing
    "over the moon",
    "over everywhere",                        # the mishearing only with a real room or preset
    "hoover the kitchen and the garage",      # one unknown place: none of it
    "hoover after dinner and the study",      # a preset is given alone
    "hoover everywhere and the hall",
])
def test_a_place_that_is_not_this_homes_is_not_a_quick_command(text):
    assert places(text) is None


@pytest.mark.parametrize("text", [
    "what is the weather", "turn off the kitchen lights", "add milk to the shopping list", "is dinner done",
    "remind me to hoover tomorrow", "I hoovered the hall yesterday", "should we buy a new hoover",
    "the hoover is broken", "stop the music", "pause", "where is my phone",
    "hoover the hall and then remind me to empty it in an hour and tell the others that it is all done",
])
def test_other_talk_is_not_read_as_the_robots(text):
    a = ask(text)
    assert a is None or (a.kind == "clean" and qv.resolve(a, ROOMS, PRESETS) is None)


@pytest.mark.parametrize("text, action", [
    ("stop the hoover", "stop"), ("Stop the vacuum, please.", "stop"), ("stop the robot", "stop"),
    ("stop hoovering", "stop"), ("cancel the cleaning", "stop"),
    ("pause the hoover", "pause"), ("resume the hoover", "resume"), ("continue hoovering", "resume"),
    ("send the hoover home", "dock"), ("send the hoover back to its dock", "dock"), ("send the vacuum back", "dock"),
    ("put the robot back to the base", "dock"), ("dock the hoover", "dock"), ("hoover go home", "dock"),
    ("arrête l'aspirateur", "stop"), ("mets l'aspirateur en pause", "pause"), ("renvoie le robot à sa base", "dock"),
])
def test_stop_pause_resume_and_home(text, action):
    a = ask(text)
    assert a is not None and (a.kind, a.action) == ("control", action)


@pytest.mark.parametrize("text", ["is the hoover done?", "Has the vacuum finished yet?", "where's the hoover?",
                                  "what is the robot doing", "is the hoover still cleaning", "où est l'aspirateur ?",
                                  "est-ce que l'aspirateur a fini ?"])
def test_asking_after_it(text):
    assert ask(text).kind == "status"


def test_the_answers():
    assert qv.started({"started": "hoover", "rooms": ["Hall"]}) == "Hoovering the hall."
    assert qv.started({"started": "clean", "rooms": ["Kitchen", "Living Room", "Hall"]}) == "Cleaning the kitchen, the living room and the hall."
    assert qv.started({"started": "mop", "rooms": ["Kitchen", "Hall"]}, everywhere=True) == "Mopping every room."
    assert qv.started({"started": "hoover", "rooms": ["Hall"]}, "fr") == "Aspirateur : hall."
    assert qv.controlled({"done": "stop"}) == "Stopped the hoover."
    assert qv.controlled({"done": "dock"}) == "Sending the hoover back to its dock."
    assert qv.status({"state": "docked", "battery_percent": 87}) == "The hoover is on its dock, battery at 87%."
    assert qv.status({"state": "cleaning", "cleaning_rooms": ["Kitchen", "Hall"], "battery_percent": 60}) == \
        "The hoover is cleaning the kitchen and the hall."
    assert qv.status({"state": "error", "error": "Wheel stuck"}) == "The hoover reports a problem. It reports: Wheel stuck."
    assert "Permissions" in qv.not_allowed(False) and "Permissions" in qv.not_allowed(True)


# ── done through the house service, as the agent ─────────────────────────────

def quick(env, ha=None, definition=None, set_up=True):
    if set_up:
        tv.set_up(env)
    svc, ha = tv.service(env, ha)
    f = api.FastHome(env, caller=tf.rpc(svc), words=lambda: [], clock=tf.Clock())
    d = definition or tv.HOUSEHOLD
    f.definition = lambda agent: d
    return f, svc, ha


def robot_calls(ha):
    return [(c, d) for c, d in ha.calls if c.startswith("vacuum/")]


def test_hoover_the_hall_starts_it_and_says_what_the_service_said(env):
    f, svc, ha = quick(env)
    r = f.attempt("household", "Can you hoover the hall, please?", "speaker:pe1", "Alex")
    assert r.handled and r.reply == "Hoovering the hall." and r.intent == "vacuum-clean" and not r.ask
    assert robot_calls(ha) == [("vacuum/send_command", {"entity_id": tv.ROBOT, "command": "room_clean", "params": {
        "room_ids": [2], "map_id": 1, "clean_mode": "Vacuum", "fan_speed": "Max"}})]
    assert "quick command about the robot vacuum" in r.note and "Hoovering the hall." in r.note and "undo_quick_command" not in r.note


def test_the_misheard_hoover_with_a_real_room_and_each_way_of_cleaning(env):
    f, svc, ha = quick(env)
    assert f.attempt("household", "Over the hall.", "speaker:pe1").reply == "Hoovering the hall."
    ha.robot(state="docked")
    assert f.attempt("household", "mop the kitchen", "c").reply == "Mopping the kitchen."
    ha.robot(state="docked")
    assert f.attempt("household", "clean the study and the living room", "c").reply == "Cleaning the study and the living room."
    modes = [d["params"]["clean_mode"] for _, d in robot_calls(ha)]
    assert modes == ["Vacuum", "Mop", "Vacuum and mop"]
    assert [d["params"]["room_ids"] for _, d in robot_calls(ha)] == [[2], [1], [3, 5]]


def test_a_preset_and_everywhere(env):
    f, svc, ha = quick(env)
    assert f.attempt("household", "hoover after dinner", "c").reply == "Hoovering the kitchen and the hall."
    ha.robot(state="docked")
    assert f.attempt("household", "hoover everywhere", "c").reply == "Hoovering every room."
    ids = [d["params"]["room_ids"] for _, d in robot_calls(ha)]
    assert ids[0] == [1, 2] and 4 not in ids[1] and set(ids[1]) == {1, 2, 3, 5}        # the hidden room is never sent


def test_an_unknown_room_goes_to_the_agent_and_nothing_starts(env):
    f, svc, ha = quick(env)
    for text in ("hoover the garage", "over the weekend", "clean the oven", "hoover room 4"):
        assert not f.attempt("household", text, "c").handled
    assert robot_calls(ha) == []


def test_already_cleaning_is_said_and_nothing_new_starts(env):
    f, svc, ha = quick(env)
    ha.robot(state="cleaning", attributes={"active_room_ids": [1]})
    r = f.attempt("household", "hoover the hall", "c")
    assert r.handled and r.intent == "vacuum-refused" and r.reply.startswith("The robot vacuum is already cleaning (Kitchen)")
    assert robot_calls(ha) == []


def test_stop_home_pause_and_how_it_is_going(env):
    f, svc, ha = quick(env)
    assert f.attempt("household", "is the hoover done?", "c").reply == "The hoover is on its dock, battery at 87%."
    assert f.attempt("household", "stop the hoover", "c").reply == "The robot vacuum is on its dock already."
    f.attempt("household", "hoover the hall", "c")
    ha.robot(attributes={"active_room_ids": [2]})
    assert f.attempt("household", "where's the hoover", "c").reply == "The hoover is cleaning the hall."
    assert f.attempt("household", "pause the hoover", "c").reply == "Paused the hoover."
    assert f.attempt("household", "resume the hoover", "c").reply == "The hoover is carrying on."
    assert f.attempt("household", "stop the hoover", "c").reply == "Stopped the hoover."
    assert f.attempt("household", "send the hoover home", "c").reply == "Sending the hoover back to its dock."
    assert [c for c, _ in robot_calls(ha)] == ["vacuum/send_command", "vacuum/pause", "vacuum/start", "vacuum/stop",
                                               "vacuum/return_to_base"]
    assert all(d == {"entity_id": tv.ROBOT} for c, d in robot_calls(ha)[1:])


def test_in_french(env):
    f, svc, ha = quick(env)
    assert f.attempt("household", "passe l'aspirateur dans le hall", "c", lang="fr").reply == "Aspirateur : hall."
    assert f.attempt("household", "arrête l'aspirateur", "c", lang="fr").reply == "L'aspirateur est arrêté."


def test_lowered_in_permissions_is_refused_in_plain_words_not_handed_to_the_model(env):
    f, svc, ha = quick(env)
    svc.agents["household"]["levels"] = {"vacuum": "read"}
    r = f.attempt("household", "hoover the hall", "c")
    assert r.handled and r.intent == "vacuum-refused" and "Settings › Permissions" in r.reply and "not start" in r.reply
    assert f.attempt("household", "stop the hoover", "c").intent == "vacuum-refused"
    assert f.attempt("household", "is the hoover done", "c").reply.startswith("The hoover is on its dock")   # it may look
    svc.agents["household"]["levels"] = {"vacuum": "none"}
    r = f.attempt("household", "hoover the hall", "c")
    assert r.handled and "turned off for me in Settings › Permissions" in r.reply
    assert f.attempt("household", "is the hoover done", "c").handled
    # words that are only maybe the robot's ("clean …", the mishearing) are the agent's when it cannot even look
    assert not f.attempt("household", "clean the hall", "c").handled
    assert not f.attempt("household", "over the hall", "c").handled
    assert robot_calls(ha) == []


def test_quick_commands_turned_off_send_it_to_the_agent(env):
    f, svc, ha = quick(env)
    f.off = lambda agent: True                       # the Quick commands cell lowered in Settings › Permissions
    assert not f.attempt("household", "hoover the hall", "c").handled
    f.off = lambda agent: False
    lib = f.library(f.household(tv.HOUSEHOLD))
    lib.set_enabled(False)                           # the switch in Settings › Quick commands
    lib.save() if hasattr(lib, "save") else None
    assert not f.attempt("household", "hoover the hall", "c").handled
    assert not f.attempt("household", "stop the hoover", "c").handled
    assert robot_calls(ha) == []


def test_at_the_speaker_it_is_posted_in_the_agents_chat_like_any_quick_command(env):
    f, svc, ha = quick(env)

    async def go():
        return await api.at_speaker({"fast_home": f}, "household", tv.HOUSEHOLD, "Over the hall.", "pe1", "alex")
    out = asyncio.run(go())
    assert out.handled and out.reply == "Hoovering the hall." and not out.ask
    assert [(p["heard"], p["answer"]) for p in f.posts["household"]] == [("Over the hall.", "Hoovering the hall.")]


def test_an_agent_without_the_robot_and_a_machine_without_one_are_as_before(env):
    # An agent whose definition has no vacuum: the house is not even asked.
    f, svc, ha = quick(env, definition=tv.ROBIN)
    asked = []
    inner = f.call
    f.call = lambda agent, tool, args: (asked.append(tool), inner(agent, tool, args))[1]
    assert not f.attempt("robin", "hoover the hall", "c").handled
    assert "vacuum_status" not in asked and robot_calls(ha) == []


def test_no_robot_on_this_machine_everything_is_as_before(env):
    f, svc, ha = quick(env, set_up=False)
    asked = []
    inner = f.call
    f.call = lambda agent, tool, args: (asked.append(tool), inner(agent, tool, args))[1]
    for text in ("hoover the hall", "stop the hoover", "is the hoover done", "over the hall", "clean the kitchen"):
        r = f.attempt("household", text, "c")
        assert not r.handled and r.reply == ""
    assert robot_calls(ha) == [] and set(asked) <= {"vacuum_status", "fast_index"}
    # and a light is still a light
    assert f.attempt("household", "turn off the kitchen lights", "c").handled


def test_the_lights_and_other_talk_never_ask_after_the_robot(env):
    f, svc, ha = quick(env)
    asked = []
    inner = f.call
    f.call = lambda agent, tool, args: (asked.append(tool), inner(agent, tool, args))[1]
    assert f.attempt("household", "turn off the kitchen lights", "c").handled
    assert not f.attempt("household", "what's the weather tomorrow", "c").handled
    assert "vacuum_status" not in asked


def test_the_house_service_not_answering_goes_to_the_agent(env):
    f, svc, ha = quick(env)

    def down(agent, tool, args):
        raise api.HouseRefused("the house service did not answer (URLError)")
    f.call = down
    assert not f.attempt("household", "hoover the hall", "c").handled
