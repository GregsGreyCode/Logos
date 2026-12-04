"""Settings › Permissions, stage 2, Lights & scenes (4 Dec): the cells and their ceilings, the house service's config
built from the household's table, what the house service then refuses, Logos's own screens (not bound by an agent's
lowered level), quick commands, and the PUT with its pairs and Undo. Every name and entity id is a placeholder."""
import asyncio
import json
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d
from gateway import fast_home_api as api
from gateway import home, house_host, house_service as hs
from gateway import permission_table as pt, permissions as p
from tests.unit import test_fast_home as tf

ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"],
        "house": {"enabled": True, "domains": ["light", "scene", "todo"]}, "model": {"provider": "lmstudio", "default": "m"}}
ROBIN = {"name": "robin", "display_name": "Robin's agent", "owners": ["robin"],
         "house": {"enabled": True, "domains": ["scene"]}, "model": {"provider": "lmstudio", "default": "m"}}
SAM = {"name": "sam", "display_name": "Sam's agent", "owners": ["sam"], "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["alex", "robin", "sam"],
             "house": {"enabled": True, "exclude": ["light.porch"]}, "model": {"provider": "lmstudio", "default": "m"}}
AGENTS = {"alex": ALEX, "robin": ROBIN, "sam": SAM, "household": HOUSEHOLD}
HA = {"url": "http://192.0.2.10", "token": "ha-token"}
TOKENS = {"alex": "tok-alex", "robin": "tok-robin", "household": "tok-house"}
PERMISSIONS = "Settings › Permissions"


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def cells(out):
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}


def lower(env, agent, **levels):
    """Write the household's table: ``lights=…``, ``scenes=…``, ``quick=…`` for one agent."""
    data = pt.load(env, "household")
    for cell, level in levels.items():
        pt.put(data, agent, f"lights.{cell}", level, "tell", "robin")
    pt.save(env, "household", data)


def config(env, agents=None):
    agents = {n: a for n, a in (agents or AGENTS).items() if house_host.uses_house(a)}
    levels = house_host.table_levels(env)
    return house_host.service_config(agents, TOKENS, HA, None, levels,
                                     {n: house_host.dashboard_token(env, n) for n in levels})


def service(env, ha=None):
    ha = ha or tf.HA()
    svc = hs.Service(hs.HomeAssistant(HA["url"], HA["token"], http=ha, ws=tf.ws), config(env)["agents"],
                     log=lambda m: None, sleep=lambda s: None)
    return svc, ha


def call(svc, agent, tool, args=None, person=False):
    out = hs.handle_rpc(svc, agent, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": tool, "arguments": args or {}}}, person)
    if out.get("error"):
        return "error", out["error"]["message"]
    text = out["result"]["content"][0]["text"]
    return ("refused", text) if out["result"]["isError"] else ("ok", json.loads(text))


def tools(svc, agent, person=False):
    return [t["name"] for t in hs.handle_rpc(svc, agent, {"id": 1, "method": "tools/list"}, person)["result"]["tools"]]


# ── the cells and their ceilings ───────────────────────────────────────────────────────────────────────────────────

def test_the_lights_cells_offer_only_lower_levels_up_to_the_definition(env):
    g = cells(p.derive(AGENTS, sorted(AGENTS), env))
    ed = lambda ab, a: g[ab][a].get("edit") or {}
    assert ed("lights.lights", "alex")["options"] == ["none", "read", "tell"] and ed("lights.lights", "alex")["default"] == "tell"
    assert ed("lights.scenes", "alex")["options"] == ["none", "tell"]
    assert ed("lights.quick", "alex")["options"] == ["none", "tell"]
    assert ed("lights.lights", "household")["options"] == ["none", "read", "tell"]          # the household agent too
    # An agent given only scenes: no lights and no quick commands to lower. One without the house: nothing at all.
    assert "options" not in ed("lights.lights", "robin") and ed("lights.lights", "robin")["reason"]
    assert ed("lights.scenes", "robin")["options"] == ["none", "tell"] and "options" not in ed("lights.quick", "robin")
    assert all("options" not in ed(c, "sam") for c in ("lights.lights", "lights.scenes", "lights.quick"))
    # Never Act, and the house service's restart is said (quick commands: asked at each one, nothing restarts).
    assert "house service" in ed("lights.lights", "alex")["applies"] and "nothing restarts" in ed("lights.quick", "alex")["applies"]
    area = next(a for a in p.derive(AGENTS, sorted(AGENTS), env)["areas"] if a["id"] == "lights")
    assert area["editable"]
    # Switches and the never-list stay locked, not editable.
    assert "options" not in g["devices.switches"]["alex"]["edit"] and "edit" not in g["devices.never"]["alex"]


def test_a_lowered_cell_says_so_and_what_goes_with_it(env):
    lower(env, "alex", lights="read")
    g = cells(p.derive(AGENTS, sorted(AGENTS), env, levels=pt.overrides(env)))
    lights, scenes, quick = (g[c]["alex"] for c in ("lights.lights", "lights.scenes", "lights.quick"))
    assert lights["level"] == "read" and lights["strength"] == "checked" and lights["note"] == "look only"
    assert lights["edit"]["changed"] and lights["edit"]["default"] == "tell"
    # Lights that may not be switched: no scenes (a scene sets lights), no quick commands.
    assert scenes["level"] == "none" and "a scene sets lights" in scenes["allows"] and PERMISSIONS in scenes["allows"]
    assert quick["level"] == "none" and "its own login" in quick["allows"]
    assert g["lights.lights"]["household"]["level"] == "tell"                              # nobody else's
    lower(env, "alex", lights="tell", scenes="none", quick="none")
    g = cells(p.derive(AGENTS, sorted(AGENTS), env, levels=pt.overrides(env)))
    assert [g[c]["alex"]["level"] for c in ("lights.lights", "lights.scenes", "lights.quick")] == ["tell", "none", "none"]
    assert "a scene sets lights" not in g["lights.scenes"]["alex"]["allows"]
    assert g["lights.quick"]["alex"]["strength"] == "checked" and "its own login" not in g["lights.quick"]["alex"]["allows"]


# ── the table -> the house service's config ────────────────────────────────────────────────────────────────────────

def test_no_table_is_byte_for_byte_the_config_as_before(env):
    agents = {n: a for n, a in AGENTS.items() if house_host.uses_house(a)}
    before = json.dumps(house_host.service_config(agents, TOKENS, HA), indent=1, sort_keys=True, ensure_ascii=False)
    assert json.dumps(config(env), indent=1, sort_keys=True, ensure_ascii=False) == before
    # A table that lowers only other areas, or sets a cell back to its definition's level, changes nothing either.
    data = pt.load(env, "household")
    pt.put(data, "alex", "calendar.own_write", "suggest", "tell", "robin")
    pt.put(data, "alex", "lights.quick", "none", "tell", "robin")              # asked by Logos, not the house service
    pt.put(data, "alex", "lights.lights", "read", "tell", "robin")
    pt.put(data, "alex", "lights.lights", "tell", "tell", "robin")
    pt.save(env, "household", data)
    assert json.dumps(config(env), indent=1, sort_keys=True, ensure_ascii=False) == before
    assert "levels" not in before and house_host.DASHBOARD_TOKEN not in before


def test_lowered_levels_reach_the_config_with_a_token_for_logos_own_screens(env):
    lower(env, "alex", lights="read")
    lower(env, "household", scenes="none")
    lower(env, "robin", lights="none")                  # robin has no lights: nothing of it reaches the service
    assert pt.house_levels(env) == {"alex": {"light": "read", "scene": "none"}, "household": {"scene": "none"},
                                    "robin": {"light": "none", "scene": "none"}}
    c = config(env)["agents"]
    assert c["alex"]["levels"] == {"light": "read", "scene": "none"} and c["household"]["levels"] == {"scene": "none"}
    assert c["robin"]["levels"] == {"scene": "none"}
    assert c["alex"]["domains"] == ["light", "scene", "todo"] and c["alex"]["token"] == "tok-alex"   # what it is given: as before
    # Logos's own screens: a token of their own per lowered agent, from Logos's key, never the agent's.
    tok = c["alex"][house_host.DASHBOARD_TOKEN]
    assert len(tok) == 64 and tok != "tok-alex" and tok != c["household"][house_host.DASHBOARD_TOKEN]
    assert tok == house_host.dashboard_token(env, "alex")


def test_the_host_picks_the_screens_token_only_while_lowered(env):
    rt = types.SimpleNamespace(env=env, secret=lambda name, key: TOKENS[name])
    host = house_host.HouseHost(rt)
    assert host.screen_token("alex") == "tok-alex"
    lower(env, "alex", lights="none")
    assert host.screen_token("alex") == house_host.dashboard_token(env, "alex") and host.screen_token("household") == "tok-house"
    lower(env, "alex", lights="tell", quick="none")                 # quick commands only: the service knows nothing of it
    assert host.screen_token("alex") == "tok-alex"


# ── what the house service refuses ─────────────────────────────────────────────────────────────────────────────────

def test_look_only_lists_the_lights_and_refuses_every_switch(env):
    lower(env, "alex", lights="read")
    svc, ha = service(env)
    assert tools(svc, "alex")[:1] == ["list_lights"] and "set_lights" not in tools(svc, "alex")
    assert not {"list_scenes", "activate_scene"} & set(tools(svc, "alex"))
    assert "add_items" in tools(svc, "alex")                                       # the lists are another area
    kind, out = call(svc, "alex", "list_lights")
    assert kind == "ok" and out["rooms"]
    kind, text = call(svc, "alex", "set_lights", {"targets": ["Kitchen"], "on": False})
    assert kind == "refused" and "look at the lights but not switch" in text and PERMISSIONS in text
    kind, text = call(svc, "alex", "set_lights", {"targets": ["Kitchen"], "on": False, "quick": True})
    assert kind == "refused" and PERMISSIONS in text                               # the quick path: the same
    kind, text = call(svc, "alex", "activate_scene", {"scene": "Relax"})
    assert kind == "refused" and PERMISSIONS in text
    assert call(svc, "alex", "fast_index")[0] == "ok" and "scenes" not in call(svc, "alex", "fast_index")[1]
    assert ha.calls == []                                                          # nothing reached Home Assistant
    # Not lowered: as ever.
    assert call(svc, "household", "set_lights", {"targets": ["Kitchen"], "on": False})[0] == "ok" and len(ha.calls) == 1


def test_no_access_refuses_looking_too_and_scenes_off_leaves_the_lights(env):
    lower(env, "alex", lights="none")
    lower(env, "household", scenes="none")
    svc, ha = service(env)
    assert not {"list_lights", "set_lights", "list_scenes", "activate_scene"} & set(tools(svc, "alex"))
    for tool, args in (("list_lights", {}), ("set_lights", {"targets": ["Kitchen"], "on": True}), ("fast_index", {}),
                       ("list_scenes", {}), ("activate_scene", {"scene": "Relax"})):
        kind, text = call(svc, "alex", tool, args)
        assert kind == "refused" and PERMISSIONS in text and "turned off for you" in text, tool
    assert tools(svc, "household") == ["list_lights", "set_lights"]
    assert call(svc, "household", "list_scenes")[0] == "refused" and "Scenes are turned off" in call(svc, "household", "list_scenes")[1]
    assert call(svc, "household", "set_lights", {"targets": ["Kitchen"], "on": False})[0] == "ok"
    assert "scenes" not in call(svc, "household", "fast_index")[1]
    # A tool its definition never gave it is still simply unknown.
    assert call(svc, "robin", "set_lights", {"targets": ["Kitchen"], "on": True}) == ("error", "unknown tool: set_lights")


def test_logos_own_screens_are_not_bound_by_the_agents_level(env):
    lower(env, "alex", lights="none")
    svc, ha = service(env)
    tok = house_host.dashboard_token(env, "alex")
    assert svc.agent_for_token(tok) is None and svc.person_for_token(tok) == "alex"
    assert svc.person_for_token("tok-alex") is None and svc.person_for_token("") is None
    assert svc.person_for_token(house_host.dashboard_token(env, "household")) is None      # not lowered: no such token
    assert call(svc, "alex", "list_lights", person=True)[0] == "ok"
    assert call(svc, "alex", "set_lights", {"targets": ["Kitchen"], "on": False}, person=True)[0] == "ok" and len(ha.calls) == 1
    # That token is for what its definition gives it (the lights, the scenes, and the lists: the Lists screen is its
    # person's too, tests/unit/test_permission_lists.py): never anything else.
    assert set(tools(svc, "alex", person=True)) >= {"list_lights", "set_lights", "list_scenes", "activate_scene", "list_items"}
    assert call(svc, "household", "list_items", person=True)[0] == "error"          # not among the household agent's domains here
    assert call(svc, "alex", "list_lights", person=False)[0] == "refused"


def test_home_lights_use_the_screens_token(env):
    lower(env, "alex", lights="read")
    svc, ha = service(env)
    seen = []

    def post(url, body, token):
        seen.append(token)
        agent, person = svc.agent_for_token(token), False
        if agent is None:
            agent, person = svc.person_for_token(token), True
        return hs.handle_rpc(svc, agent, json.loads(body), person)

    rt = types.SimpleNamespace(env=env, secret=lambda name, key: TOKENS[name], run=lambda *a, **k: "192.0.2.1")
    out = home.set_lights(rt, "alex", ["Kitchen"], False, post=post)
    assert "error" not in out and len(ha.calls) == 1 and seen == [house_host.dashboard_token(env, "alex")]
    assert home.lights(rt, "alex", post=post)["rooms"]
    home.set_lights(rt, "household", ["Kitchen"], True, post=post)
    assert seen[-1] == "tok-house"


# ── quick commands ─────────────────────────────────────────────────────────────────────────────────────────────────

def quick(tmp_path, env):
    svc, ha = tf.house()
    f = api.FastHome(env, caller=tf.rpc(svc), words=lambda: tf.WORDS, clock=tf.Clock())
    f.definition = lambda agent: tf.HOUSEHOLD
    return f, svc, ha


def test_quick_commands_off_send_everything_to_the_agent(tmp_path, env):
    f, svc, ha = quick(tmp_path, env)
    assert f.attempt("household", "kitchen lights off", "chat:1").handled and len(ha.calls) == 1
    lower(env, "household", quick="none")
    assert f.off("household") and not f.attempt("household", "kitchen lights off", "chat:1").handled
    assert len(ha.calls) == 1                                                      # nothing switched
    assert f._candidate("household", "movie time", {"tool": "set_lights", "targets": ["Lounge"], "on": False}) is None
    assert not f.not_understood("household", "kitchen lights of")
    lower(env, "household", quick="tell")
    assert f.attempt("household", "kitchen lights on", "chat:1").handled and len(ha.calls) == 2
    # Lights lowered: quick commands are off with them, whatever their own cell says.
    lower(env, "household", lights="read")
    assert pt.quick_off(env, "household") and not f.attempt("household", "kitchen lights off", "chat:1").handled


def test_the_quick_path_obeys_the_house_service_when_scenes_are_off(tmp_path, env):
    """The quick path calls the house service as the agent: a level the service holds binds it too."""
    lower(env, "household", scenes="none")
    svc, ha = service(env)
    f = api.FastHome(env, caller=tf.rpc(svc), words=lambda: tf.WORDS, clock=tf.Clock())
    f.definition = lambda agent: tf.HOUSEHOLD
    assert f.catalogue("household").scenes == []
    with pytest.raises(api.HouseRefused, match="Scenes are turned off"):
        f.call("household", "activate_scene", {"scene": "Relax", "quick": True})
    assert f.attempt("household", "kitchen lights off", "chat:1").handled                # the lights: as ever


# ── the change: pairs, ceilings, Undo ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def put(monkeypatch, env):
    runtime = types.SimpleNamespace(defined=lambda: list(AGENTS), load=lambda n: AGENTS[n], env=env)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)
    monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda rt, db: {n: a["owners"] for n, a in AGENTS.items()})
    monkeypatch.setattr(d.auth_db, "write_audit_log", lambda *a, **k: None)
    monkeypatch.setattr(d, "_user", lambda request: who["user"])
    who, applied = {}, []

    def run(body, role="admin"):
        who["user"] = {"id": "u", "username": "robin", "display_name": "Robin", "role": role}

        async def go():
            app = web.Application()
            app["permissions_apply"] = lambda rt: applied.append(1) or "applied"
            p.register(app)
            async with TestClient(TestServer(app)) as c:
                c.session.cookie_jar.update_cookies({"csrf_token": "x"})
                r = await c.put("/api/v2/permissions", json=body, headers={"X-CSRF-Token": "x"})
                return r.status, await r.json()
        return asyncio.run(go())
    run.applied = applied
    return run


def test_put_lowers_the_lights_with_what_needs_them_and_undo_is_one_change(put, env):
    s, out = put({"agent": "alex", "cell": "lights.lights", "level": "read"})
    assert s == 200 and put.applied == [1]
    assert pt.load(env, "household")["agents"] == {"alex": {"lights.lights": "read", "lights.scenes": "none", "lights.quick": "none"}}
    assert {(e["cell"], e["from"], e["to"]) for e in out["done"]} == {
        ("lights.lights", "tell", "read"), ("lights.scenes", "tell", "none"), ("lights.quick", "tell", "none")}
    assert [cells(out)[c]["alex"]["level"] for c in ("lights.lights", "lights.scenes", "lights.quick")] == ["read", "none", "none"]
    # Undo: the levels before, as one change.
    s, out = put({"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {}
    assert cells(out)["lights.quick"]["alex"]["level"] == "tell"


def test_put_raising_scenes_or_quick_brings_the_lights_back(put, env):
    put({"agent": "alex", "cell": "lights.lights", "level": "none"})
    s, out = put({"agent": "alex", "cell": "lights.scenes", "level": "tell"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"lights.quick": "none"}}
    put({"agent": "alex", "cell": "lights.lights", "level": "read"})
    s, out = put({"agent": "alex", "cell": "lights.quick", "level": "tell"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"lights.scenes": "none"}}
    # Scenes or quick commands alone: the lights stay.
    put({"agent": "alex", "cell": "lights.scenes", "level": "tell"})
    s, out = put({"agent": "alex", "cell": "lights.quick", "level": "none"})
    assert pt.load(env, "household")["agents"] == {"alex": {"lights.quick": "none"}}


def test_put_refuses_more_than_the_definition_and_anyone_but_the_admin(put, env):
    assert put({"agent": "alex", "cell": "lights.lights", "level": "act"})[0] == 400
    assert put({"agent": "alex", "cell": "lights.scenes", "level": "read"})[0] == 400          # a scene is on or off
    assert put({"agent": "robin", "cell": "lights.lights", "level": "read"})[0] == 400         # never given the lights
    assert put({"agent": "sam", "cell": "lights.quick", "level": "none"})[0] == 400
    assert put({"agent": "alex", "cell": "devices.switches", "level": "tell"})[0] == 400
    assert put({"agent": "alex", "cell": "lights.lights", "level": "none"}, role="user")[0] == 403
    # An agent given only scenes: lowering and raising them never invents the lights for it.
    assert put({"agent": "robin", "cell": "lights.scenes", "level": "none"})[0] == 200
    assert put({"agent": "robin", "cell": "lights.scenes", "level": "tell"})[0] == 200
    assert pt.load(env, "household")["agents"] == {}


def test_apply_house_restarts_only_a_running_service():
    ups = []

    class Host:
        def __init__(self, rt): pass
        def running(self): return state["running"]
        def up(self): ups.append(1); return True

    state = {"running": False}
    import gateway.house_host as real
    old, real.HouseHost = real.HouseHost, Host
    try:
        assert "applies when it starts" in p.apply_house(object()) and not ups
        state["running"] = True
        assert p.apply_house(object()) == "applied" and ups == [1]
    finally:
        real.HouseHost = old


# ── Settings › Quick commands, the editor (the person's own screen) ────────────────────────────────────────────────

def test_the_quick_commands_editor_lists_the_house_whatever_the_agents_lights_are(env, monkeypatch):
    """A person makes a command by hand in Settings: the lights, rooms and scenes come with the screens' token, so the
    editor still lists them with the agent's own Lights at No access (it had nothing to choose from before)."""
    lower(env, "household", lights="none")
    svc, ha = service(env)

    class Caller:
        def __call__(self, agent, tool, args, person=False):
            out = hs.handle_rpc(svc, agent, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                             "params": {"name": tool, "arguments": dict(args)}}, person)
            if out.get("error") or out["result"]["isError"]:
                raise api.HouseRefused("refused")
            return json.loads(out["result"]["content"][0]["text"])

        def screen(self, agent, tool, args):
            return self(agent, tool, args, person=True)

    f = api.FastHome(env, caller=Caller(), words=lambda: tf.WORDS, clock=tf.Clock())
    monkeypatch.setattr(f, "house_agent", lambda hid, rt: "household")
    with pytest.raises(api.HouseRefused):
        f.catalogue("household")                                   # as the agent: its lights are off
    cat = f.house_catalogue("household", None)
    assert cat is not None and api._targets(cat)                   # the editor: rooms and lights to choose from
    # A caller with no screens' door (a test's plain function) is asked as before.
    plain = api.FastHome(env, caller=lambda a, t, x: Caller()(a, t, x), words=lambda: tf.WORDS, clock=tf.Clock())
    monkeypatch.setattr(plain, "house_agent", lambda hid, rt: "household")
    assert plain.house_catalogue("household", None) is None


def test_the_house_caller_asks_for_a_screen_with_the_screens_token(env, monkeypatch):
    lower(env, "alex", lights="none")
    seen = []
    monkeypatch.setattr(api, "mcp_call", lambda url, tok, tool, args, timeout=5.0: seen.append((tok, tool)) or {})
    rt = types.SimpleNamespace(env=env, secret=lambda name, key: TOKENS[name], run=lambda *a, **k: "192.0.2.1",
                               load=lambda n: AGENTS[n])
    caller = api.HouseCaller(lambda: rt)
    caller("alex", "fast_index", {})
    caller.screen("alex", "fast_index", {})
    caller.screen("household", "fast_index", {})                   # not lowered: its own token, as ever
    assert seen == [("tok-alex", "fast_index"), (house_host.dashboard_token(env, "alex"), "fast_index"),
                    ("tok-house", "fast_index")]
