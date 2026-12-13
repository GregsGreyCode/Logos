"""The routes of bringing an agent file in (gateway/agent_import_api.py, 10 Dec): the person themselves and whoever
manages Logos, nobody else; the file goes to the disk as it arrives; every refusal comes back in words with a word the
page can act on; the passphrase is in no log; and an agent with things of its own is only touched when told twice."""
import asyncio
import json
import logging
import threading
import types

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import agent_export as ax
from gateway import agent_import as ai
from gateway import agent_import_api as api
from gateway import households as hh

# Made-up people. Gary manages Logos; Ann is the household admin of Ann and Bob's household; Tom is in another.
GARY = {"id": "u-gary", "username": "gary", "display_name": "Gary", "role": "admin"}
ANN = {"id": "u-ann", "username": "ann", "display_name": "Ann", "role": "user"}
BOB = {"id": "u-bob", "username": "bob", "display_name": "Bob", "role": "user"}
TOM = {"id": "u-tom", "username": "tom", "display_name": "Tom", "role": "user"}
USERS = {u["id"]: u for u in (GARY, ANN, BOB, TOM)}
PASS = "a long passphrase"
FILE = ax.MAGIC + b"\x01" + b"x" * 5000
COPY = "c" * 16


class FakeImporter:
    """Answers as the real one would, and remembers what it was asked."""

    def __init__(self, env):
        self.env, self.asked, self.fail, self.hold, self.fresh = env, [], None, None, True

    def why_not(self, username):
        return None if username in ("ann", "bob", "gary") else "They have no agent of their own here."

    def state(self, username):
        return {"fresh": self.fresh, "has": {"conversations": 0 if self.fresh else 4, "brain_commits": 0}}

    def _file(self, username, upload_id, passphrase):
        if not ai.upload_of(self.env, username, upload_id):
            raise ai.Refused("That file is no longer here. Send it again.", "no_file")
        if passphrase != PASS:
            raise ax.WrongPassphrase()
        if self.fail:
            raise self.fail

    def open(self, username, upload_id, passphrase):
        self._file(username, upload_id, passphrase)
        return {"id": upload_id, "from": {"username": "annie"}, "parts": [{"name": "brain", "can": True}], "fresh": self.fresh,
                "needs_replace": not self.fresh, "keep_days": 30}

    def check(self, username, upload_id, passphrase, parts, replace=False):
        self._file(username, upload_id, passphrase)
        if not isinstance(parts, list) or not parts:
            raise ai.Refused("Say which parts to bring in.", "no_parts")
        if not self.fresh and not replace:
            raise ai.Refused("This agent already has conversations or notes of its own.", "needs_replace")
        return parts

    def apply(self, username, upload_id, passphrase, parts, replace=False, by="", progress=None):
        self.asked.append(("apply", username, passphrase, parts, replace, by))
        progress("Keeping a copy of the agent as it is")
        if self.hold is not None:
            self.hold.wait(5)
        if self.fail:
            raise self.fail
        ai.forget_upload(self.env, username)
        return {"ok": True, "parts": [{"name": p, "result": "Replaced"} for p in parts], "copy": {"id": COPY, "delete_after": 1_800_000_000}, "notes": []}

    def put_back(self, username, copy_id, by="", progress=None):
        self.asked.append(("put_back", username, copy_id, by))
        return {"ok": True, "put_back": copy_id}


@pytest.fixture
def world(tmp_path, monkeypatch):
    from gateway import dashboard_api
    from gateway.auth import middleware
    import gateway.auth.db as auth_db
    env = {"HOME": str(tmp_path), "LOGOS_HOME": str(tmp_path / "logos"), "LOGOS_PEOPLE_DIR": str(tmp_path / "people")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    hh.write(env, {"households": [{"id": "household", "name": "Household", "agent": "household", "addons": {}, "admins": ["ann"]},
                                  {"id": "rivers", "name": "The Rivers", "agent": "household-rivers", "addons": {}, "admins": []}],
                   "people": {"tom": "rivers"}})
    audit = []
    monkeypatch.setattr(dashboard_api, "_user", lambda request: dict(USERS[request["current_user"]["sub"]]))
    monkeypatch.setattr(auth_db, "get_user_by_id", lambda uid: dict(USERS[uid]) if uid in USERS else None)
    monkeypatch.setattr(auth_db, "get_user_by_username", lambda n: next((dict(u) for u in USERS.values() if u["username"] == n), None))
    monkeypatch.setattr(auth_db, "write_audit_log", lambda by, action, **k: audit.append((by, action, k)))
    middleware._rate_store.clear()
    return types.SimpleNamespace(env=env, im=FakeImporter(env), audit=audit, who=GARY, tmp=tmp_path)


def run(world, steps):
    """One small app with the real routes (CSRF and all), signed in as ``world.who`` at each request."""
    @web.middleware
    async def signed_in(request, handler):
        request["current_user"] = {"sub": world.who["id"], "role": world.who["role"]}
        return await handler(request)

    server_log = _Lines()

    async def go():
        app = web.Application(middlewares=[signed_in], client_max_size=1024)    # a small limit: the file must not be held to it
        app["sandbox_backend"] = object()
        app["import_factory"] = lambda: world.im
        api.register(app)
        async with TestClient(TestServer(app)) as c:
            c.session.cookie_jar.update_cookies({"csrf_token": "t"})

            async def call(user, method, path, body=None, csrf=True, data=None, plain_ok=False):
                world.who = user
                headers = {"X-CSRF-Token": "t"} if csrf else {}
                if data is not None:
                    r = await c.request(method, path, data=data, headers={**headers, "Content-Type": "application/octet-stream"})
                else:
                    r = await c.request(method, path, json=body, headers=headers)
                raw = await r.read()
                try:
                    return r, json.loads(raw)
                except ValueError:                                          # every route answers JSON: say what came
                    if plain_ok:                                            # aiohttp's own answer to a path no route has
                        return r, raw
                    logs = "\n".join(server_log.lines[-40:]) or "(nothing logged)"
                    raise AssertionError(f"{method} {path} as {user['username']}: {r.status} {r.content_type}, "
                                         f"not JSON: {raw[:2000]!r}\nserver log:\n{logs}") from None

            async def settle(username):
                task = (app.get("import_jobs") or {}).get(username, {}).get("task")
                if task:
                    await task
            return await steps(call, settle)
    root = logging.getLogger()
    root.addHandler(server_log)
    try:
        return asyncio.run(go())
    finally:
        root.removeHandler(server_log)


class _Lines(logging.Handler):
    """What the server logged during :func:`run` (with tracebacks), to show beside an answer that was not JSON."""

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(self.format(record))
        except Exception:
            pass


def test_who_may_bring_a_file_into_whose_agent(world):
    async def steps(call, settle):
        seen = {}
        for who, target in ((ANN, "ann"), (GARY, "ann"), (BOB, "ann"), (ANN, "bob"), (TOM, "ann"), (BOB, "nobody"), (GARY, "nobody")):
            for method, path, body, data in (("GET", f"/api/v2/people/{target}/imports", None, None),
                                             ("POST", f"/api/v2/people/{target}/imports", None, FILE),
                                             ("POST", f"/api/v2/people/{target}/imports/0123456789abcdef/open", {"passphrase": PASS}, None),
                                             ("POST", f"/api/v2/people/{target}/imports/0123456789abcdef/apply", {"passphrase": PASS, "parts": ["brain"]}, None),
                                             ("DELETE", f"/api/v2/people/{target}/imports/0123456789abcdef", None, None),
                                             ("POST", f"/api/v2/people/{target}/imports/copies/{COPY}/restore", None, None)):
                r, _ = await call(who, method, path, body, data=data)
                seen.setdefault((who["username"], target), []).append(r.status)
        return seen
    seen = run(world, steps)
    assert seen[("ann", "ann")] == [200, 201, 404, 404, 404, 404]       # themselves (no such file, no such copy)
    assert seen[("gary", "ann")] == [200, 201, 404, 404, 404, 404]      # whoever manages Logos: anyone's
    assert seen[("bob", "ann")] == [403] * 6                            # another member of the same household
    assert seen[("ann", "bob")] == [403] * 6                            # their household's admin: not theirs to replace
    assert seen[("tom", "ann")] == [403] * 6
    assert seen[("bob", "nobody")] == [403] * 6                         # and not told whether there is such a person
    assert seen[("gary", "nobody")] == [404] * 6
    assert world.im.asked == []


def test_a_file_from_sending_it_to_having_it_brought_in(world):
    async def steps(call, settle):
        r, d = await call(ANN, "GET", "/api/v2/people/ann/imports")
        assert d["can"] and "fresh" not in d                                # the agent is only read when asked
        r, d = await call(ANN, "GET", "/api/v2/people/ann/imports?look=1")
        assert d["can"] and d["fresh"] is True and d["has"] == {"conversations": 0, "brain_commits": 0} and d["upload"] is None and d["job"] is None and d["keep_days"] == 30 and d["max_bytes"] > 0
        r, d = await call(ANN, "POST", "/api/v2/people/ann/imports", data=FILE, csrf=False)
        assert r.status == 403                                              # a change needs the CSRF token
        r, d = await call(ANN, "POST", "/api/v2/people/ann/imports", data=FILE)
        assert r.status == 201 and d["upload"]["bytes"] == len(FILE)        # larger than the app's limit for a body: streamed
        uid = d["upload"]["id"]
        path = ai.folder(world.env) / "ann" / ai.UPLOAD
        assert path.read_bytes() == FILE and oct(path.stat().st_mode & 0o777) == "0o600"
        r, d = await call(ANN, "GET", "/api/v2/people/ann/imports")
        assert d["upload"]["id"] == uid
        for bad in ("", None, 5, "x" * 300):
            r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/open", {"passphrase": bad})
            assert r.status == 400 and d["error"] == "refused", bad
        r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/open", {"passphrase": "not the passphrase"})
        assert r.status == 400 and d["error"] == "wrong_passphrase" and "does not open" in d["message"]
        r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/open", {"passphrase": PASS}, csrf=False)
        assert r.status == 403
        r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/open", {"passphrase": PASS})
        assert r.status == 200 and d["parts"] == [{"name": "brain", "can": True}] and PASS not in json.dumps(d)
        r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/apply", {"passphrase": PASS, "parts": []})
        assert r.status == 409 and d["error"] == "no_parts"
        r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/apply", {"passphrase": "wrong one", "parts": ["brain"]})
        assert r.status == 400 and d["error"] == "wrong_passphrase"
        r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/apply", {"passphrase": PASS, "parts": ["brain"]}, csrf=False)
        assert r.status == 403
        world.im.hold = threading.Event()
        r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/apply", {"passphrase": PASS, "parts": ["brain", "skills"]})
        assert r.status == 202 and d["job"]["state"] == "running" and d["job"]["kind"] == "import"
        r, d = await call(ANN, "GET", "/api/v2/people/ann/imports")
        assert d["job"]["state"] == "running" and not d["can"] and d["job"]["label"] == "Keeping a copy of the agent as it is"
        for method, path, body, data in (("POST", "/api/v2/people/ann/imports", None, FILE),                # one thing at a time for a person
                                         ("POST", f"/api/v2/people/ann/imports/{uid}/open", {"passphrase": PASS}, None),
                                         ("POST", f"/api/v2/people/ann/imports/{uid}/apply", {"passphrase": PASS, "parts": ["brain"]}, None),
                                         ("DELETE", f"/api/v2/people/ann/imports/{uid}", None, None)):
            r, d = await call(GARY, method, path, body, data=data)
            assert r.status == 409 and d["error"] == "busy", path
        world.im.hold.set()
        await settle("ann")
        r, d = await call(ANN, "GET", "/api/v2/people/ann/imports")
        assert d["job"]["state"] == "done" and d["job"]["result"]["copy"]["id"] == COPY and d["upload"] is None and d["can"]
        assert PASS not in json.dumps(d)
    run(world, steps)
    assert world.im.asked == [("apply", "ann", PASS, ["brain", "skills"], False, "ann")]
    assert [a[1] for a in world.audit] == ["agent_import_started", "agent_import_done"]
    assert world.audit[0][2]["metadata"] == {"username": "ann", "parts": ["brain", "skills"], "replace": False}
    assert PASS not in repr(world.audit)                                    # the passphrase is in no log


def test_an_agent_with_things_of_its_own_is_only_replaced_when_told(world):
    world.im.fresh = False

    async def steps(call, settle):
        r, d = await call(GARY, "POST", "/api/v2/people/ann/imports", data=FILE)
        uid = d["upload"]["id"]
        r, d = await call(GARY, "GET", "/api/v2/people/ann/imports?look=1")
        assert d["fresh"] is False and d["has"]["conversations"] == 4
        r, d = await call(GARY, "POST", f"/api/v2/people/ann/imports/{uid}/open", {"passphrase": PASS})
        assert d["needs_replace"] is True
        for replace in (None, False, "true", 1, "yes"):                         # only true itself
            body = {"passphrase": PASS, "parts": ["brain"], **({} if replace is None else {"replace": replace})}
            r, d = await call(GARY, "POST", f"/api/v2/people/ann/imports/{uid}/apply", body)
            assert r.status == 409 and d["error"] == "needs_replace" and "of its own" in d["message"], replace
        assert world.im.asked == [] and world.audit == []
        r, d = await call(GARY, "POST", f"/api/v2/people/ann/imports/{uid}/apply", {"passphrase": PASS, "parts": ["brain"], "replace": True})
        assert r.status == 202
        await settle("ann")
    run(world, steps)
    assert world.im.asked == [("apply", "ann", PASS, ["brain"], True, "gary")]
    assert world.audit[0][2]["metadata"]["replace"] is True


def test_what_is_not_an_agent_file_or_is_too_large_is_not_kept(world, monkeypatch):
    async def steps(call, settle):
        r, d = await call(ANN, "POST", "/api/v2/people/ann/imports", data=b"PK\x03\x04 a zip, not an agent" + b"x" * 4000)
        assert r.status == 400 and d["error"] == "unknown_format"
        r, d = await call(ANN, "POST", "/api/v2/people/ann/imports", data=b"LOG")
        assert r.status == 400 and d["error"] == "unknown_format"
        monkeypatch.setattr(ai, "room", lambda env: 2000)
        r, d = await call(ANN, "POST", "/api/v2/people/ann/imports", data=FILE)
        assert r.status == 413 and d["error"] == "too_big" and "not enough room" in d["message"]

        async def pieces():                                                 # no length said first: stopped as it arrives
            for _ in range(5):
                yield FILE[:1000]
        r, d = await call(ANN, "POST", "/api/v2/people/ann/imports", data=pieces())
        assert r.status == 413
        r, d = await call(GARY, "POST", "/api/v2/people/tom/imports", data=FILE)
        assert r.status == 409 and d["error"] == "no_agent"
        r, d = await call(GARY, "GET", "/api/v2/people/tom/imports?look=1")
        assert not d["can"] and "no agent of their own" in d["why_not"] and "fresh" not in d
    run(world, steps)
    d = ai.folder(world.env) / "ann"
    assert not d.exists() or not list(d.iterdir())


def test_a_file_that_cannot_be_read_and_an_import_that_fails_say_so(world, caplog):
    async def steps(call, settle):
        r, d = await call(ANN, "POST", "/api/v2/people/ann/imports", data=FILE)
        uid = d["upload"]["id"]
        for fail, status, error in ((ax.Damaged(), 400, "damaged"), (ax.UnknownFormat(), 400, "unknown_format"),
                                    (ai.Refused("The file was made by a newer Logos (9.0) than this one (2.0).", "newer"), 409, "newer"),
                                    (RuntimeError(f"boom {PASS}"), 500, "failed")):
            world.im.fail = fail
            r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/open", {"passphrase": PASS})
            assert (r.status, d["error"]) == (status, error) and PASS not in d["message"]
        world.im.fail = None
        r, d = await call(ANN, "POST", "/api/v2/people/ann/imports/0123456789abcdef/open", {"passphrase": PASS})
        assert r.status == 404 and d["error"] == "no_file"
        for fail, said, code in ((ai.Refused("Its brain could not be put back. Nothing was brought in: the agent is as it was.", "rolled_back"),
                                  "the agent is as it was", "rolled_back"), (RuntimeError(f"boom {PASS}"), "It could not be done", "failed")):
            world.im.hold = threading.Event()
            r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/apply", {"passphrase": PASS, "parts": ["brain"]})
            assert r.status == 202
            world.im.fail = fail                                            # after the checks: while it is put back
            world.im.hold.set()
            await settle("ann")
            world.im.fail = None
            r, d = await call(ANN, "GET", "/api/v2/people/ann/imports")
            assert d["job"]["state"] == "failed" and said in d["job"]["error"] and d["job"]["code"] == code and d["can"]
            assert d["upload"]["id"] == uid                                 # the file is kept, to try again
        r, d = await call(ANN, "DELETE", f"/api/v2/people/ann/imports/{uid}", csrf=False)
        assert r.status == 403
        r, d = await call(ANN, "DELETE", f"/api/v2/people/ann/imports/{uid}")
        assert r.status == 200
        r, d = await call(ANN, "GET", "/api/v2/people/ann/imports")
        assert d["upload"] is None
    with caplog.at_level("DEBUG"):
        run(world, steps)
    assert PASS not in caplog.text and PASS not in repr(world.audit)
    assert [a[1] for a in world.audit] == ["agent_import_started", "agent_import_failed"] * 2


def test_putting_the_agent_back_as_it_was(world):
    d = ai.copies_folder(world.env) / "ann" / COPY
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": COPY, "made": 1_800_000_000, "delete_after": 4_000_000_000, "bytes": 10, "why": "import", "complete": True}))

    async def steps(call, settle):
        r, out = await call(ANN, "GET", "/api/v2/people/ann/imports")
        assert out["copies"] == [{"id": COPY, "made": 1_800_000_000, "delete_after": 4_000_000_000, "bytes": 10, "why": "import"}]
        r, out = await call(ANN, "POST", f"/api/v2/people/ann/imports/copies/{COPY}/restore", csrf=False)
        assert r.status == 403
        r, out = await call(BOB, "POST", f"/api/v2/people/ann/imports/copies/{COPY}/restore")
        assert r.status == 403
        r, out = await call(GARY, "POST", f"/api/v2/people/gary/imports/copies/{COPY}/restore")
        assert r.status == 404                                              # a copy is its person's, by its id alone never
        r, out = await call(ANN, "POST", "/api/v2/people/ann/imports/copies/..%2F..%2Fx/restore")
        assert r.status == 404
        r, out = await call(GARY, "POST", f"/api/v2/people/ann/imports/copies/{COPY}/restore")
        assert r.status == 202 and out["job"]["kind"] == "import_put_back"
        await settle("ann")
        r, out = await call(ANN, "GET", "/api/v2/people/ann/imports")
        assert out["job"]["state"] == "done" and out["job"]["result"]["put_back"] == COPY
    run(world, steps)
    assert world.im.asked == [("put_back", "ann", COPY, "gary")]
    assert [a[1] for a in world.audit] == ["agent_import_put_back_started", "agent_import_put_back_done"]


def a_copy(world, username="ann", copy=COPY, made=1_800_000_000):
    d = ai.copies_folder(world.env) / username / copy
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": copy, "made": made, "delete_after": 4_000_000_000, "bytes": 10, "why": "import", "complete": True}))
    (d / "home.tar").write_bytes(b"the agent as it was")
    return d


def test_a_copy_is_deleted_by_its_person_or_whoever_manages_logos(world):
    other = "d" * 16
    d, d2 = a_copy(world), a_copy(world, copy=other, made=1_800_000_100)

    async def steps(call, settle):
        r, out = await call(ANN, "DELETE", f"/api/v2/people/ann/imports/copies/{COPY}", csrf=False)
        assert r.status == 403                                              # a change needs the CSRF token
        for who, target in ((BOB, "ann"), (TOM, "ann"), (ANN, "bob"), (BOB, "nobody")):
            r, out = await call(who, "DELETE", f"/api/v2/people/{target}/imports/copies/{COPY}")
            assert r.status == 403, (who["username"], target)               # not a household admin either
        r, out = await call(GARY, "DELETE", f"/api/v2/people/gary/imports/copies/{COPY}")
        assert r.status == 404                                              # a copy is its person's, by its id alone never
        for bad in ("..%2F..%2Fx", "0123456789abcdef", ".", f"..%2Fann%2F{COPY}"):
            r, out = await call(ANN, "DELETE", f"/api/v2/people/ann/imports/copies/{bad}", plain_ok=True)
            assert r.status == 404, bad
        assert d.is_dir() and d2.is_dir() and world.audit == []
        r, out = await call(ANN, "DELETE", f"/api/v2/people/ann/imports/copies/{COPY}")
        assert r.status == 200 and out == {"ok": True} and not d.exists() and d2.is_dir()
        r, out = await call(ANN, "GET", "/api/v2/people/ann/imports")
        assert [c["id"] for c in out["copies"]] == [other]
        r, out = await call(ANN, "DELETE", f"/api/v2/people/ann/imports/copies/{COPY}")
        assert r.status == 404                                              # once
        r, out = await call(ANN, "POST", f"/api/v2/people/ann/imports/copies/{COPY}/restore")
        assert r.status == 404                                              # and it cannot be put back any more
        r, out = await call(GARY, "DELETE", f"/api/v2/people/ann/imports/copies/{other}")
        assert r.status == 200 and not d2.parent.exists()                   # the last one takes their folder of copies along
    run(world, steps)
    assert [(a[0], a[1], a[2]["metadata"]) for a in world.audit] == [
        ("u-ann", "agent_import_copy_deleted", {"username": "ann", "copy": COPY}),
        ("u-gary", "agent_import_copy_deleted", {"username": "ann", "copy": other})]
    assert world.im.asked == []


def test_no_copy_is_deleted_while_something_is_done_for_them(world):
    d = a_copy(world)

    class Held(FakeImporter):
        def put_back(self, username, copy_id, by="", progress=None):
            self.hold.wait(5)
            return super().put_back(username, copy_id, by, progress)
    world.im = Held(world.env)
    world.im.hold = threading.Event()

    async def steps(call, settle):
        r, out = await call(ANN, "POST", f"/api/v2/people/ann/imports/copies/{COPY}/restore")
        assert r.status == 202
        r, out = await call(ANN, "DELETE", f"/api/v2/people/ann/imports/copies/{COPY}")
        assert r.status == 409 and out["error"] == "busy" and d.is_dir()    # not from under the put back
        world.im.hold.set()
        await settle("ann")
        r, out = await call(ANN, "DELETE", f"/api/v2/people/ann/imports/copies/{COPY}")
        assert r.status == 200 and not d.exists()
    run(world, steps)
    assert [a[1] for a in world.audit] == ["agent_import_put_back_started", "agent_import_put_back_done", "agent_import_copy_deleted"]


def test_while_bringing_in_is_off_copies_are_neither_listed_put_back_nor_deleted(world):
    d = a_copy(world)
    world.im = None                                                         # as without LOGOS_AGENT_IMPORT=1

    async def steps(call, settle):
        seen = []
        for method, path in (("GET", "/api/v2/people/ann/imports"), ("POST", f"/api/v2/people/ann/imports/copies/{COPY}/restore"),
                             ("DELETE", f"/api/v2/people/ann/imports/copies/{COPY}")):
            r, out = await call(ANN, method, path)
            seen.append(r.status)
            assert "copies" not in (out if isinstance(out, dict) else {})
        return seen
    assert run(world, steps) == [503, 404, 404]
    assert d.is_dir() and world.audit == []


def test_the_switch_is_the_environment(monkeypatch):
    app = {"sandbox_backend": None}
    monkeypatch.delenv("LOGOS_AGENT_IMPORT", raising=False)
    assert api._importer(app) is None
    monkeypatch.setenv("LOGOS_AGENT_IMPORT", "0")
    assert api._importer(app) is None


def test_what_exporting_and_bringing_in_write_shows_in_admin_actions():
    """People › Admin actions lists only the actions named in AUDIT_ACTIONS, and the page has words for each."""
    import re
    from pathlib import Path
    from gateway import people as pp
    root = Path(api.__file__).parent
    written = set()
    for name in ("agent_export_api.py", "agent_import_api.py"):
        src = (root / name).read_text()
        written |= set(re.findall(r'"(agent_(?:export|import)_[a-z_]+)"', src))
    kinds = set(re.findall(r'_start\(request, user, "([a-z_]+)"', (root / "agent_import_api.py").read_text()))
    written |= {f"agent_{k}_{end}" for k in kinds for end in ("started", "done", "failed")}
    assert {"agent_export_started", "agent_export_downloaded", "agent_export_deleted", "agent_import_started", "agent_import_done",
            "agent_import_failed", "agent_import_put_back_started", "agent_import_put_back_done", "agent_import_put_back_failed",
            "agent_import_copy_deleted"} <= written
    assert written <= set(pp.AUDIT_ACTIONS), sorted(written - set(pp.AUDIT_ACTIONS))
    page = (root / "ui" / "people.js").read_text()
    assert not [a for a in sorted(written) if not re.search(rf"\b{a}: '", page)]


def test_sending_opening_and_starting_are_rate_limited(world):
    async def steps(call, settle):
        sent = []
        for _ in range(api.UPLOADS_PER_HOUR + 1):
            r, d = await call(ANN, "POST", "/api/v2/people/ann/imports", data=FILE)
            sent.append(r.status)
        uid = ai.upload_of(world.env, "ann")["id"]
        opened = []
        for _ in range(api.OPENS_PER_HOUR + 1):
            r, d = await call(ANN, "POST", f"/api/v2/people/ann/imports/{uid}/open", {"passphrase": "a wrong guess"})
            opened.append(r.status)
        return sent, opened
    sent, opened = run(world, steps)
    assert sent == [201] * api.UPLOADS_PER_HOUR + [429] and opened == [400] * api.OPENS_PER_HOUR + [429]
