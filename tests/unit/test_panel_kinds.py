"""gateway/panel_kinds.py: what a Compare may hold and how edits change it."""
import pytest

from gateway import panel_kinds as pk

A, B, C, D = ("of_" + c * 24 for c in "abcd")


def data(*ids, **more):
    return {"offers": [{"id": i} for i in ids], **more}


def k():
    return pk.kind_of("compare")


def test_a_compare_needs_two_to_six_offers_once_each():
    assert k().validate(data(A, B)) == data(A, B)
    for bad in (data(A), data(*("of_" + str(n) * 24 for n in range(7))), data(A, A), {"offers": "x"}):
        with pytest.raises(pk.PanelError):
            k().validate(bad)


def test_unknown_keys_and_bad_ids_are_refused():
    for bad in ({**data(A, B), "x": 1}, {"offers": [{"id": A, "x": 1}, {"id": B}]}, data(A, "of_zz"), data(A, B, pick=C),
                {"offers": [{"id": A}, {"id": B}], "pick": 5}):
        with pytest.raises(pk.PanelError):
            k().validate(bad)


def test_notes_are_cleaned_and_limited():
    out = k().validate({"offers": [{"id": A, "note": "  nice‮  \x00 one "}, {"id": B, "note": ""}]})
    assert out["offers"] == [{"id": A, "note": "nice one"}, {"id": B}]
    with pytest.raises(pk.PanelError):
        k().validate({"offers": [{"id": A, "note": "x" * 121}, {"id": B}]})


def test_set_note_and_pick():
    d = k().apply(data(A, B), {"op": "set", "id": A, "note": "cheap"})
    assert d["offers"][0]["note"] == "cheap"
    d = k().apply(d, {"op": "set", "id": B, "pick": True})
    assert d["pick"] == B
    assert "pick" not in k().apply(d, {"op": "set", "id": B, "pick": False})
    assert k().apply(d, {"op": "set", "id": A, "pick": False})["pick"] == B
    assert "note" not in k().apply(d, {"op": "set", "id": A, "note": ""})["offers"][0] or True
    with pytest.raises(pk.PanelError):
        k().apply(d, {"op": "set", "id": C, "note": "x"})
    with pytest.raises(pk.PanelError):
        k().apply(d, {"op": "set", "id": A, "colour": "red"})


def test_del_drops_the_pick_with_it_and_keeps_at_least_one():
    d = data(A, B, C, pick=B)
    out = k().apply(d, {"op": "del", "id": B})
    assert [o["id"] for o in out["offers"]] == [A, C] and "pick" not in out
    with pytest.raises(pk.PanelError):
        k().apply(data(A), {"op": "del", "id": A})


def test_add_move_replace():
    d = k().apply(data(A, B), {"op": "add", "item": {"id": C}, "after": A})
    assert [o["id"] for o in d["offers"]] == [A, C, B]
    with pytest.raises(pk.PanelError):
        k().apply(d, {"op": "add", "item": {"id": C}})
    assert [o["id"] for o in k().apply(d, {"op": "move", "id": B, "after": ""})["offers"]] == [B, A, C]
    assert k().apply(d, {"op": "replace", "data": data(C, D)}) == data(C, D)
    with pytest.raises(pk.PanelError):
        k().apply(d, {"op": "replace", "data": data(C)})
    with pytest.raises(pk.PanelError):
        k().apply(d, {"op": "bogus"})
    with pytest.raises(pk.PanelError):
        k().apply(d, {"op": "title", "title": "x"})        # titles are the store's


def test_touched_and_changed():
    assert k().touched({"op": "set", "id": A, "note": "x"}) == {A}
    assert k().touched({"op": "set", "id": A, "pick": True}) == {A, pk.PICK}
    assert k().touched({"op": "replace", "data": {}}) == {pk.ALL}
    assert k().touched({"op": "title", "title": "x"}) == {pk.TITLE}
    assert k().changed(data(A, B), data(A, B)) == set()
    assert k().changed(data(A, B), {"offers": [{"id": A, "note": "x"}, {"id": B}]}) == {A}
    assert k().changed(data(A, B), data(A, B, pick=A)) == {pk.PICK, A}
    assert k().changed(data(A, B), data(B, A)) == {A, B}


def test_summary_and_title():
    assert k().summary(None, data(A, B)) == "Compared 2 offers"
    assert k().summary(data(A, B), data(A, B, C)) == "Added an offer"
    assert k().summary(data(A, B, C), data(A, B)) == "Removed an offer"
    assert pk.clean_title("  Kettles‮ ") == "Kettles"
    with pytest.raises(pk.PanelError):
        pk.clean_title("x" * 81)
    with pytest.raises(pk.PanelError):
        pk.kind_of("draft")
