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


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 20
PAGE = "https://example-goods.myshopify.com/products/kettle?variant=4247&_gsid=zz"
DETAIL = {"name": "Example Kettle", "shop": "Example Goods", "images": [{"n": 0, "alt": "Front"}, {"n": 1, "alt": "Side"}],
          "description": "A kettle.", "features": ["Boils fast"], "rating": {"value": 4.8, "count": 40, "scale_max": 5},
          "options": [{"name": "Color", "values": [{"label": "Cream", "available": True}]}], "warnings": [], "page": True,
          "variant": {"key": "4242", "options": [{"name": "Color", "label": "Cream"}], "price_minor": 2499, "list_minor": 2999,
                      "currency": "GBP", "available": True, "running_low": True, "delivery_minor": 0, "delivery_by": "",
                      "image": 1, "link": "checkout", "checked_at": 1_800_000_000.0, "stale": False},
          "agent": "gary", "made_at": 1_800_000_000.0}
CHOSEN = {"variant": {**DETAIL["variant"], "key": "4247", "price_minor": 2999, "list_minor": None, "available": False,
                      "options": [{"name": "Color", "label": "Matte Black"}]},
          "selected": [{"name": "Color", "label": "Matte Black"}], "options": DETAIL["options"]}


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
        self.bodies, self.detail_status, self.detail_body = [], 200, DETAIL
        self.choose_body, self.img_body = (200, CHOSEN), ("image/png", PNG)

    async def get(self, request):
        self.calls.append(("GET", request.match_info["id"], request.headers.get("Authorization")))
        o = self.offers.get(request.match_info["id"])
        return web.json_response(o, status=200) if o else web.json_response({"error": "no"}, status=404)

    async def post(self, request):
        self.calls.append(("POST", request.match_info["id"]))
        self.bodies.append(await request.json() if request.can_read_body else None)
        return web.json_response(self.checkout[1], status=self.checkout[0])

    async def detail(self, request):
        self.calls.append(("DETAIL", request.match_info["id"]))
        return web.json_response(self.detail_body, status=self.detail_status)

    async def choose(self, request):
        self.calls.append(("CHOOSE", request.match_info["id"]))
        self.bodies.append(await request.json())
        return web.json_response(self.choose_body[1], status=self.choose_body[0])

    async def img(self, request):
        self.calls.append(("IMG", request.match_info["id"], request.match_info["n"], request.query.get("w")))
        return web.Response(body=self.img_body[1], content_type=self.img_body[0])


def run(tmp_path, steps, visible=("gary",), reader=None, csrf=True):
    reader = reader or Reader()
    results = []

    async def main():
        rs = web.Application()
        rs.router.add_get("/offer/{id}", reader.get)
        rs.router.add_post("/offer/{id}/checkout", reader.post)
        rs.router.add_get("/offer/{id}/detail", reader.detail)
        rs.router.add_post("/offer/{id}/choose", reader.choose)
        rs.router.add_get("/offer/{id}/img/{n}", reader.img)
        async with TestServer(rs) as rsrv:
            app = web.Application()
            app["shop_reader"] = (str(rsrv.make_url("/offer")), "tok")
            app["shop_offers"] = shop_offers.Offers(tmp_path / "s.db")
            shop_api.register(app)
            kw = {"headers": {"X-CSRF-Token": "t"}, "cookies": {"csrf_token": "t"}} if csrf else {}
            async with TestClient(TestServer(app), **kw) as c:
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


def test_the_card_has_a_picture_rating_choices_and_free_delivery(tmp_path):
    reader = Reader()
    reader.offers[OID] = offer(thumb=True, image=0, rating={"value": 4.8, "count": 40, "scale_max": 5}, list_minor=2999,
                               choices=[{"name": "Color", "count": 2}], running_low=True, delivery_minor=0, delivery_by="")

    async def step(c, app):
        return await (await c.get(f"/api/v2/shop/offers/{OID}")).json()
    (body,), _ = run(tmp_path, [step], reader=reader)
    assert body["thumb"] is True and body["image"] == 0 and body["rating"] == "4.8 ★ (40)" and body["list_price"] == "£29.99"
    assert body["choices"] == "2 colours" and body["running_low"] is True and body["delivery"] == "Free delivery"
    assert shop_api._choices_text([{"name": "Pattern", "count": 3}]) == "3 choices"
    assert shop_api._choices_text([{"name": "Size", "count": 1}, {"name": "Size", "count": 4}]) == "4 sizes"
    assert shop_api._choices_text([]) == "" and shop_api._rating_text(None) == ""


def test_detail_maps_the_sheet_and_keeps_the_row(tmp_path):
    async def step(c, app):
        r = await c.get(f"/api/v2/shop/offers/{OID}/detail")
        return r.status, await r.json()
    (res,), reader = run(tmp_path, [step])
    status, body = res
    assert status == 200 and body["name"] == "Example Kettle" and body["page"] is True and body["held"] == ""
    assert body["images"] == [{"src": f"/api/v2/shop/offers/{OID}/img/0", "alt": "Front"},
                              {"src": f"/api/v2/shop/offers/{OID}/img/1", "alt": "Side"}]
    assert body["rating"]["text"] == "4.8 ★ (40)" and body["features"] == ["Boils fast"] and body["options"]
    assert body["variant"] == {"key": "4242", "label": "Cream", "options": [{"name": "Color", "label": "Cream"}], "price": "£24.99", "list_price": "£29.99", "available": True,
                               "running_low": True, "delivery": "Free delivery", "image": 1, "buy": True, "link": "checkout",
                               "stale": False, "checked": body["variant"]["checked"]}
    assert "http" not in json.dumps(body)
    assert shop_offers.Offers(tmp_path / "s.db").get(OID)["title"] == "Example Kettle"


def test_detail_of_an_expired_offer_is_expired_and_a_hold_stops_buy(tmp_path):
    async def step(c, app):
        r = await c.get(f"/api/v2/shop/offers/{OID}/detail")
        return r.status, await r.json()
    reader = Reader()
    reader.detail_status, reader.detail_body = 404, {"error": "no such offer"}
    (res,), _ = run(tmp_path, [step], reader=reader)
    assert res == (200, {"expired": True})
    shop_offers.CHECKS.append(lambda o, who: "Over budget.")
    (res,), _ = run(tmp_path / "h", [step])
    assert res[1]["held"] == "Over budget." and res[1]["variant"]["buy"] is False


def test_choose_maps_the_variant_and_checks_the_body(tmp_path):
    async def good(c, app):
        r = await c.post(f"/api/v2/shop/offers/{OID}/choose", json={"selected": [{"name": "Color", "label": "Matte Black"}]})
        return r.status, await r.json()

    async def bad(c, app):
        out = []
        for body in ({"selected": "x"}, {"selected": [{"name": "a", "label": 1}]}, {"selected": [{"name": "a", "label": "b"}] * 4},
                     {"selected": [{"name": "a" * 81, "label": "b"}]}, {}):
            r = await c.post(f"/api/v2/shop/offers/{OID}/choose", json=body)
            out.append((r.status, (await r.json())["error"]))
        r = await c.post(f"/api/v2/shop/offers/{OID}/choose", data=b"{no")
        out.append(r.status)
        return out
    (a, b), reader = run(tmp_path, [good, bad])
    assert a[0] == 200 and a[1]["variant"]["key"] == "4247" and a[1]["variant"]["price"] == "£29.99"
    assert a[1]["variant"]["available"] is False and a[1]["variant"]["buy"] is False and a[1]["variant"]["label"] == "Matte Black"
    assert b == [(400, "That choice is not available.")] * 5 + [400]
    assert reader.bodies == [{"selected": [{"name": "Color", "label": "Matte Black"}]}]


@pytest.mark.parametrize("code, want", [(400, "That choice is not available."), (429, "The shop is busy. Try again in a few minutes.")])
def test_choose_says_why_not(tmp_path, code, want):
    reader = Reader()
    reader.choose_body = (code, {"error": "x"})

    async def step(c, app):
        r = await c.post(f"/api/v2/shop/offers/{OID}/choose", json={"selected": []})
        return r.status, (await r.json())["error"]
    assert run(tmp_path, [step], reader=reader)[0] == [(code, want)]


def test_choose_needs_the_csrf_token(tmp_path):
    async def step(c, app):
        return (await c.post(f"/api/v2/shop/offers/{OID}/choose", json={"selected": []})).status
    (status,), reader = run(tmp_path, [step], csrf=False)
    assert status == 403 and not any(c[0] == "CHOOSE" for c in reader.calls)


def test_the_picture_goes_through_with_safe_headers(tmp_path):
    async def step(c, app):
        r = await c.get(f"/api/v2/shop/offers/{OID}/img/1?w=160")
        return r.status, r.headers, await r.read()
    (res,), reader = run(tmp_path, [step])
    status, h, data = res
    assert status == 200 and data == PNG and h["Content-Type"] == "image/png"
    assert h["X-Content-Type-Options"] == "nosniff" and h["Content-Security-Policy"] == "default-src 'none'; sandbox"
    assert h["Content-Disposition"] == "inline" and h["Referrer-Policy"] == "no-referrer"
    assert h["Cache-Control"] == "private, max-age=86400"
    assert ("IMG", OID, "1", "160") in reader.calls


def test_a_picture_that_is_not_one_is_404_and_so_are_bad_numbers_and_widths(tmp_path):
    reader = Reader()
    reader.img_body = ("image/svg+xml", b"<svg onload=alert(1)></svg>")

    async def svg(c, app):
        return (await c.get(f"/api/v2/shop/offers/{OID}/img/0")).status
    assert run(tmp_path, [svg], reader=reader)[0] == [404]

    async def bad(c, app):
        return [(await c.get(f"/api/v2/shop/offers/{OID}/img/{p}")).status for p in ("6", "x", "0?w=100", "0?w=abc", "-1")]
    (got,), reader = run(tmp_path / "b", [bad])
    assert got == [404] * 5 and not any(c[0] == "IMG" for c in reader.calls)


def test_a_user_who_cannot_see_the_agent_gets_404_on_the_whole_sheet(tmp_path):
    async def step(c, app):
        return [(await c.get(f"/api/v2/shop/offers/{OID}/detail")).status,
                (await c.post(f"/api/v2/shop/offers/{OID}/choose", json={"selected": []})).status,
                (await c.get(f"/api/v2/shop/offers/{OID}/img/0")).status,
                (await c.post(f"/api/v2/shop/offers/{OID}/open", json={"variant": "4247", "to": "page"})).status]
    (got,), reader = run(tmp_path, [step], visible=("robin",))
    assert got == [404] * 4 and not any(c[0] in ("DETAIL", "CHOOSE", "IMG", "POST") for c in reader.calls)


def test_open_forwards_the_variant_and_kind_and_records_them(tmp_path):
    async def page(c, app):
        r = await c.post(f"/api/v2/shop/offers/{OID}/open", json={"variant": "123", "to": "page"})
        return r.status, await r.json()
    (res,), reader = run(tmp_path, [page])
    assert res == (200, {"url": URL}) and reader.bodies == [{"variant": "123", "to": "page"}]
    row = shop_offers.Offers(tmp_path / "s.db").get(OID)
    assert (row["opened_variant"], row["opened_kind"], row["opened_by"]) == ("123", "page", "alex")

    async def plain(c, app):
        return (await c.post(f"/api/v2/shop/offers/{OID}/open")).status
    (st,), reader = run(tmp_path / "p", [plain])
    assert st == 200 and reader.bodies == [None]
    row = shop_offers.Offers(tmp_path / "p" / "s.db").get(OID)
    assert (row["opened_variant"], row["opened_kind"]) == ("", "checkout")


def test_open_with_a_bad_body_is_400(tmp_path):
    async def step(c, app):
        out = []
        for body in ({"variant": "abc"}, {"variant": 5}, {"to": "elsewhere"}, [1]):
            out.append((await c.post(f"/api/v2/shop/offers/{OID}/open", json=body)).status)
        out.append((await c.post(f"/api/v2/shop/offers/{OID}/open", data=b"{no")).status)
        return out
    (got,), reader = run(tmp_path, [step])
    assert got == [400] * 5 and not any(c[0] == "POST" for c in reader.calls)


def test_a_hold_stops_checkout_but_not_the_shops_page(tmp_path):
    shop_offers.CHECKS.append(lambda o, who: "Over budget.")

    async def step(c, app):
        return [(await c.post(f"/api/v2/shop/offers/{OID}/open", json={"to": "checkout"})).status,
                (await c.post(f"/api/v2/shop/offers/{OID}/open", json={"to": "page"})).status]
    (got,), reader = run(tmp_path, [step])
    assert got == [409, 200] and reader.bodies == [{"to": "page"}]


def test_the_two_new_columns_are_added_to_an_old_file(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.execute(shop_offers.SCHEMA.replace(", opened_variant text, opened_kind text", ""))
    db.execute("insert into offers (id, made_at) values ('of_x', 1.0)")
    db.commit()
    db.close()
    s = shop_offers.Offers(path, lambda: 2.0)
    assert s.get("of_x")["opened_variant"] is None
    s.opened("of_x", "alex", "77", "page")
    assert (s.get("of_x")["opened_variant"], s.get("of_x")["opened_kind"]) == ("77", "page")
    assert "opened_variant" in shop_offers.COLUMNS and "opened_kind" in shop_offers.COLUMNS


# ── 13 Dec: choices words, the variant's name, policy buttons ─────────────────────────────────────────────────
@pytest.mark.parametrize("name, want", [("Ring size", "13 sizes"), ("SIZE", "13 sizes"), ("Size (UK)", "13 sizes"),
                                        ("Colour", "13 colours"), ("Color", "13 colours"), ("Metal colour", "13 colours"),
                                        ("Material", "13 materials"), ("Frame material", "13 materials"),
                                        ("Pattern", "13 choices"), ("", "13 choices")])
def test_choices_words_follow_the_option_name(name, want):
    assert shop_api._choices_text([{"name": name, "count": 13}]) == want


def test_the_card_shows_a_variant_only_when_it_adds_something():
    for variant, want in (("Large Smoky Topaz Ring", ""), ("large smoky topaz ring ", ""), ("Default Title", ""), ("", ""), ("Size 13", "Size 13")):
        c = shop_api.card(offer(title="Large Smoky Topaz Ring", variant_title=variant), "")
        assert c["variant"] == want and c["name"] == "Large Smoky Topaz Ring"


def test_detail_passes_only_known_policy_names(tmp_path):
    reader = Reader()
    reader.detail_body = {**DETAIL, "policies": ["refund_policy", "privacy_policy", "shipping_policy"]}

    async def step(c, app):
        return await (await c.get(f"/api/v2/shop/offers/{OID}/detail")).json()
    (body,), _ = run(tmp_path, [step], reader=reader)
    assert body["policies"] == ["refund_policy", "shipping_policy"] and "http" not in json.dumps(body)


def test_open_a_policy_forwards_the_key_and_does_not_count_as_opening_the_shop(tmp_path):
    async def step(c, app):
        r = await c.post(f"/api/v2/shop/offers/{OID}/open", json={"to": "policy:refund_policy"})
        return r.status, await r.json()
    (res,), reader = run(tmp_path, [step])
    assert res == (200, {"url": URL}) and reader.bodies == [{"to": "policy:refund_policy"}]
    row = shop_offers.Offers(tmp_path / "s.db").get(OID)
    assert row["opened_by"] is None and row["opened_kind"] is None


def test_open_a_policy_is_not_held_back_and_bad_keys_are_400(tmp_path):
    shop_offers.CHECKS.append(lambda o, who: "Over budget.")

    async def step(c, app):
        ok = (await c.post(f"/api/v2/shop/offers/{OID}/open", json={"to": "policy:shipping_policy"})).status
        bad = [(await c.post(f"/api/v2/shop/offers/{OID}/open", json={"to": t})).status
               for t in ("policy:", "policy:privacy_policy", "policy:../x", "policy:refund_policy ", "Policy:refund_policy")]
        return ok, bad
    ((ok, bad),), reader = run(tmp_path, [step])
    assert ok == 200 and bad == [400] * 5 and reader.bodies == [{"to": "policy:shipping_policy"}]
