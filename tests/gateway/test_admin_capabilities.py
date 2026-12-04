"""Admin access is one registry (gateway/auth/rbac.py ADMIN) and every check goes through it.

* Every route marked admin-only (``require_admin``), and every route the registry lists, refuses an
  ordinary member: 401, 403 or 404, as that page always answered.
* No handler compares a role with "admin" itself: it asks ``rbac.is_admin(user, capability)``.
* docs/roles.md lists every capability with its scope.
"""

import asyncio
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
        assert cap.scope in (rbac.LOGOS, rbac.HOUSEHOLD), name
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
