"""Telling the agent's people when whoever manages Logos changes what it may do (4 Dec): who is told, once a save,
never the one who made the change, the household agent's change to every member, the words, Undo, and the kind in
Settings › Notifications (quiet at most, never off)."""
import asyncio
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d
from gateway import notify_prefs, permission_notices as pn, permission_table as pt, permissions as p
from gateway import push

ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"], "noticeboard": True,
        "calendar": {"enabled": True, "person": "alex"}, "mail": {"enabled": True, "person": "alex", "calendar": True},
        "house": {"enabled": True, "domains": ["light", "scene", "todo"]},
        "model": {"provider": "lmstudio", "default": "m"}}
ROBIN = {"name": "robin", "display_name": "Robin's agent", "owners": ["robin"], "noticeboard": True,
         "calendar": {"enabled": True, "person": "robin"}, "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household",
             "owners": ["alex", "robin", "sam"], "noticeboard": True,
             "calendar": {"enabled": True, "free_busy": {"alex": "Alex", "robin": "Robin"}},
             "model": {"provider": "lmstudio", "default": "m"}}
AGENTS = {"alex": ALEX, "robin": ROBIN, "household": HOUSEHOLD}


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


@pytest.fixture
def api(monkeypatch, env):
    runtime = types.SimpleNamespace(defined=lambda: list(AGENTS), load=lambda n: AGENTS[n], env=env)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: runtime)
    monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda rt, db: {n: a["owners"] for n, a in AGENTS.items()})
    monkeypatch.setattr(d.auth_db, "write_audit_log", lambda *a, **k: None)
    who, pushed = {}, []
    monkeypatch.setattr(d, "_user", lambda request: who["user"])

    async def send_to(app, username, group, message):
        pushed.append((username, group, message))
        return 1
    monkeypatch.setattr(push, "send_to", send_to)

    def run(body, username="robin", display="Robin", role="admin"):
        who["user"] = {"id": "u", "username": username, "display_name": display, "role": role}

        async def go():
            app = web.Application()
            app["permissions_apply"] = lambda rt: "applied"
            p.register(app)
            async with TestClient(TestServer(app)) as c:
                c.session.cookie_jar.update_cookies({"csrf_token": "x"})
                r = await c.put("/api/v2/permissions", json=body, headers={"X-CSRF-Token": "x"})
                return r.status, await r.json()
        return asyncio.run(go())
    run.pushed = pushed
    return run


def told(env, person):
    return pn.notifications_for(person, env=env)


def test_the_agents_person_is_told_once_for_a_save_with_what_goes_with_it(api, env):
    """Reading email taken away takes drafts and calendar events from email with it: three cells, one notification."""
    s, out = api({"agent": "alex", "cell": "email.read", "level": "none"})
    assert s == 200 and len(out["done"]) == 3
    mine = told(env, "alex")
    assert len(mine) == 1
    n = mine[0]
    assert n["kind"] == "permissions" and n["type"] == "update"
    assert n["title"] == "Robin changed what Alex's agent may do"
    assert "Email › Read, from Read to No access." in n["text"]
    assert n["text"].endswith("You can see it in Settings › Permissions.")
    assert n["text"].count(", from ") == 3 and "more" not in n["text"]
    assert n["link"] == "#/settings/permissions?cell=email.read&agent=alex"
    assert [(u, g) for u, g, m in api.pushed] == [("alex", "permissions")]
    assert api.pushed[0][2]["title"] == n["title"] and api.pushed[0][2]["link"] == n["link"]
    assert told(env, "robin") == []                         # whoever made the change is not told
    assert notify_prefs.item_group(n) == "permissions"


def test_the_admin_is_not_told_about_their_own_agent_and_nothing_changed_tells_no_one(api, env):
    s, out = api({"agent": "robin", "cell": "calendar.own_write", "level": "suggest"})
    assert s == 200 and out["done"] and told(env, "robin") == [] and api.pushed == []
    s, out = api({"agent": "alex", "cell": "calendar.own_write", "level": "tell"})         # already so
    assert s == 200 and out["done"] == [] and told(env, "alex") == []
    s, out = api({"agent": "alex", "cell": "calendar.own_write", "level": "act"})          # refused
    assert s == 400 and told(env, "alex") == []


def test_a_change_to_the_household_agent_goes_to_every_member_but_the_one_who_made_it(api, env):
    s, out = api({"agent": "household", "cell": "calendar.household_write", "level": "none"})
    assert s == 200
    assert [len(told(env, x)) for x in ("alex", "sam", "robin")] == [1, 1, 0]
    assert told(env, "sam")[0]["title"] == "Robin changed what Household agent may do"
    assert sorted(u for u, g, m in api.pushed) == ["alex", "sam"]


def test_undo_is_told_as_put_back(api, env):
    s, out = api({"agent": "alex", "cell": "lists.personal", "level": "read"})
    undo = [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]
    s, out = api({"changes": undo, "undo": True})
    assert s == 200 and pt.load(env, "household")["agents"] == {}
    first, second = sorted(told(env, "alex"), key=lambda n: n["id"])
    assert first["title"] == "Robin changed what Alex's agent may do"
    assert "Lists › Personal lists, from Act and tell to Read." in first["text"]
    assert second["title"] == "Robin put back what Alex's agent may do"
    assert "Lists › Personal lists, back to Act and tell." in second["text"] and "from" not in second["text"]


def test_more_than_three_cells_are_counted_and_two_agents_are_named(env):
    cells = {f"a.c{i}": f"Area › Cell {i}" for i in range(5)}
    levels = {"none": "No access", "tell": "Act and tell"}
    entries = [{"agent": "alex", "cell": f"a.c{i}", "from": "tell", "to": "none"} for i in range(5)]
    title, text = pn.words("Robin", entries, cells, levels, {"alex": "Alex's agent"})
    assert text == ("Area › Cell 0, from Act and tell to No access. Area › Cell 1, from Act and tell to No access. "
                    "Area › Cell 2, from Act and tell to No access. And 2 more. You can see it in Settings › Permissions.")
    both = entries[:1] + [{"agent": "household", "cell": "a.c1", "from": "tell", "to": "none"}]
    title, text = pn.words("", both, cells, levels, {"alex": "Alex's agent", "household": "Household agent"})
    assert title == "Whoever manages Logos changed what your agents may do"
    assert text.startswith("Alex's agent: Area › Cell 0, from") and "Household agent: Area › Cell 1, from" in text


def test_who_is_told(env):
    listed = {"alex": ["alex"], "household": ["alex", "robin"], "open": None}
    assert pn.people_of("alex", "person", listed, ["alex", "robin", "sam"]) == ["alex"]
    assert pn.people_of("household", "household", listed, ["alex", "robin", "sam"]) == ["alex", "robin", "sam"]
    assert pn.people_of("open", "person", listed, ["sam"]) == ["sam"]
    done = [{"agent": "alex", "cell": "a.b"}, {"agent": "household", "cell": "a.c"}]
    got = pn.recipients(done, {"alex": "person", "household": "household"}, listed, ["alex", "robin", "sam"], "Robin")
    assert sorted(got) == ["alex", "sam"] and len(got["alex"]) == 2 and len(got["sam"]) == 1
    # with no households at all, the household agent's people are everyone who has an agent
    assert pn.members_of(env, AGENTS, "household") == ["alex", "robin", "sam"]


def test_kept_private_for_a_month_and_only_for_that_person(env):
    made = pn.record({"alex": {"title": "t", "text": "x", "link": "#/settings/permissions"}}, now=1000.0, env=env)
    path = pn._path(env)
    assert len(made) == 1 and oct(path.stat().st_mode & 0o777) == "0o600"
    assert len(pn.notifications_for("Alex", now=1001.0, env=env)) == 1 and pn.notifications_for("robin", now=1001.0, env=env) == []
    assert pn.notifications_for("alex", now=1000.0 + pn.KEEP_S + 1, env=env) == []
    assert pn.record({}, now=2000.0, env=env) == []


def test_the_kind_can_be_quiet_but_never_off():
    g = notify_prefs.GROUP["permissions"]
    assert tuple(g["levels"]) == (notify_prefs.ALERT, notify_prefs.QUIET) and g["locked"]
    assert notify_prefs.level({}, "permissions") == notify_prefs.ALERT
    assert notify_prefs.level({"notify_levels": {"permissions": "off"}}, "permissions") == notify_prefs.ALERT
    assert notify_prefs.should_push({"notify_levels": {"permissions": "quiet"}}, "permissions") is False
    assert notify_prefs.valid("notify_levels", {"permissions": "off"}) is False
    shown = [x for x in notify_prefs.settings_for({}, False)["groups"] if x["id"] == "permissions"][0]
    assert shown["levels"] == ["alert", "quiet"] and shown["locked"]
    # a quiet one still shows in Notifications
    item = {"id": "permissions:1:0", "kind": "permissions"}
    assert notify_prefs.filter_items([item], {"notify_levels": {"permissions": "quiet"}}) == [item]


def test_a_failed_alert_never_undoes_the_change(api, env, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("push")
    monkeypatch.setattr(push, "send_to", boom)
    s, out = api({"agent": "alex", "cell": "lists.personal", "level": "read"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"lists.personal": "read"}}
    assert len(told(env, "alex")) == 1
