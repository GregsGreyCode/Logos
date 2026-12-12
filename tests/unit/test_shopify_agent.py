"""gateway/shopify_agent.py against a real fake Shopify server on 127.0.0.1 (no live calls)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from gateway import shopify_agent as sa

SHOP = "example-goods.myshopify.com"
OWN = "https://www.example-goods.example"
BUY = f"{OWN}/buy/4242:1?ucp/version=2026-08-25&attribution/utm_source=logos&attribution/click_id_tag=abc%3D"


def variant(**more):
    v = {"id": "gid://shopify/ProductVariant/4242", "title": "Steel", "price": {"amount": 2499, "currency": "GBP"},
         "availability": {"available": True}, "url": f"{OWN}/products/kettle?variant=4242", "checkout_url": BUY,
         "seller": {"id": "s1", "name": "Example Goods", "url": OWN, "domain": SHOP}}
    v.update(more)
    return v


def product(**more):
    p = {"id": "p1", "title": "Example Kettle 1.7 l", "variants": [variant()]}
    p.update(more)
    return p


class Fake:
    def __init__(self):
        self.calls, self.answers, self.sleep = [], {}, 0
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                fake.calls.append({"path": self.path, "headers": {k.title(): v for k, v in self.headers.items()}, "body": body})
                key = self.path
                if self.path.endswith("/mcp") or self.path == "/anon":
                    key += ":" + str((body.get("params") or {}).get("name"))
                status, hdrs, data, frame = (fake.answers.get(key) or fake.answers.get(self.path) or (500, {}, {}, "json"))
                if fake.sleep:
                    import time
                    time.sleep(fake.sleep)
                raw = data if isinstance(data, bytes) else json.dumps(data).encode()
                if frame == "sse":
                    raw = b"event: message\ndata: " + raw + b"\n\n"
                self.send_response(status)
                for k, v in hdrs.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tool(self, name, structured, status=200, frame="json", **hdrs):
        self.answers[f"/anon:{name}"] = (status, hdrs, {"jsonrpc": "2.0", "id": 1, "result": {
            "content": [{"type": "text", "text": json.dumps(structured)}], "structuredContent": structured}}, frame)

    def keyed(self, name, structured, status=200):
        self.answers[f"/cat/mcp:{name}"] = (status, {}, {"jsonrpc": "2.0", "id": 1, "result": {
            "structuredContent": structured}}, "json")

    def token(self, status=200, token="tok1", expires=3600):
        self.answers["/token"] = (status, {}, {"access_token": token, "expires_in": expires}, "json")


@pytest.fixture
def fake():
    f = Fake()
    yield f
    f.server.shutdown()


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def shop(fake, key=None, clock=None, **kw):
    return sa.Shopify(endpoint=fake.base + "/anon", catalog=fake.base + "/cat/mcp", token_url=fake.base + "/token",
                      key=key, clock=clock or Clock(), **kw)


KEY = {"client_id": "id1", "client_secret": "sec1", "profile": "https://profiles.example.org/logos.json"}


def test_anonymous_request_shape(fake):
    fake.tool("search_catalog", {"products": [product()]})
    out = shop(fake).search("kettle", "GB", max_minor=2500)
    c = fake.calls[0]
    assert c["headers"]["Mcp-Name"] == "search_catalog" and c["headers"]["Mcp-Protocol-Version"] == sa.MCP_VERSION
    assert c["headers"]["Mcp-Method"] == "tools/call" and "Authorization" not in c["headers"]
    meta = c["body"]["params"]["_meta"]
    assert meta["io.modelcontextprotocol/clientInfo"]["name"] == "logos"
    cat = c["body"]["params"]["arguments"]["catalog"]
    assert cat["context"] == {"address_country": "GB", "currency": "GBP"}
    assert cat["filters"]["ships_to"]["country"] == "GB" and cat["filters"]["price"]["max"] == 2500
    assert cat["query"] == "kettle" and cat["pagination"]["limit"] == 10
    assert len(out) == 1 and out[0]["price_minor"] == 2499


def test_no_initialize_first_and_sse_parses_the_same(fake):
    fake.tool("search_catalog", {"products": [product()]}, frame="sse")
    assert shop(fake).search("kettle", "GB")[0]["title"] == "Example Kettle 1.7 l"
    assert [c["body"]["method"] for c in fake.calls] == ["tools/call"]


def test_text_content_is_used_without_structured_content(fake):
    fake.answers["/anon:search_catalog"] = (200, {}, {"jsonrpc": "2.0", "id": 1, "result": {
        "content": [{"type": "text", "text": json.dumps({"products": [product()]})}]}}, "json")
    assert len(shop(fake).search("kettle", "GB")) == 1


def test_offers_from_filters_and_fields():
    gbp, usd = product(), product(variants=[variant(price={"amount": 100, "currency": "USD"})])
    gone = product(variants=[variant(availability={"available": False})])
    nodomain = product(variants=[variant(seller={"name": "X", "url": OWN})])
    wrongpage = product(variants=[variant(url="https://example.org/products/kettle")])
    got = sa.offers_from({"products": [gbp, usd, gone, nodomain, wrongpage]}, "GB")
    assert len(got) == 1
    o = got[0]
    assert o["variant_num"] == "4242" and o["shop_domain"] == SHOP and o["shop_name"] == "Example Goods"
    assert o["checkout_url"] == BUY                    # byte for byte
    assert o["product_url"].startswith(OWN)
    assert sa.offers_from({"products": [usd]}, "US")[0]["currency"] == "USD"


def test_delivery_is_read_from_the_product():
    p = product(fulfillment={"methods": [{"options": [
        {"id": "a", "title": "Std", "total": {"amount": 395, "currency": "GBP"}, "latest_fulfillment_time": "2026-12-18T00:00:00Z"},
        {"id": "b", "title": "Fast", "total": {"amount": 795, "currency": "GBP"}}]}]},
        messages=[{"type": "warning", "content": "Ships in 3 weeks"}])
    o = sa.offers_from({"products": [p]}, "GB")[0]
    assert (o["delivery_minor"], o["delivery_by"], o["warning"]) == (395, "2026-12-18", "Ships in 3 weeks")
    assert sa.offers_from({"products": [product()]}, "GB")[0]["delivery_minor"] is None


@pytest.mark.parametrize("url", [
    f"https://{SHOP}.example.org/buy/4242:1", f"http://{SHOP}/buy/4242:1", f"https://{SHOP}/products/4242",
    f"https://{SHOP}/buy/9999:1", f"https://user@{SHOP}/buy/4242:1", f"https://{SHOP}:8443/buy/4242:1",
    "https://www.example-goods.example.org/buy/4242:1", f"https://{SHOP}/cart/4242:1", f"https://{SHOP}/buy/4242:1 x", ""])
def test_hand_off_refuses(url):
    assert not sa.hand_off_ok(url, SHOP, "4242", OWN)


def test_hand_off_accepts_the_shops_own_hosts():
    assert sa.hand_off_ok(f"https://{SHOP}/buy/4242:1?a=b", SHOP, "4242")
    assert sa.hand_off_ok(BUY, SHOP, "4242", OWN)                     # the brand's own domain, from seller.url
    assert sa.hand_off_ok("https://other.myshopify.com/buy/4242:1", SHOP, "4242")
    assert not sa.hand_off_ok(BUY, SHOP, "4242")                      # its own domain is only known from seller.url
    assert sa.hand_off_ok(f"https://{SHOP}/checkouts/cn/abc?key=1", SHOP, "4242", kind="continue")
    assert not sa.hand_off_ok(f"https://{SHOP}/checkouts/cn/abc", SHOP, "4242")        # buy links only
    assert not sa.hand_off_ok(f"https://{SHOP}/account", SHOP, "4242", kind="continue")


def test_bad_checkout_url_is_dropped_but_the_offer_stays():
    p = product(variants=[variant(checkout_url=f"https://{SHOP}.example.org/buy/4242:1")])
    o = sa.offers_from({"products": [p]}, "GB")[0]
    assert o["checkout_url"] == "" and o["product_url"]


def test_money():
    assert sa.money(2499, "GBP") == "£24.99" and sa.money(5, "EUR") == "€0.05"
    assert sa.money(1000, "USD") == "$10.00" and sa.money(1000, "SEK") == "10.00 SEK"


def test_429_sets_until_and_sleeps(fake):
    fake.answers["/anon:search_catalog"] = (429, {"Retry-After": "120"}, {}, "json")
    clock = Clock()
    s = shop(fake, clock=clock)
    with pytest.raises(sa.Busy) as e:
        s.search("kettle", "GB")
    assert e.value.retry_after == 120 and s.until == clock.t + 120
    n = len(fake.calls)
    with pytest.raises(sa.Busy):
        s.search("kettle", "GB")
    assert len(fake.calls) == n                       # not asked again


def test_rate_limited_in_the_answer(fake):
    fake.answers["/anon:search_catalog"] = (200, {}, {"jsonrpc": "2.0", "id": 1, "result": {
        "isError": True, "content": [], "_meta": {"code": "rate_limited", "retry_after": 30}}}, "json")
    with pytest.raises(sa.Busy) as e:
        shop(fake).search("kettle", "GB")
    assert e.value.retry_after == 30


@pytest.mark.parametrize("answer", [
    (200, {}, {"jsonrpc": "2.0", "id": 1, "result": {"isError": True, "_meta": {"code": "upstream_error"}}}, "json"),
    (500, {}, {}, "json"), (200, {}, b"garbage", "json"),
    (200, {}, {"jsonrpc": "2.0", "id": 1, "result": {"content": []}}, "json")])
def test_down(fake, answer):
    fake.answers["/anon:search_catalog"] = answer
    with pytest.raises(sa.Down):
        shop(fake).search("kettle", "GB")


def test_a_timeout_is_down(fake):
    fake.tool("search_catalog", {"products": []})
    fake.sleep = 1.0
    with pytest.raises(sa.Down):
        shop(fake, timeout=0.2).search("kettle", "GB")


def test_checkout_sends_one_and_an_idempotency_key(fake):
    fake.tool("create_checkout", {"continue_url": f"https://{SHOP}/checkouts/cn/abc?key=secret"})
    url = shop(fake).checkout(SHOP, "gid://shopify/ProductVariant/4242", "GB")
    assert url == f"https://{SHOP}/checkouts/cn/abc?key=secret"
    args = fake.calls[0]["body"]["params"]["arguments"]
    assert args["shop"] == SHOP and args["checkout"]["line_items"] == [
        {"item": {"id": "gid://shopify/ProductVariant/4242"}, "quantity": 1}]
    assert len(args["meta"]["idempotency-key"]) == 36


def test_checkout_refuses_a_look_alike(fake):
    fake.tool("create_checkout", {"continue_url": "https://example.org/checkouts/cn/abc"})
    with pytest.raises(sa.Down):
        shop(fake).checkout(SHOP, "gid://shopify/ProductVariant/4242", "GB")


def test_checkout_never_uses_the_key(fake):
    fake.tool("create_checkout", {"continue_url": f"https://{SHOP}/checkouts/cn/abc"})
    fake.token()
    shop(fake, key=KEY).checkout(SHOP, "gid://shopify/ProductVariant/4242", "GB")
    assert [c["path"] for c in fake.calls] == ["/anon"]


# ── the keyed route ───────────────────────────────────────────────────────────────
def test_keyed_call_has_bearer_and_profile(fake):
    fake.token()
    fake.keyed("search_catalog", {"products": [product()]})
    out = shop(fake, key=KEY).search("kettle", "GB")
    assert len(out) == 1
    t, c = fake.calls
    assert t["path"] == "/token" and t["body"] == {"client_id": "id1", "client_secret": "sec1", "grant_type": "client_credentials"}
    assert c["path"] == "/cat/mcp" and c["headers"]["Authorization"] == "Bearer tok1"
    args = c["body"]["params"]["arguments"]
    assert args["meta"]["ucp-agent"]["profile"] == KEY["profile"] and args["catalog"]["query"] == "kettle"


def test_token_is_cached_then_renewed_before_it_ends(fake):
    fake.token(token="tok1", expires=3600)
    fake.keyed("search_catalog", {"products": []})
    clock = Clock()
    s = shop(fake, key=KEY, clock=clock)
    s.search("a", "GB")
    clock.t += 2900
    s.search("b", "GB")
    assert [c["path"] for c in fake.calls].count("/token") == 1
    clock.t += 200                                    # 3100 of 3600: past the 50 minutes
    fake.token(token="tok2")
    s.search("c", "GB")
    assert [c["path"] for c in fake.calls].count("/token") == 2
    assert fake.calls[-1]["headers"]["Authorization"] == "Bearer tok2"


@pytest.mark.parametrize("status", [401, 403, 422])
def test_a_refused_key_falls_back_for_an_hour_and_logs_once(fake, status):
    fake.token()
    fake.keyed("search_catalog", {}, status=status)
    fake.tool("search_catalog", {"products": [product()]})
    logs, clock = [], Clock()
    s = shop(fake, key=KEY, clock=clock, log=logs.append)
    assert len(s.search("kettle", "GB")) == 1
    assert logs == [f"shopify key refused ({status}); anonymous"]
    n = len(fake.calls)
    s.search("kettle", "GB")
    assert [c["path"] for c in fake.calls[n:]] == ["/anon"] and len(logs) == 1
    assert s.route() == "anonymous Shop MCP"
    clock.t += 3601
    assert s.route() == "keyed Catalog API"
    assert "tok1" not in " ".join(logs) and "sec1" not in " ".join(logs)


def test_a_refused_token_request_also_falls_back(fake):
    fake.token(status=401)
    fake.tool("search_catalog", {"products": [product()]})
    logs = []
    assert len(shop(fake, key=KEY, log=logs.append).search("kettle", "GB")) == 1
    assert logs == ["shopify key refused (401); anonymous"]


@pytest.mark.parametrize("missing", ["client_id", "client_secret"])
def test_an_incomplete_key_is_anonymous(fake, missing):
    fake.tool("search_catalog", {"products": [product()]})
    s = shop(fake, key={k: v for k, v in KEY.items() if k != missing})
    s.search("kettle", "GB")
    assert [c["path"] for c in fake.calls] == ["/anon"] and s.route() == "anonymous Shop MCP"


def test_a_missing_profile_answer_is_not_a_refused_key(fake):
    fake.token()
    fake.answers["/cat/mcp:search_catalog"] = (422, {}, {"error": {"code": -32001, "message": "UCP discovery failed", "data": {
        "code": "invalid_profile_url", "content": "Unable to fetch agent profile: Missing profile uri"}}}, "json")
    fake.tool("search_catalog", {"products": [product()]})
    logs = []
    s = shop(fake, key=KEY, log=logs.append)
    assert len(s.search("kettle", "GB")) == 1
    assert s.problem == "profile" and "refused" not in logs[0] and "profile" in logs[0]


def test_the_profile_is_the_default_unless_the_file_sets_one():
    base = "SHOPIFY_CLIENT_ID=a\nSHOPIFY_CLIENT_SECRET=b\n"
    assert sa.parse_key(base)["profile"] == sa.DEFAULT_PROFILE
    assert sa.parse_key(base + "SHOPIFY_AGENT_PROFILE=https://profiles.example.org/p.json")["profile"] == "https://profiles.example.org/p.json"
    assert sa.DEFAULT_PROFILE == f"https://cdn.jsdelivr.net/gh/GregsGreyCode/Logos@{sa.PROFILE_COMMIT}/infra/shopify/agent-profile.json"


def test_the_profile_file_in_the_repo_is_what_the_code_makes():
    import pathlib
    path = pathlib.Path(__file__).resolve().parents[2] / "infra" / "shopify" / "agent-profile.json"
    assert json.loads(path.read_text()) == sa.profile()


def test_parse_key():
    text = "# note\nSHOPIFY_CLIENT_ID=a\nSHOPIFY_CLIENT_SECRET=b\nSHOPIFY_AGENT_PROFILE=https://profiles.example.org/p.json\n"
    assert sa.parse_key(text) == {"client_id": "a", "client_secret": "b", "profile": "https://profiles.example.org/p.json"}
    assert sa.parse_key(text.replace("SHOPIFY_CLIENT_SECRET=b\n", "")) is None
    assert sa.parse_key(text.replace("SHOPIFY_AGENT_PROFILE=https://profiles.example.org/p.json", "SHOPIFY_AGENT_PROFILE=ftp://x")) is None
    assert sa.parse_key(text.replace("https://", "http://")) is None
    assert sa.parse_key("") is None


def test_token_check_makes_one_token_request_and_no_search(fake):
    fake.token()
    ok, text = shop(fake, key=KEY).token_check()
    assert ok and [c["path"] for c in fake.calls] == ["/token"]
    fake.token(status=401)
    ok, text = shop(fake, key=KEY).token_check()
    assert not ok and "401" in text
    assert shop(fake).token_check()[0] is False


def test_the_profile_declares_the_catalog_capabilities():
    caps = sa.profile()["ucp"]["capabilities"]
    assert set(caps) == {"dev.ucp.shopping.catalog.search", "dev.ucp.shopping.catalog.lookup", "dev.shopify.catalog.global"}
    assert all(c[0]["version"] == "2026-08-25" for c in caps.values())
    assert sorted(caps["dev.shopify.catalog.global"][0]["extends"]) == [
        "dev.ucp.shopping.catalog.lookup", "dev.ucp.shopping.catalog.search"]


def test_https_only_by_default():
    s = sa.Shopify(post=lambda *a: (200, {}, b"{}"))
    assert not s.local
    with pytest.raises(sa.Down):
        s._send("http://mcp.shop.com/", {}, {})


# ── looking closer (12 Dec) ───────────────────────────────────────────────────────
import struct

CDN = "https://cdn.shopify.com/s/files/1/x.webp"


@pytest.mark.parametrize("raw, want", [
    ("<p>a</p><p>b</p>", "a\n\nb"),
    ("x<script>alert(1)</script>y<style>p{}</style>z", "xyz"),
    ("Tea &amp; coffee", "Tea & coffee"),
    ("a‮b​c\x00d\x07e", "abcde"),
    ("<ul><li>One</li><li>Two</li></ul>", "• One\n• Two"),
    ("a<br>b<br/>c", "a\nb\nc"),
    ("&lt;img src=x&gt;", "<img src=x>"),
    ("a   b\n\n\n\n\nc", "a b\n\nc"),
])
def test_clean_text(raw, want):
    assert sa.clean_text(raw, 1500) == want


def test_clean_text_caps_at_a_word():
    assert sa.clean_text("alpha beta gamma delta", 12) == "alpha beta…"
    assert sa.clean_text("alpha beta", 10) == "alpha beta"


@pytest.mark.parametrize("url, ok", [
    (CDN, True), ("https://cdn.shopify.com/a.jpg?v=1", True), ("http://cdn.shopify.com/a.jpg", False),
    ("https://cdn.shopify.com:8443/a.jpg", False), ("https://cdn.shopify.com.example.org/a.jpg", False),
    ("https://user@cdn.shopify.com/a.jpg", False), ("https://cdn.shopify.com/a.svg", False),
    ("https://example.org/a.jpg", False), ("", False)])
def test_media_ok(url, ok):
    assert sa.media_ok(url) is ok


def test_with_width_replaces():
    assert sa.with_width("https://cdn.shopify.com/a.jpg?v=1&width=2000", 480) == "https://cdn.shopify.com/a.jpg?v=1&width=480"
    assert sa.with_width("https://cdn.shopify.com/a.jpg", 160) == "https://cdn.shopify.com/a.jpg?width=160"


def png(w, h):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x06\x00\x00\x00" + b"\0" * 8


def jpeg(w, h):
    return b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0" + b"\x01\x01\0\0\x01\0\x01\0\0" + \
        b"\xff\xc0" + struct.pack(">HBHH", 11, 8, h, w) + b"\x03\x01\x11\0" + b"\0" * 4


def webp(kind, w, h):
    if kind == "VP8 ":
        body = b"\0\0\0" + b"\x9d\x01\x2a" + struct.pack("<HH", w, h)
    elif kind == "VP8L":
        body = b"\x2f" + struct.pack("<I", (w - 1) | ((h - 1) << 14))
    else:
        body = b"\0\0\0\0" + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", 4 + 8 + len(body)) + b"WEBP" + kind.encode() + struct.pack("<I", len(body)) + body


def test_image_kind_reads_the_bytes():
    assert sa.image_kind(png(30, 20)) == ("image/png", 30, 20)
    assert sa.image_kind(jpeg(64, 48)) == ("image/jpeg", 64, 48)
    for k in ("VP8 ", "VP8L", "VP8X"):
        assert sa.image_kind(webp(k, 100, 50)) == ("image/webp", 100, 50)


@pytest.mark.parametrize("data", [b"GIF89a" + b"\0" * 30, b"<svg xmlns='x'></svg>", b"<html></html>", png(0, 5), png(5000, 5),
                                  jpeg(10, 5000), webp("VP8X", 4097, 3), b"", b"\xff\xd8\xff"])
def test_image_kind_refuses(data):
    assert sa.image_kind(data) is None


HTML = "<p>A kettle.</p><script>x()</script><p>Fast &amp; quiet.</p>"


def live_product(**more):
    p = {"id": "gid://shopify/p/abc123", "title": "Example Kettle", "description": {"plain": HTML},
         "rating": {"value": 4.83, "scale_min": 1, "scale_max": 5, "count": 40},
         "media": [{"type": "image", "url": CDN, "alt_text": "Front", "width": 10, "height": 10},
                   {"type": "image", "url": "https://cdn.shopify.com/s/files/1/y.webp", "alt_text": "Side"},
                   {"type": "image", "url": "https://example.org/z.webp", "alt_text": "Elsewhere"},
                   {"type": "image", "url": CDN, "alt_text": "Dup"}],
         "options": [{"name": "Color", "values": [{"label": "Cream"}, {"label": "Matte Black"}]}],
         "metadata": {"top_features": ["Boils fast", "Quiet"]},
         "messages": [{"content": "Ships in 3 days"}],
         "variants": [variant(list_price={"amount": 2999, "currency": "GBP"}, seller_product_id="sp1",
                              availability={"available": True, "running_low": True},
                              options=[{"name": "Color", "label": "Cream"}],
                              media=[{"url": "https://cdn.shopify.com/s/files/1/y.webp"}])]}
    p.update(more)
    return p


def test_offers_from_a_live_shaped_product():
    o = sa.offers_from({"products": [live_product()]}, "GB")[0]
    assert o["product_id"] == "gid://shopify/p/abc123" and o["seller_product_id"] == "sp1"
    assert o["description"] == "A kettle.\n\nFast & quiet." and o["features"] == ["Boils fast", "Quiet"]
    assert [m["alt"] for m in o["media"]] == ["Front", "Side"] and o["image"] == 1
    assert o["rating"] == {"value": 4.8, "count": 40, "scale_max": 5}
    assert o["options"] == [{"name": "Color", "values": [{"label": "Cream", "available": True},
                                                         {"label": "Matte Black", "available": True}]}]
    assert o["list_minor"] == 2999 and o["running_low"] is True and o["options_sel"] == [{"name": "Color", "label": "Cream"}]
    assert o["warnings"] == ["Ships in 3 days"] and o["warning"] == "Ships in 3 days"


def test_a_list_price_must_be_higher_and_the_product_id_a_product_gid():
    p = live_product(id="p1")
    p["variants"][0]["list_price"] = {"amount": 2000, "currency": "GBP"}
    o = sa.offers_from({"products": [p]}, "GB")[0]
    assert o["list_minor"] is None and o["product_id"] == ""


def test_get_product_request_shape_anonymous_and_keyed(fake):
    answer = {"product": live_product()}
    fake.tool("get_product", answer)
    fake.keyed("get_product", answer)
    sel = [{"name": "Color", "label": "Cream"}]
    got = shop(fake).get_product("gid://shopify/p/abc123", "GB", sel, ["Color"])
    arg = fake.calls[0]["body"]["params"]["arguments"]["catalog"]
    assert arg == {"id": "gid://shopify/p/abc123", "selected": sel, "preferences": ["Color"],
                   "context": {"address_country": "GB", "currency": "GBP"}}
    assert got["product_id"] == "gid://shopify/p/abc123" and len(got["variants"]) == 1 and got["media"]
    fake.token()
    shop(fake, key=KEY).get_product("gid://shopify/p/abc123", "GB")
    c = fake.calls[-1]
    assert c["path"] == "/cat/mcp" and c["headers"]["Authorization"] == "Bearer tok1"
    args = c["body"]["params"]["arguments"]
    assert args["meta"]["ucp-agent"]["profile"] == KEY["profile"] and args["catalog"]["id"] == "gid://shopify/p/abc123"
    assert "selected" not in args["catalog"]


def test_get_product_of_another_product_is_down(fake):
    fake.tool("get_product", {"product": live_product(id="gid://shopify/p/other")})
    with pytest.raises(sa.Down):
        shop(fake).get_product("gid://shopify/p/abc123", "GB")
    with pytest.raises(sa.Down):
        shop(fake).get_product("not-a-gid", "GB")


# ── 13 Dec: the variant's name, and the seller's policy pages ──────────────────────────────────────────────────
@pytest.mark.parametrize("title, var, want", [
    ("Large Smoky Topaz Ring", "Large Smoky Topaz Ring", ""),
    ("Large Smoky Topaz Ring - 18k", "  large smoky topaz ring  ", ""),
    ("Large Smoky Topaz Ring", "Topaz", ""),                     # inside the name
    ("Example Kettle", "", ""), ("Example Kettle", None, ""), ("Example Kettle", "Default Title", ""),
    ("Example Kettle", "default title", ""),
    ("Example Kettle", "Matte Black", "Matte Black"), ("Example Kettle", " Matte   Black ", "Matte Black")])
def test_variant_label(title, var, want):
    assert sa.variant_label(title, var) == want


def test_a_variant_named_like_the_product_has_no_variant_title():
    p = live_product(title="Large Smoky Topaz Ring")
    p["variants"][0]["title"] = "Large Smoky Topaz Ring"
    assert sa.offers_from({"products": [p]}, "GB")[0]["variant_title"] == ""
    p["variants"][0]["title"] = "Size 13"
    assert sa.offers_from({"products": [p]}, "GB")[0]["variant_title"] == "Size 13"


POLICY = "https://checkout.shopify.com/60588163242/policies/25476989098.html?locale=en"


def seller(links, **more):
    s = {"id": "gid://shopify/Shop/60588163242", "name": "Example Goods", "url": OWN, "domain": SHOP, "links": links}
    s.update(more)
    return s


def test_seller_policies_are_the_shops_own_and_only_the_wanted_types():
    ok = "https://checkout.shopify.com/60588163242/policies/25476989098.html"
    got = sa.seller_policies(seller([{"type": "refund_policy", "url": ok}, {"type": "shipping_policy", "url": f"{OWN}/policies/shipping"},
                                     {"type": "terms_of_service", "url": f"https://{SHOP}/policies/terms"},
                                     {"type": "privacy_policy", "url": f"{OWN}/policies/privacy"},
                                     {"type": "refund_policy", "url": f"{OWN}/second"}]), SHOP, OWN)
    assert got == {"refund_policy": ok, "shipping_policy": f"{OWN}/policies/shipping", "terms_of_service": f"https://{SHOP}/policies/terms"}


@pytest.mark.parametrize("url", [
    "https://checkout.shopify.com/99999/policies/1.html",                 # another shop's number
    "https://checkout.shopify.com/60588163242/policies/1.html?x=1",       # an address of its own
    "https://checkout.shopify.com/60588163242/checkout/1.html",
    "http://checkout.shopify.com/60588163242/policies/1.html",
    "https://checkout.shopify.com:8443/60588163242/policies/1.html",
    "https://user@checkout.shopify.com/60588163242/policies/1.html",
    "https://shopify.com/60588163242/policies/1.html",
    "https://checkout.shopify.com.example.org/60588163242/policies/1.html",
    "https://example.org/policies/refund", "", None])
def test_seller_policies_refuse_anything_else(url):
    assert sa.seller_policies(seller([{"type": "refund_policy", "url": url}]), SHOP, OWN) == {}


def test_a_policy_on_shopifys_host_needs_the_sellers_own_number():
    assert sa.seller_policies(seller([{"type": "refund_policy", "url": POLICY.split("?")[0]}], id="x"), SHOP, OWN) == {}
    assert sa.seller_policies(seller("nope"), SHOP, OWN) == {} and sa.seller_policies(None, SHOP, OWN) == {}


def test_offers_carry_the_policies_and_a_search_gets_no_shop_rating():
    p = live_product()
    ok = "https://checkout.shopify.com/60588163242/policies/25476989098.html"
    p["variants"][0]["seller"] = seller([{"type": "refund_policy", "url": ok}, {"type": "shipping_policy", "url": "https://example.org/x"}])
    o = sa.offers_from({"products": [p]}, "GB")[0]
    assert o["policies"] == {"refund_policy": ok} and "seller_rating" not in o
