"""Settings › Permissions, stage 2, Speaker (4 Dec): the cells and their ceilings, the wake words written from the
household's table, the turn at the speaker and speaking up (both asked each time), what may be said aloud, and the PUT
with Undo. Every name is a placeholder."""
import asyncio
import json
import time
import types
from datetime import datetime

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api as d
from gateway import permission_table as pt, permissions as p
from gateway import presence, speaker_say as ss, speaker_voice as sv, voice_converse as vc, wake_host
from tests.unit.test_voice_converse import FakeClient, FakeLinks, _post, ev

ALEX = {"name": "alex", "display_name": "Alex's agent", "owners": ["alex"], "speaker_name": "Juno",
        "speaker_voice": "en_GB-alan-medium", "model": {"provider": "lmstudio", "default": "m"}}
ROBIN = {"name": "robin", "display_name": "Robin's agent", "owners": ["robin"], "speaker_name": "Pip", "speaker_say": False,
         "model": {"provider": "lmstudio", "default": "m"}}
SAM = {"name": "sam", "display_name": "Sam's agent", "owners": ["sam"], "model": {"provider": "lmstudio", "default": "m"}}
HOUSEHOLD = {"name": "household", "display_name": "Household agent", "role": "household", "owners": ["alex", "robin", "sam"],
             "speaker_name": "Home", "speaker_voice": "en_GB-northern_english_male-medium",
             "model": {"provider": "lmstudio", "default": "m"}}
AGENTS = {"alex": ALEX, "robin": ROBIN, "sam": SAM, "household": HOUSEHOLD}
PERMISSIONS = "Settings › Permissions"
SPEAKER = ("speaker.answers", "speaker.guests", "speaker.private", "speaker.say")
DAY = datetime(2026, 12, 4, 18, 30)


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config"), "LOGOS_HOME": str(tmp_path / "logos"),
         "XDG_STATE_HOME": str(tmp_path / "state")}
    for k, v in e.items():                      # the speaker's turn and the wake words read the process's own
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("LOGOS_VOICE_AGENT", raising=False)
    wake_host.forget()
    vc._chains.clear()
    yield e
    wake_host.forget()
    vc._chains.clear()


def cells(out):
    return {ab["id"]: ab["cells"] for a in out["areas"] for ab in a["abilities"]}


def grid(env):
    return cells(p.derive(AGENTS, sorted(AGENTS), env, levels=pt.overrides(env)))


def lower(env, agent, **levels):
    """Write the household's table: ``answers=…``, ``say=…``, ``private=…`` for one agent."""
    data = pt.load(env, "household")
    for cell, level in levels.items():
        pt.put(data, agent, f"speaker.{cell}", level, "tell", "robin")
    pt.save(env, "household", data)


def runtime(env):
    return types.SimpleNamespace(defined=lambda: list(AGENTS), load=lambda n: AGENTS[n], env=env)


# ── the cells and their ceilings ───────────────────────────────────────────────────────────────────────────────────

def test_the_speaker_cells_are_on_or_off_up_to_the_definition(env):
    g = grid(env)
    ed = lambda ab, a: g[ab][a].get("edit") or {}
    for cell in ("speaker.answers", "speaker.private", "speaker.say"):
        assert ed(cell, "alex")["options"] == ["none", "tell"] and ed(cell, "alex")["default"] == "tell"
        assert ed(cell, "household")["options"] == ["none", "tell"]
        assert "nothing restarts" in ed(cell, "alex")["applies"]
        assert "options" not in ed(cell, "sam") and ed(cell, "sam")["reason"]          # not on the speaker: nothing to lower
    # An agent that answers there but may not speak up (`speaker_say: false`): only the answering to lower.
    assert ed("speaker.answers", "robin")["options"] == ["none", "tell"] and "options" not in ed("speaker.say", "robin")
    # Speaks to guests: not editable. The household agent's says why; a person's agent's is fixed.
    assert "options" not in ed("speaker.guests", "household") and "voice print" in ed("speaker.guests", "household")["reason"]
    assert ed("speaker.guests", "alex") == {} and g["speaker.guests"]["alex"]["locked"]
    area = next(a for a in p.derive(AGENTS, sorted(AGENTS), env)["areas"] if a["id"] == "speaker")
    assert area["editable"]


def test_a_cell_turned_off_says_so_and_how_it_is_held(env):
    lower(env, "alex", answers="none")
    g = grid(env)
    answers = g["speaker.answers"]["alex"]
    assert answers["level"] == "none" and answers["strength"] == "checked" and answers["note"] == "turned off here"
    assert PERMISSIONS in answers["allows"] and "Timers" in answers["allows"]
    assert answers["edit"]["changed"] and answers["edit"]["default"] == "tell"
    assert g["speaker.guests"]["alex"]["level"] == "none" and PERMISSIONS in g["speaker.guests"]["alex"]["allows"]
    # It may still speak up by itself, so what is private aloud still matters; nobody else's cells move.
    assert g["speaker.say"]["alex"]["level"] == "tell" and g["speaker.private"]["alex"]["level"] == "tell"
    assert [g[c]["household"]["level"] for c in SPEAKER] == ["tell", "tell", "tell", "tell"]
    lower(env, "alex", say="none")
    g = grid(env)
    assert g["speaker.say"]["alex"]["level"] == "none" and "still ring" in g["speaker.say"]["alex"]["allows"]
    assert g["speaker.private"]["alex"]["level"] == "tell"                              # its own cell is as it was
    assert g["speaker.private"]["alex"]["edit"]["options"] == ["none", "tell"]
    lower(env, "alex", answers="tell", say="tell", private="none")
    g = grid(env)
    private = g["speaker.private"]["alex"]
    assert private["level"] == "none" and "even when its person is recognised" in private["allows"]
    assert private["strength"] == "checked" and any(x["strength"] == "told" for x in private["gaps"])
    assert pt.load(env, "household")["agents"] == {"alex": {"speaker.private": "none"}}


# ── the table, as the speaker asks it ──────────────────────────────────────────────────────────────────────────────

def test_the_table_gives_only_what_is_turned_off(env):
    assert pt.speaker_levels(env) == {} and not pt.speaker_off(env, "alex", "answers")
    lower(env, "alex", answers="none", private="none")
    lower(env, "household", say="none")
    assert pt.speaker_levels(env) == {"alex": {"answers": "none", "private": "none"}, "household": {"say": "none"}}
    assert pt.speaker_off(env, "alex", "answers") and pt.speaker_off(env, "alex", "private") and not pt.speaker_off(env, "alex", "say")
    assert pt.speaker_off(env, "household", "say") and not pt.speaker_off(env, "robin", "answers")
    # A table that cannot be read turns nothing off, and never raises.
    assert pt.speaker_off({"HOME": "/nonexistent/\0"}, "alex", "answers") is False


# ── the wake words ─────────────────────────────────────────────────────────────────────────────────────────────────

def names(env):
    return json.loads((wake_host.state_dir(env) / wake_host.NAMES_FILE).read_text())["phrases"]


def test_an_agent_turned_off_is_not_among_the_wake_words_and_comes_back(env):
    rt = runtime(env)
    wake_host.write_names(rt, env, create=True)
    before = (wake_host.state_dir(env) / wake_host.NAMES_FILE).read_text()
    assert {r["agent"] for r in names(env)} == {"alex", "robin", "household"}
    lower(env, "alex", answers="none")
    assert p.apply_speaker(rt) == "applied"
    assert {r["agent"] for r in names(env)} == {"robin", "household"}
    assert not any("juno" in r["phrase"].lower() for r in names(env))
    lower(env, "alex", answers="tell", say="none", private="none")        # the other cells leave the wake words alone
    p.apply_speaker(rt)
    assert (wake_host.state_dir(env) / wake_host.NAMES_FILE).read_text() == before


def test_with_no_table_the_wake_words_are_byte_for_byte_what_they_were(env, monkeypatch):
    rt = runtime(env)
    wake_host.write_names(rt, env, create=True)
    with_table_code = (wake_host.state_dir(env) / wake_host.NAMES_FILE).read_text()
    monkeypatch.setattr(wake_host, "answering", lambda definitions, env=None: dict(definitions))   # as before stage 2
    (wake_host.state_dir(env) / wake_host.NAMES_FILE).unlink()
    wake_host.write_names(rt, env, create=True)
    assert (wake_host.state_dir(env) / wake_host.NAMES_FILE).read_text() == with_table_code
    # An empty table, and one with other areas' cells only, change nothing either.
    monkeypatch.undo()
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    data = pt.load(env, "household")
    pt.put(data, "alex", "lights.lights", "read", "tell", "robin")
    pt.save(env, "household", data)
    wake_host.write_names(rt, env)
    assert (wake_host.state_dir(env) / wake_host.NAMES_FILE).read_text() == with_table_code


def test_where_the_wake_words_are_not_set_up_the_change_still_holds(env):
    rt = runtime(env)                                    # no wake folder: the turn itself is what refuses
    lower(env, "alex", answers="none")
    assert "checked at each turn" in p.apply_speaker(rt)
    assert not wake_host.state_dir(env).exists()


# ── the turn at the speaker ────────────────────────────────────────────────────────────────────────────────────────

def speaker_app(links):
    def make():
        a = web.Application()
        a["agent_links"] = links
        vc.register(a)
        return a
    return make


def heard(env, agent, phrase):
    folder = wake_host.state_dir(env)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / wake_host.HEARD_FILE).write_text(json.dumps({"heard": [{"agent": agent, "phrase": phrase, "at": time.time()}]}))


def test_an_agent_turned_off_answers_nothing_at_the_speaker(env):
    links = FakeLinks(FakeClient([ev("run_completed", "Ten past four.")]))
    links.runtime.load = lambda name: AGENTS[name]
    auth = {"Authorization": f"Bearer {vc.token()}"}
    lower(env, "household", answers="none")
    # Nobody named (the speaker's own wake word): it would be the household agent's. Refused, in a fixed line.
    status, out = _post(speaker_app(links), auth, {"text": "what is on tonight", "device_id": "pe1", "conversation_id": "c1"})
    assert status == 200 and out["agent"] == "household" and out["continue"] is False
    assert "permission to answer at the speaker" in out["speech"] and "Permissions" in out["speech"]
    assert links.asked == [] and links._client.started == []                       # nothing reached the agent
    # In French to someone who spoke French.
    status, out = _post(speaker_app(links), auth, {"text": "qu'est-ce qu'il y a ce soir à la maison", "device_id": "pe2",
                                                   "conversation_id": "c2"})
    assert "permission de répondre" in out["speech"] and links.asked == []
    # Another agent, called by its name, answers as ever.
    heard(env, "alex", "Hey Juno")
    status, out = _post(speaker_app(links), auth, {"text": "what is on tonight", "device_id": "pe1", "conversation_id": "c3"})
    assert out["agent"] == "alex" and links.asked == ["alex"] and "Ten past four" in out["speech"]
    # The speaker's button held to talk to it: the same fixed line, nothing asked of it.
    vc._chains.clear()
    wake_host.press("household")
    status, out = _post(speaker_app(links), auth, {"text": "what is on tonight", "device_id": "pe1", "conversation_id": "c4"})
    assert out["agent"] == "household" and "permission to answer at the speaker" in out["speech"] and links.asked == ["alex"]
    # Turned back on: the household agent answers again, at the next turn (nothing restarted).
    lower(env, "household", answers="tell")
    vc._chains.clear()
    wake_host.press("household")
    status, out = _post(speaker_app(links), auth, {"text": "what is on tonight", "device_id": "pe1", "conversation_id": "c5"})
    assert out["agent"] == "household" and links.asked == ["alex", "household"] and "Ten past four" in out["speech"]


def test_the_time_is_logos_own_and_still_answered(env):
    links = FakeLinks(FakeClient([ev("run_completed", "x")]))
    links.runtime.load = lambda name: AGENTS[name]
    auth = {"Authorization": f"Bearer {vc.token()}"}
    lower(env, "household", answers="none")
    status, out = _post(speaker_app(links), auth, {"text": "what time is it", "device_id": "pe1", "conversation_id": "c1"})
    assert status == 200 and out["speech"] and "turned off" not in out["speech"] and links.asked == []


def test_private_things_turned_off_are_never_said_aloud_even_at_home(env, monkeypatch):
    async def at_home(username, env=None, clock=None):
        return True
    monkeypatch.setattr(presence, "at_home", at_home)
    auth = {"Authorization": f"Bearer {vc.token()}"}

    def turn(conversation):
        links = FakeLinks(FakeClient([ev("run_completed", "Done.")]))
        links.runtime.load = lambda name: AGENTS[name]
        status, out = _post(speaker_app(links), auth, {"text": "what is on tonight", "device_id": "pe1",
                                                       "conversation_id": conversation})
        assert status == 200 and links._client.started
        return links._client.started[0][1]["instructions"]
    assert presence.RULE not in turn("c1")              # at home: private details may be said
    lower(env, "household", private="none")
    vc._chains.clear()
    seen = []
    real = vc.speaker_privacy.Watch
    monkeypatch.setattr(vc.speaker_privacy, "Watch", lambda definition, ok: seen.append(ok) or real(definition, ok))
    assert presence.RULE in turn("c2")                  # turned off: told not to...
    assert seen == [False]                              # ...and the tools it uses are watched, so a private answer is held


# ── speaking up ────────────────────────────────────────────────────────────────────────────────────────────────────

class Announce:
    def __init__(self):
        self.said = []

    def __call__(self, entity, message, chime, env=None):
        self.said.append(message)


@pytest.fixture
def say(env, tmp_path, monkeypatch):
    (tmp_path / "config/logos").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config/logos/speaker").write_text(
        "TTS_BIND=192.0.2.20\nANNOUNCE_ENTITY=assist_satellite.test_speaker_assist_satellite\n")
    monkeypatch.setattr(sv, "_choices", lambda: {})
    monkeypatch.setattr(sv, "_definition", lambda app, agent: AGENTS.get(agent, {}))
    sv._cache.clear(), sv._said.clear()
    presence._cache.clear()
    speaker = Announce()
    ticks = iter(range(1000, 100000, 100))                               # each call well over a minute after the last
    app = {"speaker_say_limits": ss.Limits(lambda: float(next(ticks))), "speaker_say_announce": speaker}

    def run(agent, text, private=False, person=None):
        return asyncio.run(ss.decide(app, agent, AGENTS[agent], text, private, person, env=env, now=DAY))
    run.speaker = speaker
    return run


def test_speaking_up_turned_off_is_refused_and_says_where(say, env):
    assert say("alex", "The oven is done.")["spoken"] and len(say.speaker.said) == 1
    lower(env, "alex", say="none")
    out = say("alex", "The oven is done.")
    assert not out["spoken"] and out["reason"] == "turned_off" and PERMISSIONS in out["tell"] and "chat" in out["tell"]
    assert len(say.speaker.said) == 1                                    # nothing said, no chime
    lower(env, "alex", say="tell")
    assert say("household", "Dinner is ready.")["spoken"]                # nobody else's
    assert len(say.speaker.said) == 2


def test_a_private_message_is_never_spoken_once_private_is_off(say, env, monkeypatch):
    async def at_home(username, env=None, clock=None):
        return True
    monkeypatch.setattr(presence, "at_home", at_home)
    assert say("alex", "Your parcel came.", private=True)["spoken"]      # its person's phone is home
    lower(env, "alex", private="none")
    out = say("alex", "Your parcel came.", private=True)
    assert not out["spoken"] and out["reason"] == "private_off" and PERMISSIONS in out["tell"]
    assert len(say.speaker.said) == 1


# ── the change: ceilings, each on its own, Undo ────────────────────────────────────────────────────────────────────

@pytest.fixture
def put(monkeypatch, env):
    rt = runtime(env)
    monkeypatch.setattr(d.agent_chat, "runtime_of", lambda backend: rt)
    monkeypatch.setattr(d.agent_chat, "sync_definitions", lambda rt, db: {n: a["owners"] for n, a in AGENTS.items()})
    monkeypatch.setattr(d.auth_db, "write_audit_log", lambda *a, **k: None)
    monkeypatch.setattr(d, "_user", lambda request: who["user"])
    who, applied = {}, []

    def run(body, role="admin"):
        who["user"] = {"id": "u", "username": "robin", "display_name": "Robin", "role": role}

        async def go():
            app = web.Application()
            app["permissions_apply"] = lambda rt: applied.append(1) or "applied"
            p.register(app)
            async with TestClient(TestServer(app)) as c:
                c.session.cookie_jar.update_cookies({"csrf_token": "x"})
                r = await c.put("/api/v2/permissions", json=body, headers={"X-CSRF-Token": "x"})
                return r.status, await r.json()
        return asyncio.run(go())
    run.applied = applied
    return run


def test_put_turns_one_speaker_cell_off_alone_and_undo_puts_it_back(put, env):
    s, out = put({"agent": "alex", "cell": "speaker.answers", "level": "none"})
    assert s == 200 and put.applied == [1]
    assert pt.load(env, "household")["agents"] == {"alex": {"speaker.answers": "none"}}        # nothing goes with it
    assert [(e["cell"], e["from"], e["to"]) for e in out["done"]] == [("speaker.answers", "tell", "none")]
    assert cells(out)["speaker.answers"]["alex"]["level"] == "none" and cells(out)["speaker.say"]["alex"]["level"] == "tell"
    s, out = put({"agent": "alex", "cell": "speaker.say", "level": "none"})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"speaker.answers": "none", "speaker.say": "none"}}
    # Undo: the level before.
    s, out = put({"changes": [{"agent": e["agent"], "cell": e["cell"], "level": e["from"]} for e in out["done"]]})
    assert s == 200 and pt.load(env, "household")["agents"] == {"alex": {"speaker.answers": "none"}}
    s, out = put({"agent": "alex", "cell": "speaker.answers", "level": "tell"})
    assert s == 200 and pt.load(env, "household")["agents"] == {}


def test_put_refuses_more_than_the_definition_and_anyone_but_the_admin(put, env):
    assert put({"agent": "alex", "cell": "speaker.answers", "level": "act"})[0] == 400
    assert put({"agent": "alex", "cell": "speaker.say", "level": "read"})[0] == 400            # on or off only
    assert put({"agent": "sam", "cell": "speaker.answers", "level": "none"})[0] == 400         # not on the speaker
    assert put({"agent": "robin", "cell": "speaker.say", "level": "none"})[0] == 400           # never speaks up: nothing to lower
    s, out = put({"agent": "household", "cell": "speaker.guests", "level": "none"})
    assert s == 400 and "voice print" in out["message"]                                        # not editable, and why
    assert put({"agent": "alex", "cell": "speaker.guests", "level": "tell"})[0] == 400         # fixed
    assert put({"agent": "alex", "cell": "speaker.private", "level": "none"}, role="user")[0] == 403
    assert put({"agent": "household", "cell": "speaker.private", "level": "none"})[0] == 200
    assert pt.load(env, "household")["agents"] == {"household": {"speaker.private": "none"}}


def test_the_put_writes_the_wake_words_again(env, monkeypatch):
    rt = runtime(env)
    wake_host.write_names(rt, env, create=True)
    from gateway import alerts_host, calendar_host, house_host, mail_host, noticeboard_host, web_host
    for mod, cls in ((calendar_host, "CalendarHost"), (mail_host, "MailHost"), (house_host, "HouseHost"),
                     (web_host, "WebHost"), (noticeboard_host, "NoticeboardHost"), (alerts_host, "AlertsHost")):
        monkeypatch.setattr(getattr(mod, cls), "running", lambda self: False)
    lower(env, "household", answers="none")
    p.apply_services(rt)
    assert {r["agent"] for r in names(env)} == {"alex", "robin"}
