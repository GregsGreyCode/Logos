"""Settings › Permissions, stage 2, area 6 (4 Dec): the rest, one at a time. Websites first: "Search and read the web"
can be turned off for an agent; the web reader then refuses its ``search_web`` and ``read_page`` (the weather, the
homelab's notes and feature requests stay). It is the reader's own refusal, from its config
(gateway/web_host.reader_config); with no table that config is byte for byte what it was.

Timers: the agent's own timer tool on or off, asked by Logos at each call (gateway/timers_api.agent_op). What people
say to the speaker, type in a chat or tap on the Timers card is theirs and never changed.

Agent-to-agent: each kind of message an agent sends on the noticeboard, on or off; the noticeboard refuses a kind
turned off for the sender (``no_send`` in its config). Answering what it was asked always stays.

Skills: searching and taking from the household's library on or off, asked by Logos at each call
(gateway/skills_library.handle_agent). Its own skills and sharing are not editable, and say why.

Home network (the household agent only): the homelab menu (No access, or Read: no requests for a change), asked by
Logos's gate at each call; the homelab's alerts, refused by the alerts service from a file it reads at each call.

Model: "Ask Claude" on or off, refused by the advisor from a file it reads at each call. The local model (the agent's
brain) and a paid model as its brain (never) are not editable."""
import asyncio
import json
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d
from gateway import permission_table as pt, permissions as p
from gateway import advisor_host as adh, advisor_service as ads
from gateway import alerts_host as ah, alerts_service as als, homelab_gate as hg
from gateway import noticeboard as nb, noticeboard_host as nh
from gateway import skills_library as sl
from gateway import timers_api
from gateway import web_host as wh, web_service as ws

ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"], "noticeboard": True,
        "web": {"enabled": True}, "advisor": {"enabled": True, "person": "alex"},
        "calendar": {"enabled": True, "person": "alex", "free_busy": {"robin": "robin"}},
        "model": {"provider": "lmstudio", "default": "m"}}
ROBIN = {"name": "robin", "display_name": "Robin's agent", "owners": ["robin"], "noticeboard": True,
         "web": {"enabled": True}, "calendar": {"enabled": True, "person": "robin"},
         "model": {"provider": "lmstudio", "default": "m"}}
SAM = {"name": "sam", "display_name": "Sam's agent", "owners": ["sam"], "timers": False, "skills_library": False,
       "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household",
             "owners": ["alex", "robin", "sam"], "noticeboard": True, "web": {"enabled": True},   # (never the web all the same)
             "homelab": {"enabled": True, "changes": True}, "homelab_alerts": {"enabled": True},
             "calendar": {"enabled": True}, "model": {"provider": "lmstudio", "default": "m"}}
AGENTS = {"alex": ALEX, "robin": ROBIN, "sam": SAM, "household": HOUSEHOLD}


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def cells(out):
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}


def grid(env, levels=None):
    return cells(p.derive(AGENTS, sorted(AGENTS), env, levels=levels))


def ed(g, ab, agent):
    return g[ab][agent].get("edit") or {}


def dump(cfg):
    return json.dumps(cfg, indent=1, sort_keys=True, ensure_ascii=False)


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


from tests.unit.test_skills_library import SKILL, app_with  # noqa: E402,F401  (the library's app: alex, sam, household)


def call(svc, agent, tool, args=None, search=True):
    out = ws.handle_rpc(svc, agent, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": tool, "arguments": args or {}}}, search)
    return out


def listed(svc, agent, search=True):
    return [t["name"] for t in ws.handle_rpc(svc, agent, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, search)["result"]["tools"]]


# ── Websites ────────────────────────────────────────────────────────────────────────────────────────────────────

TOKENS = {"alex": "ta", "robin": "tr", "household": "th"}


def test_web_no_table_is_the_reader_config_byte_for_byte(env):
    before = dump(wh.reader_config(AGENTS, TOKENS, ["Juniper"], ["Rose"]))
    assert set(json.loads(before)["agents"]) == {"alex", "robin"}                 # never the household agent
    assert dump(wh.reader_config(AGENTS, TOKENS, ["Juniper"], ["Rose"], web_off=wh.table_web_off(env))) == before   # no file
    assert wh.table_web_off(None) == []
    # Cells of other areas, and this one at its own level, change nothing either.
    pt.save(env, "household", {"agents": {"alex": {"calendar.own_write": "none", "web.search": "read", "lists.household": "read"}}})
    assert pt.web_off(env) == []
    assert dump(wh.reader_config(AGENTS, TOKENS, ["Juniper"], ["Rose"], web_off=wh.table_web_off(env))) == before


def test_web_off_goes_into_the_agents_entry_and_never_adds_an_agent(env):
    pt.save(env, "household", {"agents": {"alex": {"web.search": "none"}, "household": {"web.search": "none"},
                                          "sam": {"web.search": "none"}}})
    assert pt.web_off(env) == ["alex", "household", "sam"]
    cfg = wh.reader_config(AGENTS, TOKENS, [], [], web_off=wh.table_web_off(env))
    assert cfg["agents"] == {"alex": {"token": "ta", "web": "none"}, "robin": {"token": "tr"}}


def reader(agents):
    seen = []
    svc = ws.Service("http://search.invalid:8080", agents, ws.Filter([], []),
                     fetch=lambda url: seen.append(url) or {"results": [], "answers": []}, log=lambda m: None)
    svc.pages = types.SimpleNamespace(model="m", read=lambda agent, url, q, seen=None: svc.seen.append(url) or {"answer": "x"})
    svc.place = {"lat": 51.5, "lon": -0.1}
    svc.seen = seen
    return svc


def test_the_reader_refuses_a_lowered_agents_search_and_pages_and_names_settings():
    svc = reader({"alex": {"token": "ta", "web": "none"}, "robin": {"token": "tr"}})
    assert svc.web_off == {"alex"}
    # Not offered any more; the tools that do not go out onto the web stay.
    assert listed(svc, "alex") == ["add_private_name", "weather"]
    assert listed(svc, "robin") == ["search_web", "add_private_name", "read_page", "find_table", "weather"]
    for tool, args in (("search_web", {"query": "boiler service"}), ("read_page", {"url": "https://example.org/", "question": "?"})):
        out = call(svc, "alex", tool, args)["result"]
        assert out["isError"] and "Settings › Permissions" in out["content"][0]["text"] and "do not try again" in out["content"][0]["text"]
    assert svc.seen == []                                                          # nothing left the house
    with pytest.raises(ws.Refused, match="Settings › Permissions"):
        svc.search_web("alex", "boiler service")
    with pytest.raises(ws.Refused, match="Settings › Permissions"):
        svc.read_page("alex", "https://example.org/", "?")
    # The other agent is untouched.
    assert "isError" not in call(svc, "robin", "search_web", {"query": "boiler service"})["result"] and len(svc.seen) == 1
    assert "isError" not in call(svc, "robin", "read_page", {"url": "https://example.org/", "question": "?"})["result"]


def test_web_cells_what_may_be_lowered_and_what_is_fixed(env):
    g = grid(env)
    assert ed(g, "web.search", "alex")["options"] == ["none", "read"] and "web reader" in ed(g, "web.search", "alex")["applies"]
    # No web in its definition, and the household agent (never, whatever its definition says): nothing to lower.
    assert "options" not in ed(g, "web.search", "sam") and ed(g, "web.search", "sam")["reason"]
    assert g["web.search"]["household"]["locked"] and "options" not in ed(g, "web.search", "household")
    # The sites its people chose, and asking them, are not changed here: each says why.
    for ab in ("web.always", "web.ask"):
        assert "options" not in ed(g, ab, "alex") and "sandbox" in ed(g, ab, "alex")["reason"]
    g = grid(env, {"alex": {"web.search": "none"}})
    c = g["web.search"]["alex"]
    assert c["level"] == "none" and c["strength"] == "checked" and c["note"] == "turned off here" and "weather" in c["allows"]
    assert ed(g, "web.search", "alex")["default"] == "read" and g["web.search"]["robin"]["level"] == "read"
    # The reader's config and the grid agree (the pin of tests/unit/test_permissions.py, with a table).
    cfg = wh.reader_config(AGENTS, TOKENS, [], [], web_off=["alex"])
    assert {n for n, a in cfg["agents"].items() if a.get("web") != "none"} == {n for n in AGENTS if g["web.search"][n]["level"] == "read"}


def test_the_restaurant_links_cell_is_on_by_default_lowered_alone_or_with_the_web(env):
    g = grid(env)
    assert g["web.tables"]["alex"]["level"] == "suggest" and ed(g, "web.tables", "alex")["options"] == ["none", "suggest"]
    assert "options" not in ed(g, "web.tables", "sam") and g["web.tables"]["household"]["locked"]
    g = grid(env, {"alex": {"web.tables": "none"}})
    assert g["web.tables"]["alex"]["level"] == "none" and g["web.search"]["alex"]["level"] == "read"
    assert pt.tables_off(env) == [] and pt.web_off(env) == []
    pt.save(env, "household", {"agents": {"alex": {"web.tables": "none"}}})
    assert pt.tables_off(env) == ["alex"] and pt.web_off(env) == []
    cfg = wh.reader_config(AGENTS, TOKENS, [], [], tables_off=pt.tables_off(env))
    assert cfg["agents"]["alex"]["tables"] == "none" and "tables" not in cfg["agents"]["robin"]
    assert grid(env, {"alex": {"web.search": "none"}})["web.tables"]["alex"]["level"] == "none"       # no web, no links
    assert ("web.tables", ("none",), "logos_web", ("find_table",)) in pt.TOOLS_OFF


def test_the_shopping_cell_is_on_by_default_lowered_alone_or_with_the_web(env):
    g = grid(env)
    assert g["web.shopping"]["alex"]["level"] == "suggest" and ed(g, "web.shopping", "alex")["options"] == ["none", "suggest"]
    assert "options" not in ed(g, "web.shopping", "sam") and g["web.shopping"]["household"]["locked"]
    assert pt.shopping_off(env) == []
    pt.save(env, "household", {"agents": {"alex": {"web.shopping": "none"}}})
    assert pt.shopping_off(env) == ["alex"] and pt.web_off(env) == []
    cfg = wh.reader_config(AGENTS, TOKENS, [], [], shopping_off=pt.shopping_off(env), shop_token="t")
    assert cfg["agents"]["alex"]["shopping"] == "none" and "shopping" not in cfg["agents"]["robin"]
    assert cfg["shop"] == {"token": "t"} and "shop" not in wh.reader_config(AGENTS, TOKENS, [], [])
    assert grid(env, {"alex": {"web.search": "none"}})["web.shopping"]["alex"]["level"] == "none"
    assert ("web.shopping", ("none",), "logos_web", ("find_product",)) in pt.TOOLS_OFF


def test_put_web_off_and_undo_and_the_ceiling(put, env):
    s, out = put({"agent": "alex", "cell": "web.search", "level": "none"})
    assert s == 200 and put.applied == [1] and pt.load(env, "household")["agents"] == {"alex": {"web.search": "none"}}
    assert [(e["cell"], e["from"], e["to"]) for e in out["done"]] == [("web.search", "read", "none")]
    assert cells(out)["web.search"]["alex"]["level"] == "none"
    s, out = put({"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {} and cells(out)["web.search"]["alex"]["level"] == "read"
    assert put({"agent": "household", "cell": "web.search", "level": "read"})[0] == 400     # never the household agent
    assert put({"agent": "sam", "cell": "web.search", "level": "read"})[0] == 400           # not more than its definition
    assert put({"agent": "alex", "cell": "web.search", "level": "tell"})[0] == 400          # not a level of this cell
    assert put({"agent": "alex", "cell": "web.always", "level": "none"})[0] == 400          # its people's, in Settings › Sites
    s, _ = put({"agent": "alex", "cell": "web.search", "level": "none"}, role="user")
    assert s == 403 and pt.load(env, "household")["agents"] == {}


def test_only_the_services_that_hold_a_changed_cell_are_applied(monkeypatch):
    done = []
    monkeypatch.setattr(p, "APPLY", {n: (lambda rt, n=n: done.append(n) or "applied") for n in p.APPLY})
    monkeypatch.setattr(p, "apply_speaker", lambda rt: done.append("speaker") or "applied")
    assert p.apply_services(object(), {"web.search"}) == "applied" and done == ["web"]
    done.clear()
    assert p.apply_services(object(), {"calendar.from_email", "email.read", "lists.personal"}) == "applied"
    assert sorted(done) == ["house", "mail"]
    done.clear()
    assert p.apply_services(object(), {"agents.requests"}) == "applied" and done == ["board"]
    done.clear()
    assert p.apply_services(object(), {"network.alerts", "network.homelab"}) == "applied" and done == ["alerts"]
    done.clear()
    assert p.apply_services(object(), {"model.advisor"}) == "applied" and done == ["advisor"]
    done.clear()
    assert p.apply_services(object(), {"lights.quick"}) == "applied" and done == []          # asked at each command
    assert p.apply_services(object(), {"speaker.say"}) == "applied" and done == ["speaker"]
    done.clear()
    p.apply_services(object())                                                                # every one, as at a deploy
    assert sorted(done) == sorted(list(p.APPLY) + ["speaker"])


# ── Timers ──────────────────────────────────────────────────────────────────────────────────────────────────────

def timer_app(env, tmp_path):
    t = timers_api.Timers(env, clock=lambda: 1000.0, path=tmp_path / "timers.json")
    fast = types.SimpleNamespace(definition=lambda agent: AGENTS[agent], household=lambda definition: "h")
    return {"timers": t, "fast_home": fast}, t


def test_timers_off_refuses_the_agents_tool_at_each_call_and_names_settings(env, tmp_path):
    app, t = timer_app(env, tmp_path)
    op = lambda agent, **body: asyncio.run(timers_api.agent_op(app, agent, body))
    assert op("alex", action="set", duration="10 minutes")["done"] is True           # no table: as before
    pt.save(env, "household", {"agents": {"alex": {"timers.timers": "none"}}})
    assert pt.timers_off(env, "alex") and not pt.timers_off(env, "robin")
    for body in ({"action": "set", "duration": "5 minutes"}, {"action": "list"}, {"action": "cancel"}):
        out = op("alex", **body)
        assert out["done"] is False and "Settings › Permissions" in out["tell"] and "do not try again" in out["tell"]
    assert len(t.store.live("h")) == 1                                                 # nothing set, nothing cancelled
    assert op("robin", action="set", duration="5 minutes")["done"] is True            # the other agent is untouched
    # The person's own ways are Logos's, not the agent's: a timer typed in the chat still starts.
    assert t.handle("timer 3 minutes", context="chat:alex", household="h", who="alex").handled
    assert len(t.store.live("h")) == 3
    # Back on: it holds from the next call, nothing restarted.
    pt.save(env, "household", {"agents": {}})
    assert op("alex", action="list")["done"] is True
    # Its definition's own "timers: false" still says what it always said.
    assert "switched off for you" in op("sam", action="list")["tell"]


def test_timers_off_never_raises_on_a_broken_table(env):
    path = pt._file(env, "household")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    assert pt.timers_off(env, "alex") is False and pt.timers_off({}, "alex") is False


def test_timers_cell_and_put(put, env):
    g = grid(env)
    assert ed(g, "timers.timers", "alex")["options"] == ["none", "tell"] and "nothing restarts" in ed(g, "timers.timers", "alex")["applies"]
    assert ed(g, "timers.timers", "household")["options"] == ["none", "tell"]
    assert "options" not in ed(g, "timers.timers", "sam") and ed(g, "timers.timers", "sam")["reason"]     # timers: false
    c = grid(env, {"alex": {"timers.timers": "none"}})["timers.timers"]["alex"]
    assert c["level"] == "none" and c["strength"] == "checked" and c["note"] == "turned off here" and "Timers card" in c["allows"]
    s, out = put({"agent": "alex", "cell": "timers.timers", "level": "none"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"timers.timers": "none"}}
    s, out = put({"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {}
    assert put({"agent": "sam", "cell": "timers.timers", "level": "tell"})[0] == 400          # not more than its definition
    assert put({"agent": "alex", "cell": "timers.timers", "level": "act"})[0] == 400          # never without telling
    assert put({"agent": "alex", "cell": "timers.timers", "level": "none"}, role="user")[0] == 403
    assert p.service_of("timers.timers") == ""                                                # asked at each call: no service to restart


# ── Agent-to-agent ──────────────────────────────────────────────────────────────────────────────────────────────

BOARD_TOKENS = {"alex": "ta", "robin": "tr", "household": "th"}


def board_agents():
    return {n: a for n, a in AGENTS.items() if nh.uses_noticeboard(a)}


def test_board_no_table_is_the_noticeboards_config_byte_for_byte(env):
    using = board_agents()
    assert sorted(using) == ["alex", "household", "robin"]
    before = dump(nh.build_config(using, BOARD_TOKENS))
    assert dump(nh.build_config(using, BOARD_TOKENS, None, nh.table_board_off(env))) == before          # no file at all
    assert nh.table_board_off(None) == {}
    pt.save(env, "household", {"agents": {"alex": {"web.search": "none", "agents.messages": "tell", "agents.requests": "suggest"}}})
    assert pt.board_off(env) == {}
    assert dump(nh.build_config(using, BOARD_TOKENS, None, nh.table_board_off(env))) == before
    assert "no_send" not in before


def test_board_off_names_the_kinds_in_the_senders_entry(env):
    pt.save(env, "household", {"agents": {"alex": {"agents.requests": "none"},
                                          "robin": {"agents.messages": "none", "agents.shared_change": "none"}}})
    assert pt.board_off(env) == {"alex": ["question", "reminder"], "robin": ["fyi", "shared_change"]}
    cfg = nh.build_config(board_agents(), BOARD_TOKENS, None, nh.table_board_off(env))["agents"]
    assert cfg["alex"]["no_send"] == ["question", "reminder"] and cfg["robin"]["no_send"] == ["fyi", "shared_change"]
    assert "no_send" not in cfg["household"]
    assert set(k for ks in pt.BOARD_KINDS.values() for k in ks) == set(nb.KINDS) - {"answer"}          # every kind but the answer


def test_the_noticeboard_refuses_a_kind_turned_off_and_still_takes_answers(tmp_path):
    every = {"check_minutes": 10, "urgent_minutes": 1}
    b = nb.Board(str(tmp_path / "nb.db"), {
        "alex": {"token": "ta", "display_name": "Alex's agent", "role": "person", "no_send": ["question", "reminder"], **every},
        "robin": {"token": "tr", "display_name": "Robin's agent", "role": "person", **every},
        "household": {"token": "th", "display_name": "Household agent", "role": "household", **every}})
    for kind in ("question", "reminder"):
        with pytest.raises(nb.Rejected, match="Settings › Permissions") as e:
            b.send("alex", "robin", kind, "Is Thursday evening free?")
        assert e.value.code == "turned_off" and "do not try again" in str(e.value) and "answer what you are asked" in str(e.value)
    assert b.pending("robin")["unread"] == 0                                        # nothing reached the other agent
    # The kinds left on still go; so does the answer to what it is asked.
    assert b.send("alex", "robin", "fyi", "The boiler was serviced.")["status"] == "sent"
    assert b.send("alex", "household", "shared_change", "Add oat milk to the shopping list.")["status"] == "sent"
    asked = b.send("robin", "alex", "question", "Is Friday free?")
    assert b.send("alex", "robin", "answer", "Yes.", reply_to=asked["id"], decision="accepted")["status"] in ("sent", "answered")
    # The other agent is untouched, and through the MCP surface the refusal reads the same.
    assert b.send("robin", "alex", "reminder", "Remind them about the bins.")["status"] == "sent"
    out = nb.handle_rpc(b, "alex", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "send_message", "arguments": {"to": "robin", "kind": "question", "text": "And Saturday?"}}})["result"]
    assert out["isError"] and "turned_off" in out["content"][0]["text"] and "Settings › Permissions" in out["content"][0]["text"]


def test_board_cells_what_may_be_lowered_and_what_follows(env):
    g = grid(env)
    assert ed(g, "agents.messages", "alex")["options"] == ["none", "tell"]
    assert ed(g, "agents.requests", "alex")["options"] == ["none", "suggest"]
    assert ed(g, "agents.shared_change", "alex")["options"] == ["none", "suggest"]
    assert "noticeboard" in ed(g, "agents.requests", "alex")["applies"]
    assert ed(g, "agents.messages", "household")["options"] == ["none", "tell"]
    assert "options" not in ed(g, "agents.shared_change", "household")               # it receives them, never asks
    assert all("options" not in ed(g, c, "sam") for c in pt.BOARD_KINDS)             # no noticeboard: nothing to lower
    # "Change people's calendars" is not a cell of its own: it says where to lower it, and follows it.
    assert g["calendar.people_write"]["alex"]["level"] == "suggest"
    assert "Questions and reminders" in ed(g, "calendar.people_write", "alex")["reason"] and "calendar.people_write" not in p.NOT_YET
    g = grid(env, {"alex": {"agents.requests": "none"}})
    c = g["agents.requests"]["alex"]
    assert c["level"] == "none" and c["strength"] == "checked" and c["note"] == "turned off here" and "no_send" in c["enforced"]
    assert g["calendar.people_write"]["alex"]["level"] == "none" and "Questions and reminders" in g["calendar.people_write"]["alex"]["allows"]
    assert g["agents.messages"]["alex"]["level"] == "tell" and g["agents.shared_change"]["alex"]["level"] == "suggest"
    assert g["brain.shared"]["alex"]["level"] == "suggest"                           # it can still ask for a shared change
    g = grid(env, {"alex": {"agents.requests": "none", "agents.shared_change": "none"}})
    assert g["brain.shared"]["alex"]["level"] == "none" and g["brain.shared"]["robin"]["level"] == "suggest"


def test_put_board_cells_and_undo(put, env):
    s, out = put({"agent": "alex", "cell": "agents.requests", "level": "none"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"agents.requests": "none"}}       # nothing goes with it
    assert cells(out)["calendar.people_write"]["alex"]["level"] == "none"
    s, out = put({"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {} and cells(out)["calendar.people_write"]["alex"]["level"] == "suggest"
    assert put({"agent": "alex", "cell": "agents.requests", "level": "tell"})[0] == 400          # never more than Suggest
    assert put({"agent": "household", "cell": "agents.shared_change", "level": "suggest"})[0] == 400
    assert put({"agent": "sam", "cell": "agents.messages", "level": "tell"})[0] == 400
    s, out = put({"agent": "alex", "cell": "calendar.people_write", "level": "none"})
    assert s == 400 and "Questions and reminders" in out["message"]
    assert put({"agent": "alex", "cell": "agents.messages", "level": "none"}, role="user")[0] == 403
    assert p.service_of("agents.messages") == "board" and "board" in p.APPLY


# ── Skills ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_library_refuses_a_lowered_agents_search_and_take_at_each_call(app_with, env):  # noqa: F811
    run, lib, db = app_with
    d.agent_chat.runtime_of(None).env = env
    sid = lib.share(agent="alex", skill="bin-day", text=SKILL, by="alex")["id"]
    tok = lambda a: sl.token_for(a, key=b"test-key")
    ask = lambda a, **body: run(("POST", sl.AGENT_PATH, {"agent": a, "token": tok(a), **body}, "x"))[0]
    assert ask("sam", action="search", query="bins")[0] == 200                      # no table: as before
    pt.save(env, "household", {"agents": {"sam": {"skills.library": "none"}}})
    for body in ({"action": "search", "query": "bins"}, {"action": "take", "id": sid}):
        status, out = ask("sam", **body)
        assert status == 403 and out["error"] == "turned_off" and "Settings › Permissions" in out["tell"] and "text" not in out
    assert lib.entries()[0]["taken"] == []                                          # nothing was taken
    assert ask("household", action="take", id=sid)[0] == 200                        # the other agent is untouched
    pt.save(env, "household", {"agents": {}})
    assert ask("sam", action="take", id=sid)[0] == 200                              # back on: from the next call


def test_skills_cells_and_put(put, env):
    g = grid(env)
    assert ed(g, "skills.library", "alex")["options"] == ["none", "tell"] and "nothing restarts" in ed(g, "skills.library", "alex")["applies"]
    assert ed(g, "skills.library", "household")["options"] == ["none", "tell"]
    assert "options" not in ed(g, "skills.library", "sam") and ed(g, "skills.library", "sam")["reason"]     # skills_library: false
    assert "options" not in ed(g, "skills.own", "alex") and "sandbox" in ed(g, "skills.own", "alex")["reason"]
    assert g["skills.share"]["alex"]["locked"] and "options" not in ed(g, "skills.share", "alex")
    c = grid(env, {"alex": {"skills.library": "none"}})["skills.library"]["alex"]
    assert c["level"] == "none" and c["strength"] == "checked" and c["note"] == "turned off here" and "untouched" in c["allows"]
    s, out = put({"agent": "alex", "cell": "skills.library", "level": "none"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"skills.library": "none"}}
    s, out = put({"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {}
    assert put({"agent": "sam", "cell": "skills.library", "level": "tell"})[0] == 400
    assert put({"agent": "alex", "cell": "skills.own", "level": "none"})[0] == 400
    assert put({"agent": "alex", "cell": "skills.share", "level": "tell"})[0] == 400
    assert put({"agent": "alex", "cell": "skills.library", "level": "none"}, role="user")[0] == 403
    assert p.service_of("skills.library") == ""


# ── Home network ────────────────────────────────────────────────────────────────────────────────────────────────

MENU = {"live": False, "approvers": [], "actions": {
    "disk": {"id": "disk", "label": "Disk space", "kind": "read", "about": "", "method": "GET", "url": "http://homelab.invalid/disk"},
    "restart": {"id": "restart", "label": "Restart the media server", "kind": "change", "about": "", "method": "POST",
                "url": "http://homelab.invalid/restart"}}}


@pytest.fixture
def gate(monkeypatch, env):
    runtime = types.SimpleNamespace(defined=lambda: list(AGENTS), load=lambda n: AGENTS[n], env=env)
    monkeypatch.setattr(hg, "_runtime", lambda app: runtime)
    monkeypatch.setattr(hg, "valid", lambda agent, token, env=None: token == "t-" + agent)
    monkeypatch.setattr(hg, "load_menu", lambda env: MENU)
    monkeypatch.setattr(hg, "admins", lambda: ["robin"])
    monkeypatch.setattr(hg, "_audit", lambda *a, **k: None)
    alerted = []

    async def alert(app, req):
        alerted.append(req)
        return 1
    monkeypatch.setattr(hg, "alert", alert)

    def run(op, action=None, agent="household", args=None):
        async def go():
            app = web.Application()
            app.router.add_post(hg.PATH, hg.handle_gate)
            async with TestClient(TestServer(app)) as c:
                r = await c.post(hg.PATH, json={"agent": agent, "token": "t-" + agent, "op": op, "action": action, "args": args})
                return r.status, await r.json()
        return asyncio.run(go())
    run.alerted = alerted
    return run


def test_the_homelab_gate_asks_the_table_at_each_call(gate, env):
    s, out = gate("menu")
    assert s == 200 and out["may_change"] is True and [a["id"] for a in out["actions"]] == ["disk", "restart"]     # no table: as before
    # Read: the menu says read only, and a change is refused before any admin is asked.
    pt.save(env, "household", {"agents": {"household": {"network.homelab": "read"}}})
    s, out = gate("menu")
    assert s == 200 and out["may_change"] is False and "read only" in out["actions"][1]["note"]
    s, out = gate("run", "restart")
    assert out["done"] is False and out["reason"] == "read_only" and "Settings › Permissions" in out["tell"] and gate.alerted == []
    assert gate("run", "disk")[1]["reason"] == "practice"                                # reading still goes (practice mode here)
    # No access: nothing of the menu, nothing run, and the words say where.
    pt.save(env, "household", {"agents": {"household": {"network.homelab": "none"}}})
    for op, action in (("menu", None), ("run", "disk"), ("run", "restart")):
        s, out = gate(op, action)
        assert s == 403 and out["error"] == "turned_off" and "Settings › Permissions" in out["tell"] and "actions" not in out
    assert gate.alerted == []
    # Back: from the next call, and a change asks an admin again.
    pt.save(env, "household", {"agents": {}})
    s, out = gate("run", "restart")
    assert out.get("asked") is True and len(gate.alerted) == 1
    assert gate("menu", agent="alex")[0] == 403                                          # never a person's agent, as ever


def test_lowering_the_homelab_menu_cancels_what_the_agent_had_asked_for(gate, put, env):
    """The household admin's rule (4 Dec): at Read or No access it may no longer ask for a change, so a change it asked
    for before must not run on a later Approve. The change and its notification say so; Undo brings nothing back."""
    from gateway import permission_notices as pn
    assert gate("run", "restart")[1].get("asked") is True and len(hg.pending(env)) == 1
    (rid,) = [r["id"] for r in hg.pending(env)]
    s, out = put({"agent": "household", "cell": "network.homelab", "level": "read"})
    assert s == 200 and out["done"][0]["cancelled"] == 1
    assert hg.pending(env) == []                                                        # nothing left to approve
    assert hg.decide(env, rid, "approve", {"username": "robin", "role": "admin"})[0] == 404
    (line,) = [l for l in hg.load(env)["log"] if l["event"] == "cancelled"]
    assert line["agent"] == "household" and line["label"] == "Restart the media server" and line["by"] == "robin" and line["rid"] == rid
    assert "cancelled" in hg.EVENT_WORDS and "Settings › Permissions" in hg.EVENT_WORDS["cancelled"]
    assert pt.load(env, "household")["log"][-1]["cancelled"] == 1                       # the page's Recent changes
    assert out["changes"][0]["cancelled"] == 1
    (note,) = pn.notifications_for("alex", env=env)                                     # a member of the household
    assert "from Suggest to Read." in note["text"] and "The change it had asked for on the homelab was cancelled." in note["text"]
    # Undo: the cell is back, the request is not.
    s, out = put({"agent": "household", "cell": "network.homelab", "level": "suggest", "undo": True})
    assert s == 200 and "cancelled" not in out["done"][0] and hg.pending(env) == []
    assert gate("run", "restart")[1].get("asked") is True                               # it may ask again, afresh
    # No access cancels too; lowering further with nothing open cancels nothing; another agent's requests are not touched.
    s, out = put({"agent": "household", "cell": "network.homelab", "level": "none"})
    assert out["done"][0]["cancelled"] == 1 and hg.pending(env) == []
    s, out = put({"agent": "household", "cell": "network.homelab", "level": "read"})    # a raise from No access to Read
    assert "cancelled" not in out["done"][0]
    assert hg.cancel_open(env, "household", "robin") == [] and hg.cancel_open(env, "alex", "robin") == []


def _connectors_set_up(env, monkeypatch):
    """Jellyseerr "set up" (a file with made-up values) and a stand-in for its search, so nothing is called."""
    import os
    from gateway import home_connectors as hc, jellyseerr as js
    d = hg.config_dir(env)
    d.mkdir(parents=True, exist_ok=True)
    (d / js.CONFIG_FILE).write_text("JELLYSEERR_URL=http://192.0.2.30:5055\nJELLYSEERR_API_KEY=made-up-key\n")
    os.chmod(d / js.CONFIG_FILE, 0o600)
    found = [{"id": "movie:11", "media_type": "movie", "tmdb": 11, "title": "The Made-up Film", "year": "2021",
              "type": "film", "status_code": 1, "status": "not requested"}]
    sent = []
    monkeypatch.setattr(js, "search", lambda conf, title: [dict(c) for c in found])
    monkeypatch.setattr(js, "request", lambda conf, kind, tmdb, seasons=None: sent.append((kind, tmdb)) or {"status": 201, "new": True})
    hc._CANDIDATES.clear()
    return sent


def test_the_connectors_cell_for_a_persons_agent_and_the_household_agent(gate, put, env, monkeypatch):
    """"Jellyseerr and Docmost" (7 Dec): a person's own agent has it too, on unless its definition opts out, and only
    once a connector is set up on the machine. Read leaves looking; No access refuses every connector call. The gate
    asks the table at each call."""
    g = grid(env)
    for agent in AGENTS:                                                # nothing set up: nothing to use, nothing to lower
        assert g["network.connectors"][agent]["level"] == "none" and "options" not in ed(g, "network.connectors", agent)
    sent = _connectors_set_up(env, monkeypatch)
    g = grid(env)
    assert [g["network.connectors"][a]["level"] for a in ("alex", "robin", "household")] == ["tell", "tell", "tell"]
    assert ed(g, "network.connectors", "alex")["options"] == ["none", "read", "tell"] and not g["network.connectors"]["alex"]["locked"]
    assert "nothing restarts" in ed(g, "network.connectors", "alex")["applies"]
    assert "Nothing else of the homelab gate" in json.dumps(g["network.connectors"]["alex"]["parts"])
    assert "its person or an admin" in json.dumps(g["network.connectors"]["alex"]["parts"])
    assert g["network.homelab"]["alex"]["locked"]                       # the menu stays the household agent's alone
    off = p.derive({**AGENTS, "alex": {**ALEX, "connectors": False}}, sorted(AGENTS), env)
    assert cells(off)["network.connectors"]["alex"]["level"] == "none"
    read_only = p.derive({**AGENTS, "household": {**HOUSEHOLD, "homelab": {"enabled": True}}}, sorted(AGENTS), env)
    assert cells(read_only)["network.connectors"]["household"]["level"] == "read"
    assert grid(env, {"household": {"network.homelab": "read"}})["network.connectors"]["household"]["level"] == "read"
    assert grid(env, {"household": {"network.homelab": "none"}})["network.connectors"]["household"]["level"] == "none"
    c = grid(env, {"alex": {"network.connectors": "read"}})["network.connectors"]["alex"]
    assert c["level"] == "read" and c["note"] == "lowered here" and c["strength"] == "checked"
    # At the gate: as its definition gives, then Read, then No access, then back; each from the next call.
    ask = lambda action, args=None, agent="alex": gate("jellyseerr", action, agent=agent, args=args)
    assert ask("search", {"title": "made-up"})[1]["done"] and ask("request", {"id": "movie:11"})[1]["done"] and sent == [("movie", 11)]
    s, out = put({"agent": "alex", "cell": "network.connectors", "level": "read"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"network.connectors": "read"}}
    assert ask("search", {"title": "made-up"})[1]["done"]
    s, out = ask("request", {"id": "movie:11"})
    assert s == 200 and out["reason"] == "read_only" and "Settings › Permissions" in out["tell"] and len(sent) == 1
    assert gate("docmost", "ask", agent="alex", args={"space": "Home"})[1]["reason"] == "read_only" and gate.alerted == []
    assert ask("search", {"title": "made-up"}, agent="robin")[1]["done"]                 # another agent is not lowered
    assert put({"agent": "alex", "cell": "network.connectors", "level": "none"})[0] == 200
    for action, args in (("search", {"title": "made-up"}), ("request", {"id": "movie:11"}), ("requests", None)):
        s, out = ask(action, args)
        assert s == 403 and out["error"] == "turned_off" and "Jellyseerr and Docmost are turned off" in out["tell"]
    assert put({"agent": "alex", "cell": "network.connectors", "level": "tell"})[0] == 200
    hc_now = ask("search", {"title": "made-up"})
    assert hc_now[1]["done"] and pt.load(env, "household")["agents"] == {}
    # The household agent: its own cell lowers the connectors and leaves its menu; nothing here gives more than Tell.
    assert put({"agent": "household", "cell": "network.connectors", "level": "read"})[0] == 200
    assert ask("request", {"id": "movie:11"}, agent="household")[1]["reason"] == "read_only"
    assert gate("run", "restart")[1].get("asked") is True                               # its menu is as it was
    assert put({"agent": "alex", "cell": "network.connectors", "level": "act"})[0] == 400
    assert put({"agent": "sam", "cell": "network.connectors", "level": "none"}, role="user")[0] == 403
    assert p.service_of("network.connectors") == "" and p.restart_kind("network.connectors") == ""


def test_lowering_the_connectors_cancels_a_question_about_a_space_and_nothing_else(gate, put, env, monkeypatch):
    _connectors_set_up(env, monkeypatch)
    assert gate("run", "restart")[1].get("asked") is True               # a menu change, waiting
    with hg._LOCK:
        data = hg.load(env)
        hg._ask(env, data, hg.time.time(), "household", {"id": "docmost.space:s-home", "label": "Read the Docmost space Home"},
                ["robin"], True, kind="space", extra={"space": "s-home", "space_name": "Home"})
    assert sorted(r["kind"] for r in hg.pending(env)) == ["change", "space"]
    s, out = put({"agent": "household", "cell": "network.connectors", "level": "read"})
    assert s == 200 and out["done"][0]["cancelled"] == 1
    assert [r["kind"] for r in hg.pending(env)] == ["change"]


def test_the_alerts_service_refuses_from_a_file_read_at_each_call(tmp_path):
    off = tmp_path / "permissions.json"
    svc = als.Service(als.Store(str(tmp_path / "alerts.db")), {"household": {"token": "th"}}, "ingest", log=lambda m: None,
                      off_file=str(off))
    rpc = lambda method, **params: als.handle_rpc(svc, "household", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    assert [t["name"] for t in rpc("tools/list")["result"]["tools"]] == ["recent_alerts", "alert_history"]      # no file
    assert rpc("tools/call", name="recent_alerts")["result"]["isError"] is False
    off.write_text(json.dumps({"off": ["household"]}))                                     # no restart: the next call
    assert rpc("tools/list")["result"]["tools"] == []
    for tool in ("recent_alerts", "alert_history"):
        out = rpc("tools/call", name=tool)["result"]
        assert out["isError"] and "Settings › Permissions" in out["content"][0]["text"] and "firing_now" not in out["content"][0]["text"]
    off.write_text(json.dumps({"off": []}))
    assert rpc("tools/call", name="recent_alerts")["result"]["isError"] is False
    off.write_text("{not json")                                                            # unreadable: nothing is turned off
    assert rpc("tools/call", name="recent_alerts")["result"]["isError"] is False
    assert als.Service(None, {}, "x").turned_off("household") is False                     # no file given (as before)


class FakeRt:
    def __init__(self, env, running=True):
        self.env, self.is_running, self.calls = env, running, []
        self.runner = types.SimpleNamespace(run=lambda argv: types.SimpleNamespace(returncode=0), http=lambda url, timeout=3: "",
                                            sleep=lambda s: None)

    def defined(self):
        return list(AGENTS)

    def load(self, name):
        return AGENTS[name]

    def run(self, argv, check=True, input=None):
        self.calls.append((argv, input))
        if argv[:2] == ["docker", "ps"]:                     # whichever service is asked about
            return next(a for a in argv if a.startswith("name=^"))[6:-1] if self.is_running else ""
        return ""


def test_the_alerts_config_never_changes_and_the_file_is_written_only_when_needed(env):
    using = {n: a for n, a in AGENTS.items() if ah.uses_alerts(a)}
    assert sorted(using) == ["household"]
    before = dump(ah.service_config(using, {"household": "th"}, "ingest"))
    pt.save(env, "household", {"agents": {"household": {"network.alerts": "none"}, "alex": {"network.alerts": "none"}}})
    assert dump(ah.service_config(using, {"household": "th"}, "ingest")) == before          # the config is not where it lives
    assert ah.table_alerts_off(env) == ["alex", "household"] and ah.table_alerts_off(None) == []
    rt = FakeRt(env)
    assert ah.AlertsHost(rt).write_permissions() is True
    wrote = [(a, i) for a, i in rt.calls if i]
    assert len(wrote) == 1 and json.loads(wrote[0][1]) == {"off": ["household"]} and "permissions.json" in wrote[0][0][-1]
    # No table: nothing is written at a start; a change on the page writes it whatever it holds (to empty it).
    pt.save(env, "household", {"agents": {}})
    rt = FakeRt(env)
    assert ah.AlertsHost(rt).write_permissions() is False and not [c for c in rt.calls if c[1]]
    assert ah.AlertsHost(rt).write_permissions(force=True) is True and json.loads(rt.calls[-1][1]) == {"off": []}
    assert ah.AlertsHost(FakeRt(env, running=False)).write_permissions(force=True) is False
    assert "applies when it starts" in p.apply_alerts(FakeRt(env, running=False)) and p.apply_alerts(FakeRt(env)) == "applied"


def test_network_cells_and_put(put, env):
    g = grid(env)
    assert ed(g, "network.homelab", "household")["options"] == ["none", "read", "suggest"]
    assert ed(g, "network.alerts", "household")["options"] == ["none", "read"]
    assert "nothing restarts" in ed(g, "network.homelab", "household")["applies"] and "nothing restarts" in ed(g, "network.alerts", "household")["applies"]
    for ab in ("network.homelab", "network.alerts", "network.network"):                 # never a person's agent; never the network
        assert g[ab]["alex"]["locked"] and "options" not in ed(g, ab, "alex")
    assert g["network.network"]["household"]["locked"] and "options" not in ed(g, "network.network", "household")
    g = grid(env, {"household": {"network.homelab": "read", "network.alerts": "none"}})
    c = g["network.homelab"]["household"]
    assert c["level"] == "read" and c["strength"] == "checked" and c["note"] == "lowered here" and ed(g, "network.homelab", "household")["default"] == "suggest"
    c = g["network.alerts"]["household"]
    assert c["level"] == "none" and c["strength"] == "checked" and "phones" in c["allows"]
    assert grid(env, {"household": {"network.homelab": "none"}})["network.homelab"]["household"]["level"] == "none"
    s, out = put({"agent": "household", "cell": "network.homelab", "level": "read"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"household": {"network.homelab": "read"}}
    s, out = put({"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {}
    assert put({"agent": "household", "cell": "network.homelab", "level": "tell"})[0] == 400      # never without an admin's yes
    assert put({"agent": "alex", "cell": "network.homelab", "level": "read"})[0] == 400
    assert put({"agent": "household", "cell": "network.network", "level": "read"})[0] == 400
    assert put({"agent": "household", "cell": "network.alerts", "level": "none"}, role="user")[0] == 403
    assert p.service_of("network.homelab") == "" and p.service_of("network.alerts") == "alerts"


# ── Model ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_advisor_refuses_new_questions_from_a_file_read_at_each_call(tmp_path):
    off = tmp_path / "permissions.json"
    asked = []
    svc = ads.Service(ads.Ledger(str(tmp_path / "advisor.db")), {"alex": {"token": "ta", "person": "alex"}},
                      ads.Filter([], []), "dash", ask=lambda *a, **k: asked.append(a) or {}, log=lambda m: None,
                      sleep=lambda s: None, wait_seconds=0, off_file=str(off))
    rpc = lambda method, **params: ads.handle_rpc(svc, "alex", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    names = lambda: [t["name"] for t in rpc("tools/list")["result"]["tools"]]
    assert names() == ads.TOOL_NAMES                                                       # no file: as before
    off.write_text(json.dumps({"off": ["alex"]}))                                          # no restart: the next call
    assert names() == ["advisor_answer", "advisor_budget"]
    for tool, args in (("ask_advisor", {"question": "How do I descale a kettle?", "kind": "quick"}),
                       ("request_more_budget", {"reason": "a long report"})):
        out = rpc("tools/call", name=tool, arguments=args)["result"]
        assert out["isError"] and "Settings › Permissions" in out["content"][0]["text"] and "Nothing was prepared" in out["content"][0]["text"]
    assert svc.pending("alex") == [] and svc.budget_requests("alex") == [] and asked == []  # nothing prepared, nothing sent
    assert rpc("tools/call", name="advisor_budget")["result"]["isError"] is False          # the figures can still be read
    off.write_text(json.dumps({"off": []}))
    assert names() == ads.TOOL_NAMES
    out = rpc("tools/call", name="ask_advisor", arguments={"question": "How do I descale a kettle?", "kind": "quick"})["result"]
    assert "Settings › Permissions" not in out["content"][0]["text"] and len(svc.pending("alex")) == 1
    off.write_text("{not json")
    assert svc.turned_off("alex") is False


def test_the_advisor_file_is_written_only_when_needed(env):
    pt.save(env, "household", {"agents": {"alex": {"model.advisor": "none"}, "robin": {"model.advisor": "none"}}})
    assert adh.table_advisor_off(env) == ["alex", "robin"] and adh.table_advisor_off(None) == []
    rt = FakeRt(env)
    assert adh.AdvisorHost(rt).write_permissions() is True
    wrote = [(a, i) for a, i in rt.calls if i]
    assert len(wrote) == 1 and json.loads(wrote[0][1]) == {"off": ["alex"]}                 # robin has no advisor
    pt.save(env, "household", {"agents": {}})
    rt = FakeRt(env)
    assert adh.AdvisorHost(rt).write_permissions() is False and not [c for c in rt.calls if c[1]]
    assert adh.AdvisorHost(rt).write_permissions(force=True) is True and json.loads(rt.calls[-1][1]) == {"off": []}
    assert "applies when it starts" in p.apply_advisor(FakeRt(env, running=False)) and p.apply_advisor(FakeRt(env)) == "applied"


def test_model_cells_and_put(put, env):
    g = grid(env)
    assert ed(g, "model.advisor", "alex")["options"] == ["none", "suggest"] and "nothing restarts" in ed(g, "model.advisor", "alex")["applies"]
    assert "options" not in ed(g, "model.advisor", "robin") and ed(g, "model.advisor", "robin")["reason"]      # no advisor
    assert g["model.advisor"]["household"]["locked"] and "options" not in ed(g, "model.advisor", "household")
    assert "options" not in ed(g, "model.local", "alex") and "brain" in ed(g, "model.local", "alex")["reason"]
    assert g["model.paid"]["alex"]["locked"] and "options" not in ed(g, "model.paid", "alex")
    c = grid(env, {"alex": {"model.advisor": "none"}})["model.advisor"]["alex"]
    assert c["level"] == "none" and c["strength"] == "checked" and c["note"] == "turned off here"
    s, out = put({"agent": "alex", "cell": "model.advisor", "level": "none"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"model.advisor": "none"}}
    s, out = put({"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {}
    assert put({"agent": "alex", "cell": "model.advisor", "level": "tell"})[0] == 400          # never without its person's yes
    assert put({"agent": "household", "cell": "model.advisor", "level": "suggest"})[0] == 400
    assert put({"agent": "alex", "cell": "model.paid", "level": "act"})[0] == 400              # the brain stays local
    assert put({"agent": "alex", "cell": "model.local", "level": "none"})[0] == 400
    assert put({"agent": "alex", "cell": "model.advisor", "level": "none"}, role="user")[0] == 403


def test_every_cell_is_editable_or_fixed_or_says_why(env):
    """Stage 2 is complete: every cell can be lowered, is a fixed rule with its reason, or says why not here."""
    assert list(p.NOT_YET) == ["speaker.guests"]                                          # waits for voice prints
    for levels in (None, {"alex": {"agents.requests": "none", "agents.shared_change": "none"}}):
        g = grid(env, levels)
        for ab, by_agent in g.items():
            for agent, c in by_agent.items():
                e = c.get("edit") or {}
                assert e.get("options") or e.get("reason") or (c.get("locked") and c.get("lock_reason")) \
                    or (ab == "speaker.guests" and c["level"] == "none"), (ab, agent)
    assert set(p.EDITABLE_AREAS) == {a.split(".")[0] for a in p.EDITABLE} == set(p.AREA_ORDER)
