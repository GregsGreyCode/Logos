"""The robot vacuum through the house service (4 Dec): the machine's own config (off git), the three tools, what
each word sends, rooms and presets by name, renamed and hidden rooms, the refusals, the Permissions cell and its
levels, the allow-list, and that a machine with no robot set up is exactly as before. Every name, number and entity
id is a placeholder; Home Assistant is a fake that remembers what it was told and never runs anything."""
import copy
import json
import os

import pytest

from gateway import house_host, house_service as hs
from gateway import permission_table as pt, permissions as p
from tests.unit import test_fast_home as tf

ROBOT = "vacuum.example_robot"
MAP = "select.example_robot_switch_map"
ROOMS = [{"id": 1, "name": "Kitchen"}, {"id": 2, "name": "Hall"}, {"id": 3, "name": "Room 3"},
         {"id": 4, "name": "Room 4"}, {"id": 5, "name": "Living Room"}]
STATES = tf.STATES + [
    {"entity_id": ROBOT, "state": "docked",
     "attributes": {"friendly_name": "Example robot", "rooms": ROOMS, "active_room_ids": [], "task_status": "Completed"}},
    {"entity_id": MAP, "state": "Map (ID: 1)", "attributes": {}},
    {"entity_id": "sensor.example_robot_battery", "state": "87", "attributes": {}},
    {"entity_id": "sensor.example_robot_task_status", "state": "Completed", "attributes": {}},
    {"entity_id": "sensor.example_robot_dock_status", "state": "Idle", "attributes": {}},
    {"entity_id": "sensor.example_robot_error_message", "state": "unknown", "attributes": {}},
    {"entity_id": "vacuum.example_other_robot", "state": "docked", "attributes": {"friendly_name": "Another robot", "rooms": ROOMS}},
]
# Room 3 is really the study; room 4 is not a room at all.
ROBOT_FILE = {"entity": ROBOT, "room_names": {"3": "Study"}, "hide_rooms": [4],
              "presets": {"After dinner": {"rooms": ["Kitchen", "Hall"], "mode": "hoover",
                                           "description": "Crumbs after a meal."},
                          "Upstairs": {"rooms": ["Study", 5]}}}


class HA(tf.HA):
    """As the quick commands' fake; a call to the robot is written down and changes only what the fake says of it."""

    def __init__(self, states=STATES):
        super().__init__(states)

    def robot(self, **change):
        s = next(s for s in self.states if s["entity_id"] == ROBOT)
        s["attributes"].update(change.pop("attributes", {}))
        s.update(change)
        return s

    def __call__(self, method, url, headers, body):
        if "/api/services/vacuum/" in url:
            data = json.loads(body)
            self.calls.append((url.split("/api/services/")[1], data))
            self.robot(state={"send_command": "cleaning", "pause": "paused", "start": "cleaning", "stop": "idle",
                              "return_to_base": "returning"}[url.rsplit("/", 1)[1]])
            return 200, b"[]"
        return super().__call__(method, url, headers, body)


ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"],
        "house": {"enabled": True, "domains": ["light", "scene", "vacuum"]}, "model": {"provider": "lmstudio", "default": "m"}}
ROBIN = {"name": "robin", "display_name": "Robin's agent", "owners": ["robin"],
         "house": {"enabled": True, "domains": ["light", "scene"]}, "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["alex", "robin"],
             "house": {"enabled": True, "domains": ["light", "scene", "vacuum"]}, "model": {"provider": "lmstudio", "default": "m"}}
AGENTS = {"alex": ALEX, "robin": ROBIN, "household": HOUSEHOLD}
HAS = {"url": "http://192.0.2.10", "token": "ha-token"}
TOKENS = {"alex": "tok-alex", "robin": "tok-robin", "household": "tok-house"}
TOOLS = ["vacuum_status", "clean_rooms", "vacuum_control"]


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def set_up(env, data=ROBOT_FILE, mode=0o600):
    """Write the machine's robot file, as the Household Admin would by hand."""
    folder = house_host.config_dir(env)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / house_host.VACUUM_FILE
    path.write_text(data if isinstance(data, str) else json.dumps(data))
    os.chmod(path, mode)
    return path


def config(env, agents=AGENTS):
    levels = house_host.table_levels(env)
    return house_host.service_config(agents, TOKENS, HAS, None, levels,
                                     {n: house_host.dashboard_token(env, n) for n in levels},
                                     house_host.ticked_switches(env), "settings-token", None,
                                     house_host.vacuum_config(env))


def service(env, ha=None):
    """The service as the host would start it, from the machine's files."""
    ha = ha or HA()
    c = config(env)
    svc = hs.Service(hs.HomeAssistant(HAS["url"], HAS["token"], http=ha, ws=tf.ws), c["agents"], log=lambda m: None,
                     sleep=lambda s: None, settings_token=c.get("settings_token") or "", vacuum=c.get("vacuum"))
    return svc, ha


def call(svc, agent, tool, args=None, person=False):
    out = hs.handle_rpc(svc, agent, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": tool, "arguments": args or {}}}, person)
    if out.get("error"):
        return "error", out["error"]["message"]
    text = out["result"]["content"][0]["text"]
    return ("refused", text) if out["result"]["isError"] else ("ok", json.loads(text))


def tools(svc, agent):
    return [t["name"] for t in hs.handle_rpc(svc, agent, {"id": 1, "method": "tools/list"})["result"]["tools"]]


def sent(ha):
    return [c for c in ha.calls if c[0].startswith("vacuum/")]


def lower(env, agent, level):
    data = pt.load(env, "household")
    pt.put(data, agent, "devices.vacuum", level, "tell", "robin")
    pt.save(env, "household", data)


def cells(out):
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}


def clean(svc, rooms, mode=None, agent="alex"):
    return call(svc, agent, "clean_rooms", {"rooms": rooms, **({"mode": mode} if mode else {})})


# ── no robot set up on the machine: exactly as before ─────────────────────────────────────

def test_with_no_robot_file_the_config_and_the_tools_are_as_before(env):
    """`vacuum` in a definition changes nothing until the machine has a robot: byte for byte the old config."""
    without = {n: {**a, "house": {**a["house"], "domains": [d for d in a["house"]["domains"] if d != "vacuum"]}}
               for n, a in AGENTS.items()}
    old = house_host.service_config(without, TOKENS, HAS, None, {}, {}, [], "settings-token")
    new = config(env)
    assert json.dumps(new, indent=1, sort_keys=True) == json.dumps(old, indent=1, sort_keys=True)
    assert "vacuum" not in new and all("vacuum" not in a["domains"] for a in new["agents"].values())
    svc, ha = service(env)
    assert svc.vacuum is None and not set(TOOLS) & set(tools(svc, "alex"))
    for tool, args in (("vacuum_status", {}), ("clean_rooms", {"rooms": ["Kitchen"]}), ("vacuum_control", {"action": "stop"})):
        assert call(svc, "alex", tool, args) == ("error", f"unknown tool: {tool}")
    assert not sent(ha)
    assert not house_host.has_vacuum(ALEX, env) and house_host.vacuum_notes(env) == ""
    # A lowered cell with no robot leaves nothing in the config either.
    lower(env, "alex", "read")
    assert "levels" not in config(env)["agents"]["alex"]


def test_the_service_itself_has_no_robot_without_its_config(env):
    """Even an agent whose entry names the domain gets nothing from a service started without a robot."""
    svc = hs.Service(hs.HomeAssistant(HAS["url"], HAS["token"], http=HA()),
                     {"alex": {"token": "t", "domains": ["light", "vacuum"], "exclude": []}}, log=lambda m: None)
    assert not set(TOOLS) & set(tools(svc, "alex"))
    with pytest.raises(hs.Refused) as e:
        svc.clean_rooms("alex", ["Kitchen"])
    assert str(e.value) == hs.VACUUM_NOT_SET_UP


@pytest.mark.parametrize("bad", [
    "not json", "[]", {"entity": "light.example"}, {"entity": ROBOT, "surprise": 1},
    {"entity": ROBOT, "hide_rooms": ["kitchen"]}, {"entity": ROBOT, "room_names": {"x": "Study"}},
    {"entity": ROBOT, "room_names": {"3": ""}}, {"entity": ROBOT, "presets": {"Everywhere": {"rooms": ["Kitchen"]}}},
    {"entity": ROBOT, "presets": {"Tidy": {"rooms": []}}}, {"entity": ROBOT, "presets": {"Tidy": {"rooms": ["Hall"], "mode": "Max"}}},
    {"entity": ROBOT, "presets": {"Tidy": {"rooms": ["Hall"], "command": "x"}}},
    {"entity": ROBOT, "map_select": "sensor.example"}, {"entity": ROBOT, "sensors": {"battery": "switch.example"}},
    {"entity": ROBOT + "; rm"},
])
def test_a_file_with_a_mistake_turns_the_robot_off_whole(env, bad):
    set_up(env, bad)
    assert house_host.vacuum_config(env) is None and house_host.vacuum_problem(env)
    assert "vacuum" not in config(env)
    svc = hs.Service(hs.HomeAssistant(HAS["url"], HAS["token"], http=HA()), {"alex": {"token": "t", "domains": ["vacuum"]}},
                     log=lambda m: None, vacuum=bad if isinstance(bad, dict) else None)
    assert svc.vacuum is None


def test_the_file_is_private_and_checked(env):
    set_up(env, mode=0o644)
    assert house_host.vacuum_config(env) is None and "chmod 600" in house_host.vacuum_problem(env)
    set_up(env)
    cfg = house_host.vacuum_config(env)
    assert house_host.vacuum_problem(env) == ""
    assert cfg["entity"] == ROBOT and cfg["map_select"] == MAP and cfg["hide_rooms"] == [4]
    assert cfg["sensors"]["battery"] == "sensor.example_robot_battery" and cfg["room_names"] == {"3": "Study"}
    assert config(env)["vacuum"] == cfg and "vacuum" in config(env)["agents"]["alex"]["domains"]
    assert "vacuum" not in config(env)["agents"]["robin"]["domains"]
    assert house_host.has_vacuum(ALEX, env) and not house_host.has_vacuum(ROBIN, env)


# ── what each word sends ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("rooms, mode, params", [
    (["Kitchen"], "hoover", {"room_ids": [1], "map_id": 1, "clean_mode": "Vacuum", "fan_speed": "Max"}),
    (["Kitchen"], "vacuum", {"room_ids": [1], "map_id": 1, "clean_mode": "Vacuum", "fan_speed": "Max"}),
    (["Living Room"], "mop", {"room_ids": [5], "map_id": 1, "clean_mode": "Mop", "fan_speed": "Quiet", "water_level": "Medium"}),
    (["Hall"], "clean", {"room_ids": [2], "map_id": 1, "clean_mode": "Vacuum and mop", "fan_speed": "Standard",
                         "water_level": "Medium"}),
    (["Hall"], None, {"room_ids": [2], "map_id": 1, "clean_mode": "Vacuum and mop", "fan_speed": "Standard",
                      "water_level": "Medium"}),
    (["After dinner"], None, {"room_ids": [1, 2], "map_id": 1, "clean_mode": "Vacuum", "fan_speed": "Max"}),
    (["after dinner"], "mop", {"room_ids": [1, 2], "map_id": 1, "clean_mode": "Mop", "fan_speed": "Quiet",
                               "water_level": "Medium"}),
    (["Upstairs"], None, {"room_ids": [3, 5], "map_id": 1, "clean_mode": "Vacuum and mop", "fan_speed": "Standard",
                          "water_level": "Medium"}),
    (["everywhere"], "hoover", {"room_ids": [1, 2, 3, 5], "map_id": 1, "clean_mode": "Vacuum", "fan_speed": "Max"}),
    (["the hall", "KITCHEN", "hall"], "hoover", {"room_ids": [2, 1], "map_id": 1, "clean_mode": "Vacuum", "fan_speed": "Max"}),
    ("the living", "hoover", {"room_ids": [5], "map_id": 1, "clean_mode": "Vacuum", "fan_speed": "Max"}),
    (["study"], "hoover", {"room_ids": [3], "map_id": 1, "clean_mode": "Vacuum", "fan_speed": "Max"}),
])
def test_one_call_built_from_fixed_values(env, rooms, mode, params):
    set_up(env)
    svc, ha = service(env)
    kind, out = clean(svc, rooms, mode)
    assert kind == "ok", out
    assert sent(ha) == [("vacuum/send_command", {"entity_id": ROBOT, "command": "room_clean", "params": params})]
    assert out["started"] == {"vacuum": "hoover", None: out["started"]}.get(mode, mode)
    assert len(out["rooms"]) == len(params["room_ids"])


def test_the_map_is_read_each_time_never_kept(env):
    set_up(env)
    ha = HA()
    svc, _ = service(env, ha)
    next(s for s in ha.states if s["entity_id"] == MAP)["state"] = "Map (ID: 12)"
    assert clean(svc, ["Kitchen"], "hoover")[0] == "ok"
    assert sent(ha)[-1][1]["params"]["map_id"] == 12
    ha.robot(state="docked")
    next(s for s in ha.states if s["entity_id"] == MAP)["state"] = "Map (ID: 3)"
    assert clean(svc, ["Kitchen"], "hoover")[0] == "ok" and sent(ha)[-1][1]["params"]["map_id"] == 3
    ha.robot(state="docked")
    for unknown in ("unknown", "unavailable", "Ground floor", ""):
        next(s for s in ha.states if s["entity_id"] == MAP)["state"] = unknown
        kind, text = clean(svc, ["Kitchen"], "hoover")
        assert kind == "refused" and "which map" in text, unknown
    assert len(sent(ha)) == 2
    assert "map_id" not in json.dumps(config(env))             # nothing about the map is in any config


# ── rooms: renamed, hidden, unknown ───────────────────────────────────────────────────────

def test_a_renamed_room_goes_by_its_new_name_and_a_hidden_one_does_not_exist(env):
    set_up(env)
    svc, ha = service(env)
    status = call(svc, "alex", "vacuum_status")[1]
    assert status["rooms"] == ["Kitchen", "Hall", "Study", "Living Room"]
    for gone in ("Room 3", "Room 4", "4", "room 4"):
        kind, text = clean(svc, [gone], "hoover")
        assert kind == "refused" and "Rooms: Kitchen, Hall, Study, Living Room." in text and "nothing was started" in text, gone
    assert not sent(ha)
    # "everywhere" leaves the hidden room out too (it is never the robot's own whole-home clean).
    assert clean(svc, ["everywhere"])[0] == "ok" and 4 not in sent(ha)[0][1]["params"]["room_ids"]


def test_an_unknown_room_starts_nothing_even_beside_a_real_one(env):
    set_up(env)
    svc, ha = service(env)
    kind, text = clean(svc, ["Kitchen", "Garage"], "hoover")
    assert kind == "refused" and "'Garage'" in text and "Presets: After dinner, Upstairs." in text
    for bad in ([], [""], "", None, [1], ["x" * 81], {"rooms": "Kitchen"}, ["Kitchen"] * 31):
        assert call(svc, "alex", "clean_rooms", {"rooms": bad, "mode": "hoover"})[0] == "refused", bad
    kind, text = clean(svc, ["Kitchen"], "turbo")
    assert kind == "refused" and "clean (hoover and mop), hoover (hoover only), mop (mop only)" in text
    assert not sent(ha)


def test_a_preset_that_names_a_hidden_or_missing_room_starts_nothing(env):
    set_up(env, {**ROBOT_FILE, "presets": {"Odd": {"rooms": ["Kitchen", 4]}, "Gone": {"rooms": ["Cellar"]},
                                           "Whole place": {"rooms": "everywhere", "mode": "mop"}}})
    svc, ha = service(env)
    assert "in the preset 'Odd'" in clean(svc, ["Odd"])[1] and "in the preset 'Gone'" in clean(svc, ["Gone"])[1]
    assert not sent(ha)
    assert clean(svc, ["whole place"])[0] == "ok"
    assert sent(ha)[0][1]["params"] == {"room_ids": [1, 2, 3, 5], "map_id": 1, "clean_mode": "Mop", "fan_speed": "Quiet",
                                        "water_level": "Medium"}


# ── refusals: already cleaning, not reachable, a problem ───────────────────────────────────

def test_a_clean_is_refused_while_one_is_under_way(env):
    set_up(env)
    ha = HA()
    svc, _ = service(env, ha)
    ha.robot(state="cleaning", attributes={"active_room_ids": [1, 3]})
    kind, text = clean(svc, ["Hall"], "hoover")
    assert kind == "refused" and "already cleaning (Kitchen, Study)" in text and "nothing new was started" in text
    ha.robot(state="paused")
    assert "paused in the middle of a clean" in clean(svc, ["Hall"], "hoover")[1]
    ha.robot(state="unavailable")
    assert "not reachable" in clean(svc, ["Hall"], "hoover")[1]
    ha.robot(state="error")
    next(s for s in ha.states if s["entity_id"] == "sensor.example_robot_error_message")["state"] = "Wheel stuck"
    assert "reports a problem (Wheel stuck)" in clean(svc, ["Hall"], "hoover")[1]
    assert not sent(ha)
    ha.robot(state="returning")                    # on its way home: a direct request may send it out again
    assert clean(svc, ["Hall"], "hoover")[0] == "ok" and len(sent(ha)) == 1


def test_the_robot_gone_from_home_assistant_is_said_plainly(env):
    set_up(env)
    ha = HA([s for s in STATES if s["entity_id"] != ROBOT])
    svc, _ = service(env, ha)
    for tool, args in (("vacuum_status", {}), ("clean_rooms", {"rooms": ["Kitchen"]}), ("vacuum_control", {"action": "dock"})):
        kind, text = call(svc, "alex", tool, args)
        assert kind == "refused" and "does not have the robot vacuum right now" in text and ROBOT not in text
    assert not sent(ha)


# ── status and control ───────────────────────────────────────────────────────────────────

def test_status_says_what_it_is_doing_from_home_assistant(env):
    set_up(env)
    ha = HA()
    svc, _ = service(env, ha)
    kind, out = call(svc, "alex", "vacuum_status")
    assert kind == "ok" and out["state"] == "docked" and out["battery_percent"] == 87 and out["task"] == "Completed"
    assert out["dock"] == "Idle" and "error" not in out and "cleaning_rooms" not in out
    assert out["presets"] == [{"name": "After dinner", "rooms": ["Kitchen", "Hall"], "mode": "hoover",
                               "description": "Crumbs after a meal."}, {"name": "Upstairs", "rooms": ["Study", 5]}]
    ha.robot(state="cleaning", attributes={"active_room_ids": [3]})
    next(s for s in ha.states if s["entity_id"] == "sensor.example_robot_error_message")["state"] = "Bin full"
    out = call(svc, "alex", "vacuum_status")[1]
    assert out["state"] == "cleaning" and out["cleaning_rooms"] == ["Study"] and out["error"] == "Bin full"
    assert not sent(ha) and ROBOT not in json.dumps(out)


def test_pause_resume_stop_and_dock_each_send_one_fixed_call(env):
    set_up(env)
    ha = HA()
    svc, _ = service(env, ha)
    control = lambda action: call(svc, "alex", "vacuum_control", {"action": action})
    # Docked: nothing to pause, resume, stop or send home, and above all no `vacuum.start` (a whole-home clean).
    for action in ("pause", "resume", "stop", "dock"):
        assert control(action)[0] == "refused", action
    assert not sent(ha)
    ha.robot(state="cleaning")
    assert control("resume")[0] == "refused" and not sent(ha)
    assert control("pause") == ("ok", {"done": "pause", "was": "cleaning"})
    assert control("pause")[0] == "refused"
    assert control("resume") == ("ok", {"done": "resume", "was": "paused"})
    assert control("stop")[0] == "ok" and control("dock")[0] == "ok"
    assert sent(ha) == [("vacuum/pause", {"entity_id": ROBOT}), ("vacuum/start", {"entity_id": ROBOT}),
                        ("vacuum/stop", {"entity_id": ROBOT}), ("vacuum/return_to_base", {"entity_id": ROBOT})]
    for bad in ("start", "locate", "send_command", "", None, ["stop"], "clean_spot"):
        kind, text = control(bad)
        assert kind == "refused" and "pause, resume, stop, dock" in text, bad
    assert len(sent(ha)) == 4
    ha.robot(state="unavailable")
    assert "not reachable" in control("stop")[1]


# ── nothing of the caller's reaches Home Assistant ──────────────────────────────────────────

def test_nothing_the_caller_sends_is_passed_on(env):
    """Extra arguments, odd types and text shaped like a command change nothing: what goes to Home Assistant is the
    robot's id from the machine's file, the one command, whole numbers and words from the fixed lists."""
    set_up(env)
    ha = HA()
    svc, _ = service(env, ha)
    evil = {"rooms": ["Kitchen"], "mode": "hoover", "command": "start_auto", "params": {"fan_speed": "Boost_IQ"},
            "entity_id": "vacuum.example_other_robot", "map_id": 99, "room_ids": [4], "fan_speed": "Turbo",
            "clean_mode": "Mop", "water_level": "High", "service": "vacuum.locate", "clean_times": 3}
    assert call(svc, "alex", "clean_rooms", evil)[0] == "ok"
    assert sent(ha) == [("vacuum/send_command", {"entity_id": ROBOT, "command": "room_clean", "params": {
        "room_ids": [1], "map_id": 1, "clean_mode": "Vacuum", "fan_speed": "Max"}})]
    ha.robot(state="docked")
    for rooms in (["room_clean"], ["Kitchen\", \"x\": \"y"], ["vacuum.example_other_robot"], ["4"], ["{\"id\": 4}"]):
        assert clean(svc, rooms, "hoover")[0] == "refused", rooms
    for mode in ("Vacuum and mop", "Max", "Boost_IQ", {"clean_mode": "Mop"}, 3, ["hoover"]):
        assert call(svc, "alex", "clean_rooms", {"rooms": ["Kitchen"], "mode": mode})[0] == "refused", mode
    ha.robot(state="cleaning")
    assert call(svc, "alex", "vacuum_control", {"action": "stop", "entity_id": "vacuum.example_other_robot",
                                                 "command": "x"})[0] == "ok"
    assert sent(ha)[1:] == [("vacuum/stop", {"entity_id": ROBOT})]
    # Everything sent is made only of these.
    words = set(hs.VACUUM_CLEAN_MODES) | set(hs.VACUUM_FAN_SPEEDS) | set(hs.VACUUM_WATER_LEVELS)
    for _, data in sent(ha):
        assert data["entity_id"] == ROBOT
        for v in (data.get("params") or {}).values():
            assert type(v) is int or (isinstance(v, list) and all(type(i) is int for i in v)) or v in words


def test_the_last_check_before_home_assistant_refuses_anything_else():
    ok = {"entity_id": ROBOT, "command": "room_clean",
          "params": {"room_ids": [1], "map_id": 1, "clean_mode": "Vacuum", "fan_speed": "Max"}}
    assert hs.vacuum_data_ok("send_command", ok) and hs.vacuum_data_ok("stop", {"entity_id": ROBOT})
    bad = [
        {**ok, "command": "start_auto"}, {**ok, "command": "scene_clean"}, {**ok, "extra": 1},
        {**ok, "params": {**ok["params"], "clean_times": 2}}, {**ok, "params": {**ok["params"], "fan_speed": "Hurricane"}},
        {**ok, "params": {**ok["params"], "clean_mode": "Mopping after sweeping"}},
        {**ok, "params": {**ok["params"], "water_level": "Flood"}}, {**ok, "params": {**ok["params"], "room_ids": []}},
        {**ok, "params": {**ok["params"], "room_ids": ["1"]}}, {**ok, "params": {**ok["params"], "room_ids": [True]}},
        {**ok, "params": {**ok["params"], "map_id": "1"}}, {**ok, "params": {"room_ids": [1], "map_id": 1}},
        {**ok, "entity_id": "light.example"}, {**ok, "entity_id": [ROBOT]}, {"entity_id": ROBOT, "command": "room_clean"},
    ]
    for data in bad:
        assert not hs.vacuum_data_ok("send_command", data), data
    assert not hs.vacuum_data_ok("stop", {"entity_id": ROBOT, "command": "x"})
    seen = []
    ha = hs.HomeAssistant(HAS["url"], HAS["token"], http=lambda *a: seen.append(a) or (200, b"[]"))
    for data in bad:
        with pytest.raises(hs.Refused):
            ha.service("vacuum", "send_command", data)
    for service_name in ("locate", "clean_spot", "set_fan_speed", "clean_area", "turn_on"):
        with pytest.raises(hs.Refused):
            ha.service("vacuum", service_name, {"entity_id": ROBOT})
    assert not seen
    assert {s for d, s in hs.SERVICES if d == "vacuum"} == {"send_command", "pause", "stop", "return_to_base", "start"}
    assert "vacuum" not in hs.NEVER and "vacuum" in hs.SUPPORTED_DOMAINS and "vacuum" in house_host.SUPPORTED_DOMAINS


def test_the_robot_is_never_among_the_lights(env):
    set_up(env)
    svc, _ = service(env)
    h = svc.house("alex")
    assert not [e for e in h.by_id if e.startswith("vacuum.")]
    assert "vacuum" not in json.dumps(svc.fast_index("alex"))


# ── who has it: the definition, and Settings › Permissions ──────────────────────────────────

def test_an_agent_without_the_domain_has_no_robot(env):
    set_up(env)
    svc, ha = service(env)
    assert tools(svc, "alex")[-3:] == TOOLS or set(TOOLS) <= set(tools(svc, "alex"))
    assert not set(TOOLS) & set(tools(svc, "robin"))
    for tool in TOOLS:
        assert call(svc, "robin", tool, {"rooms": ["Kitchen"], "action": "stop"})[0] == "error", tool
    with pytest.raises(hs.Refused):
        svc.clean_rooms("robin", ["Kitchen"])
    assert not sent(ha)


def test_the_cell_is_real_and_can_only_be_lowered(env):
    g = cells(p.derive(AGENTS, sorted(AGENTS), env))["devices.vacuum"]
    assert g["alex"]["level"] == "none" and g["alex"]["note"] == "not set up" and "options" not in g["alex"]["edit"]
    set_up(env)
    out = p.derive(AGENTS, sorted(AGENTS), env)
    g = cells(out)["devices.vacuum"]
    assert {ab["id"]: ab["name"] for a in out["areas"] for ab in a["abilities"]}["devices.vacuum"] == "Robot vacuum"
    assert g["alex"]["level"] == "tell" and "Never the 1 room hidden" in g["alex"]["allows"]
    assert g["alex"]["edit"]["options"] == ["none", "read", "tell"] and g["alex"]["edit"]["default"] == "tell"
    assert g["alex"]["edit"]["restart"] == "follows"
    assert g["robin"]["level"] == "none" and "options" not in g["robin"]["edit"]        # never given `vacuum`
    lower(env, "alex", "read")
    g = cells(p.derive(AGENTS, sorted(AGENTS), env, levels=pt.overrides(env)))["devices.vacuum"]
    assert g["alex"]["level"] == "read" and g["alex"]["note"] == "look only" and g["household"]["level"] == "tell"
    assert p.service_of("devices.vacuum") == "house" and "devices.vacuum" in p.EDITABLE


def test_the_levels_reach_the_service_and_bind_each_call(env):
    set_up(env)
    assert "levels" not in config(env)["agents"]["alex"]
    lower(env, "alex", "read")
    assert config(env)["agents"]["alex"]["levels"] == {"vacuum": "read"}
    assert "levels" not in config(env)["agents"]["household"]
    ha = HA()
    svc, _ = service(env, ha)
    assert call(svc, "alex", "vacuum_status")[0] == "ok"
    for tool, args in (("clean_rooms", {"rooms": ["Kitchen"], "mode": "hoover"}), ("vacuum_control", {"action": "dock"})):
        kind, text = call(svc, "alex", tool, args)
        assert kind == "refused" and text.endswith(hs.VACUUM_LOOK_ONLY), tool
    assert [t for t in tools(svc, "alex") if t in TOOLS] == ["vacuum_status"] and not sent(ha)
    assert clean(svc, ["Kitchen"], "hoover", agent="household")[0] == "ok"            # no one else is lowered
    lower(env, "alex", "none")
    assert config(env)["agents"]["alex"]["levels"] == {"vacuum": "none"}
    svc, ha = service(env)
    for tool, args in (("vacuum_status", {}), ("clean_rooms", {"rooms": ["Kitchen"]}), ("vacuum_control", {"action": "stop"})):
        kind, text = call(svc, "alex", tool, args)
        assert kind == "refused" and text.endswith(hs.VACUUM_OFF), tool
    assert not set(TOOLS) & set(tools(svc, "alex")) and not sent(ha)
    assert call(svc, "alex", "set_lights", {"targets": ["Kitchen"], "on": False})[0] == "ok"      # the lights untouched
    lower(env, "robin", "read")                    # never given `vacuum`: no level for it
    assert "levels" not in config(env)["agents"]["robin"]
    lower(env, "alex", "tell")
    assert "levels" not in config(env)["agents"]["alex"]


def test_the_tools_an_agent_is_shown_follow_the_cell():
    assert pt.cell_changes_tools("devices.vacuum") and "devices.vacuum" not in pt.SANDBOX_ONLY
    off = {(cell, at): names for cell, at, server, names in pt.TOOLS_OFF if server == "house"}
    assert off[("devices.vacuum", ("none",))] == ("vacuum_status", "clean_rooms", "vacuum_control")
    assert off[("devices.vacuum", ("read",))] == ("clean_rooms", "vacuum_control")
    assert tuple(TOOLS) == house_host.VACUUM_TOOLS and set(TOOLS) <= {t["name"] for t in hs.TOOLS}


# ── the sandbox rule, the definitions, what the agent is told ───────────────────────────────

def test_the_boundary_the_definitions_and_the_soul_name_it():
    for file in ("infra/agent-image/boundary.yaml", "infra/agent-image/policy.yaml"):
        assert "vacuum_status, clean_rooms, vacuum_control" in (tf.REPO / file).read_text(), file
    import yaml
    for file in ("agents/household.yaml", "agents/examples/person.yaml"):
        d = yaml.safe_load((tf.REPO / file).read_text())
        assert "vacuum" in d["house"]["domains"], file
    soul = (tf.REPO / "souls" / "_shared" / "vacuum.md").read_text()
    for needed in ("vacuum_status", "clean_rooms", "vacuum_control", "hoover and mop", "from memory", "noticeboard",
                   "asks you directly"):
        assert needed in soul, needed


def test_the_presets_are_told_from_the_machines_file_only(env):
    assert house_host.vacuum_notes(env) == ""
    set_up(env)
    notes = house_host.vacuum_notes(env)
    assert "**After dinner**: Kitchen, Hall; hoover unless they say another word. Crumbs after a meal." in notes
    assert "**Upstairs**: Study, room 5" in notes and ROBOT not in notes
    # Nothing of this home is in the shared text every install gets.
    soul = (tf.REPO / "souls" / "_shared" / "vacuum.md").read_text()
    assert "After dinner" not in soul and "example_robot" not in soul


def test_the_tools_do_not_name_the_robot_or_take_anything_raw():
    by = {t["name"]: t for t in hs.TOOLS}
    assert by["clean_rooms"]["inputSchema"]["properties"]["mode"]["enum"] == ["clean", "hoover", "mop"]
    assert set(by["clean_rooms"]["inputSchema"]["properties"]) == {"rooms", "mode"}
    assert by["vacuum_control"]["inputSchema"]["properties"]["action"]["enum"] == ["pause", "resume", "stop", "dock"]
    assert by["vacuum_status"]["inputSchema"]["properties"] == {}
    assert copy.deepcopy(hs.VACUUM_MODES) == {
        "clean": {"clean_mode": "Vacuum and mop", "fan_speed": "Standard", "water_level": "Medium"},
        "hoover": {"clean_mode": "Vacuum", "fan_speed": "Max"},
        "mop": {"clean_mode": "Mop", "fan_speed": "Quiet", "water_level": "Medium"}}
