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
