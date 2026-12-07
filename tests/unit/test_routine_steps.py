"""The steps of a routine that starts when you say something (6 Dec): a scene, lights, an item on a household list,
a wait, and a request for the agent; who may use each (Settings › Permissions, asked when a step is made and again
when it runs); a step that cannot be done skipped with a line in the chat; and the record of the last runs.
gateway/routines.py and gateway/routines_api.py; the timer and say steps are in test_routines.py. The house is the
quick commands' own test house (tests/unit/test_fast_home.py), with made-up scenes and lists added."""
from __future__ import annotations

import asyncio
import json
import stat
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import fast_home_api
from gateway import permission_table
from gateway import routines as ro
from gateway import routines_api as api
from gateway import tts
from tests.unit.test_fast_home import HOUSEHOLD, FakeLinks, speaker_home  # noqa: F401  (a fixture)
from tests.unit.test_routines import ENTITY, GARY, _app, _speak

REPO = Path(__file__).resolve().parents[2]
SCENES = [{"id": "scene.lounge_cinema", "name": "Cinema", "room": "Lounge"},
          {"id": "scene.bedroom_cinema", "name": "Cinema", "room": "Bedroom"},
          {"id": "scene.kitchen_bright", "name": "Bright", "room": "Kitchen"}]
CINEMA = {"kind": "scene", "scene": "scene.lounge_cinema", "name": "Cinema", "room": "Lounge"}
KITCHEN_OFF = {"kind": "lights", "entities": ["area.kitchen"], "names": {"area.kitchen": "Kitchen"}, "what": "kitchen lights", "on": False}
OVEN = {"kind": "list_add", "list": "Shopping list", "item": "Check the oven"}


class House:
    """The test house's own door, with scenes and two household lists added, remembering what it was asked."""

    def __init__(self, real):
        self.real, self.calls = real, []
        self.scenes = [dict(s) for s in SCENES]
        self.lists = {"Shopping list": ["Milk"], "To do": []}
        self.down = False

    def __call__(self, agent, tool, args):
        self.calls.append((tool, dict(args)))
        if self.down:
            raise fast_home_api.HouseRefused("the house service did not answer")
        if tool == "fast_index":
            return {**self.real(agent, tool, args), "scenes": [dict(s) for s in self.scenes]}
        if tool == "activate_scene":
            if args["scene"] not in [s["id"] for s in self.scenes]:
                raise fast_home_api.HouseRefused("no such scene")
            return {"done": True, "before": []}
        if tool == "list_items":
            return {"lists": [{"list": n, "kind": "shared", "items": list(i)} for n, i in self.lists.items()]
                    + [{"list": "Gary's own", "kind": "personal", "items": []}]}
        if tool == "add_items":
            if args.get("shared") is not True or args["list"] not in self.lists:
                raise fast_home_api.HouseRefused("no such list")
            new = [i for i in args["items"] if i not in self.lists[args["list"]]]
            self.lists[args["list"]] += new
            return {"added": new, "already_on_it": [i for i in args["items"] if i not in new]}
        return self.real(agent, tool, args)


def _home(tmp_path, monkeypatch):
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    house = House(f.call)
    f.call = house
    return app, t, f, clock, said, house


def _make(app, steps, phrases=("movie time",), name="Movie time", agent="household"):
    parts = api.prepare(app, agent, HOUSEHOLD, {"name": name, "trigger": {"kind": "phrase", "phrases": list(phrases)},
                                                "steps": steps})
    return api.store(app, agent).create(parts, GARY)


def _plain(f, agent="household"):
    return [p["answer"] for p in f.posts.get(agent, []) if p.get("plain")]


# ── what a step may be ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("step, words", [
    (CINEMA, "set Cinema in the lounge"),
    ({"kind": "scene", "scene": "scene.all_off", "name": "All off"}, "set All off"),
    (KITCHEN_OFF, "turn off the kitchen lights"),
    ({**KITCHEN_OFF, "on": True}, "turn on the kitchen lights"),
    ({**KITCHEN_OFF, "on": True, "brightness": 40}, "set the kitchen lights to 40%"),
    ({**KITCHEN_OFF, "what": "all the lights"}, "turn off all the lights"),
    (OVEN, "add “Check the oven” to the shopping list"),
    ({"kind": "list_add", "list": "Games", "item": "Chess"}, "add “Chess” to the Games list"),
    ({"kind": "wait", "seconds": 30}, "wait 30 seconds"),
    ({"kind": "wait", "duration": "2 minutes"}, "wait 2 minutes"),
    ({"kind": "ask_agent", "text": "tell me today's calendar"},
     "ask Home: “tell me today's calendar” (Home does this part, so it takes longer)"),
])
def test_each_kind_of_step_in_words(step, words):
    assert ro.step_words(ro.check_step(step), "Home") == words


def test_a_name_from_the_house_may_have_marks_a_person_would_not_type():
    # 7 Dec review: "kitchen_ceiling" or "Lamp #2" are the house's names, not formatting
    assert ro.check_step({"kind": "scene", "scene": "scene.movie_night", "name": "Movie_night", "room": "Den #2"})["name"] == "Movie_night"
    got = ro.check_step({**KITCHEN_OFF, "entities": ["light.kitchen_ceiling"], "names": {"light.kitchen_ceiling": "light.kitchen_ceiling"},
                         "what": "kitchen_ceiling"})
    assert got["names"] == {"light.kitchen_ceiling": "light.kitchen_ceiling"} and got["what"] == "kitchen_ceiling"
    assert ro.check_step({"kind": "list_add", "list": "To_do #1", "item": "Milk"})["list"] == "To_do #1"
    with pytest.raises(ro.Invalid):
        ro.check_step({"kind": "list_add", "list": "To do", "item": "**Milk**"})          # what is typed is still plain words


def test_who_does_each_step_and_the_sentence_says_the_agent_by_name():
    a = {"trigger": {"kind": "phrase", "phrases": ["movie time"]},
         "steps": ro.check_steps([CINEMA, KITCHEN_OFF, {"kind": "ask_agent", "text": "what is on tonight"}])}
    assert [ro.step_by(s) for s in a["steps"]] == ["logos", "logos", "agent"]
    assert [ro.step_by({"kind": k}) for k in ro.STEPS if k != "ask_agent"] == ["logos"] * (len(ro.STEPS) - 1)
    assert ro.sentence(a, "Home") == ("When you say “movie time”: set Cinema in the lounge, then turn off the kitchen "
                                      "lights, then ask Home: “what is on tonight” (Home does this part, so it takes longer)")
    assert [s["by"] for s in ro.view(a, "Home")["steps"]] == ["logos", "logos", "agent"]
    assert ro.check({**a, "steps": ro.view(a)["steps"]})["steps"] == a["steps"]        # "by" sent back is never kept


@pytest.mark.parametrize("step, why", [
    ({"kind": "scene", "scene": "light.kitchen", "name": "x"}, "one of the house's scenes"),
    ({"kind": "scene", "scene": "scene.lounge_cinema"}, "name must be words"),
    ({"kind": "scene", "scene": "scene.x", "name": "<b>x</b>"}, "plain words only, no tags"),
    ({"kind": "scene", "scene": "scene.x", "name": "x\x00y"}, "plain words only, no tags"),
    ({**KITCHEN_OFF, "names": {"area.kitchen": "k" * 101}}, "at most 100 characters"),
    ({"kind": "scene", "scene": "scene.x", "name": "x", "transition": 3}, "does not have “transition”"),
    ({"kind": "lights", "on": True}, "at least one room or light"),
    ({"kind": "lights", "entities": [], "names": {}, "what": "x", "on": True}, "at least one room or light"),
    ({"kind": "lights", "entities": ["lock.front_door"], "names": {"lock.front_door": "Front door"}, "what": "front door",
      "on": True}, "never locks"),
    ({"kind": "lights", "entities": ["cover.garage_door"], "names": {"cover.garage_door": "Garage"}, "what": "garage",
      "on": False}, "never locks"),
    ({"kind": "lights", "entities": ["climate.heating"], "names": {"climate.heating": "Heating"}, "what": "heating",
      "on": True}, "never locks"),
    ({"kind": "lights", "entities": [f"light.l{i}" for i in range(11)], "names": {}, "what": "x", "on": True}, "At most 10"),
    ({**KITCHEN_OFF, "names": {}}, "keeps the name"),
    ({**KITCHEN_OFF, "on": "off"}, "true or false"),
    ({**KITCHEN_OFF, "brightness": 40}, "goes with on"),
    ({**KITCHEN_OFF, "on": True, "brightness": 0}, "1 to 100%"),
    ({**KITCHEN_OFF, "on": True, "brightness": True}, "1 to 100%"),
    ({**KITCHEN_OFF, "kelvin": 2700}, "does not have “kelvin”"),
    ({"kind": "list_add", "list": "Shopping list"}, "item to add must be words"),
    ({"kind": "list_add", "list": "Shopping list", "item": "x" * 61}, "at most 60 characters"),
    ({"kind": "list_add", "list": "Shopping list", "item": "milk", "shared": False}, "does not have “shared”"),
    ({"kind": "wait", "seconds": 4}, "between 5 seconds and 1 hour"),
    ({"kind": "wait", "seconds": 3601}, "between 5 seconds and 1 hour"),
    ({"kind": "wait", "seconds": 30, "label": "x"}, "does not have “label”"),
    ({"kind": "ask_agent", "text": "x" * 301}, "at most 300 characters"),
    ({"kind": "ask_agent", "text": "run `rm -rf`"}, "plain words only"),
    ({"kind": "ask_agent", "text": "read https://example.org"}, "no links"),
    ({"kind": "ask_agent", "text": "x", "tools": ["all"]}, "does not have “tools”"),
])
def test_a_step_that_is_not_as_it_should_be_is_refused(step, why):
    with pytest.raises(ro.Invalid) as e:
        ro.check_step(step)
    assert why in str(e.value)


@pytest.mark.parametrize("steps, why", [
    ([{"kind": "ask_agent", "text": "a"}, {"kind": "say", "text": "b"}], "is the last step"),
    ([{"kind": "ask_agent", "text": "a"}, {"kind": "ask_agent", "text": "b"}], "at most once"),
    ([{"kind": "timer", "seconds": 60}, {"kind": "ask_agent", "text": "a"}], "not after a timer or a wait"),
    ([{"kind": "wait", "seconds": 60}, {"kind": "ask_agent", "text": "a"}], "not after a timer or a wait"),
])
def test_the_agent_is_asked_once_last_and_at_once(steps, why):
    with pytest.raises(ro.Invalid) as e:
        ro.check_steps(steps)
    assert why in str(e.value)
    assert ro.check_steps([CINEMA, {"kind": "say", "text": "Enjoy."}, {"kind": "ask_agent", "text": "a"}])[-1]["kind"] == "ask_agent"


# ── a step is looked up in the house when it is made ─────────────────────────────────────────

def test_a_scene_lights_and_a_list_are_kept_by_id_and_name_as_the_house_has_them(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    a = _make(app, [{"kind": "scene", "scene": "cinema", "room": "lounge"},              # by name, as the agent says it
                    {"kind": "scene", "scene": "scene.kitchen_bright"},                   # by id, as the page sends it
                    {"kind": "lights", "targets": ["Kitchen", "the big lamp"], "on": False},
                    {"kind": "lights", "entities": ["light.hall"], "names": {"light.hall": "made up"}, "what": "made up",
                     "on": True, "brightness": 30},
                    {"kind": "list_add", "list": "shopping", "item": " Check  the oven "}])
    assert a["steps"][0] == CINEMA
    assert a["steps"][1] == {"kind": "scene", "scene": "scene.kitchen_bright", "name": "Bright", "room": "Kitchen"}
    assert a["steps"][2]["entities"] == ["area.kitchen", "light.lounge_floor"] and a["steps"][2]["names"] == {
        "area.kitchen": "Kitchen", "light.lounge_floor": "Lounge floor lamp"}
    assert a["steps"][2]["what"] == "kitchen lights and lounge floor lamp"
    assert a["steps"][3]["names"] == {"light.hall": "Hall"} and a["steps"][3]["what"] == "hall light"     # the house's words
    assert a["steps"][4] == OVEN
    assert ro.sentence(a).endswith("set the hall light to 30%, then add “Check the oven” to the shopping list")
    assert [c[0] for c in house.calls].count("fast_index") == 1                  # the house asked once for them all


@pytest.mark.parametrize("step, why", [
    ({"kind": "scene", "scene": "cinema"}, "several rooms have one of that name"),
    ({"kind": "scene", "scene": "disco"}, "not one scene of this house"),
    ({"kind": "scene", "scene": "scene.not_there"}, "not one scene of this house"),
    ({"kind": "lights", "targets": ["Front door"], "on": True}, "not a room or light this house has"),
    ({"kind": "lights", "targets": ["lock.front_door"], "on": True}, "not a room or light this house has"),
    ({"kind": "lights", "targets": ["Kettle"], "on": True}, "not a room or light this house has"),      # not ticked
    ({"kind": "lights", "targets": ["Porch"], "on": True}, "not a room or light this house has"),       # not this agent's
    ({"kind": "lights", "targets": ["Desk lamp"], "on": True}, "not a room or light this house has"),   # two of them
    ({"kind": "lights", "targets": ["Kitchen"]}, "true or false"),
    ({"kind": "list_add", "list": "Gary's own", "item": "x"}, "never adds to a personal list"),
    ({"kind": "list_add", "list": "Nowhere", "item": "x"}, "not one of the household's shared lists"),
])
def test_what_the_house_does_not_have_is_refused_and_nothing_is_stored(tmp_path, monkeypatch, step, why):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    with pytest.raises(ro.Invalid) as e:
        _make(app, [step])
    assert why in str(e.value) and api.store(app, "household").all() == []


def test_a_house_that_does_not_answer_saves_nothing(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    house.down = True
    for step in (CINEMA, OVEN):
        with pytest.raises(ro.Invalid) as e:
            _make(app, [step])
        assert "Nothing was saved" in str(e.value)
    assert _make(app, [{"kind": "say", "text": "Hello"}])["steps"] == [{"kind": "say", "text": "Hello"}]   # needs no house


@pytest.mark.parametrize("cell, level, step, why", [
    ("lights.lights", "none", KITCHEN_OFF, "the lights are turned off for household in Settings › Permissions"),
    ("lights.lights", "read", CINEMA, "the lights are turned off for household"),
    ("lights.scenes", "none", CINEMA, "scenes are turned off for household"),
    ("lists.household", "read", OVEN, "the household's lists are turned off for household"),
    ("timers.timers", "none", {"kind": "timer", "seconds": 60}, "timers are turned off for household"),
])
def test_what_permissions_took_from_the_agent_refuses_the_step_when_it_is_made(tmp_path, monkeypatch, cell, level, step, why):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    monkeypatch.setattr(permission_table, "overrides", lambda env: {"household": {cell: level}})
    with pytest.raises(ro.Invalid) as e:
        _make(app, [{"kind": "say", "text": "First."}, step])
    assert "Not possible now" in str(e.value) and why in str(e.value)
    out = asyncio.run(api.agent_op(app, "household", {"action": "create", "phrases": ["movie time"], "steps": [step]}))
    assert out["done"] is False and why in out["tell"] and api.store(app, "household").all() == []
    # A person on the page is refused too: the step would run with the agent's own rights.
    assert api.forbidden(app, "household", HOUSEHOLD, step) and not api.forbidden(app, "household", HOUSEHOLD, {"kind": "say"})


def test_an_agent_without_the_house_cannot_have_a_lights_step(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    plain = {"name": "juno", "owners": ["gary"], "display_name": "Juno"}
    f.definition = lambda agent: plain
    out = asyncio.run(api.agent_op(app, "juno", {"action": "create", "phrases": ["movie time"],
                                                 "steps": [{"kind": "lights", "targets": ["Kitchen"], "on": False}]}))
    assert out["done"] is False and "Juno does not have the house's lights" in out["tell"]


# ── running ──────────────────────────────────────────────────────────────────────────────────

def test_said_at_the_speaker_each_step_is_done_with_the_house_and_the_run_is_kept(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    a = _make(app, [{"kind": "scene", "scene": "cinema", "room": "lounge"},
                    {"kind": "lights", "targets": ["Kitchen"], "on": False},
                    {"kind": "lights", "targets": ["Hall"], "on": True, "brightness": 30},
                    {"kind": "list_add", "list": "shopping", "item": "Check the oven"}, {"kind": "say", "text": "Enjoy the film."}])
    house.calls.clear()
    out = asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "Movie time!", "pe1", who="gary"))
    assert out.handled and out.intent == "routine" and out.ask_agent == ""
    assert out.reply.startswith("Done: Cinema in the lounge.") and out.reply.endswith("Enjoy the film.")
    assert "shopping list" in out.reply
    tools = [c for c in house.calls if c[0] not in ("fast_index",)]
    assert tools[0] == ("activate_scene", {"scene": "scene.lounge_cinema", "quick": True})          # as a quick command calls it
    assert tools[1] == ("set_lights", {"targets": ["area.kitchen"], "on": False, "quick": True})
    assert tools[2] == ("set_lights", {"targets": ["area.hall"], "on": True, "quick": True, "brightness": 30})
    assert tools[3] == ("add_items", {"list": "Shopping list", "items": ["Check the oven"], "shared": True})
    assert house.lists["Shopping list"] == ["Milk", "Check the oven"]
    assert f.posts["household"][0]["heard"] == "Movie time!" and _plain(f) == []
    (run,) = api.store(app, "household").runs(a["id"])
    assert run["where"] == "speaker" and run["trigger"] == "phrase" and run["at"] == clock()
    assert run["steps"] == [{"kind": k, "by": "logos", "outcome": "done", "reason": ""}
                            for k in ("scene", "lights", "lights", "list_add", "say")]
    again = asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "movie time", "pe1"))
    assert again.handled
    runs = api.store(app, "household").runs(a["id"])
    assert len(runs) == 2 and runs[0]["steps"][3] == {"kind": "list_add", "by": "logos", "outcome": "done",
                                                      "reason": "it was on the list already"}


def test_a_step_that_cannot_be_done_is_skipped_the_rest_go_on_and_the_chat_says_which(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    a = _make(app, [CINEMA, {"kind": "lights", "targets": ["Hall"], "on": False}, OVEN])
    house.scenes = [s for s in house.scenes if s["id"] != "scene.lounge_cinema"]          # the scene was deleted since
    out = asyncio.run(api.in_chat(app, "household", "movie time", "!film:example.org", "bela"))
    assert out.handled and "One step could not be done: the chat says why." in out.reply and "Done: Cinema" not in out.reply
    assert house.lists["Shopping list"][-1] == "Check the oven"                                # the rest went on
    (line,) = _plain(f)
    assert line == ("Routine “Movie time”: step 1 (set Cinema in the lounge) was not done: the house no longer has that "
                    "scene under that name.")
    assert f.posts["household"][-1]["room"] == "!film:example.org"
    (run,) = api.store(app, "household").runs(a["id"])
    assert run["where"] == "chat" and [s["outcome"] for s in run["steps"]] == ["failed", "done", "done"]
    assert run["steps"][0]["reason"] == "the house no longer has that scene under that name"


def test_a_light_renamed_since_is_not_guessed_at_and_a_house_that_is_away_fails_each_step(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    a = _make(app, [{"kind": "lights", "targets": ["Hall"], "on": False}, {"kind": "say", "text": "Good night."}])
    rows = json.loads(api.store(app, "household").path.read_text())
    step = rows["routines"][0]["steps"][0]
    step["names"] = {i: "Corridor" for i in step["entities"]}                 # as if it was renamed in the house since
    api.store(app, "household").path.write_text(json.dumps(rows))
    out = asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "movie time", "pe1"))
    assert "Good night." in out.reply and "a room or light it names is gone or was renamed" in _plain(f)[0]
    assert not any(c[0] == "set_lights" for c in house.calls)
    house.down = True
    b = _make_plain(app, "we are off", [CINEMA, OVEN])
    out = asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "we are off", "pe1"))
    assert out.handled and out.reply == "Some steps could not be done: the chat says why."
    assert [s["reason"] for s in api.store(app, "household").runs(b["id"])[0]["steps"]] == [
        "the house refused it or did not answer"] * 2
    assert _plain(f)[-1].count("was not done") == 2 and a["id"] != b["id"]


def _make_plain(app, phrase, steps):
    """A routine stored as it is (its steps were looked up when the house still answered)."""
    return api.store(app, "household").create({"trigger": {"kind": "phrase", "phrases": [phrase]}, "steps": steps}, GARY)


def test_permissions_changed_since_it_was_made_skip_the_step_when_it_runs(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    a = _make(app, [{"kind": "lights", "targets": ["Hall"], "on": False}, OVEN, {"kind": "timer", "seconds": 60},
                    {"kind": "say", "text": "Later."}])
    monkeypatch.setattr(permission_table, "overrides", lambda env: {"household": {
        "lights.lights": "read", "lists.household": "none", "timers.timers": "none"}})
    house.calls.clear()
    out = asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "movie time", "pe1"))
    assert out.handled and house.calls == [] and t.store.live("household") == []
    (run,) = api.store(app, "household").runs(a["id"])
    assert [s["outcome"] for s in run["steps"]] == ["skipped", "skipped", "skipped", "not reached"]
    assert run["steps"][0]["reason"] == "the lights are turned off for household in Settings › Permissions"
    assert run["steps"][2]["reason"].endswith("the steps after it were not done")       # never said early
    assert _plain(f)[0].count("was not done") == 3 and "Later." not in out.reply and said == []


def test_a_wait_is_not_shown_and_the_steps_after_it_are_done_when_it_is_over(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    a = _make(app, [{"kind": "say", "text": "Lights out soon."}, {"kind": "wait", "seconds": 90},
                    {"kind": "lights", "targets": ["Hall"], "on": False}, {"kind": "say", "text": "Good night."}], phrases=["bed time"])
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
        (run,) = api.store(app, "household").runs(a["id"])
        assert [s["outcome"] for s in run["steps"]] == ["done", "waiting", "not reached", "not reached"]
    app["routines_sleep"] = sleep

    async def go():
        out = await api.at_speaker(app, "household", HOUSEHOLD, "bed time", "pe1")
        assert t.store.live("household") == []                                   # no timer: nothing on the LED ring
        await asyncio.gather(*list(api._waits))
        return out
    out = asyncio.run(go())
    assert out.reply == "Lights out soon." and slept == [90] and said == [(ENTITY, "Good night.")]
    assert ("set_lights", {"targets": ["area.hall"], "on": False, "quick": True}) in house.calls
    (run,) = api.store(app, "household").runs(a["id"])
    assert [s["outcome"] for s in run["steps"]] == ["done", "done", "done", "done"] and not api._waits


def test_a_timers_step_is_started_then_done_and_what_follows_it_is_kept_too(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    a = _make(app, [{"kind": "timer", "seconds": 60, "label": "tea"}, CINEMA, {"kind": "say", "text": "Tea is ready."}],
              phrases=["tea time"])
    asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "tea time", "pe1"))
    st = api.store(app, "household")
    assert [s["outcome"] for s in st.runs(a["id"])[0]["steps"]] == ["started", "not reached", "not reached"]
    clock.t += 60
    (ev,) = t.store.tick()
    asyncio.run(api.after_timer(app, ev.timer))
    assert [s["outcome"] for s in st.runs(a["id"])[0]["steps"]] == ["done", "done", "done"]
    assert ("activate_scene", {"scene": "scene.lounge_cinema", "quick": True}) in house.calls
    assert said == [(ENTITY, "Tea is ready.")]
    # "Says things aloud" turned off for it in Permissions: the line goes to its chat instead.
    monkeypatch.setattr(permission_table, "overrides", lambda env: {"household": {"speaker.say": "none"}})
    asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "tea time", "pe1"))
    clock.t += 60
    (ev,) = t.store.tick()
    asyncio.run(api.after_timer(app, ev.timer))
    assert len(said) == 1 and _plain(f) == ["Tea is ready."]


# ── the step the agent does ──────────────────────────────────────────────────────────────────

def test_at_the_speaker_the_last_step_goes_to_the_agent_as_any_spoken_request(speaker_home, tmp_path, monkeypatch):  # noqa: F811
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    a = _make(app, [CINEMA, {"kind": "ask_agent", "text": "tell me what is on tonight"}])
    links = FakeLinks()
    (one,) = _speak({"fast_home": f, "timers": t}, links, "Movie time.")
    ((asked, kw),) = links._client.started
    assert "tell me what is on tonight" in asked and "Movie time" not in asked            # the fixed request, not the phrase
    assert "started the routine “Movie time”" in kw["instructions"] and "Its last step is yours" in kw["instructions"]
    spoken = tts.unmark(one["speech"])[0]
    assert spoken.startswith("Done: Cinema in the lounge.") and "the hall is off" in spoken    # Logos's part, then the agent's
    assert ("activate_scene", {"scene": "scene.lounge_cinema", "quick": True}) in house.calls
    (run,) = api.store(app, "household").runs(a["id"])
    assert run["steps"] == [{"kind": "scene", "by": "logos", "outcome": "done", "reason": ""},
                            {"kind": "ask_agent", "by": "agent", "outcome": "handed", "reason": ""}]
    # The agent is not running: what Logos did is still said, then the line every such turn gets.
    down = FakeLinks(down=True)
    (two,) = _speak({"fast_home": f, "timers": t}, down, "movie time")
    assert down._client.started == [] and tts.unmark(two["speech"])[0].startswith("Done: Cinema in the lounge. ")
    from gateway import voice_converse as vc
    assert vc.DOWN in tts.unmark(two["speech"])[0]


def test_in_the_chat_the_message_goes_on_to_the_agent_with_what_to_do(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    _make(app, [CINEMA, {"kind": "ask_agent", "text": "tell me what is on tonight"}])
    monkeypatch.setattr(fast_home_api, "valid", lambda agent, tok, env=None: tok == "good")

    async def run():
        a = web.Application()
        a["fast_home"], a["timers"] = f, t
        fast_home_api.register(a)
        async with TestClient(TestServer(a)) as c:
            r = await c.post(fast_home_api.PATH, json={"agent": "household", "op": "try", "text": "movie time",
                                                       "chat_id": "!film:example.org"}, headers={"Authorization": "Bearer good"})
            return await r.json()
    out = asyncio.run(run())
    assert out["handled"] is False                                # so the plugin lets the message through to the model
    assert "started the routine “Movie time”" in out["handover"] and "“tell me what is on tonight”" in out["handover"]
    assert "Done: Cinema in the lounge." in out["handover"]
    assert ("activate_scene", {"scene": "scene.lounge_cinema", "quick": True}) in house.calls


# ── what a step may name: for the page and for the agent ─────────────────────────────────────

def test_the_agent_sees_what_it_may_use_by_name_never_an_id(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    got = asyncio.run(api.agent_op(app, "household", {"action": "options"}))
    assert got["done"] and {"name": "Cinema", "room": "Lounge"} in got["scenes"] and "Kitchen" in got["rooms"]
    assert {"name": "Hall", "room": "Hall"} in got["lights"] and got["lists"] == ["Shopping list", "To do"]
    assert "scene." not in json.dumps(got) and "light." not in json.dumps(got) and got["not_now"] == {}
    assert "Porch" not in json.dumps(got) and "Front door" not in json.dumps(got) and "Gary's own" not in json.dumps(got)
    monkeypatch.setattr(permission_table, "overrides", lambda env: {"household": {"lists.household": "none", "lights.scenes": "none"}})
    less = asyncio.run(api.agent_op(app, "household", {"action": "options"}))
    assert less["lists"] == [] and less["scenes"] == [] and less["rooms"] and set(less["not_now"]) == {"list_add", "scene"}
    made = asyncio.run(api.agent_op(app, "household", {"action": "create", "phrases": ["we are off"], "steps": [
        {"kind": "lights", "targets": ["everything"], "on": False}]}))
    assert made["done"] and made["routine"]["sentence"] == "When you say “we are off”: turn off all the lights"
    assert made["routine"]["steps"][0]["by"] == "logos"


def test_the_pages_routes_give_the_pickers_and_the_last_runs(tmp_path, monkeypatch):
    import gateway.dashboard_api as dash
    app0, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    # Gary manages Logos: he may change the household agent's routines (7 Dec).
    monkeypatch.setattr(dash, "_user", lambda r: {"id": "u1", "username": "gary", "display_name": "Gary", "role": "admin"})

    async def visible(request, username):
        return {"household": {"owners": ["gary"], "definition": {**HOUSEHOLD, "display_name": "Home"}}}
    monkeypatch.setattr(dash, "_visible_agents", visible)
    url = api.PATH.format(name="household")
    assert url == "/api/v2/agents/household/routines/spoken"

    async def run():
        app = web.Application()
        app["fast_home"], app["timers"] = f, t
        api.register(app)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            hd = {"X-CSRF-Token": "t"}
            opts = await (await c.get(url + "/options")).json()
            made = await (await c.post(url, json={"trigger": {"kind": "phrase", "phrases": ["movie time"]}, "steps": [
                {"kind": "scene", "scene": "scene.lounge_cinema", "name": "whatever the page had"},
                {"kind": "ask_agent", "text": "what is on tonight"}]}, headers=hd)).json()
            aid = made["id"]
            await api.in_chat(app, "household", "movie time", "", "gary")
            swapped = await c.put(f"{url}/{aid}", json={"steps": list(reversed(made["routines"][0]["steps"]))}, headers=hd)
            lock = await c.put(f"{url}/{aid}", json={"steps": [{"kind": "lights", "entities": ["lock.front_door"], "on": False}]}, headers=hd)
            listed = await (await c.get(url)).json()
            gone = await (await c.delete(f"{url}/{aid}", headers=hd)).json()
            return opts, made, (swapped.status, await swapped.json()), (lock.status, await lock.json()), listed, gone
    opts, made, swapped, lock, listed, gone = asyncio.run(run())
    assert {"id": "scene.lounge_cinema", "name": "Cinema", "room": "Lounge"} in opts["scenes"] and opts["lists"] == ["Shopping list", "To do"]
    assert {"id": "area.kitchen", "name": "Kitchen", "kind": "room", "room": "", "dimmable": True} in opts["targets"] and opts["off"] == {}
    (a,) = made["routines"]
    assert made["agent"] == "Home" and a["steps"][0] == {**CINEMA, "by": "logos"} and a["steps"][1]["by"] == "agent"
    assert a["sentence"].endswith("then ask Home: “what is on tonight” (Home does this part, so it takes longer)")
    assert a["runs"] == [] and made["limits"]["wait_max"] == 3600 and made["limits"]["ask"] == 300
    assert swapped[0] == 409 and "is the last step" in swapped[1]["message"]
    assert lock[0] == 409 and "not a room or light this house has" in lock[1]["message"]
    (run,) = listed["routines"][0]["runs"]
    assert run["where"] == "chat" and [s["outcome"] for s in run["steps"]] == ["done", "handed"]
    assert gone["routines"] == [] and api.store(app0, "household").runs(a["id"]) == []         # its runs go with it


# ── the record of the last runs ──────────────────────────────────────────────────────────────

def test_the_last_twenty_runs_are_kept_owner_only_with_outcomes_and_no_words(tmp_path, monkeypatch):
    app, t, f, clock, said, house = _home(tmp_path, monkeypatch)
    a = _make(app, [{"kind": "say", "text": "A line nobody else should read."}], phrases=["secret words here"])
    st = api.store(app, "household")
    for _ in range(ro.RUNS_KEEP + 3):
        clock.t += 1
        asyncio.run(api.in_chat(app, "household", "secret words here", "", "gary"))
    runs = st.runs(a["id"])
    assert len(runs) == ro.RUNS_KEEP and runs[0]["at"] == clock() and runs[0]["at"] > runs[-1]["at"]
    assert stat.S_IMODE(st.runs_path.stat().st_mode) == 0o600 and st.runs_path.name == "routine-runs.json"
    kept = st.runs_path.read_text()
    assert "secret" not in kept and "nobody" not in kept and "gary" not in kept
    assert set(runs[0]) == {"id", "at", "where", "trigger", "steps"} and set(runs[0]["steps"][0]) == {"kind", "by", "outcome", "reason"}
    st.run_step(a["id"], runs[0]["id"], 0, "exploded", "x")                      # not an outcome: not kept
    st.run_step(a["id"], runs[0]["id"], 7, "done")                               # no such step
    st.run_step(a["id"], "", 0, "failed", "x")
    assert st.runs(a["id"])[0]["steps"] == [{"kind": "say", "by": "logos", "outcome": "done", "reason": ""}]
    st.runs_path.write_text('{"runs": {"%s": [{"id": "../x", "steps": []}, "nonsense"], "zzz": 5}}' % a["id"])
    assert st.runs(a["id"]) == []


def test_the_plugin_has_the_options_tool_and_the_new_steps(tmp_path, monkeypatch):
    from tests.unit.test_fast_home import _plugin
    p = _plugin(monkeypatch, tmp_path)
    sent = []
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: sent.append(body) or {"done": True})
    p.routine_options({"anything": 1})
    assert sent == [{"op": "routine", "action": "options"}]
    kinds = p.CREATE_ROUTINE["parameters"]["properties"]["steps"]["items"]["properties"]["kind"]["enum"]
    assert sorted(kinds) == sorted(ro.STEPS)
    text = json.dumps([p.LIST_ROUTINES, p.ROUTINE_OPTIONS, p.CREATE_ROUTINE, p.CHANGE_ROUTINE, p.DELETE_ROUTINE])
    assert "utomation" not in text and "scheduled job" in p.CREATE_ROUTINE["description"]
    assert p.CREATE_ROUTINE["parameters"]["properties"]["steps"]["maxItems"] == ro.MAX_STEPS


def test_no_page_tool_or_rule_calls_them_anything_but_routines():
    for path in ("gateway/ui/routines.js", "gateway/ui/agents.js", "souls/_shared/routines.md", "docs/routines.md",
                 "docs/agent-jobs.md", "gateway/routines.py", "gateway/routines_api.py",
                 "infra/agent-plugins/logos-fast-home/__init__.py", "infra/agent-plugins/logos-fast-home/plugin.yaml",
                 "infra/agent-plugins/logos-speaker-chat/__init__.py"):
        assert "utomation" not in (REPO / path).read_text(), path
