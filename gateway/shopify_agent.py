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

import html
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


def variant_label(title: Any, variant: Any) -> str:
    """The variant's name to show beside the product's: nothing when it is empty, "Default Title", or the same as (or
    inside) the product's own name, compared without case or edge spaces."""
    v = " ".join(str(variant or "").split())
    t = " ".join(str(title or "").split())
    if not v or v.lower() == "default title" or v.lower() in t.lower():
        return ""
    return v


def policy_url_ok(url: Any, shop_domain: str, seller_url: str = "", seller_id: str = "") -> bool:
    """A policy address: on the shop's own domain or seller.url host (:func:`shop_url_ok`), or Shopify's policy host with
    this seller's own shop number as the first part of the path."""
    if shop_url_ok(url, shop_domain, seller_url):
        return True
    p = _parts(url)
    num = re.search(r"(\d+)$", str(seller_id or ""))
    m = POLICY_PATH.match(p[0].path) if p else None
    return bool(p and m and num and p[1] == POLICY_HOST and m.group(1) == num.group(1) and not p[0].query and not p[0].fragment)


def seller_policies(seller: Any, shop_domain: str, seller_url: str = "") -> Dict[str, str]:
    """{type: address} for the policy links of a seller that pass :func:`policy_url_ok` (pure). Memory only."""
    out: Dict[str, str] = {}
    for link in (seller.get("links") if isinstance(seller, dict) else None) or []:
        kind = link.get("type") if isinstance(link, dict) else None
        if kind in POLICY_TYPES and kind not in out and policy_url_ok(link.get("url"), shop_domain, seller_url, str(seller.get("id") or "")):
            out[kind] = str(link["url"])
    return out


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
# Look-closer limits (12 Dec): what a product's pictures and words may be before the reader keeps them.
IMAGE_HOSTS = frozenset({"cdn.shopify.com"})
IMAGE_WIDTHS = (160, 480, 960)
IMAGE_MAX = 2_000_000
IMAGE_TYPES = {"image/webp", "image/jpeg", "image/png"}
IMAGE_MAX_SIDE = 4096
DESC_MAX = 1500
MAX_MEDIA = 6
MAX_OPTIONS = 3
MAX_VALUES = 30
PRODUCT_ID = re.compile(r"^gid://shopify/p/[A-Za-z0-9]+$")
#: The seller's own policy pages a person may open from the sheet (13 Dec). Live data has no shop rating: the seller object
#: is only id, name, url, domain and links[{type, url}].
POLICY_TYPES = ("refund_policy", "shipping_policy", "terms_of_service")
POLICY_HOST = "checkout.shopify.com"                      # where Shopify serves a shop's policies: /<shop number>/policies/<id>.html
POLICY_PATH = re.compile(r"^/(\d{1,20})/policies/[A-Za-z0-9_.-]{1,60}$")
# Controls (but not newline) and the invisible direction marks that can make text read backwards.
_JUNK = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


def clean_text(value: Any, limit: int) -> str:
    """A shop's HTML description as plain text: tags gone (script and style with their content), block ends and ``<br>``
    become line breaks, entities unescaped, controls and bidi marks dropped, cut at a word boundary with "…". The
    result is only ever shown as text, never as HTML."""
    text = str(value or "")
    text = re.sub(r"(?is)<(script|style)\b.*?</\1\s*>", "", text)
    text = re.sub(r"(?i)</p\s*>", "\n\n", text)
    text = re.sub(r"(?i)<br\s*/?>|</(?:li|div|h[1-6])\s*>", "\n", text)
    text = re.sub(r"(?i)<li\b[^>]*>", "• ", text)
    text = re.sub(r"<[^>]*>", "", text)
    text = html.unescape(text)
    text = text.replace("\t", " ").replace("\r", " ")
    text = _JUNK.sub("", text)
    lines = [" ".join(line.split()) for line in text.split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(text) > limit:
        cut = text[:limit]
        if not text[limit].isspace() and " " in cut.replace("\n", " "):
            cut = re.sub(r"\s+\S*$", "", cut)
        text = cut.rstrip() + "…"
    return text


def media_ok(url: Any) -> bool:
    p = _parts(url)
    return bool(p) and p[1] in IMAGE_HOSTS and not p[0].path.lower().endswith(".svg")


def with_width(url: str, width: int) -> str:
    """The same image address asking Shopify's CDN for a smaller one (images only; never a product or checkout link)."""
    u = urllib.parse.urlsplit(url)
    rest = [q for q in u.query.split("&") if q and q.split("=", 1)[0] != "width"]
    return urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, "&".join(rest + [f"width={int(width)}"]), ""))


def image_kind(data: bytes) -> Optional[Tuple[str, int, int]]:
    """(content type, width, height) read from the bytes themselves (PNG, JPEG, WebP), or None for anything else or a
    side of 0 or over :data:`IMAGE_MAX_SIDE`. Never trusts a header."""
    kind, w, h = "", 0, 0
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
            kind, w, h = "image/png", int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        elif data[:2] == b"\xff\xd8":
            kind, i = "image/jpeg", 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    break
                mark = data[i + 1]
                if mark == 0xFF:
                    i += 1
                    continue
                if 0xC0 <= mark <= 0xCF and mark not in (0xC4, 0xC8, 0xCC):
                    h, w = int.from_bytes(data[i + 5:i + 7], "big"), int.from_bytes(data[i + 7:i + 9], "big")
                    break
                if mark in (0xD8, 0x01) or 0xD0 <= mark <= 0xD7:
                    i += 2
                    continue
                i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            chunk = data[12:16]
            if chunk == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
                kind = "image/webp"
                w, h = int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
            elif chunk == b"VP8L" and data[20:21] == b"\x2f":
                bits = int.from_bytes(data[21:25], "little")
                kind, w, h = "image/webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
            elif chunk == b"VP8X":
                kind = "image/webp"
                w, h = int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    except (IndexError, ValueError):
        return None
    if not kind or not 0 < w <= IMAGE_MAX_SIDE or not 0 < h <= IMAGE_MAX_SIDE:
        return None
    return kind, w, h


def _num(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _warnings(*sources: Any) -> List[str]:
    out: List[str] = []
    for src in sources:
        for m in (src if isinstance(src, list) else []):
            text = clean_text(m.get("content"), 160) if isinstance(m, dict) else ""
            if text and text not in out:
                out.append(text)
    return out[:3]


def _product_facts(prod: Dict[str, Any], var: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What a product shows when looked at closely (pure): pictures (cdn.shopify.com only), description as text, features,
    rating, option names and values, warnings. Picture, swatch and message image addresses beyond ``media`` are ignored."""
    var = var or {}
    media: List[Dict[str, str]] = []
    for m in prod.get("media") or []:
        if not isinstance(m, dict) or m.get("type", "image") != "image" or not media_ok(m.get("url")):
            continue
        if str(m["url"]) not in [x["url"] for x in media] and len(media) < MAX_MEDIA:
            media.append({"url": str(m["url"]), "alt": clean_text(m.get("alt_text"), 160).replace("\n", " ")})
    desc = prod.get("description")
    description = clean_text(desc.get("plain") if isinstance(desc, dict) else "", DESC_MAX)
    meta = prod.get("metadata") if isinstance(prod.get("metadata"), dict) else {}
    feats = meta.get("top_features") or meta.get("unique_selling_points") or []
    features = [t for t in (clean_text(f, 160).replace("\n", " ") for f in feats if isinstance(f, str)) if t][:5]
    rating = None
    r = prod.get("rating") if isinstance(prod.get("rating"), dict) else var.get("rating")
    if isinstance(r, dict):
        value, top, count = _num(r.get("value")), _num(r.get("scale_max")), _num(r.get("count"))
        if value is not None and top is not None and 0 < top <= 10:
            rating = {"value": round(value, 1), "count": int(count or 0), "scale_max": int(top) if top == int(top) else top}
    options: List[Dict[str, Any]] = []
    for o in prod.get("options") or []:
        name = _text(o.get("name"), 40) if isinstance(o, dict) else ""
        values = []
        for v in (o.get("values") if isinstance(o, dict) else None) or []:
            label = _text(v.get("label"), 40) if isinstance(v, dict) else ""
            if label and len(values) < MAX_VALUES:
                values.append({"label": label, "available": v.get("available") is not False and v.get("exists") is not False})
        if name and values and len(options) < MAX_OPTIONS:
            options.append({"name": name, "values": values})
    warnings = _warnings(prod.get("messages"), var.get("messages"), prod.get("disclosures"), var.get("disclosures"))
    return {"media": media, "description": description, "features": features, "rating": rating, "options": options,
            "warnings": warnings}


def _variant_offer(prod: Dict[str, Any], var: Any, cur: str, facts: Optional[Dict[str, Any]] = None,
                   now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """One variant as an offer, or None unless it is available, priced in the household's currency, sold by a seller with
    a domain and its page is on that shop."""
    if not isinstance(var, dict):
        return None
    avail = var.get("availability")
    if (avail.get("available") if isinstance(avail, dict) else avail) is False:
        return None
    price = var.get("price") if isinstance(var.get("price"), dict) else {}
    minor = _minor(price.get("amount"))
    seller = var.get("seller") if isinstance(var.get("seller"), dict) else {}
    domain = str(seller.get("domain") or "").lower()
    vid = str(var.get("id") or "")
    num = re.search(r"(\d+)$", vid)
    if minor is None or price.get("currency") != cur or not domain or not num:
        return None
    seller_url = str(seller.get("url") or "")
    page = str(var.get("url") or "")
    if not shop_url_ok(page, domain, seller_url):
        return None
    facts = facts if facts is not None else _product_facts(prod, var)
    list_price = var.get("list_price") if isinstance(var.get("list_price"), dict) else {}
    list_minor = _minor(list_price.get("amount"))
    if list_minor is not None and not (list_minor > minor and list_price.get("currency") in (None, cur)):
        list_minor = None
    sel = []
    for o in var.get("options") or []:
        if isinstance(o, dict) and _text(o.get("name"), 40) and _text(o.get("label"), 40):
            sel.append({"name": _text(o["name"], 40), "label": _text(o["label"], 40)})
    urls = [m["url"] for m in facts["media"]]
    first = next((str(m.get("url")) for m in var.get("media") or [] if isinstance(m, dict) and m.get("url")), "")
    pid = str(prod.get("id") or "")
    offer: Dict[str, Any] = {
        "title": _text(prod.get("title"), 120), "variant_title": variant_label(_text(prod.get("title"), 120), _text(var.get("title"), 80)),
        "policies": seller_policies(seller, domain, seller_url),
        "variant_id": vid, "variant_num": num.group(1), "shop_name": _text(seller.get("name"), 60) or domain,
        "shop_domain": domain, "seller_url": seller_url if _parts(seller_url) else "",
        "price_minor": minor, "currency": cur, "list_minor": list_minor, "delivery_minor": None, "delivery_by": "",
        "warning": (facts["warnings"] or [""])[0], "checkout_url": "", "product_url": page, "available": True,
        "checked_at": now if now is not None else time.time(),
        "product_id": pid if PRODUCT_ID.match(pid) else "", "seller_product_id": _text(var.get("seller_product_id"), 80),
        "running_low": bool(avail.get("running_low")) if isinstance(avail, dict) else False,
        "options_sel": sel, "image": urls.index(first) if first in urls else None}
    cu = var.get("checkout_url")
    if cu and hand_off_ok(cu, domain, offer["variant_num"], seller_url):
        offer["checkout_url"] = str(cu)
    offer["delivery_minor"], offer["delivery_by"] = _delivery(prod.get("fulfillment") or var.get("fulfillment"), cur)
    return offer


def offers_from(structured: Any, country: str, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Offers from a search answer (pure). Each product gives its first available variant, if its price is in the
    household's currency, its seller has a domain and its page is on that shop. Delivery is read from the product's
    ``fulfillment`` when there is one. Each offer also carries the product's pictures, description, features, rating,
    options and warnings (:func:`_product_facts`)."""
    cur = CURRENCY.get(country) or CURRENCY[""]
    out: List[Dict[str, Any]] = []
    products = structured.get("products") if isinstance(structured, dict) else None
    for prod in products or []:
        if not isinstance(prod, dict):
            continue
        for var in prod.get("variants") or []:
            facts = _product_facts(prod, var if isinstance(var, dict) else None)
            offer = _variant_offer(prod, var, cur, facts, now)
            if offer:
                out.append({**offer, **facts})
                break
    return out


def product_from(structured: Any, country: str, now: Optional[float] = None) -> Dict[str, Any]:
    """A ``get_product`` answer (pure): {product_id, title, media, description, features, rating, options, warnings,
    selected, variants[offer]}. Raises Down when it holds no product."""
    prod = structured.get("product") if isinstance(structured, dict) else None
    if not isinstance(prod, dict):
        raise Down("no product")
    cur = CURRENCY.get(country) or CURRENCY[""]
    facts = _product_facts(prod)
    pid = str(prod.get("id") or "")
    variants = []
    for v in prod.get("variants") or []:
        if not isinstance(v, dict):
            continue
        vf = _product_facts(prod, v)                      # the variant's own disclosures become its warning
        o = _variant_offer(prod, v, cur, vf, now)
        if o:
            variants.append(o)
            facts["warnings"] = facts["warnings"] or vf["warnings"]
    sel = [{"name": _text(s.get("name"), 40), "label": _text(s.get("label"), 40)}
           for s in prod.get("selected") or [] if isinstance(s, dict) and s.get("name") and s.get("label")]
    return {"product_id": pid if PRODUCT_ID.match(pid) else "", "title": _text(prod.get("title"), 120), **facts,
            "selected": sel, "variants": variants}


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

    def get_product(self, product_id: str, country: str, selected: Optional[List[Dict[str, str]]] = None,
                    preferences: Optional[List[str]] = None) -> Dict[str, Any]:
        """One product looked at closely (:func:`product_from`), for the variant a person chose. Down when the answer is
        about another product."""
        country = country or "GB"
        cur = CURRENCY.get(country) or CURRENCY[""]
        if not PRODUCT_ID.match(str(product_id or "")):
            raise Down("bad product id")
        cat: Dict[str, Any] = {"id": product_id, "context": {"address_country": country, "currency": cur}}
        if selected:
            cat["selected"] = [{"name": s["name"], "label": s["label"]} for s in selected]
        if preferences:
            cat["preferences"] = list(preferences)
        data = self._call("get_product", {"catalog": cat})
        got = data.get("product") if isinstance(data, dict) else None
        if not isinstance(got, dict) or got.get("id") != product_id:
            raise Down("another product")
        return product_from(data, country, self.clock())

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
