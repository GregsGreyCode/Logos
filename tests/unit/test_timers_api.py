

def test_a_test_agents_timer_is_never_heard_on_a_speaker(monkeypatch):
    """11 Dec: the night's model test set a timer, and the house speaker rang at half past two."""
    import asyncio
    from types import SimpleNamespace
    from gateway import timers_api, speaker_voice
    timers_api._HIDDEN.clear()
    monkeypatch.setattr(speaker_voice, "_definition", lambda app, agent: {"bench": {"dashboard": False}, "alex": {"name": "alex"}}.get(agent, {}))
    assert timers_api.silent({}, SimpleNamespace(agent="bench")) is True
    assert timers_api.silent({}, SimpleNamespace(agent="alex")) is False
    assert timers_api.silent({}, SimpleNamespace(agent="")) is False and timers_api.silent({}, SimpleNamespace(agent="unknown")) is False
    asyncio.run(timers_api.ring({}, SimpleNamespace(agent="bench", id="t1"), True))      # returns before touching anything
