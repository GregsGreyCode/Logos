"""gateway/house_service.py and gateway/house_host.py: the household agent's lights (story H1)."""
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, REPO / "gateway" / file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


hs = load("logos_house_service_test", "house_service.py")
hh = load("logos_house_host_test", "house_host.py")


def light(eid, name, state="on", brightness=128, **attrs):
    a = {"friendly_name": name, **attrs}
    if state == "on":
        a.update(brightness=brightness, color_mode="color_temp", color_temp_kelvin=2700)
    return {"entity_id": eid, "state": state, "attributes": a}


STATES = [
    light("light.kitchen_kitchen", "Kitchen", is_hue_group=True, hue_type="room",
          entity_id=["light.kitchen_spot_1", "light.kitchen_spot_2"]),
    light("light.kitchen_spot_1", "Spotlight 1"),
    light("light.kitchen_spot_2", "Spotlight 2", state="off"),
    light("light.living_room", "Living Room", is_hue_group=True, hue_type="room",
          entity_id=["light.lounge_left", "light.lounge_right", "light.tv_gradient"]),
    light("light.tv_wall", "TV Wall", is_hue_group=True, hue_type="zone", entity_id=["light.tv_gradient"]),
    light("light.lounge_left", "Lounge Left"),
    light("light.lounge_right", "Lounge Right", state="off"),
    light("light.tv_gradient", "TV Gradient", state="unavailable"),
    light("light.balcony", "Balcony", state="off"),
    {"entity_id": "scene.living_room_relax", "state": "unknown",
     "attributes": {"friendly_name": "Living Room Relax", "name": "Relax", "group_name": "Living Room"}},
    {"entity_id": "scene.kitchen_relax", "state": "unknown",
     "attributes": {"friendly_name": "Kitchen Relax", "name": "Relax", "group_name": "Kitchen"}},
    {"entity_id": "scene.kitchen_bright", "state": "unknown",
     "attributes": {"friendly_name": "Kitchen Bright", "name": "Bright", "group_name": "Kitchen"}},
    {"entity_id": "lock.front_door", "state": "locked", "attributes": {"friendly_name": "Front door"}},
    {"entity_id": "switch.heater", "state": "off", "attributes": {"friendly_name": "Heater"}},
]


class FakeHA:
    def __init__(self, states=STATES, status=200):
        self.states = states
        self.status = status
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, json.loads(body) if body else None))
        if self.status != 200:
            return self.status, b""
        if url.endswith("/api/states"):
            return 200, json.dumps(self.states).encode()
        return 200, b"[]"

    def services(self):
        return [(c[1].split("/api/services/")[1], c[3]) for c in self.calls if "/api/services/" in c[1]]


def service(fake=None, domains=("light", "scene"), exclude=()):
    fake = fake or FakeHA()
    svc = hs.Service(hs.HomeAssistant("http://192.0.2.10", "ha-token", http=fake),
                     {"household": {"token": "tok", "domains": list(domains), "exclude": list(exclude)}},
                     log=lambda m: None, sleep=lambda s: None)
    return svc, fake


# ── the service ──────────────────────────────────────────────────────────────

def test_list_lights_by_room():
    svc, fake = service()
    out = svc.list_lights("household")
    rooms = {r["room"]: r for r in out["rooms"]}
    assert list(rooms) == ["Kitchen", "Living Room", "TV Wall"]          # rooms first, then zones
    assert rooms["Kitchen"]["on"] == "1 of 2"
    assert rooms["Kitchen"]["lights"][0] == {"name": "Spotlight 1", "state": "on", "brightness": 50, "kelvin": 2700}
    assert out["not_in_a_room"] == [{"name": "Balcony", "state": "off"}]
    assert fake.calls[0][2]["Authorization"] == "Bearer ha-token"
    assert svc.list_lights("household", "kitchen")["rooms"][0]["room"] == "Kitchen"
    with pytest.raises(hs.Refused, match="no room called 'garage'"):
        svc.list_lights("household", "garage")


def test_only_allowed_domains_are_ever_seen():
    svc, _ = service()
    h = svc.house("household")
    assert "lock.front_door" not in h.by_id and "switch.heater" not in h.by_id
    # Even a definition that names them gets nothing: they are not supported.
    h = hs.House(STATES, ["light", "lock", "switch"], [])
    assert all(e.startswith("light.") for e in h.by_id)


def test_set_lights_room_names_and_values():
    svc, fake = service()
    svc.set_lights("household", ["the kitchen lights"], True, brightness=40, kelvin=9000, transition=2)
    assert fake.services() == [("light/turn_on", {"entity_id": ["light.kitchen_kitchen"], "brightness_pct": 40,
                                                  "color_temp_kelvin": 6500, "transition": 2.0})]
    svc.set_lights("household", ["Lounge Left", "lounge right"], False)
    assert fake.services()[-1] == ("light/turn_off", {"entity_id": ["light.lounge_left", "light.lounge_right"]})
    svc.set_lights("household", ["TV Wall"], True, color="Warm White")
    assert fake.services()[-1][1] == {"entity_id": ["light.tv_wall"], "color_name": "warmwhite"}


def test_exact_names_win_and_a_room_beats_its_own_lamp():
    states = STATES + [
        light("light.bathroom", "Bathroom", is_hue_group=True, hue_type="room", entity_id=["light.bathroom_lamp"]),
        light("light.bathroom_lamp", "Bathroom lamp")]
    h = hs.House(states, ["light"], [])
    assert h.resolve_lights(["Bathroom lamp"]) == ["light.bathroom_lamp"]
    assert h.resolve_lights(["bathroom"]) == ["light.bathroom"]
    assert h.resolve_lights(["the bathroom lights"]) == ["light.bathroom"]
    assert h.resolve_lights(["light.lounge_left"]) == ["light.lounge_left"]


def test_everything_means_each_room_once_plus_loose_lights():
    svc, fake = service()
    svc.set_lights("household", ["everything"], False)
    assert fake.services()[-1][1]["entity_id"] == ["light.kitchen_kitchen", "light.living_room", "light.balcony"]


def test_set_lights_refusals():
    svc, fake = service()
    for args, why in (((["garage"], True), "no light or room called 'garage'"),
                      (([], True), "Say which lights"),
                      ((["Kitchen"], "yes"), "on: true or on: false"),
                      ((["Kitchen"], True, 0), "1 to 100"),
                      ((["Kitchen"], True, "loud"), "numbers"),
                      ((["Kitchen"], True, None, 3000, "red"), "not both"),
                      ((["Kitchen"], True, None, None, "red; rm -rf"), "one plain name")):
        with pytest.raises(hs.Refused, match=why):
            svc.set_lights("household", *args)
    with pytest.raises(hs.Refused, match="could mean several"):
        svc.set_lights("household", ["spotlight"], True)
    assert fake.services() == []                                      # nothing was sent


def test_excluded_lights_cannot_be_touched():
    svc, fake = service(exclude=["light.balcony"])
    with pytest.raises(hs.Refused, match="no light or room called 'Balcony'"):
        svc.set_lights("household", ["Balcony"], True)
    svc.set_lights("household", ["everything"], False)
    assert "light.balcony" not in fake.services()[-1][1]["entity_id"]


def test_a_room_with_an_excluded_light_is_switched_light_by_light_and_loses_its_scenes():
    svc, fake = service(exclude=["light.lounge_right"])
    svc.set_lights("household", ["Living Room"], True)
    assert fake.services()[-1][1]["entity_id"] == ["light.lounge_left", "light.tv_gradient"]  # not the room
    svc.set_lights("household", ["everything"], False)
    sent = fake.services()[-1][1]["entity_id"]
    assert "light.living_room" not in sent and "light.lounge_right" not in sent and "light.kitchen_kitchen" in sent
    assert [r["room"] for r in svc.list_scenes("household")["scenes"]] == ["Kitchen"]   # Hue scenes set the room
    with pytest.raises(hs.Refused):
        svc.activate_scene("household", "Relax", "living room")


def test_a_home_assistant_scene_that_sets_anything_but_allowed_lights_is_never_offered():
    states = STATES + [
        {"entity_id": "scene.leaving", "state": "unknown",
         "attributes": {"friendly_name": "Leaving home", "entity_id": ["light.kitchen_kitchen", "lock.front_door"]}},
        {"entity_id": "scene.evening", "state": "unknown",
         "attributes": {"friendly_name": "Evening", "entity_id": ["light.lounge_left", "light.kitchen_kitchen"]}}]
    svc, fake = service(FakeHA(states))
    with pytest.raises(hs.Refused):
        svc.activate_scene("household", "Leaving home")
    assert svc.activate_scene("household", "Evening")["activated"]["scene"] == "Evening"


# Colour on Home's Lights widget (4 Dec): what each light can take, and a colour reaching only the lights that can.
COLOUR_STATES = [
    light("light.den_colour", "Den Strip", supported_color_modes=["xy", "color_temp"], rgb_color=[255, 0, 0]),
    light("light.den_white", "Den Ceiling", supported_color_modes=["color_temp"]),
    light("light.den_plain", "Den Lamp", supported_color_modes=["brightness"]),
    light("light.den_old", "Den Bulb"),                                          # says nothing: plain
    light("light.porch", "Porch", supported_color_modes=["hs"]),
    {"entity_id": "lock.front_door", "state": "locked", "attributes": {"friendly_name": "Front door"}},
]


class AreaHA(FakeHA):
    """Home Assistant with areas: the Den holds the four den lights."""
    def __init__(self, states=COLOUR_STATES):
        super().__init__(states)
        self.ws = lambda url, token, types: [
            [{"area_id": "den", "name": "Den"}],
            [{"entity_id": e, "area_id": "den", "device_id": None} for e in
             ("light.den_colour", "light.den_white", "light.den_plain", "light.den_old")],
            []]


def colour_service(exclude=()):
    fake = AreaHA()
    svc = hs.Service(hs.HomeAssistant("http://192.0.2.10", "ha-token", http=fake, ws=fake.ws),
                     {"household": {"token": "tok", "domains": ["light"], "exclude": list(exclude)}},
                     log=lambda m: None, sleep=lambda s: None)
    return svc, fake


def test_each_light_says_whether_it_takes_a_colour_or_whites():
    assert [hs.light_can(s) for s in COLOUR_STATES[:5]] == ["colour", "white", "", "", "colour"]
    view = hs.light_view(COLOUR_STATES[0])
    assert view["can"] == "colour" and "can" not in hs.light_view(COLOUR_STATES[2])
    assert hs.light_view(COLOUR_STATES[1])["kelvin"] == 2700


def test_a_colour_goes_only_to_the_colour_lights_of_a_room():
    svc, fake = colour_service()
    assert svc.house("household").areas                                  # the Den is an area
    svc.set_lights("household", ["Den"], True, rgb=[0, 128, 255], able_only=True)
    assert fake.services()[-1] == ("light/turn_on", {"entity_id": ["light.den_colour"], "rgb_color": [0, 128, 255]})
    svc.set_lights("household", ["Den"], True, kelvin=2700, able_only=True)
    assert fake.services()[-1] == ("light/turn_on", {"entity_id": ["light.den_colour", "light.den_white"],
                                                     "color_temp_kelvin": 2700})
    svc.set_lights("household", ["Den Ceiling"], True, kelvin=6500, able_only=True)
    assert fake.services()[-1][1]["entity_id"] == ["light.den_white"]
    # An agent (no able_only) still sends to the whole room, as before.
    svc.set_lights("household", ["Den"], True, kelvin=3000)
    assert len(fake.services()[-1][1]["entity_id"]) == 4
    # Switching or dimming is untouched by able_only.
    svc.set_lights("household", ["Den"], True, brightness=40, able_only=True)
    assert len(fake.services()[-1][1]["entity_id"]) == 4


def test_a_colour_for_lights_that_cannot_take_it_is_refused_and_sends_nothing():
    svc, fake = colour_service()
    for target, args, why in ((["Den Lamp"], {"rgb": [255, 0, 0]}, "change colour"),
                              (["Den Ceiling"], {"rgb": [255, 0, 0]}, "change colour"),
                              (["Den Bulb"], {"kelvin": 3000}, "their white")):
        with pytest.raises(hs.Refused, match=why):
            svc.set_lights("household", target, True, able_only=True, **args)
    with pytest.raises(hs.Refused, match="0 to 255"):
        svc.set_lights("household", ["Den Strip"], True, rgb=[256, 0, 0], able_only=True)
    assert fake.services() == []


def test_colour_never_reaches_excluded_or_never_allowed_things():
    svc, fake = colour_service(exclude=["light.den_colour"])
    with pytest.raises(hs.Refused, match="change colour"):
        svc.set_lights("household", ["Den"], True, rgb=[255, 0, 0], able_only=True)   # its one colour light is excluded
    with pytest.raises(hs.Refused, match="no light or room"):
        svc.set_lights("household", ["Front door"], True, rgb=[255, 0, 0], able_only=True)
    out = hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/call", "params": {"name": "set_lights", "arguments": {
        "targets": ["Porch"], "on": True, "rgb": [1, 2, 3], "able_only": True}}})
    assert not out["result"].get("isError")
    assert fake.services() == [("light/turn_on", {"entity_id": ["light.porch"], "rgb_color": [1, 2, 3]})]


def test_set_lights_reports_unreachable_lights():
    svc, _ = service()
    out = svc.set_lights("household", ["TV Gradient"], True)
    assert out["not_reachable"] == ["TV Gradient"]
    assert "now" not in out and out["lights"] == 1 and "Name only" in out["say"]


def test_set_lights_gives_counts_not_each_light():
    # Given every light's state, the agents read them all out (12 Dec): only a count, and the ones that failed.
    svc, _ = service()
    out = svc.set_lights("household", ["Kitchen"], True)
    assert out["done"] == "on" and "now" not in out and "not_reachable" not in out
    assert "do not name the lights" in out["say"]


def test_scenes():
    svc, fake = service()
    assert svc.list_scenes("household") == {"scenes": [{"room": "Kitchen", "scenes": ["Bright", "Relax"]},
                                                       {"room": "Living Room", "scenes": ["Relax"]}]}
    with pytest.raises(hs.Refused, match="several rooms"):
        svc.activate_scene("household", "relax")
    assert svc.activate_scene("household", "Relax", "living room") == {"activated": {"scene": "Relax",
                                                                                     "room": "Living Room"}}
    assert svc.activate_scene("household", "bright")["activated"]["room"] == "Kitchen"
    assert fake.services() == [("scene/turn_on", {"entity_id": "scene.living_room_relax"}),
                               ("scene/turn_on", {"entity_id": "scene.kitchen_bright"})]


def test_the_scenes_set_lately_lead_a_rooms_list_for_logos_own_screens(tmp_path):
    """6 Dec: Home's room sheet leads with the scenes set lately in the room, by anyone, newest first."""
    svc, _ = service()
    now = [1000.0]
    svc.recent = hs.RecentScenes(str(tmp_path), clock=lambda: now[0])
    assert svc.list_scenes("household", person=True)["scenes"][0] == {"room": "Kitchen", "scenes": ["Bright", "Relax"]}
    svc.activate_scene("household", "Relax", "Kitchen"); now[0] += 60
    svc.activate_scene("household", "Bright", "Kitchen"); now[0] += 60
    svc.activate_scene("household", "Relax", "Kitchen")                  # set again: first again, listed once
    rows = {r["room"]: r for r in svc.list_scenes("household", person=True)["scenes"]}
    assert rows["Kitchen"]["recent"] == ["Relax", "Bright"] and "recent" not in rows["Living Room"]
    assert all("recent" not in r for r in svc.list_scenes("household")["scenes"])     # an agent's list is as before
    # Logos's screens ask by name: they come with the agent's own token unless something is lowered for it (7 Dec)
    asked = {r["room"]: r for r in svc.list_scenes("household", recent=True)["scenes"]}
    assert asked["Kitchen"]["recent"] == ["Relax", "Bright"]
    text = lambda args: hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/call", "params": {
        "name": "list_scenes", "arguments": args}})["result"]["content"][0]["text"]
    assert json.loads(text({"recent": True}))["scenes"][0]["recent"] == ["Relax", "Bright"]    # over the wire, the agent's own token
    assert "recent" not in text({})
    kept = json.loads((tmp_path / ".scenes-recent.json").read_text())["scenes"]
    assert set(kept) == {"scene.kitchen_relax", "scene.kitchen_bright"}               # ids and times, nothing else
    assert oct((tmp_path / ".scenes-recent.json").stat().st_mode & 0o777) == "0o600"
    assert not hs.PERSON_RE.fullmatch(".scenes-recent")                 # never taken for a person's lists file
    (tmp_path / ".scenes-recent.json").write_text("not json")           # a broken file: nothing recent, nothing fails
    assert "recent" not in svc.list_scenes("household", person=True)["scenes"][0]
    assert svc.activate_scene("household", "Bright", "Kitchen")["activated"]["scene"] == "Bright"
    svc.recent = hs.RecentScenes(str(tmp_path / "file-not-dir" / "x"))
    (tmp_path / "file-not-dir").write_text("")                           # nowhere to write: the scene is still set
    assert svc.activate_scene("household", "Bright", "Kitchen")["activated"]["scene"] == "Bright"


def test_only_three_home_assistant_services_exist():
    ha = hs.HomeAssistant("http://192.0.2.10", "t", http=FakeHA())
    for domain, svc_name in (("lock", "unlock"), ("light", "toggle"), ("homeassistant", "restart"), ("script", "turn_on")):
        with pytest.raises(hs.Refused):
            ha.service(domain, svc_name, {})


def test_home_assistant_down_or_refusing_login():
    svc, _ = service(FakeHA(status=0))
    with pytest.raises(hs.Refused, match="not answering"):
        svc.list_lights("household")
    svc, _ = service(FakeHA(status=401))
    with pytest.raises(hs.Refused, match="refused the house service's login"):
        svc.list_lights("household")


def test_domains_decide_the_tools():
    svc, _ = service(domains=["light"])
    names = [t["name"] for t in hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/list"})["result"]["tools"]]
    assert names == ["list_lights", "set_lights"]
    answer = hs.handle_rpc(svc, "household", {"id": 2, "method": "tools/call",
                                              "params": {"name": "activate_scene", "arguments": {"scene": "Relax"}}})
    assert answer["error"]["message"] == "unknown tool: activate_scene"


def test_rpc_wraps_refusals_and_hides_errors():
    svc, _ = service()
    out = hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/call",
                                           "params": {"name": "set_lights", "arguments": {"targets": ["garage"], "on": True}}})
    assert out["result"]["isError"] and out["result"]["content"][0]["text"].startswith("Not done: There is no light")
    svc.ha.states = lambda: (_ for _ in ()).throw(RuntimeError("secret detail"))
    out = hs.handle_rpc(svc, "household", {"id": 2, "method": "tools/call", "params": {"name": "list_lights"}})
    assert out["result"]["content"][0]["text"] == "Not done: the house service hit an error."
    assert hs.handle_rpc(svc, "household", {"method": "notifications/initialized"}) is None


def test_tokens():
    svc, _ = service()
    assert svc.agent_for_token("tok") == "household"
    assert svc.agent_for_token("nope") is None and svc.agent_for_token("") is None


# ── the host ─────────────────────────────────────────────────────────────────

def test_only_the_household_agent_uses_it():
    assert hh.uses_house({"role": "household", "house": {"enabled": True}})
    assert not hh.uses_house({"role": "household"})
    assert hh.uses_house({"house": {"enabled": True}})                      # a person's agent, when asked
    assert not hh.uses_house({"role": "person"})


def test_agent_settings():
    assert hh.agent_settings({}) == {"domains": ["light", "scene"], "exclude": []}
    assert hh.agent_settings({"house": {"domains": ["light"], "exclude": ["light.balcony"]}}) == {
        "domains": ["light"], "exclude": ["light.balcony"]}
    with pytest.raises(hh.HouseError, match="not supported"):
        hh.agent_settings({"name": "household", "house": {"domains": ["light", "lock"]}})
    assert hh.agent_settings({"house": {"domains": ["light", "scene", "todo"]}})["domains"] == ["light", "scene", "todo"]


def write_settings(tmp_path, text, mode=0o600):
    d = tmp_path / "logos"
    d.mkdir(exist_ok=True)
    p = d / "home-assistant"
    p.write_text(text)
    p.chmod(mode)
    return {"XDG_CONFIG_HOME": str(tmp_path)}


def test_ha_settings(tmp_path):
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    with pytest.raises(hh.HouseError, match="no .*home-assistant"):
        hh.ha_settings(env)
    env = write_settings(tmp_path, "HA_URL=http://192.0.2.10/\nHA_TOKEN=abc\n")
    assert hh.ha_settings(env) == {"url": "http://192.0.2.10", "token": "abc"}
    with pytest.raises(hh.HouseError, match="IP address"):
        hh.ha_settings(write_settings(tmp_path, "HA_URL=http://ha.home.example\nHA_TOKEN=abc\n"))
    with pytest.raises(hh.HouseError, match="both"):
        hh.ha_settings(write_settings(tmp_path, "HA_URL=http://192.0.2.10\n"))
    with pytest.raises(hh.HouseError, match="chmod 600"):
        hh.ha_settings(write_settings(tmp_path, "HA_URL=http://192.0.2.10\nHA_TOKEN=abc\n", 0o644))


class Done:
    def __init__(self, rc=0):
        self.returncode = rc


class FakeRunner:
    def __init__(self, rt):
        self.rt = rt

    def run(self, cmd):
        self.rt.calls.append(cmd)
        return Done(1)                       # nothing exists yet

    def http(self, url, timeout=3):
        return b"{}"

    def sleep(self, s):
        pass


class FakeRuntime:
    def __init__(self, env, agents, home_env):
        self.env, self._agents, self.home_env = env, agents, home_env
        self.runner = FakeRunner(self)
        self.calls, self.inputs = [], []

    def defined(self):
        return list(self._agents)

    def load(self, name):
        return self._agents[name]

    def get(self, volume, rel):
        return self.home_env.get(volume, "")

    def run(self, cmd, *, input=None, check=True):
        self.calls.append(cmd)
        self.inputs.append(input)
        if cmd[:3] == ["docker", "network", "inspect"]:
            return "172.17.0.1\n"
        return ""


def test_up_starts_a_locked_down_container(tmp_path):
    env = write_settings(tmp_path, "HA_URL=http://192.0.2.10\nHA_TOKEN=ha-secret\n")
    agents = {"household": {"name": "household", "role": "household", "house": {"enabled": True}},
              "gary": {"name": "gary", "house": {"enabled": True}}}
    rt = FakeRuntime(env, agents, {"logos-home-household": "LOGOS_HOUSE_TOKEN=tok\n",
                                   "logos-home-gary": "LOGOS_HOUSE_TOKEN=gtok\n"})
    assert hh.HouseHost(rt).up() is True
    (config,) = [i for i in rt.inputs if i]
    cfg = json.loads(config)
    assert sorted(cfg["agents"]) == ["gary", "household"]               # each with its own token
    assert cfg["ha_token"] == "ha-secret" and cfg["agents"]["household"]["token"] == "tok"
    assert cfg["agents"]["gary"]["token"] == "gtok"
    (start,) = [c for c in rt.calls if c[:3] == ["docker", "run", "-d"]]
    for flag in ("--read-only", "--cap-drop", "ALL", "--user", "1000:1000", "--memory", "64m", "--dns", "127.0.0.1",
                 "--network", "logos-house", "172.17.0.1:8098:8098"):
        assert flag in start
    assert not any("ha-secret" in part for part in start)               # never on the command line


def test_up_without_a_household_token_does_nothing(tmp_path):
    rt = FakeRuntime({"XDG_CONFIG_HOME": str(tmp_path)},
                     {"household": {"role": "household", "house": {"enabled": True}}}, {})
    assert hh.HouseHost(rt).up() is False
    assert rt.calls == []


# ── the shared lists (todo) ──────────────────────────────────────────────────

class FakeTodoHA(FakeHA):
    """Home Assistant with to-do lists that answer todo.get_items and change on add/update/remove."""

    def __init__(self, lists):
        self.lists = {eid: [dict(i) for i in items] for eid, (_, items) in lists.items()}
        super().__init__(STATES + [{"entity_id": eid, "state": str(len(items)), "attributes": {
            "friendly_name": name, "supported_features": 15 if "shopping" in eid else 127}}
            for eid, (name, items) in lists.items()])

    def __call__(self, method, url, headers, body):
        status, raw = super().__call__(method, url, headers, body)
        data = json.loads(body) if body else {}
        if "/api/services/todo/get_items" in url:
            assert url.endswith("?return_response")
            eid = data["entity_id"]
            for i in self.lists[eid]:
                i.setdefault("uid", f"uid-{i['summary']}")
            return 200, json.dumps({"changed_states": [], "service_response": {eid: {"items": self.lists[eid]}}}).encode()
        if url.endswith("/api/services/todo/add_item"):
            new = {"summary": data["item"], "status": "needs_action"}
            new.update({k: data[v] for k, v in (("description", "description"), ("due", "due_date")) if v in data})
            self.lists[data["entity_id"]].append(new)
        elif url.endswith("/api/services/todo/update_item"):
            for i in self.lists[data["entity_id"]]:
                if i["summary"] == data["item"]:
                    if "status" in data:
                        i["status"] = data["status"]
                    if "description" in data:
                        i["description"] = data["description"]
                    if "due_date" in data:
                        i["due"] = data["due_date"]
                    if "rename" in data:
                        i["summary"] = data["rename"]
        elif url.endswith("/api/services/todo/remove_item"):
            self.lists[data["entity_id"]] = [i for i in self.lists[data["entity_id"]] if i["summary"] not in data["item"]]
        return status, raw


    def ws(self, url, token, commands):
        """Home Assistant's websocket, for todo/item/move only (as Local To-do does it)."""
        self.moves = getattr(self, "moves", []) + [c for c in commands]
        out = []
        for c in commands:
            assert c["type"] == "todo/item/move"
            items = self.lists[c["entity_id"]]
            it = next(i for i in items if i.get("uid") == c["uid"])
            items.remove(it)
            at = next(n for n, i in enumerate(items) if i.get("uid") == c["previous_uid"]) + 1 if c.get("previous_uid") else 0
            items.insert(at, it)
            out.append(None)
        return out


def lists_service(lists=None, domains=("light", "scene", "todo")):
    fake = FakeTodoHA(lists if lists is not None else {
        "todo.shopping_list": ("Shopping list", [{"summary": "Peas", "status": "needs_action"},
                                                 {"summary": "Lemons", "status": "completed"}])})
    return service(fake, domains=domains)


def test_list_items_open_and_done():
    svc, _ = lists_service()
    assert svc.list_items("household") == {"lists": [{"list": "Shopping list", "kind": "shared", "id": "todo.shopping_list", "open": ["Peas"]}]}
    assert svc.list_items("household", "the shopping list", done=True) == {
        "lists": [{"list": "Shopping list", "kind": "shared", "id": "todo.shopping_list", "open": ["Peas"], "done": ["Lemons"]}]}


def test_add_items_skips_duplicates_and_reopens_ticked_ones():
    svc, fake = lists_service()
    got = svc.add_items("household", "shopping", ["pasta", " peas ", "lemons", "something sweet"])
    assert got == {"list": "Shopping list", "added": ["pasta", "something sweet"],
                   "back_on_the_list": ["Lemons"], "already_on_it": ["Peas"]}
    assert [i["summary"] for i in fake.lists["todo.shopping_list"] if i["status"] == "needs_action"] == [
        "Peas", "Lemons", "pasta", "something sweet"]


def test_tick_and_remove_match_names_loosely_but_never_guess():
    svc, fake = lists_service({"todo.shopping_list": ("Shopping list", [
        {"summary": "Oat milk", "status": "needs_action"}, {"summary": "Milk chocolate", "status": "needs_action"},
        {"summary": "Bread", "status": "needs_action"}])})
    assert svc.tick_items("household", "", ["bread"]) == {"list": "Shopping list", "ticked": ["Bread"]}
    with pytest.raises(hs.Refused, match="could be"):
        svc.tick_items("household", "", ["milk"])
    with pytest.raises(hs.Refused, match="not on the list"):
        svc.remove_items("household", "", ["eggs"])
    assert svc.remove_items("household", "", ["oat milk"])["removed"] == ["Oat milk"]
    assert [i["summary"] for i in fake.lists["todo.shopping_list"]] == ["Milk chocolate", "Bread"]


def test_which_list():
    svc, _ = lists_service({"todo.shopping_list": ("Shopping list", []), "todo.household": ("Household to-do", [])})
    with pytest.raises(hs.Refused, match="Say which list"):
        svc.add_items("household", "", ["x"])
    assert svc.add_items("household", "to-do", ["call the plumber"])["list"] == "Household to-do"
    for name in ("todo", "To Do", "the to-do list", "todo list"):
        assert svc.list_items("household", name)["lists"][0]["list"] == "Household to-do"
    with pytest.raises(hs.Refused, match="no list called 'gifts'"):
        svc.list_items("household", "gifts")
    svc, _ = lists_service({})
    with pytest.raises(hs.Refused, match="no shared lists"):
        svc.list_items("household")


def test_items_are_checked_and_lists_need_the_domain():
    svc, _ = lists_service()
    for bad in ([], [""], ["x" * 201], ["a"] * 31):
        with pytest.raises(hs.Refused):
            svc.add_items("household", "shopping", bad)
    svc, _ = lists_service(domains=("light",))
    with pytest.raises(hs.Refused, match="not set up"):
        svc.list_items("household")
    names = [t["name"] for t in hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/list"})["result"]["tools"]]
    assert "add_items" not in names
    svc, _ = lists_service()
    names = [t["name"] for t in hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/list"})["result"]["tools"]]
    assert {"list_items", "add_items", "tick_items", "remove_items"} <= set(names)
    answer = hs.handle_rpc(svc, "household", {"id": 2, "method": "tools/call",
                                              "params": {"name": "add_items", "arguments": {"items": ["eggs"]}}})
    assert json.loads(answer["result"]["content"][0]["text"])["added"] == ["eggs"]


def test_only_the_list_services_are_added():
    ha = hs.HomeAssistant("http://192.0.2.10", "t", http=FakeHA())
    with pytest.raises(hs.Refused):
        ha.service("todo", "remove_completed_items", {})
    with pytest.raises(hs.Refused):
        ha.todo_items("light.kitchen")


# ── the copy of the lists in the household brain ─────────────────────────────

def test_lists_mirror_writes_only_when_the_lists_change(tmp_path):
    spec = importlib.util.spec_from_file_location("lists_mirror", REPO / "infra/agent-jobs/lists_mirror.py")
    lm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lm)
    page = tmp_path / "lists.md"
    lists = [{"list": "Shopping list", "open": ["Peas", "2 lemons"]}, {"list": "To-do", "open": []}]
    text = lm.render(lists)
    rich = lm.render([{"list": "To-do", "open": [{"item": "Ceremony", "details": "banns, hymns", "due": "2026-12-01"}]}])
    assert "- [ ] Ceremony (due 2026-12-01)\n    banns, hymns\n" in rich
    assert "- [ ] Peas\n- [ ] 2 lemons\n" in text and "## To-do\n\nNothing on it." in text
    assert "Do not edit it here" in text
    with_id = lm.render([{"list": "Shopping list", "id": "todo.shopping_list", "open": ["Peas"]}])
    assert "## Shopping list\n\n<!-- todo.shopping_list -->\n- [ ] Peas\n" in with_id      # for the dashboard's links
    assert lm.write_if_changed(text, str(page)) is True
    first = page.read_text()
    assert "Last changed " in first
    assert lm.write_if_changed(text, str(page)) is False and page.read_text() == first
    assert lm.write_if_changed(lm.render([{"list": "Shopping list", "open": ["Peas"]}]), str(page)) is True
    assert "2 lemons" not in page.read_text()


def test_short_titles_with_details_and_due_dates():
    svc, fake = lists_service({"todo.to_do": ("To-do", []), "todo.shopping_list": ("Shopping list", [])})
    got = svc.add_items("household", "to-do", [
        {"item": "Ceremony arrangements", "details": "calling of banns, hymns, music and order of ceremony",
         "due": "2026-12-01"}, "Look for choreographer"])
    assert got == {"list": "To-do", "added": ["Ceremony arrangements", "Look for choreographer"]}
    assert fake.lists["todo.to_do"][0] == {"summary": "Ceremony arrangements", "status": "needs_action",
                                          "description": "calling of banns, hymns, music and order of ceremony",
                                          "due": "2026-12-01"}
    assert svc.list_items("household", "to-do")["lists"][0]["open"] == [
        {"item": "Ceremony arrangements", "details": "calling of banns, hymns, music and order of ceremony",
         "due": "2026-12-01"}, "Look for choreographer"]
    with pytest.raises(hs.Refused, match="too long for a title"):
        svc.add_items("household", "to-do", ["x" * 61])
    with pytest.raises(hs.Refused, match="YYYY-MM-DD"):
        svc.add_items("household", "to-do", [{"item": "Rings", "due": "next week"}])
    got = svc.add_items("household", "shopping", [{"item": "Milk", "details": "oat"}])   # no details on this list
    assert got["added"] == ["Milk"] and got["details_not_kept"] == ["Milk"]


def test_change_item_renames_and_sets_details():
    svc, fake = lists_service({"todo.to_do": ("To-do", [
        {"summary": "[Wedding] Book flat to give notice and prepare docs needed", "status": "needs_action"}]),
        "todo.shopping_list": ("Shopping list", [{"summary": "Peas", "status": "needs_action"}])})
    got = svc.change_item("household", "to-do", "book flat", "Book appointment to give notice",
                          "and prepare the documents needed")
    assert got == {"list": "To-do", "changed": "Book appointment to give notice"}
    assert fake.lists["todo.to_do"][0]["summary"] == "Book appointment to give notice"
    assert fake.lists["todo.to_do"][0]["description"] == "and prepare the documents needed"
    with pytest.raises(hs.Refused, match="Say what to change"):
        svc.change_item("household", "to-do", "book appointment")
    with pytest.raises(hs.Refused, match="cannot hold details"):
        svc.change_item("household", "shopping", "peas", details="frozen")


def test_move_item_puts_an_item_elsewhere_in_a_shared_list():
    # 1 Dec: "drag or otherwise change the order of items in any list". Home Assistant moves items on its
    # websocket only (todo/item/move: the uid, and the uid it goes after, or none for the top).
    svc, fake = lists_service({"todo.shopping_list": ("Shopping list", [
        {"summary": "Peas", "status": "needs_action"}, {"summary": "Lemons", "status": "completed"},
        {"summary": "Bread", "status": "needs_action"}, {"summary": "Eggs", "status": "needs_action"}]),
        "todo.to_do": ("To-do", [{"summary": "Shelf", "status": "needs_action"}])})
    svc.ha.ws = fake.ws
    order = lambda: [i["summary"] for i in fake.lists["todo.shopping_list"]]
    got = svc.move_item("household", "shopping", "eggs", to="top")
    assert got == {"list": "Shopping list", "moved": "Eggs", "where": "at the top", "open": ["Eggs", "Peas", "Bread"]}
    assert fake.moves[-1] == {"type": "todo/item/move", "entity_id": "todo.shopping_list", "uid": "uid-Eggs"}
    assert svc.move_item("household", "shopping", "eggs", after="bread")["open"] == ["Peas", "Bread", "Eggs"]
    assert fake.moves[-1]["previous_uid"] == "uid-Bread"
    # before an item: just after whatever is above it in the whole list (here a ticked one)
    assert svc.move_item("household", "shopping", "eggs", before="bread")["where"] == "before Bread"
    assert order() == ["Peas", "Lemons", "Eggs", "Bread"]
    assert svc.move_item("household", "shopping", "peas", to="bottom")["open"] == ["Eggs", "Bread", "Peas"]
    assert svc.move_item("household", "shopping", "eggs", before="bread")["open"] == ["Eggs", "Bread", "Peas"]
    for bad, match in (({"item": "lemons", "to": "top"}, "ticked off"), ({"item": "milk", "to": "top"}, "not on the list"),
                       ({"item": "eggs"}, "Say where"), ({"item": "eggs", "to": "top", "after": "peas"}, "Say where"),
                       ({"item": "eggs", "to": "middle"}, "top' or 'bottom"), ({"item": "eggs", "after": "eggs"}, "not on the list")):
        with pytest.raises(hs.Refused, match=match):
            svc.move_item("household", "shopping", bad["item"], bad.get("to"), bad.get("after"), bad.get("before"))
    assert svc.move_item("household", "to-do", "shelf", to="top")["where"] == "it is the only item to do"
    # the tool, offered to the household agent and answered over MCP
    names = [t["name"] for t in hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/list"})["result"]["tools"]]
    assert "move_item" in names
    answer = hs.handle_rpc(svc, "household", {"id": 2, "method": "tools/call", "params": {
        "name": "move_item", "arguments": {"list": "shopping", "item": "peas", "to": "top"}}})
    assert json.loads(answer["result"]["content"][0]["text"])["open"] == ["Peas", "Eggs", "Bread"]


def test_move_item_on_a_list_that_cannot_be_reordered_or_without_the_websocket():
    svc, fake = lists_service({"todo.shopping_list": ("Shopping list", [
        {"summary": "Peas", "status": "needs_action"}, {"summary": "Bread", "status": "needs_action"}])})
    fake.states = [s if s["entity_id"] != "todo.shopping_list" else
                   {**s, "attributes": {**s["attributes"], "supported_features": 7}} for s in fake.states]
    svc.ha.ws = fake.ws
    with pytest.raises(hs.Refused, match="cannot be put in another order"):
        svc.move_item("household", "shopping", "bread", to="top")
    svc, fake = lists_service({"todo.shopping_list": ("Shopping list", [
        {"summary": "Peas", "status": "needs_action"}, {"summary": "Bread", "status": "needs_action"}])})
    with pytest.raises(hs.Refused, match="cannot be moved here"):           # no websocket: nothing changed
        svc.move_item("household", "shopping", "bread", to="top")
    def broken(url, token, commands):
        raise ValueError("Home Assistant refused todo/item/move")
    svc.ha.ws = broken
    with pytest.raises(hs.Refused, match="did not move it"):
        svc.move_item("household", "shopping", "bread", to="top")
    assert [i["summary"] for i in fake.lists["todo.shopping_list"]] == ["Peas", "Bread"]


# ── creating lists (admin login, local_todo config flow) ─────────────────────

ADMIN = "admin-secret-token"


class FakeFlowHA(FakeTodoHA):
    """Also answers Home Assistant's config-flow API, as an admin would. A new Local To-do list
    shows up in /api/states after ``appear_after`` reads of the states."""

    def __init__(self, lists, appear_after=0, abort=""):
        super().__init__(lists)
        self.appear_after, self.abort = appear_after, abort
        self.pending, self.flows = None, {}

    def __call__(self, method, url, headers, body):
        path = "/" + url.split("/", 3)[3]
        token = headers["Authorization"][7:]
        if "/api/config/config_entries/flow" in path:
            assert token == ADMIN                          # only the admin login creates lists
            self.calls.append((method, path, headers, json.loads(body) if body else None))
            if self.status != 200:
                return self.status, b""
            data = json.loads(body) if body else {}
            if path == "/api/config/config_entries/flow":
                assert data["handler"] == "local_todo"
                self.flows["f1abc"] = True
                return 200, json.dumps({"type": "form", "flow_id": "f1abc", "handler": "local_todo",
                                        "step_id": "user", "data_schema": [{"name": "todo_list_name"}]}).encode()
            flow_id = path.rsplit("/", 1)[1]
            if method == "DELETE":
                self.flows.pop(flow_id, None)
                return 200, b"null"
            if self.abort:
                return 200, json.dumps({"type": "abort", "flow_id": flow_id, "reason": self.abort}).encode()
            self.flows.pop(flow_id)
            name = data["todo_list_name"]
            eid = "todo." + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
            self.lists[eid] = []
            self.pending = {"entity_id": eid, "state": "0",
                            "attributes": {"friendly_name": name, "supported_features": 127}}
            return 200, json.dumps({"type": "create_entry", "flow_id": flow_id, "title": name,
                                    "result": {"entry_id": "e1"}}).encode()
        assert token != ADMIN                              # nothing else ever uses the admin login
        if path == "/api/states" and self.pending:
            if self.appear_after <= 0:
                self.states = self.states + [self.pending]
                self.pending = None
            self.appear_after -= 1
        return super().__call__(method, url, headers, body)


def creating(lists=None, admin=True, **kw):
    fake = FakeFlowHA(lists if lists is not None else {"todo.example_list": ("Shopping list", [])}, **kw)
    logs, clock = [], [1000.0]
    svc = hs.Service(hs.HomeAssistant("http://ha.example:8123", "ha-token", http=fake),
                     {"household": {"token": "tok", "domains": ["todo"], "exclude": []}},
                     log=logs.append, sleep=lambda s: None, clock=lambda: clock[0],
                     lists_admin=hs.ListMaker("http://ha.example:8123", ADMIN, http=fake) if admin else None)
    return svc, fake, logs, clock


def flow_calls(fake):
    return [(c[0], c[1], c[3]) for c in fake.calls if "config_entries" in c[1]]


def test_create_list_runs_the_flow_and_add_items_works_at_once():
    svc, fake, logs, _ = creating()
    got = svc.create_list("household", "  Wedding  ")
    assert got == {"list": "Wedding", "kind": "shared", "id": "todo.wedding", "created": True}
    assert flow_calls(fake) == [
        ("POST", "/api/config/config_entries/flow", {"handler": "local_todo", "show_advanced_options": False}),
        ("POST", "/api/config/config_entries/flow/f1abc", {"todo_list_name": "Wedding"})]
    assert svc.add_items("household", "wedding", ["Rings"])["added"] == ["Rings"]   # no cache to wait for
    assert "house: household created list Wedding" in logs
    assert not any(ADMIN in m for m in logs) and ADMIN not in json.dumps(got)


def test_create_list_waits_for_the_new_list_to_appear():
    svc, fake, _, _ = creating(appear_after=3)
    assert svc.create_list("household", "Garden & DIY")["id"] == "todo.garden_diy"
    svc, fake, logs, _ = creating(appear_after=100)       # never seen by the non-admin login
    got = svc.create_list("household", "Garden")
    assert got["created"] is True and "id" not in got and "not showing up" in got["note"]
    assert any("cannot see it" in m for m in logs)


def test_create_list_gives_back_a_list_that_exists():
    svc, fake, _, _ = creating({"todo.example_list": ("Wedding", []), "todo.example_todo": ("To-do", [])})
    for name in ("wedding", "WEDDING ", "the wedding list", "Wedding  list"):
        assert svc.create_list("household", name) == {"list": "Wedding", "kind": "shared", "id": "todo.example_list",
                                                      "already_existed": True}
    assert svc.create_list("household", "todo")["id"] == "todo.example_todo"
    assert flow_calls(fake) == []
    # An existing name needs no admin login either.
    svc, _, _, _ = creating({"todo.example_list": ("Wedding", [])}, admin=False)
    assert svc.create_list("household", "Wedding")["already_existed"] is True


def test_create_list_checks_the_name():
    svc, fake, _, _ = creating()
    for bad in ("", "   ", "x" * 41, "Groceries; rm -rf", "a/b", "<b>", "new\x00list", "under_score", None):
        with pytest.raises(hs.Refused):
            svc.create_list("household", bad)
    assert flow_calls(fake) == []
    assert svc.create_list("household", "Béla's presents")["list"] == "Béla's presents"
    assert svc.create_list("household", "x" * 40)["created"] is True
    svc, _, _, _ = creating()
    svc.agents["household"]["domains"] = ["light"]
    with pytest.raises(hs.Refused, match="not set up"):
        svc.create_list("household", "Wedding")


def test_create_list_without_the_admin_file_says_how_to_turn_it_on():
    svc, fake, _, _ = creating(admin=False)
    with pytest.raises(hs.Refused, match="needs Home Assistant admin access.*docs/house.md"):
        svc.create_list("household", "Wedding")
    answer = hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/call",
                                              "params": {"name": "create_list", "arguments": {"name": "Wedding"}}})
    assert answer["result"]["isError"] and "admin access" in answer["result"]["content"][0]["text"]


def test_create_list_rate_limit():
    svc, _, _, clock = creating()
    for n in range(5):
        svc.create_list("household", f"List {n}")
    with pytest.raises(hs.Refused, match="5 lists today"):
        svc.create_list("household", "List 5")
    assert svc.create_list("household", "List 1")["already_existed"] is True    # existing ones still answer
    clock[0] += 86401
    assert svc.create_list("household", "List 5")["created"] is True


def test_create_list_when_home_assistant_says_no():
    svc, fake, _, _ = creating(abort="single_instance_allowed")
    with pytest.raises(hs.Refused, match="did not make the list"):
        svc.create_list("household", "Wedding")
    assert flow_calls(fake)[-1][0] == "DELETE"            # the half-done flow is cleaned up
    fake.status = 401
    with pytest.raises(hs.Refused):
        svc.create_list("household", "Wedding")
    maker = hs.ListMaker("http://ha.example:8123", ADMIN, http=lambda *a: (401, b""))
    with pytest.raises(hs.Refused, match="admin login") as e:
        maker.create("Wedding")
    assert ADMIN not in str(e.value)
    assert not hasattr(maker, "states") and not hasattr(maker, "service")   # the admin login does nothing else


def test_create_list_is_offered_with_the_lists():
    svc, _, _, _ = creating()
    names = [t["name"] for t in hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/list"})["result"]["tools"]]
    assert "create_list" in names
    svc, _ = service(domains=("light",))
    names = [t["name"] for t in hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/list"})["result"]["tools"]]
    assert "create_list" not in names


def test_create_list_over_real_http():
    """The real urllib transport against a fake Home Assistant HTTP server."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    fake = FakeFlowHA({"todo.example_list": ("Shopping list", [])})

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _any(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if n else None
            status, raw = fake(self.command, "http://ha.example:8123" + self.path, dict(self.headers), body)
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        do_GET = do_POST = do_DELETE = _any

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}"
        svc = hs.Service(hs.HomeAssistant(url, "ha-token"),
                         {"household": {"token": "tok", "domains": ["todo"], "exclude": []}},
                         log=lambda m: None, sleep=lambda s: None, lists_admin=hs.ListMaker(url, ADMIN))
        assert svc.create_list("household", "Wedding") == {"list": "Wedding", "kind": "shared", "id": "todo.wedding", "created": True}
        assert svc.add_items("household", "Wedding", ["Rings"])["added"] == ["Rings"]
    finally:
        server.shutdown()


def test_admin_settings_are_optional_and_go_only_to_the_service(tmp_path):
    env = write_settings(tmp_path, "HA_URL=http://192.0.2.10\nHA_TOKEN=ha-secret\n")
    assert hh.ha_admin_settings(env) == {}
    admin = tmp_path / "logos" / "home-assistant-admin"
    admin.write_text("HA_URL=http://192.0.2.10\nHA_TOKEN=admin-secret\n")
    admin.chmod(0o644)
    with pytest.raises(hh.HouseError, match="chmod 600"):
        hh.ha_admin_settings(env)
    agents = {"household": {"name": "household", "house": {"enabled": True, "domains": ["todo"]}}}
    rt = FakeRuntime(env, agents, {"logos-home-household": "LOGOS_HOUSE_TOKEN=tok\n"})
    assert hh.HouseHost(rt).up() is True                 # a broken admin file leaves the rest working
    assert "ha_admin_token" not in json.loads([i for i in rt.inputs if i][0])
    admin.chmod(0o600)
    assert hh.ha_admin_settings(env) == {"url": "http://192.0.2.10", "token": "admin-secret"}
    rt = FakeRuntime(env, agents, {"logos-home-household": "LOGOS_HOUSE_TOKEN=tok\n"})
    assert hh.HouseHost(rt).up() is True
    cfg = json.loads([i for i in rt.inputs if i][0])
    assert cfg["ha_admin_token"] == "admin-secret" and cfg["ha_token"] == "ha-secret"
    assert not any("admin-secret" in part for c in rt.calls for part in c)   # never on a command line


def test_a_light_can_be_named_with_its_room():
    # "kitchen counter": a lamp outside the Hue room, whose name lacks the room (its entity id has it)
    states = STATES + [light("light.kitchen_counter_light_1", "Counter Light 1"), light("light.lounge_corner_1", "Corner Light 1"),
                       light("light.lounge_corner_2", "Corner Light 2")]
    h = service(FakeHA(states))[0].house("household")
    for said in ("kitchen counter", "the kitchen counter light", "counter"):
        assert h.resolve_lights([said]) == ["light.kitchen_counter_light_1"], said
    assert h.resolve_lights(["kitchen"]) == ["light.kitchen_kitchen"]
    with pytest.raises(Exception, match="several"):
        h.resolve_lights(["lounge corner"])
    with pytest.raises(Exception, match="no light or room"):
        h.resolve_lights(["garage counter"])


# ── rooms are Home Assistant's areas ─────────────────────────────────────────

AREA_STATES = STATES + [light("light.kitchen_counter", "Counter Light 1"), light("light.speaker_led_ring", "Speaker LED Ring"),
                        light("light.spare", "Spare")]


def registry():
    areas = {"light.kitchen_spot_1": "Kitchen", "light.kitchen_spot_2": "Kitchen", "light.kitchen_counter": "Kitchen",
             "light.speaker_led_ring": "Flat"}
    return {e: {"area": a, "platform": "esphome" if "ring" in e else "hue", "hidden": False} for e, a in areas.items()}


def area_service(ws=None):
    fake = FakeHA(AREA_STATES)
    ha = hs.HomeAssistant("http://192.0.2.10", "ha-token", http=fake, ws=ws, log=lambda m: None)
    if ws is None:
        ha.registry = registry
    svc = hs.Service(ha, {"household": {"token": "tok", "domains": ["light", "scene"], "exclude": []}},
                     log=lambda m: None, sleep=lambda s: None)
    return svc, fake


def test_a_room_is_an_area_and_a_whole_hue_room_is_still_sent_as_one():
    svc, fake = area_service()
    rooms = {r["room"]: r for r in svc.list_lights("household")["rooms"]}
    assert [l["name"] for l in rooms["Kitchen"]["lights"]] == ["Counter Light 1", "Spotlight 1", "Spotlight 2"]
    assert "Flat" not in rooms and "LED Ring" not in json.dumps(svc.list_lights("household"))
    svc.set_lights("household", ["kitchen"], False)
    assert fake.services()[-1][1]["entity_id"] == ["light.kitchen_kitchen", "light.kitchen_counter"]
    svc.set_lights("household", ["Spotlight 1"], False)                 # one lamp stays one lamp
    assert fake.services()[-1][1]["entity_id"] == ["light.kitchen_spot_1"]
    svc.set_lights("household", ["everything"], False)
    sent = fake.services()[-1][1]["entity_id"]
    assert "light.kitchen_counter" in sent and "light.spare" in sent and "light.speaker_led_ring" not in sent
    assert "light.kitchen_spot_1" not in sent and len(sent) == len(set(sent))


def test_without_the_areas_the_light_groups_are_the_rooms():
    def broken(*a):
        raise OSError("no websocket")

    svc, fake = area_service(ws=broken)
    svc.set_lights("household", ["kitchen"], False)
    assert fake.services()[-1][1]["entity_id"] == ["light.kitchen_kitchen"]


def test_entity_areas_prefers_the_entitys_own_area():
    got = hs.entity_areas([{"area_id": "k", "name": "Kitchen"}, {"area_id": "h", "name": "Hall"}],
                          [{"entity_id": "light.a", "device_id": "d"}, {"entity_id": "light.b", "device_id": "d", "area_id": "h"}],
                          [{"id": "d", "area_id": "k"}])
    assert got["light.a"]["area"] == "Kitchen" and got["light.b"]["area"] == "Hall"


def test_the_websocket_reader_against_a_stand_in():
    import socket, struct, threading

    server = socket.create_server(("127.0.0.1", 0))
    big = [{"n": "x" * 70000}]

    def serve():
        c, _ = server.accept()
        f = c.makefile("rb")
        while f.readline() not in (b"\r\n", b""):
            pass
        c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\r\n")

        def send(obj, opcode=1):
            data = json.dumps(obj).encode()
            n = len(data)
            head = bytes([0x80 | opcode]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n)
                                             if n < 65536 else bytes([127]) + struct.pack(">Q", n))
            c.sendall(head + data)

        def recv():
            while True:
                first, second = f.read(2)
                n = second & 0x7F
                if n == 126:
                    n = struct.unpack(">H", f.read(2))[0]
                mask, data = f.read(4), f.read(n)
                if first & 0x0F == 1:
                    return json.loads(bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

        send({"type": "auth_required"})
        assert recv() == {"type": "auth", "access_token": "t" * 200}
        send({"type": "auth_ok"})
        for result in ([1], big):
            m = recv()
            seen.append(m)
            send({}, opcode=9)                       # a ping in between
            send({"id": m["id"], "type": "result", "success": True, "result": result})
        # Wait for the reader to hang up before closing: closing with its pong still unread makes the
        # kernel send a reset, which can throw away the big result before the reader has it (flaky).
        c.settimeout(5)
        try:
            while f.read(4096):
                pass
        except OSError:
            pass
        c.close()

    seen = []
    t = threading.Thread(target=serve, daemon=True)
    t.start()
    move = {"type": "todo/item/move", "entity_id": "todo.x", "uid": "u1"}     # a whole command, not only a type
    got = hs.ws_commands(f"http://127.0.0.1:{server.getsockname()[1]}", "t" * 200, ["a/list", move], timeout=5)
    assert got == [[1], big]
    assert seen == [{"id": 1, "type": "a/list"}, {**move, "id": 2}]
    t.join(5)
    server.close()
