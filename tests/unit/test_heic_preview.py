"""An iPhone (HEIC) photo made a JPEG for a chat (gateway/heic_preview.py): the browser sends the photo, the
dashboard gives back a JPEG made in a throwaway agent-image container (no network, nothing mounted). Here the
container's Python is this one: the script itself runs, so a real HEIC is decoded (Pillow + pillow-heif, the dev
extras, as in the agent image)."""
import asyncio
import io
import subprocess
import sys
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import heic_preview as hp
from tests.unit.test_vault_heic import heic_bytes


class Runner:
    """Runs the script the container would run, with this Python; records what was asked."""

    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def run(self, argv, *, input=None, text=True):
        self.calls.append(list(argv))
        if self.fail:
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"cannot identify image file")
        i = argv.index("-c")
        p = subprocess.run([sys.executable, *argv[i:]], input=input, capture_output=True)
        return SimpleNamespace(returncode=p.returncode, stdout=p.stdout, stderr=p.stderr)


def post(runner, body, signed_in=True, csrf=True):
    @web.middleware
    async def as_user(request, handler):
        if signed_in:
            request["current_user"] = {"sub": "u-alex", "role": "member"}
        return await handler(request)

    async def flow():
        app = web.Application(middlewares=[as_user])
        hp.register(app)
        orig = hp._runtime
        hp._runtime = lambda request: SimpleNamespace(runner=runner)
        try:
            async with TestClient(TestServer(app)) as client:
                headers = {"X-CSRF-Token": "t", "Cookie": "csrf_token=t"} if csrf else {}
                r = await client.post("/api/v2/media/heic-jpeg", data=body, headers=headers)
                return r.status, r.headers.get("Content-Type", ""), await r.read()
        finally:
            hp._runtime = orig
    return asyncio.run(flow())


def test_a_heic_photo_comes_back_as_a_jpeg_the_right_size():
    pytest.importorskip("PIL")
    runner = Runner()
    status, ctype, body = post(runner, heic_bytes((640, 480)))
    assert status == 200 and ctype.startswith("image/jpeg") and body.startswith(b"\xff\xd8\xff")
    from PIL import Image
    assert Image.open(io.BytesIO(body)).size == (640, 480)
    argv = runner.calls[0]
    # A throwaway container of the agent image: no network, nothing mounted, the photo on stdin.
    assert argv[:3] == ["docker", "run", "--rm"] and "-i" in argv and argv[argv.index("--network") + 1] == "none"
    assert "-v" not in argv and hp.agent_stats.AGENT_IMAGE in argv and argv[argv.index("--entrypoint") + 1] == hp.PYTHON


def test_a_big_photo_is_made_smaller():
    pytest.importorskip("PIL")
    from PIL import Image
    jpeg = hp.to_jpeg(SimpleNamespace(runner=Runner()), heic_bytes((800, 200)), side=400)
    assert Image.open(io.BytesIO(jpeg)).size == (400, 100)


def test_what_is_not_a_heic_photo_is_refused_without_a_container():
    runner = Runner()
    status, _, body = post(runner, b"\xff\xd8\xff\xe0 a jpeg already")
    assert status == 415 and b"not_heic" in body and runner.calls == []
    status, _, _ = post(runner, b"")
    assert status == 415 and runner.calls == []


def test_a_photo_that_cannot_be_read_is_422_not_an_error_page():
    runner = Runner(fail=True)
    status, _, body = post(runner, b"\x00\x00\x00\x18ftypheic broken")
    assert status == 422 and b"could not be read" in body and len(runner.calls) == 1


def test_too_big_signed_out_and_no_csrf_are_refused(monkeypatch):
    runner = Runner()
    monkeypatch.setattr(hp, "MAX_BYTES", 100)
    assert post(runner, b"\x00\x00\x00\x18ftypheic" + b"x" * 200)[0] == 413
    assert post(runner, b"\x00\x00\x00\x18ftypheic", signed_in=False)[0] == 401
    assert post(runner, b"\x00\x00\x00\x18ftypheic", csrf=False)[0] == 403
    assert runner.calls == []


def test_heif_is_known_by_its_first_bytes():
    assert hp.is_heif(b"\x00\x00\x00\x18ftypheic....")
    assert hp.is_heif(b"\x00\x00\x00\x18ftypmif1....")
    assert not hp.is_heif(b"\x00\x00\x00\x18ftypisom....")   # an MP4 video
    assert not hp.is_heif(b"short")
