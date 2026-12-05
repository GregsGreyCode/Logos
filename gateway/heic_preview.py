"""An iPhone (HEIC) photo as a JPEG, for a chat (5 Dec).

Most browsers (all but Safari) cannot show a HEIC photo, so a chat bubble said "This image could not be opened".
The page sends the photo here (after decrypting it itself, in an encrypted room) and gets a JPEG back: when it
sends one, so the message is a JPEG every device can show (as Safari already did), and when it shows one sent
before. The JPEG is made in a throwaway container of the agent image, which has Pillow + pillow-heif (the
vault reads HEIC photos the same way), with no network and nothing mounted; nothing is kept.

    POST /api/v2/media/heic-jpeg   (body: the photo)  ->  image/jpeg
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from aiohttp import web

from gateway import agent_stats

logger = logging.getLogger(__name__)

MAX_BYTES = 40 * 1024 * 1024            # an iPhone photo is 1-5 MB; a big panorama still fits
SIDE = 4096                             # longest side of the JPEG: a full-size photo, not a thumbnail
PYTHON = "/opt/hermes/.venv/bin/python"  # hermes's own Python: Pillow + pillow-heif (infra/agent-image/Dockerfile)
AT_ONCE = 2                             # conversions at the same time (a chat full of photos opened at once)
# HEIF's "ftyp" brands for still pictures (as infra/agent-jobs/vault_digest.py).
BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}

_SCRIPT = r'''
import io, sys
from PIL import Image, ImageOps
import pillow_heif
pillow_heif.register_heif_opener()
side = int(sys.argv[1])
im = Image.open(io.BytesIO(sys.stdin.buffer.read()))
im.load()
im = ImageOps.exif_transpose(im) or im
if max(im.size) > side:
    im.thumbnail((side, side))
if im.mode not in ("RGB", "L"):
    im = im.convert("RGB")
out = io.BytesIO()
im.save(out, "JPEG", quality=88)
sys.stdout.buffer.write(out.getvalue())
'''


def is_heif(data: bytes) -> bool:
    """A HEIC/HEIF picture, by its first bytes."""
    return len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in BRANDS


def to_jpeg(runtime: Any, data: bytes, side: int = SIDE) -> Optional[bytes]:
    """The photo as a JPEG, or None when it cannot be read. Blocks: run it in a thread."""
    if not is_heif(data):
        return None
    cmd = ["docker", "run", "--rm", "-i", "--network", "none", "--memory", "1g",
           "--entrypoint", PYTHON, agent_stats.AGENT_IMAGE, "-c", _SCRIPT, str(int(side))]
    p = runtime.runner.run(cmd, input=data, text=False)
    out = p.stdout if isinstance(p.stdout, bytes) else b""
    if p.returncode != 0 or not out.startswith(b"\xff\xd8\xff"):
        err = p.stderr.decode(errors="replace") if isinstance(p.stderr, bytes) else str(p.stderr or "")
        logger.warning("heic: could not make a JPEG (exit %s): %s", p.returncode, err[-200:])
        return None
    return out


def _runtime(request: web.Request) -> Any:
    from gateway import agent_chat
    return agent_chat.runtime_of(request.app.get("sandbox_backend"))


async def handle_heic_jpeg(request: web.Request) -> web.Response:
    if not request.get("current_user"):
        return web.json_response({"error": "signed_out"}, status=401)
    chunks, size = [], 0
    async for chunk in request.content.iter_chunked(65536):
        size += len(chunk)
        if size > MAX_BYTES:
            return web.json_response({"error": "too_large", "message": "That photo is too big."}, status=413)
        chunks.append(chunk)
    data = b"".join(chunks)
    if not is_heif(data):
        return web.json_response({"error": "not_heic", "message": "That is not an iPhone (HEIC) photo."}, status=415)
    async with request.app["heic_at_once"]:
        jpeg = await asyncio.to_thread(to_jpeg, _runtime(request), data)
    if not jpeg:
        return web.json_response({"error": "unreadable", "message": "That photo could not be read."}, status=422)
    return web.Response(body=jpeg, content_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


def register(app: web.Application) -> None:
    from gateway.auth.middleware import require_csrf
    app["heic_at_once"] = asyncio.Semaphore(AT_ONCE)
    app.router.add_post("/api/v2/media/heic-jpeg", require_csrf(handle_heic_jpeg))
