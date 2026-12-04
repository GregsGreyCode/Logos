"""Settings › Who can see what: GET /api/v2/me/visibility (gateway/visibility_api.py) answers with the signed-in
person's own setup only, the same for an admin, and the table of who can see what (gateway/visibility_facts.py: rows ×
columns) is well formed, every cell backed by a code reference."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import gateway.auth.db as auth_db
from gateway import visibility_api, visibility_facts

AGENTS = {
    "household": {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["ann", "bob"],
                  "calendar": {"enabled": True, "free_busy": {"ann": "Ann", "bob": "Bob"}}},
    "ann": {"name": "ann", "display_name": "Ann's agent", "owners": ["ann"], "calendar": {"enabled": True, "person": "ann"},
            "mail": {"enabled": True, "person": "ann"}, "advisor": {"enabled": True, "person": "ann"}},
    "bob": {"name": "bob", "display_name": "Bob's agent", "owners": ["bob"], "calendar": {"enabled": True, "person": "bob"},
            "mail": {"enabled": True, "person": "bob"}},
}
BOXES = {"ann": [{"id": "a1", "kind": "gmail", "address": "ann@mail.example", "drafts": True}],
         "bob": [{"id": "b1", "kind": "outlook", "address": "bob@mail.example"}, {"id": "b2", "kind": "gmail", "address": "bob2@mail.example"}]}
TYPES = {"ann": {"types": [{"key": "x1", "name": "Choir", "owner": "ann", "mine": True, "shared_with": ["bob"], "agents_too": []},
                           {"key": "x2", "name": "Secret", "owner": "ann", "mine": True, "shared_with": [], "agents_too": []}],
                 "people": []},
         "bob": {"types": [{"key": "x1", "name": "Choir", "owner": "ann", "mine": False, "shared_with": ["bob"], "agents_too": []},
                           {"key": "y1", "name": "Football", "owner": "bob", "mine": True, "shared_with": [], "agents_too": []}],
                 "people": []}}


class Runtime:
    def __init__(self, tmp: Path):
        self.env = {"HOME": str(tmp / "home"), "XDG_CONFIG_HOME": str(tmp / "config")}

    def defined(self):
        return sorted(AGENTS)

    def load(self, name):
        return dict(AGENTS[name])


class Print:
    def __init__(self, state):
        self.state = state


@pytest.fixture
def api(tmp_path, monkeypatch):
    from gateway.auth.middleware import auth_middleware
    from gateway.auth.tokens import issue_access_token
    from gateway import home, mail_host, push, voice_id
    monkeypatch.setenv("LOGOS_JWT_SECRET", "test-secret-" + "x" * 32)
    monkeypatch.setattr(auth_db, "_DB_PATH", None)
    auth_db.init_db(tmp_path / "db")
    admin = auth_db.create_user("ann@example.org", "ann", "x", role="admin", display_name="Ann")
    member = auth_db.create_user("bob@example.org", "bob", "x", display_name="Bob")
    asked = {"boxes": [], "types": []}
    monkeypatch.setattr(mail_host, "boxes_of", lambda env, p: (asked["boxes"].append(p), BOXES.get(p, []))[1])
    monkeypatch.setattr(home, "calendar_types", lambda rt, p: (asked["types"].append(p), TYPES.get(p, {"error": "no_calendar"}))[1])
    monkeypatch.setattr(voice_id, "load_prints", lambda: {"ann": Print("active")})
    monkeypatch.setattr(push, "alerts_private", lambda p: p == "bob")

    class Backend:
        runtime = Runtime(tmp_path)

    def call(who, backend=Backend()):
        async def flow():
            app = web.Application(middlewares=[auth_middleware])
            app["sandbox_backend"] = backend
            visibility_api.register(app)
            async with TestClient(TestServer(app)) as client:
                if who:
                    client.session.cookie_jar.update_cookies({"access_token": issue_access_token(who["id"], who["email"], who["role"])})
                r = await client.get("/api/v2/me/visibility")
                return r.status, (await r.json(content_type=None) if r.status == 200 else None)
        return asyncio.run(flow())
    return {"call": call, "admin": admin, "member": member, "asked": asked}


def test_a_member_gets_only_their_own_facts(api):
    code, d = api["call"](api["member"])
    assert code == 200
    assert d["me"] == {"username": "bob", "display_name": "Bob", "is_admin": False}
    assert d["you_manage"] is False and d["admins"] == ["Ann"]
    assert [a["name"] for a in d["agents"]] == ["bob", "household"]            # never Ann's own agent
    assert next(a for a in d["agents"] if a["name"] == "bob")["own"] is True
    assert next(a for a in d["agents"] if a["name"] == "household")["shared_with"] == ["Ann"]
    assert d["email"] == {"mailboxes": 2, "kinds": ["gmail", "outlook"], "drafts": 0, "agent": "Bob's agent"}
    assert d["voice"] == {"enrolled": False, "state": None}
    assert d["advisor"] == {"on": False} and d["alerts"] == {"private": True}
    assert d["calendar"]["mine"] == [{"name": "Football", "shared_with": [], "agents_too": []}]
    assert d["calendar"]["shared_with_you"] == [{"name": "Choir", "owner": "Ann"}]
    assert api["asked"] == {"boxes": ["bob"], "types": ["bob"]}                 # nobody else's mailboxes or calendars asked
    text = json.dumps(d)
    assert "ann@mail.example" not in text and "Secret" not in text and '"address"' not in text


def test_an_admin_gets_their_own_facts_too_never_anyone_elses(api):
    code, d = api["call"](api["admin"])
    assert code == 200
    assert d["me"]["is_admin"] is True and d["you_manage"] is True
    assert [a["name"] for a in d["agents"]] == ["ann", "household"]            # admins get no exception (may_use)
    assert d["email"]["mailboxes"] == 1 and d["voice"] == {"enrolled": True, "state": "active"}
    assert d["advisor"] == {"on": True} and d["alerts"] == {"private": False}
    assert [t["name"] for t in d["calendar"]["mine"]] == ["Choir", "Secret"]
    assert d["calendar"]["mine"][0]["shared_with"] == ["Bob"]
    assert api["asked"] == {"boxes": ["ann"], "types": ["ann"]}
    assert "bob@mail.example" not in json.dumps(d) and "Football" not in json.dumps(d)
    assert d["columns"] == visibility_facts.COLUMNS
    assert [r["id"] for r in d["rows"]] == [r["id"] for r in visibility_facts.ROWS]
    for r, mine in zip(visibility_facts.ROWS, d["rows"]):
        assert set(mine["cells"]) == {c["id"] for c in visibility_facts.COLUMNS}
        for col, c in mine["cells"].items():                       # the page gets the words, not the code references
            assert c == {"short": r["cells"][col]["short"], "full": r["cells"][col]["full"]}, (r["id"], col)


def test_signed_out_is_refused_and_no_backend_still_answers(api):
    assert api["call"](None)[0] == 401
    code, d = api["call"](api["member"], backend=None)
    assert code == 200 and d["agents"] is None and d["calendar"] is None and d["admins"] == ["Ann"]


def test_every_cell_is_short_and_cites_the_code():
    cols = [c["id"] for c in visibility_facts.COLUMNS]
    ids = [r["id"] for r in visibility_facts.ROWS]
    assert len(ids) == len(set(ids)) and len(cols) == len(set(cols)) == 5
    for r in visibility_facts.ROWS:
        assert r["title"] and len(r["title"]) <= 32, r["id"]
        assert list(r["cells"]) == cols, r["id"]                    # every row has every column, in order
        for col, c in r["cells"].items():
            if c is visibility_facts.UNKNOWN:
                continue
            assert c["short"] and len(c["short"]) <= 28 and len(c["short"].split()) <= 5, (r["id"], col, c["short"])
            assert c["full"] and c["full"].endswith((".", "”")), (r["id"], col)
            assert re.search(r"[\w/-]+\.py(:\d+| \w+)", c["code"]), (r["id"], col)     # a file and a line or a function
        if r.get("absent"):
            assert r["absent"] in {"no_mailbox", "no_calendar", "no_voice", "advisor_off"} and r["absent_say"], r["id"]


def test_no_element_x_wording():
    text = json.dumps({"c": visibility_facts.COLUMNS, "r": visibility_facts.ROWS}, ensure_ascii=False)
    assert "Element" not in text


def test_every_admin_capability_is_said_or_set_aside():
    """The page's admin cells come from the registry: each names a capability it has, and every capability in the
    registry is either said in an admin cell or set aside as not about another person's data. Your household's admin's
    column rests only on capabilities a household admin has (scope "household", docs/roles.md)."""
    from gateway.auth import rbac
    said = set()
    for r in visibility_facts.ROWS:
        for col, c in r["cells"].items():
            if c.get("capability"):
                assert col in ("hh_admin", "logos"), (r["id"], col)
                said.add(c["capability"])
                if col == "hh_admin":
                    assert rbac.ADMIN[c["capability"]].scope == "household", (r["id"], c["capability"])
    aside = set(visibility_facts.NOT_ABOUT_YOU)
    assert said <= set(rbac.ADMIN), said - set(rbac.ADMIN)
    assert not said & aside
    assert set(rbac.ADMIN) <= said | aside, set(rbac.ADMIN) - said - aside


def test_a_capability_gone_from_the_registry_is_a_dash():
    rows = visibility_facts.page_rows({"agents_all": "household"})
    settings = next(r for r in rows if r["id"] == "settings")["cells"]
    mail = next(r for r in rows if r["id"] == "email")["cells"]
    assert settings["hh_admin"]["short"] == "see and change" and mail["hh_admin"]["short"] == "—"


def test_your_households_admin_by_name(tmp_path, monkeypatch):
    """The two roles (docs/roles.md): the page names your household's own household admin; none listed is none."""
    from gateway import agent_chat, households as hh
    monkeypatch.setattr(agent_chat, "sync_definitions", lambda rt, db: {n: a["owners"] for n, a in AGENTS.items()})
    rt = Runtime(tmp_path)
    names = {"ann": "Ann", "bob": "Bob"}
    me = {"username": "bob", "display_name": "Bob", "role": "user"}
    d = visibility_api.gather(rt, me, names, ["Greg"])
    assert d["household_admins"] == [] and d["you_household_admin"] is False          # an install from before: none
    hh.write(rt.env, {"households": [{"id": "household", "name": "Home", "agent": "household", "addons": {}, "admins": ["ann"]}],
                      "people": {}})
    d = visibility_api.gather(rt, me, names, ["Greg"])
    assert d["household_admins"] == ["Ann"] and d["you_household_admin"] is False
    d = visibility_api.gather(rt, {"username": "ann", "display_name": "Ann", "role": "user"}, names, ["Greg"])
    assert d["household_admins"] == ["Ann"] and d["you_household_admin"] is True
    assert d["others_agents"] == ["Bob's agent"]                                     # their agents, by name: never Home
