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
    assert d["columns"] == visibility_facts.named(visibility_facts.COLUMNS, [], "Household agent")["columns"]
    named = lambda t: visibility_facts._named(t, "Household agent")                # noqa: E731
    assert [r["id"] for r in d["rows"]] == [r["id"] for r in visibility_facts.ROWS]
    for r, mine in zip(visibility_facts.ROWS, d["rows"]):
        assert set(mine["cells"]) == {c["id"] for c in visibility_facts.COLUMNS}
        for col, c in mine["cells"].items():                       # the page gets the words, not the code references
            if c.get("source") == "settings":                       # worked out from the configuration in force
                assert col in visibility_facts.CONFIG_CELLS.get(r["id"], []), (r["id"], col)
                assert set(c) == {"short", "full", "source", "link"} and c["link"].startswith("#/"), (r["id"], col)
            else:
                assert c == {"short": named(r["cells"][col]["short"]), "full": named(r["cells"][col]["full"])}, (r["id"], col)
    cells = {r["id"]: r["cells"] for r in d["rows"]}
    assert cells["calendar"]["agents"]["short"] == "read in full"            # from calendars_for
    assert cells["calendar"]["home"]["short"] == "busy times only"
    assert cells["private_cals"]["household"]["short"] == "none added"                    # no calendars file here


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
    d = visibility_api.gather(rt, me, names, ["Gary"])
    assert d["household_admins"] == [] and d["you_household_admin"] is False          # an install from before: none
    hh.write(rt.env, {"households": [{"id": "household", "name": "Home", "agent": "household", "addons": {}, "admins": ["ann"]}],
                      "people": {}})
    d = visibility_api.gather(rt, me, names, ["Gary"])
    assert d["household_admins"] == ["Ann"] and d["you_household_admin"] is False
    d = visibility_api.gather(rt, {"username": "ann", "display_name": "Ann", "role": "user"}, names, ["Gary"])
    assert d["household_admins"] == ["Ann"] and d["you_household_admin"] is True
    assert d["others_agents"] == ["Bob's agent"]                                     # their agents, by name: never Home
    # 7 Dec: an account kept with capitals ("Bob") is in its household all the same, and named in it.
    d = visibility_api.gather(rt, {"username": "Bob", "display_name": "Bob", "role": "user"}, {"ann": "Ann", "Bob": "Bob"}, ["Gary"])
    assert d["household"] == {"name": "Home", "walls": True, "others": ["Ann"]} and d["household_admins"] == ["Ann"]
    d = visibility_api.gather(rt, {"username": "ann", "display_name": "Ann", "role": "user"}, {"ann": "Ann", "Bob": "Bob"}, ["Gary"])
    assert d["household"]["others"] == ["Bob"]


# ── the cells a setting decides follow the configuration (gateway/visibility_live.py) ─────────────────────────────

from gateway import visibility_live as live                                     # noqa: E402

NAMES = {"ann": "Ann", "bob": "Bob", "cat": "Cat"}


def _setup(tmp_path, me="ann", agents=None, logos=("cat",), energy=True):
    rt = Runtime(tmp_path)
    agents = agents or {n: dict(a) for n, a in AGENTS.items()}
    return live.Setup(me, agents, {n: a["owners"] for n, a in agents.items()}, rt.env, NAMES, list(logos), energy), rt.env


def _cells(s):
    return live.live_cells(s)


def _lower(env, agent, cell, level, hid="household"):
    from gateway import permission_table as pt
    data = pt.load(env, hid)
    data["agents"].setdefault(agent, {})[cell] = level
    pt.save(env, hid, data)


def test_lowering_an_agent_in_permissions_changes_its_cell(tmp_path):
    s, env = _setup(tmp_path)
    c = _cells(s)
    assert c["calendar"]["agents"]["short"] == "read in full"
    assert c["calendar"]["agents"]["link"] == "#/settings/permissions?agent=bob&cell=calendar.people_read"
    assert c["calendar"]["home"]["short"] == "busy times only"
    assert c["shared_cals"]["agents"]["short"] == "change with OK"
    _lower(env, "bob", "calendar.people_read", "none")
    _lower(env, "household", "calendar.people_read", "none")
    _lower(env, "bob", "calendar.household_write", "suggest")
    c = _cells(_setup(tmp_path)[0])
    assert c["calendar"]["agents"]["short"] == "nothing" and "Lowered in Settings › Permissions" in c["calendar"]["agents"]["full"]
    assert c["calendar"]["home"]["short"] == "✗" and "lowered" in c["calendar"]["home"]["full"]
    assert c["shared_cals"]["agents"]["short"] == "suggest only"
    assert c["energy"]["agents"]["short"] == "nothing" and c["energy"]["home"]["short"] == "✗"


def test_agents_cell_names_agents_only_when_there_are_several(tmp_path):
    s, env = _setup(tmp_path)
    c = _cells(s)["calendar"]["agents"]
    assert c["short"] == "read in full" and c["full"].startswith("Bob's agent: ")   # one agent: the header names it
    agents = {n: dict(a) for n, a in AGENTS.items()}
    agents["household"]["owners"] = ["ann", "bob", "dan"]
    agents["dan"] = {"name": "dan", "display_name": "Dan's agent", "owners": ["dan"], "calendar": {"enabled": True, "person": "dan"}}
    s, env = _setup(tmp_path, agents=agents)
    assert _cells(s)["calendar"]["agents"]["short"] == "read in full"                 # two agents, same: one word
    _lower(env, "bob", "calendar.people_read", "none")
    c = _cells(_setup(tmp_path, agents=agents)[0])["calendar"]["agents"]
    assert "(Bob's agent)" in c["short"] and "(Dan's agent)" in c["short"]            # two agents, different: named


def test_home_busy_times_follow_its_definition(tmp_path):
    agents = {n: dict(a) for n, a in AGENTS.items()}
    agents["household"] = {**agents["household"], "calendar": {"enabled": True, "free_busy": {"bob": "Bob"}}}
    c = _cells(_setup(tmp_path, agents=agents)[0])
    assert c["calendar"]["home"]["short"] == "✗" and "free_busy" in c["calendar"]["home"]["full"]


def test_sharing_an_event_type_with_their_agent_changes_the_agents_cell(tmp_path):
    from gateway import calendar_host as ch
    s, env = _setup(tmp_path)
    assert _cells(s)["private_cals"]["agents"]["short"] == "none added"
    f = ch.extras_file(env)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"ann": [{"key": "choir-ab12", "name": "Choir", "shared_with": ["bob"]},
                                     {"key": "gym-cd34", "name": "Gym"}]}))
    c = _cells(_setup(tmp_path)[0])
    assert c["private_cals"]["household"]["short"] == "1 of 2 shared" and "Choir: Bob (sees and changes it)" in c["private_cals"]["household"]["full"]
    assert c["private_cals"]["agents"]["short"] == "✗" and c["private_cals"]["home"]["short"] == "✗"
    f.write_text(json.dumps({"ann": [{"key": "choir-ab12", "name": "Choir", "shared_with": ["bob"], "agents_too": ["bob"]},
                                     {"key": "gym-cd34", "name": "Gym"}]}))
    c = _cells(_setup(tmp_path)[0])
    assert c["private_cals"]["agents"]["short"] == "1 of 2 shared" and "Choir: Bob's agent." in c["private_cals"]["agents"]["full"]
    assert c["private_cals"]["home"]["short"] == "✗"                       # never the household agent


def test_making_someone_household_admin_changes_the_admin_column(tmp_path):
    """No household admin listed: the column is whoever manages Logos (Cat, in no household: sees nothing of your
    calendar). Bob made household admin: the column is Bob, a member, who sees and changes it."""
    from gateway import households as hh
    s, env = _setup(tmp_path)
    hh.write(env, {"households": [{"id": "household", "name": "Home", "agent": "household", "addons": {}, "admins": []}],
                   "people": {}})
    c = _cells(_setup(tmp_path)[0])
    assert c["calendar"]["hh_admin"]["short"] == "✗" and c["calendar"]["hh_admin"]["full"].startswith("Cat:")
    assert c["calendar"]["logos"]["short"] == "✗" and c["speaker"]["hh_admin"]["short"] == "✗"
    hh.write(env, {"households": [{"id": "household", "name": "Home", "agent": "household", "addons": {}, "admins": ["bob"]}],
                   "people": {}})
    c = _cells(_setup(tmp_path)[0])
    assert c["calendar"]["hh_admin"]["short"] == "see and change" and c["calendar"]["hh_admin"]["full"].startswith("Bob:")
    assert c["speaker"]["hh_admin"]["short"] == "what you ask {home}"
    assert c["calendar"]["logos"]["short"] == "✗"                           # Cat still manages Logos, from outside


def test_turning_the_advisor_off_says_off(tmp_path, monkeypatch):
    from gateway import agent_chat
    s, env = _setup(tmp_path)
    assert live.advisor_on(s) and "advisor" not in _cells(s)
    _lower(env, "ann", "model.advisor", "none")                            # Ask Claude at No access
    s = _setup(tmp_path)[0]
    assert not live.advisor_on(s)
    c = _cells(s)["advisor"]
    assert c["hh_admin"]["short"] == c["logos"]["short"] == "✗" and "off for you" in c["hh_admin"]["full"]
    monkeypatch.setattr(agent_chat, "sync_definitions", lambda rt, db: {n: a["owners"] for n, a in AGENTS.items()})
    d = visibility_api.gather(Runtime(tmp_path), {"username": "ann", "display_name": "Ann", "role": "user"}, NAMES, ["Cat"], ["cat"])
    assert d["advisor"] == {"on": False}                                    # the row then says "Off for you"
    row = next(r for r in d["rows"] if r["id"] == "advisor")
    assert row["absent"] == "advisor_off" and row["cells"]["hh_admin"]["source"] == "settings"


def test_energy_off_shows_nothing_to_anyone(tmp_path):
    c = _cells(_setup(tmp_path, energy=False)[0])["energy"]
    assert {col: x["short"] for col, x in c.items()} == {col["id"]: "✗" for col in visibility_facts.COLUMNS}
    c = _cells(_setup(tmp_path, energy=None)[0])["energy"]
    assert "once you switch it on" in c["agents"]["full"]


def test_sharing_your_agent_opens_it_to_them(tmp_path):
    s, _ = _setup(tmp_path)
    c = _cells(s)
    assert c["settings"]["household"]["short"] == "✗" and c["chats"]["household"]["short"] == "✗"
    agents = {n: dict(a) for n, a in AGENTS.items()}
    agents["ann"] = {**agents["ann"], "owners": ["ann", "bob"]}
    c = _cells(_setup(tmp_path, agents=agents)[0])
    assert c["settings"]["household"]["short"] == "see and change" and "with Bob" in c["settings"]["household"]["full"]
    assert c["chats"]["household"]["short"] == "its shared room" and c["sites"]["household"]["short"] == "see and allow"


def test_an_agent_named_your_mail_person_is_said(tmp_path):
    agents = {n: dict(a) for n, a in AGENTS.items()}
    assert _cells(_setup(tmp_path)[0])["email"]["agents"]["short"] == "✗"
    agents["bob"] = {**agents["bob"], "mail": {"enabled": True, "person": "ann"}}
    assert _cells(_setup(tmp_path, agents=agents)[0])["email"]["agents"]["short"] == "reads it"


def test_live_cells_are_only_config_cells_and_cover_them(tmp_path):
    """Every cell gateway/visibility_live.py computes is listed in CONFIG_CELLS and says where it is set; with a full
    setup (a calendar added, energy off), every CONFIG_CELLS cell is computed. may_use is agent_chat's rule."""
    from gateway import agent_chat, calendar_host as ch
    s, env = _setup(tmp_path, energy=False)
    _lower(env, "ann", "model.advisor", "none")
    f = ch.extras_file(env)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"ann": [{"key": "choir-ab12", "name": "Choir", "shared_with": ["bob"]}]}))
    c = _cells(_setup(tmp_path, energy=False)[0])
    got = {(r, col) for r, cells in c.items() for col in cells}
    want = {(r, col) for r, cols in visibility_facts.CONFIG_CELLS.items() for col in cols}
    assert got == want, (got ^ want)
    for r, cells in c.items():
        for col, x in cells.items():
            assert x["source"] == "settings" and x["link"].startswith("#/") and x["code"] and x["short"] and x["full"], (r, col)
    for owners in (None, [], ["ann"], ["bob", "ann"]):
        for u in ("ann", "Ann ", "bob"):
            assert live.may_use(owners, u) == agent_chat.may_use(owners, u)


def test_no_dash_left():
    left = [(r["id"], col) for r in visibility_facts.ROWS for col, c in r["cells"].items() if c is visibility_facts.UNKNOWN]
    assert left == []


def test_what_you_say_at_the_speaker_follows_your_private_requests_switch(tmp_path):
    """Settings › Speaker › "Private requests go to my chat with Home" (gateway/speaker_private.py): on, the household
    is told your private requests go to your own chat with Home; off, that they come to the household's chat too."""
    rt = Runtime(tmp_path)
    agents = {n: dict(a) for n, a in AGENTS.items()}
    owners = {n: a["owners"] for n, a in agents.items()}
    on = _cells(live.Setup("ann", agents, owners, rt.env, NAMES, ["cat"], True, True))["speaker"]
    off = _cells(live.Setup("ann", agents, owners, rt.env, NAMES, ["cat"], True, False))["speaker"]
    assert on["household"]["short"] == off["household"]["short"] == "what you ask {home}"
    assert "Not your private requests" in on["household"]["full"] and on["household"]["link"] == "#/settings/speaker"
    assert "is off" in off["household"]["full"] and "Not your private requests" not in off["household"]["full"]
    assert "your own chat with it" in on["home"]["full"] and "switch in Settings › Speaker is off" in off["home"]["full"]


def test_the_household_agent_is_called_by_its_own_name(api, monkeypatch):
    """Renamed (Agents › Settings), the household agent is named by its new name at the next load: the column's
    title, its picker and every sentence; never "Home" for it, and no ``{home}`` left over."""
    monkeypatch.setitem(AGENTS["household"], "display_name", "Nova")
    for who in ("admin", "member"):
        code, d = api["call"](api[who])
        assert code == 200
        home = next(c for c in d["columns"] if c["id"] == "home")
        assert home["title"] == "Nova" and home["pick"] == "Nova" and home["who"] == "Nova, the household agent"
        words = json.dumps({"c": d["columns"], "r": d["rows"]}, ensure_ascii=False)
        assert "{home}" not in words
        assert not re.findall(r"(?<!on )\bHome\b", words), who       # "on Home" is the Home screen
        cells = {r["id"]: r["cells"] for r in d["rows"]}
        assert cells["email"]["home"]["full"] == "Nova never reads your email."
        assert "Nova’s chat" in cells["speaker"]["household"]["full"] or "Nova" in cells["speaker"]["household"]["full"]


def test_named_without_a_household_agent():
    rows = [{"id": "x", "cells": {"home": {"short": "✗", "full": "{home} never reads your email."}}}]
    got = visibility_facts.named(visibility_facts.COLUMNS, rows, "")
    assert next(c for c in got["columns"] if c["id"] == "home")["title"] == "The household agent"
    assert got["rows"][0]["cells"]["home"]["full"] == "The household agent never reads your email."
    assert rows[0]["cells"]["home"]["full"].startswith("{home}")                 # the table itself is left as it was


def test_someone_outside_your_household_who_uses_your_agent_is_named(tmp_path):
    # 7 Dec: only owners in your household were counted, so the page said "you alone" of what the other one opens too.
    agents = {n: dict(a) for n, a in AGENTS.items()}
    assert "you alone" in live.shared_agent(_setup(tmp_path, agents=agents)[0])["brain"]["household"]["full"]
    agents["ann"] = {**agents["ann"], "owners": ["ann", "dan"]}             # Dan is in no household
    out = live.shared_agent(_setup(tmp_path, agents=agents)[0])
    for row, cell in out.items():
        assert "you alone" not in cell["household"]["full"] and "Only you use" not in cell["household"]["full"], row
        assert "You share Ann's agent with dan" in cell["household"]["full"], row
