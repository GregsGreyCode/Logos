"""gateway/panels.py: the store, versions, folding, restore, pruning, file mode."""
import os
import stat

import pytest

from gateway import panel_kinds as pk
from gateway import panels as pn

A, B, C = ("of_" + c * 24 for c in "abc")
SAM, JO = "@sam:example.org", "@jo:example.org"
DAY = 86400


class Clock:
    t = 1_800_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    return pn.Panels(tmp_path / "people" / "panels.db", clock)


def make(store, **more):
    args = dict(room="!r:example.org", thread="", agent="gary", kind="compare", title="Kettles",
                data={"offers": [{"id": A}, {"id": B}]}, made_by=SAM, from_event="")
    args.update(more)
    return store.create(**args)


def test_the_file_is_private(tmp_path):
    pn.Panels(tmp_path / "people" / "panels.db")
    assert stat.S_IMODE(os.stat(tmp_path / "people" / "panels.db").st_mode) == 0o600
    assert stat.S_IMODE(os.stat(tmp_path / "people").st_mode) == 0o700


def test_create_get_list(store):
    row = make(store)
    assert row["id"].startswith("pn_") and len(row["id"]) == 27 and row["v"] == 1
    assert store.get(row["id"])["data"] == {"offers": [{"id": A}, {"id": B}]}
    assert [r["id"] for r in store.list("!r:example.org", "")] == [row["id"]]
    assert store.list("!r:example.org", "$t") == [] and store.list("!other:example.org", "") == []


def test_bad_data_is_refused(store):
    with pytest.raises(pk.PanelError):
        make(store, data={"offers": [{"id": A}]})
    with pytest.raises(pk.PanelError):
        make(store, kind="draft")
    with pytest.raises(pk.PanelError):
        make(store, title="x" * 81)


def test_from_event_makes_one_panel(store):
    one = make(store, from_event="$e1")
    again = make(store, from_event="$e1")
    assert again["id"] == one["id"]
    assert make(store, from_event="$e2")["id"] != one["id"]
    assert make(store)["id"] != make(store)["id"]                 # no event: always new
    store.delete(one["id"])
    assert make(store, from_event="$e1")["id"] != one["id"]


def test_edit_makes_a_version_and_full_copies(store, clock):
    row = make(store)
    clock.t += 100
    new = store.update(row["id"], 1, [{"op": "set", "id": A, "note": "cheap"}], SAM)
    assert new["v"] == 2 and new["data"]["offers"][0]["note"] == "cheap" and new["updated_by"] == SAM
    assert [v["v"] for v in store.versions(row["id"])] == [2, 1]
    assert store.versions(row["id"])[0]["what"] == "Changed a note"


def test_own_edits_within_a_minute_fold(store, clock):
    row = make(store)
    clock.t += 100
    store.update(row["id"], 1, [{"op": "set", "id": A, "note": "a"}], SAM)
    clock.t += 30
    r3 = store.update(row["id"], 2, [{"op": "set", "id": A, "note": "ab"}], SAM)
    assert r3["v"] == 3
    assert [v["v"] for v in store.versions(row["id"])] == [3, 1]       # 2 folded into 3
    clock.t += 30
    store.update(row["id"], 3, [{"op": "set", "id": A, "note": "abc"}], JO)          # another person: own version
    assert [v["v"] for v in store.versions(row["id"])] == [4, 3, 1]
    clock.t += 90
    store.update(row["id"], 4, [{"op": "set", "id": A, "note": "abcd"}], JO)         # too late: own version
    assert [v["v"] for v in store.versions(row["id"])] == [5, 4, 3, 1]


def test_an_agent_edit_never_folds_and_clears_nothing_for_the_person(store, clock):
    row = make(store)
    clock.t += 5
    store.update(row["id"], 1, [{"op": "set", "id": A, "note": "x"}], "agent")
    clock.t += 5
    store.update(row["id"], 2, [{"op": "set", "id": B, "note": "y"}], "agent")
    assert len(store.versions(row["id"])) == 3


def test_stale_edits_merge_per_item_and_clash_on_the_same_item(store, clock):
    row = make(store)
    clock.t += 100
    store.update(row["id"], 1, [{"op": "set", "id": A, "note": "mine"}], SAM)
    merged = store.update(row["id"], 1, [{"op": "set", "id": B, "note": "theirs"}], JO)   # other item: merges
    assert merged["data"]["offers"][0]["note"] == "mine" and merged["data"]["offers"][1]["note"] == "theirs"
    with pytest.raises(pn.Conflict) as e:
        store.update(row["id"], 1, [{"op": "set", "id": A, "note": "clash"}], JO)
    assert e.value.ids == [A] and e.value.v == 3 and e.value.data["offers"][0]["note"] == "mine"
    with pytest.raises(pn.Conflict) as e:                         # replace against any change clashes
        store.update(row["id"], 1, [{"op": "replace", "data": {"offers": [{"id": A}, {"id": C}]}}], JO)
    assert e.value.ids == sorted([A, B])


def test_title_edits_and_clash(store, clock):
    row = make(store)
    clock.t += 100
    store.update(row["id"], 1, [{"op": "title", "title": "Kettles v2"}], SAM)
    assert store.get(row["id"])["title"] == "Kettles v2"
    with pytest.raises(pn.Conflict):
        store.update(row["id"], 1, [{"op": "title", "title": "Other"}], JO)
    assert store.update(row["id"], 1, [{"op": "set", "id": A, "note": "x"}], JO)["title"] == "Kettles v2"


def test_bad_edits(store):
    row = make(store)
    for ops in ([], [{"op": "set", "id": C, "note": "x"}], [{"op": "del", "id": A}, {"op": "del", "id": B}], ["x"]):
        with pytest.raises(pk.PanelError):
            store.update(row["id"], 1, ops, SAM)
    with pytest.raises(pk.PanelError):
        store.update(row["id"], 9, [{"op": "set", "id": A, "note": "x"}], SAM)
    with pytest.raises(KeyError):
        store.update("pn_" + "0" * 24, 1, [{"op": "set", "id": A, "note": "x"}], SAM)
    assert store.get(row["id"])["v"] == 1


def test_restore_is_a_new_version(store, clock):
    row = make(store)
    clock.t += 100
    store.update(row["id"], 1, [{"op": "title", "title": "Changed"}, {"op": "del", "id": B}], "agent")
    clock.t += 100
    back = store.restore(row["id"], 1, SAM)
    assert back["v"] == 3 and back["title"] == "Kettles" and len(back["data"]["offers"]) == 2
    assert store.versions(row["id"])[0]["what"] == "Restored version 1"
    with pytest.raises(KeyError):
        store.restore(row["id"], 99, SAM)


def test_only_fifty_versions_are_kept(store, clock):
    row = make(store)
    for n in range(60):
        clock.t += 100
        store.update(row["id"], store.get(row["id"])["v"], [{"op": "set", "id": A, "note": f"n{n}"}], "agent")
    vs = [v["v"] for v in store.versions(row["id"])]
    assert len(vs) == 50 and vs[0] == 61 and vs[-1] == 12


def test_a_compare_goes_after_30_days_and_its_record_30_later(store, clock):
    row = make(store, from_event="$e")
    clock.t += 29 * DAY
    make(store)
    assert store.get(row["id"]) is not None
    clock.t += 2 * DAY
    other = make(store)                                              # a write prunes
    assert store.get(row["id"]) is None and store.get(row["id"], include_gone=True)["gone"] == 1
    assert store.get(other["id"]) is not None
    clock.t += 30 * DAY
    make(store)
    assert store.get(row["id"], include_gone=True) is None and store.versions(row["id"]) == []


def test_delete_hides_it(store):
    row = make(store)
    assert store.delete(row["id"]) and not store.delete(row["id"])
    assert store.get(row["id"]) is None and store.list("!r:example.org", "") == []
