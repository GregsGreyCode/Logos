"""Settings › Permissions, stage 2 (4 Dec): the household's permissions table, the ceilings, the calendar service's
config built from it, the PUT (admin only), the change log and Undo, and the household picker."""
import asyncio
import collections
import datetime as dt
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import calendar_host, permission_table as pt, permissions as p
from gateway import dashboard_api as d

ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"], "noticeboard": True,
        "calendar": {"enabled": True, "person": "alex"}, "mail": {"enabled": True, "person": "alex", "calendar": True},
        "model": {"provider": "lmstudio", "default": "m"}}
ROBIN = {"name": "robin", "display_name": "Robin's agent", "owners": ["robin"], "noticeboard": True,
         "calendar": {"enabled": True, "person": "robin"}, "model": {"provider": "lmstudio", "default": "m"}}
SAM = {"name": "sam", "display_name": "Sam's agent", "owners": ["sam"], "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household",
             "owners": ["alex", "robin", "sam"], "noticeboard": True,
             "calendar": {"enabled": True, "free_busy": {"alex": "Alex", "robin": "Robin"}},
             "model": {"provider": "lmstudio", "default": "m"}}
AGENTS = {"alex": ALEX, "robin": ROBIN, "sam": SAM, "household": HOUSEHOLD}
PEOPLE = ["alex", "robin"]


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def cells(out):
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}


# ── the table ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_table_missing_is_empty_saved_atomically_private_with_a_backup(env):
    assert pt.load(env, "household") == {"agents": {}, "log": []} and pt.overrides(env) == {} and pt.calendar_levels(env) == {}
    data = pt.load(env, "household")
    e = pt.put(data, "alex", "calendar.own_write", "suggest", "tell", "robin", now=100)
    assert e == {"at": 100, "by": "robin", "agent": "alex", "cell": "calendar.own_write", "from": "tell", "to": "suggest"}
    pt.save(env, "household", data)
    path = pt.folder(env) / "household.json"
    assert oct(path.stat().st_mode & 0o777) == "0o600" and oct(path.parent.stat().st_mode & 0o777) == "0o700"
    assert pt.load(env, "household")["agents"] == {"alex": {"calendar.own_write": "suggest"}}
    assert pt.put(data, "alex", "calendar.own_write", "suggest", "tell", "robin") is None         # no change: no line
    pt.put(data, "alex", "calendar.own_write", "tell", "tell", "robin", now=200)                  # back to its own level
    pt.save(env, "household", data)
    assert pt.load(env, "household")["agents"] == {}                                             # only overrides kept
    assert [x["to"] for x in pt.load(env, "household")["log"]] == ["suggest", "tell"]
    assert json.loads((pt.folder(env) / "household.json.bak").read_text())["agents"] == {"alex": {"calendar.own_write": "suggest"}}
    assert not list(pt.folder(env).glob("*.tmp"))
    path.write_text('{"agents": {"alex": {"calendar.own_write": "everything", "bad cell": "none"}, "../x": {}}}')
    assert pt.load(env, "household")["agents"] == {}                                             # nonsense is left out
    with pytest.raises(ValueError):
        pt.save(env, "../etc", {})


def test_calendar_levels_a_calendar_not_read_is_not_changed_either(env):
    pt.save(env, "household", {"agents": {"alex": {"calendar.household_read": "none", "lights.lights": "none"}}})
    assert pt.calendar_levels(env) == {"alex": {"calendar.household_read": "none", "calendar.household_write": "none"}}


# ── the ceilings ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_ceilings_offer_only_levels_up_to_what_the_definition_gives(env):
    g = cells(p.derive(AGENTS, sorted(AGENTS), env))
    ed = lambda ab, a: g[ab][a].get("edit") or {}
    assert ed("calendar.own_write", "alex")["options"] == ["none", "suggest", "tell"]
    assert ed("calendar.own_read", "alex")["options"] == ["none", "read"]
    assert ed("calendar.household_write", "alex")["options"] == ["none", "suggest", "tell"]
    assert ed("calendar.people_read", "alex")["options"] == ["none", "read"]
    # The household agent: no person, so no drafts: no Suggest; never a person's own calendar.
    assert ed("calendar.household_write", "household")["options"] == ["none", "tell"]
    assert "options" not in ed("calendar.own_read", "household") and ed("calendar.own_read", "household")["reason"]
    assert ed("calendar.people_read", "household")["options"] == ["none", "read"]          # busy times only
    # No calendar at all: nothing to lower. Not yet editable: said why.
    # (Timers and the other cells every sandboxed agent has are in tests/unit/test_permission_rest.py.)
    assert all("options" not in ed(c, "sam") for c in p.EDITABLE
               if c.split(".")[0] in ("calendar", "email", "lights", "lists", "speaker", "web"))
    assert "noticeboard" in ed("calendar.people_write", "alex")["reason"]
    assert ed("calendar.from_email", "alex")["options"] == ["none", "suggest"]              # with Email (area 5): the mail service
    # Act is never offered (not enforceable), nor any level above the definition's; other areas not editable.
    assert all("act" not in (ed(c, a).get("options") or []) for c in p.EDITABLE for a in AGENTS)
    assert "options" not in g["devices.switches"]["alex"]["edit"] and "edit" not in g["email.send"]["alex"]   # no `switch` domain


# ── the level -> the calendar service's config ─────────────────────────────────────────────────────────────────────

def config(env, levels=None, agents=AGENTS):
    using = {n: a for n, a in agents.items() if calendar_host.uses_calendar(a)}
    homes = p.Facts(agents, env).homes
    return calendar_host.service_config(using, {n: "t-" + n for n in using}, PEOPLE, "pw", household=homes, levels=levels)


def dump(cfg):
    return json.dumps(cfg, indent=1, sort_keys=True, ensure_ascii=False)


def test_an_empty_table_leaves_the_service_config_byte_for_byte_as_before(env):
    before = dump(config(env))
    assert dump(config(env, {})) == before
    assert dump(config(env, pt.calendar_levels(env))) == before                 # no file
    pt.save(env, "household", {"agents": {}, "log": []})
    assert dump(config(env, pt.calendar_levels(env))) == before                 # an empty file
    pt.save(env, "household", {"agents": {"alex": {"lights.lights": "none"}}})
    assert dump(config(env, pt.calendar_levels(env))) == before                 # another area's cells


def test_each_level_maps_to_the_service_config(env):
    base = config(env)["agents"]
    assert "personal" in base["alex"]["full"] and "robin" in base["alex"]["read"]
    lv = lambda **kw: {"alex": {f"calendar.{k}": v for k, v in kw.items()}}
    a = config(env, lv(own_read="none", own_write="none"))["agents"]["alex"]
    assert "personal" not in a["full"] and "personal" not in a["read"]                       # No access: not given
    a = config(env, lv(own_write="none"))["agents"]["alex"]
    assert "personal" not in a["full"] and a["read"]["personal"]["path"] == "/alex/personal/"  # Read: look only
    a = config(env, lv(own_write="suggest"))["agents"]["alex"]
    assert a["full"]["personal"]["suggest"] is True                                          # Suggest: drafts only
    a = config(env, lv(own_write="tell", own_read="read"))["agents"]["alex"]
    assert a == base["alex"]                                                                 # its own level: as before
    a = config(env, lv(household_write="suggest", other_read="none", other_write="none"))["agents"]["alex"]
    assert a["full"]["household"]["suggest"] and "other" not in a["full"] and "other" not in a["read"]
    a = config(env, lv(people_read="none"))["agents"]["alex"]
    assert a["read"] == {} and a["busy"] == {}
    h = config(env, {"household": {"calendar.people_read": "none", "calendar.household_write": "none"}})["agents"]["household"]
    assert h["busy"] == {} and "household" in h["read"] and "household" not in h["full"]
    assert config(env, lv(own_read="none"))["agents"]["robin"] == base["robin"]              # only that agent


def test_the_grid_shows_what_the_table_set(env):
    lv = {"alex": {"calendar.own_write": "suggest", "calendar.household_write": "none", "calendar.other_read": "none",
                   "calendar.people_read": "none"}}
    g = cells(p.derive(AGENTS, sorted(AGENTS), env, levels=lv))
    assert g["calendar.own_write"]["alex"]["level"] == "suggest" and g["calendar.own_write"]["alex"]["strength"] == "checked"
    assert g["calendar.own_write"]["alex"]["edit"]["changed"] and g["calendar.own_write"]["alex"]["edit"]["default"] == "tell"
    assert g["calendar.household_write"]["alex"]["level"] == "none" and g["calendar.household_write"]["alex"]["note"] == "look only"
    assert g["calendar.household_read"]["alex"]["level"] == "read"
    assert g["calendar.other_read"]["alex"]["level"] == "none" and g["calendar.other_write"]["alex"]["level"] == "none"
    assert g["calendar.people_read"]["alex"]["level"] == "none" and g["calendar.people_write"]["alex"]["level"] == "none"
    # Email dates wait as drafts always now: checked, no longer only told.
    assert g["calendar.from_email"]["alex"]["strength"] == "checked" and "drafts only" in g["calendar.from_email"]["alex"]["note"]
    assert g["calendar.own_write"]["robin"]["level"] == "tell"


# ── a lowered level is refused by the calendar service itself ──────────────────────────────────────────────────────

class DAV:
    def __init__(self):
        self.cals = collections.defaultdict(dict)
        self.n = 0

    def version(self, path):
        return f"v{self.n}"

    def items(self, path, start, end):
        return list(self.cals[path].items())

    def get(self, path):
        cal, name = path.rsplit("/", 1)
        return self.cals[cal + "/"][name], '"1"'

    def put(self, path, ics, etag=""):
        cal, name = path.rsplit("/", 1)
        self.n += 1
        self.cals[cal + "/"][name] = ics

    def delete(self, path, etag):
        cal, name = path.rsplit("/", 1)
        self.n += 1
        self.cals[cal + "/"].pop(name, None)


@pytest.fixture
def cs():
    pytest.importorskip("vobject")
    repo = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("logos_calendar_service_perm", repo / "gateway" / "calendar_service.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def service(cs, env, levels, dav=None):
    cfg = config(env, levels)
    return cs.Service(dav or DAV(), cfg["agents"], log=lambda m: None, people=cfg["people"],
                      clock=lambda: dt.datetime(2026, 12, 4, 12, tzinfo=dt.timezone.utc))


def test_household_change_lowered_to_look_only_is_refused_by_the_service(cs, env):
    dav = DAV()
    svc = service(cs, env, None, dav)
    assert svc.add_event("alex", "household", "Dinner", "2026-12-10 19:00")["added"]
    svc = service(cs, env, {"alex": {"calendar.household_write": "none"}}, dav)
    with pytest.raises(cs.Refused, match="only look at"):
        svc.add_event("alex", "household", "Dinner", "2026-12-10 19:00")
    with pytest.raises(cs.Refused, match="only look at"):
        svc.propose_event("alex", "household", "Dinner", "2026-12-10 19:00")
    assert any(e["calendar"] == "household" for e in svc.list_events("alex", "2026-12-10")["events"])   # still seen
    assert svc.add_event("robin", "household", "Lunch", "2026-12-11 12:00")["added"]                 # robin untouched


def test_suggest_allows_only_drafts_that_the_person_adds(cs, env):
    svc = service(cs, env, {"alex": {"calendar.own_write": "suggest"}})
    with pytest.raises(cs.Refused, match="only suggest"):
        svc.add_event("alex", "personal", "Dentist", "2026-12-10 09:00")
    got = svc.propose_event("alex", "personal", "Dentist", "2026-12-10 09:00")
    did = got["draft"]["id"]
    with pytest.raises(cs.Refused, match="only suggest"):
        svc.accept_draft("alex", did)                                       # never its own Accept
    access = {c["name"]: c["access"] for c in svc.calendars("alex")["calendars"]}
    assert access["personal"].startswith("suggest only") and access["household"] == "read and change"


def test_no_access_means_the_calendar_is_not_there(cs, env):
    svc = service(cs, env, {"alex": {"calendar.own_read": "none", "calendar.people_read": "none"}})
    with pytest.raises(cs.Refused, match="not a calendar you can change"):
        svc.add_event("alex", "personal", "Dentist", "2026-12-10 09:00")
    assert {c["name"] for c in svc.calendars("alex")["calendars"]} == {"household", "other", "birthdays", "anniversaries"}


# ── the endpoint ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def api(monkeypatch, env):
    runtime = types.SimpleNamespace(defined=lambda: list(AGENTS), load=lambda n: AGENTS[n], env=env)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)
    monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda rt, db: {n: a["owners"] for n, a in AGENTS.items()})
    monkeypatch.setattr(d.auth_db, "write_audit_log", lambda *a, **k: None)
    who, applied = {}, []
    monkeypatch.setattr(d, "_user", lambda request: who["user"])

    def run(method, username="robin", role="admin", body=None, query="", fail=False):
        who["user"] = {"id": "u", "username": username, "display_name": username, "role": role}

        def apply(rt):
            if fail:
                raise OSError("docker")
            applied.append(1)
            return "applied"

        async def go():
            app = web.Application()
            app["permissions_apply"] = apply
            p.register(app)
            async with TestClient(TestServer(app)) as c:
                if method == "GET":
                    r = await c.get("/api/v2/permissions" + query)
                else:
                    c.session.cookie_jar.update_cookies({"csrf_token": "x"})
                    r = await c.put("/api/v2/permissions", json=body, headers={"X-CSRF-Token": "x"})
                return r.status, await r.json()
        return asyncio.run(go())
    run.applied = applied
    return run


def test_put_is_for_the_admin_only_and_checked_against_the_ceilings(api, env):
    s, out = api("PUT", username="alex", role="user", body={"agent": "alex", "cell": "calendar.own_write", "level": "none"})
    assert s == 403 and pt.load(env, "household")["agents"] == {}
    s, out = api("PUT", body={"agent": "household", "cell": "calendar.household_write", "level": "suggest"})
    assert s == 400                                                          # no Suggest for the household agent
    s, out = api("PUT", body={"agent": "alex", "cell": "calendar.own_write", "level": "act"})
    assert s == 400 and "more than its definition" in out["message"]
    s, out = api("PUT", body={"agent": "alex", "cell": "lights.lights", "level": "none"})
    assert s == 400
    s, out = api("PUT", body={"agent": "alex", "cell": "calendar.people_write", "level": "none"})
    assert s == 400 and "noticeboard" in out["message"]
    s, out = api("PUT", body={"agent": "nobody", "cell": "calendar.own_write", "level": "none"})
    assert s == 400
    assert pt.load(env, "household") == {"agents": {}, "log": []} and not api.applied


def test_put_saves_logs_applies_and_undo_puts_it_back(api, env):
    s, out = api("PUT", body={"agent": "alex", "cell": "calendar.own_read", "level": "none"})
    assert s == 200 and api.applied == [1]
    # A calendar not read is not changed either: both cells, both logged.
    assert pt.load(env, "household")["agents"] == {"alex": {"calendar.own_read": "none", "calendar.own_write": "none"}}
    assert [(e["cell"], e["from"], e["to"], e["by"]) for e in out["done"]] == [
        ("calendar.own_read", "read", "none", "robin"), ("calendar.own_write", "tell", "none", "robin")]
    assert cells(out)["calendar.own_read"]["alex"]["level"] == "none"
    s, got = api("GET")
    assert [e["cell"] for e in got["changes"]][:2] == ["calendar.own_write", "calendar.own_read"] and got["editable"]
    # Undo: the previous levels back, as one change.
    s, out = api("PUT", body={"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {}
    assert cells(out)["calendar.own_write"]["alex"]["level"] == "tell"
    # Raising a change cell again raises its read too.
    api("PUT", body={"agent": "alex", "cell": "calendar.other_read", "level": "none"})
    s, out = api("PUT", body={"agent": "alex", "cell": "calendar.other_write", "level": "suggest"})
    assert pt.load(env, "household")["agents"] == {"alex": {"calendar.other_write": "suggest"}}


def test_a_failed_apply_puts_the_table_back(api, env):
    s, out = api("PUT", body={"agent": "alex", "cell": "calendar.own_write", "level": "none"}, fail=True)
    assert s == 502 and pt.load(env, "household")["agents"] == {}


def test_non_admins_see_it_read_only(api):
    s, out = api("GET", username="alex", role="user")
    assert s == 200 and not out["admin"] and not out["editable"] and out["changes"] == []
    assert [a["name"] for a in out["agents"]] == ["alex", "household"]


# ── households ─────────────────────────────────────────────────────────────────────────────────────────────────────

def two_households(env):
    from gateway import households as hh
    hh.write(env, {"households": [{"id": "household", "name": "Household", "agent": "household", "addons": {}},
                                  {"id": "rivers", "name": "The Rivers", "agent": None, "addons": {}}],
                   "people": {"robin": "rivers"}})


def test_one_household_shows_no_choice_and_every_agent(api):
    s, out = api("GET")
    assert out["household"] == "household" and [h["id"] for h in out["households"]] == ["household"]
    assert {a["name"] for a in out["agents"]} == set(AGENTS)


def test_the_admin_picks_a_household_others_see_only_their_own(api, env):
    two_households(env)
    s, out = api("GET", username="alex")                              # the admin's own household by default
    assert s == 200 and out["household"] == "household" and [h["id"] for h in out["households"]] == ["household", "rivers"]
    assert {a["name"] for a in out["agents"]} == {"alex", "sam", "household"}
    s, out = api("GET", username="alex", query="?household=rivers")
    assert s == 200 and out["household"] == "rivers" and [a["name"] for a in out["agents"]] == ["robin"]
    s, out = api("PUT", username="alex", body={"household": "rivers", "agent": "robin", "cell": "calendar.own_write",
                                               "level": "suggest"})
    assert s == 200 and pt.load(env, "rivers")["agents"] == {"robin": {"calendar.own_write": "suggest"}}
    assert pt.load(env, "household")["agents"] == {}
    s, out = api("PUT", username="alex", body={"household": "rivers", "agent": "alex", "cell": "calendar.own_write",
                                               "level": "none"})
    assert s == 400                                                    # not an agent of that household
    s, out = api("GET", username="alex", query="?household=nowhere")
    assert s == 403
    s, out = api("GET", username="robin", role="user", query="?household=household")
    assert s == 403                                                    # a member: their own household only
    s, out = api("GET", username="robin", role="user")
    assert s == 200 and out["household"] == "rivers" and [h["id"] for h in out["households"]] == ["rivers"]
