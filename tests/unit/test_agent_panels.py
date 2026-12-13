"""gateway/agent_panels.py (13 Dec): an agent shows and reads a side panel: its token, a room it has joined, its own offers,
the limits, and nothing of the content in the logs."""
import asyncio
import logging
import types

from aiohttp.test_utils import TestClient, TestServer
from aiohttp import web

from gateway.matrix_host import MatrixError
from gateway import agent_panels as ap, alert_text, panels, panels_api, shop_offers

ROOM, THREAD = "!room:example.org", "$root1"
AGENT_ID = "@gary-agent:example.org"
A, B, C, X = ("of_" + c * 24 for c in "abcd")


class Clock:
    t = 1_800_000_000.0

    def __call__(self):
        return self.t


class Reader:
    """The web reader's memory: what it still knows of an offer, and whose it is."""
    def __init__(self):
        self.has = {A: "gary", B: "gary", C: "gary", X: "bela"}


def run(tmp_path, steps, monkeypatch, members=None, reader=None, offers_known=()):
    monkeypatch.setattr(alert_text, "key", lambda env=None: b"test-key")
    members = [AGENT_ID, "@sam:example.org"] if members is None else members
    reader = reader or Reader()
    results = []

    class W:
        down = False

        @staticmethod
        def agent_login(agent):
            return AGENT_ID, "tok"

        @staticmethod
        def members(token, room):
            if W.down:
                raise OSError("no answer")
            if room != ROOM:
                raise MatrixError("not in that room")
            return list(members)

    class Rt:
        env = {}
        @staticmethod
        def defined():
            return ["gary"]

    store = shop_offers.Offers(tmp_path / "s.db")
    for oid in offers_known:
        store.put(oid, {"agent": "gary", "title": "Example Kettle", "shop_name": "Example Goods", "shop_domain": "goods.example", "price_minor": 1000, "currency": "GBP"})
    from gateway import shop_api

    def fake_ask(app, method, path, body=None):
        oid = path.lstrip("/")
        if oid in reader.has:
            return 200, {"agent": reader.has[oid], "title": "Example Kettle", "shop_name": "Example Goods", "shop_domain": "goods.example",
                         "price_minor": 1000, "currency": "GBP"}
        return 404, {}
    orig = shop_api._ask
    shop_api._ask = fake_ask

    async def main():
        app = web.Application()
        clock = Clock()
        app["panels_store"] = panels.Panels(tmp_path / "p.db", clock)
        app["panels_world"] = W
        app["panels_clock"] = clock
        app["shop_offers"] = store
        app["sandbox_backend"] = types.SimpleNamespace(runtime=Rt)
        ap.register(app)
        async with TestClient(TestServer(app)) as c:
            c.clock = clock
            for step in steps:
                results.append(await step(c, app))
    try:
        asyncio.run(main())
    finally:
        shop_api._ask = orig
    return results


def tok(agent="gary"):
    return ap.token_for(agent, key=b"test-key")


async def post(c, **more):
    body = {"agent": "gary", "token": tok(), "action": "show", "room": ROOM, "thread": "", "kind": "compare", "title": "Kettles",
            "data": {"offers": [{"id": A, "note": "Cheapest"}, {"id": B}], "pick": A}}
    body.update(more)
    r = await c.post(ap.PATH, json=body)
    return r.status, await r.json()


def test_show_makes_a_panel_by_the_agent_and_read_gives_it_back(tmp_path, monkeypatch):
    async def one(c, app):
        status, made = await post(c)
        rd = await post(c, action="read", id=made["id"], kind=None, data=None)
        row = app["panels_store"].get(made["id"])
        return status, made, rd, row
    (status, made, rd, row), = run(tmp_path, [one], monkeypatch)
    assert status == 200 and made["v"] == 1 and made["id"].startswith("pn_") and "Don't repeat" in made["tell"]
    assert rd == (200, {"kind": "compare", "title": "Kettles", "v": 1, "data": {"offers": [{"id": A, "note": "Cheapest"}, {"id": B}], "pick": A}})
    assert row["made_by"] == row["updated_by"] == "gary" and row["agent"] == "gary" and row["room"] == ROOM and row["thread"] == ""


def test_the_thread_is_kept(tmp_path, monkeypatch):
    async def one(c, app):
        _s, made = await post(c, thread=THREAD)
        return app["panels_store"].get(made["id"])["thread"], await post(c, thread="not an event")
    (thread, bad), = run(tmp_path, [one], monkeypatch)
    assert thread == THREAD and bad[0] == 400


def test_a_wrong_or_missing_token_is_refused(tmp_path, monkeypatch):
    async def one(c, app):
        return [(await post(c, token=t))[0] for t in ("", "nope", tok("bela"))] + [(await post(c, agent="bela", token=tok("bela")))[0],
                                                                                    (await post(c, agent="Bad Name"))[0]]
    (out,), = [run(tmp_path, [one], monkeypatch)[0]],
    assert out == [403, 403, 403, 403, 403]


def test_a_room_the_agent_has_not_joined_is_refused(tmp_path, monkeypatch):
    async def one(c, app):
        return (await post(c, room="!other:example.org"))[0], (await post(c))[0], (await post(c, room="no"))[0], (await post(c, room=None))[0]
    (a, b, d, e), = run(tmp_path, [one], monkeypatch)
    assert (a, b, d, e) == (403, 200, 400, 400)
    (x,) = run(tmp_path / "2", [lambda c, app: post(c)], monkeypatch, members=["@sam:example.org"])
    assert x[0] == 403                                       # the agent itself is not among the members



def test_a_chat_server_that_does_not_answer_is_a_503_and_not_kept(tmp_path, monkeypatch):
    async def one(c, app):
        app["panels_world"].down = True
        first = (await post(c))[0]
        app["panels_world"].down = False
        return first, (await post(c))[0]
    (a, b), = run(tmp_path, [one], monkeypatch)
    assert (a, b) == (503, 200)


def test_unknown_foreign_and_known_offers(tmp_path, monkeypatch):
    unknown = "of_" + "e" * 24

    async def one(c, app):
        gone = await post(c, data={"offers": [{"id": A}, {"id": unknown}]})
        foreign = await post(c, data={"offers": [{"id": A}, {"id": X}]})
        notid = await post(c, data={"offers": [{"id": A}, {"id": "https://shop.example/x"}]})
        kept = await post(c, data={"offers": [{"id": C}, {"id": B}]})
        return gone[0], foreign[0], notid[0], kept[0], app["panels_store"].list(ROOM, "")
    (g, f, n, k, rows), = run(tmp_path, [one], monkeypatch, offers_known=(C,))
    assert (g, f, n, k) == (400, 400, 400, 200) and len(rows) == 1


def test_only_compare_and_valid_data(tmp_path, monkeypatch):
    async def one(c, app):
        return [(await post(c, **more))[0] for more in ({"kind": "note"}, {"kind": None}, {"data": {"offers": [{"id": A}]}},
                                                          {"data": {"offers": [{"id": A}, {"id": B}], "x": 1}}, {"title": "t" * 200},
                                                          {"action": "edit"})]
    (out,), = [run(tmp_path, [one], monkeypatch)[0]],
    assert out == [400] * 6


def test_read_is_for_this_agents_own_panel_in_this_room(tmp_path, monkeypatch):
    async def one(c, app):
        row = app["panels_store"].create(ROOM, "", "bela", "compare", "Theirs", {"offers": [{"id": A}, {"id": B}]}, "bela")
        mine = (await post(c))[1]["id"]
        return [(await post(c, action="read", id=i))[0] for i in (row["id"], mine, "pn_" + "0" * 24, "junk", None)]
    (out,), = [run(tmp_path, [one], monkeypatch)[0]],
    assert out == [404, 200, 404, 404, 404]


def test_thirty_writes_a_minute(tmp_path, monkeypatch):
    async def one(c, app):
        got = [(await post(c, title=f"T{i}"))[0] for i in range(31)]
        c.clock.t += 61
        return got, (await post(c))[0]
    ((got, after),) = run(tmp_path, [one], monkeypatch)
    assert got[:30] == [200] * 30 and got[30] == 429 and after == 200


def test_sixty_new_panels_a_day(tmp_path, monkeypatch):
    async def one(c, app):
        out = []
        for i in range(61):
            out.append((await post(c, title=f"T{i}"))[0])
            c.clock.t += 61                                 # slowly enough for the minute limit
        c.clock.t += 86400
        return out, (await post(c))[0]
    ((out, next_day),) = run(tmp_path, [one], monkeypatch)
    assert out[:60] == [200] * 60 and out[60] == 429 and next_day == 200


def test_a_body_over_64_kb_is_refused(tmp_path, monkeypatch):
    async def one(c, app):
        return (await post(c, title="x" * 70000))[0]
    (s,), = [run(tmp_path, [one], monkeypatch)[0]],
    assert s == 413


def test_the_log_holds_the_id_and_kind_never_the_content(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)

    async def one(c, app):
        return (await post(c, title="Secret Kettle Title", data={"offers": [{"id": A, "note": "Private note words"}, {"id": B}]}))[1]
    (made,) = run(tmp_path, [one], monkeypatch)
    text = " ".join(r.getMessage() for r in caplog.records)
    assert made["id"] in text and "compare" in text
    assert "Secret Kettle" not in text and "Private note" not in text and "goods.example" not in text and "Example" not in text


def test_the_reader_is_asked_only_for_what_logos_has_not_kept(tmp_path, monkeypatch):
    async def one(c, app):
        await post(c, data={"offers": [{"id": A}, {"id": B}]})
        return app["shop_offers"].get(A) is not None                   # kept, as the card's first look does
    (kept,) = run(tmp_path, [one], monkeypatch)
    assert kept is True
