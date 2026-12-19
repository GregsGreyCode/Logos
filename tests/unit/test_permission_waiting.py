"""Settings › Permissions, the restart flow (4 Dec): what waits for an agent to restart.

A service refuses a lowered agent from the moment of the change. What the agent's own sandbox holds (the tools it is
shown, the routines it runs) only changes when it is set up again: the table keeps what each sandbox was built with
(``sandbox``), and a change that would alter the sandbox *waits* until then. The grid shows the level in force with a
mark, each form says "Applies at once" or names the restart, and the PUT's answer says which changes wait.
"""
import asyncio
import json
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d
from gateway import permission_table as pt, permissions as p

ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"], "noticeboard": True,
        "web": {"enabled": True}, "advisor": {"enabled": True, "person": "alex"},
        "calendar": {"enabled": True, "person": "alex"}, "mail": {"enabled": True, "person": "alex", "calendar": True},
        "house": {"enabled": True, "domains": ["light", "scene", "todo"]},
        "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["alex", "robin"],
             "noticeboard": True, "homelab": {"enabled": True, "changes": True}, "homelab_alerts": {"enabled": True},
             "house": {"enabled": True, "domains": ["light", "scene", "todo"]},
             "calendar": {"enabled": True}, "model": {"provider": "lmstudio", "default": "m"}}
AGENTS = {"alex": ALEX, "household": HOUSEHOLD}
EMPTY = {"servers": [], "tools": {}, "plugins": [], "jobs": []}


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def cells(out):
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}


# ── the one map: what a lowered cell takes out of the sandbox ─────────────────────────────────────────────────────

def test_nothing_lowered_takes_nothing_out():
    assert pt.shape({}) == pt.shape(None) == pt.shape({"calendar.own_write": "suggest"}) == EMPTY
    assert pt.shape({}, "household") == EMPTY


def test_tools_follow_the_lowered_cells():
    assert pt.shape({"email.read": "none"})["servers"] == ["mail"]
    assert pt.shape({"email.read": "none", "email.draft": "none"})["tools"] == {}         # the whole server is gone
    assert pt.shape({"email.draft": "suggest"})["tools"] == {"mail": ["mail_save_draft"]}
    assert pt.shape({"calendar.from_email": "none"})["tools"] == {"mail": ["mail_calendar_done", "mail_for_calendar"]}
    assert pt.shape({"web.search": "none"})["tools"] == {"logos_web": ["find_product", "find_table", "read_page", "search_web"]}
    assert pt.shape({"lights.lights": "read"})["tools"] == {"house": ["activate_scene", "list_scenes", "set_lights"]}
    assert "list_lights" in pt.shape({"lights.lights": "none"})["tools"]["house"]
    assert pt.shape({"lights.scenes": "none"})["tools"] == {"house": ["activate_scene", "list_scenes"]}
    assert pt.shape({"network.alerts": "none"}, "household")["servers"] == ["homelab_alerts"]
    assert pt.shape({"model.advisor": "none"})["tools"] == {"advisor": ["ask_advisor", "request_more_budget"]}
    assert pt.shape({"network.homelab": "none", "skills.library": "none", "speaker.say": "none"})["plugins"] == [
        "logos-homelab", "logos-skills-library", "logos-speaker-say"]
    assert pt.shape({"network.homelab": "read"})["plugins"] == []                         # it still reads the menu


def test_the_list_tools_go_only_when_both_kinds_of_list_are_lowered():
    assert pt.shape({"lists.household": "none"})["tools"] == {}                           # its person's own lists remain
    assert pt.shape({"lists.household": "read", "lists.personal": "none"})["tools"]["house"] == sorted(pt.LIST_WRITE_TOOLS)
    both = pt.shape({"lists.household": "none", "lists.personal": "none"})["tools"]["house"]
    assert both == sorted(pt.LIST_WRITE_TOOLS + pt.LIST_READ_TOOLS)
    assert pt.shape({"lists.household": "none"}, "household")["tools"]["house"] == both   # it has no person


def test_routines_pause_with_their_subject_and_the_map_is_in_one_place():
    assert pt.shape({"email.read": "none"})["jobs"] == ["mail-calendar"]
    assert pt.shape({"calendar.from_email": "none"})["jobs"] == ["mail-calendar"]
    assert pt.shape({"calendar.own_write": "none"})["jobs"] == ["plan-kinds"]
    assert pt.shape({"calendar.own_write": "suggest"})["jobs"] == []
    assert pt.shape({"calendar.own_write": "none"}, "household")["jobs"] == []            # its plans are the household's
    assert pt.shape({"calendar.household_write": "none"}, "household")["jobs"] == ["plan-kinds"]
    assert pt.shape({"calendar.household_write": "none"})["jobs"] == []
    assert pt.shape({"lists.household": "none"}, "household")["jobs"] == ["lists-mirror"]
    assert pt.shape({"lists.household": "none"})["jobs"] == []
    from gateway import agent_runtime as art
    assert {j for j, *_ in pt.JOB_CELLS} <= set(art.MANAGED_JOBS)
    assert all(cell in p.EDITABLE for _j, cell, _at, _w in pt.JOB_CELLS)


def test_every_tool_and_plugin_named_exists_where_it_is_served():
    from gateway import advisor_service, agent_runtime as art, alerts_service, house_service, mail_service, web_service
    served = {"mail": {t["name"] for t in mail_service.TOOLS}, "house": {t["name"] for t in house_service.TOOLS + house_service.PERSONAL_TOOLS},
              "logos_web": {t["name"] for t in web_service.TOOLS} | set(web_service.WEB_TOOLS), "advisor": {t["name"] for t in advisor_service.TOOLS},
              "homelab_alerts": {t["name"] for t in alerts_service.TOOLS}}
    for cell, _at, server, names in pt.TOOLS_OFF:
        assert cell in p.EDITABLE and server in served
        assert names == "*" or set(names) <= served[server], (cell, names)
    assert set(pt.LIST_READ_TOOLS + pt.LIST_WRITE_TOOLS) <= served["house"]
    assert served["house"] - set(pt.LIST_READ_TOOLS + pt.LIST_WRITE_TOOLS) == {
        "list_lights", "set_lights", "list_scenes", "activate_scene", "list_switches", "set_switches",
        "vacuum_status", "clean_rooms", "vacuum_control", "list_devices", "control_device"}
    assert {plugin for _c, _at, plugin in pt.PLUGINS_OFF} <= set(art.LOGOS_PLUGINS)
    assert all(cell in p.EDITABLE for cell, _at, _p in pt.PLUGINS_OFF)
    assert set(pt.SANDBOX_CELLS) <= set(p.EDITABLE)


# ── waiting, in force, and the file ───────────────────────────────────────────────────────────────────────────────

def test_a_change_that_alters_the_sandbox_waits_and_one_that_does_not_never_does():
    data = {"agents": {"alex": {"email.read": "none", "calendar.own_write": "suggest", "timers.timers": "none"}}}
    assert pt.waiting(data, "alex") == [{"cell": "email.read", "from": "", "to": "none", "kind": "follows"}]
    assert pt.waiting(data, "robin") == []
    # Built with it: nothing waits. Raised back: the raise waits (its tools come back with the restart).
    data["sandbox"] = {"alex": {"email.read": "none"}}
    assert pt.waiting(data, "alex") == []
    data["agents"]["alex"].pop("email.read")
    assert pt.waiting(data, "alex") == [{"cell": "email.read", "from": "none", "to": "", "kind": "follows"}]
    # A level that changes nothing in the sandbox is not waiting (lights at Act and tell from Read: tools; a calendar
    # at Suggest: none).
    assert pt.waiting({"agents": {"alex": {"lists.household": "none"}}}, "alex") == []
    assert [w["cell"] for w in pt.waiting({"agents": {"alex": {"lists.household": "none"}}}, "alex", "household")] == [
        "lists.household"]
    assert [w["cell"] for w in pt.waiting({"agents": {"alex": {"lists.household": "none", "lists.personal": "none"}}},
                                          "alex")] == ["lists.household", "lists.personal"]


def test_a_cell_only_the_sandbox_holds_is_not_in_force_until_built(monkeypatch):
    """None today (every lowerable cell is refused by a service at once); the table is ready for one."""
    assert pt.SANDBOX_ONLY == ()
    monkeypatch.setattr(pt, "SANDBOX_ONLY", ("skills.own",))
    data = {"agents": {"alex": {"skills.own": "none", "email.read": "none"}}}
    assert pt.in_force(data) == {"alex": {"email.read": "none"}}              # the service's cell at once; this one not
    assert {"cell": "skills.own", "from": "", "to": "none", "kind": "level"} in pt.waiting(data, "alex")
    data["sandbox"] = {"alex": {"skills.own": "none", "email.read": "none"}}
    assert pt.in_force(data)["alex"]["skills.own"] == "none" and pt.waiting(data, "alex") == []
    data["agents"]["alex"].pop("skills.own")                                  # raised back: in force until it restarts
    assert pt.in_force(data)["alex"]["skills.own"] == "none"
    assert pt.waiting(data, "alex") == [{"cell": "skills.own", "from": "none", "to": "", "kind": "level"}]


def test_the_table_round_trips_what_each_sandbox_was_built_with(env):
    pt.save(env, "home", {"agents": {"alex": {"email.read": "none"}}, "log": []})
    assert "sandbox" not in pt.load(env, "home")                                 # nobody restarted from it: as before
    assert "sandbox" not in json.loads((pt.folder(env) / "home.json").read_text())
    # A restart builds with what was chosen; "as built" is what the sandbox last had.
    assert pt.sandbox_levels(env, "alex") == {"email.read": "none"} and pt.sandbox_levels(env, "alex", True) == {}
    assert pt.note_built(env, "alex", now=100) == [{"cell": "email.read", "from": "", "to": "none", "kind": "follows"}]
    assert pt.load(env, "home")["took"] == [{"agent": "alex", "at": 100, "changes": [
        {"cell": "email.read", "from": "", "to": "none", "kind": "follows"}]}]
    assert pt.load(env, "home")["sandbox"] == {"alex": {"email.read": "none"}}
    assert pt.sandbox_levels(env, "alex") == {"email.read": "none"}
    assert pt.waiting(pt.load(env, "home"), "alex") == [] and pt.note_built(env, "alex") == []
    # A cell that is nothing to the sandbox, a level that is none, an agent's name that is not one: never kept.
    raw = json.loads((pt.folder(env) / "home.json").read_text())
    raw["sandbox"].update({"alex": {"email.read": "none", "timers.timers": "none", "web.search": "everything"}, "../x": {}})
    (pt.folder(env) / "home.json").write_text(json.dumps(raw))
    assert pt.load(env, "home")["sandbox"] == {"alex": {"email.read": "none"}}
    # Raised and restarted: nothing is left of it.
    data = pt.load(env, "home")
    pt.put(data, "alex", "email.read", "read", "read", "robin")
    pt.save(env, "home", data)
    assert pt.sandbox_levels(env, "alex", True) == {"email.read": "none"}        # still built without its mail tools
    assert pt.sandbox_levels(env, "alex") == {}
    assert pt.note_built(env, "alex") == [{"cell": "email.read", "from": "none", "to": "", "kind": "follows"}]
    assert "sandbox" not in pt.load(env, "home")
    # What the restarts took is handed over once, for the people to be told; an agent can be left for later.
    assert [t["agent"] for t in pt.take_took(env, skip={"alex"})] == []
    took = pt.take_took(env)
    assert [(t["household"], t["agent"], t["changes"][0]["to"]) for t in took] == [("home", "alex", "none"), ("home", "alex", "")]
    assert pt.take_took(env) == [] and "took" not in pt.load(env, "home")
    assert pt.sandbox_levels({"LOGOS_HOME": "/nonexistent/nowhere"}, "alex") == {}


def test_routines_do_not_wait_once_matched_and_wait_like_a_tool_when_they_could_not_be():
    """4 Dec: a routine stops at once (agent_runtime.sync_permission_jobs, then note_routines); only when that could
    not be done does it wait for the next restart."""
    data = {"agents": {"alex": {"calendar.own_read": "none", "calendar.from_email": "none"}}}
    assert {w["cell"]: w["kind"] for w in pt.waiting(data, "alex")} == {
        "calendar.own_read": "routine", "calendar.from_email": "follows"}       # its tools wait whatever its routine does
    data["routines"] = {"alex": {"calendar.own_read": "none", "calendar.from_email": "none"}}
    assert [w["cell"] for w in pt.waiting(data, "alex")] == ["calendar.from_email"]
    # Raised back, and the job could not be created again: it waits, "from" is what its routines run with.
    data["agents"] = {}
    assert pt.waiting(data, "alex") == [{"cell": "calendar.from_email", "from": "none", "to": "", "kind": "routine"},
                                        {"cell": "calendar.own_read", "from": "none", "to": "", "kind": "routine"}]
    # The household agent's own-calendar cell has no routine: nothing waits.
    assert pt.waiting({"agents": {"household": {"calendar.own_read": "none"}}}, "household", "household") == []


def test_note_routines_keeps_only_what_differs_from_the_sandbox(env):
    pt.save(env, "home", {"agents": {"alex": {"calendar.own_read": "none"}}, "log": []})
    pt.note_routines(env, "alex")
    assert pt.load(env, "home")["routines"] == {"alex": {"calendar.own_read": "none"}}
    assert pt.waiting(pt.load(env, "home"), "alex") == []
    assert pt.note_built(env, "alex") == [] and pt.take_took(env) == []          # a restart: nothing waited, nobody told
    assert "routines" not in pt.load(env, "home") and pt.load(env, "home")["sandbox"] == {"alex": {"calendar.own_read": "none"}}
    # Raised back and matched at once: the sandbox still says lowered, its routines say not.
    pt.save(env, "home", {**pt.load(env, "home"), "agents": {}})
    assert [w["kind"] for w in pt.waiting(pt.load(env, "home"), "alex")] == ["routine"]
    pt.note_routines(env, "alex")
    assert pt.load(env, "home")["routines"] == {"alex": {}} and pt.waiting(pt.load(env, "home"), "alex") == []
    # Set up again as it was built (a failed restart from the page): its routines still as chosen.
    pt.save(env, "home", {"agents": {"alex": {"calendar.own_read": "none", "web.search": "none"}}, "log": []})
    assert pt.note_built(env, "alex", as_built=True) == []
    assert [w["cell"] for w in pt.waiting(pt.load(env, "home"), "alex")] == ["web.search"]


# ── the grid and the PUT ──────────────────────────────────────────────────────────────────────────────────────────

def test_the_grid_marks_what_waits_and_each_form_says_which_kind_it_is(env):
    data = {"agents": {"alex": {"email.read": "none", "timers.timers": "none"}}}
    waiting = {"alex": pt.waiting(data, "alex")}
    g = cells(p.derive(AGENTS, sorted(AGENTS), env, levels=pt.in_force(data), waiting=waiting))
    mail = g["email.read"]["alex"]
    assert mail["level"] == "none"                                               # in force: the mail service refuses
    assert mail["waiting"] == {"kind": "follows", "to": "none", "from": "read"}
    assert "waiting" not in g["timers.timers"]["alex"] and "waiting" not in g["email.read"]["household"]
    assert mail["edit"]["restart"] == "follows"
    assert mail["edit"]["applies"].startswith("Applies at once") and "at its next restart" in mail["edit"]["applies"]
    assert "Alex's agent" in mail["edit"]["applies"] and "Restart now" in mail["edit"]["applies"]
    assert "routine for calendar events from email stops at once" in mail["edit"]["applies"]
    # A cell that only a routine hangs on: at once, all of it, and no talk of a restart.
    own = g["calendar.own_read"]["alex"]["edit"]["applies"]
    assert "routine for kinds of plan stops at once" in own and "restart now" not in own.lower()
    timers = g["timers.timers"]["alex"]["edit"]
    assert timers["restart"] == "" and timers["applies"].startswith("Applies at once") and "restart now" not in timers["applies"].lower()
    assert p.applies_words("email.read", "Alex's agent") != p.applies_words("timers.timers", "Alex's agent")


def test_a_form_for_a_cell_only_the_sandbox_holds_names_the_restart(monkeypatch):
    monkeypatch.setattr(pt, "SANDBOX_ONLY", ("skills.library",))
    assert p.restart_kind("skills.library") == "needs"
    assert p.applies_words("skills.library", "Alex's agent").startswith("Needs Alex's agent to restart")


@pytest.fixture
def put(monkeypatch, env):
    runtime = types.SimpleNamespace(defined=lambda: list(AGENTS), load=lambda n: AGENTS[n], env=env)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)
    monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda rt_, db: {n: a["owners"] for n, a in AGENTS.items()})
    monkeypatch.setattr(d.auth_db, "write_audit_log", lambda *a, **k: None)
    monkeypatch.setattr(d, "_user", lambda request: {"id": "u", "username": "robin", "display_name": "Robin", "role": "admin"})

    def run(body, method="put"):
        async def go():
            app = web.Application()
            app["permissions_apply"] = lambda rt_: "applied"
            p.register(app)
            async with TestClient(TestServer(app)) as c:
                c.session.cookie_jar.update_cookies({"csrf_token": "x"})
                if method == "get":
                    r = await c.get("/api/v2/permissions")
                else:
                    r = await c.put("/api/v2/permissions", json=body, headers={"X-CSRF-Token": "x"})
                return r.status, await r.json()
        return asyncio.run(go())
    return run


def test_put_applies_at_once_and_says_what_waits_for_the_restart(put, env):
    code, out = put({"agent": "alex", "cell": "email.read", "level": "none"})
    assert code == 200
    done = {e["cell"]: e for e in out["done"]}
    assert set(done) == {"email.read", "email.draft", "calendar.from_email"}       # what goes with it, one save
    assert done["email.read"]["waits"] == "follows" and out["applied"] == "applied"
    (w,) = out["waiting"]
    assert w["agent"] == "alex" and w["display_name"] == "Alex's agent"
    assert {"cell": "email.read", "name": "Email › Read", "kind": "follows", "to": "none", "from": "read"} in w["changes"]
    assert pt.load(env, pt.households(env)[0])["agents"]["alex"]["email.read"] == "none"    # in force for the service
    assert "sandbox" not in pt.load(env, pt.households(env)[0])                             # the sandbox: as it was
    # A change that is nothing to the sandbox waits for nothing.
    code, out = put({"agent": "alex", "cell": "timers.timers", "level": "none"})
    assert "waits" not in out["done"][0] and len(out["waiting"]) == 1
    # Undo (the cell back): nothing waits any more.
    back = [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in done.values()]
    code, out = put({"changes": back, "undo": True})
    assert code == 200 and out["waiting"] == []
    assert put(None, "get")[1]["waiting"] == []


def test_put_stops_a_routine_at_once_and_says_so(put, env, monkeypatch):
    synced = []

    def sync(name):
        synced.append(name)
        if name == "household":
            raise RuntimeError("household is not running")
        pt.note_routines(env, name)
        return {"paused": ["plan-kinds"], "back": []} if len(synced) == 1 else {"paused": [], "back": ["plan-kinds"]}
    runtime = d.agent_chat.runtime_of(None)
    runtime.sync_permission_jobs = sync
    told = []
    from gateway import permission_notices as pn

    async def tell(app, notices, env_=None):
        told.append(notices)
        return len(notices)
    monkeypatch.setattr(pn, "tell", tell)
    code, out = put({"agent": "alex", "cell": "calendar.own_read", "level": "none"})
    assert code == 200 and synced == ["alex"]
    done = {e["cell"]: e for e in out["done"]}
    assert done["calendar.own_read"]["routine"] == {"job": "plan-kinds", "name": "kinds of plan", "state": "paused"}
    assert out["waiting"] == [] and "waits" not in done["calendar.own_read"]       # nothing waits for a restart
    assert "Its routine for kinds of plan stopped at once." in told[-1]["alex"]["text"]
    # Raised back: it runs again, at once.
    back = [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]
    code, out = put({"changes": back})
    assert any((e.get("routine") or {}).get("state") == "back" for e in out["done"]) and out["waiting"] == []
    assert "runs again." in told[-1]["alex"]["text"]
    # A cell with no routine asks nothing of the agent; an agent that is not running keeps its routine waiting.
    put({"agent": "alex", "cell": "timers.timers", "level": "none"})
    assert synced == ["alex", "alex"]
    code, out = put({"agent": "household", "cell": "lists.household", "level": "none"})
    assert code == 200 and synced[-1] == "household" and "routine" not in out["done"][0]
    (w,) = out["waiting"]
    assert w["agent"] == "household" and w["changes"][0]["cell"] == "lists.household"


def test_only_the_admin_is_shown_what_waits(put, env, monkeypatch):
    put({"agent": "alex", "cell": "web.search", "level": "none"})
    assert len(put(None, "get")[1]["waiting"]) == 1
    monkeypatch.setattr(d, "_user", lambda request: {"id": "v", "username": "alex", "display_name": "Alex", "role": "user"})
    assert put(None, "get")[1]["waiting"] == []
