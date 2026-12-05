"""The house speaker's button, set for each household (3 Dec): gateway/speaker_button.py, and how a hold reaches
the agent chosen (gateway/wake_host.py press, gateway/voice_converse.py)."""
from __future__ import annotations

import asyncio
import json
import stat
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import speaker_button as sb
from gateway import timers as tm
from gateway import tts
from gateway import voice_converse as vc
from gateway import wake_host
from tests.unit.test_fast_home import HOUSEHOLD, FakeLinks, fast
from tests.unit.test_timers import svc

FINN = {"name": "greg", "display_name": "Finn", "owners": ["sam"], "speaker_name": "Finn", "speaker_voice": "x"}
QUIET = {"name": "notes", "display_name": "Notes", "owners": ["sam"]}                 # no voice: not on the speaker
AWAY = {"name": "household-rivers", "role": "household", "household_id": "rivers", "speaker_voice": "y"}
AGENTS = {"household": {**HOUSEHOLD, "display_name": "Home", "speaker_name": "Home"}, "greg": FINN, "notes": QUIET,
          "household-rivers": AWAY}


class Runtime:
    def __init__(self, env, agents=AGENTS):
        self.env, self.agents = env, agents
        self.runner = SimpleNamespace(http=None)

    def defined(self):
        return list(self.agents)

    def load(self, name):
        return dict(self.agents[name])


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    vc._chains.clear()
    wake_host.forget()
    yield tmp_path
    wake_host.forget()
    vc._chains.clear()


# ── the choices ──────────────────────────────────────────────────────────────────────────────

def test_the_choices_and_the_defaults(tmp_path):
    env = {"HOME": str(tmp_path)}
    phrases = [{"key": "darkness lounge", "phrase": "darkness in the lounge", "source": "learned", "does": "lounge off"},
               {"key": "x", "phrase": "x", "source": "blocked", "does": "goes to the agent"}]
    opts = sb.options(AGENTS, "household", env, phrases, lambda: ["sam"])
    assert [o["value"] for o in opts["hold"]] == ["household", "greg", "nothing"]          # Home first; not Notes, not Rivers
    assert opts["hold"][0]["label"] == "Talk to Home" and opts["hold"][1]["label"] == "Talk to Finn"
    assert [o["value"] for o in opts["double"]] == ["nothing", "stop_timers", "quick:darkness lounge"]
    assert sb.chosen({}, opts) == {"hold": "household", "double": "nothing"}
    assert sb.chosen({"hold": "greg", "double": "stop_timers"}, opts) == {"hold": "greg", "double": "stop_timers"}
    assert sb.chosen({"hold": "gone-agent", "double": "quick:forgotten"}, opts) == {"hold": "household", "double": "nothing"}


def test_hold_leaves_out_an_agent_not_allowed_to_answer_at_the_speaker(tmp_path):
    """Settings › Permissions, "Answers at the speaker" at No access: a hold would only be refused, so it is not
    offered; the page is told why it is missing (its display name)."""
    from gateway import permission_table as pt
    env = {"HOME": str(tmp_path)}
    pt.save(env, "household", {"agents": {"greg": {"speaker.answers": "none"}}, "log": []})
    opts = sb.options(AGENTS, "household", env, [], lambda: ["sam"])
    assert [o["value"] for o in opts["hold"]] == ["household", "nothing"]
    assert sb.turned_off(AGENTS, "household", env, lambda: ["sam"]) == ["Finn"]
    assert sb.chosen({"hold": "greg"}, opts)["hold"] == "household"          # a saved choice since turned off: the default


def test_saved_privately_and_read_back(tmp_path):
    env = {"HOME": str(tmp_path)}
    assert sb.load(env, "household") == {}
    sb.save(env, "household", {"hold": "greg", "double": "nothing", "other": "x"})
    path = sb.folder(env) / "household.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and json.loads(path.read_text()) == {"hold": "greg", "double": "nothing"}
    assert sb.load(env, "household") == {"hold": "greg", "double": "nothing"} and sb.load(env, "../etc") == {}
    with pytest.raises(ValueError):
        sb.save(env, "../x", {})


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────

def _app(tmp_path, timers=None, f=None, links=None):
    f = f or fast(tmp_path, definitions=AGENTS)[0]
    rt = Runtime({"HOME": str(tmp_path)})
    links = links or FakeLinks()
    links.runtime = rt
    a = web.Application()
    a["agent_links"] = links
    a["fast_home"] = f
    a["timers"] = timers or svc(tmp_path)[0]
    vc.register(a)
    sb.register(a)
    return a


def test_the_page_everyone_sees_and_only_an_admin_changes(tmp_path, monkeypatch):
    import gateway.dashboard_api as dash
    who = {"u": {"id": "u1", "username": "sam", "display_name": "Sam", "role": "admin"}}
    monkeypatch.setattr(dash, "_user", lambda r: who["u"])

    async def run():
        async with TestClient(TestServer(_app(tmp_path))) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})
            h = {"X-CSRF-Token": "t"}
            first = await (await c.get(sb.PATH)).json()
            put = await (await c.put(sb.PATH, json={"hold": "greg", "double": "stop_timers"}, headers=h)).json()
            bad = await c.put(sb.PATH, json={"hold": "household-rivers"}, headers=h)       # another household's agent
            no_csrf = await c.put(sb.PATH, json={"hold": "nothing"})
            who["u"] = {"id": "u2", "username": "alex", "display_name": "Alex", "role": "user"}
            seen = await (await c.get(sb.PATH)).json()
            refused = await c.put(sb.PATH, json={"hold": "nothing"}, headers=h)
            who["u"] = {"id": "u3", "username": "stranger", "display_name": "S", "role": "user"}
            outsider = await c.get(sb.PATH)
            return first, put, bad.status, no_csrf.status, seen, refused.status, outsider.status
    first, put, bad, no_csrf, seen, refused, outsider = asyncio.run(run())
    assert first["hold"] == "household" and first["double"] == "nothing" and first["can_change"] is True
    assert first["press"] == sb.PRESS_TEXT and [o["value"] for o in first["options"]["hold"]] == ["household", "greg", "nothing"]
    assert put["hold"] == "greg" and put["double"] == "stop_timers"
    assert bad == 400 and no_csrf == 403
    assert seen["hold"] == "greg" and seen["can_change"] is False and refused == 403
    assert outsider == 403


def _press(tmp_path, app, *steps):
    async def run():
        out = []
        async with TestClient(TestServer(app)) as c:
            auth = {"Authorization": f"Bearer {vc.token()}"}
            for kind, value in steps:
                if kind == "button":
                    r = await c.post(sb.EVENT_PATH, json={"event": value, "device_id": "pe1"}, headers=auth)
                else:
                    r = await c.post(vc.PATH, json={"text": value, "device_id": "pe1"}, headers=auth)
                out.append((r.status, await r.json()))
        return out
    return asyncio.run(run())


def test_the_speaker_needs_its_token(tmp_path):
    async def run():
        async with TestClient(TestServer(_app(tmp_path))) as c:
            none = await c.post(sb.EVENT_PATH, json={"event": "long_press"})
            wrong = await c.post(sb.EVENT_PATH, json={"event": "long_press"}, headers={"Authorization": "Bearer no"})
            odd = await c.post(sb.EVENT_PATH, json={"event": "explode"}, headers={"Authorization": f"Bearer {vc.token()}"})
            return none.status, wrong.status, odd.status
    assert asyncio.run(run()) == (401, 401, 400)


def test_hold_talks_to_home_without_its_name(tmp_path, monkeypatch):
    monkeypatch.setattr(wake_host, "in_use", lambda env=None: True)       # where names wake it, speech alone is ignored
    links = FakeLinks()
    app = _app(tmp_path, links=links)
    (s1, held), (s2, answered) = _press(tmp_path, app, ("button", "long_press"), ("say", "what's on today"))
    assert s1 == 200 and held["action"] == "listen" and held["agent"] == "household"
    assert tts.unmark(held["say"])[0] == "Yes?"
    assert answered["agent"] == "household" and len(links._client.started) == 1            # it went to the agent
    # Without the hold the same words are speech the mic caught: not answered.
    vc._chains.clear()
    links2 = FakeLinks()
    ((_, ignored),) = _press(tmp_path, _app(tmp_path, links=links2), ("say", "what's on today"))
    assert ignored["speech"] == "" and links2._client.started == []


def test_hold_to_another_agent_or_to_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(wake_host, "in_use", lambda env=None: True)
    env = {"HOME": str(tmp_path)}
    sb.save(env, "household", {"hold": "greg"})
    links = FakeLinks()
    (_, held), (_, answered) = _press(tmp_path, _app(tmp_path, links=links), ("button", "long_press"), ("say", "hello"))
    assert held["agent"] == "greg" and answered["agent"] == "greg"
    sb.save(env, "household", {"hold": "nothing"})
    vc._chains.clear()
    links = FakeLinks()
    (_, held), (_, answered) = _press(tmp_path, _app(tmp_path, links=links), ("button", "long_press"), ("say", "hello"))
    assert held == {"action": "none"} and answered["speech"] == "" and links._client.started == []


def test_a_hold_is_used_once_and_not_for_long(tmp_path):
    wake_host.press("greg", now=1000.0)
    assert wake_host.agent_for("c1", now=1000.0 + wake_host.PRESS_S + 1) is None             # too late
    wake_host.press("greg", now=2000.0)
    assert wake_host.agent_for("c2", now=2001.0) == "greg"
    assert wake_host.last_detection(2000.5)["how"] == "button" and wake_host.last_detection(2000.5)["id"] == ""
    assert wake_host.agent_for("c3", now=2002.0) is None                                     # used
    assert wake_host.agent_for("c2", now=2003.0) == "greg"                                   # its follow-ups stay with it


def test_double_press_stops_all_timers(tmp_path):
    t, clock = svc(tmp_path)
    t.handle("set a timer for 1 minute", context="x", household="household")
    t.handle("set an eggs timer for 9 minutes", context="x", household="household")
    clock.t += 60
    t.store.tick()
    sb.save({"HOME": str(tmp_path)}, "household", {"double": "stop_timers"})
    ((_, out),) = _press(tmp_path, _app(tmp_path, timers=t), ("button", "double_press"))
    assert out["action"] == "say" and tts.unmark(out["say"])[0] == "All 2 timers stopped."
    assert t.store.live("household") == []
    ((_, again),) = _press(tmp_path, _app(tmp_path, timers=t), ("button", "double_press"))
    assert tts.unmark(again["say"])[0] == "There are no timers."


def test_double_press_runs_a_quick_command(tmp_path):
    f, house = fast(tmp_path, definitions=AGENTS)
    assert f.learn("household", "darkness in the lounge", {"targets": ["Lounge"], "on": False})
    key = f.library("household").listing()[0]["key"]
    sb.save({"HOME": str(tmp_path)}, "household", {"double": sb.QUICK + key})
    ((_, out),) = _press(tmp_path, _app(tmp_path, f=f), ("button", "double_press"))
    assert out["action"] == "say" and "lounge" in tts.unmark(out["say"])[0].lower()
    assert house.ha.http.state("light.lounge_floor")[0] == "off" or any("turn_off" in c[0] for c in house.ha.http.calls)
    f.library("household").forget(key)                     # forgotten since: back to the default, nothing
    ((_, gone),) = _press(tmp_path, _app(tmp_path, f=f), ("button", "double_press"))
    assert gone == {"action": "none"}


def test_a_press_or_the_speakers_stop_word_stops_a_ringing_timer(tmp_path, caplog):
    import logging
    caplog.set_level(logging.INFO)
    t, clock = svc(tmp_path)
    t.handle("set a secret pasta timer for 1 minute", context="x", household="household")
    clock.t += 60
    t.store.tick()
    ((_, out),) = _press(tmp_path, _app(tmp_path, timers=t), ("button", "stop_word"))
    assert out == {"action": "none"} and t.store.ringing(None) == []
    stopped = [x for x in t.store.timers.values()][0]
    assert t.ended_by[stopped.id] == "speaker stop word"
    t.handle("set a timer for 1 minute", context="x", household="household")
    clock.t += 60
    t.store.tick()
    ((_, out),) = _press(tmp_path, _app(tmp_path, timers=t), ("button", "press"))
    assert out == {"action": "none"} and t.store.ringing(None) == []
    ((_, triple),) = _press(tmp_path, _app(tmp_path, timers=t), ("button", "triple_press"))
    assert triple == {"action": "none"}
    assert "secret" not in caplog.text and "pasta" not in caplog.text                       # never the words
