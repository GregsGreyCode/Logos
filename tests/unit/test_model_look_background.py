"""No page waits for a look at the AI computer (17 Dec: opening the app took 11 s with it off, each first question
waiting for a 3 s connection time-out). The last look answers; a fresh one is taken in the background, one at a time."""
import asyncio
import time
from types import SimpleNamespace

from gateway import dashboard_api

DEF = {"model": {"provider": "lmstudio", "default": "m", "base_url": "http://192.0.2.10:8080/v1"}}


def _setup(monkeypatch, slow_s, up):
    calls = []

    def http(url, timeout=None, **kw):
        calls.append(url)
        time.sleep(slow_s)
        if not up[0]:
            raise OSError("no route to host")
        return b'{"data": []}'
    rt = SimpleNamespace(runner=SimpleNamespace(http=http))
    monkeypatch.setattr(dashboard_api.agent_chat, "runtime_of", lambda backend: rt)
    return calls


def test_a_stale_look_answers_at_once_and_is_refreshed_once_in_the_background(monkeypatch):
    up = [True]
    calls = _setup(monkeypatch, 0.4, up)
    monkeypatch.setattr(dashboard_api, "FIRST_LOOK_S", 2)

    async def go():
        app = {}
        first = await dashboard_api.model_server_up(app, DEF)            # nothing known: the first look is waited for
        monkeypatch.setattr(dashboard_api, "MODEL_CHECK_SECONDS", 0)
        up[0] = False
        t0 = time.monotonic()
        many = await asyncio.gather(*[dashboard_api.model_server_up(app, DEF) for _ in range(5)])
        quick = time.monotonic() - t0
        await asyncio.sleep(0.6)                                          # the background look ends
        monkeypatch.setattr(dashboard_api, "MODEL_CHECK_SECONDS", 20)
        after = await dashboard_api.model_server_up(app, DEF)
        return first, many, quick, after, len(calls)
    first, many, quick, after, n = asyncio.run(go())
    assert first is True
    assert many == [True] * 5 and quick < 0.2, "the last look answered at once"
    assert after is False, "the fresh look is kept once it is in"
    assert n == 2, "one look in the background for all five questions"


def test_the_very_first_look_waits_only_a_moment(monkeypatch):
    _setup(monkeypatch, 1.0, [False])
    monkeypatch.setattr(dashboard_api, "FIRST_LOOK_S", 0.1)

    async def go():
        app = {}
        t0 = time.monotonic()
        v = await dashboard_api.model_server_up(app, DEF)
        quick = time.monotonic() - t0
        bg = await dashboard_api.model_server_up(app, DEF, wait=True)      # the minute's background check waits
        return v, quick, bg
    v, quick, bg = asyncio.run(go())
    assert v is None and quick < 0.5
    assert bg is False
