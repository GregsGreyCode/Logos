"""Settings › Quick commands, edited by hand (3 Dec: "commands understand multiple wordings", and the wordings
the speaker mishears can be added by hand).

gateway/fast_home.py's Library: one command per thing done, with its phrases; the file from before read as commands
without losing a phrase; phrases added and removed, refused when they already mean something; what was heard at the
speaker and not understood. gateway/fast_home_api.py: the Settings door and who may use it. Generic rooms and
made-up people only.
"""
import asyncio
import json
import stat

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import fast_home as fh
from gateway import fast_home_api as api
from tests.unit.test_fast_home import (HOUSEHOLD, Clock, FakeLinks, Runtime, _speak, catalogue, fast,  # noqa: F401
                                       speaker_home)

ON80 = {"action": "brightness", "brightness": 80, "entities": ["area.office"], "names": {"area.office": "Office"},
        "does": "office light at 80%", "agent": "household", "source": "learned"}
OFF = {"action": "off", "entities": ["area.office"], "names": {"area.office": "Office"}, "does": "office light off",
       "agent": "household", "source": "learned"}
HALF = {"action": "brightness", "brightness": 50, "entities": ["light.bedside"], "names": {"light.bedside": "Bedside"},
        "does": "bedside light at 50%", "agent": "household", "source": "learned"}


def v1_file(tmp_path, clock):
    """A library as it was before 3 Dec: one entry per phrase (six phrases, three things done)."""
    t = clock()
    phrases = {}
    for i, (key, base) in enumerate([("office on", ON80), ("work light on", ON80), ("office bright", ON80),
                                     ("office dark", OFF), ("office done", OFF), ("bedside half", HALF)]):
        phrases[key] = {**base, "phrase": key.capitalize(), "at": t - 1000 + i, "used": t - 10 + i, "uses": i}
    path = tmp_path / ".logos" / "fast-home" / "household.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"version": 1, "enabled": True, "phrases": phrases, "undone": {}, "blocked": {},
                                "declined": {"never mind": t}}))
    return path


# ── the library ─────────────────────────────────────────────────────────────────────────────

def test_the_file_from_before_is_read_as_commands_without_losing_a_phrase(tmp_path):
    clock = Clock()
    path = v1_file(tmp_path, clock)
    env = {"HOME": str(tmp_path)}
    lib = fh.Library(env, "household", clock=clock)
    cmds = lib.commands()
    assert sorted(len(c["phrases"]) for c in cmds) == [1, 2, 3]
    by = {c["how"]: c for c in cmds}
    assert by["on, 80%"]["what"] == "office light" and by["off"]["what"] == "office light"
    assert {p["phrase"] for p in by["on, 80%"]["phrases"]} == {"Office on", "Work light on", "Office bright"}
    for key in ("office on", "work light on", "office bright", "office dark", "office done", "bedside half"):
        k, e = lib.lookup(key)
        assert k == key and e["agent"] == "household"
    assert lib.lookup("office dark")[1]["action"] == "off" and lib.lookup("office on")[1]["brightness"] == 80
    assert lib.lookup("office on")[1]["id"] == by["on, 80%"]["id"]
    # The same ids on every read until it is saved; nothing written by reading.
    assert [c["id"] for c in fh.Library(env, "household", clock=clock).commands()] == [c["id"] for c in cmds]
    assert json.loads(path.read_text())["version"] == 1
    # Saved: version 2, the same commands, phrases and counts; the rest kept.
    lib.used("office dark")
    saved = json.loads(path.read_text())
    assert saved["version"] == 2 and "phrases" not in saved and saved["declined"]
    again = fh.Library(env, "household", clock=clock)
    assert sorted((c["id"], len(c["phrases"])) for c in again.commands()) == sorted((c["id"], len(c["phrases"])) for c in cmds)
    assert sum(p["uses"] for c in again.commands() for p in c["phrases"]) == sum(range(6)) + 1
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_same_thing_learnt_twice_is_one_command_with_two_phrases(tmp_path):
    lib = fh.Library({"HOME": str(tmp_path)}, "household", clock=Clock())
    cat = catalogue()
    dark = {**fh.entry_from_call({"targets": ["Lounge"], "on": False}, cat), "agent": "household"}
    lib.learn("make it dark in the lounge", dark)
    lib.learn("lounge darkness", dict(dark))
    lib.learn("lounge glow", {**fh.entry_from_call({"targets": ["Lounge"], "on": True, "brightness": 20}, cat),
                              "agent": "household"})
    lib.learn("dark lounge please", {**dark, "agent": "sam"})        # another agent's: its own command
    cmds = lib.commands()
    assert sorted(len(c["phrases"]) for c in cmds) == [1, 1, 2]
    assert len({c["id"] for c in cmds}) == 3
    # The agent's offer path, for a command made in Settings doing the same: the phrase joins it, no duplicate.
    cid = lib.create(fh.entry_for(["light.bedside"], True, 40, cat), ["bedside low"], cat)
    lib.learn("reading light", {**fh.entry_from_call({"targets": ["Bedside"], "on": True, "brightness": 40}, cat),
                                "agent": "household"})
    assert lib.command_of(fh.skeleton("reading light")) == cid and len(lib.commands()) == 4


def test_phrases_are_added_and_removed_and_refused_when_they_mean_something_already(tmp_path):
    lib = fh.Library({"HOME": str(tmp_path)}, "household", clock=Clock())
    cat = catalogue()
    office = lib.create(fh.entry_for(["light.desk_office"], True, 80, cat), ["desk lights on"], cat)
    lounge = lib.create(fh.entry_for(["area.lounge"], False, None, cat), ["lounge to sleep"], cat)
    key = lib.add_phrase(office, "the disk lights on", cat)            # how the speaker heard it
    assert key == "disk light on" and lib.lookup("The disk lights on")[1]["id"] == office
    assert lib.lookup("the disk lights on")[1]["agent"] == ""          # made by hand: any of the household's agents
    refusals = {
        "lounge to sleep": "already does something else: lounge lights · off",
        "Turn off the kitchen lights": "already means the kitchen lights off",
        "is the hall light on": "already means asking whether the hall light is on",
        "desk lights on": "already one of this command's phrases",
        "yes": "how a question is answered",
        "undo": "how a quick command is undone",
        "  ": "Type what is said",
        " ".join(["word"] * 14): "too long",
    }
    for text, why in refusals.items():
        with pytest.raises(fh.PhraseProblem) as e:
            lib.add_phrase(office, text, cat)
        assert why in str(e.value), (text, str(e.value))
    # 8 Dec: which kind of thing Logos understands by itself the words are, for the page to list what that kind takes;
    # nothing for words refused for another reason.
    assert lib.understood_as("Turn off the kitchen lights", cat) == "lights" and lib.understood_as("is the hall light on", cat) == "lights"
    assert [lib.understood_as(x, cat) for x in ("lounge to sleep", "desk lights on", "yes", "  ", "tea time")] == [""] * 5
    assert lib.understood_as("Turn off the kitchen lights", None) == ""
    # Without the house (it could not be asked), built-in words are not checked; the rest still are.
    assert lib.problem("lounge to sleep", None, office)[1]
    assert lib.remove_phrase(office, "disk light on") and lib.lookup("the disk lights on") is None
    assert not lib.remove_phrase(lounge, "desk light on")              # not that command's
    assert lib.forget("lounge to sleep") and lib.command(lounge) is None      # its last phrase: the command goes


def test_what_a_command_does_is_changed_and_two_the_same_become_one(tmp_path):
    lib = fh.Library({"HOME": str(tmp_path)}, "household", clock=Clock())
    cat = catalogue()
    a = lib.create(fh.entry_for(["light.desk_office"], True, 80, cat), ["desk lights on"], cat)
    b = lib.create(fh.entry_for(["light.desk_office"], True, 40, cat), ["desk lights low"], cat)
    assert lib.change(a, fh.entry_for(["light.desk_office"], True, 60, cat)) == a
    c = next(c for c in lib.commands() if c["id"] == a)
    assert c["how"] == "on, 60%" and c["brightness"] == 60 and lib.lookup("desk lights on")[1]["brightness"] == 60
    assert lib.change(a, fh.entry_for(["light.desk_office", "light.bedside"], False, None, cat)) == a
    assert lib.lookup("desk lights on")[1]["action"] == "off" and "brightness" not in lib.command(a)
    assert lib.change(b, fh.entry_for(["light.bedside", "light.desk_office"], False, None, cat)) == a   # the same now
    assert lib.command(b) is None and {p["key"] for p in lib.commands()[0]["phrases"]} == {"desk light on", "desk light low"}
    with pytest.raises(ValueError):
        fh.entry_for(["lock.front_door"], True, None, cat)
    with pytest.raises(ValueError):
        fh.entry_for([], True, None, cat)
    assert lib.delete(a) and lib.commands() == [] and not lib.delete(a)


def test_a_command_made_by_hand_works_for_the_households_agent(tmp_path):
    f, svc = fast(tmp_path)
    cat = f.catalogue("household")
    lib = f.library("household")
    cid = lib.create(fh.entry_for(["light.desk_office"], True, 80, cat), ["desk lights on"], cat)
    lib.add_phrase(cid, "the disk lights on", cat)
    out = f.attempt("household", "the disk lights on", "speaker:pe1")
    assert out.handled and out.reply == "Done: desk lamp at 80%."
    assert svc.ha.http.calls[-1] == ("light/turn_on", {"entity_id": ["light.desk_office"], "brightness_pct": 80})
    assert f.library("household").lookup("the disk lights on")[1]["uses"] == 1
    # Undone: a phrase typed by hand stays (they meant it), and is not left to the agent.
    f.attempt("household", "undo", "speaker:pe1")
    lib = f.library("household")
    assert lib.lookup("the disk lights on") is not None and not lib.data["undone"] and not lib.data["blocked"]


def test_heard_and_not_understood_is_counted_capped_expired_and_cleared(tmp_path):
    clock = Clock()
    lib = fh.Library({"HOME": str(tmp_path)}, "household", clock=clock)
    assert lib.heard("Turn on the disk lights.") and lib.heard("turn on the disk lights")
    assert not lib.heard("yes") and not lib.heard("undo") and not lib.heard("")
    got, = lib.heard_list()
    assert got["key"] == "turn on disk light" and got["count"] == 2 and got["text"] == "turn on the disk lights"
    for i in range(fh.HEARD_MAX + 5):
        clock.t += 1
        lib.heard(f"lamp number {i} on")
    assert len(lib.heard_list()) == fh.HEARD_MAX and "turn on disk light" not in {h["key"] for h in lib.heard_list()}
    assert lib.forget_heard("lamp number 0 on") == 0                  # gone already: the longest unheard
    assert lib.forget_heard(fh.skeleton("lamp number 54 on")) == 1
    clock.t += fh.HEARD_DAYS * 86400 - 30
    lib.heard("big lamp flicker")
    later = fh.Library({"HOME": str(tmp_path)}, "household", clock=clock)
    assert 0 < len(later.heard_list()) < fh.HEARD_MAX                 # the oldest have gone
    clock.t += 31
    assert [h["text"] for h in fh.Library({"HOME": str(tmp_path)}, "household", clock=clock).heard_list()] == ["big lamp flicker"]
    # Made a phrase: no longer in the list.
    cat = catalogue()
    cid = later.create(fh.entry_for(["light.bedside"], True, None, cat), ["big lamp flicker"], cat)
    assert cid and all(h["key"] != "big lamp flicker" for h in later.heard_list())
    later.heard("one more lamp on")
    assert later.forget_heard() >= 1 and later.heard_list() == []


def test_the_speaker_keeps_what_it_did_not_understand_for_its_household_only(speaker_home, tmp_path, caplog):
    f, _ = fast(tmp_path)
    caplog.set_level("INFO")
    links = FakeLinks()
    _speak(links, f, "turn on the disk lights", "what is the weather tomorrow")
    heard = f.library("household").heard_list()
    assert [h["text"] for h in heard] == ["turn on the disk lights"] and heard[0]["count"] == 1
    assert all("disk" not in r.getMessage() for r in caplog.records)  # never in the log
    # Not an agent with the lights; not "and remind me"; not with quick commands off for it (Settings › Permissions,
    # the one off switch since 7 Dec).
    assert not f.not_understood("sam", "lamp on", {"name": "sam", "house": {"enabled": True, "domains": ["scene"]}})
    assert not f.not_understood("household", "turn the hall on and remind me at six", HOUSEHOLD)
    f.off = lambda agent: True
    assert not f.not_understood("household", "lamp on please", HOUSEHOLD)
    f.off = lambda agent: False
    assert f.not_understood("household", "lamp on please", HOUSEHOLD)


# ── the Settings door ───────────────────────────────────────────────────────────────────────

def test_settings_edits_commands_for_household_members_only(tmp_path, monkeypatch):
    import gateway.dashboard_api as dash
    f, svc = fast(tmp_path)
    rt = Runtime(f.env, {"household": HOUSEHOLD})
    monkeypatch.setattr(api, "_runtime", lambda app: rt)
    who = {"u": {"id": "u1", "username": "sam", "display_name": "Sam", "role": "user"}}
    monkeypatch.setattr(dash, "_user", lambda r: who["u"])
    f.learn("household", "darkness in the lounge", {"targets": ["Lounge"], "on": False})
    f.library("household").heard("turn on the disk lights")
    P = api.SETTINGS_PATH

    async def run():
        app = web.Application()
        app["fast_home"] = f
        api.register(app)
        out = {}
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}

            async def call(method, path, body=None, headers=h):
                r = await c.request(method, P + path, json=body, headers=headers)
                return r.status, await r.json()
            out["list"] = await call("GET", "")
            out["house"] = await call("GET", "/house")
            out["check"] = await call("POST", "/check", {"text": "kitchen lights off"})
            out["new"] = await call("POST", "/commands", {"entities": ["light.desk_office"], "on": True, "brightness": 80,
                                                          "phrases": ["desk lights on", "turn on the disk lights"]})
            cid = out["new"][1]["id"]
            out["add"] = await call("POST", f"/commands/{cid}/phrases", {"text": "the desk lamp please"})
            out["conflict"] = await call("POST", f"/commands/{cid}/phrases", {"text": "darkness in the lounge"})
            out["bad"] = await call("POST", "/commands", {"entities": ["lock.front_door"], "on": True, "phrases": ["x on"]})
            out["change"] = await call("PUT", f"/commands/{cid}", {"entities": ["light.desk_office"], "on": True, "brightness": 30})
            out["remove"] = await call("POST", "/forget", {"key": "desk light on"})
            out["heard"] = await call("POST", "/heard/forget", {})
            out["no_csrf"] = (await c.post(P + f"/commands/{cid}/delete", json={})).status
            out["delete"] = await call("POST", f"/commands/{cid}/delete", {})
            out["gone"] = await call("PUT", f"/commands/{cid}", {"entities": ["light.desk_office"], "on": False})
            who["u"] = {"id": "u2", "username": "stranger", "display_name": "S", "role": "user"}
            out["outsider_get"] = (await c.get(P)).status
            out["outsider_house"] = (await c.get(P + "/house")).status
            out["outsider_add"] = (await c.post(P + "/commands", json={"entities": ["light.bedside"], "on": True,
                                                                         "phrases": ["bed on"]}, headers=h)).status
            out["outsider_heard"] = (await c.post(P + "/heard/forget", json={}, headers=h)).status
        return out
    o = asyncio.run(run())
    status, first = o["list"]
    assert status == 200 and [c["what"] for c in first["commands"]] == ["lounge lights"]
    assert first["heard"][0]["text"] == "turn on the disk lights"
    assert {"id": "light.desk_office", "name": "Desk lamp", "kind": "light", "room": "Office", "lights": 1} in o["house"][1]["targets"]
    assert o["house"][1]["targets"][0]["kind"] == "room" and all(t["id"] != "light.porch" for t in o["house"][1]["targets"])
    assert o["check"][1]["problem"].endswith("already means the kitchen lights off, without a command.")
    assert o["check"][1]["understood"] == "lights"                    # 8 Dec: the page lists what that kind takes
    status, new = o["new"]
    assert status == 200 and new["heard"] == []                       # made a phrase: no longer "not understood"
    made = next(c for c in new["commands"] if c["id"] == new["id"])
    assert made["how"] == "on, 80%" and made["what"] == "desk lamp" and len(made["phrases"]) == 2 and made["agent"] == ""
    assert o["add"][0] == 200 and len(next(c for c in o["add"][1]["commands"] if c["id"] == new["id"])["phrases"]) == 3
    assert o["conflict"] == (409, {"error": "refused", "message": "“darkness in the lounge” already does something else: lounge lights · off."})
    assert o["bad"][0] == 409 and "not a light or room" in o["bad"][1]["message"]
    assert next(c for c in o["change"][1]["commands"] if c["id"] == new["id"])["how"] == "on, 30%"
    assert len(next(c for c in o["remove"][1]["commands"] if c["id"] == new["id"])["phrases"]) == 2
    assert o["heard"][1]["heard"] == []
    assert o["no_csrf"] == 403
    assert o["delete"][0] == 200 and all(c["id"] != new["id"] for c in o["delete"][1]["commands"])
    assert o["gone"][0] == 404
    assert (o["outsider_get"], o["outsider_house"], o["outsider_add"], o["outsider_heard"]) == (403, 403, 403, 403)
    assert svc.ha.http.calls == []                                    # editing never switches a light


def test_the_editor_works_on_the_household_picked(tmp_path, monkeypatch):
    # 7 Dec: someone who manages several households opens a command of the one picked in Routines, or makes one there:
    # every editor route takes ?household= (as /api/v2/understood: household_words_api.household_for), uses that
    # household's library and house, and is refused for a household not theirs; without it, their own.
    import gateway.dashboard_api as dash
    from gateway import household_words_api as hwa, households as hh
    f, svc = fast(tmp_path)
    monkeypatch.setattr(api, "_runtime", lambda app: Runtime(f.env, {"household": HOUSEHOLD}))
    monkeypatch.setattr(dash, "_user", lambda r: {"id": "u1", "username": "sam", "display_name": "Sam", "role": "user"})
    monkeypatch.setattr(hh, "addon_on", lambda *a, **k: True)
    houses = []
    cat = catalogue()

    def house_catalogue(hid, rt):
        houses.append(hid)
        return cat
    f.house_catalogue = house_catalogue

    def household_for(app, user, asked=""):
        if asked and asked not in ("household", "rivers"):
            raise hwa.NoHousehold("That is not your household's list.")
        return {"id": asked or "household", "choices": [{"id": "household", "name": "Household"}, {"id": "rivers", "name": "Rivers"}]}
    monkeypatch.setattr(hwa, "household_for", household_for)
    P = api.SETTINGS_PATH

    async def run():
        app = web.Application()
        app["fast_home"] = f
        api.register(app)
        out = {}
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}

            async def call(method, path, body=None):
                r = await c.request(method, P + path, json=body, headers=h)
                return r.status, await r.json()
            made = {"entities": ["light.desk_office"], "on": True, "brightness": 80}
            out["own"] = await call("POST", "/commands", {**made, "phrases": ["desk lights on"]})
            out["rivers_house"] = await call("GET", "/house?household=rivers")
            out["rivers_check"] = await call("POST", "/check?household=rivers", {"text": "desk lights on"})
            out["rivers"] = await call("POST", "/commands?household=rivers", {**made, "phrases": ["desk lights on"]})
            rid = out["rivers"][1]["id"]
            out["picked_own"] = await call("GET", "?household=household")
            out["change"] = await call("PUT", f"/commands/{rid}?household=rivers", {**made, "brightness": 30})
            out["phrase"] = await call("POST", f"/commands/{rid}/phrases?household=rivers", {"text": "the desk lamp please"})
            out["not_here"] = await call("PUT", f"/commands/{rid}", {**made, "brightness": 50})
            for path, method, body in (("/house", "GET", None), ("/check", "POST", {"text": "x on"}),
                                       ("/commands", "POST", {**made, "phrases": ["x on"]}),
                                       (f"/commands/{rid}", "PUT", made), (f"/commands/{rid}/delete", "POST", {})):
                out[f"refused {method} {path}"] = (await c.request(method, P + path + "?household=elsewhere", json=body, headers=h)).status
            out["delete"] = await call("POST", f"/commands/{rid}/delete?household=rivers", {})
        return out
    o = asyncio.run(run())
    own_id = o["own"][1]["id"]
    assert o["own"][0] == 200 and [c["id"] for c in f.library("household").commands()] == [own_id]
    assert o["rivers_house"][0] == 200 and houses[:1] == ["household"] and houses[1:3] == ["rivers", "rivers"]
    assert o["rivers_check"][1]["problem"] == ""                       # the same words are free in the other household
    assert o["rivers"][0] == 200 and o["rivers"][1]["household"] == "rivers"
    assert o["picked_own"][0] == 200 and [c["id"] for c in o["picked_own"][1]["commands"]] == [own_id]
    assert next(c for c in o["change"][1]["commands"] if c["id"] == o["rivers"][1]["id"])["how"] == "on, 30%"
    assert o["phrase"][0] == 200 and o["not_here"][0] == 404           # without ?household=: their own, which has no such command
    assert all(s == 403 for k, s in o.items() if k.startswith("refused")), o
    assert o["delete"][0] == 200 and f.library("rivers").commands() == []
    assert [c["id"] for c in f.library("household").commands()] == [own_id]
    assert set(houses) == {"household", "rivers"} and svc.ha.http.calls == []
