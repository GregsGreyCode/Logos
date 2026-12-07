"""Scenes and lists at once (3 Dec): "turn on Relax", "add milk to the shopping list", without the model.

gateway/fast_home.py (the scene words), gateway/quick_lists.py (the list words, and running them),
gateway/fast_home_api.py (running scenes, "Which room?", undo, the offer to remember, Settings), the house service's
``fast_index``/``activate_scene`` (gateway/house_service.py). Every name, room and entity id here is made up.
"""
import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from gateway import fast_home as fh
from gateway import fast_home_api as api
from gateway import house_service as hs
from gateway import quick_lists as ql
from gateway import tts
from tests.unit.test_fast_home import FakeLinks, _speak, rpc  # noqa: F401  (speaker_home fixture below)


def lamp(eid, name, state="off", pct=None, kelvin=None):
    a = {"friendly_name": name}
    if state == "on":
        a["brightness"] = round((pct or 100) * 255 / 100)
        if kelvin:
            a.update(color_mode="color_temp", color_temp_kelvin=kelvin)
    return {"entity_id": eid, "state": state, "attributes": a}


def hue_scene(eid, name, room):
    return {"entity_id": eid, "state": "unknown",
            "attributes": {"friendly_name": f"{room} {name}", "name": name, "group_name": room, "group_type": "room"}}


STATES = [
    lamp("light.lounge_floor", "Lounge floor", "on", 100, 4000),
    lamp("light.lounge_ceiling", "Lounge ceiling"),
    lamp("light.bed_lamp", "Bed lamp", "on", 40, 2700),
    {"entity_id": "light.living_room", "state": "on",
     "attributes": {"friendly_name": "Living Room", "hue_type": "room",
                    "entity_id": ["light.lounge_floor", "light.lounge_ceiling"]}},
    {"entity_id": "light.bedroom", "state": "on",
     "attributes": {"friendly_name": "Bedroom", "hue_type": "room", "entity_id": ["light.bed_lamp"]}},
    hue_scene("scene.living_room_relax", "Relax", "Living Room"),
    hue_scene("scene.bedroom_relax", "Relax", "Bedroom"),
    hue_scene("scene.living_room_harbour", "Harbour", "Living Room"),
    hue_scene("scene.bedroom_detente", "Détente", "Bedroom"),
    {"entity_id": "todo.shopping_list", "state": "1", "attributes": {"friendly_name": "Shopping list", "supported_features": 15}},
    {"entity_id": "todo.ideas", "state": "0", "attributes": {"friendly_name": "Ideas", "supported_features": 15}},
    {"entity_id": "assist_satellite.kitchen_pe", "state": "idle", "attributes": {"friendly_name": "Kitchen speaker"}},
]
AREAS = {"light.lounge_floor": "Living Room", "light.lounge_ceiling": "Living Room", "light.bed_lamp": "Bedroom",
         "assist_satellite.kitchen_pe": "Bedroom"}
#: What each scene sets, as a Hue Bridge would.
SCENES = {"scene.living_room_relax": {"light.lounge_floor": (50, 2200), "light.lounge_ceiling": (30, 2200)},
          "scene.bedroom_relax": {"light.bed_lamp": (20, 2200)},
          "scene.living_room_harbour": {"light.lounge_floor": (80, 6000), "light.lounge_ceiling": (80, 6000)},
          "scene.bedroom_detente": {"light.bed_lamp": (10, 2000)}}


class HA:
    """Home Assistant's REST API, enough for lights, Hue scenes and to-do lists, keeping the state."""

    def __init__(self):
        self.states = copy.deepcopy(STATES)
        self.lists = {"todo.shopping_list": [{"summary": "Peas", "status": "needs_action", "uid": "1"}], "todo.ideas": []}
        self.calls = []

    def light(self, eid):
        return next(s for s in self.states if s["entity_id"] == eid)

    def __call__(self, method, url, headers, body):
        data = json.loads(body) if body else None
        path = url.split("/api/", 1)[1]
        if path == "states":
            return 200, json.dumps(self.states).encode()
        if path.startswith("services/todo/get_items"):
            eid = data["entity_id"]
            return 200, json.dumps({"service_response": {eid: {"items": self.lists[eid]}}}).encode()
        self.calls.append((path.removeprefix("services/"), data))
        if path == "services/scene/turn_on":
            for l, (pct, k) in SCENES[data["entity_id"]].items():
                s = self.light(l)
                s["state"] = "on"
                s["attributes"].update(brightness=round(pct * 255 / 100), color_mode="color_temp", color_temp_kelvin=k)
        elif path.startswith("services/light/"):
            for eid in data["entity_id"]:
                s = self.light(eid)
                s["state"] = "on" if path.endswith("turn_on") else "off"
                if "brightness_pct" in data:
                    s["attributes"]["brightness"] = round(data["brightness_pct"] * 255 / 100)
                if "color_temp_kelvin" in data:
                    s["attributes"].update(color_mode="color_temp", color_temp_kelvin=data["color_temp_kelvin"])
        elif path == "services/todo/add_item":
            self.lists[data["entity_id"]].append({"summary": data["item"], "status": "needs_action"})
        elif path == "services/todo/remove_item":
            names = data["item"] if isinstance(data["item"], list) else [data["item"]]
            self.lists[data["entity_id"]] = [i for i in self.lists[data["entity_id"]] if i["summary"] not in names]
        elif path == "services/todo/update_item":
            for i in self.lists[data["entity_id"]]:
                if i["summary"] == data["item"]:
                    i["status"] = data.get("status", i["status"])
        return 200, b"[]"

    def level(self, eid):
        a = self.light(eid)["attributes"]
        return self.light(eid)["state"], round(a.get("brightness", 0) * 100 / 255), a.get("color_temp_kelvin")

    def items(self, eid="todo.shopping_list", done=False):
        return [i["summary"] for i in self.lists[eid] if (i["status"] == "completed") == done]


def ws(url, token, types):
    areas = sorted(set(AREAS.values()))
    return [[{"area_id": a.lower().replace(" ", "_"), "name": a} for a in areas],
            [{"entity_id": e, "area_id": a.lower().replace(" ", "_"), "platform": "hue"} for e, a in AREAS.items()], []]


AGENTS = {"household": {"token": "tok-house", "domains": ["light", "scene", "todo"], "exclude": []},
          "sam": {"token": "tok-sam", "domains": ["light", "scene", "todo"], "exclude": [], "person": "sam"}}
HOUSEHOLD = {"name": "household", "role": "household", "owners": ["sam", "alex"],
             "house": {"enabled": True, "domains": ["light", "scene", "todo"]}}
SAM = {"name": "sam", "owners": ["sam"], "house": {"enabled": True, "domains": ["light", "scene", "todo"]}}


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


def house(tmp_path, ha=None):
    ha = ha or HA()
    svc = hs.Service(hs.HomeAssistant("http://192.0.2.10", "ha-token", http=ha, ws=ws), copy.deepcopy(AGENTS),
                     log=lambda m: None, sleep=lambda s: None,
                     personal=hs.PersonalLists(str(tmp_path / "lists")))
    return svc, ha


def fast(tmp_path, clock=None):
    svc, ha = house(tmp_path)
    f = api.FastHome({"HOME": str(tmp_path)}, caller=rpc(svc), words=lambda: [], clock=clock or Clock())
    defs = {"household": HOUSEHOLD, "sam": SAM}
    f.definition = lambda agent: defs[agent]
    return f, svc, ha


def catalogue(tmp_path):
    svc, _ = house(tmp_path)
    return fh.Catalogue.build(svc.fast_index("household"))


# ── the house service: scenes in the index, put-back states, the speaker's room ──────────────

def test_fast_index_has_the_scenes_with_their_rooms_and_the_speakers_room(tmp_path):
    svc, _ = house(tmp_path)
    idx = svc.fast_index("household", "assist_satellite.kitchen_pe")
    assert {(s["name"], s["room"]) for s in idx["scenes"]} == {("Relax", "Living Room"), ("Relax", "Bedroom"),
                                                              ("Harbour", "Living Room"), ("Détente", "Bedroom")}
    assert idx["speaker_room"] == "Bedroom"
    assert "speaker_room" not in svc.fast_index("household", "light.not_a_speaker")
    out = svc.activate_scene("household", "scene.bedroom_relax", quick=True)
    assert out["before"] == [{"id": "light.bed_lamp", "state": "on", "brightness": 40, "kelvin": 2700}]
    assert "before" not in svc.activate_scene("household", "Relax", "Bedroom")    # the agents' own call: as before


# ── the scene words ──────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, scenes, room", [
    ("turn on Harbour", ["scene.living_room_harbour"], ""),
    ("Turn on the harbour scene please", ["scene.living_room_harbour"], ""),
    ("activate the Harbour scene", ["scene.living_room_harbour"], ""),
    ("set the living room to Relax", ["scene.living_room_relax"], "living room"),
    ("put the bedroom lights to relax", ["scene.bedroom_relax"], "bedroom"),
    ("Relax in the bedroom", ["scene.bedroom_relax"], "bedroom"),
    ("harbour in the living room", ["scene.living_room_harbour"], "living room"),
    ("turn on living room relax", ["scene.living_room_relax"], ""),
    ("turn on relax", ["scene.living_room_relax", "scene.bedroom_relax"], ""),
    ("relax scene", ["scene.living_room_relax", "scene.bedroom_relax"], ""),
    ("turn on harbor", ["scene.living_room_harbour"], ""),                       # a light typo in a long word
    ("mets la scène Détente", ["scene.bedroom_detente"], ""),
    ("active la scène détente dans la chambre", [], None),                       # "chambre" is not a room here
    ("mets la chambre en détente", [], None),
    ("mets le bedroom en détente", ["scene.bedroom_detente"], "bedroom"),
    ("lance l'ambiance Relax dans le bedroom", ["scene.bedroom_relax"], "bedroom"),
])
def test_the_scene_words(tmp_path, text, scenes, room):
    m = fh.match_scene(text, catalogue(tmp_path))
    if not scenes:
        assert m is None
        return
    assert m is not None and sorted(s.id for s in m.scenes) == sorted(scenes) and m.room == room


@pytest.mark.parametrize("text", [
    "turn on the TV", "set a timer for ten minutes", "turn on the living room", "relax", "what's in the bedroom",
    "set an alarm for seven", "harbour in the garden", "turn on relax and set a timer", "play relax",
    "add a dentist appointment to my calendar", "what's on tonight", "mets de la musique",
])
def test_not_a_scene(tmp_path, text):
    assert fh.match_scene(text, catalogue(tmp_path)) is None


def test_which_room_and_its_answers(tmp_path):
    cat = catalogue(tmp_path)
    both = fh.match_scene("turn on relax", cat).scenes
    assert fh.which_room(both) == "Which room: bedroom or living room?"
    assert fh.which_room(both, "fr") == "Quelle pièce : bedroom ou living room ?"
    assert [s.room for s in fh.pick_room("the bedroom", both)] == ["Bedroom"]
    assert [s.room for s in fh.pick_room("living room please", both)] == ["Living Room"]
    assert [s.room for s in fh.pick_room("in the living", both)] == ["Living Room"]
    assert len(fh.pick_room("both", both)) == 2 and fh.pick_room("never mind", both) == []
    assert fh.pick_room("what's the weather", both) is None


# ── running scenes ───────────────────────────────────────────────────────────────────────────

def test_a_scene_is_done_at_once_and_undo_puts_back_each_light_as_it_was(tmp_path):
    f, _, ha = fast(tmp_path)
    out = f.attempt("household", "turn on Harbour", "speaker:pe1")
    assert out.handled and out.reply == "Done: Harbour in the living room." and out.intent == "scene" and not out.ask
    assert ha.calls == [("scene/turn_on", {"entity_id": "scene.living_room_harbour"})]
    assert ha.level("light.lounge_floor") == ("on", 80, 6000)
    back = f.attempt("household", "put it back", "speaker:pe1")
    assert back.handled and back.reply == "Put back: living room lights as they were."
    assert ha.level("light.lounge_floor") == ("on", 100, 4000) and ha.level("light.lounge_ceiling")[0] == "off"
    assert f.counts == {("scene", "speaker"): 1, ("scene_undo", "speaker"): 1}
    text = f.render_counts()
    assert 'logos_quick_commands_total{kind="scene",where="speaker"} 1' in text and "Harbour" not in text


def test_the_same_scene_in_two_rooms_asks_which_and_the_answer_is_done(tmp_path):
    f, _, ha = fast(tmp_path)
    q = f.attempt("household", "turn on relax", "speaker:pe1")
    assert q.handled and q.ask and q.reply == "Which room: bedroom or living room?" and ha.calls == []
    done = f.attempt("household", "the bedroom", "speaker:pe1")
    assert done.handled and done.reply == "Done: Relax in the bedroom." and done.asked == "turn on relax"
    assert ha.calls == [("scene/turn_on", {"entity_id": "scene.bedroom_relax"})]
    # A room said in the sentence: no question. Something else after the question: dropped, the agent answers.
    assert f.attempt("household", "set the living room to relax", "chat:household:!r").reply == "Done: Relax in the living room."
    assert f.attempt("household", "relax scene", "speaker:pe1").ask
    assert not f.attempt("household", "what's the weather like", "speaker:pe1").handled
    assert not f.attempt("household", "the bedroom", "speaker:pe1").handled
    # "Never mind" to the question.
    f.attempt("household", "relax scene", "speaker:pe1")
    assert f.attempt("household", "never mind", "speaker:pe1").reply == "Okay, I left it."


def test_the_speakers_own_room_decides_when_the_house_knows_it(tmp_path, monkeypatch):
    f, _, ha = fast(tmp_path)
    monkeypatch.setattr(f, "_speaker_room", lambda agent, context, cat: "Bedroom" if context.startswith("speaker:") else "")
    assert f.attempt("household", "turn on relax", "speaker:pe1").reply == "Done: Relax in the bedroom."
    assert f.attempt("household", "turn on relax", "chat:household:!r").ask          # the chat is in no room


def test_a_correction_after_a_scene_does_it_in_the_room_meant(tmp_path):
    f, _, ha = fast(tmp_path)
    f.attempt("household", "set the living room to relax", "speaker:pe1")
    out = f.attempt("household", "no, the bedroom", "speaker:pe1")
    assert out.handled and out.reply == "Put back: living room lights as they were. Done: Relax in the bedroom."
    assert ha.level("light.lounge_floor") == ("on", 100, 4000) and ha.level("light.bed_lamp") == ("on", 20, 2200)


def test_ordinary_speech_never_asks_the_house_once_the_scene_names_are_known(tmp_path):
    f, svc, _ = fast(tmp_path)
    asked = []
    call = f.call
    f.call = lambda agent, tool, args: (asked.append(tool), call(agent, tool, args))[1]
    f.attempt("household", "turn on harbour", "chat:household:!r")
    asked.clear()
    for words in ("tell me a joke", "what's in the fridge", "how was your day"):
        assert not f.attempt("household", words, "chat:household:!r").handled
    assert asked == []


def test_a_scene_command_made_in_settings_replays_and_shows_like_the_others(tmp_path):
    f, _, ha = fast(tmp_path)
    cat = f.catalogue("household")
    lib = f.library("household")
    with pytest.raises(fh.PhraseProblem, match="already means the Harbour scene"):
        lib.create(fh.scene_entry("scene.living_room_harbour", cat), ["turn on harbour"], cat)
    cid = lib.create(fh.scene_entry("scene.bedroom_detente", cat), ["bedtime", "time for bed"], cat)
    c = next(c for c in lib.commands() if c["id"] == cid)
    assert (c["what"], c["how"], c["action"], c["scene"]) == ("Détente in the bedroom", "scene", "scene", "scene.bedroom_detente")
    out = f.attempt("household", "bedtime", "speaker:pe1")
    assert out.handled and out.reply == "Done: Détente in the bedroom."
    assert ha.calls[-1] == ("scene/turn_on", {"entity_id": "scene.bedroom_detente"})
    assert f.library("household").commands()[0]["uses"] == 1
    with pytest.raises(ValueError):
        fh.scene_entry("scene.nowhere", cat)


# ── the list words ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, action, items, name, listword, lang", [
    ("add milk to the shopping list", "add", ["Milk"], "shopping", True, "en"),
    ("Add milk to the shopping list, please.", "add", ["Milk"], "shopping", True, "en"),
    ("put bin bags on the list", "add", ["Bin bags"], "", True, "en"),
    ("add eggs and butter to shopping", "add", ["Eggs", "Butter"], "shopping", False, "en"),
    ("add eggs, butter and some flour to the list", "add", ["Eggs", "Butter", "Flour"], "", True, "en"),
    ("add a lemon to the list", "add", ["Lemon"], "", True, "en"),
    ("remove eggs from the shopping list", "remove", ["Eggs"], "shopping", True, "en"),
    ("take the eggs off the list", "remove", ["Eggs"], "", True, "en"),
    ("cross eggs off the list", "tick", ["Eggs"], "", True, "en"),
    ("what's on the shopping list?", "read", [], "shopping", True, "en"),
    ("what's on the list", "read", [], "", True, "en"),
    ("read me the ideas list", "read", [], "ideas", True, "en"),
    ("add bread to my games list", "add", ["Bread"], "games", True, "en"),
    ("ajoute du lait à la liste de courses", "add", ["Lait"], "courses", True, "fr"),
    ("mets du pain sur la liste", "add", ["Pain"], "", True, "fr"),
    ("enlève les œufs de la liste de courses", "remove", ["Œufs"], "courses", True, "fr"),
    ("retire le pain de mie de la liste", "remove", ["Pain de mie"], "", True, "fr"),
    ("qu'est-ce qu'il y a sur la liste ?", "read", [], "", True, "fr"),
    ("qu'est-ce qu'il y a sur la liste de courses", "read", [], "courses", True, "fr"),
])
def test_the_list_words(text, action, items, name, listword, lang):
    a = ql.parse(text)
    assert a is not None and (a.action, a.items, a.name, a.listword, a.lang) == (action, items, name, listword, lang)


@pytest.mark.parametrize("text", [
    "add a dentist appointment to my calendar", "what's on tonight", "turn on the TV", "put the kettle on",
    "put the lights on in the kitchen", "add a reminder to the list", "read me the news", "what's on TV",
    "add ten minutes to the timer", "mets la scène Détente", "ajoute un rendez-vous à mon agenda",
    "qu'est-ce qu'il y a ce soir", "add milk",
    "add one two three four five six seven eight nine to the list",
])
def test_not_a_list_request(text):
    assert ql.parse(text) is None


def test_what_is_said_back():
    assert ql.said_added(["Milk"], [], "Shopping list", "en") == "Added milk to the shopping list."
    assert ql.said_added(["Eggs", "Butter"], ["Peas"], "Shopping list", "en") == \
        "Added eggs and butter to the shopping list. Peas was already on it."
    assert ql.said_added(["Lait"], [], "Liste de courses", "fr") == "Ajouté à la liste de courses : lait."
    assert ql.said_removed(["Eggs"], ["Jam"], "Shopping list", "en") == \
        "Removed eggs from the shopping list. Jam isn't on the shopping list."
    many = [f"Thing {i}" for i in range(11)]
    assert ql.said_read(many, "Shopping list", "en") == ("11 things on the shopping list: thing 0, thing 1, thing 2, "
                                                        "thing 3, thing 4, thing 5, thing 6, thing 7, and 3 more.")
    assert ql.said_read([], "Ideas", "en") == "The ideas list is empty."
    assert ql.said_read(["Lait", "Pain"], "Shopping list", "fr") == "Sur la liste « Shopping list » : lait et pain."


# ── running lists ────────────────────────────────────────────────────────────────────────────

def test_add_read_and_remove_on_the_household_shopping_list(tmp_path):
    f, _, ha = fast(tmp_path)
    out = f.lists.attempt("household", "add milk to the shopping list", "speaker:pe1")
    assert out.handled and out.reply == "Added milk to the shopping list." and out.intent == "list_add"
    assert ha.items() == ["Peas", "Milk"]
    assert f.lists.attempt("household", "put bin bags on the list", "speaker:pe1").reply == "Added bin bags to the shopping list."
    assert f.lists.attempt("household", "what's on the list?", "speaker:pe1").reply == \
        "On the shopping list: peas, milk and bin bags."
    assert f.lists.attempt("household", "remove peas and jam from the shopping list", "speaker:pe1").reply == \
        "Removed peas from the shopping list. Jam isn't on the shopping list."
    assert f.lists.attempt("household", "cross milk off the list", "chat:household:!r").intent == "list_tick"
    assert ha.items() == ["Bin bags"] and ha.items(done=True) == ["Milk"]
    fr = f.lists.attempt("household", "ajoute du lait à la liste de courses", "speaker:pe1", lang="fr")
    assert fr.reply == "Ajouté à la liste « Shopping list » : lait."
    assert f.counts[("list_add", "speaker")] == 3 and f.counts[("list_read", "speaker")] == 1
    assert not f.lists.attempt("household", "add a dentist appointment to my calendar", "speaker:pe1").handled
    assert not f.lists.attempt("household", "add a coat to the hall", "speaker:pe1").handled
    assert not f.lists.attempt("household", "put the bedroom on relax", "speaker:pe1").handled     # no such list


def test_undo_takes_an_added_item_off_again(tmp_path):
    f, _, ha = fast(tmp_path)
    f.lists.attempt("household", "add eggs and butter to shopping", "speaker:pe1")
    out = f.attempt("household", "undo", "speaker:pe1")
    assert out.handled and out.reply == "Put back: eggs and butter off the shopping list."
    assert ha.items() == ["Peas"]


def test_with_no_shopping_list_and_several_lists_it_asks_which(tmp_path):
    f, _, ha = fast(tmp_path)
    ha.states = [s for s in ha.states if s["entity_id"] != "todo.shopping_list"]
    ha.states.append({"entity_id": "todo.chores", "state": "0", "attributes": {"friendly_name": "Chores"}})
    ha.lists["todo.chores"] = []
    q = f.lists.attempt("household", "put bin bags on the list", "speaker:pe1")
    assert q.handled and q.ask and q.reply == "Which list: chores or ideas?"
    done = f.lists.attempt("household", "the chores one", "speaker:pe1")
    assert done.reply == "Added bin bags to the chores list." and done.asked == "put bin bags on the list"
    assert ha.items("todo.chores") == ["Bin bags"]
    assert f.lists.attempt("household", "add milk to the shopping list", "speaker:pe1").reply == \
        "There's no household list called shopping. I only use personal lists when I know who's speaking."


def test_personal_lists_only_when_the_voice_is_sure_and_never_a_household_list_instead(tmp_path):
    f, svc, ha = fast(tmp_path)
    svc.create_list("sam", "Games")
    unsure = f.lists.attempt("sam", "add chess to my games list", "speaker:pe1", who="")
    assert unsure.handled and unsure.reply == ("There's no household list called games. "
                                               "I only use personal lists when I know who's speaking.")
    assert svc.list_items("sam", "Games")["lists"][0]["open"] == [] and ha.items() == ["Peas"]
    sure = f.lists.attempt("sam", "add chess to my games list", "speaker:pe1", who="sam")
    assert sure.reply == "Added chess to the games list." and not sure.private
    assert svc.list_items("sam", "Games")["lists"][0]["open"] == ["Chess"]
    # Someone else recognised: the household's lists only; read out at a household agent: not posted in its chat.
    assert f.lists.attempt("sam", "what's on my games list", "speaker:pe1", who="alex").reply.startswith("There's no household list")
    read = f.lists.attempt("sam", "what's on my games list", "speaker:pe1", who="sam")
    assert read.reply == "On the games list: chess."


def test_my_list_with_no_personal_list_is_never_the_household_one(tmp_path):
    # 7 Dec review: "my list" fell back to the household's shopping list.
    f, svc, ha = fast(tmp_path)
    unsure = f.lists.attempt("sam", "put plasters on my list", "speaker:pe1", who="")
    assert unsure.handled and unsure.reply == "I only use personal lists when I know who's speaking."
    assert f.lists.attempt("sam", "add milk to my shopping list", "speaker:pe1", who="").reply == \
        "I only use personal lists when I know who's speaking."
    sure = f.lists.attempt("sam", "put plasters on my list", "speaker:pe1", who="sam")
    assert sure.handled and sure.reply == "There's no personal list yet."
    assert ha.items() == ["Peas"]
    svc.create_list("sam", "Games")
    assert f.lists.attempt("sam", "put plasters on my list", "speaker:pe1", who="sam").reply == \
        "Added plasters to the games list."
    assert ha.items() == ["Peas"]


def test_a_personal_list_read_at_a_shared_agent_is_not_posted_in_its_chat(tmp_path):
    f, svc, ha = fast(tmp_path)
    svc.create_list("sam", "Games")
    f.lists._own_agent = lambda definition, agent, who: "sam" if who == "sam" else ""
    read = f.lists.attempt("household", "what's on my games list", "speaker:pe1", who="sam")
    assert read.handled and read.private


# ── at the speaker ───────────────────────────────────────────────────────────────────────────

@pytest.fixture
def speaker_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    return tmp_path


def test_at_the_speaker_which_room_listens_for_the_answer_and_lists_are_posted(speaker_home, tmp_path):
    f, _, ha = fast(tmp_path)
    links = FakeLinks(down=True)
    links.runtime = SimpleNamespace(load=lambda name: HOUSEHOLD, runner=SimpleNamespace(http=None))
    q, done, added = _speak(links, f, "Turn on relax.", "The bedroom.", "Add milk to the shopping list.")
    assert tts.unmark(q["speech"])[0] == "Which room: bedroom or living room?" and q["continue"] is True
    assert tts.unmark(done["speech"])[0] == "Done: Relax in the bedroom." and done["continue"] is False
    assert tts.unmark(added["speech"])[0] == "Added milk to the shopping list." and added["continue"] is False
    assert links._client.started == []
    assert [(p["heard"], p["answer"]) for p in f.posts["household"]] == [
        ("Turn on relax.", "Done: Relax in the bedroom."), ("Add milk to the shopping list.", "Added milk to the shopping list.")]


# ── the offer to remember, for a scene and a list ────────────────────────────────────────────

def test_an_agents_one_scene_call_is_offered_and_a_yes_saves_it(tmp_path):
    f, _, ha = fast(tmp_path)
    q = f.offer("household", "bedtime mood", {"tool": "activate_scene", "scene": "Relax", "room": "Bedroom"}, "chat:household:!r")
    assert q == "Want me to remember “bedtime mood” to set Relax in the bedroom?"
    assert f.attempt("household", "yes", "chat:household:!r").intent == "remembered"
    out = f.attempt("household", "bedtime mood", "speaker:pe1")
    assert out.handled and out.reply == "Done: Relax in the bedroom."
    # Words the scene grammar has already, or a scene it cannot tell: not offered.
    assert f.offer("household", "turn on harbour", {"tool": "activate_scene", "scene": "Harbour"}, "chat:household:!r") == ""
    assert f.offer("household", "chill out", {"tool": "activate_scene", "scene": "Relax"}, "chat:household:!r") == ""


def test_an_agents_one_list_add_is_offered_for_its_fixed_item(tmp_path):
    f, _, ha = fast(tmp_path)
    q = f.offer("household", "we're out of milk", {"tool": "add_items", "list": "shopping", "items": ["Milk"]},
                "session:s1", lang="en")
    assert q == "Want me to remember “we're out of milk” to add milk to the shopping list?"
    assert f.attempt("household", "yes please", "speaker:pe1", offer_context="session:s1").intent == "remembered"
    c = f.library("household").commands()[0]
    assert (c["what"], c["how"], c["list"], c["items"]) == ("milk on the shopping list", "list", "Shopping list", ["Milk"])
    out = f.attempt("household", "We're out of milk.", "speaker:pe1")
    assert out.handled and out.reply == "Added milk to the shopping list." and ha.items() == ["Peas", "Milk"]
    # The built-in words (any item), a personal list, an item with details: never offered.
    assert f.offer("household", "add eggs to the list", {"tool": "add_items", "list": "shopping", "items": ["Eggs"]}, "c") == ""
    assert f.offer("household", "we need chess", {"tool": "add_items", "list": "games", "items": ["Chess"], "shared": False}, "c") == ""
    assert f.offer("household", "need eggs", {"tool": "add_items", "list": "shopping",
                                              "items": [{"item": "Eggs", "details": "free range"}]}, "c") == ""


def test_the_plugin_sends_one_scene_or_list_call_with_its_tool(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "logos_fast_home_plugin_t", Path(__file__).resolve().parents[2] / "infra/agent-plugins/logos-fast-home/__init__.py")
    plug = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plug)
    sent = []
    monkeypatch.setattr(plug, "_post", lambda body, **kw: (sent.append(body), {"question": "Want me to remember it?"})[1])
    plug.before_model(user_message="we're out of milk", turn_id="t1", session_id="s1")
    plug.tool_done(tool_name="mcp_house_list_items", args={}, result="{}", turn_id="t1")
    plug.tool_done(tool_name="mcp_house_add_items", args={"list": "shopping", "items": ["Milk"]}, result="{}", turn_id="t1")
    assert plug.reply_out(response_text="Added.", turn_id="t1").endswith("Want me to remember it?")
    assert sent[0]["call"] == {"list": "shopping", "items": ["Milk"], "tool": "add_items"}
    plug.before_model(user_message="cosy", turn_id="t2", session_id="s1")
    plug.tool_done(tool_name="mcp_house_activate_scene", args={"scene": "Relax"}, result="{}", turn_id="t2")
    plug.tool_done(tool_name="mcp_house_set_lights", args={"targets": ["x"], "on": True}, result="{}", turn_id="t2")
    assert plug.reply_out(response_text="Done.", turn_id="t2") is None          # two calls: not offered
