"""Quick commands (1 Dec): lights at once, without the model, with a learnt library and undo.

gateway/fast_home.py (the matcher, the library), gateway/fast_home_api.py (running it: the house service as
the agent, undo, the speaker, the plugin's door, Settings), infra/agent-plugins/logos-fast-home.
Every entity id and room here is a generic placeholder.
"""
import asyncio
import copy
import importlib.util
import json
import stat
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import fast_home as fh
from gateway import fast_home_api as api
from gateway import house_service as hs
from gateway import tts
from gateway import voice_converse as vc

REPO = Path(__file__).resolve().parents[2]


# ── a small house, and a Home Assistant that remembers what it was told ──────────────────────

def lamp(eid, name, state="off", pct=None):
    a = {"friendly_name": name}
    if state == "on":
        a["brightness"] = round((pct or 100) * 255 / 100)
    return {"entity_id": eid, "state": state, "attributes": a}


STATES = [
    lamp("light.kitchen_ceiling", "Kitchen ceiling", "on", 60),
    lamp("light.kitchen_counter", "Kitchen counter"),
    lamp("light.lounge_floor", "Lounge floor lamp"),
    lamp("light.lounge_ceiling", "Lounge ceiling", "on", 100),
    lamp("light.hall", "Hall", "on", 80),
    lamp("light.bedside", "Bedside"),
    lamp("light.desk_office", "Desk lamp"),
    lamp("light.desk_bedroom", "Desk lamp"),
    lamp("light.porch", "Porch"),
    {"entity_id": "lock.front_door", "state": "locked", "attributes": {"friendly_name": "Front door"}},
    {"entity_id": "cover.garage_door", "state": "closed", "attributes": {"friendly_name": "Garage door"}},
    {"entity_id": "climate.heating", "state": "heat", "attributes": {"friendly_name": "Heating"}},
    {"entity_id": "switch.kettle", "state": "off", "attributes": {"friendly_name": "Kettle"}},
]
AREAS = {"light.kitchen_ceiling": "Kitchen", "light.kitchen_counter": "Kitchen", "light.lounge_floor": "Lounge",
         "light.lounge_ceiling": "Lounge", "light.hall": "Hall", "light.bedside": "Bedroom",
         "light.desk_bedroom": "Bedroom", "light.desk_office": "Office", "light.porch": "Garden"}


class HA:
    """Home Assistant's REST API, enough for the house service, keeping each light's state."""

    def __init__(self, states=STATES):
        self.states = copy.deepcopy(states)
        self.calls, self.at = [], []

    def __call__(self, method, url, headers, body):
        data = json.loads(body) if body else None
        if url.endswith("/api/states"):
            return 200, json.dumps(self.states).encode()
        if "/api/services/light/" in url:
            self.at.append(time.monotonic())
            self.calls.append((url.split("/api/services/")[1], data))
            on = url.endswith("turn_on")
            for s in self.states:
                if s["entity_id"] in data["entity_id"]:
                    s["state"] = "on" if on else "off"
                    if on and "brightness_pct" in data:
                        s["attributes"]["brightness"] = round(data["brightness_pct"] * 255 / 100)
                    elif on:
                        s["attributes"].setdefault("brightness", 255)
        return 200, b"[]"

    def state(self, eid):
        s = next(s for s in self.states if s["entity_id"] == eid)
        b = s["attributes"].get("brightness")
        return (s["state"], round(b * 100 / 255) if s["state"] == "on" and b else None)


def ws(url, token, types):
    areas = sorted(set(AREAS.values()))
    return [[{"area_id": a.lower(), "name": a} for a in areas],
            [{"entity_id": e, "area_id": a.lower(), "platform": "hue"} for e, a in AREAS.items()], []]


AGENTS = {"household": {"token": "tok-house", "domains": ["light", "scene"], "exclude": ["light.porch"]},
          "sam": {"token": "tok-sam", "domains": ["scene"]}}
HOUSEHOLD = {"name": "household", "role": "household", "owners": ["sam", "alex"],
             "house": {"enabled": True, "domains": ["light", "scene"]}}
WORDS = [{"word": "the big lamp", "heard_as": [], "note": "Lounge floor lamp"}]


def house(ha=None):
    ha = ha or HA()
    svc = hs.Service(hs.HomeAssistant("http://192.0.2.10", "ha-token", http=ha, ws=ws), copy.deepcopy(AGENTS),
                     log=lambda m: None, sleep=lambda s: None)
    return svc, ha


def rpc(svc):
    """The house service's MCP door, in process: what the gateway's mcp_call does over HTTP."""
    def call(agent, tool, args):
        out = hs.handle_rpc(svc, agent, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                         "params": {"name": tool, "arguments": dict(args)}})
        if out.get("error"):
            raise api.HouseRefused(out["error"]["message"])
        text = out["result"]["content"][0]["text"]
        if out["result"]["isError"]:
            raise api.HouseRefused(text)
        return json.loads(text)
    return call


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


def fast(tmp_path, svc=None, clock=None, definitions=None):
    svc, ha = (svc, None) if svc is not None else house()
    defs = definitions or {"household": HOUSEHOLD}
    f = api.FastHome({"HOME": str(tmp_path)}, caller=rpc(svc), words=lambda: WORDS, clock=clock or Clock())
    (tmp_path / ".config" / "logos").mkdir(parents=True, exist_ok=True)     # Home Assistant is set up on this machine
    (tmp_path / ".config" / "logos" / "home-assistant").touch()
    f.definition = lambda agent: defs[agent]
    return f, svc


def catalogue(ha=None):
    svc, _ = house(ha)
    return fh.Catalogue.build(svc.fast_index("household"), WORDS)


# ── the matcher ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, action, entities, extra", [
    ("Turn off the kitchen lights", "off", ["area.kitchen"], {}),
    ("kitchen lights off", "off", ["area.kitchen"], {}),
    ("turn the kitchen lights off please", "off", ["area.kitchen"], {}),
    ("Could you switch on the hall light?", "on", ["area.hall"], {}),
    ("switch the hall on", "on", ["area.hall"], {}),
    ("lights off in the kitchen", "off", ["area.kitchen"], {}),
    ("turn off the lights in the lounge", "off", ["area.lounge"], {}),
    ("turn on the lamp in the lounge", "on", ["light.lounge_floor"], {}),
    ("turn on the counter", "on", ["light.kitchen_counter"], {}),
    ("turn on the big lamp", "on", ["light.lounge_floor"], {}),                  # the household's own words
    ("turn off kitchen and hall", "off", ["area.kitchen", "area.hall"], {}),
    ("everything off", "off", None, {}),
    ("turn off all the lights", "off", None, {}),
    ("toggle the bedroom", "toggle", ["area.bedroom"], {}),
    ("dim the lounge", "brightness", ["area.lounge"], {"brightness": 30}),
    ("dim the lounge to 10%", "brightness", ["area.lounge"], {"brightness": 10}),
    ("set the lounge to 40%", "brightness", ["area.lounge"], {"brightness": 40}),
    ("lounge 20 percent", "brightness", ["area.lounge"], {"brightness": 20}),
    ("kitchen to half", "brightness", ["area.kitchen"], {"brightness": 50}),
    ("set the kitchen to fifty percent", "brightness", ["area.kitchen"], {"brightness": 50}),
    ("turn on the kitchen to a hundred percent", "brightness", ["area.kitchen"], {"brightness": 100}),     # 7 Dec
    ("turn on kitchen to full brightness", "brightness", ["area.kitchen"], {"brightness": 100}),
    ("hall full brightness", "brightness", ["area.hall"], {"brightness": 100}),
    ("make the hall brighter", "brightness", ["area.hall"], {"step": 25}),
    ("make the lounge dimmer", "brightness", ["area.lounge"], {"step": -25}),
    ("turn up the hall", "brightness", ["area.hall"], {"step": 25}),     # 7 Dec
    ("turn down the lounge", "brightness", ["area.lounge"], {"step": -25}),
    ("set the kitchen to 0%", "off", ["area.kitchen"], {}),
    ("is the hall light on?", "query", ["area.hall"], {}),
    ("are the kitchen lights on", "query", ["area.kitchen"], {}),
    ("are any lights on in the lounge", "query", ["area.lounge"], {}),
    ("éteins le hall", "off", ["area.hall"], {}),
    ("allume la lumière du hall", "on", ["area.hall"], {}),
])
def test_the_matcher_understands_many_phrasings(text, action, entities, extra):
    cat = catalogue()
    m = fh.match(text, cat)
    assert m is not None, text
    assert m.action == action and m.confidence >= fh.CONFIDENT
    if entities is None:                                       # everything: every room, then lights in none
        entities = [t.id for t in cat.everything()]
        assert "light.porch" not in str(entities)              # excluded by the agent's definition: never seen
    assert m.entities == entities
    for k, v in extra.items():
        assert getattr(m, k) == v


@pytest.mark.parametrize("text, action, entities", [
    ("Time on hall", "on", ["area.hall"]),                     # 7 Dec: "turn" clipped after the wake word
    ("Sound on the kitchen", "on", ["area.kitchen"]),
    ("Turn of kitchen", "off", ["area.kitchen"]),
    ("tone off the lounge lights", "off", ["area.lounge"]),
    ("Sun on hall", "on", ["area.hall"]),
    ("Tunnel kitchen", "on", ["area.kitchen"]),
])
def test_a_misheard_turn_is_put_right_when_the_rest_is_a_clear_command(text, action, entities):
    m = fh.match(text, catalogue())
    assert m is not None and m.action == action and m.entities == entities, text


@pytest.mark.parametrize("text", ["time on the attic", "sound on", "leave on the hall", "what on the kitchen",
                                  "time of the kitchen", "sound off the front door", "time on tomorrow",
                                  "keep on the hall", "music on the kitchen", "is on the hall", "dont on the hall",
                                  "tunnel the attic"])
def test_a_turn_sound_alike_never_makes_an_unclear_command(text):
    assert fh.match(text, catalogue()) is None, text


@pytest.mark.parametrize("text, entities, confidence", [
    ("turn the kitchn lights on", ["area.kitchen"], 0.9),
    ("bedrom lights off", ["area.bedroom"], 0.9),
    ("switch off the lunge ceiling", ["light.lounge_ceiling"], 0.9),
])
def test_light_typos_in_long_words_are_tolerated(text, entities, confidence):
    m = fh.match(text, catalogue())
    assert m is not None and m.entities == entities and m.confidence == confidence


@pytest.mark.parametrize("text", [
    "turn off the lights",                                   # which room? the agent asks
    "turn on the desk lamp",                                 # two of them (office, bedroom)
    "turn the hal on",                                       # a short word is never guessed
    "turn off the kitchen lights and remind me to buy milk", # more than a command
    "turn off the lounge lights in 10 minutes",              # a timer is the agent's
    "turn off the kitchen lights then lock the door",
    "what lights are on",
    "turn it off", "lights", "on", "off", "",
    "leave the hall light on",
    "what's on tomorrow?",
    "turn on the attic",                                     # no such room
    "make the kitchen cosy",                                 # a mood: the agent picks a scene
])
def test_anything_unsure_falls_through_untouched(text):
    assert fh.match(text, catalogue()) is None


@pytest.mark.parametrize("text", ["lock the front door", "unlock the front door", "open the garage door",
                                  "turn on the front door", "close the garage door", "set the heating to 20",
                                  "turn the heating on", "turn on the kettle"])
def test_locks_covers_heating_and_anything_but_lights_always_go_to_the_agent(text):
    assert fh.match(text, catalogue()) is None


def test_switches_and_fans_are_matched_when_the_index_has_them_but_never_locks():
    cat = fh.Catalogue.build({"lights": [{"id": "switch.kettle", "name": "Kettle", "state": "off"},
                                         {"id": "fan.bedroom", "name": "Bedroom fan", "state": "off"},
                                         {"id": "lock.front_door", "name": "Front door", "state": "locked"},
                                         {"id": "cover.garage", "name": "Garage", "state": "closed"}],
                              "rooms": []})
    assert fh.match("turn on the kettle", cat).entities == ["switch.kettle"]
    assert fh.match("bedroom fan off", cat).entities == ["fan.bedroom"]
    assert fh.match("turn on the front door", cat) is None and fh.match("garage off", cat) is None
    assert fh.match("everything off", cat) is None             # "everything" is lights only


def test_normalise_and_skeleton():
    assert fh.normalise("Could you turn OFF the Kitchen lights, please?") == "turn off the kitchen lights"
    assert fh.normalise("Éteins l'entrée") == "eteins lentree"
    assert fh.normalise("Set it to 40%") == "set it to 40 percent"
    assert fh.skeleton("Please turn off the kitchen lights") == "turn off kitchen light"


def test_the_answer_is_a_few_words_and_never_an_offer():
    cat = catalogue()
    said = {t: fh.sentence(fh.match(t, cat), cat) for t in (
        "kitchen lights off", "hall on", "set the lounge to 40%", "is the hall light on?", "are the kitchen lights on",
        "everything off", "turn on the big lamp")}
    assert said["kitchen lights off"] == "Done: kitchen lights off."
    assert said["hall on"] == "Done: hall light on."
    assert said["set the lounge to 40%"] == "Done: lounge lights at 40%."
    assert said["is the hall light on?"] == "The hall light is on at 80%."
    assert said["are the kitchen lights on"] == "1 of 2 kitchen lights are on."
    assert said["everything off"] == "Done: all the lights off."
    assert said["turn on the big lamp"] == "Done: lounge floor lamp on."
    for s in said.values():
        assert not vc.has_offer(s) and not s.endswith("?") and len(s) < 60
    assert fh.sentence(fh.match("éteins le hall", cat), cat, "fr").startswith("C'est fait")


@pytest.mark.parametrize("text, kind, instead", [
    ("undo", "undo", ""), ("Undo that", "undo", ""), ("put it back", "undo", ""), ("annule", "undo", ""),
    ("no", "soft", ""), ("wrong one", "soft", ""), ("not that light", "soft", ""), ("non", "soft", ""),
    ("no, the lounge", "correct", "the lounge"), ("I meant the bedroom", "correct", "the bedroom"),
    ("not that one, the hall", "correct", "the hall"), ("non, le salon", "correct", "le salon"),
    ("no thanks", "", ""), ("thanks", "", ""), ("turn off the hall", "", ""), ("what's on?", "", ""),
])
def test_undo_and_corrections_are_recognised(text, kind, instead):
    assert fh.undo_kind(text) == (kind, instead)


# ── the library ──────────────────────────────────────────────────────────────────────────────

def test_the_library_learns_finds_near_phrasings_and_is_private(tmp_path):
    env = {"HOME": str(tmp_path)}
    lib = fh.Library(env, "household")
    cat = catalogue()
    entry = fh.entry_from_call({"targets": ["Lounge"], "on": False}, cat)
    assert entry["entities"] == ["area.lounge"] and entry["does"] == "lounge lights off"
    assert lib.learn("make it dark in the lounge", entry) == "make it dark in lounge"
    again = fh.Library(env, "household")
    assert again.lookup("Please make it dark in the lounge")[0] == "make it dark in lounge"
    assert again.lookup("make it dark in the loungee")[0] == "make it dark in lounge"   # a typo
    assert again.lookup("make it bright in the lounge") is None
    path = tmp_path / ".logos" / "fast-home" / "household.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    with pytest.raises(ValueError):
        fh.Library(env, "../etc")


def test_a_learnt_phrase_expires_and_is_invalidated_when_its_light_goes(tmp_path):
    env, clock = {"HOME": str(tmp_path)}, Clock()
    lib = fh.Library(env, "household", clock=clock)
    cat = catalogue()
    lib.learn("big light on", fh.entry_from_call({"targets": ["Lounge ceiling"], "on": True}, cat))
    key, entry = lib.lookup("big light on")
    assert lib.valid(entry, cat)
    renamed = copy.deepcopy(STATES)
    renamed[3]["attributes"]["friendly_name"] = "Lounge pendant"
    assert not lib.valid(entry, catalogue(HA(renamed)))
    gone = [s for s in STATES if s["entity_id"] != "light.lounge_ceiling"]
    assert not lib.valid(entry, catalogue(HA(gone)))
    clock.t += (fh.KEEP_DAYS + 1) * 86400
    assert fh.Library(env, "household", clock=clock).lookup("big light on") is None


def test_an_agent_call_that_cannot_be_replayed_exactly_is_not_learnt():
    cat = catalogue()
    assert fh.entry_from_call({"targets": ["Desk lamp"], "on": True}, cat) is None       # two of them
    assert fh.entry_from_call({"targets": ["Kitchen"], "on": True, "transition": 30}, cat) is None
    assert fh.entry_from_call({"targets": ["Attic"], "on": True}, cat) is None
    got = fh.entry_from_call({"targets": ["Kitchen"], "on": True, "brightness": 30, "kelvin": 2700}, cat)
    assert got["action"] == "brightness" and got["brightness"] == 30 and got["kelvin"] == 2700


def test_undone_learnt_phrases_are_forgotten_and_builtin_ones_blocked_after_two(tmp_path):
    lib = fh.Library({"HOME": str(tmp_path)}, "household")
    cat = catalogue()
    lib.learn("lounge dark", fh.entry_from_call({"targets": ["Lounge"], "on": False}, cat))
    lib.undone("lounge dark", "learned")
    assert lib.lookup("lounge dark") is None
    lib.undone("hall on", "grammar")
    assert not lib.blocked("hall on")
    lib.undone("hall on", "grammar")
    assert lib.blocked("hall on")
    assert lib.learn("hall on", {"action": "on", "entities": ["area.hall"]}) is None     # blocked stays blocked
    assert lib.learn("hall on", {"action": "on", "entities": ["light.bedside"]}, "corrected", allow_blocked=True)
    assert [e["source"] for e in lib.listing()] == ["corrected", "blocked"]
    assert lib.unblock("hall on") and not lib.blocked("hall on")


# ── running it: the house service, as the agent ──────────────────────────────────────────────

def test_a_quick_command_switches_the_lights_with_the_agents_own_permissions(tmp_path):
    f, svc = fast(tmp_path)
    ha = svc.ha.http
    out = f.attempt("household", "turn off the kitchen lights", "speaker:pe1")
    assert out.handled and out.reply == "Done: kitchen lights off." and out.intent == "off"
    assert ha.calls == [("light/turn_off", {"entity_id": ["light.kitchen_ceiling", "light.kitchen_counter"]})]
    assert ha.state("light.kitchen_ceiling") == ("off", None)
    # The excluded porch light, and the agent's domains: exactly what its own tools may do.
    assert not f.attempt("household", "porch light on", "speaker:pe1").handled
    no_lights = {"name": "sam", "owners": ["sam"], "house": {"enabled": True, "domains": ["scene"]}}
    f.definition = lambda a: no_lights
    assert not f.attempt("sam", "hall off", "chat:sam:!r").handled
    assert ha.state("light.hall") == ("on", 80)


def test_the_brightness_step_and_toggle_use_the_lights_state(tmp_path):
    f, svc = fast(tmp_path)
    ha = svc.ha.http
    assert f.attempt("household", "make the hall brighter", "c").reply == "Done: hall light at 100%."
    assert f.attempt("household", "make the lounge dimmer", "c").reply == "Done: lounge lights at 25%."   # (0+100)/2-25
    assert f.attempt("household", "toggle the bedroom", "c").reply == "Done: bedroom lights on."
    assert ha.calls[-1][0] == "light/turn_on"
    assert f.attempt("household", "is the bedside light on?", "c").reply == "The bedside light is on at 100%."
    n = len(ha.calls)
    assert f.attempt("household", "are the kitchen lights on", "c").handled and len(ha.calls) == n   # a question only reads


def test_on_said_of_lights_already_on_and_dimmed_makes_them_full(tmp_path):
    """10 Dec: "turn the living room on" with its lights on, dimmed, did nothing."""
    f, svc = fast(tmp_path)
    ha = svc.ha.http
    assert f.attempt("household", "turn the lounge on", "c").reply == "Done: lounge lights on."     # one was off: on
    assert "brightness_pct" not in ha.calls[-1][1]
    assert f.attempt("household", "make the lounge dimmer", "c").handled
    out = f.attempt("household", "turn the lounge on", "c")
    assert out.reply == "Done: lounge lights at 100%." and ha.calls[-1][1].get("brightness_pct") == 100
    n = len(ha.calls)
    assert f.attempt("household", "turn the lounge on", "c").reply == "Done: lounge lights on."     # full already: on
    assert "brightness_pct" not in ha.calls[-1][1] and len(ha.calls) > n


def test_households_their_ha_switch_and_the_permissions_cell(tmp_path):
    from gateway import households as hh
    f, svc = fast(tmp_path)
    env = f.env
    hh.write(env, {"households": [{"id": "household", "name": "Household", "agent": "household",
                                   "addons": {"house": False}}], "people": {"kim": ""}})
    walled = copy.deepcopy(HOUSEHOLD)
    hh.apply_addons(walled, env)                       # what runtime.load does: Home Assistant off for this household
    f.definition = lambda a: walled
    assert not f.attempt("household", "hall off", "c").handled
    kims = {"name": "kim", "owners": ["kim"], "house": {"enabled": True, "domains": ["light"]}}
    f.definition = lambda a: kims                     # a person in no household: no shared lights
    assert api.household_of(env, kims) is None and not f.attempt("kim", "hall off", "c").handled
    hh.write(env, {"households": [{"id": "household", "name": "Household", "agent": "household",
                                   "addons": {"house": True}}], "people": {}})
    f.definition = lambda a: HOUSEHOLD
    # 7 Dec: no household switch any more; the agent's Quick commands cell in Settings › Permissions is the one off.
    f.off = lambda agent: True
    assert not f.attempt("household", "hall off", "c").handled
    f.off = lambda agent: False
    assert f.attempt("household", "hall off", "c").handled
    assert svc.ha.http.state("light.hall") == ("off", None)


def test_an_old_library_switched_off_reads_as_on(tmp_path):
    # 7 Dec: the household switch is gone. A file saved with it off still loads, is read as on, and loses the key
    # when it is next saved; Library has no switch to set.
    f, svc = fast(tmp_path)
    path = fh.library_dir(f.env) / "household.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 2, "enabled": False, "commands": {}, "undone": {}, "blocked": {},
                                "declined": {}, "heard": {}}))
    lib = fh.Library(f.env, "household")
    assert "enabled" not in lib.data and not hasattr(lib, "set_enabled") and not hasattr(fh.Library, "enabled")
    assert f.attempt("household", "hall off", "c").handled and svc.ha.http.state("light.hall") == ("off", None)
    lib.save()
    assert "enabled" not in json.loads(path.read_text())


def test_learning_from_the_agent_and_replaying_it(tmp_path):
    f, svc = fast(tmp_path)
    ha = svc.ha.http
    assert not f.attempt("household", "make it dark in the lounge", "c").handled
    assert f.learn("household", "make it dark in the lounge", {"targets": ["Lounge"], "on": False})
    assert not f.learn("household", "kitchen lights off", {"targets": ["Kitchen"], "on": False})   # built in already
    assert not f.learn("household", "remind me at six and turn on the hall", {"targets": ["Hall"], "on": True})
    out = f.attempt("household", "Make it dark in the lounge please", "c")
    assert out.handled and out.reply == "Done: lounge lights off." and ha.calls[-1][0] == "light/turn_off"
    listing = f.listing("household")
    assert listing["phrases"][0]["phrase"] == "make it dark in the lounge" and listing["phrases"][0]["uses"] == 1


def test_a_reply_or_a_phrase_leaning_on_the_conversation_is_never_learnt_or_replayed(tmp_path):
    # 1 Dec: "Yes." to the agent's offer about a light was learnt, and a later "Yes" to a calendar
    # question set that light to 80%.
    f, svc = fast(tmp_path, definitions={"household": HOUSEHOLD, "gary": {**HOUSEHOLD, "name": "gary"}})
    assert not f.learn("household", "Yes.", {"targets": ["Lounge"], "on": False})
    assert not f.learn("household", "Yes, increase the brightness.", {"targets": ["Lounge"], "on": True})
    assert not f.learn("household", "ok do it", {"targets": ["Lounge"], "on": True})
    assert not f.learn("household", "turn it up a bit", {"targets": ["Lounge"], "on": True})   # names nothing
    assert f.learn("household", "make it dark in the lounge", {"targets": ["Lounge"], "on": False})
    lib = f.library("household")
    cid = lib.lookup("make it dark in the lounge")[1]["id"]
    lib.data["commands"][cid]["phrases"]["yes"] = {"phrase": "Yes.", "source": "learned", "at": lib.clock(), "used": lib.clock()}  # learnt before
    lib.save()
    assert lib.lookup("Yes") is None and not f.attempt("household", "Yes", "c").handled
    assert fh.learnable("brighter in the lounge", ["Lounge"]) and not fh.learnable("brighter please", ["Lounge"])
    # A learnt phrase is the agent's own: Home's words do nothing in Juno's chat (1 Dec).
    assert f.attempt("household", "make it dark in the lounge", "c").handled
    assert not f.attempt("gary", "make it dark in the lounge", "d").handled


# ── asking before learning (1 Dec: learning must be explicit) ──────────────────────────

DARK = {"targets": ["Lounge"], "on": False}
ASK = "Want me to remember “darkness in the lounge” for the lounge lights?"


def test_an_offer_then_yes_saves_the_phrase_for_that_agent_without_the_agent(tmp_path):
    f, svc = fast(tmp_path, definitions={"household": HOUSEHOLD, "gary": {**HOUSEHOLD, "name": "gary"}})
    assert f.offer("household", "darkness in the lounge", DARK, "chat:household:!r") == ASK
    lib = f.library("household")
    assert lib.lookup("darkness in the lounge") is None                 # nothing saved before the yes
    assert not f.attempt("household", "darkness in the lounge", "chat:household:!other").handled
    out = f.attempt("household", "Yes please!", "chat:household:!r")
    assert out.handled and out.intent == "remembered" and out.reply == \
        "Got it — “darkness in the lounge” will do that from now on."
    assert "now a quick command" in out.note and svc.ha.http.calls == []    # a yes switches nothing
    key, entry = f.library("household").lookup("darkness in the lounge")
    assert entry["agent"] == "household" and entry["entities"] == ["area.lounge"]
    assert f.attempt("household", "darkness in the lounge", "chat:household:!r").reply == "Done: lounge lights off."
    assert not f.attempt("gary", "darkness in the lounge", "chat:gary:!r").handled          # that agent's own
    assert not f.attempt("household", "yes", "chat:household:!r").handled                   # asked once, answered once


@pytest.mark.parametrize("yes", ["yes", "Yeah.", "sure", "OK", "go on", "oui", "yes please", "Sure thing!"])
def test_clear_yeses_and_noes(yes):
    assert fh.answer_to_offer(yes) == "yes"
    for no in ("no", "No thanks.", "don't", "non", "nope", "non merci"):
        assert fh.answer_to_offer(no) == "no"
    for other in ("yes and turn on the hall", "what's the weather?", "no, the hall", "maybe", ""):
        assert fh.answer_to_offer(other) == ""


def test_an_offer_then_no_declines_and_is_not_offered_again(tmp_path):
    clock = Clock()
    f, svc = fast(tmp_path, clock=clock)
    assert f.offer("household", "darkness in the lounge", DARK, "chat:household:!r") == ASK
    out = f.attempt("household", "No thanks", "chat:household:!r")
    assert out.handled and out.intent == "declined" and out.reply == "Okay, I won't."
    assert f.library("household").lookup("darkness in the lounge") is None and svc.ha.http.calls == []
    assert f.offer("household", "Darkness in the lounge.", DARK, "chat:household:!r") == ""     # not asked again
    assert not f.attempt("household", "yes", "chat:household:!r").handled
    clock.t += (fh.DECLINE_DAYS + 1) * 86400                                                   # a month later
    assert f.offer("household", "darkness in the lounge", DARK, "chat:household:!r") == ASK


def test_an_offer_then_something_else_drops_it_silently_and_goes_to_the_agent(tmp_path):
    clock = Clock()
    f, _ = fast(tmp_path, clock=clock)
    assert f.offer("household", "darkness in the lounge", DARK, "chat:household:!r") == ASK
    assert not f.attempt("household", "what's for dinner?", "chat:household:!r").handled
    assert not f.attempt("household", "yes", "chat:household:!r").handled                   # the offer is gone
    assert f.library("household").lookup("darkness in the lounge") is None
    # Only the latest offer in a chat, and only for ten minutes.
    f.offer("household", "darkness in the lounge", DARK, "chat:household:!r")
    clock.t += api.OFFER_S + 1
    assert not f.attempt("household", "yes", "chat:household:!r").handled


def test_a_yes_or_no_with_no_offer_is_never_handled(tmp_path):
    f, svc = fast(tmp_path)
    for text in ("yes", "Yes.", "no", "ok", "sure", "no thanks", "oui"):
        assert not f.attempt("household", text, "chat:household:!r").handled
    assert svc.ha.http.calls == []


def test_replies_and_other_unlearnable_words_are_never_offered(tmp_path):
    f, _ = fast(tmp_path)
    for phrase in ("Yes.", "Yes, increase the brightness.", "ok do it", "no thanks", "sure",
                   "turn it up a bit", "kitchen lights off", "remind me at six and turn on the hall"):
        assert f.offer("household", phrase, DARK, "chat:household:!r") == "", phrase
    assert f.offers == {}
    assert f.offer("household", "darkness in the lounge", DARK, "") == ""                     # nowhere to ask
    q = f.offer("household", "plonge le salon dans le noir", DARK, "chat:household:!r")
    assert q == "Je retiens « plonge le salon dans le noir » pour lounge lights ?"
    assert f.attempt("household", "oui", "chat:household:!r").reply == \
        "C'est noté : « plonge le salon dans le noir » le fera désormais."


def test_at_the_speaker_the_question_keeps_it_listening_and_the_yes_is_answered_without_the_agent(
        speaker_home, tmp_path):
    f, svc = fast(tmp_path)
    links = FakeLinks()

    async def answered(run_id):     # the agent's answer, with the plugin's question at the end
        f.offer("household", "darkness in the lounge", DARK,
                api.offer_context("household", session_id=vc.session_for("household", "pe1")))
        yield SimpleNamespace(type="run_completed", text=f"Done, the lounge is dark.\n\n{ASK}", terminal=True)
    links._client.stream_events = answered
    first, yes = _speak(links, f, "darkness in the lounge", "Yes.")
    assert tts.unmark(first["speech"])[0].endswith("?") and first["continue"] is True
    assert tts.unmark(yes["speech"])[0] == "Got it — “darkness in the lounge” will do that from now on."
    assert yes["continue"] is False and len(links._client.started) == 1                    # not the agent
    assert f.library("household").lookup("darkness in the lounge")[1]["agent"] == "household"


def test_a_learnt_phrase_whose_light_was_renamed_goes_to_the_agent_and_is_kept_to_put_right(tmp_path):
    # 3 Dec: a command may have many phrases, typed by hand: it is kept for Settings to show, not forgotten.
    f, svc = fast(tmp_path)
    assert f.learn("household", "top one on", {"targets": ["Lounge ceiling"], "on": True})
    for s in svc.ha.http.states:
        if s["entity_id"] == "light.lounge_ceiling":
            s["attributes"]["friendly_name"] = "Lounge pendant"
    assert not f.attempt("household", "top one on", "c").handled and svc.ha.http.calls == []
    assert f.library("household").lookup("top one on") is not None


# ── undo ─────────────────────────────────────────────────────────────────────────────────────

def test_undo_puts_back_exactly_what_was_there(tmp_path):
    clock = Clock()
    f, svc = fast(tmp_path, clock=clock)
    ha = svc.ha.http
    f.attempt("household", "set the lounge to 40%", "speaker:pe1", who="sam")
    assert ha.state("light.lounge_floor") == ("on", 40) and ha.state("light.lounge_ceiling") == ("on", 40)
    out = f.attempt("household", "put it back", "speaker:pe1")
    assert out.handled and out.intent == "undo" and out.reply == "Put back: lounge lights as they were."
    assert ha.state("light.lounge_floor") == ("off", None) and ha.state("light.lounge_ceiling") == ("on", 100)
    assert not f.attempt("household", "undo", "speaker:pe1").handled        # once
    f.attempt("household", "kitchen lights off", "speaker:pe1")
    assert f.attempt("household", "undo", "speaker:pe2").handled is False   # another speaker's context
    clock.t += fh.UNDO_WINDOW_S + 1
    assert f.attempt("household", "undo", "speaker:pe1").handled is False   # too late
    assert ha.state("light.kitchen_ceiling") == ("off", None)


def test_a_bare_no_undoes_only_straight_after_but_undo_still_works(tmp_path):
    f, svc = fast(tmp_path)
    ha = svc.ha.http
    f.attempt("household", "hall off", "chat:household:!room")
    assert not f.attempt("household", "what's the weather tomorrow?", "chat:household:!room").handled
    assert not f.attempt("household", "no", "chat:household:!room").handled      # it was about something else
    out = f.attempt("household", "undo", "chat:household:!room")
    assert out.handled and out.reply == "Put back: hall light on." and ha.state("light.hall") == ("on", 80)


def test_a_correction_undoes_and_does_it_where_they_meant_then_remembers(tmp_path):
    f, svc = fast(tmp_path)
    ha = svc.ha.http
    f.attempt("household", "hall off", "speaker:pe1")
    out = f.attempt("household", "no, the bedroom", "speaker:pe1")
    assert out.handled and out.intent == "correct"
    assert out.reply == "Put back: hall light on. Done: bedroom lights off."
    assert ha.state("light.hall") == ("on", 80)
    lib = f.library("household")
    key, entry = lib.lookup("hall off")
    assert entry["source"] == "corrected" and entry["entities"] == ["area.bedroom"]
    assert lib.data["undone"] == {"hall off": 1}
    # Next time "hall off" means what they corrected it to.
    ha.calls.clear()
    assert f.attempt("household", "hall off", "speaker:pe1").reply == "Done: bedroom lights off."


def test_a_correction_it_cannot_work_out_is_put_back_and_handed_to_the_agent(tmp_path):
    f, svc = fast(tmp_path)
    f.attempt("household", "hall off", "speaker:pe1")
    out = f.attempt("household", "I meant the thing by the window", "speaker:pe1")
    assert not out.handled and out.intent == "undo_handover"
    assert "they asked “hall off”" in out.handover and "hall light off" in out.handover
    assert svc.ha.http.state("light.hall") == ("on", 80)


def test_a_builtin_match_undone_twice_goes_to_the_agent_from_then_on(tmp_path):
    f, _ = fast(tmp_path)
    for _ in range(2):
        assert f.attempt("household", "turn on the counter", "c").handled
        assert f.attempt("household", "undo", "c").handled
    assert not f.attempt("household", "turn on the counter", "c").handled
    blocked = f.listing("household")["phrases"]
    assert blocked == [{"key": "turn on counter", "phrase": "turn on counter", "source": "blocked",
                        "does": "goes to the agent", "uses": 0, "at": blocked[0]["at"]}]


def test_the_agents_undo_tool_and_settings_undo(tmp_path):
    f, svc = fast(tmp_path)
    ha = svc.ha.http
    f.attempt("household", "kitchen lights off", "chat:household:!r", who="alex")
    out = f.undo_by_agent("household", instead="lounge")
    assert out.handled and out.reply == "Put back: kitchen lights as they were. Done: lounge lights off."
    assert ha.state("light.kitchen_ceiling") == ("on", 60) and ha.state("light.lounge_ceiling") == ("off", None)
    recent = f.listing("household")["recent"]
    assert [r["does"] for r in recent] == ["lounge lights off", "kitchen lights off"]
    assert recent[0]["can_undo"] and not recent[1]["can_undo"] and recent[1]["who"] == "alex"
    assert f.undo_by_id("household", recent[0]["id"]).handled
    assert ha.state("light.lounge_ceiling") == ("on", 100)
    assert not f.undo_by_id("household", recent[0]["id"]).handled
    assert not f.undo_by_agent("household").handled


# ── speed ────────────────────────────────────────────────────────────────────────────────────

def test_from_words_to_home_assistant_in_well_under_a_second_over_http(tmp_path, capsys):
    """The real path: the gateway's MCP call over HTTP to the house service, which calls (a stub) Home Assistant."""
    svc, ha = house()
    server = ThreadingHTTPServer(("127.0.0.1", 0), hs.make_handler(svc))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/mcp"
    try:
        f = api.FastHome({"HOME": str(tmp_path)}, words=lambda: WORDS,
                         caller=lambda agent, tool, args: api.mcp_call(url, AGENTS[agent]["token"], tool, args))
        f.definition = lambda a: HOUSEHOLD
        times = []
        for text in ("turn off the kitchen lights", "kitchen lights on", "set the lounge to 40%", "hall off", "undo"):
            t0 = time.monotonic()
            out = f.attempt("household", text, "speaker:pe1")
            total = time.monotonic() - t0
            assert out.handled, text
            first_call = ha.at[-1] if text == "undo" else ha.at[-1]
            times.append((text, (first_call - t0) * 1000, total * 1000))
    finally:
        server.shutdown()
    with capsys.disabled():
        for text, to_ha, total in times:
            print(f"\n  quick command {text!r}: {to_ha:.1f} ms to Home Assistant, {total:.1f} ms in all", end="")
    # Typically a few ms each. Wall time on a shared machine (4 Dec: one of the five took over a second while the test
    # suite ran beside other work): the middle one is held to well under a second, each to a few seconds, which a
    # wait or a timeout on the way would still break.
    middle = sorted(total for _, _, total in times)[len(times) // 2]
    assert middle < 1000 and all(to_ha < 5000 and total < 5000 for _, to_ha, total in times), times
    # the house service refuses a wrong token: the fast path then falls through
    f.call = lambda agent, tool, args: api.mcp_call(url, "wrong", tool, args)
    with pytest.raises(api.HouseRefused):
        f.call("household", "fast_index", {})


def test_fast_index_is_not_offered_to_the_agents_but_answers_their_token():
    svc, _ = house()
    listed = hs.handle_rpc(svc, "household", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert "fast_index" not in {t["name"] for t in listed["result"]["tools"]}
    got = rpc(svc)("household", "fast_index", {})
    assert {l["id"] for l in got["lights"]} >= {"light.hall"} and "light.porch" not in {l["id"] for l in got["lights"]}
    with pytest.raises(api.HouseRefused):
        rpc(svc)("sam", "fast_index", {})                 # no light domain: no index either
    quick = rpc(svc)("household", "set_lights", {"targets": ["light.hall"], "on": False, "quick": True})
    assert quick["before"] == [{"id": "light.hall", "state": "on", "brightness": 80}]


# ── the house speaker ────────────────────────────────────────────────────────────────────────

class FakeClient:
    def __init__(self):
        self.started = []

    async def start_run(self, text, **kw):
        self.started.append((text, kw))
        return "run-1"

    async def stream_events(self, run_id):
        yield SimpleNamespace(type="run_completed", text="Done, the hall is off. Anything else?", terminal=True)

    async def get_session(self, sid):
        return {}


class FakeLinks:
    def __init__(self, down=False):
        self._client = FakeClient()
        self.down = down
        self.runtime = SimpleNamespace(load=lambda name: HOUSEHOLD, runner=SimpleNamespace(http=None))

    async def health(self, name):
        if self.down:
            raise RuntimeError("not running")

    async def client(self, name):
        return self._client


@pytest.fixture
def speaker_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    return tmp_path


def _speak(links, f, *texts):
    def make():
        a = web.Application()
        a["agent_links"] = links
        a["fast_home"] = f
        vc.register(a)
        return a

    async def run():
        out = []
        async with TestClient(TestServer(make())) as c:
            for t in texts:
                r = await c.post(vc.PATH, json={"text": t, "device_id": "pe1"},
                                 headers={"Authorization": f"Bearer {vc.token()}"})
                out.append(await r.json())
        return out
    return asyncio.run(run())


def test_at_the_speaker_a_light_command_is_done_without_the_agent_and_closes(speaker_home, tmp_path, caplog, monkeypatch):
    f, svc = fast(tmp_path)
    links = FakeLinks(down=True)                          # the agent need not even be running
    caplog.set_level("INFO")
    missed = []

    async def not_done(*a, **k):
        missed.append(a)
    monkeypatch.setattr(vc, "post_not_done", not_done)
    first, undo = _speak(links, f, "Turn off the kitchen lights.", "Undo.")
    assert missed == []                                   # done: nothing posted as "not done" (3 Dec)
    assert tts.unmark(first["speech"])[0] == "Done: kitchen lights off." and first["continue"] is False
    assert tts.unmark(undo["speech"])[0] == "Put back: kitchen lights as they were." and undo["continue"] is False
    assert links._client.started == []
    assert svc.ha.http.state("light.kitchen_ceiling") == ("on", 60)
    logged = [r.getMessage() for r in caplog.records if "fast-home" in r.getMessage()]
    assert logged and all("kitchen" not in m for m in logged)          # the intent, never the words
    assert [p["heard"] for p in f.posts["household"]] == ["Turn off the kitchen lights.", "Undo."]


def test_at_the_speaker_anything_else_goes_to_the_agent_and_a_lights_answer_never_offers_more(speaker_home, tmp_path):
    from gateway import speaker_tests
    speaker_tests.save("firm_second_try", False)     # its answer changed nothing: with the switch on, asked once more
    f, _ = fast(tmp_path)
    links = FakeLinks()
    out, = _speak(links, f, "turn on the hall and tell me tomorrow's weather")
    assert len(links._client.started) == 1
    assert tts.unmark(out["speech"])[0] == "Done, the hall is off."              # the offer is dropped


def test_at_the_speaker_a_correction_it_cannot_do_reaches_the_agent_with_what_happened(speaker_home, tmp_path):
    f, _ = fast(tmp_path)
    links = FakeLinks()
    _speak(links, f, "hall off", "no, the thing by the window")
    (text, kw), = links._client.started
    assert "the thing by the window" in text and "they asked “hall off”" in kw["instructions"]


def test_a_personal_agent_refusal_comes_before_any_quick_command(speaker_home, tmp_path, monkeypatch):
    from gateway import voice_id
    f, svc = fast(tmp_path)
    links = FakeLinks()
    monkeypatch.setattr(voice_id, "refusal", lambda d, who: "Sorry, I only answer Sam. Home can help you.")
    out, = _speak(links, f, "hall off")
    assert tts.unmark(out["speech"])[0].startswith("Sorry") and svc.ha.http.calls == []


def test_a_refusal_points_to_the_household_agent_by_its_display_name(speaker_home, tmp_path, monkeypatch):
    """Renamed in Agents › Settings, the household agent may keep its old wake name: "… can help you" says the name
    it goes by now (its display name), not the wake name."""
    from gateway import voice_id
    f, _ = fast(tmp_path)
    links = FakeLinks()
    monkeypatch.setattr(voice_id, "refusal", lambda d, who, home="": f"Sorry, I only answer Sam. {home or 'The household agent'} can help you.")
    monkeypatch.setattr(voice_id, "household_name", lambda rt, spoken=True: "Home" if spoken else "Hearth")
    out, = _speak(links, f, "hall off")
    assert tts.unmark(out["speech"])[0] == "Sorry, I only answer Sam. Hearth can help you."


# ── the agents' door, and Settings › Quick commands ──────────────────────────────────────────

def _door(f, monkeypatch, *bodies, token=None):
    monkeypatch.setattr(api, "valid", lambda agent, tok, env=None: tok == "good")

    async def run():
        app = web.Application()
        app["fast_home"] = f
        api.register(app)
        out = []
        async with TestClient(TestServer(app)) as c:
            for b in bodies:
                r = await c.post(api.PATH, json=b, headers={"Authorization": f"Bearer {token or 'good'}"})
                out.append((r.status, await r.json()))
        return out
    return asyncio.run(run())


def test_the_chat_door_tries_learns_and_undoes_for_the_agent_only(tmp_path, monkeypatch):
    f, svc = fast(tmp_path)
    got = _door(f, monkeypatch,
                {"agent": "household", "op": "try", "text": "hall off", "chat_id": "!r", "user_id": "@alex:example.org"},
                {"agent": "household", "op": "try", "text": "what's for dinner?", "chat_id": "!r"},
                {"agent": "household", "op": "undo", "instead": ""},
                {"agent": "household", "op": "offer", "phrase": "darkness in the lounge",
                 "call": {"targets": ["Lounge"], "on": False}, "chat_id": "!r"},
                {"agent": "household", "op": "try", "text": "Yes please", "chat_id": "!r"},
                {"agent": "household", "op": "try", "text": "darkness in the lounge", "chat_id": "!r"},
                {"agent": "household", "op": "nope"})
    (s1, tried), (_, other), (_, undone), (_, offered), (_, yes), (_, replay), (s6, _) = got
    assert s1 == 200 and tried["handled"] and tried["reply"] == "Done: hall light off."
    assert "alex asked “hall off”" in tried["note"] and "undo_quick_command" in tried["note"]
    assert other == {"handled": False, "reply": "", "intent": "", "note": "", "handover": ""}
    assert undone["done"] and undone["reply"] == "Put back: hall light on."
    assert offered == {"learned": False,
                       "question": "Want me to remember “darkness in the lounge” for the lounge lights?"}
    assert yes["handled"] and yes["reply"] == "Got it — “darkness in the lounge” will do that from now on."
    assert replay["reply"] == "Done: lounge lights off." and s6 == 400
    # An older plugin's "learn" (no chat named) is never saved, and there is nowhere to ask.
    (_, old), = _door(f, monkeypatch, {"agent": "household", "op": "learn", "phrase": "gloom in the hall",
                                       "call": {"targets": ["Hall"], "on": False}})
    assert old == {"learned": False, "question": ""} and f.library("household").lookup("gloom in the hall") is None
    (status, _), = _door(f, monkeypatch, {"agent": "household", "op": "try", "text": "hall off"}, token="bad")
    assert status == 403


def test_speaker_exchanges_wait_for_the_agents_plugin(tmp_path, monkeypatch):
    f, _ = fast(tmp_path)
    f.queue_post("household", "hall off", "Done: hall light off.", "sam")
    (status, out), = _door(f, monkeypatch, {"agent": "household", "op": "wait"})
    assert status == 200 and out["posts"][0]["heard"] == "hall off" and out["posts"][0]["who"] == "sam"
    assert asyncio.run(f.wait_posts("household", wait=0.05)) == []


def test_a_held_turns_result_goes_to_the_plugin_as_data(tmp_path):
    f, _ = fast(tmp_path)
    f.queue_post("household", "hall off", "Not done: the AI computer is off.", "sam", True, outcome="not_done", why="off")
    f.queue_post("household", "porch", "Not done: busy.", "", True, outcome="not_done", why="game")
    f.queue_post("household", "kitchen off", "Done.", "sam")
    a, b, c = asyncio.run(f.wait_posts("household", wait=0.05))
    assert a["outcome"] == "not_done" and a["why"] == "off" and a["asked_at"] == a["at"]
    assert a["answer"].endswith("Not done: the AI computer is off.") and a["answer"].startswith("At ")
    assert b["why"] == "game" and b["outcome"] == "not_done" and "kept_id" not in b
    assert "outcome" not in c and "asked_at" not in c
    g, _ = fast(tmp_path)                               # held fields outlive a restart of Logos
    f.queue_post("household", "again", "x", "", True, outcome="not_done", why="testing")
    assert fast(tmp_path)[0].posts["household"][-1]["why"] == "testing"


def test_the_plugin_forwards_the_result_and_survives_an_older_speaker_chat(monkeypatch, tmp_path):
    p = _plugin(monkeypatch, tmp_path)
    calls = []

    class New:
        @staticmethod
        def post(heard, answer, late, **kw):
            calls.append(kw)
            return True

    class Old:
        @staticmethod
        def post(heard, answer, late, who=""):
            calls.append({"old": who})
            return True
    monkeypatch.setattr(p, "_speaker_chat", lambda: New)
    held = {"heard": "h", "answer": "a", "who": "sam", "outcome": "not_done", "why": "off", "asked_at": 5.0}
    assert p._post_one(held)
    assert calls[-1] == {"who": "sam", "outcome": "not_done", "why": "off", "asked_at": 5.0}
    monkeypatch.setattr(p, "_speaker_chat", lambda: Old)
    assert p._post_one(held) and calls[-1] == {"old": "sam"}


def test_the_model_watch_notices_are_marked_as_ai_events(monkeypatch, tmp_path):
    p = _plugin(monkeypatch, tmp_path)
    mw = importlib.util.spec_from_file_location("mw_test", REPO / "infra/agent-jobs/model_watch.py")
    m = importlib.util.module_from_spec(mw)
    mw.loader.exec_module(m)
    assert p.AI_OFF_TEXT == m.OFFLINE and p.AI_BACK_TEXT == m.BACK
    (tmp_path / ".model_watch").write_text('{"off_since": 1700000000.5, "told": true}')
    off = {"msgtype": "m.text", "body": m.OFFLINE}
    assert p.mark_event(off) and off["org.logos.event"] == {"kind": "ai", "state": "off", "since": 1700000000}
    back = {"msgtype": "m.text", "body": m.BACK}
    assert p.mark_event(back) and back["org.logos.event"] == {"kind": "ai", "state": "on"}
    other = {"msgtype": "m.text", "body": "hello"}
    assert not p.mark_event(other) and "org.logos.event" not in other


def test_the_token_is_the_agents_own(tmp_path):
    key = b"k" * 32
    assert api.token_for("household", key=key) != api.token_for("sam", key=key)
    assert api.uses_fast_home(HOUSEHOLD)
    assert not api.uses_fast_home({"house": {"enabled": True, "domains": ["todo"]}})
    assert not api.uses_fast_home({"house": {"enabled": False}})


class Runtime:
    def __init__(self, env, agents):
        self.env, self.agents = env, agents

    def defined(self):
        return list(self.agents)

    def load(self, name):
        return copy.deepcopy(self.agents[name])


def test_settings_shows_phrases_and_last_actions_with_undo_and_remove(tmp_path, monkeypatch):
    import gateway.dashboard_api as dash
    f, svc = fast(tmp_path)
    rt = Runtime(f.env, {"household": HOUSEHOLD})
    monkeypatch.setattr(api, "_runtime", lambda app: rt)
    who = {"u": {"id": "u1", "username": "sam", "display_name": "Sam", "role": "user"}}
    monkeypatch.setattr(dash, "_user", lambda r: who["u"])
    f.learn("household", "darkness in the lounge", {"targets": ["Lounge"], "on": False})
    f.attempt("household", "hall off", "speaker:pe1", who="sam")

    async def run():
        app = web.Application()
        app["fast_home"] = f
        api.register(app)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            first = await (await c.get(api.SETTINGS_PATH)).json()
            undo = await c.post(api.SETTINGS_PATH + "/undo", json={"id": first["recent"][0]["id"]}, headers=h)
            again = await c.post(api.SETTINGS_PATH + "/undo", json={"id": first["recent"][0]["id"]}, headers=h)
            forget = await (await c.post(api.SETTINGS_PATH + "/forget", json={"key": first["phrases"][0]["key"]},
                                         headers=h)).json()
            # 7 Dec: the household switch is gone (Settings › Permissions' cell is the one off): no PUT.
            put = await c.put(api.SETTINGS_PATH, json={"enabled": False}, headers=h)
            no_csrf = await c.post(api.SETTINGS_PATH + "/forget", json={"key": "x"})
            who["u"] = {"id": "u2", "username": "stranger", "display_name": "S", "role": "user"}
            outsider = await c.get(api.SETTINGS_PATH)
            return first, undo.status, again.status, forget, put.status, no_csrf.status, outsider.status
    first, undo, again, forget, put, no_csrf, outsider = asyncio.run(run())
    assert first["household"] == "household" and "enabled" not in first and first["house"]
    assert first["phrases"][0]["phrase"] == "darkness in the lounge"
    assert first["recent"][0]["does"] == "hall light off" and first["recent"][0]["who"] == "sam"
    assert first["recent"][0]["can_undo"]
    assert undo == 200 and again == 409 and svc.ha.http.state("light.hall") == ("on", 80)
    assert forget["phrases"] == [] and put == 405 and no_csrf == 403
    assert outsider == 403                                 # not in the household: none of its lights or phrases


def test_a_manager_of_several_households_works_on_the_one_picked(tmp_path, monkeypatch):
    # 7 Dec: Routines › Ready-made acts on what was heard and left to the agent of the household picked there:
    # ?household= as /api/v2/understood, refused when it is not theirs; without it, their own.
    import gateway.dashboard_api as dash
    from gateway import household_words_api as hwa
    f, _ = fast(tmp_path)
    monkeypatch.setattr(api, "_runtime", lambda app: Runtime(f.env, {"household": HOUSEHOLD}))
    monkeypatch.setattr(dash, "_user", lambda r: {"id": "u1", "username": "sam", "display_name": "Sam", "role": "user"})

    def household_for(app, user, asked=""):
        if asked and asked != "rivers":
            raise hwa.NoHousehold("That is not your household's list.")
        return {"id": asked or "household", "choices": [{"id": "household", "name": "Household"}, {"id": "rivers", "name": "Rivers"}]}
    monkeypatch.setattr(hwa, "household_for", household_for)
    with f.lock:
        f.library("rivers").heard("the porch lamp on")
        f.library("household").heard("the hall lamp on")

    async def run():
        app = web.Application()
        app["fast_home"] = f
        api.register(app)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            own = await (await c.get(api.SETTINGS_PATH)).json()
            theirs = await (await c.get(api.SETTINGS_PATH + "?household=rivers")).json()
            cleared = await (await c.post(api.SETTINGS_PATH + "/heard/forget?household=rivers", json={}, headers=h)).json()
            refused = (await c.get(api.SETTINGS_PATH + "?household=elsewhere")).status
            return own, theirs, cleared, refused
    own, theirs, cleared, refused = asyncio.run(run())
    assert [x["text"] for x in own["heard"]] == ["the hall lamp on"] and own["household"] == "household"
    assert [x["text"] for x in theirs["heard"]] == ["the porch lamp on"] and theirs["household"] == "rivers"
    assert cleared["heard"] == [] and refused == 403
    assert [x["text"] for x in f.library("household").heard_list()] == ["the hall lamp on"]


# ── the agents' plugin ───────────────────────────────────────────────────────────────────────

def _plugin(monkeypatch, tmp_path, conf=True):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    for k in ("LOGOS_FAST_HOME_TOKEN", "LOGOS_FAST_HOME_URL", "LOGOS_AGENT_NAME"):
        monkeypatch.delenv(k, raising=False)
    if conf:
        monkeypatch.setenv("LOGOS_FAST_HOME_TOKEN", "t")
        monkeypatch.setenv("LOGOS_FAST_HOME_URL", "http://192.0.2.1:8091/api/v2/fast-home")
        monkeypatch.setenv("LOGOS_AGENT_NAME", "household")
    spec = importlib.util.spec_from_file_location("logos_fast_home_plugin_test",
                                                  REPO / "infra/agent-plugins/logos-fast-home/__init__.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_plugin_answers_a_quick_command_before_the_model(monkeypatch, tmp_path):
    p = _plugin(monkeypatch, tmp_path)
    sent = []

    def post(body, timeout=4.0, conf=None):
        sent.append(body)
        if body["text"] == "hall off":
            return {"handled": True, "reply": "Done: hall light off.", "note": ""}
        if body["text"] == "no, the window one":
            return {"handled": False, "handover": "[Logos: put back]"}
        return {"handled": False}
    monkeypatch.setattr(p, "_post", post)
    src = {"platform": "matrix", "chat_id": "!r", "user_id": "@sam:example.org"}
    assert asyncio.run(p.admitted(session_key="k", source=src, text='Household agent: "hall off"')) == \
        {"action": "handled", "reply": "Done: hall light off."}
    assert sent[0] == {"op": "try", "text": "hall off", "chat_id": "!r", "user_id": "@sam:example.org"}
    assert asyncio.run(p.admitted(session_key="k", source=src, text="what's for dinner?")) is None
    assert asyncio.run(p.admitted(session_key="k", source=src, text="x" * 400)) is None and len(sent) == 2
    assert asyncio.run(p.admitted(session_key="k", source=src, text="no, the window one")) is None
    assert p.before_model(user_message="no, the window one", turn_id="t0") == {"context": "[Note from Logos, not from your person: [Logos: put back]]"}
    assert p.before_model(user_message="no, the window one", turn_id="t1") is None


def test_the_plugin_offers_one_light_call_that_worked_at_the_end_of_the_reply(monkeypatch, tmp_path):
    p = _plugin(monkeypatch, tmp_path)
    sent = []
    question = "Want me to remember “make it dark in the lounge” for the lounge lights?"

    def post(body, timeout=4.0, conf=None):
        sent.append(body)
        return {"question": question} if body["op"] == "offer" else {"handled": False}
    monkeypatch.setattr(p, "_post", post)

    def turn(tid, words, calls, reply="Done, the lounge is dark.", session_id="voice-household-pe1-20261201"):
        p.before_model(user_message=words, turn_id=tid, session_id=session_id)
        for name, args, result in calls:
            p.tool_done(tool_name=name, args=args, result=result, turn_id=tid, status="ok")
        out = p.reply_out(response_text=reply, turn_id=tid)
        p.turn_done(turn_id=tid, user_message=words)
        return out
    dark = [("mcp_house_list_lights", {}, "{}"), ("mcp_house_set_lights", {"targets": ["Lounge"], "on": False}, "{}")]
    assert turn("a", "[Speaker: Sam] make it dark in the lounge", dark) == f"Done, the lounge is dark.\n\n{question}"
    assert sent == [{"op": "offer", "phrase": "make it dark in the lounge", "call": {"targets": ["Lounge"], "on": False},
                     "chat_id": "", "session_id": "voice-household-pe1-20261201"}]
    # An offer of more help is replaced, not followed, by the question; a real question back gets none.
    assert turn("a2", "make it dark in the lounge", dark, "Done. Anything else?") == f"Done.\n\n{question}"
    sent.clear()
    assert turn("a3", "make it dark in the lounge", dark, "Done. Shall I dim the hall too?") is None
    assert turn("b", "lounge and hall off", [("mcp_house_set_lights", {"targets": ["Lounge"], "on": False}, "{}"),
                                             ("mcp_house_set_lights", {"targets": ["Hall"], "on": False}, "{}")]) is None
    assert turn("c", "attic on", [("mcp_house_set_lights", {"targets": ["Attic"], "on": True}, "Not done: no room")]) is None
    assert sent == []
    # One scene (3 Dec, Gary: scenes and lists are offered too): sent with the tool it was.
    assert turn("d", "cosy lounge", [("mcp_house_activate_scene", {"scene": "Relax"}, "{}")]) == \
        f"Done, the lounge is dark.\n\n{question}"
    assert sent[-1]["call"] == {"scene": "Relax", "tool": "activate_scene"}
    sent.clear()
    # In the chat, the question waits in the Matrix chat the words came from (as op: try names it).
    src = {"platform": "matrix", "chat_id": "!r", "user_id": "@sam:example.org"}
    asyncio.run(p.admitted(session_key="k", source=src, text="make it dark in the lounge"))
    sent.clear()
    assert turn("e", "make it dark in the lounge", dark, session_id="s1").endswith(question)
    assert sent[0]["chat_id"] == "!r" and sent[0]["session_id"] == "s1"
    # No learning is ever posted after the turn.
    assert not [t for t in threading.enumerate() if t.name == "logos-fast-home-learn"]


def test_the_plugin_tool_and_its_wiring(monkeypatch, tmp_path):
    p = _plugin(monkeypatch, tmp_path)
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: {"done": True, "reply": "Put back: hall light on."})
    out = json.loads(p.undo({"instead": ""}))
    assert out["done"] and out["said"] == "Put back: hall light on."
    hooks, tools = {}, {}
    ctx = SimpleNamespace(register_hook=lambda n, f: hooks.setdefault(n, f),
                          register_tool=lambda **kw: tools.setdefault(kw["name"], kw))
    monkeypatch.setattr(p.threading, "Thread", lambda **kw: SimpleNamespace(start=lambda: None))
    p.register(ctx)
    assert set(hooks) == {"post_gateway_admission", "pre_llm_call", "post_tool_call", "transform_llm_output",
                          "post_llm_call"}
    assert set(tools) == {"undo_quick_command", "set_timer", "list_timers", "cancel_timer", "list_routines",
                          "routine_options", "create_routine", "change_routine", "delete_routine", "recent_requests",
                          "music"}
    # 10 Dec, the music tool: only its own arguments go out, each short; no answer is never "playing"
    sent = []
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: sent.append((body, timeout)) or {"done": True, "said": "Playing."})
    assert json.loads(p.music({"action": "play", "what": "x" * 500, "level": 30, "token": "nope", "by": None}))["done"]
    assert sent == [({"op": "music", "action": "play", "what": "x" * 200, "level": 30}, p.MUSIC_TIMEOUT)]
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: {})
    assert json.loads(p.music({"action": "play"}))["done"] is False
    off = _plugin(monkeypatch, tmp_path, conf=False)
    assert asyncio.run(off.admitted(text="hall off", source={})) is None


def test_the_agents_are_told_to_stop_after_a_lights_command_and_to_use_undo():
    soul = (REPO / "souls/_shared/house.md").read_text()
    assert "one-time command" in soul and "no follow-up" in soul and "undo_quick_command" in soul


def test_the_sandbox_reaches_only_its_one_path():
    import yaml
    for f in ("policy.yaml", "boundary.yaml"):
        rule = yaml.safe_load((REPO / "infra/agent-image" / f).read_text())["network_policies"]["fast_home"]
        assert rule["endpoints"][0]["rules"] == [{"allow": {"method": "POST", "path": api.PATH}}]


# ── wiring: the agent's token, address and sandbox rule ──────────────────────────────────────

from tests.unit.test_agent_runtime import FakeRunner, repo, rt  # noqa: E402,F401  (repo is a fixture)

LAMPS = """\
name: alpha
display_name: Alpha agent
owners: [sam]
image: logos-agent:0.23.1
soul: souls/general/soul.md
policy: infra/agent-image/policy.yaml
providers: []
matrix: {enabled: true}
house: {enabled: true, domains: [light, scene]}
model: {provider: lmstudio, base_url: http://10.0.0.5:1234/v1, default: some/model, context_length: 65536}
"""


def test_a_lights_agent_gets_its_token_address_and_one_sandbox_path(repo, monkeypatch):
    import yaml
    from gateway import agent_runtime as art
    from gateway import alert_text
    from gateway.auth import middleware
    monkeypatch.setattr(alert_text, "key", lambda env=None: b"k" * 32)
    env = {"HOME": str(repo), "XDG_CONFIG_HOME": str(repo / ".test-config")}
    (repo / "agents" / "alpha.yaml").write_text(LAMPS)
    (repo / "infra/agent-image").mkdir(parents=True, exist_ok=True)
    (repo / "infra/agent-image/policy.yaml").write_text((REPO / "infra/agent-image/policy.yaml").read_text())
    runner = FakeRunner()
    runner.files[("logos-home-alpha", ".env")] = "MATRIX_USER_ID=@alpha-agent:example.org\n"
    r = rt(repo, runner, env=env)
    monkeypatch.setattr(r, "_matrix_env", lambda agent, cur, home="": None)
    cur = dict(l.split("=", 1) for l in r.env_file(r.load("alpha"), "logos-home-alpha").splitlines() if "=" in l)
    assert cur[api.TOKEN_ENV] == api.token_for("alpha", key=art._sibling("alert_text").key(r.env))
    assert cur[api.URL_ENV] == "http://172.17.0.1:8091" + api.PATH
    rule = yaml.safe_load(r.policy_path("alpha", r.load("alpha")).read_text())["network_policies"]["fast_home"]
    assert rule["endpoints"][0]["rules"] == [{"allow": {"method": "POST", "path": api.PATH}}]
    assert api.PATH in middleware._PUBLIC_PATHS and api.SETTINGS_PATH not in middleware._PUBLIC_PATHS
    # Without the lights the door stays open for timers (2 Dec, gateway/timers_api.py) ...
    (repo / "agents" / "alpha.yaml").write_text(LAMPS.replace("house: {enabled: true, domains: [light, scene]}\n", ""))
    assert "fast_home" in yaml.safe_load(r.policy_path("alpha", r.load("alpha")).read_text())["network_policies"]
    cur = dict(l.split("=", 1) for l in r.env_file(r.load("alpha"), "logos-home-alpha").splitlines() if "=" in l)
    assert cur[api.TOKEN_ENV] == api.token_for("alpha", key=art._sibling("alert_text").key(r.env))
    assert api.SCOPE_ENV not in cur
    # ... with timers switched off too it stays, for the turn tickets alone (docs/turn-origin.md): the scope says so ...
    (repo / "agents" / "alpha.yaml").write_text(LAMPS.replace("house: {enabled: true, domains: [light, scene]}\n",
                                                              "timers: false\n"))
    assert "fast_home" in yaml.safe_load(r.policy_path("alpha", r.load("alpha")).read_text())["network_policies"]
    cur = dict(l.split("=", 1) for l in r.env_file(r.load("alpha"), "logos-home-alpha").splitlines() if "=" in l)
    assert cur[api.TOKEN_ENV] and cur[api.URL_ENV] == "http://172.17.0.1:8091" + api.PATH and cur[api.SCOPE_ENV] == "origin"
    # ... and an agent outside a sandbox has no door at all.
    (repo / "agents" / "alpha.yaml").write_text(LAMPS.replace("house: {enabled: true, domains: [light, scene]}\n",
                                                              "sandbox: false\n"))
    assert "fast_home" not in yaml.safe_load(r.policy_path("alpha", r.load("alpha")).read_text())["network_policies"]
    cur = dict(l.split("=", 1) for l in r.env_file(r.load("alpha"), "logos-home-alpha").splitlines() if "=" in l)
    assert api.TOKEN_ENV not in cur and api.SCOPE_ENV not in cur and "logos-fast-home" in art.LOGOS_PLUGINS


def test_an_unreachable_light_is_said_plainly_not_done():
    """8 Dec: the Zigbee adapter was off; "Turn off the balcony" was answered "Done: balcony light off."."""
    from types import SimpleNamespace
    from gateway import fast_home_api as api
    m = SimpleNamespace(targets=["x"], action="off")
    cat = None
    orig = fh.what
    try:
        fh.what = lambda targets, c: "balcony light"
        got = api.unreachable_reply({"before": [{"id": "light.b", "state": "unavailable"}]}, m, cat)
        assert got == "Balcony light isn't responding: Home Assistant can't reach it. Check it has power."
        assert api.unreachable_reply({"before": [{"id": "light.b", "state": "on"}]}, m, cat) == ""
        assert api.unreachable_reply({"before": []}, m, cat) == ""
        assert "ne répond pas" in api.unreachable_reply({"before": [{"id": "l", "state": "unavailable"}]}, m, cat, "fr")
    finally:
        fh.what = orig
