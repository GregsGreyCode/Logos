"""Settings › Permissions, stage 2, area 6 (4 Dec): the rest, one at a time. Websites first: "Search and read the web"
can be turned off for an agent; the web reader then refuses its ``search_web`` and ``read_page`` (the weather, the
homelab's notes and feature requests stay). It is the reader's own refusal, from its config
(gateway/web_host.reader_config); with no table that config is byte for byte what it was.

Timers: the agent's own timer tool on or off, asked by Logos at each call (gateway/timers_api.agent_op). What people
say to the speaker, type in a chat or tap on the Timers card is theirs and never changed."""
import asyncio
import json
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d
from gateway import permission_table as pt, permissions as p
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
    svc.pages = types.SimpleNamespace(model="m", read=lambda agent, url, q: seen.append(url) or {"answer": "x"})
    svc.place = {"lat": 51.5, "lon": -0.1}
    svc.seen = seen
    return svc


def test_the_reader_refuses_a_lowered_agents_search_and_pages_and_names_settings():
    svc = reader({"alex": {"token": "ta", "web": "none"}, "robin": {"token": "tr"}})
    assert svc.web_off == {"alex"}
    # Not offered any more; the tools that do not go out onto the web stay.
    assert listed(svc, "alex") == ["add_private_name", "weather"]
    assert listed(svc, "robin") == ["search_web", "add_private_name", "read_page", "weather"]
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
