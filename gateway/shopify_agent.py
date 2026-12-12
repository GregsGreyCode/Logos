"""Everything Logos knows about Shopify, in one stdlib-only file (the web reader loads it from next to web_service.py).

Two routes to the same product search:

* Shop MCP, ``POST https://mcp.shop.com/``, anonymous: no key, no profile. Shopify limits it per IP.
* The keyed Catalog API, ``POST https://catalog.shopify.com/api/ucp/mcp``, when the household has made its own key
  (``~/.config/logos/shopify``: ``SHOPIFY_CLIENT_ID``, ``SHOPIFY_CLIENT_SECRET``, ``SHOPIFY_AGENT_PROFILE``). Shopify
  says not to use anonymous calls for production traffic. Every call carries ``meta.ucp-agent.profile``, the public
  address of the household's own profile JSON (:func:`profile`), and a Bearer token from ``client_credentials`` (60
  minutes; kept in memory, never logged). If Shopify refuses the key (401, 403, 422) it is logged once and the
  anonymous route is used for an hour.

Rules kept here (Shopify's terms; docs/shopping.md):

* Logos never buys. A checkout address is passed on **byte for byte as Shopify gave it** (attribution parameters and
  all), only after :func:`hand_off_ok`. ``checkout_url`` and ``continue_url`` are never logged or stored on disk.
* Nothing is logged that could hold a query, an address, a token or a key.
* Only the search words, the country and currency, a price cap and (on Buy) a variant id leave the house.

Docs checked 12 Dec 2026: shop.dev/docs/catalog-api, shopify.dev/docs/agents/get-started/profile. The profile page
there shows only cart and checkout capabilities; the catalog ones (search, lookup, ``dev.shopify.catalog.global``,
each with ``spec`` and ``schema`` URLs and ``extends``) come from the Catalog API page's sample profile.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

SHOP_MCP = "https://mcp.shop.com/"
MCP_VERSION = "2026-07-28"
CATALOG_API = "https://catalog.shopify.com/api/ucp/mcp"
TOKEN_URL = "https://api.shopify.com/auth/access_token"
UCP_VERSION = "2026-08-25"
CURRENCY = {"GB": "GBP", "IE": "EUR", "US": "USD", "": "GBP"}
CLIENT = {"name": "logos", "version": "1"}
TIMEOUT = 10.0
USER_AGENT = "logos-reader"
KEY_FILE = "shopify"                       # in ~/.config/logos
KEY_FIELDS = ("SHOPIFY_CLIENT_ID", "SHOPIFY_CLIENT_SECRET")      # SHOPIFY_AGENT_PROFILE is optional: DEFAULT_PROFILE
KEY_OFF_FOR = 3600                         # after a refused key: anonymous for an hour
TOKEN_EARLY = 600                          # a 60-minute token is renewed after 50 (the answer has no expires_in)
# Served through jsDelivr, pinned to the commit that holds infra/shopify/agent-profile.json (12 Dec): Shopify refuses
# GitHub's raw address ("Invalid content type": text/plain) and the profile must not redirect. A change to the profile
# needs a new commit here too (test_shopify_agent pins the file to profile()).
PROFILE_COMMIT = "da13d22280213deb8e7e3c229d7ef59eaa8313c5"
DEFAULT_PROFILE = f"https://cdn.jsdelivr.net/gh/GregsGreyCode/Logos@{PROFILE_COMMIT}/infra/shopify/agent-profile.json"
MAX_BODY = 4_000_000


class Busy(Exception):
    """Shopify asked us to slow down."""

    def __init__(self, retry_after: int = 60):
        super().__init__(f"busy for {retry_after} s")
        self.retry_after = retry_after


class Down(Exception):
    """Shopify did not answer, or answered nonsense."""


class ProfileMissing(Exception):
    """The keyed route answered 422 ``invalid_profile_url``: Shopify could not fetch the agent profile (not a refused key)."""


class KeyRefused(Exception):
    """The keyed route said no (401, 403, 422)."""

    def __init__(self, status: int):
        super().__init__(str(status))
        self.status = status


# ── the key file and the profile ──────────────────────────────────────────────────
def parse_key(text: str) -> Optional[Dict[str, str]]:
    """The ``shopify`` file (KEY=VALUE lines) -> {"client_id", "client_secret", "profile"}, or None unless the id and
    secret are there and the profile (``SHOPIFY_AGENT_PROFILE``, else :data:`DEFAULT_PROFILE`) is a public https address."""
    found: Dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            found[k.strip()] = v.strip().strip("\"'")
    if not all(found.get(k) for k in KEY_FIELDS):
        return None
    found["SHOPIFY_AGENT_PROFILE"] = found.get("SHOPIFY_AGENT_PROFILE") or DEFAULT_PROFILE
    try:
        u = urllib.parse.urlsplit(found["SHOPIFY_AGENT_PROFILE"])
    except ValueError:
        return None
    if u.scheme != "https" or not u.hostname or u.username:
        return None
    return {"client_id": found["SHOPIFY_CLIENT_ID"], "client_secret": found["SHOPIFY_CLIENT_SECRET"],
            "profile": found["SHOPIFY_AGENT_PROFILE"]}


def profile() -> Dict[str, Any]:
    """The household's public profile JSON (no secret): host it anywhere public over https and put its address in
    ``SHOPIFY_AGENT_PROFILE``."""
    def cap(name: str, spec: str, schema: str, **more: Any) -> List[Dict[str, Any]]:
        return [{"version": UCP_VERSION, "spec": spec, "schema": schema, **more}]
    base = f"https://ucp.dev/{UCP_VERSION}"
    # "services" and "payment_handlers" MUST be present (UCP 2026-08-25 overview, Profile Structure); Shopify answers
    # "Missing services" without them (12 Dec). The service entry is Shopify's own MCP agent sample.
    return {"ucp": {"version": UCP_VERSION,
                    "services": {"dev.ucp.shopping": [{"version": UCP_VERSION, "spec": f"{base}/specification/overview",
                                                       "transport": "mcp",
                                                       "schema": f"{base}/services/shopping/mcp.openrpc.json"}]},
                    "payment_handlers": {},
                    "capabilities": {
        "dev.ucp.shopping.catalog.search": cap("search", f"{base}/specification/catalog/search",
                                               f"{base}/schemas/shopping/catalog_search.json"),
        "dev.ucp.shopping.catalog.lookup": cap("lookup", f"{base}/specification/catalog/lookup",
                                               f"{base}/schemas/shopping/catalog_lookup.json"),
        "dev.shopify.catalog.global": cap("global", "https://shopify.dev/docs/agents/catalog/global-catalog",
                                          f"https://shopify.dev/ucp/schemas/{UCP_VERSION}/shopify_catalog_global.json",
                                          extends=["dev.ucp.shopping.catalog.lookup",
                                                   "dev.ucp.shopping.catalog.search"])}}}


# ── addresses ─────────────────────────────────────────────────────────────────────
def _parts(url: Any) -> Optional[Tuple[urllib.parse.SplitResult, str]]:
    text = str(url or "")
    if not text or any(ord(c) < 33 or ord(c) == 127 for c in text):
        return None
    try:
        u = urllib.parse.urlsplit(text)
        host = (u.hostname or "").lower().rstrip(".")
        port = u.port
    except ValueError:
        return None
    if u.scheme != "https" or port not in (None, 443) or u.username is not None or u.password is not None or not host:
        return None
    return u, host


def shop_hosts(shop_domain: str, seller_url: str = "") -> set:
    """The hosts a shop's own links may be on: its domain and the host of its public address."""
    hosts = {str(shop_domain or "").lower().rstrip(".")}
    p = _parts(seller_url)
    if p:
        hosts.add(p[1])
    hosts.discard("")
    return hosts


def _host_ok(host: str, hosts: set) -> bool:
    return host in hosts or host.endswith(".myshopify.com")


def shop_url_ok(url: Any, shop_domain: str, seller_url: str = "") -> bool:
    p = _parts(url)
    return bool(p) and _host_ok(p[1], shop_hosts(shop_domain, seller_url))


def hand_off_ok(url: Any, shop_domain: str, variant_num: str = "", seller_url: str = "", kind: str = "buy") -> bool:
    """Whether a checkout address from Shopify may be given to a person: https, no user name, the standard port, on the
    shop's own domain, the host of its public address or ``*.myshopify.com``, and a path that is a buy permalink
    carrying the variant (``kind="buy"``) or a checkout (``kind="continue"``, ``/checkouts/...``). The address
    itself is never changed."""
    p = _parts(url)
    if not p or not _host_ok(p[1], shop_hosts(shop_domain, seller_url)):
        return False
    path = urllib.parse.unquote(p[0].path)
    if kind == "continue":
        return bool(re.match(r"^/(?:checkouts?|[^/]+/checkouts?)/", path)) or (
            bool(re.match(r"^/buy/", path)) and (not variant_num or variant_num in path))
    return bool(re.match(r"^/buy/", path)) and bool(variant_num) and variant_num in path


def money(minor: Any, currency: str) -> str:
    try:
        n = int(minor)
    except (TypeError, ValueError):
        return ""
    sign, n = ("-" if n < 0 else ""), abs(n)
    amount = f"{n // 100}.{n % 100:02d}"
    sym = {"GBP": "£", "EUR": "€", "USD": "$"}.get(currency)
    return f"{sign}{sym}{amount}" if sym else f"{sign}{amount} {currency}"


def _minor(value: Any) -> Optional[int]:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


# ── reading answers ───────────────────────────────────────────────────────────────
def offers_from(structured: Any, country: str, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Offers from a search answer (pure). Each product gives its first available variant, if its price is in the
    household's currency, its seller has a domain and its page is on that shop. Delivery is read from the product's
    ``fulfillment`` when there is one."""
    cur = CURRENCY.get(country) or CURRENCY[""]
    out: List[Dict[str, Any]] = []
    products = structured.get("products") if isinstance(structured, dict) else None
    for prod in products or []:
        if not isinstance(prod, dict):
            continue
        for var in prod.get("variants") or []:
            if not isinstance(var, dict):
                continue
            avail = var.get("availability")
            if (avail.get("available") if isinstance(avail, dict) else avail) is False:
                continue
            price = var.get("price") if isinstance(var.get("price"), dict) else {}
            minor = _minor(price.get("amount"))
            seller = var.get("seller") if isinstance(var.get("seller"), dict) else {}
            domain = str(seller.get("domain") or "").lower()
            vid = str(var.get("id") or "")
            num = re.search(r"(\d+)$", vid)
            if minor is None or price.get("currency") != cur or not domain or not num:
                continue
            seller_url = str(seller.get("url") or "")
            page = str(var.get("url") or "")
            if not shop_url_ok(page, domain, seller_url):
                continue
            offer: Dict[str, Any] = {
                "title": _text(prod.get("title"), 120), "variant_title": _text(var.get("title"), 80),
                "variant_id": vid, "variant_num": num.group(1), "shop_name": _text(seller.get("name"), 60) or domain,
                "shop_domain": domain, "seller_url": seller_url if _parts(seller_url) else "",
                "price_minor": minor, "currency": cur, "list_minor": None, "delivery_minor": None, "delivery_by": "",
                "warning": "", "checkout_url": "", "product_url": page, "available": True,
                "checked_at": now if now is not None else time.time()}
            msgs = prod.get("messages") if isinstance(prod.get("messages"), list) else []
            for m in msgs:
                if isinstance(m, dict) and m.get("content"):
                    offer["warning"] = _text(m["content"], 160)
                    break
            cu = var.get("checkout_url")
            if cu and hand_off_ok(cu, domain, offer["variant_num"], seller_url):
                offer["checkout_url"] = str(cu)
            offer["delivery_minor"], offer["delivery_by"] = _delivery(prod.get("fulfillment") or var.get("fulfillment"), cur)
            out.append(offer)
            break
    return out


def _delivery(fulfillment: Any, currency: str) -> Tuple[Optional[int], str]:
    """(cheapest delivery price in minor units, latest ISO date) from ``fulfillment.methods[].options[]``."""
    best: Optional[int] = None
    by = ""
    methods = fulfillment.get("methods") if isinstance(fulfillment, dict) else None
    for m in methods or []:
        for o in (m.get("options") if isinstance(m, dict) else None) or []:
            if not isinstance(o, dict):
                continue
            total = o.get("total") if isinstance(o.get("total"), dict) else {}
            n = _minor(total.get("amount"))
            if n is not None and total.get("currency") in (None, currency) and (best is None or n < best):
                best = n
                late = str(o.get("latest_fulfillment_time") or "")[:10]
                by = late if re.fullmatch(r"\d{4}-\d\d-\d\d", late) else ""
    return best, by


def _structured(result: Any) -> Any:
    if not isinstance(result, dict):
        raise Down("bad answer")
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    for c in result.get("content") or []:
        if isinstance(c, dict) and c.get("type", "text") == "text" and c.get("text"):
            try:
                return json.loads(c["text"])
            except ValueError:
                raise Down("bad answer")
    raise Down("bad answer")


def _body_json(raw: bytes) -> Any:
    text = raw.decode("utf-8", "replace").strip()
    if text.startswith("data:") or "\ndata:" in text:           # server-sent events: the first data line
        for line in text.splitlines():
            if line.startswith("data:") and line[5:].strip():
                text = line[5:].strip()
                break
    try:
        return json.loads(text)
    except ValueError:
        raise Down("bad answer")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _urllib_post(url: str, headers: Dict[str, str], body: bytes, timeout: float) -> Tuple[int, Dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(MAX_BODY)
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read(MAX_BODY)
    except Exception as e:
        raise Down(type(e).__name__)


class Shopify:
    """``post(url, headers, body, timeout) -> (status, headers, bytes)`` can be swapped in tests. ``key``: the parsed
    key file (:func:`parse_key`) for the keyed route. Plain ``http://`` is allowed only when an address other than
    Shopify's own was given (tests)."""

    def __init__(self, endpoint: str = SHOP_MCP, key: Optional[Dict[str, str]] = None, post: Optional[Callable] = None,
                 clock: Callable[[], float] = time.time, catalog: str = CATALOG_API, token_url: str = TOKEN_URL,
                 log: Callable[[str], None] = lambda m: None, timeout: float = TIMEOUT):
        self.endpoint, self.catalog, self.token_url = endpoint, catalog, token_url
        self.key = key if key and all(key.get(k) for k in ("client_id", "client_secret", "profile")) else None
        self.post = post or _urllib_post
        self.clock, self.log, self.timeout = clock, log, timeout
        self.local = (endpoint, catalog, token_url) != (SHOP_MCP, CATALOG_API, TOKEN_URL)
        self.until = 0.0                  # no calls before this time (Busy)
        self.key_off_until = 0.0          # keyed route skipped until then (key refused)
        self.problem = ""                 # "key" or "profile" after the keyed route failed
        self._token = ""
        self._token_until = 0.0
        self._lock = threading.Lock()

    # -- which route
    def keyed(self) -> bool:
        return bool(self.key) and self.clock() >= self.key_off_until

    def current_problem(self) -> str:
        """"key" or "profile" while the keyed route is switched off after Shopify said no, else ""."""
        return self.problem if self.key and self.clock() < self.key_off_until else ""

    def route(self) -> str:
        return "keyed Catalog API" if self.keyed() else "anonymous Shop MCP"

    # -- one HTTP call
    def _send(self, url: str, headers: Dict[str, str], payload: Dict[str, Any]) -> Tuple[int, Dict[str, str], bytes]:
        if not url.startswith("https://") and not (self.local and url.startswith("http://")):
            raise Down("not https")
        return self.post(url, headers, json.dumps(payload).encode(), self.timeout)

    def access_token(self) -> str:
        """A Bearer token for the Catalog API: cached, renewed shortly before it ends. Never logged."""
        with self._lock:
            now = self.clock()
            if self._token and now < self._token_until - TOKEN_EARLY:
                return self._token
            status, _h, raw = self._send(self.token_url, {"Content-Type": "application/json", "Accept": "application/json",
                                                         "User-Agent": USER_AGENT},
                                         {"client_id": self.key["client_id"], "client_secret": self.key["client_secret"],
                                          "grant_type": "client_credentials"})
            if status in (400, 401, 403):
                raise KeyRefused(status)
            if status != 200:
                raise Down(f"token {status}")
            data = _body_json(raw)
            token = data.get("access_token") if isinstance(data, dict) else None
            if not token:
                raise Down("no token")
            try:
                ttl = float(data.get("expires_in") or 3600)
            except (TypeError, ValueError):
                ttl = 3600.0
            self._token, self._token_until = str(token), now + ttl
            return self._token

    def _rpc(self, url: str, headers: Dict[str, str], tool: str, arguments: Dict[str, Any],
             meta: Optional[Dict[str, Any]] = None) -> Tuple[int, Dict[str, str], bytes]:
        params: Dict[str, Any] = {"name": tool, "arguments": arguments}
        if meta is not None:
            params["_meta"] = meta
        return self._send(url, headers, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})

    def _call(self, tool: str, args: Dict[str, Any], keyed_ok: bool = True) -> Any:
        """One tool call, on the keyed route when there is a key and Shopify has not refused it lately, else anonymous.
        Returns the answer's structured content. Raises Busy or Down."""
        now = self.clock()
        if now < self.until:
            raise Busy(int(self.until - now) + 1)
        if keyed_ok and self.keyed():
            try:
                token = self.access_token()
                arguments = {**args, "meta": {"ucp-agent": {"profile": self.key["profile"]}}}
                status, hdrs, raw = self._rpc(self.catalog, {"Content-Type": "application/json", "Accept": "application/json",
                                                             "Authorization": f"Bearer {token}", "User-Agent": USER_AGENT},
                                              tool, arguments)
                if status == 422 and b"invalid_profile_url" in raw:
                    raise ProfileMissing()
                if status in (401, 403, 422):
                    self._token = ""
                    raise KeyRefused(status)
                return self._answer(status, hdrs, raw)
            except ProfileMissing:
                self.key_off_until = self.clock() + KEY_OFF_FOR
                self.problem = "profile"
                self.log("shopify profile could not be fetched (invalid_profile_url); anonymous")
            except KeyRefused as e:
                self.key_off_until = self.clock() + KEY_OFF_FOR
                self.problem = "key"
                self.log(f"shopify key refused ({e.status}); anonymous")
        meta = {"io.modelcontextprotocol/protocolVersion": MCP_VERSION, "io.modelcontextprotocol/clientInfo": CLIENT,
                "io.modelcontextprotocol/clientCapabilities": {}}
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": MCP_VERSION, "Mcp-Method": "tools/call", "Mcp-Name": tool,
                   "User-Agent": USER_AGENT}
        status, hdrs, raw = self._rpc(self.endpoint, headers, tool, args, meta)
        return self._answer(status, hdrs, raw)

    def _answer(self, status: int, headers: Dict[str, str], raw: bytes) -> Any:
        if status == 429:
            wait = _retry(headers.get("retry-after"))
            self.until = self.clock() + wait
            raise Busy(wait)
        if status != 200:
            raise Down(f"http {status}")
        body = _body_json(raw)
        if not isinstance(body, dict) or "error" in body:
            raise Down("rpc error")
        result = body.get("result")
        if isinstance(result, dict) and result.get("isError"):
            meta = result.get("_meta") if isinstance(result.get("_meta"), dict) else {}
            if meta.get("code") == "rate_limited":
                wait = _retry(meta.get("retry_after"))
                self.until = self.clock() + wait
                raise Busy(wait)
            raise Down(str(meta.get("code") or "error")[:40])
        return _structured(result)

    # -- the tools
    def search(self, query: str, country: str, max_minor: Optional[int] = None, limit: int = 10) -> List[Dict[str, Any]]:
        country = country or "GB"
        cur = CURRENCY.get(country) or CURRENCY[""]
        filters: Dict[str, Any] = {"ships_to": {"country": country}, "available": True}
        if max_minor:
            filters["price"] = {"max": int(max_minor)}
        data = self._call("search_catalog", {"catalog": {
            "query": query, "context": {"address_country": country, "currency": cur}, "filters": filters,
            "pagination": {"limit": max(1, min(50, limit))}}})
        return offers_from(data, country, self.clock())

    def lookup(self, variant_ids: List[str], country: str) -> Dict[str, Dict[str, Any]]:
        """Fresh offers for known variant ids (``{variant_id: offer}``)."""
        country = country or "GB"
        cur = CURRENCY.get(country) or CURRENCY[""]
        data = self._call("lookup_catalog", {"catalog": {
            "ids": list(variant_ids), "context": {"address_country": country, "currency": cur}}})
        return {o["variant_id"]: o for o in offers_from(data, country, self.clock())}

    def checkout(self, shop_domain: str, variant_gid: str, country: str, seller_url: str = "") -> str:
        """``create_checkout`` for one of the variant (anonymous Shop MCP only); the ``continue_url`` once it passes
        :func:`hand_off_ok`, else Down. Call only when a person taps Buy. Never logged."""
        num = re.search(r"(\d+)$", variant_gid)
        data = self._call("create_checkout", {
            "shop": shop_domain, "meta": {"idempotency-key": str(uuid.uuid4())},
            "checkout": {"line_items": [{"item": {"id": variant_gid}, "quantity": 1}],
                         "context": {"address_country": country or "GB"}}}, keyed_ok=False)
        url = data.get("continue_url") if isinstance(data, dict) else None
        if not url or not hand_off_ok(url, shop_domain, num.group(1) if num else "", seller_url, kind="continue"):
            raise Down("no usable checkout")
        return str(url)

    def token_check(self) -> Tuple[bool, str]:
        """For ``scripts/logos-shopify status``: one token request, no search. (ok, what happened)."""
        if not self.key:
            return False, "no complete key: anonymous Shop MCP is used"
        try:
            self.access_token()
        except KeyRefused as e:
            return False, f"Shopify refused the key ({e.status})"
        except (Down, Busy) as e:
            return False, f"Shopify did not answer the token request ({e})"
        return True, "token exchange works"


def _retry(value: Any) -> int:
    try:
        return max(1, min(3600, int(float(value))))
    except (TypeError, ValueError):
        return 60
