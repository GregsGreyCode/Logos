"""A household's permissions table that is there but cannot be read (7 Dec). It came back as an empty table, the next
change was saved on top of it, and every lowered cell of the household was gone, its ``.bak`` one save later. Now:
with no file the table is empty, as before; one that cannot be read is never written over, by a person's change (the
page says "Nothing was changed: the permissions of this household could not be read.") or by `up` and the
dashboard's own look (which leave that household alone and say so in the log). What is enforced meanwhile is its
last good copy (the owner's decision, 7 Dec): what was lowered stays lowered."""
import json
import logging

import pytest

from gateway import permission_table as pt
from tests.unit.test_permission_restart import LOWER, Site

GOOD = {"agents": {"alex": {"email.read": "none"}}, "log": []}
BROKEN = '{"agents": {"alex": {"email.read": "none"'


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos")}


def break_it(env, hid="home", text=BROKEN):
    pt.save(env, hid, GOOD)
    path = pt.folder(env) / f"{hid}.json"
    path.write_text(text)
    return path


def test_no_file_is_an_empty_table_and_is_written(env):
    assert pt.load(env, "home") == pt.load(env, "home", strict=True) == {"agents": {}, "log": []}
    pt.save(env, "home", GOOD)
    assert pt.load(env, "home", strict=True)["agents"] == GOOD["agents"]


@pytest.mark.parametrize("text", [BROKEN, "", "[]", '"agents"'])
def test_one_that_cannot_be_read_is_never_written_over(env, text, caplog):
    pt.save(env, "home", GOOD)
    pt.save(env, "home", GOOD)                                      # so the .bak is the good table
    path = break_it(env, text=text)
    bak = path.with_suffix(".json.bak")
    with pytest.raises(pt.Unreadable) as e:
        pt.load(env, "home", strict=True)
    assert str(e.value) == "the permissions of this household could not be read" and isinstance(e.value, RuntimeError)
    with pytest.raises(pt.Unreadable):
        pt.save(env, "home", {"agents": {}, "log": []})
    assert path.read_text() == text and json.loads(bak.read_text())["agents"] == GOOD["agents"]
    with caplog.at_level(logging.WARNING):                          # read from its last good copy, and said once
        assert pt.load(env, "home")["agents"] == GOOD["agents"] == pt.load(env, "home")["agents"]
    assert len([r for r in caplog.records if "cannot be read" in r.getMessage()]) == 1
    path.write_text(bak.read_text())                                # put right by hand: it reads, and is written, again
    assert pt.load(env, "home", strict=True)["agents"] == GOOD["agents"]
    pt.save(env, "home", {"agents": {}, "log": []})
    assert pt.load(env, "home")["agents"] == {}


def test_up_and_the_dashboards_look_leave_it_alone_and_still_do_the_others(env, caplog):
    pt.save(env, "other", {"agents": {"sam": {"email.read": "none"}}, "log": []})
    path = break_it(env)
    with caplog.at_level(logging.WARNING):
        assert pt.note_built(env, "alex", as_built=True) == []      # (this one saved every household, read or not)
        took = pt.note_built(env, "sam")
        pt.note_routines(env, "alex")
        told = pt.take_took(env)
    assert path.read_text() == BROKEN
    assert [c["cell"] for c in took] == ["email.read"] and pt.load(env, "other")["sandbox"] == {"sam": {"email.read": "none"}}
    assert [(e["household"], e["agent"]) for e in told] == [("other", "sam")] and "took" not in pt.load(env, "other")
    assert any("was not written down" in r.getMessage() for r in caplog.records)


def test_the_page_says_nothing_was_changed(env, monkeypatch):
    site = Site(env, monkeypatch)

    async def steps(call, over):
        first = await call("PUT", "/api/v2/permissions", LOWER)
        hid = pt.households(env)[0]
        path = pt.folder(env) / f"{hid}.json"
        good = path.read_text()
        path.write_text(BROKEN)
        change = await call("PUT", "/api/v2/permissions", {"agent": "alex", "cell": "email.read", "level": "read"})
        await call("POST", "/api/v2/permissions/discard", {"agent": "alex"})
        return first, change, path.read_text(), good
    first, change, now, good = site.run(steps)
    assert first[0] == 200 and now == BROKEN and json.loads(good)["agents"]["alex"]["email.read"] == "none"
    assert change[0] == 502 and change[1]["message"] == "Nothing was changed: the permissions of this household could not be read."


def test_what_was_lowered_stays_lowered_from_the_last_good_copy(env, caplog):
    # The owner's decision (7 Dec): a table that cannot be read opens nothing. What is enforced is its last good copy.
    path = break_it(env)
    with caplog.at_level(logging.ERROR):
        assert pt.load(env, "home")["agents"] == GOOD["agents"]
        assert pt.overrides(env) == {"alex": {"email.read": "none"}}
    assert "last good copy is in force" in caplog.text
    with pytest.raises(pt.Unreadable):
        pt.load(env, "home", strict=True)                           # and still nothing is saved on top of it
    path.with_suffix(".json.good").write_text("nor this")           # the copy damaged too: the one before it
    assert pt.load(env, "home")["agents"] == {}                     # (the first save had nothing before it)
    pt.save(env, "rivers", GOOD)
    pt.save(env, "rivers", {"agents": {"alex": {"email.read": "none", "email.send": "none"}}, "log": []})
    rivers = pt.folder(env) / "rivers.json"
    rivers.write_text(BROKEN)
    rivers.with_suffix(".json.good").unlink()
    assert pt.load(env, "rivers")["agents"] == GOOD["agents"]       # the .bak: one save behind, never empty
    assert sorted(pt.households(env)) == ["home", "rivers"]         # the copies are not households
