"""M1: the dashboard passes Matrix client requests through, only for someone signed in."""
import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import matrix_proxy
from gateway.auth import middleware


def run(signed_in, method, path, headers=None, body=None, matrix=None, active=True, got=None):
    async def flow():
        seen = {}

        async def fake_matrix(request):
            seen.update(path=request.path_qs, auth=request.headers.get("Authorization"), body=await request.read())
            return web.json_response({"ok": True, "user_id": "@gary:home"})
        upstream = web.Application(client_max_size=matrix_proxy.MAX_BODY + 1)
        upstream.router.add_route("*", "/{tail:.*}", fake_matrix)
        async with TestServer(upstream) as up:
            app = web.Application()
            app["matrix_url"] = matrix if matrix is not None else str(up.make_url("")).rstrip("/")
            matrix_proxy.register(app)
            orig, orig_active = matrix_proxy.get_user_from_request, matrix_proxy._still_active
            matrix_proxy.get_user_from_request = lambda r: signed_in
            matrix_proxy._still_active = lambda u: active
            try:
                async with TestClient(TestServer(app)) as client:
                    r = await client.request(method, path, headers=headers or {}, data=body)
                    if got is not None:
                        got.update(r.headers)
                    return r.status, await r.json(), seen
            finally:
                matrix_proxy.get_user_from_request, matrix_proxy._still_active = orig, orig_active
    return asyncio.run(flow())


def test_passes_client_requests_with_the_matrix_token_untouched():
    status, out, seen = run({"sub": "u"}, "POST", "/_matrix/client/v3/login?x=1", {"Authorization": "Bearer mx-token"}, b'{"a":1}')
    assert status == 200 and out["ok"] and seen == {"path": "/_matrix/client/v3/login?x=1", "auth": "Bearer mx-token", "body": b'{"a":1}'}


def test_an_expired_dashboard_session_is_try_again_never_401():
    for who in (None, middleware.TOKEN_EXPIRED):
        got = {}
        status, out, seen = run(who, "GET", "/_matrix/client/v3/sync", got=got)
        assert status == 503 and out["errcode"] == "M_UNKNOWN" and seen == {}
        # 12 Dec: said, so the page renews the session and asks again at once (mx.js renewed)
        assert got.get(matrix_proxy.SESSION_HEADER) == "expired"


def test_a_matrix_server_that_does_not_answer_is_not_a_session_to_renew():
    got = {}
    status, out, seen = run({"sub": "u"}, "GET", "/_matrix/client/v3/sync", matrix="http://127.0.0.1:9", got=got)
    assert status == 503 and matrix_proxy.SESSION_HEADER not in got


def test_only_client_and_media_apis_are_passed_on():
    status, out, seen = run({"sub": "u"}, "GET", "/_matrix/federation/v1/version")
    assert status == 404 and seen == {}
    assert run({"sub": "u"}, "GET", "/_matrix/media/v3/config")[0] == 200


def test_uploads_bigger_than_a_mebibyte_pass_and_only_too_large_ones_are_refused():
    photo = b"x" * (3 << 20)
    status, out, seen = run({"sub": "u"}, "POST", "/_matrix/media/v3/upload", {"Authorization": "Bearer t"}, photo)
    assert status == 200 and len(seen["body"]) == len(photo)
    status, out, seen = run({"sub": "u"}, "POST", "/_matrix/media/v3/upload", {}, b"x" * (matrix_proxy.MAX_BODY + 1))
    assert status == 413 and out["errcode"] == "M_TOO_LARGE" and seen == {}


def test_a_session_ended_elsewhere_is_not_passed_on():
    """A device signed out by a new password (or a removed person) gets "try again", never the Matrix server."""
    status, out, seen = run({"sub": "u"}, "GET", "/_matrix/client/v3/sync", {"Authorization": "Bearer t"}, active=False)
    assert status == 503 and seen == {}
