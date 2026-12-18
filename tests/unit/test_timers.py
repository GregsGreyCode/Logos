"""Timers and alarms without a model (2 Dec): gateway/timers.py (the words, the timers) and gateway/timers_api.py
(the speaker, the chat, the agents' tools, the ringing, Home and Notifications)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import timers as tm
from gateway import timers_api as api
from gateway import tts
from gateway import voice_converse as vc
from tests.unit.test_fast_home import HOUSEHOLD, FakeLinks, fast


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def svc(tmp_path, clock=None, now=None):
    clock = clock or Clock()
    return api.Timers({"HOME": str(tmp_path)}, clock=clock, path=tmp_path / "timers.json",
                      now=now or (lambda: datetime(2026, 12, 2, 18, 0))), clock


# ── the words ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text, seconds, label", [
    ("set a timer for 10 minutes", 600, ""),
    ("Set a timer for 10 minutes.", 600, ""),
    ("10 minute timer", 600, ""),
    ("a 10-minute timer please", 600, ""),
    ("Could you set a 10-minute timer, please?", 600, ""),
    ("timer for one and a half hours", 5400, ""),
    ("timer for 1.5 hours", 5400, ""),
    ("set a timer for an hour and a half", 5400, ""),
    ("set a pasta timer for 8 minutes", 480, "pasta"),
    ("set a timer for 8 minutes for the pasta", 480, "pasta"),
    ("set a timer called eggs for 6 minutes", 360, "eggs"),
    ("start a 3 minute egg timer", 180, "egg"),
    ("timer 90 seconds", 90, ""),
    ("timer for ninety seconds", 90, ""),
    ("set a timer for half an hour", 1800, ""),
    ("set a timer for a quarter of an hour", 900, ""),
    ("set a timer for an hour and 20 minutes", 4800, ""),
    ("set a timer for twenty five minutes", 1500, ""),
    ("set a timer for twenty-five minutes", 1500, ""),
    ("set a timer for 2 minutes 30", 150, ""),
    ("set a timer for a minute", 60, ""),
    ("put on a 4 minute timer for the toast", 240, "toast"),
    ("hey, set a timer for 45 seconds", 45, ""),
    ("set the oven timer for 20 minutes", 1200, "oven"),
    ("mets un minuteur de 10 minutes", 600, ""),
    ("minuteur 10 minutes", 600, ""),
    ("lance un minuteur de cinq minutes pour les pâtes", 300, "pates"),
    ("mets un minuteur d'une heure et demie", 5400, ""),
    ("un minuteur de quatre-vingt-dix secondes", 90, ""),
    ("mets un minuteur de vingt et une minutes", 1260, ""),
    ("minuteur pâtes 8 minutes", 480, "pates"),
    ("peux-tu mettre un minuteur de trois minutes", 180, ""),
    ("mets un minuteur d'un quart d'heure", 900, ""),
])
def test_setting_a_timer_in_many_words(text, seconds, label):
    c = tm.parse(text)
    assert c is not None and c.action == "set" and c.seconds == seconds and c.label == label


@pytest.mark.parametrize("text, action, label, every", [
    ("how long left", "left", "", False),
    ("how long is left on the pasta timer", "left", "pasta", False),
    ("how much time is left", "left", "", False),
    ("how long left on the eggs", "left", "eggs", False),
    ("how long until the pasta is done", "left", "pasta", False),
    ("combien de temps reste-t-il", "left", "", False),
    ("combien de temps reste-t-il sur le minuteur des pâtes", "left", "pates", False),
    ("what timers do I have", "list", "", False),
    ("what timers are running?", "list", "", False),
    ("quels minuteurs", "list", "", False),
    ("cancel the timer", "cancel", "", False),
    ("stop the timer", "cancel", "", False),
    ("cancel the pasta timer", "cancel", "pasta", False),
    ("delete the timer for the pasta", "cancel", "pasta", False),
    ("cancel the 10 minute timer", "cancel", "#600", False),
    ("cancel all timers", "cancel", "", True),
    ("cancel all the timers", "cancel", "", True),
    ("annule le minuteur", "cancel", "", False),
    ("annule tous les minuteurs", "cancel", "", True),
    ("pause the timer", "pause", "", False),
    ("pause the pasta timer", "pause", "pasta", False),
    ("mets le minuteur en pause", "pause", "", False),
    ("resume the pasta timer", "resume", "pasta", False),
    ("reprends le minuteur", "resume", "", False),
])
def test_asking_about_and_changing_timers(text, action, label, every):
    c = tm.parse(text)
    assert c is not None and (c.action, c.label, c.every) == (action, label, every)


@pytest.mark.parametrize("text, seconds, label", [
    ("add 2 minutes", 120, ""),
    ("add two minutes to the pasta timer", 120, "pasta"),
    ("2 more minutes", 120, ""),
    ("add another minute", 60, ""),
    ("give it 30 more seconds", 30, ""),
    ("ajoute 2 minutes", 120, ""),
])
def test_adding_time(text, seconds, label):
    c = tm.parse(text)
    assert c is not None and (c.action, c.seconds, c.label) == ("add", seconds, label)


@pytest.mark.parametrize("text", [
    "what time is it", "set a timer", "the timer on the oven is broken", "remind me in 10 minutes to check the oven",
    "turn off the kitchen lights", "how long does it take to boil an egg", "why did my timer not go off",
    "buy a kitchen timer", "set the oven to 200 degrees", "what's the weather", "is the timer done",
    "how long is the film", "add milk to the list", "set a timer for the pasta", "start the dishwasher in 10 minutes",
    "timer for ten", "set a timer for 25 hours", "stop", "tell me a joke about timers", "add the eggs to the list",
    "how long have I got until my train", "set a reminder for 10 minutes", "quelle heure est-il",
    "what's a good timer app", "my timer app is broken", "pause the music", "cancel my dentist appointment",
])
def test_anything_else_is_not_a_timer_command(text):
    assert tm.parse(text) is None


def test_numbers_in_words_and_durations():
    d = tm.parse_duration
    assert d("an hour and 20 minutes") == 4800 and d("one and a half hours") == 5400 and d("1 h 30") == 5400
    assert d("half an hour") == 1800 and d("three quarters of an hour") == 2700 and d("a couple of minutes") == 120
    assert d("une heure et quart") == 4500 and d("deux heures trente") == 9000 and d("soixante-dix secondes") == 70
    assert d("quatre-vingt-dix-neuf secondes") == 99 and d("twenty one minutes") == 1260
    assert d("pasta") is None and d("10") is None and d("") is None and d("25 hours") is None


@pytest.mark.parametrize("text, want", [
    ("7", (7, 0, None)), ("6:30 pm", (18, 30, "pm")), ("half past six", (6, 30, None)),
    ("quarter to seven", (6, 45, None)), ("seven thirty", (7, 30, None)), ("7 o'clock", (7, 0, None)),
    ("noon", (12, 0, "pm")), ("12 am", (0, 0, "am")), ("7 heures", (7, 0, None)), ("6 h 30", (6, 30, None)),
    ("sept heures et demie", (7, 30, None)), ("ten past 8", (8, 10, None)), ("the weather", None), ("25", None),
])
def test_clock_times(text, want):
    assert tm.parse_clock(text) == want


def test_alarms():
    c = tm.parse("wake me up at half past six")
    assert c.action == "alarm" and c.clock == (6, 30, None) and c.morning
    assert tm.parse("set an alarm for 6:30 am").clock == (6, 30, "am")
    assert tm.parse("réveille-moi à 7 heures").clock == (7, 0, None)
    assert tm.parse("cancel my alarm").alarm and tm.parse("what alarms do I have").action == "list"
    evening = datetime(2026, 12, 2, 18, 0)
    assert tm.next_at(7, 0, None, evening, morning=True) == datetime(2026, 12, 3, 7, 0)
    assert tm.next_at(7, 0, None, evening) == datetime(2026, 12, 2, 19, 0)       # the next 7 on the clock
    assert tm.next_at(7, 0, "am", evening) == datetime(2026, 12, 3, 7, 0)


def test_stop_words_and_which_one():
    assert tm.is_stop("Stop.") == (True, "") and tm.is_stop("OK") == (True, "") and tm.is_stop("thanks")[0]
    assert tm.is_stop("stop the pasta timer") == (True, "pasta") and tm.is_stop("arrête")[0]
    assert not tm.is_stop("what's the weather")[0]
    a = tm.Timer("a", "pasta", 480, 0.0)
    b = tm.Timer("b", "eggs", 360, 0.0)
    c = tm.Timer("c", "", 600, 0.0)
    assert tm.pick("the pasta", [a, b]) == [a] and tm.pick("eggs one", [a, b]) == [b] and tm.pick("the egg", [a, b]) == [b]
    assert tm.pick("both", [a, b]) == [a, b] and tm.pick("les deux", [a, b]) == [a, b]
    assert tm.pick("neither", [a, b]) == [] and tm.pick("the ten minute one", [a, c]) == [c]
    assert tm.pick("the first one", [a, b]) == [a] and tm.pick("what's the weather", [a, b]) is None


def test_what_is_said():
    t = tm.Timer("a", "pasta", 480, 1480.0)
    assert tm.said_set(t) == "Pasta timer, 8 minutes, starting now."
    assert tm.said_set(tm.Timer("b", "", 600, 0.0)) == "10 minutes, starting now."
    assert tm.said_set(tm.Timer("c", "pates", 300, 0.0, said="pâtes"), "fr") == "Minuteur « pâtes », 5 minutes, c'est parti."
    assert tm.said_left([t], 1000.0) == "8 minutes left on the pasta timer."
    assert tm.said_question([t, tm.Timer("b", "eggs", 360, 0.0)]) == "The pasta one or the eggs one?"
    assert tm.said_done(t) == "Your pasta timer is done." and tm.said_done(tm.Timer("x", "", 600, 0)) == \
        "Your 10-minute timer is done."
    assert tm.said_done(tm.Timer("y", "", 4800, 0)) == "Your timer of 1 hour and 20 minutes is done."
    assert tm.length_words(4800) == "1 hour and 20 minutes" and tm.length_words(190) == "3 minutes and 10 seconds"
    assert tm.original_words("Minuteur pour les PÂTES", "pates") == "pâtes"


# ── the timers ───────────────────────────────────────────────────────────────────────────────

def test_several_timers_pause_resume_add_and_cancel(tmp_path):
    clock = Clock()
    s = tm.Store(tmp_path / "t.json", clock=clock)
    pasta = s.add(480, "pasta", household="h")
    eggs = s.add(360, "eggs", household="h")
    s.add(60, "", household="other")
    assert [t.label for t in s.live("h")] == ["eggs", "pasta"]
    clock.t += 60
    s.pause(pasta.id)
    clock.t += 100
    assert s.get(pasta.id).remaining(clock.t) == 420                   # paused: it does not count down
    s.resume(pasta.id)
    assert s.get(pasta.id).end == clock.t + 420
    assert s.find("h", "egg") == [s.get(eggs.id)] and s.find("h", "#480") == [s.get(pasta.id)]
    s.extend(eggs.id, 120)
    assert s.get(eggs.id).remaining(clock.t) == 360 - 160 + 120
    s.cancel(eggs.id)
    assert [t.label for t in s.live("h")] == ["pasta"]
    assert (tmp_path / "t.json").stat().st_mode & 0o777 == 0o600


def test_ringing_repeats_then_rings_out_and_is_forgotten(tmp_path):
    clock = Clock()
    s = tm.Store(tmp_path / "t.json", clock=clock)
    t = s.add(10, "tea", household="h")
    assert s.tick() == []
    clock.t += 10
    ev = s.tick()
    assert [(e.kind, e.first) for e in ev] == [("ring", True)] and s.get(t.id).state == tm.RINGING
    clock.t += 5
    assert s.tick() == []
    clock.t += tm.RING_EVERY_S
    assert [(e.kind, e.first) for e in s.tick()] == [("ring", False)]
    clock.t += tm.RING_FOR_S
    assert [e.kind for e in s.tick()] == ["rang_out"] and s.get(t.id).state == tm.DONE
    clock.t += tm.KEEP_DONE_S
    s.tick()
    assert s.get(t.id) is None


def test_a_timer_that_ended_while_logos_was_down_rings_at_once_on_start(tmp_path):
    clock = Clock()
    s = tm.Store(tmp_path / "t.json", clock=clock)
    t = s.add(60, "bread", household="h")
    clock.t += 3600                                         # down for an hour
    again = tm.Store(tmp_path / "t.json", clock=clock)
    assert again.get(t.id).label == "bread"
    assert [(e.kind, e.first, e.timer.id) for e in again.tick()] == [("ring", True, t.id)]


def test_stopped_while_ringing(tmp_path):
    clock = Clock()
    s = tm.Store(tmp_path / "t.json", clock=clock)
    t = s.add(5, "", household="h")
    clock.t += 5
    s.tick()
    s.stop(t.id)
    assert s.get(t.id).state == tm.DONE and s.get(t.id).how == "stopped" and s.ringing("h") == []


# ── at the speaker, in the chat: the service ────────────────────────────────────────────────

def test_setting_asking_and_the_question_back(tmp_path):
    t, clock = svc(tmp_path)
    kw = dict(context="speaker:pe1", household="h")
    assert t.handle("set a pasta timer for 8 minutes", **kw).reply == "Pasta timer, 8 minutes, starting now."
    assert t.handle("set an eggs timer for 6 minutes", **kw).handled
    clock.t += 120
    assert t.handle("how long left on the pasta timer", **kw).reply == "6 minutes left on the pasta timer."
    assert t.handle("how long left?", **kw).reply == "Eggs: 4 minutes left. Pasta: 6 minutes left."
    q = t.handle("cancel the timer", **kw)
    assert q.ask and q.reply == "The eggs one or the pasta one?"
    done = t.handle("the pasta one", **kw)
    assert done.reply == "Pasta timer cancelled." and [x.label for x in t.store.live("h")] == ["eggs"]
    assert t.handle("add 2 minutes", **kw).reply == "Added 2 minutes: 6 minutes left on the eggs timer."
    assert t.handle("cancel the pasta timer", **kw).reply == "There's no pasta timer."
    assert t.handle("what time is it", **kw).handled is False


def test_both_neither_and_an_unrelated_answer(tmp_path):
    t, _ = svc(tmp_path)
    kw = dict(context="chat:household:!room", household="h")
    t.handle("set a timer for 5 minutes", **kw)
    t.handle("set a timer for 10 minutes", **kw)
    assert t.handle("pause the timer", **kw).ask
    assert "paused" in t.handle("both", **kw).reply and all(x.state == tm.PAUSED for x in t.store.live("h"))
    assert t.handle("cancel the timer", **kw).ask
    assert t.handle("neither", **kw).reply == "Okay, I left them." and len(t.store.live("h")) == 2
    assert t.handle("cancel the timer", **kw).ask
    assert t.handle("what's the weather", **kw).handled is False          # the question is dropped: the agent answers
    assert t.handle("the five minute one", **kw).handled is False


def test_without_timers_vague_words_go_to_the_agent(tmp_path):
    t, _ = svc(tmp_path)
    kw = dict(context="speaker:pe1", household="h")
    assert t.handle("how long left", **kw).handled is False              # a film, a journey: not ours
    assert t.handle("add 2 minutes", **kw).handled is False
    assert t.handle("how long is left on the timer", **kw).reply == "You have no timers running."
    assert t.handle("cancel the timer", **kw).reply == "There's no timer to cancel."


def test_stop_while_ringing_and_french(tmp_path):
    t, clock = svc(tmp_path)
    kw = dict(context="speaker:pe1", household="h")
    assert t.handle("mets un minuteur de 5 minutes pour les pâtes", **kw).reply == \
        "Minuteur « pâtes », 5 minutes, c'est parti."
    assert t.handle("stop", **kw).handled is False                       # nothing rings: "stop" is not ours
    clock.t += 300
    t.store.tick()
    assert t.handle("arrête", **kw).reply == "Minuteur arrêté." and t.store.ringing("h") == []


def test_an_alarm(tmp_path):
    t, _ = svc(tmp_path)
    out = t.handle("wake me at 7", context="speaker:pe1", household="h")
    assert out.reply == "Alarm set for 7 AM tomorrow."
    (a,) = t.store.live("h")
    assert a.kind == "alarm" and a.remaining(t.clock()) == 13 * 3600
    assert t.handle("cancel my alarm", context="speaker:pe1", household="h").reply == "Alarm cancelled."


def test_the_agents_tools(tmp_path):
    t, clock = svc(tmp_path)
    got = t.agent_op({"action": "set", "duration": "40 minutes", "label": "bread"}, "juno", "h", "sam")
    assert got["done"] and got["said"] == "Bread timer, 40 minutes, starting now."
    assert t.store.live("h")[0].who == "sam" and t.store.live("h")[0].agent == "juno"
    assert t.agent_op({"action": "set", "seconds": 0}, "juno", "h", "sam")["done"] is False
    t.agent_op({"action": "set", "seconds": 60}, "juno", "h", "sam")
    listed = t.agent_op({"action": "list"}, "juno", "h", "sam")
    assert [x["label"] for x in listed["timers"]] == ["", "bread"]
    assert t.agent_op({"action": "cancel"}, "juno", "h", "sam")["done"] is False          # two: which?
    assert t.agent_op({"action": "cancel", "label": "bread"}, "juno", "h", "sam")["done"]
    assert t.agent_op({"action": "set", "at": "07:30"}, "juno", "h", "sam")["said"] == "Alarm set for 7:30 AM tomorrow."
    assert t.agent_op({"action": "cancel", "all": True}, "juno", "h", "sam")["done"] and t.store.live("h") == []


def test_an_agent_with_no_household_and_no_person_sees_its_own_timers(tmp_path):
    # 17 Dec: the model tests' bench agent (no household, no person) was told "done" by set_timer, then
    # list_timers said "You have no timers": the timer was kept where no list looked, and could not be cancelled.
    t, _ = svc(tmp_path)
    got = t.agent_op({"action": "set", "duration": "4 minutes", "label": "soup"}, "bench", "", "")
    assert got["done"]
    listed = t.agent_op({"action": "list"}, "bench", "", "")["timers"]
    assert [x["id"] for x in listed] == [got["id"]]
    assert t.agent_op({"action": "list"}, "other", "", "")["timers"] == []           # never another agent's
    assert t.store.live("", "sam") == [] and t.store.live("h") == []                 # nor a person's or a household's
    assert t.agent_op({"action": "cancel", "label": "soup"}, "other", "", "")["done"] is False
    assert t.agent_op({"action": "cancel", "label": "soup"}, "bench", "", "")["done"]
    assert t.agent_op({"action": "list"}, "bench", "", "")["timers"] == []
    for _ in range(tm.MAX_TIMERS):
        assert t.agent_op({"action": "set", "seconds": 60}, "bench", "", "")["done"]
    assert t.agent_op({"action": "set", "seconds": 60}, "bench", "", "")["done"] is False   # its own cap counts


def test_set_timer_never_says_done_for_a_timer_its_list_cannot_see(tmp_path, monkeypatch):
    t, _ = svc(tmp_path)
    real = t.store.live
    monkeypatch.setattr(t.store, "live", lambda *a, **k: [])                         # kept where no list looks
    got = t.agent_op({"action": "set", "seconds": 120, "label": "tea"}, "juno", "h", "sam")
    assert got["done"] is False and "none is set" in got["tell"] and "id" not in got
    alarm = t.agent_op({"action": "set", "at": "07:30"}, "juno", "h", "sam")
    assert alarm["done"] is False
    monkeypatch.setattr(t.store, "live", real)
    assert t.store.live(None) == []                                                  # and it was cancelled, never left to ring


def test_notifications_while_ringing(tmp_path):
    t, clock = svc(tmp_path)
    t.handle("set a pasta timer for 1 minute", context="c", household="h", who="sam")
    assert t.notifications_for("h", "sam") == []
    clock.t += 60
    t.store.tick()
    (item,) = t.notifications_for("h", "alex")
    assert item["kind"] == "timer" and item["type"] == "needs" and item["title"] == "Pasta timer is ringing"
    assert t.notifications_for("elsewhere", "kim") == []
    from gateway import notify_prefs
    assert notify_prefs.item_group(item) == "timers" and notify_prefs.level({}, "timers") == "alert"


def test_no_household_is_not_one_shared_household(tmp_path):
    # 7 Dec review: "" is no household, so two people outside one see only their own timers
    t, _ = svc(tmp_path)
    pills = t.start(300, "pills", "", who="sam")
    assert [x["label"] for x in t.listing("", "alex")["timers"]] == []
    assert [x["label"] for x in t.listing("", "sam")["timers"]] == ["pills"]
    assert t.mine(pills.id, "", "alex") is None and t.mine(pills.id, "", "sam") is not None
    assert t.agent_op({"action": "cancel", "all": True}, "juno", "", "alex")["done"] is False
    assert t.agent_op({"action": "list"}, "juno", "", "")["timers"] == []
    assert t.store.live("", "sam") == [pills]
    for _ in range(tm.MAX_TIMERS - 1):
        t.start(60, "", "", who="sam")
    t.start(60, "", "", who="alex")                      # sam's timers do not count against alex
    with pytest.raises(ValueError):
        t.start(60, "", "", who="sam")


# ── the ringing ──────────────────────────────────────────────────────────────────────────────

def test_ringing_on_the_speaker_and_the_phone(tmp_path, monkeypatch):
    from gateway import push, speaker_voice
    t, clock = svc(tmp_path)
    said, pushed = [], []
    app = {"timers": t, "timers_announce": lambda entity, words, sound, env: said.append((entity, tts.unmark(words)[0], sound))}
    monkeypatch.setattr(api, "speaker_conf", lambda env: {"entity": "assist_satellite.kitchen",
                                                          "speakers": {"pe2": "assist_satellite.hall"}, "sound": ""})
    monkeypatch.setattr(speaker_voice, "said", lambda app, agent, words, env=None: words)

    async def send_to(app, username, group, message):
        pushed.append((username, group, message.get("title")))
        return 1
    monkeypatch.setattr(push, "send_to", send_to)
    t.handle("set a pasta timer for 1 minute", context="speaker:pe2", household="h", who="sam", where="pe2")
    clock.t += 60
    (ev,) = t.store.tick()
    asyncio.run(api.ring(app, ev.timer, ev.first))
    clock.t += tm.RING_EVERY_S
    (ev,) = t.store.tick()
    asyncio.run(api.ring(app, ev.timer, ev.first))
    assert said == [("assist_satellite.hall", "Your pasta timer is done.", "")] * 2     # where it was set, twice
    assert pushed == [("sam", "timers", "Pasta timer")]                                  # the phone once


def test_set_away_from_the_speaker_rings_there_only_while_their_phone_is_home(tmp_path, monkeypatch):
    from gateway import presence
    t, _ = svc(tmp_path)
    monkeypatch.setattr(presence, "trackers", lambda env=None: {"sam": "person.sam"})

    async def away(username, env=None):
        return False
    monkeypatch.setattr(presence, "at_home", away)
    app = {"timers": t}
    out = asyncio.run(api._rings_on_speaker(app, tm.Timer("a", "", 60, 0.0, who="sam")))
    assert out is False
    assert asyncio.run(api._rings_on_speaker(app, tm.Timer("b", "", 60, 0.0, who="kim"))) is True   # cannot tell
    assert asyncio.run(api._rings_on_speaker(app, tm.Timer("c", "", 60, 0.0, who="sam", where="pe1"))) is True


def test_stop_is_a_wake_word_only_while_one_rings(tmp_path, monkeypatch):
    from gateway import wake_host
    calls = []
    monkeypatch.setattr(wake_host, "write_names", lambda runtime, env=None, create=False: calls.append(list(wake_host._extra)))
    app = {"sandbox_backend": SimpleNamespace(runtime=object())}
    asyncio.run(api.wake_words(app, True))
    asyncio.run(api.wake_words(app, True))                  # no change: not written again
    asyncio.run(api.wake_words(app, False))
    assert [len(c) for c in calls] == [len(api.STOP_PHRASES), 0] and calls[0][0]["phrase"] == "Stop"
    assert "stop" in wake_host.stop_ids()


# ── the house speaker, end to end ────────────────────────────────────────────────────────────

@pytest.fixture
def speaker_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    return tmp_path


def _speak(tmp_path, links, timers, *texts):
    f, _ = fast(tmp_path)

    def make():
        a = web.Application()
        a["agent_links"] = links
        a["fast_home"] = f
        a["timers"] = timers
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
    return asyncio.run(run()), f


def test_at_the_speaker_without_the_agent(speaker_home, tmp_path):
    t, clock = svc(tmp_path)
    links = FakeLinks(down=True)                          # the agent need not even be running
    (one, two, ask, pick, left), f = _speak(tmp_path, links, t, "Set a pasta timer for 8 minutes.",
                                            "set a timer for 3 minutes", "cancel the timer", "the pasta one",
                                            "how long left?")
    said = [tts.unmark(x["speech"])[0] for x in (one, two, ask, pick, left)]
    assert said[0] == "Pasta timer, 8 minutes, starting now." and one["continue"] is False
    assert said[2] == "The 3-minute one or the pasta one?" and ask["continue"] is True       # listens for the answer
    assert said[3] == "Pasta timer cancelled." and pick["continue"] is False
    assert said[4] == "3 minutes left on the 3-minute timer."
    assert links._client.started == [] and t.store.live("household")[0].where == "pe1"
    assert [p["heard"] for p in f.posts["household"]][:1] == ["Set a pasta timer for 8 minutes."]


def test_at_the_speaker_stop_stops_a_ringing_timer_first(speaker_home, tmp_path):
    t, clock = svc(tmp_path)
    t.handle("set a timer for 1 minute", context="x", household="household")
    clock.t += 60
    t.store.tick()
    links = FakeLinks(down=True)
    links.runtime.load = lambda name: {**HOUSEHOLD, "speaker_name": "Home"}
    (out,), _ = _speak(tmp_path, links, t, "Hey Home, stop.")
    assert tts.unmark(out["speech"])[0] == "Timer stopped." and t.store.ringing(None) == []


def test_at_the_speaker_anything_else_still_goes_to_the_agent(speaker_home, tmp_path):
    t, _ = svc(tmp_path)
    links = FakeLinks()
    _speak(tmp_path, links, t, "what's the weather tomorrow")
    assert len(links._client.started) == 1


# ── HTTP: Home, Notifications, and the agents' door ─────────────────────────────────────────

def test_people_see_and_change_only_their_households_timers(tmp_path, monkeypatch):
    import gateway.dashboard_api as dash
    from gateway import fast_home_api
    t, clock = svc(tmp_path)
    other = t.store.add(60, "secret", household="elsewhere")
    who = {"u": {"id": "u1", "username": "sam", "display_name": "Sam", "role": "user"}}
    monkeypatch.setattr(dash, "_user", lambda r: who["u"])
    monkeypatch.setattr(fast_home_api, "person_household",
                        lambda rt, env, username: ("household" if username == "sam" else None, True))

    async def run():
        app = web.Application()
        app["timers"] = t
        app.router.add_get(api.PATH, api.handle_list)
        from gateway.auth.middleware import require_csrf
        app.router.add_post(api.PATH, require_csrf(api.handle_new))
        app.router.add_post(api.PATH + "/{id}/{op}", require_csrf(api.handle_op))
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            hd = {"X-CSRF-Token": "t"}
            made = await (await c.post(api.PATH, json={"seconds": 300, "label": "Tea"}, headers=hd)).json()
            tid = made["timers"][0]["id"]
            no_csrf = (await c.post(api.PATH, json={"seconds": 300})).status
            bad = (await c.post(api.PATH, json={"seconds": 0}, headers=hd)).status
            words = await (await c.post(api.PATH, json={"duration": "an hour and a half"}, headers=hd)).json()
            paused = await (await c.post(f"{api.PATH}/{tid}/pause", headers=hd, json={})).json()
            added = await (await c.post(f"{api.PATH}/{tid}/add", headers=hd, json={"seconds": 60})).json()
            theirs = (await c.post(f"{api.PATH}/{other.id}/cancel", headers=hd, json={})).status
            who["u"] = {"id": "", "username": "", "display_name": "", "role": "user"}
            nobody = (await c.get(api.PATH)).status
            return made, no_csrf, bad, words, paused, added, theirs, nobody
    made, no_csrf, bad, words, paused, added, theirs, nobody = asyncio.run(run())
    assert [x["label"] for x in made["timers"]] == ["tea"] and made["state"] == "ok"
    assert no_csrf == 403 and bad == 400 and theirs == 404 and nobody == 401
    assert sorted(x["duration"] for x in words["timers"]) == [300, 5400]
    tea = next(x for x in added["timers"] if x["label"] == "tea")
    assert next(x for x in paused["timers"] if x["label"] == "tea")["state"] == "paused" and tea["left"] == 360
    assert all(x["label"] != "secret" for x in words["timers"])


def test_the_agents_door_and_the_chat(tmp_path, monkeypatch):
    from gateway import fast_home_api
    t, _ = svc(tmp_path)
    f, _ = fast(tmp_path)
    monkeypatch.setattr(fast_home_api, "valid", lambda agent, tok, env=None: tok == "good")

    async def run():
        app = web.Application()
        app["fast_home"] = f
        app["timers"] = t
        fast_home_api.register(app)
        out = []
        async with TestClient(TestServer(app)) as c:
            for body, tok in (({"agent": "household", "op": "try", "text": "set a timer for 10 minutes", "chat_id": "!r"}, "good"),
                              ({"agent": "household", "op": "timer", "action": "list"}, "good"),
                              ({"agent": "household", "op": "timer", "action": "set", "duration": "5 minutes"}, "bad")):
                r = await c.post(fast_home_api.PATH, json=body, headers={"Authorization": f"Bearer {tok}"})
                out.append((r.status, await r.json()))
        return out
    (s1, chat), (s2, listed), (s3, _) = asyncio.run(run())
    assert s1 == 200 and chat["handled"] and chat["reply"] == "10 minutes, starting now." and "timer command" in chat["note"]
    assert s2 == 200 and len(listed["timers"]) == 1 and s3 == 403


def test_the_plugin_tools(monkeypatch, tmp_path):
    from tests.unit.test_fast_home import _plugin
    p = _plugin(monkeypatch, tmp_path)
    sent = []
    monkeypatch.setattr(p, "_post", lambda body, timeout=4.0, conf=None: sent.append(body) or {"done": True, "said": "ok"})
    assert json.loads(p.set_timer({"duration": "8 minutes", "label": "pasta", "evil": 1}))["done"]
    p.list_timers({})
    p.cancel_timer({"all": True})
    assert sent == [{"op": "timer", "action": "set", "duration": "8 minutes", "label": "pasta"},
                    {"op": "timer", "action": "list"}, {"op": "timer", "action": "cancel", "all": True}]


def test_the_widget_kind_needs_no_setup():
    from gateway import widgets
    k = widgets.KINDS["timers"]
    assert k.who == "home" and widgets.needs_no_setup(k) and k.extra.get("per_user")


def test_woken_by_the_stop_wake_word_with_nothing_heard(speaker_home, tmp_path, monkeypatch):
    from gateway import wake_host
    from gateway.stt import NOTHING_HEARD
    t, clock = svc(tmp_path)
    t.handle("set a timer for 1 minute", context="x", household="household")
    clock.t += 60
    t.store.tick()
    monkeypatch.setattr(wake_host, "agent_for", lambda conversation_id="", env=None, now=None: "household")
    monkeypatch.setattr(wake_host, "last_detection", lambda since: {"id": "stop", "agent": "household", "how": "spotter"})
    (out,), _ = _speak(tmp_path, FakeLinks(down=True), t, NOTHING_HEARD)
    assert tts.unmark(out["speech"])[0] == "Timer stopped." and out["continue"] is False and t.store.ringing(None) == []


def test_ordinary_words_are_not_looked_up(tmp_path):
    t, _ = svc(tmp_path)
    assert not t.worth_a_look("what's the weather", "speaker:pe1")
    assert t.worth_a_look("set a timer for 2 minutes", "speaker:pe1")


# ── Stop, 3 Dec: "Stop" while it rang was not heard, and "Hey Home, …" went to the model ──────

@pytest.mark.parametrize("text", ["stop", "Stop, stop.", "cancel", "cancel it", "Cancel the timer.", "silence the timer",
                                  "turn the timer off", "that's enough", "OK, Home, stop.", "Home stop", "stop the timers",
                                  "arrête", "annule le minuteur", "Okay, thank you."])
def test_while_it_rings_these_stop_it(text):
    assert tm.stops_ringing(text, ["Hey Home", "Home"])


@pytest.mark.parametrize("text", ["stop the music", "turn off the lights", "cancel my meeting", "what's the time",
                                  "the timer is done", "set a timer for 5 minutes", "home"])
def test_while_it_rings_these_do_not(text):
    assert not tm.stops_ringing(text, ["Hey Home", "Home"])


@pytest.mark.parametrize("said", ["Hey Home, stop stop.", "Okay Home, cancel it.", "Hey Home, cancel the timer.",
                                  "Hey Home, turn the timer off."])
def test_at_the_speaker_stop_in_other_words_never_reaches_the_model(speaker_home, tmp_path, said):
    t, clock = svc(tmp_path)
    t.handle("set a timer for 1 minute", context="x", household="household")
    clock.t += 60
    t.store.tick()
    links = FakeLinks()
    links.runtime.load = lambda name: {**HOUSEHOLD, "speaker_name": "Home"}
    (out,), _ = _speak(tmp_path, links, t, said)
    assert tts.unmark(out["speech"])[0] == "Timer stopped." and t.store.ringing(None) == []
    assert links._client.started == [] and list(t.ended_by.values()) == ["words"]


def test_cancel_the_timer_while_nothing_rings_is_still_done_without_the_model(speaker_home, tmp_path):
    t, _ = svc(tmp_path)
    t.handle("set a timer for 5 minutes", context="x", household="household")
    links = FakeLinks()
    links.runtime.load = lambda name: {**HOUSEHOLD, "speaker_name": "Home"}
    (out,), _ = _speak(tmp_path, links, t, "Hey Home, cancel the timer.")
    assert tts.unmark(out["speech"])[0] == "Timer cancelled." and links._client.started == []
    assert t.store.live("household") == []


def test_the_stop_word_stops_it_at_once_then_the_speaker_says_so(speaker_home, tmp_path, monkeypatch, caplog):
    """The ringing loop looks for "Stop" in the wake word service's heard.json while one rings and stops it at once;
    the speaker's run then ends with nothing heard, and still says "Timer stopped."."""
    import logging
    from gateway import wake, wake_host
    from gateway.stt import NOTHING_HEARD
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    wake_host.forget()
    t, clock = svc(tmp_path)
    t.handle("set a secret pasta timer for 1 minute", context="x", household="household")
    clock.t += 60
    t.store.tick()
    folder = wake_host.state_dir()
    folder.mkdir(parents=True)
    app = {"timers": t}

    async def run():
        task = asyncio.ensure_future(api._loop(app))
        await asyncio.sleep(0.3)                             # it sees the ringing
        assert t.store.ringing(None)
        wake.note_heard(str(folder / wake_host.HEARD_FILE), {"agent": "household", "id": "stop", "phrase": "Stop"})
        await asyncio.sleep(1.2)                             # within a poll or two
        task.cancel()
    asyncio.run(run())
    assert t.store.ringing(None) == [] and t.ended_by == {} and t.stop_counts == {"stop word": 1}
    assert "ringing ended by stop word after 1 ring (stop word: 1 hit, 0 stopped another way)" in caplog.text
    assert "pasta" not in caplog.text and "secret" not in caplog.text
    (out,), _ = _speak(tmp_path, FakeLinks(down=True), t, NOTHING_HEARD)
    assert tts.unmark(out["speech"])[0] == "Timer stopped." and out["continue"] is False
    wake_host.forget()


def test_woken_by_stop_then_more_words_still_only_stops(speaker_home, tmp_path, monkeypatch):
    from gateway import wake_host
    t, clock = svc(tmp_path)
    t.handle("set a timer for 1 minute", context="x", household="household")
    clock.t += 60
    t.store.tick()
    monkeypatch.setattr(wake_host, "agent_for", lambda conversation_id="", env=None, now=None: "household")
    monkeypatch.setattr(wake_host, "woken_since", lambda since: True)
    monkeypatch.setattr(wake_host, "last_detection", lambda since: {"id": "stop", "agent": "household", "how": "spotter"})
    links = FakeLinks()
    (out,), _ = _speak(tmp_path, links, t, "thanks a lot, that smells lovely")
    assert tts.unmark(out["speech"])[0] == "Timer stopped." and links._client.started == []


def test_how_each_ringing_ended_is_counted(tmp_path, caplog):
    import logging
    caplog.set_level(logging.INFO)
    t, clock = svc(tmp_path)
    for how in ("app", "agent", "rang out"):
        x = t.store.add(60, "", household="h")
        clock.t += 60
        t.store.tick()
        if how == "app":
            t.change(x.id, "stop")
        elif how == "agent":
            t.agent_op({"action": "cancel", "id": x.id}, "household", "h", "")
        else:
            clock.t += tm.RING_FOR_S
            t.store.tick()
        assert api.note_ended(t, t.store.get(x.id)) == how
    assert t.stop_counts == {"app": 1, "agent": 1, "rang out": 1}
    assert "(stop word: 0 hits, 2 stopped another way)" in caplog.text


def test_a_tap_on_a_ringing_timers_phone_alert_stops_it(tmp_path, monkeypatch):
    """The service worker has no CSRF token: the alert's own word stands in for it, for that ring, for its person."""
    import gateway.dashboard_api as dash
    from gateway import fast_home_api
    t, clock = svc(tmp_path)
    mine = t.store.add(60, "tea", household="household", who="sam")
    other = t.store.add(60, "secret", household="elsewhere", who="kim")
    clock.t += 61
    t.store.tick()
    assert {x.id for x in t.store.ringing()} == {mine.id, other.id}
    who = {"u": {"id": "u1", "username": "sam", "display_name": "Sam", "role": "user"}}
    monkeypatch.setattr(dash, "_user", lambda r: who["u"])
    monkeypatch.setattr(fast_home_api, "person_household",
                        lambda rt, env, username: ("household" if username == "sam" else None, True))
    word, theirs = t.alert_word(mine.id), t.alert_word(other.id)

    async def run():
        app = web.Application()
        app["timers"] = t
        app.router.add_post(api.PATH + "/{id}/stop-from-alert", api.handle_alert_stop)
        async with TestClient(TestServer(app)) as c:
            post = lambda tid, w: c.post(f"{api.PATH}/{tid}/stop-from-alert", json={"word": w})
            out = [(await post(mine.id, "guess")).status, (await post(mine.id, "")).status,
                   (await post(mine.id, theirs)).status,              # another ring's word
                   (await post(other.id, theirs)).status]             # the right word, not this person's timer
            still = {x.id for x in t.store.ringing()}
            t.store.extend(mine.id, 60)                               # given more time: it runs again, the alert is stale
            late = (await post(mine.id, word)).status
            running = t.store.get(mine.id).state
            clock.t += 61
            t.store.tick()
            word2 = t.alert_word(mine.id)
            r = await post(mine.id, word2)                            # no CSRF header, no cookie for it: the word is enough
            out += [r.status, (await r.json())["stopped"], (await post(mine.id, word2)).status]       # once
            who["u"] = {"id": "", "username": "", "display_name": "", "role": "user"}
            out.append((await post(other.id, theirs)).status)
            return out, still, late, running
    out, still, late, running = asyncio.run(run())
    assert out == [403, 403, 403, 404, 200, True, 403, 401] and still == {mine.id, other.id}
    assert late == 409 and running == "running"                     # a stale alert never cancels a running timer
    assert {x.id for x in t.store.ringing()} == {other.id}
