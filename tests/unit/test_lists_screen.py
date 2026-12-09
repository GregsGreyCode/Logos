"""The Lists screen (28 Nov): gateway/home.py lists helpers and the /api/v2/lists endpoints."""
import asyncio
import json

import pytest

from gateway import home

LISTS = {"enabled": True, "domains": ["light", "todo"]}
AGENTS = {"household": {"owners": ["gary", "bela"], "definition": {"role": "household", "owners": ["gary", "bela"], "house": LISTS}},
          "gary": {"owners": ["gary"], "definition": {"owners": ["gary"], "house": LISTS}},
          "bela": {"owners": ["bela"], "definition": {"owners": ["bela"], "house": {"enabled": True}}}}


def tool(answer):
    return {"result": {"isError": False, "content": [{"type": "text", "text": json.dumps(answer)}]}}


def test_your_own_agent_gives_your_personal_lists_else_only_the_shared_ones():
    assert home.lists_agent(AGENTS, "gary") == ("gary", True)
    # Béla's agent has no lists (no todo domain): the household agent, shared lists only.
    assert home.lists_agent(AGENTS, "bela") == ("household", False)
    assert home.lists_agent({"bela": AGENTS["bela"]}, "bela") == (None, False)
    # An agent shared by two people is never "your own", whatever its definition says.
    shared = {"x": {"owners": ["gary", "bela"], "definition": {"owners": ["gary"], "house": LISTS}}}
    assert home.lists_agent(shared, "gary") == ("x", False)


def test_list_changes_are_checked_before_anything_is_sent():
    assert home.list_args("add", {"list": "Games", "item": " Zelda ", "kind": "personal"}, True) == {
        "list": "Games", "items": ["Zelda"], "shared": False}
    assert home.list_args("tick", {"list": "Shopping", "item": "Milk", "kind": "shared"}, False) == {
        "list": "Shopping", "items": ["Milk"]}
    assert home.list_args("change", {"list": "Games", "item": "Zelda", "new_title": "Zelda TOTK"}, True) == {
        "list": "Games", "item": "Zelda", "new_title": "Zelda TOTK"}
    assert home.list_args("reorder", {"list": "Games", "item": "Zelda", "after": "Hades", "kind": "personal"}, True) == {
        "list": "Games", "item": "Zelda", "after": "Hades", "shared": False}
    assert home.list_args("reorder", {"list": "Shopping", "item": "Eggs", "to": "top"}, False) == {
        "list": "Shopping", "item": "Eggs", "to": "top"}
    for body in ({"list": "a", "item": "b"}, {"list": "a", "item": "b", "to": "middle"},
                 {"list": "a", "item": "b", "to": "top", "after": "c"}):
        with pytest.raises(ValueError):
            home.list_args("reorder", body, True)
    assert home.list_args("create", {"name": "Games"}, True) == {"name": "Games"}
    assert home.list_args("create", {"name": "Garden", "kind": "shared"}, True) == {"name": "Garden", "shared": True}
    assert home.list_args("create", {"name": "Garden"}, False) == {"name": "Garden", "shared": True}
    assert home.list_args("move", {"name": "Games", "to": "shared", "kind": "personal"}, True) == {"name": "Games", "to": "shared"}
    assert home.list_args("delete", {"name": "Games", "kind": "personal"}, True) == {"name": "Games", "shared": False}
    for action, body, personal in (("explode", {}, True), ("add", {"list": "Games"}, True), ("add", {"item": "x"}, True),
                                   ("move", {"name": "Games", "to": "elsewhere"}, True), ("change", {"list": "a", "item": "b"}, True),
                                   ("add", {"list": "Games", "item": "x", "kind": "personal"}, False),
                                   ("add", {"list": "Games", "item": "x", "kind": "secret"}, True), ("create", {}, True)):
        with pytest.raises(ValueError):
            home.list_args(action, body, personal)


def test_all_lists_and_changes_use_the_agents_house_key(monkeypatch):
    from gateway import house_host

    class Host:
        def __init__(self, rt): pass
        def token_for(self, name): return "gtok" if name == "gary" else ""
        def url(self): return "http://house/mcp"
    monkeypatch.setattr(house_host, "HouseHost", Host)
    calls = []

    def post(url, body, token):
        req = json.loads(body)
        calls.append((token, req["params"]["name"], req["params"]["arguments"]))
        if req["params"]["name"] == "list_items":
            return tool({"lists": [
                {"list": "Shopping", "kind": "shared", "id": "todo.example_list", "open": ["Milk"], "done": ["Eggs"]},
                {"list": "Games", "kind": "personal", "open": [{"item": "Zelda", "details": "TOTK"}], "done": []}]})
        if req["params"]["arguments"].get("items") == ["nope"]:
            return {"result": {"isError": True, "content": [{"type": "text", "text": "Not done: 'nope' is not on the list."}]}}
        return tool({"list": "Games", "added": ["x"]})
    assert home.all_lists(object(), "gary", post=post) == {"lists": [
        {"name": "Shopping", "kind": "shared", "id": "todo.example_list", "items": [
            {"text": "Milk", "due": "", "details": "", "done": False}, {"text": "Eggs", "due": "", "details": "", "done": True}]},
        {"name": "Games", "kind": "personal", "items": [{"text": "Zelda", "due": "", "details": "TOTK", "done": False}]}]}
    assert calls[-1] == ("gtok", "list_items", {"done": True})
    assert home.list_change(object(), "gary", "untick", {"list": "Games", "items": ["x"]}, post=post) == {"list": "Games", "added": ["x"]}
    assert calls[-1][1] == "add_items"                       # put back = added again
    home.list_change(object(), "gary", "move", {"name": "Games", "to": "shared"}, post=post)
    assert calls[-1] == ("gtok", "move_list", {"name": "Games", "to": "shared"})
    assert home.list_change(object(), "gary", "tick", {"list": "Games", "items": ["nope"]}, post=post) == {
        "error": "refused", "message": "'nope' is not on the list."}
    assert home.all_lists(object(), "household", post=post) == {"error": "no_house"}


def test_lists_endpoints(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api as d
    monkeypatch.setattr(d, "_user", lambda r: {"id": "u1", "username": "gary", "display_name": "Gary", "role": "user"})
    agents = dict(AGENTS)

    async def visible(request, username):
        return agents
    monkeypatch.setattr(d, "_visible_agents", visible)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: object())
    done, audit = [], []
    monkeypatch.setattr(home, "all_lists", lambda rt, agent: {"lists": [{"name": "Games", "kind": "personal", "items": []}]})
    monkeypatch.setattr(home, "list_change", lambda rt, agent, action, args: done.append((agent, action, args)) or {"ok": True})
    monkeypatch.setattr(d.auth_db, "write_audit_log", lambda *a, **k: audit.append((a, k)))

    async def run():
        app = web.Application()
        app.router.add_get("/api/v2/lists", d.handle_lists)
        app.router.add_post("/api/v2/lists/{action}", d.handle_lists_change)
        async with TestClient(TestServer(app)) as c:
            got = await (await c.get("/api/v2/lists")).json()
            bad = await c.post("/api/v2/lists/add", json={"list": "Games"})
            good = await c.post("/api/v2/lists/move", json={"name": "Games", "to": "shared", "kind": "personal"})
            agents.clear()
            none = await c.get("/api/v2/lists")
            return got, bad.status, good.status, await none.json()
    got, s_bad, s_good, none = asyncio.run(run())
    assert got == {"lists": [{"name": "Games", "kind": "personal", "items": []}], "personal": True, "others": []}
    assert (s_bad, s_good) == (400, 200)
    assert done == [("gary", "move", {"name": "Games", "to": "shared"})] and audit[0][0][1] == "list_move"
    assert none["error"] == "no_lists"


# ── 4 Dec: delete any list you may change, edit an item's other fields, words for any number of people ─────────────

def test_delete_says_which_kind_and_add_and_change_carry_due_dates_and_notes():
    # The same name on both kinds: the screen says which, so the other one is never deleted instead.
    assert home.list_args("delete", {"name": "Games", "kind": "shared"}, True) == {"name": "Games", "shared": True}
    # Someone with no list agent of their own (shared lists only): no kind is sent on.
    assert home.list_args("delete", {"name": "Shopping", "kind": "shared"}, False) == {"name": "Shopping"}
    # An item moved to another list, or a deleted list put back: its due date and notes go with it.
    assert home.list_args("add", {"list": "Jobs", "item": "Paint", "due": "2026-12-24", "details": "the hall"}, False) == {
        "list": "Jobs", "items": [{"item": "Paint", "due": "2026-12-24", "details": "the hall"}]}
    assert home.list_args("add", {"list": "Jobs", "item": "Paint", "due": "", "details": ""}, False) == {
        "list": "Jobs", "items": ["Paint"]}
    # Edit: each field alone, and "" clears it.
    assert home.list_args("change", {"list": "Jobs", "item": "Paint", "due": ""}, False) == {"list": "Jobs", "item": "Paint", "due": ""}
    assert home.list_args("change", {"list": "Jobs", "item": "Paint", "details": "both coats", "due": "2027-01-02"}, False) == {
        "list": "Jobs", "item": "Paint", "details": "both coats", "due": "2027-01-02"}
    for action, body in (("change", {"list": "Jobs", "item": "Paint", "due": "tomorrow"}),
                         ("add", {"list": "Jobs", "item": "Paint", "due": "24/12/2026"})):
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            home.list_args(action, body, False)


def test_a_list_is_deleted_with_the_dashboards_own_token(monkeypatch):
    from gateway import house_host

    class Host:
        def __init__(self, rt): pass
        def token_for(self, name): return "agent-tok"
        def screen_token(self, name): return "agent-tok"
        def list_screen_token(self, name): return "screen-tok"
        def url(self): return "http://house/mcp"
    monkeypatch.setattr(house_host, "HouseHost", Host)
    calls = []

    def post(url, body, token):
        req = json.loads(body)
        calls.append((token, req["params"]["name"], req["params"]["arguments"]))
        return tool({"deleted": "Shopping", "kind": "shared", "items": 2})
    assert home.list_change(object(), "household", "delete", {"name": "Shopping"}, post=post)["deleted"] == "Shopping"
    home.list_change(object(), "household", "change", {"list": "Shopping", "item": "Milk", "due": ""}, post=post)
    assert calls == [("screen-tok", "delete_list", {"name": "Shopping"}),
                     ("agent-tok", "change_item", {"list": "Shopping", "item": "Milk", "due": ""})]
    # 9 Dec: a rename goes with the screen's token too, and its arguments are checked first.
    args = home.list_args("rename", {"name": "Shopping", "kind": "shared", "new_name": "  Food   shop "}, True)
    assert args == {"shared": True, "name": "Shopping", "new_name": "Food shop"}
    home.list_change(object(), "household", "rename", args, post=post)
    assert calls[-1] == ("screen-tok", "rename_list", args)
    for bad in ({"name": "Shopping"}, {"new_name": "Food"}, {"name": "Shopping", "new_name": "  "}):
        with pytest.raises(ValueError):
            home.list_args("rename", bad, True)


def test_delete_endpoint_audits_and_passes_refusals_on(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api as d
    monkeypatch.setattr(d, "_user", lambda r: {"id": "u2", "username": "bela", "display_name": "Sam", "role": "user"})

    async def visible(request, username):
        return AGENTS
    monkeypatch.setattr(d, "_visible_agents", visible)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: object())
    done, audit = [], []

    def change(rt, agent, action, args):
        done.append((agent, action, args))
        if args["name"] == "Garden":
            return {"error": "refused", "message": "'Garden' is not a Local To-do list made under this name."}
        return {"deleted": args["name"], "kind": "shared", "items": 0}
    monkeypatch.setattr(home, "list_change", change)
    monkeypatch.setattr(d.auth_db, "write_audit_log", lambda *a, **k: audit.append(a))

    async def run():
        app = web.Application()
        app.router.add_post("/api/v2/lists/{action}", d.handle_lists_change)
        async with TestClient(TestServer(app)) as c:
            ok = await c.post("/api/v2/lists/delete", json={"name": "Shopping", "kind": "shared"})
            no = await c.post("/api/v2/lists/delete", json={"name": "Garden", "kind": "shared"})
            mine = await c.post("/api/v2/lists/delete", json={"name": "Games", "kind": "personal"})
            return ok.status, (no.status, await no.json()), mine.status, await mine.json()
    s_ok, (s_no, no), s_mine, mine = asyncio.run(run())
    # This person's own agent has no lists: the household agent deletes the shared list; a personal one is refused
    # before anything is sent.
    assert s_ok == 200 and done[0] == ("household", "delete", {"name": "Shopping"})
    assert s_no == 409 and "Local To-do" in no["message"]
    assert s_mine == 400 and "own agent" in mine["message"] and len(done) == 2
    assert [a[1] for a in audit] == ["list_delete"]


def test_a_renamed_shared_list_takes_its_routines_with_it(monkeypatch):
    # 9 Dec: renaming is audited, and a shared list's routines are pointed at the new name (a personal one has none).
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from gateway import dashboard_api as d, routines_api
    monkeypatch.setattr(d, "_user", lambda r: {"id": "u1", "username": "gary", "display_name": "Gary", "role": "user"})

    async def visible(request, username):
        return {**AGENTS, "gary": {"name": "gary", "owners": ["gary"], "house": {"domains": ["todo"]}}}
    monkeypatch.setattr(d, "_visible_agents", visible)
    monkeypatch.setattr(home, "lists_agent", lambda agents, username: ("gary", True))
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: "rt")
    audit, followed = [], []
    monkeypatch.setattr(home, "list_change", lambda rt, agent, action, args: (
        {"error": "refused", "message": "no"} if args["name"] == "Fails" else
        {"list": args["new_name"], "kind": "shared" if args.get("shared") else "personal", "renamed_from": args["name"]}))
    monkeypatch.setattr(d.auth_db, "write_audit_log", lambda *a, **k: audit.append(a))
    monkeypatch.setattr(routines_api, "list_renamed",
                        lambda app, rt, username, old, new: followed.append((rt, username, old, new)) or len(followed))

    async def run():
        app = web.Application()
        app.router.add_post("/api/v2/lists/{action}", d.handle_lists_change)
        async with TestClient(TestServer(app)) as c:
            post = lambda body: c.post("/api/v2/lists/rename", json=body)
            return [await (await post(b)).json() for b in (
                {"name": "Shopping", "kind": "shared", "new_name": "Food"},
                {"name": "To do", "kind": "shared", "new_name": "Jobs"},
                {"name": "Games", "kind": "personal", "new_name": "To play"},
                {"name": "Fails", "kind": "shared", "new_name": "Other"})]
    one, two, mine, no = asyncio.run(run())
    assert followed == [("rt", "gary", "Shopping", "Food"), ("rt", "gary", "To do", "Jobs")]
    assert one["note"] == "“Shopping” is “Food” now, and in the routine that adds to it." and one["routines_updated"] == 1
    assert two["note"] == "“To do” is “Jobs” now, and in the 2 routines that add to it."
    assert "note" not in mine and no["error"] == "refused"
    assert [a[1] for a in audit] == ["list_rename"] * 3


def test_a_move_and_the_lists_go_with_the_dashboards_own_token_and_say_what_cannot_be_moved(monkeypatch):
    # 4 Dec: only the Lists screen makes a household list personal (never an agent), and it is told which ones can't.
    from gateway import house_host

    class Host:
        def __init__(self, rt): pass
        def token_for(self, name): return "agent-tok"
        def screen_token(self, name): return "agent-tok"
        def list_screen_token(self, name): return "screen-tok"
        def url(self): return "http://house/mcp"
    monkeypatch.setattr(house_host, "HouseHost", Host)
    calls = []

    def post(url, body, token):
        req = json.loads(body)
        calls.append((token, req["params"]["name"], req["params"]["arguments"]))
        if req["params"]["name"] == "list_items":
            return tool({"lists": [
                {"list": "Shopping list", "kind": "shared", "id": "todo.shopping_list", "open": [], "done": [],
                 "movable": False, "not_movable": "it's Home Assistant's built-in shopping list, which Logos can't remove"},
                {"list": "Garden", "kind": "shared", "id": "todo.garden", "open": [], "done": []}]})
        return tool({"list": "Shopping list", "kind": "personal", "copied_items": 0, "shared_list_kept": True})
    got = home.all_lists(object(), "gary", post=post)["lists"]
    assert got[0]["movable"] is False and "built-in shopping list" in got[0]["not_movable"]
    assert "movable" not in got[1]
    args = home.list_args("move", {"name": "Shopping list", "kind": "shared", "to": "personal", "copy": True}, True)
    assert args == {"name": "Shopping list", "to": "personal", "copy": True}
    assert "copy" not in home.list_args("move", {"name": "Games", "to": "shared", "copy": True}, True)
    home.list_change(object(), "gary", "move", args, post=post)
    assert [c[0] for c in calls] == ["screen-tok", "screen-tok"]
