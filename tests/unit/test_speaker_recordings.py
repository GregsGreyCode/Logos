"""Every command recorded for two hours at a time (31 Dec, gateway/speaker_recordings.py): off by default, held in
speech-to-text's memory, fetched to disk by the dashboard, kept for days, listed, played and deleted."""
import io
import json
import os
import stat
import threading
import time
import wave
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from gateway import speaker_clips, speaker_recordings as sr, speaker_tests as st, stt, stt_host

TONE = (np.sin(np.arange(16000) / 8) * 8000).astype("<i2").tobytes()          # 1 s


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = {"HOME": str(tmp_path), "LOGOS_SPEAKER_TESTS": str(tmp_path / "speaker-tests.json"),
         "XDG_STATE_HOME": str(tmp_path / "state")}
    for k, v in e.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(stt, "REC_DIR", str(tmp_path / "held"))
    monkeypatch.setattr(stt, "CLIPS_DIR", str(tmp_path / "clips"))
    return e


@pytest.fixture
def door(env, monkeypatch):
    """The container's real HTTP door, on a free port."""
    srv = ThreadingHTTPServer(("127.0.0.1", 0), stt.make_http("k", stt.Heard(), lambda p: {}, lambda *a: []))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(speaker_clips, "_stt_on", lambda env=None: True)
    monkeypatch.setattr(stt_host, "base_url", lambda: f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setattr(stt_host, "token", lambda env=None: "k")
    yield srv
    srv.shutdown()


def hold(text="lights on", fill=None):
    stem = stt.keep_recording(TONE, (16000, 2, 1), fill, text, {"speech": 0.9, "tv": True}, stt.REC_DIR)
    time.sleep(0.002)
    return stem


def test_off_by_default_and_ends_by_itself(env):
    now = 1_800_000_000.0
    assert not st.BY_ID["record_commands"].default and st.for_stt(env, now)["record_until"] == 0
    ears = stt.Ears("", "", "")
    assert not ears.recording(now)
    st.save("record_commands", True, env, now)
    ears.set_tests(st.for_stt(env, now))
    assert ears.recording(now + 60) and not ears.recording(now + st.CAPTURE_S + 1) and not ears.capturing(now + 60)
    st.save("record_commands", False, env, now)
    ears.set_tests(st.for_stt(env, now))
    assert not ears.recording(now + 60)


def test_the_whole_command_with_the_name_in_front(env, capsys):
    assert hold(fill={"prefix": np.full(8000, 0.25, dtype=np.float32)})
    row = stt.clip_list(stt.REC_DIR)[0]
    assert row["lead"] == 0.5 and row["seconds"] == 1.5 and row["heard"] == "lights on" and row["tv"] is True
    with wave.open(io.BytesIO(stt.clip_audio(row["id"], stt.REC_DIR))) as w:
        assert w.getnframes() == 24000 and w.readframes(24000)[16000:] == TONE
    assert "lights" not in capsys.readouterr().out                             # never logged


def test_held_briefly_and_not_many(env):
    for _ in range(stt.REC_MAX + 2):
        hold()
    assert stt.clip_count(stt.REC_DIR) == stt.REC_MAX
    assert stt.drop_old(stt.REC_DIR, stt.REC_HOLD_S) == 0
    assert stt.drop_old(stt.REC_DIR, stt.REC_HOLD_S, time.time() + stt.REC_HOLD_S + 5) == stt.REC_MAX


def test_fetched_to_disk_owner_only_and_gone_from_the_container(env, door):
    hold()
    assert sr.collect(env) == 1 and stt.clip_count(stt.REC_DIR) == 0 and sr.collect(env) == 0
    d = sr.folder(env)
    assert stat.S_IMODE(d.stat().st_mode) == 0o700 and all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in d.iterdir())
    c = speaker_clips.listing(env)["clips"][0]
    assert c["source"] == "command" and c["heard"] == "lights on" and c["seconds"] == 1.0
    assert speaker_clips.audio(c["id"], env)[:4] == b"RIFF"
    assert speaker_clips.audio("r-../../x", env) is None and not speaker_clips.delete("r-20260101-1", env)
    assert speaker_clips.delete(c["id"], env) and list(d.iterdir()) == []


def test_turning_it_off_keeps_them_and_so_does_the_other_test(env, door):
    hold()
    st.save("record_commands", True, env)
    page = {s["id"]: s for s in st.page([], env)["switches"]}
    assert page["record_commands"]["kept"] == 1 and page["unclear_capture"]["kept"] == 0
    st.save("record_commands", False, env)
    st._delete_clips(env)                                      # what turning "Keep unclear speech" off does
    assert sr.count(env) == 1
    hold()
    assert sr.delete_all(env) == (2, True) and sr.count(env) == 0 and stt.clip_count(stt.REC_DIR) == 0


def test_days_and_most(env, monkeypatch):
    d = sr.folder(env)
    d.mkdir(parents=True)
    now = time.time()
    for i in range(5):
        stem = f"2026123{i}-100000-001"[-19:]
        (d / f"{stem}.wav").write_bytes(b"x"); (d / f"{stem}.json").write_text("{}")
        os.utime(d / f"{stem}.wav", (now - (sr.KEEP_S + 9 if i == 0 else 0),) * 2)
    monkeypatch.setattr(sr, "KEEP_MAX", 3)
    assert sr.prune(env) == 2 and sr.count(env) == 3 and len(list(d.iterdir())) == 6


def test_an_unreachable_or_older_container_is_quiet(env, monkeypatch):
    monkeypatch.setattr(speaker_clips, "_stt_on", lambda env=None: True)
    for err in (KeyError("x"), speaker_clips.Unreachable("URLError")):
        def boom(*a, **k):
            raise err
        monkeypatch.setattr(speaker_clips, "_stt", boom)
        assert sr.collect(env) == 0 and sr.delete_all(env) == (0, isinstance(err, KeyError))


def test_what_an_interrupted_write_left_goes_too(env):
    d = sr.folder(env)
    d.mkdir(parents=True)
    for n in ("20261231-100000-001.json", "20261231-100000-002.wav.tmp"):
        (d / n).write_text("words")
    sr.collect(env)
    assert list(d.iterdir()) == []
