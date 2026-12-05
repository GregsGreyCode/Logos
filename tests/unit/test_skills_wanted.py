"""gateway/skills_wanted.py (5 Dec): what an agent had no skill for, noted for its people. Made-up names only."""
from __future__ import annotations

import json
import os
import stat

import pytest

from gateway import skills_library as sl
from gateway import skills_wanted as sw
from gateway.auth import rbac
from tests.unit.test_skills_library import _plugin, app_with  # noqa: F401  (the fixture)

DAY = 86400.0


# ── the lines ──────────────────────────────────────────────────────────────────────────────────

def test_a_line_is_one_line_and_cut_at_a_word():
    assert sw.clean("  read\n the\tgas   meter ", 160) == "read the gas meter"
    long = sw.clean("word " * 80, sw.MAX_WHAT)
    assert len(long) <= sw.MAX_WHAT and long.endswith("…") and not long.endswith(" …")
    assert sw.clean("a\x00b\x1b[31m", 50) == "a b [31m"


@pytest.mark.parametrize("a, b", [
    ("Read the gas meter from a photo", "read gas meters from photos"),
    ("Book a table at a restaurant", "A way to book restaurant tables"),
    ("Convert a spreadsheet to a chart", "convert spreadsheet into chart image"),
])
def test_nearly_the_same_need_is_the_same(a, b):
    assert sw.same(a, b)


@pytest.mark.parametrize("a, b", [
    ("Read the gas meter from a photo", "Read the electricity bill from an email"),
    ("Book a table at a restaurant", "Book a train ticket"),
    ("Track a parcel", "Translate a letter"),
])
def test_different_needs_are_not_merged(a, b):
    assert not sw.same(a, b)


# ── the store ──────────────────────────────────────────────────────────────────────────────────

def test_the_file_is_owner_only_and_a_new_need_is_listed(tmp_path):
    s = sw.Store(tmp_path / "logos" / sw.FILE)
    got = s.want("alex", "Read the gas meter from a photo", "No tool reads numbers off a picture.", now=1000)
    assert got["result"] == "new" and got["entry"]["count"] == 1
    assert stat.S_IMODE(os.stat(s.file).st_mode) == 0o600
    (e,) = s.entries()
    assert e["agent"] == "alex" and e["what"] == "Read the gas meter from a photo" and e["state"] == sw.OPEN
    assert sw._ID.fullmatch(e["id"])


def test_the_same_need_within_a_week_is_counted_not_written_again(tmp_path):
    s = sw.Store(tmp_path / sw.FILE)
    s.want("alex", "Read the gas meter from a photo", now=1000)
    again = s.want("alex", "read gas meters from photos", "A second reason.", now=1000 + 2 * DAY)
    assert again["result"] == "again" and again["entry"]["count"] == 2
    (e,) = s.entries()
    assert e["count"] == 2 and e["last_at"] == 1000 + 2 * DAY and e["first_at"] == 1000
    assert e["what"] == "Read the gas meter from a photo" and e["why"] == "A second reason."
    # Another agent's same need is its own; after the week the same agent's is a new one.
    assert s.want("sam", "Read the gas meter from a photo", now=1000 + 2 * DAY)["result"] == "new"
    assert s.want("alex", "Read the gas meter from a photo", now=1000 + 2 * DAY + 8 * DAY)["result"] == "new"
    assert len(s.entries()) == 3


def test_dismissed_stays_set_aside_and_done_opens_again(tmp_path):
    s = sw.Store(tmp_path / sw.FILE)
    a = s.want("alex", "Read the gas meter from a photo", now=1000)["entry"]["id"]
    b = s.want("alex", "Book a table at a restaurant", now=1000)["entry"]["id"]
    assert s.settle(a, sw.DISMISSED, "alex", now=2000)["state"] == sw.DISMISSED
    assert s.settle(b, sw.DONE, "alex", now=2000)["state"] == sw.DONE
    assert s.settle(a, sw.DONE, "alex", now=2001) is None and s.settle("0" * 10, sw.DONE, "alex") is None
    assert s.entries() == []
    hid = s.want("alex", "read gas meters from photos", "Private-free reason.", now=2000 + 20 * DAY)
    assert hid["result"] == "set_aside" and s.entries() == []
    assert s.get(a)["count"] == 2 and s.get(a)["why"] == ""          # a dismissed one takes no new words
    back = s.want("alex", "book restaurant tables", now=2000 + 20 * DAY)
    assert back["result"] == "reopened"
    (e,) = s.entries()
    assert e["id"] == b and e["again"] is True and "state_by" not in e
    with pytest.raises(ValueError):
        s.settle(b, "open", "alex")


def test_settled_ones_are_dropped_after_a_month_and_then_the_need_is_new(tmp_path):
    s = sw.Store(tmp_path / sw.FILE)
    a = s.want("alex", "Read the gas meter from a photo", now=1000)["entry"]["id"]
    s.settle(a, sw.DISMISSED, "alex", now=1000)
    assert s.want("alex", "Read the gas meter from a photo", now=1000 + 31 * DAY)["result"] == "new"
    assert s.get(a) is None


def test_the_limits(tmp_path):
    s = sw.Store(tmp_path / sw.FILE)
    needs = ["parcel tracking", "letter translation", "invoice reading", "recipe scaling", "tide tables", "chess notation",
             "knitting patterns"]
    got = [s.want("alex", f"Something for {n} today", now=1000 + i)["result"] for i, n in enumerate(needs)]
    assert got == ["new"] * sw.NEW_A_DAY + ["too_many"] * 2                    # five new ones a day
    assert s.want("sam", "Something for tide tables today", now=1010)["result"] == "new"     # each agent its own count
    assert s.want("alex", "Something for parcel tracking today", now=1020)["result"] == "again"   # counting is not new
    t = sw.Store(tmp_path / "t.json")
    for i in range(sw.MAX_OPEN_AGENT):
        assert t.want("alex", f"Need number{i} zzz{i} qqq{i}", now=1000 + i * DAY)["result"] == "new"
    assert t.want("alex", "One more entirely different thing", now=1000 + 40 * DAY)["result"] == "too_many"


def test_a_broken_file_reads_as_empty(tmp_path):
    f = tmp_path / sw.FILE
    f.write_text("{not json")
    assert sw.Store(f).entries() == []
    f.write_text(json.dumps({"wanted": ["x"]}))
    assert sw.Store(f).entries() == []


# ── the agents' door ───────────────────────────────────────────────────────────────────────────

def _tok(a):
    return sl.token_for(a, key=b"test-key")


def _want(agent, what, why="", token=None):
    return ("POST", sl.AGENT_PATH, {"agent": agent, "token": token or _tok(agent), "action": "want", "what": what, "why": why}, "x")


def test_an_agent_notes_what_it_was_missing_with_its_own_token(app_with, tmp_path):
    run, lib, db = app_with
    out = run(_want("sam", "Read the gas meter from a photo", "Nothing I have reads numbers off a picture."),
              _want("sam", "read gas meters from photos"),
              _want("sam", "Read the gas meter from a photo", token=_tok("alex")),
              _want("sam", "meter"),
              _want("sam", "x" * 500))
    assert out[0][0] == 200 and out[0][1]["result"] == "new" and "the Skills screen" in out[0][1]["tell"]
    assert out[1][1]["result"] == "again" and out[1][1]["times"] == 2
    assert out[2][0] == 403                                             # another agent's token
    assert out[3][0] == 400 and out[3][1]["error"] == "too_short"
    assert out[4][0] == 200                                             # cut, not refused
    store = sw.Store(sw.path({"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")}))
    rows = store.entries()
    assert {r["agent"] for r in rows} == {"sam"} and max(len(r["what"]) for r in rows) <= sw.MAX_WHAT
    assert all(r["household"] == "household" for r in rows)             # the agent's household, as for a shared skill
    assert "text" not in out[0][1] and "what" not in out[0][1]          # nothing is echoed back


def test_a_line_with_something_private_is_not_kept(app_with, tmp_path):
    run, lib, db = app_with
    out = run(_want("sam", "Ring Zoé about the piano lesson"),
              _want("sam", "Send a text message to a phone", "Their number is 07700 900123."),
              _want("sam", "Open the door lock", "the door code 4821 did not work"))
    assert [o[0] for o in out] == [422, 422, 422] and all(o[1]["error"] == "private" for o in out)
    assert "general words" in out[0][1]["tell"] and "Zoé" not in out[0][1]["tell"]
    store = sw.Store(sw.path({"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")}))
    assert store.entries() == []


def test_turned_off_in_permissions_refuses_it_too(app_with, monkeypatch):
    run, lib, db = app_with
    from gateway import permission_table
    monkeypatch.setattr(permission_table, "level_of", lambda env, agent, cell: "none")
    (out,) = run(_want("sam", "Read the gas meter from a photo"))
    assert out[0] == 403 and out[1]["error"] == "turned_off"


# ── the dashboard ──────────────────────────────────────────────────────────────────────────────

def test_people_see_their_agents_requests_and_the_admin_the_line_only(app_with):
    run, lib, db = app_with
    run(_want("sam", "Read the gas meter from a photo", "Nothing I have reads numbers off a picture."),
        _want("alex", "Book a table at a restaurant", "No booking tool."),
        _want("household", "Order the weekly shop", "No shop tool."))
    (_, alex), (_, sam), (_, brief) = run(("GET", "/api/v2/skills/wanted", None, "alex"),
                                          ("GET", "/api/v2/skills/wanted", None, "sam"),
                                          ("GET", "/api/v2/skills/wanted?brief=1", None, "sam"))
    a = {w["agent"]: w for w in alex["wanted"]}
    assert set(a) == {"alex", "sam", "household"}                       # alex manages Logos: every agent's line
    assert a["sam"]["why"] == "" and a["sam"]["what"] == "Read the gas meter from a photo"   # never the reason
    assert a["alex"]["why"] == "No booking tool." and a["household"]["why"] == "No shop tool."
    assert a["sam"]["agent_name"] == "Sam's agent" and a["sam"]["count"] == 1 and a["sam"]["may_settle"]
    s = {w["agent"]: w for w in sam["wanted"]}
    assert set(s) == {"sam", "household"} and s["sam"]["why"] and s["sam"]["may_settle"]     # only her own agents'
    assert brief == {"open": 2}


def test_who_may_dismiss_or_close_one(app_with):
    run, lib, db = app_with
    run(_want("sam", "Read the gas meter from a photo"), _want("alex", "Book a table at a restaurant"),
        _want("household", "Order the weekly shop"))
    (_, alex), = run(("GET", "/api/v2/skills/wanted", None, "alex"))
    ids = {w["agent"]: w["id"] for w in alex["wanted"]}
    out = run(("POST", f"/api/v2/skills/wanted/{ids['alex']}/dismiss", {}, "sam"),      # not her agent: not there for her
              ("POST", f"/api/v2/skills/wanted/{ids['sam']}/done", {}, "sam"),          # her own
              ("POST", f"/api/v2/skills/wanted/{ids['sam']}/done", {}, "sam"),          # already settled
              ("POST", f"/api/v2/skills/wanted/{ids['household']}/dismiss", {}, "alex"),
              ("POST", "/api/v2/skills/wanted/nope/dismiss", {}, "alex"),
              ("GET", "/api/v2/skills/wanted", None, "alex"))
    assert [o[0] for o in out[:5]] == [404, 200, 404, 200, 404]
    assert [w["agent"] for w in out[5][1]["wanted"]] == ["alex"]
    assert [a[0][1] for a in db.audit[-2:]] == ["skill_wanted_done", "skill_wanted_dismissed"]


def test_a_household_admin_settles_with_the_capability_only(monkeypatch):
    assert {c.name: c for c in rbac._CAPS}["skills_wanted"].scope == rbac.HOUSEHOLD
    calls = []
    monkeypatch.setattr(rbac, "is_admin", lambda user, capname, household=None: calls.append((capname, household)) or False)
    assert sw._may_settle({"username": "pat"}, {"yours": True, "household": "h1"})        # its own people: no capability asked
    assert not sw._may_settle({"username": "pat"}, {"yours": False, "household": "h1"})
    assert calls == [("skills_wanted", "h1")]


# ── the plugin and the soul ────────────────────────────────────────────────────────────────────

def test_the_plugins_third_tool_posts_one_short_line(monkeypatch):
    p = _plugin()
    sent = []
    monkeypatch.setattr(p, "_ask", lambda body: sent.append(body) or {"result": "new", "tell": "Noted.", "times": 1, "text": "never passed on"})
    out = json.loads(p.want({"what": "  Read the gas\nmeter from a photo  ", "why": "y" * 900}))
    assert out == {"result": "new", "times": 1, "tell": "Noted."}
    assert sent == [{"action": "want", "what": "Read the gas meter from a photo", "why": "y" * 400}]
    assert "Give what" in json.loads(p.want({}))["tell"] and len(sent) == 1
    assert p.WANT["name"] == "skills_library_want" and p.WANT["parameters"]["required"] == ["what"]

    class Ctx:
        def __init__(self):
            self.tools = []

        def register_tool(self, **kw):
            self.tools.append(kw["name"])
    ctx = Ctx()
    p.register(ctx)
    assert ctx.tools[:3] == ["skills_library_search", "skills_library_take", "skills_library_want"]


def test_the_soul_says_when_to_use_it_without_a_line_to_say():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "souls/_shared/skills.md").read_text()
    assert "skills_library_want" in text and "once per need" in text
    after = text[text.index("When your person asks"):]
    assert '"' not in after and "“" not in after                  # no ready-made line to repeat (5 Dec)
