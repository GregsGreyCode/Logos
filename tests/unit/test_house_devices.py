"""The home's other devices through the house service (19 Dec): the machine's own config (off git), what counts as a
device, its controls and the values they take, the calls sent, the refusals, the Permissions cell and its levels, and that
a machine without the file is exactly as before. Names and ids are placeholders; Home Assistant is a fake."""
import copy
import json
import os

import pytest

from gateway import house_host, house_service as hs, permission_table as pt, permissions as p
from tests.unit import test_fast_home as tf

TOOLS = ["list_devices", "control_device"]


def st(eid, state, **a):
    return {"entity_id": eid, "state": state, "attributes": a}


STATES = [
    st("humidifier.dry", "on", friendly_name="Dryer box", min_humidity=30, max_humidity=80, humidity=50, supported_features=0),
    st("fan.dry", "on", friendly_name="Dryer box", percentage=100, supported_features=49),
    st("switch.dry_lock", "off", friendly_name="Dryer box Child lock"),
    st("select.dry_timer", "cancel", friendly_name="Dryer box Countdown", options=["cancel", "1h", "2h"]),
    st("sensor.dry_rh", "47", friendly_name="Dryer box Humidity", unit_of_measurement="%"),
    st("binary_sensor.dry_tank", "on", friendly_name="Dryer box Tank full", device_class="problem"),
    st("binary_sensor.dry_motor", "off", friendly_name="Dryer box Motor fault", device_class="problem"),
    st("button.dry_reset", "unknown", friendly_name="Dryer box Reset"),
    st("number.dry_hidden", "1", friendly_name="Dryer box Secret", min=0, max=9),
    st("select.dry_debug", "a", friendly_name="Dryer box Debug", options=["a", "b"]),
    st("media_player.tv", "playing", friendly_name="Telly", supported_features=1 | 4 | 8 | 128 | 256 | 2048 | 16384,
       volume_level=0.2, is_volume_muted=False, source="TV", source_list=["TV", "HDMI"]),
    st("media_player.voice", "idle", friendly_name="Voice", supported_features=4, volume_level=0.5),
    st("switch.voice_mute", "off", friendly_name="Voice Mute"),
    st("assist_satellite.voice", "idle"),
    st("fan.heater", "off", friendly_name="Heater", supported_features=49), st("climate.heater", "heat"),
    st("vacuum.robot", "docked"), st("fan.robot", "on", friendly_name="Robot", supported_features=49),
    st("switch.freezer", "on", friendly_name="Freezer plug"),
    st("fan.gone", "unavailable", friendly_name="Attic fan", supported_features=49),
]
ON = {"dry": "dry", "tv": "tv", "voice": "voice", "heater": "heater", "robot": "robot", "freezer": "freezer", "gone": "gone"}
NAMES = {"dry": "Dryer box", "tv": "Telly", "voice": "Voice", "heater": "Heater", "robot": "Robot", "freezer": "Freezer plug",
         "gone": "Attic &quot;fan&quot;"}


def ws(url, token, types):
    rows = []
    for s in STATES:
        eid = s["entity_id"]
        dev = ON[eid.split(".")[1].split("_")[0]]
        rows.append({"entity_id": eid, "device_id": dev, "hidden_by": "user" if "hidden" in eid else None,
                     "entity_category": "diagnostic" if "debug" in eid else "config" if "lock" in eid else None})
    return [[{"area_id": "b", "name": "Bedroom"}], rows, [{"id": d, "area_id": "b", "name": "factory " + d, "name_by_user": n}
                                                         for d, n in NAMES.items()]]


class HA:
    def __init__(self, deaf=False):
        self.states, self.calls, self.deaf = copy.deepcopy(STATES), [], deaf

    def __call__(self, method, url, headers, body):
        if url.endswith("/api/states"):
            return 200, json.dumps(self.states).encode()
        data = json.loads(body)
        name = url.split("/api/services/")[1]
        self.calls.append((name, data))
        s = next(s for s in self.states if s["entity_id"] == data["entity_id"])
        if not self.deaf:
            verb = name.split("/")[1]
            if verb in ("turn_on", "turn_off"):
                s["state"] = verb[5:]
            elif verb == "select_option":
                s["state"] = data["option"]
            elif verb == "volume_mute":
                s["attributes"]["is_volume_muted"] = data["is_volume_muted"]
            else:
                s["attributes"].update({k: v for k, v in data.items() if k != "entity_id"})
        return 200, b"[]"


def definition(name, domains, role=None, owners=("alex",)):
    return {"name": name, "display_name": name, "owners": list(owners), **({"role": role} if role else {}),
            "house": {"enabled": True, "domains": domains}, "model": {"provider": "lmstudio", "default": "m"}}


AGENTS = {"alex": definition("alex", ["light", "device"]), "robin": definition("robin", ["light"], owners=("robin",)),
          "household": definition("household", ["light", "device"], "household", ("alex", "robin"))}
TOKENS = {n: "tok-" + n for n in AGENTS}


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def set_up(env, data=None, mode=0o600):
    folder = house_host.config_dir(env)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / house_host.DEVICES_FILE
    path.write_text(data if isinstance(data, str) else json.dumps(data or {"devices": "all"}))
    os.chmod(path, mode)


def config(env):
    levels = house_host.table_levels(env)
    return house_host.service_config(AGENTS, TOKENS, {"url": "http://192.0.2.10", "token": "t"}, None, levels,
                                     {n: house_host.dashboard_token(env, n) for n in levels},
                                     devices=house_host.devices_config(env))


def service(env, ha=None):
    ha = ha or HA()
    c = config(env)
    return hs.Service(hs.HomeAssistant("http://192.0.2.10", "t", http=ha, ws=ws), c["agents"], log=lambda m: None,
                      sleep=lambda s: None, devices=c.get("devices")), ha


def call(svc, agent, tool, **args):
    out = hs.handle_rpc(svc, agent, {"id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})
    if out.get("error"):
        return "error", out["error"]["message"]
    text = out["result"]["content"][0]["text"]
    return ("refused", text) if out["result"]["isError"] else ("ok", json.loads(text))


def tools(svc, agent):
    return [t["name"] for t in hs.handle_rpc(svc, agent, {"id": 1, "method": "tools/list"})["result"]["tools"]]


def lower(env, agent, level):
    data = pt.load(env, "household")
    pt.put(data, agent, "devices.other", level, "tell", "robin")
    pt.save(env, "household", data)


def test_without_the_file_nothing_changes(env):
    svc, ha = service(env)
    c = config(env)
    assert "devices" not in c and all("device" not in a["domains"] for a in c["agents"].values())
    assert not house_host.has_devices(AGENTS["alex"], env) and not set(TOOLS) & set(tools(svc, "alex"))
    assert call(svc, "alex", "control_device", device="Telly", control="power", value="off")[0] == "error"
    assert not ha.calls


@pytest.mark.parametrize("bad", ["{", "[]", '{"devices": "some"}', '{"devices": [1]}', '{"devices": "all", "extra": 1}', '{}',
                                 '{"devices": "all", "exclude": "Telly"}'])
def test_a_file_with_a_mistake_turns_them_off_whole(env, bad):
    set_up(env, bad)
    assert house_host.devices_config(env) is None
    set_up(env, {"devices": "all"}, mode=0o644)
    assert house_host.devices_config(env) is None


def test_what_is_a_device(env):
    set_up(env)
    svc, _ = service(env)
    got = {d["name"]: d for d in call(svc, "alex", "list_devices")[1]["devices"]}
    # No heater (climate), no robot (vacuum), no plain plug (Settings > Switches and plugs).
    assert set(got) == {"Dryer box", "Telly", "Voice", 'Attic "fan"'}
    d = got["Dryer box"]
    assert d["room"] == "Bedroom" and d["readings"] == {"humidity": "47 %"} and d["problems"] == ["tank full"]
    assert d["now"] == {"power": "on", "target humidity": 50, "fan speed": 100, "child lock": "off", "countdown": "cancel"}
    assert got["Voice"]["now"] == {"volume": 50} and got['Attic "fan"']["state"] == "not reachable"
    full = {c["control"]: c["takes"] for c in call(svc, "alex", "list_devices", device="the dryer box")[1]["controls"]}
    assert full == {"power": "on or off", "target humidity": "30 to 80", "fan speed": "1 to 100", "child lock": "on or off",
                    "countdown": ["cancel", "1h", "2h"]}


def test_the_machines_lists_hold(env):
    set_up(env, {"devices": "all", "exclude": ["telly", "select.dry_timer"]})
    svc, ha = service(env)
    assert "Telly" not in [d["name"] for d in call(svc, "alex", "list_devices")[1]["devices"]]
    assert call(svc, "alex", "control_device", device="Telly", control="power", value="off")[0] == "refused"
    assert call(svc, "alex", "control_device", device="Dryer box", control="countdown", value="1h")[0] == "refused"
    set_up(env, {"devices": ["Telly", "Heater", "Robot"]})
    svc, _ = service(env)
    assert [d["name"] for d in call(svc, "alex", "list_devices")[1]["devices"]] == ["Telly"] and not ha.calls


@pytest.mark.parametrize("device, control, value, sent, data", [
    ("Dryer box", "power", "off", "humidifier/turn_off", {}),
    ("dryer box", "Target humidity", "45%", "humidifier/set_humidity", {"humidity": 45}),
    ("Dryer box", "fan speed", 50, "fan/set_percentage", {"percentage": 50}),
    ("Dryer box", "child lock", True, "switch/turn_on", {}),
    ("Dryer box", "countdown", "2H", "select/select_option", {"option": "2h"}),
    ("Telly", "volume", "15", "media_player/volume_set", {"volume_level": 0.15}),
    ("Telly", "mute", "on", "media_player/volume_mute", {"is_volume_muted": True}),
    ("Telly", "playback", "pause", "media_player/media_pause", {}),
    ("Telly", "source", "hdmi", "media_player/select_source", {"source": "HDMI"}),
    ("Telly", "power", "off", "media_player/turn_off", {}),
])
def test_a_change_sends_one_checked_call(env, device, control, value, sent, data):
    set_up(env)
    svc, ha = service(env)
    kind, out = call(svc, "alex", "control_device", device=device, control=control, value=value, room="bedroom")
    assert kind == "ok" and "note" not in out, out
    [(name, body)] = ha.calls
    body.pop("entity_id")
    assert (name, body) == (sent, data) and tuple(name.split("/")) in hs.SERVICES


@pytest.mark.parametrize("device, control, value", [
    ("Dryer box", "target humidity", "81"), ("Dryer box", "target humidity", "nan"), ("Dryer box", "target humidity", "dry"),
    ("Dryer box", "target humidity", True), ("Dryer box", "fan speed", 0), ("Dryer box", "power", "toggle"),
    ("Dryer box", "countdown", "9h"), ("Dryer box", "secret", "2"), ("Dryer box", "debug", "b"), ("Dryer box", "reset", "on"),
    ("Voice", "mute", "on"), ("Heater", "power", "on"), ("Robot", "power", "off"), ("Freezer plug", "power", "off"),
    ("switch.freezer", "power", "off"), ("Attic fan", "power", "on"), ("", "power", "on"), ("Nothing", "power", "on")])
def test_anything_else_is_refused_and_nothing_is_sent(env, device, control, value):
    set_up(env)
    svc, ha = service(env)
    assert call(svc, "alex", "control_device", device=device, control=control, value=value)[0] == "refused"
    assert not ha.calls


def test_a_change_not_shown_yet_is_said_as_sent_only(env):
    set_up(env)
    svc, ha = service(env, HA(deaf=True))
    kind, out = call(svc, "alex", "control_device", device="Dryer box", control="target humidity", value="45")
    assert kind == "ok" and out["now"] == 50 and "not that it is done" in out["note"] and len(ha.calls) == 1


def test_home_assistant_lost_after_the_change_is_not_answered_as_not_done(env):
    set_up(env)

    class Lost(HA):
        def __call__(self, method, url, headers, body):
            return (0, b"") if self.calls else super().__call__(method, url, headers, body)
    svc, ha = service(env, Lost())
    kind, out = call(svc, "alex", "control_device", device="Dryer box", control="power", value="off")
    assert kind == "ok" and "note" in out and len(ha.calls) == 1


def test_the_cell_and_its_levels(env):
    g = lambda: {ab["id"]: ab["cells"] for a in p.derive(AGENTS, sorted(AGENTS), env, levels=pt.overrides(env))["areas"]
                 for ab in a["abilities"]}["devices.other"]
    assert g()["alex"]["level"] == "none" and g()["alex"]["note"] == "not set up"
    set_up(env)
    assert g()["alex"]["level"] == "tell" and g()["robin"]["level"] == "none"
    svc, _ = service(env)
    assert set(TOOLS) <= set(tools(svc, "alex")) and not set(TOOLS) & set(tools(svc, "robin"))
    assert call(svc, "robin", "list_devices")[0] == "error"
    lower(env, "alex", "read")
    svc, ha = service(env)
    assert g()["alex"]["level"] == "read" and config(env)["agents"]["alex"]["levels"] == {"device": "read"}
    assert call(svc, "alex", "list_devices")[0] == "ok" and "control_device" not in tools(svc, "alex")
    kind, text = call(svc, "alex", "control_device", device="Telly", control="power", value="off")
    assert kind == "refused" and text.endswith(hs.DEVICES_LOOK_ONLY)
    assert call(svc, "household", "control_device", device="Telly", control="power", value="off")[0] == "ok"
    lower(env, "alex", "none")
    svc, ha = service(env)
    for tool in TOOLS:
        kind, text = call(svc, "alex", tool, device="Telly", control="power", value="off")
        assert kind == "refused" and text.endswith(hs.DEVICES_OFF)
    assert not ha.calls


def test_the_boundary_the_definitions_and_the_soul_name_it():
    import yaml
    for file in ("infra/agent-image/boundary.yaml", "infra/agent-image/policy.yaml"):
        assert "list_devices, control_device" in (tf.REPO / file).read_text(), file
    for file in ("agents/household.yaml", "agents/examples/person.yaml"):
        assert "device" in yaml.safe_load((tf.REPO / file).read_text())["house"]["domains"], file
    soul = (tf.REPO / "souls" / "_shared" / "devices.md").read_text()
    assert all(w in soul for w in TOOLS + ["asks you directly", "from memory"])
    assert tuple(TOOLS) == house_host.DEVICE_TOOLS
