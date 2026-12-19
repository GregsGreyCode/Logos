"""Routines that start when you say something (6 Dec): a phrase, then steps (a timer, a wait, a line said, a scene,
lights, a list item, a request for the agent). gateway/routines.py (what one may be, kept per agent, its last runs)
and gateway/routines_api.py (started at the speaker and in the chat before the model, each step with the executor
Logos already had, the page's routes, the agent's tools). Every name, phrase, room and address here is made up."""
from __future__ import annotations

import asyncio
import json
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import routines as ro
from gateway import routines_api as api
from gateway import fast_home_api
from gateway import timers as tm
from gateway import timers_api
from gateway import tts
from gateway import voice_converse as vc
from tests.unit.test_fast_home import HOUSEHOLD, FakeLinks, fast, speaker_home  # noqa: F401  (a fixture)
from tests.unit.test_timers import Clock, svc

REPO = Path(__file__).resolve().parents[2]
TEA = {"name": "Tea time", "trigger": {"kind": "phrase", "phrases": ["it's tea time", "tea time"]},
       "steps": [{"kind": "timer", "seconds": 180, "label": "tea"}, {"kind": "say", "text": "Your teas are ready"}]}
GARY = {"kind": "person", "name": "gary"}
ENTITY = "assist_satellite.kitchen_speaker"


def env(tmp_path):
    return {"HOME": str(tmp_path)}


def store(tmp_path, agent="household"):
    return ro.Store(env(tmp_path), agent)


# ── what one may be ──────────────────────────────────────────────────────────────────────────

def test_the_tea_example_is_kept_and_reads_as_a_sentence(tmp_path):
    a = store(tmp_path).create(TEA, {"kind": "agent", "name": "household"})
    assert a["enabled"] is True and a["by"] == {"kind": "agent", "name": "household"} and a["at"] == a["changed"]
    assert a["steps"] == TEA["steps"] and a["trigger"] == TEA["trigger"]
    assert ro.sentence(a) == ("When you say “it's tea time” or “tea time”: 3 minute tea timer, "
                              "then say “Your teas are ready”")
    path = tmp_path / ".config/logos/agents/household/routines.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert json.loads(path.read_text())["routines"][0]["id"] == a["id"]
    assert store(tmp_path, "gary-agent").all() == []                         # each agent has its own


@pytest.mark.parametrize("seconds, label, words", [
    (180, "", "3 minute timer"), (45, "", "45 second timer"), (7200, "eggs", "2 hour eggs timer"),
    (90, "", "90 second timer"), (5400, "", "90 minute timer"), (3690, "", "timer of 1 hour, 1 minute and 30 seconds"),
])
def test_a_timer_step_in_words(seconds, label, words):
    step = {"kind": "timer", "seconds": seconds, **({"label": label} if label else {})}
    assert ro.step_words(step) == words


@pytest.mark.parametrize("change, why", [
    ({"trigger": {"kind": "time", "at": "07:00"}}, "not a way a routine like this can start"),
    ({"trigger": {"kind": "phrase", "phrases": []}}, "at least one phrase"),
    ({"trigger": {"kind": "phrase", "phrases": ["tea"] * 2 + [f"tea {i}" for i in range(8)]}}, "At most 8 phrases"),
    ({"trigger": {"kind": "phrase", "phrases": ["yes"]}}, "how a question is answered"),
    ({"trigger": {"kind": "phrase", "phrases": ["undo"]}}, "undone"),
    ({"trigger": {"kind": "phrase", "phrases": ["set a timer for 3 minutes"]}}, "already a timer command"),
    ({"trigger": {"kind": "phrase", "phrases": ["stop"]}}, "already a timer command"),
    ({"trigger": {"kind": "phrase", "phrases": ["what time is it"]}}, "answered by the speaker itself"),
    ({"trigger": {"kind": "phrase", "phrases": ["one two three four five six seven eight nine ten eleven twelve thirteen"]}},
     "at most 12 words"),
    ({"trigger": {"kind": "phrase", "phrases": ["tea <b>time</b>"]}}, "plain words only"),
    ({"trigger": {"kind": "phrase", "phrases": ["tea time"], "also": 1}}, "does not have “also”"),
    ({"steps": []}, "at least one step"),
    ({"steps": [{"kind": "say", "text": "x"}] * 9}, "at most 8 steps"),
    ({"steps": [{"kind": "shell", "run": "true"}]}, "not a step a routine can do"),
    ({"steps": [{"kind": "lock", "lock": "lock.front_door"}]}, "not a step a routine can do"),
    ({"steps": [{"kind": "timer", "seconds": 4}]}, "between 5 seconds and 12 hours"),
    ({"steps": [{"kind": "timer", "seconds": 12 * 3600 + 1}]}, "between 5 seconds and 12 hours"),
    ({"steps": [{"kind": "timer", "seconds": True}]}, "needs its length"),
    ({"steps": [{"kind": "timer", "seconds": "180"}]}, "needs its length"),
    ({"steps": [{"kind": "timer", "seconds": 180, "label": "one two three four five"}]}, "one to three plain words"),
    ({"steps": [{"kind": "timer", "seconds": 180, "then": "x"}]}, "does not have “then”"),
    ({"steps": [{"kind": "say", "text": ""}]}, "is empty"),
    ({"steps": [{"kind": "say", "text": "x" * 201}]}, "at most 200 characters"),
    ({"steps": [{"kind": "say", "text": "see https://example.org"}]}, "no links"),
    ({"steps": [{"kind": "say", "text": "{{ states('x') }}"}]}, "plain words only"),
    ({"steps": [{"kind": "say", "text": 5}]}, "must be words"),
    ({"steps": [{"kind": "say", "text": "tea\x00"}]}, "plain words only"),
    ({"name": "x" * 41}, "at most 40 characters"),
    ({"enabled": "yes"}, "true or false"),
    ({"owner": "gary"}, "does not have “owner”"),
])
def test_anything_else_is_refused_and_nothing_is_stored(tmp_path, change, why):
    st = store(tmp_path)
    with pytest.raises(ro.Invalid) as e:
        st.create({**TEA, **change}, GARY)
    assert why in str(e.value)
    assert st.all() == [] and not st.path.exists()


def test_a_length_may_be_given_in_words_and_a_name_is_made_from_the_phrase(tmp_path):
    a = store(tmp_path).create({"trigger": {"kind": "phrase", "phrases": "  Eggs   on! "},
                                "steps": [{"kind": "timer", "duration": "6 and a half minutes", "label": "The eggs"}]}, GARY)
    assert a["name"] == "Eggs on" and a["trigger"]["phrases"] == ["Eggs on!"]
    assert a["steps"] == [{"kind": "timer", "seconds": 390, "label": "eggs"}]
    assert ro.sentence(a) == "When you say “Eggs on!”: eggs timer of 6 minutes and 30 seconds"


def test_who_made_it_must_be_an_agent_or_a_person(tmp_path):
    for by in ({}, {"kind": "admin", "name": "gary"}, {"kind": "person", "name": "Gary Example"}, None):
        with pytest.raises(ro.Invalid):
            store(tmp_path).create(TEA, by)


def test_change_keeps_what_is_not_named_and_delete_removes_it(tmp_path):
    clock = Clock()
    st = ro.Store(env(tmp_path), "household", clock=clock)
    a = st.create(TEA, GARY)
    clock.t += 50
    b = st.change(a["id"], {"enabled": False, "id": "someone-elses", "by": {"kind": "person", "name": "bela"}})
    assert b["enabled"] is False and b["id"] == a["id"] and b["by"] == GARY          # those two are never taken
    assert b["steps"] == a["steps"] and b["name"] == "Tea time" and b["changed"] == a["at"] + 50
    c = st.change(a["id"], {"steps": [{"kind": "timer", "seconds": 240, "label": "tea"}, TEA["steps"][1]]})
    assert c["steps"][0]["seconds"] == 240 and c["enabled"] is False
    with pytest.raises(ro.Invalid):
        st.change(a["id"], {"steps": [{"kind": "lights", "on": True}]})
    assert st.get(a["id"])["steps"][0]["seconds"] == 240                              # a refused change changes nothing
    with pytest.raises(KeyError):
        st.change("a0000000000", {"enabled": True})
    assert st.delete(a["id"]) is True and st.delete(a["id"]) is False and st.all() == []


def test_a_phrase_starts_one_routine_only_and_there_is_a_limit(tmp_path):
    st = store(tmp_path)
    st.create(TEA, GARY)
    with pytest.raises(ro.Invalid) as e:
        st.create({"trigger": {"kind": "phrase", "phrases": ["Tea time, please!"]}, "steps": TEA["steps"]}, GARY)
    assert "already starts another routine: Tea time" in str(e.value)
    for i in range(ro.MAX_ROUTINES - 1):
        st.create({"trigger": {"kind": "phrase", "phrases": [f"routine {chr(97 + i // 26)}{chr(97 + i % 26)} go"]},
                   "steps": [{"kind": "say", "text": "Done"}]}, GARY)
    with pytest.raises(ro.Invalid) as e:
        st.create({"trigger": {"kind": "phrase", "phrases": ["one too many"]}, "steps": TEA["steps"]}, GARY)
    assert "too many" in str(e.value) and len(st.all()) == ro.MAX_ROUTINES


def test_a_stored_row_that_no_longer_passes_is_not_shown_and_never_runs(tmp_path):
    st = store(tmp_path)
    good = st.create(TEA, GARY)
    data = json.loads(st.path.read_text())
    data["routines"] += [
        {**good, "id": "a1111111111", "steps": [{"kind": "shell", "run": "true"}],
         "trigger": {"kind": "phrase", "phrases": ["do the thing"]}},
        {**good, "id": "../../etc", "trigger": {"kind": "phrase", "phrases": ["another thing"]}},
        {**good, "id": "a2222222222", "trigger": {"kind": "calendar", "event": "x"}}, "nonsense"]
    st.path.write_text(json.dumps(data))
    assert [a["id"] for a in st.all()] == [good["id"]]
    assert st.match("do the thing") is None and st.match("another thing") is None
    # 7 Dec review: kept in the file as they were when another routine is made, changed or deleted
    hidden = data["routines"][1:]
    new = st.create({"trigger": {"kind": "phrase", "phrases": ["bed time"]}, "steps": [{"kind": "say", "text": "Night"}]}, GARY)
    st.change(good["id"], {"enabled": False})
    st.delete(new["id"])
    rows = json.loads(st.path.read_text())["routines"]
    assert rows[1:] == hidden and rows[0]["id"] == good["id"] and rows[0]["enabled"] is False
    assert [a["id"] for a in st.all()] == [good["id"]]


# ── which one a request starts ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("said", ["it's tea time", "Its tea time.", "IT'S TEA TIME!", "tea time", "Tea time, please",
                                   "ok, it's tea time", "could you it's tea time please"])
def test_the_whole_request_politeness_aside(tmp_path, said):
    st = store(tmp_path)
    a = st.create(TEA, GARY)
    assert st.match(said)["id"] == a["id"]


@pytest.mark.parametrize("said", ["what time is tea time at grandma's", "it's tea time and turn on the lights",
                                   "is it tea time", "tea", "it's tea time for the cat", "", "tea time tea time"])
def test_never_inside_a_longer_request(tmp_path, said):
    st = store(tmp_path)
    st.create(TEA, GARY)
    assert st.match(said) is None


def test_one_that_is_off_does_not_start(tmp_path):
    st = store(tmp_path)
    a = st.create({**TEA, "enabled": False}, GARY)
    assert st.match("it's tea time") is None
    st.change(a["id"], {"enabled": True})
    assert st.match("it's tea time") is not None


# ── running: the timer at once, the line when it ends ────────────────────────────────────────

def _app(tmp_path, monkeypatch, announce=None):
    """Timers, quick commands and a speaker that records what it is asked to say."""
    from gateway import speaker_voice
    t, clock = svc(tmp_path)
    f, _ = fast(tmp_path, clock=clock)
    said = []
    app = {"timers": t, "fast_home": f,
           "timers_announce": announce or (lambda entity, words, sound, env: said.append((entity, tts.unmark(words)[0])))}
    monkeypatch.setattr(timers_api, "speaker_conf", lambda e: {"entity": "assist_satellite.hall_speaker",
                                                               "speakers": {"pe1": ENTITY}, "sound": "", "ring": "both"})
    monkeypatch.setattr(speaker_voice, "said", lambda app, agent, words, env=None: words)
    return app, t, f, clock, said


def test_said_at_the_speaker_the_timer_starts_and_its_line_is_said_there_when_it_ends(tmp_path, monkeypatch):
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    api.store(app, "household").create(TEA, GARY)
    out = asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "It's tea time.", "pe1", who="gary"))
    assert out.handled and out.reply == "Tea timer, 3 minutes, starting now." and out.intent == "routine"
    (timer,) = t.store.live("household")
    assert (timer.duration, timer.label, timer.where, timer.who, timer.agent) == (180, "tea", "pe1", "gary", "household")
    assert timer.then["steps"] == [{"kind": "say", "text": "Your teas are ready"}] and timer.then["name"] == "Tea time"
    assert f.posts["household"][0]["heard"] == "It's tea time." and said == []     # the exchange, in the agent's chat
    clock.t += 179
    assert t.store.tick() == []
    clock.t += 1
    (ev,) = t.store.tick()
    assert ev.kind == "then" and ev.timer.state == tm.DONE and t.store.ringing(None) == []     # it never rings
    asyncio.run(api.after_timer(app, ev.timer))
    assert said == [(ENTITY, "Your teas are ready")]                               # once, on the speaker that heard it
    assert t.store.tick() == [] and len(f.posts["household"]) == 1


def test_the_timer_is_one_of_logoss_own_and_cancelled_nothing_is_said(tmp_path, monkeypatch):
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    api.store(app, "household").create(TEA, GARY)
    asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "tea time", "pe1"))
    from gateway import speaker_timers
    shown = speaker_timers.wanted(t.store.live(None), t.ring_device, "household", clock())
    assert (shown["seconds"], shown["name"], shown["ringing"]) == (180, "tea", False)       # on the LED ring
    assert t.handle("cancel the tea timer", context="speaker:pe1", household="household").reply == "Tea timer cancelled."
    clock.t += 200
    assert t.store.tick() == [] and said == []


def test_a_timer_that_survived_a_restart_still_says_its_line(tmp_path, monkeypatch):
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    api.store(app, "household").create(TEA, GARY)
    asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "tea time", "pe1"))
    again = timers_api.Timers(env(tmp_path), clock=clock, path=tmp_path / "timers.json")      # Logos started again
    clock.t += 185
    (ev,) = again.store.tick()
    asyncio.run(api.after_timer({**app, "timers": again}, ev.timer))
    assert said == [(ENTITY, "Your teas are ready")]


def test_very_late_or_when_the_speaker_cannot_say_it_the_line_goes_to_the_chat(tmp_path, monkeypatch):
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    api.store(app, "household").create(TEA, GARY)
    asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "tea time", "pe1"))
    clock.t += 180 + api.LATE_S + 1                                  # Logos was down for a long while
    (ev,) = t.store.tick()
    asyncio.run(api.after_timer(app, ev.timer))
    assert said == [] and f.posts["household"][-1]["plain"] is True and f.posts["household"][-1]["answer"] == "Your teas are ready"

    def broken(entity, words, sound, e):
        raise RuntimeError("Home Assistant is not there")
    app2, t2, f2, clock2, _ = _app(tmp_path / "two", monkeypatch, announce=broken)
    api.store(app2, "household").create(TEA, GARY)
    asyncio.run(api.at_speaker(app2, "household", HOUSEHOLD, "tea time", "pe1"))
    clock2.t += 180
    (ev,) = t2.store.tick()
    asyncio.run(api.after_timer(app2, ev.timer))
    assert [p["answer"] for p in f2.posts["household"] if p.get("plain")] == ["Your teas are ready"]


def test_written_in_the_chat_the_line_is_posted_there(tmp_path, monkeypatch):
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    api.store(app, "household").create(TEA, GARY)
    out = asyncio.run(api.in_chat(app, "household", "it's tea time", "!tea:example.org", "bela"))
    assert out.handled and out.reply == "Tea timer, 3 minutes, starting now."
    assert "the routine “Tea time”" in out.note and "bela said “it's tea time”" in out.note
    (timer,) = t.store.live("household")
    assert timer.where == "" and timer.who == "bela" and f.posts.get("household") is None
    clock.t += 180
    (ev,) = t.store.tick()
    asyncio.run(api.after_timer(app, ev.timer))
    (post,) = f.posts["household"]
    assert said == [] and post["plain"] is True and post["answer"] == "Your teas are ready" and post["room"] == "!tea:example.org"
    assert asyncio.run(api.in_chat(app, "household", "what time is tea time at grandma's", "!tea:example.org", "bela")).handled is False


def test_steps_in_any_order_a_line_first_is_the_answer_and_a_second_timer_waits_its_turn(tmp_path, monkeypatch):
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    api.store(app, "household").create({"trigger": {"kind": "phrase", "phrases": ["start the eggs"]}, "steps": [
        {"kind": "say", "text": "Eggs in."}, {"kind": "timer", "seconds": 60, "label": "eggs"},
        {"kind": "say", "text": "Turn the heat down."}, {"kind": "timer", "seconds": 30}, {"kind": "say", "text": "Eggs are done."}]}, GARY)
    out = asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "start the eggs", "pe1"))
    assert out.reply == "Eggs in. Eggs timer, 1 minute, starting now."
    clock.t += 60
    (ev,) = t.store.tick()
    asyncio.run(api.after_timer(app, ev.timer))
    (second,) = t.store.live("household")
    assert said == [(ENTITY, "Turn the heat down.")] and second.duration == 30 and second.where == "pe1"
    clock.t += 30
    (ev,) = t.store.tick()
    asyncio.run(api.after_timer(app, ev.timer))
    assert said[-1] == (ENTITY, "Eggs are done.") and t.store.live("household") == []
    # A timer with nothing after it is an ordinary timer: it rings.
    api.store(app, "household").create({"trigger": {"kind": "phrase", "phrases": ["nap time"]},
                                        "steps": [{"kind": "timer", "seconds": 20}]}, GARY)
    asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "nap time", "pe1"))
    clock.t += 20
    (ev,) = t.store.tick()
    assert ev.kind == "ring" and ev.timer.then is None


def test_steps_tampered_with_on_the_timer_are_not_run(tmp_path, monkeypatch):
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    bad = t.store.add(5, "x", household="household", where="pe1", then={"steps": [{"kind": "shell", "run": "true"}]})
    clock.t += 5
    (ev,) = t.store.tick()
    asyncio.run(api.after_timer(app, ev.timer))
    assert ev.timer.id == bad.id and said == [] and f.posts.get("household") is None


def test_too_many_timers_is_said_and_an_agent_out_of_a_sandbox_has_none(tmp_path, monkeypatch):
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    api.store(app, "household").create(TEA, GARY)
    for _ in range(tm.MAX_TIMERS):
        t.store.add(600, household="household")
    out = asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "tea time", "pe1"))
    assert out.handled and out.reply == "That's too many timers at once. One step could not be done: the chat says why."
    assert asyncio.run(api.attempt(app, "household", {**HOUSEHOLD, "sandbox": False}, "tea time")).handled is False


# ── the house speaker, end to end ────────────────────────────────────────────────────────────

def _speak(app_parts, links, *texts):
    def make():
        a = web.Application()
        a["agent_links"] = links
        for k, v in app_parts.items():
            a[k] = v
        vc.register(a)
        return a

    async def run():
        out = []
        async with TestClient(TestServer(make())) as c:
            for t in texts:
                r = await c.post(vc.PATH, json={"text": t, "device_id": "pe1"},
                                 headers={"Authorization": f"Bearer {vc.token()}"})
                out.append(await r.json())
        return out
    return asyncio.run(run())


def test_at_the_speaker_without_the_agent_and_a_longer_request_still_goes_to_it(speaker_home, tmp_path, monkeypatch):  # noqa: F811
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    api.store(app, "household").create(TEA, GARY)
    links = FakeLinks(down=True)                              # the agent need not even be running
    (one,) = _speak({"fast_home": f, "timers": t}, links, "It's tea time.")
    assert tts.unmark(one["speech"])[0] == "Tea timer, 3 minutes, starting now." and one["continue"] is False
    assert links._client.started == [] and t.store.live("household")[0].where == "pe1"
    links = FakeLinks()
    _speak({"fast_home": f, "timers": t}, links, "what time is tea time at grandma's")
    assert len(links._client.started) == 1 and len(t.store.live("household")) == 1


def test_a_phrase_that_is_also_a_quick_command_starts_the_routine_and_the_page_warns(speaker_home, tmp_path, monkeypatch):  # noqa: F811
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    cat = f.catalogue("household")
    lib = f.library("household")
    lib.create(fast_home_api.fh.entry_for(["area.kitchen"], True, None, cat), ["cosy time"], cat)
    a = api.store(app, "household").create({"trigger": {"kind": "phrase", "phrases": ["cosy time", "kitchen lights party"]},
                                            "steps": [{"kind": "say", "text": "Cosy it is."}]}, GARY)
    warned = api.warnings(app, "household", a, HOUSEHOLD)
    assert len(warned) == 2 and "Same words as a household phrase: “cosy time”" in warned[0] and "done instead" in warned[0]
    assert "quick command" not in warned[0] and "sounds like a light command" in warned[1]
    found = api.clashes(app, "household", a, HOUSEHOLD)                  # the same, for the row on the list (4: B4)
    assert [(c["phrase"], c["kind"]) for c in found] == [("cosy time", "household"), ("kitchen lights party", "lights")]
    assert found[0]["other"] and [c["warning"] for c in found] == warned
    (one,) = _speak({"fast_home": f, "timers": t}, FakeLinks(down=True), "cosy time")
    assert tts.unmark(one["speech"])[0] == "Cosy it is." and f.recent.get("household") is None      # no light was switched


# ── the page's routes ────────────────────────────────────────────────────────────────────────

def test_people_read_make_change_and_delete_with_the_routines_access_rule(tmp_path, monkeypatch):
    import gateway.dashboard_api as dash
    app0, t, f, clock, said = _app(tmp_path, monkeypatch)
    # Gary manages Logos: the household agent's routines are changed only by an admin of its household (7 Dec).
    who = {"u": {"id": "u1", "username": "Gary", "display_name": "Gary", "role": "admin"}}
    monkeypatch.setattr(dash, "_user", lambda r: who["u"])

    async def visible(request, username):
        return {"household": {"owners": ["gary"], "definition": HOUSEHOLD}} if username.lower() == "gary" else {}
    monkeypatch.setattr(dash, "_visible_agents", visible)
    url = api.PATH.format(name="household")

    async def run():
        app = web.Application()
        app["fast_home"], app["timers"] = f, t
        api.register(app)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            hd = {"X-CSRF-Token": "t"}
            empty = await (await c.get(url)).json()
            no_csrf = (await c.post(url, json=TEA)).status
            made = await (await c.post(url, json=TEA, headers=hd)).json()
            aid = made["id"]
            bad = await c.post(url, json={**TEA, "steps": [{"kind": "shell", "run": "x"}],
                                          "trigger": {"kind": "phrase", "phrases": ["scene time"]}}, headers=hd)
            off = await (await c.put(f"{url}/{aid}", json={"enabled": False, "name": "Tea"}, headers=hd)).json()
            clash = await c.put(f"{url}/{aid}", json={"trigger": {"kind": "phrase", "phrases": ["set a timer for 2 minutes"]}}, headers=hd)
            gone = (await c.put(f"{url}/a0000000000", json={"enabled": True}, headers=hd)).status
            other = (await c.get(api.PATH.format(name="someone-elses"))).status
            not_json = (await c.post(url, data="x", headers=hd)).status
            who["u"] = {"id": "u2", "username": "bela", "display_name": "Bela", "role": "user"}
            stranger = [(await c.get(url)).status, (await c.delete(f"{url}/{aid}", headers=hd)).status]
            who["u"] = {"id": "u1", "username": "gary", "display_name": "Gary", "role": "user"}      # one of its people
            member = [(await c.get(url)).status, (await c.delete(f"{url}/{aid}", headers=hd)).status,
                      (await c.put(f"{url}/{aid}", json={"enabled": True}, headers=hd)).status,
                      (await c.post(url, json=TEA, headers=hd)).status]
            who["u"] = {"id": "u1", "username": "gary", "display_name": "Gary", "role": "admin"}
            deleted = await (await c.delete(f"{url}/{aid}", headers=hd)).json()
            twice = (await c.delete(f"{url}/{aid}", headers=hd)).status
            return empty, no_csrf, made, (bad.status, await bad.json()), off, (clash.status, await clash.json()), gone, \
                other, not_json, stranger, deleted, twice, member
    empty, no_csrf, made, bad, off, clash, gone, other, not_json, stranger, deleted, twice, member = asyncio.run(run())
    assert member == [200, 403, 403, 403]          # one of its people, not its household admin: reads, changes nothing
    assert empty["routines"] == [] and empty["kinds"] == {
        "triggers": ["phrase"], "steps": ["ask_agent", "lights", "list_add", "say", "scene", "timer", "wait"]}
    assert empty["limits"]["timer_min"] == 5 and empty["limits"]["timer_max"] == 43200
    assert no_csrf == 403
    (a,) = made["routines"]
    assert a["by"] == {"kind": "person", "name": "gary"} and a["sentence"].startswith("When you say “it's tea time”")
    assert a["warnings"] == [] and a["id"] == made["id"]
    assert bad[0] == 409 and "not a step" in bad[1]["message"]
    assert off["routines"][0]["enabled"] is False and off["routines"][0]["name"] == "Tea"
    assert clash[0] == 409 and "already a timer command" in clash[1]["message"]
    assert gone == 404 and other == 404 and not_json == 409 and stranger == [404, 404]
    assert deleted["routines"] == [] and twice == 404


def test_the_test_button_runs_a_routine_as_a_test_and_hands_the_agents_step_on(tmp_path, monkeypatch):
    """B1 to B3 of the Routines redesign: POST …/spoken/<id>/run keeps a run with where "test", answers what was said,
    hands the agent's last step to routine_waits.run_one; the list carries the last three runs of each routine."""
    import gateway.dashboard_api as dash
    from gateway import routine_waits
    app0, t, f, clock, said = _app(tmp_path, monkeypatch)
    who = {"u": {"id": "u1", "username": "Gary", "display_name": "Gary", "role": "admin"}}
    monkeypatch.setattr(dash, "_user", lambda r: who["u"])

    async def visible(request, username):
        return {"household": {"owners": ["gary"], "definition": HOUSEHOLD}} if username.lower() == "gary" else {}
    monkeypatch.setattr(dash, "_visible_agents", visible)
    handed = []

    async def run_one(app, row):
        handed.append(dict(row))
        api.store(app, "household").run_step(row["routine"], row["run"], row["step"], "done", "at 10:00")
        return "done"
    monkeypatch.setattr(routine_waits, "run_one", run_one)
    url = api.PATH.format(name="household")

    async def go():
        app = web.Application()
        app["fast_home"], app["timers"] = f, t
        app["routine_free"] = lambda: (True, "")
        api.register(app)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            hd = {"X-CSRF-Token": "t"}
            plain = await (await c.post(url, json={"name": "Hello", "trigger": {"kind": "phrase", "phrases": ["say hello please"]},
                                                   "steps": [{"kind": "say", "text": "Hello there"}]}, headers=hd)).json()
            asking = await (await c.post(url, json={"name": "Ask", "trigger": {"kind": "phrase", "phrases": ["ask away"]},
                                                    "steps": [{"kind": "say", "text": "One moment"},
                                                              {"kind": "ask_agent", "text": "what is on tonight"}]}, headers=hd)).json()
            off = await (await c.post(url, json={"name": "Off", "enabled": False, "trigger": {"kind": "phrase", "phrases": ["off one"]},
                                                 "steps": [{"kind": "say", "text": "x"}]}, headers=hd)).json()
            no_csrf = (await c.post(f"{url}/{plain['id']}/run")).status
            ran = await c.post(f"{url}/{plain['id']}/run", headers=hd)
            ran_body = await ran.json()
            ask_ran = await (await c.post(f"{url}/{asking['id']}/run", headers=hd)).json()
            await asyncio.sleep(0.05)
            refused = await c.post(f"{url}/{off['id']}/run", headers=hd)
            gone = (await c.post(f"{url}/a0000000000/run", headers=hd)).status
            other = (await c.post(api.PATH.format(name="someone-elses") + "/a0000000000/run", headers=hd)).status
            who["u"] = {"id": "u1", "username": "gary", "display_name": "Gary", "role": "user"}        # not its household admin
            member = (await c.post(f"{url}/{plain['id']}/run", headers=hd)).status
            return plain, asking, no_csrf, (ran.status, ran_body), ask_ran, (refused.status, await refused.json()), gone, other, member
    plain, asking, no_csrf, (status, body), ask_ran, refused, gone, other, member = asyncio.run(go())
    assert no_csrf == 403 and member == 403 and gone == 404 and other == 404
    assert status == 200 and body["reply"] == "Hello there" and body["asked"] is False and body["run"].startswith("r")
    runs = api.store(app0, "household").runs(plain["id"])
    assert [(r["id"], r["where"]) for r in runs] == [(body["run"], "test")]
    assert runs[0]["steps"][0]["outcome"] == "done"
    # the agent's step: handed through run_one, once, in a conversation of its own, marked as a test
    assert ask_ran["asked"] is True and ask_ran["reply"] == "One moment"
    (row,) = handed
    assert row["ask"] == "what is on tonight" and row["step"] == 1 and row["run"] == ask_ran["run"] and row["test"] is True
    assert row["agent"] == "household" and row["routine"] == asking["id"]
    (kept,) = api.store(app0, "household").runs(asking["id"])
    assert kept["where"] == "test" and [s["outcome"] for s in kept["steps"]] == ["done", "done"]
    assert refused[0] == 409 and "Turn it on" in refused[1]["message"]


def test_the_list_carries_the_last_three_runs_of_each_of_yours_and_not_of_someone_elses(tmp_path, monkeypatch):
    st = store(tmp_path, "gary-agent")
    a = st.create(TEA, GARY)
    for i in range(5):
        rid = st.run_start(a["id"], "chat", "phrase", a["steps"])
        st.run_step(a["id"], rid, 0, "failed" if i == 2 else "done", "the house did not answer" if i == 2 else "")
    monkeypatch.setattr(api, "store", lambda app, agent: st)              # one store, as the page would read it
    (one,) = api._spoken({}, "gary-agent", HOUSEHOLD, True)
    (theirs,) = api._spoken({}, "gary-agent", HOUSEHOLD, False)
    assert len(one["recent"]) == api.RECENT == 3 and one["recent"][0] == one["last"]
    assert [r["steps"][0]["outcome"] for r in one["recent"]] == ["done", "done", "failed"]
    assert "recent" not in theirs and theirs["last"]["id"] == one["last"]["id"]


# ── the agent's tools ────────────────────────────────────────────────────────────────────────

def test_the_agent_makes_lists_changes_and_deletes_its_own(tmp_path, monkeypatch):
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    op = lambda body: asyncio.run(api.agent_op(app, "household", body))            # noqa: E731
    none = op({"action": "list"})
    assert none["done"] and none["routines"] == [] and "No routine starts with a phrase yet" in none["tell"]
    made = op({"action": "create", "name": "Tea time", "phrases": ["it's tea time"],
               "steps": [{"kind": "timer", "seconds": 180, "label": "tea"}, {"kind": "say", "text": "Your teas are ready"}]})
    assert made["done"] and "the Routines page, under “When you say”" in made["tell"]
    assert made["routine"]["by"] == {"kind": "agent", "name": "household", "asked": False}      # no ticket: no person behind it
    assert "3 minute tea timer, then say “Your teas are ready”" in made["tell"]
    listed = op({"action": "list"})
    assert [a["sentence"] for a in listed["routines"]] == [made["routine"]["sentence"]]
    refused = op({"action": "create", "phrases": ["lights time"], "steps": [{"kind": "lights", "on": True}]})
    assert refused["done"] is False and "Not saved" in refused["tell"] and "Nothing was made" in refused["tell"]
    assert len(op({"action": "list"})["routines"]) == 1
    changed = op({"action": "change", "id": made["id"], "enabled": False})
    assert changed["done"] and "(it is off)" in changed["tell"] and changed["routine"]["steps"] == made["routine"]["steps"]
    assert op({"action": "change", "id": "a0000000000", "enabled": True})["done"] is False
    assert op({"action": "delete", "id": made["id"]})["done"] is True
    assert op({"action": "delete", "id": made["id"]})["done"] is False and op({"action": "nonsense"})["done"] is False
    assert asyncio.run(api.at_speaker(app, "household", HOUSEHOLD, "it's tea time", "pe1")).handled is False


def test_an_agent_whose_timers_are_turned_off_cannot_make_a_timer_step(tmp_path, monkeypatch):
    from gateway import permission_table
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(permission_table, "timers_off", lambda e, agent: True)
    out = asyncio.run(api.agent_op(app, "household", {"action": "create", "phrases": ["tea time"], "steps": TEA["steps"]}))
    assert out["done"] is False and "timers are turned off" in out["tell"]
    ok = asyncio.run(api.agent_op(app, "household", {"action": "create", "phrases": ["tea time"],
                                                     "steps": [{"kind": "say", "text": "Kettle on."}]}))
    assert ok["done"] is True


def test_the_agents_door_the_chat_and_the_plugins_tools(tmp_path, monkeypatch):
    from tests.unit.test_fast_home import _plugin
    app0, t, f, clock, said = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(fast_home_api, "valid", lambda agent, tok, env=None: tok == "good")

    async def run():
        app = web.Application()
        app["fast_home"], app["timers"] = f, t
        fast_home_api.register(app)
        out = []
        async with TestClient(TestServer(app)) as c:
            for body, tok in (({"agent": "household", "op": "routine", "action": "create", "phrases": ["tea time"],
                                "steps": TEA["steps"]}, "good"),
                              ({"agent": "household", "op": "try", "text": "Tea time!", "chat_id": "!r:example.org"}, "good"),
                              ({"agent": "household", "op": "routine", "action": "list"}, "bad")):
                r = await c.post(fast_home_api.PATH, json=body, headers={"Authorization": f"Bearer {tok}"})
                out.append((r.status, await r.json()))
        return out
    (s1, made), (s2, chat), (s3, _) = asyncio.run(run())
    assert s1 == 200 and made["done"] and s3 == 403
    assert s2 == 200 and chat["handled"] and chat["reply"] == "Tea timer, 3 minutes, starting now." and "routine" in chat["note"]

    p = _plugin(monkeypatch, tmp_path)
    sent = []
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: sent.append(body) or {"done": True})
    p.list_routines({"evil": 1})
    p.create_routine({"phrases": ["tea time"], "steps": TEA["steps"], "id": "x", "by": "me"})
    p.change_routine({"id": "a1", "enabled": False})
    p.delete_routine({"id": "a1", "name": "x"})
    assert sent == [{"op": "routine", "action": "list"},
                    {"op": "routine", "action": "create", "phrases": ["tea time"], "steps": TEA["steps"]},
                    {"op": "routine", "action": "change", "id": "a1", "enabled": False},
                    {"op": "routine", "action": "delete", "id": "a1"}]
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: {})
    assert json.loads(p.create_routine({"phrases": ["x"], "steps": []})) == {
        "done": False, "tell": "Logos did not answer, so no routine was made or changed. Say so."}


def test_a_line_for_the_chat_is_posted_as_an_ordinary_message(tmp_path, monkeypatch):
    from tests.unit.test_fast_home import _plugin
    p = _plugin(monkeypatch, tmp_path)
    posted = []
    chat = SimpleNamespace(post=lambda heard, answer, late, who="": posted.append(("exchange", heard, answer)),
                           post_plain=lambda text, room="": posted.append(("plain", text, room)))
    monkeypatch.setattr(p, "_speaker_chat", lambda: chat)
    monkeypatch.setattr(p, "_runner", lambda: object())

    class Stop(BaseException):
        pass
    replies = iter([{"posts": [{"heard": "", "answer": "Your teas are ready", "plain": True, "room": "!tea:example.org"},
                              {"heard": "tea time", "answer": "Tea timer, 3 minutes, starting now.", "who": "Gary"}]}])

    def post(body, timeout=4.0, conf=None):
        try:
            return next(replies)
        except StopIteration:
            raise Stop()
    monkeypatch.setattr(p, "_post", post)
    with pytest.raises(Stop):
        p._poll_forever()
    assert posted == [("plain", "Your teas are ready", "!tea:example.org"),
                      ("exchange", "tea time", "Tea timer, 3 minutes, starting now.")]


def test_the_speaker_chat_plugin_posts_the_line_and_tells_the_conversation(tmp_path, monkeypatch):
    from tests.unit.test_speaker_chat_plugin import CONF, MatrixAdapter, Runner, load
    import sys
    import types
    calls = []
    mirror = types.ModuleType("gateway.mirror")
    mirror.mirror_to_session = lambda *a, **k: calls.append((a, k)) or True
    monkeypatch.setitem(sys.modules, "gateway.mirror", mirror)
    m = load(monkeypatch, tmp_path)
    adapter = MatrixAdapter()
    runner = Runner(adapter)
    try:
        assert m.post_plain("Your teas\n are ready", runner=runner) is True
        assert m.post_plain("In the chat it was written in", room="!own:example.org", runner=runner) is True
        assert m.post_plain("", runner=runner) is False
        assert m.post_plain("x", room="not a room", runner=runner) is True          # the home room instead
        for _ in range(100):
            runner.drain()
            if len(adapter.sent) == 3 and len(calls) >= 3:
                break
    finally:
        runner.stop()
    assert adapter.sent[0] == (CONF["MATRIX_HOME_ROOM"], {"msgtype": "m.text", "body": "Your teas are ready"})
    assert adapter.sent[1][0] == "!own:example.org" and adapter.sent[2][0] == CONF["MATRIX_HOME_ROOM"]
    assert any("Your teas are ready" in a[2] and k.get("session_id") == "room-sid" for a, k in calls)


# ── what the agents are told, and where the tools are kept ───────────────────────────────────

def test_the_agents_rules_say_what_exists_and_where_it_is_seen():
    soul = (REPO / "souls/_shared/routines.md").read_text()
    assert "utomation" not in soul
    for kind in ro.STEPS:
        assert f"| `{kind}` |" in soul, kind
    for needed in ("create_routine", "list_routines", "change_routine", "delete_routine",
                   "routine_options", "done: true", "cronjob_manage", "answer from both", "never from memory",
                   "only when a person asks", "skills_library_want", "on the Routines page", "you, so slower"):
        assert needed.replace("\n", " ") in " ".join(soul.split()), needed


def test_the_tools_are_the_plugins_and_a_short_speaker_turn_keeps_them():
    import yaml
    from gateway import model_guard as mg
    names = ["list_routines", "routine_options", "create_routine", "change_routine", "delete_routine"]
    plugin = yaml.safe_load((REPO / "infra/agent-plugins/logos-fast-home/plugin.yaml").read_text())
    assert all(n in plugin["provides_tools"] for n in names)
    assert all(mg.speaker_tool({"name": n}) for n in names)


def test_the_kinds_in_the_docs_are_the_kinds_in_the_code():
    doc = (REPO / "docs/routines.md").read_text()
    for kind in list(ro.TRIGGERS) + list(ro.STEPS):
        assert f"`{kind}`" in doc


def test_a_kept_last_run_is_given_only_to_logos_own_jobs():
    """7 Dec: a job Logos made again takes its last run from the agent's kept file; one someone asked for that reuses
    an old name ("reminder") has not run, and says so."""
    from gateway import routines_api
    listing = ("Scheduled jobs:\n"
               "  aaaaaaaaaaaa [active]\n    Name:      weekly-digest\n    Schedule:  40 18 * * 0\n"
               "  bbbbbbbbbbbb [active]\n    Name:      reminder\n    Schedule:  once\n")
    kept = '{"weekly-digest": {"last_run_at": "2026-12-06T18:40:00+00:00", "last_status": "ok"}, ' \
           '"reminder": {"last_run_at": "2026-11-30T18:00:00+00:00", "last_status": "ok"}}'

    class Runtime:
        def sbx(self, name, script, input=None):
            return kept if "last_runs" in script else listing
    jobs = {j["name"]: j for j in routines_api._jobs(Runtime(), "gary")}
    assert jobs["weekly-digest"]["last_run"].startswith("2026-12-06T18:40") and jobs["weekly-digest"]["last_ok"]
    assert jobs["reminder"]["last_run"] is None


def test_a_renamed_household_list_is_followed_by_the_steps_that_add_to_it(tmp_path):
    # 9 Dec: a list renamed on the Lists screen. A step holds the list's name, so every step that adds to it is
    # given the new one; other lists' steps, and everything else about the routine, stay.
    st = store(tmp_path)
    phrase = lambda words: {"kind": "phrase", "phrases": [words]}
    milk = st.create({"trigger": phrase("we are out of milk"),
                      "steps": [{"kind": "list_add", "list": "Shopping list", "item": "Milk"},
                                {"kind": "say", "text": "On the list."},
                                {"kind": "list_add", "list": "To do", "item": "Check the fridge"}]}, GARY)
    jobs = st.create({"trigger": phrase("the bins are full"),
                      "steps": [{"kind": "list_add", "list": "To do", "item": "Bins"}]}, GARY)
    assert st.rename_list("the shopping list", "Food shop") == 1
    now = {a["id"]: a for a in st.all()}
    assert [s.get("list") for s in now[milk["id"]]["steps"]] == ["Food shop", None, "To do"]
    assert now[jobs["id"]] == jobs and now[milk["id"]]["changed"] == milk["changed"]
    assert {k: v for k, v in now[milk["id"]].items() if k != "steps"} == {k: v for k, v in milk.items() if k != "steps"}
    assert st.rename_list("To do", "Jobs") == 2 and st.rename_list("To do", "Jobs") == 0
    assert st.rename_list("", "Jobs") == 0 and store(tmp_path, "gary").rename_list("Jobs", "Tasks") == 0


def test_only_the_renamers_household_has_its_routines_changed(tmp_path, monkeypatch):
    # Another household's list of the same name is another list: its agents' routines are left alone.
    from types import SimpleNamespace
    from gateway import households as hh, households_api
    step = {"trigger": {"kind": "phrase", "phrases": ["we are out of milk"]},
            "steps": [{"kind": "list_add", "list": "Shopping list", "item": "Milk"}]}
    for agent in ("household", "gary", "rivers"):
        store(tmp_path, agent).create(step, GARY)
    agents = {"household": {"home": "main"}, "gary": {"owners": ["gary"]}, "rivers": {"home": "rivers"}}
    monkeypatch.setattr(households_api, "agents_of", lambda rt: agents)
    monkeypatch.setattr(hh, "homes", lambda e, a: {"gary": "main", "kim": "rivers"})
    monkeypatch.setattr(hh, "agent_household", lambda agent, homes: agent.get("home") or homes.get(agent["owners"][0]))
    app, rt = {"timers": SimpleNamespace(env=env(tmp_path))}, SimpleNamespace(env=env(tmp_path))
    assert api.list_renamed(app, rt, "gary", "Shopping list", "Food") == 2
    assert [store(tmp_path, a).all()[0]["steps"][0]["list"] for a in agents] == ["Food", "Food", "Shopping list"]
    assert api.list_renamed(app, rt, "nobody", "Shopping list", "Food") == 0
    # One household, none set up: every agent's.
    monkeypatch.setattr(hh, "homes", lambda e, a: None)
    assert api.list_renamed(app, rt, "gary", "Shopping list", "Food") == 1


def test_the_press_button_runs_a_routine_by_hand_for_whoever_may_use_the_agent(tmp_path, monkeypatch):
    """Home's Routines widget: POST …/spoken/<id>/press runs the routine as its phrase would, kept with where "hand";
    the household agent's people may press what only its admin may change; another person's agent is 404; an unknown
    routine 404; an off one 409; the list for the widget offers only enabled routines of agents the person may use."""
    import gateway.dashboard_api as dash
    from gateway import routine_waits
    app0, t, f, clock, said = _app(tmp_path, monkeypatch)
    who = {"u": {"id": "u1", "username": "gary", "display_name": "Gary B.", "role": "admin"}}
    monkeypatch.setattr(dash, "_user", lambda r: who["u"])

    async def visible(request, username):
        return {"household": {"owners": ["gary"], "definition": HOUSEHOLD}} if username.lower() == "gary" else {}
    monkeypatch.setattr(dash, "_visible_agents", visible)
    monkeypatch.setattr(dash, "may_change_routines", lambda *a, **k: _false())
    handed, posted = [], []
    monkeypatch.setattr(api, "PRESS_GAP", 0.0)
    monkeypatch.setattr(api, "_post", lambda app, agent, text, chat: posted.append(text) or True)

    async def run_one(app, row):
        handed.append(dict(row))
        return "done"
    monkeypatch.setattr(routine_waits, "run_one", run_one)
    url = api.PATH.format(name="household")

    async def go():
        app = web.Application()
        app["fast_home"], app["timers"] = f, t
        app["routine_free"] = lambda: (True, "")
        api.register(app)
        st = api.store(app, "household")
        hello = st.create({"name": "Hello", "trigger": {"kind": "phrase", "phrases": ["say hello please"]},
                           "steps": [{"kind": "say", "text": "Hello there"}]}, GARY)
        asking = st.create({"name": "Ask", "trigger": {"kind": "phrase", "phrases": ["ask away"]},
                            "steps": [{"kind": "ask_agent", "text": "what is on tonight"}]}, GARY)
        off = st.create({"name": "Off", "enabled": False, "trigger": {"kind": "phrase", "phrases": ["off one"]},
                         "steps": [{"kind": "say", "text": "x"}]}, GARY)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            hd = {"X-CSRF-Token": "t"}
            no_csrf = (await c.post(f"{url}/{hello['id']}/press")).status
            ran = await c.post(f"{url}/{hello['id']}/press", headers=hd)
            ran_body = await ran.json()
            asked = await (await c.post(f"{url}/{asking['id']}/press", headers=hd)).json()
            await asyncio.sleep(0.05)
            refused = await c.post(f"{url}/{off['id']}/press", headers=hd)
            gone = (await c.post(f"{url}/a0000000000/press", headers=hd)).status
            other = (await c.post(api.PATH.format(name="someone-elses") + f"/{hello['id']}/press", headers=hd)).status
            who["u"] = {"id": "u2", "username": "bela", "display_name": "Bela", "role": "user"}       # may not use the agent
            stranger = (await c.post(f"{url}/{hello['id']}/press", headers=hd)).status
            who["u"] = {"id": "u1", "username": "gary", "display_name": "Gary", "role": "user"}      # a person, not an admin
            member = (await c.post(f"{url}/{hello['id']}/press", headers=hd)).status
            member_test = (await c.post(f"{url}/{hello['id']}/run", headers=hd)).status
            return hello, asking, off, no_csrf, (ran.status, ran_body), asked, (refused.status, await refused.json()), gone, other, stranger, member, member_test
    hello, asking, off, no_csrf, (status, body), asked, refused, gone, other, stranger, member, member_test = asyncio.run(go())
    assert no_csrf == 403 and gone == 404 and other == 404 and stranger == 404
    assert status == 200 and body["reply"] == "Hello there" and body["problems"] == 0 and body["asked"] is False
    assert member == 200 and member_test == 403          # may press what only its admin may Test or change
    assert refused[0] == 409 and "off" in refused[1]["message"]
    runs = api.store(app0, "household").runs(hello["id"])
    assert [r["where"] for r in runs] == ["hand", "hand"] and runs[-1]["steps"][0]["outcome"] == "done"
    assert asked["asked"] is True and len(handed) == 1 and handed[0]["ask"] == "what is on tonight"
    assert handed[0]["who"] == "gary"                     # the username, as the speaker and the chat pass it (a timer's owner)
    assert body["steps"] == 1 and posted == []            # a press says nothing in the chat: the button's state is the feedback
    assert api.store(app0, "household").runs(off["id"]) == []         # an off routine left no run


async def _false():
    return False


def test_the_widget_lists_only_enabled_routines_of_agents_the_person_may_use(tmp_path, monkeypatch):
    import gateway.dashboard_api as dash
    app0, t, f, clock, said = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(dash, "_user", lambda r: {"id": "u1", "username": "gary", "display_name": "Gary", "role": "user"})

    async def visible(request, username):
        return {"household": {"owners": ["gary"], "definition": HOUSEHOLD}}
    monkeypatch.setattr(dash, "_visible_agents", visible)
    monkeypatch.setattr(dash, "may_change_routines", lambda *a, **k: _false())
    st = api.store(app0, "household")
    on = st.create({"name": "Hello", "trigger": {"kind": "phrase", "phrases": ["say hello please"]},
                    "steps": [{"kind": "say", "text": "Hi"}]}, GARY)
    off = st.create({"name": "Off", "enabled": False, "trigger": {"kind": "phrase", "phrases": ["off one"]}, "steps": [{"kind": "say", "text": "x"}]}, GARY)
    app0["sandbox_backend"] = object()
    monkeypatch.setattr("gateway.agent_chat.runtime_of", lambda b: object())
    monkeypatch.setattr(dash, "prefs_of", lambda uid: {})
    req = SimpleNamespace(app=app0, query={})
    got = asyncio.run(api.widget_listing(req))
    assert [(r["key"], r["name"], r["kind"], r["on"]) for r in got["routines"]] == [
        (f"household/{on['id']}", "Hello", "say", True), (f"household/{off['id']}", "Off", "say", False)]
    assert got["known"] == ["household"] and got["jobs_known"] == []          # no timed jobs unless asked for
    monkeypatch.setattr(api.ro.Store, "all", lambda self: (_ for _ in ()).throw(OSError("x")))
    broke = asyncio.run(api.widget_listing(req))                              # one agent's file does not take the widget down
    assert broke["state"] == "ok" and broke["routines"] == [] and broke["known"] == []
    monkeypatch.setattr("gateway.agent_chat.runtime_of", lambda b: None)
    assert asyncio.run(api.widget_listing(req))["state"] == "unreachable"


def test_a_second_press_of_the_same_routine_at_once_does_not_run_it_again(tmp_path, monkeypatch):
    import gateway.dashboard_api as dash
    app0, t, f, clock, said = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(dash, "_user", lambda r: {"id": "u1", "username": "gary", "display_name": "Gary", "role": "user"})

    async def visible(request, username):
        return {"household": {"owners": ["gary"], "definition": HOUSEHOLD}}
    monkeypatch.setattr(dash, "_visible_agents", visible)
    api._pressed.clear()

    async def go():
        app = web.Application()
        app["fast_home"], app["timers"] = f, t
        api.register(app)
        a = api.store(app, "household").create({"name": "Hello", "trigger": {"kind": "phrase", "phrases": ["say hello please"]},
                                                "steps": [{"kind": "say", "text": "Hi"}]}, GARY)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            hd = {"X-CSRF-Token": "t"}
            u = f"{api.PATH.format(name='household')}/{a['id']}/press"
            return a, await (await c.post(u, headers=hd)).json(), await (await c.post(u, headers=hd)).json()
    a, one, two = asyncio.run(go())
    assert one["run"] and not one.get("again") and two["again"] is True and two["run"] == ""
    assert len(api.store(app0, "household").runs(a["id"])) == 1


def test_the_routines_home_choice_is_a_short_list_of_unique_keys():
    import gateway.dashboard_api as dash
    ok = dash._pref_ok
    assert ok("routines_home", []) and ok("routines_home", ["gary/a1b2", "job:gary/0123abcd"])
    assert not ok("routines_home", ["gary/a1", "gary/a1"]) and not ok("routines_home", ["../x/y"]) and not ok("routines_home", "gary/a1")
    assert not ok("routines_home", [f"gary/a{i}" for i in range(dash.MAX_ROUTINES_HOME + 1)])
    assert not ok("routines_home", ["gary/a1\n"])                               # `$` would let a newline through


def test_a_press_posts_nothing_in_any_later_part_but_tells_whoever_pressed_it(tmp_path, monkeypatch):
    """wait then say, and timer then say: the line after a wait or a timer is recorded as done and not posted in the
    chat when the run was started by hand; whoever pressed it gets it as a phone alert (the Timers line) and on the
    house speaker, as an ordinary timer set away from it would be said; never with the agent not allowed to speak up
    there. Started by phrase it is still said. The mark travels in the timer's context, so it survives a restart."""
    from gateway import permission_table, push
    app, t, f, clock, said = _app(tmp_path, monkeypatch)
    posted, alerts, quiet = [], [], []

    async def send_to(a, username, group, message):
        alerts.append((username, group, message["title"], message["body"], message["link"]))
        return 1
    monkeypatch.setattr(push, "send_to", send_to)
    monkeypatch.setattr(permission_table, "speaker_off", lambda env, agent, what: bool(quiet))
    monkeypatch.setattr(api, "_post", lambda a, agent, text, chat: posted.append(text) or True)
    slept = []

    async def sleep(s):
        slept.append(s)
    app["routines_sleep"] = sleep
    st = api.store(app, "household")
    waits = st.create({"name": "Night", "trigger": {"kind": "phrase", "phrases": ["night night"]},
                       "steps": [{"kind": "wait", "seconds": 60}, {"kind": "say", "text": "Good night"}]}, GARY)
    timed = st.create(TEA, GARY)

    async def go(a, hand):
        out = await api.start(app, "household", HOUSEHOLD, a, "x", who="gary", hand=hand, test=not hand)
        await asyncio.sleep(0.05)
        return out
    asyncio.run(go(waits, True))
    assert posted == [] and [r["steps"][1]["outcome"] for r in st.runs(waits["id"])] == ["done"] and [r["where"] for r in st.runs(waits["id"])] == ["hand"]
    assert alerts == [("gary", "timers", "Night", "Good night", "#/home")]             # on the phone of whoever pressed it
    assert said == [("assist_satellite.hall_speaker", "Good night")]                   # and on the house speaker
    alerts.clear(), said.clear()
    asyncio.run(go(waits, False))
    assert [r["steps"][1]["outcome"] for r in st.runs(waits["id"])][0] == "done"        # by test: said as before (chat: nowhere to speak)
    assert posted == ["Good night"]                       # by test (not by hand) the line after the wait is still posted
    assert alerts == []                                   # ... and that is all: no alert for a run that was not a press
    posted.clear(), said.clear()
    quiet.append(1)                                       # the agent may not speak up at the speaker: the phone only
    # a timer then a say, by hand, and Logos starts again before the timer ends: the mark is in the timer's kept context
    asyncio.run(go(timed, True))
    again = timers_api.Timers(env(tmp_path), clock=clock, path=tmp_path / "timers.json")
    clock.t += 185
    (ev,) = again.store.tick()
    assert ev.timer.then.get("hand") is True
    asyncio.run(api.after_timer({**app, "timers": again}, ev.timer))
    assert posted == [] and said == [] and [s["outcome"] for s in st.runs(timed["id"])[-1]["steps"]] == ["done", "done"]
    assert alerts == [("gary", "timers", "Tea time", "Your teas are ready", "#/home")]


def test_job_rows_past_the_cap_are_kept_when_chosen_and_the_job_cache_is_dropped(tmp_path, monkeypatch):
    import gateway.dashboard_api as dash
    app0, t, f, clock, said = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(dash, "_user", lambda r: {"id": "u1", "username": "gary", "display_name": "Gary", "role": "admin"})

    async def visible(request, username):
        return {"household": {"owners": ["gary"], "definition": HOUSEHOLD}}

    async def yes(*a, **k):
        return True
    monkeypatch.setattr(dash, "_visible_agents", visible)
    monkeypatch.setattr(dash, "may_change_routines", yes)
    monkeypatch.setattr(dash, "prefs_of", lambda uid: {"routines_home": ["job:household/%08x" % 55]})
    monkeypatch.setattr("gateway.agent_chat.runtime_of", lambda b: object())
    app0["sandbox_backend"] = object()
    calls = []
    monkeypatch.setattr(api, "_jobs", lambda rt, name: calls.append(name) or [
        {"id": "%08x" % i, "name": f"job{i}", "label": f"job{i}", "managed": False, "active": True} for i in range(60)])
    api._jobs_kept.clear()
    got = asyncio.run(api.widget_listing(SimpleNamespace(app=app0, query={})))
    keys = [r["key"] for r in got["routines"]]
    assert len(keys) == api.WIDGET_JOBS_MAX + 1 and "job:household/%08x" % 55 in keys and got["jobs_known"] == ["household"]
    asyncio.run(api.widget_listing(SimpleNamespace(app=app0, query={})))
    assert calls == ["household"]                                   # kept: one read
    api.forget_jobs("household")
    asyncio.run(api.widget_listing(SimpleNamespace(app=app0, query={})))
    assert calls == ["household", "household"]
