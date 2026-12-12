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

    def get_product(self, product_id, country, selected=None, preferences=None):
        self.calls.append(("get_product", product_id, selected, preferences))
        if self.fail:
            raise self.fail
        return self.product(selected)

    product = staticmethod(lambda selected: {})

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
    s.warm_images = False                       # no background fetches unless a test asks for them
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
    assert first["markdown"].startswith("[Example Kettle 0 (Steel)](#/buy/of_") and first["markdown"].endswith(")")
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

    def call(path, token="shoptoken", post=False, raw=False):
        data = None if not post else (post if isinstance(post, bytes) else (json.dumps(post).encode() if post is not True else b""))
        req = urllib.request.Request(base + path, data=data, method="POST" if post else "GET",
                                     headers={"Authorization": f"Bearer {token}"} if token else {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                body = r.read()
                return (r.status, r.headers["Content-Type"], body) if raw else (r.status, json.loads(body))
        except urllib.error.HTTPError as e:
            body = e.read()
            return (e.code, e.headers["Content-Type"], body) if raw else (e.code, json.loads(body))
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


# ── looking closer (12 Dec) ───────────────────────────────────────────────────────
CDN = "https://cdn.shopify.com/s/files/1/"
PID = "gid://shopify/p/abc123"
COLOURS = ("Cream", "Matte Black", "Red")


def rich(**more):
    media = [{"url": f"{CDN}{i}.webp", "alt": f"View {i}"} for i in range(2)]
    o = offer(product_id=PID, seller_product_id="sp1", media=media, description="A kettle.\n\nQuiet.",
              features=["Boils fast"], rating={"value": 4.8, "count": 40, "scale_max": 5}, running_low=False,
              options=[{"name": "Color", "values": [{"label": c, "available": c != "Red"} for c in COLOURS]}],
              options_sel=[{"name": "Color", "label": "Cream"}], image=0, warnings=["Ships in 3 days"], warning="Ships in 3 days")
    o.update(more)
    return o


def variant_of(colour, n, **more):
    v = offer(n, variant_title=colour, options_sel=[{"name": "Color", "label": colour}], price_minor=2999,
              checkout_url=f"https://{SHOP}/buy/{4242 + n}:1?utm=1&_gsid=k", image=1, seller_product_id="sp1",
              product_url=f"https://{SHOP}/products/kettle?variant={4242 + n}&_gsid=zz")
    v.update(more)
    return v


def looked(s, variants=None, media=7):
    variants = variants if variants is not None else [variant_of("Matte Black", 5)]
    s.shop.product = lambda selected: {
        "product_id": PID, "media": [{"url": f"{CDN}{i}.webp", "alt": f"View {i}"} for i in range(media)],
        "description": "Full text.", "features": ["Boils fast"], "rating": {"value": 4.8, "count": 40, "scale_max": 5},
        "options": [{"name": "Color", "values": [{"label": c, "available": c != "Red"} for c in COLOURS]}],
        "warnings": [], "selected": selected or [], "variants": variants}


def make_rich(**more):
    s = make([rich(**more)])
    return s, one(s)


def test_find_product_markdown_rating_choices_and_no_description():
    s = make([rich()])
    out = s.find_product("gary", {"query": "kettle"})
    o = out["options"][0]
    assert o["markdown"].startswith("[Example Kettle 0 (Steel)](#/buy/of_") and not o["markdown"].startswith("[Buy")
    assert o["rating"] == "4.8 of 5 (40)" and o["choices"] == "Color: Cream, Matte Black, Red"
    text = json.dumps(out)
    assert "A kettle" not in text and "Boils" not in text and "http" not in text
    stored = next(iter(s.offers.values()))
    assert list(stored["variants"]) == ["4242"] and stored["variants"]["4242"]["price_minor"] == 2499


def test_offer_card_facts_and_no_addresses():
    s, oid = make_rich(list_minor=2999, running_low=True)
    o = s.offer(oid)
    assert o["thumb"] is True and o["image"] == 0 and o["list_minor"] == 2999 and o["running_low"] is True
    assert o["rating"]["count"] == 40 and o["choices"] == [{"name": "Color", "count": 3}]
    assert "http" not in json.dumps(o)


def test_detail_is_asked_once_per_ten_minutes_and_merges_pictures():
    s, oid = make_rich()
    looked(s)
    d = s.detail(oid)
    assert len(d["images"]) == 7 and d["images"][3] == {"n": 3, "alt": "View 3"} and d["description"] == "Full text."
    assert "http" not in json.dumps(d) and d["page"] is True and d["variant"]["key"] == "4242"
    assert s.shop.calls[-1] == ("get_product", PID, [{"name": "Color", "label": "Cream"}], None)
    s.detail(oid)
    s.t[0] += 599
    s.detail(oid)
    assert [c[0] for c in s.shop.calls].count("get_product") == 1
    s.t[0] += 2
    s.detail(oid)
    assert [c[0] for c in s.shop.calls].count("get_product") == 2


def test_detail_down_keeps_the_search_data_and_says_so():
    s, oid = make_rich()
    s.shop.fail = sa.Down("x")
    d = s.detail(oid)
    assert len(d["images"]) == 2 and d["description"] == "A kettle.\n\nQuiet." and s.offers[oid]["detail_stale"] is True
    s.shop.fail = sa.Busy(60)
    assert s.detail(oid) is not None
    assert s.detail("of_" + "0" * 24) is None


def test_detail_without_a_product_id_asks_nothing():
    s, oid = make_rich(product_id="")
    s.detail(oid)
    assert not [c for c in s.shop.calls if c[0] == "get_product"]


def test_choose_validates_names_and_labels_before_any_call():
    s, oid = make_rich()
    looked(s)
    for bad in ([{"name": "Size", "label": "L"}], [{"name": "Color", "label": "Pink"}], "Color",
                [{"name": "Color", "label": "Cream"}, {"name": "Color", "label": "Cream"}],
                [{"name": "Color", "label": "Cream"}, {"name": "Size", "label": "L"}], [{"name": 1, "label": "Cream"}]):
        with pytest.raises(ValueError):
            s.choose(oid, bad)
    assert not [c for c in s.shop.calls if c[0] == "get_product"]
    with pytest.raises(KeyError):
        s.choose("of_" + "0" * 24, [])


def test_choose_keeps_the_variant_and_caches_it():
    s, oid = make_rich()
    looked(s)
    out = s.choose(oid, [{"name": "Color", "label": "Matte Black"}])
    v = out["variant"]
    assert v["key"] == "4247" and v["price_minor"] == 2999 and v["options"] == [{"name": "Color", "label": "Matte Black"}]
    assert out["selected"] == [{"name": "Color", "label": "Matte Black"}] and "http" not in json.dumps(out)
    assert {x["label"]: x["available"] for x in out["options"][0]["values"]}["Red"] is False
    call = [c for c in s.shop.calls if c[0] == "get_product"][-1]
    assert call[2] == [{"name": "Color", "label": "Matte Black"}] and call[3] == ["Color"]
    assert "4247" in s.offers[oid]["variants"]
    assert s.choose(oid, [{"name": "Color", "label": "Matte Black"}])["variant"]["key"] == "4247"
    assert [c[0] for c in s.shop.calls].count("get_product") == 1


def test_choose_is_limited_per_offer():
    s, oid = make_rich(options=[{"name": "N", "values": [{"label": str(i), "available": True} for i in range(40)]}])
    looked(s)
    for i in range(30):
        s.choose(oid, [{"name": "N", "label": str(i)}])
    with pytest.raises(ws.TooMany):
        s.choose(oid, [{"name": "N", "label": "31"}])
    s.t[0] += 601
    s.choose(oid, [{"name": "N", "label": "31"}])


@pytest.mark.parametrize("more", [{"shop_domain": "other.myshopify.com", "product_url": "https://other.myshopify.com/p",
                                   "checkout_url": ""}, {"currency": "USD"}, {"seller_product_id": "other"}])
def test_choose_refuses_a_variant_that_is_not_this_offers(more):
    s, oid = make_rich()
    looked(s, [variant_of("Matte Black", 5, **more)])
    with pytest.raises(ValueError):
        s.choose(oid, [{"name": "Color", "label": "Matte Black"}])
    assert list(s.offers[oid]["variants"]) == ["4242"]


def test_choose_refuses_a_checkout_address_for_another_variant():
    s, oid = make_rich()
    looked(s, [variant_of("Matte Black", 5, checkout_url=f"https://{SHOP}/buy/9999:1")])
    with pytest.raises(ValueError):
        s.choose(oid, [{"name": "Color", "label": "Matte Black"}])


def test_choose_busy_passes_through():
    s, oid = make_rich()
    s.shop.fail = sa.Busy(60)
    with pytest.raises(sa.Busy):
        s.choose(oid, [{"name": "Color", "label": "Cream"}])


def test_checkout_for_a_chosen_variant_is_its_own_address_unchanged():
    s, oid = make_rich()
    looked(s)
    s.choose(oid, [{"name": "Color", "label": "Matte Black"}])
    assert s.checkout_for(oid, "4247") == f"https://{SHOP}/buy/4247:1?utm=1&_gsid=k"
    assert s.checkout_for(oid, "4247", "page") == f"https://{SHOP}/products/kettle?variant=4247&_gsid=zz"
    assert s.checkout_for(oid, "4242") == BUY and s.checkout_for(oid) == BUY
    with pytest.raises(KeyError):
        s.checkout_for(oid, "999")


def test_checkout_without_an_address_creates_one_per_variant():
    s, oid = make_rich(checkout_url="")
    looked(s, [variant_of("Matte Black", 5, checkout_url="")])
    s.choose(oid, [{"name": "Color", "label": "Matte Black"}])
    s.checkout_for(oid)
    s.checkout_for(oid, "4247")
    s.checkout_for(oid, "4247")
    assert [c[2] for c in s.shop.calls if c[0] == "checkout"] == ["gid://shopify/ProductVariant/4242",
                                                                  "gid://shopify/ProductVariant/4247"]


PNG = b"\x89PNG\r\n\x1a\n" + b"\0\0\0\rIHDR" + (30).to_bytes(4, "big") + (20).to_bytes(4, "big") + b"\x08\x06\0\0\0" + b"\0" * 8


def with_fetch(s, fn):
    s.fetched = []

    def fetch(url):
        s.fetched.append(url)
        return fn(url)
    s.fetch_image = fetch


def test_image_is_fetched_once_at_the_asked_width_and_cached(monkeypatch):
    monkeypatch.setattr(ws, "IMAGE_TTL", 3600)        # shorter than the offer's own day, to see it expire first
    s, oid = make_rich()
    with_fetch(s, lambda url: ("image/png", PNG))
    assert s.image(oid, 1, 480) == ("image/png", PNG)
    assert s.image(oid, 1, 480) == ("image/png", PNG)
    assert s.fetched == [f"{CDN}1.webp?width=480"]
    s.image(oid, 1, 160)
    assert len(s.fetched) == 2
    s.t[0] += ws.IMAGE_TTL + 1
    s.image(oid, 1, 480)
    assert len(s.fetched) == 3


@pytest.mark.parametrize("n, w", [(2, 480), (-1, 480), (0, 500), (0, 0), ("0", 480)])
def test_image_refuses_other_numbers_and_widths(n, w):
    s, oid = make_rich()
    with_fetch(s, lambda url: ("image/png", PNG))
    with pytest.raises(LookupError):
        s.image(oid, n, w)
    assert s.fetched == []


def test_image_refuses_other_hosts_and_unknown_offers():
    s, oid = make_rich(media=[{"url": "https://example.org/x.webp", "alt": ""}])
    with_fetch(s, lambda url: ("image/png", PNG))
    with pytest.raises(LookupError):
        s.image(oid, 0, 480)
    with pytest.raises(LookupError):
        s.image("of_" + "0" * 24, 0, 480)
    assert s.fetched == []


@pytest.mark.parametrize("got", [("image/svg+xml", PNG), ("image/jpeg", PNG), ("image/png", b"<svg></svg>"),
                                 ("image/png", PNG + b"0" * 2_000_001), ("text/html", PNG)])
def test_image_refuses_a_mismatch_and_logs_no_address(got):
    s, oid = make_rich()
    with_fetch(s, lambda url: got)
    with pytest.raises(LookupError):
        s.image(oid, 0, 480)
    assert s.logs[-1] == "image FAILED: LookupError" and not any("cdn" in m or "http" in m for m in s.logs)


def test_a_redirect_is_not_followed():
    s, oid = make_rich()

    class Opener:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 302, "Found", {}, None)
    s._image_opener = Opener()
    with pytest.raises(LookupError):
        s.image(oid, 0, 480)
    assert s.logs[-1] == "image FAILED: LookupError"


def test_image_fetches_are_limited_and_the_cache_has_a_size():
    s, oid = make_rich()
    with_fetch(s, lambda url: ("image/png", PNG))
    s._image_times = [NOW] * ws.IMAGE_LIMIT[0]
    with pytest.raises(LookupError):
        s.image(oid, 0, 480)
    s.t[0] += 601
    s.image(oid, 0, 480)
    ws.IMAGE_CACHE_BYTES, saved = len(PNG) + 1, ws.IMAGE_CACHE_BYTES
    try:
        s.image(oid, 1, 480)
    finally:
        ws.IMAGE_CACHE_BYTES = saved
    assert len(s._images) == 1


def test_pruning_an_offer_drops_its_pictures():
    s, oid = make_rich()
    with_fetch(s, lambda url: ("image/png", PNG))
    s.image(oid, 0, 480)
    assert s._images and s._image_bytes == len(PNG)
    s.t[0] += ws.OFFER_TTL + 1
    with s._shop_lock:
        s._prune_offers(s.t[0])
    assert not s._images and s._image_bytes == 0 and not s._image_keys


def test_rest_detail_choose_checkout_and_img(rest):
    s, call = rest
    s.offers.clear()
    s.shop.found = [rich(checkout_url="")]
    oid = one(s)
    looked(s)
    with_fetch(s, lambda url: ("image/png", PNG))
    assert call(f"/offer/{oid}/detail", token="")[0] == 401 and call(f"/offer/{oid}/detail", token="tg")[0] == 401
    code, body = call(f"/offer/{oid}/detail")
    assert code == 200 and len(body["images"]) == 7 and "http" not in json.dumps(body)
    assert call("/offer/of_" + "1" * 24 + "/detail")[0] == 404
    code, body = call(f"/offer/{oid}/choose", post={"selected": [{"name": "Color", "label": "Matte Black"}]})
    assert code == 200 and body["variant"]["key"] == "4247"
    assert call(f"/offer/{oid}/choose", post={"selected": [{"name": "Color", "label": "Nope"}]})[0] == 400
    assert call(f"/offer/{oid}/choose", post=b"{nope")[0] == 400
    assert call(f"/offer/{oid}/choose", post={"selected": [{"name": "x" * 5000, "label": "y"}]})[0] == 400
    assert call(f"/offer/{oid}/choose", token="tg", post={"selected": []})[0] == 401
    assert call("/offer/of_" + "1" * 24 + "/choose", post={"selected": []})[0] == 404
    code, body = call(f"/offer/{oid}/checkout", post={"variant": "4247", "to": "page"})
    assert code == 200 and body["url"] == f"https://{SHOP}/products/kettle?variant=4247&_gsid=zz"
    assert call(f"/offer/{oid}/checkout", post={"variant": "999"})[0] == 404
    assert call(f"/offer/{oid}/checkout", post={"variant": "abc"})[0] == 400
    assert call(f"/offer/{oid}/checkout", post={"to": "elsewhere"})[0] == 400
    assert call(f"/offer/{oid}/checkout", post=b"[1]")[0] == 400
    assert call(f"/offer/{oid}/img/0?w=160", raw=True) == (200, "image/png", PNG)
    assert call(f"/offer/{oid}/img/0", raw=True)[0] == 200
    for bad in ("/img/9?w=480", "/img/0?w=500", "/img/0?w=x", "/img/00000?w=480"):
        assert call(f"/offer/{oid}{bad}", raw=True)[0] == 404
    assert call(f"/offer/{oid}/img/0", token="tg", raw=True)[0] == 401


# ── 13 Dec: the variant's name, and the shop's policy pages ───────────────────────────────────────────────────
POLICIES = {"refund_policy": "https://checkout.shopify.com/60588163242/policies/1.html",
            "shipping_policy": f"https://{SHOP}/policies/shipping"}


@pytest.mark.parametrize("variant, name", [("Example Kettle 0", "Example Kettle 0"), ("example kettle 0 ", "Example Kettle 0"),
                                           ("Default Title", "Example Kettle 0"), ("", "Example Kettle 0"),
                                           ("Steel", "Example Kettle 0 (Steel)")])
def test_find_product_names_the_variant_only_when_it_adds_something(variant, name):
    s = make([offer(variant_title=variant)])
    assert s.find_product("gary", {"query": "kettle"})["options"][0]["name"] == name


def test_detail_names_the_policies_but_never_their_addresses():
    s, oid = make_rich(policies=dict(POLICIES))
    looked(s)
    d = s.detail(oid)
    assert d["policies"] == ["refund_policy", "shipping_policy"] and "http" not in json.dumps(d)
    assert "http" not in json.dumps(s.offer(oid)) and "policies" not in s.offer(oid)


def test_get_product_policies_replace_the_offers_when_the_variant_fits():
    s, oid = make_rich()
    looked(s, [variant_of("Matte Black", 5, policies={"refund_policy": POLICIES["refund_policy"]})])
    assert s.detail(oid)["policies"] == ["refund_policy"]
    s2, oid2 = make_rich(policies=POLICIES)
    looked(s2, [variant_of("Matte Black", 5, shop_domain="other.myshopify.com", policies={"terms_of_service": "https://x.example/t"})])
    assert s2.detail(oid2)["policies"] == ["refund_policy", "shipping_policy"]


def test_checkout_for_a_policy_gives_that_page_unchanged_and_asks_nothing():
    s, oid = make_rich(policies=POLICIES)
    assert s.checkout_for(oid, None, "policy:refund_policy") == POLICIES["refund_policy"]
    assert s.checkout_for(oid, "4242", "policy:shipping_policy") == POLICIES["shipping_policy"]
    for bad in ("policy:terms_of_service", "policy:", "policy:../x"):
        with pytest.raises(KeyError):
            s.checkout_for(oid, None, bad)
    assert not [c for c in s.shop.calls if c[0] in ("checkout", "get_product")]
    with pytest.raises(KeyError):
        s.checkout_for("of_" + "1" * 24, None, "policy:refund_policy")


def test_rest_policy_goes_through_checkout_with_a_policy_key_only(rest):
    s, call = rest
    oid = one(s)
    s.offers[oid]["policies"] = POLICIES
    assert call(f"/offer/{oid}/checkout", post={"to": "policy:refund_policy"}) == (200, {"url": POLICIES["refund_policy"]})
    assert call(f"/offer/{oid}/checkout", post={"to": "policy:terms_of_service"})[0] == 404
    for bad in ({"to": "policy:"}, {"to": "policy:Refund"}, {"to": "policy:a/b"}, {"to": 5}, {"to": "elsewhere"}):
        assert call(f"/offer/{oid}/checkout", post=bad)[0] == 400


def test_find_product_warms_pictures_in_the_background_without_waiting():
    s = make([rich()])
    s.warm_images = True
    gate, started, fetched = threading.Event(), threading.Event(), []

    def slow(url):
        started.set()
        gate.wait(5)
        fetched.append(url)
        return "image/png", PNG
    s.fetch_image = slow
    out = s.find_product("gary", {"query": "kettle"})        # returns while the first fetch is still held
    assert out["options"] and not fetched
    assert started.wait(5)
    gate.set()
    for t in threading.enumerate():
        if t.name == "image-warm":
            t.join(5)
    oid = next(iter(s.offers))
    assert sorted(w for (_, w) in s._images) == [160, 480, 960] and len(fetched) == 3
    n = len(fetched)
    assert s.image(oid, 0, 480) == ("image/png", PNG) and len(fetched) == n
    assert not any("http" in line for line in s.logs)


def test_warm_is_skipped_near_the_fetch_limit_and_logs_a_failure_once():
    s = make([rich()])
    s.find_product("gary", {"query": "kettle"})
    s.fetch_image = lambda url: pytest.fail("fetched")
    s._image_times = [NOW] * (ws.IMAGE_LIMIT[0] - 10)
    s._warm(list(s.offers))
    s._image_times = []

    def boom(url):
        raise LookupError("status")
    s.fetch_image = boom
    s._warm(list(s.offers))
    assert [x for x in s.logs if "warm FAILED" in x] == ["image warm FAILED: LookupError"]
