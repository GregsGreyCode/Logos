"""What Logos understands by itself, and the household's own wordings (7 Dec; gateway/understood.py,
gateway/understood_api.py): the catalogue against the matchers it describes (a grammar change that drops one of its
sentences fails here), the blank rule, the checks on save, the store, the rewrite at each way in, and the routes.
Generic rooms and made-up people only.
"""
import asyncio
import json
import stat
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import fast_home as fh
from gateway import fast_home_api as api
from gateway import understood as u
from gateway import understood_api as uapi
from tests.unit.test_fast_home import HOUSEHOLD, Clock, FakeLinks, Runtime, catalogue, fast  # noqa: F401
from tests.unit.test_fast_home import speaker_home  # noqa: F401


def w(wid, say, means):
    return {"id": wid, "say": say, "means": means}


# ── the catalogue ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind, sentence", [(k, s) for k in u.KINDS for s in k.sentences], ids=lambda x: getattr(x, "id", ""))
def test_every_sentence_with_its_samples_is_understood_by_its_matcher(kind, sentence):
    base = u.stand_in()
    assert u.understood(kind.id, u.fill(sentence, base.samples), base), sentence.say


@pytest.mark.parametrize("kind", [k for k in u.KINDS if k.id != "scenes"], ids=lambda k: k.id)
def test_every_example_is_understood_with_a_real_house(kind):
    ctx = u.context(catalogue())
    for ex in kind.examples:
        assert u.understood(kind.id, ex, ctx), ex


def test_the_house_names_replace_the_samples_and_still_are_understood():
    cat = fh.Catalogue.build({**u.STAND_IN_HOUSE, "rooms": [{"id": "area.den", "name": "Den", "lights": ["light.kitchen_ceiling"]}],
                              "scenes": [{"id": "scene.den_glow", "name": "Glow", "room": "Den"}]})
    ctx = u.context(cat, lists=["To do", "Groceries"])
    assert (ctx.samples["light"], ctx.samples["scene"], ctx.samples["room"], ctx.samples["list"]) == ("den", "glow", "den", "groceries")
    for k in u.KINDS:
        if k.id in ("lights", "scenes", "lists"):
            for s in k.sentences:
                assert u.understood(k.id, u.fill(s, ctx.samples), ctx), s.say
    # No house: the stand-in's names; no shopping list: the first list.
    assert u.context(None, lists=["To do"]).samples["list"] == "to do" and u.context().samples["light"] == "kitchen"


def test_the_view_has_every_kind_with_where_examples_and_blanks():
    view = u.catalogue_view()
    assert [k["id"] for k in view] == ["timers", "basics", "lists", "lights", "scenes", "undo", "vacuum"]
    assert all(2 <= len(k["examples"]) <= 4 and k["sentences"] and k["where_words"] for k in view)
    assert next(k for k in view if k["id"] == "basics")["where"] == "speaker"
    timer = next(k for k in view if k["id"] == "timers")["sentences"][0]
    assert timer == {"id": "timer.set", "say": "set a timer for {time}", "blanks": ["time"]}
    assert set(u.BLANKS) >= {b for k in view for s in k["sentences"] for b in s["blanks"]}


# ── the blank rule ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("say, means, why", [
    ("countdown {time}", "timer.set", ""),
    ("chuck {item} in", "list.add", "Add {list}: “add {item} to the {list} list” needs it."),
    ("countdown {time} {time}", "timer.set", "Use {time} once."),
    ("countdown {time} for {item}", "timer.set", "{item} is not in “set a timer for {time}”."),
    ("{time}", "timer.set", "Add at least one word of your own."),
    ("{item} then {list}", "list.add", ""),
    ("bung {item} {list}", "list.add", "Put a word between {item} and {list}."),
    ("countdown {time", "timer.set", "Use the blanks as they are shown, such as {time}."),
    ("count <b>{time}</b>", "timer.set", "Use plain words only."),
    ("see https://example.org {time}", "timer.set", "Use plain words only."),
    ("one two three four five six seven eight nine ten eleven twelve {time}", "timer.set", "That is too long: at most 12 words."),
    ("", "timer.set", "Type how you would say it."),
])
def test_the_blank_rule(say, means, why):
    assert u.shape_problem(u.tidy(say), u.SENTENCES[means][1]) == why


def test_the_pattern_takes_the_whole_sentence_any_case_and_keeps_accents():
    rows = [w("w00000001", "Countdown {time}", "timer.set"), w("w00000002", "bung {item} on the {list} list", "list.add"),
            w("w00000003", "{item}s please on the list", "list.add_any"), w("w00000004", "oops", "undo.undo")]
    assert u.rewrite("countdown 10 minutes", rows) == ("set a timer for 10 minutes", "w00000001")
    assert u.rewrite("  COUNTDOWN   five minutes!  ", rows) == ("set a timer for five minutes", "w00000001")
    assert u.rewrite("Please countdown 3 minutes, thanks", rows) == ("set a timer for 3 minutes", "w00000001")
    assert u.rewrite("Bung crème fraîche on the courses list.", rows) == ("add crème fraîche to the courses list", "w00000002")
    assert u.rewrite("eggs please on the list", rows) == ("add egg to the list", "w00000003")
    assert u.rewrite("Oops!", rows) == ("undo", "w00000004")
    for text in ("countdown", "the countdown 10 minutes", "countdown 1 2 3 4 5 6 7", "hello", "", "oops oops"):
        assert u.rewrite(text, rows) is None, text


# ── the checks ───────────────────────────────────────────────────────────────────────────────

def test_a_wording_that_already_means_something_is_refused_with_why(tmp_path):
    lib = fh.Library({"HOME": str(tmp_path)}, "household", clock=Clock())
    cat = catalogue()
    lib.create(fh.entry_for(["area.lounge"], False, None, cat), ["lounge to sleep"], cat)
    ctx = u.context(cat, ["Shopping list"], lib, {"tea time": "Tea"}, [w("w00000001", "countdown {time}", "timer.set")])
    cases = {
        ("set a timer for {time}", "timer.set"): "“set a timer for 10 minutes” is already a timer command.",
        ("yes", "undo.undo"): "“yes” is how a question is answered, so it can't be a wording.",
        ("the second one", "undo.undo"): "“the second one” is how a question is answered, so it can't be a wording.",
        ("undo that", "undo.undo"): "“undo that” is how a question is answered, so it can't be a wording.",
        ("louder", "basic.down"): "“louder” is already answered by the speaker (the time, the volume, stop).",
        ("put {item} on the {list} list", "list.add"): "“put milk on the shopping list” is already a list command.",
        ("hoover in {room}", "vacuum.clean"): "“hoover in bedroom” is already a robot vacuum command.",
        ("lounge to sleep", "undo.undo"): "“lounge to sleep” already does something else: lounge lights · off.",
        ("lights on in {light}", "light.on"): "“lights on in bedroom” already means the bedroom lights on, without a command.",
        ("tea time", "basic.time"): "“tea time” already starts a routine: Tea.",
        ("countdown {time}", "timer.add"): "“countdown 10 minutes” is already one of your wordings: “countdown {time}”.",
        ("countdown {time} please", "timer.set"): "“countdown 10 minutes please” is already one of your wordings: “countdown {time}”.",
    }
    for (say, means), why in cases.items():
        assert u.problem(say, means, ctx) == why, say
    assert u.problem("blast it", "basic.up", ctx) == "" and u.problem("go dark {light}", "light.off", ctx) == ""
    assert u.problem("x", "no.such", ctx) == "Pick what it means."


def test_a_new_wording_that_would_take_anothers_words_is_refused():
    ctx = u.context(wordings=[w("w00000001", "countdown ten minutes", "basic.time")])
    assert u.problem("countdown {time}", "timer.set", ctx) == "It would take the words of another wording: “countdown ten minutes”."


def test_a_meaning_the_matchers_no_longer_understand_cannot_be_used(monkeypatch):
    monkeypatch.setattr(u, "understood", lambda kind, text, ctx: False)
    assert u.problem("countdown {time}", "timer.set", u.stand_in()) == \
        "“set a timer for {time}” is not understood just now, so nothing can mean it."


# ── the store ────────────────────────────────────────────────────────────────────────────────

def test_the_store_keeps_checks_limits_and_removes(tmp_path):
    env = {"HOME": str(tmp_path)}
    st = u.Wordings(env, "household", clock=Clock())
    a = st.add("Countdown {time}!", "timer.set", "sam", u.stand_in())
    assert a["say"] == "Countdown {time}" and a["means"] == "timer.set" and a["by"] == "sam" and a["id"].startswith("w")
    assert stat.S_IMODE(st.path.stat().st_mode) == 0o600 and st.path.name == "household.wordings.json"
    assert not list(st.path.parent.glob("*.tmp"))
    with pytest.raises(u.Refused, match="already one of your wordings"):
        st.add("countdown {time}", "timer.set", "alex", u.stand_in())
    assert [x["id"] for x in u.Wordings(env, "household").all()] == [a["id"]]
    # A hand edit that no longer holds together is left out; the rest stays.
    data = json.loads(st.path.read_text())
    data["wordings"] += [{"id": "w12345678", "say": "x {nope}", "means": "timer.set"}, {"id": "bad", "say": "hi", "means": "undo.undo"},
                         {"id": "w87654321", "say": "oops", "means": "gone.sentence"}]
    st.path.write_text(json.dumps(data))
    assert [x["id"] for x in st.all()] == [a["id"]]
    assert st.remove(a["id"]) and not st.remove(a["id"]) and st.all() == []
    # At most MAX_WORDINGS.
    st.path.write_text(json.dumps({"version": 1, "wordings": [
        {"id": f"w{i:08x}", "say": f"count{i} {{time}}", "means": "timer.set"} for i in range(u.MAX_WORDINGS)]}))
    with pytest.raises(u.Refused, match="at most 100"):
        st.add("one more {time}", "timer.set", "sam", u.stand_in())
    with pytest.raises(ValueError):
        u.Wordings(env, "../x")


# ── where a wording is used ──────────────────────────────────────────────────────────────────

def _wordings(f, *rows):
    st = u.Wordings(f.env, "household", clock=Clock())
    for say, means in rows:
        st.add(say, means, "sam", u.stand_in())
    return st


def test_in_the_chat_a_wording_is_its_meaning_unless_a_question_waits(tmp_path, monkeypatch, caplog):
    from gateway import speaker_tests, timers_api
    speaker_tests.save("meaning_match", False)      # 7 Dec: by meaning, "lights out kitchen" is done without the wording
    f, svc = fast(tmp_path)
    t = timers_api.Timers({"HOME": str(tmp_path)}, clock=Clock(), path=tmp_path / "timers.json")
    _wordings(f, ("countdown {time}", "timer.set"), ("lights out {light}", "light.off"))
    monkeypatch.setattr(api, "valid", lambda agent, tok, env=None: tok == "good")
    caplog.set_level("INFO")

    async def run():
        app = web.Application()
        app["fast_home"] = f
        app["timers"] = t
        api.register(app)
        out = []
        async with TestClient(TestServer(app)) as c:
            async def say(text):
                r = await c.post(api.PATH, json={"agent": "household", "op": "try", "text": text, "chat_id": "!r"},
                                 headers={"Authorization": "Bearer good"})
                return await r.json()
            out.append(await say("Countdown 10 minutes"))
            out.append(await say("countdown 5 minutes"))
            out.append(await say("cancel the timer"))            # two run: "which one?" waits for its answer
            out.append(await say("lights out kitchen"))           # a question waits: these words are not rewritten
            out.append(await say("lights out kitchen"))
        return out
    first, second, which, waiting, lights = asyncio.run(run())
    assert first["handled"] and first["reply"] == "10 minutes, starting now." and second["handled"]
    assert which["handled"] and "?" in which["reply"]
    assert not waiting["handled"]                                   # not "the kitchen one": the question is dropped
    assert lights["handled"] and lights["reply"] == "Done: kitchen lights off."
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "wording w" in logged and "countdown" not in logged.lower() and "lights out" not in logged


def test_at_the_speaker_every_branch_sees_the_meaning(speaker_home, tmp_path, monkeypatch):
    from gateway import timers_api, voice_converse as vc
    f, svc = fast(tmp_path)
    t = timers_api.Timers({"HOME": str(tmp_path)}, clock=Clock(), path=tmp_path / "timers.json")
    _wordings(f, ("countdown {time}", "timer.set"), ("darkness {light}", "light.off"), ("what's the hour", "basic.time"))

    async def run():
        a = web.Application()
        a["agent_links"] = FakeLinks(down=True)
        a["fast_home"] = f
        a["timers"] = t
        vc.register(a)
        out = []
        async with TestClient(TestServer(a)) as c:
            for text in ("Countdown 8 minutes.", "darkness hall", "What's the hour?"):
                r = await c.post(vc.PATH, json={"text": text, "device_id": "pe1"}, headers={"Authorization": f"Bearer {vc.token()}"})
                out.append(await r.json())
        return out
    timer, lights, hour = asyncio.run(run())
    from gateway import tts
    assert tts.unmark(timer["speech"])[0] == "8 minutes, starting now."
    assert tts.unmark(lights["speech"])[0] == "Done: hall light off."
    assert tts.unmark(hour["speech"])[0].startswith("It's ")
    assert [x.duration for x in t.store.live("household")] == [480]


def test_the_end_of_speech_mirror_sees_the_same_meaning(tmp_path, monkeypatch):
    from gateway import timers_api, voice_complete, wake_host
    f, svc = fast(tmp_path)
    monkeypatch.setattr(wake_host, "peek_agent", lambda *a, **k: "household")
    app = {"agent_links": FakeLinks(), "fast_home": f,
           "timers": timers_api.Timers({"HOME": str(tmp_path)}, path=tmp_path / "timers.json")}
    assert not asyncio.run(voice_complete.whole(app, "countdown 10 minutes"))
    assert not asyncio.run(voice_complete.whole(app, "darkness hall"))
    _wordings(f, ("countdown {time}", "timer.set"), ("darkness {light}", "light.off"))
    assert asyncio.run(voice_complete.whole(app, "countdown 10 minutes"))
    assert asyncio.run(voice_complete.whole(app, "darkness hall"))
    assert not asyncio.run(voice_complete.whole(app, "darkness narnia"))
    assert svc.ha.http.calls == []                                   # asking switched nothing


def test_the_rewrite_never_raises_and_needs_a_household(tmp_path):
    f, _ = fast(tmp_path)
    app = {"fast_home": f}
    assert uapi.rewritten(app, "household", {"name": "x"}, "countdown 1 minute") == "countdown 1 minute"
    f.household = lambda d: (_ for _ in ()).throw(RuntimeError("boom"))
    assert uapi.rewritten(app, "household", HOUSEHOLD, "countdown 1 minute") == "countdown 1 minute"


# ── the routes ───────────────────────────────────────────────────────────────────────────────

def test_the_routes_for_household_members_only(tmp_path, monkeypatch):
    import gateway.dashboard_api as dash
    from gateway import household_words_api as hwa
    f, svc = fast(tmp_path)
    rt = Runtime(f.env, {"household": HOUSEHOLD})
    monkeypatch.setattr(api, "_runtime", lambda app: rt)
    monkeypatch.setattr(hwa, "household_for", lambda app, user, asked="": (_ for _ in ()).throw(
        hwa.NoHousehold("That is not your household's list.")) if asked else {"id": None, "choices": []})
    who = {"u": {"id": "u1", "username": "sam", "display_name": "Sam", "role": "user"}}
    monkeypatch.setattr(dash, "_user", lambda r: who["u"])
    f.learn("household", "darkness in the lounge", {"targets": ["Lounge"], "on": False})
    # 7 Dec: what the speaker heard and did not understand, and a phrase undone twice, are on the page too (the end of
    # Ready-made; Settings › Quick commands had them).
    lib = f.library("household")
    lib.heard("the porch lamp on")
    for _ in range(fh.BLOCK_AFTER):
        lib.undone("hall off", "built_in")
    audits = []
    monkeypatch.setattr(api, "_audit", lambda user, action, hid: audits.append((action, hid)))
    P = uapi.PATH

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
            out["get"] = await call("GET", "")
            out["check_ok"] = await call("POST", "/check", {"means": "timer.set", "say": "countdown {time}"})
            out["check_no"] = await call("POST", "/check", {"means": "light.off", "say": "the {light} off"})
            out["bad"] = await call("POST", "/wordings", {"means": "timer.set"})
            out["add"] = await call("POST", "/wordings", {"means": "timer.set", "say": "countdown {time}"})
            out["again"] = await call("POST", "/wordings", {"means": "timer.set", "say": "countdown {time}"})
            out["no_csrf"] = (await c.post(P + "/wordings", json={"means": "undo.undo", "say": "oops"})).status
            wid = out["add"][1]["id"]
            out["delete"] = await call("DELETE", f"/wordings/{wid}")
            out["gone"] = await call("DELETE", f"/wordings/{wid}")
            out["other_household"] = (await c.get(P + "?household=elsewhere")).status
            who["u"] = {"id": "u2", "username": "stranger", "display_name": "S", "role": "user"}
            out["outsider_get"] = (await c.get(P)).status
            out["outsider_add"] = (await c.post(P + "/wordings", json={"means": "undo.undo", "say": "oops"}, headers=h)).status
        return out
    o = asyncio.run(run())
    status, page = o["get"]
    assert status == 200 and page["can_edit"] and page["household"] == "household" and page["max"] == 100
    assert [k["id"] for k in page["kinds"]][0] == "timers" and page["wordings"] == [] and page["blanks"]["time"]["sample"]
    assert [c["what"] for c in page["commands"]] == ["lounge lights"]
    assert [x["text"] for x in page["heard"]] == ["the porch lamp on"] and [x["key"] for x in page["blocked"]] == ["hall off"]
    assert "enabled" not in page                          # no household switch since 7 Dec
    assert o["check_ok"] == (200, {"problem": ""})
    assert o["check_no"][1]["problem"] == "“the bedroom off” already means the bedroom lights off, without a command."
    assert o["bad"][0] == 400
    status, added = o["add"]
    assert status == 200 and added["wordings"][0]["say"] == "countdown {time}" and added["wordings"][0]["kind"] == "timers"
    assert added["wordings"][0]["means_say"] == "set a timer for {time}" and added["wordings"][0]["by"] == "sam"
    assert o["again"][0] == 409 and "already one of your wordings" in o["again"][1]["message"]
    assert o["no_csrf"] == 403
    assert o["delete"][0] == 200 and o["delete"][1]["wordings"] == [] and o["gone"][0] == 404
    assert o["other_household"] == 403 and (o["outsider_get"], o["outsider_add"]) == (403, 403)
    assert audits == [("wording_added", "household"), ("wording_removed", "household")]
    assert svc.ha.http.calls == []
