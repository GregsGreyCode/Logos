"""The Matrix pass-through (gateway/matrix_proxy.py) sends on only what it checked (7 Dec): a path with dot segments,
written plainly or as %2e, began with an allowed prefix and was folded by the client into any path of the server."""
import asyncio

import pytest
from aiohttp import web

import gateway.matrix_proxy as mp


async def _raw(port, path):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
    await w.drain()
    data = await r.read()
    w.close()
    return int(data.split(b" ")[1])


async def _ask(paths):
    hits, out = [], []

    async def upstream(request):
        hits.append(request.raw_path)
        return web.json_response({})

    ua = web.Application()
    ua.router.add_route("*", "/{t:.*}", upstream)
    ur = web.AppRunner(ua)
    await ur.setup()
    await web.TCPSite(ur, "127.0.0.1", 0).start()
    pa = web.Application()
    pa["matrix_url"] = f"http://127.0.0.1:{ur.addresses[0][1]}"
    mp.register(pa)
    pr = web.AppRunner(pa)
    await pr.setup()
    await web.TCPSite(pr, "127.0.0.1", 0).start()
    try:
        for p in paths:
            hits.clear()
            out.append((await _raw(pr.addresses[0][1], p), list(hits)))
    finally:
        await pr.cleanup()
        await ur.cleanup()
    return out


@pytest.fixture
def signed_in(monkeypatch):
    from gateway.auth import app_lock
    monkeypatch.setattr(mp, "get_user_from_request", lambda request: {"sub": "u1", "sid": ""})
    monkeypatch.setattr(mp, "_still_active", lambda user: True)
    monkeypatch.setattr(app_lock, "is_locked", lambda user: False)


def test_what_is_allowed_goes_on_as_it_came(signed_in):
    paths = ["/_matrix/client/v3/sync?since=s1_2&timeout=30000",
             "/_matrix/client/v3/rooms/!abc%3Aexample.org/send/m.room.message/t%2F1",
             "/_matrix/media/v3/download/example.org/abc",
             "/_matrix/client/v3/directory/room/%23a.b%3Aexample.org"]
    assert asyncio.run(_ask(paths)) == [(200, [p]) for p in paths]


@pytest.mark.parametrize("path", [
    "/_matrix/client/%2e%2e/%2e%2e/_synapse/admin/v1/users",
    "/_matrix/client/../../_synapse/admin/v1/users",
    "/_matrix/client/%2E%2E/%2E%2E/_continuwuity/server_version",
    "/_matrix/client/%2e%2e/federation/v1/version",
    "/_matrix/client/..%2f..%2f_matrix/federation/v1/version",
    "/_matrix/client/v3/./%2e/sync",
    "/_matrix/federation/v1/version",
    "/_synapse/admin/v1/users",
])
def test_nothing_else_reaches_the_matrix_server(signed_in, path):
    assert asyncio.run(_ask([path])) == [(404, [])]
