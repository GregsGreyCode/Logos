"""The Models page shows the usage figures it has and reads new ones in the background (19 Dec: a read took 9 s)."""
import asyncio
import threading

import pytest

from gateway import dashboard_api as da, model_usage


class Reads:
    def __init__(self, monkeypatch):
        self.n, self.fail, self.gate = 0, False, threading.Event()
        self.gate.set()
        monkeypatch.setattr(model_usage, "fetch", self)

    def __call__(self, runtime, image):
        assert self.gate.wait(5)
        self.n += 1
        if self.fail:
            raise OSError("no docker")
        return {"n": self.n}


def age(app, seconds):
    for k in ("read", "tried"):
        app["models_usage"][k] -= seconds


def test_old_figures_are_shown_at_once_and_read_again_behind(monkeypatch):
    reads = Reads(monkeypatch)

    async def go():
        app = {}
        both = await asyncio.gather(*(da.usage_records(app, None, "i") for _ in range(3)))
        assert reads.n == 1 and all(b["raw"] == {"n": 1} for b in both)          # the first is waited for, once
        assert (await da.usage_records(app, None, "i"))["raw"] == {"n": 1} and reads.n == 1
        age(app, da.USAGE_FRESH_SECONDS + 1)
        reads.gate.clear()                                                       # a slow read
        for _ in range(3):
            assert (await asyncio.wait_for(da.usage_records(app, None, "i"), 1))["raw"] == {"n": 1}
        reads.gate.set()
        await app["models_usage_task"]
        assert reads.n == 2 and (await da.usage_records(app, None, "i"))["raw"] == {"n": 2}
        age(app, da.USAGE_KEEP_SECONDS + 1)
        assert (await da.usage_records(app, None, "i"))["raw"] == {"n": 3}       # hours old: waited for
    asyncio.run(go())


def test_a_failed_read_keeps_the_last_figures_and_says_so(monkeypatch):
    reads = Reads(monkeypatch)

    async def go():
        app = {}
        await da.usage_records(app, None, "i")
        age(app, da.USAGE_FRESH_SECONDS + 1)
        reads.fail = True
        await da.usage_records(app, None, "i")
        await app["models_usage_task"]
        got = await da.usage_records(app, None, "i")
        assert got["raw"] == {"n": 1} and "could not be read" in got["error"] and reads.n == 2     # not asked each time
        age(app, da.USAGE_FRESH_SECONDS + 1)
        reads.fail = False
        await da.usage_records(app, None, "i")
        await app["models_usage_task"]
        assert (await da.usage_records(app, None, "i"))["error"] is None
        fresh = {}
        reads.fail = True
        assert (await da.usage_records(fresh, None, "i"))["raw"] == {}
        reads.fail = False
        assert (await da.usage_records(fresh, None, "i"))["error"] is None       # nothing to show: tried at once
    asyncio.run(go())
