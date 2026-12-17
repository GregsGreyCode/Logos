"""Switches and plugs through the house service (4 Dec): the admin's ticked list (kept on the machine, enforced inside
the service), the two tools, the Permissions cell and its levels, quick commands with undo in English and French, the
Settings API, and that nothing ticked is as before. Every name and entity id is a placeholder; Home Assistant is a
fake that remembers what it was told."""
import asyncio
import copy
import json
import stat

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import fast_home as fh
from gateway import fast_home_api as api
from gateway import house_host, house_service as hs, house_switches_api as sw
from gateway import permission_table as pt, permissions as p
from tests.unit import test_fast_home as tf

PLUG, LAMP, PUMP, OFFICE_FAN, BED_FAN = ("switch.example_plug", "switch.example_lamp_plug", "switch.example_pump",
                                         "switch.example_office_fan", "switch.example_bedroom_fan")
STATES = tf.STATES + [
    {"entity_id": PLUG, "state": "on", "attributes": {"friendly_name": "Heater plug"}},
    {"entity_id": LAMP, "state": "off", "attributes": {"friendly_name": "Reading lamp plug"}},
    {"entity_id": PUMP, "state": "off", "attributes": {"friendly_name": "Pond pump"}},
    {"entity_id": OFFICE_FAN, "state": "off", "attributes": {"friendly_name": "Fan plug"}},
    {"entity_id": BED_FAN, "state": "off", "attributes": {"friendly_name": "Fan plug"}},
    {"entity_id": "switch.example_child_lock", "state": "off", "attributes": {"friendly_name": "Heater plug child lock"}},
    {"entity_id": "switch.example_hidden", "state": "off", "attributes": {"friendly_name": "Hidden one"}},
]
AREAS = {**tf.AREAS, PLUG: "Lounge", LAMP: "Bedroom", OFFICE_FAN: "Office", BED_FAN: "Bedroom"}
EXTRA = {"switch.example_child_lock": {"entity_category": "config"}, "switch.example_hidden": {"hidden_by": "user"}}


class HA(tf.HA):
    """As the quick commands' fake, and it switches switches too."""

    def __init__(self, states=STATES):
        super().__init__(states)

    def __call__(self, method, url, headers, body):
        if "/api/services/switch/" in url:
            data = json.loads(body)
            self.calls.append((url.split("/api/services/")[1], data))
            for s in self.states:
                if s["entity_id"] in data["entity_id"]:
                    s["state"] = "on" if url.endswith("turn_on") else "off"
            return 200, b"[]"
        return super().__call__(method, url, headers, body)


def ws(url, token, types):
    areas = sorted(set(AREAS.values()))
    ids = sorted(set(AREAS) | set(EXTRA))
    return [[{"area_id": a.lower(), "name": a} for a in areas],
            [{"entity_id": e, "area_id": (AREAS.get(e) or "").lower() or None, "platform": "demo", **EXTRA.get(e, {})}
             for e in ids], []]


ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"],
        "house": {"enabled": True, "domains": ["light", "scene", "switch"]}, "model": {"provider": "lmstudio", "default": "m"}}
ROBIN = {"name": "robin", "display_name": "Robin's agent", "owners": ["robin"],
         "house": {"enabled": True, "domains": ["light", "scene"]}, "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["alex", "robin"],
             "house": {"enabled": True, "domains": ["light", "scene", "switch"]}, "model": {"provider": "lmstudio", "default": "m"}}
AGENTS = {"alex": ALEX, "robin": ROBIN, "household": HOUSEHOLD}
HAS = {"url": "http://192.0.2.10", "token": "ha-token"}
TOKENS = {"alex": "tok-alex", "robin": "tok-robin", "household": "tok-house"}
PLACE = "Settings › Switches and plugs"


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def config(env):
    levels = house_host.table_levels(env)
    return house_host.service_config(AGENTS, TOKENS, HAS, None, levels,
                                     {n: house_host.dashboard_token(env, n) for n in levels},
                                     house_host.ticked_switches(env), "settings-token")


def service(env, ha=None):
    """The service as the host would start it: the agents, their levels and the ticked list from the machine's files."""
    ha = ha or HA()
    c = config(env)
    svc = hs.Service(hs.HomeAssistant(HAS["url"], HAS["token"], http=ha, ws=ws), c["agents"],
                     log=lambda m: None, sleep=lambda s: None, switches=c.get("switches") or (),
                     settings_token=c.get("settings_token") or "")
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


def lower(env, agent, level):
    data = pt.load(env, "household")
    pt.put(data, agent, "devices.switches", level, "tell", "robin")
    pt.save(env, "household", data)


def cells(out):
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}


def switched(ha):
    return [c for c in ha.calls if c[0].startswith("switch/")]


# ── the ticked list: kept on the machine ──────────────────────────────────────────────────

def test_the_ticked_list_round_trips_and_is_private(env):
    assert house_host.ticked_switches(env) == [] and house_host.switch_changes(env) == []
    kept = house_host.save_switches(env, [PUMP, PLUG, PLUG], by="alex", now=1000.0)
    assert kept == [PLUG, PUMP] == house_host.ticked_switches(env)
    path = house_host.config_dir(env) / house_host.SWITCHES_FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    house_host.save_switches(env, [PLUG], by="robin", now=2000.0)
    assert house_host.switch_changes(env) == [
        {"by": "robin", "at": 2000.0, "added": [], "removed": [PUMP]},
        {"by": "alex", "at": 1000.0, "added": [PLUG, PUMP], "removed": []}]
    house_host.save_switches(env, [PLUG], by="robin", now=3000.0)                 # no change: nothing noted
    assert len(house_host.switch_changes(env)) == 2
    for bad in (["light.kitchen_ceiling"], ["lock.front_door"], ["switch.Example"], "switch.example_plug", [7], None):
        with pytest.raises(house_host.HouseError):
            house_host.save_switches(env, bad)
    with pytest.raises(house_host.HouseError, match="At most"):
        house_host.save_switches(env, [f"switch.example_{i}" for i in range(house_host.SWITCHES_MAX + 1)])
    assert house_host.ticked_switches(env) == [PLUG]                              # a refusal changed nothing


def test_a_broken_or_tampered_file_allows_nothing_it_does_not_plainly_say(env):
    path = house_host.config_dir(env) / house_host.SWITCHES_FILE
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    assert house_host.ticked_switches(env) == []
    path.write_text(json.dumps({"switches": [PLUG, "lock.front_door", "light.hall", 3, "switch.BAD"]}))
    assert house_host.ticked_switches(env) == [PLUG]


def test_nothing_ticked_is_the_config_as_before(env):
    """No ticked list and no settings token: the service's config is byte for byte what it was before switches."""
    old = house_host.service_config({"robin": ROBIN}, TOKENS, HAS)
    assert "switches" not in old and "settings_token" not in old
    assert json.dumps(house_host.service_config({"robin": ROBIN}, TOKENS, HAS, None, None, None), sort_keys=True) \
        == json.dumps(old, sort_keys=True)
    with_list = house_host.service_config({"robin": ROBIN}, TOKENS, HAS, None, None, None, [], "t")
    assert "switches" not in with_list and with_list["settings_token"] == "t"     # an empty list is no list
    assert {k: v for k, v in with_list.items() if k != "settings_token"} == old
    house_host.save_switches(env, [PLUG])
    assert config(env)["switches"] == [PLUG]


def test_the_settings_token_is_logos_own_and_not_an_agents(env, tmp_path):
    t = house_host.settings_token(env)
    assert t and len(t) == 64 and t == house_host.settings_token(env)
    assert t not in {house_host.dashboard_token(env, n) for n in AGENTS}
    assert house_host.settings_token({"HOME": str(tmp_path / "other")}) != t


# ── enforced inside the service ────────────────────────────────────────────────────────

def test_nothing_ticked_switches_nothing_and_says_where(env):
    svc, ha = service(env)
    assert call(svc, "alex", "list_switches") == ("ok", {"switches": [], "note": hs.NONE_TICKED})
    for target in ("Heater plug", PLUG, "heater", "everything"):
        kind, text = call(svc, "alex", "set_switches", {"targets": [target], "on": False})
        assert kind == "refused" and PLACE in text, target
    assert not switched(ha)
    h = svc.house("alex")
    assert not [e for e in h.by_id if e.startswith("switch.")] and h.switches == {}
    assert "switches" not in svc.fast_index("alex")
    # The lights are as they always were.
    assert call(svc, "alex", "set_lights", {"targets": ["Kitchen"], "on": False})[0] == "ok"


def test_only_the_ticked_switches_exist_whatever_is_asked(env):
    house_host.save_switches(env, [PLUG, LAMP])
    svc, ha = service(env)
    kind, out = call(svc, "alex", "list_switches")
    assert kind == "ok" and out == {"switches": [{"name": "Heater plug", "state": "on", "room": "Lounge"},
                                                 {"name": "Reading lamp plug", "state": "off", "room": "Bedroom"}]}
    assert PUMP not in json.dumps(out) and "Pond pump" not in json.dumps(out)
    # By name, by its bare name, and by entity id: the ticked one switches.
    assert call(svc, "alex", "set_switches", {"targets": ["the heater plug"], "on": False})[1]["now"] == [
        {"name": "Heater plug", "state": "off", "room": "Lounge"}]
    assert call(svc, "alex", "set_switches", {"targets": ["heater"], "on": True})[0] == "ok"
    assert call(svc, "alex", "set_switches", {"targets": [LAMP], "on": True})[0] == "ok"
    assert switched(ha) == [("switch/turn_off", {"entity_id": [PLUG]}), ("switch/turn_on", {"entity_id": [PLUG]}),
                            ("switch/turn_on", {"entity_id": [LAMP]})]
    # An unticked one: by its entity id, by its name, in a list with a ticked one. Refused, nothing switched at all.
    n = len(ha.calls)
    kind, text = call(svc, "alex", "set_switches", {"targets": [PUMP], "on": True})
    assert kind == "refused" and "not among the switches and plugs Logos may switch" in text and PLACE in text
    kind, text = call(svc, "alex", "set_switches", {"targets": ["Pond pump"], "on": True})
    assert kind == "refused" and "no switch or plug called 'Pond pump'" in text and PLACE in text
    assert call(svc, "alex", "set_switches", {"targets": ["Heater plug", PUMP], "on": False})[0] == "refused"
    for other in ("switch.kettle", "lock.front_door", "cover.garage_door", "climate.heating", "light.hall",
                  "switch.example_child_lock", "switch.EXAMPLE_PUMP", "everything", "all"):
        assert call(svc, "alex", "set_switches", {"targets": [other], "on": True})[0] == "refused", other
    assert len(ha.calls) == n
    # Nor does the lights tool reach a switch, ticked or not.
    for target in (PLUG, PUMP, "Heater plug"):
        assert call(svc, "alex", "set_lights", {"targets": [target], "on": False})[0] == "refused", target
    assert len([c for c in ha.calls[n:] if "/turn_" in c[0]]) == 0
    # On and off only.
    assert call(svc, "alex", "set_switches", {"targets": ["heater"], "on": "toggle"})[0] == "refused"
    assert call(svc, "alex", "set_switches", {"targets": [], "on": True})[0] == "refused"
    assert {t["name"]: sorted(t["inputSchema"]["properties"]) for t in hs.TOOLS if "switches" in t["name"]} == {
        "list_switches": ["room"], "set_switches": ["on", "room", "targets"]}


def test_two_of_a_name_need_the_room_and_many_at_once_are_refused(env):
    house_host.save_switches(env, [OFFICE_FAN, BED_FAN])
    svc, ha = service(env)
    kind, text = call(svc, "alex", "set_switches", {"targets": ["fan plug"], "on": True})
    assert kind == "refused" and "Say which room" in text and not switched(ha)
    assert call(svc, "alex", "set_switches", {"targets": ["fan plug"], "on": True, "room": "office"})[0] == "ok"
    assert switched(ha) == [("switch/turn_on", {"entity_id": [OFFICE_FAN]})]
    assert call(svc, "alex", "list_switches", {"room": "Bedroom"})[1]["switches"] == [
        {"name": "Fan plug", "state": "off", "room": "Bedroom"}]
    many = [f"switch.example_n{i}" for i in range(hs.MAX_SWITCHES + 1)]
    states = STATES + [{"entity_id": e, "state": "off", "attributes": {"friendly_name": f"Plug {i}"}} for i, e in enumerate(many)]
    house_host.save_switches(env, many)
    svc, ha = service(env, HA(states))
    assert call(svc, "alex", "set_switches", {"targets": many, "on": True})[0] == "refused" and not switched(ha)


def test_an_agent_without_the_domain_has_no_switches_at_all(env):
    house_host.save_switches(env, [PLUG])
    svc, ha = service(env)
    assert "list_switches" not in tools(svc, "robin") and "set_switches" not in tools(svc, "robin")
    assert call(svc, "robin", "list_switches")[0] in ("refused", "error")
    assert call(svc, "robin", "set_switches", {"targets": [PLUG], "on": False})[0] in ("refused", "error")
    with pytest.raises(hs.Refused, match="not set up to control switch"):
        svc.set_switches("robin", [PLUG], False)                                  # called straight, past the tool list
    assert not switched(ha)
    assert {"list_switches", "set_switches"} <= set(tools(svc, "alex"))


def test_every_switch_is_listed_only_for_logos_settings_token(env):
    house_host.save_switches(env, [PLUG, "switch.example_gone"])
    svc, ha = service(env)
    out = svc.all_switches()
    assert [(r["id"], r["room"], r["ticked"]) for r in out["switches"]] == [
        (BED_FAN, "Bedroom", False), (LAMP, "Bedroom", False), (PLUG, "Lounge", True), (OFFICE_FAN, "Office", False),
        ("switch.kettle", "", False), (PUMP, "", False)]                          # no device settings, nothing hidden
    assert out["gone"] == ["switch.example_gone"]
    assert svc.is_settings("settings-token") and not svc.is_settings("tok-alex") and not svc.is_settings("")
    ask = lambda name: hs.handle_settings(svc, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                "params": {"name": name, "arguments": {"targets": [PLUG], "on": False}}})
    assert json.loads(ask("all_switches")["result"]["content"][0]["text"])["gone"] == ["switch.example_gone"]
    for name in ("set_switches", "set_lights", "list_lights", "list_switches"):       # that token does nothing else
        assert ask(name)["error"]["message"] == "only all_switches"
    assert hs.handle_settings(svc, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["error"]
    # ...and no agent's token reaches it.
    assert call(svc, "alex", "all_switches")[0] in ("error", "refused") and not switched(ha)


# ── Settings › Permissions: the cell and its levels ──────────────────────────────────────────

def test_the_cell_is_real_and_can_only_be_lowered(env):
    g = cells(p.derive(AGENTS, sorted(AGENTS), env))
    c = g["devices.switches"]
    assert c["alex"]["level"] == "tell" and c["alex"]["note"] == "" and c["alex"]["unchosen"] is True and "can switch nothing" in c["alex"]["allows"]
    assert c["alex"]["edit"]["options"] == ["none", "read", "tell"] and c["alex"]["edit"]["default"] == "tell"
    assert c["alex"]["edit"]["restart"] == "follows" and PLACE in c["alex"]["edit"]["applies"]
    assert c["robin"]["level"] == "none" and "options" not in c["robin"]["edit"]       # never given `switch`
    assert g["devices.never"]["alex"]["locked"] and "edit" not in g["devices.never"]["alex"]
    names = {ab["id"]: ab["name"] for a in p.derive(AGENTS, sorted(AGENTS), env)["areas"] for ab in a["abilities"]}
    assert names["devices.switches"] == "Switches and plugs"
    house_host.save_switches(env, [PLUG, LAMP])
    assert cells(p.derive(AGENTS, sorted(AGENTS), env))["devices.switches"]["alex"]["note"] == "2 chosen"
    lower(env, "alex", "read")
    c = cells(p.derive(AGENTS, sorted(AGENTS), env, levels=pt.overrides(env)))["devices.switches"]
    assert c["alex"]["level"] == "read" and c["alex"]["note"] == "look only" and c["household"]["level"] == "tell"
    assert c["alex"]["edit"]["changed"] and c["alex"]["edit"]["options"] == ["none", "read", "tell"]
    assert p.service_of("devices.switches") == "house"


def test_the_levels_reach_the_service_and_bind_each_call(env):
    house_host.save_switches(env, [PLUG, LAMP])
    assert "levels" not in config(env)["agents"]["alex"]                             # no table: as the definition gives
    lower(env, "alex", "read")
    assert config(env)["agents"]["alex"]["levels"] == {"switch": "read"}
    assert "levels" not in config(env)["agents"]["household"]
    svc, ha = service(env)
    assert call(svc, "alex", "list_switches")[1]["switches"][0]["name"] == "Heater plug"
    kind, text = call(svc, "alex", "set_switches", {"targets": ["heater"], "on": False})
    assert kind == "refused" and text.endswith(hs.SWITCHES_LOOK_ONLY) and not switched(ha)
    assert tools(svc, "alex").count("list_switches") == 1 and "set_switches" not in tools(svc, "alex")
    assert "switches" not in svc.fast_index("alex")                                  # no quick command for it either
    assert call(svc, "household", "set_switches", {"targets": ["heater"], "on": False})[0] == "ok"   # no one else
    lower(env, "alex", "none")
    assert config(env)["agents"]["alex"]["levels"] == {"switch": "none"}
    svc, ha = service(env)
    for tool, args in (("list_switches", {}), ("set_switches", {"targets": [PLUG], "on": True})):
        kind, text = call(svc, "alex", tool, args)
        assert kind == "refused" and text.endswith(hs.SWITCHES_OFF), tool
    assert not switched(ha) and not {"list_switches", "set_switches"} & set(tools(svc, "alex"))
    assert call(svc, "alex", "set_lights", {"targets": ["Kitchen"], "on": False})[0] == "ok"      # the lights untouched
    # An agent never given `switch` gets no level for it, whatever its table says.
    lower(env, "robin", "read")
    assert "levels" not in config(env)["agents"]["robin"]
    # Raised back: as before.
    lower(env, "alex", "tell")
    assert "levels" not in config(env)["agents"]["alex"]


def test_the_tools_an_agent_is_shown_follow_the_cell(env):
    assert pt.cell_changes_tools("devices.switches") and "devices.switches" not in pt.SANDBOX_ONLY
    off = {(cell, at): names for cell, at, server, names in pt.TOOLS_OFF if server == "house"}
    assert off[("devices.switches", ("none",))] == ("list_switches", "set_switches")
    assert off[("devices.switches", ("read",))] == ("set_switches",)
    assert "devices.switches" in p.EDITABLE and "devices.never" not in p.EDITABLE


# ── quick commands, with undo ──────────────────────────────────────────────────────────

def quick(tmp_path, env, ticked=(PLUG, LAMP)):
    house_host.save_switches(env, list(ticked))
    svc, ha = service(env)
    f = api.FastHome(env, caller=tf.rpc(svc), words=lambda: [], clock=tf.Clock())
    f.definition = lambda agent: HOUSEHOLD
    return f, svc, ha


@pytest.mark.parametrize("said, eid, service_call", [
    ("turn the heater plug off", PLUG, "switch/turn_off"),
    ("heater plug off", PLUG, "switch/turn_off"),
    ("switch off the heater plug", PLUG, "switch/turn_off"),
    ("turn on the reading lamp plug", LAMP, "switch/turn_on"),
    ("éteins la heater plug", PLUG, "switch/turn_off"),
    ("allume la reading lamp plug", LAMP, "switch/turn_on"),
    ("éteindre heater plug", PLUG, "switch/turn_off"),
])
def test_a_ticked_plug_is_switched_at_once_in_english_and_french(tmp_path, env, said, eid, service_call):
    f, svc, ha = quick(tmp_path, env)
    r = f.attempt("household", said, "chat:1")
    assert r.handled, (said, r.reason)
    assert switched(ha) == [(service_call, {"entity_id": [eid]})]


def test_undo_puts_a_plug_back_as_it_was(tmp_path, env):
    f, svc, ha = quick(tmp_path, env)
    assert ha.state(PLUG)[0] == "on"
    assert f.attempt("household", "turn the heater plug off", "chat:1").handled and ha.state(PLUG)[0] == "off"
    back = f.attempt("household", "undo", "chat:1")
    assert back.handled and ha.state(PLUG)[0] == "on"
    assert switched(ha) == [("switch/turn_off", {"entity_id": [PLUG]}), ("switch/turn_on", {"entity_id": [PLUG]})]
    # One that was already off and is turned off: undo leaves it off.
    assert f.attempt("household", "reading lamp plug off", "chat:1").handled
    assert f.attempt("household", "undo", "chat:1").handled and ha.state(LAMP)[0] == "off"


def test_what_is_not_ticked_or_not_on_and_off_goes_to_the_agent(tmp_path, env):
    f, svc, ha = quick(tmp_path, env)
    for said in ("turn the pond pump on", "turn the kettle on", "heater plug to 40%", "dim the heater plug",
                 "unlock the front door", "open the garage door"):
        assert not f.attempt("household", said, "chat:1").handled, said
    assert not switched(ha)
    # A room or everything never takes a plug with it.
    cat = f.catalogue("household")
    assert all(not l.startswith("switch.") for t in cat.everything() for l in t.lights)
    assert f.attempt("household", "lounge lights off", "chat:1").handled and not switched(ha)
    assert f.attempt("household", "all the lights off", "chat:1").handled and not switched(ha)
    assert ha.state(PLUG)[0] == "on"


def test_nothing_ticked_and_a_lowered_agent_have_no_quick_plug(tmp_path, env):
    f, svc, ha = quick(tmp_path, env, ticked=())
    assert not f.attempt("household", "turn the heater plug off", "chat:1").handled and not switched(ha)
    assert f.attempt("household", "kitchen lights off", "chat:1").handled             # the lights: as ever
    lower(env, "household", "read")
    f, svc, ha = quick(tmp_path, env)
    assert not f.attempt("household", "turn the heater plug off", "chat:1").handled and not switched(ha)
    # Even asked straight, the quick path is the agent to the service: refused there.
    with pytest.raises(api.HouseRefused):
        f.call("household", "set_switches", {"targets": [PLUG], "on": False, "quick": True})
    assert not switched(ha)


def test_quick_ok_is_lights_or_ticked_switches_on_and_off():
    t = lambda *ids: fh.Target("x", "X", "light", list(ids))
    m = lambda action, ids, **kw: fh.Match(action, [t(*ids)], 1.0, **kw)
    assert fh.quick_ok(m("off", ["light.a"])) and fh.quick_ok(m("on", ["light.a"], brightness=40))
    assert fh.quick_ok(m("off", ["switch.example_plug"])) and fh.quick_ok(m("toggle", ["switch.example_plug"]))
    assert not fh.quick_ok(m("off", ["lock.front_door"])) and not fh.quick_ok(m("off", ["light.a", "fan.b"]))
    assert not fh.quick_ok(m("brightness", ["switch.example_plug"], brightness=40))
    assert not fh.quick_ok(fh.Match("off", [], 1.0))


# ── the agents' sandbox and instructions ─────────────────────────────────────────────────

def test_the_boundary_and_the_agents_rules_name_the_two_tools():
    for file in ("infra/agent-image/boundary.yaml", "infra/agent-image/policy.yaml"):
        text = (tf.REPO / file).read_text()
        assert "list_switches, set_switches" in text, file
    soul = (tf.REPO / "souls" / "_shared" / "switches.md").read_text()
    assert PLACE in soul and "set_switches" in soul and "list_switches" in soul
    import yaml
    for file in ("agents/household.yaml", "agents/examples/person.yaml"):
        d = yaml.safe_load((tf.REPO / file).read_text())
        assert "switch" in d["house"]["domains"], file
    assert "switch" in house_host.SUPPORTED_DOMAINS and "fan" not in house_host.SUPPORTED_DOMAINS
    assert "switch" not in hs.NEVER and {"lock", "climate", "cover", "alarm_control_panel"} <= set(hs.NEVER)


# ── Settings › Switches and plugs: the API ───────────────────────────────────────────────

class Runtime:
    def __init__(self, env):
        self.env = env


@pytest.fixture
def client(env, monkeypatch):
    """The API with a house service in process behind it; ``who`` is who is signed in."""
    import gateway.dashboard_api as dash
    who = {"u": {"id": "u1", "username": "alex", "display_name": "Alex", "role": "admin"}}
    monkeypatch.setattr(dash, "_user", lambda r: who["u"])
    ha, applied, asked = HA(), [], []

    def read_all(rt, env_, post=None):
        asked.append(1)
        svc, _ = service(env, ha)
        return svc.all_switches()

    def apply(rt):
        applied.append(house_host.ticked_switches(env))
        return "applied"
    monkeypatch.setattr(sw, "read_all", read_all)
    monkeypatch.setattr(sw, "apply", apply)
    monkeypatch.setattr(sw, "_runtime", lambda app: Runtime(env))
    monkeypatch.setattr(sw, "_env", lambda app: env)
    monkeypatch.setattr(api, "person_household", lambda rt, e, username: (
        {"alex": ("household", True), "robin": ("household", True), "kim": ("rivers", False)}.get(username, (None, False))))
    app = web.Application()
    sw.register(app)

    def run(steps):
        async def go():
            async with TestClient(TestServer(app)) as c:
                c.session.cookie_jar.update_cookies({"csrf_token": "t"})
                return await steps(c, {"X-CSRF-Token": "t"})
        return asyncio.run(go())
    run.asked = asked
    return run, who, ha, applied


def test_the_admin_reads_and_saves_the_list_and_only_the_house_service_restarts(client, env):
    run, who, ha, applied = client

    async def steps(c, h):
        first = await (await c.get(sw.PATH)).json()
        put = await c.put(sw.PATH, json={"switches": [PLUG, LAMP]}, headers=h)
        again = await c.put(sw.PATH, json={"switches": [LAMP, PLUG]}, headers=h)          # the same list: no restart
        no_csrf = await c.put(sw.PATH, json={"switches": []})
        return first, put.status, await put.json(), again.status, no_csrf.status
    first, status, saved, again, no_csrf = run(steps)
    assert first["ready"] and first["ticked"] == 0 and len(first["switches"]) == 6
    assert not any(r["ticked"] for r in first["switches"]) and first["max"] == house_host.SWITCHES_MAX
    assert {"id": PLUG, "name": "Heater plug", "room": "Lounge", "on": True, "state": "on", "ticked": False} in first["switches"]
    assert status == 200 and saved["ticked"] == 2 and saved["applied"] == "applied"
    assert sorted(r["id"] for r in saved["switches"] if r["ticked"]) == sorted([PLUG, LAMP])
    assert house_host.ticked_switches(env) == sorted([PLUG, LAMP])
    assert applied == [sorted([PLUG, LAMP])] and again == 200                       # restarted once
    # A Save asks the service once, before it restarts it (it is not listening for a moment after).
    assert len(run.asked) == 3
    assert no_csrf == 403 and house_host.switch_changes(env)[0]["by"] == "alex"
    assert not switched(ha)                                                          # choosing never switches anything


def test_only_what_home_assistant_offers_can_be_ticked(client, env):
    run, who, ha, applied = client
    house_host.save_switches(env, ["switch.example_gone"])

    async def steps(c, h):
        out = []
        for ids in (["switch.example_made_up"], ["lock.front_door"], ["light.hall"], ["switch.example_child_lock"],
                    ["switch.example_hidden"], "switch.example_plug", [PLUG, 5], None):
            r = await c.put(sw.PATH, json={"switches": ids}, headers=h)
            out.append(r.status)
        keep = await c.put(sw.PATH, json={"switches": ["switch.example_gone", PLUG]}, headers=h)   # the gone one may stay
        seen = await (await c.get(sw.PATH)).json()
        drop = await c.put(sw.PATH, json={"switches": [PLUG]}, headers=h)
        back = await c.put(sw.PATH, json={"switches": ["switch.example_gone", PLUG]}, headers=h)   # ...but not come back
        return out, keep.status, seen, drop.status, back.status
    out, keep, seen, drop, back = run(steps)
    assert out == [400] * 8
    assert keep == 200 and seen["gone"] == ["switch.example_gone"] and seen["ticked"] == 2
    assert drop == 200 and back == 400 and house_host.ticked_switches(env) == [PLUG]


def test_only_the_households_admin_sees_or_changes_it(client, env):
    run, who, ha, applied = client

    async def steps(c, h):
        out = {}
        for name, user in (("member", {"id": "u2", "username": "robin", "display_name": "Robin", "role": "user"}),
                           ("no house", {"id": "u3", "username": "kim", "display_name": "Kim", "role": "admin"}),
                           ("nobody", {"id": "", "username": "", "display_name": "", "role": "user"})):
            who["u"] = user
            g = await c.get(sw.PATH)
            pu = await c.put(sw.PATH, json={"switches": [PLUG]}, headers=h)
            out[name] = (g.status, pu.status, (await g.json()) if g.status == 403 else {})
        return out
    out = run(steps)
    assert out["member"][:2] == (403, 403) and "household's admin" in out["member"][2]["message"]
    assert out["no house"][:2] == (403, 403)
    assert out["nobody"][0] in (401, 403) and out["nobody"][1] in (401, 403)
    assert house_host.ticked_switches(env) == [] and applied == []


def test_when_home_assistant_does_not_answer_nothing_is_changed(client, env, monkeypatch):
    run, who, ha, applied = client

    def down(rt, env_, post=None):
        raise OSError("down")
    monkeypatch.setattr(sw, "read_all", down)

    async def steps(c, h):
        g = await (await c.get(sw.PATH)).json()
        pu = await c.put(sw.PATH, json={"switches": [PLUG]}, headers=h)
        return g, pu.status
    g, status = run(steps)
    assert g["ready"] is False and g["switches"] == [] and "could not be read" in g["message"]
    assert status == 503 and house_host.ticked_switches(env) == [] and applied == []


def test_reading_uses_the_settings_token_and_the_one_question(env):
    seen = []

    def post(url, body, token):
        seen.append((url, json.loads(body), token))
        return {"result": {"content": [{"type": "text", "text": json.dumps({"switches": [], "gone": []})}], "isError": False}}

    class RT(Runtime):
        def run(self, *a, **k):
            return "192.0.2.1\n"
    assert sw.read_all(RT(env), env, post) == {"switches": [], "gone": []}
    (url, body, token), = seen
    assert body["params"] == {"name": "all_switches", "arguments": {}} and token == house_host.settings_token(env)
    assert token not in TOKENS.values()


def test_a_plug_and_lights_in_one_request_and_one_undo(tmp_path, env):
    f, svc, ha = quick(tmp_path, env)
    assert ha.state(PLUG)[0] == "on" and ha.state("light.kitchen_ceiling")[0] == "on"
    r = f.attempt("household", "turn off the heater plug and the kitchen lights", "chat:1")
    assert r.handled and r.reply == "Done: heater plug and kitchen lights off."
    assert ha.state(PLUG)[0] == "off" and ha.state("light.kitchen_ceiling")[0] == "off"
    assert f.attempt("household", "undo", "chat:1").handled
    assert ha.state(PLUG)[0] == "on" and ha.state("light.kitchen_ceiling") == ("on", 60)
    # Asking about a plug is the agent's to answer (list_switches), not a quick command.
    assert not f.attempt("household", "is the heater plug on", "chat:1").handled


def test_a_robot_vacuums_own_switches_are_not_offered(env):
    # Some vacuum integrations give the robot plain switches ("find the robot", "Kitchen selected for cleaning"),
    # not marked as its settings. Any switch on the same Home Assistant device as a vacuum is left out; a plug on
    # a device of its own stays; one ticked before stays too, so it can be unticked.
    robot, find, kitchen = "vacuum.example_robot", "switch.example_robot_find", "switch.example_robot_kitchen"
    states = STATES + [{"entity_id": robot, "state": "docked", "attributes": {"friendly_name": "Robot"}},
                       {"entity_id": find, "state": "off", "attributes": {"friendly_name": "Robot find"}},
                       {"entity_id": kitchen, "state": "on", "attributes": {"friendly_name": "Kitchen selected"}}]

    def ws_devices(url, token, types):
        areas, entities, _ = ws(url, token, types)
        entities = [{**e, "device_id": "dev-plug" if e["entity_id"] == PLUG else None} for e in entities]
        entities += [{"entity_id": e, "device_id": "dev-robot", "platform": "demo"} for e in (robot, find, kitchen)]
        return [areas, entities, [{"id": "dev-robot", "area_id": None}, {"id": "dev-plug", "area_id": None}]]

    def listed(ticked):
        house_host.save_switches(env, ticked)
        c = config(env)
        svc = hs.Service(hs.HomeAssistant(HAS["url"], HAS["token"], http=HA(states), ws=ws_devices), c["agents"],
                         log=lambda m: None, sleep=lambda s: None, switches=c.get("switches") or ())
        out = svc.all_switches()
        return [r["id"] for r in out["switches"]], out["gone"]

    ids, gone = listed([])
    assert find not in ids and kitchen not in ids and PLUG in ids and PUMP in ids and gone == []
    ids, gone = listed([kitchen])
    assert kitchen in ids and find not in ids and gone == []
    assert hs.entity_areas([], [{"entity_id": find, "device_id": "d"}], [])[find]["device"] == "d"
