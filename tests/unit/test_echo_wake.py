"""Waking an Echo Spotify no longer lists, through Home Assistant (gateway/echo_wake.py; docs/music.md)."""
import logging

import pytest

from gateway import echo_wake, speaker_music as sm, spotify
from tests.unit.test_speaker_music import BERE, GREG, Fake, env  # noqa: F401 - env is a fixture

STATES = [
    {"entity_id": "light.kitchen", "attributes": {"friendly_name": "Kitchen Echo"}},
    {"entity_id": "media_player.kitchen_echo", "attributes": {"friendly_name": "The Kitchen Echo"}},
    {"entity_id": "media_player.tv", "attributes": {"friendly_name": "TV"}},
]
PAYLOAD = {"entity_id": "media_player.kitchen_echo", "media_content_type": "custom", "media_content_id": "play spotify"}


class Ha:
    """Home Assistant's answers, and what it was asked."""

    def __init__(self, states=STATES, fail=False):
        self.calls, self.states, self.fail = [], states, fail

    def __call__(self, method, path, data=None):
        self.calls.append((method, path, data))
        if self.fail:
            raise OSError("down")
        return self.states if path == "/api/states" else None

    def services(self):
        return [c for c in self.calls if c[0] == "POST"]


class Clock:
    def __init__(self):
        self.t = 0.0
        self.slept = 0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s
        self.slept += 1


def setup(env, listed_after=None, ha=None):
    """The chosen speaker is not listed; it appears after ``listed_after`` polls (None: never)."""
    spotify.set_player(env, None, "Kitchen Echo", "old")
    f, ha, clock = Fake(), ha or Ha(), Clock()
    f.devices = []
    polls = {"n": 0}
    real = f.__call__

    def listing(method, url, data, headers):
        if url.endswith("/me/player/devices"):
            polls["n"] += 1
            if listed_after is not None and polls["n"] > listed_after:
                f.devices = [{"id": "new", "name": "Kitchen Echo", "type": "Speaker", "is_active": False}]
        return real(method, url, data, headers)

    def waker(env_, acc, chosen):
        return echo_wake.wake(env_, acc, chosen, ha, clock.sleep, clock.now)

    return f, ha, clock, listing, waker


def play(env, listing, waker):
    return sm.play(env, sm.Ask("play", "jazz"), GREG, spotify.player(env, None), False, "en", listing, waker)


def test_not_listed_with_an_entity_wakes_once_then_plays_on_the_new_id(env):
    f, ha, clock, listing, waker = setup(env, listed_after=3)
    got = play(env, listing, waker)
    assert got.intent == "music_play"
    assert ha.services() == [("POST", "/api/services/media_player/play_media", PAYLOAD)]
    (_, _, q, _, _), = f.did("PUT", "/me/player/play")
    assert q == {"device_id": "new"}
    assert 0 < clock.slept < 10


def test_never_listed_gives_the_old_answer_and_says_a_wake_was_tried(env):
    f, ha, clock, listing, waker = setup(env, listed_after=None)
    got = play(env, listing, waker)
    assert got.intent == "music_no_device" and "Kitchen Echo" in got.reply
    assert "Start any song on it from the Spotify app" in got.reply and "did not work" in got.reply
    assert len(ha.services()) == 1
    assert 9 <= clock.t <= 11                                # about ten seconds, then gives up
    assert len(f.did("PUT", "/me/player/play")) == 1         # the kept id was tried once, as before


def test_no_entity_means_no_home_assistant_call_and_the_old_answer(env):
    f, ha, clock, listing, waker = setup(env, ha=Ha(states=[STATES[0], STATES[2]]))
    got = play(env, listing, waker)
    assert got.intent == "music_no_device" and "did not work" not in got.reply
    assert ha.services() == [] and clock.slept == 0


def test_home_assistant_failing_gives_the_old_answer_and_no_crash(env):
    f, ha, clock, listing, waker = setup(env, ha=Ha(fail=True))
    got = play(env, listing, waker)
    assert got.intent == "music_no_device" and "did not work" not in got.reply and "Start any song" in got.reply


def test_already_listed_never_calls_home_assistant(env):
    spotify.set_player(env, None, "Kitchen Echo", "old")
    f, ha = Fake(), Ha()
    f.devices = [{"id": "d9", "name": "Kitchen Echo", "type": "Speaker", "is_active": False}]
    got = sm.play(env, sm.Ask("play", "jazz"), GREG, spotify.player(env, None), False, "en", f,
                  lambda *a: echo_wake.wake(*a, ha=ha))
    assert got.intent == "music_play" and ha.calls == []


def test_a_listed_id_that_is_not_found_wakes_once_and_retries_once(env):
    f, ha, clock, _, waker = setup(env)
    f.devices = [{"id": "stale", "name": "Kitchen Echo", "type": "Speaker", "is_active": False}]
    seen = {"n": 0}
    real = f.__call__

    def flaky(method, url, data, headers):
        if "/me/player/play" in url and "device_id=stale" in url:
            return 404, b'{"error": {"status": 404, "reason": "NO_ACTIVE_DEVICE"}}'
        if url.endswith("/me/player/devices"):
            seen["n"] += 1
            if seen["n"] > 1:
                f.devices = [{"id": "fresh", "name": "Kitchen Echo", "type": "Speaker"}]
        return real(method, url, data, headers)

    got = play(env, flaky, waker)
    assert got.intent == "music_play" and len(ha.services()) == 1
    assert f.did("PUT", "/me/player/play")[-1][2] == {"device_id": "fresh"}


def test_an_override_entity_is_used_without_reading_the_states(env):
    spotify.set_player(env, None, "Kitchen Echo", "old")
    chosen = {**spotify.player(env, None), "wake_entity": "media_player.alexa_kitchen"}
    ha = Ha()
    assert echo_wake.entity_for(chosen, ha) == "media_player.alexa_kitchen" and ha.calls == []
    assert echo_wake.entity_for({"name": "Kitchen Echo", "wake_entity": "light.x"}, ha) == "media_player.kitchen_echo"


def test_choosing_the_same_speaker_again_keeps_the_override(env):
    spotify.set_player(env, None, "Kitchen Echo", "old")
    data = spotify._read(spotify.folder(env) / spotify.PLAYERS_FILE)
    data["-"]["wake_entity"] = "media_player.alexa_kitchen"
    spotify._write(spotify.folder(env) / spotify.PLAYERS_FILE, data)
    assert spotify.set_player(env, None, "Kitchen Echo", "new")["wake_entity"] == "media_player.alexa_kitchen"
    assert "wake_entity" not in spotify.set_player(env, None, "TV", "t")


def test_only_the_kind_is_logged(env, caplog):
    caplog.set_level(logging.INFO)
    f, ha, clock, listing, waker = setup(env, listed_after=1)
    play(env, listing, waker)
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "wake tried" in text and "woke" in text
    assert "jazz" not in text and "play spotify" not in text and "Kitchen" not in text
