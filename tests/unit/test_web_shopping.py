"""gateway/web_service.py find_product: Shopify offers kept in the reader, the card's record and the Buy address."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from gateway import shopify_agent as sa
from gateway import web_service as ws

NOW = 1_800_000_000.0
SHOP = "example-goods.myshopify.com"
BUY = f"https://{SHOP}/buy/4242:1?attribution/click_id_tag=abc%3D&x=1"


def offer(n=0, shop=SHOP, price=2499, **more):
    o = {"title": f"Example Kettle {n}", "variant_title": "Steel", "variant_id": f"gid://shopify/ProductVariant/{4242 + n}",
         "variant_num": str(4242 + n), "shop_name": "Example Goods", "shop_domain": shop, "seller_url": "",
         "price_minor": price, "currency": "GBP", "list_minor": None, "delivery_minor": 395, "delivery_by": "2026-12-18",
         "warning": "", "checkout_url": BUY, "product_url": f"https://{shop}/products/kettle", "available": True,
         "checked_at": NOW}
    o.update(more)
    return o


class FakeShop:
    until = 0.0

    def __init__(self, found=None):
        self.found, self.calls, self.fresh, self.fail, self.continue_url = found or [offer()], [], None, None, f"https://{SHOP}/checkouts/cn/k?key=secret"

    def search(self, query, country, max_minor=None, limit=10):
        self.calls.append(("search", query, country, max_minor))
        if self.fail:
            raise self.fail
        return list(self.found)

    def lookup(self, ids, country):
        self.calls.append(("lookup", tuple(ids)))
        if self.fail:
            raise self.fail
        return {i: self.fresh for i in ids if self.fresh}

    def checkout(self, shop, variant, country, seller_url=""):
        self.calls.append(("checkout", shop, variant))
        if self.fail:
            raise self.fail
        return self.continue_url


def make(found=None, agents=None, shop=True, names=("Béla",)):
    logs = []
    s = ws.Service("http://logos-searxng:8080", agents or {"gary": {"token": "tg"}, "robin": {"token": "tr", "shopping": "none"},
                                                           "sam": {"token": "ts", "web": "none"}, "house": {"token": "th"}},
                   ws.Filter(list(names)), fetch=lambda u: {}, log=logs.append)
    s.country, s.never_pages, s.logs = "GB", {"house"}, logs
    s.t = [NOW]
    s.clock = lambda: s.t[0]
    s.gate.clock = s.clock
    if shop:
        s.shop, s.shop_token = FakeShop(found), "shoptoken"
    return s


def test_options_have_cards_and_no_addresses():
    s = make([offer(0), offer(1), offer(2), offer(3, shop="other.myshopify.com")])
    out = s.find_product("gary", {"query": "kettle", "max_price": 25})
    assert s.shop.calls == [("search", "kettle", "GB", 2500)]
    assert len(out["options"]) == 3 and out["more"] is True
    shops = [o["shop"] for o in out["options"]]
    assert shops == ["Example Goods"] * 3
    first = out["options"][0]
    assert first["price"] == "£24.99" and first["delivery"] == "£3.95, by Fri 18 Dec"
    assert first["markdown"].startswith("[Buy Example Kettle 0 (Steel)](#/buy/of_") and first["markdown"].endswith(")")
    assert "http" not in json.dumps(out) and "Not bought" in out["note"]


def test_at_most_two_from_one_shop():
    s = make([offer(0), offer(1), offer(2), offer(3, shop="other.myshopify.com")])
    # the third from the same shop is skipped, the fourth (another shop) is used
    out = s.find_product("gary", {"query": "kettle"})
    assert len(out["options"]) == 3
    assert len({o["name"] for o in out["options"]}) == 3
    assert [v["shop_domain"] for v in s.offers.values()].count(SHOP) == 2


def test_delivery_unknown_says_so():
    s = make([offer(delivery_minor=None, delivery_by="")])
    assert s.find_product("gary", {"query": "kettle"})["options"][0]["delivery"] == "shown at checkout"


@pytest.mark.parametrize("query", ["kettle for Béla", "kettle for SW1A 1AA", "kettle ann@example.org"])
def test_the_filter_refuses_before_shopify(query):
    s = make()
    with pytest.raises(ws.Refused):
        s.find_product("gary", {"query": query})
    assert s.shop.calls == []


@pytest.mark.parametrize("args", [{"query": "k"}, {}, {"query": "kettle", "max_price": 0}, {"query": "kettle", "max_price": "lots"},
                                  {"query": "kettle", "max_price": 99999}])
def test_bad_arguments(args):
    s = make()
    with pytest.raises(ws.Refused):
        s.find_product("gary", args)
    assert s.shop.calls == []


def test_refusals_by_permission():
    s = make()
    for agent, word in (("sam", "turned off for you in Settings"), ("robin", "Settings"), ("house", "not open"), ("nobody", "not open")):
        with pytest.raises(ws.Refused, match=word):
            s.find_product(agent, {"query": "kettle"})
    with pytest.raises(ws.Refused, match="not set up"):
        make(shop=False).find_product("gary", {"query": "kettle"})


def test_shop_searches_are_counted_and_capped():
    s = make()
    for _ in range(20):
        s.find_product("gary", {"query": "kettle"})
    with pytest.raises(ws.Refused, match="shop searches"):
        s.find_product("gary", {"query": "kettle"})
    s.t[0] += 700
    s.find_product("gary", {"query": "kettle"})
    assert s.gate._times[("gary", "search")] and s.gate._times[("gary", "shop")]


def test_busy_and_down_have_words_and_the_query_is_never_logged():
    s = make()
    s.shop.fail = sa.Busy(300)
    with pytest.raises(ws.Refused, match="slow down; try again in 5 minutes"):
        s.find_product("gary", {"query": "secret kettle words"})
    s.shop.fail = sa.Down("x")
    with pytest.raises(ws.Refused, match="did not answer"):
        s.find_product("gary", {"query": "secret kettle words"})
    s.shop.fail, s.shop.until = None, NOW + 120
    with pytest.raises(ws.Refused, match="in 2 minutes"):
        s.find_product("gary", {"query": "secret kettle words"})
    assert not any("secret" in m or "kettle" in m for m in s.logs)


def test_tools_for_order_and_exclusions():
    s = make()
    names = lambda a: [t["name"] for t in s.tools_for(True, a)]
    assert names("gary").index("find_product") == names("gary").index("find_table") + 1
    assert "find_product" not in names("robin") and "find_table" in names("robin")
    assert "find_product" not in names("house") and "find_product" not in names("sam") and "find_table" not in names("sam")
    assert "find_product" not in [t["name"] for t in make(shop=False).tools_for(True, "gary")]
    assert "find_product" not in [t["name"] for t in s.tools_for(False, "gary")]


def test_handle_rpc_gives_the_permissions_wording():
    s = make()
    r = ws.handle_rpc(s, "robin", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "find_product", "arguments": {"query": "kettle"}}})
    assert r["result"]["isError"] and "Settings › Permissions" in r["result"]["content"][0]["text"]
    r = ws.handle_rpc(s, "gary", {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                  "params": {"name": "find_product", "arguments": {"query": "kettle"}}})
    assert "options" in json.loads(r["result"]["content"][0]["text"])
    assert s.logs[-1] == "gary find_product: 1 options"


def one(s):
    s.find_product("gary", {"query": "kettle"})
    return next(iter(s.offers))


def test_offer_has_no_address_and_refreshes_after_600_s_only():
    s = make()
    oid = one(s)
    o = s.offer(oid)
    assert o["price_minor"] == 2499 and o["link"] == "checkout" and not o["stale"] and "http" not in json.dumps(o)
    s.t[0] += 500
    s.offer(oid)
    assert [c[0] for c in s.shop.calls] == ["search"]
    s.t[0] += 200
    s.shop.fresh = offer(price=2199, checked_at=s.t[0])
    assert s.offer(oid)["price_minor"] == 2199
    s.offer(oid)
    assert [c[0] for c in s.shop.calls] == ["search", "lookup"]


def test_a_failed_refresh_is_stale_and_not_repeated_for_ten_minutes():
    s = make()
    oid = one(s)
    s.t[0] += 700
    s.shop.fail = sa.Down("x")
    assert s.offer(oid)["stale"] is True
    s.offer(oid)
    assert [c[0] for c in s.shop.calls].count("lookup") == 1


def test_gone_from_lookup_is_sold_out():
    s = make()
    oid = one(s)
    s.t[0] += 700
    assert s.offer(oid)["available"] is False


def test_unknown_and_expired_offers():
    s = make()
    oid = one(s)
    assert s.offer("of_" + "0" * 24) is None and s.offer("x") is None
    s.t[0] += ws.OFFER_TTL + 1
    assert s.offer(oid) is None
    with pytest.raises(KeyError):
        s.checkout_for(oid)


def test_checkout_prefers_the_result_address_unchanged():
    s = make()
    oid = one(s)
    assert s.checkout_for(oid) == BUY and ("checkout", SHOP, "gid://shopify/ProductVariant/4242") not in s.shop.calls


def test_checkout_falls_to_create_checkout_once_then_the_product_page():
    s = make([offer(checkout_url="")])
    oid = one(s)
    assert s.checkout_for(oid) == s.shop.continue_url
    assert s.checkout_for(oid) == s.shop.continue_url
    assert [c[0] for c in s.shop.calls].count("checkout") == 1
    s.t[0] += 700
    s.shop.fail = sa.Down("x")
    assert s.checkout_for(oid) == f"https://{SHOP}/products/kettle"
    assert s.checkout_for(oid) == f"https://{SHOP}/products/kettle"
    assert [c[0] for c in s.shop.calls].count("checkout") == 2
    assert not any("secret" in m or "checkouts" in m for m in s.logs)


def test_busy_checkout_raises():
    s = make([offer(checkout_url="")])
    oid = one(s)
    s.shop.fail = sa.Busy(90)
    with pytest.raises(sa.Busy):
        s.checkout_for(oid)


@pytest.mark.parametrize("url", [f"https://{SHOP}/cart/1:1", f"https://{SHOP}/buy/1:1", "https://example.org/checkouts/cn/x",
                                 f"https://{SHOP}/products.json"])
def test_read_page_refuses_shop_carts(url):
    s = make()
    s.pages = object()
    with pytest.raises(ws.Refused, match="find_product"):
        s.read_page("gary", url, "what")


@pytest.fixture
def rest():
    s = make([offer(checkout_url="")])
    server = ThreadingHTTPServer(("127.0.0.1", 0), ws.make_weather_handler(s))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def call(path, token="shoptoken", post=False):
        req = urllib.request.Request(base + path, data=b"" if post else None, method="POST" if post else "GET",
                                     headers={"Authorization": f"Bearer {token}"} if token else {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    yield s, call
    server.shutdown()


def test_rest_needs_the_shop_token(rest):
    s, call = rest
    oid = one(s)
    assert call(f"/offer/{oid}", token="")[0] == 401 and call(f"/offer/{oid}", token="tg")[0] == 401
    assert call(f"/offer/{oid}/checkout", token="tg", post=True)[0] == 401
    assert call("/offer/of_" + "1" * 24)[0] == 404
    code, body = call(f"/offer/{oid}")
    assert code == 200 and body["title"] == "Example Kettle 0" and "url" not in json.dumps(body)
    code, body = call(f"/offer/{oid}/checkout", post=True)
    assert code == 200 and body == {"url": s.shop.continue_url}
    assert call("/offer/of_" + "1" * 24 + "/checkout", post=True)[0] == 404


def test_rest_checkout_busy_is_429_and_down_is_the_product_page(rest):
    s, call = rest
    oid = one(s)
    s.shop.fail = sa.Busy(90)
    assert call(f"/offer/{oid}/checkout", post=True) == (429, {"error": "slow down", "retry_after": 90})


def test_rest_status_says_the_route_and_the_problem(rest):
    s, call = rest
    s.shop.route = lambda: "keyed Catalog API"
    s.shop.current_problem = lambda: "profile"
    assert call("/offer-status", token="tg")[0] == 401
    assert call("/offer-status") == (200, {"route": "keyed Catalog API", "problem": "profile"})
