"""Personal lists (28 Nov): lists only their person sees, kept by the house service beside the
shared Home Assistant lists and worked with the same tools (gateway/house_service.py)."""
import json
import os
import stat

import pytest

from tests.unit.test_house import ADMIN, FakeFlowHA, FakeRuntime, hh, hs, write_settings


class FakeEntriesHA(FakeFlowHA):
    """Also lists Local To-do config entries and deletes one, as an admin would."""

    def __init__(self, lists, entries=None, **kw):
        super().__init__(lists, **kw)
        self.entries = list(entries if entries is not None else [])
        self.deleted = []

    def __call__(self, method, url, headers, body):
        path = "/" + url.split("/", 3)[3]
        if path.startswith("/api/config/config_entries/entry"):
            assert headers["Authorization"][7:] == ADMIN          # only the admin login removes lists
            self.calls.append((method, path, headers, None))
            if method == "GET":
                return 200, json.dumps(self.entries).encode()
            entry_id = path.rsplit("/", 1)[1]
            gone = [e for e in self.entries if e["entry_id"] == entry_id]
            self.entries = [e for e in self.entries if e["entry_id"] != entry_id]
            for e in gone:
                eid = "todo." + e["title"].lower().replace(" ", "_")
                self.lists.pop(eid, None)
                self.states = [s for s in self.states if s["entity_id"] != eid]
            self.deleted.append(entry_id)
            return 200, b'{"require_restart": false}'
        return super().__call__(method, url, headers, body)


AGENTS = {
    "household": {"token": "h-tok", "domains": ["light", "todo"], "exclude": []},
    "bela": {"token": "b-tok", "domains": ["light", "todo"], "exclude": [], "person": "bela"},
    "gary": {"token": "g-tok", "domains": ["light", "todo"], "exclude": [], "person": "gary"},
}


def make(tmp_path, lists=None, entries=None, admin=True, ha_status=200, platforms=None):
    """``platforms``: {entity id: its integration} as Home Assistant's entity registry has it (over the websocket);
    left out, the registry cannot be read."""
    fake = FakeEntriesHA(lists if lists is not None else {
        "todo.shopping_list": ("Shopping list", [{"summary": "Peas", "status": "needs_action"}])}, entries)
    fake.status = ha_status
    clock = [1_795_000_000.0]
    ws = None
    if platforms is not None:
        ws = lambda url, token, commands: [[], [{"entity_id": e, "platform": p} for e, p in platforms.items()], []]
    svc = hs.Service(hs.HomeAssistant("http://ha.example:8123", "ha-token", http=fake, ws=ws), json.loads(json.dumps(AGENTS)),
                     log=lambda m: None, sleep=lambda s: None, clock=lambda: clock[0],
                     lists_admin=hs.ListMaker("http://ha.example:8123", ADMIN, http=fake) if admin else None,
                     personal=hs.PersonalLists(str(tmp_path / "lists"), clock=lambda: clock[0]))
    return svc, fake


def saved(tmp_path, person):
    return json.loads((tmp_path / "lists" / f"{person}.json").read_text())


# ── storage ──────────────────────────────────────────────────────────────────

def test_storage_is_one_private_file_per_person_written_atomically(tmp_path):
    store = hs.PersonalLists(str(tmp_path / "lists"), clock=lambda: 1_795_000_000.0)
    assert store.load("bela") == []
    store.save("bela", [{"name": "Games", "owner": "bela", "created_at": store.now(), "items": []}])
    path = tmp_path / "lists" / "bela.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "lists").stat().st_mode) == 0o700
    assert json.loads(path.read_text()) == {"version": 1, "owner": "bela", "lists": [
        {"name": "Games", "owner": "bela", "created_at": "2026-11-18T11:06:40Z", "items": []}]}
    assert os.listdir(tmp_path / "lists") == ["bela.json"]            # no temporary file left behind
    for bad in ("", "../gary", "Bela", "a/b"):
        with pytest.raises(hs.Refused):
            store.load(bad)
    path.write_text("{not json")
    with pytest.raises(hs.Refused, match="could not be read"):
        store.load("bela")


def test_a_failed_write_leaves_the_old_file(tmp_path, monkeypatch):
    store = hs.PersonalLists(str(tmp_path / "lists"))
    store.save("bela", [{"name": "Games", "items": []}])
    monkeypatch.setattr(hs.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        store.save("bela", [])
    assert [l["name"] for l in store.load("bela")] == ["Games"]
    assert os.listdir(tmp_path / "lists") == ["bela.json"]


# ── who sees what ────────────────────────────────────────────────────────────

def test_create_list_is_personal_for_a_persons_agent_and_shared_for_the_household(tmp_path):
    svc, fake = make(tmp_path)
    assert svc.create_list("bela", "Video games") == {"list": "Video games", "kind": "personal", "created": True}
    assert not [c for c in fake.calls if "config_entries" in c[1]]           # Home Assistant never heard of it
    got = saved(tmp_path, "bela")["lists"][0]
    assert got["name"] == "Video games" and got["owner"] == "bela" and got["created_at"].endswith("Z")
    assert svc.create_list("bela", "video games list")["already_existed"] is True
    assert svc.create_list("household", "Wedding")["kind"] == "shared"         # the household agent: shared
    with pytest.raises(hs.Refused, match="Personal lists belong to one person"):
        svc.create_list("household", "Mine", shared=False)
    assert svc.create_list("gary", "Garden", shared=True)["kind"] == "shared"


def test_an_agent_never_sees_another_persons_lists(tmp_path):
    svc, _ = make(tmp_path)
    svc.create_list("bela", "Video games")
    svc.add_items("bela", "video games", ["Zelda"])
    gary = svc.list_items("gary")["lists"]
    assert [(l["list"], l["kind"]) for l in gary] == [("Shopping list", "shared")]
    for call in (lambda: svc.add_items("gary", "video games", ["Doom"]),
                 lambda: svc.tick_items("gary", "video games", ["Zelda"]),
                 lambda: svc.remove_items("gary", "video games", ["Zelda"]),
                 lambda: svc.delete_list("gary", "video games"),
                 lambda: svc.move_list("gary", "video games", "shared")):
        with pytest.raises(hs.Refused, match="no list called|no personal lists"):
            call()
    # The household agent gets no personal lists at all, and never Béla's.
    assert [l["list"] for l in svc.list_items("household")["lists"]] == ["Shopping list"]
    with pytest.raises(hs.Refused, match="no list called 'video games'"):
        svc.add_items("household", "video games", ["Doom"])
    for call in (lambda: svc.list_items("household", shared=False), lambda: svc.delete_list("household", "x"),
                 lambda: svc.move_list("household", "Shopping list", "personal")):
        with pytest.raises(hs.Refused, match="Personal lists belong to one person"):
            call()
    assert [i["text"] for i in saved(tmp_path, "bela")["lists"][0]["items"]] == ["Zelda"]
    assert not (tmp_path / "lists" / "gary.json").exists()


def test_the_person_comes_only_from_the_config(tmp_path):
    svc, _ = make(tmp_path)
    svc.create_list("bela", "Games")
    # Whatever the agent sends, the call works on its own person's lists.
    answer = hs.handle_rpc(svc, "gary", {"id": 1, "method": "tools/call", "params": {
        "name": "list_items", "arguments": {"list": "games", "person": "bela", "owner": "bela"}}})
    assert answer["result"]["isError"]
    # No personal lists without the volume, whatever the config says.
    plain = hs.Service(svc.ha, json.loads(json.dumps(AGENTS)), log=lambda m: None)
    assert plain._person("bela") == ""
    assert [l["kind"] for l in plain.list_items("bela")["lists"]] == ["shared"]


def test_tools_offered(tmp_path):
    svc, _ = make(tmp_path)
    names = lambda a: [t["name"] for t in hs.handle_rpc(svc, a, {"id": 1, "method": "tools/list"})["result"]["tools"]]
    assert "move_list" not in names("household") and "delete_list" not in names("household")
    assert {"move_list", "delete_list", "list_items", "create_list"} <= set(names("bela"))
    tools = {t["name"]: t for t in hs.handle_rpc(svc, "bela", {"id": 1, "method": "tools/list"})["result"]["tools"]}
    assert "shared" in tools["add_items"]["inputSchema"]["properties"]
    assert "PERSONAL" in tools["create_list"]["description"]
    household = {t["name"]: t for t in hs.handle_rpc(svc, "household", {"id": 1, "method": "tools/list"})["result"]["tools"]}
    assert "shared" not in household["add_items"]["inputSchema"]["properties"]
    assert "shared" not in hs.TOOLS[5]["inputSchema"]["properties"]          # the shared table is not changed
    answer = hs.handle_rpc(svc, "household", {"id": 2, "method": "tools/call",
                                              "params": {"name": "move_list", "arguments": {"name": "x", "to": "shared"}}})
    assert answer["error"]["message"] == "unknown tool: move_list"


# ── one set of tools ─────────────────────────────────────────────────────────

def test_items_on_a_personal_list(tmp_path):
    svc, fake = make(tmp_path)
    svc.create_list("bela", "Video games")
    got = svc.add_items("bela", "video games", ["Zelda", {"item": "Celeste", "details": "the farewell DLC"}, "zelda"])
    assert got == {"list": "Video games", "added": ["Zelda", "Celeste"], "already_on_it": ["Zelda"]}
    assert svc.tick_items("bela", "games", ["zel"]) == {"list": "Video games", "ticked": ["Zelda"]}
    item = saved(tmp_path, "bela")["lists"][0]["items"][0]
    assert item["done"] is True and item["done_at"] and item["added_at"]
    assert svc.add_items("bela", "video games", ["Zelda"])["back_on_the_list"] == ["Zelda"]
    assert saved(tmp_path, "bela")["lists"][0]["items"][0]["done_at"] is None
    assert svc.change_item("bela", "video games", "celeste", new_title="Celeste (again)", due="2026-12-24") == {
        "list": "Video games", "changed": "Celeste (again)"}
    with pytest.raises(hs.Refused, match="already on the list"):
        svc.change_item("bela", "video games", "celeste", new_title="zelda")
    svc.change_item("bela", "video games", "celeste", details="")
    assert svc.list_items("bela", "video games") == {"lists": [{"list": "Video games", "kind": "personal",
                                                                "open": ["Zelda", {"item": "Celeste (again)", "due": "2026-12-24"}]}]}
    assert svc.remove_items("bela", "video games", ["zelda"]) == {"list": "Video games", "removed": ["Zelda"]}
    assert fake.services() == []                                    # Home Assistant was never changed


def test_move_item_on_a_personal_list(tmp_path):
    svc, fake = make(tmp_path)
    svc.create_list("bela", "Video games")
    svc.add_items("bela", "video games", ["Zelda", "Celeste", "Hades", "Tetris"])
    svc.tick_items("bela", "video games", ["tetris"])
    got = svc.move_item("bela", "video games", "hades", to="top")
    assert got == {"list": "Video games", "moved": "Hades", "where": "at the top", "open": ["Hades", "Zelda", "Celeste"]}
    assert svc.move_item("bela", "video games", "hades", after="celeste")["open"] == ["Zelda", "Celeste", "Hades"]
    assert svc.move_item("bela", "video games", "hades", before="zelda")["open"] == ["Hades", "Zelda", "Celeste"]
    assert svc.move_item("bela", "video games", "hades", to="bottom")["open"] == ["Zelda", "Celeste", "Hades"]
    assert [i["text"] for i in saved(tmp_path, "bela")["lists"][0]["items"]] == ["Zelda", "Celeste", "Hades", "Tetris"]
    with pytest.raises(hs.Refused, match="ticked off"):
        svc.move_item("bela", "video games", "tetris", to="top")
    assert "move_item" in [t["name"] for t in hs.handle_rpc(svc, "bela", {"id": 1, "method": "tools/list"})["result"]["tools"]]
    assert fake.services() == []                                    # Home Assistant was never changed


def test_list_items_shows_both_kinds_and_finds_names_across_them(tmp_path):
    svc, fake = make(tmp_path)
    svc.create_list("bela", "Video games")
    lists = svc.list_items("bela", done=True)["lists"]
    assert [(l["list"], l["kind"]) for l in lists] == [("Shopping list", "shared"), ("Video games", "personal")]
    assert "id" in lists[0] and "id" not in lists[1]
    assert svc.add_items("bela", "shopping", ["Milk"])["list"] == "Shopping list"
    assert ("todo/add_item", {"entity_id": "todo.shopping_list", "item": "Milk"}) in fake.services()
    with pytest.raises(hs.Refused, match=r"Say which list: Shopping list \(shared\), Video games \(personal\)"):
        svc.add_items("bela", "", ["x"])


def test_the_same_name_on_both_kinds(tmp_path):
    svc, fake = make(tmp_path, {"todo.to_do": ("To do", [])})
    svc.create_list("bela", "To do")
    with pytest.raises(hs.Refused, match="could be several lists.*shared: true"):
        svc.add_items("bela", "to-do", ["x"])
    svc.add_items("bela", "to do", ["Mine"], shared=False)
    svc.add_items("bela", "to do", ["Ours"], shared=True)
    svc.add_items("bela", "my to do", ["Also mine"])
    svc.add_items("bela", "our to-do list", ["Also ours"])
    assert [i["text"] for i in saved(tmp_path, "bela")["lists"][0]["items"]] == ["Mine", "Also mine"]
    assert [i["summary"] for i in fake.lists["todo.to_do"]] == ["Ours", "Also ours"]
    # Over MCP, "shared" may come as text.
    answer = hs.handle_rpc(svc, "bela", {"id": 1, "method": "tools/call", "params": {
        "name": "list_items", "arguments": {"list": "to do", "shared": "false"}}})
    assert json.loads(answer["result"]["content"][0]["text"])["lists"][0]["kind"] == "personal"


def test_personal_lists_work_while_home_assistant_is_down(tmp_path):
    svc, fake = make(tmp_path)
    svc.create_list("bela", "Video games")
    fake.status = 0
    out = svc.list_items("bela")
    assert [l["list"] for l in out["lists"]] == ["Video games"] and "could not be read" in out["note"]
    assert svc.add_items("bela", "video games", ["Zelda"])["added"] == ["Zelda"]
    with pytest.raises(hs.Refused, match="shared lists could not be read"):
        svc.add_items("bela", "shopping", ["Milk"])


def test_delete_list(tmp_path):
    svc, _ = make(tmp_path)
    svc.create_list("bela", "Video games")
    svc.add_items("bela", "video games", ["Zelda"])
    with pytest.raises(hs.Refused, match="is a shared list"):
        svc.delete_list("bela", "shopping")
    with pytest.raises(hs.Refused, match="Say which list"):
        svc.delete_list("bela", "")
    assert svc.delete_list("bela", "video games") == {"deleted": "Video games", "kind": "personal", "items": 1}
    assert saved(tmp_path, "bela")["lists"] == []


def rpc(svc, agent, name, args, person=False):
    """A tool call as the service gets it: from an agent, or (``person``) from Logos's own screen's token."""
    out = hs.handle_rpc(svc, agent, {"id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
                        person=person)
    if "error" in out:
        return out["error"]["message"]
    text = out["result"]["content"][0]["text"]
    return text if out["result"]["isError"] else json.loads(text)


def test_a_shared_list_is_deleted_only_from_the_lists_screen(tmp_path):
    # 4 Dec: the Lists screen deletes a shared list (its person pressed Delete and said yes); an agent never does.
    lists = {"todo.shopping_list": ("Shopping list", []),
             "todo.garden": ("Garden", [{"summary": "Seeds", "status": "needs_action"},
                                        {"summary": "Rake", "status": "completed"}])}
    svc, fake = make(tmp_path, lists, entries=[{"entry_id": "e7", "domain": "local_todo", "title": "Garden"}])
    # An agent: refused, whichever agent, and the household agent is not even offered the tool.
    assert "is a shared list" in rpc(svc, "bela", "delete_list", {"name": "garden"})
    assert rpc(svc, "household", "delete_list", {"name": "garden"}) == "unknown tool: delete_list"
    assert fake.deleted == [] and "todo.garden" in fake.lists
    # The screen, through the household agent (someone whose own agent has no lists) or a person's own agent.
    assert rpc(svc, "household", "delete_list", {"name": "garden"}, person=True) == {
        "deleted": "Garden", "kind": "shared", "items": 2}
    assert fake.deleted == ["e7"] and "todo.garden" not in fake.lists
    # The same name on both kinds: shared says which; a person's own list is theirs alone, even from the screen.
    svc.create_list("bela", "Shopping list")
    assert "Not done" in rpc(svc, "gary", "delete_list", {"name": "shopping list", "shared": False}, person=True)
    assert rpc(svc, "bela", "delete_list", {"name": "shopping list", "shared": False}, person=True)["kind"] == "personal"
    assert [l["kind"] for l in svc.list_items("bela")["lists"]] == ["shared"]


def test_a_shared_list_that_cannot_be_deleted_stays_and_says_why(tmp_path):
    svc, fake = make(tmp_path, entries=[{"entry_id": "e2", "domain": "local_todo", "title": "Other"}])
    said = rpc(svc, "household", "delete_list", {"name": "shopping"}, person=True)
    assert "isn't a Local To-do list" in said and "Home Assistant app" in said and fake.deleted == []
    svc, fake = make(tmp_path / "b", admin=False)
    assert "admin access" in rpc(svc, "household", "delete_list", {"name": "shopping"}, person=True)
    assert "todo.shopping_list" in fake.lists


def test_clearing_an_items_notes_and_due_date(tmp_path):
    lists = {"todo.jobs": ("Jobs", [{"summary": "Paint", "status": "needs_action", "description": "hall", "due": "2026-12-24"}])}
    svc, fake = make(tmp_path, lists)
    svc.change_item("household", "jobs", "paint", details="", due="")
    item = fake.lists["todo.jobs"][0]
    assert item["description"] is None and item["due"] is None          # Home Assistant clears them with null


# ── moving a list ────────────────────────────────────────────────────────────

def test_move_a_personal_list_to_shared(tmp_path):
    svc, fake = make(tmp_path)
    svc.create_list("bela", "Wedding")
    svc.add_items("bela", "wedding", ["Rings", {"item": "Music", "details": "a string quartet"}, "Cake"])
    svc.tick_items("bela", "wedding", ["cake"])
    got = svc.move_list("bela", "wedding", "shared")
    assert got == {"list": "Wedding", "kind": "shared", "id": "todo.wedding", "moved_items": 2, "ticked_items_left_out": 1}
    assert [(i["summary"], i.get("description")) for i in fake.lists["todo.wedding"]] == [
        ("Rings", None), ("Music", "a string quartet")]
    assert saved(tmp_path, "bela")["lists"] == []
    assert [l["kind"] for l in svc.list_items("gary")["lists"] if l["list"] == "Wedding"] == ["shared"]


def test_moving_to_shared_without_the_admin_login_changes_nothing(tmp_path):
    svc, fake = make(tmp_path, admin=False)
    svc.create_list("bela", "Wedding")
    svc.add_items("bela", "wedding", ["Rings"])
    with pytest.raises(hs.Refused, match="needs Home Assistant admin"):
        svc.move_list("bela", "wedding", "shared")
    assert [i["text"] for i in saved(tmp_path, "bela")["lists"][0]["items"]] == ["Rings"]


def test_move_a_shared_list_to_personal(tmp_path):
    # Only from the Lists screen (4 Dec): its person pressed "Make mine" and said yes.
    lists = {"todo.shopping_list": ("Shopping list", []),
             "todo.video_games": ("Video games", [{"summary": "Zelda", "status": "needs_action", "description": "TOTK"},
                                                  {"summary": "Doom", "status": "completed"}])}
    svc, fake = make(tmp_path, lists, entries=[{"entry_id": "e9", "domain": "local_todo", "title": "Video games"},
                                               {"entry_id": "e2", "domain": "local_todo", "title": "Other"}],
                     platforms={"todo.shopping_list": "shopping_list", "todo.video_games": "local_todo"})
    got = rpc(svc, "bela", "move_list", {"name": "video games", "to": "personal"}, person=True)
    assert got == {"list": "Video games", "kind": "personal", "moved_items": 2, "shared_list_removed": True}
    assert fake.deleted == ["e9"]
    items = saved(tmp_path, "bela")["lists"][0]["items"]
    assert [(i["text"], i["done"], i.get("details")) for i in items] == [("Zelda", False, "TOTK"), ("Doom", True, None)]
    assert [l["list"] for l in svc.list_items("gary")["lists"]] == ["Shopping list"]   # Gary no longer sees it


def test_an_agent_never_makes_a_household_list_personal(tmp_path):
    # 4 Dec: household lists are the household's. A person's own agent may add, tick and change their items, and
    # copy them; never take the list (nor delete it: test_a_shared_list_is_deleted_only_from_the_lists_screen).
    lists = {"todo.video_games": ("Video games", [{"summary": "Zelda", "status": "needs_action"}])}
    svc, fake = make(tmp_path, lists, entries=[{"entry_id": "e9", "domain": "local_todo", "title": "Video games"}])
    for said in (rpc(svc, "bela", "move_list", {"name": "video games", "to": "personal"}),
                 rpc(svc, "bela", "move_list", {"name": "video games", "to": "personal", "copy": False})):
        assert "household list" in said and "Lists screen" in said
    with pytest.raises(hs.Refused, match="an agent can't make it personal"):
        svc.move_list("bela", "video games", "personal")
    assert fake.deleted == [] and "todo.video_games" in fake.lists
    assert not (tmp_path / "lists" / "bela.json").exists()
    # A copy is fine: the household list stays as it is.
    assert rpc(svc, "bela", "move_list", {"name": "video games", "to": "personal", "copy": True}) == {
        "list": "Video games", "kind": "personal", "copied_items": 1, "shared_list_kept": True}
    assert fake.deleted == [] and [i["summary"] for i in fake.lists["todo.video_games"]] == ["Zelda"]
    assert [i["text"] for i in saved(tmp_path, "bela")["lists"][0]["items"]] == ["Zelda"]
    svc.add_items("bela", "video games", ["Doom"], shared=True)            # its items: as before
    # Its person's own lists go on as before.
    svc.create_list("bela", "Books")
    assert svc.move_list("bela", "books", "shared")["kind"] == "shared"


def nothing_changed(tmp_path, fake, before=None):
    assert fake.deleted == [] and "todo.shopping_list" in fake.lists
    path = tmp_path / "lists" / "bela.json"
    assert (json.loads(path.read_text()) if path.exists() else None) == before


def test_a_shared_list_that_cannot_leave_home_assistant_is_refused_before_anything_is_copied(tmp_path):
    # The household admin's "Make mine" on the Shopping List integration's list made a copy and the list stayed (4 Dec).
    svc, fake = make(tmp_path, platforms={"todo.shopping_list": "shopping_list"},
                     entries=[{"entry_id": "e1", "domain": "local_todo", "title": "Shopping list"}])   # same name: not it
    said = rpc(svc, "bela", "move_list", {"name": "shopping", "to": "personal"}, person=True)
    assert said == ("Not done: “Shopping list” can't be made yours: it's Home Assistant's built-in shopping list, which "
                    "Logos can't remove. Nothing was changed. You can copy its items to a list of your own instead.")
    nothing_changed(tmp_path, fake)
    # Without the admin login.
    svc, fake = make(tmp_path / "b", admin=False)
    said = rpc(svc, "bela", "move_list", {"name": "shopping", "to": "personal"}, person=True)
    assert "can't be made yours" in said and "admin login" in said
    nothing_changed(tmp_path / "b", fake)
    # Renamed in Home Assistant: its entry has the name it was made under.
    svc, fake = make(tmp_path / "c", platforms={"todo.shopping_list": "local_todo"},
                     entries=[{"entry_id": "e1", "domain": "local_todo", "title": "Groceries"}])
    assert "renamed in Home Assistant" in rpc(svc, "bela", "move_list", {"name": "shopping", "to": "personal"}, person=True)
    nothing_changed(tmp_path / "c", fake)
    # Another integration; and, with no registry to read, no entry of that name.
    svc, fake = make(tmp_path / "d", platforms={"todo.shopping_list": "google_tasks"})
    assert "google tasks integration" in rpc(svc, "bela", "move_list", {"name": "shopping", "to": "personal"}, person=True)
    svc, fake = make(tmp_path / "e", entries=[{"entry_id": "e2", "domain": "local_todo", "title": "Other"}])
    assert "isn't a Local To-do list" in rpc(svc, "bela", "move_list", {"name": "shopping", "to": "personal"}, person=True)
    nothing_changed(tmp_path / "e", fake)
    # Two entries with the same name: never guess.
    svc, fake = make(tmp_path / "f", {"todo.x": ("X", [])}, entries=[
        {"entry_id": "e1", "domain": "local_todo", "title": "X"}, {"entry_id": "e2", "domain": "local_todo", "title": "x"}])
    assert "can't be made yours" in rpc(svc, "bela", "move_list", {"name": "x", "to": "personal"}, person=True)
    assert fake.deleted == [] and not (tmp_path / "f" / "lists" / "bela.json").exists()
    # The screen's "Copy to mine" instead: copied, the list stays.
    svc, fake = make(tmp_path / "g", platforms={"todo.shopping_list": "shopping_list"})
    assert rpc(svc, "bela", "move_list", {"name": "shopping", "to": "personal", "copy": True}, person=True)[
        "shared_list_kept"] is True
    assert fake.deleted == [] and [i["text"] for i in saved(tmp_path / "g", "bela")["lists"][0]["items"]] == ["Peas"]


def test_a_move_that_home_assistant_does_not_finish_takes_the_copy_back(tmp_path, monkeypatch):
    entries = [{"entry_id": "e1", "domain": "local_todo", "title": "Shopping list"}]
    # A new personal list: gone again.
    svc, fake = make(tmp_path, entries=entries)
    svc.create_list("bela", "Books")
    before = saved(tmp_path, "bela")
    monkeypatch.setattr(hs.ListMaker, "remove", lambda self, name: False)    # gone from under the check
    said = rpc(svc, "bela", "move_list", {"name": "shopping", "to": "personal"}, person=True)
    assert "Home Assistant did not remove it" in said and "no copy was kept" in said
    nothing_changed(tmp_path, fake, before)
    # A personal list of that name already: its items exactly as they were.
    svc, fake = make(tmp_path / "b", entries=entries)
    svc.create_list("bela", "Shopping list")
    svc.add_items("bela", "shopping list", ["Eggs"], shared=False)
    svc.tick_items("bela", "shopping list", ["eggs"], shared=False)
    before = saved(tmp_path / "b", "bela")

    def refused(self, name):
        raise hs.Refused("Home Assistant refused the admin login used for creating lists.")
    monkeypatch.setattr(hs.ListMaker, "remove", refused)
    said = rpc(svc, "bela", "move_list", {"name": "shopping", "to": "personal"}, person=True)
    assert "did not remove it (Home Assistant refused the admin login" in said
    nothing_changed(tmp_path / "b", fake, before)


def test_the_lists_screen_is_told_which_household_lists_cannot_be_made_personal(tmp_path):
    lists = {"todo.shopping_list": ("Shopping list", []), "todo.garden": ("Garden", [])}
    svc, fake = make(tmp_path, lists, platforms={"todo.shopping_list": "shopping_list", "todo.garden": "local_todo"},
                     entries=[{"entry_id": "e7", "domain": "local_todo", "title": "Garden"}])
    svc.create_list("bela", "Books")
    got = {l["list"]: l for l in rpc(svc, "bela", "list_items", {}, person=True)["lists"]}
    assert got["Shopping list"]["movable"] is False and "built-in shopping list" in got["Shopping list"]["not_movable"]
    assert "movable" not in got["Garden"] and "movable" not in got["Books"]
    one = rpc(svc, "bela", "list_items", {"list": "shopping list"}, person=True)["lists"][0]
    assert one["movable"] is False
    # An agent is never offered the move, so it is not told (and no admin read is made for it).
    reads = len([c for c in fake.calls if c[1].startswith("/api/config/config_entries/entry")])
    assert all("movable" not in l for l in rpc(svc, "bela", "list_items", {})["lists"])
    assert len([c for c in fake.calls if c[1].startswith("/api/config/config_entries/entry")]) == reads
    # Without the admin login, none can.
    svc, _ = make(tmp_path / "b", lists, admin=False)
    assert all(l["movable"] is False and "admin login" in l["not_movable"]
               for l in rpc(svc, "bela", "list_items", {}, person=True)["lists"])
    # The screen deletes no same-named Local To-do list in place of Home Assistant's own shopping list.
    svc, fake = make(tmp_path / "c", platforms={"todo.shopping_list": "shopping_list"},
                     entries=[{"entry_id": "e1", "domain": "local_todo", "title": "Shopping list"}])
    assert "built-in shopping list" in rpc(svc, "household", "delete_list", {"name": "shopping"}, person=True)
    assert fake.deleted == []


def test_move_list_checks_its_arguments(tmp_path):
    svc, _ = make(tmp_path)
    with pytest.raises(hs.Refused, match="Say to"):
        svc.move_list("bela", "shopping", "elsewhere")
    with pytest.raises(hs.Refused, match="Say which list"):
        svc.move_list("bela", "", "shared")


# ── the host ─────────────────────────────────────────────────────────────────

def test_list_owner():
    assert hh.list_owner({"owners": ["bela"]}) == "bela"
    assert hh.list_owner({"owners": ["gary", "bela"]}) == ""
    assert hh.list_owner({"owners": ["gary"], "role": "household"}) == ""
    assert hh.list_owner({"owners": []}) == "" and hh.list_owner({}) == ""
    assert hh.list_owner({"owners": ["../x"]}) == ""


def test_up_gives_the_service_a_private_lists_volume_and_each_agent_its_person(tmp_path):
    env = write_settings(tmp_path, "HA_URL=http://192.0.2.10\nHA_TOKEN=ha-secret\n")
    agents = {"household": {"name": "household", "role": "household", "owners": ["gary", "bela"],
                            "house": {"enabled": True, "domains": ["todo"]}},
              "bela": {"name": "bela", "owners": ["bela"], "house": {"enabled": True, "domains": ["todo"]}}}
    rt = FakeRuntime(env, agents, {"logos-home-household": "LOGOS_HOUSE_TOKEN=tok\n",
                                   "logos-home-bela": "LOGOS_HOUSE_TOKEN=btok\n"})
    assert hh.HouseHost(rt).up() is True
    cfg = json.loads([i for i in rt.inputs if i][0])
    assert cfg["agents"]["bela"]["person"] == "bela" and "person" not in cfg["agents"]["household"]
    assert ["docker", "volume", "create", "logos-lists"] in rt.calls
    (start,) = [c for c in rt.calls if c[:3] == ["docker", "run", "-d"]]
    assert "logos-lists:/lists" in start and "HOUSE_LISTS=/lists" in start and "--read-only" in start
    assert any("chmod 0700 /l" in " ".join(c) for c in rt.calls)


def test_every_agent_that_works_the_lists_gets_the_screens_own_token_in_the_config():
    # 4 Dec: the Lists screen deletes a shared list with the agent's dashboard token, lowered or not; an agent with no
    # lists gets none, and without the tokens the config is as before.
    agents = {"household": {"house": {"enabled": True, "domains": ["light", "todo"]}},
              "lamp": {"house": {"enabled": True, "domains": ["light"]}}}
    tokens = {"household": "t-h", "lamp": "t-l"}
    ha = {"url": "http://192.0.2.10", "token": "x"}
    cfg = hh.service_config(agents, tokens, ha, list_screens={"household": "d-h", "lamp": "d-l", "gone": "d-g"})
    assert cfg["agents"]["household"][hh.DASHBOARD_TOKEN] == "d-h"
    assert hh.DASHBOARD_TOKEN not in cfg["agents"]["lamp"] and "gone" not in cfg["agents"]
    assert hh.DASHBOARD_TOKEN not in json.dumps(hh.service_config(agents, tokens, ha))


def renaming_ws(fake, fail=""):
    """Home Assistant's websocket for the admin login, as far as a rename goes: the entity registry's name is what the
    list is shown under, the config entry keeps its own title. ``fail``: a command type it refuses."""
    sent, was = [], {}

    def ws(url, token, commands):
        assert token == ADMIN                                  # only the admin login renames lists
        for c in commands:
            sent.append(c)
            if c["type"] == fail:
                raise ValueError(f"Home Assistant refused {fail}")
            if c["type"] == "config/entity_registry/update":
                for s in fake.states:
                    if s["entity_id"] == c["entity_id"]:
                        was.setdefault(c["entity_id"], s["attributes"]["friendly_name"])
                        s["attributes"]["friendly_name"] = c["name"] or was[c["entity_id"]]
            elif c["type"] == "config_entries/update":
                for e in fake.entries:
                    if e["entry_id"] == c["entry_id"]:
                        e["title"] = c["title"]
        return [{} for _ in commands]
    ws.sent = sent
    return ws


def test_a_list_is_renamed_only_from_the_lists_screen(tmp_path):
    # 9 Dec: "edit list titles (personal and shared lists)". A person on the Lists screen renames a list of their own
    # or a shared one; its items stay; an agent is never offered it and is refused.
    lists = {"todo.shopping_list": ("Shopping list", []),
             "todo.garden": ("Garden", [{"summary": "Seeds", "status": "needs_action"},
                                        {"summary": "Rake", "status": "completed"}])}
    svc, fake = make(tmp_path, lists, entries=[{"entry_id": "e7", "domain": "local_todo", "title": "Garden"}])
    ws = svc.lists_admin._ha.ws = renaming_ws(fake)
    svc.create_list("bela", "Video games")
    svc.add_items("bela", "video games", ["Zelda"])
    svc.create_list("bela", "Books")
    tools = hs.handle_rpc(svc, "bela", {"id": 1, "method": "tools/list"}, person=True)["result"]["tools"]
    assert "rename_list" not in [t["name"] for t in tools]          # no model is shown it
    assert "unknown tool" in rpc(svc, "bela", "rename_list", {"name": "Video games", "new_name": "Games"})
    assert saved(tmp_path, "bela")["lists"][0]["name"] == "Video games" and not ws.sent

    # A personal list: the same list, its items as they were, under the new name.
    out = rpc(svc, "bela", "rename_list", {"name": "video games", "new_name": " Games  to play ", "shared": False}, person=True)
    assert out == {"list": "Games to play", "kind": "personal", "renamed_from": "Video games"}
    mine = saved(tmp_path, "bela")["lists"]
    assert [l["name"] for l in mine] == ["Games to play", "Books"] and [i["text"] for i in mine[0]["items"]] == ["Zelda"]
    # Not onto another of your lists, not a name with other signs in it, not nothing; only its capitals is fine.
    assert "already have a list called “Books”" in rpc(svc, "bela", "rename_list", {"name": "Games to play", "new_name": "books", "shared": False}, person=True)
    assert "letters, numbers" in rpc(svc, "bela", "rename_list", {"name": "Books", "new_name": "Books!", "shared": False}, person=True)
    assert "Say what" in rpc(svc, "bela", "rename_list", {"name": "Books", "new_name": " ", "shared": False}, person=True)
    assert rpc(svc, "bela", "rename_list", {"name": "Books", "new_name": "BOOKS", "shared": False}, person=True)["list"] == "BOOKS"
    # Another person's list is not there to rename.
    assert "Games to play" not in str(rpc(svc, "gary", "rename_list", {"name": "Games to play", "new_name": "Mine", "shared": False}, person=True)) \
        or saved(tmp_path, "bela")["lists"][0]["name"] == "Games to play"
    assert saved(tmp_path, "bela")["lists"][0]["name"] == "Games to play"

    # A shared list: renamed in Home Assistant with the admin login, the name shown and the entry's title together.
    out = rpc(svc, "household", "rename_list", {"name": "garden", "new_name": "Allotment"}, person=True)
    assert out == {"list": "Allotment", "kind": "shared", "id": "todo.garden", "renamed_from": "Garden"}
    assert ws.sent == [{"type": "config/entity_registry/update", "entity_id": "todo.garden", "name": "Allotment"},
                       {"type": "config_entries/update", "entry_id": "e7", "title": "Allotment"}]
    seen = svc.list_items("household", "allotment", done=True)["lists"][0]
    assert seen["list"] == "Allotment" and "Seeds" in str(seen["open"]) and "Rake" in str(seen["done"])
    # Still one Logos can delete afterwards (the entry's title went with it).
    assert rpc(svc, "household", "delete_list", {"name": "Allotment"}, person=True)["deleted"] == "Allotment"


def test_a_shared_list_that_cannot_be_renamed_is_left_alone(tmp_path):
    lists = {"todo.shopping_list": ("Shopping list", []), "todo.garden": ("Garden", []), "todo.jobs": ("Jobs", [])}
    svc, fake = make(tmp_path, lists, entries=[{"entry_id": "e7", "domain": "local_todo", "title": "Garden"}])
    ws = svc.lists_admin._ha.ws = renaming_ws(fake)
    # Not a Local To-do list made under this name (the built-in shopping list, one renamed in Home Assistant).
    assert "can't be renamed here" in rpc(svc, "household", "rename_list", {"name": "Shopping list", "new_name": "Food"}, person=True)
    # Not onto another shared list.
    assert "already a shared list called “Jobs”" in rpc(svc, "household", "rename_list", {"name": "Garden", "new_name": "jobs"}, person=True)
    assert not ws.sent
    # Home Assistant refuses the entry's title: the name shown is put back, so the two never disagree.
    ws = svc.lists_admin._ha.ws = renaming_ws(fake, fail="config_entries/update")
    assert "nothing was changed" in rpc(svc, "household", "rename_list", {"name": "Garden", "new_name": "Allotment"}, person=True)
    assert [c.get("name", c.get("title")) for c in ws.sent] == ["Allotment", "Allotment", None]
    assert fake.entries[0]["title"] == "Garden"
    assert svc.list_items("household", "garden")["lists"][0]["list"] == "Garden"
    # No admin login: said so.
    svc.lists_admin = None
    assert "needs Home Assistant admin access" in rpc(svc, "household", "rename_list", {"name": "Garden", "new_name": "Allotment"}, person=True)
