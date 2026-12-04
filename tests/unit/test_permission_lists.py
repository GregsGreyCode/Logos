"""Settings › Permissions, stage 2, Lists (4 Dec): the two cells and their ceilings, the house service's config built
from the household's table, what the house service then refuses (each kind of list on its own), Logos's own screens
(the Lists screen and Home's lists: the person's, not bound by an agent's lowered level), quick list commands (which
follow the Lists cells, not the Quick commands cell), and the PUT with its Undo. Every name and id is a placeholder."""
import asyncio
import copy
import json
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d
from gateway import fast_home_api as api
from gateway import home, house_host, house_service as hs
from gateway import permission_table as pt, permissions as p
from tests.unit import test_quick_scenes_lists as tq
from tests.unit.test_fast_home import rpc

ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"],
        "house": {"enabled": True, "domains": ["light", "scene", "todo"]}, "model": {"provider": "lmstudio", "default": "m"}}
ROBIN = {"name": "robin", "display_name": "Robin's agent", "owners": ["robin"],
         "house": {"enabled": True, "domains": ["light"]}, "model": {"provider": "lmstudio", "default": "m"}}
SAM = {"name": "sam", "display_name": "Sam's agent", "owners": ["sam"], "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["alex", "robin", "sam"],
             "house": {"enabled": True, "domains": ["light", "scene", "todo"]}, "model": {"provider": "lmstudio", "default": "m"}}
AGENTS = {"alex": ALEX, "robin": ROBIN, "sam": SAM, "household": HOUSEHOLD}
HA = {"url": "http://192.0.2.10", "token": "ha-token"}
TOKENS = {"alex": "tok-alex", "robin": "tok-robin", "household": "tok-house"}
PERMISSIONS = "Settings › Permissions"
CHANGING = {"add_items", "change_item", "move_item", "tick_items", "remove_items", "create_list"}


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def cells(out):
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}


def lower(env, agent, **levels):
    """Write the household's table: ``household=…``, ``personal=…`` (the Lists cells), ``quick=…`` (Lights) for one agent."""
    data = pt.load(env, "household")
    for cell, level in levels.items():
        pt.put(data, agent, f"lights.{cell}" if cell in ("quick", "lights") else f"lists.{cell}", level, "tell", "robin")
    pt.save(env, "household", data)


def config(env):
    agents = {n: a for n, a in AGENTS.items() if house_host.uses_house(a)}
    levels = house_host.table_levels(env)
    return house_host.service_config(agents, TOKENS, HA, None, levels,
                                     {n: house_host.dashboard_token(env, n) for n in levels})


def service(env, tmp_path, ha=None):
    """The house service as its config makes it, with a shopping list, an Ideas list and Alex's own "Games"."""
    ha = ha or tq.HA()
    store = hs.PersonalLists(str(tmp_path / "lists"))
    store.save("alex", [{"name": "Games", "owner": "alex", "created_at": store.now(),
                         "items": [{"text": "Chess", "done": False}]}])
    svc = hs.Service(hs.HomeAssistant(HA["url"], HA["token"], http=ha, ws=tq.ws), config(env)["agents"],
                     log=lambda m: None, sleep=lambda s: None, personal=store)
    return svc, ha


def call(svc, agent, tool, args=None, person=False):
    out = hs.handle_rpc(svc, agent, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": tool, "arguments": args or {}}}, person)
    if out.get("error"):
        return "error", out["error"]["message"]
    text = out["result"]["content"][0]["text"]
    return ("refused", text) if out["result"]["isError"] else ("ok", json.loads(text))


def tools(svc, agent, person=False):
    return {t["name"] for t in hs.handle_rpc(svc, agent, {"id": 1, "method": "tools/list"}, person)["result"]["tools"]}


def names(out):
    return sorted((l["list"], l["kind"]) for l in out["lists"])


def games(tmp_path):
    return [i["text"] for l in json.loads((tmp_path / "lists" / "alex.json").read_text())["lists"] for i in l["items"]]


# ── the cells and their ceilings ───────────────────────────────────────────────────────────────────────────────────

def test_the_lists_cells_offer_only_lower_levels_up_to_the_definition(env):
    out = p.derive(AGENTS, sorted(AGENTS), env)
    g = cells(out)
    ed = lambda ab, a: g[ab][a].get("edit") or {}
    for cell_id in ("lists.household", "lists.personal"):
        assert ed(cell_id, "alex")["options"] == ["none", "read", "tell"] and ed(cell_id, "alex")["default"] == "tell"
        assert "house service" in ed(cell_id, "alex")["applies"] and "Lists screen" in ed(cell_id, "alex")["applies"]
    assert ed("lists.household", "household")["options"] == ["none", "read", "tell"]
    # The household agent never has a personal list; an agent without the lists, or without the house: nothing to lower.
    assert "options" not in ed("lists.personal", "household") and g["lists.personal"]["household"]["locked"]
    assert all("options" not in ed(c, a) and ed(c, a)["reason"] for c in ("lists.household", "lists.personal")
               for a in ("robin", "sam"))
    assert next(a for a in out["areas"] if a["id"] == "lists")["editable"]


def test_the_household_agents_prepared_copy_cannot_be_lowered_here(env):
    """A household without Home Assistant: its agent reads a copy Logos writes into its brain, not the house service."""
    g = p.Agent("household", HOUSEHOLD, None)
    edit = p._edit("lists.household", "read", g, p.Facts(AGENTS, env, None), False)
    assert "options" not in edit and "copy" in edit["reason"]


def test_a_lowered_cell_says_so_and_each_kind_is_on_its_own(env):
    lower(env, "alex", household="read")
    g = cells(p.derive(AGENTS, sorted(AGENTS), env, levels=pt.overrides(env)))
    shared, own = g["lists.household"]["alex"], g["lists.personal"]["alex"]
    assert shared["level"] == "read" and shared["strength"] == "checked" and shared["note"] == "look only"
    assert PERMISSIONS in shared["allows"] and shared["edit"]["changed"] and shared["edit"]["default"] == "tell"
    assert own["level"] == "tell" and not own["edit"]["changed"]                     # its person's own lists: untouched
    assert g["lists.household"]["household"]["level"] == "tell"                      # nobody else's
    lower(env, "alex", household="tell", personal="none")
    g = cells(p.derive(AGENTS, sorted(AGENTS), env, levels=pt.overrides(env)))
    assert g["lists.household"]["alex"]["level"] == "tell" and g["lists.personal"]["alex"]["level"] == "none"
    assert g["lists.personal"]["alex"]["note"] == "turned off here" and "Lists screen" in g["lists.personal"]["alex"]["allows"]
    # Lowering a list never touches the lights, scenes or quick commands.
    assert [g[c]["alex"]["level"] for c in ("lights.lights", "lights.scenes", "lights.quick")] == ["tell"] * 3


# ── the table -> the house service's config ────────────────────────────────────────────────────────────────────────

def test_no_table_is_byte_for_byte_the_config_as_before(env):
    agents = {n: a for n, a in AGENTS.items() if house_host.uses_house(a)}
    before = json.dumps(house_host.service_config(agents, TOKENS, HA), indent=1, sort_keys=True, ensure_ascii=False)
    assert json.dumps(config(env), indent=1, sort_keys=True, ensure_ascii=False) == before
    # A table that lowers only other areas, or sets a Lists cell back to its definition's level, changes nothing either.
    data = pt.load(env, "household")
    pt.put(data, "alex", "calendar.own_write", "suggest", "tell", "robin")
    pt.put(data, "alex", "lists.household", "read", "tell", "robin")
    pt.put(data, "alex", "lists.household", "tell", "tell", "robin")
    pt.put(data, "alex", "lists.personal", "none", "tell", "robin")
    pt.put(data, "alex", "lists.personal", "tell", "tell", "robin")
    pt.save(env, "household", data)
    assert json.dumps(config(env), indent=1, sort_keys=True, ensure_ascii=False) == before
    assert "levels" not in before and house_host.DASHBOARD_TOKEN not in before


def test_lowered_lists_reach_the_config_with_a_token_for_logos_own_screens(env):
    lower(env, "alex", household="read", personal="none")
    lower(env, "household", household="none", personal="read")     # the household agent has no personal lists
    lower(env, "robin", household="none", personal="none")         # robin has no lists: nothing of it reaches the service
    assert pt.house_levels(env)["alex"] == {"todo": "read", "personal": "none"}
    c = config(env)["agents"]
    assert c["alex"]["levels"] == {"personal": "none", "todo": "read"} and c["household"]["levels"] == {"todo": "none"}
    assert "levels" not in c["robin"] and house_host.DASHBOARD_TOKEN not in c["robin"]
    assert c["alex"]["domains"] == ["light", "scene", "todo"] and c["alex"]["token"] == "tok-alex"   # what it is given: as before
    assert c["alex"][house_host.DASHBOARD_TOKEN] == house_host.dashboard_token(env, "alex") != "tok-alex"
    # The host picks the screens' token exactly where the config has one.
    rt = types.SimpleNamespace(env=env, secret=lambda name, key: TOKENS[name], load=lambda n: AGENTS[n])
    host = house_host.HouseHost(rt)
    assert host.screen_token("alex") == c["alex"][house_host.DASHBOARD_TOKEN]
    assert host.screen_token("household") == c["household"][house_host.DASHBOARD_TOKEN]
    assert host.screen_token("robin") == "tok-robin"


# ── what the house service refuses ─────────────────────────────────────────────────────────────────────────────────

def test_not_lowered_everything_is_as_before(env, tmp_path):
    svc, ha = service(env, tmp_path)
    assert tools(svc, "alex") >= hs.LIST_TOOLS | {"move_list", "delete_list"}
    assert tools(svc, "household") >= hs.LIST_TOOLS and not {"move_list", "delete_list"} & tools(svc, "household")
    assert names(call(svc, "alex", "list_items")[1]) == [("Games", "personal"), ("Ideas", "shared"), ("Shopping list", "shared")]
    assert call(svc, "alex", "add_items", {"list": "shopping", "items": ["Milk"]})[0] == "ok"
    assert call(svc, "alex", "add_items", {"list": "games", "items": ["Go"]})[0] == "ok"


def test_shared_lists_look_only_and_the_persons_own_as_ever(env, tmp_path):
    lower(env, "alex", household="read")
    svc, ha = service(env, tmp_path)
    assert tools(svc, "alex") >= CHANGING | {"list_items", "delete_list"}        # its person's own lists still change
    assert "move_list" not in tools(svc, "alex")                                   # a move changes both kinds
    assert names(call(svc, "alex", "list_items")[1]) == [("Games", "personal"), ("Ideas", "shared"), ("Shopping list", "shared")]
    for tool, args in (("add_items", {"list": "shopping", "items": ["Milk"]}), ("tick_items", {"list": "shopping", "items": ["Peas"]}),
                       ("remove_items", {"list": "shopping", "items": ["Peas"]}),
                       ("change_item", {"list": "shopping", "item": "Peas", "new_title": "Beans"}),
                       ("move_item", {"list": "shopping", "item": "Peas", "to": "top"}),
                       ("create_list", {"name": "Trip", "shared": True}), ("move_list", {"name": "Games", "to": "shared"})):
        kind, said = call(svc, "alex", tool, args)
        assert kind == "refused" and "look at the shared lists" in said and PERMISSIONS in said, (tool, said)
    assert ha.calls == [] and ha.items() == ["Peas"]
    assert call(svc, "alex", "add_items", {"list": "games", "items": ["Go"]})[0] == "ok" and games(tmp_path) == ["Chess", "Go"]
    assert call(svc, "alex", "create_list", {"name": "Books"})[1]["kind"] == "personal"
    assert call(svc, "household", "add_items", {"list": "shopping", "items": ["Milk"]})[0] == "ok"      # nobody else's


def test_both_kinds_look_only_offers_reading_alone(env, tmp_path):
    lower(env, "alex", household="read", personal="read")
    svc, ha = service(env, tmp_path)
    assert tools(svc, "alex") & (hs.LIST_TOOLS | {"move_list", "delete_list"}) == {"list_items"}
    assert len(call(svc, "alex", "list_items")[1]["lists"]) == 3
    for tool, args in (("add_items", {"list": "games", "items": ["Go"]}), ("create_list", {"name": "Books"}),
                       ("delete_list", {"name": "Games"}), ("move_list", {"name": "Games", "to": "shared"})):
        kind, said = call(svc, "alex", tool, args)
        assert kind == "refused" and "look at the lists but not change them" in said and PERMISSIONS in said, (tool, said)
    assert games(tmp_path) == ["Chess"] and ha.calls == []


def test_shared_lists_off_are_not_seen_nor_found_by_name(env, tmp_path):
    lower(env, "alex", household="none")
    lower(env, "household", household="none")
    svc, ha = service(env, tmp_path)
    assert names(call(svc, "alex", "list_items")[1]) == [("Games", "personal")]
    kind, said = call(svc, "alex", "list_items", {"shared": "true"})
    assert kind == "refused" and "shared lists are turned off" in said and PERMISSIONS in said
    kind, said = call(svc, "alex", "add_items", {"list": "shopping", "items": ["Milk"]})
    assert kind == "refused" and "no list called" in said and "Shopping" not in said and PERMISSIONS in said
    assert call(svc, "alex", "create_list", {"name": "Trip", "shared": True})[0] == "refused"
    assert call(svc, "alex", "add_items", {"list": "games", "items": ["Go"]})[0] == "ok"
    assert ha.calls == []
    # The household agent has the shared lists only: with those off, no list tool at all, and why when it tries.
    assert not tools(svc, "household") & hs.LIST_TOOLS and "list_lights" in tools(svc, "household")
    kind, said = call(svc, "household", "list_items")
    assert kind == "refused" and "lists are turned off for you" in said and PERMISSIONS in said


def test_personal_lists_off_leave_an_agent_the_shared_lists_only(env, tmp_path):
    lower(env, "alex", personal="none")
    svc, ha = service(env, tmp_path)
    assert tools(svc, "alex") >= hs.LIST_TOOLS and not {"move_list", "delete_list"} & tools(svc, "alex")
    shared_flag = next(t for t in hs.tools_for(svc, "alex") if t["name"] == "list_items")["inputSchema"]["properties"]
    assert "shared" not in shared_flag                                              # nothing personal is offered to choose
    assert names(call(svc, "alex", "list_items")[1]) == [("Ideas", "shared"), ("Shopping list", "shared")]
    for tool, args in (("list_items", {"shared": "false"}), ("add_items", {"list": "games", "items": ["Go"], "shared": "false"}),
                       ("create_list", {"name": "Books", "shared": "false"}), ("delete_list", {"name": "Games"}),
                       ("move_list", {"name": "Shopping list", "to": "personal"})):
        kind, said = call(svc, "alex", tool, args)
        assert kind == "refused" and "personal lists are turned off" in said and PERMISSIONS in said, (tool, said)
    kind, said = call(svc, "alex", "add_items", {"list": "games", "items": ["Go"]})
    assert kind == "refused" and "Games" not in said                                 # not even its name
    assert games(tmp_path) == ["Chess"]
    assert call(svc, "alex", "add_items", {"list": "shopping", "items": ["Milk"]})[0] == "ok"


def test_personal_lists_look_only(env, tmp_path):
    lower(env, "alex", personal="read")
    svc, ha = service(env, tmp_path)
    assert not {"move_list", "delete_list"} & tools(svc, "alex") and tools(svc, "alex") >= CHANGING
    assert ("Games", "personal") in names(call(svc, "alex", "list_items")[1])
    for tool, args in (("add_items", {"list": "games", "items": ["Go"]}), ("tick_items", {"list": "games", "items": ["Chess"]}),
                       ("create_list", {"name": "Books"}), ("delete_list", {"name": "Games"})):
        kind, said = call(svc, "alex", tool, args)
        assert kind == "refused" and "personal lists but not change them" in said and PERMISSIONS in said, (tool, said)
    assert games(tmp_path) == ["Chess"]
    assert call(svc, "alex", "add_items", {"list": "shopping", "items": ["Milk"]})[0] == "ok"


# ── Logos's own screens: the person's lists, whatever the agent may do ─────────────────────────────────────────────

def test_logos_own_screens_work_the_lists_with_everything_lowered(env, tmp_path):
    lower(env, "alex", household="none", personal="none")
    svc, ha = service(env, tmp_path)
    assert call(svc, "alex", "list_items")[0] == "refused"
    assert tools(svc, "alex", person=True) >= hs.LIST_TOOLS | {"move_list", "delete_list"}
    assert names(call(svc, "alex", "list_items", person=True)[1]) == [("Games", "personal"), ("Ideas", "shared"), ("Shopping list", "shared")]
    assert call(svc, "alex", "add_items", {"list": "shopping", "items": ["Milk"]}, person=True)[0] == "ok"
    assert call(svc, "alex", "add_items", {"list": "games", "items": ["Go"], "shared": "false"}, person=True)[0] == "ok"
    assert call(svc, "alex", "create_list", {"name": "Books"}, person=True)[1]["kind"] == "personal"
    assert call(svc, "alex", "delete_list", {"name": "Books"}, person=True)[0] == "ok"
    assert ha.items() == ["Peas", "Milk"] and games(tmp_path) == ["Chess", "Go"]
    # The screens' call over, the agent's own next one is refused as before (nothing is left switched on).
    assert call(svc, "alex", "list_items")[0] == "refused" and call(svc, "alex", "add_items", {"list": "games", "items": ["X"]})[0] == "refused"
    # Never more than its definition gives: the household agent's token for the screens has no personal lists.
    lower(env, "household", household="read")
    svc, ha = service(env, tmp_path)
    assert names(call(svc, "household", "list_items", person=True)[1]) == [("Ideas", "shared"), ("Shopping list", "shared")]
    assert call(svc, "household", "list_items", {"shared": "false"}, person=True)[0] == "refused"


def test_the_lists_screen_and_homes_lists_use_the_screens_token(env, tmp_path):
    lower(env, "alex", household="none", personal="none")
    lower(env, "household", household="read")
    svc, ha = service(env, tmp_path)
    seen = []

    def post(url, body, token):
        seen.append(token)
        agent, person = svc.agent_for_token(token), False
        if agent is None:
            agent, person = svc.person_for_token(token), True
        return hs.handle_rpc(svc, agent, json.loads(body), person)

    rt = types.SimpleNamespace(env=env, secret=lambda name, key: TOKENS[name], run=lambda *a, **k: "192.0.2.1",
                               load=lambda n: AGENTS[n])
    mine, house = house_host.dashboard_token(env, "alex"), house_host.dashboard_token(env, "household")
    out = home.all_lists(rt, "alex", post=post)                                     # the Lists screen
    assert sorted(l["name"] for l in out["lists"]) == ["Games", "Ideas", "Shopping list"]
    assert home.list_change(rt, "alex", "add", {"list": "Games", "items": ["Go"], "shared": False}, post=post).get("added") == ["Go"]
    assert home.list_change(rt, "alex", "tick", {"list": "Shopping list", "items": ["Peas"], "shared": True}, post=post).get("ticked") == ["Peas"]
    assert [l["name"] for l in home.lists(rt, "household", post=post)["lists"]] == ["Ideas", "Shopping list"]   # Home's lists
    assert home.tick_item(rt, "household", "Shopping list", "Peas", done=False, post=post) == {"ok": True}
    assert seen == [mine, mine, mine, house, house] and ha.items() == ["Peas"]
    # An agent that is not lowered: its own token, as before.
    lower(env, "household", household="tell")
    svc, ha = service(env, tmp_path)
    home.lists(rt, "household", post=post)
    assert seen[-1] == "tok-house"


# ── quick list commands follow the Lists cells, not the Quick commands cell ────────────────────────────────────────

def fast(env, tmp_path):
    svc, ha = service(env, tmp_path)
    f = api.FastHome(env, caller=rpc(svc), words=lambda: [], clock=tq.Clock())
    defs = {"household": HOUSEHOLD, "alex": ALEX}
    f.definition = lambda agent: defs[agent]
    return f, svc, ha


def test_a_quick_list_command_is_refused_with_the_shared_lists_lowered(env, tmp_path):
    lower(env, "household", household="read")
    f, svc, ha = fast(env, tmp_path)
    assert f.lists.attempt("household", "what's on the list?", "speaker:pe1").reply == "On the shopping list: peas."
    assert not f.lists.attempt("household", "add milk to the shopping list", "speaker:pe1").handled    # the agent answers
    assert ha.items() == ["Peas"] and ha.calls == []
    lower(env, "household", household="none")
    f, svc, ha = fast(env, tmp_path)
    assert not f.lists.attempt("household", "what's on the list?", "speaker:pe1").handled
    assert not f.lists.attempt("household", "add milk to the shopping list", "speaker:pe1").handled
    assert ha.calls == []
    assert f.attempt("household", "turn on harbour", "speaker:pe1").handled         # the lights and scenes: as ever


def test_quick_commands_off_leaves_the_list_commands_working(env, tmp_path):
    f, svc, ha = fast(env, tmp_path)
    q = f.offer("household", "we're out of milk", {"tool": "add_items", "list": "shopping", "items": ["Milk"]}, "session:s1", lang="en")
    assert q and f.attempt("household", "yes please", "speaker:pe1", offer_context="session:s1").intent == "remembered"
    lower(env, "household", quick="none")
    assert f.off("household") and not f.attempt("household", "turn on harbour", "speaker:pe1").handled   # no light, no scene
    out = f.lists.attempt("household", "add eggs to the shopping list", "speaker:pe1")
    assert out.handled and ha.items() == ["Peas", "Eggs"]                           # the built-in words
    out = f.attempt("household", "we're out of milk", "speaker:pe1")
    assert out.handled and out.intent == "list_add" and ha.items() == ["Peas", "Eggs", "Milk"]   # the remembered one
    assert f.attempt("household", "undo", "speaker:pe1").handled and ha.items() == ["Peas", "Eggs"]
    # Learning is split by what the words are about (Greg, 4 Dec): with quick commands off a list's wording is still
    # learnt (it follows the Lists cells), a light's is not.
    assert f.offer("household", "we need bread", {"tool": "add_items", "list": "shopping", "items": ["Bread"]}, "session:s2")
    assert f.offer("household", "make it cosy", {"tool": "set_lights", "lights": ["harbour"], "state": "on"}, "session:s3") == ""
    # With the lists lowered too, the remembered one goes to the agent.
    lower(env, "household", household="read")
    f2, svc, ha = fast(env, tmp_path)
    assert not f2.lists.attempt("household", "add eggs to the shopping list", "speaker:pe1").handled
    assert not f2.attempt("household", "we're out of milk", "speaker:pe1").handled and ha.calls == []


def test_a_list_wording_is_learnt_by_the_lists_cells_and_a_lights_by_quick_commands(env, tmp_path):
    bread = {"tool": "add_items", "list": "shopping", "items": ["Bread"]}
    # The shared lists lowered: no list wording is offered, though quick commands are on and the lights' are as ever.
    for level in ("read", "none"):
        lower(env, "household", household=level)
        f, svc, ha = fast(env, tmp_path)
        assert pt.lists_off(env, "household") and not f.off("household")
        assert f.offer("household", "we need bread", bread, f"session:{level}") == ""
    # Only the person's own lists lowered: the household's shared lists, and so their wordings, are untouched.
    lower(env, "household", household="tell")
    lower(env, "alex", personal="none")
    f, svc, ha = fast(env, tmp_path)
    assert not pt.lists_off(env, "alex") and not pt.lists_off(env, "household")
    assert f.offer("household", "we need bread", bread, "session:ok")
    # Its lights lowered (which turns quick commands off with them): a list's wording is still learnt, and done.
    lower(env, "household", lights="none")
    f, svc, ha = fast(env, tmp_path)
    assert f.off("household") and not f.lists_off("household")
    assert f.offer("household", "we are out of butter", {"tool": "add_items", "list": "shopping", "items": ["Butter"]}, "session:b")
    assert f.attempt("household", "yes", "speaker:pe1", offer_context="session:b").intent == "remembered"
    out = f.attempt("household", "we are out of butter", "speaker:pe1")
    assert out.handled and out.intent == "list_add" and ha.items() == ["Peas", "Butter"]


# ── the change: ceilings, each kind on its own, Undo ───────────────────────────────────────────────────────────────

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


def test_put_lowers_one_kind_of_list_alone_and_undo_puts_it_back(put, env):
    s, out = put({"agent": "alex", "cell": "lists.household", "level": "read"})
    assert s == 200 and put.applied == [1]
    assert pt.load(env, "household")["agents"] == {"alex": {"lists.household": "read"}}        # nothing goes with it
    assert [(e["cell"], e["from"], e["to"]) for e in out["done"]] == [("lists.household", "tell", "read")]
    assert cells(out)["lists.household"]["alex"]["level"] == "read" and cells(out)["lists.personal"]["alex"]["level"] == "tell"
    s, out = put({"agent": "alex", "cell": "lists.personal", "level": "none"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"lists.household": "read", "lists.personal": "none"}}
    # Undo: the level before.
    s, out = put({"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"lists.household": "read"}}
    s, out = put({"agent": "alex", "cell": "lists.household", "level": "tell"})
    assert s == 200 and pt.load(env, "household")["agents"] == {}


def test_put_refuses_more_than_the_definition_and_anyone_but_the_admin(put, env):
    assert put({"agent": "alex", "cell": "lists.household", "level": "act"})[0] == 400
    assert put({"agent": "alex", "cell": "lists.personal", "level": "suggest"})[0] == 400      # not a level a list has
    assert put({"agent": "robin", "cell": "lists.household", "level": "read"})[0] == 400       # never given the lists
    assert put({"agent": "sam", "cell": "lists.personal", "level": "none"})[0] == 400
    assert put({"agent": "household", "cell": "lists.personal", "level": "read"})[0] == 400    # locked: never anyone's
    assert put({"agent": "alex", "cell": "lists.household", "level": "none"}, role="user")[0] == 403
    assert put({"agent": "household", "cell": "lists.household", "level": "none"})[0] == 200
    assert pt.load(env, "household")["agents"] == {"household": {"lists.household": "none"}}
