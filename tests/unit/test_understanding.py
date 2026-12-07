"""Understanding more wordings (7 Dec, speaker tests group Understanding): names by how they sound
(``names_by_sound``, gateway/fast_home.py sound_key), whole requests by meaning (``meaning_match``,
gateway/meaning.py) and wordings learnt when a request is said again (``learn_from_retries``,
gateway/fast_home_api.py FastHome.learn_from_retry), each with its switch on and off; what is said back, Just done with
Undo, the request records' reasons, and the learner's fixes (no wake word, no fixed level for "turn up").
Every name, room and entity id here is a generic placeholder.
"""
import asyncio
import copy
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import fast_home as fh
from gateway import fast_home_api as api
from gateway import meaning as mn
from gateway import request_record as rqr
from gateway import speaker_tests as st
from gateway import tts
from gateway import voice_converse as vc
from tests.unit.test_fast_home import FakeLinks, HOUSEHOLD, Clock

# ── a small made-up house, through a stand-in for the house service ─────────────────────────────

LIGHTS = {"light.kitchen_ceiling": ("Kitchen ceiling", "Kitchen"), "light.balcony": ("Balcony light", "Balcony"),
          "light.lounge_floor": ("Lounge floor lamp", "Lounge"), "light.lounge_ceiling": ("Lounge ceiling", "Lounge"),
          "light.read": ("Read", "Lounge"), "light.living": ("Living room ceiling", "Living Room")}
ROOMS = {"area.kitchen": ("Kitchen", ["light.kitchen_ceiling"]), "area.balcony": ("Balcony", ["light.balcony"]),
         "area.lounge": ("Lounge", ["light.lounge_floor", "light.lounge_ceiling", "light.read"]),
         "area.living_room": ("Living Room", ["light.living"])}
SCENES = [{"id": "scene.soho", "name": "Soho", "room": "Living Room"},
          {"id": "scene.relax", "name": "Relax", "room": "Lounge"}]


class House:
    """fast_index, set_lights, set_switches, activate_scene: the house service's answers, remembering each state."""

    def __init__(self):
        self.state = {eid: {"state": "off"} for eid in LIGHTS}
        self.state["switch.coffee"] = {"state": "off"}
        self.calls = []

    def index(self):
        lights = [{"id": eid, "name": n, "room": r, **copy.deepcopy(self.state[eid])} for eid, (n, r) in LIGHTS.items()]
        return {"lights": lights, "rooms": [{"id": i, "name": n, "lights": ls} for i, (n, ls) in ROOMS.items()],
                "scenes": SCENES, "switches": [{"id": "switch.coffee", "name": "Coffee machine", **self.state["switch.coffee"]}]}

    def _ids(self, targets):
        return [l for t in targets for l in (ROOMS[t][1] if t in ROOMS else [t])]

    def __call__(self, agent, tool, args):
        self.calls.append((tool, copy.deepcopy(dict(args))))
        if tool == "fast_index":
            return self.index()
        if tool in ("set_lights", "set_switches"):
            ids = self._ids(args["targets"])
            before = [{"id": i, **copy.deepcopy(self.state[i])} for i in ids]
            for i in ids:
                self.state[i] = {"state": "on", **({"brightness": args["brightness"]} if args.get("brightness") else {})} \
                    if args["on"] else {"state": "off"}
            return {"done": "on" if args["on"] else "off", "ids": ids, "before": before}
        if tool == "activate_scene":
            ids = ["light.living"] if args["scene"] == "scene.soho" else ROOMS["area.lounge"][1]
            before = [{"id": i, **copy.deepcopy(self.state[i])} for i in ids]
            for i in ids:
                self.state[i] = {"state": "on", "brightness": 40}
            return {"before": before}
        raise api.HouseRefused("no such tool")

    def done(self, tool):
        return [a for t, a in self.calls if t == tool]


def fast(tmp_path, house=None):
    house = house or House()
    f = api.FastHome({"HOME": str(tmp_path)}, caller=house, words=lambda: [], clock=Clock())
    f.definition = lambda agent: {**HOUSEHOLD, "speaker_name": "Finn"}
    return f, house


def catalogue():
    return fh.Catalogue.build(House().index())


@pytest.fixture
def switches(tmp_path, monkeypatch):
    monkeypatch.setenv("LOGOS_SPEAKER_TESTS", str(tmp_path / "speaker-tests.json"))
    return lambda sid, value: st.save(sid, value)


def test_the_three_switches_are_in_understanding_and_on_by_default():
    for sid in ("learn_from_retries", "names_by_sound", "meaning_match"):
        s = st.BY_ID[sid]
        assert s.group == "understanding" and s.default is True and s.kind == "switch" and s.where == ("logos",)
        assert st.on(sid) and sid in st.IDS


# ── names by sound ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("a, b", [("Sovo", "Soho"), ("so ho", "Soho"), ("balkony", "Balcony"), ("balkany", "balcony"),
                                  ("kitchin", "Kitchen"), ("reads", "Read"), ("reed", "read"), ("lunge", "lounge"),
                                  ("kofi machine", "coffee machine")])
def test_the_sound_key_hears_these_as_the_same(a, b):
    assert fh.sound_key(a) == fh.sound_key(b), (a, b)


@pytest.mark.parametrize("a, b", [("server", "Soho"), ("hall", "wall"), ("kitchen", "chicken"), ("balcony", "bakery"),
                                  ("read", "red light"), ("lounge", "living")])
def test_the_sound_key_tells_these_apart(a, b):
    assert fh.sound_key(a) != fh.sound_key(b), (a, b)


@pytest.mark.parametrize("text, entities, scene", [
    ("turn on sovo", None, "Soho"),
    ("turn on so ho", None, "Soho"),
    ("turn off the balkany", ["area.balcony"], None),
    ("turn on reed", ["light.read"], None),
    ("switch the kofi machine on", ["switch.coffee"], None),
])
def test_a_name_heard_by_its_sound(text, entities, scene, switches):
    cat = catalogue()
    m = fh.match(text, cat)
    if scene:
        sm = fh.match_scene(text, cat)
        assert m is None and sm is not None and [s.name for s in sm.scenes] == [scene] and sm.how == "sounds_like"
    else:
        assert m is not None and m.entities == entities and m.how == "sounds_like", text
    switches("names_by_sound", False)
    assert fh.match(text, catalogue()) is None and fh.match_scene(text, catalogue()) is None, text


@pytest.mark.parametrize("text", ["turn on the server", "turn off be", "turn off the", "turn on hal", "turn off ben",
                                  "turn on the attic", "turn on sofa"])
def test_never_a_short_word_nor_one_that_sounds_like_nothing_here(text):
    cat = catalogue()
    assert fh.match(text, cat) is None and fh.match_scene(text, cat) is None, text


def test_never_when_two_names_sound_the_same():
    cat = fh.Catalogue.build({"lights": [{"id": "light.hall", "name": "Hall"}, {"id": "light.haul", "name": "Haul"},
                                         {"id": "light.wall", "name": "Wall"}]})
    assert fh.sound_key("Hall") == fh.sound_key("Haul") == fh.sound_key("hawl")
    assert fh.match("turn on hawl", cat) is None                     # Hall or Haul: never a guess
    assert fh.match("turn on the wall", cat).entities == ["light.wall"] and fh.match("turn on the wall", cat).how == ""
    assert fh.match("turn on the hall", cat).entities == ["light.hall"]


def test_by_sound_at_the_speaker_says_what_it_did_and_is_recorded_so(tmp_path):
    f, house = fast(tmp_path)
    out = f.attempt("household", "Turn on Sovo.", "speaker:pe1")
    assert out.handled and out.reply == "Done: Soho in the living room." and out.how == "sounds_like"
    assert house.done("activate_scene") == [{"scene": "scene.soho", "quick": True}]
    out = f.attempt("household", "turn off the balkany", "speaker:pe1")
    assert out.handled and out.reply == "Done: balcony light off." and out.how == "sounds_like"
    recent = f.listing(f.household(f.definition("household")))["recent"]
    assert recent[0]["does"] == "balcony light off" and recent[0]["can_undo"]
    assert recent[1]["does"] == "Soho in the living room (scene)" and recent[1]["can_undo"]


# ── by meaning ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, action, entities, level", [
    ("make the kitchen as bright as it goes", "brightness", ["area.kitchen"], 100),
    ("can I have the balcony light", "on", ["area.balcony"], None),
    ("I want the lounge off", "off", ["area.lounge"], None),
    ("give me the balcony at forty percent", "brightness", ["area.balcony"], 40),
    ("lights in the kitchen up all the way up please", "brightness", ["area.kitchen"], 100),
    ("I'd like the coffee machine on", "on", ["switch.coffee"], None),
])
def test_requests_the_grammar_misses_are_understood_by_meaning(text, action, entities, level):
    cat = catalogue()
    assert fh.match(text, cat) is None and fh.match_scene(text, cat) is None, text
    got = mn.match(text, cat, mn.build(cat))
    assert got is not None and got.match is not None, text
    assert got.match.action == action and got.match.entities == entities and got.match.brightness == level
    assert got.match.how == "meaning" and got.scorer == "words"


def test_these_were_already_quick_commands_and_meaning_agrees():
    cat = catalogue()
    for text, action, entities in (("lights in the kitchen on please", "on", ["area.kitchen"]),
                                   ("kill the lights in the lounge", "off", ["area.lounge"])):
        assert fh.match(text, cat).entities == entities
        got = mn.match(text, cat, mn.build(cat))
        assert got.match.action == action and got.match.entities == entities


def test_a_scene_by_meaning():
    cat = catalogue()
    got = mn.match("put Soho on in the living room", cat, mn.build(cat))
    assert got is not None and [s.id for s in got.scenes] == ["scene.soho"] and got.match is None


@pytest.mark.parametrize("text", [
    "don't turn on the kitchen", "do not put the balcony on", "is the kitchen on?", "the kitchen was too bright yesterday",
    "what is Soho", "turn on the kitchen and the balcony in ten minutes", "make the kitchen cosy", "I love the kitchen",
    "the balcony", "leave the balcony light on", "turn the kitchen on and off", "kitchen off at full brightness",
    "could the kitchen be on", "why is the lounge off", "turn on the front door", "the lounge is too dark, I think",
    "turn on the server", "make the kitchen brighter", "never turn off the lounge",
])
def test_never_by_meaning(text):
    cat = catalogue()
    assert mn.match(text, cat, mn.build(cat)) is None, text


def test_close_is_not_enough_without_a_margin():
    """Two named things nearly as close: the agent answers."""
    cat = catalogue()
    bank = mn.build(cat)

    class Even:
        name, threshold, margin = "even", 0.5, 0.1

        def scores(self, heard, words, bank, entries):
            return [0.9 for _ in entries]
    assert mn.match("put Soho on in the living room", cat, bank, Even()) is None
    assert mn.match("can I have the balcony light", cat, bank, Even()) is not None      # one named: no second


def test_by_meaning_at_the_speaker_says_it_and_can_be_undone(tmp_path):
    f, house = fast(tmp_path)
    out = f.attempt("household", "Make the kitchen as bright as it goes.", "speaker:pe1")
    assert out.handled and out.reply == "Done: kitchen light at 100%." and out.how == "meaning"
    assert house.done("set_lights")[-1] == {"targets": ["area.kitchen"], "on": True, "quick": True, "brightness": 100}
    out = f.attempt("household", "put Soho on in the living room", "speaker:pe1")
    assert out.handled and out.reply == "Done: Soho in the living room." and out.how == "meaning"
    hid = f.household(f.definition("household"))
    recent = f.listing(hid)["recent"]
    assert [r["does"] for r in recent[:2]] == ["Soho in the living room (scene)", "kitchen light at 100%"]
    assert all(r["can_undo"] for r in recent[:2])
    back = f.undo_by_id(hid, recent[1]["id"])
    assert back.handled and house.state["light.kitchen_ceiling"] == {"state": "off"}


def test_by_meaning_undone_twice_goes_to_the_agent(tmp_path):
    f, house = fast(tmp_path)
    for _ in range(2):
        assert f.attempt("household", "can I have the balcony light", "speaker:pe1").handled
        assert f.attempt("household", "undo", "speaker:pe1").reply.startswith("Put back")
    assert not f.attempt("household", "can I have the balcony light", "speaker:pe1").handled


@pytest.mark.parametrize("text", ["don't turn on the kitchen", "the kitchen was too bright yesterday", "what is Soho"])
def test_never_at_the_speaker_either(tmp_path, text):
    f, house = fast(tmp_path)
    assert not f.attempt("household", text, "speaker:pe1").handled
    assert not house.done("set_lights") and not house.done("activate_scene")


def test_meaning_off_leaves_it_to_the_agent(tmp_path, switches):
    switches("meaning_match", False)
    f, house = fast(tmp_path)
    for text in ("make the kitchen as bright as it goes", "can I have the balcony light", "put Soho on in the living room"):
        assert not f.attempt("household", text, "speaker:pe1").handled, text
    assert not house.done("set_lights") and not house.done("activate_scene")


def test_a_learnt_wording_is_in_the_bank(tmp_path):
    f, house = fast(tmp_path)
    lib = f.library(f.household(f.definition("household")))
    cat = f.catalogue("household")
    lib.learn("reading time", {**fh.entry_from_call({"targets": ["Read"], "on": True, "brightness": 60}, cat),
                               "agent": "household"})
    bank = mn.build(cat, lib.commands())
    got = mn.match("reading time on please", cat, bank)
    assert got is not None and got.learned is not None and got.learned["entities"] == ["light.read"]
    assert mn.match("reading time off", cat, bank) is None              # "off": never the learnt "on"
    out = f.attempt("household", "reading time on please", "speaker:pe1")
    assert out.handled and out.how == "meaning" and house.state["light.read"] == {"state": "on", "brightness": 60}


class FakeEmbedder:
    """Vectors from the words: what an embedder would say for these sentences, roughly."""

    def __init__(self, fail=False):
        self.fail, self.asked = fail, []

    def __call__(self, base, texts, timeout):
        self.asked.append((len(texts), timeout))
        if self.fail:
            raise OSError("refused")
        vocab = ["kitchen", "balcony", "lounge", "living", "soho", "relax", "coffee", "read", "ceiling", "floor", "on",
                 "off", "full", "bright"]
        return [[1.0 if w in t.lower() else 0.0 for w in vocab] + [0.5] for t in texts]


def test_the_embedder_scores_when_it_is_there_and_words_when_not():
    cat = catalogue()
    bank = mn.build(cat)
    emb = FakeEmbedder()
    scorer = mn.EmbedScorer(lambda: "http://192.0.2.1:8108/v1", post=emb, background=False)
    scorer.threshold = 0.7
    got = mn.match("make the kitchen as bright as it goes", cat, bank, scorer)
    assert got.scorer == "embedder" and got.match.entities == ["area.kitchen"] and got.match.brightness == 100
    assert emb.asked[0][0] == len({e.text for e in bank.entries}) and emb.asked[-1] == (1, mn.EmbedScorer.QUERY_TIMEOUT_S)
    n = len(emb.asked)
    assert mn.match("can I have the balcony light", cat, bank, scorer).scorer == "embedder" and len(emb.asked) == n + 1  # bank kept
    down = mn.EmbedScorer(lambda: "http://192.0.2.1:8108/v1", post=FakeEmbedder(fail=True), background=False)
    got = mn.match("make the kitchen as bright as it goes", cat, bank, down)
    assert got.scorer == "words" and got.match.brightness == 100               # not there: the words decide
    assert mn.match("make the kitchen as bright as it goes", cat, mn.build(cat), mn.EmbedScorer(lambda: "")).scorer == "words"


def test_the_bank_is_made_in_the_background_and_rebuilt_when_the_house_changes():
    cat = catalogue()
    emb = FakeEmbedder()
    scorer = mn.EmbedScorer(lambda: "http://192.0.2.1:8108/v1", post=emb, background=True)
    bank = mn.build(cat)
    assert mn.match("can I have the balcony light", cat, bank, scorer).scorer == "words"    # not warm yet
    for _ in range(100):
        if scorer.warm(bank):
            break
        import time
        time.sleep(0.01)
    assert mn.match("can I have the balcony light", cat, bank, scorer).scorer == "embedder"
    other = fh.Catalogue.build({**House().index(), "scenes": []})
    assert mn.build(other).sig != bank.sig


# ── learning from a retry ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("failed, done, action, names, ok", [
    ("Tunnel balcony", "turn on balcony", "on", ["Balcony"], True),
    ("Turn off balk", "turn off balcony", "off", ["Balcony"], True),
    ("It's not a one minute timer", "start a one minute timer", "on", ["Balcony"], False),   # "not"; and a timer
    ("Turn of the balcony", "turn on balcony", "on", ["Balcony"], False),     # "of" may have been "off": never on
    ("turn on the balcony", "turn off balcony", "off", ["Balcony"], False),   # the other way round
    ("balcony", "turn on balcony", "on", ["Balcony"], False),                 # one word
    ("is the balcony on", "turn on balcony", "on", ["Balcony"], False),        # a question
    ("Alexa", "turn on balcony", "on", ["Balcony"], False),
    ("Alexa balcony", "turn on balcony", "on", ["Balcony"], False),           # the wake word is the caller's to take off
    ("play some music", "turn on balcony", "on", ["Balcony"], False),         # nothing in common
    ("um so", "turn on balcony", "on", ["Balcony"], False),
    ("turn up the balcony", "turn on balcony", "brightness", ["Balcony"], False),
    ("don't turn on the balcony", "turn on balcony", "on", ["Balcony"], False),
    ("Sun on soho", "turn on soho", "scene", ["Soho", "Living Room"], True),
    ("turn on so ho please now", "turn on soho", "scene", ["Soho"], True),     # sounds like the words that did it
    ("turn on so ho now", "turn on the relax", "scene", ["Relax"], False),     # "so"/"ho": too short to be a name
])
def test_which_failed_words_may_be_learnt(failed, done, action, names, ok):
    assert fh.retry_learnable(failed, done, action, names) is ok, failed


def _retry(f, failed, then):
    first = f.attempt("household", failed, "speaker:pe1")
    second = f.attempt("household", then, "speaker:pe1")
    return first, second, f.learn_from_retry("household", failed, "speaker:pe1")


def test_tunnel_balcony_then_turn_on_balcony(tmp_path, switches):
    switches("turn_guess", False)                         # as on 7 Dec, before "Tunnel" was read as "turn on"
    f, house = fast(tmp_path)
    first, second, key = _retry(f, "Tunnel balcony", "turn on balcony")
    assert not first.handled and second.handled and key == "tunnel balcony"
    lib = f.library(f.household(f.definition("household")))
    cmd = next(c for c in lib.commands() if any(p["key"] == key for p in c["phrases"]))
    assert cmd["action"] == "on" and cmd["entities"] == ["area.balcony"] and cmd["agent"] == "household"
    assert next(p for p in cmd["phrases"] if p["key"] == key)["source"] == fh.RETRY
    again = f.attempt("household", "Tunnel balcony.", "speaker:pe1")
    assert again.handled and again.reply == "Done: balcony light on." and again.how == "learned_retry"
    assert f.attempt("household", "undo", "speaker:pe1").handled                    # undone: forgotten
    assert f.library(f.household(f.definition("household"))).lookup("tunnel balcony") is None


def test_turn_off_balk_then_turn_off_balcony(tmp_path, switches):
    switches("clipped_names", False)
    f, house = fast(tmp_path)
    first, second, key = _retry(f, "Turn off balk", "turn off balcony")
    assert not first.handled and second.handled and key == "turn off balk"
    assert f.attempt("household", "turn off balk", "speaker:pe1").how == "learned_retry"


def test_a_timer_said_again_is_never_learnt(tmp_path):
    f, house = fast(tmp_path)
    assert f.learn_from_retry("household", "It's not a one minute timer", "speaker:pe1") is None
    assert f.library(f.household(f.definition("household"))).commands() == []


def test_learning_from_retries_off(tmp_path, switches):
    switches("turn_guess", False)
    switches("learn_from_retries", False)
    f, _ = fast(tmp_path)
    assert _retry(f, "Tunnel balcony", "turn on balcony")[2] is None


def test_never_over_a_wording_that_means_something_else_nor_when_understood_now(tmp_path, switches):
    switches("turn_guess", False)
    f, _ = fast(tmp_path)
    lib = f.library(f.household(f.definition("household")))
    lib.learn("tunnel balcony", {**fh.entry_from_call({"targets": ["Kitchen"], "on": True}, f.catalogue("household")),
                                 "agent": "household"})
    f.attempt("household", "turn on balcony", "speaker:pe1")
    assert f.learn_from_retry("household", "Tunnel balcony", "speaker:pe1") is None
    entry = f.library(lib.path.stem).lookup("tunnel balcony")[1]
    assert entry["entities"] == ["area.kitchen"]                       # unchanged
    switches("turn_guess", True)
    f.attempt("household", "turn on balcony", "speaker:pe1")
    assert f.learn_from_retry("household", "Sun on balcony", "speaker:pe1") is None       # understood now


def test_only_straight_after_and_only_what_was_done_at_the_same_speaker(tmp_path, switches):
    switches("turn_guess", False)
    f, _ = fast(tmp_path)
    f.attempt("household", "turn on balcony", "speaker:pe1")
    assert f.learn_from_retry("household", "Tunnel balcony", "speaker:pe2") is None        # another speaker
    f.clock.t += api.DONE_KEEP_S + 1
    assert f.learn_from_retry("household", "Tunnel balcony", "speaker:pe1") is None        # too long ago
    f.attempt("household", "make the balcony brighter", "speaker:pe1")                    # a step
    assert f.learn_from_retry("household", "Tunnel balcony", "speaker:pe1") is None


def test_a_wake_word_in_front_is_left_out(tmp_path, switches):
    switches("turn_guess", False)
    f, _ = fast(tmp_path)
    f.attempt("household", "turn on balcony", "speaker:pe1")
    assert f.learn_from_retry("household", "Hey Finn, tunnel balcony", "speaker:pe1") == "tunnel balcony"


def test_at_most_so_many_are_kept(tmp_path, switches, monkeypatch):
    monkeypatch.setattr(fh, "RETRY_MAX", 2)
    switches("turn_guess", False)
    f, _ = fast(tmp_path)
    for i, words in enumerate(("tunnel balcony", "tonal balcony", "tumble balcony")):
        f.attempt("household", "turn on balcony", "speaker:pe1")
        f.clock.t += 1
        assert f.learn_from_retry("household", words, "speaker:pe1")
    lib = f.library(f.household(f.definition("household")))
    assert lib.retries() == 2 and lib.lookup("tunnel balcony") is None


# ── at the speaker, end to end ───────────────────────────────────────────────────────────────

def _speak(app_fast, links, texts, records):
    def make():
        a = web.Application()
        a["agent_links"] = links
        a["fast_home"] = app_fast
        vc.register(a)
        rqr.register(a, records)
        return a

    async def run():
        out = []
        async with TestClient(TestServer(make())) as c:
            for t in texts:
                r = await c.post(vc.PATH, json={"text": t, "device_id": "pe1"}, headers={"Authorization": f"Bearer {vc.token()}"})
                out.append(await r.json())
            store = c.server.app[rqr.KEY]
            return out, store.recent(1)
    return asyncio.run(run())


@pytest.fixture
def speaker(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    vc._failed.clear()

    async def not_done(*a, **k):
        return None
    monkeypatch.setattr(vc, "post_not_done", not_done)
    return tmp_path


def test_at_the_speaker_a_retry_is_learnt_and_its_next_use_is_recorded_so(speaker, tmp_path, switches):
    switches("clipped_names", False)
    f, house = fast(tmp_path)
    links = FakeLinks(down=True)                          # the agent cannot help: the first one goes wrong
    links.runtime.load = lambda name: {**HOUSEHOLD, "speaker_name": "Finn"}
    out, records = _speak(f, links, ["Hey Finn, turn off balk.", "Hey Finn, turn off the balcony.", "Hey Finn, turn off balk."],
                          tmp_path / "records.jsonl")
    assert tts.unmark(out[1]["speech"])[0] == "Done: balcony light off."
    assert tts.unmark(out[2]["speech"])[0] == "Done: balcony light off."
    lib = f.library(f.household(f.definition("household")))
    assert lib.lookup("turn off balk")[1]["source"] == fh.RETRY
    logos = [next(s for s in r["path"] if s["stage"] == "logos") for r in records]
    assert logos[0]["outcome"] == "no_match" and logos[1].get("reason") is None and logos[2]["reason"] == "learned_retry"
    assert all("learn_from_retries" in r["tests"] for r in records)


def test_at_the_speaker_by_sound_and_by_meaning_are_recorded_so(speaker, tmp_path):
    f, house = fast(tmp_path)
    out, records = _speak(f, FakeLinks(down=True), ["Turn on Sovo.", "Can I have the balcony light?"], tmp_path / "r.jsonl")
    assert [tts.unmark(o["speech"])[0] for o in out] == ["Done: Soho in the living room.", "Done: balcony light on."]
    reasons = [next(s for s in r["path"] if s["stage"] == "logos").get("reason") for r in records]
    assert reasons == ["sounds_like", "meaning"]
    assert rqr.detail(records[1], "Home") == "Done by Logos (quick command): understood by what the whole request means"
    assert "Logos did it: scene (a name understood by how it sounds)" in rqr.steps(records[0], "Home")


class DoingClient:
    """An agent that turns the balcony off itself: a house call that worked."""

    def __init__(self):
        self.started = []

    async def start_run(self, text, **kw):
        self.started.append(text)
        return "run-1"

    async def stream_events(self, run_id):
        from types import SimpleNamespace as NS
        yield NS(type="tool_started", tool="set_lights", preview="", terminal=False)
        yield NS(type="tool_completed", tool="set_lights", preview='{"done": "off"}', terminal=False)
        yield NS(type="run_completed", text="The balcony is off.", terminal=True)

    async def get_session(self, sid):
        return {}


def test_a_request_the_agent_did_is_no_failure(speaker, tmp_path, switches):
    """The agent made a light call that worked: the words are not learnt from the request after it."""
    switches("clipped_names", False)
    f, _ = fast(tmp_path)
    links = FakeLinks()
    links._client = DoingClient()
    _speak(f, links, ["turn off balk", "turn off the balcony"], tmp_path / "r.jsonl")
    assert links._client.started and f.library(f.household(f.definition("household"))).lookup("turn off balk") is None


def test_only_within_25_seconds(speaker, tmp_path, switches, monkeypatch):
    switches("clipped_names", False)
    f, _ = fast(tmp_path)
    vc._failed["pe1"] = (-1e9, "household", "turn off balk")       # long ago
    _speak(f, FakeLinks(down=True), ["turn off the balcony"], tmp_path / "r.jsonl")
    assert f.library(f.household(f.definition("household"))).lookup("turn off balk") is None


# ── the request records ──────────────────────────────────────────────────────────────────────

def test_how_it_was_understood_is_kept_on_the_logos_stage_only():
    for how in rqr.UNDERSTOOD:
        rec = rqr.clean(rqr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.2, end="logos",
                                           handler="quick_command", tried=["quick_command"], how=how, tests=[]))
        stage = next(s for s in rec["path"] if s["stage"] == "logos")
        assert stage["reason"] == how and "reason" not in rec and rec["outcome"] == "done"
    rec = rqr.clean(rqr.speaker_record(agent="household", device="pe1", at=1.0, seconds=0.2, end="logos",
                                       handler="quick_command", how="nonsense", tests=[]))
    assert "reason" not in next(s for s in rec["path"] if s["stage"] == "logos")
    chat = rqr.clean(rqr.chat_record(agent="household", at=1.0, seconds=0.1, handler="scene", how="sounds_like"))
    assert chat["path"][0]["reason"] == "sounds_like"


# ── the learner's fixes ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, names, out", [
    ("Hey Finn, turn on the kitchen", ["Finn"], "turn on the kitchen"),
    ("Hey Finn, turn on the kitchen", [], "turn on the kitchen"),         # a greeting and a name set off by a comma
    ("Alexa, turn on the kitchen", [], "turn on the kitchen"),
    ("alexa turn on the kitchen", [], "turn on the kitchen"),
    ("Finn turn on the kitchen", ["Finn"], "turn on the kitchen"),
    ("turn on the kitchen", ["Finn"], "turn on the kitchen"),
    ("Hi, turn on the kitchen", [], "Hi, turn on the kitchen"),
    ("Alexa", [], "Alexa"),
])
def test_the_wake_word_comes_off(text, names, out):
    assert fh.strip_wake(text, names) == out


def test_the_learner_leaves_the_wake_word_out_and_never_learns_a_step_as_a_level(tmp_path):
    f, _ = fast(tmp_path)
    call = {"targets": ["Lounge"], "on": True, "brightness": 40}
    q = f.offer("household", "Hey Finn, make the lounge cosy", call, "session:s1")
    assert q == "Want me to remember “make the lounge cosy” for the lounge lights?"
    assert f.offer("household", "turn up the kitchen", {"targets": ["Kitchen"], "on": True, "brightness": 50}, "session:s2") == ""
    assert f.offer("household", "kitchen up a bit", {"targets": ["Kitchen"], "on": True, "brightness": 50}, "session:s3") == ""
    lib = f.library(f.household(f.definition("household")))
    assert lib.learn("Alexa, lounge cosy please", {**fh.entry_from_call(call, f.catalogue("household")), "agent": "household"}) \
        == "lounge cosy"
