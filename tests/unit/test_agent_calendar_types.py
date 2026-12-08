"""Event types made and changed by a person's own agent (4 Dec): gateway/agent_prefs.py ``calendar_type`` and its door,
the logos-prefs plugin's add_calendar and change_calendar, and the permissions row."""
import asyncio
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import agent_prefs as ap, alert_text, calendar_host as ch, permissions as perm
from gateway import dashboard_api as d

REPO = Path(__file__).resolve().parents[2]
NOW = 1_764_806_400.0

AGENTS = {"alex": {"name": "alex", "owners": ["alex"], "calendar": {"enabled": True, "person": "alex"}},
          "robin": {"name": "robin", "owners": ["robin"], "calendar": {"enabled": True, "person": "robin"}},
          "household": {"name": "household", "role": "household", "owners": ["alex", "robin"],
                        "calendar": {"enabled": True, "free_busy": {"alex": "Alex", "robin": "Robin"}}}}


class Host(ch.CalendarHost):
    """The host with its machine parts taken out: the file is real, nothing is started."""
    ups = 0

    def people(self): return ["alex", "jo", "robin", "sam"]
    def agents(self): return AGENTS
    def homes(self, agents=None): return {"alex": "home", "jo": "home", "robin": "home", "sam": "elsewhere"}
    def up(self):
        Host.ups += 1
        return True


@pytest.fixture
def rt(tmp_path, monkeypatch):
    monkeypatch.setattr(ch, "CalendarHost", Host)
    Host.ups = 0
    return types.SimpleNamespace(env={"XDG_CONFIG_HOME": str(tmp_path), "HOME": str(tmp_path)})


def add(rt, agent="alex", now=NOW, levels=None, **body):
    return ap.calendar_type(rt, agent, AGENTS[agent], {"action": "add", **body}, now, levels)


def test_an_agent_makes_an_event_type_for_its_person_exactly_as_the_screen_does(rt):
    out = add(rt, name="Training", colour="#0EA5E9", shared_with=["Robin"])
    key = out["key"]
    assert key.startswith("training-") and ch.NAME_RE.match(key) and Host.ups == 1
    assert out["shared_with"] == ["robin"] and out["colour"] == "#0ea5e9" and f"calendar '{key}'" in out["tell"]
    # the same file shape as the Calendar screen's Add
    raw = json.loads(ch.extras_file(rt.env).read_text())
    assert raw == {"alex": [{"key": key, "name": "Training", "colour": "#0ea5e9", "seen_by": [], "shared_with": ["robin"],
                             "agents_too": ["robin"]}]}          # a new one: with their agent, unless the person says
    assert out["agents_too"] == ["robin"]
    assert oct(ch.extras_file(rt.env).stat().st_mode & 0o777) == "0o600"
    # nobody else unless the person says
    assert add(rt, name="Piano")["shared_with"] == []


def test_the_new_type_is_usable_for_add_event_straight_away(rt):
    pytest.importorskip("vobject")
    key = add(rt, name="Training")["key"]
    people = ["alex", "robin", "sam"]
    extras = ch.load_extras(rt.env, people)
    cfg = ch.service_config(AGENTS, {"alex": "ta", "robin": "tr", "household": "th"}, people, "pw", {}, None, {}, extras)
    assert key in cfg["agents"]["alex"]["full"]
    for other in ("robin", "household"):                         # no other agent sees it
        assert key not in json.dumps(cfg["agents"][other])
    spec = importlib.util.spec_from_file_location("logos_calendar_service_types", REPO / "gateway" / "calendar_service.py")
    cs = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cs
    spec.loader.exec_module(cs)
    sys.path.insert(0, str(REPO / "tests" / "unit"))
    try:
        from test_calendar_service import FakeDAV
    finally:
        sys.path.pop(0)
    dav = FakeDAV()
    dav.cals[f"/alex/{key}/"] = {}
    agent = {**cfg["agents"]["alex"], "timezone": "Europe/London"}
    svc = cs.Service(dav, {"alex": agent}, log=lambda m: None)
    assert key in [c["name"] for c in svc.calendars("alex")["calendars"]]
    svc.add_event("alex", key, "Long run", "2026-12-06 09:00")
    assert len(dav.cals[f"/alex/{key}/"]) == 1


def test_sharing_is_for_the_persons_household_only(rt):
    out = add(rt, name="Training", shared_with=["sam"])
    assert out["error"] == "refused" and "household" in out["tell"] and "Robin" in out["tell"]
    assert add(rt, name="Training", shared_with="nobody")["error"] == "refused"
    assert add(rt, name="Training", shared_with={"x": 1})["error"] == "refused"
    assert not ch.extras_file(rt.env).exists() and Host.ups == 0


def test_the_household_agent_and_shared_agents_are_refused(rt):
    out = ap.calendar_type(rt, "household", AGENTS["household"], {"action": "add", "name": "Training"}, NOW)
    assert out["error"] == "forbidden"
    shared = {"owners": ["alex", "robin"], "calendar": {"enabled": True, "person": "alex"}}
    assert ap.calendar_type(rt, "x", shared, {"action": "add", "name": "T"}, NOW)["error"] == "forbidden"
    other = {"owners": ["alex"], "calendar": {"enabled": True, "person": "robin"}}       # someone else's calendar
    assert ap.calendar_type(rt, "x", other, {"action": "add", "name": "T"}, NOW)["error"] == "refused"
    assert add(rt, name="T", **{"action": "remove"})["error"] == "refused"                # no delete here
    assert not ch.extras_file(rt.env).exists()


def test_change_only_for_types_its_person_made(rt):
    key = add(rt, name="Training", shared_with=["robin"])["key"]
    robins = add(rt, agent="robin", name="Choir")["key"]
    ch_ = lambda agent, **b: ap.calendar_type(rt, agent, AGENTS[agent], {"action": "change", **b}, NOW)
    # Robin has access to Alex's but did not make it: Robin's agent cannot change it
    assert ch_("robin", key=key, name="Mine")["error"] == "refused"
    assert ch_("alex", key=robins, name="Mine")["error"] == "refused"
    assert ch_("alex", key="nope", name="X")["error"] == "refused"
    # name left out: kept; colour changed; access kept unless given
    out = ch_("alex", key=key, colour="#16a34a")
    assert (out["key"], out["name"], out["colour"], out["shared_with"]) == (key, "Training", "#16a34a", ["robin"])
    out = ch_("alex", key=key, name="Running", shared_with=[])
    assert (out["name"], out["shared_with"]) == ("Running", [])
    assert ch_("alex", key=key, colour="blue")["error"] == "refused"
    raw = json.loads(ch.extras_file(rt.env).read_text())
    assert [c["name"] for c in raw["alex"]] == ["Running"] and [c["name"] for c in raw["robin"]] == ["Choir"]


def test_at_most_five_new_types_a_day_per_agent(rt):
    for i in range(ap.TYPES_PER_DAY):
        assert "key" in add(rt, name=f"Type {i}", now=NOW + i)
    out = add(rt, name="One more", now=NOW + 10)
    assert out["error"] == "refused" and "today" in out["tell"]
    assert "key" in add(rt, agent="robin", name="Choir", now=NOW + 10)         # per agent
    assert "key" in add(rt, name="Next day", now=NOW + 86_400 + 1)
    # changes do not count
    key = json.loads(ch.extras_file(rt.env).read_text())["alex"][0]["key"]
    assert "key" in ap.calendar_type(rt, "alex", AGENTS["alex"], {"action": "change", "key": key, "name": "Renamed"},
                                     NOW + 86_400 + 2)


def test_turned_off_in_the_permissions_table(rt):
    out = add(rt, name="Training", levels={"calendar.types": "none"})
    assert out["error"] == "refused" and "Settings › Permissions" in out["tell"] and Host.ups == 0


@pytest.fixture
def door(rt, monkeypatch):
    audit = []
    monkeypatch.setattr(d, "auth_db", types.SimpleNamespace(write_audit_log=lambda *a, **k: audit.append(k)))
    monkeypatch.setattr(alert_text, "key", lambda env=None: b"test-key")
    runtime = types.SimpleNamespace(env=rt.env, defined=lambda: list(AGENTS), load=lambda n: AGENTS[n])
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)

    def post(*bodies):
        async def go():
            app = web.Application()
            ap.register(app)
            out = []
            async with TestClient(TestServer(app)) as c:
                for b in bodies:
                    r = await c.post(ap.CAL_PATH, json=b)
                    out.append((r.status, await r.json()))
            return out
        return asyncio.run(go())
    return audit, post


def test_the_door_checks_the_agents_own_token(door):
    audit, post = door
    tok = lambda a: ap.token_for(a, key=b"test-key")
    out = post({"agent": "alex", "token": tok("alex"), "action": "add", "name": "Training"},
               {"agent": "alex", "token": tok("robin"), "action": "add", "name": "Training"},
               {"agent": "household", "token": tok("household"), "action": "add", "name": "Training"},
               {"agent": "nobody", "token": tok("nobody"), "action": "add", "name": "Training"},
               {"agent": "alex"})
    assert out[0][0] == 200 and out[0][1]["key"].startswith("training-")
    assert [s for s, _ in out[1:]] == [403, 403, 403, 400]
    assert audit == [{"target_type": "user", "target_id": "alex",
                      "metadata": {"agent": "alex", "key": out[0][1]["key"]}}]          # the key, never the name


def test_the_plugin_posts_beside_the_morning_path(monkeypatch):
    spec = importlib.util.spec_from_file_location("logos_prefs_plugin_test", REPO / "infra/agent-plugins/logos-prefs/__init__.py")
    plug = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plug)
    monkeypatch.setenv(plug.URL_ENV, "http://192.0.2.1:8091" + ap.PATH)
    monkeypatch.setenv(plug.TOKEN_ENV, "t")
    monkeypatch.setenv(plug.AGENT_ENV, "alex")
    assert plug.calendar_url(plug.settings()) == "http://192.0.2.1:8091" + ap.CAL_PATH
    sent = []

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"key": "training-ab12"}'
    monkeypatch.setattr(plug.urllib.request, "urlopen", lambda req, timeout: sent.append(json.loads(req.data)) or R())
    assert json.loads(plug.handle_add({"name": "Training", "access": {"Robin": "with_agent"}}))["key"] == "training-ab12"
    assert sent[-1] == {"agent": "alex", "token": "t", "action": "add", "name": "Training", "access": {"Robin": "with_agent"}}
    assert set(plug.ADD_SCHEMA["parameters"]["properties"]) == {"name", "colour", "access"}
    plug.handle_change({"key": "training-ab12", "colour": "#16a34a"})
    assert sent[-1]["action"] == "change" and "name" not in sent[-1]
    names = []
    plug.register(types.SimpleNamespace(register_tool=lambda **k: names.append(k["name"])))
    assert names[:3] == ["my_morning", "add_calendar", "change_calendar"]


def test_the_sandbox_rule_has_the_path():
    import yaml
    for f in ("policy.yaml", "boundary.yaml"):
        rule = yaml.safe_load((REPO / "infra/agent-image" / f).read_text())["network_policies"]["agent_prefs"]
        paths = [r["allow"]["path"] for e in rule["endpoints"] for r in e["rules"]]
        assert paths[:2] == [ap.PATH, ap.CAL_PATH], f


def test_event_type_tools_are_private_at_the_speaker():
    from gateway import speaker_privacy as sp
    for t in ("add_calendar", "change_calendar"):
        assert sp.private_tool(t, {"owners": ["alex"]})


def test_permissions_row():
    env = {"HOME": "/nonexistent", "XDG_CONFIG_HOME": "/nonexistent"}
    grid = perm.derive(AGENTS, ["alex", "household"], env)
    row = next(ab for ar in grid["areas"] for ab in ar["abilities"] if ab["id"] == "calendar.types")
    assert row["name"] == "Make and change event types"
    mine, house = row["cells"]["alex"], row["cells"]["household"]
    assert (mine["level"], mine["strength"], mine["locked"]) == ("tell", "checked", False)
    assert mine["edit"]["options"] == ["none", "tell"] and "nothing restarts" in mine["edit"]["applies"]
    assert (house["level"], house["locked"]) == ("none", True) and house["strength"] in ("locked", "checked")
    off = perm.derive(AGENTS, ["alex"], env, levels={"alex": {"calendar.types": "none"}})
    cell = next(ab for ar in off["areas"] for ab in ar["abilities"] if ab["id"] == "calendar.types")["cells"]["alex"]
    assert cell["level"] == "none" and cell["edit"]["changed"] is True and cell["edit"]["default"] == "tell"


# ── 4 Dec: an event type shared with a person "and their agent" ──

def _cfg(extras, levels=None):
    people = ["alex", "robin", "sam"]
    return {n: ch.calendars_for(a, people, AGENTS, None, extras, (levels or {}).get(n)) for n, a in AGENTS.items()}


def test_an_old_file_reads_as_people_only():
    old = {"alex": [{"key": "trips-ab12", "name": "Trips", "shared_with": ["robin"]}]}
    extras = ch.clean_extras(old, ["alex", "robin", "sam"])
    assert extras["alex"][0]["agents_too"] == []
    cfg = _cfg(extras)
    assert "trips-ab12" in cfg["alex"]["full"] and "trips-ab12" not in json.dumps(cfg["robin"])
    assert "trips-ab12" not in json.dumps(cfg["household"])


def test_agents_too_gives_that_agent_exactly_that_calendar():
    raw = {"alex": [{"key": "trips-ab12", "name": "Trips", "shared_with": ["robin"], "agents_too": ["robin", "sam", "alex"]},
                    {"key": "piano-cd34", "name": "Piano", "shared_with": ["robin"]}]}
    extras = ch.clean_extras(raw, ["alex", "robin", "sam"])
    assert extras["alex"][0]["agents_too"] == ["robin"]                       # only someone with access
    cfg = _cfg(extras)
    got = cfg["robin"]["full"]["trips-ab12"]
    assert got["path"] == "/alex/trips-ab12/" and got["owner"] == "alex" and "shared with Robin" in got["label"]
    assert "never mention it" in got["label"] and "speaker" in got["label"]
    assert "piano-cd34" not in json.dumps(cfg["robin"])                       # the other one stays person-only
    assert "trips-ab12" not in json.dumps(cfg["household"])                   # never the household agent, not even busy
    # turned off in Settings > Permissions: not given to it at all; its own calendar stays
    off = _cfg(extras, {"robin": {"calendar.shared_types": "none"}})
    assert "trips-ab12" not in off["robin"]["full"] and "personal" in off["robin"]["full"]


def test_the_service_lets_the_shared_agent_change_events_there():
    pytest.importorskip("vobject")
    people = ["alex", "robin", "sam"]
    extras = ch.clean_extras({"alex": [{"key": "trips-ab12", "name": "Trips", "shared_with": ["robin"],
                                        "agents_too": ["robin"]}]}, people)
    cfg = ch.service_config(AGENTS, {"alex": "ta", "robin": "tr", "household": "th"}, people, "pw", {}, None, {}, extras)
    spec = importlib.util.spec_from_file_location("logos_calendar_service_types2", REPO / "gateway" / "calendar_service.py")
    cs = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = cs
    spec.loader.exec_module(cs)
    sys.path.insert(0, str(REPO / "tests" / "unit"))
    try:
        from test_calendar_service import FakeDAV
    finally:
        sys.path.pop(0)
    dav = FakeDAV()
    dav.cals["/alex/trips-ab12/"] = {}
    svc = cs.Service(dav, {"robin": {**cfg["agents"]["robin"], "timezone": "Europe/London"}}, log=lambda m: None)
    out = svc.add_event("robin", "trips-ab12", "Ferry", "2026-12-06 09:00")
    assert len(dav.cals["/alex/trips-ab12/"]) == 1
    svc.cancel_event("robin", out["added"]["id"])
    assert dav.cals["/alex/trips-ab12/"] == {}


def test_only_the_owners_agent_changes_the_choice(rt):
    key = add(rt, name="Trips", shared_with=["robin"], agents_too=[])["key"]
    raw = json.loads(ch.extras_file(rt.env).read_text())["alex"][0]
    assert raw["shared_with"] == ["robin"] and "agents_too" not in raw            # people only, as asked
    # Robin's agent cannot widen it
    assert ap.calendar_type(rt, "robin", AGENTS["robin"], {"action": "change", "key": key, "agents_too": ["robin"]},
                            NOW)["error"] == "refused"
    # a change that does not say keeps it as it was
    ap.calendar_type(rt, "alex", AGENTS["alex"], {"action": "change", "key": key, "name": "Travel"}, NOW)
    assert "agents_too" not in json.loads(ch.extras_file(rt.env).read_text())["alex"][0]
    assert ap.calendar_type(rt, "alex", AGENTS["alex"], {"action": "change", "key": key, "agents_too": ["sam"]},
                            NOW)["error"] == "refused"                         # not someone with access
    out = ap.calendar_type(rt, "alex", AGENTS["alex"], {"action": "change", "key": key, "agents_too": ["Robin"]}, NOW)
    assert out["agents_too"] == ["robin"]
    # access taken away: the agent's goes with it
    out = ap.calendar_type(rt, "alex", AGENTS["alex"], {"action": "change", "key": key, "shared_with": []}, NOW)
    assert out["shared_with"] == [] and out["agents_too"] == []


def test_permissions_row_for_shared_types(tmp_path):
    env = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path)}
    ch.extras_file(env).parent.mkdir(parents=True)
    ch.extras_file(env).write_text(json.dumps({"alex": [{"key": "trips-ab12", "name": "Trips", "shared_with": ["robin"],
                                                         "agents_too": ["robin"]}]}))

    def row(levels=None):
        grid = perm.derive(AGENTS, ["alex", "robin", "household"], env, levels=levels)
        return next(ab for ar in grid["areas"] for ab in ar["abilities"] if ab["id"] == "calendar.shared_types")["cells"]
    cells = row()
    assert cells["robin"]["level"] == "tell" and cells["robin"]["strength"] == "setting"
    assert cells["robin"]["edit"]["options"] == ["none", "tell"]
    assert cells["alex"]["level"] == "none"                                   # nobody shared one with Alex and their agent
    assert cells["household"]["level"] == "none" and cells["household"]["locked"]
    assert row({"robin": {"calendar.shared_types": "none"}})["robin"]["level"] == "none"


def test_access_is_one_level_per_person(rt):
    out = add(rt, name="Trips", access={"Robin": "with_agent", "jo": "person"})
    key = out["key"]
    assert out["access"] == {"jo": "person", "robin": "with_agent"}
    assert add(rt, name="Trips2", access={"jo": "with_agent"})["error"] == "refused"          # Jo has no agent
    assert add(rt, name="Trips3", access={"sam": "person"})["error"] == "refused"             # not of the household
    assert add(rt, name="Trips4", access={"robin": "owner"})["error"] == "refused"
    assert add(rt, name="Trips5", access={"alex": "person"})["error"] == "refused"            # the person themself
    assert add(rt, name="Piano", access={"robin": "none"})["access"] == {}                    # nobody else
    chg = lambda **b: ap.calendar_type(rt, "alex", AGENTS["alex"], {"action": "change", "key": key, **b}, NOW)
    assert chg(access={"robin": "person"})["access"] == {"jo": "person", "robin": "person"}   # Jo left out: as was
    assert chg(access={"jo": "none"})["access"] == {"robin": "person"}
    assert chg(name="Travel")["access"] == {"robin": "person"}                                # not said: kept
    # Robin's agent cannot raise Robin on Alex's type
    assert ap.calendar_type(rt, "robin", AGENTS["robin"], {"action": "change", "key": key,
                                                            "access": {"robin": "with_agent"}}, NOW)["error"] == "refused"
