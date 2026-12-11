"""The agents' music tool (gateway/agent_music.py, 10 Dec): the same music, people and speaker as the speaker's own
words; nothing of a login in an answer; whose Spotify is never guessed between two."""
import json

import pytest

from gateway import agent_music as am, speaker_music as sm, spotify

ALEX, ROBIN, SAM = sm.Person("alex", "Alex"), sm.Person("robin", "Robin"), sm.Person("sam", "Sam")
HOME = {"name": "household", "role": "household"}
FINN = {"name": "finn", "owners": ["alex"]}
CID = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def world(tmp_path, monkeypatch):
    env = {"XDG_CONFIG_HOME": str(tmp_path), "HOME": str(tmp_path)}
    rt = type("RT", (), {"env": env})()
    spotify.set_app_id(env, CID)
    for u in ("alex", "robin"):
        spotify._write(spotify._login_file(env, u), {"refresh_token": "secret-refresh", "access_token": "secret-access",
                                                     "expires": 9e12, "name": u})
    spotify.set_player(env, "h1", "Echo Studio", "d1")
    monkeypatch.setattr(sm, "household", lambda runtime, agent, definition: ("h1", [ALEX, ROBIN, SAM]))
    w = type("W", (), {})()
    w.env, w.rt, w.now, w.played, w.controlled = env, rt, (None, {}), [], []

    def playing(env_, people, chosen, http, paused_too=False):
        who, now = w.now
        return (spotify.Account(env_, who.username) if who else None), now
    monkeypatch.setattr(sm, "_playing", playing)

    def play(env_, ask, person, chosen, say_whose, lang, http=None):
        w.played.append((ask.what, ask.form, ask.by, person.username, chosen.get("name"), say_whose))
        return sm.Result(True, "Playing Kind of Blue by Miles Davis, on Alex's Spotify.", "music_play")
    monkeypatch.setattr(sm, "play", play)

    def control(env_, hid, people, kind, lang="en", level=None, http=None):
        w.controlled.append((kind, level))
        if w.now[0] is None:
            return sm.Result(True, "Nothing is playing.", "music_nothing") if kind.startswith("volume") else sm.Result()
        return sm.Result(True, "Music at 30%." if kind == "volume_set" else "", "music_volume" if kind == "volume_set" else kind)
    monkeypatch.setattr(sm, "control", control)
    w.ask = lambda definition=HOME, **body: am.act(rt, definition["name"], definition, body)
    return w


def test_the_household_agent_plays_only_when_it_is_clear_whose_spotify(world):
    out = world.ask(action="play", what="Kind of Blue", kind="album", by="Miles Davis")
    assert out["done"] is False and out["ask"] is True and "Alex or Robin" in out["tell"] and world.played == []
    out = world.ask(action="play", what="Kind of Blue", kind="album", by="Miles Davis", whose="Alex's")
    assert out["done"] is True and out["whose"] == "Alex" and out["speaker"] == "Echo Studio"
    assert world.played == [("kind of blue", "album", "miles davis", "alex", "Echo Studio", True)]
    world.now = (ROBIN, {"playing": False, "title": "So What", "by": "Miles Davis", "device": "Echo Studio"})
    assert world.ask(action="play")["done"] is True                       # hers is paused: more music is hers
    assert world.played[-1] == ("", "any", "", "robin", "Echo Studio", True)
    out = world.ask(action="play", what="jazz", whose="Sam")
    assert out["done"] is False and "Sam has not connected" in out["tell"]
    out = world.ask(action="play", what="jazz", whose="Olivia")
    assert out["done"] is False and "Connected: Alex or Robin" in out["tell"]
    assert world.ask(action="play", what="jazz", kind="opera")["done"] is False and len(world.played) == 2


def test_a_persons_own_agent_uses_its_persons_spotify(world):
    assert world.ask(FINN, action="play", what="jazz")["done"] is True
    assert world.played == [("jazz", "", "", "alex", "Echo Studio", True)]


def test_what_plays_now_pause_next_and_the_volume(world):
    out = world.ask(action="now")
    assert out["done"] is True and out["playing"] is False and out["connected"] == ["Alex", "Robin"]
    out = world.ask(action="pause")
    assert out["done"] is False and "nothing to pause" in out["tell"]
    assert world.ask(action="volume", level=30)["done"] is False
    world.now = (ALEX, {"playing": True, "title": "So What", "by": "Miles Davis", "device": "Echo Studio"})
    out = world.ask(action="now")
    assert (out["playing"], out["title"], out["by"], out["on"], out["whose"]) == (True, "So What", "Miles Davis", "Echo Studio", "Alex")
    for a, kind in (("pause", "music_pause"), ("resume", "music_resume"), ("next", "music_next"), ("previous", "music_previous")):
        assert world.ask(action=a)["done"] is True and world.controlled[-1] == (kind, None)
    out = world.ask(action="volume", level=30)
    assert out["done"] is True and out["said"] == "Music at 30%." and world.controlled[-1] == ("volume_set", 30)
    for bad in (None, "loud", 101, -1):
        assert world.ask(action="volume", level=bad)["done"] is False
    assert world.ask(action="dance")["done"] is False


def test_the_speakers_say_when_the_households_one_is_asleep(world, monkeypatch):
    monkeypatch.setattr(spotify.Account, "devices", lambda self: [{"id": "d2", "name": "Alex's phone", "type": "Smartphone"}])
    out = world.ask(action="speakers")
    assert out["done"] is True and out["speaker"] == "Echo Studio" and "it is asleep" in out["tell"]
    assert out["speakers"] == [{"name": "Alex's phone", "type": "Smartphone", "chosen": False}]
    monkeypatch.setattr(spotify.Account, "devices", lambda self: [{"id": "d1", "name": "Echo Studio", "type": "Speaker"}])
    out = world.ask(action="speakers")
    assert out["speakers"][0]["chosen"] is True and "asleep: Logos wakes it" in out["tell"] and "it is asleep" not in out["tell"]


def test_nothing_set_up_nobody_connected_no_speaker_and_never_a_login(world):
    for a in am.ACTIONS:
        world.now = (ALEX, {"playing": True, "title": "So What", "by": "Miles Davis", "device": "Echo Studio"})
        text = json.dumps(world.ask(action=a, what="jazz", whose="alex", level=20))
        assert "secret" not in text and CID not in text and "d1" not in text, a
    spotify.set_player(world.env, "h1", "", "")
    out = world.ask(action="play", what="jazz", whose="alex")
    assert out["done"] is False and "No speaker is chosen" in out["tell"]
    for u in ("alex", "robin"):
        spotify.disconnect(world.env, u)
    assert "Nobody in this household has connected" in world.ask(action="now")["tell"]
    (spotify.folder(world.env) / spotify.APP_FILE).unlink()
    assert "not set up" in world.ask(action="play", what="jazz")["tell"]
