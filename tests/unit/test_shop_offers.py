"""gateway/shop_offers.py (the record) and gateway/shop_api.py (the card and the Buy button)."""
import asyncio
import json
import os
import stat

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from gateway import dashboard_api
from gateway import shop_api, shop_offers

OID = "of_" + "a" * 24
URL = "https://example-goods.myshopify.com/buy/4242:1?ucp/version=2026-08-25&attribution/click_id_tag=ab%3Dc&x=%7E"


class Clock:
    t = 1_800_000_000.0

    def __call__(self):
        return self.t


def offer(**more):
    o = {"title": "Example Kettle", "variant_title": "Steel", "variant_id": "gid://shopify/ProductVariant/4242",
         "shop_name": "Example Goods", "shop_domain": "example-goods.myshopify.com", "price_minor": 2499, "currency": "GBP",
         "delivery_minor": 395, "delivery_by": "2026-12-18", "warning": "", "available": True, "stale": False,
         "checked_at": Clock.t, "agent": "gary", "made_at": Clock.t, "link": "checkout"}
    o.update(more)
    return o


@pytest.fixture(autouse=True)
def no_checks():
    saved = list(shop_offers.CHECKS)
    shop_offers.CHECKS.clear()
    yield
    shop_offers.CHECKS[:] = saved


def test_the_file_is_private(tmp_path):
    folder = tmp_path / "people"
    s = shop_offers.Offers(shop_offers.path_for({"LOGOS_PEOPLE_DIR": str(folder)}))
    assert stat.S_IMODE(os.stat(folder / "shopping.db").st_mode) == 0o600
    assert stat.S_IMODE(os.stat(folder).st_mode) == 0o700
    assert s.get("x") is None


def test_put_get_opened_prune_and_no_address(tmp_path):
    clock = Clock()
    s = shop_offers.Offers(tmp_path / "s.db", clock)
    s.put(OID, offer())
    row = s.get(OID)
    assert row["title"] == "Example Kettle" and row["link_kind"] == "checkout" and row["opened_at"] is None
    first = row["shown_at"]
    clock.t += 60
    s.put(OID, offer(price_minor=2199))
    assert s.get(OID)["shown_at"] == first and s.get(OID)["price_minor"] == 2199
    s.opened(OID, "alex")
    assert (s.get(OID)["opened_by"], s.get(OID)["opened_at"]) == ("alex", clock.t)
    assert "http" not in (tmp_path / "s.db").read_bytes().decode("latin-1")
    clock.t += 31 * 86400
    assert s.prune() == 1 and s.get(OID) is None


def test_a_check_holds_the_button_back(tmp_path):
    s = shop_offers.Offers(tmp_path / "s.db")
    shop_offers.CHECKS.append(lambda o, who: "Over this month's budget." if who == "alex" else None)
    assert s.may_buy({}, "alex") == "Over this month's budget." and s.may_buy({}, "sam") == ""


class Reader:
    """A fake web reader on the REST port."""

    def __init__(self):
        self.offers, self.checkout, self.calls, self.down = {OID: offer()}, (200, {"url": URL}), [], False

    async def get(self, request):
        self.calls.append(("GET", request.match_info["id"], request.headers.get("Authorization")))
        o = self.offers.get(request.match_info["id"])
        return web.json_response(o, status=200) if o else web.json_response({"error": "no"}, status=404)

    async def post(self, request):
        self.calls.append(("POST", request.match_info["id"]))
        return web.json_response(self.checkout[1], status=self.checkout[0])


def run(tmp_path, steps, visible=("gary",), reader=None):
    reader = reader or Reader()
    results = []

    async def main():
        rs = web.Application()
        rs.router.add_get("/offer/{id}", reader.get)
        rs.router.add_post("/offer/{id}/checkout", reader.post)
        async with TestServer(rs) as rsrv:
            app = web.Application()
            app["shop_reader"] = (str(rsrv.make_url("/offer")), "tok")
            app["shop_offers"] = shop_offers.Offers(tmp_path / "s.db")
            shop_api.register(app)
            async with TestClient(TestServer(app)) as c:
                for step in steps:
                    results.append(await step(c, app))
    orig = (dashboard_api._user, dashboard_api._visible_agents)

    async def vis(request, username):
        return {n: {} for n in visible}
    dashboard_api._user = lambda request: {"id": "1", "username": "alex", "role": "user"}
    dashboard_api._visible_agents = vis
    try:
        asyncio.run(main())
    finally:
        dashboard_api._user, dashboard_api._visible_agents = orig
    return results, reader


def test_the_card_is_the_readers_record_and_is_kept(tmp_path):
    async def step(c, app):
        r = await c.get(f"/api/v2/shop/offers/{OID}")
        return r.status, await r.json()
    (status, body), = run(tmp_path, [step])[0]
    assert status == 200
    assert body["name"] == "Example Kettle" and body["price"] == "£24.99" and body["shop"] == "Example Goods"
    assert body["delivery"] == "Delivery £3.95 · by Fri 18 Dec" and body["buy"] is True and body["link"] == "checkout"
    assert "http" not in json.dumps(body)
    assert shop_offers.Offers(tmp_path / "s.db").get(OID)["title"] == "Example Kettle"


def test_a_user_who_cannot_see_the_agent_gets_404_and_no_checkout(tmp_path):
    async def card(c, app):
        return (await c.get(f"/api/v2/shop/offers/{OID}")).status

    async def go(c, app):
        return (await c.get(f"/shop/go/{OID}", allow_redirects=False)).status
    (a, b), reader = run(tmp_path, [card, go], visible=("robin",))
    assert (a, b) == (404, 404) and not any(c[0] == "POST" for c in reader.calls)


def test_sold_out_has_no_buy_and_a_hold_shows_its_text(tmp_path):
    async def sold(c, app):
        return await (await c.get(f"/api/v2/shop/offers/{OID}")).json()
    reader = Reader()
    reader.offers[OID] = offer(available=False)
    (body,), _ = run(tmp_path, [sold], reader=reader)
    assert body["available"] is False and body["buy"] is False
    shop_offers.CHECKS.append(lambda o, who: "Over budget.")
    (body,), _ = run(tmp_path, [sold])
    assert body["held"] == "Over budget." and body["buy"] is False


def test_expired_offer_with_a_row_is_expired_and_without_is_404(tmp_path):
    async def see(c, app):
        r = await c.get(f"/api/v2/shop/offers/{OID}")
        return r.status, await r.json()
    reader = Reader()
    (first,), _ = run(tmp_path, [see], reader=reader)
    reader.offers.clear()
    (second,), _ = run(tmp_path, [see], reader=reader)
    assert second == (200, {"expired": True})
    (third,), _ = run(tmp_path / "fresh", [see], reader=reader)
    assert third[0] == 404


def test_go_redirects_unchanged_with_no_referrer_and_records_opened(tmp_path):
    async def go(c, app):
        r = await c.get(f"/shop/go/{OID}", allow_redirects=False)
        return r.status, r.headers.get("Location"), r.headers.get("Referrer-Policy"), r.headers.get("Cache-Control")
    (res,), reader = run(tmp_path, [go])
    assert res == (302, URL, "no-referrer", "no-store")
    row = shop_offers.Offers(tmp_path / "s.db").get(OID)
    assert row["opened_by"] == "alex" and row["opened_at"]


def test_go_when_the_reader_is_down_or_busy(tmp_path):
    async def go(c, app):
        r = await c.get(f"/shop/go/{OID}", allow_redirects=False)
        return r.status, await r.text()
    reader = Reader()
    reader.checkout = (429, {"retry_after": 90})
    (res,), _ = run(tmp_path, [go], reader=reader)
    assert res[0] == 429 and "busy" in res[1]

    async def dead(c, app):
        app["shop_reader"] = ("http://127.0.0.1:1/offer", "tok")
        app["shop_offers"].get = lambda oid: None             # no row kept: the reader must be asked
        r = await c.get(f"/shop/go/{OID}", allow_redirects=False)
        return r.status, await r.text()
    (res,), _ = run(tmp_path / "x", [dead])
    assert res[0] == 503 and "could not be reached" in res[1]


def test_go_held_does_not_open(tmp_path):
    shop_offers.CHECKS.append(lambda o, who: "Over budget.")

    async def go(c, app):
        return (await c.get(f"/shop/go/{OID}", allow_redirects=False)).status
    (status,), reader = run(tmp_path, [go])
    assert status == 409 and not any(c[0] == "POST" for c in reader.calls)


def test_bad_ids_are_not_found(tmp_path):
    async def step(c, app):
        return (await c.get("/api/v2/shop/offers/of_short")).status, (await c.get("/shop/go/of_short", allow_redirects=False)).status
    assert run(tmp_path, [step])[0] == [(404, 404)]


def test_the_apps_buy_button_gets_the_address_as_json_and_records_opened(tmp_path):
    # 12 Dec: on Android the installed app kept /shop/go inside itself and reloaded Logos; the button now asks for the
    # address and opens the shop itself.
    async def open_(c, app):
        r = await c.post(f"/api/v2/shop/offers/{OID}/open")
        return r.status, await r.json(), r.headers.get("Cache-Control")
    (res,), _ = run(tmp_path, [open_])
    assert res == (200, {"url": URL}, "no-store")
    assert shop_offers.Offers(tmp_path / "s.db").get(OID)["opened_by"] == "alex"


def test_the_apps_buy_button_says_why_not(tmp_path):
    async def open_(c, app):
        r = await c.post(f"/api/v2/shop/offers/{OID}/open")
        return r.status, await r.json()
    reader = Reader()
    reader.checkout = (429, {"retry_after": 90})
    (res,), _ = run(tmp_path, [open_], reader=reader)
    assert res[0] == 429 and "busy" in res[1]["error"] and "url" not in res[1]

    async def bad(c, app):
        return (await c.post("/api/v2/shop/offers/of_short/open")).status
    assert run(tmp_path / "y", [bad])[0] == [404]
