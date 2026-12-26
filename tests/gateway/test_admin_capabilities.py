"""Admin access is one registry (gateway/auth/rbac.py ADMIN) and every check goes through it.

* Every route marked admin-only (``require_admin``), and every route the registry lists, refuses an
  ordinary member: 401, 403 or 404, as that page always answered.
* No handler compares a role with "admin" itself: it asks ``rbac.is_admin(user, capability)``.
* docs/roles.md lists every capability with its scope.
"""

import asyncio
import json
import re
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from gateway.auth import rbac

ROOT = Path(__file__).resolve().parents[2]
GATEWAY = ROOT / "gateway"
MEMBER = {"id": "u-member", "username": "member", "display_name": "Member", "role": "user"}


def _capability_of(handler):
    """The admin capability a route's handler is guarded by, through any decorators (functools.wraps)."""
    seen = 0
    while handler is not None and seen < 20:
        cap = getattr(handler, "admin_capability", None)
        if cap:
            return cap
        handler, seen = getattr(handler, "__wrapped__", None), seen + 1
    return None


@pytest.fixture
def app(tmp_path, monkeypatch):
    from gateway import http_api
    home = tmp_path / "logos"
    home.mkdir()
    a = web.Application()
    http_api.add_routes(a, home)
    return a


def _routes(app):
    out = {}
    for r in app.router.routes():
        info = r.resource.get_info() if r.resource is not None else {}
        path = info.get("path") or info.get("formatter")
        if path and r.method != "HEAD":
            out[f"{r.method} {path}"] = r
    return out


def test_the_registry_is_well_formed():
    assert rbac.ADMIN, "no admin capabilities"
    for name, cap in rbac.ADMIN.items():
        assert cap.name == name and re.fullmatch(r"[a-z_]+", name)
        assert cap.scope in (rbac.LOGOS, rbac.HOUSEHOLD, rbac.ADMINS), name
        assert cap.description and "\n" not in cap.description, name
        for route in cap.routes:
            assert re.fullmatch(r"(GET|POST|PUT|PATCH|DELETE) /\S+", route), route
        if cap.permission:
            assert rbac.has_permission("admin", cap.permission) and not rbac.has_permission("user", cap.permission)
    with pytest.raises(KeyError):
        rbac.is_admin({"role": "admin"}, "no_such_capability")


def test_an_admin_has_every_capability_and_a_member_none():
    assert rbac.admin_capabilities({"role": "admin"}) == list(rbac.ADMIN)
    for role in ("user", "operator", "viewer", "", None, "Admin "):
        assert rbac.admin_capabilities({"role": role}) == [], role
        assert not rbac.is_admin({"role": role})
    assert rbac.is_admin("admin") and not rbac.is_admin("user")


def test_every_admin_route_is_in_the_registry_and_the_other_way_round(app):
    routes = _routes(app)
    marked = {key: _capability_of(r.handler) for key, r in routes.items() if _capability_of(r.handler)}
    listed = {route: cap.name for cap in rbac.ADMIN.values() for route in cap.routes}
    missing = sorted(set(listed) - set(routes))
    assert not missing, f"the registry lists routes the app does not have: {missing}"
    unguarded = sorted(k for k in listed if k not in marked)
    assert not unguarded, f"listed as admin-only but not behind require_admin: {unguarded}"
    wrong = sorted(k for k in listed if marked.get(k) != listed[k])
    assert not wrong, f"guarded by another capability than the registry says: {[(k, marked[k]) for k in wrong]}"
    unlisted = sorted(set(marked) - set(listed))
    assert not unlisted, f"behind require_admin but not listed in rbac.ADMIN (add it to its capability's routes): {unlisted}"
    assert len(marked) >= 30


def test_every_admin_route_refuses_a_member(app, monkeypatch):
    from gateway import dashboard_api
    monkeypatch.setattr(dashboard_api, "_user", lambda request: dict(MEMBER))
    routes = _routes(app)
    guarded = {k: r for k, r in routes.items() if _capability_of(r.handler)}
    assert guarded

    async def call(key, route):
        method, path = key.split(" ", 1)
        names = re.findall(r"\{(\w+)[^}]*\}", path)
        url = re.sub(r"\{(\w+)[^}]*\}", lambda m: m.group(1), path)
        req = make_mocked_request(method, url, app=app, match_info={n: n for n in names},
                                  headers={"Cookie": "csrf_token=t", "X-CSRF-Token": "t",
                                           "Content-Type": "application/json"})
        req["current_user"] = {"sub": MEMBER["id"], "role": "user"}
        try:
            resp = await route.handler(req)
        except web.HTTPException as e:
            return e.status
        return resp.status

    async def run():
        return {k: await call(k, r) for k, r in sorted(guarded.items())}

    got = asyncio.run(run())
    let_through = {k: s for k, s in got.items() if s not in (401, 403, 404)}
    assert not let_through, f"admin-only routes that did not refuse a member: {let_through}"


# Raw role comparisons with "admin": role == "admin", ["role"] != 'admin', role in ("admin", ...), "admin" == role.
_RAW_PY = re.compile(r"""role["']?\]?\)?\s*(?:==|!=)\s*["']admin["']"""
                     r"""|["']admin["']\s*(?:==|!=)\s*\S*role"""
                     r"""|role["']?\]?\)?\s+(?:not\s+)?in\s+[\(\[\{]\s*["']admin["']""")
_RAW_JS = re.compile(r"""role\s*[!=]==?\s*['"]admin['"]""")


def test_no_handler_compares_a_role_with_admin_itself():
    found = []
    for py in GATEWAY.rglob("*.py"):
        if "auth" in py.relative_to(GATEWAY).parts[:1]:
            continue
        for i, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            if _RAW_PY.search(line):
                found.append(f"{py.relative_to(ROOT)}:{i}: {line.strip()}")
    for js in (GATEWAY / "ui").rglob("*.js"):
        if js.name == "util.js":            # setViewer: where the UI learns who is looking
            continue
        for i, line in enumerate(js.read_text(encoding="utf-8").splitlines(), 1):
            if _RAW_JS.search(line):
                found.append(f"{js.relative_to(ROOT)}:{i}: {line.strip()}")
    assert not found, ("compare through gateway.auth.rbac.is_admin(user, capability) (or isAdmin()/can() in the UI):\n"
                       + "\n".join(found))


def test_the_lint_catches_what_it_should():
    for bad in ('if user["role"] == "admin":', "admin = me['role'] != 'admin'", 'if u.get("role") == "admin":',
                'if role not in ("admin", "operator"):', 'ok = "admin" == user["role"]'):
        assert _RAW_PY.search(bad), bad
    for fine in ('auth_db.list_users(role="admin")', 'if k.who == "admin":', 'c.get("admin")'):
        assert not _RAW_PY.search(fine), fine


def test_docs_list_every_capability_with_its_scope():
    doc = (ROOT / "docs" / "roles.md").read_text(encoding="utf-8")
    rows = {m.group(1): m.group(2) for m in re.finditer(r"^\|\s*`(\w+)`\s*\|\s*(\w+)\s*\|", doc, re.M)}
    for name, cap in rbac.ADMIN.items():
        assert name in rows, f"docs/roles.md does not list {name}"
        assert rows[name] == cap.scope, f"docs/roles.md gives {name} scope {rows[name]}, the registry {cap.scope}"
    assert set(rows) <= set(rbac.ADMIN), f"docs/roles.md lists capabilities the registry does not: {set(rows) - set(rbac.ADMIN)}"


# ── household admins (docs/roles.md): whoever manages Logos, and a household admin of one household ──────────────

import copy
import types

from aiohttp.test_utils import TestClient, TestServer

from gateway import households as hh

# Made-up people. Two households: "household" (Ann, its household admin, and Bob) and "rivers" (Sam, its household
# admin, and Tom). Gary manages Logos and is in no household.
GARY = {"id": "u-gary", "username": "gary", "display_name": "Gary", "role": "admin"}
ANN = {"id": "u-ann", "username": "ann", "display_name": "Ann", "role": "user"}
BOB = {"id": "u-bob", "username": "bob", "display_name": "Bob", "role": "user"}
SAM = {"id": "u-sam", "username": "sam", "display_name": "Sam", "role": "user"}
TOM = {"id": "u-tom", "username": "tom", "display_name": "Tom", "role": "user"}
USERS = {u["id"]: u for u in (GARY, ANN, BOB, SAM, TOM)}


def _person_agent(n):
    return {"name": n, "display_name": f"{n.capitalize()}'s agent", "owners": [n], "noticeboard": True,
            "calendar": {"enabled": True, "person": n}, "model": {"provider": "lmstudio", "default": "m"}}


HH_AGENTS = {
    **{n: _person_agent(n) for n in ("ann", "bob", "sam", "tom", "gary")},
    "household": {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["ann", "bob"],
                  "noticeboard": True, "calendar": {"enabled": True}, "model": {"provider": "lmstudio", "default": "m"}},
    "household-rivers": {"name": "household-rivers", "display_name": "Rivers agent", "role": "household",
                         "household_id": "rivers", "owners": ["sam", "tom"], "noticeboard": True,
                         "calendar": {"enabled": True}, "model": {"provider": "lmstudio", "default": "m"}},
}
HOUSEHOLD_ROUTES = {route for c in rbac.ADMIN.values() if c.scope == rbac.HOUSEHOLD for route in c.routes}


def _households_file(env, admins=None):
    admins = admins or {"household": ["ann"], "rivers": ["sam"]}
    hh.write(env, {"households": [
        {"id": "household", "name": "Household", "agent": "household", "addons": {}, "admins": admins.get("household", [])},
        {"id": "rivers", "name": "The Rivers", "agent": "household-rivers", "addons": {}, "admins": admins.get("rivers", [])}],
        "people": {"sam": "rivers", "tom": "rivers"}})


@pytest.fixture
def two(tmp_path, monkeypatch):
    """Two households on one Logos, the agents above, and the signed-in person each request names."""
    from gateway import agent_chat, dashboard_api
    import gateway.auth.db as auth_db
    env = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("LOGOS_PEOPLE_DIR", raising=False)
    _households_file(env)
    runtime = types.SimpleNamespace(defined=lambda: list(HH_AGENTS), load=lambda n, settings=True: copy.deepcopy(HH_AGENTS[n]),
                                    env=env, phase=lambda n: "Ready", is_stopped=lambda n: False)
    monkeypatch.setattr(agent_chat, "runtime_of", lambda backend: runtime)
    monkeypatch.setattr(agent_chat, "sync_definitions", lambda rt, db: {n: list(a["owners"]) for n, a in HH_AGENTS.items()})
    monkeypatch.setattr(dashboard_api, "_user", lambda request: dict(USERS[request["current_user"]["sub"]]))
    monkeypatch.setattr(auth_db, "get_user_by_id", lambda uid: dict(USERS[uid]) if uid in USERS else None)
    monkeypatch.setattr(auth_db, "write_audit_log", lambda *a, **k: None)
    monkeypatch.setattr(auth_db, "list_users", lambda **k: ([{**u, "status": "active"} for u in USERS.values()], len(USERS)))
    monkeypatch.setattr(auth_db, "get_people_setup", lambda name: [])
    monkeypatch.setattr(auth_db, "latest_password_reset", lambda uid: None)
    monkeypatch.setattr(auth_db, "list_audit", lambda *a, **k: [])
    return types.SimpleNamespace(env=env, runtime=runtime)


def hit(routes, user, method, path, body=None, items=None):
    """One request to a small app with these routes, signed in as ``user`` (no CSRF: the handlers alone)."""
    @web.middleware
    async def signed_in(request, handler):
        request["current_user"] = {"sub": user["id"], "role": user["role"]}
        return await handler(request)

    async def go():
        app = web.Application(middlewares=[signed_in])
        app["sandbox_backend"] = object()
        for k, v in (items or {}).items():
            app[k] = v
        for m, p, h in routes:
            app.router.add_route(m, p, h)
        async with TestClient(TestServer(app)) as c:
            r = await c.request(method, path, json=body)
            try:
                data = await r.json()
            except Exception:
                data = await r.text()
            return r.status, data
    return asyncio.run(go())


# the roles

def test_the_two_roles_and_their_scopes(two):
    hcaps = [n for n, c in rbac.ADMIN.items() if c.scope == rbac.HOUSEHOLD]
    lcaps = [n for n, c in rbac.ADMIN.items() if c.scope == rbac.LOGOS]
    assert hcaps and lcaps
    assert rbac.household_admin_of(ANN) == ["household"] and rbac.household_admin_of(SAM) == ["rivers"]
    assert rbac.household_admin_of({"sub": "u-ann", "role": "user"}) == ["household"]       # a login token: by its id
    assert rbac.household_admin_of(BOB) == [] and rbac.household_admin_of(GARY) == []
    for cap in hcaps:
        assert rbac.is_admin(ANN, cap, household="household"), cap
        assert not rbac.is_admin(ANN, cap, household="rivers"), cap
        assert not rbac.is_admin(ANN, cap) and not rbac.is_admin(ANN, cap, household=None), cap
        assert not rbac.is_admin(BOB, cap, household="household"), cap
        assert not rbac.is_admin(TOM, cap, household="rivers"), cap
        assert rbac.is_admin(GARY, cap) and rbac.is_admin(GARY, cap, household="rivers"), cap
        assert rbac.is_admin_anywhere(ANN, cap) and not rbac.is_admin_anywhere(BOB, cap)
    for cap in lcaps:
        for hid in (None, "household", "rivers"):
            assert not rbac.is_admin(ANN, cap, household=hid), (cap, hid)
        assert not rbac.is_admin_anywhere(ANN, cap) and rbac.is_admin(GARY, cap)
    assert not rbac.is_admin(ANN) and rbac.is_admin(GARY)                     # "Manages Logos": Gary alone
    assert rbac.admin_capabilities(ANN) == [] and rbac.admin_capabilities(GARY) == list(rbac.ADMIN)
    acaps = [n for n, c in rbac.ADMIN.items() if c.scope == rbac.ADMINS]
    assert acaps == ["updates", "shopify"]
    for cap in acaps:                                 # any household's admin, whatever household is named; no member
        for hid in (None, "household", "rivers"):
            assert rbac.is_admin(ANN, cap, household=hid) and rbac.is_admin(SAM, cap, household=hid), (cap, hid)
            assert not rbac.is_admin(BOB, cap, household=hid) and not rbac.is_admin(TOM, cap, household=hid)
        assert rbac.is_admin(GARY, cap) and rbac.is_admin_anywhere(ANN, cap) and not rbac.is_admin_anywhere(BOB, cap)
    with_admins = [n for n, c in rbac.ADMIN.items() if c.scope in (rbac.HOUSEHOLD, rbac.ADMINS)]
    assert rbac.household_capabilities(ANN) == {"household": with_admins}
    assert rbac.household_capabilities(GARY) == {} and rbac.household_capabilities(BOB) == {}
    assert rbac.admin_households(GARY) is None and rbac.admin_households(ANN) == ["household"]
    with pytest.raises(ValueError):
        rbac.require_admin("updates", household=lambda r: "household")       # a Logos capability has no household


def test_me_says_both_roles(two):
    from gateway import dashboard_api as d
    out = d._admin_roles(ANN)
    assert out == {"logos_admin": False, "household_admin": [{"id": "household", "name": "Household"}],
                   "household_capabilities": {"household": [n for n, c in rbac.ADMIN.items()
                                                            if c.scope in (rbac.HOUSEHOLD, rbac.ADMINS)]}}
    assert d._admin_roles(GARY) == {"logos_admin": True, "household_admin": [], "household_capabilities": {}}
    assert d._admin_roles(BOB) == {"logos_admin": False, "household_admin": [], "household_capabilities": {}}


# migration: nothing changes for an install from before household admins

@pytest.mark.parametrize("old", ["none", "implicit", "file_without_admins"])
def test_an_install_from_before_has_no_household_admins_and_its_admin_keeps_everything(tmp_path, monkeypatch, old):
    env = {"LOGOS_HOME": str(tmp_path / "logos")}
    monkeypatch.setenv("LOGOS_HOME", env["LOGOS_HOME"])
    monkeypatch.delenv("LOGOS_PEOPLE_DIR", raising=False)
    if old == "file_without_admins":
        hh.write(env, {"households": [{"id": "household", "name": "Household", "agent": "household", "addons": {}},
                                      {"id": "rivers", "name": "The Rivers", "agent": None, "addons": {}}],
                       "people": {"sam": "rivers"}})
    agents = {"household": {"role": "household", "owners": ["ann", "bob"]}} if old != "none" else {}
    data = hh.current(env, agents)
    for hid in ("household", "rivers"):
        assert hh.admins_of(data, hid) == []
    for u in (ANN, BOB, SAM):
        assert rbac.household_admin_of(u) == [] and rbac.admin_capabilities(u) == [] and rbac.household_capabilities(u) == {}
        assert not any(rbac.is_admin(u, c, household=h) for c in rbac.ADMIN for h in (None, "household", "rivers"))
    assert rbac.admin_capabilities(GARY) == list(rbac.ADMIN)
    assert all(rbac.is_admin(GARY, c, household=h) for c in rbac.ADMIN for h in (None, "household", "rivers"))
    # Reading never writes: the file is as it was (or still absent).
    assert hh.path(env).exists() == (old == "file_without_admins")
    if data is not None:
        assert "admins" not in json.dumps(hh.read(env) or {})


def test_only_a_member_can_be_made_household_admin_and_leaving_ends_it(two):
    data = hh.read(two.env)
    homes = hh.homes_of(data, HH_AGENTS)
    with pytest.raises(hh.HouseholdError):
        hh.set_admin(data, "rivers", "ann", True, homes)                 # Ann is not in the Rivers
    assert hh.set_admin(data, "household", "bob", True, homes) == ["ann", "bob"]
    assert hh.set_admin(data, "household", "ann", False, homes) == ["bob"]
    hh.move(data, "bob", "rivers")
    assert hh.admins_of(data, "household") == []                         # moved out: no longer its household admin
    hh.move(data, "sam", "")
    assert hh.admins_of(data, "rivers") == []


def test_whoever_manages_logos_makes_a_member_household_admin(two):
    import gateway.households_api as ha
    routes = [("PUT", "/api/v2/households/{hid}/admins/{username}", ha.handle_admin),
              ("GET", "/api/v2/households", ha.handle_list)]
    s, out = hit(routes, GARY, "PUT", "/api/v2/households/household/admins/bob", {"on": True})
    assert s == 200
    first = next(x for x in out["households"] if x["id"] == "household")
    assert first["admins"] == ["ann", "bob"] and {m["username"]: m["household_admin"] for m in first["members"]} == {
        "ann": True, "bob": True}
    assert rbac.household_admin_of(BOB) == ["household"]
    s, out = hit(routes, GARY, "PUT", "/api/v2/households/rivers/admins/bob", {"on": True})
    assert s == 400 and "Only someone in this household" in out["message"]
    s, out = hit(routes, GARY, "PUT", "/api/v2/households/household/admins/bob", {"on": "yes"})
    assert s == 400
    s, _ = hit(routes, GARY, "PUT", "/api/v2/households/household/admins/bob", {"on": False})
    assert s == 200 and rbac.household_admin_of(BOB) == []
    # Through the route as registered: Logos only (a household admin cannot make more of them).
    app = web.Application()
    ha.register(app)
    guarded = {(r.method, r.resource.canonical): _capability_of(r.handler) for r in app.router.routes()}
    assert guarded[("PUT", "/api/v2/households/{hid}/admins/{username}")] == "households"


# every household-scoped check: allowed on their household's thing, refused on the other's

def test_permissions_a_household_admin_sees_and_changes_only_their_household(two, monkeypatch):
    from gateway import permission_notices as pn, permission_table as pt, permissions as p

    async def quiet(*a, **k):
        return None
    monkeypatch.setattr(pn, "tell", quiet)
    routes = [("GET", "/api/v2/permissions", p.handle), ("PUT", "/api/v2/permissions", p.handle_put)]
    items = {"permissions_apply": lambda rt: "applied"}
    put = lambda user, **b: hit(routes, user, "PUT", "/api/v2/permissions", {"cell": "calendar.own_write", "level": "none", **b},
                                items)      # noqa: E731
    s, out = hit(routes, ANN, "GET", "/api/v2/permissions", items=items)
    assert s == 200 and out["admin"] and out["household"] == "household"
    assert [h["id"] for h in out["households"]] == ["household"]                       # the picker: her household only
    assert {a["name"] for a in out["agents"]} == {"ann", "bob", "household"}
    s, _ = hit(routes, ANN, "GET", "/api/v2/permissions?household=rivers", items=items)
    assert s == 403
    s, out = put(ANN, agent="bob")
    assert s == 200 and pt.load(two.env, "household")["agents"] == {"bob": {"calendar.own_write": "none"}}
    s, _ = put(ANN, agent="sam", household="rivers")
    assert s == 403 and pt.load(two.env, "rivers")["agents"] == {}
    s, out = put(ANN, agent="sam")                                                      # not an agent of her household
    assert s == 400 and pt.load(two.env, "household")["agents"] == {"bob": {"calendar.own_write": "none"}}
    s, _ = put(ANN, agent="gary")                                                       # one of no household
    assert s == 400
    s, _ = put(BOB, agent="bob")                                                        # a member
    assert s == 403
    s, out = hit(routes, SAM, "GET", "/api/v2/permissions", items=items)
    assert out["admin"] and [h["id"] for h in out["households"]] == ["rivers"]
    assert {a["name"] for a in out["agents"]} == {"sam", "tom", "household-rivers"}
    s, _ = put(SAM, agent="tom")
    assert s == 200 and pt.load(two.env, "rivers")["agents"] == {"tom": {"calendar.own_write": "none"}}
    s, _ = put(SAM, agent="bob", household="household")
    assert s == 403
    s, out = hit(routes, TOM, "GET", "/api/v2/permissions", items=items)
    assert s == 200 and not out["admin"] and not out["editable"]
    s, out = hit(routes, GARY, "GET", "/api/v2/permissions", items=items)
    assert [h["id"] for h in out["households"]] == ["household", "rivers"]              # whoever manages Logos: every one
    s, _ = put(GARY, agent="sam", household="rivers")
    assert s == 200


def test_the_speaker_button_its_households_admin_only(two, monkeypatch):
    """The page and its changes are the speaker's household's (configured; by default its agent's, the first
    household), never the viewer's own: another household's admin is refused."""
    from gateway import speaker_button as sb
    saved = []
    opts = {"hold": [{"value": "household"}, {"value": "other"}], "double": [{"value": "nothing"}]}
    monkeypatch.setattr(sb, "state", lambda app, hid: {"household": hid, "hold": "household", "double": "nothing", "options": opts})
    monkeypatch.setattr(sb, "save", lambda env, hid, values: saved.append(hid))
    monkeypatch.delenv(hh.SPEAKER_ENV, raising=False)
    routes = [("GET", "/api/v2/speaker/button", sb.handle_get), ("PUT", "/api/v2/speaker/button", sb.handle_put)]
    assert sb.handle_put.admin_household == "route"
    # By default the speaker is its agent's household: the first.
    for user in (ANN, GARY):
        s, out = hit(routes, user, "PUT", "/api/v2/speaker/button", {"hold": "other"})
        assert s == 200 and saved[-1] == "household", user
        s, out = hit(routes, user, "GET", "/api/v2/speaker/button")
        assert out["can_change"] and out["household"] == "household" and out["household_name"] == "Household" and out["several"]
    n = len(saved)
    s, out = hit(routes, BOB, "PUT", "/api/v2/speaker/button", {"hold": "other"})
    assert s == 403 and "your household's admin" in out["message"]
    s, out = hit(routes, BOB, "GET", "/api/v2/speaker/button")
    assert s == 200 and not out["can_change"] and out["household"] == "household"             # its people see it
    for user in (SAM, TOM):                                     # another household: not theirs to see or change
        s, out = hit(routes, user, "PUT", "/api/v2/speaker/button", {"hold": "other"})
        assert s == 403, user
        s, out = hit(routes, user, "GET", "/api/v2/speaker/button")
        assert s == 403 and out["error"] == "not_your_speaker", user
    assert len(saved) == n
    # Configured to the Rivers (the households file says so): now theirs, and the first household's admin is refused.
    data = hh.read(two.env)
    hh.write(two.env, {**data, "speaker": "rivers"})
    assert hit(routes, SAM, "PUT", "/api/v2/speaker/button", {"hold": "other"})[0] == 200 and saved[-1] == "rivers"
    assert hit(routes, TOM, "GET", "/api/v2/speaker/button")[1]["household_name"] == "The Rivers"
    assert hit(routes, ANN, "PUT", "/api/v2/speaker/button", {"hold": "other"})[0] == 403
    assert hit(routes, ANN, "GET", "/api/v2/speaker/button")[0] == 403
    assert hit(routes, GARY, "PUT", "/api/v2/speaker/button", {"hold": "other"})[0] == 200 and saved[-1] == "rivers"
    # The environment wins over the file; a household that does not exist is ignored.
    monkeypatch.setenv(hh.SPEAKER_ENV, "household")
    assert hh.speaker_config(two.env | {hh.SPEAKER_ENV: "household"}) == "household"
    assert hh.speaker_config(two.env | {hh.SPEAKER_ENV: "nowhere"}) == "rivers"
    # A household admin of the Rivers who lives in the first household: refused on the first household's speaker.
    monkeypatch.delenv(hh.SPEAKER_ENV)
    _households_file(two.env, {"household": [], "rivers": ["sam", "bob"]})
    s, _ = hit(routes, BOB, "PUT", "/api/v2/speaker/button", {"hold": "other"})
    assert s == 403


def test_voice_tuning_is_the_speakers_household(two, monkeypatch):
    from gateway import voice_id as vi, voice_learn as vl, wake_tune
    resets = []
    monkeypatch.setattr(wake_tune, "reset", lambda: resets.append(1))

    async def names(app):
        return None
    monkeypatch.setattr(vl, "_write_names", names)
    monkeypatch.delenv(hh.SPEAKER_ENV, raising=False)
    monkeypatch.setattr(vl, "_wake_phrases", lambda app: [{"phrase": "hey home", "agent": "household"}])
    monkeypatch.setattr(wake_tune, "status", lambda phrases: [{**p, "threshold": 0.5} for p in phrases])
    routes = [("POST", "/api/v2/voice-learn/wake/reset", vl.handle_wake_reset),
              ("GET", "/api/v2/voice-learn/wake", vl.handle_wake)]
    assert hh.SPEAKER_HOUSEHOLD == hh.FIRST
    assert hit(routes, ANN, "POST", "/api/v2/voice-learn/wake/reset")[0] == 200
    assert hit(routes, GARY, "POST", "/api/v2/voice-learn/wake/reset")[0] == 200
    for user in (SAM, BOB, TOM):
        assert hit(routes, user, "POST", "/api/v2/voice-learn/wake/reset")[0] == 403, user
    assert len(resets) == 2
    tuning = lambda user: hit(routes, user, "GET", "/api/v2/voice-learn/wake")[1]  # noqa: E731
    assert tuning(ANN)["admin"] and tuning(ANN)["household_name"] == "Household" and tuning(GARY)["admin"]
    assert not tuning(SAM)["admin"] and "threshold" not in tuning(SAM)["phrases"][0]
    # The speaker configured to the Rivers: its tuning is now the Rivers' admin's.
    hh.write(two.env, {**hh.read(two.env), "speaker": "rivers"})
    assert tuning(SAM)["admin"] and tuning(SAM)["household_name"] == "The Rivers" and not tuning(ANN)["admin"]
    assert hit(routes, ANN, "POST", "/api/v2/voice-learn/wake/reset")[0] == 403
    assert hit(routes, SAM, "POST", "/api/v2/voice-learn/wake/reset")[0] == 200
    _households_file(two.env)

    class Print:
        state, speaker_samples = "learning", [1, 2]

        def progress(self, fa=0):
            return {"labelled": 3, "days": 1, "window": 0, "hits": 0, "held": 0}
    monkeypatch.setattr(vi, "load_prints", lambda: {u: Print() for u in ("ann", "bob", "sam")})
    monkeypatch.setattr(vi, "false_accepts", lambda prints, u: 0)
    monkeypatch.setattr(vi, "display_name", lambda u: u)
    routes = [("GET", "/api/v2/voiceprint/people", vi.handle_people)]
    shown = lambda user: {r["username"]: "labelled" in r for r in hit(routes, user, "GET", "/api/v2/voiceprint/people")[1]["people"]}  # noqa: E731
    # The list: the viewer's own household (and those they manage); whoever manages Logos: everyone.
    assert shown(ANN) == {"ann": True, "bob": True}
    assert shown(SAM) == {"sam": True}
    assert shown(BOB) == {"ann": False, "bob": False}
    assert shown(TOM) == {"sam": False}
    assert shown(GARY) == {"ann": True, "bob": True, "sam": True}
    people = lambda user: hit(routes, user, "GET", "/api/v2/voiceprint/people")[1]  # noqa: E731
    # Whoever manages Logos sees which household each one is in; someone who sees one household is not told.
    assert {r["username"]: r.get("household") for r in people(GARY)["people"]} == {"ann": "Household", "bob": "Household", "sam": "The Rivers"}
    assert all("household" not in r for r in people(ANN)["people"]) and people(ANN)["admin"] and people(SAM)["admin"]
    assert not people(BOB)["admin"] and not people(TOM)["admin"]
    # A household admin of the Rivers who lives in the first household: both households listed, numbers for the Rivers.
    _households_file(two.env, {"household": [], "rivers": ["sam", "bob"]})
    assert shown(BOB) == {"ann": False, "bob": False, "sam": True}
    assert {r["username"]: r.get("household") for r in people(BOB)["people"]} == {"ann": "Household", "bob": "Household", "sam": "The Rivers"}
    assert people(BOB)["admin"]


def test_every_agent_of_their_household_and_no_other(two, monkeypatch):
    from gateway import activity_history as ah, agent_figures, agent_settings_api as asa, dashboard_api as d, http_api, skills_library as sl

    async def unread(app, runtime, name):
        return None, None
    monkeypatch.setattr(ah, "refresh", unread)
    routes = [("GET", "/api/v2/agents/{name}/power", asa.handle_power),
              ("GET", "/api/v2/agents/{name}/timeline", d.handle_timeline),
              ("GET", "/api/v2/agents/{name}/figures", agent_figures.handle_figures),
              ("POST", "/api/chat", http_api._handle_chat)]
    monkeypatch.setattr(agent_figures, "figures", lambda app, runtime, name: {"vault_files": 3})
    # Stop and start (its settings pages share the same check): the household's agents; another's is not there (404).
    for user, name, status, power in ((ANN, "bob", 200, True), (ANN, "household", 200, True), (ANN, "sam", 404, None),
                                      (ANN, "household-rivers", 404, None), (ANN, "gary", 404, None),
                                      (SAM, "tom", 200, True), (SAM, "ann", 404, None),
                                      (BOB, "ann", 404, None), (BOB, "household", 200, True),   # one of its owners
                                      (GARY, "sam", 200, True)):
        s, out = hit(routes, user, "GET", f"/api/v2/agents/{name}/power")
        assert s == status, (user["username"], name)
        if power is not None:
            assert out["can_power"] is power, (user["username"], name)
    # The activity timeline.
    s, out = hit(routes, ANN, "GET", "/api/v2/agents/bob/timeline")
    assert s == 200 and out["admin_view"] and {a["name"] for a in out["agents"]} == {"ann", "bob", "household"}
    assert hit(routes, ANN, "GET", "/api/v2/agents/sam/timeline")[0] == 404
    assert hit(routes, TOM, "GET", "/api/v2/agents/sam/timeline")[0] == 404
    assert hit(routes, GARY, "GET", "/api/v2/agents/sam/timeline")[0] == 200
    # The agent at a glance (7 Dec): whoever may see its activity.
    assert hit(routes, ANN, "GET", "/api/v2/agents/bob/figures") == (200, {"vault_files": 3})
    assert hit(routes, ANN, "GET", "/api/v2/agents/sam/figures")[0] == 404 and hit(routes, TOM, "GET", "/api/v2/agents/sam/figures")[0] == 404
    # Chat with a private agent: past the check is "message is required" (400); refused is "not found" (404).
    monkeypatch.setattr(http_api.auth_db, "get_agent", lambda i: {"name": i, "shared": False, "creator_id": f"u-{i}"})
    chat = lambda user, agent: hit(routes, user, "POST", "/api/chat", {"agent_id": agent, "message": ""})[0]  # noqa: E731
    assert chat(ANN, "bob") == 400 and chat(ANN, "sam") == 404 and chat(ANN, "gary") == 404
    assert chat(SAM, "tom") == 400 and chat(SAM, "bob") == 404
    assert chat(BOB, "ann") == 404 and chat(GARY, "sam") == 400
    # The skills page's agents.
    req = lambda: make_mocked_request("GET", "/", app=web.Application())     # noqa: E731
    seen = lambda user: set(asyncio.run(sl._agents(req(), user)))            # noqa: E731
    assert seen(ANN) == {"ann", "bob", "household"} and seen(SAM) == {"sam", "tom", "household-rivers"}
    assert seen(BOB) == {"bob", "household"} and seen(GARY) == set(HH_AGENTS)


def test_house_rules_are_their_households_admins_only(two, monkeypatch):
    from gateway import agent_settings_api as asa, house_rules as R, house_rules_api as hra
    from gateway.auth.middleware import require_admin
    two.runtime.soul_text = lambda a: "<!-- /logos:name -->\n## Facts\n\nCheck them.\n"
    two.runtime.get = lambda vol, rel: "Likes tea\n§\nBRAIN INDEX\n- x" if rel.endswith("MEMORY.md") else ""
    told = []

    async def tell(app, runtime, name, owners, user, changed=None, action=""):
        told.append((name, user["username"], changed))
    monkeypatch.setattr(asa, "tell_people", tell)
    monkeypatch.setattr(asa, "_soul_most", lambda *a: 100_000)
    guard = require_admin("agents_all", household=hra._hid)
    path = "/api/v2/households/{hid}/rules"
    routes = [("GET", path, guard(hra.handle_rules)), ("PUT", path, guard(hra.handle_rules)),
              ("GET", "/api/v2/agents/{name}/settings/rules", hra.handle_agent_rules)]
    ours, theirs = path.format(hid="household"), path.format(hid="rivers")
    for user, url, status in ((ANN, ours, 200), (ANN, theirs, 403), (SAM, theirs, 200), (SAM, ours, 403), (BOB, ours, 403),
                              (GARY, ours, 200), (GARY, theirs, 200), (GARY, path.format(hid="nope"), 404)):
        assert hit(routes, user, "GET", url)[0] == status, (user["username"], url)
        if status != 200:
            assert hit(routes, user, "PUT", url, {"text": "x"})[0] == status, (user["username"], url)
    assert not told and not R.path(two.env).exists()
    s, out = hit(routes, ANN, "PUT", ours, {"text": "Be brief.", "version": ""})
    assert s == 200 and out["house"]["text"] == "Be brief." and out["house"]["by_name"] == "Ann"
    assert [(a["name"], a["pending"]) for a in out["agents"]] == [("household", True), ("ann", True), ("bob", True)]
    assert out["topics"] == [{"title": "Facts", "text": "Check them.", "agents": ["household", "ann", "bob"]}]
    assert told == [(n, "ann", ["house_rules"]) for n in ("household", "ann", "bob")]
    assert hit(routes, SAM, "GET", theirs)[1]["house"]["text"] == ""                    # never another household's
    assert hit(routes, ANN, "PUT", ours, {"text": "Other.", "version": ""})[0] == 400       # written from an old copy
    # One agent's: its admin reads the rules, only its own people its notes.
    one = "/api/v2/agents/bob/settings/rules"
    assert "memory" not in hit(routes, ANN, "GET", one)[1] and hit(routes, ANN, "GET", one)[0] == 200
    assert hit(routes, BOB, "GET", one)[1]["memory"][0] == "Likes tea" and "BRAIN INDEX" not in str(hit(routes, BOB, "GET", one)[1])
    assert hit(routes, SAM, "GET", one)[0] == 404 and "memory" not in hit(routes, GARY, "GET", one)[1]


def test_skills_a_household_admin_takes_out_only_their_households(two):
    from gateway import skills_library as sl
    out = []
    lib = types.SimpleNamespace(get=lambda sid: {"id": sid, "name": "x", "from_agent": sid.split("-")[0], "shared_by": sid.split("-")[0]},
                                unshare=lambda sid: out.append(sid), adopt=lambda home_of: 0)
    routes = [("POST", "/api/v2/skills/library/{id}/unshare", sl.handle_unshare)]
    go = lambda user, sid: hit(routes, user, "POST", f"/api/v2/skills/library/{sid}/unshare", items={"skills_library": lib})[0]  # noqa: E731
    assert go(ANN, "bob-1") == 200 and go(ANN, "household-2") == 200
    assert go(ANN, "sam-3") == 404 and go(ANN, "gary-4") == 404           # another household's: not even there
    assert go(TOM, "sam-5") == 403 and go(SAM, "tom-6") == 200 and go(GARY, "sam-7") == 200
    assert out == ["bob-1", "household-2", "tom-6", "sam-7"]


SKILL_TEXT = "---\nname: bin-day\ndescription: Which bin goes out.\n---\n# Bins\n\nCheck the council page.\n"


def test_the_skills_library_is_each_households_own(two, monkeypatch, tmp_path):
    """Several households on one Logos: a shared skill is its household's (the sharer's); another household's people and
    agents neither list, read, find nor take it; whoever manages Logos sees every one, with its household."""
    from gateway import alert_text, permission_table, skills_library as sl
    from gateway.web_service import Filter
    lib = sl.Library(tmp_path / "skills-library.json")
    items = {"skills_library": lib}
    monkeypatch.setattr(sl, "privacy_filter", lambda rt, now=0.0: Filter([]))
    monkeypatch.setattr(sl, "skills_of", lambda rt, n, now=0.0, fresh=False: [])
    monkeypatch.setattr(alert_text, "key", lambda env=None: b"k")
    monkeypatch.setattr(permission_table, "level_of", lambda env, agent, cell: "full")
    two.runtime.runner = types.SimpleNamespace(run=lambda argv: types.SimpleNamespace(returncode=1))
    routes = [("POST", "/api/v2/skills/share", sl.handle_share), ("GET", "/api/v2/skills", sl.handle_list),
              ("GET", "/api/v2/skills/library/{id}", sl.handle_library_text),
              ("POST", "/api/v2/skills/library/{id}/unshare", sl.handle_unshare), ("POST", sl.AGENT_PATH, sl.handle_agent)]
    share = lambda user, agent: hit(routes, user, "POST", "/api/v2/skills/share", {"agent": agent, "name": "bin-day", "text": SKILL_TEXT}, items)  # noqa: E731
    s, ann = share(BOB, "bob")
    assert s == 200 and lib._load()[ann["id"]]["household"] == "household"
    s, sam = share(TOM, "tom")
    assert s == 200 and lib._load()[sam["id"]]["household"] == "rivers"
    listed = lambda user: {e["id"]: e for e in hit(routes, user, "GET", "/api/v2/skills", items=items)[1]["library"]}  # noqa: E731
    assert set(listed(ANN)) == {ann["id"]} and set(listed(SAM)) == {sam["id"]}
    assert hit(routes, ANN, "GET", "/api/v2/skills?brief=1", items=items)[1] == {"library": 1}
    every = listed(GARY)
    assert set(every) == {ann["id"], sam["id"]} and every[sam["id"]]["household_name"] == "The Rivers"
    assert "household_name" not in listed(ANN)[ann["id"]]                 # one household on show: not said
    text = lambda user, sid: hit(routes, user, "GET", f"/api/v2/skills/library/{sid}", items=items)[0]  # noqa: E731
    assert text(ANN, ann["id"]) == 200 and text(SAM, ann["id"]) == 404 and text(TOM, ann["id"]) == 404
    assert text(GARY, ann["id"]) == 200 and text(TOM, sam["id"]) == 200
    # The agents: each finds and takes only its own household's.
    tok = lambda a: sl.token_for(a, key=b"k")                             # noqa: E731
    ask = lambda agent, **b: hit(routes, GARY, "POST", sl.AGENT_PATH, {"agent": agent, "token": tok(agent), **b}, items)  # noqa: E731
    assert [x["id"] for x in ask("sam", action="search", query="bin")[1]["skills"]] == [sam["id"]]
    assert [x["id"] for x in ask("household", action="search", query="bin")[1]["skills"]] == [ann["id"]]
    assert ask("sam", action="take", id=ann["id"])[0] == 404 and ask("ann", action="take", id=ann["id"])[0] == 200
    assert ask("household-rivers", action="take", id=sam["id"])[0] == 200
    # Taking one out: another household's is not there for them.
    assert hit(routes, SAM, "POST", f"/api/v2/skills/library/{ann['id']}/unshare", items=items)[0] == 404
    assert hit(routes, ANN, "POST", f"/api/v2/skills/library/{ann['id']}/unshare", items=items)[0] == 200


def test_skills_shared_before_belong_to_their_sharers_household(two, tmp_path):
    """The migration: a skill shared before households had libraries of their own goes to its sharer's household,
    written once, on first use."""
    from gateway import skills_library as sl
    lib = sl.Library(tmp_path / "skills-library.json")
    lib.share(agent="bob", skill="bin-day", text=SKILL_TEXT, by="bob", now=1)
    lib.share(agent="tom", skill="piano", text=SKILL_TEXT.replace("bin-day", "piano"), by="tom", now=2)
    lib.share(agent="gary", skill="plants", text=SKILL_TEXT.replace("bin-day", "plants"), by="gary", now=3)
    assert all("household" not in e for e in lib._load().values())          # as written before 4 Dec
    routes = [("GET", "/api/v2/skills", sl.handle_list)]
    got = hit(routes, ANN, "GET", "/api/v2/skills?brief=1", items={"skills_library": lib})[1]
    assert got == {"library": 1}
    homes = {e["skill"]: e["household"] for e in lib._load().values()}
    assert homes == {"bin-day": "household", "piano": "rivers", "plants": ""}    # Gary is in no household
    before = lib.file.stat().st_mtime_ns
    hit(routes, SAM, "GET", "/api/v2/skills?brief=1", items={"skills_library": lib})
    assert lib.file.stat().st_mtime_ns == before                                 # once only


def _words_app(monkeypatch, recs=()):
    from gateway import household_words_api as hwa
    monkeypatch.setattr(hwa, "gather", lambda runtime, *a, **k: [dict(r) for r in recs])

    async def no_sync(app):
        return None
    monkeypatch.setattr(hwa, "sync_now", no_sync)
    return {"household_names": {}, "household_words_sent": {}}


def test_household_words_are_each_households_own(two, monkeypatch):
    """Two households: each has its own list (the first's is the file it always was), edited by its own people; whoever
    manages Logos (or a household's admin) may open another's; the names known automatically are each household's."""
    from gateway import household_words as hw, household_words_api as hwa
    recs = [{"name": "Melody", "from": "birthday", "homes": ["household"]}, {"name": "Carnac", "from": "place", "homes": ["rivers"]}]
    items = _words_app(monkeypatch, recs)
    routes = [("GET", hwa.PATH, hwa.handle_get), ("PUT", hwa.PATH, hwa.handle_put), ("GET", hwa.PATH + "/names", hwa.handle_names),
              ("POST", hwa.PATH + "/fix", hwa.handle_fix)]
    s, out = hit(routes, BOB, "PUT", hwa.PATH, {"words": [{"word": "Zoé", "heard_as": ["Zoey"]}]}, items)
    assert s == 200 and out["household"] == "household" and out["household_name"] == "Household" and "households" in out
    assert hw.load(hw.path(two.env)) == [{"word": "Zoé", "heard_as": ["Zoey"]}]              # the first's: the old file
    s, out = hit(routes, TOM, "PUT", hwa.PATH, {"words": [{"word": "Quill", "heard_as": ["Quil"]}]}, items)
    assert s == 200 and out["household"] == "rivers"
    assert hw.load(hw.path(two.env, "rivers")) == [{"word": "Quill", "heard_as": ["Quil"]}]
    assert hw.path(two.env, "rivers").name == "household-words-rivers.json"
    words = lambda user, q="": [e["word"] for e in hit(routes, user, "GET", hwa.PATH + q, items=items)[1]["words"]]  # noqa: E731
    assert words(ANN) == ["Zoé", "Ann", "Bob"] and words(SAM) == ["Quill", "Sam", "Tom"]    # each its own people
    # Another household's list: only for whoever manages Logos or that household's admin.
    assert hit(routes, ANN, "GET", hwa.PATH + "?household=rivers", items=items)[0] == 403
    assert hit(routes, ANN, "PUT", hwa.PATH + "?household=rivers", {"words": []}, items)[0] == 403
    assert words(GARY, "?household=rivers")[0] == "Quill"
    got = hit(routes, GARY, "GET", hwa.PATH, items=items)[1]                                # in no household: the first
    assert got["household"] == "household" and [c["id"] for c in got["households"]] == ["household", "rivers"]
    assert hit(routes, ANN, "GET", hwa.PATH, items=items)[1]["households"] == []             # one to choose: no choice
    # Names known automatically: each household's.
    names = lambda user: [n["name"] for n in hit(routes, user, "GET", hwa.PATH + "/names", items=items)[1]["names"]]  # noqa: E731
    assert names(ANN) == ["Melody"] and names(TOM) == ["Carnac"]
    # The chat's Always: the person's own household's list.
    s, _ = hit(routes, SAM, "POST", hwa.PATH + "/fix", {"heard": "Karnak", "word": "Carnac"}, items)
    assert s == 200 and [e["word"] for e in hw.load(hw.path(two.env, "rivers"))][0] == "Carnac"
    assert "Carnac" not in [e["word"] for e in hw.load(hw.path(two.env))]
    # Someone in no household, where there are households: no list.
    hh.write(two.env, {**hh.read(two.env), "people": {**hh.read(two.env)["people"], "bob": ""}})
    s, out = hit(routes, BOB, "GET", hwa.PATH, items=items)
    assert s == 403 and out["error"] == "no_household"


def test_household_words_go_to_each_households_speech_to_text_and_agents(two, monkeypatch):
    from gateway import household_words as hw, household_words_api as hwa, web_host
    hw.save(hw.path(two.env), [{"word": "Zoé", "heard_as": ["Zoey"]}])
    hw.save(hw.path(two.env, "rivers"), [{"word": "Quill", "heard_as": ["Quil"]}])
    puts, stt, voice = [], [], []
    two.runtime.put = lambda vol, rel, body, mode="0640": puts.append((vol, json.loads(body)["text"]))
    recs = [{"name": "Melody", "from": "birthday", "homes": ["household"]}, {"name": "Carnac", "from": "place", "homes": ["rivers"]}]
    sync = lambda **k: hwa.sync(two.runtime, {}, two.env, stt_send=lambda e, n: stt.append(([x["word"] for x in e], list(n))),  # noqa: E731
                                voice_write=lambda e, n, **extra: voice.append((e, n, extra)) or True,
                                agent_volume=lambda v: True, names=recs, **k)
    done = sync()
    assert done["households"] == 2
    assert stt[-1] == (["Zoé", "Ann", "Bob"], ["Melody"])                     # the speaker: its household's (the first)
    notes = dict(puts)
    assert "Zoé" in notes["logos-home-ann"] and "Quill" not in notes["logos-home-ann"]
    assert "Quill" in notes["logos-home-sam"] and "Zoé" not in notes["logos-home-sam"]
    assert "Quill" in notes["logos-home-household-rivers"] and "Zoé" in notes["logos-home-household"]
    assert notes["logos-home-gary"] == ""                                       # Gary's agent: in no household
    top, names, extra = voice[-1]
    assert [e["word"] for e in top][0] == "Zoé" and names == ["Melody"]
    assert extra["agents"]["sam"] == "rivers" and extra["agents"]["bob"] == "household" and "gary" not in extra["agents"]
    assert [e["word"] for e in extra["households"]["rivers"]["words"]][0] == "Quill" and extra["households"]["rivers"]["names"] == ["Carnac"]
    # The speaker configured to the Rivers: it gets theirs.
    sync(speaker="rivers")
    assert stt[-1] == (["Quill", "Sam", "Tom"], ["Carnac"])
    # The voice service's file: each agent's voice notes put right with its own household's words.
    f = two.env["HOME"] + "/words.json"
    with open(f, "w") as out:
        json.dump({"words": top, "names": names, **extra}, out)
    w = hw.Watched(f)
    assert [e["word"] for e in w.entries(agent="sam")][0] == "Quill" and w.names(agent="sam") == ["Carnac"]
    assert [e["word"] for e in w.entries(agent="ann")][0] == "Zoé" and [e["word"] for e in w.entries()][0] == "Zoé"
    # The web reader's filter is one for the whole install: every household's private words.
    private = lambda: set(sum(web_host.household_names(two.runtime, gather=lambda rt: recs), []))  # noqa: E731
    hw.save(hw.path(two.env, "rivers"), [{"word": "Ysolde", "heard_as": []}])    # "Quill" is a common word: never private
    assert {"Zoé", "Ysolde", "Melody"} <= private()
    hw.save(hw.path(two.env, "rivers"), hw.load(hw.path(two.env, "rivers")), ["Melody"])   # left out by another household
    assert "Melody" in private()
    hw.save(hw.path(two.env), hw.load(hw.path(two.env)), ["Melody"])                         # by its own: left out
    assert "Melody" not in private()


def test_household_words_one_household_as_before(tmp_path, monkeypatch):
    """An install as it is today (no households file, one household agent): its list is the file it always was, and
    the speaker, the voice service and every agent get it, as before."""
    from gateway import agent_chat, dashboard_api, household_words as hw, household_words_api as hwa
    import gateway.auth.db as auth_db
    env = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    agents = {n: copy.deepcopy(HH_AGENTS[n]) for n in ("ann", "bob", "household")}
    runtime = types.SimpleNamespace(defined=lambda: list(agents), load=lambda n, settings=True: copy.deepcopy(agents[n]), env=env,
                                    put=lambda *a, **k: None)
    monkeypatch.setattr(agent_chat, "runtime_of", lambda backend: runtime)
    monkeypatch.setattr(dashboard_api, "_user", lambda request: dict(USERS[request["current_user"]["sub"]]))
    monkeypatch.setattr(auth_db, "list_users", lambda **k: ([{**u, "status": "active"} for u in (ANN, BOB)], 2))
    monkeypatch.setattr(auth_db, "write_audit_log", lambda *a, **k: None)
    hw.save(hw.path(env), [{"word": "Zoé", "heard_as": ["Zoey"]}], ["Melody"])               # the list as it is on disk
    items = _words_app(monkeypatch)
    routes = [("GET", hwa.PATH, hwa.handle_get)]
    got = hit(routes, BOB, "GET", hwa.PATH, items=items)[1]
    assert [e["word"] for e in got["words"]] == ["Zoé", "Ann", "Bob"] and got["households"] == []
    stt, voice = [], []
    hwa.sync(runtime, {}, env, stt_send=lambda e, n: stt.append(e), voice_write=lambda e, n, **x: voice.append((e, x)) or True,
             agent_volume=lambda v: True, names=[])
    assert [e["word"] for e in stt[0]] == ["Zoé", "Ann", "Bob"] and [e["word"] for e in voice[0][0]] == ["Zoé", "Ann", "Bob"]
    assert hw.load_excluded(hw.path(env)) == ["Melody"] and sorted(p.name for p in (tmp_path / "config" / "logos").iterdir()) == ["household-words.json"]


def test_sites_a_household_admin_sees_and_takes_back_their_households(two):
    from gateway import network_api as net_api
    revoked = []
    net = types.SimpleNamespace(runtime=two.runtime, _definition=lambda n: copy.deepcopy(HH_AGENTS.get(n)),
                                allowed=lambda: {}, pending=lambda: [],
                                revoke=lambda name, host, port, u, uid: (revoked.append(name) or 200, {"ok": True}))
    routes = [("GET", "/api/v2/network", net_api.handle_list),
              ("POST", "/api/v2/network/agents/{agent}/remove", net_api.handle_remove)]
    items = {"network_approvals": net}
    listed = lambda user: {a["name"] for a in hit(routes, user, "GET", "/api/v2/network", items=items)[1]["agents"]}  # noqa: E731
    assert listed(ANN) == {"ann", "bob", "household"} and listed(SAM) == {"sam", "tom", "household-rivers"}
    assert listed(BOB) == {"bob", "household"} and listed(GARY) == set(HH_AGENTS)
    rm = lambda user, a: hit(routes, user, "POST", f"/api/v2/network/agents/{a}/remove", {"host": "example.org", "port": 443}, items)[0]  # noqa: E731
    assert rm(ANN, "bob") == 200 and rm(ANN, "sam") == 403 and rm(ANN, "gary") == 403
    assert rm(BOB, "ann") == 403 and rm(SAM, "household-rivers") == 200 and rm(GARY, "tom") == 200
    assert revoked == ["bob", "household-rivers", "tom"]


def test_advisor_budgets_of_their_households_people(two, monkeypatch):
    from gateway import dashboard_api as d
    calls = []
    monkeypatch.setattr(d, "_advisor", lambda request: (object(), "t"))
    monkeypatch.setattr(d, "_advisor_call", lambda host, token, method, path, body=None: (calls.append(path) or 200, {}))
    routes = [("GET", "/api/v2/advisor", d.handle_advisor),
              ("POST", "/api/v2/advisor-budget/{person}/{action}", d.handle_advisor_budget)]
    log = lambda user, person: hit(routes, user, "GET", f"/api/v2/advisor?person={person}")[0]  # noqa: E731
    budget = lambda user, person: hit(routes, user, "POST", f"/api/v2/advisor-budget/{person}/raise", {"dollars": 5})[0]  # noqa: E731
    assert log(ANN, "bob") == 200 and log(ANN, "sam") == 403 and log(ANN, "gary") == 403
    assert log(BOB, "ann") == 403 and log(SAM, "tom") == 200 and log(GARY, "sam") == 200
    assert budget(ANN, "bob") == 200 and budget(ANN, "tom") == 403 and budget(TOM, "sam") == 403
    assert budget(ANN, "ann") == 200                     # a household admin's own budget too (decided 4 Dec)
    assert budget(BOB, "bob") == 403 and budget(BOB, "ann") == 403   # a member: not even their own
    assert budget(GARY, "gary") == 200 and budget(SAM, "tom") == 200
    assert calls == ["/approvals/bob", "/approvals/tom", "/approvals/sam", "/approvals/bob/budget/raise",
                     "/approvals/ann/budget/raise", "/approvals/gary/budget/raise", "/approvals/tom/budget/raise"]
    # Their own page: everyone's figures (asked for with ?everyone=1), kept to the people they may change.
    everyone = {p: {"budget": {}} for p in ("ann", "bob", "sam", "tom", "gary")}
    monkeypatch.setattr(d, "_advisor_call", lambda host, token, method, path, body=None:
                        (calls.append(path) or 200, {"everyone": dict(everyone)}))
    seen = lambda user: hit(routes, user, "GET", "/api/v2/advisor")[1]["everyone"]  # noqa: E731
    assert set(seen(ANN)) == {"ann", "bob"} and set(seen(SAM)) == {"sam", "tom"} and seen(BOB) is None
    assert set(seen(GARY)) == set(everyone) and calls[-1] == "/approvals/gary?everyone=1"


def test_people_screen_its_households_admin_only(two, monkeypatch):
    """People (4 Dec): whoever manages Logos sees everyone; a household admin their own household's people and agents,
    and their pages only; a plain member nothing (the names they need: GET /api/v2/me/people)."""
    from gateway import people_api as pa
    import gateway.auth.db as auth_db
    by_name = {u["username"]: u for u in USERS.values()}
    monkeypatch.setattr(auth_db, "get_user_by_username", lambda n: {**by_name[n], "status": "active", "email": f"{n}@example.org"}
                        if n in by_name else None)
    monkeypatch.setattr(auth_db, "latest_invite", lambda uid: None)
    routes = [("GET", "/api/v2/people", pa.require_admin("people_view")(pa.handle_people)),
              ("GET", "/api/v2/people/{username}", pa.require_admin("people_view", household=pa._person_household)(pa.handle_person)),
              ("GET", "/api/v2/me/people", pa.handle_names)]
    items = {"people_factory": lambda: None}
    listed = lambda user: hit(routes, user, "GET", "/api/v2/people", items=items)  # noqa: E731
    page = lambda user, who: hit(routes, user, "GET", f"/api/v2/people/{who}", items=items)[0]  # noqa: E731
    s, out = listed(GARY)
    assert s == 200 and {p["username"] for p in out["people"]} == {"gary", "ann", "bob", "sam", "tom"} and "offers" in out
    s, out = listed(ANN)                                          # household admin of the first household
    assert s == 200 and {p["username"] for p in out["people"]} == {"ann", "bob"} and out["is_admin"] is False
    assert {a["name"] for a in out["agents"]} == {"ann", "bob", "household"}
    assert "invited" not in out and "removed" not in out and "offers" not in out
    s, out = listed(SAM)
    assert s == 200 and {p["username"] for p in out["people"]} == {"sam", "tom"}
    assert {a["name"] for a in out["agents"]} == {"sam", "tom", "household-rivers"}
    assert listed(BOB)[0] == 403 and listed(TOM)[0] == 403        # plain members
    assert page(ANN, "bob") == 200 and page(ANN, "ann") == 200    # their household (themselves too)
    assert page(ANN, "sam") == 403 and page(ANN, "gary") == 403   # another household, or none
    assert page(SAM, "tom") == 200 and page(SAM, "bob") == 403
    assert page(BOB, "bob") == 403 and page(BOB, "ann") == 403    # a member: not even their own
    assert page(GARY, "tom") == 200 and page(GARY, "gary") == 200
    s, out = hit(routes, ANN, "GET", "/api/v2/people/bob", items=items)
    assert "email" not in out and "steps" not in out and "removable" not in out     # whoever manages Logos's alone
    s, out = hit(routes, TOM, "GET", "/api/v2/me/people", items=items)
    assert s == 200 and {p["username"] for p in out["people"]} == {"sam", "tom"}


def test_homelab_answers_are_whoever_manages_logoss_only(two):
    """homelab_approve is a Logos capability (4 Dec), as the approvers are Logos admins: a household admin who is somehow
    listed as an approver is still refused, and sees nothing of it."""
    import time
    from gateway import homelab_gate as hg, households_api as ha
    assert rbac.ADMIN["homelab_approve"].scope == rbac.LOGOS
    now = time.time()
    hg.save(two.env, {"requests": {
        "r1": {"id": "r1", "agent": "household", "action": "a", "label": "Restart", "ts": now, "approvers": ["ann", "gary"]},
        "r2": {"id": "r2", "agent": "household-rivers", "action": "a", "label": "Restart", "ts": now, "approvers": ["sam", "gary"]},
        "r3": {"id": "r3", "agent": "household-rivers", "action": "a", "label": "Restart", "ts": now, "approvers": ["ann"]}},
        "log": []})
    decide = lambda user, rid: hg.decide(two.env, rid, "deny", user, where=ha.where_sync(two.runtime, user))[0]  # noqa: E731
    seen = lambda user: {i["rid"] for i in hg.notification_items(two.env, user, {}, now, now - 60,     # noqa: E731
                                                                 where=ha.where_sync(two.runtime, user)) if i.get("rid")}
    assert seen(ANN) == set() and seen(SAM) == set() and seen(BOB) == set()
    assert seen(GARY) == {"r1", "r2"}                                     # the ones he is an approver of
    assert decide(ANN, "r1") == 403 and decide(SAM, "r2") == 403          # household admins: never
    assert decide(BOB, "r1") == 403
    assert decide(GARY, "r3") == 403                                      # not one of its approvers
    assert decide(GARY, "r1") == 200 and decide(GARY, "r2") == 200


def test_household_admin_from_the_persons_page_their_household_only(two, monkeypatch):
    """People › a person (4 Dec): a household admin makes a person of their own household its admin, or no longer; never
    one of another household; a member never; whoever manages Logos anyone in a household. Role and password are
    Logos capabilities (refused to a household admin by test_every_logos_route_refuses_a_household_admin)."""
    from gateway import account_notices as an, people_api as pa
    import gateway.auth.db as auth_db
    by_name = {u["username"]: u for u in USERS.values()}
    monkeypatch.setattr(auth_db, "get_user_by_username", lambda n: {**by_name[n], "status": "active", "email": f"{n}@example.org"}
                        if n in by_name else None)
    monkeypatch.setattr(auth_db, "latest_invite", lambda uid: None)
    put = pa.require_admin("household_admins", household=pa._person_household)(pa.handle_household_admin)
    routes = [("PUT", "/api/v2/people/{username}/household-admin", put),
              ("GET", "/api/v2/people/{username}", pa.require_admin("people_view", household=pa._person_household)(pa.handle_person))]
    items = {"people_factory": lambda: None}
    go = lambda user, who, on=True: hit(routes, user, "PUT", f"/api/v2/people/{who}/household-admin", {"on": on}, items)[0]  # noqa: E731
    assert go(ANN, "bob") == 200 and rbac.household_admin_of(BOB) == ["household"]
    assert go(ANN, "tom") == 403 and go(ANN, "gary") == 403          # another household, or none
    assert go(BOB, "ann", False) == 200 and rbac.household_admin_of(ANN) == []   # Bob is one now: Ann no longer
    assert go(TOM, "sam", False) == 403 and go(ANN, "bob") == 403     # members (Ann is one again only if made so)
    assert go(SAM, "tom") == 200 and go(SAM, "bob", False) == 403
    assert go(GARY, "tom", False) == 200 and go(GARY, "gary") == 409  # Gary is in no household
    assert [n["title"] for n in an.notifications_for("bob", env=two.env)] == ["Ann made you the household admin of Household"]
    assert [n["title"] for n in an.notifications_for("ann", env=two.env)] == [
        "Bob made you no longer the household admin of Household"]
    # What the page offers each viewer.
    can = lambda user, who: hit(routes, user, "GET", f"/api/v2/people/{who}", items=items)[1]["can"]  # noqa: E731
    assert can(SAM, "tom") == {"role": False, "household_admin": True, "password_reset": False, "household": False}
    assert can(GARY, "tom") == {"role": True, "household_admin": True, "password_reset": True, "household": True}
    assert can(GARY, "gary") == {"role": True, "household_admin": False, "password_reset": False, "household": True}
    # As registered: each route behind its capability.
    app = web.Application()
    pa.register(app)
    guarded = {(r.method, r.resource.canonical): _capability_of(r.handler) for r in app.router.routes()}
    assert guarded[("PUT", "/api/v2/people/{username}/role")] == "roles"
    assert guarded[("POST", "/api/v2/people/{username}/password-reset")] == "password_reset"
    assert guarded[("PUT", "/api/v2/people/{username}/household-admin")] == "household_admins"
    assert rbac.ADMIN["roles"].scope == rbac.ADMIN["password_reset"].scope == rbac.LOGOS
    assert rbac.ADMIN["household_admins"].scope == rbac.HOUSEHOLD


def test_every_household_route_is_tested_with_its_household(app):
    """The routes the registry lists for household capabilities, and how each finds its household: "route" (the
    decorator asks for it) or "handler" (the handler checks it; tested above)."""
    routes = _routes(app)
    how = {}
    for key in HOUSEHOLD_ROUTES:
        h = routes[key].handler
        while h is not None and not hasattr(h, "admin_household"):
            h = getattr(h, "__wrapped__", None)
        how[key] = getattr(h, "admin_household", None)
    assert how == {"PUT /api/v2/permissions": "handler", "PUT /api/v2/speaker/button": "route",
                   "GET /api/v2/house/switches": "route", "PUT /api/v2/house/switches": "route",
                   "POST /api/v2/voice-learn/wake/reset": "route", "POST /api/v2/permissions/restart": "handler",
                   "POST /api/v2/permissions/discard": "handler", "POST /api/v2/permissions/restart/cancel": "handler",
                   "GET /api/v2/people": "handler",
                   "GET /api/v2/households/{hid}/rules": "route", "PUT /api/v2/households/{hid}/rules": "route",
                   "GET /api/v2/people/{username}": "route", "PUT /api/v2/people/{username}/household-admin": "route",
                   "GET /api/v2/speaker/tests": "route", "PUT /api/v2/speaker/tests": "route",     # 7 Dec
                   "POST /api/v2/speaker/tests/clips/delete": "route",
                   "GET /api/v2/speaker/tests/test-mode": "route", "POST /api/v2/speaker/tests/test-mode": "route",   # 13 Dec
                   "GET /api/v2/speaker/tests/clips": "route", "GET /api/v2/speaker/tests/clips/{id}/audio": "route",
                   "DELETE /api/v2/speaker/tests/clips/{id}": "route",
                   "GET /api/v2/voice/speaker-versions": "route",
                   # a household's home connectors: the household from ?household=, or the agent named
                   "GET /api/v2/homelab/connectors": "route", "PUT /api/v2/homelab/more/{id}": "route",
                   "DELETE /api/v2/homelab/spaces/{agent}/{space}": "route"}


def test_home_connectors_are_a_households_own(two):
    """home_connectors is a household capability: a household admin sees their own household's connectors (never
    another's, never where one is or who it signs in as) and chooses which of its agents use a server. Setting one up,
    and what an agent asks to change through one, stay whoever manages Logos's (homelab_approve)."""
    from gateway import home_connectors as hc, homelab_gate as hg, mcp_connectors as mcp
    assert rbac.ADMIN["home_connectors"].scope == rbac.HOUSEHOLD and rbac.ADMIN["homelab_approve"].scope == rbac.LOGOS
    routes = [("GET", "/api/v2/homelab/connectors", hc.handle_view), ("POST", "/api/v2/homelab/more", hc.handle_more),
              ("PUT", "/api/v2/homelab/more/{id}", hc.handle_more_access), ("DELETE", "/api/v2/homelab/more/{id}", hc.handle_more),
              ("POST", "/api/v2/homelab/more/{id}/test", hc.handle_more),
              ("PUT", "/api/v2/homelab/connectors/{name}", hc.handle_setup), ("DELETE", "/api/v2/homelab/connectors/{name}", hc.handle_setup),
              ("DELETE", "/api/v2/homelab/spaces/{agent}/{space}", hc.handle_revoke)]
    view = lambda who, q="": hit(routes, who, "GET", "/api/v2/homelab/connectors" + q)[0]
    assert view(ANN) == 200 and view(ANN, "?household=household") == 200          # her own (the first)
    assert view(ANN, "?household=rivers") == 403 and view(ANN, "?household=nowhere") == 403
    assert view(SAM, "?household=rivers") == 200 and view(SAM) == 403 and view(SAM, "?household=household") == 403
    assert view(BOB) == 403 and view(TOM, "?household=rivers") == 403               # members
    assert view(GARY) == 200 and view(GARY, "?household=rivers") == 200 and view(GARY, "?household=nowhere") == 404
    # Setting up: whoever manages Logos only, in her own household too.
    server = {"name": "Notes", "url": "http://192.168.0.9:9000/mcp", "key": "s3cret"}
    for who, q in ((ANN, ""), (ANN, "?household=rivers"), (SAM, "?household=rivers"), (BOB, "")):
        assert hit(routes, who, "POST", "/api/v2/homelab/more" + q, server)[0] == 403
        assert hit(routes, who, "PUT", "/api/v2/homelab/connectors/jellyseerr" + q, {"url": "http://192.168.0.9:5055", "key": "k"})[0] == 403
        assert hit(routes, who, "DELETE", "/api/v2/homelab/connectors/jellyseerr" + q)[0] == 403
    hc.save_setup(two.env, "jellyseerr", {"url": "http://192.168.0.9:5055", "key": "k"})
    sid = mcp.save_server(hg.household_env(two.env, "household"), None, server)
    assert hit(routes, ANN, "POST", f"/api/v2/homelab/more/{sid}/test")[0] == 403 and hit(routes, ANN, "DELETE", f"/api/v2/homelab/more/{sid}")[0] == 403
    # What she sees: that it is set up, never where; whoever manages Logos sees the address. No key to either.
    s, hers = hit(routes, ANN, "GET", "/api/v2/homelab/connectors")
    s2, his = hit(routes, GARY, "GET", "/api/v2/homelab/connectors")
    assert hers["can_setup"] is False and his["can_setup"] is True
    assert "192.168.0.9" not in json.dumps(hers) and "192.168.0.9:9000" in json.dumps(his) and "192.168.0.9:5055" in json.dumps(his)
    assert "s3cret" not in json.dumps(hers) + json.dumps(his) and [m["name"] for m in hers["more"]] == ["Notes"]
    # Which of her household's agents use the server: hers to choose; its name, address or key are not.
    put = lambda who, body, q="": hit(routes, who, "PUT", f"/api/v2/homelab/more/{sid}" + q, body)[0]
    assert put(ANN, {"access": {"ann": "read"}}) == 200
    assert put(ANN, {"access": {"ann": "read"}, "url": "http://192.168.0.66/mcp"}) == 403 and put(ANN, {"name": "Mine"}) == 403
    assert put(SAM, {"access": {"sam": "read"}}, "?household=household") == 403 and put(BOB, {"access": {"bob": "read"}}) == 403
    assert mcp.load(hg.household_env(two.env, "household"))[sid]["url"] == server["url"]
    # A space is taken from an agent by its own household's admin only (404: it has none; never 403 for her own).
    gone = lambda who, agent: hit(routes, who, "DELETE", f"/api/v2/homelab/spaces/{agent}/abc123")[0]
    assert gone(ANN, "household-rivers") == 403 and gone(SAM, "household") == 403 and gone(SAM, "nobody") == 403
    assert gone(ANN, "household") == 404 and gone(SAM, "household-rivers") == 404


def test_every_logos_route_refuses_a_household_admin(app, two, monkeypatch):
    """As test_every_admin_route_refuses_a_member, signed in as a household admin: every Logos-scoped route refuses."""
    from gateway import dashboard_api
    monkeypatch.setattr(dashboard_api, "_user", lambda request: dict(ANN))
    guarded = {k: r for k, r in _routes(app).items()
               if _capability_of(r.handler) and rbac.ADMIN[_capability_of(r.handler)].scope == rbac.LOGOS}
    assert len(guarded) >= 25

    async def call(key, route):
        method, path = key.split(" ", 1)
        names = re.findall(r"\{(\w+)[^}]*\}", path)
        url = re.sub(r"\{(\w+)[^}]*\}", lambda m: m.group(1), path)
        req = make_mocked_request(method, url, app=app, match_info={n: n for n in names},
                                  headers={"Cookie": "csrf_token=t", "X-CSRF-Token": "t", "Content-Type": "application/json"})
        req["current_user"] = {"sub": ANN["id"], "role": "user"}
        try:
            resp = await route.handler(req)
        except web.HTTPException as e:
            return e.status
        return resp.status

    async def run():
        return {k: await call(k, r) for k, r in sorted(guarded.items())}
    got = asyncio.run(run())
    let_through = {k: s for k, s in got.items() if s not in (401, 403, 404)}
    assert not let_through, f"Logos-only routes that did not refuse a household admin: {let_through}"


# Every check of a household capability says which household it is about. A few lines ask only "whoever manages Logos?"
# for a flag the page shows (the household ones are worked out per row next to them); they are listed here.
_GLOBAL_FLAG_OK = {("gateway/skills_library.py", 'admin = rbac.is_admin(user, "skills_unshare_any")'),
                   ("gateway/network_api.py", 'admin = rbac.is_admin(user, "sites_all")')}


def test_every_household_check_passes_its_household():
    hcaps = "|".join(n for n, c in rbac.ADMIN.items() if c.scope == rbac.HOUSEHOLD)
    call = re.compile(r"is_admin\([^)]*[\"'](" + hcaps + r")[\"']")
    found = []
    for py in GATEWAY.rglob("*.py"):
        if "auth" in py.relative_to(GATEWAY).parts[:1]:
            continue
        lines = py.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if not call.search(line):
                continue
            stmt = line + (lines[i + 1] if i + 1 < len(lines) else "")
            if "household=" in stmt or (str(py.relative_to(ROOT)), line.strip()) in _GLOBAL_FLAG_OK:
                continue
            found.append(f"{py.relative_to(ROOT)}:{i + 1}: {line.strip()}")
    assert not found, "a household capability checked without its household (pass household=...):\n" + "\n".join(found)


def test_restart_and_discard_its_households_admin_only(two, monkeypatch):
    """Settings › Permissions' Restart now and Discard (8fe2156d): the household is the grid's, checked in the handler."""
    from gateway import permission_notices as pn, permission_restart as pr

    async def quiet(*a, **k):
        return None
    monkeypatch.setattr(pn, "tell", quiet)
    routes = [("POST", "/api/v2/permissions/restart", pr.handle_restart),
              ("POST", "/api/v2/permissions/restart/cancel", pr.handle_cancel),          # 7 Dec: stop waiting for idle
              ("POST", "/api/v2/permissions/discard", pr.handle_discard)]
    items = {"permissions_apply": lambda rt: "applied"}
    for path in ("restart", "restart/cancel", "discard"):
        url = f"/api/v2/permissions/{path}"
        s, _ = hit(routes, ANN, "POST", url, {"agent": "sam", "household": "rivers"}, items)
        assert s == 403, path                                 # another household's agent
        s, _ = hit(routes, ANN, "POST", url, {"agent": "sam"}, items)
        assert s == 403, path                                 # not an agent of her household
        s, _ = hit(routes, BOB, "POST", url, {"agent": "bob"}, items)
        assert s == 403, path                                 # a plain member
        s, _ = hit(routes, SAM, "POST", url, {"agent": "bob", "household": "household"}, items)
        assert s == 403, path
    # Her own household's agent with nothing waiting: allowed past the checks.
    assert hit(routes, ANN, "POST", "/api/v2/permissions/restart", {"agent": "bob"}, items)[0] == 409
    assert hit(routes, ANN, "POST", "/api/v2/permissions/restart/cancel", {"agent": "bob"}, items)[0] == 409
    assert hit(routes, ANN, "POST", "/api/v2/permissions/discard", {"agent": "bob"}, items)[0] == 200
    assert hit(routes, GARY, "POST", "/api/v2/permissions/discard", {"agent": "sam", "household": "rivers"}, items)[0] == 200


def test_no_wipe_route_for_anyone(app):
    """4 Dec: "Remove all accounts and start again" is gone: no route, no capability, for admins too."""
    assert not any("/api/setup/wipe" in k for k in _routes(app))
    assert "setup_wipe" not in rbac.ADMIN


# Updates (4 Dec: "household admins should be able to update Logos"): any admin installs what is waiting; going back a
# version and the update's log stay with whoever manages Logos.

@pytest.fixture
def upd(two, monkeypatch):
    """gateway/updates.py with nothing real behind it: no systemd, no git, no logos-deploy."""
    from gateway import updates as u
    started = []
    monkeypatch.setattr(u, "unit_active", lambda: False)
    monkeypatch.setattr(u, "read_status", lambda: {"state": "failed", "before": "1111111", "after": "2222222",
                                                   "by": "Ann", "error": "git: /home/someone/logos is dirty"})
    monkeypatch.setattr(u, "read_output", lambda: ["Updating 1111111..2222222", "  /home/someone/logos/x"])
    monkeypatch.setattr(u, "read_history", lambda limit=5: [{"state": "done", "finished": "2026-12-01T10:00:00Z",
                                                            "before": "1111111", "after": "2222222", "by": "Ann"}])
    monkeypatch.setattr(u, "check_plan", lambda to=None: {"before": "2222222", "after": "3333333",
                                                          "commits": [{"sha": "3333333", "subject": "x"}],
                                                          "plan": {"dashboard": True, "agents": ["ann", "sam"]}})
    monkeypatch.setattr(u, "back_options", lambda history, status, cache=None: {"1111111": {"ok": True}})
    monkeypatch.setattr(u, "back_plan", lambda to: {"after": to, "commits": [], "plan": {}})
    monkeypatch.setattr(u, "start", lambda to=None, by="": started.append((to, by)) or None)
    routes = [("GET", "/api/v2/updates", u.handle_get), ("GET", "/api/v2/updates/back", u.handle_back),
              ("POST", "/api/v2/updates", u.handle_start)]
    return types.SimpleNamespace(routes=routes, started=started, u=u)


def test_any_admin_updates_logos_and_a_member_never(upd):
    go = lambda user, method, path, body=None: hit(upd.routes, user, method, path, body)
    for user in (BOB, TOM):                                    # members: every updates route refuses
        assert go(user, "GET", "/api/v2/updates?check=1")[0] == 403
        assert go(user, "GET", "/api/v2/updates/back?to=1111111")[0] == 403
        assert go(user, "POST", "/api/v2/updates")[0] == 403
    assert upd.started == []
    for user in (ANN, SAM):                                    # a household admin of either household
        s, d = go(user, "GET", "/api/v2/updates?check=1")
        assert s == 200 and d["plan"]["commits"] and d["plan"]["plan"]["agents"] == ["ann", "sam"]   # what restarts
        assert d["history"][0]["by"] == "Ann" and d["status"]["state"] == "failed" and d["status"]["by"] == "Ann"
        assert d["output"] == [] and "back" not in d and d["can_go_back"] is False     # no log, no going back
        assert "/home" not in json.dumps(d) and "manages Logos" in d["status"]["error"]
        assert go(user, "GET", "/api/v2/updates/back?to=1111111")[0] == 403
        s, d = go(user, "POST", "/api/v2/updates", {"to": "1111111"})
        assert s == 403 and "manages Logos" in d["error"]
    assert upd.started == []
    assert go(ANN, "POST", "/api/v2/updates") == (200, {"started": True})
    assert go(SAM, "POST", "/api/v2/updates", {}) == (200, {"started": True})
    assert upd.started == [(None, "Ann"), (None, "Sam")]       # who pressed it goes with the update
    # whoever manages Logos: everything, as before
    s, d = go(GARY, "GET", "/api/v2/updates?check=1")
    assert s == 200 and d["output"] and d["back"] == {"1111111": {"ok": True}} and d["can_go_back"] is True
    assert d["status"]["error"].startswith("git:")
    assert go(GARY, "GET", "/api/v2/updates/back?to=1111111")[0] == 200
    assert go(GARY, "POST", "/api/v2/updates", {"to": "1111111"})[0] == 200
    assert upd.started[-1] == ("1111111", "Gary")


def test_a_household_admin_is_told_plainly_why_logos_cannot_update(upd, monkeypatch):
    """logos-deploy's refusal names files on the server: whoever manages Logos reads it as it is, a household
    admin only that Logos has local changes and who sorts it."""
    u = upd.u
    why = "Tracked files have local changes; commit or discard them first:\n M gateway/example.py"
    monkeypatch.setattr(u, "check_plan", lambda to=None: {"refused": why})
    go = lambda user, method, path, body=None: hit(upd.routes, user, method, path, body)
    for user in (ANN, SAM):
        s, d = go(user, "GET", "/api/v2/updates?check=1&fresh=1")
        assert s == 200 and d["plan"]["refused"] == u.LOCAL_CHANGES and "example.py" not in json.dumps(d)
    s, d = go(GARY, "GET", "/api/v2/updates?check=1&fresh=1")
    assert d["plan"]["refused"] == why
    monkeypatch.setattr(u, "start", lambda to=None, by="": "systemd-run: unit /run/x failed")
    s, d = go(ANN, "POST", "/api/v2/updates")
    assert s == 409 and d["error"] == u.CANNOT_UPDATE
    assert go(GARY, "POST", "/api/v2/updates")[1]["error"].startswith("systemd-run")
    assert u.plain_refusal("An update is already running.") == "An update is already running."
    assert u.plain_refusal("Could not check for updates: timed out") == u.NOT_CHECKED
    assert u.plain_refusal("Local v2 has commits that origin/v2 does not; not updating.") == u.LOCAL_CHANGES

def test_who_started_an_update_is_kept_with_it(upd):
    u = upd.u
    assert u.by_name({"display_name": "Sam\nRivers", "username": "sam"}) == "Sam Rivers"
    assert u.by_name({"username": "sam"}) == "sam" and u.by_name(None) == "" and len(u.by_name({"username": "x" * 200})) == 60
    assert "--setenv=LOGOS_DEPLOY_BY=Sam Rivers" in u.start_argv(None, "Sam Rivers")
    assert not [a for a in u.start_argv() if "LOGOS_DEPLOY_BY" in a]
    assert rbac.ADMIN["updates"].scope == rbac.ADMINS and rbac.ADMIN["updates_back"].scope == rbac.LOGOS


def test_logos_deploy_records_who_started_it(tmp_path, monkeypatch):
    import importlib.machinery, importlib.util
    loader = importlib.machinery.SourceFileLoader("logos_deploy_by", str(ROOT / "scripts" / "logos-deploy"))
    spec = importlib.util.spec_from_loader("logos_deploy_by", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    monkeypatch.setattr(mod, "STATE_DIR", tmp_path)
    monkeypatch.setattr(mod, "STATUS", tmp_path / "deploy-status.json")
    monkeypatch.setattr(mod, "HISTORY", tmp_path / "deploy-history.jsonl")
    monkeypatch.setenv("LOGOS_DEPLOY_BY", "Sam")
    mod.write_status(state="running", step=0)
    mod.remember(state="done", started="a", finished="b", before="1", after="2")
    assert json.loads((tmp_path / "deploy-status.json").read_text())["by"] == "Sam"
    assert json.loads((tmp_path / "deploy-history.jsonl").read_text())["by"] == "Sam"
    monkeypatch.delenv("LOGOS_DEPLOY_BY")                       # from a terminal: no name, as before
    mod.write_status(state="done")
    mod.remember(state="done", started="a", finished="b", before="2", after="3")
    assert "by" not in json.loads((tmp_path / "deploy-status.json").read_text())
    assert "by" not in json.loads((tmp_path / "deploy-history.jsonl").read_text().splitlines()[-1])


def test_the_household_agents_routines_its_household_admin_only(two):
    """household_routines (7 Dec): the household agent's routines are changed by its household's admin (and whoever
    manages Logos); its other people see them, read only; a person's own agent's are still theirs."""
    from gateway import dashboard_api as d
    listing = "\n  ea3114aa4471 [active]\n    Name:      bins\n    Schedule:  0 18 * * 5\n"
    ran = []
    two.runtime.sbx = lambda name, script, input=None: (ran.append((name, script)), listing)[1]
    routes = [("POST", "/api/v2/agents/{name}/jobs/{job}/{action}", d.handle_job_action)]
    pause = lambda user, agent: hit(routes, user, "POST", f"/api/v2/agents/{agent}/jobs/ea3114aa4471/pause")[0]  # noqa: E731
    assert pause(ANN, "household") == 200                      # its household admin
    assert pause(BOB, "household") == 403                      # one of its people, not an admin: read only
    assert pause(SAM, "household") == 404                      # another household's admin: not his to see
    assert pause(TOM, "household-rivers") == 403 and pause(SAM, "household-rivers") == 200
    assert pause(GARY, "household-rivers") == 404              # an agent he is not one of the people of: not there
    assert pause(BOB, "bob") == 200                            # his own agent, as before
    assert [n for n, s in ran if s.endswith("pause ea3114aa4471")] == ["household", "household-rivers", "bob"]
