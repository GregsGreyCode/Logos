"""Home's Lists widget (4 Dec): each person chooses, on the Lists screen, which lists are on their Home (the little
house on each list) and in what order (the order of the Lists screen); each list on the Lists screen folds to its head."""
import asyncio

from gateway import dashboard_api as d, home

LISTS = {"enabled": True, "domains": ["light", "todo"]}
AGENTS = {"household": {"owners": ["ada", "bo"], "definition": {"role": "household", "owners": ["ada", "bo"], "house": LISTS}},
          "ada": {"owners": ["ada"], "definition": {"owners": ["ada"], "house": LISTS}},
          "bo": {"owners": ["bo"], "definition": {"owners": ["bo"], "house": LISTS}}}
SHARED = [{"name": "Shopping", "id": "todo.example_shopping", "items": [{"text": "bread", "due": "", "details": ""}]},
          {"name": "Jobs", "id": "todo.example_jobs", "items": []}]
I = lambda t, done=False: {"text": t, "due": "", "details": "", "done": done}
PERSONAL = {"ada": [{"name": "Games", "kind": "personal", "items": [I("Celeste"), I("Tetris", True)]},
                    {"name": "Shopping", "kind": "shared", "items": [I("bread")]}],
            "bo": [{"name": "Books", "kind": "personal", "items": [I("Dune")]}]}


def test_the_two_prefs_are_validated_by_the_server():
    assert d._pref_ok("lists_home", {}) and d._pref_ok("lists_home", {"shared/Shopping": False, "personal/Games": True})
    for bad in ({"Shopping": True}, {"shared/Shopping": 1}, {"shared/Shopping": "yes"}, {"mine/x": True}, {"shared/": True},
                {"shared/x%d" % i: True for i in range(d.MAX_LISTS_ORDER + 1)}, ["shared/Shopping"], "x", None):
        assert not d._pref_ok("lists_home", bad), bad
    assert d._pref_ok("lists_open", []) and d._pref_ok("lists_open", ["personal/Games", "shared/Shopping"])
    for bad in (["shared/x", "shared/x"], ["x"], [3], ["shared/" + "x" * 201], {"shared/x": True}, "shared/x", None,
                ["shared/x%d" % i for i in range(d.MAX_LISTS_ORDER + 1)]):
        assert not d._pref_ok("lists_open", bad), bad
    # the pref the house used to set is still accepted (an old page may save it) but nothing reads it
    assert d._pref_ok("home_list_first", "Shopping")


def test_nobody_chose_home_is_as_it_was_every_shared_list_and_no_personal_one():
    assert d.lists_on_home({}, "shared", "Shopping") and not d.lists_on_home({}, "personal", "Games")
    assert not d.wants_personal_on_home({}) and not d.wants_personal_on_home({"lists_home": {"shared/Shopping": True}})
    out = d.home_lists_of({}, SHARED, [])
    assert [l["name"] for l in out["lists"]] == ["Shopping", "Jobs"] and out["offered"] == 2
    assert all(l["kind"] == "shared" for l in out["lists"])
    # the list Home used to open on changes nothing now
    assert d.home_lists_of({"home_list_first": "Jobs"}, SHARED, []) == out


def test_the_house_takes_a_list_off_home_or_puts_a_personal_one_on_and_the_order_is_the_lists_screens():
    mine = [{"name": "Games", "id": "", "items": []}]
    prefs = {"lists_home": {"shared/Shopping": False, "personal/Games": True},
             "lists_order": ["personal/Games", "shared/Jobs", "shared/Shopping"]}
    assert d.wants_personal_on_home(prefs)
    out = d.home_lists_of(prefs, SHARED, mine)
    assert [(l["kind"], l["name"]) for l in out["lists"]] == [("personal", "Games"), ("shared", "Jobs")] and out["offered"] == 3
    # a list not placed yet comes after the placed ones, as given
    out = d.home_lists_of({"lists_order": ["shared/Jobs"], "lists_home": {"personal/Games": True}}, SHARED, mine)
    assert [l["name"] for l in out["lists"]] == ["Jobs", "Shopping", "Games"]
    # everything taken off: nothing to show, but there are lists to choose from
    out = d.home_lists_of({"lists_home": {"shared/Shopping": False, "shared/Jobs": False}}, SHARED, [])
    assert out == {"lists": [], "offered": 2}
    # a shared and a personal list with one name are two lists
    both = d.home_lists_of({"lists_home": {"personal/Shopping": True, "shared/Shopping": False}}, SHARED, [{"name": "Shopping", "items": []}])
    assert [(l["kind"], l["name"]) for l in both["lists"]] == [("shared", "Jobs"), ("personal", "Shopping")]


def _serve(monkeypatch, username, prefs, agents=None):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    asked = []
    monkeypatch.setattr(d, "_user", lambda r: {"id": "u-" + username, "username": username, "display_name": username, "role": "user"})
    monkeypatch.setattr(d, "prefs_of", lambda uid: dict(prefs))

    async def visible(request, name):
        return AGENTS if agents is None else agents
    monkeypatch.setattr(d, "_visible_agents", visible)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: object())
    monkeypatch.setattr(home, "lists", lambda rt, agent: asked.append(("shared", agent)) or {"lists": [dict(l) for l in SHARED]})
    monkeypatch.setattr(home, "all_lists", lambda rt, agent: asked.append(("all", agent)) or {"lists": PERSONAL.get(agent, [])})

    async def run():
        app = web.Application()
        app.router.add_get("/api/v2/home/lists", d.handle_home_lists)
        async with TestClient(TestServer(app)) as c:
            return await (await c.get("/api/v2/home/lists")).json()
    return asyncio.run(run()), asked


def test_home_lists_route_without_a_choice_reads_only_the_shared_lists(monkeypatch):
    got, asked = _serve(monkeypatch, "ada", {})
    assert [l["name"] for l in got["lists"]] == ["Shopping", "Jobs"] and got["offered"] == 2
    assert asked == [("shared", "household")]                 # nobody's personal lists are read


def test_home_lists_route_gives_a_personal_list_to_its_owner_only_through_their_own_agent(monkeypatch):
    prefs = {"lists_home": {"personal/Games": True, "shared/Jobs": False}, "lists_order": ["personal/Games", "shared/Shopping"]}
    got, asked = _serve(monkeypatch, "ada", prefs)
    assert [(l["kind"], l["name"]) for l in got["lists"]] == [("personal", "Games"), ("shared", "Shopping")]
    assert got["lists"][0]["items"] == [{"text": "Celeste", "due": "", "details": ""}]      # what is still to do
    assert asked == [("shared", "household"), ("all", "ada")]     # her own agent's key, nobody else's
    # The other person asking for the same name gets nothing of hers: his own agent is asked, and it has no "Games".
    got, asked = _serve(monkeypatch, "bo", prefs)
    assert [(l["kind"], l["name"]) for l in got["lists"]] == [("shared", "Shopping")] and ("all", "ada") not in asked
    assert asked == [("shared", "household"), ("all", "bo")]
    # Someone whose own agent does not work the lists has no personal lists: the shared agent is never asked for any.
    no_own = {**AGENTS, "bo": {"owners": ["bo"], "definition": {"owners": ["bo"], "house": {"enabled": True}}}}
    got, asked = _serve(monkeypatch, "bo", prefs, agents=no_own)
    assert [(l["kind"], l["name"]) for l in got["lists"]] == [("shared", "Shopping")] and asked == [("shared", "household")]


def test_home_lists_route_passes_on_an_error_untouched(monkeypatch):
    got, _ = _serve(monkeypatch, "ada", {})
    monkeypatch.setattr(home, "lists", lambda rt, agent: {"error": "house_unavailable", "message": "no answer"})
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer

    async def run():
        app = web.Application()
        app.router.add_get("/api/v2/home/lists", d.handle_home_lists)
        async with TestClient(TestServer(app)) as c:
            return await (await c.get("/api/v2/home/lists")).json()
    assert asyncio.run(run()) == {"error": "house_unavailable", "message": "no answer"}
